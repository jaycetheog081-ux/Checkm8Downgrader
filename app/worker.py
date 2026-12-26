"""Isolated USB worker process.

The USB exploit is run in a short-lived child process so libusb/checkm8
failures cannot crash the GUI.  The child writes its console output to a log
file (so it also works from a windowed PyInstaller executable without a
console) and writes a JSON result file when it finishes.
"""

from __future__ import annotations

import argparse
import json
import sys
import traceback
from pathlib import Path

from . import paths


class WorkerError(RuntimeError):
    pass


class _LogSink:
    def __init__(self, log_file: str | None):
        self._handle = None
        if log_file:
            path = Path(log_file)
            path.parent.mkdir(parents=True, exist_ok=True)
            self._handle = open(path, "a", encoding="utf-8", errors="replace", buffering=1)
        self.encoding = "utf-8"

    def write(self, text: str) -> int:
        if not text:
            return 0
        if self._handle is not None:
            self._handle.write(text)
            self._handle.flush()
        return len(text)

    def flush(self) -> None:
        if self._handle is not None:
            self._handle.flush()

    def isatty(self) -> bool:
        return False

    def close(self) -> None:
        if self._handle is not None:
            try:
                self._handle.close()
            except Exception:
                pass


def _write_result(result_file: str | None, ok: bool, error: str | None = None, stage: str = "worker") -> None:
    if not result_file:
        return
    path = Path(result_file)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"ok": ok, "error": error, "stage": stage}
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload), encoding="utf-8")
    tmp.replace(path)


def _log(message: str) -> None:
    print(message, flush=True)


def _run_exploit(ibss: str | None, retries: int) -> None:
    paths.ensure_vendor_path()
    import checkm8  # type: ignore
    import dfu  # type: ignore

    from . import rmsigchks, usb_dfu

    _log("Starting checkm8 exploit...")
    ok = checkm8.exploit(retries=max(1, retries))
    if not ok:
        raise WorkerError(
            "checkm8 exploit failed. Unplug the device, put it back into DFU mode and try again. "
            "A direct USB 2.0 port and the libusbK driver usually improve reliability."
        )
    _log("checkm8 succeeded: device is in pwned DFU mode.")

    rmsigchks.apply_a7_patches(_log)

    if ibss:
        _log("Uploading patched iBSS over libusb...")
        device = dfu.acquire_device()
        try:
            sent = usb_dfu.send_dfu_image(device, ibss)
        finally:
            try:
                dfu.release_device(device)
            except Exception:
                pass
        _log(f"Patched iBSS sent ({sent:,} bytes). Device should now re-enumerate in recovery mode.")


def worker_main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="Checkm8OTA --worker")
    parser.add_argument("--log-file", default=None)
    parser.add_argument("--result-file", default=None)
    sub = parser.add_subparsers(dest="command", required=True)
    exploit = sub.add_parser("exploit")
    exploit.add_argument("--ibss", default=None)
    exploit.add_argument("--retries", type=int, default=8)
    args = parser.parse_args(argv)

    sink = _LogSink(args.log_file)
    original_stdout, original_stderr = sys.stdout, sys.stderr
    sys.stdout = sink  # type: ignore[assignment]
    sys.stderr = sink  # type: ignore[assignment]
    stage = args.command
    error: str | None = None
    ok = False
    try:
        if args.command == "exploit":
            _run_exploit(args.ibss, args.retries)
            ok = True
        else:
            raise WorkerError(f"Unknown worker command: {args.command}")
    except WorkerError as exc:
        error = str(exc)
        _log(f"ERROR: {error}")
    except SystemExit as exc:
        code = exc.code
        error = str(code) if code not in (None, 0) else "USB operation exited unexpectedly."
        _log(f"ERROR: {error}")
    except BaseException as exc:  # keep the result file even on hard failures
        error = f"{type(exc).__name__}: {exc}"
        _log("ERROR: " + error)
        traceback.print_exc()
    finally:
        _write_result(args.result_file, ok, error, stage)
        try:
            sink.flush()
        except Exception:
            pass
        sys.stdout, sys.stderr = original_stdout, original_stderr
        sink.close()
    return 0 if ok else 1
