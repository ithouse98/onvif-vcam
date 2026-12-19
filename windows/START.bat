@echo off
setlocal
call "%~dp0_env.cmd"
rem Runs in the background (no console window). Log: vcam.log  - Stop: STOP.bat or the panel's power button.
rem No arguments: cameras from config.json (first run: one per video in "videos").
rem "START.bat silent": same, without opening the browser (used by autostart).
rem Other arguments go straight to vcam; use START-DEBUG.bat to see console output.
set "OPEN=--open"
if /i "%~1"=="silent" (set "OPEN=") else if not "%~1"=="" goto custom
if defined OPEN call "%ROOT%TRAY.bat"
rem Installed as a service (SERVICE-INSTALL.bat)? Then start the service instead.
sc query ONVIF-VCam >nul 2>&1 && (
    "%PY%" -m vcam.winservice start vcam >nul 2>&1
    if defined OPEN start "" "%ROOT%PANEL.url"
    exit /b 0
)
if exist "%ROOT%config.json" (
    start "" "%PYW%" -m vcam -c "%ROOT%config.json" --log-file "%ROOT%vcam.log" %OPEN%
) else (
    start "" "%PYW%" -m vcam "%ROOT%videos" --mjpeg -c "%ROOT%config.json" --log-file "%ROOT%vcam.log" %OPEN%
)
exit /b 0
:custom
start "" "%PYW%" -m vcam %* --log-file "%ROOT%vcam.log"
