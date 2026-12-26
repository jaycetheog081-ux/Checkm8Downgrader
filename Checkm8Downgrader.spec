# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path

from PyInstaller.utils.hooks import collect_all

ROOT = Path(SPECPATH).resolve()
libusb_datas, libusb_binaries, libusb_hidden = collect_all("libusb_package")

datas = [
    (str(ROOT / "resources"), "resources"),
    (str(ROOT / "vendor"), "vendor"),
    (str(ROOT / "tools" / "windows"), "tools/windows"),
    (str(ROOT / "assets"), "assets"),
    (str(ROOT / "licenses"), "licenses"),
    (str(ROOT / "README.md"), "."),
    (str(ROOT / "THIRD_PARTY_NOTICES.md"), "."),
]
datas += libusb_datas
binaries = list(libusb_binaries)
hiddenimports = list(libusb_hidden) + [
    "usb",
    "usb.core",
    "usb.util",
    "usb.backend.libusb1",
    "winreg",
]

a = Analysis(
    ["run.py"],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["cryptography", "pytest", "setuptools", "pip"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="Checkm8Downgrader",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ROOT / "assets" / "icon.ico"),
)
