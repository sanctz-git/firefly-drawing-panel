@echo off
setlocal DisableDelayedExpansion
cd /d "%~dp0" || exit /b 1
set "NoDefaultCurrentDirectoryInExePath=1"
set "PYLAUNCHER_ALLOW_INSTALL="
set "PYTHON_MANAGER_AUTOMATIC_INSTALL=false"
title Firefly Drawing Panel 1.1.1 - Offline Translation
echo Optional Chinese-to-English support. Downloads packages from PyPI and a model from argos-net.com.
echo Destination: "%~dp0.firefly-translation"
for %%V in (3.12 3.11 3.13 3.10) do (
    py -%%V -I -B -c "import venv,ensurepip" >nul 2>&1
    if not errorlevel 1 (
        py -%%V -I -B -X utf8 install_translation.py
        goto finish
    )
)
python -I -B -X utf8 install_translation.py
:finish
if errorlevel 1 goto failed
if not defined FIREFLY_NO_PAUSE pause
exit /b 0
:failed
echo Installation failed. Use standard 64-bit Python 3.10-3.13. English prompts still work.
if not defined FIREFLY_NO_PAUSE pause
exit /b 1
