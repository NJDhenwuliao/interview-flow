# Run from a normal local PowerShell. Never runs models or business test fixtures.
[CmdletBinding()]
param(
    [string]$PgBin = 'D:\code2\pgsql\bin',
    # Resume after these exact isolated migration tests have already passed.
    [switch]$MigrationOnly,
    [switch]$ValidationOnly,
    # Configure only the new role after an already verified 0039 migration.
    [switch]$ProvisionOnly,
    # Explicit one-PID action, restricted to idle pgAdmin with no open transaction.
    [ValidateRange(0, 2147483647)]
    [int]$DisconnectIdlePgAdminPid = 0,
    # Allows secure local input when launched by an agent without a console.
    [switch]$PasswordDialog,
    [switch]$DisconnectIdlePgAdmin
)
$ErrorActionPreference = 'Stop'
$migrationRoot = Split-Path -Parent $PSScriptRoot
$migrationPython = Join-Path $migrationRoot 'backend\.venv\Scripts\python.exe'
$migrationData = Join-Path $migrationRoot '.test-pg-voice21-release'
$migrationLog = Join-Path $migrationRoot '.local-backups\migration0039-release-isolated.log'
$migrationStarted = $false
$migrationOriginalLocation = Get-Location
$migrationVariables = @('PGHOST','PGPORT','PGUSER','PGDATABASE','PGPASSWORD','INTERVIEWFLOW_DB_TEST')
$migrationOriginalEnvironment = @{}
foreach ($migrationName in $migrationVariables) {
    $migrationOriginalEnvironment[$migrationName] = [Environment]::GetEnvironmentVariable($migrationName, 'Process')
}
function Invoke-MigrationPython {
    & $migrationPython @args
    if ($LASTEXITCODE -ne 0) { throw 'Migration/check failed; business migration will not continue.' }
}
try {
    Set-Location -LiteralPath $migrationRoot
    if (-not $MigrationOnly -and -not $ProvisionOnly) {
        if (-not (Test-Path -LiteralPath (Join-Path $migrationData 'PG_VERSION'))) {
            & (Join-Path $PgBin 'initdb.exe') -D $migrationData -U postgres -A trust --encoding=UTF8 --locale=C
            if ($LASTEXITCODE -ne 0) { throw 'Cannot initialize synthetic voice test cluster.' }
        }
        New-Item -ItemType Directory -Force -Path (Split-Path -Parent $migrationLog) | Out-Null
        # Keep the server log outside PGDATA to avoid crash-recovery sharing violations.
        & (Join-Path $PgBin 'pg_ctl.exe') -D $migrationData status
        if ($LASTEXITCODE -ne 0) {
            & (Join-Path $PgBin 'pg_ctl.exe') -D $migrationData -l $migrationLog -o '-p 55456 -h 127.0.0.1' -w start
            if ($LASTEXITCODE -ne 0) { throw 'Cannot start isolated PostgreSQL; business database untouched.' }
            $migrationStarted = $true
        }
        $env:PGHOST = '127.0.0.1'
        $env:PGPORT = '55456'
        $env:PGUSER = 'postgres'
        $env:PGDATABASE = 'InterviewFlow' # Synthetic DB ONLY.
        $migrationExists = & (Join-Path $PgBin 'psql.exe') -h 127.0.0.1 -p 55456 -U postgres -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname='InterviewFlow'"
        if ($migrationExists -ne '1') { & (Join-Path $PgBin 'createdb.exe') -h 127.0.0.1 -p 55456 -U postgres InterviewFlow }
        [Environment]::SetEnvironmentVariable('PGPASSWORD', $null, 'Process')
        Invoke-MigrationPython -m alembic -c backend/alembic.ini upgrade 0039_realtime_voice
        Invoke-MigrationPython -m alembic -c backend/alembic.ini upgrade 0039_realtime_voice
        $env:INTERVIEWFLOW_DB_TEST = '1'
        Invoke-MigrationPython -m unittest -v backend.tests.test_voice_database backend.tests.test_coaching_database.CoachingDatabaseTests.test_empty_bank_dynamic_followup_review_and_private_boundaries
    }
    if ($ValidationOnly) { return }
    [Environment]::SetEnvironmentVariable('INTERVIEWFLOW_DB_TEST', $null, 'Process')
    $env:PGHOST = '127.0.0.1'
    $env:PGPORT = '5432'
    $env:PGUSER = 'postgres'
    $env:PGDATABASE = 'InterviewFlow'
    $env:PGPASSWORD = $migrationOriginalEnvironment['PGPASSWORD']
    if (-not $env:PGPASSWORD) {
        if ($PasswordDialog) {
            Add-Type -AssemblyName System.Windows.Forms
            Add-Type -AssemblyName System.Drawing
            $migrationForm = New-Object System.Windows.Forms.Form
            $migrationForm.Text = 'InterviewFlow - PostgreSQL migration'
            $migrationForm.ClientSize = New-Object System.Drawing.Size(450, 155)
            $migrationForm.StartPosition = 'CenterScreen'
            $migrationForm.FormBorderStyle = 'FixedDialog'
            $migrationForm.MaximizeBox = $false
            $migrationForm.MinimizeBox = $false
            $migrationForm.TopMost = $true
            $migrationLabel = New-Object System.Windows.Forms.Label
            $migrationLabel.Text = 'PostgreSQL postgres password (127.0.0.1:5432). Not saved.'
            $migrationLabel.SetBounds(16, 16, 420, 30)
            $migrationPasswordBox = New-Object System.Windows.Forms.TextBox
            $migrationPasswordBox.UseSystemPasswordChar = $true
            $migrationPasswordBox.SetBounds(16, 50, 415, 25)
            $migrationOkay = New-Object System.Windows.Forms.Button
            $migrationOkay.Text = 'Continue'
            $migrationOkay.DialogResult = [System.Windows.Forms.DialogResult]::OK
            $migrationOkay.SetBounds(230, 105, 95, 30)
            $migrationCancel = New-Object System.Windows.Forms.Button
            $migrationCancel.Text = 'Cancel'
            $migrationCancel.DialogResult = [System.Windows.Forms.DialogResult]::Cancel
            $migrationCancel.SetBounds(335, 105, 95, 30)
            $migrationForm.Controls.AddRange(@($migrationLabel, $migrationPasswordBox, $migrationOkay, $migrationCancel))
            $migrationForm.AcceptButton = $migrationOkay
            $migrationForm.CancelButton = $migrationCancel
            $migrationForm.ActiveControl = $migrationPasswordBox
            try {
                if ($migrationForm.ShowDialog() -ne [System.Windows.Forms.DialogResult]::OK -or -not $migrationPasswordBox.Text) {
                    throw 'Administrator password required; business database untouched.'
                }
                $env:PGPASSWORD = $migrationPasswordBox.Text
            } finally {
                $migrationPasswordBox.Clear()
                $migrationForm.Dispose()
            }
        } else {
            $migrationCredential = Get-Credential -UserName 'postgres' -Message 'Database administrator password for backup and migration only; not saved'
            if (-not $migrationCredential) { throw 'Administrator credential required; business database untouched.' }
            $env:PGPASSWORD = $migrationCredential.GetNetworkCredential().Password
            $migrationCredential = $null
        }
    }
    # This command refuses active connections and requires the exact previous head.
    # It verifies the backup, upgrades twice, then checks original data and RLS/ACL.
    $migrationArguments = @('-m', 'backend.maintenance_upgrade', '--pg-bin', $PgBin,
        '--expected', '0038_mock_learning_stream', '--target', '0039_realtime_voice')
    if ($DisconnectIdlePgAdminPid -gt 0) {
        $migrationArguments += @('--disconnect-idle-pgadmin-pid', [string]$DisconnectIdlePgAdminPid)
    }
    if ($DisconnectIdlePgAdmin) { $migrationArguments += '--disconnect-idle-pgadmin' }
    if (-not $ProvisionOnly) { Invoke-MigrationPython @migrationArguments }
    Invoke-MigrationPython -m backend.cli.provision_voice
    Write-Host 'Migration verified. Restart your existing API and Workers with their original settings.'
} finally {
    if ($migrationStarted) {
        & (Join-Path $PgBin 'pg_ctl.exe') -D $migrationData -m fast -w stop
    }
    foreach ($migrationName in $migrationVariables) {
        [Environment]::SetEnvironmentVariable($migrationName, $migrationOriginalEnvironment[$migrationName], 'Process')
    }
    Set-Location -LiteralPath $migrationOriginalLocation
}


