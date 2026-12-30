"""Smoke and parity tests for the CLMCPLOT Tkinter + Matplotlib UI."""

from __future__ import annotations

import os
from pathlib import Path
import tkinter as tk
from types import SimpleNamespace

import numpy as np
import pytest

import clmcplot
from clmcplot_io import ClmcplotDataset, VarSpec, save_clmcplot_file
from clmcplot_state import PendingMode
import clmcplot_ui
from clmcplot_ui import (
    BTN_GREEN,
    BTN_PURPLE,
    BTN_RED,
    BTN_YELLOW,
    BUTTON_GRID_SPEC,
    COMMAND_WINDOW_WIDTH,
    LARGE_LOG_THRESHOLD,
    TRACE_LINE_WIDTH,
    WM_BORDER_GAP,
    WM_TITLEBAR_ALLOWANCE,
    AntialiasedListbox,
    ClmcplotApp,
    _intersect_rects,
    _make_grid_button,
    _open_file_in_viewer,
    _parse_net_workarea,
    _parse_xrandr_monitors,
    _pick_target_monitor,
    _resolve_condensed_ttf_font,
    compute_finite_ylim,
    compute_window_geometries,
    detect_usable_workarea,
    elide_middle,
    subplot_tick_style,
)


# ---------------------------------------------------------------------------
# Headless pure-logic UI tests (always run, no X11/DISPLAY required)
# ---------------------------------------------------------------------------
def test_compute_window_geometries_single_monitor() -> None:
    (dw, dh, dx, dy), (cw, ch, cx, cy) = compute_window_geometries(1920, 1080)
    assert cw == COMMAND_WINDOW_WIDTH == 300
    assert dy == cy  # top edges aligned
    assert dx + dw + WM_BORDER_GAP <= cx  # clear gap for WM borders
    assert cx + cw <= 1920
    assert cy + ch + WM_TITLEBAR_ALLOWANCE <= 1080
    assert dy + dh + WM_TITLEBAR_ALLOWANCE <= 1080
    assert ch == dh >= 900


def test_compute_window_geometries_dual_monitor_and_ultrawide() -> None:
    # Dual 16:9 (3840x1080) and Dual 4:3 (2560x960) split to one monitor
    for total_w, total_h in ((3840, 1080), (2560, 960)):
        (dw, dh, dx, dy), (cw, ch, cx, cy) = compute_window_geometries(total_w, total_h)
        assert cw == 300
        assert cx + cw <= total_w // 2
        assert dx + dw + WM_BORDER_GAP <= cx
        assert dh > 400 and ch > 500

    # 21:9 ultrawide (3440x1440, ratio 2.39) keeps the full monitor width
    (dw, _, dx, _), (cw, _, cx, _) = compute_window_geometries(3440, 1440)
    assert cx + cw > 3000
    assert dx + dw + WM_BORDER_GAP <= cx


@pytest.mark.parametrize("screen_w,screen_h", [(1366, 768), (1024, 768), (800, 600)])
def test_compute_window_geometries_smaller_screens(screen_w: int, screen_h: int) -> None:
    (dw, dh, dx, dy), (cw, ch, cx, cy) = compute_window_geometries(screen_w, screen_h)
    assert cw == 300
    assert dw >= 280 and dh >= 400 and ch >= 520
    assert dx >= 0 and dy >= 0 and cx >= 0 and cy >= 0
    assert dx + dw + WM_BORDER_GAP <= cx
    assert cx + cw <= screen_w
    assert cy + ch + WM_TITLEBAR_ALLOWANCE <= screen_h
    assert dy + dh + WM_TITLEBAR_ALLOWANCE <= screen_h


def test_compute_window_geometries_respects_workarea_and_toolbars() -> None:
    # Simulated Ubuntu GNOME dock on left (72px), top bar (32px), right bar (48px), bottom bar (48px)
    workarea = (72, 32, 1800, 1000)
    (dw, dh, dx, dy), (cw, ch, cx, cy) = compute_window_geometries(
        1920, 1080, workarea=workarea
    )
    assert dx >= 72 and dy >= 32 and cy >= 32
    assert dx + dw + WM_BORDER_GAP <= cx
    assert cx + cw <= 72 + 1800
    assert dy + dh + WM_TITLEBAR_ALLOWANCE <= 32 + 1000
    assert cy + ch + WM_TITLEBAR_ALLOWANCE <= 32 + 1000

    # Tight netbook screen with top + bottom toolbars (work_h = 530)
    (dw2, dh2, dx2, dy2), (cw2, ch2, cx2, cy2) = compute_window_geometries(
        1024, 600, workarea=(0, 30, 1024, 530)
    )
    assert dy2 >= 30 and cy2 >= 30
    assert cy2 + ch2 + WM_TITLEBAR_ALLOWANCE <= 560
    assert dy2 + dh2 + WM_TITLEBAR_ALLOWANCE <= 560


