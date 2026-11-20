[CmdletBinding()]
param()
$ErrorActionPreference='Stop'
$voiceRoot=Split-Path -Parent $PSScriptRoot
$voicePython=Join-Path $voiceRoot 'voice_runtime\.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $voicePython)) { throw 'Run scripts/install-voice-runtime.ps1 first.' }
# Reuse the existing project encryption key locally, never echo or overwrite it.
if (-not $env:MODEL_ENCRYPTION_KEY) {
    $voiceRuns=Join-Path $voiceRoot '.idea\runConfigurations'
    foreach ($voiceFile in Get-ChildItem -LiteralPath $voiceRuns -Filter '*.xml' -ErrorAction SilentlyContinue) {
        [xml]$voiceXml=Get-Content -LiteralPath $voiceFile.FullName -Raw
        $voiceKey=$voiceXml.SelectSingleNode("//env[@name='MODEL_ENCRYPTION_KEY']")
        if ($voiceKey -and $voiceKey.value) { $env:MODEL_ENCRYPTION_KEY=[string]$voiceKey.value; break }
    }
}
if (-not $env:MODEL_ENCRYPTION_KEY) { throw 'Set MODEL_ENCRYPTION_KEY to the existing API value; do not generate a replacement.' }
Push-Location -LiteralPath $voiceRoot
try { & $voicePython -m voice_runtime.main start } finally { Pop-Location }
exit $LASTEXITCODE
