<#
.SYNOPSIS
  First-run setup for Windows (PowerShell 5.1+).
.DESCRIPTION
  1. Creates .env from .env.example with random secrets (an existing .env is never overwritten).
  2. Prints the admin and demo credentials once.
  3. Builds and starts the stack (skip with -NoStart).
#>
param(
    [switch]$NoStart
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$EnvFile = Join-Path $Root '.env'
$Example = Join-Path $Root '.env.example'
$Utf8NoBom = New-Object System.Text.UTF8Encoding $false

function New-RandomBytes([int]$Count) {
    $bytes = New-Object byte[] $Count
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
    return ,$bytes
}

function New-RandomAlnum([int]$Length) {
    # Letters and digits only: safe inside URLs and .env values.
    $alphabet = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789'
    $builder = New-Object System.Text.StringBuilder
    while ($builder.Length -lt $Length) {
        foreach ($b in (New-RandomBytes 64)) {
            # 248 = 4 * 62: rejection sampling keeps the distribution uniform.
            if ($b -lt 248 -and $builder.Length -lt $Length) {
                [void]$builder.Append($alphabet[$b % 62])
            }
        }
    }
    return $builder.ToString()
}

function New-FernetKey {
    # Fernet keys are urlsafe base64 of 32 random bytes.
    return [Convert]::ToBase64String((New-RandomBytes 32)).Replace('+', '-').Replace('/', '_')
}

if (Test-Path $EnvFile) {
    Write-Host '.env already exists; keeping it (delete it to regenerate secrets).'
    Write-Host 'Your sign-in passwords are in .env. To show them:'
    Write-Host '  Select-String -Path .env -Pattern ''^(ADMIN_USERNAME|ADMIN_PASSWORD|DEMO_PASSWORD)='''
}
else {
    if (-not (Test-Path $Example)) { throw "missing $Example" }
    $values = [ordered]@{
        POSTGRES_PASSWORD = New-RandomAlnum 32
        APP_DB_PASSWORD   = New-RandomAlnum 32
        SECRET_KEY        = New-RandomAlnum 64
        ENCRYPTION_KEY    = New-FernetKey
        ADMIN_PASSWORD    = New-RandomAlnum 20
        DEMO_PASSWORD     = New-RandomAlnum 16
        TARGET_DB_PASSWORD        = New-RandomAlnum 32
        TARGET_DB_READER_PASSWORD = New-RandomAlnum 32
    }
    $lines = [System.IO.File]::ReadAllText($Example, [System.Text.Encoding]::UTF8) -split "`r?`n"
    $adminUser = 'admin'
    $out = foreach ($line in $lines) {
        if ($line -match '^([A-Z_]+)=(.*)$') {
            $key = $Matches[1]
            if ($values.Contains($key)) { "$key=$($values[$key])"; continue }
            if ($key -eq 'DATABASE_URL') { $line.Replace('__generated__', $values['APP_DB_PASSWORD']); continue }
            if ($key -eq 'ADMIN_USERNAME') { $adminUser = $Matches[2] }
        }
        $line
    }
    [System.IO.File]::WriteAllText($EnvFile, ($out -join "`n"), $Utf8NoBom)

    Write-Host 'Created .env with fresh secrets. These credentials are shown only now:'
    Write-Host ("  admin:       {0} / {1}" -f $adminUser, $values['ADMIN_PASSWORD'])
    Write-Host ("  demo users:  privacy_officer, data_steward, product_manager, auditor / {0}" -f $values['DEMO_PASSWORD'])
    Write-Host '(They are also stored in .env, which is gitignored.)'
}

if (-not $NoStart) {
    Push-Location $Root
    try {
        docker compose up -d --build
        if ($LASTEXITCODE -ne 0) { throw "docker compose failed with exit code $LASTEXITCODE" }
    }
    finally { Pop-Location }
    Write-Host 'Athar is starting: http://localhost:8080 (API: http://localhost:8000/api/health)'
    Write-Host ''
    Write-Host 'Next:'
    Write-Host '  1. Load the fictional demo company (once the API is healthy, about a minute):'
    Write-Host '       docker compose exec api python -m app.cli seed-demo'
    Write-Host '  2. Open http://localhost:8080 and sign in as privacy_officer (DEMO_PASSWORD) or admin (ADMIN_PASSWORD).'
    Write-Host '  3. Follow TESTING.md: the six test cases and a short tour.'
}