def test_xrandr_and_ewmh_workarea_parsers() -> None:
    xrandr_out = (
        "Monitors: 2\n"
        " 0: +*DP-1 2560/597x1440/336+0+0  DP-1\n"
        " 1: +HDMI-1 1920/527x1080/296+2560+180  HDMI-1\n"
    )
    monitors = _parse_xrandr_monitors(xrandr_out)
    assert monitors == [(0, 0, 2560, 1440, True), (2560, 180, 1920, 1080, False)]
    # Pointer on second monitor picks second monitor; otherwise primary monitor
    assert _pick_target_monitor(monitors, pointer_xy=(3000, 500)) == (2560, 180, 1920, 1080)
    assert _pick_target_monitor(monitors, pointer_xy=None) == (0, 0, 2560, 1440)

    xprop_out = (
        "_NET_CURRENT_DESKTOP = 1\n"
        "_NET_WORKAREA = 0, 0, 4480, 1440, 72, 32, 4408, 1360\n"
    )
    wa = _parse_net_workarea(xprop_out)
    assert wa == (72, 32, 4408, 1360)
    # Intersecting target monitor with global workarea keeps windows inside one panel-free monitor
    assert _intersect_rects((0, 0, 2560, 1440), wa) == (72, 32, 2488, 1360)
    assert _intersect_rects((2560, 180, 1920, 1080), wa) == (2560, 180, 1920, 1080)


def test_macos_workarea_and_pdf_viewer_dispatch(monkeypatch, tmp_path: Path) -> None:
    fake_win = SimpleNamespace(
        update_idletasks=lambda: None,
        winfo_screenwidth=lambda: 3840,
        winfo_screenheight=lambda: 1080,
    )
    monkeypatch.setattr(clmcplot_ui.sys, "platform", "darwin")

    # Left-side Dock + dual monitor -> confines to single monitor clearing left Dock & top notch bar
    monkeypatch.setattr(clmcplot_ui, "_macos_dock_margins", lambda: (74, 0, 0, 0))
    assert detect_usable_workarea(fake_win) == (74, 38, 1846, 1042)

    # Bottom Dock -> reserves bottom 74px and top 38px
    monkeypatch.setattr(clmcplot_ui, "_macos_dock_margins", lambda: (0, 0, 0, 74))
    assert detect_usable_workarea(fake_win) == (0, 38, 1920, 968)

    # PDF viewer uses `open` on macOS and `xdg-open` on Linux
    launched: list[list[str]] = []
    monkeypatch.setattr(clmcplot_ui.shutil, "which", lambda cmd: f"/usr/bin/{cmd}")
    monkeypatch.setattr(
        clmcplot_ui.subprocess, "Popen", lambda cmd: launched.append(cmd)
    )
    pdf = tmp_path / "plot.pdf"
    assert _open_file_in_viewer(pdf) is None
    assert launched[-1] == ["/usr/bin/open", str(pdf)]

    monkeypatch.setattr(clmcplot_ui.sys, "platform", "linux")
    assert _open_file_in_viewer(pdf) is None
    assert launched[-1] == ["/usr/bin/xdg-open", str(pdf)]


def test_macos_grid_button_fallback_preserves_colors(ui_app: ClmcplotApp, monkeypatch) -> None:
    clicked: list[bool] = []
    monkeypatch.setattr(clmcplot_ui.sys, "platform", "darwin")
    btn = _make_grid_button(
        ui_app.cmd_win,
        label="Quit",
        bg_hex=BTN_RED,
        act_hex="#f23838",
        fg_hex="#ffffff",
        font=ui_app._btn_font,
        handler=lambda: clicked.append(True),
    )
    assert isinstance(btn, tk.Label)
    assert btn.cget("bg") == BTN_RED
    assert btn.cget("fg") == "#ffffff"
    btn.invoke()
    assert clicked == [True]


def test_button_grid_spec_exact_matlab_parity() -> None:
    assert len(BUTTON_GRID_SPEC) == 6
    assert all(len(row) == 3 for row in BUTTON_GRID_SPEC)

    expected = [
        [("Print", BTN_PURPLE), ("Save", BTN_YELLOW), ("Add/Sub", BTN_YELLOW)],
        [("Open ...", BTN_PURPLE), ("Zoom in", BTN_YELLOW), ("Zoom out", BTN_YELLOW)],
        [("Fast Open", BTN_PURPLE), ("Phase Plot", BTN_YELLOW), ("d/dt", BTN_YELLOW)],
        [("Legend", BTN_GREEN), ("Save View", BTN_GREEN), ("Delete View", BTN_GREEN)],
        [("Clear", BTN_PURPLE), ("Clear Last", BTN_PURPLE), ("Clear All", BTN_PURPLE)],
        [("Add Plot", BTN_PURPLE), ("Del Plot", BTN_PURPLE), ("Quit", BTN_RED)],
    ]
    actual = [[(cell[0], cell[1]) for cell in row] for row in BUTTON_GRID_SPEC]
    assert actual == expected


