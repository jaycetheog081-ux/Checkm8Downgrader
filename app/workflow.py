"""End-to-end A7 iOS 10.3.3 OTA downgrade workflow."""

from __future__ import annotations

import json
import os
import queue
import re
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import catalog, ipsw, paths
from .devices import DeviceInfo, DeviceIdentity

ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


class WorkflowError(RuntimeError):
    pass


@dataclass
class Callbacks:
    log: Callable[[str], None]
    step: Callable[[int, str], None]
    progress: Callable[[int], None]


def _strip_ansi(text: str) -> str:
    return ANSI_RE.sub("", text)


def _tool_env() -> dict[str, str]:
    env = os.environ.copy()
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env.setdefault("PYTHONUNBUFFERED", "1")
    return env


def _missing_tools() -> list[str]:
    missing = []
    for name in ("irecovery.exe", "tsschecker.exe", "futurerestore.exe"):
        if not paths.tool_path(name).is_file():
            missing.append(name)
    return missing


def _run_streaming(
    args: list[str],
    cwd: Path,
    log: Callable[[str], None],
    prefix: str = "",
    timeout: float | None = None,
) -> tuple[int, list[str]]:
    creation = paths.creation_no_window_flag()
    try:
        proc = subprocess.Popen(
            args,
            cwd=str(cwd),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            env=_tool_env(),
            creationflags=creation,
        )
    except OSError as exc:
        raise WorkflowError(f"Could not start {Path(args[0]).name}: {exc}") from exc

    line_queue: queue.Queue[str | None] = queue.Queue()

    def reader() -> None:
        try:
            assert proc.stdout is not None
            for line in iter(proc.stdout.readline, ""):
                line_queue.put(line)
        finally:
            line_queue.put(None)

    thread = threading.Thread(target=reader, daemon=True)
    thread.start()
    deadline = time.monotonic() + timeout if timeout else None
    lines: list[str] = []
    stream_done = False
    try:
        while True:
            try:
                item = line_queue.get(timeout=0.2)
            except queue.Empty:
                if proc.poll() is not None:
                    # Drain anything left and stop once the reader is finished.
                    if not thread.is_alive():
                        break
                if deadline and time.monotonic() > deadline:
                    proc.kill()
                    proc.wait(timeout=5)
                    raise WorkflowError(f"{Path(args[0]).name} timed out after {int(timeout)} seconds.")
                continue
            if item is None:
                stream_done = True
            else:
                cleaned = _strip_ansi(item.rstrip("\r\n")).replace("\r", " ").strip()
                if cleaned:
                    lines.append(cleaned)
                    log(f"{prefix}{cleaned}")
            if stream_done:
                break
        rc = proc.wait(timeout=10)
    finally:
        if proc.poll() is None:
            proc.kill()
            try:
                proc.wait(timeout=5)
            except Exception:
                pass
    return rc, lines


def _run_capture(args: list[str], cwd: Path | None = None, timeout: float = 30.0) -> tuple[int, str]:
    try:
        completed = subprocess.run(
            args,
            cwd=str(cwd) if cwd else None,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=_tool_env(),
            creationflags=paths.creation_no_window_flag(),
        )
        out = _strip_ansi(completed.stdout or "").replace("\r", "\n")
        return completed.returncode, out
    except subprocess.TimeoutExpired as exc:
        raise WorkflowError(f"{Path(args[0]).name} timed out.") from exc
    except OSError as exc:
        raise WorkflowError(f"Could not start {Path(args[0]).name}: {exc}") from exc


def _tail_worker_log(log_path: Path, state: dict, log: Callable[[str], None]) -> None:
    if not log_path.exists():
        return
    try:
        size = log_path.stat().st_size
    except OSError:
        return
    if size < state["offset"]:
        state["offset"] = 0
        state["buffer"] = b""
    if size == state["offset"]:
        return
    try:
        with open(log_path, "rb") as handle:
            handle.seek(state["offset"])
            data = handle.read()
            state["offset"] = handle.tell()
    except OSError:
        return
    buffer = state["buffer"] + data
    *complete, remainder = buffer.split(b"\n")
    state["buffer"] = remainder
    for raw in complete:
        text = raw.decode("utf-8", errors="replace").rstrip("\r")
        if text.strip():
            log(f"[worker] {text}")


