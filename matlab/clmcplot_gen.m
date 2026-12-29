function clmcplot_gen(data, vars, freq, fname)
% clmcplot_gen(data,vars,freq,fname)
%
% Writes a data matrix into a classic big-endian CLMCPLOT binary file.
%
% data  (i): rows x cols data matrix to write
% vars  (i): struct array with .name and .unit for each column
% freq  (i): sampling frequency of the data (Hz)
% fname (i): output filename (optional; opens dialog if omitted)

% Stefan Schaal, March 2006

if nargin < 4 || isempty(fname)
    [file, pathname] = uiputfile({'*', 'All Files'}, 'Save under which filename?', 'd00000');
    if isequal(file, 0)
        return;
    end
    fname = fullfile(pathname, file);
end

[rows, cols] = size(data);
if numel(vars) ~= cols
    error('clmcplot_gen:DimensionMismatch', ...
        'Number of vars (%d) must match columns of data (%d).', numel(vars), cols);
end

fid = fopen(fname, 'w', 'ieee-be');
if fid == -1
    error('clmcplot_gen:OpenFailed', 'Could not open %s for writing.', fname);
end
cleanup = onCleanup(@() fclose(fid));

% Terminate header line with newline for compatibility with all readers.
fprintf(fid, '%d %d %d %g\n', cols * rows, cols, rows, freq);

for i = 1:cols
    fprintf(fid, '%s  %s  ', vars(i).name, vars(i).unit);
end
fprintf(fid, '\n');

fwrite(fid, data', 'float32');
