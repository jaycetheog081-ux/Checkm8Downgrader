"""SHSH2 (blobs) restore path for checkm8 A7-A10 devices.

This path uses a saved .shsh2 APTicket and futurerestore.  It does not itself
exploit the device: the device must be in Recovery mode and its boot nonce must
match the nonce/generator in the blob (for example after setting the generator
on a jailbroken device).
"""

from __future__ import annotations

import os
import shutil
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import catalog, paths, plist_xml, workflow


class ShshError(RuntimeError):
    pass


@dataclass(frozen=True)
class ShshInfo:
    path: Path
    generator: str
    apnonce: str
    size: int


@dataclass(frozen=True)
class ShshPrepared:
    workdir: Path
    ipsw_path: Path
    model: str
    version: str
    build: str
    blob_path: Path
    manifest_path: Path
    sep_path: Path
    baseband_path: Path | None
    wifi_only: bool


def _hex_bytes(value: bytes | str | None) -> str:
    if isinstance(value, bytes):
        return value.hex()
    if isinstance(value, str):
        return value.strip()
    return ""


def parse_shsh_blob(path: str | os.PathLike) -> ShshInfo:
    blob_path = Path(path)
    if not blob_path.is_file():
        raise ShshError(f"SHSH2 blob not found: {blob_path}")
    raw = blob_path.read_bytes()
    if len(raw) < 100:
        raise ShshError("That SHSH file is too small.")
    try:
        data = plist_xml.loads(raw)
    except Exception as exc:
        raise ShshError(f"Could not parse the SHSH2 plist: {exc}") from exc
    if not isinstance(data, dict):
        raise ShshError("That file is not a SHSH2 plist.")
    ticket = None
    for key in ("ApImg4Ticket", "APTicket", "ApTicket", "Img4Ticket"):
        if isinstance(data.get(key), bytes) and data[key]:
            ticket = data[key]
            break
    if ticket is None:
        raise ShshError("No APTicket / ApImg4Ticket blob was found in this file. Is it a valid .shsh2?")
    generator = data.get("generator") or data.get("Generator") or ""
    apnonce = _hex_bytes(data.get("ApNonce") or data.get("apnonce"))
    return ShshInfo(blob_path, str(generator), apnonce, len(raw))


def _select_identity(manifest: dict, model: str) -> dict | None:
    info = catalog.shsh_model(model)
    if info is None:
        return None
    boards = set(info.boards)
    identities = manifest.get("BuildIdentities", []) or []
    candidates = [bi for bi in identities if str(bi.get("Info", {}).get("DeviceClass", "")) in boards]
    if not candidates:
        return None
    # Prefer an erase/customer install identity when several are listed.
    for bi in candidates:
        variant = str(bi.get("Info", {}).get("Variant", ""))
        if "Erase" in variant:
            return bi
    return candidates[0]


def inspect_target_ipsw(path: str | os.PathLike) -> tuple[dict, zipfile.ZipFile, dict, str]:
    """Return (BuildManifest, ZipFile, metadata, error). ZipFile must be closed by caller."""
    ipsw_path = Path(path)
    if not ipsw_path.is_file():
        return {}, None, {}, f"IPSW not found: {ipsw_path}"  # type: ignore[return-value]
    try:
        archive = zipfile.ZipFile(ipsw_path)
        manifest = plist_xml.loads(archive.read("BuildManifest.plist"))
    except Exception as exc:
        return {}, None, {}, f"Not a valid IPSW: {exc}"  # type: ignore[return-value]
    version = str(manifest.get("ProductVersion", ""))
    build = str(manifest.get("ProductBuildVersion", ""))
    models = [str(m) for m in manifest.get("SupportedProductTypes", []) or []]
    return manifest, archive, {"version": version, "build": build, "models": models}, ""


