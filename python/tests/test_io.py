"""Unit tests for clmcplot_io binary parsing, Fast Open, current_point, and views."""

from __future__ import annotations

import os
import struct
from pathlib import Path

import numpy as np
import pytest
from scipy.io import savemat

import clmcplot_utils as cu
from clmcplot_io import (
    ClmcplotDataset,
    VarSpec,
    ViewDef,
    default_views,
    get_variables,
    load_clmcplot_file,
    load_views,
    resolve_fast_open_path,
    save_clmcplot_file,
    save_views,
    write_current_point,
)


def _write_raw_bdiplot(
    path: Path,
    dt: float,
    var_names: list[str],
    data: np.ndarray,
    *,
    newline: bytes = b"\n",
    declared_rows: int | None = None,
) -> Path:
    rows, cols = data.shape
    out_rows = rows if declared_rows is None else declared_rows
    lines = [
        b"$BEGIN_HEADER",
        f"$DT {dt}".encode("ascii"),
        f"$NVAR {cols}".encode("ascii"),
        *[f"$VAR {name}".encode("ascii") for name in var_names],
        f"$OUT {out_rows}".encode("ascii"),
        b"$END_HEADER",
    ]
    header = newline.join(lines) + newline
    payload = np.ascontiguousarray(data, dtype=">f4").tobytes()
    path.write_bytes(header + payload)
    return path


def test_save_and_load_classic_clmcplot_roundtrip(tmp_path: Path) -> None:
    rng = np.random.default_rng(42)
    data = rng.normal(size=(25, 4)).astype(np.float32).astype(np.float64)
    names = ["hip_q", "knee_q", "tau_hip", "tau_knee"]
    units = ["rad", "rad", "Nm", "Nm"]
    out = save_clmcplot_file(tmp_path / "d00007", data, names, units, freq=500.0)

    ds = load_clmcplot_file(out)
    assert ds.fname == "d00007"
    assert ds.file_path == out
    assert ds.rows == 25
    assert ds.cols == 4
    assert ds.freq == pytest.approx(500.0)
    assert ds.duration == pytest.approx(25 / 500.0)
    assert [v.name for v in ds.vars] == names
    assert [v.unit for v in ds.vars] == units
    assert ds.vars[0].display_label == "hip_q [rad]"
    np.testing.assert_allclose(ds.data, data, rtol=1e-6, atol=1e-6)
    np.testing.assert_allclose(ds.t, np.arange(1, 26) / 500.0)


def test_legacy_clmcplot_utils_wire_format(tmp_path: Path) -> None:
    """Verify exact compatibility with the ASCII+binary layout from clmcplot_utils.py."""
    data = np.linspace(-3.0, 3.0, 30, dtype=np.float32).reshape(10, 3).astype(np.float64)
    names = ["v1", "v2", "v3"]
    units = ["m", "m/s", "-"]
    freq = 250.0

    # Exact format produced by clmcplot_utils.save_to_clmcplot_format & clmcplot_gen.m
    wire_path = tmp_path / "d00000"
    header = (
        f"{10 * 3} {3} {10} {freq:f}\n".encode("ascii")
        + "".join(f"{n}  {u}  " for n, u in zip(names, units)).encode("ascii")
        + b"\n"
    )
    wire_path.write_bytes(header + np.ascontiguousarray(data, dtype=">f4").tobytes())

    ds = load_clmcplot_file(wire_path)
    assert ds.rows == 10
    assert ds.cols == 3
    assert ds.freq == pytest.approx(250.0)
    assert [v.name for v in ds.vars] == names
    assert [v.unit for v in ds.vars] == units
    np.testing.assert_allclose(ds.data, data, rtol=1e-6, atol=1e-6)

    # save_clmcplot_file produces the exact 3-byte ("  \n") boundary before >f4 payload
    out2 = save_clmcplot_file(tmp_path / "d00005", data, names, units, freq=250.0)
    raw = out2.read_bytes()
    hdr_end = raw.index(b"\n", raw.index(b"\n") + 1) + 1
    assert raw[hdr_end - 3 : hdr_end] == b"  \n"
    decoded = np.frombuffer(raw[hdr_end:], dtype=">f4").reshape(10, 3)
    np.testing.assert_allclose(decoded, data, rtol=1e-6, atol=1e-6)

    # Cross-format roundtrip directly against clmcplot_utils in tmp_path
    # (Use positive [0.1, 0.9] floats when testing legacy cu.read_from_clmcplot_format
    # because cu opens the file in text mode with errors='ignore'.)
    pos_data = np.linspace(0.1, 0.9, 30, dtype=np.float32).reshape(10, 3).astype(np.float64)
    cu_dir = tmp_path / "cu_roundtrip"
    cu_dir.mkdir()
    cu_file = cu.save_to_clmcplot_format(
        data=data,
        variable_names=names,
        variable_unit_names=units,
        desc={"n_cols": 3, "n_rows": 10, "freq": 250},
        path=str(cu_dir),
    )
    ds_from_cu = load_clmcplot_file(cu_file)
    assert [v.name for v in ds_from_cu.vars] == names
    assert [v.unit for v in ds_from_cu.vars] == units
    np.testing.assert_allclose(ds_from_cu.data, data, rtol=1e-6, atol=1e-6)

    out_pos = save_clmcplot_file(tmp_path / "d00006", pos_data, names, units, freq=250.0)
    d_back, n_back, u_back, desc_back = cu.read_from_clmcplot_format(str(out_pos))
    assert n_back == names
    assert u_back == units
    assert desc_back["n_cols"] == 3 and desc_back["n_rows"] == 10
    np.testing.assert_allclose(d_back, pos_data, rtol=1e-6, atol=1e-6)