def test_subplot_tick_style_finite_ylim_and_elide() -> None:
    assert subplot_tick_style(6) == (9, 5)
    assert subplot_tick_style(8) == (8, 4)
    assert subplot_tick_style(12) == (7, 3)

    assert compute_finite_ylim(np.array([0.0, 0.0])) == (-1.0, 1.0)
    assert compute_finite_ylim(np.array([5.0, 5.0, 5.0])) == pytest.approx((4.5, 5.5))
    assert compute_finite_ylim(np.array([0.002, 0.002])) == pytest.approx((0.0018, 0.0022))
    assert compute_finite_ylim(np.array([np.nan, np.inf])) == (0.0, 1.0)
    lo, hi = compute_finite_ylim(np.array([0.0, 10.0]))
    assert lo == pytest.approx(-0.5)
    assert hi == pytest.approx(10.5)

    assert elide_middle("d00005", 17) == "d00005"
    elided = elide_middle("very_long_experiment_name_9f1b481", 17)
    assert len(elided) == 17
    assert "\u2026" in elided
    assert elided.startswith("very_lon") and elided.endswith("9f1b481")


def test_cli_argument_parser_and_relative_resolution(tmp_path: Path) -> None:
    parser = clmcplot.build_arg_parser()
    args = parser.parse_args(
        ["--fast-open", "--dir", str(tmp_path), "--subplots", "4", "d00001"]
    )
    assert args.fast_open is True
    assert args.base_dir == tmp_path
    assert args.subplots == 4
    assert args.file == "d00001"

    target = tmp_path / "d00001"
    target.write_bytes(b"stub")
    assert clmcplot.resolve_cli_file_path("d00001", tmp_path) == target
    assert clmcplot.resolve_cli_file_path("missing_file", tmp_path) == Path("missing_file")


# ---------------------------------------------------------------------------
# Tk + Matplotlib interactive UI smoke tests (skip cleanly if headless)
# ---------------------------------------------------------------------------
def _make_sample_dataset(
    base_dir: Path, fname: str = "d00042"
) -> ClmcplotDataset:
    freq = 100.0
    rows = 200
    t = np.arange(1, rows + 1, dtype=np.float64) / freq
    data = np.column_stack(
        [
            np.sin(2.0 * np.pi * 1.0 * t),
            np.cos(2.0 * np.pi * 1.0 * t),
            np.full(rows, 3.5),
            0.25 * t,
            -np.sin(2.0 * np.pi * 2.0 * t),
        ]
    )
    vars_list = [
        VarSpec("R_SFE_th", "rad"),
        VarSpec("r_sfe_th", "rad"),
        VarSpec("_hidden_const", "-"),
        VarSpec("cost_$usd", "usd"),
        VarSpec("L_EB_thd", "rad/s"),
    ]
    return ClmcplotDataset(
        data=data,
        vars=vars_list,
        freq=freq,
        t=t,
        fname=fname,
        file_path=base_dir / fname,
    )


@pytest.fixture
def ui_app(tmp_path: Path):
    if not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
        pytest.skip("No graphical DISPLAY available for Tk UI smoke tests")
    try:
        app = ClmcplotApp(base_dir=tmp_path)
    except tk.TclError as exc:
        pytest.skip(f"Tk display unavailable: {exc}")

    app.load_dataset(_make_sample_dataset(tmp_path))
    app.cmd_win.update()
    app.data_win.update()
    try:
        yield app
    finally:
        app.quit()


def _click_listbox_row(lb: tk.Listbox, idx: int, callback) -> None:
    lb.see(idx)
    lb.update()
    bbox = lb.bbox(idx)
    assert bbox is not None, f"Listbox row {idx} has no visible bbox"
    y_mid = bbox[1] + bbox[3] // 2
    callback(SimpleNamespace(y=y_mid))


