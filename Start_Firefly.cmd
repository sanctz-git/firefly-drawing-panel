@echo off
setlocal DisableDelayedExpansion
title Firefly Workbench 1.3.1
cd /d "%~dp0" || exit /b 1
set "NoDefaultCurrentDirectoryInExePath=1"
set "PYLAUNCHER_ALLOW_INSTALL="
set "PYTHON_MANAGER_AUTOMATIC_INSTALL=false"
set "ENTRY=--start-comfy"
if /i "%~1"=="--images" set "ENTRY=--images"
set "EMBED="
if defined FIREFLY_PYTHON goto custom

rem Bootstrap the panel. Its Python checks the configured ComfyUI independently.
for %%R in (".." "..\ComfyUI_windows_portable" "..\..\ComfyUI_windows_portable" "%~d0\ComfyUI\ComfyUI_windows_portable" "%~d0\ComfyUI_windows_portable") do (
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
if defined FIREFLY_COMFY_PYTHON (
    setlocal EnableDelayedExpansion
    set "FIREFLY_PYTHON=!FIREFLY_COMFY_PYTHON!"
    goto custom
)
rem Last resort for a portable installation on another drive without system Python.
for /f "delims=" %%D in ('%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe -NoProfile -NonInteractive -Command "foreach ($d in [IO.DriveInfo]::GetDrives()) { if ($d.DriveType -in 2,3 -and $d.IsReady) { $d.Name } }"') do (
    for %%R in ("%%DComfyUI\ComfyUI_windows_portable" "%%DComfyUI_windows_portable") do (
        if exist "%%~fR\ComfyUI\main.py" if exist "%%~fR\ComfyUI\folder_paths.py" (
            for %%P in (python_embeded python_embedded) do if exist "%%~fR\%%P\python.exe" (
                set "EMBED=%%~fR\%%P\python.exe"
                call :probe
                if not errorlevel 1 goto portable
            )
        )
    )
)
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
"!EMBED!" -I -B -S -X utf8 "panel.py" %ENTRY%
goto done

:probe
"%EMBED%" -I -B -S -c "import sys; sys.exit(sys.version_info < (3,9))" >nul 2>&1
exit /b %errorlevel%

:portable
"%EMBED%" -I -B -S -X utf8 "panel.py" %ENTRY%
goto done
:launcher
py -3 -I -B -S -X utf8 "panel.py" %ENTRY%
goto done
:normal
python -I -B -S -X utf8 "panel.py" %ENTRY%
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