def test_save_clmcplot_file_rejects_empty_or_whitespace_metadata(tmp_path: Path) -> None:
    arr = np.zeros((2, 2), dtype=np.float64)
    for bad_names, bad_units in (
        (["", "b"], ["m", "m"]),
        (["a b", "b"], ["m", "m"]),
        (["a", "b\tc"], ["m", "m"]),
        (["a", "b"], ["", "m"]),
        (["a", "b"], ["m", "m s"]),
    ):
        with pytest.raises(ValueError, match="no whitespace"):
            save_clmcplot_file(tmp_path / "bad", arr, bad_names, bad_units, freq=100.0)


def test_classic_whitespace_variations_and_clmcplot_gen_quirk(tmp_path: Path) -> None:
    data = np.array([[1.5, -2.25], [3.0, 4.5]], dtype=np.float32)
    payload = np.ascontiguousarray(data, dtype=">f4").tobytes()

    # Single spaces, tabs, extra alignment spaces, and multiline header
    f_ws = tmp_path / "ws_file"
    header_ws = b"4   2\t2   200.0\nq_1 rad\t\nq_2   m/s\n"
    f_ws.write_bytes(header_ws + payload)
    ds_ws = load_clmcplot_file(f_ws)
    assert [v.name for v in ds_ws.vars] == ["q_1", "q_2"]
    assert [v.unit for v in ds_ws.vars] == ["rad", "m/s"]
    np.testing.assert_allclose(ds_ws.data, data)

    # clmcplot_gen.m omits whitespace/newline between freq and vars[0].name
    f_gen = tmp_path / "gen_file"
    header_gen = b"4 2 2 1000elbow  rad  knee  deg  \n"
    f_gen.write_bytes(header_gen + payload)
    ds_gen = load_clmcplot_file(f_gen)
    assert ds_gen.freq == pytest.approx(1000.0)
    assert [v.name for v in ds_gen.vars] == ["elbow", "knee"]
    assert [v.unit for v in ds_gen.vars] == ["rad", "deg"]
    np.testing.assert_allclose(ds_gen.data, data)


def test_payload_starting_with_whitespace_bytes_not_eaten(tmp_path: Path) -> None:
    # Craft float32 big-endian values whose first byte is 0x20 (' ') and 0x0a ('\n')
    raw_bytes = bytes([0x20, 0x0A, 0x09, 0x20, 0x0A, 0x20, 0x00, 0x01])
    expected = np.frombuffer(raw_bytes, dtype=">f4").reshape(1, 2).astype(np.float64)

    f_classic = tmp_path / "classic_ws_payload"
    f_classic.write_bytes(b"2 2 1 100\na  -  b  -  \n" + raw_bytes)
    ds_c = load_clmcplot_file(f_classic)
    assert ds_c.rows == 1
    assert np.array_equal(ds_c.data, expected)

    f_bdi = _write_raw_bdiplot(
        tmp_path / "bdi_ws_payload",
        dt=0.01,
        var_names=["a", "b"],
        data=expected,
        newline=b"\n",
    )
    ds_b = load_clmcplot_file(f_bdi)
    assert ds_b.rows == 1
    assert np.array_equal(ds_b.data, expected)