def test_ui_windows_widgets_and_bottom_to_top_layout(
    ui_app: ClmcplotApp, tmp_path: Path
) -> None:
    assert ui_app.cmd_win.title() == "CLMCPLOT-Command"
    assert ui_app.data_win.title() == "CLMCPLOT-Data"
    assert ui_app.var_header.cget("text") == "Variables of d00042"
    assert len(ui_app.buttons) == 18
    assert ui_app.view_listbox.get(0, tk.END) == ("current", "last")

    # 6 subplots stacked bottom-to-top: subplot 0 is lowest, subplot 5 is highest
    assert len(ui_app._main_axes) == 6
    assert len(ui_app._zoom_axes) == 6
    y_positions = [ax.get_position().y0 for ax in ui_app._main_axes]
    assert y_positions == sorted(y_positions)
    assert y_positions[0] < y_positions[-1]

    # Zoom axes sit to the right of Main axes
    assert ui_app._main_axes[0].get_position().x1 < ui_app._zoom_axes[0].get_position().x0
    assert "time=" in ui_app.status_label.cget("text")
    assert "tick=    1" in ui_app.status_label.cget("text")

    # Variables and Views listings use a larger font than status/filter controls
    assert str(ui_app.var_listbox.cget("font")) == ui_app._list_font.name
    assert str(ui_app.view_listbox.cget("font")) == ui_app._list_font.name
    assert str(ui_app.view_listbox.cget("justify")) == "center"
    assert int(ui_app.view_listbox.cget("height")) == 10
    assert int(ui_app._list_font.cget("size")) > int(ui_app._mono_font.cget("size"))
    assert int(ui_app._btn_font.cget("size")) >= 9
    assert str(ui_app._btn_font.cget("weight")) == "bold"
    assert str(ui_app.var_header.cget("font")) == ui_app._header_font.name
    assert str(ui_app.views_header.cget("font")) == ui_app._header_font.name
    assert str(ui_app._header_font.cget("weight")) == "bold"
    assert ui_app.buttons["Delete View"].winfo_height() >= 24

    # Long filename in orange header is middle-elided so it fits cleanly
    long_ds = _make_sample_dataset(tmp_path, fname="very_long_robot_run_2026_9f1b481")
    ui_app.load_dataset(long_ds)
    hdr = ui_app.var_header.cget("text")
    assert hdr.startswith("Variables of ")
    assert len(hdr) <= 30
    assert "\u2026" in hdr


def test_ui_filter_case_sensitive_selection_preservation_and_empty(
    ui_app: ClmcplotApp,
) -> None:
    assert ui_app.var_listbox.size() == 5

    # Select row 4 ('L_EB_thd') and narrow filter -> selection tracks to row 0
    _click_listbox_row(ui_app.var_listbox, 4, ui_app._on_varlist_click)
    assert ui_app.state.selected_fmap_pos == 4
    ui_app.filter_var.set("EB")
    ui_app.cmd_win.update_idletasks()
    assert ui_app.var_listbox.size() == 1
    assert ui_app.state.selected_fmap_pos == 0
    assert ui_app.var_listbox.curselection() == (0,)

    # Clear filter -> selection restores to row 4 ('L_EB_thd')!
    ui_app.filter_var.set("")
    ui_app.cmd_win.update_idletasks()
    assert ui_app.var_listbox.size() == 5
    assert ui_app.state.selected_fmap_pos == 4
    assert ui_app.var_listbox.curselection() == (4,)

    # Case-sensitive match distinguishes R_ from r_
    ui_app.filter_var.set("R_")
    ui_app.cmd_win.update_idletasks()
    assert ui_app.var_listbox.size() == 1
    assert "R_SFE_th [rad]" in ui_app.var_listbox.get(0)

    # Empty filter match should not crash
    ui_app.filter_var.set("NON_EXISTENT_XYZ")
    ui_app.cmd_win.update_idletasks()
    assert ui_app.var_listbox.size() == 0

    ui_app.filter_var.set("")
    ui_app.cmd_win.update_idletasks()
    assert ui_app.var_listbox.size() == 5


