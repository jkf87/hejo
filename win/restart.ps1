# (관리자 ssh) 앱을 끄고 빌드한 뒤, 화면 계정에서 앱과 브레인을 다시 켠다. 우리가 켠 hejo-win·브레인 파이썬만 끈다.
param([switch]$NoBrain)
$R = "E:\openskydive-win"
Get-Process hejo-win -ErrorAction SilentlyContinue | Where-Object {
  $_.SessionId -eq 1 -and $_.Path -eq "$R\app\hejo-win.exe"
} | Stop-Process -Force
if (-not $NoBrain) {
  Get-CimInstance Win32_Process -Filter "Name='python.exe' AND SessionId=1" | Where-Object {
    $_.CommandLine -like "*$R\venv\Scripts\python.exe*hejo.cli*serve*"
  } | ForEach-Object { Invoke-CimMethod -InputObject $_ -MethodName Terminate | Out-Null }
}
Start-Sleep 1
# build: wps.sh build.ps1 (BOM 필요)
