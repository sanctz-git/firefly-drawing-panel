@echo off
setlocal DisableDelayedExpansion
chcp 65001 >nul
pushd "%~dp0" || exit /b 1
if /i "%CD:~0,2%"=="C:" (
  echo Please move this folder to a non-system data drive.
  pause
  exit /b 1
)
set "TEMP=%CD%\tmp"
set "TMP=%TEMP%"
if not exist "tmp" mkdir "tmp"
"python_embeded\python.exe" -I -B -X utf8 "launch.py"
set "rc=%errorlevel%"
if not "%rc%"=="0" pause
popd
exit /b %rc%
