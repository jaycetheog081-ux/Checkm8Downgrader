"""IPSW inspection, bootloader patching and custom restore IPSW creation."""

from __future__ import annotations

import os
import shutil
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import bspatch, catalog, paths, plist_xml

COPY_CHUNK = 1024 * 1024


class IpswError(RuntimeError):
    pass


@dataclass(frozen=True)
class IpswMetadata:
    path: Path
    version: str
    build: str
    supported_models: tuple[str, ...]
    size: int


@dataclass(frozen=True)
class PreparedRestore:
    workdir: Path
    target: catalog.Target
    source_ipsw: Path
    patched_ipsw: Path
    manifest_path: Path
    ibss_patched: Path
    ibec_patched: Path
    sep_im4p: Path
    baseband_bbfw: Path | None
    ibss_size: int
    ibec_size: int


def inspect_ipsw(path: str | os.PathLike) -> IpswMetadata:
    ipsw_path = Path(path)
    if not ipsw_path.is_file():
        raise IpswError(f"IPSW not found: {ipsw_path}")
    if ipsw_path.stat().st_size < 16:
        raise IpswError("That file is too small to be an IPSW.")
    try:
        with zipfile.ZipFile(ipsw_path) as archive:
            try:
                manifest_bytes = archive.read("BuildManifest.plist")
            except KeyError as exc:
                raise IpswError("This ZIP is not an IPSW: BuildManifest.plist is missing.") from exc
    except zipfile.BadZipFile as exc:
        raise IpswError("That file is not a valid IPSW/ZIP archive.") from exc
    try:
        manifest = plist_xml.loads(manifest_bytes)
    except Exception as exc:
        raise IpswError(f"Could not read the IPSW BuildManifest: {exc}") from exc
    version = str(manifest.get("ProductVersion", ""))
    build = str(manifest.get("ProductBuildVersion", ""))
    models = tuple(str(item) for item in manifest.get("SupportedProductTypes", []) or [])
    return IpswMetadata(ipsw_path, version, build, models, ipsw_path.stat().st_size)


def validate_ipsw_for_model(path: str | os.PathLike, model: str) -> IpswMetadata:
    meta = inspect_ipsw(path)
    if meta.version != catalog.TARGET_VERSION or meta.build != catalog.TARGET_BUILD:
        raise IpswError(
            f"Wrong firmware: this is iOS {meta.version or '?'} ({meta.build or '?'}), "
            f"but the OTA target is iOS {catalog.TARGET_VERSION} ({catalog.TARGET_BUILD})."
        )
    if model not in meta.supported_models:
        raise IpswError(
            f"This IPSW does not contain firmware for {model}. "
            f"Supported models in this file: {', '.join(meta.supported_models) or 'none'}."
        )
    return meta


def _reset_workdir(workdir: Path) -> None:
    workdir = Path(workdir)
    if workdir.exists():
        shutil.rmtree(workdir)
    workdir.mkdir(parents=True, exist_ok=True)


def _copy_zip_entry(src_zip: zipfile.ZipFile, dst_zip: zipfile.ZipFile, info: zipfile.ZipInfo) -> None:
    if info.is_dir():
        return
    new_info = zipfile.ZipInfo(info.filename, date_time=info.date_time)
    new_info.compress_type = zipfile.ZIP_STORED
    new_info.external_attr = info.external_attr
    new_info.internal_attr = info.internal_attr
    new_info.create_system = info.create_system
    force_zip64 = info.file_size > 0x7FFFFFFF
    with src_zip.open(info, "r") as source, dst_zip.open(new_info, "w", force_zip64=force_zip64) as dest:
        while True:
            chunk = source.read(COPY_CHUNK)
            if not chunk:
                break
            dest.write(chunk)


def _write_replacement_zip_entry(dst_zip: zipfile.ZipFile, template: zipfile.ZipInfo, data: bytes) -> None:
    new_info = zipfile.ZipInfo(template.filename, date_time=template.date_time)
    new_info.compress_type = zipfile.ZIP_STORED
    new_info.external_attr = template.external_attr
    new_info.internal_attr = template.internal_attr
    new_info.create_system = template.create_system
    with dst_zip.open(new_info, "w", force_zip64=len(data) > 0x7FFFFFFF) as dest:
        dest.write(data)


