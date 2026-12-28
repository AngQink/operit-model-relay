$ErrorActionPreference='Stop'
Set-Location $PSScriptRoot
& 'python.exe' -I "$PSScriptRoot\background.py" --manual
exit $LASTEXITCODE
