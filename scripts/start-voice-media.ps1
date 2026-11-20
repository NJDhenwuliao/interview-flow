[CmdletBinding()]
param()
$ErrorActionPreference='Stop'
$voiceRoot=Split-Path -Parent $PSScriptRoot
$voiceBinary=Join-Path $voiceRoot '.local-tools\livekit\livekit-server.exe'
$voiceConfig=Join-Path $voiceRoot '.local-backups\livekit-local.yaml'
if (-not (Test-Path -LiteralPath $voiceConfig)) { throw 'Run the verified 0039 migration/provisioning first.' }
if (-not (Test-Path -LiteralPath $voiceBinary)) { throw 'Run scripts/install-voice-runtime.ps1 first.' }
& $voiceBinary --config $voiceConfig
exit $LASTEXITCODE