def _flush_worker_remainder(log_path: Path, state: dict, log: Callable[[str], None]) -> None:
    _tail_worker_log(log_path, state, log)
    if state["buffer"]:
        text = state["buffer"].decode("utf-8", errors="replace").rstrip("\r\n")
        if text.strip():
            log(f"[worker] {text}")
        state["buffer"] = b""


def run_worker_process(
    worker_args: list[str],
    workdir: Path,
    log: Callable[[str], None],
    timeout: float = 300.0,
) -> dict:
    log_path = workdir / "worker.log"
    result_path = workdir / "worker-result.json"
    for path in (log_path, result_path):
        try:
            path.unlink()
        except OSError:
            pass
    cmd = paths.worker_command(["--log-file", str(log_path), "--result-file", str(result_path), *worker_args])
    try:
        proc = subprocess.Popen(
            cmd,
            cwd=str(workdir),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=_tool_env(),
            creationflags=paths.creation_no_window_flag(),
        )
    except OSError as exc:
        raise WorkflowError(f"Could not start the USB worker: {exc}") from exc

    state = {"offset": 0, "buffer": b""}
    deadline = time.monotonic() + timeout
    try:
        while proc.poll() is None:
            _tail_worker_log(log_path, state, log)
            if time.monotonic() > deadline:
                proc.kill()
                proc.wait(timeout=5)
                raise WorkflowError("The checkm8 worker timed out.")
            time.sleep(0.1)
    finally:
        if proc.poll() is None:
            proc.kill()
            try:
                proc.wait(timeout=5)
            except Exception:
                pass
    # Give Windows a moment to release the log file, then read the remainder.
    time.sleep(0.05)
    _flush_worker_remainder(log_path, state, log)

    result: dict = {}
    if result_path.exists():
        try:
            result = json.loads(result_path.read_text(encoding="utf-8"))
        except Exception:
            result = {}
    if proc.returncode != 0 or not result.get("ok"):
        error = result.get("error") or f"USB worker exited with code {proc.returncode}."
        raise WorkflowError(error)
    return result


def parse_irecovery_query(text: str) -> dict[str, str]:
    result: dict[str, str] = {}
    for line in text.replace("\r", "\n").splitlines():
        line = line.strip()
        if not line:
            continue
        if ":" in line:
            key, _, value = line.partition(":")
            key = key.strip().upper()
            value = value.strip()
            if key == "NONC" or key == "APNONCE":
                result["nonce"] = value.lower()
            elif key in ("MODE", "PRODUCT", "MODEL", "NAME", "ECID", "CPID", "BDID", "PWND"):
                result[key.lower()] = value
        elif line.startswith("ApNonce="):
            result["nonce"] = line.split("=", 1)[1].strip().lower()
    return result


def _nonce_valid(nonce: str) -> bool:
    if not nonce or nonce.upper() == "N/A":
        return False
    return bool(re.fullmatch(r"[0-9a-fA-F]{40}", nonce)) and set(nonce) != {"0"}


def _query_nonce(irecovery: Path, cwd: Path, log: Callable[[str], None], attempts: int = 8) -> str:
    last_error = ""
    for attempt in range(attempts):
        try:
            rc, out = _run_capture([str(irecovery), "-q"], cwd=cwd, timeout=15)
        except WorkflowError as exc:
            rc, out = 1, str(exc)
        if rc == 0:
            info = parse_irecovery_query(out)
            nonce = info.get("nonce", "")
            if _nonce_valid(nonce):
                return nonce.lower()
            last_error = "irecovery did not report a valid ApNonce"
        else:
            last_error = out.strip().splitlines()[-1] if out.strip() else f"irecovery exited with code {rc}"
        if attempt + 1 < attempts:
            time.sleep(2.0)
    raise WorkflowError(f"Could not read the live ApNonce from recovery mode: {last_error}")


