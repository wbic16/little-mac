<#
send-mic.ps1 — lilly side of the little-mac mic route.

Captures lilly's microphone with ffmpeg (DirectShow) and streams raw PCM
(s16le, 16 kHz, mono — the format Whisper wants) over Tailscale TCP to
the receiver on little-mac (100.93.222.125:49317), which writes a WAV
and transcribes it locally with MLX Whisper.

Usage (PowerShell on lilly):
  .\send-mic.ps1 -ListDevices          # show capture devices, pick one
  .\send-mic.ps1                       # auto-pick first audio device, stream
  .\send-mic.ps1 -DeviceName "Microphone Array (Realtek(R) Audio)"
  .\send-mic.ps1 -InstallFfmpeg        # one-time: install ffmpeg via winget

Stop with Ctrl-C.
#>
param(
    [string]$ReceiverIp = "100.93.222.125",   # little-mac on the tailnet
    [int]$Port = 49317,
    [string]$DeviceName = "",
    [switch]$ListDevices,
    [switch]$InstallFfmpeg
)

$ErrorActionPreference = "Stop"

function Get-Ffmpeg {
    $cmd = Get-Command ffmpeg -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $wingetCopy = Join-Path $env:LOCALAPPDATA "Microsoft\WinGet\Links\ffmpeg.exe"
    if (Test-Path $wingetCopy) { return $wingetCopy }
    return $null
}

$ffmpeg = Get-Ffmpeg
if (-not $ffmpeg) {
    if ($InstallFfmpeg) {
        winget install --id Gyan.FFmpeg -e --accept-source-agreements --accept-package-agreements
        $ffmpeg = Get-Ffmpeg
    }
    if (-not $ffmpeg) {
        Write-Host "ffmpeg not found. Install it once with:"
        Write-Host "  winget install --id Gyan.FFmpeg -e --accept-source-agreements --accept-package-agreements"
        Write-Host "or rerun this script with -InstallFfmpeg."
        exit 2
    }
}

# Enumerate DirectShow devices (ffmpeg prints the list to stderr).
$deviceDump = & $ffmpeg -hide_banner -list_devices true -f dshow -i dummy 2>&1 | Out-String
$audioNames = @()
$inAudio = $false
foreach ($line in ($deviceDump -split "`r?`n")) {
    if ($line -match "DirectShow audio devices") { $inAudio = $true; continue }
    if ($line -match "DirectShow video devices") { $inAudio = $false; continue }
    if ($inAudio -and $line -match '"([^"]+)"') { $audioNames += $Matches[1] }
}

if ($ListDevices) {
    Write-Host "DirectShow audio capture devices on $env:COMPUTERNAME :"
    if ($audioNames.Count -eq 0) { Write-Host "  (none found)" }
    $audioNames | ForEach-Object { Write-Host "  $_" }
    exit 0
}

if (-not $DeviceName) {
    if ($audioNames.Count -eq 0) {
        Write-Host "No DirectShow audio capture device found on this machine."
        exit 3
    }
    $DeviceName = $audioNames[0]
}

Write-Host "Capturing: $DeviceName"
Write-Host "Streaming : PCM s16le 16000 Hz mono -> tcp://$ReceiverIp`:$Port"
Write-Host "Stop with Ctrl-C."
& $ffmpeg -hide_banner -f dshow -i "audio=$DeviceName" -ac 1 -ar 16000 -f s16le "tcp://$ReceiverIp`:$Port"
