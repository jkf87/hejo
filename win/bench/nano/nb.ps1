param($Out = "nano.jsonl", $Threads = "")
# 이 PC에 설치한 앱으로 nano 받아쓰기 재기 한 번. 결과는 이 PC 의 osd-install\bench 에만 남는다.
[Console]::OutputEncoding=[Text.Encoding]::UTF8
$app = Get-ItemPropertyValue -LiteralPath "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\{4C1F2A9E-7B3D-4E8A-B6C5-2F9D0E1A3B47}_is1" -Name InstallLocation -ErrorAction SilentlyContinue
if (-not $app) { $app = "$env:LOCALAPPDATA\Programs\hejo" }
$b="$env:USERPROFILE\osd-install\bench"
$env:PYTHONUTF8='1'; $env:PYTHONIOENCODING='utf-8'; $env:PYTHONNOUSERSITE='1'; $env:PYTHONDONTWRITEBYTECODE='1'
$a = @("-s", "$b\nanobench.py", $app, "$b\wav", "$b\$Out"); if ($Threads) { $a += $Threads }
& "$app\python\python.exe" @a 2>&1 | % { "$_" }
