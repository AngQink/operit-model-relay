$ErrorActionPreference='Stop'
$user=[Security.Principal.WindowsIdentity]::GetCurrent().Name
$exe=(Get-Command pythonw.exe).Source
$arg='-I "' + (Join-Path $PSScriptRoot 'background.py') + '"'
$a=New-ScheduledTaskAction -Execute $exe -Argument $arg -WorkingDirectory $PSScriptRoot
$l=New-ScheduledTaskTrigger -AtLogOn -User $user
$t=New-ScheduledTaskTrigger -Once -At ((Get-Date).AddMinutes(2)) `
    -RepetitionInterval (New-TimeSpan -Minutes 2)
$t.Repetition.StopAtDurationEnd=$false
$s=New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew `
    -RestartCount 10 -RestartInterval (New-TimeSpan -Minutes 1) -StartWhenAvailable
$p=New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName ModelRelay -Action $a -Trigger @($l,$t) `
    -Settings $s -Principal $p