def prepare_shsh_inputs(
    ipsw_path: str | os.PathLike,
    blob_path: str | os.PathLike,
    model: str,
    workdir: str | os.PathLike,
    wifi_only: bool = False,
    custom_manifest: str | os.PathLike | None = None,
    custom_sep: str | os.PathLike | None = None,
    custom_baseband: str | os.PathLike | None = None,
    log: Callable[[str], None] | None = None,
) -> ShshPrepared:
    log = log or (lambda _msg: None)
    ipsw_path = Path(ipsw_path)
    blob_info = parse_shsh_blob(blob_path)
    info = catalog.shsh_model(model)
    if info is None:
        raise ShshError(f"{model} is not an A7-A10 model supported by SHSH2 restore.")
    workdir = Path(workdir)
    if workdir.exists():
        shutil.rmtree(workdir)
    workdir.mkdir(parents=True, exist_ok=True)

    manifest, archive, meta, error = inspect_target_ipsw(ipsw_path)
    if error:
        raise ShshError(error)
    assert archive is not None
    try:
        if model not in meta["models"]:
            raise ShshError(
                f"This IPSW does not support {model}. Models in this file: {', '.join(meta['models']) or 'none'}."
            )
        identity = _select_identity(manifest, model)
        if identity is None:
            raise ShshError(f"Could not find a BuildIdentity for {model} ({', '.join(info.boards)}) in this IPSW.")
        names = set(archive.namelist())

        manifest_out = workdir / "BuildManifest.plist"
        if custom_manifest:
            cm = Path(custom_manifest)
            if not cm.is_file():
                raise ShshError(f"Custom BuildManifest not found: {cm}")
            shutil.copyfile(cm, manifest_out)
            sep_manifest = plist_xml.load_file(cm)
            log(f"Using custom SEP/baseband manifest: {cm.name}")
        else:
            manifest_bytes = archive.read("BuildManifest.plist")
            manifest_out.write_bytes(manifest_bytes)
            sep_manifest = manifest

        sep_out = workdir / "sep.im4p"
        if custom_sep:
            cs = Path(custom_sep)
            if not cs.is_file():
                raise ShshError(f"Custom SEP image not found: {cs}")
            shutil.copyfile(cs, sep_out)
            log(f"Using custom SEP image: {cs.name}")
        else:
            sep_identity = identity if not custom_manifest else _select_identity(sep_manifest, model)
            sep_rel = None
            if sep_identity is not None:
                sep_rel = sep_identity.get("Manifest", {}).get("SEP", {}).get("Info", {}).get("Path")
            if not sep_rel or sep_rel not in names:
                raise ShshError("Could not locate a SEP firmware for this model in the IPSW. Provide custom SEP/baseband files.")
            sep_out.write_bytes(archive.read(sep_rel))
            log(f"Extracted SEP firmware: {sep_rel}")

        baseband_out: Path | None = None
        if not wifi_only:
            baseband_out = workdir / "baseband.bbfw"
            if custom_baseband:
                cb = Path(custom_baseband)
                if not cb.is_file():
                    raise ShshError(f"Custom baseband not found: {cb}")
                shutil.copyfile(cb, baseband_out)
                log(f"Using custom baseband: {cb.name}")
            else:
                bb_identity = identity if not custom_manifest else _select_identity(sep_manifest, model)
                bb_rel = None
                if bb_identity is not None:
                    m = bb_identity.get("Manifest", {})
                    bb_rel = (m.get("BasebandFirmware") or m.get("Baseband") or {}).get("Info", {}).get("Path")
                if not bb_rel or bb_rel not in names:
                    raise ShshError(
                        "No baseband firmware was found for this model. For Wi-Fi-only devices enable "
                        "\"Wi-Fi only / skip baseband\", or provide custom baseband files."
                    )
                baseband_out.write_bytes(archive.read(bb_rel))
                log(f"Extracted baseband: {bb_rel}")

        blob_out = workdir / "apnonce.shsh2"
        shutil.copyfile(blob_info.path, blob_out)
        log(
            f"SHSH2 blob: {blob_info.path.name} "
            f"(generator {blob_info.generator or 'not stored'}, ApNonce {blob_info.apnonce or 'not stored'})"
        )
        log(f"Target firmware: iOS {meta['version']} ({meta['build']}) for {model}")
        return ShshPrepared(
            workdir=workdir,
            ipsw_path=ipsw_path,
            model=model,
            version=meta["version"],
            build=meta["build"],
            blob_path=blob_out,
            manifest_path=manifest_out,
            sep_path=sep_out,
            baseband_path=baseband_out,
            wifi_only=wifi_only,
        )
    finally:
        archive.close()


def build_futurerestore_command(futurerestore: Path, prepared: ShshPrepared) -> list[str]:
    args = [
        str(futurerestore),
        "-t", str(prepared.blob_path),
        "-s", str(prepared.sep_path),
        "-m", str(prepared.manifest_path),
    ]
    if prepared.wifi_only or prepared.baseband_path is None:
        args.append("--no-baseband")
    else:
        args += ["-b", str(prepared.baseband_path), "-p", str(prepared.manifest_path)]
    args.append(str(prepared.ipsw_path))
    return args


def run_shsh_restore(
    ipsw_path: str | os.PathLike,
    blob_path: str | os.PathLike,
    model: str,
    wifi_only: bool,
    custom_manifest: str | os.PathLike | None,
    custom_sep: str | os.PathLike | None,
    custom_baseband: str | os.PathLike | None,
    log: Callable[[str], None],
) -> None:
    futurerestore = paths.tool_path("futurerestore.exe")
    if not futurerestore.is_file():
        raise ShshError("futurerestore.exe is missing from this build.")
    workdir = paths.work_dir() / "shsh"
    prepared = prepare_shsh_inputs(
        ipsw_path,
        blob_path,
        model,
        workdir,
        wifi_only=wifi_only,
        custom_manifest=custom_manifest,
        custom_sep=custom_sep,
        custom_baseband=custom_baseband,
        log=log,
    )
    cmd = build_futurerestore_command(futurerestore, prepared)
    log("Starting SHSH2 restore with futurerestore.")
    log("Make sure the device is in Recovery mode and its live ApNonce matches the blob.")
    log("Command: " + " ".join(Path(cmd[0]).name if i == 0 else c for i, c in enumerate(cmd)))
    rc, lines = workflow._run_streaming(cmd, workdir, log, prefix="[futurerestore] ", timeout=1800)
    if rc != 0:
        tail = " | ".join(lines[-5:]) if lines else "no output"
        raise ShshError(f"futurerestore failed with exit code {rc}. Last output: {tail}")
    log("SHSH2 restore finished. The device will reboot; first boot may take several minutes.")
