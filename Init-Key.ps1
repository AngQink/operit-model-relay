$ErrorActionPreference = 'Stop'
$file = Join-Path $PSScriptRoot 'key.dpapi'
if (Test-Path -LiteralPath $file) { throw 'Key already exists' }
$key = Read-Host 'Enter the same random key as the mobile client' -AsSecureString
if ($key.Length -lt 32) { throw 'Use at least 32 random characters' }
$key | ConvertFrom-SecureString | Out-File -FilePath $file -Encoding ascii -NoClobber
