using System.Diagnostics;
using System.Net.Http;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using Microsoft.Win32;

namespace OsdWin;

// 셋업과 두 모드(규격: PACKAGE_CONTRACT.md 2·3·6·7·8절). 맥 SetupModel.swift 와 같은 이름·값을 쓴다.

/// 셋업 단계. 이름·순서는 맥과 같다. 윈도우는 설치기가 자리를 정하므로 move 를 쓰지 않는다.
enum SetupStep { mode, perms, model, voice, tryit, done }

static class Steps
{
    public static readonly SetupStep[] Shown = { SetupStep.mode, SetupStep.perms, SetupStep.model, SetupStep.voice, SetupStep.tryit };
    public static string Name(SetupStep s) => s.ToString();
    public static SetupStep? Parse(string s) => Enum.TryParse<SetupStep>(s ?? "", out var v) && v.ToString() == s ? v : null;

    /// 어디서 시작할지(맥 SetupStep.start 와 같은 순수 함수). 새 설치 mode, 끝났으면 done, 다시 켬 setup_step, 그 밖 perms.
    public static SetupStep Start(SetupState c)
    {
        if (c.Mode == null) return SetupStep.mode;
        if (c.SetupDone) return SetupStep.done;
        if (Parse(c.SetupStepName) is SetupStep st) return st;
        return SetupStep.perms;
    }
    public static SetupStep Next(SetupStep s) => s switch
    {
        SetupStep.mode => SetupStep.perms, SetupStep.perms => SetupStep.model, SetupStep.model => SetupStep.voice,
        SetupStep.voice => SetupStep.tryit, _ => SetupStep.done,
    };
}

/// config.json 의 셋업·모드 키(2절). 저장할 때 모르는 키는 지우지 않는다.
class SetupState
{
    public string Mode;              // "chatgpt" | "local" | null(아직 안 고름)
    public bool SetupDone;
    public string SetupStepName;
    public string LocalWhere;        // "this_pc" | "server"
    public string LocalServer;
    public string LocalModel;
    public string Voice;             // "murdic"(받아쓰기 켬, 옛 이름 그대로) | "own" | "text_only"
    public bool? BrainAutostart;     // null = 묶음 안에 브레인이 있으면 켬

    public static readonly string[] Modes = { "chatgpt", "local" };
    public bool Local => Mode == "local";

    /// 파일 내용(없으면 null)으로 읽는다. 순수 함수(시험용).
    public static SetupState From(string json)
    {
        var s = new SetupState();
        if (json == null) return s;                       // 새 설치: setup_done false, mode 없음
        JsonObject o = null;
        try { o = JsonNode.Parse(json) as JsonObject; } catch { }
        if (o == null) return s;
        string Str(string k) => o[k] is JsonValue v && v.TryGetValue(out string x) ? x : null;
        s.Mode = Str("mode");
        if (s.Mode != null && !Modes.Contains(s.Mode)) s.Mode = null;   // 모르는 값은 없는 것으로
        bool hasDone = o["setup_done"] is JsonValue dv && dv.TryGetValue(out bool _);
        s.SetupDone = hasDone && o["setup_done"].GetValue<bool>();
        // 0.1.1 에서 이어지는 사람: mode 와 setup_done 이 둘 다 없으면 chatgpt, 셋업 끝남
        if (!o.ContainsKey("mode") && !hasDone) { s.Mode = "chatgpt"; s.SetupDone = true; }
        s.SetupStepName = Str("setup_step");
        s.LocalWhere = Str("local_where");
        s.LocalServer = Str("local_server");
        s.LocalModel = Str("local_model");
        s.Voice = Str("voice");
        if (o["brain_autostart"] is JsonValue ba && ba.TryGetValue(out bool b)) s.BrainAutostart = b;
        return s;
    }
    public static SetupState Load() => From(File.Exists(Paths.Config) ? SafeRead(Paths.Config) : null);
    static string SafeRead(string p) { try { return File.ReadAllText(p); } catch { return null; } }

    /// 키만 바꿔 쓴다. 값이 null 이면 그 키를 지운다. 다른 키는 그대로 둔다.
    public static void Save(Dictionary<string, JsonNode> changes)
    {
        lock (typeof(SetupState))
        {
            JsonObject o = null;
            try { if (File.Exists(Paths.Config)) o = JsonNode.Parse(File.ReadAllText(Paths.Config)) as JsonObject; } catch { }
            o = Merge(o, changes);
            var tmp = Paths.Config + ".tmp";
            File.WriteAllText(tmp, o.ToJsonString(new JsonSerializerOptions { WriteIndented = true }), new UTF8Encoding(false));
            File.Move(tmp, Paths.Config, true);
        }
    }
    public static JsonObject Merge(JsonObject o, Dictionary<string, JsonNode> changes)
    {
        o ??= new JsonObject();
        foreach (var (k, v) in changes) { if (v == null) o.Remove(k); else o[k] = v.DeepClone(); }
        return o;
    }
}

