@echo off
setlocal DisableDelayedExpansion
title Firefly Workbench 1.3.0 - Images
cd /d "%~dp0" || exit /b 1
call Start_Firefly.cmd --images
exit /b %errorlevel%
