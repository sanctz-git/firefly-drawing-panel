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
if exist "python_embeded\python.exe" (
    "python_embeded\python.exe" -I -B -X utf8 "launch.py"
) else (
    "%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File "reuse.ps1"
)
set "rc=%errorlevel%"
if not "%rc%"=="0" pause
popd
exit /b %rc%