/// 마이크 권한(윈도우 설정 › 개인 정보 및 보안 › 마이크). 레지스트리 값만 읽는다. 앱은 스위치를 켜지 않는다.
static class Mic
{
    public const string SettingsUri = "ms-settings:privacy-microphone";
    const string Key = @"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone";

    /// 기기 전체(HKLM)·이 사용자(HKCU)·데스크톱 앱(HKCU NonPackaged) 셋 중 하나라도 Deny 면 막힘. 값이 없으면 기본(허용)으로 본다.
    public static bool Allowed(string device, string user, string desktopApps) =>
        !IsDeny(device) && !IsDeny(user) && !IsDeny(desktopApps);
    static bool IsDeny(string v) => string.Equals(v, "Deny", StringComparison.OrdinalIgnoreCase);

    public static (string device, string user, string desktop) Read()
    {
        static string R(RegistryKey root, string sub)
        {
            try { using var k = root.OpenSubKey(sub); return k?.GetValue("Value") as string; } catch { return null; }
        }
        return (R(Registry.LocalMachine, Key), R(Registry.CurrentUser, Key), R(Registry.CurrentUser, Key + @"\NonPackaged"));
    }
    public static bool Check() { var (a, b, c) = Read(); return Allowed(a, b, c); }
    public static void OpenSettings() { try { Process.Start(new ProcessStartInfo(SettingsUri) { UseShellExecute = true }); } catch { } }
}

/// Codex 찾기와 로그인 확인(8절). 비밀번호·토큰은 묻지도 읽지도 않는다(`codex login status` 의 끝값과 첫 줄만 본다).
static class CodexCheck
{
    public const string DownloadUrl = "https://chatgpt.com/download";

    /// 브레인이 쓰는 꼴(app-server, 막히면 exec 의 --no-read-memories 등)로 과제를 끝까지 돌려 본 판(FIX_wininst_1, 2026-12-28 윈도우).
    /// 0.180.0-alpha.5.1(Codex 스토어 앱 안, E:\openskydive-win\codex): 됨. 0.165.0-alpha.1.2(Codex 앱 bin\<해시>, 2026-10-28): app-server 가 안 되고
    /// exec 가 「unexpected argument '--no-read-memories'」로 실패. 그래서 최소 판은 확인한 0.180.0 이다.
    public static readonly Version MinVersion = new(0, 180, 0);

    /// 찾는 순서(FIX_wininst_1): HEJO_CODEX → Codex 스토어 앱 안(app\resources\codex.exe, 새 판부터)
    /// → Codex 앱 %LOCALAPPDATA%\OpenAI\Codex\bin\<해시>\codex.exe(수정 시각이 새것부터) → ChatGPT 데스크톱 앱 안 → 새 npm 자리 → 옛 npm 자리
    /// → Codex 앱 옛 실행 파일 bin\codex.exe. 판이 MinVersion 보다 낮거나 --version 이 안 되면 Pick 이 건너뛴다.
    /// listBins(폴더) = 그 폴더 바로 아래 하위 폴더들의 codex.exe 와 수정 시각, storeRoots() = OpenAI.Codex 스토어 꾸러미 폴더(시험에서 바꿔 끼운다).
    public static List<string> Candidates(Func<string, string> env, Func<string, IEnumerable<(string path, DateTime mtime)>> listBins = null,
                                          Func<IEnumerable<string>> storeRoots = null)
    {
        listBins ??= ListBins; storeRoots ??= StoreRoots;
        var c = new List<string>();
        var e = env("HEJO_CODEX");
        if (!string.IsNullOrEmpty(e)) c.Add(e);
        c.AddRange(storeRoots().Select(r => Path.Combine(r, "app", "resources", "codex.exe")));
        var local = env("LOCALAPPDATA") ?? ""; var roaming = env("APPDATA") ?? "";
        var appBin = Path.Combine(local, "OpenAI", "Codex", "bin");
        c.AddRange(listBins(appBin).OrderByDescending(x => x.mtime).Select(x => x.path));
        foreach (var root in new[] { Path.Combine(local, "Programs", "ChatGPT"), Path.Combine(local, "ChatGPT") })
        {
            c.Add(Path.Combine(root, "resources", "codex-cli", "bin", "codex.exe"));
            c.Add(Path.Combine(root, "resources", "codex.exe"));
        }
        // npm 전역 설치: @openai/codex 꾸러미 안의 원래 실행 파일(codex.cmd 는 node 가 필요해 쓰지 않는다)
        var npms = new[] { Path.Combine(roaming, "npm"), Path.Combine(local, "npm") };
        foreach (var npm in npms)
            c.Add(Path.Combine(npm, "node_modules", "@openai", "codex", "node_modules", "@openai", "codex-win32-x64", "vendor", "x86_64-pc-windows-msvc", "bin", "codex.exe"));
        foreach (var npm in npms)
        {
            var v = Path.Combine(npm, "node_modules", "@openai", "codex", "vendor", "x86_64-pc-windows-msvc");
            c.Add(Path.Combine(v, "codex", "codex.exe"));
            c.Add(Path.Combine(v, "bin", "codex.exe"));
        }
        c.Add(Path.Combine(appBin, "codex.exe"));
        return c.Distinct(StringComparer.OrdinalIgnoreCase).ToList();
    }

