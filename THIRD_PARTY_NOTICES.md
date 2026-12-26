# Third-party notices

Checkm8 Downgrader is licensed under GPL-3.0-only. It bundles or downloads the
following third-party components:

| Component | License | Source | Usage |
|---|---|---|---|
| wipwndfu (tonhappyguy fork of axi0mX/ipwndfu) | GPL-3.0-only | https://github.com/tonhappyguy/wipwndfu | Vendored checkm8 exploit, DFU/libusb helpers, usbexec, shellcode binaries (`vendor/wipwndfu/`) |
| Legacy-iOS-Kit | GPL-3.0-only | https://github.com/LukeZGD/Legacy-iOS-Kit | iOS 10.3.3 OTA BuildManifests and BSDIFF40 iBSS/iBEC patches (`resources/`, `licenses/Legacy-iOS-Kit-GPL-3.0.txt`) |
| rmsigchks.py (Linus Henze) via Vieux | as published in Vieux | https://github.com/MatthewPierson/Vieux | A7 SecureROM signature-check patch constants ported to Python 3 (`app/rmsigchks.py`) |
| futurerestore | LGPL-3.0 | https://github.com/s0uthwest/futurerestore/releases/tag/245 | Windows x64 `futurerestore.exe` v245, downloaded unmodified at build time |
| tsschecker | LGPL-3.0 | https://github.com/DanTheMann15/tsschecker/releases/tag/1.3.376.0 | Windows x64 `tsschecker.exe` v1.3.376.0, downloaded unmodified at build time |
| libirecovery | LGPL-2.1-or-later | https://github.com/libimobiledevice/libirecovery / MSYS2 mingw-w64-ucrt-x86_64-libirecovery 1.4.0 | `irecovery.exe` + DLLs, copied unmodified from MSYS2 at build time |
| pyusb | BSD-3-Clause | https://github.com/pyusb/pyusb | Python USB access |
| libusb-package | Apache-2.0 (packaging), libusb LGPL-2.1-or-later | https://pypi.org/project/libusb-package/ | Bundled libusb-1.0 DLL loaded by pyusb |
| hardbird_attack (cxdxn1) | MIT | https://github.com/cxdxn1/hardbird_attack | Reference research sources under `research/hardbird_attack/` (not executed by the app) |
| Python / Tcl/Tk | PSF / Tcl/Tk license | https://www.python.org/ | Runtime bundled by PyInstaller |

The source code of this project is available in the same repository. The
third-party binaries listed above are unmodified redistributions; their source
is available at the linked projects. See the `licenses/` folder in the release
ZIP for the full GPL-3.0 texts shipped with the vendored components.
