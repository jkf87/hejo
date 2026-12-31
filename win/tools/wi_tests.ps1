# 시험판 설치 파일 시험 — ssh(세션 0) 몫. 화면에 아무것도 띄우지 않는다. 깔린 폴더는 C:\osdbuild\tmp\inst.txt(설치 단계가 씀)에서 읽는다.
#   -Part plan  : --selftest(.NET 없는 PC 흉내), --setup-plan 새 폴더 / 0.1.1 모의 설정
#   -Part brain : 앱이 묶음 파이썬으로 브레인을 켜고, --quit(끝내기와 같은 길)·강제 종료 뒤 브레인이 남지 않는지
#   -Part local : 로컬 모드 끝까지(가짜 서버·가짜 앱), 바깥 연결 0개·codex 실행 0번(local_mode_win.py)
#   -Part board : --setup-board 로 셋업 보드를 굽는다
param([Parameter(Mandatory)][string]$Part)
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$ErrorActionPreference = "Continue"
$W = "C:\osdbuild"; $Inst = (Get-Content "$W\tmp\inst.txt" -Raw -Encoding UTF8).Trim(); $Exe = "$Inst\hejo-win.exe"; $T = "$W\tmp\wt"
New-Item -ItemType Directory -Force $T | Out-Null

# .NET 이 없는 PC 흉내: DOTNET_ROOT 를 지우고 PATH 에서 dotnet 을 뺀다
function NoDotnet {
    foreach ($v in @("DOTNET_ROOT", "DOTNET_ROOT(x86)", "DOTNET_ROOT_X64")) { Remove-Item "Env:\$v" -ErrorAction SilentlyContinue }
    $env:PATH = (($env:PATH -split ";") | Where-Object { $_ -and $_ -notmatch "dotnet" }) -join ";"
}
function Fresh($name) { $d = "$T\$name"; if (Test-Path $d) { Remove-Item $d -Recurse -Force }; New-Item -ItemType Directory -Force $d | Out-Null; return $d }
function RunExe($argList, $sup, $outName, $sec = 60) {
    $env:HEJO_SUPPORT_DIR = $sup
    $o = "$T\$outName.txt"
    $p = Start-Process -FilePath $Exe -ArgumentList $argList -NoNewWindow -PassThru -RedirectStandardOutput $o
    $null = $p.Handle   # 끝난 뒤 ExitCode 를 읽으려면 손잡이를 먼저 잡아 둔다
    if (-not $p.WaitForExit($sec * 1000)) { Stop-Process -Id $p.Id -Force; return ,@("TIMEOUT", "") }
    return ,@($p.ExitCode, [string](Get-Content $o -Encoding UTF8 -Raw))
}
function BrainOf($appPid) { @(Get-CimInstance Win32_Process -Filter "ParentProcessId=$appPid" | Where-Object { $_.Name -eq "python.exe" }) }
function Alive($procId) { [bool](Get-Process -Id $procId -ErrorAction SilentlyContinue) }

NoDotnet
"DOTNET_ROOT set: " + [bool]$env:DOTNET_ROOT + ", dotnet on PATH: " + [bool](Get-Command dotnet -ErrorAction SilentlyContinue) + ", Program Files dotnet exists: " + (Test-Path "$env:ProgramFiles\dotnet\dotnet.exe")

