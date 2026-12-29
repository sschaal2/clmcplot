% CLMCPLOT is a MATLAB tool to display data traces in space and time.
% Just type 'clmcplot' to start the program, and use the buttons and lists
% to inspect channels, zoom windows, views, derivatives, and phase plots.

% Copyright 2008 Stefan Schaal
% Computational Learning and Motor Control Laboratory
% University of Southern California
% December 1997-2008
function clmcplot(screensize)

global MRDS;

% Check whether both CLMCPLOT windows already exist.
if isstruct(MRDS) && isfield(MRDS, 'cptr') && isfield(MRDS, 'dptr') && ...
        isgraphics(MRDS.cptr) && isgraphics(MRDS.dptr)
    figure(MRDS.cptr);
    figure(MRDS.dptr);
    disp('CLMCPLOT is already running!');
    return;
end

MRDS = [];

if nargin < 1
    screensize = [];
end

MRDS.screensize = screensize;

tic;
clmcplot_functions('init');
