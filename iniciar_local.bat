@echo off
setlocal
title PurgaLocal Studio - Lanzador 100%% Local
set "APP_DIR=%~dp0"
if "%APP_DIR:~-1%"=="\" set "APP_DIR=%APP_DIR:~0,-1%"

for %%I in ("%APP_DIR%\..") do set "PARENT_DIR=%%~fI"

if exist "%PARENT_DIR%\ai-detect\pyproject.toml" (
    echo [1/2] Iniciando Detector Neuronal Local ^(ai-detect^) en http://127.0.0.1:8765 ^(offline^)...
    start "ai-detect (offline :8765)" /D "%PARENT_DIR%\ai-detect" cmd /k "set HF_HUB_OFFLINE=1 && set TRANSFORMERS_OFFLINE=1 && uv run ai-detect serve --port 8765 --no-browser"
    timeout /t 2 /nobreak >nul
) else (
    echo [1/2] Detector Neuronal ^(..\ai-detect^) no encontrado; PurgaLocal Studio funcionara en modo determinista 0%% IA.
)

echo [2/2] Iniciando PurgaLocal Studio en http://127.0.0.1:8000 ...
start "PurgaLocal Studio (:8000)" /D "%APP_DIR%" cmd /k "uv run purgalocal serve --host 127.0.0.1 --port 8000"

timeout /t 3 /nobreak >nul
start "" "http://127.0.0.1:8000"

echo.
echo Listo! Abriendo http://127.0.0.1:8000
endlocal
