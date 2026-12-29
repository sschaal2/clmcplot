function clmcplot_functions(task)
% Dispatch switchboard and fast modern-MATLAB implementation for CLMCPLOT.
% Copyright 2008 Stefan Schaal
% Computational Learning and Motor Control Laboratory
% University of Southern California
% December 1997-2008

switch task
    case 'init'
        init_clmcplot;
    case 'open'
        clmcplot_open(0);
    case 'fast_open'
        clmcplot_open(1);
    case 'zoom'
        clmcplot_zoom;
    case 'cursor'
        clmcplot_cursor;
    case 'clear_all'
        clear_all;
    case 'key_press'
        key_press([]);
    case 'varlist'
        clmcplot_varlist;
    case 'filterlist'
        clmcplot_filter_list;
    case 'add_subplot'
        add_subplot(1);
    case 'delete_subplot'
        delete_subplot(1);
    case 'save_view'
        save_view;
    case 'viewlist'
        clmcplot_viewlist;
    case 'toggle_legend'
        clmcplot_toggle_legend;
    otherwise
        return;
end


%----------------------------------------------------------------------------------------------
% Atomic write of current file and 1-based cursor tick for external tools
function write_datapoint()

global MRDS;

if isfield(MRDS, 'data') && ~isempty(MRDS.data) && isfield(MRDS, 'fname') && ~isempty(MRDS.fname)
    fp = fopen('.tmp_clmcplot', 'w');
    if fp ~= -1
        fprintf(fp, '%s %d', MRDS.fname, MRDS.cursor);
        fclose(fp);
        movefile('.tmp_clmcplot', '.clmcplot_current_point');
    end
end


%----------------------------------------------------------------------------------------------
% Initialize CLMCPLOT state and build both windows
function init_clmcplot()

global MRDS;

MRDS.n_subplots   = 6;
MRDS.rows         = 1;
MRDS.cols         = 1;
MRDS.freq         = 1;
MRDS.zoom         = 20;
MRDS.cursor       = 1;
MRDS.timer        = tic;
MRDS.time         = 0;
MRDS.flag         = 0;
MRDS.var1         = 0;
MRDS.var2         = 0;
MRDS.fmap         = [];
MRDS.row_labels   = {};
MRDS.varnames     = {};
MRDS.vars         = struct('name', {}, 'unit', {});
MRDS.data         = [];
MRDS.t            = 0;
MRDS.fontname     = 'FixedWidth';
MRDS.fontsize     = 9;
MRDS.fname        = '';
MRDS.fname_short  = '';
MRDS.views        = default_views;
MRDS.legend_pos   = 'NorthEast';
MRDS.axes         = gobjects(MRDS.n_subplots, 2);
MRDS.axes_cursors = gobjects(MRDS.n_subplots, 2);
MRDS.legends      = gobjects(MRDS.n_subplots, 1);
MRDS.main_lines   = cell(1, MRDS.n_subplots);
MRDS.zoom_lines   = cell(1, MRDS.n_subplots);
MRDS.axes_data    = repmat(struct('values', [], 'names', {{}}), 1, MRDS.n_subplots);

MRDS.cmd_buttons  = gobjects(6, 3);
MRDS.data_fig_pos = [10, 40, 800, 600];
MRDS.cmd_fig_pos  = [826, 40, 300, 600];

if exist('.clmcplot', 'file') == 2
    try
        loaded = load('.clmcplot', '-mat');
        if isfield(loaded, 'views') && ~isempty(loaded.views)
            MRDS.views = loaded.views;
        end
    catch ME
        warning('clmcplot:LoadViewsFailed', 'Could not load .clmcplot: %s', ME.message);
    end
end

resolve_window_positions();
clmcplot_command;
clmcplot_data;
rebuild_view_list(1);


%----------------------------------------------------------------------------------------------
% Multi-monitor, work-area, and small-display window geometry helpers
function resolve_window_positions()

global MRDS;

if isempty(MRDS.screensize)
    workarea = detect_usable_workarea();
    [data_pos, cmd_pos] = compute_window_geometries(workarea, true);
    MRDS.screensize = workarea;
elseif size(MRDS.screensize, 1) > 1
    data_pos = double(MRDS.screensize(1, 1:4));
    cmd_pos = double(MRDS.screensize(2, 1:4));
    data_pos(3:4) = [max(240, data_pos(3)), max(240, data_pos(4))];
    cmd_pos(3:4) = [max(260, cmd_pos(3)), max(320, cmd_pos(4))];
else
    rect = double(MRDS.screensize(1, 1:4));
    [data_pos, cmd_pos] = compute_window_geometries(rect, false);
end

MRDS.data_fig_pos = round(data_pos);
MRDS.cmd_fig_pos = round(cmd_pos);


function [data_pos, cmd_pos] = compute_window_geometries(bounds, is_workarea)

wx = double(bounds(1));
wy = double(bounds(2));
ww = double(bounds(3));
wh = double(bounds(4));

% Heuristic for virtual desktops combining side-by-side monitors into 1 row
% (splits dual 4:3/5:4/16:10/16:9 spans while leaving 21:9/24:10 ultrawides intact).
if ~is_workarea && ww > 2.45 * wh
    ww = floor(ww / 2);
end

ww = max(560, ww);
wh = max(400, wh);

cmd_w = 300;
wm_titlebar = 40;
wm_gap = 14;
side_margin = 12;
if ww < 1100
    side_margin = 6;
end
bottom_margin = 8;
top_margin = 8;
if wh < 640
    bottom_margin = 4;
    top_margin = 4;
end

y_bottom = wy + bottom_margin;
usable_h = max(320, wh - bottom_margin - top_margin - wm_titlebar);

x_data = wx + side_margin;
x_cmd = wx + ww - cmd_w - side_margin;
w_data = max(240, x_cmd - x_data - wm_gap);
if x_data + w_data + wm_gap > x_cmd
    x_cmd = max(x_data + w_data + wm_gap, wx + ww - cmd_w - 4);
    if x_cmd + cmd_w > wx + ww
        x_cmd = max(wx, wx + ww - cmd_w - 4);
        w_data = max(200, x_cmd - x_data - wm_gap);
    end
end

data_pos = [x_data, y_bottom, w_data, usable_h];
cmd_pos = [x_cmd, y_bottom, cmd_w, usable_h];


function workarea = detect_usable_workarea()

store_units = get(0, 'Units');
set(0, 'Units', 'pixels');
cleanup_units = onCleanup(@() set(0, 'Units', store_units));

try
    monitors = double(get(0, 'MonitorPositions'));
catch
    monitors = double(get(0, 'ScreenSize'));
end
if isempty(monitors) || size(monitors, 2) < 4
    monitors = [1, 1, 1920, 1080];
end

try
    ptr_xy = double(get(0, 'PointerLocation'));
catch
    ptr_xy = [];
end

mon = pick_target_monitor(monitors, ptr_xy);

% If OS/Xinerama reports a single combined multi-monitor virtual desktop, split width.
if size(monitors, 1) == 1 && mon(3) > 2.45 * mon(4)
    mon(3) = floor(mon(3) / 2);
end

workarea = mon;

if ispc
    try
        if exist('NET', 'class') == 8 || ~isempty(which('NET.addAssembly'))
            NET.addAssembly('System.Windows.Forms');
            pt = System.Windows.Forms.Cursor.Position;
            scr = System.Windows.Forms.Screen.FromPoint(pt);
            wa = scr.WorkingArea;
            b = scr.Bounds;
            bw = max(1, double(b.Width));
            bh = max(1, double(b.Height));
            left_in = round(max(0, double(wa.X) - double(b.X)) * (mon(3) / bw));
            top_in = round(max(0, double(wa.Y) - double(b.Y)) * (mon(4) / bh));
            right_in = round(max(0, double(b.Right) - double(wa.Right)) * (mon(3) / bw));
            bot_in = round(max(0, double(b.Bottom) - double(wa.Bottom)) * (mon(4) / bh));
            cand_w = mon(3) - left_in - right_in;
            cand_h = mon(4) - top_in - bot_in;
            if cand_w >= 480 && cand_h >= 360
                workarea = [mon(1) + left_in, mon(2) + bot_in, cand_w, cand_h];
                return;
            end
        end
    catch
    end
    workarea = [mon(1), mon(2) + 48, mon(3), max(360, mon(4) - 48)];
    return;
end

if ismac
    top_reserve = 38;
    [dl, dt, dr, db] = macos_dock_margins(mon, monitors);
    top_in = max(top_reserve, dt);
    cand_w = mon(3) - dl - dr;
    cand_h = mon(4) - top_in - db;
    if cand_w >= 480 && cand_h >= 360
        workarea = [mon(1) + dl, mon(2) + db, cand_w, cand_h];
    end
    return;
end

