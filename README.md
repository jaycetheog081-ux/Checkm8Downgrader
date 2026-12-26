# Checkm8 Downgrader

**Windows downgrader for checkm8 A7–A10 devices.**

A native Windows desktop app (Tkinter + PyInstaller single `.exe`) that brings checkm8 exploit tooling, OTA downgrading and SHSH2 restore into one place. It ships with the tools it needs: `checkm8` (vendored Windows/Python 3 port), `irecovery`, `tsschecker`, `futurerestore`, the A7 10.3.3 bootloader patches and 10.3.3 OTA manifests.

> **Status:** early `v1.0.0` release. OTA downgrade for A7 is implemented end to end. SHSH2 restore is implemented through futurerestore. Tethered downgrade is **not** implemented yet (see the support matrix). Use at your own risk — a restore erases the device.

---

## What works (support matrix)

| Mode | Devices | Targets | Status |
|---|---|---|---|
| **OTA Downgrade** | A7: iPhone 5s (`iPhone6,1/6,2`), iPad Air (`iPad4,1/4,2/4,3`), iPad mini 2 (`iPad4,4/4,5`, **not** `iPad4,6`) | iOS **10.3.3 (14G60)** while Apple still signs its OTA | ✅ Working end to end |
| **SHSH2 Restore** | A7–A10 (see list below) | Firmware for which you have a matching `.shsh2` APTicket | ✅ Working via futurerestore (see notes) |
| **Tethered Downgrade** | A7–A10 | Arbitrary unsigned firmware | ❌ Not implemented |
| OTA Downgrade | A6/A6X (32-bit) | iOS 8.4.1 / 6.1.3 | ❌ Different 32-bit custom-IPSW/kDFU path, not bundled |
| OTA Downgrade | A8–A11 | — | ❌ Apple no longer signs an older OTA; only current/latest firmware is signed |
| OTA Downgrade | A5/A5X | iOS 8.4.1 / 6.1.3 | ❌ Needs an external USB host (checkm8-a5) |

### OTA Downgrade (A7 → iOS 10.3.3)

1. Detects the DFU device and identifies its exact model from `CPID`/`BDID`.
2. Checks live whether Apple is still signing the 10.3.3 OTA for that model (via ipsw.me).
3. Downloads the 10.3.3 restore IPSW from Apple's CDN, or lets you pick an existing one.
4. Verifies the IPSW, appends the right model manifest, applies the BSDIFF40 patches to iBSS and iBEC, extracts SEP + baseband and rebuilds `downgrade.ipsw`.
5. Runs checkm8 in an isolated worker process, applies the A7 SecureROM signature-check patches, and uploads patched iBSS over libusb.
6. Uploads patched iBEC with `irecovery`, reads the live ApNonce, requests a fresh OTA APTicket with `tsschecker` for that nonce, and restores with `futurerestore`.

### SHSH2 Restore (A7–A10)

Open **SHSH2 Restore · A7–A10** in the app, choose a `.shsh2` blob, the matching target IPSW, the model and (optionally) custom SEP/baseband files. The app prepares the inputs and runs `futurerestore` with your blob.

Important requirements for this mode:

- The device must be in **Recovery mode** (not pwned DFU / WinUSB). This mode does not run checkm8 or set the boot nonce.
- The device's **live ApNonce must match the blob** (set the generator from the blob before restoring; for example, on a jailbroken device with `nvram com.apple.System.boot-nonce=<generator>`).
- The bundled Windows `futurerestore` is **v245** (the newest prebuilt Windows release). It handles the iOS versions of its era (roughly iOS 10–12). For much newer blobs/downgrades you will need a newer Windows `futurerestore` build placed at `tools/windows/futurerestore.exe` in a source build.
- SEP/baseband compatibility still applies. By default the app extracts SEP/baseband from the target IPSW. If you need a signed SEP/baseband from a different version (for example with blobs), use the custom SEP/baseband pickers.

