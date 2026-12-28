"""Tkinter + Matplotlib user interface for CLMCPLOT.

Reproduces MATLAB's two-window CLMCPLOT experience (``CLMCPLOT-Data`` on the
left and ``CLMCPLOT-Command`` on the right) while keeping all pure data I/O in
``clmcplot_io`` and all state transitions in ``clmcplot_state``.
"""

from __future__ import annotations

import ctypes
from datetime import datetime
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import tkinter as tk
from tkinter import filedialog, font as tkfont, messagebox, ttk
from typing import Callable

import matplotlib
from matplotlib.axes import Axes
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
from matplotlib.figure import Figure
from matplotlib.legend import Legend
from matplotlib.lines import Line2D
from matplotlib.text import Text
from matplotlib.ticker import MaxNLocator
import numpy as np

from clmcplot_io import (
    ClmcplotDataset,
    VarSpec,
    load_clmcplot_file,
    resolve_fast_open_path,
)
from clmcplot_state import (
    ActionResult,
    COMMAND_CLICK_TIMEOUT_S,
    ClmcplotState,
    PendingMode,
    SUBPLOT_CLICK_TIMEOUT_S,
)

# ---------------------------------------------------------------------------
# Exact MATLAB RGB -> Hex visual palette
# ---------------------------------------------------------------------------
BG_WINDOW = "#cccccc"      # [0.8, 0.8, 0.8]
BG_HEADER = "#ff8000"      # [1.0, 0.5, 0.0]
BG_WHITE = "#ffffff"       # [1.0, 1.0, 1.0]
FG_BLACK = "#000000"
FG_WHITE = "#ffffff"

BTN_PURPLE = "#804dcc"     # [0.5, 0.3, 0.8]
BTN_PURPLE_ACT = "#9466d9"
BTN_YELLOW = "#e6e680"     # [0.9, 0.9, 0.5]
BTN_YELLOW_ACT = "#f0f09e"
BTN_GREEN = "#4de680"      # [0.3, 0.9, 0.5]
BTN_GREEN_ACT = "#6eef99"
BTN_RED = "#e61a1a"        # [0.9, 0.1, 0.1]
BTN_RED_ACT = "#f23838"

CURSOR_COLOR = "#cc0000"   # [0.8, 0.0, 0.0]

STATUS_HINT_BG = "#fff3cd"
STATUS_HINT_FG = "#664d03"
STATUS_INFO_BG = "#d1e7dd"
STATUS_INFO_FG = "#0f5132"
STATUS_ERR_BG = "#f8d7da"
STATUS_ERR_FG = "#842029"

# Distinct curve colors consistent across Main and Zoom axes (avoiding #cc0000).
CURVE_COLORS: tuple[str, ...] = (
    "#0072bd",  # blue
    "#d95319",  # orange-red
    "#2ca02c",  # green
    "#7e2f8e",  # purple
    "#edb120",  # amber
    "#4dbeee",  # cyan
    "#a2142f",  # maroon
    "#7f7f7f",  # gray
    "#bcbd22",  # olive
    "#17becf",  # teal
)

# Above this row count, Zoom axes slice data to the visible window for speed.
LARGE_LOG_THRESHOLD = 10_000

# Data trace linewidth (matches MATLAB default 0.5 pt for crisp trajectory traces).
TRACE_LINE_WIDTH: float = 0.5

# Legend location mapping from MATLAB strings to Matplotlib loc strings.
LEGEND_LOC_MAP: dict[str, str] = {
    "NorthEast": "upper right",
    "NorthWest": "upper left",
}

# PendingMode -> (status hint template, timeout seconds or None for untimed step 2)
_MODE_HINT_SPEC: dict[PendingMode, tuple[str, float | None]] = {
    PendingMode.ADD_VAR: ("Click subplot: {var} (5s)", SUBPLOT_CLICK_TIMEOUT_S),
    PendingMode.CLEAR_PLOT: ("Click subplot to clear (5s)", SUBPLOT_CLICK_TIMEOUT_S),
    PendingMode.CLEAR_LAST: ("Click subplot: drop last (5s)", SUBPLOT_CLICK_TIMEOUT_S),
    PendingMode.PHASE_1: ("Phase Plot: click X var (6s)", COMMAND_CLICK_TIMEOUT_S),
    PendingMode.PHASE_2: ("Phase: X={var1}, click Y", None),
    PendingMode.DIFF: ("d/dt: click variable (6s)", COMMAND_CLICK_TIMEOUT_S),
    PendingMode.ADDSUB_1: ("Add/Sub: click 1st var (6s)", COMMAND_CLICK_TIMEOUT_S),
    PendingMode.ADDSUB_2: ("Add/Sub: {var1}, click 2nd", None),
    PendingMode.DELETE_VIEW: ("Delete View: click view (6s)", COMMAND_CLICK_TIMEOUT_S),
}

# Exact 6x3 button grid specification: (label, bg_hex, active_bg_hex, fg_hex, handler_name)
BUTTON_GRID_SPEC: tuple[tuple[tuple[str, str, str, str, str], ...], ...] = (
    (
        ("Print", BTN_PURPLE, BTN_PURPLE_ACT, FG_WHITE, "on_print"),
        ("Save", BTN_YELLOW, BTN_YELLOW_ACT, FG_BLACK, "on_save_png"),
        ("Add/Sub", BTN_YELLOW, BTN_YELLOW_ACT, FG_BLACK, "on_add_sub"),
    ),
    (
        ("Open ...", BTN_PURPLE, BTN_PURPLE_ACT, FG_WHITE, "on_open_dialog"),
        ("Zoom in", BTN_YELLOW, BTN_YELLOW_ACT, FG_BLACK, "on_zoom_in"),
        ("Zoom out", BTN_YELLOW, BTN_YELLOW_ACT, FG_BLACK, "on_zoom_out"),
    ),
    (
        ("Fast Open", BTN_PURPLE, BTN_PURPLE_ACT, FG_WHITE, "on_fast_open"),
        ("Phase Plot", BTN_YELLOW, BTN_YELLOW_ACT, FG_BLACK, "on_phase_plot"),
        ("d/dt", BTN_YELLOW, BTN_YELLOW_ACT, FG_BLACK, "on_diff"),
    ),
    (
        ("Legend", BTN_GREEN, BTN_GREEN_ACT, FG_BLACK, "on_toggle_legend"),
        ("Save View", BTN_GREEN, BTN_GREEN_ACT, FG_BLACK, "on_save_view"),
        ("Delete View", BTN_GREEN, BTN_GREEN_ACT, FG_BLACK, "on_delete_view"),
    ),
    (
        ("Clear", BTN_PURPLE, BTN_PURPLE_ACT, FG_WHITE, "on_clear_subplot"),
        ("Clear Last", BTN_PURPLE, BTN_PURPLE_ACT, FG_WHITE, "on_clear_last"),
        ("Clear All", BTN_PURPLE, BTN_PURPLE_ACT, FG_WHITE, "on_clear_all"),
    ),
    (
        ("Add Plot", BTN_PURPLE, BTN_PURPLE_ACT, FG_WHITE, "on_add_plot"),
        ("Del Plot", BTN_PURPLE, BTN_PURPLE_ACT, FG_WHITE, "on_del_plot"),
        ("Quit", BTN_RED, BTN_RED_ACT, FG_WHITE, "quit"),
    ),
)

COMMAND_WINDOW_WIDTH = 300
WM_TITLEBAR_ALLOWANCE = 42
WM_BORDER_GAP = 16
_XRANDR_MONITOR_RE = re.compile(
    r"^\s*\d+:\s+(\S+)\s+(\d+)(?:/\d+)?x(\d+)(?:/\d+)?\+(\d+)\+(\d+)"
)


# ---------------------------------------------------------------------------
# Pure layout & formatting helpers (unit-testable without a display)
# ---------------------------------------------------------------------------
def elide_middle(text: str, max_len: int) -> str:
    """Middle-truncate ``text`` to at most ``max_len`` characters using ``…``."""
    if max_len <= 0:
        return ""
    if len(text) <= max_len:
        return text
    if max_len <= 3:
        return text[:max_len]
    keep = max_len - 1
    head = (keep + 1) // 2
    tail = keep - head
    return f"{text[:head]}\u2026{text[-tail:]}" if tail > 0 else f"{text[:head]}\u2026"


def _truncate_hint_name(name: str, max_len: int = 15) -> str:
    if len(name) <= max_len:
        return name
    return f"{name[: max_len - 1]}\u2026"


def _parse_xrandr_monitors(output: str) -> list[tuple[int, int, int, int, bool]]:
    """Parse ``xrandr --listactivemonitors`` into ``(x, y, w, h, is_primary)``."""
    monitors: list[tuple[int, int, int, int, bool]] = []
    for line in output.splitlines():
        m = _XRANDR_MONITOR_RE.match(line)
        if not m:
            continue
        flags, w_s, h_s, x_s, y_s = m.groups()
        w, h, x, y = int(w_s), int(h_s), int(x_s), int(y_s)
        if w > 0 and h > 0:
            monitors.append((x, y, w, h, "*" in flags))
    return monitors


def _parse_net_workarea(output: str) -> tuple[int, int, int, int] | None:
    """Parse EWMH ``xprop -root -notype _NET_CURRENT_DESKTOP _NET_WORKAREA``."""
    desktop_idx = 0
    workarea_vals: list[int] = []
    for line in output.splitlines():
        if line.startswith("_NET_CURRENT_DESKTOP"):
            nums = [int(n) for n in re.findall(r"-?\d+", line)]
            if nums:
                desktop_idx = max(0, nums[0])
        elif line.startswith("_NET_WORKAREA"):
            workarea_vals = [int(n) for n in re.findall(r"-?\d+", line)]
    if len(workarea_vals) < 4:
        return None
    offset = desktop_idx * 4
    if offset + 4 > len(workarea_vals):
        offset = 0
    wx, wy, ww, wh = workarea_vals[offset : offset + 4]
    if ww <= 0 or wh <= 0:
        return None
    return (wx, wy, ww, wh)


