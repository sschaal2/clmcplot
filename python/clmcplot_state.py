"""Headless state, signal processing, and interaction state machine for clmcplot."""

from __future__ import annotations

import copy
import time
from dataclasses import dataclass
from enum import IntEnum
from pathlib import Path

import numpy as np
from scipy import signal

from clmcplot_io import (
    ClmcplotDataset,
    VarSpec,
    ViewDef,
    load_views,
    save_views,
    write_current_point,
)

LEGEND_MODES = ("NorthEast", "NorthWest", "off")
SUBPLOT_CLICK_TIMEOUT_S = 5.0
COMMAND_CLICK_TIMEOUT_S = 6.0
ZOOM_MIN = 1.0
ZOOM_MAX = 2500.0
ZOOM_FACTOR = 1.5


class PendingMode(IntEnum):
    """Timed interaction modes matching MATLAB MRDS.flag values."""

    IDLE = 0
    ADD_VAR = 1
    CLEAR_PLOT = 2
    CLEAR_LAST = 3
    PHASE_1 = 4
    PHASE_2 = 5
    DIFF = 6
    ADDSUB_1 = 7
    ADDSUB_2 = 8
    DELETE_VIEW = 100


@dataclass
class ActionResult:
    """Outcome emitted by UI interaction dispatchers for the GUI layer to render."""

    action: str
    subplot_idx: int | None = None
    var1_idx: int | None = None
    var2_idx: int | None = None
    message: str | None = None