def _send_ibec_and_get_nonce(irecovery: Path, ibec_path: Path, workdir: Path, log: Callable[[str], None]) -> str:
    last_detail = ""
    for attempt in range(1, 7):
        log(f"Sending patched iBEC to recovery mode (attempt {attempt}/6)...")
        rc, out = _run_capture([str(irecovery), "-f", str(ibec_path)], cwd=workdir, timeout=120)
        if rc != 0:
            last_detail = out.strip().splitlines()[-1] if out.strip() else f"exit code {rc}"
            log(f"iBEC upload could not connect yet: {last_detail}")
        else:
            time.sleep(2.5)
            try:
                nonce = _query_nonce(irecovery, workdir, log, attempts=5)
                log(f"Live ApNonce: {nonce}")
                return nonce
            except WorkflowError as exc:
                last_detail = str(exc)
                log(f"Recovery mode is not ready yet: {last_detail}")
        time.sleep(2.0)
    raise WorkflowError(
        "Could not enter pwned recovery mode and read the ApNonce. "
        "Make sure Apple Mobile Device Support (iTunes or the Apple Devices app) is installed so Windows has the "
        "recovery-mode driver, then reboot the device back into DFU mode and retry. "
        f"Last error: {last_detail}"
    )


def tsschecker_command(
    tsschecker: Path,
    target: catalog.Target,
    device: DeviceInfo,
    manifest_path: Path,
    nonce: str,
) -> list[str]:
    if not device.ecid_hex:
        raise WorkflowError("The device ECID is missing; cannot request SHSH blobs.")
    args = [
        str(tsschecker),
        "-d", target.model,
        "-i", target.version,
        "-o",
        "-m", str(manifest_path),
        "-e", f"0x{device.ecid_hex}",
        "--apnonce", nonce,
    ]
    if target.boardconfig:
        args += ["--boardconfig", target.boardconfig]
    args += ["-s"]
    return args


def futurerestore_command(
    futurerestore: Path,
    target: catalog.Target,
    prepared: ipsw.PreparedRestore,
    shsh_path: Path,
) -> list[str]:
    args = [
        str(futurerestore),
        "-t", str(shsh_path),
        "-s", str(prepared.sep_im4p),
        "-m", str(prepared.manifest_path),
    ]
    if target.baseband:
        if prepared.baseband_bbfw is None:
            raise WorkflowError("Cellular model requires a baseband, but none was extracted.")
        args += ["-b", str(prepared.baseband_bbfw), "-p", str(prepared.manifest_path)]
    else:
        args += ["--no-baseband"]
    args.append(str(prepared.patched_ipsw))
    return args


def _request_shsh(
    tsschecker: Path,
    target: catalog.Target,
    device: DeviceInfo,
    manifest_path: Path,
    nonce: str,
    workdir: Path,
    log: Callable[[str], None],
) -> Path:
    shsh_dir = workdir / "shsh"
    if shsh_dir.exists():
        shutil.rmtree(shsh_dir)
    shsh_dir.mkdir(parents=True)
    cmd = tsschecker_command(tsschecker, target, device, manifest_path, nonce)
    log("Requesting 10.3.3 OTA SHSH blobs from Apple TSS...")
    rc, lines = _run_streaming(cmd, shsh_dir, log, prefix="[tsschecker] ", timeout=240)
    blobs = sorted(
        [p for p in shsh_dir.iterdir() if p.is_file() and p.suffix.lower() in (".shsh2", ".shsh")],
        key=lambda p: p.stat().st_mtime,
    )
    if rc != 0 or not blobs:
        # Some tsschecker versions save next to the manifest; check there too.
        extra = sorted(
            [p for p in manifest_path.parent.iterdir() if p.is_file() and p.suffix.lower() in (".shsh2", ".shsh")],
            key=lambda p: p.stat().st_mtime,
        )
        if extra:
            blobs = extra
    if rc != 0 or not blobs:
        tail = " | ".join(lines[-4:]) if lines else "no output"
        raise WorkflowError(
            "tsschecker could not save an SHSH blob. Apple may have stopped signing 10.3.3 OTA, or the live "
            f"ApNonce was rejected. Last output: {tail}"
        )
    chosen = blobs[-1]
    if chosen.stat().st_size < 200:
        raise WorkflowError("tsschecker produced an unexpectedly small SHSH file.")
    destination = shsh_dir / "apnonce.shsh2"
    if chosen.resolve() != destination.resolve():
        shutil.copyfile(chosen, destination)
    log(f"SHSH blob saved: {destination.name} ({destination.stat().st_size:,} bytes)")
    return destination


