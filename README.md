# clmcplot

Interactive time-series and phase-portrait viewer for robotics and control trajectory data (Python port of the MATLAB `clmcplot` tool, plus the legacy MATLAB scripts and Python file utilities).

- Repository: `https://github.com/sschaal2/clmcplot`
- Supports both classic CLMCPLOT big-endian `float32` binary files (`d00000`, `d00001`, …) and `$BEGIN_HEADER` BDIPLOT files.

---

## Features

- **Two-window MATLAB-parity workflow**: `CLMCPLOT-Data` (bottom-to-top main subplots + zoomed cursor windows) and `CLMCPLOT-Command` (live variable filter, synchronized variable readouts, saved views, and 6×3 command grid).
- **Cursor & keyboard navigation**: Click any subplot to move the red cursor and sync `.clmcplot_current_point`; step sample-by-sample with `f` (forward) and `b` (backward); cancel pending multi-step modes with `Esc`.
- **Interactive signal tools**:
  - **Add/Sub** (`v1 + v2` or `v1 - v2`)
  - **d/dt** (numerical derivative with optional zero-phase Butterworth low-pass filtering)
  - **Phase Plot** (standalone 2D phase portrait window with Matplotlib toolbar)
  - **Zoom in / Zoom out** (1× to 2500× with Y-axis autoscaling to the visible zoom window)
- **Views persistence**: Save, apply, and delete plot layouts in `.clmcplot.json` (and import legacy MATLAB `.mat` `.clmcplot` files read-only without modifying them).
- **Export & printing**: 300 DPI landscape PNG export (`Save`) and PDF export / CUPS printing / system PDF preview (`Print`).

---

## Installation (Python)