class ClmcplotState:
    """Pure Python state container and controller logic for clmcplot."""

    def __init__(
        self, base_dir: str | Path | None = None, n_subplots: int = 6
    ) -> None:
        self.base_dir: Path = Path(base_dir) if base_dir is not None else Path.cwd()
        self.n_subplots: int = max(1, int(n_subplots))
        self.axes_vars: list[list[int]] = [[] for _ in range(self.n_subplots)]
        self.axes_names: list[list[str]] = [[] for _ in range(self.n_subplots)]
        self.zoom: float = 20.0
        self.cursor_idx: int = 0
        self.legend_pos: str = "NorthEast"
        self.flag: PendingMode = PendingMode.IDLE
        self.flag_time: float = 0.0
        self.var1: int | None = None
        self.var2: int | None = None
        self.filter_text: str = ""
        self.fmap: list[int] = []
        self.selected_fmap_pos: int | None = None
        self.dataset: ClmcplotDataset | None = None
        self.views: list[ViewDef] = load_views(
            self.base_dir, default_n_subplots=self.n_subplots
        )

    @property
    def has_data(self) -> bool:
        """True when a non-empty dataset (rows > 0 and cols > 0) is loaded."""
        return (
            self.dataset is not None
            and self.dataset.rows > 0
            and self.dataset.cols > 0
        )

    @property
    def cursor_tick(self) -> int:
        """1-based tick index matching MATLAB MRDS.cursor."""
        return self.cursor_idx + 1 if self.has_data else 1

    @property
    def cursor_time(self) -> float:
        """Timestamp (seconds) at the current cursor position."""
        if not self.has_data or self.dataset is None:
            return 0.0
        idx = min(max(0, self.cursor_idx), self.dataset.rows - 1)
        return float(self.dataset.t[idx])

    @property
    def xlim_main(self) -> tuple[float, float]:
        """Full time-range x-limits `[0, duration]` for main subplots."""
        if not self.has_data or self.dataset is None:
            return (0.0, 1.0)
        return (0.0, self.dataset.duration)

    @property
    def xlim_zoom(self) -> tuple[float, float]:
        """Centered x-limits `t_cur +/- duration/zoom` for zoom subplots."""
        if not self.has_data or self.dataset is None:
            half = 1.0 / self.zoom
            return (-half, half)
        half = self.dataset.duration / self.zoom
        t_cur = self.cursor_time
        return (t_cur - half, t_cur + half)

    def default_save_view_name(self) -> str:
        """Return default view name `'View_<N>'` skipping `'current'` and `'last'`."""
        return f"View_{max(1, len(self.views) + 1 - 2)}"

    def _resolve_axes_vars_from_names(self) -> None:
        """Re-bind `axes_vars` indices from `axes_names` against the active dataset."""
        if self.dataset is None:
            self.axes_vars = [[] for _ in range(self.n_subplots)]
            return

        name_to_idx: dict[str, int] = {}
        for idx, var in enumerate(self.dataset.vars):
            name_to_idx.setdefault(var.name, idx)

        new_vars: list[list[int]] = []
        new_names: list[list[str]] = []
        for names in self.axes_names[: self.n_subplots]:
            sub_vars: list[int] = []
            sub_names: list[str] = []
            for name in names:
                idx = name_to_idx.get(name)
                if idx is not None and idx not in sub_vars:
                    sub_vars.append(idx)
                    sub_names.append(self.dataset.vars[idx].name)
            new_vars.append(sub_vars)
            new_names.append(sub_names)

        while len(new_vars) < self.n_subplots:
            new_vars.append([])
            new_names.append([])

        self.axes_vars = new_vars
        self.axes_names = new_names

    def _current_point_label(self) -> str:
        """Return basename inside `base_dir` or full path outside (MATLAB parity)."""
        if self.dataset is None:
            return ""
        try:
            same_dir = self.dataset.file_path.parent.resolve() == self.base_dir.resolve()
        except OSError:
            same_dir = self.dataset.file_path.parent == self.base_dir
        return self.dataset.fname if same_dir else str(self.dataset.file_path)

    def load_dataset(self, dataset: ClmcplotDataset) -> None:
        """Activate a loaded dataset while preserving matching plotted variable names."""
        self.dataset = dataset
        self.cursor_idx = 0
        self.cancel_mode()
        self._resolve_axes_vars_from_names()
        self.set_filter(self.filter_text)
        if self.has_data:
            write_current_point(
                self._current_point_label(),
                self.cursor_tick,
                target_dir=self.base_dir,
            )

    def set_filter(self, filter_text: str) -> list[int]:
        """Filter variables by case-sensitive substring on `'name [unit]'`."""
        self.filter_text = filter_text
        prev_var_idx: int | None = None
        if self.selected_fmap_pos is not None and 0 <= self.selected_fmap_pos < len(
            self.fmap
        ):
            prev_var_idx = self.fmap[self.selected_fmap_pos]

        if self.dataset is None:
            self.fmap = []
            self.selected_fmap_pos = None
            return []

        if not filter_text:
            self.fmap = list(range(self.dataset.cols))
        else:
            self.fmap = [
                idx
                for idx, var in enumerate(self.dataset.vars)
                if filter_text in var.display_label
            ]

        if not self.fmap:
            self.selected_fmap_pos = None
        elif prev_var_idx is not None and prev_var_idx in self.fmap:
            self.selected_fmap_pos = self.fmap.index(prev_var_idx)
        else:
            self.selected_fmap_pos = 0

        return list(self.fmap)

    def format_variable_rows(self) -> list[str]:
        """Format filtered variable labels with values at the current cursor tick."""
        if self.dataset is None or not self.fmap:
            return []
        has_rows = self.dataset.rows > 0
        row_idx = min(max(0, self.cursor_idx), self.dataset.rows - 1) if has_rows else 0
        rows: list[str] = []
        for col_idx in self.fmap:
            var = self.dataset.vars[col_idx]
            val = float(self.dataset.data[row_idx, col_idx]) if has_rows else 0.0
            rows.append(f"{var.display_label:>25}= {val: .4g}")
        return rows

    def arm_mode(self, mode: PendingMode, now: float | None = None) -> None:
        """Enter a timed interaction mode."""
        self.flag = PendingMode(mode)
        self.flag_time = time.monotonic() if now is None else float(now)
        if self.flag in (
            PendingMode.IDLE,
            PendingMode.PHASE_1,
            PendingMode.ADDSUB_1,
            PendingMode.DIFF,
            PendingMode.CLEAR_PLOT,
            PendingMode.CLEAR_LAST,
            PendingMode.DELETE_VIEW,
        ):
            self.var1 = None
            self.var2 = None

    def cancel_mode(self) -> None:
        """Reset pending state machine back to `IDLE`."""
        self.flag = PendingMode.IDLE
        self.flag_time = 0.0
        self.var1 = None
        self.var2 = None

    def is_mode_active(
        self,
        modes: PendingMode | tuple[PendingMode, ...],
        timeout_s: float,
        now: float | None = None,
        *,
        strict: bool = False,
    ) -> bool:
        """Return True if `self.flag` is in `modes` and within `timeout_s` seconds."""
        mode_tuple = (modes,) if isinstance(modes, PendingMode) else modes
        if self.flag not in mode_tuple:
            return False
        t_now = time.monotonic() if now is None else float(now)
        elapsed = t_now - self.flag_time
        if elapsed < 0.0:
            return False
        return elapsed < timeout_s if strict else elapsed <= timeout_s

    def set_cursor_idx(self, idx: int) -> bool:
        """Set 0-based cursor index (clamped) and persist `.clmcplot_current_point`."""
        if not self.has_data or self.dataset is None:
            return False
        clamped = min(max(0, int(idx)), self.dataset.rows - 1)
        if clamped == self.cursor_idx:
            return False
        self.cursor_idx = clamped
        write_current_point(
            self._current_point_label(),
            self.cursor_tick,
            target_dir=self.base_dir,
        )
        return True

    def set_cursor_time(self, x_val: float) -> bool:
        """Snap cursor to the nearest sample for time `x_val` (seconds)."""
        if not self.has_data or self.dataset is None:
            return False
        tick_1based = int(np.rint(float(x_val) * self.dataset.freq))
        tick_1based = min(max(1, tick_1based), self.dataset.rows)
        return self.set_cursor_idx(tick_1based - 1)

    def step_cursor(self, delta: int) -> bool:
        """Advance or rewind cursor by `delta` samples."""
        if not self.has_data:
            return False
        return self.set_cursor_idx(self.cursor_idx + int(delta))

    def zoom_in(self) -> bool:
        """Increase zoom factor by `ZOOM_FACTOR` up to `ZOOM_MAX`."""
        if self.zoom >= ZOOM_MAX:
            return False
        self.zoom = min(ZOOM_MAX, self.zoom * ZOOM_FACTOR)
        return True

    def zoom_out(self) -> bool:
        """Decrease zoom factor by `ZOOM_FACTOR` down to `ZOOM_MIN`."""
        if self.zoom <= ZOOM_MIN:
            return False
        self.zoom = max(ZOOM_MIN, self.zoom / ZOOM_FACTOR)
        return True

    def cycle_legend(self) -> str:
        """Cycle legend placement `NorthEast -> NorthWest -> off -> NorthEast`."""
        try:
            idx = LEGEND_MODES.index(self.legend_pos)
        except ValueError:
            idx = -1
        self.legend_pos = LEGEND_MODES[(idx + 1) % len(LEGEND_MODES)]
        return self.legend_pos

    def add_var_to_subplot(self, subplot_idx: int, var_idx: int) -> bool:
        """Attach `var_idx` to `subplot_idx` unless out of range or already plotted."""
        if self.dataset is None or not (0 <= subplot_idx < self.n_subplots):
            return False
        if not (0 <= var_idx < self.dataset.cols):
            return False
        if var_idx in self.axes_vars[subplot_idx]:
            return False
        self.axes_vars[subplot_idx].append(var_idx)
        self.axes_names[subplot_idx].append(self.dataset.vars[var_idx].name)
        return True

    def clear_subplot(self, subplot_idx: int) -> bool:
        """Remove all traces from `subplot_idx`."""
        if not (0 <= subplot_idx < self.n_subplots):
            return False
        self.axes_vars[subplot_idx] = []
        self.axes_names[subplot_idx] = []
        return True

    def clear_last_from_subplot(self, subplot_idx: int) -> bool:
        """Remove the most recently added trace from `subplot_idx`."""
        if not (0 <= subplot_idx < self.n_subplots):
            return False
        if not self.axes_vars[subplot_idx]:
            return False
        self.axes_vars[subplot_idx].pop()
        self.axes_names[subplot_idx].pop()
        return True

    def clear_all_subplots(self) -> None:
        """Clear traces across every subplot and reset pending mode."""
        self.axes_vars = [[] for _ in range(self.n_subplots)]
        self.axes_names = [[] for _ in range(self.n_subplots)]
        self.cancel_mode()

    def add_subplot(self) -> int:
        """Append a new empty subplot at the top and return the updated count."""
        self.n_subplots += 1
        self.axes_vars.append([])
        self.axes_names.append([])
        self.cancel_mode()
        return self.n_subplots

    def delete_subplot(self) -> bool:
        """Remove the top subplot while preserving at least 1 subplot."""
        if self.n_subplots <= 1:
            return False
        self.n_subplots -= 1
        self.axes_vars.pop()
        self.axes_names.pop()
        self.cancel_mode()
        return True

    def apply_view(self, view_idx: int) -> tuple[bool, str]:
        """Apply a saved view (`view_idx >= 1`), saving prior state into `'last'`."""
        if not (0 <= view_idx < len(self.views)):
            return False, "Invalid view index"
        if view_idx == 0:
            return False, "Current view selected"

        if view_idx >= 2 and len(self.views) >= 2:
            self.views[1] = ViewDef(
                name="last",
                n_subplots=self.n_subplots,
                axes_names=copy.deepcopy(self.axes_names),
            )

        target = self.views[view_idx]
        count = max(1, int(target.n_subplots))
        copied_axes = [list(names) for names in target.axes_names[:count]]
        while len(copied_axes) < count:
            copied_axes.append([])

        self.n_subplots = count
        self.axes_names = copied_axes
        self._resolve_axes_vars_from_names()
        return True, f"Applied view '{target.name}'"

    def save_view(self, name: str) -> ViewDef:
        """Save the current subplot layout as a named view and persist to disk."""
        clean_name = name.strip() or self.default_save_view_name()
        new_view = ViewDef(
            name=clean_name,
            n_subplots=self.n_subplots,
            axes_names=copy.deepcopy(self.axes_names),
        )
        self.views.append(new_view)
        save_views(self.views, self.base_dir)
        return new_view

    def delete_view(self, view_idx: int) -> tuple[bool, str]:
        """Delete a user-saved view (`view_idx >= 2`) and persist to disk."""
        if not (0 <= view_idx < len(self.views)):
            return False, "Invalid view index"
        if view_idx < 2:
            return False, 'The "current" and "last" views cannot be deleted'
        removed = self.views.pop(view_idx)
        save_views(self.views, self.base_dir)
        return True, f"Deleted view '{removed.name}'"

    def compute_derivative(
        self, var_idx: int, order: int = 2, cutoff: float = 0.2
    ) -> tuple[int, str | None]:
        """Compute `d<var>/dt` with optional zero-phase Butterworth filtering."""
        if not self.has_data or self.dataset is None:
            raise ValueError("No data loaded")
        if not (0 <= var_idx < self.dataset.cols):
            raise IndexError(f"Variable index {var_idx} out of range")

        col = self.dataset.data[:, var_idx]
        rows = self.dataset.rows
        warning: str | None = None

        if rows < 2:
            filt_x = np.zeros(rows, dtype=np.float64)
            warning = "Signal has fewer than 2 samples; derivative set to zero"
        else:
            diffs = np.diff(col)
            # Prepend first difference (MATLAB `[x(1); x]`), avoiding a 0 spike at t=0.
            dx = np.concatenate(([diffs[0]], diffs)) * self.dataset.freq

            order_f = float(order)
            cutoff_f = float(cutoff)
            if not np.isfinite(order_f) or order_f < 0.0:
                filt_x = dx
                warning = f"Invalid filter order {order}; using raw derivative"
            elif order_f == 0.0 or cutoff_f == 0.0:
                filt_x = dx
            elif order_f != int(order_f):
                filt_x = dx
                warning = f"Non-integer filter order {order}; using raw derivative"
            elif not np.isfinite(cutoff_f) or cutoff_f < 0.0 or cutoff_f >= 1.0:
                filt_x = dx
                warning = (
                    f"Filter cutoff {cutoff} outside (0, 1); using raw derivative"
                )
            elif not np.all(np.isfinite(dx)):
                filt_x = dx
                warning = "Signal contains non-finite values; skipped Butterworth filter"
            else:
                order_int = int(order_f)
                sos = signal.butter(order_int, cutoff_f, btype="low", output="sos")
                ntaps = 2 * sos.shape[0] + 1 - min(
                    int(np.sum(sos[:, 2] == 0.0)),
                    int(np.sum(sos[:, 5] == 0.0)),
                )
                default_padlen = 3 * ntaps
                if rows <= 3:
                    filt_x = dx
                    warning = (
                        f"Signal too short ({rows} samples) for zero-phase filtering; "
                        "using raw derivative"
                    )
                elif rows <= default_padlen:
                    padlen = rows - 1
                    filt_x = signal.sosfiltfilt(sos, dx, padlen=padlen)
                    warning = (
                        f"Short signal ({rows} <= {default_padlen}); "
                        f"reduced filter padlen to {padlen}"
                    )
                else:
                    filt_x = signal.sosfiltfilt(sos, dx)

                if not np.all(np.isfinite(filt_x)):
                    filt_x = dx
                    warning = (
                        f"Butterworth filter (order={order_int}, cutoff={cutoff_f}) "
                        "produced non-finite values; using raw derivative"
                    )

        src_var = self.dataset.vars[var_idx]
        self.dataset.data = np.hstack((self.dataset.data, filt_x[:, np.newaxis]))
        self.dataset.vars.append(
            VarSpec(name=f"d{src_var.name}/dt", unit=f"{src_var.unit}/s")
        )
        new_idx = self.dataset.cols - 1
        self.set_filter(self.filter_text)
        return new_idx, warning

    def compute_add_sub(self, var1_idx: int, var2_idx: int, op: str) -> int:
        """Append `<var1>+<var2>` or `<var1>-<var2>` with unit `'-'` to dataset."""
        if not self.has_data or self.dataset is None:
            raise ValueError("No data loaded")
        if not (0 <= var1_idx < self.dataset.cols) or not (
            0 <= var2_idx < self.dataset.cols
        ):
            raise IndexError("Variable index out of range")
        if op not in ("+", "-"):
            raise ValueError(f"Unsupported Add/Sub operation: {op!r}")

        c1 = self.dataset.data[:, var1_idx]
        c2 = self.dataset.data[:, var2_idx]
        derived = c1 + c2 if op == "+" else c1 - c2

        v1 = self.dataset.vars[var1_idx]
        v2 = self.dataset.vars[var2_idx]
        self.dataset.data = np.hstack((self.dataset.data, derived[:, np.newaxis]))
        self.dataset.vars.append(VarSpec(name=f"{v1.name}{op}{v2.name}", unit="-"))
        new_idx = self.dataset.cols - 1
        self.set_filter(self.filter_text)
        return new_idx

    def phase_pair(
        self, var1_idx: int, var2_idx: int
    ) -> tuple[np.ndarray, np.ndarray, VarSpec, VarSpec]:
        """Return `(x_data, y_data, var1_spec, var2_spec)` for a phase plot."""
        if not self.has_data or self.dataset is None:
            raise ValueError("No data loaded")
        if not (0 <= var1_idx < self.dataset.cols) or not (
            0 <= var2_idx < self.dataset.cols
        ):
            raise IndexError("Variable index out of range")
        return (
            self.dataset.data[:, var1_idx].copy(),
            self.dataset.data[:, var2_idx].copy(),
            self.dataset.vars[var1_idx],
            self.dataset.vars[var2_idx],
        )

    def handle_variable_click(
        self, fmap_pos: int, now: float | None = None
    ) -> ActionResult:
        """Process a click in the filtered variable listbox."""
        if (
            not self.has_data
            or self.dataset is None
            or not (0 <= fmap_pos < len(self.fmap))
        ):
            return ActionResult(action="noop")

        self.selected_fmap_pos = fmap_pos
        var_idx = self.fmap[fmap_pos]
        t_now = time.monotonic() if now is None else float(now)

        if self.flag == PendingMode.ADDSUB_1 and self.is_mode_active(
            PendingMode.ADDSUB_1, COMMAND_CLICK_TIMEOUT_S, now=t_now
        ):
            self.var1 = var_idx
            self.flag = PendingMode.ADDSUB_2
            self.flag_time = t_now
            return ActionResult(
                action="mode_changed",
                var1_idx=var_idx,
                message=f"Add/Sub: selected '{self.dataset.vars[var_idx].name}', choose 2nd variable",
            )

        if self.flag == PendingMode.ADDSUB_2 and self.var1 is not None:
            v1 = self.var1
            self.cancel_mode()
            return ActionResult(
                action="prompt_addsub", var1_idx=v1, var2_idx=var_idx
            )

        if self.flag == PendingMode.PHASE_1 and self.is_mode_active(
            PendingMode.PHASE_1, COMMAND_CLICK_TIMEOUT_S, now=t_now
        ):
            self.var1 = var_idx
            self.flag = PendingMode.PHASE_2
            self.flag_time = t_now
            return ActionResult(
                action="mode_changed",
                var1_idx=var_idx,
                message=f"Phase Plot: selected '{self.dataset.vars[var_idx].name}', choose Y variable",
            )

        if self.flag == PendingMode.PHASE_2 and self.var1 is not None:
            v1 = self.var1
            self.cancel_mode()
            return ActionResult(
                action="open_phase_plot", var1_idx=v1, var2_idx=var_idx
            )

        if self.flag == PendingMode.DIFF and self.is_mode_active(
            PendingMode.DIFF, COMMAND_CLICK_TIMEOUT_S, now=t_now
        ):
            self.cancel_mode()
            return ActionResult(action="prompt_diff", var1_idx=var_idx)

        self.arm_mode(PendingMode.ADD_VAR, now=t_now)
        return ActionResult(
            action="mode_changed",
            var1_idx=var_idx,
            message=f"Click a subplot within 5s to plot '{self.dataset.vars[var_idx].name}'",
        )

    def handle_subplot_click(
        self, subplot_idx: int, x_data: float | None, now: float | None = None
    ) -> ActionResult:
        """Process a click inside subplot `subplot_idx` (add/clear or move cursor)."""
        if not (0 <= subplot_idx < self.n_subplots):
            return ActionResult(action="noop")

        t_now = time.monotonic() if now is None else float(now)

        if self.is_mode_active(
            (PendingMode.ADD_VAR, PendingMode.CLEAR_PLOT, PendingMode.CLEAR_LAST),
            SUBPLOT_CLICK_TIMEOUT_S,
            now=t_now,
            strict=True,
        ):
            mode = self.flag
            self.cancel_mode()
            if mode == PendingMode.CLEAR_PLOT or (
                mode == PendingMode.CLEAR_LAST
                and len(self.axes_vars[subplot_idx]) < 2
            ):
                self.clear_subplot(subplot_idx)
                return ActionResult(action="redraw_subplot", subplot_idx=subplot_idx)
            if mode == PendingMode.CLEAR_LAST:
                self.clear_last_from_subplot(subplot_idx)
                return ActionResult(action="redraw_subplot", subplot_idx=subplot_idx)
            if (
                mode == PendingMode.ADD_VAR
                and self.has_data
                and self.selected_fmap_pos is not None
                and 0 <= self.selected_fmap_pos < len(self.fmap)
            ):
                var_idx = self.fmap[self.selected_fmap_pos]
                if self.add_var_to_subplot(subplot_idx, var_idx):
                    return ActionResult(
                        action="redraw_subplot",
                        subplot_idx=subplot_idx,
                        var1_idx=var_idx,
                    )
            return ActionResult(action="noop")

        self.cancel_mode()
        if x_data is not None and self.has_data:
            if self.set_cursor_time(x_data):
                return ActionResult(action="cursor_moved", subplot_idx=subplot_idx)
        return ActionResult(action="noop")

    def handle_view_click(
        self, view_idx: int, now: float | None = None
    ) -> ActionResult:
        """Process a click in the saved views listbox."""
        t_now = time.monotonic() if now is None else float(now)

        if self.flag == PendingMode.DELETE_VIEW and self.is_mode_active(
            PendingMode.DELETE_VIEW, COMMAND_CLICK_TIMEOUT_S, now=t_now
        ):
            self.cancel_mode()
            ok, msg = self.delete_view(view_idx)
            return ActionResult(
                action="views_changed" if ok else "error",
                message=msg,
            )

        self.cancel_mode()
        ok, msg = self.apply_view(view_idx)
        return ActionResult(
            action="redraw_all" if ok else "noop",
            message=msg,
        )