def test_ui_real_callbacks_plot_legend_clear_and_zoom(ui_app: ClmcplotApp) -> None:
    # Real _on_varlist_click + _on_canvas_click on leading '_' and '$' variables
    _click_listbox_row(ui_app.var_listbox, 2, ui_app._on_varlist_click)
    assert ui_app.state.flag == PendingMode.ADD_VAR

    ui_app._on_canvas_click(
        SimpleNamespace(button=1, inaxes=ui_app._main_axes[0], xdata=0.5)
    )
    assert len(ui_app._main_lines[0]) == 1
    assert len(ui_app._zoom_lines[0]) == 1
    assert ui_app._main_lines[0][0].get_linewidth() == pytest.approx(TRACE_LINE_WIDTH)
    assert ui_app._zoom_lines[0][0].get_linewidth() == pytest.approx(TRACE_LINE_WIDTH)
    assert ui_app._legends[0] is not None
    assert [t.get_text() for t in ui_app._legends[0].get_texts()] == ["_hidden_const"]

    # Add second variable containing '$' via Zoom axes click
    _click_listbox_row(ui_app.var_listbox, 3, ui_app._on_varlist_click)
    ui_app._on_canvas_click(
        SimpleNamespace(button=1, inaxes=ui_app._zoom_axes[0], xdata=0.5)
    )
    assert len(ui_app._main_lines[0]) == 2
    assert [t.get_text() for t in ui_app._legends[0].get_texts()] == [
        "_hidden_const",
        "cost_$usd",
    ]

    # Toggle legend: NorthEast -> NorthWest -> off -> NorthEast
    ui_app.on_toggle_legend()
    assert ui_app.state.legend_pos == "NorthWest"
    assert ui_app._legends[0] is not None
    ui_app.on_toggle_legend()
    assert ui_app.state.legend_pos == "off"
    assert ui_app._legends[0] is None
    ui_app.on_toggle_legend()
    assert ui_app.state.legend_pos == "NorthEast"
    assert ui_app._legends[0] is not None

    # Zoom in / Zoom out update zoom xlim
    span_before = ui_app._zoom_axes[0].get_xlim()[1] - ui_app._zoom_axes[0].get_xlim()[0]
    ui_app.on_zoom_in()
    span_after_in = ui_app._zoom_axes[0].get_xlim()[1] - ui_app._zoom_axes[0].get_xlim()[0]
    assert span_after_in < span_before
    ui_app.on_zoom_out()
    span_after_out = ui_app._zoom_axes[0].get_xlim()[1] - ui_app._zoom_axes[0].get_xlim()[0]
    assert span_after_out == pytest.approx(span_before)

    # Clear Last removes 2nd curve; Clear All clears everything
    ui_app.on_clear_last()
    ui_app._on_canvas_click(
        SimpleNamespace(button=1, inaxes=ui_app._main_axes[0], xdata=0.5)
    )
    assert len(ui_app._main_lines[0]) == 1

    ui_app.on_clear_all()
    assert len(ui_app._main_lines[0]) == 0
    assert ui_app._legends[0] is None


def test_ui_cursor_stepping_and_entry_focus_guard(ui_app: ClmcplotApp) -> None:
    ui_app.var_listbox.selection_clear(0, tk.END)
    ui_app.var_listbox.selection_set(2)
    initial_tick = ui_app.state.cursor_tick

    # Typing 'f' while focused in Filter Entry must NOT move cursor
    entry_event = SimpleNamespace(keysym="f", char="f", widget=ui_app.filter_entry)
    ui_app._on_key_press(entry_event)  # type: ignore[arg-type]
    assert ui_app.state.cursor_tick == initial_tick

    # Pressing 'f' on Data canvas steps forward; 'b' steps backward
    canvas_event_f = SimpleNamespace(keysym="f", char="f", widget=ui_app.canvas_widget)
    ui_app._on_key_press(canvas_event_f)  # type: ignore[arg-type]
    assert ui_app.state.cursor_tick == initial_tick + 1
    assert ui_app.var_listbox.curselection() == (2,)
    assert float(ui_app._main_cursors[0].get_xdata()[0]) == pytest.approx(
        ui_app.state.cursor_time
    )

    canvas_event_b = SimpleNamespace(keysym="b", char="b", widget=ui_app.canvas_widget)
    ui_app._on_key_press(canvas_event_b)  # type: ignore[arg-type]
    assert ui_app.state.cursor_tick == initial_tick