% Linux / X11 / XWayland: query active monitors and EWMH _NET_WORKAREA.
if ~isempty(getenv('DISPLAY'))
    [status_xr, xr_out] = system('xrandr --listactivemonitors 2>/dev/null');
    x_mons = zeros(0, 5);
    if status_xr == 0 && ~isempty(xr_out)
        x_mons = parse_xrandr_monitors(xr_out);
    end

    [status_xp, xp_out] = system('xprop -root -notype _NET_CURRENT_DESKTOP _NET_WORKAREA 2>/dev/null');
    wa_x11 = [];
    if status_xp == 0 && ~isempty(xp_out)
        wa_x11 = parse_net_workarea(xp_out);
    end

    % Compute primary monitor reference in X11 top-left coordinates so X11 rects
    % map accurately into MATLAB bottom-left coordinates.
    if ~isempty(x_mons)
        pri_idx = find(x_mons(:, 5) > 0, 1);
        if isempty(pri_idx)
            pri_idx = 1;
        end
        px0 = x_mons(pri_idx, 1);
        py_bot = x_mons(pri_idx, 2) + x_mons(pri_idx, 4);

        if size(monitors, 1) == 1 && size(x_mons, 1) > 1
            best = pick_x11_monitor_for_pointer(x_mons, ptr_xy, px0, py_bot);
            if ~isempty(best)
                mon = best;
            end
        end
    else
        px0 = 0;
        pri_m = find(monitors(:, 1) == 1 & monitors(:, 2) == 1, 1);
        if isempty(pri_m)
            pri_m = 1;
        end
        py_bot = monitors(pri_m, 4);
    end

    if ~isempty(wa_x11)
        wa_mat = [ ...
            (wa_x11(1) - px0) + 1, ...
            (py_bot - (wa_x11(2) + wa_x11(4))) + 1, ...
            wa_x11(3), ...
            wa_x11(4)];
        if size(monitors, 1) == 1 && isempty(x_mons) && wa_mat(3) > 2.45 * wa_mat(4)
            wa_mat(3) = floor(wa_mat(3) / 2);
        end
        clipped = intersect_rects(mon, wa_mat);
        if ~isempty(clipped) && clipped(3) >= 480 && clipped(4) >= 360 && ...
                (size(monitors, 1) == 1 || clipped(4) >= 0.70 * mon(4))
            workarea = clipped;
            return;
        end
    end

    if ~isempty(getenv('XDG_CURRENT_DESKTOP')) && mon(4) >= 600
        workarea = [mon(1), mon(2) + 48, mon(3), max(360, mon(4) - 84)];
        return;
    end
end


function mon = pick_target_monitor(monitors, ptr_xy)

if numel(ptr_xy) >= 2 && all(isfinite(ptr_xy))
    px = ptr_xy(1);
    py = ptr_xy(2);
    for k = 1:size(monitors, 1)
        m = monitors(k, 1:4);
        if px >= m(1) && px < (m(1) + m(3)) && py >= m(2) && py < (m(2) + m(4))
            mon = m;
            return;
        end
    end
end

for k = 1:size(monitors, 1)
    m = monitors(k, 1:4);
    if m(1) == 1 && m(2) == 1
        mon = m;
        return;
    end
end
mon = monitors(1, 1:4);


function mons = parse_xrandr_monitors(output)

mons = zeros(0, 5);
lines = strsplit(output, {'\r', '\n'});
for k = 1:numel(lines)
    tok = regexp(lines{k}, ...
        '^\s*\d+:\s+(\S+)\s+(\d+)(?:/\d+)?x(\d+)(?:/\d+)?\+?(-?\d+)\+?(-?\d+)', ...
        'tokens', 'once');
    if numel(tok) == 5
        flags = tok{1};
        w = str2double(tok{2});
        h = str2double(tok{3});
        x = str2double(tok{4});
        y = str2double(tok{5});
        if isfinite(w) && isfinite(h) && w > 0 && h > 0
            mons(end+1, :) = [x, y, w, h, double(any(flags == '*'))]; %#ok<AGROW>
        end
    end
end


function wa = parse_net_workarea(output)

wa = [];
desktop_idx = 0;
vals = [];
lines = strsplit(output, {'\r', '\n'});
for k = 1:numel(lines)
    ln = strtrim(lines{k});
    if startsWith_compat(ln, '_NET_CURRENT_DESKTOP')
        nums = str2double(regexp(ln, '-?\d+', 'match'));
        if ~isempty(nums) && isfinite(nums(1))
            desktop_idx = max(0, nums(1));
        end
    elseif startsWith_compat(ln, '_NET_WORKAREA')
        vals = str2double(regexp(ln, '-?\d+', 'match'));
    end
end

if numel(vals) < 4
    return;
end
offset = desktop_idx * 4;
if offset + 4 > numel(vals)
    offset = 0;
end
cand = vals(offset+1 : offset+4);
if all(isfinite(cand)) && cand(3) > 0 && cand(4) > 0
    wa = cand;
end


function tf = startsWith_compat(str, prefix)

n = numel(prefix);
tf = (numel(str) >= n) && strcmp(str(1:n), prefix);


function best = pick_x11_monitor_for_pointer(x_mons, ptr_xy, px0, py_bot)

if numel(ptr_xy) >= 2 && all(isfinite(ptr_xy))
    for k = 1:size(x_mons, 1)
        cand = [ ...
            (x_mons(k, 1) - px0) + 1, ...
            (py_bot - (x_mons(k, 2) + x_mons(k, 4))) + 1, ...
            x_mons(k, 3), x_mons(k, 4)];
        if ptr_xy(1) >= cand(1) && ptr_xy(1) < (cand(1) + cand(3)) && ...
           ptr_xy(2) >= cand(2) && ptr_xy(2) < (cand(2) + cand(4))
            best = cand;
            return;
        end
    end
end
pri_idx = find(x_mons(:, 5) > 0, 1);
if isempty(pri_idx)
    pri_idx = 1;
end
best = [ ...
    (x_mons(pri_idx, 1) - px0) + 1, ...
    (py_bot - (x_mons(pri_idx, 2) + x_mons(pri_idx, 4))) + 1, ...
    x_mons(pri_idx, 3), x_mons(pri_idx, 4)];


function out = intersect_rects(a, b)

x0 = max(a(1), b(1));
y0 = max(a(2), b(2));
x1 = min(a(1) + a(3), b(1) + b(3));
y1 = min(a(2) + a(4), b(2) + b(4));
if x1 <= x0 || y1 <= y0
    out = [];
else
    out = [x0, y0, x1 - x0, y1 - y0];
end


function [dl, dt, dr, db] = macos_dock_margins(mon, monitors)

dl = 0; dt = 0; dr = 0; db = 0;
[st_auto, auto_out] = system('defaults read com.apple.dock autohide 2>/dev/null');
if st_auto == 0 && strcmp(strtrim(auto_out), '1')
    return;
end
[st_or, or_out] = system('defaults read com.apple.dock orientation 2>/dev/null');
side = 'bottom';
if st_or == 0 && ~isempty(strtrim(or_out))
    side = lower(strtrim(or_out));
end
[st_sz, sz_out] = system('defaults read com.apple.dock tilesize 2>/dev/null');
reserve = 74;
if st_sz == 0 && ~isempty(strtrim(sz_out))
    tsz = str2double(strtrim(sz_out));
    if isfinite(tsz) && tsz > 0
        reserve = min(128, max(48, round(tsz + 18)));
    end
end
if strcmp(side, 'left')
    if size(monitors, 1) == 1 || mon(1) <= min(monitors(:, 1)) + 2
        dl = reserve;
    end
elseif strcmp(side, 'right')
    if size(monitors, 1) == 1 || (mon(1) + mon(3)) >= max(monitors(:, 1) + monitors(:, 3)) - 2
        dr = reserve;
    end
else
    if size(monitors, 1) == 1 || (mon(1) == 1 && mon(2) == 1) || mon(2) <= min(monitors(:, 2)) + 2
        db = reserve;
    end
end


%----------------------------------------------------------------------------------------------
% Create CLMCPLOT-Command figure window
function clmcplot_command()

global MRDS;

fig_size = MRDS.cmd_fig_pos;

if ishandle(450)
    delete(450);
end

ptr = figure(450);
force_light_theme(ptr);
set(ptr, ...
    'Units', 'Pixels', ...
    'Color', [0.8 0.8 0.8], ...
    'NumberTitle', 'off', ...
    'Position', fig_size, ...
    'Name', 'CLMCPLOT-Command', ...
    'Resize', 'on', ...
    'MenuBar', 'none', ...
    'ToolBar', 'none', ...
    'CloseRequestFcn', @close_all, ...
    'SizeChangedFcn', @(~, ~) layout_command_controls(), ...
    'Tag', 'Fig3');

MRDS.cptr = ptr;

% Variable list
MRDS.lptr = create_listbox(ptr, [10 395 280 100], 'List of Variables', @clmcplot_varlist);

% Header label for variables
MRDS.nptr = uicontrol('Parent', ptr, ...
    'Units', 'pixels', ...
    'BackgroundColor', [1 0.5 0], ...
    'ForegroundColor', [0 0 0], ...
    'Position', [10 500 280 16], ...
    'String', 'Variables', ...
    'Style', 'text', ...
    'FontSize', 10, ...
    'Tag', 'Header of Variable List');

% Filter edit box
MRDS.fptr = uicontrol('Parent', ptr, ...
    'Units', 'pixels', ...
    'Callback', @(~, ~) clmcplot_filter_list(), ...
    'BackgroundColor', [1 1 1], ...
    'ForegroundColor', [0 0 0], ...
    'Position', [10 474 280 24], ...
    'String', '', ...
    'Style', 'edit', ...
    'FontSize', 10, ...
    'FontName', MRDS.fontname, ...
    'Tag', 'Variable Filter');

% Views list (centered)
MRDS.vptr = create_listbox(ptr, [10 195 280 180], 'List of Views', @clmcplot_viewlist, 'center');

MRDS.vheader = uicontrol('Parent', ptr, ...
    'Units', 'pixels', ...
    'BackgroundColor', [1 0.5 0], ...
    'ForegroundColor', [0 0 0], ...
    'Position', [10 376 280 16], ...
    'String', 'Views', ...
    'Style', 'text', ...
    'FontSize', 10, ...
    'Tag', 'Header of View List');

% Status label (time and tick)
MRDS.tptr = uicontrol('Parent', ptr, ...
    'Units', 'pixels', ...
    'BackgroundColor', [1 1 1], ...
    'ForegroundColor', [0 0 0], ...
    'Position', [10 7 280 15], ...
    'String', 'time=  0.0000  tick=    1', ...
    'Style', 'text', ...
    'FontSize', 9, ...
    'FontName', MRDS.fontname, ...
    'Tag', 'Time and Ticks');

