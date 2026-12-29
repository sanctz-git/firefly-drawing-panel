@echo off
setlocal
title Firefly Drawing Panel
cd /d "%~dp0" || exit /b 1
set "EMBED=G:\ComfyUI\ComfyUI_windows_portable\python_embeded\python.exe"
if exist "%EMBED%" goto portable
py -3 -I -B -S -c "import sys; sys.exit(sys.version_info < (3,9))" >nul 2>&1
if not errorlevel 1 goto launcher
python -I -B -S -c "import sys; sys.exit(sys.version_info < (3,9))" >nul 2>&1
if not errorlevel 1 goto normal
echo Python 3.9+ not found. Check the G: drive and ComfyUI portable folder.
pause
exit /b 1
:portable
"%EMBED%" -I -B -S "%~dp0panel.py"
goto done
:launcher
py -3 -I -B -S "%~dp0panel.py"
goto done
:normal
python -I -B -S "%~dp0panel.py"
:done
if errorlevel 1 pause
endlocal
