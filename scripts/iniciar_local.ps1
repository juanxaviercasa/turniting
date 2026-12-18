# Lanzador unificado en UNA SOLA VENTANA para PurgaLocal Studio.
# Permite elegir al iniciar entre:
#   [1] Solo Local (http://127.0.0.1:8000) — sin tunel
#   [2] Con Tunel Cloudflare (si existe .tunnel_token local o en carpeta padre)
# Abre automaticamente la URL elegida en el navegador predeterminado.

$ErrorActionPreference = "Stop"
$Host.UI.RawUI.WindowTitle = "PurgaLocal Studio — Lanzador Unificado (1 sola ventana)"

$AppDir = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$ParentDir = Split-Path -Parent $AppDir
$LogsDir = Join-Path $AppDir ".logs"
if (-not (Test-Path $LogsDir)) {
    New-Item -ItemType Directory -Path $LogsDir | Out-Null
}

# Detectar token de tunel opcional (en carpeta actual o carpeta padre) y URL configurada opcional
$TokenFile = $null
foreach ($candidate in @((Join-Path $AppDir ".tunnel_token"), (Join-Path $ParentDir ".tunnel_token"))) {
    if (Test-Path $candidate) {
        $TokenFile = $candidate
        break
    }
}
$PublicUrl = if ($env:PURGALOCAL_PUBLIC_URL) { $env:PURGALOCAL_PUBLIC_URL.TrimEnd("/") } else { "https://purgalocal.sistemazenit.com" }

function Test-HttpOk([string]$Url, [int]$TimeoutSec = 5) {
    try {
        $resp = Invoke-WebRequest -Uri $Url -TimeoutSec $TimeoutSec -UseBasicParsing -ErrorAction Stop
        return ($resp.StatusCode -ge 200 -and $resp.StatusCode -lt 400)
    } catch {
        return $false
    }
}

