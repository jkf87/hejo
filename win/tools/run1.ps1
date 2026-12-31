# 화면 계정(콘솔 세션 사용자)으로 명령 하나를 돌린다. ssh(관리자, 세션 0)에서 부른다.
# 예약 작업 이름은 hejo-win- 로 시작한다. 다른 예약 작업은 건드리지 않는다.
# usage: run1.ps1 -Name <짧은이름> -Cmd "<cmd.exe 명령줄>" [-Wait <초>]   출력: E:\openskydive-win\out\<Name>.txt
param([Parameter(Mandatory)][string]$Name, [Parameter(Mandatory)][string]$Cmd, [int]$Wait = 0)
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$R = "E:\openskydive-win"
New-Item -ItemType Directory -Force "$R\out" | Out-Null
$owner = (Get-CimInstance Win32_Process -Filter "Name='explorer.exe'" | Select-Object -First 1 | Invoke-CimMethod -MethodName GetOwner)
if (-not $owner.User) { Write-Output "no explorer owner"; exit 2 }
$uid = if ($owner.Domain) { "$($owner.Domain)\$($owner.User)" } else { $owner.User }
$tn = "hejo-win-$Name"
$out = "$R\out\$Name.txt"
Remove-Item $out -ErrorAction SilentlyContinue
$bat = "$R\out\$Name.cmd"
"@echo off`r`nchcp 65001 >nul`r`n$Cmd > `"$out`" 2>&1`r`necho __EXIT %ERRORLEVEL% >> `"$out`"" | Set-Content -Encoding Default $bat
$act = New-ScheduledTaskAction -Execute "cmd.exe" -Argument "/c `"$bat`""
$pr = New-ScheduledTaskPrincipal -UserId $uid -LogonType Interactive -RunLevel Limited
$st = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Hours 12) -MultipleInstances IgnoreNew
Unregister-ScheduledTask -TaskName $tn -Confirm:$false -ErrorAction SilentlyContinue
Register-ScheduledTask -TaskName $tn -Action $act -Principal $pr -Settings $st | Out-Null
Start-ScheduledTask -TaskName $tn
if ($Wait -gt 0) {
  $end = (Get-Date).AddSeconds($Wait)
  while ((Get-Date) -lt $end) {
    Start-Sleep -Milliseconds 500
    if ((Test-Path $out) -and (Select-String -Path $out -Pattern "__EXIT" -Quiet)) { break }
  }
  if (Test-Path $out) { Get-Content $out -Encoding UTF8 }
}
