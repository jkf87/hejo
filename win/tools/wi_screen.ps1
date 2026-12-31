# 시험판 설치 파일 시험 — 화면 계정 몫(runscreen.ps1 로 부른다). 누르기·타자·스위치 바꾸기는 하지 않는다.
#   -Part install   : hejo-0.3.0-beta11-setuptest-setup.exe 를 조용히 깐다(%LOCALAPPDATA%\Programs\hejo-setuptest)
#   -Part shot      : 셋업 창을 한 번 띄워 그 창만 찍고(PrintWindow) 10초 안에 닫는다(--quit)
#   -Part probe     : Codex 후보(판·수정 시각), murdic 모델 파일, 마지막 입력 뒤 지난 초(경로는 %LOCALAPPDATA% 등으로 줄여 찍음)
#   -Part chatgpt   : 화면이 안 잠기고 5분 넘게 입력이 없을 때만. ChatGPT 모드로 앱을 켜고 글로 「계산기 열어 줘」 한 과제, 끝나면 계산기를 닫음
#   -Part voice     : 같은 조건. 묶음 파이썬으로 녹음 파일 하나를 받아쓰기(murdic 모델을 읽는지). 마이크는 켜지 않음
#   -Part uninstall : 조용히 지우고 남은 것(폴더·시작 메뉴·제거 등록·Run 값·프로세스)을 본다
param([Parameter(Mandatory)][string]$Out, [Parameter(Mandatory)][string]$Part)
$ErrorActionPreference = "Continue"
$W = "C:\osdbuild"
$guid = "{8B0E6F2C-5D4A-4C55-9A3E-0D2C7A61F7B2}_is1"
$Inst = Get-ItemPropertyValue -LiteralPath "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\$guid" -Name InstallLocation -ErrorAction SilentlyContinue
if (-not $Inst) { $Inst = "$env:LOCALAPPDATA\Programs\hejo-setuptest" }
$Inst = $Inst.TrimEnd('\')
$Exe = "$Inst\hejo-win.exe"
$lines = New-Object System.Collections.Generic.List[string]
function Say($s) { $lines.Add([string]$s) }
Add-Type -TypeDefinition 'using System; using System.Runtime.InteropServices; public static class Idle { [StructLayout(LayoutKind.Sequential)] struct LII { public uint cb; public uint t; } [DllImport("user32.dll")] static extern bool GetLastInputInfo(ref LII l); public static double Sec() { var l = new LII(); l.cb = 8; GetLastInputInfo(ref l); return ((uint)Environment.TickCount - l.t) / 1000.0; } }'
function QuietOk { $idle = [Idle]::Sec(); $locked = [bool](Get-Process LogonUI -ErrorAction SilentlyContinue); Say ("idle seconds: " + [math]::Round($idle) + ", locked: " + $locked); return (-not $locked -and $idle -ge 300) }
function Leftovers {
    Say ("install dir: " + (Test-Path $Inst))
    Say ("start menu: " + (Test-Path "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\hejo-setuptest"))
    Say ("uninstall key: " + (Test-Path "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\$guid"))
    $run = (Get-ItemProperty "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run" -ErrorAction SilentlyContinue)."hejo-setuptest"
    Say ("run value: " + [bool]$run)
    $pp = @(Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -and $_.ExecutablePath.StartsWith("$Inst\", [StringComparison]::OrdinalIgnoreCase) })
    Say ("processes from install dir: " + $pp.Count)
    Say ("support dir (hejo-setuptest): " + (Test-Path "$env:LOCALAPPDATA\hejo-setuptest"))
}
try {
if ($Part -eq "install") {
    $setup = "$W\out\hejo-0.3.0-beta11-setuptest-setup.exe"
    $t0 = Get-Date
    $p = Start-Process -FilePath $setup -ArgumentList "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/LOG=`"$W\out\run\install_log.txt`"" -PassThru
    if (-not $p.WaitForExit(120000)) { Say "setup did not finish in 120 s"; Say ("consent.exe running: " + [bool](Get-Process consent -ErrorAction SilentlyContinue)) }
    else { Say ("setup exit: " + $p.ExitCode + " in " + [int]((Get-Date) - $t0).TotalSeconds + " s") }
    Say ("consent.exe running: " + [bool](Get-Process consent -ErrorAction SilentlyContinue))
    Leftovers
    Say ("files: " + @(Get-ChildItem $Inst -Recurse -File).Count + ", MB: " + [math]::Round((Get-ChildItem $Inst -Recurse -File | Measure-Object Length -Sum).Sum / 1MB, 1))
    foreach ($f in @("hejo-win.exe", "python\python.exe", "brain\hejo\cli.py", "voice\hejo_voice.py", "voice\win\hejo_voice_win.py", "models.json", "THIRD_PARTY_LICENSES.txt", "support_name.txt", "unins000.exe")) { Say ("  " + $f + ": " + (Test-Path "$Inst\$f")) }
    if (Test-Path $Exe) { Say ("product: " + (Get-Item -LiteralPath $Exe).VersionInfo.ProductName) }
    if (Test-Path "$Inst\support_name.txt") { Say ("  support_name: " + (Get-Content "$Inst\support_name.txt" -Raw).Trim()) }
    [IO.File]::WriteAllText("$W\tmp\inst.txt", $Inst)
}
elseif ($Part -eq "shot") {
    Add-Type -ReferencedAssemblies System.Drawing -TypeDefinition @"
using System; using System.Drawing; using System.Runtime.InteropServices; using System.Collections.Generic;
public static class Shot {
  public delegate bool EnumProc(IntPtr h, IntPtr l);
  [DllImport("user32.dll")] static extern bool EnumWindows(EnumProc f, IntPtr l);
  [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
  [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr h);
  [DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr h, out RECT r);
  [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr h);
  [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
  [DllImport("user32.dll")] static extern IntPtr SetProcessDpiAwarenessContext(IntPtr v);
  [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern int GetWindowText(IntPtr h, System.Text.StringBuilder s, int n);
  public struct RECT { public int L, T, R, B; }
  public static void Dpi() { SetProcessDpiAwarenessContext((IntPtr)(-4)); }
  public static List<string> Windows(uint pid) {
    var o = new List<string>();
    EnumWindows(delegate(IntPtr h, IntPtr l) { uint p; GetWindowThreadProcessId(h, out p); if (p == pid && IsWindowVisible(h)) { RECT r; GetWindowRect(h, out r); var sb = new System.Text.StringBuilder(200); GetWindowText(h, sb, 200); o.Add(h.ToInt64() + "|" + (r.R - r.L) + "x" + (r.B - r.T) + "|" + sb); } return true; }, IntPtr.Zero);
    return o;
  }
  public static string Save(long hw, string path) {
    var h = (IntPtr)hw; RECT r; GetWindowRect(h, out r);
    // 창 사각형만 화면에서 복사한다(PrintWindow 는 검은 그림이었다). 전체 화면은 찍지 않는다.
    SetForegroundWindow(h);
    System.Threading.Thread.Sleep(300);
    // 셋업 창이 맨 앞이 아니면 찍지 않는다(FIX_wininst_1: 맨 앞이 아니어서 다른 앱의 개인 화면이 찍혔다)
    if (GetForegroundWindow() != h) return "not foreground, not captured";
    using (var bmp = new Bitmap(r.R - r.L, r.B - r.T)) { using (var g = Graphics.FromImage(bmp)) { g.CopyFromScreen(r.L, r.T, 0, 0, new Size(r.R - r.L, r.B - r.T)); } bmp.Save(path); }
    return (r.R - r.L) + "x" + (r.B - r.T);
  }
}
"@
    [Shot]::Dpi()
    $sup = "$W\tmp\shot_support"; if (Test-Path $sup) { Remove-Item $sup -Recurse -Force }; New-Item -ItemType Directory -Force $sup | Out-Null
    $env:HEJO_SUPPORT_DIR = $sup
    $t0 = Get-Date
    $p = Start-Process -FilePath $Exe -PassThru
    $hit = $null
    try {
    for ($k = 0; $k -lt 30 -and -not $hit; $k++) {
        Start-Sleep -Milliseconds 200
        $hit = [Shot]::Windows([uint32]$p.Id) | Where-Object { $_ -like "*셋업*" -or $_ -like "*setup*" } | Select-Object -First 1
    }
    Say ("windows: " + (([Shot]::Windows([uint32]$p.Id)) -join " ; "))
    if ($hit) { Start-Sleep -Milliseconds 700; Say ("saved " + [Shot]::Save([long]$hit.Split("|")[0], "$W\out\setup_window.png")) } else { Say "setup window not found" }
    } catch { Say ("ERROR in shot " + $_) }
    finally {
        # 무슨 일이 있어도 창을 닫는다
        & $Exe --quit | Out-Null
        if (-not $p.WaitForExit(4000)) { Stop-Process -Id $p.Id -Force; Say "quit did not end app; stopped" } else { Say "app ended by --quit" }
    }
    Say ("open seconds: " + [math]::Round(((Get-Date) - $t0).TotalSeconds, 1))
    Say ("config written in temp support: " + (Test-Path "$sup\config.json"))
}
elseif ($Part -eq "probe") {
    Say ("idle seconds: " + [math]::Round([Idle]::Sec()))
    function Short($p) { $p.Replace($env:LOCALAPPDATA, "%LOCALAPPDATA%").Replace($env:APPDATA, "%APPDATA%") }
    $c = @()
    $c += @(Get-ChildItem "$env:LOCALAPPDATA\OpenAI\Codex\bin\*\codex.exe" -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending | ForEach-Object FullName)
    $c += "$env:APPDATA\npm\node_modules\@openai\codex\node_modules\@openai\codex-win32-x64\vendor\x86_64-pc-windows-msvc\bin\codex.exe"
    $c += "$env:APPDATA\npm\node_modules\@openai\codex\vendor\x86_64-pc-windows-msvc\codex\codex.exe"
    $c += "$env:LOCALAPPDATA\OpenAI\Codex\bin\codex.exe"
    $c += "E:\openskydive-win\codex\codex.exe"
    $c += @(Get-ChildItem "E:\openskydive-win\codex" -Recurse -Filter codex.exe -ErrorAction SilentlyContinue | ForEach-Object FullName)
    foreach ($x in ($c | Select-Object -Unique)) {
        if (-not (Test-Path $x)) { Say ("missing  " + (Short $x)); continue }
        $v = (& $x --version 2>&1 | Select-Object -First 1)
        Say ("found    " + (Short $x) + " | " + (Get-Item $x).LastWriteTime.ToString("yyyy-MM-dd") + " | " + $v)
    }
    $md = "$env:LOCALAPPDATA\murdic\models\faster-whisper-small"
    foreach ($f in @("config.json", "tokenizer.json", "vocabulary.txt", "model.bin")) { Say ("murdic " + $f + ": " + $(if (Test-Path "$md\$f") { (Get-Item "$md\$f").Length } else { "none" })) }
    Say ("OSD_MURDIC_DATA set: " + [bool]$env:OSD_MURDIC_DATA)
    Say ("voice wavs: " + (@(Get-ChildItem E:\openskydive-win\voice-wav -File -ErrorAction SilentlyContinue | Select-Object -First 5 | ForEach-Object { $_.Name + " " + $_.Length }) -join "; "))
}
elseif ($Part -eq "plan") {
    # 화면 계정에서 --setup-plan(새 설정 폴더). Codex·받아쓰기 모델 찾기는 계정마다 다르다.
    $sup = "$W\tmp\plan_support"; if (Test-Path $sup) { Remove-Item $sup -Recurse -Force }; New-Item -ItemType Directory -Force $sup | Out-Null
    $env:HEJO_SUPPORT_DIR = $sup
    $o = "$W\tmp\plan_screen.txt"
    $p = Start-Process -FilePath $Exe -ArgumentList "--setup-plan" -NoNewWindow -PassThru -RedirectStandardOutput $o; $null = $p.Handle
    if (-not $p.WaitForExit(30000)) { Stop-Process -Id $p.Id -Force; Say "plan timeout" } else { Say ("plan exit=" + $p.ExitCode) }
    $j = Get-Content $o -Raw -Encoding UTF8 | ConvertFrom-Json
    Say ("start_step=" + $j.start_step + " codex_found=" + $j.codex_found + " codex_version=" + $j.codex_version + " murdic_model=" + $j.murdic_model + " mic_allowed=" + $j.mic_allowed + " bundled_brain=" + $j.bundled_brain + " other_hejo=" + $j.other_hejo)
    Remove-Item $sup, $o -Recurse -Force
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
            for ($k = 0; $k -lt 100 -and -not (Test-Path "$sup\brain.json"); $k++) { Start-Sleep -Milliseconds 200 }
            Say ("brain.json: " + (Test-Path "$sup\brain.json"))
            $env:PYTHONPATH = "$Inst\brain"; $env:HEJO_CONN = "$sup\brain.json"; $env:PYTHONIOENCODING = "utf-8"; $env:PYTHONDONTWRITEBYTECODE = "1"
            Start-Sleep -Seconds 2   # 앱이 브레인에 붙을 시간
            $t0 = Get-Date
            $r = & "$Inst\python\python.exe" -B -s -m hejo.cli run "계산기 열어 줘" --timeout 150 2>&1 | ForEach-Object { "$_" }
            Say ("task seconds: " + [math]::Round(((Get-Date) - $t0).TotalSeconds, 1))
            $txt = ($r | Where-Object { $_ -notmatch '^\d{10}\.\d+ ' }) -join "`n"
            try { $j = $txt.Substring($txt.IndexOf("{")) | ConvertFrom-Json; Say ("finish ok=" + $j.ok + " error=" + $j.error + " answer=" + $j.answer + " steps=" + $j.steps + " model_calls=" + $j.model_calls + " backend=" + $j.backend) }
            catch { Say ("no finish json; last: " + (($r | Select-Object -Last 3) -join " / ")) }
            Say ("calculator running: " + [bool](Get-Process CalculatorApp, Calculator -ErrorAction SilentlyContinue))
            Say ("codex used (brain children seen in log): " + [bool](Select-String -Path "$sup\brain.log" -Pattern "app-server" -Quiet -ErrorAction SilentlyContinue))
        } finally {
            foreach ($c in @(Get-Process CalculatorApp, Calculator -ErrorAction SilentlyContinue)) { $null = $c.CloseMainWindow() }
            Start-Sleep -Seconds 2
            foreach ($c in @(Get-Process CalculatorApp, Calculator -ErrorAction SilentlyContinue)) { Stop-Process -Id $c.Id -Force }
            for ($k = 0; $k -lt 20 -and (Get-Process CalculatorApp, Calculator -ErrorAction SilentlyContinue); $k++) { Start-Sleep -Milliseconds 250 }
            Say ("calculator closed: " + (-not (Get-Process CalculatorApp, Calculator -ErrorAction SilentlyContinue)))
            Remove-Item Env:\PYTHONPATH, Env:\HEJO_CONN -ErrorAction SilentlyContinue
            & $Exe --quit | Out-Null
            if (-not $app.WaitForExit(6000)) { Stop-Process -Id $app.Id -Force; Say "app stopped by force" } else { Say "app ended by --quit" }
            $left = @(Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -and $_.ExecutablePath.StartsWith("$Inst\", [StringComparison]::OrdinalIgnoreCase) })
            Say ("processes from install dir left: " + $left.Count + ", codex left: " + @(Get-CimInstance Win32_Process -Filter "Name='codex.exe'" | Where-Object { $_.CommandLine -match "app-server" }).Count)
        }
    }
}
elseif ($Part -eq "voice") {
    if (-not (QuietOk)) { Say "skipped: screen locked or recent input" }
    else {
        $wav = "E:\openskydive-win\voice-wav\00_calc.wav"
        $env:PYTHONIOENCODING = "utf-8"; $env:PYTHONDONTWRITEBYTECODE = "1"
        $code = "import sys, json; sys.path[:0] = [r'$Inst\voice\win']; import hejo_voice_win as v; r = v.transcribe(r'$wav'); print(json.dumps({'text': r.get('text'), 'ms': r.get('ms'), 'load_ms': v.load_ms, 'device': v.device}, ensure_ascii=False))"
        $t0 = Get-Date
        $o = & "$Inst\python\python.exe" -B -s -c $code 2>&1 | ForEach-Object { "$_" }
        Say ("voice seconds: " + [math]::Round(((Get-Date) - $t0).TotalSeconds, 1))
        Say ("voice out: " + (($o | Select-Object -Last 2) -join " / "))
    }
}
elseif ($Part -eq "uninstall") {
    $u = "$Inst\unins000.exe"
    $p = Start-Process -FilePath $u -ArgumentList "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART" -PassThru
    if (-not $p.WaitForExit(120000)) { Say "uninstall did not finish in 120 s" } else { Say ("uninstall exit: " + $p.ExitCode) }
    Start-Sleep -Seconds 3   # 제거기는 임시 복사본으로 다시 돌아 폴더를 지운다
    Leftovers
}
} catch { Say ("ERROR " + $_) }
$lines.Add("__EXIT 0")
[IO.File]::WriteAllLines($Out, $lines, (New-Object Text.UTF8Encoding($false)))
