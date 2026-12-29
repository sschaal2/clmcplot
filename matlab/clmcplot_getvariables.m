function varargout = clmcplot_getvariables(D, vars, var_names)
% clmcplot_getvariables(D, vars, var_names)
%
% Extracts columns from matrix D (returned by clmcplot_convert) matching
% variable names in cell array var_names.
%
% D         (i): rows x cols data matrix returned by clmcplot_convert
% vars      (i): struct array of .name and .unit metadata
% var_names (i): cell array (or string array) of variable names to extract
% varargout (o): single matrix if nargout <= 1, or one vector per variable

% Ludovic Righetti, March 2011

if isstring(var_names)
    var_names = cellstr(var_names);
end

names = {vars.name};
n_vars = numel(var_names);

if nargout <= 1
    out = zeros(size(D, 1), n_vars, 'like', D);
    for i = 1:n_vars
        mask = strcmp(names, var_names{i});
        idx = find(mask, 1);
        if isempty(idx)
            error('clmcplot_getvariables:UnknownVariable', ...
                'Variable "%s" not found.', var_names{i});
        end
        out(:, i) = D(:, idx);
    end
    varargout{1} = out;
    return;
end

if n_vars ~= nargout
    error('clmcplot_getvariables:OutputMismatch', ...
        'Number of requested variables (%d) must match outputs (%d).', n_vars, nargout);
end

varargout = cell(1, nargout);
for i = 1:nargout
    idx = find(strcmp(names, var_names{i}), 1);
    if isempty(idx)
        error('clmcplot_getvariables:UnknownVariable', ...
            'Variable "%s" not found.', var_names{i});
    end
    varargout{i} = D(:, idx);
end
