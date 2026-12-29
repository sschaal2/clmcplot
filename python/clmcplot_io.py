"""Data I/O and persistence utilities for the Python port of clmcplot.

Supports:
- Classic big-endian float32 CLMCPLOT binary files (including clmcplot_gen.m quirks)
- BDIPLOT binary files ($BEGIN_HEADER ... $END_HEADER)
- Fast Open resolution (.last_data / last_data migration)
- Atomic .clmcplot_current_point updates
- Dual-format Saved Views loading (.clmcplot.json and legacy MATLAB .mat .clmcplot)
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import warnings
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy.io import loadmat

_FLOAT_PREFIX_RE = re.compile(
    rb"^([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)"
)
_TRAILING_NEWLINE_RE = re.compile(rb"[ \t]*\r?\n")
_WHITESPACE_BYTES = frozenset(b" \t\r\n\x0b\x0c")


@dataclass(frozen=True)
class VarSpec:
    """Metadata describing a single logged signal column."""

    name: str
    unit: str

    @property
    def display_label(self) -> str:
        """Return the formatted `'name [unit]'` label used in variable lists."""
        return f"{self.name} [{self.unit}]"


@dataclass
class ClmcplotDataset:
    """In-memory representation of a loaded CLMCPLOT/BDIPLOT trajectory file."""

    data: np.ndarray
    vars: list[VarSpec]
    freq: float
    t: np.ndarray
    fname: str
    file_path: Path

    @property
    def rows(self) -> int:
        """Number of time samples (rows) in the dataset."""
        return int(self.data.shape[0]) if self.data.ndim >= 1 else 0

    @property
    def cols(self) -> int:
        """Number of signal columns in the dataset."""
        return int(self.data.shape[1]) if self.data.ndim == 2 else 0

    @property
    def duration(self) -> float:
        """Total duration in seconds (`rows / freq`), or 0.0 when empty."""
        if self.rows <= 0 or self.freq <= 0.0:
            return 0.0
        return float(self.rows / self.freq)


@dataclass
class ViewDef:
    """Saved subplot layout storing plotted variable names bottom-to-top."""

    name: str
    n_subplots: int
    axes_names: list[list[str]]


def _next_token(buf: bytes, pos: int) -> tuple[bytes, int, int]:
    """Read the next whitespace-delimited token from `buf` starting at `pos`.

    Returns `(token_bytes, token_start, token_end)` where `token_end` points to
    the byte immediately following the token (without consuming trailing whitespace).
    """
    n = len(buf)
    while pos < n and buf[pos] in _WHITESPACE_BYTES:
        pos += 1
    if pos >= n:
        return b"", pos, pos
    start = pos
    while pos < n and buf[pos] not in _WHITESPACE_BYTES:
        pos += 1
    return buf[start:pos], start, pos


def _parse_bdiplot_header(raw: bytes, start_pos: int) -> tuple[int, int, float, list[VarSpec], int]:
    """Parse a `$BEGIN_HEADER ... $END_HEADER` BDIPLOT header."""
    pos = start_pos
    freq: float | None = None
    declared_cols: int | None = None
    declared_rows: int | None = None
    var_list: list[VarSpec] = []
    header_end: int | None = None

    while True:
        tok, _, pos = _next_token(raw, pos)
        if not tok:
            raise ValueError("Unexpected EOF before $END_HEADER in BDIPLOT file")
        if tok == b"$DT":
            val_tok, _, pos = _next_token(raw, pos)
            if not val_tok:
                raise ValueError("Missing value for $DT in BDIPLOT header")
            dt = float(val_tok)
            if dt <= 0.0 or not np.isfinite(dt):
                raise ValueError(f"Invalid $DT value in BDIPLOT header: {dt}")
            freq = 1.0 / dt
        elif tok == b"$NVAR":
            val_tok, _, pos = _next_token(raw, pos)
            if not val_tok:
                raise ValueError("Missing value for $NVAR in BDIPLOT header")
            declared_cols = int(val_tok)
        elif tok == b"$VAR":
            name_tok, _, pos = _next_token(raw, pos)
            if not name_tok:
                raise ValueError("Missing variable name for $VAR in BDIPLOT header")
            var_list.append(
                VarSpec(name=name_tok.decode("utf-8", errors="replace"), unit="-")
            )
        elif tok == b"$OUT":
            val_tok, _, pos = _next_token(raw, pos)
            if not val_tok:
                raise ValueError("Missing value for $OUT in BDIPLOT header")
            declared_rows = int(val_tok)
        elif tok == b"$END_HEADER":
            header_end = pos
            break

    assert header_end is not None
    if freq is None:
        raise ValueError("Missing $DT in BDIPLOT header")

    cols = declared_cols if declared_cols is not None else len(var_list)
    if cols < 0:
        raise ValueError(f"Invalid column count in BDIPLOT header: {cols}")
    if declared_cols is not None and len(var_list) != declared_cols:
        raise ValueError(
            f"BDIPLOT $NVAR ({declared_cols}) does not match $VAR entries ({len(var_list)})"
        )

    rows = declared_rows if declared_rows is not None else 0
    if rows < 0:
        raise ValueError(f"Invalid $OUT row count in BDIPLOT header: {rows}")

    expected_bytes = rows * cols * 4 if declared_rows is not None else None
    n = len(raw)

    # MATLAB consumes 1 char (`\n`) after `$END_HEADER` via `fscanf(fid, '%c', 1)`.
    # Prefer exact payload size match to handle `\n`, `\r\n`, or trailing horizontal
    # whitespace before `\r?\n` without eating float32 payload bytes (0x20 / 0x0a).
    nl_match = _TRAILING_NEWLINE_RE.match(raw[header_end : header_end + 64])
    cand_nl = header_end + nl_match.end() if nl_match is not None else None
    cand_crlf = (
        header_end + 2
        if header_end + 2 <= n and raw[header_end : header_end + 2] == b"\r\n"
        else None
    )
    cand_one = min(header_end + 1, n)

    if expected_bytes is not None:
        if cand_crlf is not None and (n - cand_crlf) == expected_bytes:
            data_offset = cand_crlf
        elif header_end + 1 <= n and (n - (header_end + 1)) == expected_bytes:
            data_offset = header_end + 1
        elif cand_nl is not None and (n - cand_nl) == expected_bytes:
            data_offset = cand_nl
        elif cand_nl is not None:
            data_offset = cand_nl
        elif cand_crlf is not None:
            data_offset = cand_crlf
        else:
            data_offset = cand_one
    else:
        if cand_nl is not None:
            data_offset = cand_nl
        elif cand_crlf is not None:
            data_offset = cand_crlf
        else:
            data_offset = cand_one

    return cols, rows, freq, var_list, data_offset


def _parse_classic_header(
    raw: bytes, first_tok: bytes, first_end: int
) -> tuple[int, int, float, list[VarSpec], int]:
    """Parse classic `[dummy, cols, rows, freq]` CLMCPLOT header."""
    pos = first_end
    try:
        int(first_tok)
    except ValueError as exc:
        raise ValueError(f"Invalid CLMCPLOT header token: {first_tok!r}") from exc

    tok2, _, pos = _next_token(raw, pos)
    tok3, _, pos = _next_token(raw, pos)
    tok4, tok4_start, pos4_end = _next_token(raw, pos)
    if not tok2 or not tok3 or not tok4:
        raise ValueError("Truncated CLMCPLOT header (expected 4 numeric specs)")

    cols = int(tok2)
    declared_rows = int(tok3)

    # Handle clmcplot_gen.m quirk: `fprintf(fid, '%d %d %d %d', ...)` omits
    # whitespace between `freq` and `vars(1).name` (e.g. `1000v1`).
    try:
        freq = float(tok4)
        pos = pos4_end
    except ValueError as exc:
        match = _FLOAT_PREFIX_RE.match(tok4)
        if match is None:
            raise ValueError(f"Invalid sampling frequency in CLMCPLOT header: {tok4!r}") from exc
        freq = float(match.group(1))
        pos = tok4_start + len(match.group(1))

    if cols < 0 or declared_rows < 0 or freq <= 0.0 or not np.isfinite(freq):
        raise ValueError(
            f"Invalid CLMCPLOT specs: cols={cols}, rows={declared_rows}, freq={freq}"
        )

    var_list: list[VarSpec] = []
    for i in range(cols):
        name_tok, _, pos = _next_token(raw, pos)
        unit_tok, _, pos = _next_token(raw, pos)
        if not name_tok or not unit_tok:
            raise ValueError(
                f"Truncated CLMCPLOT variable table at index {i} of {cols}"
            )
        var_list.append(
            VarSpec(
                name=name_tok.decode("utf-8", errors="replace"),
                unit=unit_tok.decode("utf-8", errors="replace"),
            )
        )

    n = len(raw)
    expected_bytes = declared_rows * cols * 4
    nl_match = _TRAILING_NEWLINE_RE.match(raw[pos : pos + 64])
    cand_nl = pos + nl_match.end() if nl_match is not None else None
    cand_matlab3 = pos + 3 if pos + 3 <= n else None

    if cand_nl is not None and (n - cand_nl) == expected_bytes:
        data_offset = cand_nl
    elif cand_matlab3 is not None and (n - cand_matlab3) == expected_bytes:
        data_offset = cand_matlab3
    elif cand_nl is not None:
        data_offset = cand_nl
    elif cand_matlab3 is not None:
        data_offset = cand_matlab3
    else:
        data_offset = n

    return cols, declared_rows, freq, var_list, data_offset


def load_clmcplot_file(path: str | Path) -> ClmcplotDataset:
    """Load a classic big-endian CLMCPLOT or `$BEGIN_HEADER` BDIPLOT file."""
    file_path = Path(path)
    raw = file_path.read_bytes()
    if not raw:
        raise ValueError(f"Empty data file: {file_path}")

    first_tok, _, first_end = _next_token(raw, 0)
    if not first_tok:
        raise ValueError(f"File contains only whitespace: {file_path}")

    if first_tok == b"$BEGIN_HEADER":
        cols, declared_rows, freq, var_list, data_offset = _parse_bdiplot_header(
            raw, first_end
        )
    else:
        cols, declared_rows, freq, var_list, data_offset = _parse_classic_header(
            raw, first_tok, first_end
        )

    payload = raw[data_offset:]
    if cols == 0 or len(payload) == 0:
        data = np.empty((0, cols), dtype=np.float64)
    else:
        n_floats = len(payload) // 4
        actual_rows = n_floats // cols
        usable_bytes = actual_rows * cols * 4
        if actual_rows != declared_rows and declared_rows > 0:
            warnings.warn(
                f"{file_path.name}: header declared {declared_rows} rows, "
                f"decoded {actual_rows} complete rows",
                RuntimeWarning,
                stacklevel=2,
            )
        arr_f32 = np.frombuffer(payload[:usable_bytes], dtype=">f4")
        data = arr_f32.reshape((actual_rows, cols)).astype(np.float64)

    t = (
        np.arange(1, data.shape[0] + 1, dtype=np.float64) / freq
        if data.shape[0] > 0 and freq > 0.0
        else np.empty(0, dtype=np.float64)
    )
    return ClmcplotDataset(
        data=data,
        vars=var_list,
        freq=float(freq),
        t=t,
        fname=file_path.name,
        file_path=file_path,
    )


def save_clmcplot_file(
    path: str | Path,
    data: np.ndarray,
    var_names: Sequence[str],
    var_units: Sequence[str],
    freq: float,
) -> Path:
    """Write a `(rows, cols)` array in classic big-endian float32 CLMCPLOT format."""
    arr = np.asarray(data, dtype=np.float64)
    if arr.ndim != 2:
        raise ValueError(f"Expected 2D data array, got shape {arr.shape}")
    rows, cols = arr.shape
    if len(var_names) != cols or len(var_units) != cols:
        raise ValueError(
            f"var_names ({len(var_names)}) and var_units ({len(var_units)}) "
            f"must match data cols ({cols})"
        )
    if freq <= 0.0 or not np.isfinite(freq):
        raise ValueError(f"Invalid sampling frequency: {freq}")
    for kind, tokens in (("variable name", var_names), ("variable unit", var_units)):
        for tok in tokens:
            if not tok or any(ch.isspace() for ch in tok):
                raise ValueError(
                    f"Invalid {kind} {tok!r}: must be non-empty with no whitespace"
                )

    out_path = Path(path)
    header_line = f"{rows * cols} {cols} {rows} {freq:.10g}\n".encode("ascii")
    var_line = (
        "".join(f"{name}  {unit}  " for name, unit in zip(var_names, var_units)).encode(
            "utf-8"
        )
        + b"\n"
    )
    payload = np.ascontiguousarray(arr, dtype=">f4")

    with open(out_path, "wb") as fh:
        fh.write(header_line)
        fh.write(var_line)
        payload.tofile(fh)

    return out_path


def get_variables(
    dataset: ClmcplotDataset, names: Sequence[str]
) -> tuple[np.ndarray, list[VarSpec], np.ndarray]:
    """Extract columns matching `names` from `dataset` (clmcplot_getvariables equivalent)."""
    name_to_idx: dict[str, int] = {}
    for idx, var in enumerate(dataset.vars):
        name_to_idx.setdefault(var.name, idx)

    if not names:
        return np.empty((dataset.rows, 0), dtype=np.float64), [], dataset.t

    indices: list[int] = []
    matched_vars: list[VarSpec] = []
    for name in names:
        if name not in name_to_idx:
            raise KeyError(f"Variable {name!r} not found in dataset")
        idx = name_to_idx[name]
        indices.append(idx)
        matched_vars.append(dataset.vars[idx])

    return dataset.data[:, indices].copy(), matched_vars, dataset.t


def resolve_fast_open_path(base_dir: str | Path | None = None) -> Path | None:
    """Resolve `d%05d` (`fileid - 1`) from `.last_data` (migrating `last_data` if needed)."""
    root = Path(base_dir) if base_dir is not None else Path.cwd()
    legacy_path = root / "last_data"
    dot_path = root / ".last_data"

    if legacy_path.is_file():
        should_migrate = not dot_path.exists()
        if not should_migrate:
            try:
                should_migrate = legacy_path.stat().st_mtime >= dot_path.stat().st_mtime
            except OSError:
                should_migrate = False
        if should_migrate:
            try:
                legacy_path.replace(dot_path)
            except OSError:
                pass

    counter_path = dot_path if dot_path.is_file() else legacy_path
    if not counter_path.is_file():
        return None

    try:
        tokens = counter_path.read_text(encoding="utf-8", errors="replace").split()
        if not tokens:
            return None
        file_id = int(tokens[0])
    except (OSError, ValueError):
        return None

    target_id = file_id - 1
    if target_id < 0:
        return None

    candidate = root / f"d{target_id:05d}"
    return candidate if candidate.is_file() else None


def _atomic_write_text(target: Path, content: str, prefix: str) -> None:
    """Write `content` atomically to `target` using a same-directory temp file."""
    fd, tmp_name = tempfile.mkstemp(prefix=prefix, dir=target.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
            fh.flush()
        os.replace(tmp_path, target)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def write_current_point(
    fname: str, cursor_1based: int, target_dir: str | Path | None = None
) -> bool:
    """Atomically write `'<fname> <cursor>'` to `.clmcplot_current_point`."""
    if not fname:
        return False
    root = Path(target_dir) if target_dir is not None else Path.cwd()
    target = root / ".clmcplot_current_point"
    try:
        _atomic_write_text(
            target, f"{fname} {int(cursor_1based)}", prefix=".tmp_clmcplot_"
        )
        return True
    except OSError:
        return False


def default_views(n_subplots: int = 6) -> list[ViewDef]:
    """Return the built-in `'current'` and `'last'` placeholder views."""
    count = max(1, int(n_subplots))
    return [
        ViewDef(
            name="current",
            n_subplots=count,
            axes_names=[[] for _ in range(count)],
        ),
        ViewDef(
            name="last",
            n_subplots=count,
            axes_names=[[] for _ in range(count)],
        ),
    ]


def _extract_mat_string(val: object) -> str:
    """Extract a scalar string from a scipy.io.loadmat field."""
    arr = np.asarray(val, dtype=object)
    if arr.size == 0:
        return ""
    item = arr.ravel()[0]
    if isinstance(item, np.ndarray):
        return _extract_mat_string(item)
    return str(item)


def _extract_mat_str_list(cell_val: object) -> list[str]:
    """Extract a flat list of strings from a MATLAB cell array loaded by SciPy."""
    arr = np.asarray(cell_val, dtype=object)
    if arr.size == 0:
        return []
    result: list[str] = []
    for item in arr.ravel():
        s = _extract_mat_string(item)
        if s:
            result.append(s)
    return result


def _normalize_views(
    views: list[ViewDef], default_n_subplots: int
) -> list[ViewDef]:
    """Ensure indices 0 and 1 are always `'current'` and `'last'`."""
    if not views:
        return default_views(default_n_subplots)
    if (
        len(views) >= 2
        and views[0].name == "current"
        and views[1].name == "last"
    ):
        return views

    base_n = max(1, views[0].n_subplots) if views else max(1, int(default_n_subplots))
    defaults = default_views(base_n)
    current_view = next((v for v in views if v.name == "current"), defaults[0])
    last_view = next((v for v in views if v.name == "last"), defaults[1])
    rest = [v for v in views if v is not current_view and v is not last_view]
    return [current_view, last_view, *rest]


def _parse_views_json(raw_text: str, default_n_subplots: int) -> list[ViewDef]:
    """Parse Saved Views from JSON text."""
    payload = json.loads(raw_text)
    items = payload.get("views", []) if isinstance(payload, dict) else payload
    if not isinstance(items, list) or not items:
        return default_views(default_n_subplots)

    views: list[ViewDef] = []
    for entry in items:
        if not isinstance(entry, dict):
            continue
        name = str(entry.get("name", ""))
        raw_axes = entry.get("axes_names", [])
        n_subplots = max(1, int(entry.get("n_subplots", len(raw_axes) or 1)))
        axes_names = [
            [str(var_name) for var_name in sub]
            for sub in raw_axes[:n_subplots]
            if isinstance(sub, list)
        ]
        while len(axes_names) < n_subplots:
            axes_names.append([])
        views.append(ViewDef(name=name, n_subplots=n_subplots, axes_names=axes_names))

    return _normalize_views(views, default_n_subplots)


def _parse_views_mat(mat_path: Path, default_n_subplots: int) -> list[ViewDef]:
    """Parse legacy MATLAB v5 `.mat` `.clmcplot` views file read-only."""
    mat = loadmat(str(mat_path), squeeze_me=False, struct_as_record=False)
    if "views" not in mat:
        return default_views(default_n_subplots)

    raw_views = np.atleast_1d(mat["views"]).ravel()
    if raw_views.size == 0:
        return default_views(default_n_subplots)

    parsed: list[ViewDef] = []
    for v_obj in raw_views:
        name = _extract_mat_string(getattr(v_obj, "name", ""))
        n_sub_arr = np.asarray(getattr(v_obj, "n_subplots", 1))
        n_subplots = max(
            1, int(n_sub_arr.ravel()[0]) if n_sub_arr.size > 0 else default_n_subplots
        )
        raw_axes = np.atleast_1d(getattr(v_obj, "axes_data", [])).ravel()
        axes_names: list[list[str]] = []
        for ax_obj in raw_axes[:n_subplots]:
            names_field = getattr(ax_obj, "names", [])
            axes_names.append(_extract_mat_str_list(names_field))
        while len(axes_names) < n_subplots:
            axes_names.append([])
        parsed.append(ViewDef(name=name, n_subplots=n_subplots, axes_names=axes_names))

    return _normalize_views(parsed, default_n_subplots)


def load_views(
    base_dir: str | Path | None = None, default_n_subplots: int = 6
) -> list[ViewDef]:
    """Load saved views from `.clmcplot.json` or legacy `.clmcplot` (read-only).

    Never overwrites or corrupts an existing MATLAB `.mat` `.clmcplot` file.
    """
    root = Path(base_dir) if base_dir is not None else Path.cwd()
    json_path = root / ".clmcplot.json"
    mat_path = root / ".clmcplot"

    use_json = json_path.is_file() and (
        not mat_path.exists()
        or json_path.stat().st_mtime >= mat_path.stat().st_mtime
    )
    if use_json:
        try:
            return _parse_views_json(
                json_path.read_text(encoding="utf-8"), default_n_subplots
            )
        except Exception as exc:
            warnings.warn(
                f"Failed to load {json_path}: {exc}; checking fallback views",
                RuntimeWarning,
                stacklevel=2,
            )

    if mat_path.is_file():
        try:
            magic = mat_path.read_bytes()[:64]
            if magic.startswith(b"MATLAB 5.0 MAT-file"):
                return _parse_views_mat(mat_path, default_n_subplots)
            if magic.startswith(b"\x89HDF"):
                warnings.warn(
                    f"{mat_path} is a MATLAB v7.3 HDF5 file and cannot be read without h5py; "
                    "using default views",
                    RuntimeWarning,
                    stacklevel=2,
                )
                return default_views(default_n_subplots)
            stripped = magic.lstrip()
            if stripped.startswith((b"{", b"[")):
                return _parse_views_json(
                    mat_path.read_text(encoding="utf-8"), default_n_subplots
                )
            return _parse_views_mat(mat_path, default_n_subplots)
        except Exception as exc:
            warnings.warn(
                f"Failed to read {mat_path}: {exc}; using default views",
                RuntimeWarning,
                stacklevel=2,
            )
            return default_views(default_n_subplots)

    return default_views(default_n_subplots)


def save_views(
    views: Sequence[ViewDef], base_dir: str | Path | None = None
) -> Path:
    """Persist saved views atomically to `.clmcplot.json`."""
    root = Path(base_dir) if base_dir is not None else Path.cwd()
    json_path = root / ".clmcplot.json"
    payload = {
        "version": 1,
        "views": [
            {
                "name": v.name,
                "n_subplots": int(v.n_subplots),
                "axes_names": [list(sub) for sub in v.axes_names],
            }
            for v in views
        ],
    }
    _atomic_write_text(
        json_path, json.dumps(payload, indent=2) + "\n", prefix=".tmp_clmcplot_views_"
    )
    return json_path