    /// Codex 스토어 앱(OpenAI.Codex_<판>_x64__…) 꾸러미 폴더. 사용자 레지스트리의 PackageRootFolder 를 읽는다(관리자 권한 없음,
    /// WindowsApps 폴더는 목록을 볼 수 없지만 안의 파일은 실행할 수 있다). 판이 높은 것부터.
    public static IEnumerable<string> StoreRoots()
    {
        var o = new List<(Version v, string root)>();
        try
        {
            using var k = Microsoft.Win32.Registry.CurrentUser.OpenSubKey(@"Software\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion\AppModel\Repository\Packages");
            foreach (var name in k?.GetSubKeyNames() ?? Array.Empty<string>())
            {
                if (!name.StartsWith("OpenAI.Codex_", StringComparison.OrdinalIgnoreCase)) continue;
                using var sk = k.OpenSubKey(name);
                if (sk?.GetValue("PackageRootFolder") is string root && Version.TryParse(name.Split('_')[1], out var v)) o.Add((v, root));
            }
        }
        catch { }
        return o.OrderByDescending(x => x.v).Select(x => x.root).ToList();
    }

    static IEnumerable<(string, DateTime)> ListBins(string dir)
    {
        try { return Directory.GetDirectories(dir).Select(d => Path.Combine(d, "codex.exe")).Where(File.Exists).Select(p => (p, File.GetLastWriteTimeUtc(p))).ToList(); }
        catch { return Array.Empty<(string, DateTime)>(); }
    }

    /// 「codex-cli 0.165.0-alpha.1.2」 → 0.165.0. 못 읽으면 null.
    public static Version ParseVersion(string s)
    {
        var m = System.Text.RegularExpressions.Regex.Match(s ?? "", @"codex-cli\s+(\d+)\.(\d+)\.(\d+)");
        return m.Success ? new Version(int.Parse(m.Groups[1].Value), int.Parse(m.Groups[2].Value), int.Parse(m.Groups[3].Value)) : null;
    }

    /// 있는 후보 중 판이 MinVersion 이상인 첫 것. version(경로) = 「--version」 출력(못 돌리면 null).
    public static string Pick(IEnumerable<string> cands, Func<string, bool> exists, Func<string, string> version)
    {
        foreach (var p in cands)
        {
            if (!exists(p)) continue;
            var v = ParseVersion(version(p));
            if (v != null && v >= MinVersion) return p;
            Log.W($"Codex 건너뜀(판 {(v?.ToString() ?? "모름")}, 최소 {MinVersion}): {Path.GetFileName(Path.GetDirectoryName(p))}\\codex.exe");
        }
        return null;
    }

    static readonly Dictionary<string, (DateTime, string)> verCache = new(StringComparer.OrdinalIgnoreCase);
    /// 「codex --version」, 시간 제한 5초. 같은 파일(수정 시각까지 같음)은 다시 돌리지 않는다.
    public static string VersionOf(string bin)
    {
        try
        {
            var mt = File.GetLastWriteTimeUtc(bin);
            lock (verCache) if (verCache.TryGetValue(bin, out var hit) && hit.Item1 == mt) return hit.Item2;
            var psi = new ProcessStartInfo(bin) { UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = true, RedirectStandardError = true, RedirectStandardInput = true };
            psi.ArgumentList.Add("--version");
            using var p = Process.Start(psi);
            p.StandardInput.Close();
            var o = p.StandardOutput.ReadToEndAsync();
            if (!p.WaitForExit(5000)) { try { p.Kill(true); } catch { } return null; }
            var r = o.Result.Trim();
            lock (verCache) verCache[bin] = (mt, r);
            return r;
        }
        catch { return null; }
    }

    public static string Find() => Pick(Candidates(Environment.GetEnvironmentVariable), File.Exists, VersionOf);

