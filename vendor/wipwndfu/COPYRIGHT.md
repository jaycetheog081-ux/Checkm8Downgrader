# Copyright and licensing

This project is free software: you can redistribute it and/or modify it under
the terms of the GNU General Public License as published by the Free Software
Foundation, **version 3 of the License only**
(SPDX-License-Identifier: `GPL-3.0-only`). See [LICENSE](LICENSE).

## Original work

* **ipwndfu** — Copyright (C) 2017-2019 axi0mX and contributors.
  <https://github.com/axi0mX/ipwndfu>
* Exploit credits (kept in source files): geohot (limera1n), posixninja and
  pod2g (SHAtter), chronic/CPICH/ius/MuscleNerd/Planetbeing/pod2g/posixninja
  (24Kpwn), pod2g (steaks4uce).

## Port

* Python 3 / Windows port, Windows USB layer, packaging, tests and documentation —
  Copyright (C) 2026 wipwndfu contributors.

## Third-party components

| Component | License | Location / usage |
|---|---|---|
| pyusb | BSD-3-Clause | imported as `usb`; install via `requirements.txt` |
| libusb 1.0 (in `libusb-package`) | LGPL-2.1-or-later | bundled DLL loaded by `winusb.py` |
| libusb-package | Apache-2.0 | ships the libusb DLL as a Python wheel |
| cryptography | Apache-2.0 OR BSD-3-Clause | AES-CBC in `utilities.py` |
| python-libusb1 (historical vendored copy) | BSD-3-Clause | `usb/LICENSE` was retained upstream; the Python 2 copy was removed from this port in favour of pyusb 1.3 |
| Homebrew libusb bottles | see upstream `libusbfinder/` | kept for optional macOS support, not used on Windows |

All binary shellcode in `bin/` and assembly sources in `src/` are unchanged from
upstream ipwndfu.
