@echo off
rem KIM / CADCAM AGENTIC OS - Command Center launcher.
rem Dubbelklicka pa denna fil for att oppna KIM OS.
setlocal
set "REPO=%~dp0"
set "PYTHONPATH=%REPO%src;%PYTHONPATH%"
set "PYTHONUTF8=1"

where pythonw >nul 2>nul
if %errorlevel%==0 (
    start "KIM OS" pythonw -m kim_os.gui
    exit /b 0
)
where python >nul 2>nul
if %errorlevel%==0 (
    start "KIM OS" /min python -m kim_os.gui
    exit /b 0
)
echo KIM OS kraver Python 3.10 eller senare med PySide6 installerat.
echo Installera Python fran python.org och kor: pip install PySide6
pause
exit /b 1