def test_bdiplot_header_and_crlf(tmp_path: Path) -> None:
    data = np.array([[10.0, 20.0, 30.0], [-1.5, 0.25, 9.75]], dtype=np.float32)
    f_bdi = _write_raw_bdiplot(
        tmp_path / "bdi.dat",
        dt=0.002,
        var_names=["x", "y", "z"],
        data=data,
        newline=b"\r\n",
    )
    ds = load_clmcplot_file(f_bdi)
    assert ds.freq == pytest.approx(500.0)
    assert ds.rows == 2
    assert ds.cols == 3
    assert ds.vars == [VarSpec("x", "-"), VarSpec("y", "-"), VarSpec("z", "-")]
    np.testing.assert_allclose(ds.data, data)

    # Trailing horizontal whitespace after $END_HEADER before \n
    bdi_ws_hdr = (
        b"$BEGIN_HEADER\n$DT 0.01\n$NVAR 2\n$VAR p\n$VAR q\n$OUT 1\n$END_HEADER  \t\n"
        + np.array([[1.25, -3.5]], dtype=">f4").tobytes()
    )
    f_bdi_ws = tmp_path / "bdi_ws.dat"
    f_bdi_ws.write_bytes(bdi_ws_hdr)
    ds_ws = load_clmcplot_file(f_bdi_ws)
    assert ds_ws.rows == 1
    assert [v.name for v in ds_ws.vars] == ["p", "q"]
    np.testing.assert_allclose(ds_ws.data, [[1.25, -3.5]])


def test_empty_and_partial_tail_files_and_errors(tmp_path: Path) -> None:
    # Empty payload (0 rows)
    f_zero = tmp_path / "zero_rows"
    f_zero.write_bytes(b"0 2 0 100\na  m  b  s  \n")
    ds_zero = load_clmcplot_file(f_zero)
    assert ds_zero.rows == 0
    assert ds_zero.cols == 2
    assert ds_zero.duration == 0.0
    assert ds_zero.t.size == 0

    # Partial tail: header declares 4 rows, payload has 2.5 rows
    full_2rows = np.array([[1.0, 2.0], [3.0, 4.0]], dtype=">f4").tobytes()
    partial_half_row = struct.pack(">f", 5.0) + b"\x00\x01"
    f_partial = tmp_path / "partial"
    f_partial.write_bytes(b"8 2 4 100\na  m  b  s  \n" + full_2rows + partial_half_row)
    with pytest.warns(RuntimeWarning, match="declared 4 rows, decoded 2"):
        ds_partial = load_clmcplot_file(f_partial)
    assert ds_partial.rows == 2
    np.testing.assert_allclose(ds_partial.data, [[1.0, 2.0], [3.0, 4.0]])

    # Empty / corrupt files raise ValueError
    empty_file = tmp_path / "empty"
    empty_file.write_bytes(b"")
    with pytest.raises(ValueError):
        load_clmcplot_file(empty_file)

    bad_bdi = tmp_path / "bad_bdi"
    bad_bdi.write_bytes(b"$BEGIN_HEADER\n$DT 0.01\n$VAR a\n")
    with pytest.raises(ValueError, match="END_HEADER"):
        load_clmcplot_file(bad_bdi)


def test_get_variables(tmp_path: Path) -> None:
    data = np.arange(12, dtype=np.float64).reshape(4, 3)
    ds = ClmcplotDataset(
        data=data,
        vars=[VarSpec("a", "m"), VarSpec("b", "rad"), VarSpec("c", "s")],
        freq=100.0,
        t=np.arange(1, 5, dtype=np.float64) / 100.0,
        fname="d00001",
        file_path=tmp_path / "d00001",
    )
    sub, matched, t = get_variables(ds, ["c", "a"])
    np.testing.assert_array_equal(sub, data[:, [2, 0]])
    assert matched == [VarSpec("c", "s"), VarSpec("a", "m")]
    np.testing.assert_array_equal(t, ds.t)

    sub_empty, matched_empty, _ = get_variables(ds, [])
    assert sub_empty.shape == (4, 0)
    assert matched_empty == []

    with pytest.raises(KeyError):
        get_variables(ds, ["missing"])