% 6x3 command button grid: {row, col, string, bg_color, fg_color, callback, tag}
purple = [0.5 0.3 0.8];
yellow = [0.9 0.9 0.5];
green  = [0.3 0.9 0.5];
red    = [0.9 0.1 0.1];
white  = [1 1 1];
black  = [0 0 0];
btn_spec = {
    1, 1, 'Print',       purple, white, @on_print_button,               'Pushbutton_Print';
    1, 2, 'Save',        yellow, black, @on_save_button,                'Pushbutton_Save';
    1, 3, 'Add/Sub',     yellow, black, @(~, ~) arm_mode(7, true),      'Pushbutton_AddSub';
    2, 1, 'Open ...',    purple, white, @(~, ~) clmcplot_open(0),       'Pushbutton_Open';
    2, 2, 'Zoom in',     yellow, black, @on_zoom_in,                    'Pushbutton_ZoomIn';
    2, 3, 'Zoom out',    yellow, black, @on_zoom_out,                   'Pushbutton_ZoomOut';
    3, 1, 'Fast Open',   purple, white, @(~, ~) clmcplot_open(1),       'Pushbutton_FastOpen';
    3, 2, 'Phase Plot',  yellow, black, @(~, ~) arm_mode(4, true),      'Pushbutton_PhasePlot';
    3, 3, 'd/dt',        yellow, black, @(~, ~) arm_mode(6, false),     'Pushbutton_Diff';
    4, 1, 'Legend',      green,  black, @(~, ~) clmcplot_toggle_legend(), 'Pushbutton_Legend';
    4, 2, 'Save View',   green,  black, @(~, ~) save_view(),            'Pushbutton_SaveView';
    4, 3, 'Delete View', green,  black, @(~, ~) arm_mode(100, false),   'Pushbutton_DeleteView';
    5, 1, 'Clear',       purple, white, @(~, ~) arm_mode(2, false),     'Pushbutton_Clear';
    5, 2, 'Clear Last',  purple, white, @(~, ~) arm_mode(3, false),     'Pushbutton_ClearLast';
    5, 3, 'Clear All',   purple, white, @(~, ~) clear_all(),            'Pushbutton_ClearAll';
    6, 1, 'Add Plot',    purple, white, @(~, ~) add_subplot(1),         'Pushbutton_AddPlot';
    6, 2, 'Del Plot',    purple, white, @(~, ~) delete_subplot(1),      'Pushbutton_DelPlot';
    6, 3, 'Quit',        red,    white, @close_all,                     'Pushbutton_Quit';
};

btns = gobjects(6, 3);
bw = 89; bh = 23; bs = 6; bb = 11; bv = 28; bstart = 167;
for idx = 1:size(btn_spec, 1)
    r = btn_spec{idx, 1};
    c = btn_spec{idx, 2};
    btns(r, c) = uicontrol('Parent', ptr, ...
        'Units', 'pixels', ...
        'Callback', btn_spec{idx, 6}, ...
        'BackgroundColor', btn_spec{idx, 4}, ...
        'ForegroundColor', btn_spec{idx, 5}, ...
        'Position', [bb + (c - 1) * (bw + bs), bstart - (r - 1) * bv, bw, bh], ...
        'String', btn_spec{idx, 3}, ...
        'Tag', btn_spec{idx, 7});
end

MRDS.cmd_buttons = btns;
layout_command_controls();


function force_light_theme(ptr)

try
    if isprop(ptr, 'Theme')
        ptr.Theme = 'light';
    end
catch
end


function h = create_listbox(parent, pos, tag, cb, align_mode)

global MRDS;

if nargin < 5 || isempty(align_mode)
    align_mode = 'left';
end

try
    h = uihtml(parent, ...
        'Position', pos, ...
        'Tag', tag, ...
        'HTMLSource', build_listbox_html(align_mode), ...
        'HTMLEventReceivedFcn', @(src, evt) on_uihtml_event(src, evt, cb));
    ud = struct('items', {{}}, 'value', 0, 'seq', 0);
    h.UserData = ud;
    h.Data = struct('items', {{}}, 'value', 0, 'scroll', 0, 'seq', 0);
    return;
catch
end

fw = resolve_monospace_font();
try
    h = uilistbox(parent, ...
        'Position', pos, ...
        'Items', {}, ...
        'ItemsData', {}, ...
        'Value', {}, ...
        'BackgroundColor', [1 1 1], ...
        'FontColor', [0 0 0], ...
        'FontName', fw, ...
        'FontSize', 13, ...
        'Tag', tag, ...
        'ClickedFcn', @(src, evt) on_uilistbox_click(src, evt, cb));
    if strcmpi(align_mode, 'center')
        try
            addStyle(h, uistyle('HorizontalAlignment', 'center'));
        catch
        end
    end
catch
    h = uicontrol('Parent', parent, ...
        'Units', 'pixels', ...
        'Callback', @(~, ~) cb(), ...
        'BackgroundColor', [1 1 1], ...
        'ForegroundColor', [0 0 0], ...
        'Position', pos, ...
        'Style', 'listbox', ...
        'Tag', tag, ...
        'FontSize', 13, ...
        'FontName', MRDS.fontname, ...
        'String', {}, ...
        'Value', 1);
end


function html = build_listbox_html(align_mode)

if nargin < 1 || isempty(align_mode)
    align_mode = 'left';
end
box_class = '';
if strcmpi(align_mode, 'center')
    box_class = ' class="center"';
end

html = [ ...
    '<!doctype html><html><head><meta charset="utf-8"><style>' ...
    'html,body{margin:0;padding:0;width:100%;height:100%;background:#fff;color:#000;overflow:hidden;}' ...
    '#box{width:100%;height:100%;overflow:auto;border:1px solid #888;box-sizing:border-box;' ...
    'background:#fff;font-family:"Roboto Condensed","Arial Narrow","Liberation Sans Narrow","DejaVu Sans Condensed","Helvetica Neue",Arial,sans-serif;' ...
    'font-variant-numeric:tabular-nums;font-size:13px;line-height:1.05;}' ...
    '.r{display:flex;align-items:baseline;min-width:max-content;padding:0 4px;cursor:default;user-select:none;white-space:pre;}' ...
    '#box.center .r{justify-content:center;text-align:center;}' ...
    '.r .lbl{flex:1 0 176px;text-align:right;}' ...
    '.r .rhs{flex:0 0 74px;text-align:left;white-space:pre;}' ...
    '.r:hover{background:#eaeaea;}' ...
    '.r.sel,.r.sel:hover{background:#b8b8b8;color:#000;}' ...
    '</style></head><body><div id="box"' box_class '></div><script>' ...
    'function applySel(val){' ...
    'var ch=document.getElementById("box").children;' ...
    'for(var i=0;i<ch.length;i++){ch[i].className=(i+1===val)?"r sel":"r";}}' ...
    'function setRowText(el,txt,centered){' ...
    'if(el.dataset.raw===txt){return;}' ...
    'el.dataset.raw=txt;' ...
    'var eq=centered?-1:txt.indexOf("=");' ...
    'if(eq>=0){' ...
    'if(el.dataset.mode!=="kv"){el.textContent="";' ...
    'var l=document.createElement("span");l.className="lbl";' ...
    'var r=document.createElement("span");r.className="rhs";' ...
    'el.appendChild(l);el.appendChild(r);el.dataset.mode="kv";}' ...
    'el.firstChild.textContent=txt.slice(0,eq).replace(/^\s+/,"");' ...
    'el.lastChild.textContent=txt.slice(eq);' ...
    '}else{' ...
    'if(el.dataset.mode==="kv"){el.textContent="";el.dataset.mode="plain";}' ...
    'el.textContent=txt;}}' ...
    'function render(d){' ...
    'var box=document.getElementById("box");' ...
    'var centered=box.classList.contains("center");' ...
    'var items=(d&&d.items)||[];' ...
    'if(typeof items==="string"){items=[items];}' ...
    'else if(!Array.isArray(items)){items=[];}' ...
    'var val=Number(d&&d.value)||0;' ...
    'var scr=Number(d&&d.scroll)||0;' ...
    'if(box.children.length!==items.length){' ...
    'box.innerHTML="";var frag=document.createDocumentFragment();' ...
    'for(var i=0;i<items.length;i++){' ...
    'var el=document.createElement("div");el.className="r";el.dataset.idx=String(i+1);frag.appendChild(el);}' ...
    'box.appendChild(frag);}' ...
    'for(var i=0;i<items.length;i++){' ...
    'var c=box.children[i];setRowText(c,String(items[i]),centered);' ...
    'c.className=(i+1===val)?"r sel":"r";}' ...
    'if(scr>0&&scr<=box.children.length){' ...
    'if(scr===1){box.scrollTop=0;}else{box.children[scr-1].scrollIntoView({block:"nearest"});}}}' ...
    'function setup(comp){' ...
    'var box=document.getElementById("box");' ...
    'box.addEventListener("click",function(ev){' ...
    'var el=ev.target;' ...
    'while(el&&el!==box&&!el.dataset.idx){el=el.parentElement;}' ...
    'if(!el||el===box||!el.dataset.idx){return;}' ...
    'var idx=parseInt(el.dataset.idx,10);' ...
    'if(!isFinite(idx)||idx<1){return;}' ...
    'applySel(idx);comp.sendEventToMATLAB("select",idx);});' ...
    'comp.addEventListener("DataChanged",function(){render(comp.Data);});' ...
    'render(comp.Data);}' ...
    '</script></body></html>'];


