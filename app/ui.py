"""Tkinter desktop interface for Checkm8 OTA."""

from __future__ import annotations

import os
import queue
import threading
import time
import traceback
import urllib.parse
import webbrowser
from pathlib import Path

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from . import catalog, devices, ipsw, network, paths, settings, shsh_restore, workflow
from .version import APP_TAGLINE, APP_TITLE, APP_VERSION

# Palette
BG = "#0a1120"
PANEL = "#111b2f"
PANEL_2 = "#17243d"
PANEL_3 = "#1e2e4c"
BORDER = "#263858"
TEXT = "#e8eef8"
MUTED = "#8ea1bd"
DIM = "#60728f"
ACCENT = "#4ea4ff"
ACCENT_DARK = "#2c7bd1"
GREEN = "#3ddc97"
GREEN_DARK = "#123b2f"
AMBER = "#ffb454"
RED = "#ff6584"
RED_DARK = "#421f2c"

UI_FONT = "Segoe UI" if os.name == "nt" else "DejaVu Sans"
MONO_FONT = "Cascadia Mono" if os.name == "nt" else "DejaVu Sans Mono"
if os.name == "nt":
    MONO_FONT = "Consolas"

STEP_TITLES = [
    "Connect device in DFU mode",
    "Prepare IPSW and patch bootloaders",
    "Run checkm8 and signature patches",
    "Enter pwned recovery and read ApNonce",
    "Request 10.3.3 OTA SHSH blobs",
    "Restore iOS 10.3.3 with futurerestore",
]
STEP_PENDING_DETAIL = [
    "Waiting for a supported A7 device",
    "Checks the 2.5 GB IPSW and builds downgrade.ipsw",
    "Bootrom exploit, SecureROM patches and iBSS upload",
    "iBEC upload, then read the live nonce",
    "tsschecker requests a fresh APTicket for this nonce",
    "Erases the device and installs iOS 10.3.3",
]


def _format_bytes(value: float | int | None) -> str:
    if not value:
        return "0 B"
    size = float(value)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.2f} {unit}"
        size /= 1024
    return f"{size:.2f} GB"


