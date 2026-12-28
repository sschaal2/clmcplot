"""Unit tests for clmcplot_state controller, signal processing, and state machine."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from clmcplot_io import ClmcplotDataset, VarSpec
from clmcplot_state import (
    COMMAND_CLICK_TIMEOUT_S,
    SUBPLOT_CLICK_TIMEOUT_S,
    ZOOM_MAX,
    ZOOM_MIN,
    ClmcplotState,
    PendingMode,
)


def _make_dataset(
    tmp_path: Path,
    *,
    rows: int = 100,
    freq: float = 100.0,
    fname: str = "d00010",
    extra_cols: bool = True,
) -> ClmcplotDataset:
    t = np.arange(1, rows + 1, dtype=np.float64) / freq if rows > 0 else np.empty(0)
    if extra_cols:
        # col 0: linear ramp 2*t (constant derivative == 2.0)
        # col 1: -t
        # col 2: 1 Hz sine + 30 Hz ripple
        c0 = 2.0 * t
        c1 = -1.0 * t
        c2 = np.sin(2.0 * np.pi * 1.0 * t) + 0.5 * np.sin(2.0 * np.pi * 30.0 * t)
        data = np.column_stack([c0, c1, c2]) if rows > 0 else np.empty((0, 3))
        vars_list = [VarSpec("pos_x", "m"), VarSpec("vel_y", "m/s"), VarSpec("noisy", "rad")]
    else:
        data = (2.0 * t)[:, np.newaxis] if rows > 0 else np.empty((0, 1))
        vars_list = [VarSpec("pos_x", "m")]

    return ClmcplotDataset(
        data=data,
        vars=vars_list,
        freq=freq,
        t=t,
        fname=fname,
        file_path=tmp_path / fname,
    )


def test_initial_state_and_empty_guards(tmp_path: Path) -> None:
    st = ClmcplotState(base_dir=tmp_path, n_subplots=6)
    assert st.has_data is False
    assert st.n_subplots == 6
    assert st.zoom == pytest.approx(20.0)
    assert st.cursor_tick == 1
    assert st.cursor_time == pytest.approx(0.0)
    assert st.xlim_main == (0.0, 1.0)
    assert st.legend_pos == "NorthEast"
    assert st.flag == PendingMode.IDLE
    assert st.format_variable_rows() == []

    # Empty data operations safely return noop / False
    assert st.set_cursor_idx(5) is False
    assert st.set_cursor_time(0.5) is False
    assert st.step_cursor(1) is False
    assert st.handle_variable_click(0).action == "noop"
    assert st.handle_subplot_click(0, 0.2).action == "noop"
    assert st.add_var_to_subplot(0, 0) is False

    # Add/del subplot works even with no data
    assert st.add_subplot() == 7
    assert st.delete_subplot() is True
    assert st.n_subplots == 6


def test_load_dataset_preserves_matching_variables_and_filter(tmp_path: Path) -> None:
    st = ClmcplotState(base_dir=tmp_path, n_subplots=3)
    ds1 = _make_dataset(tmp_path, fname="d00001")
    st.load_dataset(ds1)

    assert st.has_data is True
    assert st.cursor_tick == 1
    assert (tmp_path / ".clmcplot_current_point").read_text(encoding="utf-8") == "d00001 1"

    assert st.add_var_to_subplot(0, 0) is True  # pos_x
    assert st.add_var_to_subplot(0, 2) is True  # noisy
    assert st.add_var_to_subplot(1, 1) is True  # vel_y
    st.set_filter("pos_")
    assert st.fmap == [0]

    # Load second dataset that only keeps pos_x
    ds2 = _make_dataset(tmp_path, fname="d00002", extra_cols=False)
    st.load_dataset(ds2)
    assert st.axes_names == [["pos_x"], [], []]
    assert st.axes_vars == [[0], [], []]
    assert st.fmap == [0]
    assert (tmp_path / ".clmcplot_current_point").read_text(encoding="utf-8") == "d00002 1"


def test_filter_preserves_selection_and_formats_rows(tmp_path: Path) -> None:
    st = ClmcplotState(base_dir=tmp_path)
    st.load_dataset(_make_dataset(tmp_path))

    assert st.fmap == [0, 1, 2]
    st.selected_fmap_pos = 2  # noisy (col 2)
    fmap = st.set_filter("rad")
    assert fmap == [2]
    assert st.selected_fmap_pos == 0

    st.set_filter("")
    assert st.fmap == [0, 1, 2]
    assert st.selected_fmap_pos == 2  # preserved col 2!

    assert st.set_filter("nonexistent_xyz") == []
    assert st.selected_fmap_pos is None
    assert st.format_variable_rows() == []

    st.set_filter("pos_x")
    rows = st.format_variable_rows()
    assert len(rows) == 1
    assert "pos_x [m]" in rows[0]
    assert "=  0.02" in rows[0]


def test_cursor_zoom_and_legend(tmp_path: Path) -> None:
    st = ClmcplotState(base_dir=tmp_path)
    st.load_dataset(_make_dataset(tmp_path, rows=50, freq=100.0))

    assert st.step_cursor(-1) is False
    assert st.step_cursor(1) is True
    assert st.cursor_idx == 1
    assert st.cursor_tick == 2
    assert st.cursor_time == pytest.approx(0.02)
    assert (tmp_path / ".clmcplot_current_point").read_text(encoding="utf-8") == "d00010 2"

    # Clamping and time snapping: round(x * freq) clamped [1, rows]
    assert st.set_cursor_time(10.0) is True
    assert st.cursor_tick == 50
    assert st.set_cursor_time(10.0) is False  # unchanged -> False
    assert st.set_cursor_time(0.0) is True
    assert st.cursor_tick == 1

    # Zoom bounds
    for _ in range(30):
        st.zoom_in()
    assert st.zoom == pytest.approx(ZOOM_MAX)
    assert st.zoom_in() is False

    for _ in range(30):
        st.zoom_out()
    assert st.zoom == pytest.approx(ZOOM_MIN)
    assert st.zoom_out() is False

    half = st.dataset.duration / st.zoom
    assert st.xlim_zoom == pytest.approx((st.cursor_time - half, st.cursor_time + half))

    # Legend cycle
    assert st.cycle_legend() == "NorthWest"
    assert st.cycle_legend() == "off"
    assert st.cycle_legend() == "NorthEast"


def test_subplot_operations_and_views(tmp_path: Path) -> None:
    st = ClmcplotState(base_dir=tmp_path, n_subplots=2)
    st.load_dataset(_make_dataset(tmp_path))

    assert st.add_var_to_subplot(0, 0) is True
    assert st.add_var_to_subplot(0, 0) is False  # duplicate rejected
    assert st.add_var_to_subplot(0, 1) is True
    assert st.add_var_to_subplot(99, 0) is False

    assert st.default_save_view_name() == "View_1"
    saved = st.save_view("  ")
    assert saved.name == "View_1"
    assert (tmp_path / ".clmcplot.json").is_file()

    # Mutate current layout, save a second view with 1 subplot
    assert st.delete_subplot() is True
    assert st.n_subplots == 1
    assert st.delete_subplot() is False  # minimum 1 enforced
    st.clear_all_subplots()
    assert st.axes_vars == [[]]

    saved2 = st.save_view("Compact")
    assert saved2.name == "Compact"

    # Applying View_1 saves prior 1-subplot layout into "last" and restores 2 subplots
    ok, _ = st.apply_view(2)
    assert ok is True
    assert st.n_subplots == 2
    assert st.axes_vars == [[0, 1], []]
    assert st.views[1].n_subplots == 1

    # Selecting "current" (0) is no-op; selecting "last" (1) restores 1-subplot layout
    assert st.apply_view(0)[0] is False
    assert st.apply_view(1)[0] is True
    assert st.n_subplots == 1

    # Reload from disk preserves saved views
    st2 = ClmcplotState(base_dir=tmp_path, n_subplots=6)
    assert [v.name for v in st2.views] == ["current", "last", "View_1", "Compact"]

    # Deleting built-in views rejected
    assert st2.delete_view(0)[0] is False
    assert st2.delete_view(1)[0] is False
    assert st2.delete_view(2)[0] is True
    assert [v.name for v in st2.views] == ["current", "last", "Compact"]


def test_compute_derivative_and_edge_cases(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    st = ClmcplotState(base_dir=tmp_path)
    st.load_dataset(_make_dataset(tmp_path, rows=200, freq=100.0))

    # Unfiltered derivative on linear ramp 2*t -> exact 2.0 everywhere (no 0 spike at idx 0)
    idx_raw, warn_raw = st.compute_derivative(0, order=2, cutoff=0.0)
    assert warn_raw is None
    assert st.dataset.vars[idx_raw] == VarSpec("dpos_x/dt", "m/s")
    np.testing.assert_allclose(st.dataset.data[:, idx_raw], 2.0, atol=1e-10)

    # Filtered derivative attenuates 30 Hz ripple on col 2
    idx_raw_n, _ = st.compute_derivative(2, order=0, cutoff=0.2)
    idx_filt_n, warn_filt = st.compute_derivative(2, order=2, cutoff=0.1)
    assert warn_filt is None
    assert np.std(st.dataset.data[:, idx_filt_n]) < np.std(st.dataset.data[:, idx_raw_n])

    # Short signal <= padlen (rows=5, default padlen for order=2 is 9)
    st_short5 = ClmcplotState(base_dir=tmp_path)
    st_short5.load_dataset(_make_dataset(tmp_path, rows=5, freq=50.0))
    idx5, warn5 = st_short5.compute_derivative(0, order=2, cutoff=0.2)
    assert warn5 is not None and "padlen" in warn5
    np.testing.assert_allclose(st_short5.dataset.data[:, idx5], 2.0, atol=1e-6)

    # Ultra-short signal (rows=3 and rows=1)
    st_short3 = ClmcplotState(base_dir=tmp_path)
    st_short3.load_dataset(_make_dataset(tmp_path, rows=3, freq=50.0))
    idx3, warn3 = st_short3.compute_derivative(0, order=2, cutoff=0.2)
    assert warn3 is not None
    np.testing.assert_allclose(st_short3.dataset.data[:, idx3], 2.0, atol=1e-10)

    st_one = ClmcplotState(base_dir=tmp_path)
    st_one.load_dataset(_make_dataset(tmp_path, rows=1, freq=50.0))
    idx1, warn1 = st_one.compute_derivative(0, order=2, cutoff=0.2)
    assert warn1 is not None
    np.testing.assert_array_equal(st_one.dataset.data[:, idx1], [0.0])

    # Non-finite values skip filter safely with warning
    st.dataset.data[10, 0] = np.nan
    _, warn_nan = st.compute_derivative(0, order=2, cutoff=0.2)
    assert warn_nan is not None and "non-finite" in warn_nan.lower()

    # Cutoff >= 1.0 with positive order warns and returns raw derivative
    st_warn = ClmcplotState(base_dir=tmp_path)
    st_warn.load_dataset(_make_dataset(tmp_path, rows=50, freq=100.0))
    idx_hi, warn_hi = st_warn.compute_derivative(0, order=2, cutoff=1.0)
    assert warn_hi is not None and "outside (0, 1)" in warn_hi
    np.testing.assert_allclose(st_warn.dataset.data[:, idx_hi], 2.0, atol=1e-10)

    # Filter output becoming non-finite falls back cleanly to raw derivative + warning
    monkeypatch.setattr(
        "clmcplot_state.signal.sosfiltfilt",
        lambda sos, x, **kw: np.full_like(x, np.nan),
    )
    idx_ext, warn_ext = st_warn.compute_derivative(0, order=2, cutoff=0.2)
    assert warn_ext is not None and "non-finite" in warn_ext.lower()
    np.testing.assert_allclose(st_warn.dataset.data[:, idx_ext], 2.0, atol=1e-10)


def test_compute_add_sub_and_phase_pair(tmp_path: Path) -> None:
    st = ClmcplotState(base_dir=tmp_path)
    st.load_dataset(_make_dataset(tmp_path, rows=10, freq=10.0))

    idx_add = st.compute_add_sub(0, 1, "+")
    assert st.dataset.vars[idx_add] == VarSpec("pos_x+vel_y", "-")
    np.testing.assert_allclose(
        st.dataset.data[:, idx_add],
        st.dataset.data[:, 0] + st.dataset.data[:, 1],
    )

    idx_sub = st.compute_add_sub(0, 1, "-")
    assert st.dataset.vars[idx_sub] == VarSpec("pos_x-vel_y", "-")
    np.testing.assert_allclose(
        st.dataset.data[:, idx_sub],
        st.dataset.data[:, 0] - st.dataset.data[:, 1],
    )

    with pytest.raises(ValueError):
        st.compute_add_sub(0, 1, "*")

    x, y, vx, vy = st.phase_pair(0, 1)
    assert vx.name == "pos_x" and vy.name == "vel_y"
    np.testing.assert_array_equal(x, st.dataset.data[:, 0])
    np.testing.assert_array_equal(y, st.dataset.data[:, 1])


def test_state_machine_timeouts_and_reentrancy(tmp_path: Path) -> None:
    st = ClmcplotState(base_dir=tmp_path, n_subplots=3)
    st.load_dataset(_make_dataset(tmp_path, rows=100, freq=100.0))
    t0 = 100.0

    # Variable click arms ADD_VAR; subplot click < 5s adds trace and clears mode
    r1 = st.handle_variable_click(0, now=t0)
    assert r1.action == "mode_changed"
    assert st.flag == PendingMode.ADD_VAR

    r2 = st.handle_subplot_click(1, 0.5, now=t0 + 4.9)
    assert r2.action == "redraw_subplot"
    assert st.axes_vars[1] == [0]
    assert st.flag == PendingMode.IDLE

    # Clicking again immediately moves cursor instead of re-adding
    r3 = st.handle_subplot_click(1, 0.5, now=t0 + 4.95)
    assert r3.action == "cursor_moved"
    assert st.cursor_tick == 50

    # At exact timeout (5.0s), ADD_VAR expires and click moves cursor
    st.handle_variable_click(1, now=t0 + 10.0)
    r_exp = st.handle_subplot_click(1, 0.25, now=t0 + 10.0 + SUBPLOT_CLICK_TIMEOUT_S)
    assert r_exp.action == "cursor_moved"
    assert st.axes_vars[1] == [0]
    assert st.flag == PendingMode.IDLE

    # CLEAR_LAST pops trace if >= 2 traces, clears subplot if < 2 traces
    st.add_var_to_subplot(0, 0)
    st.add_var_to_subplot(0, 1)
    st.arm_mode(PendingMode.CLEAR_LAST, now=t0 + 20.0)
    st.handle_subplot_click(0, 0.1, now=t0 + 21.0)
    assert st.axes_vars[0] == [0]
    st.arm_mode(PendingMode.CLEAR_LAST, now=t0 + 22.0)
    st.handle_subplot_click(0, 0.1, now=t0 + 23.0)
    assert st.axes_vars[0] == []

    # CLEAR_PLOT clears all traces on clicked subplot
    st.add_var_to_subplot(2, 0)
    st.add_var_to_subplot(2, 1)
    st.arm_mode(PendingMode.CLEAR_PLOT, now=t0 + 25.0)
    st.handle_subplot_click(2, 0.1, now=t0 + 26.0)
    assert st.axes_vars[2] == []

    # PHASE_1 -> PHASE_2 has no timeout on step 2 (succeeds even >6s later)
    st.arm_mode(PendingMode.PHASE_1, now=t0 + 30.0)
    rp1 = st.handle_variable_click(0, now=t0 + 30.0 + COMMAND_CLICK_TIMEOUT_S)
    assert rp1.action == "mode_changed"
    assert st.flag == PendingMode.PHASE_2
    rp2 = st.handle_variable_click(1, now=t0 + 30.0 + COMMAND_CLICK_TIMEOUT_S + 25.0)
    assert rp2.action == "open_phase_plot"
    assert (rp2.var1_idx, rp2.var2_idx) == (0, 1)
    assert st.flag == PendingMode.IDLE

    # ADDSUB_1 -> ADDSUB_2 also has no timeout on step 2
    st.arm_mode(PendingMode.ADDSUB_1, now=t0 + 50.0)
    ra1 = st.handle_variable_click(0, now=t0 + 51.0)
    assert ra1.action == "mode_changed"
    assert st.flag == PendingMode.ADDSUB_2
    ra2 = st.handle_variable_click(2, now=t0 + 80.0)
    assert ra2.action == "prompt_addsub"
    assert (ra2.var1_idx, ra2.var2_idx) == (0, 2)
    assert st.flag == PendingMode.IDLE

    # DIFF active vs expired
    st.arm_mode(PendingMode.DIFF, now=t0 + 90.0)
    assert st.handle_variable_click(1, now=t0 + 92.0).action == "prompt_diff"
    st.arm_mode(PendingMode.DIFF, now=t0 + 100.0)
    rd_exp = st.handle_variable_click(1, now=t0 + 106.1)
    assert rd_exp.action == "mode_changed"
    assert st.flag == PendingMode.ADD_VAR

    # Subplot click while in list-only mode (DIFF/PHASE_1/DELETE_VIEW) cancels mode & moves cursor
    st.arm_mode(PendingMode.DIFF, now=t0 + 110.0)
    r_noswallow = st.handle_subplot_click(0, 0.8, now=t0 + 111.0)
    assert r_noswallow.action == "cursor_moved"
    assert st.cursor_tick == 80
    assert st.flag == PendingMode.IDLE

    # DELETE_VIEW protects built-in views and resets flag cleanly
    st.save_view("TempView")
    st.arm_mode(PendingMode.DELETE_VIEW, now=t0 + 120.0)
    r_builtin = st.handle_view_click(0, now=t0 + 121.0)
    assert r_builtin.action == "error"
    assert st.flag == PendingMode.IDLE

    st.arm_mode(PendingMode.DELETE_VIEW, now=t0 + 125.0)
    r_del = st.handle_view_click(2, now=t0 + 126.0)
    assert r_del.action == "views_changed"
    assert len(st.views) == 2
    assert st.flag == PendingMode.IDLE

    # Expired DELETE_VIEW applies view instead of deleting
    st.save_view("KeepView")
    st.arm_mode(PendingMode.DELETE_VIEW, now=t0 + 130.0)
    r_vexp = st.handle_view_click(2, now=t0 + 136.5)
    assert r_vexp.action == "redraw_all"
    assert len(st.views) == 3
    assert st.flag == PendingMode.IDLE


def test_current_point_writes_full_path_outside_base_dir(tmp_path: Path) -> None:
    base_dir = tmp_path / "work"
    other_dir = tmp_path / "logs"
    base_dir.mkdir()
    other_dir.mkdir()

    st = ClmcplotState(base_dir=base_dir)
    ds_outside = _make_dataset(other_dir, rows=10, freq=100.0, fname="d00099")
    st.load_dataset(ds_outside)

    cp = base_dir / ".clmcplot_current_point"
    assert cp.read_text(encoding="utf-8") == f"{other_dir / 'd00099'} 1"
    st.step_cursor(1)
    assert cp.read_text(encoding="utf-8") == f"{other_dir / 'd00099'} 2"
