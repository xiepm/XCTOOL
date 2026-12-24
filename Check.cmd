@echo off
setlocal
powershell.exe -NoLogo -NoProfile -ExecutionPolicy RemoteSigned -File "%~dp0scripts\check_package.ps1"
set "ret=%errorlevel%"
if not "%ret%"=="0" echo XCTOOL verification failed. See message above.
if /I not "%~1"=="-NoPause" pause
exit /b %ret%
