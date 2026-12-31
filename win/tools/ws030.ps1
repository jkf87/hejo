# TASK_winlive 화면 시험(runscreen.ps1 로 부른다). 화면이 안 잠기고 마지막 입력 뒤 5분 넘었을 때만 한다.
#   -Part type    : 묶음 exe --typetest(타이핑 칸에 실제 한글 입력기로 넣고 Enter 한 번에 보낸 글 확인. 칸이 맨 앞일 때만 키를 넣음)
#   -Part install : hejo-<판>-setuptest-setup.exe 를 조용히 깐다
#   -Part chatgpt : 시험판 앱을 ChatGPT 모드·글로만 쓰기로 켜고, 말하기 키 두 번 톡톡 → 칸 → 「계산기 열어 줘」 → Enter. 끝나면 계산기를 닫음
#   -Part browser : 크롬 새 창에 공개 페이지 하나를 열어 browser 정보·이름 확인을 읽고 그 창만 닫음
param([Parameter(Mandatory)][string]$Out, [Parameter(Mandatory)][string]$Part, [string]$Ver = "0.3.0-beta11")
$ErrorActionPreference = "Continue"
if (Test-Path "C:\osdbuild\dev.txt") { $env:OSD_DEV_EXE = (Get-Content "C:\osdbuild\dev.txt" | Select-Object -First 1).Trim(); $env:DOTNET_ROOT = "E:\openskydive-win\dotnet" }
$W = "C:\osdbuild"
$guid = "{8B0E6F2C-5D4A-4C55-9A3E-0D2C7A61F7B2}_is1"
$Inst = Get-ItemPropertyValue -LiteralPath "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\$guid" -Name InstallLocation -ErrorAction SilentlyContinue
if (-not $Inst) { $Inst = "$env:LOCALAPPDATA\Programs\hejo-setuptest" }
$Inst = $Inst.TrimEnd('\')
$Exe = "$Inst\hejo-win.exe"
$Stage = "$W\stage\hejo\hejo-win.exe"
$lines = New-Object System.Collections.Generic.List[string]
function Say($s) { $lines.Add([string]$s) }
Add-Type -TypeDefinition 'using System; using System.Runtime.InteropServices; public static class Idle { [StructLayout(LayoutKind.Sequential)] struct LII { public uint cb; public uint t; } [DllImport("user32.dll")] static extern bool GetLastInputInfo(ref LII l); public static double Sec() { var l = new LII(); l.cb = 8; GetLastInputInfo(ref l); return ((uint)Environment.TickCount - l.t) / 1000.0; } [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow(); [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint p); [DllImport("user32.dll")] public static extern bool PostMessage(IntPtr h, uint m, IntPtr w, IntPtr l); }'
function QuietOk { $idle = [Idle]::Sec(); $locked = [bool](Get-Process LogonUI -ErrorAction SilentlyContinue); Say ("idle seconds: " + [math]::Round($idle) + ", locked: " + $locked); return (-not $locked -and $idle -ge 300) }
function FrontProc { $p = 0; [void][Idle]::GetWindowThreadProcessId([Idle]::GetForegroundWindow(), [ref]$p); try { (Get-Process -Id $p).ProcessName } catch { "" } }
try {
if ($Part -eq "type") {
    if (-not (QuietOk)) { Say "skipped: screen locked or recent input" }
    else {
        $t = $Stage
        if ($env:OSD_DEV_EXE) { $t = $env:OSD_DEV_EXE }   # 개발 빌드(.NET 필요)로 시험할 때
        $o = & $t --typetest 2>&1 | ForEach-Object { "$_" } | Where-Object { $_ -match '^\{' }; Say ("typetest: " + ($o -join " "))
    }
}
elseif ($Part -eq "install") {
    $p = Start-Process -FilePath "$W\out\hejo-$Ver-setuptest-setup.exe" -ArgumentList "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART" -PassThru
    if (-not $p.WaitForExit(180000)) { Say "install did not finish" } else { Say ("install exit: " + $p.ExitCode) }
    Say ("installed exe: " + (Test-Path $Exe))
}
elseif ($Part -eq "chatgpt") {
    if (-not (QuietOk)) { Say "skipped: screen locked or recent input" }
    elseif (Get-Process CalculatorApp, Calculator -ErrorAction SilentlyContinue) { Say "skipped: calculator already open" }
    else {
        $sup = "$W\tmp\cg_support"; if (Test-Path $sup) { Remove-Item $sup -Recurse -Force }; New-Item -ItemType Directory -Force $sup | Out-Null
        [IO.File]::WriteAllText("$sup\config.json", '{"mode":"chatgpt","setup_done":true,"voice":"text_only"}')
        $env:HEJO_SUPPORT_DIR = $sup
        $app = Start-Process -FilePath $Exe -PassThru
        try {
            for ($k = 0; $k -lt 150 -and -not (Test-Path "$sup\brain.json"); $k++) { Start-Sleep -Milliseconds 200 }
            Say ("brain.json: " + (Test-Path "$sup\brain.json"))
            Start-Sleep -Seconds 4
            $t0 = Get-Date
            $d = & $Stage --drive-type "계산기 열어 줘" 2>&1 | ForEach-Object { "$_" }
            Say ("drive: " + ($d -join " "))
            for ($k = 0; $k -lt 240 -and -not (Get-Process CalculatorApp, Calculator -ErrorAction SilentlyContinue); $k++) { Start-Sleep -Milliseconds 250 }
            Say ("calculator seen after s: " + [math]::Round(((Get-Date) - $t0).TotalSeconds, 1) + " running=" + [bool](Get-Process CalculatorApp, Calculator -ErrorAction SilentlyContinue))
            Start-Sleep -Seconds 8
            $fin = Get-ChildItem "$sup\runs" -Recurse -File -ErrorAction SilentlyContinue | Select-String -Pattern '"type": ?"finish"' | Select-Object -Last 1
            if ($fin) { try { $j = $fin.Line | ConvertFrom-Json; Say ("finish ok=" + $j.ok + " error=" + $j.error) } catch { Say "finish line not json" } } else { Say "finish: not in runs" }
            $log = Get-Content "$sup\app.log", "$sup\hejo.log" -ErrorAction SilentlyContinue | Select-String -Pattern "타이핑|브레인 caps" | Select-Object -Last 4
            foreach ($l in $log) { Say ("app log: " + $l.Line) }
        } finally {
            foreach ($c in @(Get-Process CalculatorApp, Calculator -ErrorAction SilentlyContinue)) { $null = $c.CloseMainWindow() }
            Start-Sleep -Seconds 2
            foreach ($c in @(Get-Process CalculatorApp, Calculator -ErrorAction SilentlyContinue)) { Stop-Process -Id $c.Id -Force }
            & $Exe --quit | Out-Null
            if (-not $app.WaitForExit(8000)) { Stop-Process -Id $app.Id -Force; Say "app stopped by force" } else { Say "app ended by --quit" }
            Say ("calculator closed: " + (-not (Get-Process CalculatorApp, Calculator -ErrorAction SilentlyContinue)))
        }
    }
}
elseif ($Part -eq "browser") {
    if (-not (QuietOk)) { Say "skipped: screen locked or recent input" }
    else {
        $exe = @("$env:ProgramFiles\Google\Chrome\Application\chrome.exe", "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe", "$env:LOCALAPPDATA\Google\Chrome\Application\chrome.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
        if (-not $exe) { Say "no chrome" } else {
            Start-Process -FilePath $exe -ArgumentList "--new-window", "https://example.com/"
            Start-Sleep -Seconds 5
            $h = [Idle]::GetForegroundWindow(); $fp = FrontProc
            Say ("front: " + $fp)
            if ($fp -eq "chrome") {
                $o = & $Stage --browser-probe 2>&1 | ForEach-Object { "$_" }
                Say ("probe: " + ($o -join " "))
                if ([Idle]::GetForegroundWindow() -eq $h) { [void][Idle]::PostMessage($h, 0x0010, [IntPtr]::Zero, [IntPtr]::Zero); Say "closed our chrome window" } else { Say "front changed: did not close" }
            } else { Say "chrome not in front: nothing read, nothing closed" }
        }
    }
}
elseif ($Part -eq "fix1") {
    # FIX_winlive_1: 한 번의 조용한 때에 (1) 이름 확인 클릭 (2) 깐 앱 로컬 모드(설정 파일)로 진짜 KORMo 과제 하나 (3) 제거
    if (-not (QuietOk)) { Say "skipped: screen locked or recent input" }
    else {
        $chrome = @("$env:ProgramFiles\Google\Chrome\Application\chrome.exe", "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
        # (1) 이름 확인: example.com 시험 창
        Start-Process -FilePath $chrome -ArgumentList "--new-window", "https://example.com/"
        Start-Sleep -Seconds 5
        $h = [Idle]::GetForegroundWindow()
        if ((FrontProc) -eq "chrome") {
            $o = & $Stage --browser-probe 2>&1 | ForEach-Object { "$_" } | Where-Object { $_ -match '^\{' }
            Say ("probe: " + ($o -join " "))
            [void][Idle]::PostMessage($h, 0x0010, [IntPtr]::Zero, [IntPtr]::Zero); Say "closed probe window"
        } else { Say "probe: chrome not in front, skipped" }
        Start-Sleep -Seconds 2
        # (2) 깐 앱을 설정 파일로 로컬 모드에 맞춘다(창 없이)
        $sup = "$env:LOCALAPPDATA\hejo-setuptest"; New-Item -ItemType Directory -Force $sup | Out-Null
        if (Test-Path "$sup\config.json") { Copy-Item "$sup\config.json" "$sup\config.json.bak" -Force }
        [IO.File]::WriteAllText("$sup\config.json", '{"mode":"local","setup_done":true,"local_where":"server","local_server":"http://127.0.0.1:18080/v1","local_model":"KORMo-Web-9B","voice":"murdic"}')
        $plan = & $Exe --setup-plan 2>&1 | ForEach-Object { "$_" } | Where-Object { $_ -match '^\{' }
        try { $pj = $plan | ConvertFrom-Json; Say ("setup-plan start_step=" + $pj.start_step + " mode=" + $pj.mode + " voice_model=" + $pj.voice_model + " turbo=" + $pj.turbo_model + " env_has_model=" + ($pj.brain_env_keys -contains "HEJO_MODEL")) } catch { Say "setup-plan not json" }
        $runs0 = @(Get-ChildItem "$sup\runs" -Recurse -File -ErrorAction SilentlyContinue).Count
        $app = Start-Process -FilePath $Exe -PassThru
        try {
            for ($k = 0; $k -lt 150 -and -not (Test-Path "$sup\brain.json"); $k++) { Start-Sleep -Milliseconds 200 }
            Start-Sleep -Seconds 6
            Start-Process -FilePath $chrome -ArgumentList "--new-window", "https://ko.wikipedia.org/"
            Start-Sleep -Seconds 5
            $cw = [Idle]::GetForegroundWindow()
            if ((FrontProc) -ne "chrome") { Say "kormo: chrome not in front, skipped" }
            else {
                $t0 = Get-Date
                $d = & $Stage --drive-type "위키백과에서 대전광역시 면적 찾아 줘" 2>&1 | ForEach-Object { "$_" } | Where-Object { $_ -match '^\{' }
                Say ("drive: " + ($d -join " "))
                $fin = $null
                for ($k = 0; $k -lt 300 -and -not $fin; $k++) {
                    Start-Sleep -Seconds 1
                    $fin = Get-ChildItem "$sup\runs" -Recurse -File -ErrorAction SilentlyContinue | Where-Object { $_.LastWriteTime -gt $t0 } | Select-String -Pattern '"type": ?"finish"' | Select-Object -Last 1
                }
                Say ("task seconds: " + [math]::Round(((Get-Date) - $t0).TotalSeconds, 1))
                if ($fin) { try { $j = $fin.Line | ConvertFrom-Json; Say ("finish ok=" + $j.ok + " error=" + $j.error + " answer=" + $j.answer + " steps=" + $j.steps) } catch { Say "finish line not json" } } else { Say "finish: none in 300 s" }
                $nm = Get-ChildItem "$sup\runs" -Recurse -File -ErrorAction SilentlyContinue | Where-Object { $_.LastWriteTime -gt $t0 } | Select-String -Pattern "name_mismatch|expect_name" | Measure-Object
                Say ("runs lines with expect_name/name_mismatch: " + $nm.Count)
                if ([Idle]::GetForegroundWindow() -eq $cw -or $true) { [void][Idle]::PostMessage($cw, 0x0010, [IntPtr]::Zero, [IntPtr]::Zero); Say "closed task chrome window" }
            }
        } finally {
            & $Exe --quit | Out-Null
            if (-not $app.WaitForExit(8000)) { Stop-Process -Id $app.Id -Force; Say "app stopped by force" } else { Say "app ended by --quit" }
        }
        # (3) 제거
        $u = "$Inst\unins000.exe"
        $p = Start-Process -FilePath $u -ArgumentList "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART" -PassThru
        if (-not $p.WaitForExit(120000)) { Say "uninstall did not finish" } else { Say ("uninstall exit: " + $p.ExitCode) }
        Start-Sleep -Seconds 3
        Say ("install dir left: " + (Test-Path $Inst) + ", processes left: " + @(Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -and $_.ExecutablePath.StartsWith("$Inst\", [StringComparison]::OrdinalIgnoreCase) }).Count)
    }
}
} catch { Say ("ERROR " + $_) }
$lines.Add("__EXIT 0")
[IO.File]::WriteAllLines($Out, $lines, (New-Object Text.UTF8Encoding($false)))