def test_resolve_fast_open_path_and_migration(tmp_path: Path) -> None:
    assert resolve_fast_open_path(tmp_path) is None

    # Migrate legacy last_data -> .last_data when .last_data is absent
    (tmp_path / "last_data").write_text("4\n", encoding="utf-8")
    (tmp_path / "d00003").write_bytes(b"placeholder")
    resolved = resolve_fast_open_path(tmp_path)
    assert resolved == tmp_path / "d00003"
    assert (tmp_path / ".last_data").is_file()
    assert not (tmp_path / "last_data").exists()

    # Migrate newer last_data over an older existing .last_data
    (tmp_path / "d00005").write_bytes(b"newer")
    dot_file = tmp_path / ".last_data"
    dot_file.write_text("4\n", encoding="utf-8")
    legacy_file = tmp_path / "last_data"
    legacy_file.write_text("6\n", encoding="utf-8")
    older_mtime = legacy_file.stat().st_mtime - 20.0
    os.utime(dot_file, (older_mtime, older_mtime))
    assert resolve_fast_open_path(tmp_path) == tmp_path / "d00005"
    assert dot_file.read_text(encoding="utf-8").strip() == "6"
    assert not legacy_file.exists()

    # Non-positive or missing target returns None
    (tmp_path / ".last_data").write_text("0\n", encoding="utf-8")
    assert resolve_fast_open_path(tmp_path) is None

    (tmp_path / ".last_data").write_text("99\n", encoding="utf-8")
    assert resolve_fast_open_path(tmp_path) is None

    (tmp_path / ".last_data").write_text("not_an_int\n", encoding="utf-8")
    assert resolve_fast_open_path(tmp_path) is None


def test_write_current_point_atomic(tmp_path: Path) -> None:
    ok = write_current_point("d00042", 123, target_dir=tmp_path)
    assert ok is True
    cp = tmp_path / ".clmcplot_current_point"
    assert cp.read_text(encoding="utf-8") == "d00042 123"
    assert [p.name for p in tmp_path.iterdir()] == [".clmcplot_current_point"]

    assert write_current_point("", 1, target_dir=tmp_path) is False
    assert write_current_point("d00042", 1, target_dir=tmp_path / "nonexistent") is False


def test_views_json_and_legacy_mat_compatibility(tmp_path: Path) -> None:
    # Default views
    dv = default_views(4)
    assert [v.name for v in dv] == ["current", "last"]
    assert dv[0].n_subplots == 4
    assert len(dv[0].axes_names) == 4

    # Save & load JSON without touching .clmcplot
    custom = [
        *default_views(2),
        ViewDef(name="Joints", n_subplots=2, axes_names=[["hip_q"], ["knee_q", "ankle_q"]]),
    ]
    json_path = save_views(custom, tmp_path)
    assert json_path == tmp_path / ".clmcplot.json"
    loaded = load_views(tmp_path)
    assert len(loaded) == 3
    assert loaded[2].name == "Joints"
    assert loaded[2].axes_names == [["hip_q"], ["knee_q", "ankle_q"]]

    # Legacy MATLAB v5 .mat file in .clmcplot
    mat_dir = tmp_path / "legacy_mat"
    mat_dir.mkdir()
    mat_file = mat_dir / ".clmcplot"

    ax_dtype = np.dtype([("values", object), ("names", object)])
    view_dtype = np.dtype([("name", object), ("n_subplots", object), ("axes_data", object)])

    def make_axes_arr(lists: list[list[str]]) -> np.ndarray:
        arr = np.empty((1, len(lists)), dtype=ax_dtype)
        for i, names in enumerate(lists):
            arr[0, i]["values"] = np.zeros((1, len(names)))
            cell = np.empty((1, len(names)), dtype=object) if names else np.empty((0, 0), dtype=object)
            for j, nm in enumerate(names):
                cell[0, j] = nm
            arr[0, i]["names"] = cell
        return arr

    mat_views = np.empty((1, 3), dtype=view_dtype)
    mat_views[0, 0] = ("current", np.array([[2.0]]), make_axes_arr([[], []]))
    mat_views[0, 1] = ("last", np.array([[2.0]]), make_axes_arr([[], []]))
    mat_views[0, 2] = ("LegView", np.array([[2.0]]), make_axes_arr([["q0"], ["q1", "dq1"]]))
    savemat(str(mat_file), {"views": mat_views})
    original_bytes = mat_file.read_bytes()

    imported = load_views(mat_dir)
    assert [v.name for v in imported] == ["current", "last", "LegView"]
    assert imported[2].n_subplots == 2
    assert imported[2].axes_names == [["q0"], ["q1", "dq1"]]

    # Saving in Python writes .clmcplot.json and NEVER overwrites .clmcplot
    imported.append(ViewDef(name="Extra", n_subplots=1, axes_names=[["q0"]]))
    save_views(imported, mat_dir)
    assert mat_file.read_bytes() == original_bytes
    assert (mat_dir / ".clmcplot.json").is_file()
    reloaded = load_views(mat_dir)
    assert [v.name for v in reloaded] == ["current", "last", "LegView", "Extra"]

    # If .clmcplot is newer than .clmcplot.json, .clmcplot wins
    later_mtime = (mat_dir / ".clmcplot.json").stat().st_mtime + 10.0
    os.utime(mat_file, (later_mtime, later_mtime))
    reimported = load_views(mat_dir)
    assert [v.name for v in reimported] == ["current", "last", "LegView"]