    public enum State { Missing, LoggedOut, LoggedIn, Unknown }

    /// 끝값과 「Logged in」 여부만 본다. 출력을 기록하지 않는다(맥 CodexCheck.parse 와 같음).
    public static State Parse(int code, string output)
    {
        var low = (output ?? "").ToLowerInvariant();
        if (code == 0 && low.Contains("logged in") && !low.Contains("not logged in")) return State.LoggedIn;
        if (low.Contains("not logged in") || code != 0) return State.LoggedOut;
        return State.Unknown;
    }

    /// 시간 제한 10초. UI 스레드에서 부르지 않는다.
    public static State Status(string bin)
    {
        try
        {
            var psi = new ProcessStartInfo(bin) { UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = true, RedirectStandardError = true, RedirectStandardInput = true };
            psi.ArgumentList.Add("login"); psi.ArgumentList.Add("status");
            using var p = Process.Start(psi);
            p.StandardInput.Close();
            var o = p.StandardOutput.ReadToEndAsync(); var e = p.StandardError.ReadToEndAsync();
            if (!p.WaitForExit(10000)) { try { p.Kill(true); } catch { } return State.Unknown; }
            return Parse(p.ExitCode, o.Result + e.Result);
        }
        catch { return State.Unknown; }
    }

    /// 브라우저 로그인을 연다. 로그인은 사용자가 브라우저에서 직접 한다.
    public static void StartLogin(string bin)
    {
        try
        {
            var psi = new ProcessStartInfo(bin) { UseShellExecute = false, CreateNoWindow = true };
            psi.ArgumentList.Add("login");
            Process.Start(psi);
        }
        catch (Exception ex) { Log.W("codex login 을 열지 못함: " + ex.Message); }
    }
}

/// 받아쓰기: 설치 파일이 넣은 nano 모델(<설치 폴더>\voice\nano, cohere-transcribe-2.0-nano-ko-mobile ONNX)을 쓴다.
/// 받지 않는다. HF 캐시·머딕 모델은 찾지 않는다.
static class VoicePlace
{
    /// voice/win/nano_win.py MODEL_FILES, win/installer/nano.json 과 같은 값.
    public static readonly (string name, long size)[] ModelFiles =
        { ("encoder.onnx", 199_349_163), ("decoder.onnx", 57_120_864), ("vocab.json", 167_497) };
    public static string ModelDir(string dir) => Path.Combine(dir, "voice", "nano");
    public static bool Nano(string dir)
    {
        var d = ModelDir(dir);
        return ModelFiles.All(f => { var p = Path.Combine(d, f.name); return File.Exists(p) && new FileInfo(p).Length == f.size; });
    }
    /// 받아쓰기 모델이 묶음 안에 있는지. 묶음은 같이 깔리므로 설치판에서는 늘 참이다.
    public static bool Any() => Nano(Bundle.Dir);
}

/// 이 PC의 메모리·빈 디스크(로컬 모드 카드).
static class Machine
{
    [StructLayout(LayoutKind.Sequential)]
    struct MEMSTAT { public uint len, load; public ulong total, avail, tp, ap, tv, av, ex; }
    [DllImport("kernel32.dll")] static extern bool GlobalMemoryStatusEx(ref MEMSTAT m);
    public static double RamGB { get { var m = new MEMSTAT { len = (uint)Marshal.SizeOf<MEMSTAT>() }; return GlobalMemoryStatusEx(ref m) ? m.total / 1073741824.0 : 0; } }
    public static double FreeDiskGB { get { try { return new DriveInfo(Path.GetPathRoot(Paths.Support)).AvailableFreeSpace / 1e9; } catch { return 0; } } }
}

/// 로컬 서버 연결 시험: 사용자가 「연결 시험」을 눌렀을 때만 GET {주소}/models 를 한 번 부른다.
static class ServerProbe
{
    public static string Normalize(string url)
    {
        url = (url ?? "").Trim().TrimEnd('/');
        if (url.Length == 0) return null;
        if (!url.StartsWith("http://") && !url.StartsWith("https://")) url = "http://" + url;
        return Uri.TryCreate(url, UriKind.Absolute, out var u) && u.Host.Length > 0 ? url : null;
    }
    public const string KormoNote = "브라우저 일만 할 수 있습니다";
    public static bool IsKormo(string model) => (model ?? "").Contains("kormo", StringComparison.OrdinalIgnoreCase);
    /// 보일 글: 모델 이름, KORMo 면 브라우저 일만 한다는 말.
    public static string OkText(string model) => model == null ? "연결됨" : "연결됨 · 모델 " + model + (IsKormo(model) ? " · " + KormoNote : "");
    public static async Task<(bool ok, string text)> Test(string url) { var r = await Probe(url); return (r.ok, r.text); }
    public static async Task<(bool ok, string text, string model)> Probe(string url)
    {
        var u = Normalize(url);
        if (u == null) return (false, "주소가 잘못되었습니다", null);
        try
        {
            using var h = new HttpClient(new HttpClientHandler { UseProxy = false }) { Timeout = TimeSpan.FromSeconds(5) };
            var s = await h.GetStringAsync(u + "/models");
            var o = JsonNode.Parse(s);
            var id = (string)o?["data"]?[0]?["id"];
            return (true, OkText(id), id);
        }
        catch (Exception ex) { return (false, "연결 못 함 (" + ex.GetType().Name + ")", null); }
    }
}