def run_workflow(
    device: DeviceInfo,
    identity: DeviceIdentity,
    ipsw_path: str | os.PathLike,
    callbacks: Callbacks,
) -> Path:
    """Run the complete OTA downgrade. Raises WorkflowError on failure."""
    if not identity.supported:
        raise WorkflowError(identity.reason or "Unsupported device.")
    target = catalog.target_for(identity.model)
    if target is None:
        raise WorkflowError(f"No OTA target is configured for {identity.model}.")
    if not device.ecid_hex:
        raise WorkflowError("The device ECID could not be read from its DFU serial number.")

    missing = _missing_tools()
    if missing:
        raise WorkflowError(
            "Bundled restore tools are missing: " + ", ".join(missing) + ". "
            "Use the official release ZIP (not just the source tree) or run scripts/fetch_tools.py."
        )

    workdir = paths.work_dir()
    callbacks.step(0, "done")
    callbacks.progress(0)

    # 1. Inspect IPSW, patch iBSS/iBEC, extract SEP/baseband and build downgrade.ipsw.
    callbacks.step(1, "active")
    prepared = ipsw.prepare_restore_workspace(
        ipsw_path,
        identity.model,
        workdir,
        log=callbacks.log,
        progress=lambda pct: callbacks.progress(int(pct * 0.30)),
    )
    callbacks.step(1, "done")
    callbacks.progress(30)

    # 2. checkm8 + SecureROM signature patches + patched iBSS upload.
    callbacks.step(2, "active")
    callbacks.log("Launching checkm8 worker. Keep the device connected in DFU mode...")
    run_worker_process(
        ["exploit", "--ibss", str(prepared.ibss_patched), "--retries", "8"],
        workdir,
        callbacks.log,
        timeout=360,
    )
    callbacks.step(2, "done")
    callbacks.progress(45)

    # 3. iBEC upload via native recovery driver + live ApNonce.
    callbacks.step(3, "active")
    irecovery = paths.tool_path("irecovery.exe")
    nonce = _send_ibec_and_get_nonce(irecovery, prepared.ibec_patched, workdir, callbacks.log)
    callbacks.step(3, "done")
    callbacks.progress(55)

    # 4. SHSH2 for the live ApNonce.
    callbacks.step(4, "active")
    tsschecker = paths.tool_path("tsschecker.exe")
    shsh_path = _request_shsh(tsschecker, target, device, prepared.manifest_path, nonce, workdir, callbacks.log)
    callbacks.step(4, "done")
    callbacks.progress(65)

    # 5. futurerestore.
    callbacks.step(5, "active")
    futurerestore = paths.tool_path("futurerestore.exe")
    cmd = futurerestore_command(futurerestore, target, prepared, shsh_path)
    callbacks.log("Starting restore with futurerestore. Do not disconnect the device!")
    callbacks.log("Restoring " + " ".join(Path(cmd[0]).name if i == 0 else c for i, c in enumerate(cmd)))
    rc, lines = _run_streaming(cmd, workdir, callbacks.log, prefix="[futurerestore] ", timeout=1800)
    if rc != 0:
        tail = " | ".join(lines[-5:]) if lines else "no output"
        raise WorkflowError(f"futurerestore failed with exit code {rc}. Last output: {tail}")
    callbacks.step(5, "done")
    callbacks.progress(100)
    callbacks.log("Restore finished successfully. The device will reboot; first boot can take several minutes.")
    return prepared.patched_ipsw