function on_uihtml_event(src, evt, cb)

if ~has_member(evt, 'HTMLEventName') || ~strcmp(evt.HTMLEventName, 'select')
    return;
end
if ~has_member(evt, 'HTMLEventData') || isempty(evt.HTMLEventData) || ~isnumeric(evt.HTMLEventData)
    return;
end
idx = double(evt.HTMLEventData(1));
ud = src.UserData;
if ~isstruct(ud) || ~isfield(ud, 'items')
    return;
end
n = numel(ud.items);
if idx < 1 || idx > n
    return;
end
ud.value = idx;
ud.seq = ud.seq + 1;
src.UserData = ud;
src.Data = struct('items', {ud.items}, 'value', idx, 'scroll', 0, 'seq', ud.seq);
cb();


function fw = resolve_monospace_font()

fw = '';
try
    fw = char(get(0, 'FixedWidthFontName'));
catch
end
if isempty(fw)
    if ismac
        fw = 'Menlo';
    else
        fw = 'Courier New';
    end
end


function tf = has_member(obj, name)

tf = (isstruct(obj) && isfield(obj, name)) || (isobject(obj) && isprop(obj, name));


function on_uilistbox_click(src, evt, cb)

if has_member(evt, 'InteractionInformation')
    info = evt.InteractionInformation;
    if ~has_member(info, 'Item') || isempty(info.Item)
        return;
    end
    item = info.Item(1);
    n = numel(src.Items);
    if item >= 1 && item <= n
        if numel(src.ItemsData) == n
            src.Value = src.ItemsData(item);
        else
            src.Value = item;
        end
    end
end
cb();


function val = get_listbox_value(h)

if strcmp(get(h, 'Type'), 'uihtml')
    ud = h.UserData;
    if isstruct(ud) && isfield(ud, 'value') && isnumeric(ud.value) && ~isempty(ud.value)
        val = ud.value(1);
    else
        val = 0;
    end
    return;
end
val = get(h, 'Value');
if iscell(val)
    if isempty(val)
        val = 0;
    else
        val = val{1};
    end
end
if isempty(val) || ~isnumeric(val)
    val = 0;
else
    val = val(1);
end


function set_listbox_value(h, val)

htype = get(h, 'Type');
if strcmp(htype, 'uihtml')
    ud = h.UserData;
    if ~isstruct(ud) || ~isfield(ud, 'items')
        return;
    end
    n = numel(ud.items);
    if n < 1
        new_val = 0;
    else
        new_val = min(max(1, val), n);
    end
    ud.value = new_val;
    ud.seq = ud.seq + 1;
    h.UserData = ud;
    h.Data = struct('items', {ud.items}, 'value', new_val, 'scroll', 0, 'seq', ud.seq);
elseif strcmp(htype, 'uilistbox')
    n = numel(get(h, 'Items'));
    if n < 1
        set(h, 'Value', {});
    else
        new_val = min(max(1, val), n);
        data = get(h, 'ItemsData');
        if numel(data) == n
            set(h, 'Value', data(new_val));
        else
            set(h, 'Value', new_val);
        end
    end
else
    n = numel(get(h, 'String'));
    if n < 1
        set(h, 'Value', 1);
    else
        set(h, 'Value', min(max(1, val), n));
    end
end


function set_listbox_items(h, entries, target_val, preserve_selection)

htype = get(h, 'Type');
if isempty(entries)
    if strcmp(htype, 'uihtml')
        ud = h.UserData;
        seq = 1;
        if isstruct(ud) && isfield(ud, 'seq')
            seq = ud.seq + 1;
        end
        ud = struct('items', {{}}, 'value', 0, 'seq', seq);
        h.UserData = ud;
        h.Data = struct('items', {{}}, 'value', 0, 'scroll', 0, 'seq', seq);
    elseif strcmp(htype, 'uilistbox')
        set(h, 'Items', {}, 'ItemsData', {}, 'Value', {});
    else
        set(h, 'Value', 1, 'String', {});
    end
    return;
end

n = numel(entries);
if strcmp(htype, 'uihtml')
    items_col = entries(:);
    ud = h.UserData;
    cur_val = 0;
    seq = 0;
    if isstruct(ud)
        if isfield(ud, 'value')
            cur_val = ud.value;
        end
        if isfield(ud, 'seq')
            seq = ud.seq;
        end
    end
    if preserve_selection
        new_val = min(max(1, cur_val), n);
        scr = 0;
    else
        new_val = min(max(1, target_val), n);
        scr = new_val;
    end
    seq = seq + 1;
    ud = struct('items', {items_col}, 'value', new_val, 'seq', seq);
    h.UserData = ud;
    h.Data = struct('items', {items_col}, 'value', new_val, 'scroll', scr, 'seq', seq);
elseif strcmp(htype, 'uilistbox')
    disp_entries = strrep(entries(:), ' ', char(160));
    cur_data = get(h, 'ItemsData');
    cur_val = get_listbox_value(h);
    if preserve_selection && numel(cur_data) == n && cur_val >= 1 && cur_val <= n
        set(h, 'Items', disp_entries);
    else
        if preserve_selection
            new_val = min(max(1, cur_val), n);
        else
            new_val = min(max(1, target_val), n);
        end
        set(h, 'Items', disp_entries, 'ItemsData', 1:n, 'Value', new_val);
        if ~preserve_selection
            try
                scroll(h, new_val);
            catch
            end
        end
    end
else
    if preserve_selection
        prev_val = get(h, 'Value');
        prev_top = get(h, 'ListboxTop');
        new_val = min(max(1, prev_val), n);
        new_top = min(max(1, prev_top), n);
        set(h, 'String', entries, 'Value', new_val, 'ListboxTop', new_top);
    else
        new_val = min(max(1, target_val), n);
        set(h, 'String', entries, 'Value', new_val, 'ListboxTop', 1);
    end
end


function layout_command_controls()

global MRDS;

if ~isstruct(MRDS) || ~isfield(MRDS, 'cptr') || ~isgraphics(MRDS.cptr)
    return;
end
if ~isfield(MRDS, 'cmd_buttons') || isempty(MRDS.cmd_buttons) || ...
        ~all(isgraphics(MRDS.cmd_buttons(:)))
    return;
end

pos = get(MRDS.cptr, 'Position');
fig_w = max(240, floor(pos(3)));
fig_h = max(310, floor(pos(4)));
inner_w = max(120, fig_w - 20);

% Adaptive vertical split so Views and Variables never collide on shorter screens.
avail = max(84, fig_h - 261);
views_h = min(180, max(40, floor(avail * 0.40)));
views_h = min(views_h, max(36, avail - 44));
var_h = max(36, avail - views_h);
views_hdr_y = 195 + views_h + 1;
var_y = views_hdr_y + 19;

if isgraphics(MRDS.nptr)
    set(MRDS.nptr, 'Position', [10, fig_h - 18, inner_w, 16]);
end
if isgraphics(MRDS.fptr)
    set(MRDS.fptr, 'Position', [10, fig_h - 44, inner_w, 24]);
end
if isgraphics(MRDS.lptr)
    set(MRDS.lptr, 'Position', [10, var_y, inner_w, var_h]);
end
if isfield(MRDS, 'vheader') && isgraphics(MRDS.vheader)
    set(MRDS.vheader, 'Position', [10, views_hdr_y, inner_w, 16]);
end
if isgraphics(MRDS.vptr)
    set(MRDS.vptr, 'Position', [10, 195, inner_w, views_h]);
end
if isgraphics(MRDS.tptr)
    set(MRDS.tptr, 'Position', [10, 7, inner_w, 15]);
end

bb = 11;
bs = 6;
bh = 23;
bv = 28;
bstart = 167;
bw = max(60, floor((fig_w - 21 - 2 * bs) / 3));
for r = 1:6
    y_btn = bstart - (r - 1) * bv;
    for c = 1:3
        x_btn = bb + (c - 1) * (bw + bs);
        set(MRDS.cmd_buttons(r, c), 'Position', [x_btn, y_btn, bw, bh]);
    end
end


%----------------------------------------------------------------------------------------------
% Button callbacks
function arm_mode(flag_val, reset_vars)

global MRDS;
MRDS.time = elapsed_time();
MRDS.flag = flag_val;
if reset_vars
    MRDS.var1 = 0;
    MRDS.var2 = 0;
end


function on_zoom_in(~, ~)

global MRDS;
MRDS.zoom = min(2500, MRDS.zoom * 1.5);
clmcplot_zoom;


function on_zoom_out(~, ~)

global MRDS;
MRDS.zoom = max(1, MRDS.zoom / 1.5);
clmcplot_zoom;


function on_print_button(~, ~)

global MRDS;
if isempty(MRDS.axes) || ~isgraphics(MRDS.dptr)
    return;
end
top_ax = MRDS.axes(MRDS.n_subplots, 1);
label_base = MRDS.fname_short;
if isempty(label_base)
    label_base = 'clmcplot';
end
stamp = char(datetime('now', 'Format', 'dd-MMM-yyyy HH:mm:ss'));
title(top_ax, sprintf('%s (%s)', label_base, stamp), 'Interpreter', 'none');
orient(MRDS.dptr, 'landscape');
try
    if exist('uiprintdlg', 'file') == 2 || ~isempty(which('uiprintdlg'))
        uiprintdlg(MRDS.dptr);
    else
        printdlg(MRDS.dptr);
    end
catch
    print(MRDS.dptr, '-bestfit');
end


function on_save_button(~, ~)

global MRDS;
if isempty(MRDS.axes) || ~isgraphics(MRDS.dptr)
    return;
end
top_ax = MRDS.axes(MRDS.n_subplots, 1);
label_base = MRDS.fname_short;
if isempty(label_base)
    label_base = 'clmcplot';
