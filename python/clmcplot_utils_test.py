#!/usr/bin/env python3
"""Round-trip regression test and standalone check for ``clmcplot_utils``."""

from __future__ import annotations

import os
from pathlib import Path
import sys
import tempfile


def _maybe_reexec_into_venv() -> None:
    """Re-exec with repo `.venv/bin/python` when invoked directly."""
    script = Path(__file__).resolve()
    here = script.parent
    venv_dir = next(
        (d for d in (here / ".venv", here.parent / ".venv") if (d / "bin" / "python").is_file()),
        here.parent / ".venv",
    )
    venv_python = venv_dir / "bin" / "python"
    if not venv_python.is_file():
        return
    try:
        if Path(sys.prefix).resolve() == venv_dir.resolve():
            return
    except OSError:
        return
    os.execv(
        str(venv_python),
        [str(venv_python), str(script), *sys.argv[1:]],
    )


if __name__ == "__main__":
    _maybe_reexec_into_venv()

import numpy as np


def _run_roundtrip(work_dir: Path) -> None:
    import clmcplot_utils as cu

    rng = np.random.default_rng(0)
    data = rng.random((100, 10))
    vnames = [f"v{i}" for i in range(1, 11)]
    vunits = ["m"] * 10
    desc: dict[str, float] = {"n_cols": 10, "n_rows": 100, "freq": 1000.0}

    # 1. Write the first file (`d00000`) and verify .last_data increments.
    filename1 = Path(
        cu.save_to_clmcplot_format(
            data=data,
            variable_names=vnames,
            variable_unit_names=vunits,
            desc=desc,
            path=str(work_dir),
        )
    )
    assert filename1 == work_dir / "d00000"
    assert (work_dir / ".last_data").read_text().strip() == "1"

    # 2. Read back with clmcplot_utils and verify float32 values & metadata.
    data_out, vnames_out, vunits_out, desc_out = cu.read_from_clmcplot_format(
        str(filename1)
    )
    assert vnames_out == vnames
    assert vunits_out == vunits
    assert desc_out["n_cols"] == 10
    assert desc_out["n_rows"] == 100
    assert np.isclose(desc_out["freq"], 1000.0)
    expected_f32 = np.array(data, dtype=">f")
    assert np.array_equal(data_out, expected_f32)

    # 3. Re-write using data_out and confirm byte-for-byte identical output (`d00001`).
    filename2 = Path(
        cu.save_to_clmcplot_format(
            data=data_out,
            variable_names=vnames_out,
            variable_unit_names=vunits_out,
            desc=desc_out,
            path=str(work_dir),
        )
    )
    assert filename2 == work_dir / "d00001"
    assert (work_dir / ".last_data").read_text().strip() == "2"
    assert filename1.read_bytes() == filename2.read_bytes()

    # 4. Also verify cross-compatibility with the new clmcplot_io reader if present.
    try:
        from clmcplot_io import load_clmcplot_file
    except ImportError:
        pass
    else:
        ds = load_clmcplot_file(filename1)
        assert [v.name for v in ds.vars] == vnames
        assert [v.unit for v in ds.vars] == vunits
        assert np.isclose(ds.freq, 1000.0)
        assert np.allclose(ds.data, data_out, rtol=0.0, atol=0.0)

    print(f"Verified identical files {filename1} and {filename2}")


def test_clmcplot_utils_roundtrip(tmp_path: Path) -> None:
    _run_roundtrip(tmp_path)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="clmcplot_utils_test_") as tmp_dir:
        _run_roundtrip(Path(tmp_dir))
