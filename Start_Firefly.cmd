@echo off
setlocal DisableDelayedExpansion
title Firefly Drawing Panel 1.1.0
cd /d "%~dp0" || exit /b 1
set "NoDefaultCurrentDirectoryInExePath=1"
set "PYLAUNCHER_ALLOW_INSTALL="
set "PYTHON_MANAGER_AUTOMATIC_INSTALL=false"
set "EMBED="
if defined FIREFLY_PYTHON goto custom

rem Prefer a sibling portable distribution, then conventional local locations.
for %%R in (".." "..\ComfyUI_windows_portable" "..\..\ComfyUI_windows_portable" "%~d0\ComfyUI\ComfyUI_windows_portable" "%~d0\ComfyUI_windows_portable" "G:\ComfyUI\ComfyUI_windows_portable" "G:\ComfyUI_windows_portable") do (
    if exist "%%~fR\ComfyUI\main.py" if exist "%%~fR\ComfyUI\folder_paths.py" (
        for %%P in (python_embeded python_embedded) do if exist "%%~fR\%%P\python.exe" (
            set "EMBED=%%~fR\%%P\python.exe"
            call :probe
            if not errorlevel 1 goto portable
        )
    )
)
py -3 -I -B -S -c "import sys; sys.exit(sys.version_info < (3,9))" >nul 2>&1
if not errorlevel 1 goto launcher
python -I -B -S -c "import sys; sys.exit(sys.version_info < (3,9))" >nul 2>&1
if not errorlevel 1 goto normal
goto missing

:custom
rem Only the user's environment may override the interpreter, never web or JSON data.
setlocal EnableDelayedExpansion
set "EMBED=!FIREFLY_PYTHON:/=\!"
if /i not "!EMBED:~-11!"=="\python.exe" goto missing
if not "!EMBED:~1,2!"==":\" goto missing
if not exist "!EMBED!" goto missing
"!EMBED!" -I -B -S -c "import sys; sys.exit(sys.version_info < (3,9))" >nul 2>&1
if errorlevel 1 goto missing
"!EMBED!" -I -B -S "panel.py"
goto done

:probe
"%EMBED%" -I -B -S -c "import sys; sys.exit(sys.version_info < (3,9))" >nul 2>&1
exit /b %errorlevel%

:portable
"%EMBED%" -I -B -S "panel.py"
goto done
:launcher
py -3 -I -B -S "panel.py"
goto done
:normal
python -I -B -S "panel.py"
:done
if not errorlevel 1 exit /b 0
if not defined FIREFLY_NO_BROWSER pause
exit /b 1

:missing
for /f "tokens=2 delims=:" %%C in ('chcp') do set "OLDCP=%%C"
chcp 65001 >nul
echo 找不到可用的 Python 3.9+。请检查便携版目录，或设置 FIREFLY_PYTHON 为本机 python.exe 的完整路径。
if defined OLDCP chcp %OLDCP% >nul
if not defined FIREFLY_NO_BROWSER pause
exit /b 1