def test_views_hdf5_and_json_in_dot_clmcplot_fallback(tmp_path: Path) -> None:
    # HDF5 v7.3 file warns cleanly and falls back to default_views
    hdf_dir = tmp_path / "hdf"
    hdf_dir.mkdir()
    (hdf_dir / ".clmcplot").write_bytes(b"\x89HDF\r\n\x1a\nfake_v73")
    with pytest.warns(RuntimeWarning, match="v7.3"):
        views = load_views(hdf_dir, default_n_subplots=3)
    assert [v.name for v in views] == ["current", "last"]
    assert views[0].n_subplots == 3

    # JSON stored directly in .clmcplot is also readable
    json_dot_dir = tmp_path / "jsondot"
    json_dot_dir.mkdir()
    (json_dot_dir / ".clmcplot").write_text(
        '{"views": [{"name": "current", "n_subplots": 1, "axes_names": [[]]}, '
        '{"name": "last", "n_subplots": 1, "axes_names": [[]]}, '
        '{"name": "Saved", "n_subplots": 1, "axes_names": [["x"]]}]}',
        encoding="utf-8",
    )
    views2 = load_views(json_dot_dir)
    assert [v.name for v in views2] == ["current", "last", "Saved"]

    # Corrupt .clmcplot.json warns and falls back to .clmcplot before defaults
    fallback_dir = tmp_path / "corrupt_json_fallback"
    fallback_dir.mkdir()
    (fallback_dir / ".clmcplot").write_text(
        '{"views": [{"name": "CustomOnly", "n_subplots": 2, "axes_names": [["a"], ["b"]]}]}',
        encoding="utf-8",
    )
    corrupt_json = fallback_dir / ".clmcplot.json"
    corrupt_json.write_text("{not valid json", encoding="utf-8")
    newer = (fallback_dir / ".clmcplot").stat().st_mtime + 10.0
    os.utime(corrupt_json, (newer, newer))
    with pytest.warns(RuntimeWarning, match="Failed to load"):
        views3 = load_views(fallback_dir)
    # Normalization guarantees "current" and "last" at indices 0 and 1
    assert [v.name for v in views3] == ["current", "last", "CustomOnly"]
    assert views3[0].n_subplots == 2 and views3[1].n_subplots == 2

    # Single-subplot 1x1 MATLAB struct array in .clmcplot
    single_mat_dir = tmp_path / "single_mat"
    single_mat_dir.mkdir()
    ax_dtype = np.dtype([("values", object), ("names", object)])
    view_dtype = np.dtype([("name", object), ("n_subplots", object), ("axes_data", object)])
    ax1 = np.empty((1, 1), dtype=ax_dtype)
    cell = np.empty((1, 1), dtype=object)
    cell[0, 0] = "z"
    ax1[0, 0]["values"] = np.array([[1.0]])
    ax1[0, 0]["names"] = cell
    mat_1x1 = np.empty((1, 1), dtype=view_dtype)
    mat_1x1[0, 0] = ("SoloView", np.array([[1.0]]), ax1)
    savemat(str(single_mat_dir / ".clmcplot"), {"views": mat_1x1})
    views4 = load_views(single_mat_dir)
    assert [v.name for v in views4] == ["current", "last", "SoloView"]
    assert views4[2].axes_names == [["z"]]
