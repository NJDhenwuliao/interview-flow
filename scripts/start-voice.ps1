# One foreground command owns both new local voice processes. No model is called
# until an authenticated candidate connects through the application.
[CmdletBinding()]
param()
$ErrorActionPreference='Stop'
$voiceRoot=Split-Path -Parent $PSScriptRoot
$voiceBinary=Join-Path $voiceRoot '.local-tools\livekit\livekit-server.exe'
$voiceConfig=Join-Path $voiceRoot '.local-backups\livekit-local.yaml'
if (-not (Test-Path -LiteralPath $voiceBinary) -or -not (Test-Path -LiteralPath $voiceConfig)) { throw 'Voice setup is incomplete; see docs/iteration-21-realtime-voice.md.' }
$voiceMediaProcess=$null
try {
    $voiceMediaProcess=Start-Process -FilePath $voiceBinary -ArgumentList @('--config',('"'+$voiceConfig+'"')) -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $voiceRoot '.local-backups\voice-media.stdout.log') -RedirectStandardError (Join-Path $voiceRoot '.local-backups\voice-media.stderr.log')
    $voiceMediaReady=$false
    foreach ($voiceAttempt in 1..20) {
        if ($voiceMediaProcess.HasExited) { throw 'LiveKit stopped; check .local-backups/voice-media.stderr.log and port 7880.' }
        try { $voiceResponse=Invoke-WebRequest -Uri 'http://127.0.0.1:7880/' -UseBasicParsing -TimeoutSec 1; if ($voiceResponse.StatusCode -eq 200) { $voiceMediaReady=$true; break } } catch { Start-Sleep -Milliseconds 200 }
    }
    if (-not $voiceMediaReady) { throw 'Local LiveKit did not become ready.' }
    Write-Host 'Local voice media ready. Starting runtime; Ctrl+C stops this command and its media helper.'
    & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot 'start-voice-runtime.ps1')
} finally {
    if ($voiceMediaProcess -and -not $voiceMediaProcess.HasExited) { Stop-Process -Id $voiceMediaProcess.Id }
}