/// 로컬 서버 지켜보기: 20초마다 본다(한 번 5초 상한). 끊기면 한 번, 돌아오면 한 번 알린다.
static class ServerWatch
{
    public const double EverySeconds = 20;
    public const string Down = "로컬 모델 서버에 연결할 수 없습니다. 서버 컴퓨터가 켜져 있는지, 같은 망에 있는지 보세요.";
    public const string Up = "로컬 모델 서버에 다시 연결되었습니다.";
    public static string Message(bool? before, bool now) => !now && before != false ? Down : now && before == false ? Up : null;
}

/// 해조나 옛 앱이 켜져 있는지 확인한다. 다른 앱을 끄지 않는다.
static class OtherApp
{
    static readonly string[] LegacyNames = { "openskydive-win", Upgrade.OldName };
    static readonly string[] Names = new[] { "hejo-win", "hejo" }.Concat(LegacyNames).ToArray();
    public const string Notice = "다른 해조가 켜져 있습니다. 먼저 끝내고 「다시 확인」을 누르세요.";

    public static string LegacyMutex(string support) => @"Local\openskydive-win-app-" + Program.SupportTag(support);
    public static bool LegacyRunning()
    {
        string local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        foreach (string dir in new[] { Path.Combine(local, Upgrade.OldName), Path.Combine(local, Upgrade.OldName + "-setuptest"), Paths.Support })
        {
            try
            {
                if (!Mutex.TryOpenExisting(LegacyMutex(dir), out var mutex)) continue;
                mutex.Dispose();
                return true;
            }
            catch (UnauthorizedAccessException) { return true; }
        }
        // 사용자 지정 설정 폴더로 켠 옛 앱은 뮤텍스의 경로를 모를 수 있다.
        return Find(LegacyNames).Count != 0;
    }

    /// 순수 함수: (pid, 이름) 목록에서 나 아닌 해조와 옛 앱.
    public static List<int> Others(IEnumerable<(int pid, string name)> procs, int self) =>
        procs.Where(p => p.pid != self && Names.Contains(p.name, StringComparer.OrdinalIgnoreCase)).Select(p => p.pid).ToList();
    public static List<int> Find() => Find(Names);
    static List<int> Find(IEnumerable<string> names)
    {
        using var self = Process.GetCurrentProcess();
        var l = new List<(int, string)>();
        foreach (var n in names) foreach (var p in Process.GetProcessesByName(n))
        {
            using (p)
            {
                try { if (p.SessionId == self.SessionId) l.Add((p.Id, n)); }
                catch (InvalidOperationException) { } // 확인하는 사이에 끝남
            }
        }
        return Others(l, Environment.ProcessId);
    }
}

/// 앱 자리와 묶음 안 파일(1절). 설치 폴더 = 실행 파일이 있는 폴더.
static class Bundle
{
    public static string Dir = AppContext.BaseDirectory.TrimEnd('\\', '/');
    public static string Python(string dir) => Path.Combine(dir, "python", "python.exe");
    public static string BrainDir(string dir) => Path.Combine(dir, "brain");
    public static bool HasBrain(string dir) => File.Exists(Python(dir)) && File.Exists(Path.Combine(BrainDir(dir), "hejo", "cli.py"));
    public static string ModelsJson(string dir) => Path.Combine(dir, "models.json");
}

/// 앱이 켜는 브레인(7절). 묶음 안에 브레인이 있을 때만 켠다. 저장소에서 `win\brain.cmd` 로 따로 켠 브레인이 있으면 켜지 않는다.
class BrainProc
{
    public record Plan(List<string> Args, SortedDictionary<string, string> Env, string WorkDir);

