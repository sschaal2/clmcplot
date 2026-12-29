function [D, vars, freq] = clmcplot_convert(fname)
% [D,vars,freq] = clmcplot_convert(fname)
%
% Converts a CLMCPLOT (or $BEGIN_HEADER BDIPLOT) binary file into a MATLAB
% matrix and a struct array of variable names and units. If fname is
% omitted or empty, a file dialog prompts for the file.
%
% fname (i): input file name (optional)
% D     (o): data matrix (rows x cols)
% vars  (o): struct array containing variable names (.name) and units (.unit)
% freq  (o): sampling frequency (Hz)

% Stefan Schaal, March 2006

D = [];
vars = struct('name', {}, 'unit', {});
freq = 0;

if nargin < 1 || isempty(fname)
    [file, pathname] = uigetfile({'*', 'All Files'}, 'Select Data File');
    if isequal(file, 0)
        return;
    end
    fname = fullfile(pathname, file);
end

fid = fopen(fname, 'r', 'ieee-be');
if fid == -1
    error('clmcplot_convert:OpenFailed', 'Could not open file: %s', fname);
end
cleanup = onCleanup(@() fclose(fid));

% Check for BDIPLOT vs classic CLMCPLOT header format.
first_token = fscanf(fid, '%s', 1);
frewind(fid);
if strcmp(first_token, '$BEGIN_HEADER')
    cols = 0;
    while true
        token = fscanf(fid, '%s', 1);
        if isempty(token)
            error('clmcplot_convert:InvalidHeader', 'Unexpected EOF in BDIPLOT header: %s', fname);
        end
        if strcmp(token, '$DT')
            dt = fscanf(fid, '%f', 1);
            freq = 1 / dt;
        elseif strcmp(token, '$NVAR')
            cols = fscanf(fid, '%d', 1);
        elseif strcmp(token, '$VAR')
            vars(end+1).name = fscanf(fid, '%s', 1); %#ok<AGROW>
            vars(end).unit = '-';
        elseif strcmp(token, '$OUT')
            fscanf(fid, '%d', 1);
        elseif strcmp(token, '$END_HEADER')
            break;
        end
    end
    % Consume remainder of the $END_HEADER line (\n, \r\n, or trailing spaces).
    fgetl(fid);
else
    specs = fscanf(fid, '%d %d %d %f', 4);  % [dummy, cols, rows, freq]
    if numel(specs) < 4 || specs(2) <= 0
        error('clmcplot_convert:InvalidHeader', 'Invalid CLMCPLOT header in %s', fname);
    end
    cols = specs(2);
    freq = specs(4);
    vars = repmat(struct('name', '', 'unit', ''), 1, cols);
    for i = 1:cols
        vars(i).name = fscanf(fid, '%s', 1);
        vars(i).unit = fscanf(fid, '%s', 1);
    end
    % Consume trailing header padding and newline ('  \n', '\n', '\r\n') safely.
    fgetl(fid);
end

if cols <= 0
    return;
end

raw = fread(fid, [cols, inf], 'float32');
D = raw';
