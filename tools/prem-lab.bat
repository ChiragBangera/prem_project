@echo off
rem Prem Lab launcher for Windows: double-click it (or the shortcut that tools\make-windows-shortcut.ps1 puts on your Desktop) to start the app
rem and open it in your browser. The app runs in this window: press Ctrl+C or close the window to stop it. If Prem Lab is already running, this
rem only opens it. When another program has the port, the app moves to the next free one by itself.
rem
rem   PREM_PORT=8011   the port to start from (default 8010)        PREM_NO_OPEN=1   do not open a browser
rem   anything after the file name goes to "prem serve", for example:  tools\prem-lab.bat --demo
rem   PREM_NO_UPDATE=1 does not look for an update first

rem PREM_LAUNCHER_UPDATED is set when this launcher restarts itself after an update (below). One line, so it is read before it is cleared:
rem cleared for good, kept for this run only, so it never outlives this run
set "PREM_LAUNCHER_UPDATED=" & setlocal & set "PREM_JUST_UPDATED=%PREM_LAUNCHER_UPDATED%"
title Prem Lab
cd /d "%~dp0.."
if not exist "pyproject.toml" (
  echo This launcher has to stay inside the Prem Lab folder ^(as tools\prem-lab.bat^).
  pause
  exit /b 1
)

if not defined PREM_PORT set "PREM_PORT=8010"
set "URL=http://127.0.0.1:%PREM_PORT%/"

rem already running on this port? then just open it. What answers has to say it is well: other programs answer every address with a page
set "RUNNING="
curl.exe -s --max-time 2 "%URL%api/health" 2>NUL | findstr /r "status.:.ok.*version" >NUL && set "RUNNING=1"
if defined RUNNING (
  echo Prem Lab is already running at %URL%
  if not defined PREM_NO_OPEN start "" "%URL%"
  exit /b 0
)

rem bring the project up to date first (tools\prem-update.ps1 says when it does not). This is one block on purpose: cmd reads a .bat file
rem line by line while it runs, so once the update may have replaced this file nothing more is read from it, and the launcher starts afresh
if not defined PREM_JUST_UPDATED if not defined PREM_NO_UPDATE if exist ".git" (
  powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0prem-update.ps1"
  if errorlevel 10 (
    endlocal & set "PREM_LAUNCHER_UPDATED=1" & "%~f0" %*
  )
)

rem WhoScored is read with a few extra packages (results, line-ups, passes, defending: everything but xG). Get them once, so that the app has a
rem second source when Understat is down. Without them it still starts, so a failure here only says so. PREM_NO_EVENTS=1 leaves them out
set "WANT_EVENTS=1"
if defined PREM_NO_EVENTS set "WANT_EVENTS="
if defined PREM_DEMO set "WANT_EVENTS="
if /i "%~1"=="--demo" set "WANT_EVENTS="
if exist ".venv\Lib\site-packages\soccerdata" set "WANT_EVENTS="
if defined WANT_EVENTS call :events_packages

rem what to run: the project's own environment first (made by "uv sync" or "py -3.14 -m venv .venv"), then uv, then a prem on the PATH
set "PREM="
if exist ".venv\Scripts\prem.exe" set "PREM=.venv\Scripts\prem.exe"
if not defined PREM where uv >NUL 2>&1 && set "PREM=uv run prem"
if not defined PREM where prem >NUL 2>&1 && set "PREM=prem"
if not defined PREM (
  echo Prem Lab is not installed yet. In this folder, run:  uv sync --extra events
  echo ^(or, without uv:  py -3.14 -m venv .venv  and then  .venv\Scripts\python -m pip install -e ".[events]"^)
  pause
  exit /b 1
)

set "OPEN="
if defined PREM_NO_OPEN set "OPEN=--no-open"
echo Starting Prem Lab  ^(press Ctrl+C or close this window to stop it^)
echo.
%PREM% serve --port %PREM_PORT% %OPEN% %*
rem 10: it runs already, on another port, and that one was opened
if "%ERRORLEVEL%"=="10" exit /b 0
echo.
echo Prem Lab has stopped.
pause
exit /b

:events_packages
set "GET="
if exist ".venv\Scripts\pip.exe" set "GET=pip"
if not defined GET where uv >NUL 2>&1 && set "GET=uv"
if not defined GET exit /b 0
rem pip has no version of them for Python 3.15 or newer (uv installs them there all the same): say what to do instead of failing at every start
set "TOO_NEW="
if "%GET%"=="pip" .venv\Scripts\python.exe -c "import sys; sys.exit(sys.version_info < (3, 15))" && set "TOO_NEW=1"
if defined TOO_NEW (
  echo WhoScored is not available: with pip, the packages that read it need Python 3.11 to 3.14, and this copy runs on a newer one.
  echo Prem Lab starts without it. To get it, install Python 3.14 from python.org, delete the .venv folder in this folder
  echo ^(your data is not in it^), and run these two commands here:
  echo   py -3.14 -m venv .venv
  echo   .venv\Scripts\python -m pip install -e ".[events]"
  echo.
  exit /b 0
)
rem "python -m pip", not pip.exe: one of the packages asks for a newer pip, and on Windows pip.exe cannot replace itself while it runs
echo Getting the packages that read WhoScored ^(once, about a minute^) ...
if "%GET%"=="uv" (uv sync --inexact --extra events --quiet) else (.venv\Scripts\python.exe -m pip install --quiet -e ".[events]")
if errorlevel 1 echo That did not work, so WhoScored is not available for now. The next start tries again.
echo.
exit /b 0