    /// 켤 명령과 환경. 순수 함수(시험용). 사용자 셸 환경을 물려받지 않는다. 로컬 모드에는 Codex 경로를 넣지 않는다.
    public static Plan MakePlan(SetupState c, string dir, string support, string codex, bool voiceFound, Func<string, string> sysEnv)
    {
        bool local = c.Local;
        var py = Bundle.Python(dir);
        var sysRoot = sysEnv("SystemRoot") ?? @"C:\Windows";
        var env = new SortedDictionary<string, string>(StringComparer.OrdinalIgnoreCase)
        {
            ["PATH"] = string.Join(";", Path.Combine(dir, "python"), Path.Combine(sysRoot, "System32"), sysRoot),
            ["SystemRoot"] = sysRoot,
            ["USERPROFILE"] = sysEnv("USERPROFILE") ?? "",
            ["LOCALAPPDATA"] = sysEnv("LOCALAPPDATA") ?? "",
            ["APPDATA"] = sysEnv("APPDATA") ?? "",
            ["TEMP"] = sysEnv("TEMP") ?? "", ["TMP"] = sysEnv("TMP") ?? sysEnv("TEMP") ?? "",
            ["PYTHONNOUSERSITE"] = "1", ["PYTHONDONTWRITEBYTECODE"] = "1",
            ["PYTHONIOENCODING"] = "utf-8", ["PYTHONUTF8"] = "1",
            ["PYTHONPATH"] = Bundle.BrainDir(dir),
            ["HEJO_CONN"] = Paths.ConnectionFile(support, sysEnv("HEJO_CONN")),
            ["HEJO_RUNS"] = Path.Combine(support, "runs"),
            ["HEJO_MODE"] = local ? "local" : "chatgpt",
            ["OSD_VOICE_DIR"] = Path.Combine(dir, "voice"),
        };
        // 받아쓰기(nano)는 CPU 만 쓴다. 그래픽카드·CUDA 를 찾지 않는다.
        var args = new List<string> { py, "-s", "-m", "hejo.cli", "serve" };
        if (local)
        {
            args.AddRange(new[] { "--backend", "openai" });
            if (c.LocalWhere == "server" && !string.IsNullOrEmpty(c.LocalServer))
            {
                env["HEJO_BASE_URL"] = c.LocalServer;
                env["HEJO_ALLOW_REMOTE"] = "1";   // 사용자가 셋업에서 직접 넣은 주소만
            }
            // 서버 모델 이름(연결 시험에서 읽음). 이름에 kormo 가 있으면 브레인 make_planner 가 KORMo 플래너를 고른다.
            if (!string.IsNullOrEmpty(c.LocalModel)) env["HEJO_MODEL"] = c.LocalModel;
            env["HEJO_KORMO_ASSETS"] = Path.Combine(Bundle.BrainDir(dir), "hejo", "assets", "kormo");
        }
        else
        {
            args.AddRange(new[] { "--backend", "app-server" });
            if (codex != null) env["HEJO_CODEX"] = codex;
        }
        if (c.Voice == "text_only" || !voiceFound) args.Add("--no-voice");
        return new Plan(args, env, dir);
    }

    /// brain.json 의 TCP 자리에 듣는 브레인이 있는지(붙어 보고 바로 닫는다).
    public static bool SomeoneListening(string connFile)
    {
        try
        {
            var o = JsonNode.Parse(File.ReadAllText(connFile)) as JsonObject;
            using var c = new System.Net.Sockets.TcpClient();
            return c.ConnectAsync("127.0.0.1", (int)o["port"]).Wait(300) && c.Connected;
        }
        catch { return false; }
    }

    IntPtr job = IntPtr.Zero, proc = IntPtr.Zero;
    int pid;
    public string StartedMode;
    public bool Running => proc != IntPtr.Zero && W.WaitForSingleObject(proc, 0) == W.WAIT_TIMEOUT;

    public bool Start(SetupState c)
    {
        if (!Bundle.HasBrain(Bundle.Dir) || c.Mode == null) return false;
        if (c.BrainAutostart == false) { Log.W("브레인 자동 켜기 꺼짐"); return false; }
        Stop();
        if (SomeoneListening(Paths.BrainConn)) { Log.W("brain.json 자리에 이미 브레인이 있어 켜지 않음(저장소에서 따로 켠 브레인)"); return false; }
        var pl = MakePlan(c, Bundle.Dir, Paths.Support, c.Local ? null : CodexCheck.Find(), c.Voice != "text_only" && VoicePlace.Any(),
                          Environment.GetEnvironmentVariable);
        try { Launch(pl); StartedMode = c.Mode; Log.W($"브레인 켬 mode={c.Mode} pid={pid}"); return true; }
        catch (Exception ex) { Log.W("브레인을 켜지 못함: " + ex.Message); Stop(); return false; }
    }

    static string Quote(string a) => a.Length > 0 && a.IndexOfAny(new[] { ' ', '\t', '"' }) < 0 ? a : "\"" + a.Replace("\"", "\\\"") + "\"";