def prepare_restore_workspace(
    source_ipsw: str | os.PathLike,
    model: str,
    workdir: str | os.PathLike,
    log: Callable[[str], None] | None = None,
    progress: Callable[[int], None] | None = None,
) -> PreparedRestore:
    """Extract SEP/baseband, patch iBSS/iBEC and build downgrade.ipsw."""
    log = log or (lambda _msg: None)
    progress = progress or (lambda _pct: None)
    workdir = Path(workdir)
    source_ipsw = Path(source_ipsw)
    target = catalog.target_for(model)
    if target is None:
        raise IpswError(f"{model} is not a supported OTA downgrade target.")

    meta = validate_ipsw_for_model(source_ipsw, model)
    source_size = meta.size
    free = shutil.disk_usage(workdir.parent if workdir.parent.exists() else workdir).free
    if free < source_size + 300 * 1024 * 1024:
        raise IpswError(
            f"Not enough free disk space in {workdir.parent}: need about "
            f"{(source_size + 300 * 1024 * 1024) / (1024 ** 3):.1f} GB, {free / (1024 ** 3):.1f} GB available."
        )

    manifest_resource = paths.manifests_dir() / target.manifest_name
    if not manifest_resource.is_file():
        raise IpswError(f"Bundled OTA manifest is missing: {manifest_resource}")

    _reset_workdir(workdir)
    progress(1)
    log(f"IPSW verified: iOS {meta.version} ({meta.build}) for {', '.join(meta.supported_models)}")

    try:
        with zipfile.ZipFile(source_ipsw) as archive:
            names = set(archive.namelist())
            required = [target.ibss_entry, target.ibec_entry, f"Firmware/all_flash/{target.sep_file}"]
            baseband_entry = target.baseband_entry if target.baseband else None
            if baseband_entry:
                required.append(baseband_entry)
            missing = [name for name in required if name not in names]
            if missing:
                raise IpswError("This IPSW is missing required restore files: " + ", ".join(missing))

            ibss_path = workdir / "iBSS.patched.im4p"
            ibec_path = workdir / "iBEC.patched.im4p"
            sep_path = workdir / "sep.im4p"
            baseband_path = workdir / "baseband.bbfw" if target.baseband else None
            manifest_path = workdir / "BuildManifest.plist"
            custom_path = workdir / "downgrade.ipsw"
            partial_path = workdir / "downgrade.ipsw.part"

            # Patch iBSS and iBEC.
            patches_dir = paths.patches_dir()
            for entry, patch_name, output_path, label in (
                (target.ibss_entry, target.ibss_patch_name, ibss_path, "iBSS"),
                (target.ibec_entry, target.ibec_patch_name, ibec_path, "iBEC"),
            ):
                patch_path = patches_dir / patch_name
                if not patch_path.is_file():
                    raise IpswError(f"Bundled {label} patch is missing: {patch_path}")
                original = archive.read(entry)
                patched = bspatch.apply_patch(original, patch_path.read_bytes())
                output_path.write_bytes(patched)
                log(f"Patched {label}: {len(original):,} -> {len(patched):,} bytes")

            progress(5)

            # Extract SEP and, when present, baseband.
            sep_path.write_bytes(archive.read(f"Firmware/all_flash/{target.sep_file}"))
            log(f"Extracted SEP firmware: {target.sep_file}")
            if baseband_path is not None:
                baseband_path.write_bytes(archive.read(baseband_entry))
                log(f"Extracted baseband: {Path(baseband_entry).name}")

            # Copy the OTA-compatible BuildManifest.
            shutil.copyfile(manifest_resource, manifest_path)
            progress(8)

            # Rebuild the IPSW with patched bootloaders, streaming all other entries.
            ibss_bytes = ibss_path.read_bytes()
            ibec_bytes = ibec_path.read_bytes()
            replacements = {target.ibss_entry: ibss_bytes, target.ibec_entry: ibec_bytes}
            infos = [info for info in archive.infolist() if not info.is_dir()]
            total_bytes = sum(max(info.file_size, 1) for info in infos)
            copied_bytes = 0
            last_pct = -1
            with zipfile.ZipFile(partial_path, "w", allowZip64=True) as dst:
                for info in infos:
                    if info.filename in replacements:
                        _write_replacement_zip_entry(dst, info, replacements[info.filename])
                    else:
                        _copy_zip_entry(archive, dst, info)
                    copied_bytes += max(info.file_size, 1)
                    pct = 8 + int(min(1.0, copied_bytes / total_bytes) * 90)
                    if pct != last_pct and (pct - last_pct >= 2 or pct >= 98):
                        progress(pct)
                        last_pct = pct
            os.replace(partial_path, custom_path)
            progress(99)

            # Fast sanity check of the rebuilt archive.
            with zipfile.ZipFile(custom_path) as check:
                if check.read(target.ibss_entry) != ibss_bytes:
                    raise IpswError("Rebuilt IPSW verification failed for iBSS.")
                if check.read(target.ibec_entry) != ibec_bytes:
                    raise IpswError("Rebuilt IPSW verification failed for iBEC.")

            prepared = PreparedRestore(
                workdir=workdir,
                target=target,
                source_ipsw=source_ipsw,
                patched_ipsw=custom_path,
                manifest_path=manifest_path,
                ibss_patched=ibss_path,
                ibec_patched=ibec_path,
                sep_im4p=sep_path,
                baseband_bbfw=baseband_path,
                ibss_size=len(ibss_bytes),
                ibec_size=len(ibec_bytes),
            )
            log(f"Custom restore IPSW ready: {custom_path.name} ({custom_path.stat().st_size / (1024 ** 3):.2f} GB)")
            progress(100)
            return prepared
    except IpswError:
        raise
    except Exception as exc:
        raise IpswError(f"Failed while preparing restore files: {exc}") from exc


def clean_workdir(workdir: str | os.PathLike) -> None:
    shutil.rmtree(Path(workdir), ignore_errors=True)