end
stamp = char(datetime('now', 'Format', 'yyyy.MM.dd.HH.mm'));
out_stem = sprintf('%s-%s', label_base, stamp);
title(top_ax, out_stem, 'Interpreter', 'none');
out_png = [out_stem '.png'];
if exist('exportgraphics', 'file') == 2 || ~isempty(which('exportgraphics'))
    exportgraphics(MRDS.dptr, out_png, 'Resolution', 300, 'BackgroundColor', 'white');
else
    orient(MRDS.dptr, 'landscape');
    print(MRDS.dptr, '-dpng', '-r300', out_png);
end


function close_all(~, ~)

global MRDS;
if isstruct(MRDS)
    if isfield(MRDS, 'cptr') && isgraphics(MRDS.cptr)
        set(MRDS.cptr, 'CloseRequestFcn', 'closereq');
        delete(MRDS.cptr);
    end
    if isfield(MRDS, 'dptr') && isgraphics(MRDS.dptr)
        set(MRDS.dptr, 'CloseRequestFcn', 'closereq');
        delete(MRDS.dptr);
    end
end
clear global MRDS;


%----------------------------------------------------------------------------------------------
% Open and read a CLMCPLOT or BDIPLOT file
function clmcplot_open(flag)

global MRDS;

fname = '';
fname_store = '';

if exist('last_data', 'file') == 2
    movefile('last_data', '.last_data');
end

if flag == 1 && exist('.last_data', 'file') == 2
    fid = fopen('.last_data', 'r');
    if fid ~= -1
        fileid = fscanf(fid, '%d', 1);
        fclose(fid);
        if ~isempty(fileid) && fileid >= 1
            candidate = sprintf('d%05d', fileid - 1);
            if exist(candidate, 'file') == 2
                fname = candidate;
                fname_store = candidate;
            end
        end
    end
end

if isempty(fname)
    [file, pathname] = uigetfile({'*', 'All Files'}, 'Select Data File');
    if isequal(file, 0)
        return;
    end
    fname_store = file;
    fname = fullfile(pathname, file);
end

fid = fopen(fname, 'r', 'ieee-be');
if fid == -1
    return;
end
cleanup = onCleanup(@() fclose(fid));

% Detect BDIPLOT vs classic CLMCPLOT format.
first_token = fscanf(fid, '%s', 1);
frewind(fid);
if strcmp(first_token, '$BEGIN_HEADER')
    MRDS.vars = struct('name', {}, 'unit', {});
    MRDS.cols = 0;
    MRDS.rows = 0;
    while true
        token = fscanf(fid, '%s', 1);
        if isempty(token)
            return;
        end
        if strcmp(token, '$DT')
            dt = fscanf(fid, '%f', 1);
            MRDS.freq = 1 / dt;
        elseif strcmp(token, '$NVAR')
            MRDS.cols = fscanf(fid, '%d', 1);
        elseif strcmp(token, '$VAR')
            MRDS.vars(end+1).name = fscanf(fid, '%s', 1);
            MRDS.vars(end).unit = '-';
        elseif strcmp(token, '$OUT')
            MRDS.rows = fscanf(fid, '%d', 1);
        elseif strcmp(token, '$END_HEADER')
            break;
        end
    end
    fgetl(fid);
else
    specs = fscanf(fid, '%d %d %d %f', 4);  % [dummy, cols, rows, freq]
    if numel(specs) < 4 || specs(2) <= 0
        return;
    end
    MRDS.cols = specs(2);
    MRDS.rows = specs(3);
    MRDS.freq = specs(4);
    MRDS.vars = repmat(struct('name', '', 'unit', ''), 1, MRDS.cols);
    for i = 1:MRDS.cols
        MRDS.vars(i).name = fscanf(fid, '%s', 1);
        MRDS.vars(i).unit = fscanf(fid, '%s', 1);
    end
    fgetl(fid);
end

if isempty(MRDS.freq) || ~isfinite(MRDS.freq) || MRDS.freq <= 0
    MRDS.freq = 1;
end
if MRDS.cols < 1
    return;
end
while numel(MRDS.vars) < MRDS.cols
    MRDS.vars(end+1) = struct('name', sprintf('var%d', numel(MRDS.vars) + 1), 'unit', '-');
end

raw = fread(fid, [MRDS.cols, inf], 'float32');
if isempty(raw)
    MRDS.data = zeros(0, MRDS.cols);
    MRDS.rows = 0;
    MRDS.t = zeros(0, 1);
else
    [MRDS.cols, MRDS.rows] = size(raw);
    MRDS.data = raw';
    MRDS.t = (1:MRDS.rows)' / MRDS.freq;
end
MRDS.fname = fname;
MRDS.fname_short = fname_store;
MRDS.flag = 0;

MRDS.cursor = 1;
if MRDS.rows > 0
    write_datapoint;
end
clmcplot_filter_list;
clmcplot_update_subplots;

set(MRDS.nptr, 'String', sprintf('Variables of %s', fname_store));


%----------------------------------------------------------------------------------------------
% Create CLMCPLOT-Data figure window
function clmcplot_data()

global MRDS;

fig_size = MRDS.data_fig_pos;

if ishandle(451)
    delete(451);
end

ptr = figure(451);
force_light_theme(ptr);
MRDS.dptr = ptr;

set(ptr, ...
    'Units', 'Pixels', ...
    'Color', [0.8 0.8 0.8], ...
    'Name', 'CLMCPLOT-Data', ...
    'Position', fig_size, ...
    'WindowKeyPressFcn', @(~, evt) key_press(evt), ...
    'WindowButtonDownFcn', @(~, ~) clmcplot_cursor(), ...
    'CloseRequestFcn', @close_all, ...
    'NumberTitle', 'off', ...
    'MenuBar', 'none', ...
    'ToolBar', 'none', ...
    'Tag', '');

clmcplot_create_subplots(1);


%----------------------------------------------------------------------------------------------
% Compute normalized [x y w h] rects for bottom-to-top subplot i
function [rect_main, rect_zoom] = subplot_rects(i, n_subplots)

step = 0.95 / n_subplots;
y0 = 0.05 + (i - 1) * step;
h = step * 0.8;
rect_main = [0.05, y0, 0.70, h];
rect_zoom = [0.80, y0, 0.18, h];


%----------------------------------------------------------------------------------------------
% Create one (Main, Zoom) axes pair at row i without stealing figure focus
function create_axes_pair(i)

global MRDS;

[rect_main, rect_zoom] = subplot_rects(i, MRDS.n_subplots);
[x0, x1] = zoom_xlim();
t_cur = safe_t_cur();

ax_main = axes('Parent', MRDS.dptr, ...
    'Units', 'normalized', ...
    'Position', rect_main, ...
    'XGrid', 'on', ...
    'YGrid', 'on', ...
    'Box', 'on', ...
    'FontSize', MRDS.fontsize, ...
    'XLim', main_xlim(), ...
    'YLim', [0, 1], ...
    'NextPlot', 'add');

ax_zoom = axes('Parent', MRDS.dptr, ...
    'Units', 'normalized', ...
    'Position', rect_zoom, ...
    'XGrid', 'on', ...
    'YGrid', 'on', ...
    'Box', 'on', ...
    'FontSize', MRDS.fontsize, ...
    'XLim', [x0, x1], ...
    'YLim', [0, 1], ...
    'NextPlot', 'add');

disable_axes_chrome(ax_main);
disable_axes_chrome(ax_zoom);

c_main = create_cursor_line(ax_main, t_cur);
c_zoom = create_cursor_line(ax_zoom, t_cur);

MRDS.axes(i, 1) = ax_main;
MRDS.axes(i, 2) = ax_zoom;
MRDS.axes_cursors(i, 1) = c_main;
MRDS.axes_cursors(i, 2) = c_zoom;
MRDS.legends(i) = gobjects(1, 1);
MRDS.main_lines{i} = gobjects(0);
MRDS.zoom_lines{i} = gobjects(0);


function disable_axes_chrome(ax)

try
    if exist('disableDefaultInteractivity', 'file') == 2 || ~isempty(which('disableDefaultInteractivity'))
        disableDefaultInteractivity(ax);
    end
catch
end
try
    ax.Toolbar = [];
catch
end


function h = create_cursor_line(ax, t_cur)

h = line('Parent', ax, ...
    'XData', [t_cur; t_cur], ...
    'YData', [0; 1], ...
    'Color', [0.8 0 0], ...
    'HandleVisibility', 'off', ...
    'HitTest', 'off');
try
    set(h, 'PickableParts', 'none');
catch
end


%----------------------------------------------------------------------------------------------
% Reposition existing axes rows in place (avoids clf / full rebuilds)
function update_subplot_positions()

global MRDS;

for i = 1:MRDS.n_subplots
    [rect_main, rect_zoom] = subplot_rects(i, MRDS.n_subplots);
    if isgraphics(MRDS.axes(i, 1))
        set(MRDS.axes(i, 1), 'Position', rect_main);
    end
    if isgraphics(MRDS.axes(i, 2))
        set(MRDS.axes(i, 2), 'Position', rect_zoom);
    end
end


%----------------------------------------------------------------------------------------------
% Create initial subplots cleanly
function clmcplot_create_subplots(reset_data)

global MRDS;

MRDS.t = (1:MRDS.rows)' / MRDS.freq;
if reset_data
    MRDS.cursor = 1;
    write_datapoint;
end
set(MRDS.tptr, 'String', sprintf('time=%8.4f  tick=%5d', safe_t_cur(), MRDS.cursor));

