@echo off
setlocal
cd /d "%~dp0"

where pwsh >nul 2>nul
if %errorlevel%==0 (
    pwsh -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\iniciar_local.ps1"
) else (
    powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\iniciar_local.ps1"
)

if %errorlevel% neq 0 (
    echo.
    echo Ocurrio un error al iniciar PurgaLocal Studio.
    pause
)