Supported SHSH2 models: iPhone 5s, iPad Air, iPad mini 2/3, iPhone 6/6 Plus, iPad mini 4, iPad Air 2, iPod touch 6, iPhone 6s/6s Plus, iPhone SE (1st gen), iPad Pro (9.7" and 12.9" 1st gen), iPad (5th gen), iPhone 7/7 Plus, iPad (6th/7th gen), iPod touch 7, iPad Pro 12.9" 2nd gen and iPad Pro 10.5".

### Tethered Downgrade and A7 iOS 13 + hardbird

The app includes a **Tethered · A7–A10** screen that explains the current limitation. There is no reliable general-purpose checkm8 tethered boot chain for arbitrary A7–A10 firmware bundled here, so this release does not pretend to offer one. For A7–A10 the practical blob-based/OTA routes are above. If you are researching tethered boot, look at the pongoOS/checkm8 ecosystem and Legacy-iOS-Kit’s device-specific guides.

**hardbird research (not a working iOS 13 port):** `research/hardbird_attack/` contains the MIT-licensed `cxdxn1/hardbird_attack` A7 PongoOS module and `docs/A7_IOS13_HARDBIRD.md` explains what it does and why it is not wired into the app. In short: hardbird gives TZ/SEP read-write inside PongoOS after checkm8; it is a primitive, not an iOS 13 installer/boot chain. No functional A7 iOS 13 port is claimed or included.

---

## Download / install (Windows)

1. Go to **Releases** and download `Checkm8Downgrader-windows-x64.zip` from the latest `ci-*` prerelease.
2. Unzip it anywhere and run `Checkm8Downgrader.exe`.
3. SmartScreen may warn because the executable is unsigned — choose *More info → Run anyway* if you trust the build.

No Python install is needed for the release ZIP; everything is in the single executable. Windows 10/11 x64 is required.

### One-time USB driver setup (read this!)

Open **Setup Guide** in the app for the illustrated checklist. In short:

1. **Back up** the device first — the restore erases it. Free at least **6 GB** of disk space. Use a data-capable USB cable directly on the PC (no hub, no VM).
2. Install **iTunes** or the **Apple Devices** app from Microsoft Store once, so Windows has Apple's **Recovery mode driver** (used by `irecovery` and `futurerestore`). Do not replace the recovery driver with Zadig.
3. Install **WinUSB** or **libusbK** for **DFU mode** (`Apple Mobile Device (DFU Mode)`, USB ID `05AC:1227`) with [Zadig](https://zadig.akeo.ie/) (`Options → List All Devices`). This is what checkm8/libusb needs. `libusbK` often improves checkm8 reliability.
4. Put the device in **DFU mode** (iPhone 5s / iPad Air / mini 2: hold **Power + Home** for 10 s, release Power, keep holding Home ~10 s until the screen stays black).
5. Wait for the Device card to show **CONNECTED** and the signing check to turn green, then download/select the IPSW and click **Start Downgrade**.

Troubleshooting:

- **No device / wrong driver:** the Activity Log now includes a Windows PnP check next to the libusb result. `Windows PnP sees ... DFU 05AC:1227` with no libusb device means the driver is still Apple's driver — repeat the Zadig step. `Recovery` or `Normal` means the device is not in DFU mode. If PnP sees no Apple USB device, try another cable/port (prefer USB 2.0, no hub or VM). Close iTunes and other phone tools.
- **checkm8 fails:** unplug, re-enter DFU, retry. The app retries 8 times per run.
- **ApNonce / iBEC step fails:** install Apple Mobile Device Support (iTunes/Apple Devices), reconnect and retry.
- **Signing check fails:** Apple has stopped signing the 10.3.3 OTA (or ipsw.me is unreachable). OTA downgrade cannot bypass signing; use SHSH2 restore if you have blobs.

---

## Build from source

Requirements: Windows 10/11 x64, Python 3.10+ (3.12 recommended), and MSYS2 UCRT64 for `irecovery.exe`.

```powershell
git clone https://github.com/jaycetheog081-ux/Checkm8Downgrader.git
cd Checkm8Downgrader
py -3 -m pip install -r requirements-build.txt
# In an MSYS2 UCRT64 shell:
#   pacman -S --noconfirm mingw-w64-ucrt-x86_64-libirecovery
#   bash scripts/copy_irecovery_msys2.sh
python scripts/fetch_tools.py       # pinned tsschecker + futurerestore
python -m unittest discover -s tests -v
pyinstaller --noconfirm --clean Checkm8Downgrader.spec
```

The build workflow in `.github/workflows/build.yml` does all of this on `windows-latest`, runs the tests, smoke-tests the executable and publishes a prerelease with the ZIP automatically.

Run from source without building:

```powershell
python -m pip install -r requirements.txt
python run.py
```

(For source runs, put `irecovery.exe`, `tsschecker.exe` and `futurerestore.exe` + DLLs in `tools/windows/`.)

---

## Repository layout

```
app/
  main.py, ui.py          Tkinter GUI and mode screens
  worker.py               isolated checkm8 / rmsigchks / iBSS libusb worker
  workflow.py             OTA downgrade orchestrator
  shsh_restore.py         SHSH2 + futurerestore path
  ipsw.py, bspatch.py     IPSW validation, BSDIFF40 patching, downgrade.ipsw build
  devices.py, catalog.py  DFU identification and A7-A10 model/target tables
  network.py              ipsw.me signing check + IPSW download
  usb_dfu.py              DFU upload handshake over libusb (bridges to Apple recovery driver)
  rmsigchks.py            A7 SecureROM signature-check patches
  plist_xml.py            dependency-free XML plist parser
resources/
  manifests/              iOS 10.3.3 OTA BuildManifests (A7 models)
  patches/1033/           BSDIFF40 iBSS/iBEC patches
vendor/wipwndfu/          vendored GPL-3.0 Windows/Python 3 checkm8 port
scripts/                  tool download + MSYS2 irecovery collector
tests/                    unittest suite (37 tests, real-IPSW integration test via env var)
tools/windows/            populated at build time with pinned binaries
```

Tests:

```bash
python -m unittest discover -s tests -v
# optional real-IPSW integration test:
CHECKM8OTA_TEST_IPSW=/path/to/iPhone_4.0_64bit_10.3.3_14G60_Restore.ipsw python -m unittest tests.test_ipsw -v
```

---

## Technical notes

- **Why a hybrid USB path?** The vendored checkm8 port needs libusb (WinUSB/libusbK) for DFU mode. `irecovery`/`futurerestore` on Windows use Apple's native USB driver in recovery mode. After checkm8 and the SecureROM patches, the app uploads patched iBSS directly over libusb using the same DFU suffix/CRC handshake as libirecovery. The device then re-enumerates in recovery mode under Apple's driver, where `irecovery` uploads iBEC and `tsschecker`/`futurerestore` take over.
- **Signing check:** OTA signing is checked live against ipsw.me; `tsschecker` still requests a fresh ticket for the device's live ApNonce, so a stale check cannot fake a usable ticket.
- **No Secret Leakage:** ECID and ApNonce are shown for troubleshooting; nothing is uploaded anywhere except Apple's TSS server and ipsw.me / Apple CDN requests.

## Credits

Built on the work of the iOS downgrade community:

- **axi0mX** — checkm8 / ipwndfu; **wipwndfu contributors** — Windows/Python 3 port (GPL-3.0)
- **Linus Henze** — rmsigchks SecureROM signature-check patches
- **LukeZGD / Legacy-iOS-Kit** — 10.3.3 bootloader patches, OTA manifests and restore-flow research (GPL-3.0)
- **tihmstar** — tsschecker, futurerestore; **s0uthwest**, **DanTheMann15** — Windows builds
- **libimobiledevice / libirecovery** — `irecovery` (LGPL-2.1)
- **MatthewPierson / Vieux & 1033-OTA-Downgrader** — A7 10.3.3 downgrade-flow references

Checkm8 Downgrader is licensed under **GPL-3.0-only**. It is not affiliated with Apple. iPhone, iPad and iOS are trademarks of Apple Inc.
