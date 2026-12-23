param([Parameter(Mandatory=$true)][string]$Manifest)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$data = Get-Content -LiteralPath $Manifest -Raw -Encoding UTF8 | ConvertFrom-Json
$voice = New-Object System.Speech.Synthesis.SpeechSynthesizer
try {
    $language = if ($data.language) { [string]$data.language } else { 'en' }
    $primary = ($language -split '-')[0]
    $matching = @($voice.GetInstalledVoices() | Where-Object {
        $_.Enabled -and ($_.VoiceInfo.Culture.Name -split '-')[0] -eq $primary
    })
    if ($matching.Count -eq 0) { throw "Brak glosu Windows dla jezyka $language. Zaimportuj narracje WAV/MP3." }
    $exact = @($matching | Where-Object { $_.VoiceInfo.Culture.Name -eq $language })
    if ($exact.Count -gt 0) { $matching = $exact }
    $selected = $matching | Where-Object { $_.VoiceInfo.Name -eq $data.voice } | Select-Object -First 1
    if (-not $selected) { $selected = $matching[0] }
    $voice.SelectVoice($selected.VoiceInfo.Name)
    $voice.Rate = [int]$data.rate
    foreach ($shot in $data.shots) {
        $voice.SetOutputToWaveFile([string]$shot.file)
        $null = $voice.Speak([string]$shot.text)
        $voice.SetOutputToNull()
    }
    Write-Output $selected.VoiceInfo.Name
} finally { $voice.Dispose() }
