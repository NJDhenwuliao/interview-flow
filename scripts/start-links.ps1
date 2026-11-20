# Run in a PyCharm terminal with the same WORKER_DB_PASSWORD and
# MODEL_ENCRYPTION_KEY used by the existing extraction worker.
[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
$linkRoot = Split-Path -Parent $PSScriptRoot
$linkOriginalLocation = Get-Location
try {
    Set-Location -LiteralPath $linkRoot
    & (Join-Path $linkRoot 'backend\.venv\Scripts\python.exe') -m backend.link_worker
    if ($LASTEXITCODE -ne 0) { throw 'Link worker stopped; check runtime environment and database migration.' }
} finally { Set-Location -LiteralPath $linkOriginalLocation }