function Test-PortOpen([int]$Port) {
    try {
        $client = New-Object System.Net.Sockets.TcpClient
        $iar = $client.BeginConnect("127.0.0.1", $Port, $null, $null)
        $ok = $iar.AsyncWaitHandle.WaitOne(200, $false)
        if ($ok) { $client.EndConnect($iar) }
        $client.Close()
        return $ok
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
    Clear-Host
    Write-Host "============================================================" -ForegroundColor DarkCyan
    Write-Host "  PurgaLocal Studio — Lanzador Unificado (1 sola ventana)" -ForegroundColor Cyan
    Write-Host "============================================================" -ForegroundColor DarkCyan
    Write-Host ""
    Write-Host "  ¿Cómo deseas iniciar PurgaLocal Studio?" -ForegroundColor White
    Write-Host ""
    Write-Host "    [1] Solo Local (sin túnel)  ->  http://127.0.0.1:8000" -ForegroundColor Green
    if ($TokenFile) {
        Write-Host "    [2] Con Túnel Cloudflare    ->  $PublicUrl" -ForegroundColor Magenta
    } else {
        Write-Host "    [2] Con Túnel Cloudflare    ->  (requiere .tunnel_token + cloudflared)" -ForegroundColor DarkGray
    }
    Write-Host ""

    $UseTunnel = $false
    while ($true) {
        $choice = (Read-Host "Elige una opción [1/2] (Enter = 1)").Trim()
        if ($choice -eq "" -or $choice -eq "1") {
            $UseTunnel = $false
            break
        } elseif ($choice -eq "2") {
            if (-not $TokenFile) {
                Write-Host "No se encontró archivo .tunnel_token; iniciando en modo Solo Local (http://127.0.0.1:8000)." -ForegroundColor Yellow
                $UseTunnel = $false
            } else {
                $UseTunnel = $true
            }
            break
        } else {
            Write-Host "Opción inválida. Escribe 1 o 2 y presiona Enter." -ForegroundColor Yellow
        }
    }

    $TotalSteps = if ($UseTunnel) { 3 } else { 2 }
    Write-Host ""

    $AiDetectDir = Join-Path $ParentDir "ai-detect"
    if (Test-PortOpen 8765) {
        Write-Host "[1/$TotalSteps] Detector Neuronal (ai-detect :8765) ya estaba activo." -ForegroundColor Green
    } elseif (Test-Path (Join-Path $AiDetectDir "pyproject.toml")) {
        Write-Host "[1/$TotalSteps] Iniciando Detector Neuronal (ai-detect :8765, offline)..." -ForegroundColor Cyan
        Start-HiddenChild `
            -Label "ai-detect" `
            -FilePath "uv" `
            -ArgumentList @("run", "ai-detect", "serve", "--port", "8765", "--no-browser") `
            -WorkingDirectory $AiDetectDir `
            -LogBaseName "aidetect" `
            -EnvVars @{ HF_HUB_OFFLINE = "1"; TRANSFORMERS_OFFLINE = "1" } | Out-Null
    } else {
        Write-Host "[1/$TotalSteps] Detector Neuronal (..\ai-detect) no encontrado; continuando en modo 0% IA." -ForegroundColor Yellow
    }

    if (Test-PortOpen 8000) {
        Write-Host "[2/$TotalSteps] PurgaLocal Studio (:8000) ya estaba activo." -ForegroundColor Green
    } else {
        Write-Host "[2/$TotalSteps] Iniciando PurgaLocal Studio en http://127.0.0.1:8000 ..." -ForegroundColor Cyan
        Start-HiddenChild `
            -Label "PurgaLocal Studio" `
            -FilePath "uv" `
            -ArgumentList @("run", "purgalocal", "serve", "--host", "127.0.0.1", "--port", "8000") `
            -WorkingDirectory $AppDir `
            -LogBaseName "purgalocal" | Out-Null
    }

    if ($UseTunnel) {
        $Token = (Get-Content -Path $TokenFile -Raw).Trim()
        $existingOurTunnel = Get-CimInstance Win32_Process -Filter "Name='cloudflared.exe'" -ErrorAction SilentlyContinue |
            Where-Object { $_.CommandLine -and $_.CommandLine.Contains($Token) }
        if ($existingOurTunnel) {
            Write-Host "[3/3] Túnel Cloudflare ya estaba conectado." -ForegroundColor Green
        } else {
            Write-Host "[3/3] Conectando túnel fijo -> $PublicUrl ..." -ForegroundColor Magenta
            Start-HiddenChild `
                -Label "Cloudflare Tunnel" `
                -FilePath "cloudflared" `
                -ArgumentList @("tunnel", "--no-autoupdate", "run", "--token", $Token) `
                -WorkingDirectory $AppDir `
                -LogBaseName "tunnel" | Out-Null
        }
    }

    Write-Host ""
    Write-Host "Esperando a que el servidor quede listo..." -ForegroundColor Gray
    $ready = $false
    for ($i = 0; $i -lt 50; $i++) {
        if ((Test-PortOpen 8000) -and ((Test-HttpOk "http://127.0.0.1:8000/api/ping" 3) -or (Test-HttpOk "http://127.0.0.1:8000/" 3))) {
            $ready = $true
            break
        }
        Start-Sleep -Milliseconds 400
    }

    if (-not $ready) {
        Write-Host "ERROR: PurgaLocal Studio no respondió en http://127.0.0.1:8000." -ForegroundColor Red
        $errFile = Join-Path $LogsDir "purgalocal.err.log"
        if (Test-Path $errFile) {
            Get-Content -Path $errFile -Tail 25
        }
        Read-Host "Presiona Enter para salir"
        exit 1
    }

    $TargetUrl = "http://127.0.0.1:8000"
    if ($UseTunnel) {
        Write-Host "Verificando respuesta pública en $PublicUrl ..." -ForegroundColor Gray
        for ($j = 0; $j -lt 24; $j++) {
            if ((Test-HttpOk "$PublicUrl/api/ping" 4) -or (Test-HttpOk "$PublicUrl/" 4)) { break }
            Start-Sleep -Milliseconds 500
        }
        $TargetUrl = $PublicUrl
    }

    Write-Host ""
    Write-Host "============================================================" -ForegroundColor Green
    Write-Host "  LISTO! Abriendo automáticamente: $TargetUrl" -ForegroundColor Green
    Write-Host "  Modo: $(if ($UseTunnel) { 'Local + Túnel Cloudflare' } else { '100% Local (sin túnel)' })" -ForegroundColor White
    Write-Host "  Puedes minimizar esta única ventana." -ForegroundColor Gray
    Write-Host "  Presiona Ctrl+C o cierra esta ventana para detener todo." -ForegroundColor Gray
    Write-Host "============================================================" -ForegroundColor Green

    Start-Process $TargetUrl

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
