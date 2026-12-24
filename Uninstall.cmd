@echo off
setlocal
powershell.exe -NoLogo -NoProfile -ExecutionPolicy RemoteSigned -File "%~dp0scripts\install.ps1" -Uninstall %*
set "ret=%errorlevel%"
if not "%ret%"=="0" echo XCTOOL setup failed. See message above.
pause
exit /b %ret%