class App(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        paths.ensure_runtime_dirs()
        self.app_settings = settings.load_settings()
        self.event_queue: queue.Queue = queue.Queue()
        self.stop_event = threading.Event()
        self.busy = False
        self.downloading = False
        self.download_cancel = threading.Event()
        self.download_thread: threading.Thread | None = None
        self.monitor_thread: threading.Thread | None = None
        self.force_refresh = threading.Event()
        self.workflow_thread: threading.Thread | None = None
        self.closed = False

        self.current_device: devices.DeviceInfo | None = None
        self.current_identity: devices.DeviceIdentity | None = None
        self.last_driver_info = ""
        self._last_device_key: tuple | None = None
        self._online_model: str | None = None
        self._online_loading = False
        self.signing_state = "idle"
        self.signing_detail = ""
        self.signing_model: str | None = None
        self.ipsw_info: network.IpswInfo | None = None
        self.ipsw_info_model: str | None = None
        self.ipsw_info_error = ""
        self.ipsw_path: Path | None = None
        self.ipsw_ready = False
        self.ipsw_detail = "No IPSW selected."
        self.missing_tools = [n for n in ("irecovery.exe", "tsschecker.exe", "futurerestore.exe") if not paths.tool_path(n).is_file()]
        self.tools_ok = not self.missing_tools
        self.setup_window: tk.Toplevel | None = None
        self.shsh_window: tk.Toplevel | None = None
        self.shsh_running = False
        self.shsh_blob_path: Path | None = None
        self.shsh_ipsw_path: Path | None = None
        self.shsh_custom_manifest: Path | None = None
        self.shsh_custom_sep: Path | None = None
        self.shsh_custom_baseband: Path | None = None
        self.shsh_ipsw_manifest: dict | None = None
        self.shsh_ipsw_meta: dict = {}
        self.shsh_model_var = tk.StringVar(value="")
        self.shsh_wifi_var = tk.BooleanVar(value=False)
        self.shsh_labels: dict[str, tk.Label] = {}
        self.shsh_model_combo = None
        self.shsh_start_btn = None
        self.shsh_log_text = None
        self.tethered_window: tk.Toplevel | None = None

        self.title(f"{APP_TITLE} - {APP_TAGLINE}")
        geometry = self.app_settings.get("geometry") or "1180x840"
        self.geometry(geometry)
        self.minsize(1060, 780)
        self.configure(bg=BG)
        self._apply_theme()
        self._set_icon()
        self._build_ui()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.bind("<F5>", lambda _event: self._refresh_device())

        saved_ipsw = self.app_settings.get("ipsw_path") or ""
        if saved_ipsw and Path(saved_ipsw).is_file():
            self.ipsw_path = Path(saved_ipsw)
            self.after(250, lambda: self._select_ipsw(self.ipsw_path, quiet=True))

        self._append_log(f"{APP_TITLE} {APP_VERSION} ready.")
        self._append_log("Connect an iPhone 5s, iPad Air or iPad mini 2 and put it into DFU mode.")
        if not self.tools_ok:
            self._append_log("WARNING: Bundled restore tools are missing: " + ", ".join(self.missing_tools), "warn")
            self._append_log("Use the official release build or run scripts/fetch_tools.py before building.", "warn")
        self._set_step(0, "pending", "Waiting for a supported A7 device")
        self._start_monitor()
        self.after(80, self._pump_events)

    # ------------------------------------------------------------------ theme
    def _apply_theme(self) -> None:
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure(PANEL + ".TButton", background=PANEL_2, foreground=TEXT)
        style.configure(
            "Primary.TButton",
            background=ACCENT,
            foreground="#06101f",
            font=(UI_FONT, 10, "bold"),
            padding=(16, 9),
            borderwidth=0,
            focuscolor=ACCENT,
        )
        style.map(
            "Primary.TButton",
            background=[("disabled", "#22314a"), ("pressed", ACCENT_DARK), ("active", "#70b7ff")],
            foreground=[("disabled", "#66758c")],
        )
        style.configure(
            "Success.TButton",
            background=GREEN,
            foreground="#052014",
            font=(UI_FONT, 10, "bold"),
            padding=(20, 11),
            borderwidth=0,
            focuscolor=GREEN,
        )
        style.map(
            "Success.TButton",
            background=[("disabled", "#1c3a31"), ("pressed", "#2bb67b"), ("active", "#64e5ae")],
            foreground=[("disabled", "#5d7a71")],
        )
        style.configure(
            "Secondary.TButton",
            background=PANEL_2,
            foreground=TEXT,
            font=(UI_FONT, 10),
            padding=(12, 9),
            borderwidth=0,
            focuscolor=PANEL_2,
        )
        style.map(
            "Secondary.TButton",
            background=[("disabled", "#142038"), ("pressed", PANEL_3), ("active", "#213457")],
            foreground=[("disabled", "#5c6d87")],
        )
        style.configure(
            "Ghost.TButton",
            background=PANEL,
            foreground=MUTED,
            font=(UI_FONT, 9),
            padding=(6, 4),
            borderwidth=0,
            focuscolor=PANEL,
        )
        style.map(
            "Ghost.TButton",
            background=[("pressed", PANEL_2), ("active", PANEL_2)],
            foreground=[("disabled", "#46566f"), ("active", ACCENT)],
        )
        style.configure(
            "Accent.Horizontal.TProgressbar",
            troughcolor=PANEL_2,
            background=ACCENT,
            bordercolor=PANEL_2,
            lightcolor=ACCENT,
            darkcolor=ACCENT,
            thickness=8,
        )
        style.configure(
            "Vertical.TScrollbar",
            background=PANEL_2,
            troughcolor=PANEL,
            bordercolor=PANEL,
            arrowcolor=MUTED,
            darkcolor=PANEL_2,
            lightcolor=PANEL_2,
        )

    def _set_icon(self) -> None:
        icon = paths.resource_dir() / "assets" / "icon.ico"
        if icon.is_file():
            try:
                self.iconbitmap(default=str(icon))
            except tk.TclError:
                pass

    # --------------------------------------------------------------------- UI
    def _card(self, parent: tk.Misc) -> tuple[tk.Frame, tk.Frame]:
        outer = tk.Frame(parent, bg=BORDER, highlightthickness=0, bd=0)
        inner = tk.Frame(outer, bg=PANEL, highlightthickness=0, bd=0)
        inner.pack(fill="both", expand=True, padx=1, pady=1)
        return outer, inner

    def _build_ui(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)
        self._build_header()
        self._build_mode_bar()
        self._build_body()
        self._build_footer()

    def _build_mode_bar(self) -> None:
        bar = tk.Frame(self, bg=BG)
        bar.grid(row=1, column=0, sticky="ew", padx=28, pady=(0, 10))
        bar.grid_columnconfigure(4, weight=1)
        tk.Label(bar, text="MODE", bg=BG, fg=DIM, font=(UI_FONT, 8, "bold")).grid(row=0, column=0, padx=(0, 10))
        active = tk.Label(
            bar,
            text="OTA Downgrade  ·  A7",
            bg=PANEL_2,
            fg=TEXT,
            font=(UI_FONT, 9, "bold"),
            padx=12,
            pady=6,
            highlightbackground=ACCENT,
            highlightthickness=1,
        )
        active.grid(row=0, column=1, padx=(0, 6))
        shsh_btn = ttk.Button(bar, text="SHSH2 Restore  ·  A7–A10", style="Secondary.TButton", command=self._open_shsh_dialog)
        shsh_btn.grid(row=0, column=2, padx=(0, 6))
        tethered_btn = ttk.Button(bar, text="Tethered  ·  A7–A10", style="Secondary.TButton", command=self._open_tethered_info)
        tethered_btn.grid(row=0, column=3, padx=(0, 6))
        tk.Label(
            bar,
            text="OTA: checkm8 + signed 10.3.3  |  SHSH2: saved APTicket + futurerestore",
            bg=BG,
            fg=DIM,
            font=(UI_FONT, 8),
        ).grid(row=0, column=4, sticky="e")

    def _build_header(self) -> None:
        header = tk.Frame(self, bg=BG)
        header.grid(row=0, column=0, sticky="ew", padx=28, pady=(20, 12))
        header.grid_columnconfigure(1, weight=1)

        logo = tk.Canvas(header, width=52, height=52, bg=BG, highlightthickness=0, bd=0)
        logo.grid(row=0, column=0, rowspan=2, padx=(0, 14), sticky="w")
        logo.create_oval(2, 2, 50, 50, fill="#142847", outline="#2b4a78", width=1)
        logo.create_polygon(16, 15, 36, 15, 40, 19, 40, 37, 36, 41, 16, 41, 12, 37, 12, 19, fill=ACCENT, outline="")
        logo.create_text(26, 29, text="↓", fill="#06101f", font=(UI_FONT, 17, "bold"))

        title = tk.Label(header, text=APP_TITLE, bg=BG, fg=TEXT, font=(UI_FONT, 21, "bold"))
        title.grid(row=0, column=1, sticky="sw")
        subtitle = tk.Label(header, text=APP_TAGLINE, bg=BG, fg=MUTED, font=(UI_FONT, 10))
        subtitle.grid(row=1, column=1, sticky="nw", pady=(2, 0))

        badge = tk.Frame(header, bg=PANEL_2, highlightbackground=BORDER, highlightthickness=1)
        badge.grid(row=0, column=2, rowspan=2, sticky="e")
        tk.Label(badge, text="A7–A10  ·  checkm8  ·  Windows", bg=PANEL_2, fg="#bcd6ff", font=(UI_FONT, 9, "bold")).pack(
            padx=14, pady=8
        )

    def _build_body(self) -> None:
        body = tk.Frame(self, bg=BG)
        body.grid(row=2, column=0, sticky="nsew", padx=28)
        body.grid_rowconfigure(0, weight=1)
        body.grid_columnconfigure(1, weight=1)

        left = tk.Frame(body, bg=BG, width=380)
        left.grid(row=0, column=0, sticky="nsw", padx=(0, 16))
        left.grid_propagate(False)

        device_outer, device_inner = self._card(left)
        device_outer.pack(fill="x")
        self._build_device_card(device_inner)

        target_outer, target_inner = self._card(left)
        target_outer.pack(fill="x", pady=(14, 0))
        self._build_target_card(target_inner)

        right = tk.Frame(body, bg=BG)
        right.grid(row=0, column=1, sticky="nsew")
        right.grid_rowconfigure(1, weight=1)
        right.grid_columnconfigure(0, weight=1)

        steps_outer, steps_inner = self._card(right)
        steps_outer.grid(row=0, column=0, sticky="ew")
        self._build_steps_card(steps_inner)

        log_outer, log_inner = self._card(right)
        log_outer.grid(row=1, column=0, sticky="nsew", pady=(14, 0))
        self._build_log_card(log_inner)

    def _card_heading(self, parent: tk.Misc, text: str) -> tk.Label:
        label = tk.Label(parent, text=text, bg=PANEL, fg=MUTED, font=(UI_FONT, 8, "bold"))
        return label

    def _build_device_card(self, parent: tk.Frame) -> None:
        parent.grid_columnconfigure(0, weight=1)
        top = tk.Frame(parent, bg=PANEL)
        top.grid(row=0, column=0, sticky="ew", padx=18, pady=(16, 0))
        top.grid_columnconfigure(0, weight=1)
        self._card_heading(top, "D E V I C E").grid(row=0, column=0, sticky="w")
        self.device_pill = tk.Label(top, text="WAITING", bg=PANEL_2, fg=AMBER, font=(UI_FONT, 8, "bold"), padx=8, pady=3)
        self.device_pill.grid(row=0, column=1, sticky="e")

        self.device_name = tk.Label(parent, text="No device detected", bg=PANEL, fg=TEXT, font=(UI_FONT, 15, "bold"), anchor="w")
        self.device_name.grid(row=1, column=0, sticky="ew", padx=18, pady=(12, 0))
        self.device_model = tk.Label(parent, text="Waiting for DFU mode", bg=PANEL, fg=MUTED, font=(UI_FONT, 9), anchor="w")
        self.device_model.grid(row=2, column=0, sticky="ew", padx=18, pady=(1, 10))

        fields = tk.Frame(parent, bg=PANEL)
        fields.grid(row=3, column=0, sticky="ew", padx=18)
        fields.grid_columnconfigure(1, weight=1)
        for col in (0, 2):
            fields.grid_columnconfigure(col, weight=0)
        self.device_values: dict[str, tk.Label] = {}
        specs = [("cpid", "CPID"), ("bdid", "BDID"), ("ecid", "ECID"), ("mode", "Mode")]
        for index, (key, label) in enumerate(specs):
            row = index // 2
            col = (index % 2) * 2
            tk.Label(fields, text=label, bg=PANEL, fg=DIM, font=(UI_FONT, 8), anchor="w").grid(
                row=row, column=col, sticky="w", padx=(0, 8), pady=2
            )
            value = tk.Label(fields, text="—", bg=PANEL, fg="#d7e3f6", font=(MONO_FONT, 9), anchor="w")
            value.grid(row=row, column=col + 1, sticky="w", padx=(0, 14) if col == 0 else (0, 0), pady=2)
            self.device_values[key] = value

        self.device_hint = tk.Label(
            parent,
            text="Connect a supported device and open Setup Guide for DFU and driver instructions.",
            bg=PANEL,
            fg=MUTED,
            font=(UI_FONT, 9),
            justify="left",
            anchor="nw",
            wraplength=328,
        )
        self.device_hint.grid(row=4, column=0, sticky="ew", padx=18, pady=(12, 12))

        bottom = tk.Frame(parent, bg=PANEL)
        bottom.grid(row=5, column=0, sticky="ew", padx=18, pady=(0, 16))
        self.refresh_btn = ttk.Button(bottom, text="Refresh device", style="Secondary.TButton", command=self._refresh_device)
        self.refresh_btn.pack(side="left")
        self.driver_label = tk.Label(bottom, text="", bg=PANEL, fg=DIM, font=(UI_FONT, 8), anchor="e")
        self.driver_label.pack(side="right", fill="x", expand=True, padx=(10, 0))

    def _build_target_card(self, parent: tk.Frame) -> None:
        parent.grid_columnconfigure(0, weight=1)
        top = tk.Frame(parent, bg=PANEL)
        top.grid(row=0, column=0, sticky="ew", padx=18, pady=(16, 0))
        top.grid_columnconfigure(0, weight=1)
        self._card_heading(top, "T A R G E T").grid(row=0, column=0, sticky="w")
        recheck = ttk.Button(top, text="Recheck signing", style="Ghost.TButton", command=self._recheck_signing)
        recheck.grid(row=0, column=1, sticky="e")
        self.recheck_btn = recheck

        title_row = tk.Frame(parent, bg=PANEL)
        title_row.grid(row=1, column=0, sticky="ew", padx=18, pady=(10, 0))
        tk.Label(title_row, text="iOS 10.3.3", bg=PANEL, fg=TEXT, font=(UI_FONT, 20, "bold")).pack(side="left")
        tk.Label(
            title_row,
            text="14G60",
            bg="#17365c",
            fg="#a9ceff",
            font=(MONO_FONT, 9, "bold"),
            padx=8,
            pady=3,
        ).pack(side="left", padx=(10, 0), pady=(5, 0))

        tk.Label(
            parent,
            text="iPhone 5s · iPad Air · iPad mini 2\n(except iPad4,6 China model)",
            bg=PANEL,
            fg=MUTED,
            font=(UI_FONT, 9),
            justify="left",
            anchor="w",
        ).grid(row=2, column=0, sticky="ew", padx=18, pady=(4, 12))

        sign_row = tk.Frame(parent, bg=PANEL)
        sign_row.grid(row=3, column=0, sticky="ew", padx=18)
        self.signing_dot = tk.Label(sign_row, text="●", bg=PANEL, fg=DIM, font=(UI_FONT, 10))
        self.signing_dot.pack(side="left", anchor="n")
        self.signing_label = tk.Label(
            sign_row,
            text="Connect a device to check OTA signing.",
            bg=PANEL,
            fg=MUTED,
            font=(UI_FONT, 9),
            justify="left",
            anchor="w",
            wraplength=320,
        )
        self.signing_label.pack(side="left", fill="x", expand=True, padx=(7, 0))

        ipsw_box = tk.Frame(parent, bg="#0d1729", highlightbackground=BORDER, highlightthickness=1)
        ipsw_box.grid(row=4, column=0, sticky="ew", padx=18, pady=(12, 10))
        self.ipsw_label = tk.Label(
            ipsw_box,
            text="No IPSW selected",
            bg="#0d1729",
            fg="#d7e3f6",
            font=(UI_FONT, 9),
            justify="left",
            anchor="w",
            wraplength=320,
        )
        self.ipsw_label.pack(fill="x", padx=10, pady=8)

        buttons = tk.Frame(parent, bg=PANEL)
        buttons.grid(row=5, column=0, sticky="ew", padx=18, pady=(0, 16))
        self.download_btn = ttk.Button(buttons, text="Download IPSW", style="Primary.TButton", command=self._download_ipsw)
        self.download_btn.pack(side="left")
        self.choose_btn = ttk.Button(buttons, text="Choose IPSW...", style="Secondary.TButton", command=self._choose_ipsw)
        self.choose_btn.pack(side="left", padx=(8, 0))

    def _build_steps_card(self, parent: tk.Frame) -> None:
        parent.grid_columnconfigure(0, weight=1)
        heading = tk.Frame(parent, bg=PANEL)
        heading.grid(row=0, column=0, sticky="ew", padx=18, pady=(16, 8))
        heading.grid_columnconfigure(0, weight=1)
        self._card_heading(heading, "P R O G R E S S").grid(row=0, column=0, sticky="w")
        self.step_counter_label = tk.Label(heading, text="Step 0 of 6", bg=PANEL, fg=DIM, font=(UI_FONT, 8))
        self.step_counter_label.grid(row=0, column=1, sticky="e")

        self.step_widgets: list[dict] = []
        for index, title in enumerate(STEP_TITLES):
            row = tk.Frame(parent, bg=PANEL)
            row.grid(row=index + 1, column=0, sticky="ew", padx=18, pady=(0, 5 if index < len(STEP_TITLES) - 1 else 14))
            row.grid_columnconfigure(1, weight=1)
            indicator = tk.Label(
                row,
                text=str(index + 1),
                width=3,
                height=1,
                bg=PANEL_2,
                fg=MUTED,
                font=(UI_FONT, 9, "bold"),
                padx=2,
                pady=4,
            )
            indicator.grid(row=0, column=0, rowspan=2, sticky="nw", padx=(0, 11))
            title_label = tk.Label(row, text=title, bg=PANEL, fg="#c9d6e9", font=(UI_FONT, 10, "bold"), anchor="w")
            title_label.grid(row=0, column=1, sticky="ew")
            detail_label = tk.Label(
                row,
                text=STEP_PENDING_DETAIL[index],
                bg=PANEL,
                fg=DIM,
                font=(UI_FONT, 8),
                anchor="w",
                justify="left",
                wraplength=560,
            )
            detail_label.grid(row=1, column=1, sticky="ew", pady=(1, 0))
            self.step_widgets.append(
                {"row": row, "indicator": indicator, "title": title_label, "detail": detail_label, "state": "pending"}
            )

    def _build_log_card(self, parent: tk.Frame) -> None:
        parent.grid_columnconfigure(0, weight=1)
        parent.grid_rowconfigure(1, weight=1)
        heading = tk.Frame(parent, bg=PANEL)
        heading.grid(row=0, column=0, sticky="ew", padx=18, pady=(14, 8))
        heading.grid_columnconfigure(0, weight=1)
        self._card_heading(heading, "A C T I V I T Y   L O G").grid(row=0, column=0, sticky="w")
        tk.Label(heading, text="F5 refreshes USB", bg=PANEL, fg=DIM, font=(UI_FONT, 8)).grid(row=0, column=1, sticky="e")

        text_frame = tk.Frame(parent, bg="#0c1425", highlightbackground=BORDER, highlightthickness=1)
        text_frame.grid(row=1, column=0, sticky="nsew", padx=18, pady=(0, 16))
        text_frame.grid_columnconfigure(0, weight=1)
        text_frame.grid_rowconfigure(0, weight=1)
        self.log_text = tk.Text(
            text_frame,
            bg="#0c1425",
            fg="#c9d6e9",
            insertbackground=TEXT,
            selectbackground="#28466f",
            relief="flat",
            bd=0,
            wrap="word",
            font=(MONO_FONT, 9),
            padx=12,
            pady=10,
            state="disabled",
            height=10,
        )
        self.log_text.grid(row=0, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(text_frame, orient="vertical", command=self.log_text.yview, style="Vertical.TScrollbar")
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.log_text.configure(yscrollcommand=scrollbar.set)
        self.log_text.tag_configure("dim", foreground=DIM)
        self.log_text.tag_configure("error", foreground=RED)
        self.log_text.tag_configure("warn", foreground=AMBER)
        self.log_text.tag_configure("success", foreground=GREEN)
        self.log_text.tag_configure("tool", foreground="#9ecbff")
        self.log_text.tag_configure("info", foreground="#c9d6e9")

    def _build_footer(self) -> None:
        footer = tk.Frame(self, bg=BG)
        footer.grid(row=3, column=0, sticky="ew", padx=28, pady=(12, 18))
        footer.grid_columnconfigure(1, weight=1)

        self.status_label = tk.Label(footer, text="Waiting for device", bg=BG, fg=MUTED, font=(UI_FONT, 9), anchor="w")
        self.status_label.grid(row=0, column=0, sticky="w", padx=(0, 18))

        progress_box = tk.Frame(footer, bg=BG)
        progress_box.grid(row=0, column=1, sticky="ew", padx=(0, 16))
        progress_box.grid_columnconfigure(0, weight=1)
        self.progress_var = tk.DoubleVar(value=0.0)
        self.progress_bar = ttk.Progressbar(
            progress_box,
            variable=self.progress_var,
            maximum=100.0,
            style="Accent.Horizontal.TProgressbar",
            mode="determinate",
        )
        self.progress_bar.grid(row=0, column=0, sticky="ew")
        self.percent_label = tk.Label(progress_box, text="0%", bg=BG, fg=MUTED, font=(MONO_FONT, 9), width=5, anchor="e")
        self.percent_label.grid(row=0, column=1, sticky="e", padx=(8, 0))

        self.guide_btn = ttk.Button(footer, text="Setup Guide", style="Secondary.TButton", command=self._show_setup_guide)
        self.guide_btn.grid(row=0, column=2, padx=(0, 8))
        self.start_btn = ttk.Button(footer, text="Start Downgrade", style="Success.TButton", command=self._start_workflow)
        self.start_btn.grid(row=0, column=3)
        self._update_controls()

    # ------------------------------------------------------------------ helpers
    def _append_log(self, message: str, tag: str | None = None) -> None:
        if not hasattr(self, "log_text"):
            return
        if tag is None:
            low = message.lower()
            if "error" in low or "failed" in low or "missing" in low or "not enough" in low:
                tag = "error"
            elif "succeeded" in low or "finished successfully" in low or "ready." in low or "complete." in low:
                tag = "success"
            elif "warning" in low or "retry" in low or "waiting" in low:
                tag = "warn"
            elif message.startswith("[tsschecker]") or message.startswith("[futurerestore]") or message.startswith("[worker]") or message.startswith("[checkm8]"):
                tag = "tool"
            else:
                tag = "info"
        self.log_text.configure(state="normal")
        self.log_text.insert("end", time.strftime("%H:%M:%S "), "dim")
        self.log_text.insert("end", message + "\n", tag)
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _set_progress(self, pct: float) -> None:
        pct = max(0.0, min(100.0, float(pct)))
        self.progress_var.set(pct)
        self.percent_label.configure(text=f"{int(round(pct))}%")

    def _set_step(self, index: int, state: str, detail: str | None = None) -> None:
        if not hasattr(self, "step_widgets") or index < 0 or index >= len(self.step_widgets):
            return
        widget = self.step_widgets[index]
        widget["state"] = state
        indicator = widget["indicator"]
        title = widget["title"]
        detail_label = widget["detail"]
        if state == "active":
            indicator.configure(text=str(index + 1), bg=ACCENT, fg="#06101f")
            title.configure(fg=TEXT)
            detail_label.configure(fg="#a9ceff", text=detail or "Working...")
        elif state == "done":
            indicator.configure(text="✓", bg=GREEN_DARK, fg=GREEN)
            title.configure(fg="#cfe3d9")
            detail_label.configure(fg=DIM, text=detail or "Complete")
        elif state == "error":
            indicator.configure(text="!", bg=RED_DARK, fg=RED)
            title.configure(fg="#ffd0da")
            detail_label.configure(fg=RED, text=detail or "Failed - see the activity log")
        else:
            indicator.configure(text=str(index + 1), bg=PANEL_2, fg=MUTED)
            title.configure(fg="#c9d6e9")
            detail_label.configure(fg=DIM, text=detail or STEP_PENDING_DETAIL[index])
        active = next((i for i, w in enumerate(self.step_widgets) if w["state"] == "active"), None)
        done_count = sum(1 for w in self.step_widgets if w["state"] == "done")
        if active is not None:
            self.step_counter_label.configure(text=f"Step {active + 1} of {len(self.step_widgets)}")
        elif done_count == len(self.step_widgets):
            self.step_counter_label.configure(text="All steps complete")
        else:
            self.step_counter_label.configure(text=f"{done_count} of {len(self.step_widgets)} complete")

    def _reset_steps(self) -> None:
        for i in range(len(STEP_TITLES)):
            self._set_step(i, "pending")

    def _update_controls(self) -> None:
        if not hasattr(self, "start_btn"):
            return
        idle = not self.busy
        can_start = (
            idle
            and self.tools_ok
            and not self.downloading
            and self.current_identity is not None
            and self.current_identity.supported
            and self.signing_state == "signed"
            and self.signing_model == self.current_identity.model
            and self.ipsw_ready
            and self.ipsw_path is not None
            and self.ipsw_path.is_file()
        )
        self.start_btn.configure(state="normal" if can_start else "disabled")
        self.refresh_btn.configure(state="normal" if idle else "disabled")
        self.recheck_btn.configure(
            state="normal"
            if idle and self.current_identity is not None and self.current_identity.supported and not self.downloading
            else "disabled"
        )
        can_download = (
            idle
            and not self.downloading
            and self.current_identity is not None
            and self.current_identity.supported
            and self.signing_state == "signed"
            and self.ipsw_info is not None
            and self.ipsw_info_model == self.current_identity.model
        )
        self.download_btn.configure(state="normal" if can_download else "disabled")
        self.choose_btn.configure(state="normal" if idle and not self.downloading else "disabled")

    def _set_status(self, text: str, color: str = MUTED) -> None:
        self.status_label.configure(text=text, fg=color)

    # ------------------------------------------------------------- device state
    def _apply_device(self, result: devices.DetectionResult, force: bool = False) -> None:
        if self.busy:
            return
        device = result.device
        identity = result.identity
        self.last_driver_info = result.driver_info
        self.driver_label.configure(text=(result.driver_info or "").replace("DFU driver: ", ""))

        key = None
        if device is not None and identity is not None:
            key = (device.serial, identity.supported, identity.model, identity.reason, result.hint)
        else:
            key = (None, result.hint)
        if not force and key == self._last_device_key:
            return
        previous_model = self.current_identity.model if self.current_identity else None
        self._last_device_key = key

        if device is not None and identity is not None:
            self.current_device = device
            self.current_identity = identity
            if identity.supported:
                self.device_pill.configure(text="CONNECTED", bg="#123b2f", fg=GREEN)
                self.device_name.configure(text=identity.name)
                self.device_model.configure(text=f"{identity.model}  ·  Apple A7  ·  {identity.family}")
                self.device_values["cpid"].configure(text=f"0x{device.cpid:04X}" if device.cpid is not None else "—")
                self.device_values["bdid"].configure(text=f"0x{device.bdid:02X}" if device.bdid is not None else "—")
                self.device_values["ecid"].configure(text=device.ecid_display)
                mode = "DFU (pwned: checkm8)" if device.pwnd else "DFU"
                self.device_values["mode"].configure(text=mode)
                self.device_hint.configure(
                    text="Device ready in DFU mode. Keep it connected and do not unplug it during the downgrade.",
                    fg=MUTED,
                )
                self._set_step(0, "done", "Supported A7 device detected in DFU mode")
                self._append_log(f"DFU device detected: {identity.name} ({identity.model}), CPID 0x{device.cpid:04X}, ECID {device.ecid_display}.")
                if previous_model != identity.model or self.signing_model != identity.model:
                    self._load_target_online(identity.model)
                else:
                    self._revalidate_ipsw()
                self._set_status("Device ready", GREEN)
            else:
                self.device_pill.configure(text="UNSUPPORTED", bg=RED_DARK, fg=RED)
                self.device_name.configure(text=identity.name)
                self.device_model.configure(text=f"{identity.model}  ·  {identity.family}")
                self.device_values["cpid"].configure(text=f"0x{device.cpid:04X}" if device.cpid is not None else "—")
                self.device_values["bdid"].configure(text=f"0x{device.bdid:02X}" if device.bdid is not None else "—")
                self.device_values["ecid"].configure(text=device.ecid_display)
                self.device_values["mode"].configure(text="DFU (pwned: checkm8)" if device.pwnd else "DFU")
                self.device_hint.configure(text=identity.reason, fg="#ffc2ce")
                self._set_step(0, "pending", f"Not a supported A7 OTA target: {identity.family}")
                self._append_log(f"Unsupported device: {identity.name} ({identity.model}, CPID 0x{device.cpid:04X}). {identity.reason}", "warn")
                self.signing_state = "idle"
                self.signing_model = None
                self.signing_detail = ""
                self._online_model = None
                self.ipsw_info = None
                self.ipsw_info_model = None
                self._update_signing_label()
                self._revalidate_ipsw()
                self._set_status("Unsupported device", RED)
        else:
            if previous_model is not None:
                self._append_log("DFU device disconnected.")
            self.current_device = None
            self.current_identity = None
            self.device_pill.configure(text="WAITING", bg=PANEL_2, fg=AMBER)
            self.device_name.configure(text="No device detected")
            self.device_model.configure(text="Waiting for DFU mode")
            for value in self.device_values.values():
                value.configure(text="—")
            self.device_values["mode"].configure(text="—")
            hint = result.hint or "No Apple device in DFU mode found (05AC:1227)."
            if result.driver_info and "not detected" not in result.driver_info:
                hint += "\n" + result.driver_info
            self.device_hint.configure(text=hint, fg=MUTED)
            self._append_log("USB scan: " + " ".join(hint.splitlines()), "warn")
            if result.driver_info:
                driver_tag = "error" if ("not libusb" in result.driver_info.lower() or "incompatible" in result.driver_info.lower()) else "info"
                self._append_log("USB: " + result.driver_info, driver_tag)
            self._set_step(0, "pending")
            self.signing_state = "idle"
            self.signing_model = None
            self.signing_detail = ""
            self._online_model = None
            self.ipsw_info = None
            self.ipsw_info_model = None
            self._update_signing_label()
            self._revalidate_ipsw()
            self._set_status("Waiting for device", MUTED)
        self._update_controls()

    def _refresh_device(self) -> None:
        if self.busy:
            return
        self._append_log("Scanning USB for an Apple DFU device...")
        self.force_refresh.set()

    # -------------------------------------------------------------- target info
    def _update_signing_label(self) -> None:
        state = self.signing_state
        if state == "checking":
            self.signing_dot.configure(fg=ACCENT)
            self.signing_label.configure(text="Checking Apple OTA signing status...", fg="#a9ceff")
        elif state == "signed":
            self.signing_dot.configure(fg=GREEN)
            self.signing_label.configure(text="Signed by Apple  ·  " + self.signing_detail, fg="#bfe8d8")
        elif state == "unsigned":
            self.signing_dot.configure(fg=RED)
            self.signing_label.configure(
                text="Not signed  ·  " + (self.signing_detail or "Apple has stopped signing this OTA."), fg="#ffc2ce"
            )
        elif state == "unknown":
            self.signing_dot.configure(fg=AMBER)
            self.signing_label.configure(text="Could not verify signing  ·  " + self.signing_detail, fg=AMBER)
        else:
            self.signing_dot.configure(fg=DIM)
            self.signing_label.configure(text="Connect a supported device to check OTA signing.", fg=MUTED)

    def _load_target_online(self, model: str) -> None:
        self._online_model = model
        self._online_loading = True
        self.signing_state = "checking"
        self.signing_model = model
        self.signing_detail = ""
        self.ipsw_info = None
        self.ipsw_info_model = model
        self.ipsw_info_error = ""
        self._update_signing_label()
        self._update_controls()
        self._append_log(f"Checking current iOS 10.3.3 OTA signing for {model}...")
        threading.Thread(target=self._online_worker, args=(model,), daemon=True).start()

    def _online_worker(self, model: str) -> None:
        signing = network.check_ota_signing(model)
        info: network.IpswInfo | None = None
        info_error = ""
        try:
            info = network.fetch_ipsw_info(model)
        except Exception as exc:
            info_error = str(exc)
        self.event_queue.put(("online", model, signing, info, info_error))

    def _recheck_signing(self) -> None:
        if self.busy or self.current_identity is None or not self.current_identity.supported:
            return
        model = self.current_identity.model
        self._append_log(f"Rechecking OTA signing status for {model}...")
        self._load_target_online(model)

    def _handle_online(self, model, signing: network.SigningStatus, info: network.IpswInfo | None, info_error: str) -> None:
        if self.current_identity is None or not self.current_identity.supported or self.current_identity.model != model:
            return
        self._online_loading = False
        self.signing_state = signing.state
        self.signing_detail = signing.detail
        self.signing_model = model
        self._update_signing_label()
        if signing.state == "signed":
            self._append_log(f"Apple OTA signing confirmed for {model}: 10.3.3 (14G60) is signed.")
        elif signing.state == "unsigned":
            self._append_log(f"Apple is not signing the 10.3.3 OTA for {model}. Start is disabled.", "warn")
        else:
            self._append_log(f"Could not verify OTA signing: {signing.detail}", "warn")

        self.ipsw_info = info
        self.ipsw_info_model = model
        self.ipsw_info_error = info_error
        if info is not None:
            self._append_log(
                f"Restore IPSW available: {info.url.rsplit('/', 1)[-1]} ({_format_bytes(info.size)})."
            )
        elif info_error and signing.state == "signed":
            self._append_log(f"Could not look up the IPSW download: {info_error}", "warn")
        self._revalidate_ipsw()
        self._update_controls()

    # -------------------------------------------------------------------- IPSW
    def _revalidate_ipsw(self) -> None:
        if self.ipsw_path is None:
            self.ipsw_ready = False
            self.ipsw_detail = "No IPSW selected."
            self._update_ipsw_label()
            return
        if not self.ipsw_path.is_file():
            self.ipsw_ready = False
            self.ipsw_detail = f"File not found: {self.ipsw_path}"
            self._update_ipsw_label()
            return
        if self.current_identity is not None and self.current_identity.supported:
            try:
                meta = ipsw.validate_ipsw_for_model(self.ipsw_path, self.current_identity.model)
            except ipsw.IpswError as exc:
                self.ipsw_ready = False
                self.ipsw_detail = str(exc)
            else:
                self.ipsw_ready = True
                size = _format_bytes(meta.size)
                self.ipsw_detail = f"{self.ipsw_path.name}  ·  {size}  ·  ready for {self.current_identity.model}"
        else:
            try:
                meta = ipsw.inspect_ipsw(self.ipsw_path)
            except ipsw.IpswError as exc:
                self.ipsw_ready = False
                self.ipsw_detail = str(exc)
            else:
                if meta.version == catalog.TARGET_VERSION and meta.build == catalog.TARGET_BUILD:
                    self.ipsw_ready = True
                    self.ipsw_detail = f"{self.ipsw_path.name}  ·  {_format_bytes(meta.size)}  ·  {meta.version} ({meta.build}); connect a device to validate"
                else:
                    self.ipsw_ready = False
                    self.ipsw_detail = f"{self.ipsw_path.name} is iOS {meta.version} ({meta.build}), not 10.3.3 (14G60)."
        self._update_ipsw_label()

    def _update_ipsw_label(self) -> None:
        if self.ipsw_ready:
            self.ipsw_label.configure(text=self.ipsw_detail, fg="#c9f1e0")
        elif self.ipsw_path is None:
            self.ipsw_label.configure(text="No IPSW selected. Download iOS 10.3.3 or choose an existing .ipsw file.", fg=MUTED)
        elif self.ipsw_detail:
            self.ipsw_label.configure(text=self.ipsw_detail, fg="#ffc2ce" if self.current_identity and self.current_identity.supported else MUTED)
        else:
            self.ipsw_label.configure(text=str(self.ipsw_path), fg=MUTED)

    def _choose_ipsw(self) -> None:
        if self.busy:
            return
        initial = paths.default_download_dir()
        chosen = filedialog.askopenfilename(
            parent=self,
            title="Choose iOS 10.3.3 restore IPSW",
            initialdir=str(initial if initial.exists() else Path.home()),
            filetypes=[("IPSW firmware files", "*.ipsw"), ("All files", "*.*")],
        )
        if chosen:
            self._select_ipsw(Path(chosen))

    def _select_ipsw(self, path: Path | None, quiet: bool = False) -> None:
        if path is None:
            return
        path = Path(path)
        if not path.is_file():
            if not quiet:
                messagebox.showerror("IPSW not found", f"File not found:\n{path}", parent=self)
            return
        previous = self.ipsw_path
        self.ipsw_path = path
        self._revalidate_ipsw()
        # If a supported device is connected and validation failed, keep the
        # selected path visible but do not allow Start.
        if self.ipsw_ready:
            self._append_log(f"IPSW selected: {path.name} ({_format_bytes(path.stat().st_size)}).")
            self._save_settings()
        elif not quiet:
            reason = self.ipsw_detail or "The selected IPSW is not valid for this target."
            self._append_log(f"IPSW rejected: {reason}", "error")
            messagebox.showerror("Invalid IPSW", reason, parent=self)
            if previous is not None and previous.is_file():
                self.ipsw_path = previous
                self._revalidate_ipsw()
            else:
                self.ipsw_path = None
                self.ipsw_ready = False
                self._update_ipsw_label()
        self._update_controls()

    def _download_ipsw(self) -> None:
        if self.busy or self.downloading or self.ipsw_info is None or self.current_identity is None:
            return
        model = self.current_identity.model
        if self.signing_state != "signed" or self.ipsw_info_model != model:
            return
        info = self.ipsw_info
        filename = urllib.parse.unquote(info.url.rsplit("/", 1)[-1]) or f"{model}_{info.version}_{info.build}_Restore.ipsw"
        download_dir = Path(self.app_settings.get("download_dir") or paths.default_download_dir())
        try:
            download_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            messagebox.showerror("Download folder error", f"Could not create {download_dir}:\n{exc}", parent=self)
            return
        destination = download_dir / filename
        self.downloading = True
        self.download_cancel.clear()
        self._set_status(f"Downloading IPSW (0%)", ACCENT)
        self._set_progress(0)
        self._append_log(f"Downloading {filename} ({_format_bytes(info.size)}) from Apple's CDN...")
        self._append_log(f"Saving to {destination}")
        self._update_controls()

        def worker() -> None:
            try:
                result = network.download_file(
                    info.url,
                    destination,
                    progress=lambda done, total: self.event_queue.put(("download_progress", done, total)),
                    cancel_event=self.download_cancel,
                    expected_size=info.size,
                )
            except Exception as exc:
                self.event_queue.put(("download_done", False, destination, str(exc)))
            else:
                self.event_queue.put(("download_done", True, result.path, "skipped" if result.skipped else "downloaded"))

        self.download_thread = threading.Thread(target=worker, daemon=True)
        self.download_thread.start()

    def _handle_download_progress(self, done: int, total: int) -> None:
        if not self.downloading:
            return
        pct = (done / total * 100.0) if total else 0.0
        self._set_progress(pct)
        if total:
            self._set_status(f"Downloading IPSW  {pct:.0f}%  ({_format_bytes(done)} / {_format_bytes(total)})", ACCENT)
        else:
            self._set_status(f"Downloading IPSW  ({_format_bytes(done)})", ACCENT)

    def _handle_download_done(self, ok: bool, path: Path, detail: str) -> None:
        self.downloading = False
        if ok:
            if detail == "skipped":
                self._append_log("Existing complete download found; reusing it.")
            else:
                self._append_log(f"Download complete: {path} ({_format_bytes(path.stat().st_size)}).")
            self._set_status("IPSW ready", GREEN)
            self._set_progress(0)
            self._select_ipsw(path)
        else:
            self._append_log(f"Download failed: {detail}", "error")
            self._set_status("Download failed", RED)
            self._set_progress(0)
            messagebox.showerror("Download failed", detail, parent=self)
        self._update_controls()

    # ------------------------------------------------------------------ guide
    def _show_setup_guide(self) -> None:
        if self.setup_window is not None and self.setup_window.winfo_exists():
            self.setup_window.lift()
            self.setup_window.focus_force()
            return
        win = tk.Toplevel(self)
        self.setup_window = win
        win.title("Setup Guide - Checkm8 OTA")
        win.configure(bg=BG)
        win.geometry("780x720")
        win.minsize(700, 620)
        win.transient(self)
        win.grab_set()
        win.grid_columnconfigure(0, weight=1)
        win.grid_rowconfigure(0, weight=1)

        canvas = tk.Canvas(win, bg=BG, highlightthickness=0, bd=0)
        canvas.grid(row=0, column=0, sticky="nsew", padx=(18, 0), pady=18)
        scroll = ttk.Scrollbar(win, orient="vertical", command=canvas.yview, style="Vertical.TScrollbar")
        scroll.grid(row=0, column=1, sticky="ns", pady=18)
        canvas.configure(yscrollcommand=scroll.set)

        content = tk.Frame(canvas, bg=BG)
        window_id = canvas.create_window((0, 0), window=content, anchor="nw")
        content.grid_columnconfigure(0, weight=1)

        def on_configure(_event=None) -> None:
            canvas.configure(scrollregion=canvas.bbox("all"))
            canvas.itemconfigure(window_id, width=canvas.winfo_width())

        content.bind("<Configure>", on_configure)
        canvas.bind("<Configure>", on_configure)

        def on_mousewheel(event) -> None:
            canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

        canvas.bind_all("<MouseWheel>", on_mousewheel)

        def heading(text: str) -> None:
            tk.Label(content, text=text, bg=BG, fg=TEXT, font=(UI_FONT, 13, "bold"), anchor="w").pack(
                fill="x", padx=12, pady=(12, 4)
            )

        def body(text: str, color: str = "#c9d6e9") -> None:
            tk.Label(
                content,
                text=text,
                bg=BG,
                fg=color,
                font=(UI_FONT, 9),
                justify="left",
                anchor="w",
                wraplength=696,
            ).pack(fill="x", padx=12, pady=(0, 4))

        tk.Label(content, text="Setup Guide", bg=BG, fg=TEXT, font=(UI_FONT, 18, "bold"), anchor="w").pack(
            fill="x", padx=12, pady=(4, 2)
        )
        body("Read this before connecting anything. This tool erases the device and is used at your own risk.", AMBER)

        heading("1.  Back up and prepare")
        body(
            "• Back up anything important. The restore erases all content and settings.\n"
            "• Free at least 6 GB of disk space (the IPSW is about 2.5 GB and downgrade.ipsw is another copy).\n"
            "• Use a data-capable USB cable connected directly to the PC. Do not use a VM, USB hub or dongle.\n"
            "• Use a USB 2.0 port if checkm8 is unreliable. Close iTunes and other iPhone tools while restoring."
        )

        heading("2.  Install Apple's recovery-mode driver")
        body(
            "Windows needs Apple Mobile Device Support for recovery mode (this is what irecovery and futurerestore use). "
            "Install iTunes from apple.com or the Apple Devices app from the Microsoft Store, and connect the device once "
            "in normal mode so Windows installs the driver. Do NOT replace the Recovery Mode driver with Zadig."
        )

        heading("3.  Install WinUSB / libusbK for DFU mode")
        body(
            "checkm8 uses libusb, which cannot talk through Apple's DFU driver. Download Zadig from zadig.akeo.ie, run it as "
            "administrator, enable Options → List All Devices, select “Apple Mobile Device (DFU Mode)” with USB ID "
            "05AC:1227, choose WinUSB (or libusbK if checkm8 fails repeatedly) and click Replace Driver. "
            "This only changes the DFU-mode device (PID 1227); leave recovery mode alone."
        )

        heading("4.  Put the device into DFU mode")
        body(
            "iPhone 5s (Home button): connect the device to the PC, press and hold Power + Home for 10 seconds, then release "
            "Power while still holding Home for about 10 more seconds. The screen must stay completely black.\n"
            "iPad Air / iPad mini 2: same Home + Power method. If you see an Apple logo or a cable/computer icon, you are "
            "in the wrong mode — repeat the sequence.\n"
            "The Device card should show CONNECTED with your model, CPID 0x8960 and ECID."
        )

        heading("5.  Run the downgrade")
        body(
            "Wait for the signing check to turn green, then click Download IPSW (or Choose IPSW if you already have the "
            "iOS 10.3.3 14G60 Restore IPSW). Click Start Downgrade and leave the device alone until the tool reports success. "
            "The first boot after an erase can take several minutes."
        )

        heading("Troubleshooting")
        body(
            "• “PDFU driver not compatible” / no device in DFU: repeat the Zadig step; try libusbK and a different USB port.\n"
            "• checkm8 fails: unplug, re-enter DFU and retry. USB 2.0 ports and libusbK are the most reliable combination.\n"
            "• iBEC upload or ApNonce fails: install Apple Mobile Device Support / iTunes and re-enter DFU.\n"
            "• Signing is no longer available: Apple has stopped signing the 10.3.3 OTA; the tool cannot bypass that.\n"
            "• Unsupported device: only A7 iPhone 5s, iPad Air and iPad mini 2 have a signed 10.3.3 OTA. A5/A6/A8-A11 are not "
            "supported by this release."
        )

        driver_text = self.last_driver_info or "USB driver status will appear after the next scan."
        tk.Label(
            content,
            text="Current USB status:  " + driver_text,
            bg=PANEL,
            fg="#bcd6ff",
            font=(UI_FONT, 9),
            justify="left",
            anchor="w",
            wraplength=680,
            padx=10,
            pady=8,
        ).pack(fill="x", padx=12, pady=(10, 6))

        button_row = tk.Frame(win, bg=BG)
        button_row.grid(row=1, column=0, columnspan=2, sticky="ew", padx=18, pady=(0, 18))
        ttk.Button(
            button_row,
            text="Open Zadig website",
            style="Secondary.TButton",
            command=lambda: webbrowser.open("https://zadig.akeo.ie/"),
        ).pack(side="left")
        ttk.Button(
            button_row,
            text="Open ipsw.me",
            style="Secondary.TButton",
            command=lambda: webbrowser.open("https://ipsw.me/"),
        ).pack(side="left", padx=(8, 0))
        ttk.Button(button_row, text="Close", style="Primary.TButton", command=self._close_setup_guide).pack(side="right")

        win.protocol("WM_DELETE_WINDOW", self._close_setup_guide)

    def _close_setup_guide(self) -> None:
        if self.setup_window is not None:
            try:
                self.unbind_all("<MouseWheel>")
            except tk.TclError:
                pass
            try:
                self.setup_window.grab_release()
            except tk.TclError:
                pass
            self.setup_window.destroy()
            self.setup_window = None

    # -------------------------------------------------------- SHSH2 restore UI
    def _shsh_log(self, message: str) -> None:
        self.event_queue.put(("shsh_log", message))

    def _open_shsh_dialog(self) -> None:
        if self.shsh_window is not None and self.shsh_window.winfo_exists():
            self.shsh_window.lift()
            self.shsh_window.focus_force()
            return
        win = tk.Toplevel(self)
        self.shsh_window = win
        win.title("SHSH2 Restore - Checkm8 Downgrader")
        win.configure(bg=BG)
        win.geometry("820x800")
        win.minsize(760, 720)
        win.transient(self)
        win.grid_columnconfigure(0, weight=1)
        win.grid_rowconfigure(0, weight=1)

        outer = tk.Frame(win, bg=BG)
        outer.grid(row=0, column=0, sticky="nsew", padx=22, pady=18)
        outer.grid_columnconfigure(0, weight=1)

        tk.Label(outer, text="SHSH2 Restore  ·  A7–A10", bg=BG, fg=TEXT, font=(UI_FONT, 18, "bold"), anchor="w").grid(
            row=0, column=0, sticky="w"
        )
        tk.Label(
            outer,
            text=(
                "Restore a saved .shsh2 APTicket with futurerestore. This mode does not run checkm8: put the device in "
                "Recovery mode first and make sure its boot nonce matches the blob (for example, set the generator on a "
                "jailbroken device). Use target IPSW SEP/baseband, or supply a compatible signed SEP/baseband."
            ),
            bg=BG,
            fg=AMBER,
            font=(UI_FONT, 9),
            justify="left",
            anchor="w",
            wraplength=760,
        ).grid(row=1, column=0, sticky="ew", pady=(4, 10))

        form = tk.Frame(outer, bg=PANEL, highlightbackground=BORDER, highlightthickness=1)
        form.grid(row=2, column=0, sticky="ew")
        form.grid_columnconfigure(1, weight=1)

        def file_row(row: int, label: str, key: str, button_text: str, command) -> None:
            tk.Label(form, text=label, bg=PANEL, fg=MUTED, font=(UI_FONT, 9), anchor="w", width=17).grid(
                row=row, column=0, sticky="w", padx=(14, 8), pady=6
            )
            value = tk.Label(form, text="Not selected", bg=PANEL, fg=DIM, font=(UI_FONT, 9), anchor="w", justify="left", wraplength=500)
            value.grid(row=row, column=1, sticky="ew", pady=6)
            self.shsh_labels[key] = value
            ttk.Button(form, text=button_text, style="Secondary.TButton", command=command).grid(
                row=row, column=2, sticky="e", padx=(8, 14), pady=6
            )

        file_row(0, "SHSH2 blob", "blob", "Choose .shsh2...", self._shsh_choose_blob)
        file_row(1, "Target IPSW", "ipsw", "Choose .ipsw...", self._shsh_choose_ipsw)

        tk.Label(form, text="Target model", bg=PANEL, fg=MUTED, font=(UI_FONT, 9), anchor="w", width=17).grid(
            row=2, column=0, sticky="w", padx=(14, 8), pady=6
        )
        self.shsh_model_combo = ttk.Combobox(form, textvariable=self.shsh_model_var, state="readonly", values=[], font=(UI_FONT, 9))
        self.shsh_model_combo.grid(row=2, column=1, sticky="ew", pady=6, ipady=2)
        tk.Checkbutton(
            form,
            text="Wi-Fi only / skip baseband",
            variable=self.shsh_wifi_var,
            command=self._shsh_update_custom_label,
            bg=PANEL,
            fg=TEXT,
            activebackground=PANEL,
            activeforeground=TEXT,
            selectcolor=PANEL_2,
            highlightthickness=0,
            bd=0,
            font=(UI_FONT, 8),
        ).grid(row=2, column=2, sticky="e", padx=(8, 14), pady=6)

        tk.Label(
            form,
            text="Custom SEP / baseband (optional)",
            bg=PANEL,
            fg=MUTED,
            font=(UI_FONT, 9),
            anchor="w",
            width=17,
        ).grid(row=3, column=0, sticky="w", padx=(14, 8), pady=(10, 4))
        custom_buttons = tk.Frame(form, bg=PANEL)
        custom_buttons.grid(row=3, column=1, columnspan=2, sticky="w", pady=(10, 4))
        ttk.Button(custom_buttons, text="SEP/BB manifest...", style="Secondary.TButton", command=lambda: self._shsh_choose_custom("manifest")).pack(side="left")
        ttk.Button(custom_buttons, text="SEP .im4p...", style="Secondary.TButton", command=lambda: self._shsh_choose_custom("sep")).pack(side="left", padx=(6, 0))
        ttk.Button(custom_buttons, text="Baseband .bbfw...", style="Secondary.TButton", command=lambda: self._shsh_choose_custom("baseband")).pack(side="left", padx=(6, 0))
        ttk.Button(custom_buttons, text="Clear", style="Ghost.TButton", command=self._shsh_clear_custom).pack(side="left", padx=(6, 0))

        self.shsh_labels["custom"] = tk.Label(
            form, text="Using target IPSW SEP/baseband by default.", bg=PANEL, fg=DIM, font=(UI_FONT, 8), anchor="w", justify="left", wraplength=720
        )
        self.shsh_labels["custom"].grid(row=4, column=0, columnspan=3, sticky="ew", padx=14, pady=(0, 10))

        tk.Label(outer, text="ACTIVITY LOG", bg=BG, fg=MUTED, font=(UI_FONT, 8, "bold"), anchor="w").grid(
            row=3, column=0, sticky="w", pady=(12, 4)
        )
        log_frame = tk.Frame(outer, bg="#0c1425", highlightbackground=BORDER, highlightthickness=1)
        log_frame.grid(row=4, column=0, sticky="nsew")
        outer.grid_rowconfigure(4, weight=1)
        log_frame.grid_columnconfigure(0, weight=1)
        log_frame.grid_rowconfigure(0, weight=1)
        self.shsh_log_text = tk.Text(
            log_frame,
            bg="#0c1425",
            fg="#c9d6e9",
            relief="flat",
            bd=0,
            wrap="word",
            font=(MONO_FONT, 9),
            padx=10,
            pady=8,
            height=8,
            state="disabled",
            insertbackground=TEXT,
        )
        self.shsh_log_text.grid(row=0, column=0, sticky="nsew")
        self.shsh_log_text.tag_configure("error", foreground=RED)
        self.shsh_log_text.tag_configure("success", foreground=GREEN)
        self.shsh_log_text.tag_configure("warn", foreground=AMBER)
        sb = ttk.Scrollbar(log_frame, orient="vertical", command=self.shsh_log_text.yview, style="Vertical.TScrollbar")
        sb.grid(row=0, column=1, sticky="ns")
        self.shsh_log_text.configure(yscrollcommand=sb.set)

        buttons = tk.Frame(outer, bg=BG)
        buttons.grid(row=5, column=0, sticky="ew", pady=(12, 0))
        ttk.Button(buttons, text="Close", style="Secondary.TButton", command=self._close_shsh_dialog).pack(side="left")
        self.shsh_start_btn = ttk.Button(buttons, text="Start SHSH2 Restore", style="Success.TButton", command=self._shsh_start)
        self.shsh_start_btn.pack(side="right")
        self.shsh_start_btn.configure(state="disabled" if self.shsh_running else "normal")

        win.protocol("WM_DELETE_WINDOW", self._close_shsh_dialog)
        self._shsh_append_log("Choose a .shsh2 blob and the matching target IPSW.")

    def _shsh_append_log(self, message: str, tag: str | None = None) -> None:
        if self.shsh_log_text is None:
            return
        try:
            if not self.shsh_log_text.winfo_exists():
                return
        except tk.TclError:
            return
        if tag is None:
            low = message.lower()
            if "error" in low or "failed" in low or "not " in low or "missing" in low:
                tag = "error"
            elif "finished" in low or "complete" in low:
                tag = "success"
            elif "make sure" in low or "note" in low or "warning" in low:
                tag = "warn"
            else:
                tag = None
        self.shsh_log_text.configure(state="normal")
        self.shsh_log_text.insert("end", time.strftime("%H:%M:%S ") + message + "\n", tag)
        self.shsh_log_text.see("end")
        self.shsh_log_text.configure(state="disabled")

    def _shsh_choose_blob(self) -> None:
        if self.shsh_running:
            return
        chosen = filedialog.askopenfilename(
            parent=self.shsh_window,
            title="Choose SHSH2 blob",
            filetypes=[("SHSH blobs", "*.shsh2 *.shsh"), ("All files", "*.*")],
        )
        if not chosen:
            return
        try:
            info = shsh_restore.parse_shsh_blob(chosen)
        except shsh_restore.ShshError as exc:
            messagebox.showerror("Invalid SHSH2 blob", str(exc), parent=self.shsh_window)
            return
        self.shsh_blob_path = info.path
        self.shsh_labels["blob"].configure(
            text=f"{info.path.name}  ·  {_format_bytes(info.size)}  ·  generator {info.generator or '—'}", fg="#c9f1e0"
        )
        self._shsh_append_log(f"Loaded SHSH2: {info.path.name} (ApNonce {info.apnonce or 'not stored'}).")

    def _shsh_choose_ipsw(self) -> None:
        if self.shsh_running:
            return
        chosen = filedialog.askopenfilename(
            parent=self.shsh_window,
            title="Choose target restore IPSW",
            filetypes=[("IPSW firmware files", "*.ipsw"), ("All files", "*.*")],
        )
        if not chosen:
            return
        manifest, archive, meta, error = shsh_restore.inspect_target_ipsw(chosen)
        if error:
            messagebox.showerror("Invalid IPSW", error, parent=self.shsh_window)
            return
        assert archive is not None
        archive.close()
        supported = catalog.shsh_models_for_ipsw(meta.get("models", []))
        if not supported:
            messagebox.showerror(
                "No A7-A10 model in this IPSW",
                "This IPSW does not list any supported A7-A10 model. Models: " + ", ".join(meta.get("models", [])),
                parent=self.shsh_window,
            )
            return
        self.shsh_ipsw_path = Path(chosen)
        self.shsh_ipsw_manifest = manifest
        self.shsh_ipsw_meta = meta
        values = [f"{m.model}  ·  {m.name}  ({m.family})" for m in supported]
        self.shsh_model_combo.configure(values=values)
        self.shsh_model_var.set(values[0])
        matched = [m.model for m in supported]
        self.shsh_labels["ipsw"].configure(
            text=f"{self.shsh_ipsw_path.name}  ·  iOS {meta['version']} ({meta['build']})  ·  {', '.join(matched)}", fg="#c9f1e0"
        )
        self._shsh_append_log(f"Target IPSW: iOS {meta['version']} ({meta['build']}); models: {', '.join(matched)}.")

    def _shsh_choose_custom(self, kind: str) -> None:
        if self.shsh_running:
            return
        if kind == "manifest":
            chosen = filedialog.askopenfilename(
                parent=self.shsh_window, title="Choose SEP/baseband BuildManifest", filetypes=[("Plist files", "*.plist"), ("All files", "*.*")]
            )
            if chosen:
                self.shsh_custom_manifest = Path(chosen)
        elif kind == "sep":
            chosen = filedialog.askopenfilename(
                parent=self.shsh_window, title="Choose SEP firmware image", filetypes=[("Firmware images", "*.im4p"), ("All files", "*.*")]
            )
            if chosen:
                self.shsh_custom_sep = Path(chosen)
        elif kind == "baseband":
            chosen = filedialog.askopenfilename(
                parent=self.shsh_window, title="Choose baseband firmware", filetypes=[("Baseband firmware", "*.bbfw"), ("All files", "*.*")]
            )
            if chosen:
                self.shsh_custom_baseband = Path(chosen)
        self._shsh_update_custom_label()

    def _shsh_clear_custom(self) -> None:
        if self.shsh_running:
            return
        self.shsh_custom_manifest = None
        self.shsh_custom_sep = None
        self.shsh_custom_baseband = None
        self._shsh_update_custom_label()

    def _shsh_update_custom_label(self) -> None:
        label = self.shsh_labels.get("custom")
        if label is None:
            return
        parts = []
        if self.shsh_custom_manifest:
            parts.append("manifest=" + self.shsh_custom_manifest.name)
        if self.shsh_custom_sep:
            parts.append("SEP=" + self.shsh_custom_sep.name)
        if self.shsh_custom_baseband:
            parts.append("BB=" + self.shsh_custom_baseband.name)
        if parts:
            label.configure(text="Custom files: " + "  ·  ".join(parts), fg="#c9f1e0")
        else:
            label.configure(
                text="Using target IPSW SEP/baseband by default." + ("  Baseband skipped." if self.shsh_wifi_var.get() else ""),
                fg=DIM,
            )

    def _shsh_start(self) -> None:
        if self.shsh_running:
            return
        if self.shsh_blob_path is None or not self.shsh_blob_path.is_file():
            messagebox.showerror("SHSH2 blob required", "Choose a valid .shsh2 blob first.", parent=self.shsh_window)
            return
        if self.shsh_ipsw_path is None or not self.shsh_ipsw_path.is_file() or self.shsh_ipsw_manifest is None:
            messagebox.showerror("Target IPSW required", "Choose the matching target IPSW first.", parent=self.shsh_window)
            return
        selection = self.shsh_model_var.get()
        model = selection.split(" ", 1)[0] if selection else ""
        if not model or catalog.shsh_model(model) is None:
            messagebox.showerror("Target model required", "Choose the target model from the list.", parent=self.shsh_window)
            return
        if model not in self.shsh_ipsw_meta.get("models", []):
            messagebox.showerror("Model mismatch", f"{model} is not supported by the selected IPSW.", parent=self.shsh_window)
            return
        wifi_only = bool(self.shsh_wifi_var.get())
        custom_any = any((self.shsh_custom_manifest, self.shsh_custom_sep, self.shsh_custom_baseband))
        if custom_any:
            if self.shsh_custom_manifest is None or self.shsh_custom_sep is None:
                messagebox.showerror(
                    "Custom SEP files incomplete",
                    "When using custom SEP/baseband, choose both a SEP/BB BuildManifest and a SEP .im4p image. "
                    "A custom baseband .bbfw is also needed for cellular models.",
                    parent=self.shsh_window,
                )
                return
            if not wifi_only and self.shsh_custom_baseband is None:
                messagebox.showerror(
                    "Custom baseband required",
                    "Choose a custom baseband .bbfw or enable \"Wi-Fi only / skip baseband\".",
                    parent=self.shsh_window,
                )
                return
        if self.shsh_start_btn is not None:
            if not paths.tool_path("futurerestore.exe").is_file():
                messagebox.showerror("Missing futurerestore", "futurerestore.exe is missing from this build.", parent=self.shsh_window)
                return
        if not messagebox.askyesno(
            "Start SHSH2 restore?",
            f"This will ERASE all data on {model} and restore iOS {self.shsh_ipsw_meta.get('version')} "
            f"({self.shsh_ipsw_meta.get('build')}).\n\n"
            "The device must already be in Recovery mode with its live ApNonce matching the SHSH2 blob.\n"
            "Do not disconnect the device during the restore.\n\nContinue?",
            parent=self.shsh_window,
            icon="warning",
            default="no",
        ):
            return
        self.shsh_running = True
        if self.shsh_start_btn is not None:
            self.shsh_start_btn.configure(state="disabled")
        self._shsh_append_log("─" * 60)
        self._shsh_append_log(f"Starting SHSH2 restore for {model} with iOS {self.shsh_ipsw_meta.get('version')} ({self.shsh_ipsw_meta.get('build')}).")
        blob = self.shsh_blob_path
        ipsw_path = self.shsh_ipsw_path
        custom_manifest = self.shsh_custom_manifest if custom_any else None
        custom_sep = self.shsh_custom_sep if custom_any else None
        custom_baseband = self.shsh_custom_baseband if custom_any else None

        def worker() -> None:
            try:
                shsh_restore.run_shsh_restore(
                    ipsw_path,
                    blob,
                    model,
                    wifi_only,
                    custom_manifest,
                    custom_sep,
                    custom_baseband,
                    self._shsh_log,
                )
            except Exception as exc:
                self.event_queue.put(("shsh_done", False, str(exc) or type(exc).__name__))
            else:
                self.event_queue.put(("shsh_done", True, ""))

        threading.Thread(target=worker, daemon=True).start()

    def _handle_shsh_log(self, message: str) -> None:
        self._shsh_append_log(message)

    def _handle_shsh_done(self, ok: bool, error: str) -> None:
        self.shsh_running = False
        if self.shsh_start_btn is not None:
            try:
                if self.shsh_start_btn.winfo_exists():
                    self.shsh_start_btn.configure(state="normal")
            except tk.TclError:
                pass
        if ok:
            self._shsh_append_log("SHSH2 restore finished successfully.", "success")
            messagebox.showinfo(
                "SHSH2 restore complete",
                "futurerestore finished successfully. The device will reboot; first boot may take several minutes.",
                parent=self.shsh_window if self.shsh_window is not None else self,
            )
        else:
            self._shsh_append_log(f"ERROR: {error}", "error")
            messagebox.showerror(
                "SHSH2 restore failed",
                error + "\n\nCheck that the device is in Recovery mode, its live ApNonce matches the blob, and the "
                "SEP/baseband are compatible with the target firmware.",
                parent=self.shsh_window if self.shsh_window is not None else self,
            )

    def _close_shsh_dialog(self) -> None:
        if self.shsh_running:
            messagebox.showwarning(
                "Restore in progress",
                "A SHSH2 restore is running. Do not close this window until futurerestore finishes.",
                parent=self.shsh_window,
            )
            return
        if self.shsh_window is not None:
            try:
                self.shsh_window.destroy()
            except tk.TclError:
                pass
            self.shsh_window = None
            self.shsh_log_text = None
            self.shsh_start_btn = None
            self.shsh_model_combo = None

    # ----------------------------------------------------------- tethered info
    def _open_tethered_info(self) -> None:
        if self.tethered_window is not None and self.tethered_window.winfo_exists():
            self.tethered_window.lift()
            self.tethered_window.focus_force()
            return
        win = tk.Toplevel(self)
        self.tethered_window = win
        win.title("Tethered Downgrade - Checkm8 Downgrader")
        win.configure(bg=BG)
        win.geometry("700x520")
        win.transient(self)
        win.grid_columnconfigure(0, weight=1)
        tk.Label(win, text="Tethered Downgrade  ·  A7–A10", bg=BG, fg=TEXT, font=(UI_FONT, 17, "bold"), anchor="w").pack(
            fill="x", padx=24, pady=(22, 6)
        )
        text = (
            "Not available in this build.\n\n"
            "A tethered downgrade needs a custom boot chain that can be re-uploaded on every boot. For A7–A10 (64-bit) "
            "there is no reliable, general-purpose tethered restore flow that works across iOS versions; the practical "
            "checkm8 downgrade routes are:\n\n"
            "• OTA downgrade — A7 to iOS 10.3.3 while Apple signs that OTA (implemented in this app).\n"
            "• SHSH2 restore — A7–A10 to firmware for which you saved .shsh2 blobs with a matching boot nonce "
            "(implemented in this app with futurerestore).\n\n"
            "What is NOT possible right now:\n"
            "• A8–A11 older OTA downgrades without blobs — Apple no longer signs an older OTA for those devices.\n"
            "• A7–A10 blobless tethered downgrades — no supported universal boot chain is bundled here.\n"
            "• A7 iOS 13 via hardbird — hardbird_attack is a PongoOS TZ/SEP read-write proof of concept, not an "
            "end-to-end iOS 13 port. Research notes and the MIT-licensed module source are in "
            "docs/A7_IOS13_HARDBIRD.md in the repository; nothing is faked or wired into the restore flow.\n\n"
            "For research on tethered booting, see the checkm8 / pongoOS ecosystem and Legacy-iOS-Kit's device-specific "
            "guides. Do not expect arbitrary iOS versions on every A7–A10 device."
        )
        tk.Label(
            win,
            text=text,
            bg=PANEL,
            fg="#c9d6e9",
            font=(UI_FONT, 10),
            justify="left",
            anchor="nw",
            wraplength=640,
            padx=16,
            pady=14,
            highlightbackground=BORDER,
            highlightthickness=1,
        ).pack(fill="both", expand=True, padx=24, pady=(8, 12))
        ttk.Button(win, text="Close", style="Primary.TButton", command=lambda: self._close_tethered_info()).pack(
            anchor="e", padx=24, pady=(0, 18)
        )

    def _close_tethered_info(self) -> None:
        if self.tethered_window is not None:
            try:
                self.tethered_window.destroy()
            except tk.TclError:
                pass
            self.tethered_window = None

    # ---------------------------------------------------------------- workflow
    def _start_workflow(self) -> None:
        if self.busy or self.downloading or self.current_device is None or self.current_identity is None:
            return
        if not self.current_identity.supported or self.signing_state != "signed" or not self.ipsw_ready or self.ipsw_path is None:
            return
        device = self.current_device
        identity = self.current_identity
        target = catalog.target_for(identity.model)
        if target is None:
            return
        confirmed = messagebox.askyesno(
            "Start OTA downgrade?",
            f"This will ERASE all data on your {identity.name} ({identity.model}) and restore iOS {target.version} ({target.build}).\n\n"
            "Before you continue:\n"
            "• Keep the device connected in DFU mode — do not unplug it or close this app.\n"
            "• Make sure you have a backup and at least 4 GB of free disk space.\n"
            "• Use a direct USB port, not a hub or virtual machine.\n\n"
            "Continue with the downgrade?",
            parent=self,
            icon="warning",
            default="no",
        )
        if not confirmed:
            return
        ipsw_path = self.ipsw_path
        # Re-check the IPSW right before starting.
        try:
            ipsw.validate_ipsw_for_model(ipsw_path, identity.model)
        except ipsw.IpswError as exc:
            messagebox.showerror("IPSW problem", str(exc), parent=self)
            return

        self.busy = True
        self._reset_steps()
        self._set_step(0, "done", "Supported A7 device detected in DFU mode")
        self._set_progress(0)
        self._set_status("Starting downgrade...", ACCENT)
        self._append_log("─" * 64, "dim")
        self._append_log(f"Starting iOS 10.3.3 OTA downgrade for {identity.name} ({identity.model}), ECID {device.ecid_display}.")
        self._update_controls()

        def callbacks_log(line: str) -> None:
            self.event_queue.put(("workflow_log", line))

        def callbacks_step(index: int, state: str) -> None:
            self.event_queue.put(("workflow_step", index, state))

        def callbacks_progress(pct: int) -> None:
            self.event_queue.put(("workflow_progress", pct))

        callbacks = workflow.Callbacks(log=callbacks_log, step=callbacks_step, progress=callbacks_progress)

        def worker() -> None:
            current_step = {"index": None}

            def step(index: int, state: str) -> None:
                if state == "active":
                    current_step["index"] = index
                callbacks_step(index, state)

            wrapped = workflow.Callbacks(log=callbacks_log, step=step, progress=callbacks_progress)
            try:
                workflow.run_workflow(device, identity, ipsw_path, wrapped)
            except Exception as exc:
                message = str(exc) or f"{type(exc).__name__}"
                self.event_queue.put(("workflow_done", False, message, current_step["index"]))
            else:
                self.event_queue.put(("workflow_done", True, "", None))

        self.workflow_thread = threading.Thread(target=worker, daemon=True)
        self.workflow_thread.start()

    def _handle_workflow_step(self, index: int, state: str) -> None:
        self._set_step(index, state)
        if state == "active":
            self._set_status(f"Step {index + 1} of {len(STEP_TITLES)}: {STEP_TITLES[index]}", ACCENT)
            self._append_log(f"Step {index + 1}: {STEP_TITLES[index]}")

    def _handle_workflow_done(self, ok: bool, error: str, failed_step: int | None) -> None:
        self.busy = False
        self._last_device_key = None
        self.force_refresh.set()
        if ok:
            self._set_status("Restore complete", GREEN)
            self._set_progress(100)
            self._append_log("Restore finished successfully. The device will reboot now; first boot can take several minutes.")
            # Step states are already marked done by run_workflow.
            self._update_controls()
            messagebox.showinfo(
                "Downgrade complete",
                "iOS 10.3.3 was restored successfully.\n\n"
                "The device will reboot and the first boot can take several minutes. Keep it connected to power. "
                "If it boots to the setup screen, follow the on-screen setup. Activation may require a SIM card or Wi-Fi.",
                parent=self,
            )
        else:
            if failed_step is not None:
                self._set_step(failed_step, "error", "Failed - see the activity log")
            self._set_status("Downgrade failed", RED)
            self._append_log(f"ERROR: {error}", "error")
            self._update_controls()
            messagebox.showerror(
                "Downgrade failed",
                error + "\n\nReboot the device back into DFU mode, check the Setup Guide, and try again. "
                "The activity log above has the full output.",
                parent=self,
            )

    # ------------------------------------------------------------- event loop
    def _start_monitor(self) -> None:
        def monitor() -> None:
            last_key = None
            last_post = 0.0
            while not self.stop_event.is_set():
                if not self.busy and not self.downloading:
                    try:
                        result = devices.detect_dfu()
                        key = None
                        if result.device is not None and result.identity is not None:
                            key = (result.device.serial, result.identity.supported, result.identity.model, result.identity.reason, result.hint)
                        else:
                            key = (None, result.hint)
                        now = time.monotonic()
                        force = self.force_refresh.is_set()
                        if key != last_key or force or (now - last_post) > 6.0:
                            last_key = key
                            last_post = now
                            self.force_refresh.clear()
                            self.event_queue.put(("device", result, force))
                    except Exception:
                        pass
                self.stop_event.wait(1.0)

        self.monitor_thread = threading.Thread(target=monitor, daemon=True)
        self.monitor_thread.start()

    def _pump_events(self) -> None:
        if self.closed:
            return
        try:
            for _ in range(40):
                event = self.event_queue.get_nowait()
                kind = event[0]
                if kind == "device":
                    self._apply_device(event[1], force=event[2])
                elif kind == "online":
                    self._handle_online(event[1], event[2], event[3], event[4])
                elif kind == "download_progress":
                    self._handle_download_progress(event[1], event[2])
                elif kind == "download_done":
                    self._handle_download_done(event[1], event[2], event[3])
                elif kind == "workflow_log":
                    self._append_log(event[1])
                elif kind == "workflow_step":
                    self._handle_workflow_step(event[1], event[2])
                elif kind == "workflow_progress":
                    self._set_progress(event[1])
                elif kind == "workflow_done":
                    self._handle_workflow_done(event[1], event[2], event[3])
                elif kind == "shsh_log":
                    self._handle_shsh_log(event[1])
                elif kind == "shsh_done":
                    self._handle_shsh_done(event[1], event[2])
        except queue.Empty:
            pass
        except Exception:
            traceback.print_exc()
        self.after(80, self._pump_events)

    def _save_settings(self) -> None:
        try:
            self.app_settings["geometry"] = self.geometry()
        except tk.TclError:
            pass
        if self.ipsw_path is not None:
            self.app_settings["ipsw_path"] = str(self.ipsw_path)
        settings.save_settings(self.app_settings)

    def _on_close(self) -> None:
        if self.busy or self.shsh_running:
            messagebox.showwarning(
                "Restore in progress",
                "A restore is currently running. Do not close the app or unplug the device until it finishes.",
                parent=self,
            )
            return
        self.closed = True
        self.stop_event.set()
        self.download_cancel.set()
        self._save_settings()
        try:
            self._close_setup_guide()
            self._close_tethered_info()
        except Exception:
            pass
        self.destroy()


def enable_windows_dpi_awareness() -> None:
    if os.name != "nt":
        return
    try:
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            import ctypes

            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def run_gui() -> int:
    enable_windows_dpi_awareness()
    app = App()
    app.mainloop()
    return 0
