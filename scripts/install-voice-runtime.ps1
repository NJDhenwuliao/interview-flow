[CmdletBinding()]
param()
$ErrorActionPreference='Stop'
$voiceRoot=Split-Path -Parent $PSScriptRoot
$voicePython=Join-Path $voiceRoot 'voice_runtime\.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $voicePython)) {
    & (Join-Path $voiceRoot 'backend\.venv\Scripts\python.exe') -m venv (Join-Path $voiceRoot 'voice_runtime\.venv')
    if ($LASTEXITCODE -ne 0) { throw 'Cannot create isolated voice environment.' }
}
& $voicePython -m pip install -r (Join-Path $voiceRoot 'voice_runtime\requirements.lock')
if ($LASTEXITCODE -ne 0) { throw 'Voice dependency install failed.' }
$voiceDirectory=Join-Path $voiceRoot '.local-tools\livekit'
New-Item -ItemType Directory -Force -Path $voiceDirectory | Out-Null
$voiceArchive=Join-Path $voiceDirectory 'livekit.zip'
Invoke-WebRequest -Uri 'https://github.com/livekit/livekit/releases/download/v1.13.11/livekit_1.13.11_windows_amd64.zip' -OutFile $voiceArchive -TimeoutSec 120
if ((Get-FileHash -LiteralPath $voiceArchive -Algorithm SHA256).Hash.ToLowerInvariant() -ne '5d071ea43339f0140d24a66f0b2ff8a7bf6c4d0dceb19b30abca835670213667') { throw 'Official LiveKit archive hash mismatch; not extracted.' }
Expand-Archive -LiteralPath $voiceArchive -DestinationPath $voiceDirectory -Force
Write-Host 'Voice runtime and LiveKit ready. No cloud inference was performed.'