clf(MRDS.dptr);
MRDS.axes = gobjects(MRDS.n_subplots, 2);
MRDS.axes_cursors = gobjects(MRDS.n_subplots, 2);
MRDS.legends = gobjects(MRDS.n_subplots, 1);
MRDS.main_lines = cell(1, MRDS.n_subplots);
MRDS.zoom_lines = cell(1, MRDS.n_subplots);

if reset_data || ~isfield(MRDS, 'axes_data') || numel(MRDS.axes_data) ~= MRDS.n_subplots
    MRDS.axes_data = repmat(struct('values', [], 'names', {{}}), 1, MRDS.n_subplots);
end

for i = 1:MRDS.n_subplots
    create_axes_pair(i);
end
drawnow limitrate;


%----------------------------------------------------------------------------------------------
% Resolve variable names cleanly against current dataset and redraw subplots
function clmcplot_update_subplots()

global MRDS;

for i = 1:MRDS.n_subplots
    names = MRDS.axes_data(i).names;
    if isempty(names) || isempty(MRDS.varnames)
        MRDS.axes_data(i).values = [];
        MRDS.axes_data(i).names = {};
    else
        [found, loc] = ismember(names, MRDS.varnames);
        loc = loc(found);
        MRDS.axes_data(i).values = loc;
        MRDS.axes_data(i).names = MRDS.varnames(loc);
    end
end

MRDS.t = (1:MRDS.rows)' / MRDS.freq;
if MRDS.cursor > MRDS.rows || MRDS.cursor < 1
    MRDS.cursor = 1;
    write_datapoint;
    set(MRDS.tptr, 'String', sprintf('time=%8.4f  tick=%5d', safe_t_cur(), MRDS.cursor));
end

for i = 1:MRDS.n_subplots
    redraw_subplot(i);
end
drawnow limitrate;


%----------------------------------------------------------------------------------------------
% Compute zoom [x0, x1] and 1-based padded slice bounds [i0, i1]
function [x0, x1] = zoom_xlim()

global MRDS;

freq = max(MRDS.freq, eps);
half_span = max(1e-6, (max(1, MRDS.rows) / freq) / max(1, MRDS.zoom));
t_cur = safe_t_cur();
x0 = t_cur - half_span;
x1 = t_cur + half_span;


function xl = main_xlim()

global MRDS;

freq = max(MRDS.freq, eps);
hi = MRDS.rows / freq;
if isempty(hi) || ~isfinite(hi) || hi <= 0
    hi = 1;
end
xl = [0, hi];


function t_cur = safe_t_cur()

global MRDS;

if isempty(MRDS.t) || MRDS.cursor < 1 || MRDS.cursor > numel(MRDS.t)
    t_cur = 0;
else
    t_cur = MRDS.t(MRDS.cursor);
end


function elapsed = elapsed_time()

global MRDS;

if ~isfield(MRDS, 'timer') || isempty(MRDS.timer)
    MRDS.timer = tic;
end
elapsed = toc(MRDS.timer);


function [x0, x1, i0, i1] = zoom_window_slice()

global MRDS;

[x0, x1] = zoom_xlim();
if isempty(MRDS.data) || MRDS.rows < 1
    i0 = 1;
    i1 = 0;
    return;
end
i0 = max(1, floor(x0 * MRDS.freq));
i1 = min(MRDS.rows, ceil(x1 * MRDS.freq) + 1);
if i1 < i0
    i0 = 1;
    i1 = MRDS.rows;
end


function yl = compute_ylim(vals)

if isempty(vals)
    yl = [0, 1];
    return;
end
finite_vals = vals(isfinite(vals));
if isempty(finite_vals)
    yl = [0, 1];
    return;
end
y_lo = min(finite_vals);
y_hi = max(finite_vals);
if y_lo == y_hi
    if y_lo == 0
        pad = 1;
    else
        pad = max(1e-6, abs(y_lo) * 0.1);
    end
    yl = [y_lo - pad, y_hi + pad];
else
    pad = 0.05 * (y_hi - y_lo);
    yl = [y_lo - pad, y_hi + pad];
end


%----------------------------------------------------------------------------------------------
% Fast zoom update without synchronous YLim queries
function clmcplot_zoom()

update_zoom_axes(true);


%----------------------------------------------------------------------------------------------
% Handle variable list click / Add/Sub / Phase Plot / d/dt
function clmcplot_varlist()

global MRDS;

if isempty(MRDS.data) || isempty(MRDS.fmap)
    MRDS.flag = 0;
    return;
end

sel_pos = get_listbox_value(MRDS.lptr);
if sel_pos < 1 || sel_pos > numel(MRDS.fmap)
    return;
end
chosen_var = MRDS.fmap(sel_pos);

if MRDS.flag == 7  % Add/Sub step 1
    if elapsed_time() - MRDS.time <= 6
        MRDS.var1 = chosen_var;
        MRDS.flag = 8;
        return;
    end
    MRDS.time = elapsed_time();
    MRDS.flag = 1;
elseif MRDS.flag == 8  % Add/Sub step 2 (untimed)
    MRDS.var2 = chosen_var;
    MRDS.flag = 0;
    MRDS.time = elapsed_time();
    answer = questdlg('Add or Subtract?', 'Input', '+', '-', '-');
    if isempty(answer) || strcmp(answer, 'Cancel')
        return;
    end
    if strcmp(answer, '+')
        MRDS.data = [MRDS.data, MRDS.data(:, MRDS.var1) + MRDS.data(:, MRDS.var2)];
        dname = sprintf('%s+%s', MRDS.vars(MRDS.var1).name, MRDS.vars(MRDS.var2).name);
    else
        MRDS.data = [MRDS.data, MRDS.data(:, MRDS.var1) - MRDS.data(:, MRDS.var2)];
        dname = sprintf('%s-%s', MRDS.vars(MRDS.var1).name, MRDS.vars(MRDS.var2).name);
    end
    MRDS.cols = MRDS.cols + 1;
    dvar = struct('name', dname, 'unit', '-');
    MRDS.vars(end+1) = dvar;
    MRDS.varnames{end+1} = dname;
    clmcplot_filter_list;
elseif MRDS.flag == 4  % Phase Plot step 1
    if elapsed_time() - MRDS.time <= 6
        MRDS.var1 = chosen_var;
        MRDS.flag = 5;
        return;
    end
    MRDS.time = elapsed_time();
    MRDS.flag = 1;
elseif MRDS.flag == 5  % Phase Plot step 2 (untimed)
    MRDS.var2 = chosen_var;
    MRDS.flag = 0;
    MRDS.time = elapsed_time();
    v1 = MRDS.var1;
    v2 = MRDS.var2;
    pf = figure;
    pax = axes('Parent', pf);
    plot(pax, MRDS.data(:, v1), MRDS.data(:, v2));
    grid(pax, 'on');
    xl = sprintf('%s (%s)', MRDS.vars(v1).name, MRDS.vars(v1).unit);
    yl = sprintf('%s (%s)', MRDS.vars(v2).name, MRDS.vars(v2).unit);
    xlabel(pax, xl, 'FontSize', MRDS.fontsize, 'Interpreter', 'none');
    ylabel(pax, yl, 'FontSize', MRDS.fontsize, 'Interpreter', 'none');
elseif MRDS.flag == 6  % Numerical derivative d/dt
    if elapsed_time() - MRDS.time <= 6
        MRDS.flag = 0;
        prompt = {'Filter order:', 'Filter cutoff frequency:'};
        def = {'2', '0.2'};
        reply = inputdlg(prompt, 'Differentiation Filter Options', 1, def);
        if isempty(reply)
            return;
        end
        order = sscanf(strtrim(reply{1}), '%f', 1);
        cutoff = sscanf(strtrim(reply{2}), '%f', 1);
        if isempty(order) || isempty(cutoff) || ~isfinite(order) || ~isfinite(cutoff)
            warning('clmcplot:InvalidDiffInput', 'Filter order and cutoff must be numeric.');
            return;
        end
        col_data = MRDS.data(:, chosen_var);
        if numel(col_data) < 2
            dx = zeros(size(col_data));
        else
            d = diff(col_data);
            dx = [d(1); d] * MRDS.freq;
        end
        use_filter = (order > 0 && order == floor(order) && cutoff > 0 && cutoff < 1);
        if use_filter && numel(dx) > 3 * order
            try
                [b, a] = butter(order, cutoff);
                filt_x = filtfilt(b, a, dx);
            catch ME
                warning('clmcplot:FilterFallback', 'Butterworth filtering skipped: %s', ME.message);
                filt_x = dx;
            end
        else
            filt_x = dx;
        end
        MRDS.data = [MRDS.data, filt_x];
        MRDS.cols = MRDS.cols + 1;
        dname = sprintf('d%s/dt', MRDS.vars(chosen_var).name);
        dunit = sprintf('%s/s', MRDS.vars(chosen_var).unit);
        MRDS.vars(end+1) = struct('name', dname, 'unit', dunit);
        MRDS.varnames{end+1} = dname;
        clmcplot_filter_list;
        MRDS.time = elapsed_time();
    else
        MRDS.time = elapsed_time();
        MRDS.flag = 1;
    end
else
    MRDS.time = elapsed_time();
    MRDS.flag = 1;
end


%----------------------------------------------------------------------------------------------
% Handle mouse click inside CLMCPLOT-Data subplots
function clmcplot_cursor()

global MRDS;

clickedObj = get(MRDS.dptr, 'CurrentObject');
a = ancestor(clickedObj, 'axes');
if isempty(a)
    return;
end

[i, ~] = find(MRDS.axes == a, 1);
if isempty(i)
    return;
end

