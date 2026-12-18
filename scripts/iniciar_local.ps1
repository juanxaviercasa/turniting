# Lanzador 100% local en UNA SOLA VENTANA para PurgaLocal Studio (sin tunel de Cloudflare).
# Inicia ai-detect (si existe ..\ai-detect) + PurgaLocal Studio (:8000) y abre el navegador automaticamente.

$ErrorActionPreference = "Stop"
$Host.UI.RawUI.WindowTitle = "PurgaLocal Studio — Modo 100% Local (1 sola ventana)"

$AppDir = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$ParentDir = Split-Path -Parent $AppDir
$LogsDir = Join-Path $AppDir ".logs"
if (-not (Test-Path $LogsDir)) {
    New-Item -ItemType Directory -Path $LogsDir | Out-Null
}

function Test-HttpOk([string]$Url) {
    try {
        $resp = Invoke-WebRequest -Uri $Url -TimeoutSec 2 -UseBasicParsing -ErrorAction Stop
        return ($resp.StatusCode -ge 200 -and $resp.StatusCode -lt 400)
    } catch {
        return $false
    }
}

$StartedProcs = New-Object System.Collections.Generic.List[object]

function Start-HiddenChild {
    param(
        [string]$Label,
        [string]$FilePath,
        [string[]]$ArgumentList,
        [string]$WorkingDirectory,
        [string]$LogBaseName,
        [hashtable]$EnvVars = @{}
    )
    $prevEnv = @{}
    foreach ($k in $EnvVars.Keys) {
        $prevEnv[$k] = [Environment]::GetEnvironmentVariable($k, "Process")
        [Environment]::SetEnvironmentVariable($k, [string]$EnvVars[$k], "Process")
    }
    try {
        $outLog = Join-Path $LogsDir "$LogBaseName.out.log"
        $errLog = Join-Path $LogsDir "$LogBaseName.err.log"
        $p = Start-Process -FilePath $FilePath `
            -ArgumentList $ArgumentList `
            -WorkingDirectory $WorkingDirectory `
            -NoNewWindow `
            -RedirectStandardOutput $outLog `
            -RedirectStandardError $errLog `
            -PassThru
        $StartedProcs.Add([pscustomobject]@{ Label = $Label; Proc = $p; OutLog = $outLog; ErrLog = $errLog })
        return $p
    } finally {
        foreach ($k in $prevEnv.Keys) {
            [Environment]::SetEnvironmentVariable($k, $prevEnv[$k], "Process")
        }
    }
}

function Stop-AllStarted {
    foreach ($item in $StartedProcs) {
        try {
            if ($item.Proc -and -not $item.Proc.HasExited) {
                & taskkill /PID $item.Proc.Id /T /F *> $null
            }
        } catch {}
    }
}

try {
    Write-Host "============================================================" -ForegroundColor DarkCyan
    Write-Host "  PurgaLocal Studio — Inicio 100% Local (1 sola ventana)" -ForegroundColor Cyan
    Write-Host "============================================================" -ForegroundColor DarkCyan

    $AiDetectDir = Join-Path $ParentDir "ai-detect"
    if (Test-HttpOk "http://127.0.0.1:8765/api/state") {
        Write-Host "[1/2] Detector Neuronal (ai-detect :8765) ya estaba activo." -ForegroundColor Green
    } elseif (Test-Path (Join-Path $AiDetectDir "pyproject.toml")) {
        Write-Host "[1/2] Iniciando Detector Neuronal (ai-detect :8765, offline)..." -ForegroundColor Cyan
        Start-HiddenChild `
            -Label "ai-detect" `
            -FilePath "uv" `
            -ArgumentList @("run", "ai-detect", "serve", "--port", "8765", "--no-browser") `
            -WorkingDirectory $AiDetectDir `
            -LogBaseName "aidetect" `
            -EnvVars @{ HF_HUB_OFFLINE = "1"; TRANSFORMERS_OFFLINE = "1" } | Out-Null
    } else {
        Write-Host "[1/2] Detector Neuronal (..\ai-detect) no encontrado; continuando en modo 0% IA." -ForegroundColor Yellow
    }

    if (Test-HttpOk "http://127.0.0.1:8000/api/health") {
        Write-Host "[2/2] PurgaLocal Studio (:8000) ya estaba activo." -ForegroundColor Green
    } else {
        Write-Host "[2/2] Iniciando PurgaLocal Studio en http://127.0.0.1:8000 ..." -ForegroundColor Cyan
        Start-HiddenChild `
            -Label "PurgaLocal Studio" `
            -FilePath "uv" `
            -ArgumentList @("run", "purgalocal", "serve", "--host", "127.0.0.1", "--port", "8000") `
            -WorkingDirectory $AppDir `
            -LogBaseName "purgalocal" | Out-Null
    }

    $ready = $false
    for ($i = 0; $i -lt 50; $i++) {
        if (Test-HttpOk "http://127.0.0.1:8000/api/health") {
            $ready = $true
            break
        }
        Start-Sleep -Milliseconds 500
    }

    if (-not $ready) {
        Write-Host "ERROR: PurgaLocal Studio no respondio en http://127.0.0.1:8000." -ForegroundColor Red
        $errFile = Join-Path $LogsDir "purgalocal.err.log"
        if (Test-Path $errFile) {
            Get-Content -Path $errFile -Tail 25
        }
        Read-Host "Presiona Enter para salir"
        exit 1
    }

    $Url = "http://127.0.0.1:8000"
    Write-Host ""
    Write-Host "============================================================" -ForegroundColor Green
    Write-Host "  LISTO! Abriendo automaticamente: $Url" -ForegroundColor Green
    Write-Host "  Puedes minimizar esta unica ventana." -ForegroundColor Gray
    Write-Host "  Presiona Ctrl+C o cierra esta ventana para detener todo." -ForegroundColor Gray
    Write-Host "============================================================" -ForegroundColor Green

    Start-Process $Url

    if ($StartedProcs.Count -eq 0) {
        Start-Sleep -Seconds 3
        exit 0
    }

    while ($true) {
        $alive = 0
        foreach ($item in $StartedProcs) {
            if (-not $item.Proc.HasExited) {
                $alive++
            }
        }
        if ($alive -eq 0) { break }
        Start-Sleep -Seconds 2
    }
} finally {
    Stop-AllStarted
}
