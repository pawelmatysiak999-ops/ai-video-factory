param([switch]$Download, [switch]$PlanOnly)
$ErrorActionPreference = 'Stop'
$taskRoot = Split-Path $PSScriptRoot -Parent
Set-Location -LiteralPath $taskRoot
$plan = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'comfy-downloads.json') -Raw | ConvertFrom-Json
$total = [math]::Round(($plan.comfy.size + $plan.model.size) / 1e9, 2)
Write-Host "ComfyUI $($plan.release) NVIDIA + SDXL-Lightning 4-step."
Write-Host "Pobieranie: $total GB. Wymagane wolne miejsce: 30 GB. Bez platnych API."
Write-Host "ComfyUI: $($plan.comfy.url)"
Write-Host "Model: $($plan.model.url)"
if ($PlanOnly) { exit 0 }
if (-not $Download) {
    $answer = Read-Host 'Czy zezwalasz na pobranie tych duzych plikow? Wpisz TAK'
    if ($answer -cne 'TAK') { Write-Host 'Nie pobrano plikow.'; exit 0 }
}
$drive = New-Object System.IO.DriveInfo ([System.IO.Path]::GetPathRoot($taskRoot))
if ($drive.AvailableFreeSpace -lt 30GB) { throw 'Potrzeba co najmniej 30 GB wolnego miejsca.' }
$toolsDir = Join-Path $taskRoot 'tools'
$cacheDir = Join-Path $toolsDir 'downloads'
New-Item -ItemType Directory -Path $cacheDir -Force | Out-Null

function Get-VerifiedFile($item, $destination) {
    if ((Test-Path -LiteralPath $destination) -and (Get-Item -LiteralPath $destination).Length -eq $item.size) {
        if ((Get-FileHash -LiteralPath $destination -Algorithm SHA256).Hash.ToLower() -eq $item.sha256) { return }
    }
    $partial = $destination + '.partial'
    # curl supports resume; a fallback restarts if the server rejects a range.
    & curl.exe --fail --location --retry 3 --continue-at - --output $partial $item.url
    if ($LASTEXITCODE -ne 0) { throw "Pobieranie przerwane. Uruchom instalator ponownie; zachowano $partial" }
    if ((Get-Item -LiteralPath $partial).Length -ne $item.size) { throw 'Nieprawidlowy rozmiar pobranego pliku.' }
    Write-Host 'Sprawdzanie SHA-256...'
    if ((Get-FileHash -LiteralPath $partial -Algorithm SHA256).Hash.ToLower() -ne $item.sha256) { throw 'Nieprawidlowa suma SHA-256. Nie uruchomiono pliku.' }
    Move-Item -LiteralPath $partial -Destination $destination -Force
}

$archive = Join-Path $cacheDir 'ComfyUI_nvidia.7z'
Get-VerifiedFile $plan.comfy $archive
$portable = Join-Path $toolsDir 'ComfyUI_windows_portable'
if (-not (Test-Path -LiteralPath (Join-Path $portable 'python_embeded\python.exe'))) {
    Write-Host 'Rozpakowywanie ComfyUI...'
    $seven = Join-Path $env:ProgramFiles '7-Zip\7z.exe'
    if (Test-Path -LiteralPath $seven) {
        & $seven x $archive "-o$toolsDir" -y | Out-Null
    } else {
        & tar.exe -xf $archive -C $toolsDir
    }
    if ($LASTEXITCODE -ne 0) { throw 'Rozpakowanie nie powiodlo sie. Wymagany Windows 11 tar z obsluga 7z lub zainstalowany 7-Zip.' }
}
$python = Join-Path $portable 'python_embeded\python.exe'
if (-not (Test-Path -LiteralPath $python)) { throw 'Nie znaleziono interpretera w rozpakowanym pakiecie.' }
$checkpointDir = Join-Path $portable 'ComfyUI\models\checkpoints'
New-Item -ItemType Directory -Path $checkpointDir -Force | Out-Null
Get-VerifiedFile $plan.model (Join-Path $checkpointDir 'sdxl_lightning_4step.safetensors')
& $python -s -c 'import torch; print("CUDA:", torch.cuda.is_available()); print(torch.cuda.get_device_name(0) if torch.cuda.is_available() else "BRAK GPU")'
if ($LASTEXITCODE -ne 0) { throw 'Nieudany test PyTorch.' }
Write-Host 'Gotowe. Uruchom scripts/start_comfy.ps1, a potem python -m streamlit run app.py.'