def test_ui_two_step_diff_and_add_sub(
    ui_app: ClmcplotApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    class FakeDiffDlg:
        def __init__(self, _parent, _label) -> None:
            self.result = (2, 0.2)

    class FakeAddSubDlg:
        def __init__(self, _parent, _n1, _n2) -> None:
            self.result = "-"

    monkeypatch.setattr(clmcplot_ui, "_DiffDialog", FakeDiffDlg)
    monkeypatch.setattr(clmcplot_ui, "_AddSubDialog", FakeAddSubDlg)

    # d/dt on var 0 -> appends dR_SFE_th/dt
    ui_app.on_diff()
    assert ui_app.state.flag == PendingMode.DIFF
    _click_listbox_row(ui_app.var_listbox, 0, ui_app._on_varlist_click)
    rows = ui_app.var_listbox.get(0, tk.END)
    assert any("dR_SFE_th/dt [rad/s]" in r for r in rows)

    # Add/Sub on var 0 and var 1 -> appends R_SFE_th-r_sfe_th
    ui_app.on_add_sub()
    assert ui_app.state.flag == PendingMode.ADDSUB_1
    _click_listbox_row(ui_app.var_listbox, 0, ui_app._on_varlist_click)
    assert ui_app.state.flag == PendingMode.ADDSUB_2
    _click_listbox_row(ui_app.var_listbox, 1, ui_app._on_varlist_click)
    rows2 = ui_app.var_listbox.get(0, tk.END)
    assert any("R_SFE_th-r_sfe_th [-]" in r for r in rows2)


def test_ui_view_save_apply_and_delete_flow(
    ui_app: ClmcplotApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    class FakeSaveViewDlg:
        def __init__(self, _parent, _default) -> None:
            self.result = "MySavedView"

    monkeypatch.setattr(clmcplot_ui, "_SaveViewDialog", FakeSaveViewDlg)

    # Plot var 0 in subplot 0 and save view with 6 subplots
    _click_listbox_row(ui_app.var_listbox, 0, ui_app._on_varlist_click)
    ui_app._on_canvas_click(
        SimpleNamespace(button=1, inaxes=ui_app._main_axes[0], xdata=0.2)
    )
    ui_app.on_save_view()
    assert ui_app.view_listbox.get(0, tk.END) == ("current", "last", "MySavedView")

    # Mutate layout: drop a subplot and clear all
    ui_app.on_del_plot()
    ui_app.on_clear_all()
    assert ui_app.state.n_subplots == 5
    assert len(ui_app._main_lines[0]) == 0

    # Apply MySavedView (row 2) via real click callback
    _click_listbox_row(ui_app.view_listbox, 2, ui_app._on_viewlist_click)
    assert ui_app.state.n_subplots == 6
    assert len(ui_app._main_axes) == 6
    assert len(ui_app._main_lines[0]) == 1
    assert ui_app.view_listbox.curselection() == (0,)

    # Delete MySavedView (row 2) -> updates view list without touching plotted lines
    ui_app.on_delete_view()
    assert ui_app.state.flag == PendingMode.DELETE_VIEW
    _click_listbox_row(ui_app.view_listbox, 2, ui_app._on_viewlist_click)
    assert ui_app.view_listbox.get(0, tk.END) == ("current", "last")
    assert ui_app.view_listbox.curselection() == (0,)
    assert len(ui_app._main_lines[0]) == 1


def test_ui_fast_open_present_and_missing_fallback(
    ui_app: ClmcplotApp, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Missing .last_data with fallback_to_dialog=False -> False
    assert ui_app.on_fast_open(fallback_to_dialog=False) is False

    # Missing .last_data with fallback_to_dialog=True calls file dialog
    saved_file = save_clmcplot_file(
        tmp_path / "d00003",
        np.arange(20, dtype=np.float64).reshape(10, 2),
        ["sig_a", "sig_b"],
        ["m", "s"],
        freq=100.0,
    )
    monkeypatch.setattr(
        clmcplot_ui.filedialog, "askopenfilename", lambda **_kw: str(saved_file)
    )
    assert ui_app.on_fast_open(fallback_to_dialog=True) is True
    assert ui_app.state.dataset is not None
    assert ui_app.state.dataset.fname == "d00003"

    # Present .last_data ("4\n" -> d00003) opens directly without file dialog
    (tmp_path / ".last_data").write_text("4\n", encoding="utf-8")
    monkeypatch.setattr(
        clmcplot_ui.filedialog,
        "askopenfilename",
        lambda **_kw: pytest.fail("Should not open dialog when .last_data resolves"),
    )
    assert ui_app.on_fast_open(fallback_to_dialog=True) is True
    assert ui_app.state.dataset.fname == "d00003"


def test_ui_large_log_zoom_slicing_and_visible_ylim(
    ui_app: ClmcplotApp, tmp_path: Path
) -> None:
    rows = LARGE_LOG_THRESHOLD + 2000
    freq = 1000.0
    t = np.arange(1, rows + 1, dtype=np.float64) / freq
    sig = np.sin(2.0 * np.pi * 1.0 * t)
    sig[-50:] = 500.0  # Huge spike far outside initial zoom window around t=0

    ds = ClmcplotDataset(
        data=sig[:, np.newaxis],
        vars=[VarSpec("big_sig", "m")],
        freq=freq,
        t=t,
        fname="d09999",
        file_path=tmp_path / "d09999",
    )
    ui_app.load_dataset(ds)

    _click_listbox_row(ui_app.var_listbox, 0, ui_app._on_varlist_click)
    ui_app._on_canvas_click(
        SimpleNamespace(button=1, inaxes=ui_app._main_axes[0], xdata=0.1)
    )

    # Zoom line is sliced to visible window (< full rows)
    zoom_xdata = ui_app._zoom_lines[0][0].get_xdata()
    assert len(zoom_xdata) < rows

    # Zoom ylim reflects local [-1, 1] signal, NOT the +500 off-window spike
    z_lo, z_hi = ui_app._zoom_axes[0].get_ylim()
    assert z_hi < 5.0 and z_lo > -5.0

    # Moving cursor onto the spike updates zoom ylim to include +500
    ui_app._on_canvas_click(
        SimpleNamespace(button=1, inaxes=ui_app._main_axes[0], xdata=t[-10])
    )
    _, z_hi_spike = ui_app._zoom_axes[0].get_ylim()
    assert z_hi_spike >= 500.0


def test_ui_save_png_export_title_readonly_fallback_and_phase_plot(
    ui_app: ClmcplotApp, tmp_path: Path
) -> None:
    ui_app.on_add_plot()
    assert ui_app.state.n_subplots == 7
    ui_app.on_del_plot()
    assert ui_app.state.n_subplots == 6

    # Save 300 dpi PNG and verify suptitle uses clean basename (no full path)
    png_path = ui_app.save_png(tmp_path / "test_export.png")
    assert png_path.is_file()
    assert png_path.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    assert ui_app._suptitle is not None
    sup_text = ui_app._suptitle.get_text()
    assert sup_text.startswith("d00042-")
    assert str(tmp_path) not in sup_text

    # Loading a new dataset clears stale export suptitle
    ui_app.load_dataset(_make_sample_dataset(tmp_path, fname="d00043"))
    assert ui_app._suptitle is None

    # Read-only source directory falls back cleanly to base_dir
    ro_dir = tmp_path / "readonly_src"
    ro_dir.mkdir()
    ro_ds = _make_sample_dataset(ro_dir, fname="d00077")
    ro_dir.chmod(0o555)
    try:
        ui_app.load_dataset(ro_ds)
        saved_fallback = ui_app.save_png()
        assert saved_fallback.parent == tmp_path
        assert saved_fallback.is_file()
    finally:
        ro_dir.chmod(0o755)

    # Open Phase Plot window and close cleanly
    phase_win = ui_app.open_phase_plot(0, 1)
    assert phase_win.winfo_exists()
    assert "Phase Plot:" in phase_win.title()
    phase_win.destroy()


def test_ui_temp_files_cleaned_on_quit(tmp_path: Path) -> None:
    if not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
        pytest.skip("No graphical DISPLAY available for Tk UI smoke tests")
    try:
        app = ClmcplotApp(base_dir=tmp_path)
    except tk.TclError as exc:
        pytest.skip(f"Tk display unavailable: {exc}")

    tmp_pdf = tmp_path / "viewer_preview.pdf"
    tmp_pdf.write_bytes(b"%PDF-1.4 stub")
    app._temp_files.append(tmp_pdf)
    app.quit()
    assert not tmp_pdf.exists()


def test_resolve_condensed_ttf_font_and_pil_fallback(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    resolved = _resolve_condensed_ttf_font(size_px=13)
    assert resolved is not None
    ttf_path, face_idx, family, size_px = resolved
    assert Path(ttf_path).is_file()
    assert isinstance(face_idx, int) and face_idx >= 0
    assert family
    assert size_px >= 11

    monkeypatch.setattr(clmcplot_ui, "_HAS_PIL", False)
    assert _resolve_condensed_ttf_font(size_px=13) is None

    if not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
        return
    try:
        fallback_app = ClmcplotApp(base_dir=tmp_path)
    except tk.TclError as exc:
        pytest.skip(f"Tk display unavailable: {exc}")
    try:
        assert type(fallback_app.var_listbox) is tk.Listbox
        assert type(fallback_app.view_listbox) is tk.Listbox
        fallback_app.load_dataset(_make_sample_dataset(tmp_path))
        assert fallback_app.var_listbox.size() == 5
    finally:
        fallback_app.quit()


def test_antialiased_listbox_two_column_center_scroll_and_filter_stability(
    ui_app: ClmcplotApp,
) -> None:
    resolved = _resolve_condensed_ttf_font(size_px=13)
    assert resolved is not None
    ttf_path, face_idx, _family, size_px = resolved

    assert isinstance(ui_app.var_listbox, AntialiasedListbox)
    assert isinstance(ui_app.view_listbox, AntialiasedListbox)

    # Filter narrowing must not cause '=' column to jump horizontally.
    ui_app.var_listbox.update()
    unfiltered_eq_x = ui_app.var_listbox._eq_x
    ui_app.filter_var.set("R_SFE")
    ui_app._on_filter_changed()
    ui_app.var_listbox.update()
    assert ui_app.var_listbox.size() == 1
    assert ui_app.var_listbox._eq_x == unfiltered_eq_x
    ui_app.filter_var.set("")
    ui_app._on_filter_changed()

    # Dedicated unit checks on two-column '=' parsing, plain centering & scrolling
    win = tk.Toplevel(ui_app.cmd_win)
    win.geometry("300x300")
    try:
        kv_lb = AntialiasedListbox(
            win,
            ttf_path=ttf_path,
            ttf_index=face_idx,
            ttf_size_px=size_px,
            height=6,
            width=260,
            justify="left",
            align_equals=True,
        )
        kv_lb.pack(fill="both", expand=True)
        rows = [f"var_{i} [m]= {(-1 if i % 2 else 1) * (i * 0.125): .4g}" for i in range(30)]
        rows[1] = "  limit_breached_last_cycle [-]= -0.002063"
        kv_lb.insert(tk.END, *rows)
        kv_lb.insert(tk.END, "plain_entry")
        kv_lb.selection_set(0)
        kv_lb.update()

        assert kv_lb.size() == 31
        assert kv_lb._parsed_items[1] == ("limit_breached_last_cycle [-]", True, "= -0.002063")
        assert kv_lb._parsed_items[-1] == ("plain_entry", False, "")
        assert kv_lb._img_item_id is not None

        # Scrolling brings offscreen rows into view cleanly
        assert kv_lb.bbox(29) is None
        kv_lb.see(29)
        kv_lb.update()
        bbox29 = kv_lb.bbox(29)
        assert bbox29 is not None
        assert kv_lb.nearest(bbox29[1] + bbox29[3] // 2) == 29
        lo, hi = kv_lb.yview() or (0.0, 1.0)
        assert lo > 0.0 and hi <= 1.0

        # Keyboard & wheel navigation update selection cleanly
        kv_lb._jump_selection(0)
        kv_lb._move_selection(+2)
        assert kv_lb.curselection() == (2,)
        kv_lb._on_wheel_down(None)
        assert (kv_lb.yview() or (0.0, 1.0))[0] > 0.0

        # Centered listbox (Views) must NOT split at '=' even if view name has '='
        view_lb = AntialiasedListbox(
            win,
            ttf_path=ttf_path,
            ttf_index=face_idx,
            ttf_size_px=size_px,
            height=10,
            width=260,
            justify="center",
            align_equals=False,
        )
        view_lb.pack()
        view_lb.insert(tk.END, "current", "last", "view=1")
        view_lb.update()
        assert view_lb.cget("justify") == "center"
        assert int(view_lb.cget("height")) == 10
        assert view_lb._parsed_items[2] == ("view=1", False, "")
    finally:
        win.destroy()


def test_ui_zoom_vertical_scale_maximizes_visible_resolution(
    ui_app: ClmcplotApp, tmp_path: Path
) -> None:
    freq = 100.0
    rows = 500
    t = 100.0 + np.arange(rows, dtype=np.float64) / freq
    # s0: small ripple +-0.01 around t=100s, +100 spike near t=104s
    s0 = 0.01 * np.sin(2.0 * np.pi * 2.0 * (t - 100.0))
    s0[400:] += 100.0
    # s1: small nonzero flat segment 0.002 around t=100s, step to 5.0 at t=103s
    s1 = np.full(rows, 0.002, dtype=np.float64)
    s1[300:] = 5.0
    # s2: steep ramp crossing tight zoom boundaries
    s2 = 20.0 * (t - 100.0)
    ds = ClmcplotDataset(
        data=np.column_stack([s0, s1, s2]),
        vars=[VarSpec("s0", "m"), VarSpec("s1", "m"), VarSpec("s2", "m")],
        freq=freq,
        t=t,
        fname="d00088",
        file_path=tmp_path / "d00088",
    )
    ui_app.load_dataset(ds)
    for idx in range(3):
        ui_app.state.add_var_to_subplot(idx, idx)
    ui_app._redraw_all_subplots()

    # Sub 0: tight scale around +-0.01 (not main plot's +100 spike)
    z0_lo, z0_hi = ui_app._zoom_axes[0].get_ylim()
    assert z0_lo >= -0.02 and z0_hi <= 0.02

    # Sub 1: small nonzero flat region tight around 0.002 (not [-1, 1])
    z1_lo, z1_hi = ui_app._zoom_axes[1].get_ylim()
    assert z1_lo == pytest.approx(0.0018)
    assert z1_hi == pytest.approx(0.0022)

    # Sub 2: zoom way in so <= 2 samples sit inside window -> interpolated
    # entry/exit crossings keep sloped trace from collapsing to flat padding.
    ui_app.state.set_cursor_idx(100)
    ui_app.state.zoom = 1000.0
    ui_app._update_zoom_axes()
    x_min, x_max = ui_app._zoom_axes[2].get_xlim()
    expected_y_lo = 20.0 * (x_min - 100.0)
    expected_y_hi = 20.0 * (x_max - 100.0)
    z2_lo, z2_hi = ui_app._zoom_axes[2].get_ylim()
    assert z2_lo <= expected_y_lo + 1e-9
    assert z2_hi >= expected_y_hi - 1e-9
    assert (z2_hi - z2_lo) < (expected_y_hi - expected_y_lo) * 1.10