is_subplot_mode = (MRDS.flag == 1 || MRDS.flag == 2 || MRDS.flag == 3);
if is_subplot_mode && (elapsed_time() - MRDS.time < 5)
    mode = MRDS.flag;
    MRDS.flag = 0;
    MRDS.time = elapsed_time() - 6;

    if mode == 2 || (mode == 3 && numel(MRDS.axes_data(i).values) < 2)
        clear_subplot(i);
    elseif mode == 1
        if isempty(MRDS.data) || isempty(MRDS.fmap)
            return;
        end
        sel_pos = get_listbox_value(MRDS.lptr);
        if sel_pos < 1 || sel_pos > numel(MRDS.fmap)
            return;
        end
        v = MRDS.fmap(sel_pos);
        if ~ismember(v, MRDS.axes_data(i).values)
            append_trace_to_subplot(i, v);
        end
    elseif mode == 3
        pop_last_trace_from_subplot(i);
    end
    drawnow limitrate;
else
    MRDS.flag = 0;
    do_cursor(a);
end


%----------------------------------------------------------------------------------------------
% Fast incremental line append / pop / clear / redraw without axes() focus switching
function append_trace_to_subplot(i, v)

global MRDS;

MRDS.axes_data(i).values(end+1) = v;
MRDS.axes_data(i).names{end+1} = MRDS.varnames{v};
if isempty(MRDS.data) || MRDS.rows < 1
    return;
end

ax_main = MRDS.axes(i, 1);
ax_zoom = MRDS.axes(i, 2);
colors = get(ax_main, 'ColorOrder');
k = numel(MRDS.axes_data(i).values);
c = colors(mod(k - 1, size(colors, 1)) + 1, :);

[~, ~, i0, i1] = zoom_window_slice();
ln_main = line('Parent', ax_main, 'XData', MRDS.t, 'YData', MRDS.data(:, v), 'Color', c, 'HitTest', 'off');
ln_zoom = line('Parent', ax_zoom, 'XData', MRDS.t(i0:i1), 'YData', MRDS.data(i0:i1, v), 'Color', c, 'HitTest', 'off');

MRDS.main_lines{i}(end+1) = ln_main;
MRDS.zoom_lines{i}(end+1) = ln_zoom;

vals = MRDS.axes_data(i).values;
yl_main = compute_ylim(MRDS.data(:, vals));
yl_zoom = compute_ylim(MRDS.data(i0:i1, vals));
t_cur = safe_t_cur();

set(ax_main, 'XLim', main_xlim(), 'YLim', yl_main);
set(MRDS.axes_cursors(i, 1), 'XData', [t_cur; t_cur], 'YData', yl_main(:));
set(ax_zoom, 'YLim', yl_zoom);
set(MRDS.axes_cursors(i, 2), 'XData', [t_cur; t_cur], 'YData', yl_zoom(:));

update_subplot_legend(i);


function pop_last_trace_from_subplot(i)

global MRDS;

if numel(MRDS.axes_data(i).values) <= 1
    clear_subplot(i);
    return;
end

MRDS.axes_data(i).values(end) = [];
MRDS.axes_data(i).names(end) = [];

if ~isempty(MRDS.main_lines{i})
    if isgraphics(MRDS.main_lines{i}(end))
        delete(MRDS.main_lines{i}(end));
    end
    MRDS.main_lines{i}(end) = [];
end
if ~isempty(MRDS.zoom_lines{i})
    if isgraphics(MRDS.zoom_lines{i}(end))
        delete(MRDS.zoom_lines{i}(end));
    end
    MRDS.zoom_lines{i}(end) = [];
end

if isempty(MRDS.data) || MRDS.rows < 1
    return;
end

vals = MRDS.axes_data(i).values;
[~, ~, i0, i1] = zoom_window_slice();
yl_main = compute_ylim(MRDS.data(:, vals));
yl_zoom = compute_ylim(MRDS.data(i0:i1, vals));

set(MRDS.axes(i, 1), 'YLim', yl_main);
set(MRDS.axes_cursors(i, 1), 'YData', yl_main(:));
set(MRDS.axes(i, 2), 'YLim', yl_zoom);
set(MRDS.axes_cursors(i, 2), 'YData', yl_zoom(:));

update_subplot_legend(i);


function clear_subplot(i)

global MRDS;

MRDS.axes_data(i).values = [];
MRDS.axes_data(i).names = {};
delete_line_handles(MRDS.main_lines{i});
delete_line_handles(MRDS.zoom_lines{i});
MRDS.main_lines{i} = gobjects(0);
MRDS.zoom_lines{i} = gobjects(0);

if isgraphics(MRDS.legends(i))
    set(MRDS.legends(i), 'Visible', 'off');
end

t_cur = safe_t_cur();
[x0, x1] = zoom_xlim();
set(MRDS.axes(i, 1), 'XLim', main_xlim(), 'YLim', [0, 1]);
set(MRDS.axes_cursors(i, 1), 'XData', [t_cur; t_cur], 'YData', [0; 1]);
set(MRDS.axes(i, 2), 'XLim', [x0, x1], 'YLim', [0, 1]);
set(MRDS.axes_cursors(i, 2), 'XData', [t_cur; t_cur], 'YData', [0; 1]);


function delete_line_handles(handles)

if ~isempty(handles)
    valid = handles(isgraphics(handles));
    if ~isempty(valid)
        delete(valid);
    end
end


function redraw_subplot(i)

global MRDS;

delete_line_handles(MRDS.main_lines{i});
delete_line_handles(MRDS.zoom_lines{i});
MRDS.main_lines{i} = gobjects(0);
MRDS.zoom_lines{i} = gobjects(0);

vals = MRDS.axes_data(i).values;
if isempty(vals) || isempty(MRDS.data) || MRDS.rows < 1
    if isgraphics(MRDS.legends(i))
        set(MRDS.legends(i), 'Visible', 'off');
    end
    t_cur = safe_t_cur();
    [x0, x1] = zoom_xlim();
    set(MRDS.axes(i, 1), 'XLim', main_xlim(), 'YLim', [0, 1]);
    set(MRDS.axes_cursors(i, 1), 'XData', [t_cur; t_cur], 'YData', [0; 1]);
    set(MRDS.axes(i, 2), 'XLim', [x0, x1], 'YLim', [0, 1]);
    set(MRDS.axes_cursors(i, 2), 'XData', [t_cur; t_cur], 'YData', [0; 1]);
    return;
end

ax_main = MRDS.axes(i, 1);
ax_zoom = MRDS.axes(i, 2);
colors = get(ax_main, 'ColorOrder');
n_curves = numel(vals);
m_handles = gobjects(1, n_curves);
z_handles = gobjects(1, n_curves);
[x0, x1, i0, i1] = zoom_window_slice();
t_slice = MRDS.t(i0:i1);

for k = 1:n_curves
    v = vals(k);
    c = colors(mod(k - 1, size(colors, 1)) + 1, :);
    m_handles(k) = line('Parent', ax_main, 'XData', MRDS.t, 'YData', MRDS.data(:, v), ...
        'Color', c, 'HitTest', 'off');
    z_handles(k) = line('Parent', ax_zoom, 'XData', t_slice, 'YData', MRDS.data(i0:i1, v), ...
        'Color', c, 'HitTest', 'off');
end

MRDS.main_lines{i} = m_handles;
MRDS.zoom_lines{i} = z_handles;

yl_main = compute_ylim(MRDS.data(:, vals));
yl_zoom = compute_ylim(MRDS.data(i0:i1, vals));
t_cur = safe_t_cur();

set(ax_main, 'XLim', main_xlim(), 'YLim', yl_main);
set(MRDS.axes_cursors(i, 1), 'XData', [t_cur; t_cur], 'YData', yl_main(:));
set(ax_zoom, 'XLim', [x0, x1], 'YLim', yl_zoom);
set(MRDS.axes_cursors(i, 2), 'XData', [t_cur; t_cur], 'YData', yl_zoom(:));

update_subplot_legend(i);


function update_subplot_legend(i)

global MRDS;

if isempty(MRDS.axes_data(i).values) || isempty(MRDS.main_lines{i}) || strcmp(MRDS.legend_pos, 'off')
    if isgraphics(MRDS.legends(i))
        set(MRDS.legends(i), 'Visible', 'off');
    end
    return;
end

ax_main = MRDS.axes(i, 1);
lg = legend(ax_main, MRDS.main_lines{i}, MRDS.axes_data(i).names, ...
    'Location', MRDS.legend_pos, 'Interpreter', 'none');
try
    set(lg, 'AutoUpdate', 'off');
catch
end
set(lg, 'Visible', 'on', 'HitTest', 'off');
MRDS.legends(i) = lg;


%----------------------------------------------------------------------------------------------
% Cursor movement and keyboard stepping
function do_cursor(ax)

global MRDS;

if isempty(MRDS.data) || MRDS.rows < 1
    return;
end

p = get(ax, 'CurrentPoint');
n = round(p(1, 1) * MRDS.freq);
n = min(max(1, n), MRDS.rows);
if n == MRDS.cursor
    return;
end

MRDS.cursor = n;
write_datapoint;
update_after_cursor_move;


function clear_all()

global MRDS;

MRDS.flag = 0;
for j = 1:MRDS.n_subplots
    clear_subplot(j);
end
if ~isempty(MRDS.data) && MRDS.rows >= 1
    MRDS.cursor = 1;
    write_datapoint;
    update_after_cursor_move;
else
    drawnow limitrate;
end


function key_press(evt)

global MRDS;

if isempty(MRDS.data) || MRDS.rows < 1
    return;
end

if ~isempty(evt) && isprop(evt, 'Character')
    c = evt.Character;
else
    c = get(MRDS.dptr, 'CurrentCharacter');
end

if strcmp(c, 'f') && MRDS.cursor < MRDS.rows
    MRDS.cursor = MRDS.cursor + 1;
    write_datapoint;
