# 화면 계정(콘솔 세션 사용자)으로 ps1 하나를 돌린다. ssh(관리자, 세션 0)에서 부른다. run1.ps1 과 같고, 쓰는 자리만 C:\osdbuild\out\run 이다.
# 예약 작업 이름은 hejo-win- 로 시작하고 끝나면 지운다. 다른 예약 작업은 건드리지 않는다.
# usage: runscreen.ps1 -Name <짧은이름> -Script <ps1 경로> [-Arg "<인자>"] [-Wait <초>]   출력: C:\osdbuild\out\run\<Name>.txt
param([Parameter(Mandatory)][string]$Name, [Parameter(Mandatory)][string]$Script, [string]$Arg = "", [int]$Wait = 60)
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$R = "C:\osdbuild\out\run"
New-Item -ItemType Directory -Force $R | Out-Null
$owner = (Get-CimInstance Win32_Process -Filter "Name='explorer.exe'" | Select-Object -First 1 | Invoke-CimMethod -MethodName GetOwner)
if (-not $owner.User) { Write-Output "no explorer owner"; exit 2 }
if (Get-Process LogonUI -ErrorAction SilentlyContinue) { Write-Output "screen locked"; exit 3 }
$uid = if ($owner.Domain) { "$($owner.Domain)\$($owner.User)" } else { $owner.User }
$tn = "hejo-win-$Name"
$out = "$R\$Name.txt"
Remove-Item $out -ErrorAction SilentlyContinue
# 스크립트는 -Out 파일에 UTF-8 로 쓰고 끝에 「__EXIT <코드>」 줄을 붙인다.
$act = New-ScheduledTaskAction -Execute "powershell.exe" -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$Script`" -Out `"$out`" $Arg"
$pr = New-ScheduledTaskPrincipal -UserId $uid -LogonType Interactive -RunLevel Limited
$st = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 10) -MultipleInstances IgnoreNew
Unregister-ScheduledTask -TaskName $tn -Confirm:$false -ErrorAction SilentlyContinue
Register-ScheduledTask -TaskName $tn -Action $act -Principal $pr -Settings $st | Out-Null
Start-ScheduledTask -TaskName $tn
$end = (Get-Date).AddSeconds($Wait)
while ((Get-Date) -lt $end) {
  Start-Sleep -Milliseconds 500
  if ((Test-Path $out) -and (Select-String -Path $out -Pattern "__EXIT" -Quiet)) { break }
}
Unregister-ScheduledTask -TaskName $tn -Confirm:$false -ErrorAction SilentlyContinue
if (Test-Path $out) { Get-Content $out -Encoding UTF8 } else { "no output" }
