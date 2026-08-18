@echo off
setlocal
powershell.exe -NoProfile -File "%~dp0kim-os.ps1" %*
exit /b %ERRORLEVEL%