elseif strcmp(c, 'b') && MRDS.cursor > 1
    MRDS.cursor = MRDS.cursor - 1;
    write_datapoint;
else
    return;
end

update_after_cursor_move;


function update_zoom_axes(do_draw)

global MRDS;

[x0, x1, i0, i1] = zoom_window_slice();
t_cur = safe_t_cur();
has_slice = ~isempty(MRDS.data) && (i1 >= i0);
if has_slice
    t_slice = MRDS.t(i0:i1);
end

for j = 1:MRDS.n_subplots
    set(MRDS.axes_cursors(j, 1), 'XData', [t_cur; t_cur]);
    ax_zoom = MRDS.axes(j, 2);
    vals = MRDS.axes_data(j).values;
    if has_slice && ~isempty(vals) && numel(MRDS.zoom_lines{j}) == numel(vals)
        z_handles = MRDS.zoom_lines{j};
        for k = 1:numel(vals)
            set(z_handles(k), 'XData', t_slice, 'YData', MRDS.data(i0:i1, vals(k)));
        end
        yl = compute_ylim(MRDS.data(i0:i1, vals));
    else
        yl = [0, 1];
    end
    set(ax_zoom, 'XLim', [x0, x1], 'YLim', yl);
    set(MRDS.axes_cursors(j, 2), 'XData', [t_cur; t_cur], 'YData', yl(:));
end

if do_draw
    drawnow limitrate;
end


function update_after_cursor_move()

global MRDS;

set(MRDS.tptr, 'String', sprintf('time=%8.4f  tick=%5d', safe_t_cur(), MRDS.cursor));
update_zoom_axes(false);
refresh_variable_values(true);
drawnow limitrate;


%----------------------------------------------------------------------------------------------
% Incremental subplot add/delete (reposition existing axes in place)
function add_subplot(num)

global MRDS;

if num <= 0
    return;
end
resize_subplots(MRDS.n_subplots + num);
update_after_cursor_move;


function delete_subplot(num)

global MRDS;

if num <= 0
    return;
end
target_n = max(1, MRDS.n_subplots - num);
if target_n == MRDS.n_subplots
    return;
end
resize_subplots(target_n);
update_after_cursor_move;


function resize_subplots(target_n)

global MRDS;

old_n = MRDS.n_subplots;
if target_n == old_n
    return;
end

if target_n > old_n
    MRDS.n_subplots = target_n;
    MRDS.axes(old_n+1:target_n, 1:2) = gobjects(target_n - old_n, 2);
    MRDS.axes_cursors(old_n+1:target_n, 1:2) = gobjects(target_n - old_n, 2);
    MRDS.legends(old_n+1:target_n, 1) = gobjects(target_n - old_n, 1);
    for k = old_n+1:target_n
        MRDS.axes_data(k) = struct('values', [], 'names', {{}});
        MRDS.main_lines{k} = gobjects(0);
        MRDS.zoom_lines{k} = gobjects(0);
    end
    update_subplot_positions();
    for k = old_n+1:target_n
        create_axes_pair(k);
    end
else
    for k = target_n+1:old_n
        if isgraphics(MRDS.legends(k))
            delete(MRDS.legends(k));
        end
        if isgraphics(MRDS.axes(k, 1))
            delete(MRDS.axes(k, 1));
        end
        if isgraphics(MRDS.axes(k, 2))
            delete(MRDS.axes(k, 2));
        end
    end
    MRDS.n_subplots = target_n;
    MRDS.axes = MRDS.axes(1:target_n, :);
    MRDS.axes_cursors = MRDS.axes_cursors(1:target_n, :);
    MRDS.legends = MRDS.legends(1:target_n, 1);
    MRDS.axes_data = MRDS.axes_data(1:target_n);
    MRDS.main_lines = MRDS.main_lines(1:target_n);
    MRDS.zoom_lines = MRDS.zoom_lines(1:target_n);
    update_subplot_positions();
end


%----------------------------------------------------------------------------------------------
% Views save / load / apply / delete
function save_view()

global MRDS;

prompt = {'View Name:'};
def = {sprintf('View_%d', max(1, numel(MRDS.views) - 1))};
reply = inputdlg(prompt, 'Input', 1, def);
if isempty(reply)
    return;
end

clear temp;
temp.name = reply{1};
temp.n_subplots = MRDS.n_subplots;
for i = 1:MRDS.n_subplots
    temp.axes_data(i) = MRDS.axes_data(i);
end

if isempty(MRDS.views)
    MRDS.views = temp;
else
    MRDS.views(end+1) = temp;
end

rebuild_view_list(1);
views = MRDS.views;
save('.clmcplot', 'views');


function rebuild_view_list(value)

global MRDS;

n_views = numel(MRDS.views);
list = cell(1, n_views);
for i = 1:n_views
    list{i} = MRDS.views(i).name;
end
set_listbox_items(MRDS.vptr, list, value, false);


function clmcplot_viewlist()

global MRDS;

if MRDS.flag == 100
    if elapsed_time() - MRDS.time <= 6
        listitem = get_listbox_value(MRDS.vptr);
        MRDS.flag = 0;
        if listitem <= 2
            disp('The "current" and "last" view cannot be deleted');
            set_listbox_value(MRDS.vptr, 1);
            return;
        end
        MRDS.views(listitem) = [];
        rebuild_view_list(1);
        views = MRDS.views;
        save('.clmcplot', 'views');
        return;
    end
    MRDS.flag = 0;
end

listitem = get_listbox_value(MRDS.vptr);
if listitem <= 1 || listitem > numel(MRDS.views)
    return;
end

if listitem > 2 && numel(MRDS.views) >= 2
    MRDS.views(2).n_subplots = MRDS.n_subplots;
    MRDS.views(2).axes_data = MRDS.axes_data;
end

target_n = max(1, MRDS.views(listitem).n_subplots);
resize_subplots(target_n);
MRDS.axes_data = normalize_axes_data(MRDS.views(listitem).axes_data, target_n);
clmcplot_update_subplots;
set_listbox_value(MRDS.vptr, 1);


function out = normalize_axes_data(ad, target_n)

out = repmat(struct('values', [], 'names', {{}}), 1, target_n);
if isempty(ad)
    return;
end
n_copy = min(target_n, numel(ad));
for i = 1:n_copy
    if isfield(ad(i), 'values')
        out(i).values = ad(i).values;
    end
    if isfield(ad(i), 'names') && ~isempty(ad(i).names)
        out(i).names = cellstr(ad(i).names);
    end
end


function views = default_views()

global MRDS;

temp.name = 'current';
temp.n_subplots = MRDS.n_subplots;
for i = 1:MRDS.n_subplots
    temp.axes_data(i).values = [];
    temp.axes_data(i).names = {};
end
temp(2) = temp;
temp(2).name = 'last';
views = temp;


%----------------------------------------------------------------------------------------------
% Fast legend toggle (updates only legends without re-plotting data traces)
function clmcplot_toggle_legend()

global MRDS;

if strcmp(MRDS.legend_pos, 'NorthEast')
    MRDS.legend_pos = 'NorthWest';
elseif strcmp(MRDS.legend_pos, 'NorthWest')
    MRDS.legend_pos = 'off';
else
    MRDS.legend_pos = 'NorthEast';
end

if strcmp(MRDS.legend_pos, 'off')
    for i = 1:MRDS.n_subplots
        if isgraphics(MRDS.legends(i))
            set(MRDS.legends(i), 'Visible', 'off');
        end
    end
else
    for i = 1:MRDS.n_subplots
        if ~isempty(MRDS.axes_data(i).values) && ~isempty(MRDS.main_lines{i})
            if isgraphics(MRDS.legends(i))
                set(MRDS.legends(i), 'Location', MRDS.legend_pos, 'Visible', 'on');
            else
                update_subplot_legend(i);
            end
        end
    end
end
drawnow limitrate;


%----------------------------------------------------------------------------------------------
% Variable filtering and fast cellstr value formatting
function clmcplot_filter_list()

global MRDS;

vfilter = get(MRDS.fptr, 'String');
if isempty(MRDS.vars)
    MRDS.varnames = {};
    MRDS.fmap = [];
    MRDS.row_labels = {};
    set_listbox_items(MRDS.lptr, {}, 1, false);
    return;
end

n_cols = MRDS.cols;
MRDS.varnames = {MRDS.vars(1:n_cols).name};
fmap = zeros(1, n_cols);
labels = cell(n_cols, 1);
count = 0;

for i = 1:n_cols
    label = sprintf('%s [%s]', MRDS.vars(i).name, MRDS.vars(i).unit);
    if isempty(vfilter) || ~isempty(strfind(label, vfilter)) %#ok<STREMP>
        count = count + 1;
        fmap(count) = i;
        labels{count} = label;
    end
end

MRDS.fmap = fmap(1:count);
MRDS.row_labels = labels(1:count);

refresh_variable_values(false);
if ~isempty(MRDS.data) && MRDS.rows >= 1
    set(MRDS.tptr, 'String', sprintf('time=%8.4f  tick=%5d', safe_t_cur(), MRDS.cursor));
end


function refresh_variable_values(preserve_selection)

global MRDS;

if isempty(MRDS.data) || MRDS.rows < 1 || isempty(MRDS.fmap)
    set_listbox_items(MRDS.lptr, {}, 1, false);
    return;
end

vals = MRDS.data(MRDS.cursor, MRDS.fmap);
labels = MRDS.row_labels;
n_vis = numel(MRDS.fmap);
entries = cell(n_vis, 1);
for k = 1:n_vis
    entries{k} = sprintf('%25s= % .4g', labels{k}, vals(k));
end

set_listbox_items(MRDS.lptr, entries, 1, preserve_selection);
