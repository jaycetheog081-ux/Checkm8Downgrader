"""Application entry point (GUI or hidden worker mode)."""

from __future__ import annotations

import sys

from .version import APP_TITLE, APP_VERSION


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] == "--worker":
        from .worker import worker_main

        return worker_main(args[1:])
    if "--version" in args:
        print(f"{APP_TITLE} {APP_VERSION}")
        return 0
    from .ui import run_gui

    return run_gui()


if __name__ == "__main__":
    raise SystemExit(main())
