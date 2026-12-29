#!/usr/bin/env python3
"""Command-line entry point for Python CLMCPLOT."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys
from typing import Sequence


def _maybe_reexec_into_venv() -> None:
    """Re-exec with repo `.venv/bin/python` when invoked from a system Python."""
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


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="clmcplot",
        description="Interactive time-series viewer (Python/Tkinter port of MATLAB clmcplot).",
    )
    parser.add_argument(
        "file",
        nargs="?",
        default=None,
        help="Optional CLMCPLOT or BDIPLOT data file to open on startup.",
    )
    parser.add_argument(
        "--fast-open",
        action="store_true",
        help="Immediately open the latest data file referenced by .last_data.",
    )
    parser.add_argument(
        "--dir",
        dest="base_dir",
        type=Path,
        default=None,
        help="Working directory for .last_data, .clmcplot views, and .clmcplot_current_point.",
    )
    parser.add_argument(
        "--subplots",
        type=int,
        default=6,
        help="Initial number of subplots (default: 6).",
    )
    return parser


def resolve_cli_file_path(file_arg: str, base_dir: Path) -> Path:
    """Resolve `file_arg` as given, falling back to `base_dir / file_arg`."""
    candidate = Path(file_arg)
    if candidate.exists() or candidate.is_absolute():
        return candidate
    rel = base_dir / candidate
    return rel if rel.exists() else candidate


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    base_dir = args.base_dir.resolve() if args.base_dir is not None else Path.cwd()
    n_subplots = max(1, int(args.subplots))

    from clmcplot_ui import ClmcplotApp

    app = ClmcplotApp(base_dir=base_dir, n_subplots=n_subplots)

    if args.file is not None:
        app.open_file(resolve_cli_file_path(args.file, base_dir))
    elif args.fast_open:
        app.on_fast_open(fallback_to_dialog=False)

    app.run()
    return 0


if __name__ == "__main__":
    _maybe_reexec_into_venv()
    raise SystemExit(main(sys.argv[1:]))