def _intersect_rects(
    a: tuple[int, int, int, int], b: tuple[int, int, int, int]
) -> tuple[int, int, int, int] | None:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    x0 = max(ax, bx)
    y0 = max(ay, by)
    x1 = min(ax + aw, bx + bw)
    y1 = min(ay + ah, by + bh)
    if x1 <= x0 or y1 <= y0:
        return None
    return (x0, y0, x1 - x0, y1 - y0)


def _pick_target_monitor(
    monitors: list[tuple[int, int, int, int, bool]],
    pointer_xy: tuple[int, int] | None = None,
) -> tuple[int, int, int, int] | None:
    if not monitors:
        return None
    if pointer_xy is not None:
        px, py = pointer_xy
        if px >= 0 and py >= 0:
            for x, y, w, h, _ in monitors:
                if x <= px < x + w and y <= py < y + h:
                    return (x, y, w, h)
    for x, y, w, h, is_primary in monitors:
        if is_primary:
            return (x, y, w, h)
    x, y, w, h, _ = monitors[0]
    return (x, y, w, h)


def detect_usable_workarea(win: tk.Misc) -> tuple[int, int, int, int]:
    """Return toolbar/dock-safe ``(x, y, w, h)`` for the active monitor."""
    win.update_idletasks()
    screen_w = max(640, int(win.winfo_screenwidth()))
    screen_h = max(480, int(win.winfo_screenheight()))

    if sys.platform == "win32":
        try:
            class _Rect(ctypes.Structure):
                _fields_ = [
                    ("left", ctypes.c_long),
                    ("top", ctypes.c_long),
                    ("right", ctypes.c_long),
                    ("bottom", ctypes.c_long),
                ]

            rect = _Rect()
            if ctypes.windll.user32.SystemParametersInfoW(48, 0, ctypes.byref(rect), 0):
                ww = int(rect.right - rect.left)
                wh = int(rect.bottom - rect.top)
                if ww >= 480 and wh >= 360:
                    return (int(rect.left), int(rect.top), ww, wh)
        except Exception:
            pass

    if sys.platform == "darwin":
        top_reserve = 38  # covers both classic (25px) and notched (38px) menu bars
        eff_w = screen_w // 2 if screen_w > 2.6 * screen_h else screen_w
        dock_x, dock_y, dock_w, dock_h = _macos_dock_margins()
        return (
            dock_x,
            max(top_reserve, dock_y),
            max(480, eff_w - dock_x - dock_w),
            max(360, screen_h - max(top_reserve, dock_y) - dock_h),
        )

    # Linux / X11 / XWayland: query per-monitor bounds and EWMH _NET_WORKAREA.
    display = os.environ.get("DISPLAY")
    mon_rect: tuple[int, int, int, int] | None = None
    if display and shutil.which("xrandr") is not None:
        try:
            proc = subprocess.run(
                ["xrandr", "--listactivemonitors"],
                capture_output=True,
                text=True,
                timeout=1.0,
                check=False,
            )
            if proc.returncode == 0:
                pointer_xy = (int(win.winfo_pointerx()), int(win.winfo_pointery()))
                mon_rect = _pick_target_monitor(
                    _parse_xrandr_monitors(proc.stdout), pointer_xy=pointer_xy
                )
        except (OSError, subprocess.SubprocessError):
            mon_rect = None

    has_multi_monitor_fallback = False
    if mon_rect is None:
        eff_w = screen_w
        if eff_w > 2.6 * screen_h:
            eff_w = eff_w // 2
            has_multi_monitor_fallback = True
        mon_rect = (0, 0, eff_w, screen_h)

    wa_rect: tuple[int, int, int, int] | None = None
    if display and shutil.which("xprop") is not None:
        try:
            proc = subprocess.run(
                ["xprop", "-root", "-notype", "_NET_CURRENT_DESKTOP", "_NET_WORKAREA"],
                capture_output=True,
                text=True,
                timeout=1.0,
                check=False,
            )
            if proc.returncode == 0:
                wa_rect = _parse_net_workarea(proc.stdout)
        except (OSError, subprocess.SubprocessError):
            wa_rect = None

    if wa_rect is not None:
        if has_multi_monitor_fallback and wa_rect[2] > 2.6 * wa_rect[3]:
            wa_rect = (wa_rect[0], wa_rect[1], wa_rect[2] // 2, wa_rect[3])
        clipped = _intersect_rects(mon_rect, wa_rect)
        if clipped is not None and clipped[2] >= 480 and clipped[3] >= 360:
            return clipped

    # If a desktop session is active without _NET_WORKAREA (e.g. pure Wayland),
    # reserve conservative top/bottom panel clearance.
    if os.environ.get("XDG_CURRENT_DESKTOP") and mon_rect[3] >= 600:
        return (
            mon_rect[0],
            mon_rect[1] + 36,
            mon_rect[2],
            max(360, mon_rect[3] - 84),
        )
    return mon_rect


def compute_window_geometries(
    screen_w: int,
    screen_h: int,
    screensize: tuple[int, int, int, int]
    | tuple[tuple[int, int, int, int], tuple[int, int, int, int]]
    | None = None,
    workarea: tuple[int, int, int, int] | None = None,
) -> tuple[tuple[int, int, int, int], tuple[int, int, int, int]]:
    """Compute ``((data_w, data_h, data_x, data_y), (cmd_w, cmd_h, cmd_x, cmd_y))``.

    Places ``CLMCPLOT-Data`` on the left and the 300 px ``CLMCPLOT-Command``
    panel on the right inside ``workarea`` (or a single-monitor fallback derived
    from ``screen_w x screen_h``), leaving room for desktop toolbars/docks,
    window titlebars, and frame borders so the windows never clip or overlap.
    """
    if screensize is not None:
        if (
            len(screensize) == 2
            and isinstance(screensize[0], (tuple, list))
            and isinstance(screensize[1], (tuple, list))
        ):
            dx, dy, dw, dh = (int(v) for v in screensize[0])
            cx, cy, cw, ch = (int(v) for v in screensize[1])
            return (max(320, dw), max(240, dh), max(0, dx), max(0, dy)), (
                max(260, cw),
                max(440, ch),
                max(0, cx),
                max(0, cy),
            )
        if len(screensize) == 4:
            _, _, screen_w, screen_h = (int(v) for v in screensize)
            workarea = None

    if workarea is not None:
        wx, wy, ww, wh = (int(v) for v in workarea)
        ww = max(600, ww)
        wh = max(440, wh)
    else:
        wx, wy = 0, 0
        ww = max(640, int(screen_w))
        wh = max(480, int(screen_h))
        # Dual-monitor fallback when virtual screen spans >2.6x height (allows 21:9 ultrawides).
        if ww > 2.6 * wh:
            ww = ww // 2

    side_margin = 14 if ww >= 1100 else 6
    top_margin = 8 if wh >= 680 else 4
    bottom_margin = 10 if wh >= 680 else 4

    y_top = wy + top_margin
    usable_h = max(360, wh - top_margin - bottom_margin - WM_TITLEBAR_ALLOWANCE)
    h_cmd = usable_h
    h_data = usable_h

    w_cmd = COMMAND_WINDOW_WIDTH
    x_data = wx + side_margin
    x_cmd = wx + ww - w_cmd - side_margin
    w_data = max(320, x_cmd - x_data - WM_BORDER_GAP)
    if x_data + w_data + WM_BORDER_GAP > x_cmd:
        x_cmd = max(x_data + 260 + WM_BORDER_GAP, wx + ww - w_cmd - 4)
        if x_cmd + w_cmd > wx + ww:
            x_cmd = max(wx, wx + ww - w_cmd - 4)
        w_data = max(240, x_cmd - x_data - WM_BORDER_GAP)

    return (w_data, h_data, x_data, y_top), (w_cmd, h_cmd, x_cmd, y_top)


def subplot_tick_style(n_subplots: int) -> tuple[int, int]:
    """Return ``(tick_labelsize, max_y_bins)`` to avoid label overlap at high N."""
    if n_subplots <= 6:
        return 9, 5
    if n_subplots <= 9:
        return 8, 4
    return 7, 3


def compute_finite_ylim(values: np.ndarray) -> tuple[float, float]:
    """Compute a padded ``(y_lo, y_hi)`` range handling NaN/Inf and flat curves."""
    if values.size == 0:
        return (0.0, 1.0)
    finite = values[np.isfinite(values)]
    if finite.size == 0:
        return (0.0, 1.0)
    y_lo = float(np.min(finite))
    y_hi = float(np.max(finite))
    if y_hi == y_lo:
        pad = max(1.0, abs(y_lo) * 0.1) if y_lo != 0.0 else 1.0
        return (y_lo - pad, y_hi + pad)
    pad = 0.05 * (y_hi - y_lo)
    return (y_lo - pad, y_hi + pad)


def _macos_dock_margins() -> tuple[int, int, int, int]:
    """Return ``(left, top, right, bottom)`` pixels reserved for the macOS Dock."""
    try:
        auto = subprocess.run(
            ["defaults", "read", "com.apple.dock", "autohide"],
            capture_output=True,
            text=True,
            timeout=0.5,
            check=False,
        )
        if auto.returncode == 0 and auto.stdout.strip() == "1":
            return (0, 0, 0, 0)
        orient = subprocess.run(
            ["defaults", "read", "com.apple.dock", "orientation"],
            capture_output=True,
            text=True,
            timeout=0.5,
            check=False,
        )
        side = orient.stdout.strip().lower() if orient.returncode == 0 else "bottom"
    except (OSError, subprocess.SubprocessError):
        side = "bottom"

    reserve = 74
    if side == "left":
        return (reserve, 0, 0, 0)
    if side == "right":
        return (0, 0, reserve, 0)
    return (0, 0, 0, reserve)


def _open_file_in_viewer(path: Path) -> str | None:
    """Open a generated PDF in the OS default viewer; return error text or ``None``."""
    if sys.platform == "darwin":
        opener = shutil.which("open")
        if opener is None:
            return "macOS 'open' command not found"
        try:
            subprocess.Popen([opener, str(path)])
            return None
        except OSError as exc:
            return f"Viewer failed: {exc}"
    if sys.platform == "win32":
        startfile = getattr(os, "startfile", None)
        if startfile is None:
            return "os.startfile unavailable"
        try:
            startfile(str(path))
            return None
        except OSError as exc:
            return f"Viewer failed: {exc}"
    opener = shutil.which("xdg-open")
    if opener is None:
        return "xdg-open not found"
    try:
        subprocess.Popen([opener, str(path)])
        return None
    except OSError as exc:
        return f"Viewer failed: {exc}"


def _make_grid_button(
    parent: tk.Misc,
    label: str,
    bg_hex: str,
    act_hex: str,
    fg_hex: str,
    font: tkfont.Font,
    handler: Callable[[], None],
) -> tk.Widget:
    """Create a colored command-grid button (uses Label on macOS Aqua where Button ignores bg)."""
    if sys.platform != "darwin":
        return tk.Button(
            parent,
            text=label,
            bg=bg_hex,
            activebackground=act_hex,
            fg=fg_hex,
            activeforeground=fg_hex,
            font=font,
            relief="raised",
            bd=1,
            padx=2,
            pady=4,
            takefocus=0,
            command=handler,
        )

    btn = tk.Label(
        parent,
        text=label,
        bg=bg_hex,
        fg=fg_hex,
        font=font,
        relief="raised",
        bd=1,
        padx=4,
        pady=4,
        anchor="center",
    )

    def _on_enter(_event: tk.Event) -> None:
        btn.configure(bg=act_hex)

    def _on_leave(_event: tk.Event) -> None:
        btn.configure(bg=bg_hex, relief="raised")

    def _on_press(_event: tk.Event) -> None:
        btn.configure(relief="sunken")

    def _on_release(event: tk.Event) -> None:
        btn.configure(relief="raised")
        if 0 <= event.x < btn.winfo_width() and 0 <= event.y < btn.winfo_height():
            handler()

    btn.bind("<Enter>", _on_enter)
    btn.bind("<Leave>", _on_leave)
    btn.bind("<ButtonPress-1>", _on_press)
    btn.bind("<ButtonRelease-1>", _on_release)
    btn.invoke = handler  # type: ignore[attr-defined]
    return btn


def detect_default_cups_printer() -> str | None:
    """Return the default CUPS printer name via ``lpstat -d``, or ``None``."""
    if shutil.which("lpstat") is None:
        return None
    if shutil.which("lp") is None and shutil.which("lpr") is None:
        return None
    try:
        proc = subprocess.run(
            ["lpstat", "-d"],
            capture_output=True,
            text=True,
            timeout=2.0,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    # Typical output: "system default destination: Office_LaserJet"
    for line in proc.stdout.splitlines():
        if ":" in line:
            _, name = line.split(":", 1)
            name = name.strip()
            if name and "no system default" not in line.lower():
                return name
    return None


# ---------------------------------------------------------------------------
# Lightweight modal dialogs
# ---------------------------------------------------------------------------
class _ModalDialog(tk.Toplevel):
    """Base centered modal Tk dialog with Escape-to-cancel support."""

    def __init__(self, parent: tk.Misc, title: str) -> None:
        super().__init__(parent)
        self.title(title)
        self.transient(parent)
        self.resizable(False, False)
        self.configure(bg=BG_WINDOW)
        self.protocol("WM_DELETE_WINDOW", self._on_cancel)
        self.bind("<Escape>", lambda _e: self._on_cancel())
        self.result: object = None

    def _center_and_wait(self, parent: tk.Misc) -> None:
        self.update_idletasks()
        pw = parent.winfo_width()
        ph = parent.winfo_height()
        px = parent.winfo_rootx()
        py = parent.winfo_rooty()
        dw = self.winfo_reqwidth()
        dh = self.winfo_reqheight()
        work_x, work_y, work_w, work_h = getattr(
            parent.winfo_toplevel(),
            "_clmc_workarea",
            (0, 0, self.winfo_screenwidth(), self.winfo_screenheight()),
        )
        max_x = max(work_x, work_x + work_w - dw - 8)
        max_y = max(work_y, work_y + work_h - dh - WM_TITLEBAR_ALLOWANCE)
        x = min(max(work_x, px + (pw - dw) // 2), max_x)
        y = min(max(work_y, py + (ph - dh) // 2), max_y)
        self.geometry(f"+{x}+{y}")
        self.grab_set()
        self.wait_window(self)

    def _on_cancel(self) -> None:
        self.result = None
        self.destroy()


class _DiffDialog(_ModalDialog):
    """Modal dialog for differentiation filter order & normalized cutoff."""

    def __init__(self, parent: tk.Misc, var_label: str) -> None:
        super().__init__(parent, "Differentiation Filter Options")
        self.result: tuple[int, float] | None = None

        frame = tk.Frame(self, bg=BG_WINDOW, padx=12, pady=10)
        frame.pack(fill="both", expand=True)

        tk.Label(
            frame,
            text=f"Differentiate: {var_label}",
            bg=BG_WINDOW,
            fg=FG_BLACK,
            anchor="w",
        ).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 8))

        tk.Label(
            frame, text="Filter order:", bg=BG_WINDOW, fg=FG_BLACK, anchor="w"
        ).grid(row=1, column=0, sticky="w", pady=3)
        self._order_var = tk.StringVar(value="2")
        order_entry = tk.Entry(
            frame,
            textvariable=self._order_var,
            width=14,
            bg=BG_WHITE,
            fg=FG_BLACK,
            insertbackground=FG_BLACK,
        )
        order_entry.grid(row=1, column=1, sticky="ew", padx=(8, 0), pady=3)

        tk.Label(
            frame,
            text="Filter cutoff (0-1 of Nyquist; 0=none):",
            bg=BG_WINDOW,
            fg=FG_BLACK,
            anchor="w",
        ).grid(row=2, column=0, sticky="w", pady=3)
        self._cutoff_var = tk.StringVar(value="0.2")
        cutoff_entry = tk.Entry(
            frame,
            textvariable=self._cutoff_var,
            width=14,
            bg=BG_WHITE,
            fg=FG_BLACK,
            insertbackground=FG_BLACK,
        )
        cutoff_entry.grid(row=2, column=1, sticky="ew", padx=(8, 0), pady=3)

        btn_row = tk.Frame(frame, bg=BG_WINDOW)
        btn_row.grid(row=3, column=0, columnspan=2, sticky="e", pady=(10, 0))
        tk.Button(btn_row, text="Cancel", width=8, command=self._on_cancel).pack(
            side="right", padx=(6, 0)
        )
        tk.Button(btn_row, text="OK", width=8, command=self._on_ok).pack(side="right")

        self.bind("<Return>", lambda _e: self._on_ok())
        order_entry.focus_set()
        order_entry.select_range(0, tk.END)
        self._center_and_wait(parent)

    def _on_ok(self) -> None:
        try:
            order_f = float(self._order_var.get().strip())
            cutoff = float(self._cutoff_var.get().strip())
        except ValueError:
            messagebox.showwarning(
                "Invalid Input",
                "Filter order and cutoff frequency must be numeric.",
                parent=self,
            )
            return
        if (
            not np.isfinite(order_f)
            or not np.isfinite(cutoff)
            or order_f < 0
            or order_f != int(order_f)
            or cutoff < 0
        ):
            messagebox.showwarning(
                "Invalid Input",
                "Filter order must be a non-negative integer and cutoff must be non-negative.",
                parent=self,
            )
            return
        if cutoff >= 1.0:
            messagebox.showwarning(
                "Invalid Cutoff",
                "Filter cutoff must be strictly less than 1.0 "
                "(normalized to Nyquist frequency), or 0 for unfiltered d/dt.",
                parent=self,
            )
            return
        self.result = (int(order_f), cutoff)
        self.destroy()


class _AddSubDialog(_ModalDialog):
    """Modal dialog asking whether to add (+) or subtract (-) two variables."""

    def __init__(self, parent: tk.Misc, name1: str, name2: str) -> None:
        super().__init__(parent, "Input")
        self.result: str | None = None

        frame = tk.Frame(self, bg=BG_WINDOW, padx=14, pady=12)
        frame.pack(fill="both", expand=True)

        tk.Label(
            frame,
            text=f"Add or Subtract?\n{name1}   ?   {name2}",
            bg=BG_WINDOW,
            fg=FG_BLACK,
            justify="center",
        ).pack(pady=(0, 12))

        btn_row = tk.Frame(frame, bg=BG_WINDOW)
        btn_row.pack()
        tk.Button(
            btn_row, text="+", width=7, command=lambda: self._choose("+")
        ).pack(side="left", padx=4)
        sub_btn = tk.Button(
            btn_row,
            text="-",
            width=7,
            default="active",
            command=lambda: self._choose("-"),
        )
        sub_btn.pack(side="left", padx=4)
        tk.Button(btn_row, text="Cancel", width=7, command=self._on_cancel).pack(
            side="left", padx=4
        )

        self.bind("<Return>", lambda _e: self._choose("-"))
        self.bind("+", lambda _e: self._choose("+"))
        self.bind("-", lambda _e: self._choose("-"))
        sub_btn.focus_set()
        self._center_and_wait(parent)

    def _choose(self, op: str) -> None:
        self.result = op
        self.destroy()


class _SaveViewDialog(_ModalDialog):
    """Modal dialog prompting for a saved view name."""

    def __init__(self, parent: tk.Misc, default_name: str) -> None:
        super().__init__(parent, "Input")
        self.result: str | None = None

        frame = tk.Frame(self, bg=BG_WINDOW, padx=12, pady=10)
        frame.pack(fill="both", expand=True)

        tk.Label(frame, text="View Name:", bg=BG_WINDOW, fg=FG_BLACK, anchor="w").pack(
            fill="x", pady=(0, 4)
        )
        self._var = tk.StringVar(value=default_name)
        entry = tk.Entry(
            frame,
            textvariable=self._var,
            width=28,
            bg=BG_WHITE,
            fg=FG_BLACK,
            insertbackground=FG_BLACK,
        )
        entry.pack(fill="x", pady=(0, 10))

        btn_row = tk.Frame(frame, bg=BG_WINDOW)
        btn_row.pack(fill="x")
        tk.Button(btn_row, text="Cancel", width=8, command=self._on_cancel).pack(
            side="right", padx=(6, 0)
        )
        tk.Button(btn_row, text="OK", width=8, command=self._on_ok).pack(side="right")

        self.bind("<Return>", lambda _e: self._on_ok())
        entry.focus_set()
        entry.select_range(0, tk.END)
        self._center_and_wait(parent)

    def _on_ok(self) -> None:
        name = self._var.get().strip()
        if not name:
            messagebox.showwarning("Invalid Name", "View name cannot be empty.", parent=self)
            return
        self.result = name
        self.destroy()


class _PrintDialog(_ModalDialog):
    """Practical Linux Print dialog supporting CUPS, Save PDF, and PDF viewer."""

    def __init__(self, parent: tk.Misc, default_printer: str | None) -> None:
        super().__init__(parent, "Print CLMCPLOT-Data")
        self.result: str | None = None

        frame = tk.Frame(self, bg=BG_WINDOW, padx=14, pady=12)
        frame.pack(fill="both", expand=True)

        printer_text = (
            f"Default CUPS printer: {default_printer}"
            if default_printer
            else "No default CUPS printer detected (lpstat -d)."
        )
        tk.Label(frame, text=printer_text, bg=BG_WINDOW, fg=FG_BLACK, anchor="w").pack(
            fill="x", pady=(0, 10)
        )

        btn_row = tk.Frame(frame, bg=BG_WINDOW)
        btn_row.pack(fill="x")

        print_btn = tk.Button(
            btn_row,
            text="Print",
            width=10,
            state=("normal" if default_printer else "disabled"),
            command=lambda: self._choose("cups"),
        )
        print_btn.pack(side="left", padx=(0, 6))

        tk.Button(
            btn_row,
            text="Save PDF...",
            width=11,
            command=lambda: self._choose("pdf"),
        ).pack(side="left", padx=(0, 6))

        tk.Button(
            btn_row,
            text="Open Viewer",
            width=11,
            command=lambda: self._choose("viewer"),
        ).pack(side="left", padx=(0, 6))

        tk.Button(btn_row, text="Cancel", width=8, command=self._on_cancel).pack(
            side="left"
        )

        self._center_and_wait(parent)

    def _choose(self, action: str) -> None:
        self.result = action
        self.destroy()


# ---------------------------------------------------------------------------
# Main two-window CLMCPLOT application
# ---------------------------------------------------------------------------
class ClmcplotApp:
    """Two-window Tkinter + Matplotlib implementation of MATLAB ``clmcplot``."""

    def __init__(
        self,
        base_dir: str | Path | None = None,
        n_subplots: int = 6,
        screensize: tuple[int, int, int, int]
        | tuple[tuple[int, int, int, int], tuple[int, int, int, int]]
        | None = None,
        root: tk.Tk | None = None,
    ) -> None:
        self.state = ClmcplotState(base_dir=base_dir, n_subplots=n_subplots)
        self._last_open_dir: Path = self.state.base_dir
        self._closed: bool = False
        self._status_timer_id: str | None = None
        self._phase_windows: list[tk.Toplevel] = []
        self._temp_files: list[Path] = []
        self._suptitle: Text | None = None

        # Single Tk root owns CLMCPLOT-Command; CLMCPLOT-Data is a Toplevel.
        self.cmd_win: tk.Tk = root if root is not None else tk.Tk()
        self.data_win: tk.Toplevel = tk.Toplevel(self.cmd_win)

        # Compute side-by-side placement inside usable monitor workarea (avoiding panels/docks).
        screen_w = self.cmd_win.winfo_screenwidth()
        screen_h = self.cmd_win.winfo_screenheight()
        workarea = detect_usable_workarea(self.cmd_win)
        setattr(self.cmd_win, "_clmc_workarea", workarea)
        setattr(self.data_win, "_clmc_workarea", workarea)
        data_geom, cmd_geom = compute_window_geometries(
            screen_w, screen_h, screensize=screensize, workarea=workarea
        )

        # Pick crisp monospace & UI fonts; headers, listings & buttons use comfortable readable sizes.
        self._header_font = tkfont.Font(
            root=self.cmd_win, family="TkDefaultFont", size=10, weight="bold"
        )
        self._btn_font = self._select_button_font(preferred_size=10, fallback_size=9)
        self._mono_font = self._select_mono_font(preferred_size=9, fallback_size=8)
        self._list_font = self._select_mono_font(
            preferred_size=10, fallback_size=9, max_chars=32
        )

        # Matplotlib artist tracking (rebuilt only on subplot count change)
        self._main_axes: list[Axes] = []
        self._zoom_axes: list[Axes] = []
        self._axes_lookup: dict[Axes, tuple[int, bool]] = {}
        self._main_lines: list[list[Line2D]] = []
        self._zoom_lines: list[list[Line2D]] = []
        self._main_cursors: list[Line2D] = []
        self._zoom_cursors: list[Line2D] = []
        self._legends: list[Legend | None] = []

        # Public widget references
        self.buttons: dict[str, tk.Widget] = {}
        self.filter_var = tk.StringVar(master=self.cmd_win, value="")

        # Build both windows
        self._build_command_window(cmd_geom)
        self._build_data_window(data_geom)

        # Bind lifecycle teardown on BOTH windows
        self.cmd_win.protocol("WM_DELETE_WINDOW", self.quit)
        self.data_win.protocol("WM_DELETE_WINDOW", self.quit)

        # Global keyboard bindings ('f'/'b' stepping + Escape cancel)
        self.data_win.bind("<KeyPress>", self._on_key_press)
        self.cmd_win.bind("<KeyPress>", self._on_key_press)

        # Initial population
        self._refresh_view_listbox(select_idx=0)
        self._rebuild_subplots()
        self._refresh_status_bar()
        self.canvas.draw_idle()

    # ------------------------------------------------------------------
    # Font selection & window construction
    # ------------------------------------------------------------------
    def _select_button_font(
        self,
        preferred_size: int = 10,
        fallback_size: int = 9,
    ) -> tkfont.Font:
        """Select bold button font at ``preferred_size`` if the widest label fits cleanly."""
        font = tkfont.Font(
            root=self.cmd_win,
            family="TkDefaultFont",
            size=preferred_size,
            weight="bold",
        )
        if font.measure("Delete View") <= 82:
            return font
        return tkfont.Font(
            root=self.cmd_win,
            family="TkDefaultFont",
            size=fallback_size,
            weight="bold",
        )

    def _select_mono_font(
        self,
        preferred_size: int = 9,
        fallback_size: int = 8,
        max_chars: int = 37,
    ) -> tkfont.Font:
        """Select monospace font at ``preferred_size`` if ``max_chars`` fit in ~264px."""
        available = set(tkfont.families(self.cmd_win))
        family = "TkFixedFont"
        for candidate in ("DejaVu Sans Mono", "Menlo", "Monaco"):
            if candidate in available:
                family = candidate
                break
        probe = "M" * max_chars
        font = tkfont.Font(root=self.cmd_win, family=family, size=preferred_size)
        if font.measure(probe) <= 264:
            return font
        return tkfont.Font(root=self.cmd_win, family=family, size=fallback_size)

    def _build_command_window(self, geom: tuple[int, int, int, int]) -> None:
        w, h, x, y = geom
        self.cmd_win.title("CLMCPLOT-Command")
        self.cmd_win.configure(bg=BG_WINDOW)
        self.cmd_win.geometry(f"{w}x{h}+{x}+{y}")
        self.cmd_win.resizable(False, True)
        self.cmd_win.minsize(COMMAND_WINDOW_WIDTH, min(520, h))

        # 1. Top orange "Variables" header (nptr)
        self.var_header = tk.Label(
            self.cmd_win,
            text="Variables",
            bg=BG_HEADER,
            fg=FG_BLACK,
            font=self._header_font,
            anchor="center",
        )
        self.var_header.pack(side="top", fill="x", padx=10, pady=(4, 2))

        # 2. Live filter Entry (fptr)
        self.filter_entry = tk.Entry(
            self.cmd_win,
            textvariable=self.filter_var,
            bg=BG_WHITE,
            fg=FG_BLACK,
            insertbackground=FG_BLACK,
            font=self._mono_font,
            relief="sunken",
            bd=1,
        )
        self.filter_entry.pack(side="top", fill="x", padx=10, pady=(0, 2))
        self.filter_var.trace_add("write", self._on_filter_changed)
        self.filter_entry.bind("<Return>", self._on_filter_return)

        # Pack bottom controls bottom-up before expandable var_frame so only Variables shrinks on small screens.
        # 7. Bottom status bar (tptr)
        self.status_label = tk.Label(
            self.cmd_win,
            text="time=  0.0000  tick=    1",
            bg=BG_WHITE,
            fg=FG_BLACK,
            font=self._mono_font,
            relief="sunken",
            bd=1,
            anchor="center",
        )
        self.status_label.pack(side="bottom", fill="x", padx=10, pady=(0, 6))

        # 6. Exact 6x3 Button Grid
        btn_frame = tk.Frame(self.cmd_win, bg=BG_WINDOW)
        btn_frame.pack(side="bottom", fill="x", padx=8, pady=(0, 4))
        for col in range(3):
            btn_frame.columnconfigure(col, weight=1, uniform="clmc_btn")

        for row_idx, row_spec in enumerate(BUTTON_GRID_SPEC):
            for col_idx, (label, bg_hex, act_hex, fg_hex, handler_name) in enumerate(
                row_spec
            ):
                handler: Callable[[], None] = getattr(self, handler_name)
                btn = _make_grid_button(
                    btn_frame,
                    label=label,
                    bg_hex=bg_hex,
                    act_hex=act_hex,
                    fg_hex=fg_hex,
                    font=self._btn_font,
                    handler=handler,
                )
                btn.grid(row=row_idx, column=col_idx, sticky="ew", padx=3, pady=2)
                self.buttons[label] = btn

        # 5. Views Listbox (vptr) + vertical scrollbar (10 lines)
        view_frame = tk.Frame(self.cmd_win, bg=BG_WINDOW)
        view_frame.pack(side="bottom", fill="x", padx=10, pady=(0, 5))

        self.view_listbox = tk.Listbox(
            view_frame,
            height=10,
            bg=BG_WHITE,
            fg=FG_BLACK,
            font=self._list_font,
            justify="center",
            selectmode=tk.BROWSE,
            exportselection=False,
            activestyle="none",
            relief="sunken",
            bd=1,
        )
        view_scroll = tk.Scrollbar(
            view_frame, orient="vertical", width=12, command=self.view_listbox.yview
        )
        self.view_listbox.configure(yscrollcommand=view_scroll.set)
        self.view_listbox.pack(side="left", fill="both", expand=True)
        view_scroll.pack(side="right", fill="y")

        self.view_listbox.bind("<ButtonRelease-1>", self._on_viewlist_click)
        self.view_listbox.bind("<Return>", self._on_viewlist_key_activate)
        self.view_listbox.bind("<space>", self._on_viewlist_key_activate)

        # 4. Orange "Views" header
        self.views_header = tk.Label(
            self.cmd_win,
            text="Views",
            bg=BG_HEADER,
            fg=FG_BLACK,
            font=self._header_font,
            anchor="center",
        )
        self.views_header.pack(side="bottom", fill="x", padx=10, pady=(0, 1))

        # 3. Variable Listbox (lptr) + vertical & slim horizontal scrollbars
        var_frame = tk.Frame(self.cmd_win, bg=BG_WINDOW)
        var_frame.pack(side="top", fill="both", expand=True, padx=10, pady=(0, 4))
        var_frame.rowconfigure(0, weight=1)
        var_frame.columnconfigure(0, weight=1)

        self.var_listbox = tk.Listbox(
            var_frame,
            height=2,
            bg=BG_WHITE,
            fg=FG_BLACK,
            font=self._list_font,
            selectmode=tk.BROWSE,
            exportselection=False,
            activestyle="none",
            relief="sunken",
            bd=1,
        )
        var_vscroll = tk.Scrollbar(
            var_frame, orient="vertical", width=12, command=self.var_listbox.yview
        )
        var_hscroll = tk.Scrollbar(
            var_frame, orient="horizontal", width=10, command=self.var_listbox.xview
        )
        self.var_listbox.configure(
            yscrollcommand=var_vscroll.set, xscrollcommand=var_hscroll.set
        )
        self.var_listbox.grid(row=0, column=0, sticky="nsew")
        var_vscroll.grid(row=0, column=1, sticky="ns")
        var_hscroll.grid(row=1, column=0, sticky="ew")

        # Bind ButtonRelease-1 so re-clicking an already-selected item fires!
        self.var_listbox.bind("<ButtonRelease-1>", self._on_varlist_click)
        self.var_listbox.bind("<Return>", self._on_varlist_key_activate)
        self.var_listbox.bind("<space>", self._on_varlist_key_activate)

    def _build_data_window(self, geom: tuple[int, int, int, int]) -> None:
        w, h, x, y = geom
        self.data_win.title("CLMCPLOT-Data")
        self.data_win.configure(bg=BG_WINDOW)
        self.data_win.geometry(f"{w}x{h}+{x}+{y}")
        self.data_win.resizable(True, True)
        self.data_win.minsize(480, 360)

        dpi = 100.0
        self.fig = Figure(figsize=(w / dpi, h / dpi), dpi=dpi, facecolor=BG_WINDOW)
        self.canvas = FigureCanvasTkAgg(self.fig, master=self.data_win)
        self.canvas_widget = self.canvas.get_tk_widget()
        self.canvas_widget.configure(bg=BG_WINDOW, highlightthickness=0)
        self.canvas_widget.pack(fill="both", expand=True)

        self._mpl_click_cid = self.canvas.mpl_connect(
            "button_press_event", self._on_canvas_click
        )

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------
    def run(self) -> None:
        """Start the Tkinter event loop."""
        self.cmd_win.mainloop()

    def quit(self) -> None:
        """Cleanly close both windows, phase plots, timers, and temp PDFs."""
        if self._closed:
            return
        self._closed = True
        self._cancel_status_timer()

        for tmp_path in list(self._temp_files):
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass
        self._temp_files.clear()

        for win in list(self._phase_windows):
            try:
                if win.winfo_exists():
                    win.destroy()
            except tk.TclError:
                pass
        self._phase_windows.clear()

        try:
            if self.data_win.winfo_exists():
                self.data_win.destroy()
        except tk.TclError:
            pass
        try:
            if self.cmd_win.winfo_exists():
                self.cmd_win.quit()
                self.cmd_win.destroy()
        except tk.TclError:
            pass

    # ------------------------------------------------------------------
    # Subplot construction & fast artist updates
    # ------------------------------------------------------------------
    def _clear_export_title(self) -> None:
        """Remove any figure suptitle / top-axes title left from Save/Print."""
        if self._suptitle is not None:
            try:
                self._suptitle.remove()
            except ValueError:
                pass
            self._suptitle = None
        if getattr(self.fig, "_suptitle", None) is not None:
            try:
                self.fig._suptitle.remove()
            except ValueError:
                pass
            self.fig._suptitle = None
        if self._main_axes:
            self._main_axes[-1].set_title("")

    def _set_export_title(self, title_text: str) -> None:
        """Set a full-width centered figure suptitle safe from left clipping."""
        self._clear_export_title()
        with matplotlib.rc_context({"text.parse_math": False}):
            self._suptitle = self.fig.suptitle(
                title_text, fontsize=10, y=0.988, parse_math=False
            )

    def _rebuild_subplots(self) -> None:
        """Create ``n_subplots`` Main+Zoom axis pairs stacked bottom-to-top."""
        self._suptitle = None
        self.fig.clear()
        n = self.state.n_subplots
        tick_size, max_y_bins = subplot_tick_style(n)
        x_main = self.state.xlim_main
        x_zoom = self.state.xlim_zoom
        t_cur = self.state.cursor_time

        self._main_axes = []
        self._zoom_axes = []
        self._axes_lookup = {}
        self._main_lines = []
        self._zoom_lines = []
        self._main_cursors = []
        self._zoom_cursors = []
        self._legends = []

        step = 0.95 / n
        height = step * 0.80

        for i in range(n):
            y_bottom = 0.05 + i * step

            # Left Main axes (~0.70 width)
            ax_main = self.fig.add_axes([0.05, y_bottom, 0.70, height])
            ax_main.set_facecolor(BG_WHITE)
            ax_main.grid(True, linestyle=":", linewidth=0.6, alpha=0.7)
            ax_main.tick_params(axis="both", labelsize=tick_size)
            ax_main.yaxis.set_major_locator(MaxNLocator(nbins=max_y_bins))
            ax_main.set_xlim(*x_main)
            ax_main.set_ylim(0.0, 1.0)
            cur_main = ax_main.axvline(
                x=t_cur, color=CURSOR_COLOR, linewidth=1.1, zorder=10
            )

            # Right Zoom axes (~0.18 width)
            ax_zoom = self.fig.add_axes([0.80, y_bottom, 0.18, height])
            ax_zoom.set_facecolor(BG_WHITE)
            ax_zoom.grid(True, linestyle=":", linewidth=0.6, alpha=0.7)
            ax_zoom.tick_params(axis="both", labelsize=tick_size)
            ax_zoom.yaxis.set_major_locator(MaxNLocator(nbins=max_y_bins))
            ax_zoom.xaxis.set_major_locator(MaxNLocator(nbins=3))
            ax_zoom.set_xlim(*x_zoom)
            ax_zoom.set_ylim(0.0, 1.0)
            cur_zoom = ax_zoom.axvline(
                x=t_cur, color=CURSOR_COLOR, linewidth=1.1, zorder=10
            )

            self._main_axes.append(ax_main)
            self._zoom_axes.append(ax_zoom)
            self._axes_lookup[ax_main] = (i, False)
            self._axes_lookup[ax_zoom] = (i, True)
            self._main_lines.append([])
            self._zoom_lines.append([])
            self._main_cursors.append(cur_main)
            self._zoom_cursors.append(cur_zoom)
            self._legends.append(None)

        self._redraw_all_subplots()

    def _clear_subplot_artists(self, idx: int) -> None:
        """Remove plotted curves and legend from subplot ``idx`` without ``cla()``."""
        for line in self._main_lines[idx]:
            line.remove()
        self._main_lines[idx].clear()

        for line in self._zoom_lines[idx]:
            line.remove()
        self._zoom_lines[idx].clear()

        if self._legends[idx] is not None:
            self._legends[idx].remove()
            self._legends[idx] = None

        if idx == len(self._main_axes) - 1:
            self._clear_export_title()

    def _redraw_subplot(self, idx: int) -> None:
        """Re-plot data curves for subplot ``idx`` (used when curves change)."""
        if idx < 0 or idx >= len(self._main_axes):
            return
        self._clear_subplot_artists(idx)

        ax_main = self._main_axes[idx]
        ax_zoom = self._zoom_axes[idx]
        t_cur = self.state.cursor_time

        self._main_cursors[idx].set_xdata([t_cur, t_cur])
        self._zoom_cursors[idx].set_xdata([t_cur, t_cur])
        ax_main.set_xlim(*self.state.xlim_main)

        var_indices = self.state.axes_vars[idx]
        if not self.state.has_data or not var_indices:
            ax_main.set_ylim(0.0, 1.0)
            ax_zoom.set_xlim(*self.state.xlim_zoom)
            ax_zoom.set_ylim(0.0, 1.0)
            return

        ds = self.state.dataset
        assert ds is not None
        t = ds.t
        data = ds.data
        use_zoom_slice = ds.rows > LARGE_LOG_THRESHOLD
        i0, i1 = self._zoom_slice_bounds(ds)

        main_lines: list[Line2D] = []
        zoom_lines: list[Line2D] = []
        for k, col in enumerate(var_indices):
            color = CURVE_COLORS[k % len(CURVE_COLORS)]
            (ln_main,) = ax_main.plot(
                t, data[:, col], color=color, linewidth=TRACE_LINE_WIDTH
            )
            if use_zoom_slice:
                (ln_zoom,) = ax_zoom.plot(
                    t[i0:i1],
                    data[i0:i1, col],
                    color=color,
                    linewidth=TRACE_LINE_WIDTH,
                )
            else:
                (ln_zoom,) = ax_zoom.plot(
                    t, data[:, col], color=color, linewidth=TRACE_LINE_WIDTH
                )
            main_lines.append(ln_main)
            zoom_lines.append(ln_zoom)

        self._main_lines[idx] = main_lines
        self._zoom_lines[idx] = zoom_lines

        ax_main.set_ylim(*compute_finite_ylim(data[:, var_indices]))
        self._update_subplot_legend(idx)
        self._update_zoom_subplot(idx)

    def _redraw_all_subplots(self) -> None:
        for i in range(self.state.n_subplots):
            self._redraw_subplot(i)

    def _update_subplot_legend(self, idx: int) -> None:
        """Create, move, or hide the legend on Main axes ``idx`` with literal text."""
        if self._legends[idx] is not None:
            self._legends[idx].remove()
            self._legends[idx] = None

        loc = LEGEND_LOC_MAP.get(self.state.legend_pos)
        if loc is None:
            return
        handles = self._main_lines[idx]
        labels = self.state.axes_names[idx]
        if not handles or not labels:
            return

        tick_size, _ = subplot_tick_style(self.state.n_subplots)
        leg_fontsize = max(7, min(9, tick_size))
        # Context disables mathtext parsing so '_' and '$' render literally.
        with matplotlib.rc_context({"text.parse_math": False}):
            leg = self._main_axes[idx].legend(
                handles,
                labels,
                loc=loc,
                fontsize=leg_fontsize,
                framealpha=0.85,
            )
            for txt in leg.get_texts():
                txt.set_parse_math(False)
        self._legends[idx] = leg

    def _update_all_legends(self) -> None:
        for i in range(len(self._main_axes)):
            self._update_subplot_legend(i)

    def _zoom_slice_bounds(self, ds: ClmcplotDataset) -> tuple[int, int]:
        """Return ``(i0, i1)`` with 1-sample boundary padding around ``xlim_zoom``."""
        x_min, x_max = self.state.xlim_zoom
        rows = ds.rows
        freq = ds.freq
        i0 = max(0, int(np.floor(x_min * freq)) - 2)
        i1 = min(rows, int(np.ceil(x_max * freq)) + 1)
        if i1 <= i0:
            c = self.state.cursor_idx
            i0 = max(0, min(rows - 1, c - 1))
            i1 = min(rows, c + 2)
        return i0, i1

    def _update_zoom_subplot(self, idx: int) -> None:
        """Fast zoom window update: xlim, O(1) visible-window ylim, optional slice."""
        ax_zoom = self._zoom_axes[idx]
        x_min, x_max = self.state.xlim_zoom
        t_cur = self.state.cursor_time

        self._zoom_cursors[idx].set_xdata([t_cur, t_cur])
        ax_zoom.set_xlim(x_min, x_max)

        var_indices = self.state.axes_vars[idx]
        if not self.state.has_data or not var_indices:
            ax_zoom.set_ylim(0.0, 1.0)
            return

        ds = self.state.dataset
        assert ds is not None
        rows = ds.rows
        freq = ds.freq

        # Slice line data for large logs so zoom rendering stays O(window).
        i0, i1 = self._zoom_slice_bounds(ds)
        if rows > LARGE_LOG_THRESHOLD and len(self._zoom_lines[idx]) == len(var_indices):
            t_vis = ds.t[i0:i1]
            for line, col in zip(self._zoom_lines[idx], var_indices):
                line.set_data(t_vis, ds.data[i0:i1, col])

        # Compute Y limits strictly over samples inside [x_min, x_max] (MATLAB parity).
        j0 = max(0, int(np.ceil(x_min * freq)) - 1)
        j1 = min(rows, int(np.floor(x_max * freq)))
        if j1 <= j0:
            j0, j1 = i0, i1
        ax_zoom.set_ylim(*compute_finite_ylim(ds.data[j0:j1, var_indices]))

    def _update_zoom_axes(self) -> None:
        for i in range(len(self._zoom_axes)):
            self._update_zoom_subplot(i)

    def _on_cursor_moved(self) -> None:
        """Fast path for cursor clicks and 'f'/'b' stepping (no curve re-plot)."""
        t_cur = self.state.cursor_time
        for cur in self._main_cursors:
            cur.set_xdata([t_cur, t_cur])
        self._update_zoom_axes()
        self.canvas.draw_idle()
        self._update_variable_values_preserve_scroll()
        self._refresh_status_bar()

    # ------------------------------------------------------------------
    # Variable & View Listbox helpers
    # ------------------------------------------------------------------
    def _rebuild_variable_listbox(self, preserve_scroll: bool = False) -> None:
        """Repopulate variable listbox from ``state.format_variable_rows()``."""
        y_frac = 0.0
        x_frac = 0.0
        prev_sel: tuple[int, ...] = ()
        if preserve_scroll and self.var_listbox.size() > 0:
            y_frac = self.var_listbox.yview()[0]
            x_frac = self.var_listbox.xview()[0]
            prev_sel = self.var_listbox.curselection()

        rows = self.state.format_variable_rows()
        self.var_listbox.delete(0, tk.END)
        if rows:
            self.var_listbox.insert(tk.END, *rows)
            if preserve_scroll and prev_sel and prev_sel[0] < len(rows):
                sel_idx = prev_sel[0]
            elif (
                self.state.selected_fmap_pos is not None
                and 0 <= self.state.selected_fmap_pos < len(rows)
            ):
                sel_idx = self.state.selected_fmap_pos
            else:
                sel_idx = 0
            self.var_listbox.selection_set(sel_idx)
            self.var_listbox.activate(sel_idx)
            self.state.selected_fmap_pos = sel_idx
            if preserve_scroll:
                self.var_listbox.yview_moveto(y_frac)
                self.var_listbox.xview_moveto(x_frac)
            else:
                self.var_listbox.see(sel_idx)
        else:
            self.state.selected_fmap_pos = None

    def _update_variable_values_preserve_scroll(self) -> None:
        """Refresh displayed variable values at the new cursor without scroll jump."""
        if not self.state.has_data or not self.state.fmap:
            return
        self._rebuild_variable_listbox(preserve_scroll=True)

    def _refresh_view_listbox(self, select_idx: int = 0) -> None:
        self.view_listbox.delete(0, tk.END)
        names = [v.name for v in self.state.views]
        if names:
            self.view_listbox.insert(tk.END, *names)
            idx = max(0, min(select_idx, len(names) - 1))
            self.view_listbox.selection_set(idx)
            self.view_listbox.activate(idx)

    # ------------------------------------------------------------------
    # Status bar & pending-mode hints
    # ------------------------------------------------------------------
    def _cancel_status_timer(self) -> None:
        if self._status_timer_id is not None:
            try:
                self.cmd_win.after_cancel(self._status_timer_id)
            except tk.TclError:
                pass
            self._status_timer_id = None

    def _cancel_pending_mode(self) -> None:
        if self.state.flag != PendingMode.IDLE:
            self.state.cancel_mode()
            self._refresh_status_bar()

    def _format_time_tick(self) -> str:
        return f"time={self.state.cursor_time:8.4f}  tick={self.state.cursor_tick:5d}"

    def _var_name_safe(self, var_idx: int | None) -> str:
        if (
            var_idx is None
            or self.state.dataset is None
            or not (0 <= var_idx < len(self.state.dataset.vars))
        ):
            return "?"
        return self.state.dataset.vars[var_idx].name

    def _refresh_status_bar(self) -> None:
        """Render either active pending-mode hint or normal time/tick readout."""
        self._cancel_status_timer()
        mode = self.state.flag
        spec = _MODE_HINT_SPEC.get(mode)
        if spec is None:
            self.status_label.configure(
                text=self._format_time_tick(), bg=BG_WHITE, fg=FG_BLACK
            )
            return

        template, timeout_s = spec
        if timeout_s is not None:
            flag_time = float(getattr(self.state, "flag_time", 0.0))
            remaining = (
                timeout_s - (time.monotonic() - flag_time)
                if flag_time > 0.0
                else timeout_s
            )
            if remaining <= 0.0:
                self.state.cancel_mode()
                self.status_label.configure(
                    text=self._format_time_tick(), bg=BG_WHITE, fg=FG_BLACK
                )
                return
        else:
            remaining = None

        sel = self.state.selected_fmap_pos
        selected_var = "?"
        if sel is not None and 0 <= sel < len(self.state.fmap):
            selected_var = _truncate_hint_name(self._var_name_safe(self.state.fmap[sel]))
        var1_name = _truncate_hint_name(self._var_name_safe(self.state.var1))

        hint = template.format(var=selected_var, var1=var1_name)
        self.status_label.configure(text=hint, bg=STATUS_HINT_BG, fg=STATUS_HINT_FG)

        if remaining is not None:
            delay_ms = max(50, int(remaining * 1000) + 50)
            self._status_timer_id = self.cmd_win.after(
                delay_ms, lambda expected=mode: self._on_mode_timeout(expected)
            )

    def _on_mode_timeout(self, expected_mode: PendingMode) -> None:
        self._status_timer_id = None
        if self.state.flag == expected_mode:
            self.state.cancel_mode()
            self._refresh_status_bar()

    def _show_transient_status(
        self, message: str, *, error: bool = False, duration_ms: int = 2500
    ) -> None:
        self._cancel_status_timer()
        bg = STATUS_ERR_BG if error else STATUS_INFO_BG
        fg = STATUS_ERR_FG if error else STATUS_INFO_FG
        self.status_label.configure(text=message, bg=bg, fg=fg)
        self._status_timer_id = self.cmd_win.after(
            duration_ms, self._refresh_status_bar
        )

    # ------------------------------------------------------------------
    # Data loading API
    # ------------------------------------------------------------------
    def load_dataset(self, dataset: ClmcplotDataset) -> None:
        """Load an already-parsed ``ClmcplotDataset`` into the UI."""
        self.state.load_dataset(dataset)
        if dataset.file_path is not None:
            self._last_open_dir = dataset.file_path.parent
        header_name = elide_middle(dataset.fname, 17)
        self.var_header.configure(text=f"Variables of {header_name}")
        self._clear_export_title()
        self._rebuild_variable_listbox(preserve_scroll=False)
        self._redraw_all_subplots()
        self._refresh_status_bar()
        self.canvas.draw_idle()

    def open_file(self, path: str | Path) -> bool:
        """Load a CLMCPLOT or BDIPLOT file from disk; return True on success."""
        file_path = Path(path)
        try:
            dataset = load_clmcplot_file(file_path)
        except Exception as exc:
            self._show_transient_status(f"Open failed: {exc}", error=True, duration_ms=4000)
            messagebox.showerror(
                "Open Data File",
                f"Failed to load '{file_path}':\n{exc}",
                parent=self.cmd_win,
            )
            return False
        self.load_dataset(dataset)
        return True

    # ------------------------------------------------------------------
    # ActionResult dispatcher
    # ------------------------------------------------------------------
    def _dispatch_action_result(self, result: ActionResult) -> None:
        act = result.action
        if act == "noop":
            if self.state.flag == PendingMode.IDLE:
                self._refresh_status_bar()
            return

        if act == "mode_changed":
            self._refresh_status_bar()
            return

        if act == "cursor_moved":
            self._on_cursor_moved()
            return

        if act == "zoom_changed":
            self._update_zoom_axes()
            self.canvas.draw_idle()
            return

        if act == "legend_changed":
            self._update_all_legends()
            self.canvas.draw_idle()
            return

        if act == "redraw_subplot":
            if result.subplot_idx is not None:
                self._redraw_subplot(result.subplot_idx)
                self.canvas.draw_idle()
            self._refresh_status_bar()
            return

        if act == "redraw_all":
            if len(self._main_axes) != self.state.n_subplots:
                self._rebuild_subplots()
            else:
                self._redraw_all_subplots()
            self._refresh_view_listbox(select_idx=0)
            self._update_variable_values_preserve_scroll()
            self._refresh_status_bar()
            self.canvas.draw_idle()
            if result.message:
                self._show_transient_status(result.message)
            return

        if act == "views_changed":
            # Delete View modifies only the view list, never plotted traces.
            self._refresh_view_listbox(select_idx=0)
            if result.message:
                self._show_transient_status(result.message)
            else:
                self._refresh_status_bar()
            return

        if act == "open_phase_plot":
            if result.var1_idx is not None and result.var2_idx is not None:
                self.open_phase_plot(result.var1_idx, result.var2_idx)
            self._refresh_status_bar()
            return

        if act == "prompt_diff":
            if result.var1_idx is not None:
                self._prompt_and_compute_diff(result.var1_idx)
            else:
                self._cancel_pending_mode()
            return

        if act == "prompt_addsub":
            if result.var1_idx is not None and result.var2_idx is not None:
                self._prompt_and_compute_addsub(result.var1_idx, result.var2_idx)
            else:
                self._cancel_pending_mode()
            return

        if act == "error":
            self._show_transient_status(
                result.message or "Action failed", error=True, duration_ms=3000
            )
            return

    # ------------------------------------------------------------------
    # Event handlers: Filter, Listboxes, Canvas, Keyboard
    # ------------------------------------------------------------------
    def _on_filter_changed(self, *_args: object) -> None:
        self.state.set_filter(self.filter_var.get())
        self._rebuild_variable_listbox(preserve_scroll=False)

    def _on_filter_return(self, _event: tk.Event) -> str:
        self.state.set_filter(self.filter_var.get())
        self._rebuild_variable_listbox(preserve_scroll=False)
        return "break"

    def _listbox_hit_index(self, lb: tk.Listbox, y: int) -> int | None:
        if lb.size() == 0:
            return None
        idx = int(lb.nearest(y))
        bbox = lb.bbox(idx)
        if bbox is None:
            return None
        if y < bbox[1] or y > bbox[1] + bbox[3]:
            return None
        return idx

    def _activate_listbox_click(
        self, lb: tk.Listbox, event: tk.Event, handler: Callable[[int], ActionResult]
    ) -> None:
        idx = self._listbox_hit_index(lb, event.y)
        if idx is None:
            return
        lb.selection_clear(0, tk.END)
        lb.selection_set(idx)
        lb.activate(idx)
        self._dispatch_action_result(handler(idx))

    def _activate_listbox_key(
        self, lb: tk.Listbox, handler: Callable[[int], ActionResult]
    ) -> str:
        sel = lb.curselection()
        if not sel:
            return "break"
        self._dispatch_action_result(handler(int(sel[0])))
        return "break"

    def _on_varlist_click(self, event: tk.Event) -> None:
        self._activate_listbox_click(
            self.var_listbox, event, self.state.handle_variable_click
        )

    def _on_varlist_key_activate(self, _event: tk.Event) -> str:
        return self._activate_listbox_key(
            self.var_listbox, self.state.handle_variable_click
        )

    def _on_viewlist_click(self, event: tk.Event) -> None:
        self._activate_listbox_click(
            self.view_listbox, event, self.state.handle_view_click
        )

    def _on_viewlist_key_activate(self, _event: tk.Event) -> str:
        return self._activate_listbox_key(
            self.view_listbox, self.state.handle_view_click
        )

    def _on_canvas_click(self, event: object) -> None:
        if getattr(event, "button", None) != 1:
            return
        inaxes = getattr(event, "inaxes", None)
        if inaxes is None or inaxes not in self._axes_lookup:
            return
        subplot_idx, _is_zoom = self._axes_lookup[inaxes]
        x_data = getattr(event, "xdata", None)
        self.canvas_widget.focus_set()
        result = self.state.handle_subplot_click(subplot_idx, x_data)
        self._dispatch_action_result(result)

    def _on_key_press(self, event: tk.Event) -> str | None:
        if event.keysym == "Escape":
            self._cancel_pending_mode()
            return "break"

        # Never steal keystrokes while user is typing in the Filter Entry (or any Entry).
        if isinstance(event.widget, (tk.Entry, ttk.Entry)):
            return None

        char = event.char
        if char == "f":
            if self.state.step_cursor(+1):
                self._on_cursor_moved()
            return "break"
        if char == "b":
            if self.state.step_cursor(-1):
                self._on_cursor_moved()
            return "break"
        return None

    # ------------------------------------------------------------------
    # Button callbacks (all 18 buttons in the 6x3 grid)
    # ------------------------------------------------------------------
    def _title_base_name(self) -> str:
        if self.state.has_data and self.state.dataset is not None and self.state.dataset.fname:
            return self.state.dataset.fname
        return "clmcplot"

    def _arm_data_mode(self, mode: PendingMode) -> None:
        if not self.state.has_data:
            self._cancel_pending_mode()
            self._show_transient_status("Load a data file first", error=True)
            return
        self.state.arm_mode(mode)
        self._refresh_status_bar()

    def _export_landscape(
        self, output_path: Path, *, dpi: int | None = None, fmt: str | None = None
    ) -> Path:
        """Render the data figure in landscape white-bg format without window jump."""
        orig_size = tuple(self.fig.get_size_inches())
        try:
            self.fig.set_size_inches(11.0, 8.5, forward=False)
            kwargs: dict[str, object] = {
                "facecolor": BG_WHITE,
                "bbox_inches": "tight",
                "pad_inches": 0.10,
            }
            if dpi is not None:
                kwargs["dpi"] = dpi
            if fmt is not None:
                kwargs["format"] = fmt
            self.fig.savefig(str(output_path), **kwargs)
        finally:
            self.fig.set_size_inches(orig_size[0], orig_size[1], forward=False)
            self.canvas.draw_idle()
        return output_path

    def save_png(self, output_path: str | Path | None = None) -> Path:
        """Save 300 DPI landscape PNG matching MATLAB's Save button."""
        stamp = datetime.now().strftime("%Y.%m.%d.%H.%M")
        base_name = self._title_base_name()
        title_str = f"{base_name}-{stamp}"
        self._set_export_title(title_str)

        fallback_path: Path | None = None
        if output_path is not None:
            out_path = Path(output_path)
        elif (
            self.state.has_data
            and self.state.dataset is not None
            and self.state.dataset.file_path is not None
        ):
            fp = self.state.dataset.file_path
            candidate_dir = fp.parent
            if candidate_dir.is_dir() and os.access(candidate_dir, os.W_OK):
                out_path = candidate_dir / f"{fp.name}-{stamp}.png"
                fallback_path = self.state.base_dir / f"{fp.name}-{stamp}.png"
            else:
                out_path = self.state.base_dir / f"{fp.name}-{stamp}.png"
        else:
            out_path = self.state.base_dir / f"{base_name}-{stamp}.png"

        try:
            self._export_landscape(out_path, dpi=300, fmt="png")
        except OSError:
            if fallback_path is not None and fallback_path != out_path:
                out_path = fallback_path
                self._export_landscape(out_path, dpi=300, fmt="png")
            else:
                raise

        self._show_transient_status(f"Saved {out_path.name}")
        return out_path

    def save_pdf(self, output_path: str | Path) -> Path:
        """Render a landscape white-background PDF of ``CLMCPLOT-Data``."""
        out_path = Path(output_path)
        return self._export_landscape(out_path, fmt="pdf")

    def on_save_png(self) -> None:
        self._cancel_pending_mode()
        try:
            self.save_png()
        except OSError as exc:
            self._show_transient_status(f"Save failed: {exc}", error=True, duration_ms=4000)

    def on_print(self) -> None:
        self._cancel_pending_mode()
        default_printer = detect_default_cups_printer()
        dlg = _PrintDialog(self.cmd_win, default_printer)
        choice = dlg.result
        if choice is None:
            return

        stamp = datetime.now().strftime("%d-%b-%Y %H:%M:%S")
        title_text = f"{self._title_base_name()} ({stamp})"

        if choice == "pdf":
            chosen = filedialog.asksaveasfilename(
                parent=self.cmd_win,
                initialdir=str(self._last_open_dir),
                initialfile=f"{self._title_base_name()}.pdf",
                defaultextension=".pdf",
                filetypes=[("PDF files", "*.pdf"), ("All files", "*.*")],
                title="Save Plot as PDF",
            )
            if not chosen:
                return
            self._set_export_title(title_text)
            try:
                saved = self.save_pdf(Path(chosen))
                self._show_transient_status(f"Saved {saved.name}")
            except OSError as exc:
                self._show_transient_status(f"PDF failed: {exc}", error=True, duration_ms=4000)
            return

        # Render to a temporary PDF for CUPS or xdg-open viewer.
        self._set_export_title(title_text)
        try:
            tmp = tempfile.NamedTemporaryFile(
                prefix="clmcplot_", suffix=".pdf", delete=False
            )
            tmp_path = Path(tmp.name)
            tmp.close()
            self.save_pdf(tmp_path)
        except OSError as exc:
            self._show_transient_status(f"Print failed: {exc}", error=True, duration_ms=4000)
            return

        if choice == "cups":
            if shutil.which("lp"):
                cmd = ["lp"]
                if default_printer:
                    cmd.extend(["-d", default_printer])
                cmd.extend(["-o", "landscape", "-o", "fit-to-page", str(tmp_path)])
            else:
                cmd = ["lpr"]
                if default_printer:
                    cmd.extend(["-P", default_printer])
                cmd.extend(["-o", "landscape", "-o", "fit-to-page", str(tmp_path)])
            try:
                proc = subprocess.run(
                    cmd, capture_output=True, text=True, timeout=10.0, check=False
                )
                if proc.returncode == 0:
                    self._show_transient_status(
                        f"Sent to {default_printer or 'printer'}"
                    )
                else:
                    err = (proc.stderr or proc.stdout or "print error").strip()
                    self._show_transient_status(f"Print error: {err}", error=True, duration_ms=4000)
            except (OSError, subprocess.SubprocessError) as exc:
                self._show_transient_status(f"Print failed: {exc}", error=True, duration_ms=4000)
            finally:
                try:
                    tmp_path.unlink(missing_ok=True)
                except OSError:
                    pass
        elif choice == "viewer":
            err = _open_file_in_viewer(tmp_path)
            if err is not None:
                tmp_path.unlink(missing_ok=True)
                self._show_transient_status(err, error=True, duration_ms=3000)
                return
            self._temp_files.append(tmp_path)
            self._show_transient_status("Opened PDF in viewer")

    def on_add_sub(self) -> None:
        self._arm_data_mode(PendingMode.ADDSUB_1)

    def on_open_dialog(self) -> bool:
        self._cancel_pending_mode()
        dialog_kwargs: dict[str, object] = {
            "parent": self.cmd_win,
            "initialdir": str(self._last_open_dir),
            "title": "Select Data File",
        }
        if sys.platform != "darwin":
            # macOS NSOpenPanel can gray out extensionless d00005 files with wildcard filters.
            dialog_kwargs["filetypes"] = [("All files", "*")]
        chosen = filedialog.askopenfilename(**dialog_kwargs)
        if chosen:
            return self.open_file(Path(chosen))
        return False

    def on_fast_open(self, *, fallback_to_dialog: bool = True) -> bool:
        self._cancel_pending_mode()
        path = resolve_fast_open_path(self.state.base_dir)
        if path is not None:
            return self.open_file(path)
        if fallback_to_dialog:
            return self.on_open_dialog()
        self._show_transient_status("No .last_data file found", error=True)
        return False

    def on_zoom_in(self) -> None:
        self._cancel_pending_mode()
        if self.state.zoom_in():
            self._update_zoom_axes()
            self.canvas.draw_idle()

    def on_zoom_out(self) -> None:
        self._cancel_pending_mode()
        if self.state.zoom_out():
            self._update_zoom_axes()
            self.canvas.draw_idle()

    def on_phase_plot(self) -> None:
        self._arm_data_mode(PendingMode.PHASE_1)

    def on_diff(self) -> None:
        self._arm_data_mode(PendingMode.DIFF)

    def on_toggle_legend(self) -> None:
        self._cancel_pending_mode()
        self.state.cycle_legend()
        self._update_all_legends()
        self.canvas.draw_idle()

    def on_save_view(self) -> None:
        self._cancel_pending_mode()
        default_name = self.state.default_save_view_name()
        dlg = _SaveViewDialog(self.cmd_win, default_name)
        name = dlg.result
        if name is None:
            return
        self.state.save_view(name)
        self._refresh_view_listbox(select_idx=0)
        self._show_transient_status(f"Saved view '{name}'")

    def on_delete_view(self) -> None:
        self.state.arm_mode(PendingMode.DELETE_VIEW)
        self._refresh_status_bar()

    def on_clear_subplot(self) -> None:
        self.state.arm_mode(PendingMode.CLEAR_PLOT)
        self._refresh_status_bar()

    def on_clear_last(self) -> None:
        self.state.arm_mode(PendingMode.CLEAR_LAST)
        self._refresh_status_bar()

    def on_clear_all(self) -> None:
        self.state.clear_all_subplots()
        self._clear_export_title()
        self._redraw_all_subplots()
        self._update_variable_values_preserve_scroll()
        self._refresh_status_bar()
        self.canvas.draw_idle()

    def on_add_plot(self) -> None:
        self._cancel_pending_mode()
        self.state.add_subplot()
        self._rebuild_subplots()
        self._refresh_status_bar()
        self.canvas.draw_idle()

    def on_del_plot(self) -> None:
        self._cancel_pending_mode()
        if self.state.delete_subplot():
            self._rebuild_subplots()
            self._refresh_status_bar()
            self.canvas.draw_idle()

    # ------------------------------------------------------------------
    # Two-step operations: Phase Plot, d/dt, Add/Sub
    # ------------------------------------------------------------------
    def open_phase_plot(self, var1_idx: int, var2_idx: int) -> tk.Toplevel:
        """Open a standalone Matplotlib window plotting ``var1`` vs ``var2``."""
        x_vals, y_vals, v1, v2 = self.state.phase_pair(var1_idx, var2_idx)

        win = tk.Toplevel(self.cmd_win)
        win.title(f"Phase Plot: {v2.name} vs {v1.name}")
        wx, wy, ww, wh = getattr(
            self.cmd_win,
            "_clmc_workarea",
            (0, 0, self.cmd_win.winfo_screenwidth(), self.cmd_win.winfo_screenheight()),
        )
        pw = min(640, max(360, ww - 40))
        ph = min(480, max(300, wh - WM_TITLEBAR_ALLOWANCE - 20))
        win.geometry(f"{pw}x{ph}+{wx + 30}+{wy + 30}")

        fig = Figure(figsize=(6.4, 4.8), dpi=100)
        ax = fig.add_subplot(111)
        ax.plot(x_vals, y_vals, color=CURVE_COLORS[0], linewidth=TRACE_LINE_WIDTH)
        ax.set_xlabel(f"{v1.name} ({v1.unit})", fontsize=9, parse_math=False)
        ax.set_ylabel(f"{v2.name} ({v2.unit})", fontsize=9, parse_math=False)
        ax.grid(True, linestyle=":", linewidth=0.6, alpha=0.7)
        fig.tight_layout()

        canvas = FigureCanvasTkAgg(fig, master=win)
        toolbar = NavigationToolbar2Tk(canvas, win, pack_toolbar=False)
        toolbar.update()
        toolbar.pack(side="bottom", fill="x")
        canvas.get_tk_widget().pack(side="top", fill="both", expand=True)
        canvas.draw_idle()

        def _on_close() -> None:
            if win in self._phase_windows:
                self._phase_windows.remove(win)
            win.destroy()

        win.protocol("WM_DELETE_WINDOW", _on_close)
        self._phase_windows.append(win)
        return win

    def _prompt_and_compute_diff(self, var_idx: int) -> None:
        if not self.state.has_data or self.state.dataset is None:
            self._cancel_pending_mode()
            return
        vspec: VarSpec = self.state.dataset.vars[var_idx]
        dlg = _DiffDialog(self.cmd_win, vspec.display_label)
        if dlg.result is None:
            self._cancel_pending_mode()
            return
        order, cutoff = dlg.result
        try:
            new_idx, warning = self.state.compute_derivative(
                var_idx, order=order, cutoff=cutoff
            )
        except Exception as exc:
            self.state.cancel_mode()
            self._show_transient_status(f"d/dt failed: {exc}", error=True, duration_ms=4000)
            return

        self._rebuild_variable_listbox(preserve_scroll=True)
        new_name = self._var_name_safe(new_idx)
        if warning:
            self._show_transient_status(warning, error=False, duration_ms=3500)
        else:
            self._show_transient_status(f"Added {new_name}")

    def _prompt_and_compute_addsub(self, var1_idx: int, var2_idx: int) -> None:
        if not self.state.has_data or self.state.dataset is None:
            self._cancel_pending_mode()
            return
        n1 = self.state.dataset.vars[var1_idx].name
        n2 = self.state.dataset.vars[var2_idx].name
        dlg = _AddSubDialog(self.cmd_win, n1, n2)
        if dlg.result is None:
            self._cancel_pending_mode()
            return
        op = dlg.result
        try:
            new_idx = self.state.compute_add_sub(var1_idx, var2_idx, op)
        except Exception as exc:
            self.state.cancel_mode()
            self._show_transient_status(f"Add/Sub failed: {exc}", error=True, duration_ms=4000)
            return

        self._rebuild_variable_listbox(preserve_scroll=True)
        self._show_transient_status(f"Added {self._var_name_safe(new_idx)}")
