$ErrorActionPreference = 'Stop'
$taskRoot = Split-Path $PSScriptRoot -Parent
$portable = Join-Path $taskRoot 'tools\ComfyUI_windows_portable'
$python = Join-Path $portable 'python_embeded\python.exe'
if (-not (Test-Path -LiteralPath $python)) {
    $desktop = Join-Path $env:LOCALAPPDATA 'Programs\Comfy Desktop\Comfy Desktop.exe'
    if (Test-Path -LiteralPath $desktop) {
        Start-Process -FilePath $desktop -WindowStyle Hidden
        Write-Host 'Otworzono istniejacy Comfy Desktop. Wybierz lokalna instalacje ComfyUI (nie Cloud).'
        exit 0
    } else {
        Write-Host 'ComfyUI nie jest zainstalowane. Uzyj scripts/install_comfy.ps1 (wymaga zgody na 9 GB).'
        exit 1
    }
}
try {
    $health = Invoke-RestMethod 'http://127.0.0.1:8188/system_stats' -TimeoutSec 2
    if ($health.system) { Write-Host 'ComfyUI juz dziala.'; exit 0 }
} catch {}
New-Item -ItemType Directory -Path (Join-Path $taskRoot 'logs') -Force | Out-Null
$args = @('-s', 'ComfyUI\main.py', '--windows-standalone-build', '--listen', '127.0.0.1', '--port', '8188', '--lowvram', '--preview-method', 'none', '--disable-auto-launch')
$proc = Start-Process -FilePath $python -ArgumentList $args -WorkingDirectory $portable -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $taskRoot 'logs\comfy.log') -RedirectStandardError (Join-Path $taskRoot 'logs\comfy-error.log')
Write-Host "ComfyUI uruchamia sie lokalnie (PID $($proc.Id)). Pierwszy start moze potrwac kilka minut."