The recommended way to install and run the Python version on Linux (including gLinux / Debian / Ubuntu) and macOS is with [`uv`](https://docs.astral.sh/uv/) and Python `3.11`.

### 1. Linux (Debian / Ubuntu / gLinux)

Install runtime helpers and optional font/display packages (`git`, `curl`, optional X11/printing/viewer/font helpers):

```bash
sudo apt-get update
sudo apt-get install -y git curl x11-xserver-utils x11-utils xdg-utils cups-client \
  fonts-roboto-unhinted fontconfig
```

> **Optional package notes:**
> - `x11-xserver-utils` (`xrandr`) and `x11-utils` (`xprop`) are optional; under X11/XWayland, `clmcplot` uses them to detect per-monitor bounds and avoid desktop docks/toolbars.
> - `cups-client` (`lp`/`lpstat`) and `xdg-utils` (`xdg-open`) are only needed by the `Print` dialog.
> - `fonts-roboto-unhinted` (or `fonts-liberation-sans-narrow` / `fonts-dejavu-extra`) plus `fontconfig` (`fc-match`) are optional; when present, `clmcplot` renders compact condensed fonts matching MATLAB rather than falling back to Matplotlib's wider bundled `DejaVuSans.ttf`.
> - For headless testing (`xvfb-run`), also install `xvfb`.

Install `uv` (if not already available):

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

Clone the repository and create the `.venv` environment (standalone Python 3.11 with Tk support + `numpy`, `scipy`, `matplotlib`, `pillow`):

```bash
git clone https://github.com/sschaal2/clmcplot.git
cd clmcplot
uv sync
```

*(Alternative without `uv` — **only on distros/PPAs that package `python3.11`**; on newer Ubuntu/Debian such as 24.04 where `python3.11` is absent from default `apt` repos, use `uv` above instead: `sudo apt-get install -y python3.11 python3.11-tk python3.11-venv`, create a venv with `python3.11 -m venv .venv`, and run `.venv/bin/pip install -e .`.)*

### 2. macOS (Apple Silicon & Intel)

Install [`uv`](https://docs.astral.sh/uv/) (for example via [Homebrew](https://brew.sh/)):

```bash
brew install uv
```

Clone the repository and install dependencies (`uv` automatically downloads Python 3.11 with bundled Tcl/Tk):

```bash
git clone https://github.com/sschaal2/clmcplot.git
cd clmcplot
uv sync
```

*(Alternative without `uv`: install `brew install python@3.11 python-tk@3.11`, create a venv with `python3.11 -m venv .venv`, and run `.venv/bin/pip install -e .`.)*

### Make `clmcplot` runnable from any directory

Pick either option (both work on Linux/gLinux and macOS as long as `~/.local/bin` is on your `PATH`):

- **Option A — `uv tool install` (recommended):**

  ```bash
  uv tool install --editable /path/to/clmcplot
  ```

- **Option B — Symlink the launcher script:**

  ```bash
  mkdir -p ~/.local/bin
  ln -sf /path/to/clmcplot/python/clmcplot.py ~/.local/bin/clmcplot
  ```

  `python/clmcplot.py` resolves the repository's `.venv/bin/python` automatically, so invoking the symlinked `clmcplot` command from any data directory uses the repo's environment while keeping your current working directory.

### System-wide Linux installation (all users)

To expose `clmcplot` to every user on a Linux machine, install `uv`, Python 3.11, and the environment in shared world-readable directories (such as `/usr/local/bin` and `/opt/clmcplot`) rather than under a single user's `$HOME` or `/root`:

- **With `uv` (recommended — works on Ubuntu 24.04+ and distros without `python3.11` in `apt`):**

  Install the runtime prerequisites from step 1 (`git curl x11-xserver-utils x11-utils xdg-utils cups-client` and optionally `fonts-roboto-unhinted fontconfig`), install `uv` system-wide into `/usr/local/bin` (so `sudo` finds it), and sync into `/opt/clmcplot` keeping `uv`'s managed Python 3.11 inside `/opt` instead of `/root/.local/share/uv`:

  ```bash
  curl -LsSf https://astral.sh/uv/install.sh | sudo env UV_UNMANAGED_INSTALL="/usr/local/bin" sh

  sudo git clone https://github.com/sschaal2/clmcplot.git /opt/clmcplot
  sudo env \
    UV_PYTHON_INSTALL_DIR=/opt/clmcplot/.uv-python \
    UV_CACHE_DIR=/tmp/uv-cache \
    uv sync --directory /opt/clmcplot --no-dev --no-editable --compile-bytecode
  sudo chmod -R a+rX /opt/clmcplot
  sudo ln -sf /opt/clmcplot/.venv/bin/clmcplot /usr/local/bin/clmcplot
  ```

  *(Note: if a machine has a global `uv.toml` pointing to an unreachable package mirror, add `--default-index https://pypi.org/simple --no-config` to `uv sync`. For a binary-only install without keeping `/opt/clmcplot`, use: `sudo env UV_TOOL_DIR=/opt/uv/tools UV_TOOL_BIN_DIR=/usr/local/bin UV_PYTHON_INSTALL_DIR=/opt/uv/python UV_COMPILE_BYTECODE=1 uv tool install git+https://github.com/sschaal2/clmcplot.git && sudo chmod -R a+rX /opt/uv`.)*

- **Without `uv` (only if `python3.11`, `python3.11-tk`, and `python3.11-venv` exist in your distro's `apt` repos):**

  ```bash
  sudo apt-get install -y python3.11 python3.11-tk python3.11-venv
  sudo git clone https://github.com/sschaal2/clmcplot.git /opt/clmcplot
  sudo python3.11 -m venv /opt/clmcplot/.venv
  sudo /opt/clmcplot/.venv/bin/pip install --no-cache-dir /opt/clmcplot
  sudo chmod -R a+rX /opt/clmcplot
  sudo ln -sf /opt/clmcplot/.venv/bin/clmcplot /usr/local/bin/clmcplot
  ```

Regular users can then run `clmcplot` from any directory without write access to `/opt/clmcplot` (all `.last_data`, `.clmcplot.json`, and `.clmcplot_current_point` files stay in the caller's working directory or `--dir`).

---

## Running `clmcplot` (Python)

From any directory containing data files (`d00000`, `.last_data`, etc.):

```bash
# Launch empty windows and use "Open ..." or "Fast Open"
clmcplot

# Open a specific data file immediately
clmcplot d00005

# Auto-open the latest file referenced by .last_data (d{id-1:05d})
clmcplot --fast-open

# Point working files (.last_data, .clmcplot.json, .clmcplot_current_point) to another directory
clmcplot --dir /path/to/logs --fast-open

# Start with a custom number of subplots (default: 6)
clmcplot --subplots 4 d00005
```

Or without adding `clmcplot` to your `PATH`:

```bash
/path/to/clmcplot/python/clmcplot.py d00005
# or
uv run --directory /path/to/clmcplot clmcplot --dir "$(pwd)" d00005
```

### Quick UI Reference

1. Click a variable in the **Variables** list (`name [unit]= value`), then click any main or zoom subplot within 5s to add it.
2. Click inside any subplot when idle (or press `f` / `b`) to move the red cursor line; the zoom panel tracks the cursor and `.clmcplot_current_point` updates atomically.
3. Use the command grid buttons for two-step actions (`Add/Sub`, `Phase Plot`, `d/dt`, `Clear`, `Clear Last`, `Delete View`), zoom (`Zoom in`, `Zoom out`), layouts (`Save View`, `Add Plot`, `Del Plot`, `Legend`), and export (`Save`, `Print`).

---

## Running in MATLAB (Legacy)

Add the `matlab/` subdirectory of the cloned repository to your MATLAB path (or add this line to `startup.m`):

```matlab
addpath('/path/to/clmcplot/matlab');
```

Launch the GUI from a directory containing your trajectory logs:

```matlab
clmcplot
```

Optional custom screen/window geometry (pixel vector `[left bottom width height]`):

```matlab
clmcplot([1 1 1920 1080])
```

Included MATLAB helper functions:

```matlab
% Load a CLMCPLOT or BDIPLOT file (opens file dialog if filename is omitted)
[D, vars, freq] = clmcplot_convert('d00005');

% Extract selected variables into a matrix or separate vectors
X = clmcplot_getvariables(D, vars, {'x', 'xd'});
[x, xd] = clmcplot_getvariables(D, vars, {'x', 'xd'});

% Save a matrix D back to classic CLMCPLOT format
clmcplot_gen(D, vars, freq, 'd00006');
```

---

## Python File Utilities & Tests

- [`python/clmcplot_io.py`](python/clmcplot_io.py): Binary/BDIPLOT reader & writer, `.last_data` resolver, atomic `.clmcplot_current_point`, and view persistence.
- [`python/clmcplot_utils.py`](python/clmcplot_utils.py): Legacy lightweight read/write helpers (`save_to_clmcplot_format`, `read_from_clmcplot_format`).

Run the test suite with:

```bash
uv sync --all-groups
uv run pytest
# Include the legacy clmcplot_utils round-trip test as well:
uv run pytest python/clmcplot_utils_test.py python/tests
```

On headless Linux servers (without an active `DISPLAY`), install `xvfb` (`sudo apt-get install -y xvfb`) and wrap GUI tests with `xvfb-run -a`:

```bash
xvfb-run -a uv run pytest python/clmcplot_utils_test.py python/tests
```
