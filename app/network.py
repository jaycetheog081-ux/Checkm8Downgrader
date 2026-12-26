"""Online catalog lookups (ipsw.me) and IPSW download."""

from __future__ import annotations

import json
import os
import shutil
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .catalog import TARGET_BUILD, TARGET_VERSION, ota_entry_is_target
from .version import APP_VERSION

API_BASE = "https://api.ipsw.me/v4"
USER_AGENT = f"Checkm8OTA/{APP_VERSION} (+https://github.com/jaycetheog081-ux/Checkm8OTA)"


class NetworkError(RuntimeError):
    pass


@dataclass(frozen=True)
class IpswInfo:
    model: str
    version: str
    build: str
    url: str
    size: int | None


@dataclass(frozen=True)
class SigningStatus:
    state: str  # "signed", "unsigned", "unknown"
    detail: str

    @property
    def is_signed(self) -> bool:
        return self.state == "signed"


def _get_json(url: str, timeout: float = 20.0):
    request = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        raise NetworkError(f"Could not contact {url}: {exc}") from exc


def fetch_ipsw_info(model: str, version: str = TARGET_VERSION, build: str = TARGET_BUILD) -> IpswInfo:
    data = _get_json(f"{API_BASE}/device/{urllib.parse.quote(model)}?type=ipsw")
    for entry in data.get("firmwares", []):
        if entry.get("version") == version and str(entry.get("buildid", "")).upper() == build.upper():
            url = entry.get("url") or ""
            if not url:
                raise NetworkError("ipsw.me returned a firmware entry without a download URL.")
            # Older Apple CDN entries are still served over HTTP only; HTTPS returns 404.
            return IpswInfo(
                model=model,
                version=version,
                build=build,
                url=url,
                size=int(entry["filesize"]) if entry.get("filesize") else None,
            )
    raise NetworkError(f"ipsw.me has no {version} ({build}) restore IPSW listed for {model}.")


def check_ota_signing(model: str) -> SigningStatus:
    try:
        data = _get_json(f"{API_BASE}/device/{urllib.parse.quote(model)}?type=ota")
    except NetworkError as exc:
        return SigningStatus("unknown", f"Signing status unavailable: {exc}")
    for entry in data.get("firmwares", []):
        if ota_entry_is_target(str(entry.get("version", "")), str(entry.get("buildid", "")), bool(entry.get("signed"))):
            return SigningStatus(
                "signed",
                f"Apple is signing OTA {entry.get('version')} ({entry.get('buildid')}) for {model}.",
            )
    return SigningStatus(
        "unsigned",
        f"Apple is not signing any {TARGET_VERSION} OTA for {model} right now.",
    )


def _filter_progress_text(text: str) -> str:
    text = text.replace("\r", " ").replace("\n", " ")
    text = " ".join(text.split())
    if len(text) > 119:
        text = text[:116] + "..."
    return text


@dataclass(frozen=True)
class DownloadResult:
    path: Path
    size: int
    skipped: bool = False


def download_file(
    url: str,
    destination: Path,
    progress: Callable[[int, int], None] | None = None,
    cancel_event: threading.Event | None = None,
    expected_size: int | None = None,
    timeout: float = 30.0,
) -> DownloadResult:
    """Stream an IPSW to disk atomically, reusing a complete existing download."""
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists() and destination.stat().st_size > 0:
        existing = destination.stat().st_size
        if expected_size is None or existing == expected_size or existing > 100_000_000:
            if progress:
                progress(existing, existing)
            return DownloadResult(destination, existing, skipped=True)

    partial = destination.with_suffix(destination.suffix + ".part")
    if partial.exists():
        partial.unlink()

    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response, open(partial, "wb") as out:
            total = int(response.headers.get("Content-Length") or expected_size or 0)
            done = 0
            last_report = 0.0
            while True:
                if cancel_event is not None and cancel_event.is_set():
                    raise NetworkError("Download cancelled.")
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                out.write(chunk)
                done += len(chunk)
                now = time.monotonic()
                if progress and (now - last_report > 0.25 or (total and done >= total)):
                    progress(done, total)
                    last_report = now
            out.flush()
            os.fsync(out.fileno())
    except Exception as exc:
        try:
            partial.unlink()
        except OSError:
            pass
        if isinstance(exc, NetworkError):
            raise
        raise NetworkError(f"Download failed: {exc}") from exc

    if expected_size and partial.stat().st_size != expected_size:
        actual = partial.stat().st_size
        partial.unlink(missing_ok=True)
        raise NetworkError(f"Downloaded size mismatch: expected {expected_size:,} bytes, received {actual:,} bytes.")
    shutil.move(str(partial), str(destination))
    if progress:
        size = destination.stat().st_size
        progress(size, size)
    return DownloadResult(destination, destination.stat().st_size, skipped=False)