if ($Part -eq "plan") {
    $r = RunExe @("--selftest") (Fresh "st") "selftest"
    "selftest exit=" + $r[0] + " :: " + ((($r[1] -split "`n") | Where-Object { $_ -match "통과|FAIL" }) -join " | ")
    $f = Fresh "planfresh"
    $r = RunExe @("--setup-plan") $f "plan_fresh"
    "plan fresh exit=" + $r[0] + " :: " + $r[1].Trim()
    "plan fresh made config.json: " + (Test-Path "$f\config.json")
    $o = Fresh "planold"
    [IO.File]::WriteAllText("$o\config.json", '{"talk_key":"right_control","stop_key":"esc"}')
    $h0 = (Get-FileHash "$o\config.json").Hash
    $r = RunExe @("--setup-plan") $o "plan_old"
    "plan old exit=" + $r[0] + " :: " + $r[1].Trim()
    "plan old config unchanged: " + ((Get-FileHash "$o\config.json").Hash -eq $h0)
}
elseif ($Part -eq "brain") {
    $before = @(Get-Process python -ErrorAction SilentlyContinue | ForEach-Object Id)
    foreach ($how in @("quit", "kill")) {
        $sup = Fresh "brain_$how"
        [IO.File]::WriteAllText("$sup\config.json", '{"mode":"local","setup_done":true,"local_where":"server","local_server":"http://127.0.0.1:9/v1","voice":"text_only"}')
        $env:HEJO_SUPPORT_DIR = $sup
        $app = Start-Process -FilePath $Exe -PassThru
        $b = @(); for ($k = 0; $k -lt 50 -and $b.Count -eq 0; $k++) { Start-Sleep -Milliseconds 200; $b = BrainOf $app.Id }
        for ($k = 0; $k -lt 50 -and -not (Test-Path "$sup\brain.json"); $k++) { Start-Sleep -Milliseconds 200 }
        if ($b.Count -eq 0) { "$how : brain not started"; Stop-Process -Id $app.Id -Force; continue }
        $bp = $b[0].ProcessId
        "$how : brain pid started, path in bundle: " + ((Get-Item $b[0].ExecutablePath).FullName -eq (Get-Item "$Inst\python\python.exe").FullName) + " (exe " + (Split-Path $b[0].ExecutablePath -Leaf) + ", parent folder " + (Split-Path (Split-Path $b[0].ExecutablePath) -Leaf) + ")" + ", brain.json: " + (Test-Path "$sup\brain.json") + ", cmd tail: " + ($b[0].CommandLine -replace '^.*hejo\.cli', 'hejo.cli')
        $t0 = Get-Date
        if ($how -eq "quit") { $q = RunExe @("--quit") $sup "quit" 10; "quit cmd: " + $q[1].Trim(); $ended = $app.WaitForExit(10000) }
        else { Stop-Process -Id $app.Id -Force; $ended = $app.WaitForExit(5000) }
        for ($k = 0; $k -lt 30 -and (Alive $bp); $k++) { Start-Sleep -Milliseconds 100 }
        "$how : app ended=" + $ended + ", brain alive after=" + (Alive $bp) + ", seconds=" + [math]::Round(((Get-Date) - $t0).TotalSeconds, 1)
        if (Alive $bp) { Stop-Process -Id $bp -Force }
        "$how : brain.log tail: " + ((Get-Content "$sup\brain.log" -Encoding UTF8 -ErrorAction SilentlyContinue | Select-Object -Last 2) -join " / ")
    }
    $Ifull = (Get-Item $Inst).FullName
    $left = @(Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -and (Test-Path $_.ExecutablePath) -and (Get-Item $_.ExecutablePath).FullName.StartsWith($Ifull, [StringComparison]::OrdinalIgnoreCase) })
    "processes from install dir left: " + $left.Count
    $after = @(Get-Process python -ErrorAction SilentlyContinue | ForEach-Object Id)
    "other python before/after same: " + ((Compare-Object $before $after -ErrorAction SilentlyContinue) -eq $null)
}
elseif ($Part -eq "local") {
    $env:PYTHONIOENCODING = "utf-8"
    $d = Fresh "local"
    & "$Inst\python\python.exe" -s "$W\repo\win\tools\local_mode_win.py" $Inst "$W\repo\brain\tests" $d 2>&1 | ForEach-Object { "$_" } | Select-Object -Last 15
    "local exit: $LASTEXITCODE"
}
elseif ($Part -eq "board") {
    $r = RunExe @("--setup-board", "$W\out\setup_board_win.png") (Fresh "board") "board" 120
    "board exit=" + $r[0] + ", file: " + (Test-Path "$W\out\setup_board_win.png")
}