    void Launch(Plan pl)
    {
        // 앱이 죽어도 브레인이 남지 않게 「닫히면 모두 끝냄」 Job 에 넣는다. 브레인은 안에서 자기 Job 을 하나 더 만든다(겹친 Job).
        job = W.CreateJobObject(IntPtr.Zero, null);
        var info = new W.JOBOBJECT_EXTENDED_LIMIT_INFORMATION();
        info.BasicLimitInformation.LimitFlags = 0x2000;   // JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        int sz = Marshal.SizeOf(info);
        W.SetInformationJobObject(job, 9, ref info, sz);

        var logPath = Path.Combine(Paths.Support, "brain.log");
        var sa = new W.SECURITY_ATTRIBUTES { nLength = Marshal.SizeOf<W.SECURITY_ATTRIBUTES>(), bInheritHandle = true };
        var hLog = W.CreateFile(logPath, 0x0004 /*FILE_APPEND_DATA*/, 3, ref sa, 4 /*OPEN_ALWAYS*/, 0x80, IntPtr.Zero);
        var hNul = W.CreateFile("NUL", 0x80000000, 3, ref sa, 3 /*OPEN_EXISTING*/, 0x80, IntPtr.Zero);
        try
        {
            var si = new W.STARTUPINFO { cb = Marshal.SizeOf<W.STARTUPINFO>(), dwFlags = 0x100 /*USESTDHANDLES*/, hStdInput = hNul, hStdOutput = hLog, hStdError = hLog };
            var envBlock = new StringBuilder();
            foreach (var (k, v) in pl.Env) envBlock.Append(k).Append('=').Append(v).Append('\0');
            envBlock.Append('\0');
            var cmd = new StringBuilder(string.Join(" ", pl.Args.Select(Quote)));
            // 새 프로세스 묶음(끌 때 CTRL_BREAK 를 이 브레인에만 보낸다) + 창 없는 콘솔 + 멈춘 채로 만들어 Job 에 넣은 뒤 깨운다
            uint flags = 0x00000200 /*NEW_PROCESS_GROUP*/ | 0x08000000 /*NO_WINDOW*/ | 0x00000400 /*UNICODE_ENVIRONMENT*/ | 0x00000004 /*SUSPENDED*/;
            if (!W.CreateProcess(pl.Args[0], cmd, IntPtr.Zero, IntPtr.Zero, true, flags, envBlock.ToString(), pl.WorkDir, ref si, out var pi))
                throw new IOException("CreateProcess 오류 " + Marshal.GetLastWin32Error());
            W.AssignProcessToJobObject(job, pi.hProcess);
            W.ResumeThread(pi.hThread);
            W.CloseHandle(pi.hThread);
            proc = pi.hProcess; pid = pi.dwProcessId;
        }
        finally { W.CloseHandle(hLog); W.CloseHandle(hNul); }
    }

    /// 끄기: CTRL_BREAK(브레인은 2초 안에 자식을 정리하고 끝남) → 2.5초 안에 안 끝나면 Job 째로 끝낸다.
    public void Stop()
    {
        if (proc != IntPtr.Zero)
        {
            if (Running)
            {
                bool sent = false;
                if (W.AttachConsole((uint)pid))
                {
                    W.SetConsoleCtrlHandler(IntPtr.Zero, true);   // 붙어 있는 동안 이 앱은 Ctrl 신호를 무시
                    sent = W.GenerateConsoleCtrlEvent(1 /*CTRL_BREAK*/, (uint)pid);
                    W.FreeConsole();
                    W.SetConsoleCtrlHandler(IntPtr.Zero, false);
                }
                if (!sent || W.WaitForSingleObject(proc, 2500) == W.WAIT_TIMEOUT) { W.TerminateJobObject(job, 1); Log.W("브레인이 2.5초 안에 끝나지 않아 Job 째로 끝냄"); }
            }
            W.CloseHandle(proc); proc = IntPtr.Zero;
            Log.W("브레인 끔");
        }
        if (job != IntPtr.Zero) { W.TerminateJobObject(job, 1); W.CloseHandle(job); job = IntPtr.Zero; }
        StartedMode = null;
    }

