#!/usr/bin/env python3
"""Entry script used by PyInstaller and for running from source."""

from app.main import main

if __name__ == "__main__":
    raise SystemExit(main())