    static class W
    {
        public const uint WAIT_TIMEOUT = 0x102;
        [StructLayout(LayoutKind.Sequential)] public struct SECURITY_ATTRIBUTES { public int nLength; public IntPtr lpSecurityDescriptor; public bool bInheritHandle; }
        [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
        public struct STARTUPINFO
        {
            public int cb; public string lpReserved, lpDesktop, lpTitle; public int dwX, dwY, dwXSize, dwYSize, dwXCountChars, dwYCountChars, dwFillAttribute, dwFlags;
            public short wShowWindow, cbReserved2; public IntPtr lpReserved2, hStdInput, hStdOutput, hStdError;
        }
        [StructLayout(LayoutKind.Sequential)] public struct PROCESS_INFORMATION { public IntPtr hProcess, hThread; public int dwProcessId, dwThreadId; }
        [StructLayout(LayoutKind.Sequential)]
        public struct JOBOBJECT_BASIC_LIMIT_INFORMATION { public long PerProcessUserTimeLimit, PerJobUserTimeLimit; public uint LimitFlags; public UIntPtr MinimumWorkingSetSize, MaximumWorkingSetSize; public uint ActiveProcessLimit; public UIntPtr Affinity; public uint PriorityClass, SchedulingClass; }
        [StructLayout(LayoutKind.Sequential)] public struct IO_COUNTERS { public ulong a, b, c, d, e, f; }
        [StructLayout(LayoutKind.Sequential)]
        public struct JOBOBJECT_EXTENDED_LIMIT_INFORMATION { public JOBOBJECT_BASIC_LIMIT_INFORMATION BasicLimitInformation; public IO_COUNTERS IoInfo; public UIntPtr ProcessMemoryLimit, JobMemoryLimit, PeakProcessMemoryUsed, PeakJobMemoryUsed; }

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode)] public static extern IntPtr CreateJobObject(IntPtr a, string name);
        [DllImport("kernel32.dll")] public static extern bool SetInformationJobObject(IntPtr job, int cls, ref JOBOBJECT_EXTENDED_LIMIT_INFORMATION info, int size);
        [DllImport("kernel32.dll")] public static extern bool AssignProcessToJobObject(IntPtr job, IntPtr proc);
        [DllImport("kernel32.dll")] public static extern bool TerminateJobObject(IntPtr job, uint code);
        [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
        public static extern bool CreateProcess(string app, StringBuilder cmd, IntPtr pa, IntPtr ta, bool inherit, uint flags, string env, string dir, ref STARTUPINFO si, out PROCESS_INFORMATION pi);
        [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
        public static extern IntPtr CreateFile(string name, uint access, uint share, ref SECURITY_ATTRIBUTES sa, uint disp, uint attrs, IntPtr tmpl);
        [DllImport("kernel32.dll")] public static extern uint ResumeThread(IntPtr t);
        [DllImport("kernel32.dll")] public static extern bool CloseHandle(IntPtr h);
        [DllImport("kernel32.dll")] public static extern uint WaitForSingleObject(IntPtr h, uint ms);
        [DllImport("kernel32.dll")] public static extern bool AttachConsole(uint pid);
        [DllImport("kernel32.dll")] public static extern bool FreeConsole();
        [DllImport("kernel32.dll")] public static extern bool SetConsoleCtrlHandler(IntPtr h, bool add);
        [DllImport("kernel32.dll")] public static extern bool GenerateConsoleCtrlEvent(uint ev, uint group);
    }
}

/// `--setup-plan`: 처음 켤 때 무엇을 할지 JSON 한 줄(창을 띄우지 않음).
static class SetupPlanCmd
{
    public static int Run()
    {
        var c = SetupState.Load();
        bool bundled = Bundle.HasBrain(Bundle.Dir);
        var codex = c.Local ? null : CodexCheck.Find();
        bool voice = VoicePlace.Any();
        var pl = BrainProc.MakePlan(c.Mode == null ? new SetupState { Mode = "chatgpt" } : c, Bundle.Dir, Paths.Support, codex, voice, Environment.GetEnvironmentVariable);
        var o = new JsonObject
        {
            ["start_step"] = Steps.Name(Steps.Start(c)), ["mode"] = c.Mode, ["setup_done"] = c.SetupDone,
            ["config_exists"] = File.Exists(Paths.Config),
            ["support_dir_set"] = Environment.GetEnvironmentVariable("HEJO_SUPPORT_DIR") != null,
            ["bundled_brain"] = bundled, ["brain_autostart"] = c.BrainAutostart,
            ["brain_args"] = new JsonArray(pl.Args.Skip(1).Select(a => (JsonNode)a).ToArray()),
            ["brain_env_keys"] = new JsonArray(pl.Env.Keys.Select(k => (JsonNode)k).ToArray()),
            ["codex_found"] = codex != null, ["codex_version"] = codex == null ? null : CodexCheck.ParseVersion(CodexCheck.VersionOf(codex))?.ToString(), ["mic_allowed"] = Mic.Check(), ["nano_model"] = voice, ["voice_model"] = voice,
            ["other_hejo"] = OtherApp.Find().Count,
        };
        Console.WriteLine(o.ToJsonString());
        return 0;
    }
}
