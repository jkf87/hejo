using System.Drawing;
using System.Text.Json.Nodes;

namespace OsdWin;

/// 자체 시험: 실제 화면에 입력을 넣지 않는다(PostEvents=false, 잠김·암호 판정은 흉내).
static partial class SelfTest
{
    static int fails, total;
    static void Check(bool ok, string name) { total++; if (!ok) fails++; Console.WriteLine((ok ? "ok   " : "FAIL ") + name); }

    static List<JsonObject> RunBatch(Executor ex, string task, JsonArray items, double? expire = null, Action during = null, FrameGeometry geo = null)
    {
        var got = new List<JsonObject>(); var lk = new object();
        ex.Send = r => { lock (lk) got.Add(r); };
        ex.Enqueue(task, 1, items, geo == null ? null : () => geo, expire);
        during?.Invoke();
        var end = Clock.Now() + 5;
        while (Clock.Now() < end) { lock (lk) if (got.Count >= items.Count) break; if (!ex.Busy && Clock.Now() > end - 4.5) { Thread.Sleep(50); lock (lk) if (!ex.Busy) break; } Thread.Sleep(5); }
        Thread.Sleep(30);
        lock (lk) return got.ToList();
    }
    static JsonObject J(string s) => (JsonObject)JsonNode.Parse(s);
    static JsonArray A(params string[] s) => new(s.Select(x => (JsonNode)J(x)).ToArray());
    static string Err(JsonObject r) => (string)r["error"] ?? "ok";

    static void UpgradeTests()
    {
        var temp = Directory.CreateTempSubdirectory("hejo-upgrade-");
        try
        {
            string local = temp.FullName;
            string old = Directory.CreateDirectory(Path.Combine(local, "openskydive")).FullName;
            string source = Path.Combine(old, "config.json");
            string dest = Path.Combine(local, "hejo", "config.json");
            string custom = Path.Combine(local, "custom");
            const string original = "{\"mode\":\"local\",\"talk_key\":\"f13\",\"extra\":\"보존\"}";
            Check(Upgrade.PrepareConfig(local, "hejo", null) == dest && !File.Exists(dest), "옛 설정이 없으면 새 설치로 시작");
            File.WriteAllText(source, original);
            foreach (string file in new[] { "brain.json", "app.log", "token", "agent.sock" })
                File.WriteAllText(Path.Combine(old, file), "test");
            foreach (string dir in new[] { "audio", "runs" })
                Directory.CreateDirectory(Path.Combine(old, dir));

            var env = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase)
            {
                ["OPENSKYDIVE_SUPPORT_DIR"] = custom, ["OPENSKYDIVE_CODEX"] = "old", ["hejo_codex"] = "new",
                ["openskydive_conn"] = "custom.json", ["OPENSKYDIVE_MODEL"] = "unused", ["HEJO_MODEL"] = "",
                ["OSD_VOICE_DIR"] = "voice", ["OTHER"] = "other",
            };
            var aliases = Upgrade.Fallbacks(env);
            Check(aliases.Count == 2 && aliases.GetValueOrDefault("HEJO_SUPPORT_DIR") == custom &&
                  aliases.GetValueOrDefault("HEJO_CONN") == "custom.json", "옛 환경 변수만 있을 때 같은 이름의 HEJO_ 값을 채움");
            Check(!aliases.ContainsKey("HEJO_CODEX") && !aliases.ContainsKey("HEJO_MODEL"),
                  "새 환경 변수 우선, 이름의 대소문자를 무시하고 빈 값도 보존");
            foreach (var (key, value) in aliases) env.Add(key, value);
            Check(Upgrade.Fallbacks(env).Count == 0, "환경 변수를 다시 읽어도 추가할 값 없음");
            var plan = BrainProc.MakePlan(new SetupState { Mode = "chatgpt" }, local, custom,
                                          env["HEJO_CODEX"], false, k => env.GetValueOrDefault(k));
            Check(plan.Env["HEJO_CONN"] == "custom.json" && plan.Env["HEJO_CODEX"] == "new" &&
                  !plan.Env.Keys.Any(k => k.StartsWith("OPENSKYDIVE_", StringComparison.OrdinalIgnoreCase)),
                  "브레인에는 선택한 환경 값을 새 이름으로만 전달");

            string test = Upgrade.PrepareConfig(local, "hejo-setuptest", null);
            Check(test == Path.Combine(local, "hejo-setuptest", "config.json") && !File.Exists(test), "시험판은 설정을 이어받지 않음");
            string isolated = Upgrade.PrepareConfig(local, "hejo", env["HEJO_SUPPORT_DIR"]);
            Check(isolated == Path.Combine(custom, "config.json") && !File.Exists(isolated) &&
                  !File.Exists(Upgrade.PrepareConfig(local, "hejo", Path.Combine(local, "hejo"))) &&
                  !File.Exists(Upgrade.PrepareConfig(local, "hejo", "")),
                  "옛 이름으로 지정한 폴더와 명시한 기본 경로 모두 이어받지 않음");

            foreach (string broken in new[] { "{", "[]", "null", "{\"mode\":1,\"mode\":2}" })
            {
                File.WriteAllText(source, broken);
                Check(Upgrade.PrepareConfig(local, "hejo", null) == dest && !File.Exists(dest) && File.ReadAllText(source) == broken,
                      "깨진 옛 설정은 그대로 두고 기본값으로 시작 (" + broken + ")");
            }
            File.WriteAllText(source, original, new System.Text.UTF8Encoding(true));
            byte[] bytes = File.ReadAllBytes(source);
            string target = Directory.CreateDirectory(Path.Combine(local, "hejo")).FullName;
            Check(Upgrade.PrepareConfig(local, "hejo", null) == dest && File.Exists(dest) && File.ReadAllBytes(dest).SequenceEqual(bytes) &&
                  Directory.GetFileSystemEntries(target).SequenceEqual(new[] { dest }) && File.ReadAllBytes(source).SequenceEqual(bytes),
                  "빈 폴더에 config.json 하나만 원본 그대로 복사");
            File.WriteAllText(dest, "{}");
            Upgrade.PrepareConfig(local, "hejo", null);
            Check(File.ReadAllText(dest) == "{}" && File.ReadAllBytes(source).SequenceEqual(bytes), "기존 설정과 옛 설정 모두 보존");
        }
        finally { temp.Delete(true); }

        Check(OtherApp.LegacyMutex(@"C:\Temp\예시\Local\openskydive") == @"Local\openskydive-win-app-0E387556DD98",
              "옛 앱의 설정 경로로 옛 뮤텍스 이름 계산");
        Check(OtherApp.Others(new[] { (1, "hejo-win"), (2, "OpenSkydive-Win"), (3, "openskydive"), (4, "notepad") }, 1)
              .SequenceEqual(new[] { 2, 3 }), "옛 실행 파일 이름으로 다른 앱 찾기");
    }

    /// 셋업·두 모드·브레인 켜기·다른 앱·타자 멈춤(규격 2·3·6·7절, 맥 FIX_setup_2 1번, TASK_box 윈도우 3번).
    static void SetupTests(FrameGeometry geo)
    {
        // 한국어 줄바꿈(띄어쓰기 단위). 글자 수 = 폭인 가짜 재기와 실제 맑은 고딕 둘 다.
        {
            Func<string, float> one = t => t.Length;
            var mic = "말하기 키를 누르는 동안만 녹음합니다. 글로만 쓰면 건너뜁니다. 앱은 스위치를 켜지 않습니다.";
            bool whole = true;
            for (int w = 10; w <= 40; w++)
            {
                var ls = TextWrap.Lines(mic, one, w);
                whole &= ls.All(l => one(l) <= w) && string.Join(" ", ls) == mic && ls.Any(l => l.Contains("않습니다.")) && ls.Any(l => l.Contains("건너뜁니다."));
            }
            Check(whole, "줄바꿈: 칸 폭 10~40 모두 「않습니다」「건너뜁니다」가 갈라지지 않음, 줄을 이으면 원문");
            Check(string.Join("|", TextWrap.Lines("가나다라마바사 아", one, 3)) == "가나다|라마바|사 아", "줄바꿈: 칸보다 긴 낱말만 글자 단위로 끊음");
            Check(string.Join("|", TextWrap.Lines("한 줄\n둘째 줄", one, 100)) == "한 줄|둘째 줄" && TextWrap.Lines("", one, 5).Count == 0, "줄바꿈: 줄바꿈 문자는 지키고 빈 글은 0줄");
            using var bmp = new System.Drawing.Bitmap(10, 10); using var gr = System.Drawing.Graphics.FromImage(bmp);
            using var font = new System.Drawing.Font(SetupLook.FontName, 15, System.Drawing.FontStyle.Regular, System.Drawing.GraphicsUnit.Pixel);
            var sf = (System.Drawing.StringFormat)System.Drawing.StringFormat.GenericTypographic.Clone();
            Func<string, float> real = t => gr.MeasureString(t, font, new System.Drawing.SizeF(100000, 100000), sf).Width;
            bool realOk = true;
            foreach (var w in new[] { 120f, 180f, 260f, 300f })
            {
                var ls = TextWrap.Lines(mic, real, w);
                realOk &= ls.Count >= 2 && ls.All(l => real(l) <= w) && string.Join(" ", ls) == mic && ls.Any(l => l.Contains("않습니다.")) && ls.Any(l => l.Contains("건너뜁니다."));
            }
            Check(realOk, "줄바꿈: 맑은 고딕 15px 실제 폭에서도 낱말이 갈라지지 않음");
        }
        // 설정 꼴과 시작 단계
        var fresh = SetupState.From(null);
        Check(fresh.Mode == null && !fresh.SetupDone && Steps.Start(fresh) == SetupStep.mode, "새 설치 → mode 단계, 모드 정하지 않음");
        var old = SetupState.From("{\"talk_key\":\"right_control\"}");
        Check(old.Mode == "chatgpt" && old.SetupDone && Steps.Start(old) == SetupStep.done, "0.1.1 설정(mode·setup_done 없음) → chatgpt, 셋업 건너뜀");
        var cfgFresh = SetupState.From("{\"talk_key\":\"right_control\",\"setup_done\":false}");
        Check(cfgFresh.Mode == null && Steps.Start(cfgFresh) == SetupStep.mode, "setup_done false 만 있는 설정 → mode 단계");
        Check(SetupState.From("{\"mode\":\"weird\",\"setup_done\":false}").Mode == null, "모르는 mode 값은 없는 것으로");
        var mid = SetupState.From("{\"mode\":\"local\",\"setup_done\":false,\"setup_step\":\"voice\"}");
        Check(Steps.Start(mid) == SetupStep.voice, "다시 켬 → 저장한 단계(voice)에서 이어 감");
        Check(Steps.Start(SetupState.From("{\"mode\":\"chatgpt\",\"setup_done\":false,\"setup_step\":\"move\"}")) == SetupStep.perms, "윈도우는 move 단계가 없어 perms 로");
        Check(Steps.Start(SetupState.From("{\"mode\":\"chatgpt\",\"setup_done\":true,\"setup_step\":\"perms\"}")) == SetupStep.done, "끝난 셋업은 다시 띄우지 않음");
        Check(string.Join(",", Steps.Shown.Select(Steps.Name)) == "mode,perms,model,voice,tryit" && Steps.Next(SetupStep.tryit) == SetupStep.done, "단계 이름·순서(규격 6절)");
        var merged = SetupState.Merge((JsonObject)JsonNode.Parse("{\"talk_key\":\"f13\",\"mystery\":7,\"setup_step\":\"perms\"}"),
                                      new() { ["mode"] = "local", ["setup_step"] = null });
        Check((string)merged["talk_key"] == "f13" && (int)merged["mystery"] == 7 && (string)merged["mode"] == "local" && !merged.ContainsKey("setup_step"), "저장: 모르는 키는 남기고, null 은 지움");
        Check((bool)J(new Config().ToJson())["confirm_delete"] && Config.ReadConfirmDelete(merged), "삭제 확인 기본값 켬");
        Check(new[] { "0", "1", "\"false\"", "null", "[false]", "{}" }.All(raw =>
            Config.ReadConfirmDelete(J("{\"confirm_delete\":" + raw + "}"))), "삭제 확인에 불리언이 아닌 값은 무시");
        foreach (bool enabled in new[] { false, true })
        {
            var saved = J(SetupState.Merge(merged, new() { ["confirm_delete"] = enabled }).ToJsonString());
            Check(Config.ReadConfirmDelete(saved) == enabled && (int)saved["mystery"] == 7 && (string)saved["mode"] == "local",
                  $"삭제 확인 {enabled} 저장·다시 읽기와 다른 키 보존");
            Check(App.SettingsMessage(enabled).ToJsonString() == "{\"type\":\"settings\",\"confirm_delete\":" + (enabled ? "true" : "false") + "}",
                  $"삭제 확인 {enabled} settings 메시지");
        }

        {
            var td = Path.Combine(Path.GetTempPath(), "osd-sn-" + Environment.ProcessId); Directory.CreateDirectory(td);
            bool none = Paths.SupportName(td) == "hejo";
            File.WriteAllText(Path.Combine(td, "support_name.txt"), "hejo-setuptest\r\n");
            bool test = Paths.SupportName(td) == "hejo-setuptest";
            File.WriteAllText(Path.Combine(td, "support_name.txt"), "..\\evil");
            bool bad = Paths.SupportName(td) == "hejo";
            Directory.Delete(td, true);
            Check(none && test && bad, "설정 폴더 이름: 기본 hejo, 시험 설치 hejo-setuptest, 이상한 이름은 무시");
        }
        // 브레인 켜기(7절)
        Func<string, string> env = k => k switch { "SystemRoot" => @"C:\Windows", "USERPROFILE" => @"C:\test\u", "LOCALAPPDATA" => @"C:\test\u\AppData\Local", "TEMP" => @"C:\t", "OPENAI_API_KEY" => "fake-value", "PATH" => @"C:\evil", _ => null };
        var dir = @"C:\P\hejo"; var sup = @"C:\S\hejo";
        var lp = BrainProc.MakePlan(new SetupState { Mode = "local", LocalWhere = "server", LocalServer = "http://192.0.2.5:8080/v1", Voice = "murdic" }, dir, sup, @"C:\codex.exe", true, env);
        Check(lp.Args.SequenceEqual(new[] { dir + @"\python\python.exe", "-s", "-m", "hejo.cli", "serve", "--backend", "openai" }), "로컬 모드: serve --backend openai");
        Check(lp.Env["HEJO_MODE"] == "local" && !lp.Env.ContainsKey("HEJO_CODEX") && lp.Env["HEJO_BASE_URL"] == "http://192.0.2.5:8080/v1" && lp.Env["HEJO_ALLOW_REMOTE"] == "1", "로컬 모드: Codex 경로 없음, 서버 주소만");
        Check(!lp.Env.ContainsKey("OPENAI_API_KEY") && !lp.Env["PATH"].Contains(@"C:\evil") && lp.Env["PYTHONNOUSERSITE"] == "1" && lp.Env["PYTHONPATH"] == dir + @"\brain", "브레인 환경은 정한 것만(사용자 환경을 물려받지 않음)");
        Check(lp.Env["HEJO_CONN"] == sup + @"\brain.json" && lp.Env["OSD_VOICE_DIR"] == dir + @"\voice" && lp.Env["PYTHONUTF8"] == "1", "brain.json 자리·음성 폴더·UTF-8");
        var lpc = BrainProc.MakePlan(new SetupState { Mode = "local", LocalWhere = "this_pc", LocalServer = "http://x/v1" }, dir, sup, null, true, env);
        Check(!lpc.Env.ContainsKey("HEJO_BASE_URL") && !lpc.Env.ContainsKey("HEJO_ALLOW_REMOTE"), "로컬 this_pc: 바깥 주소를 주지 않음");
        var cp = BrainProc.MakePlan(new SetupState { Mode = "chatgpt", Voice = "text_only" }, dir, sup, @"C:\codex.exe", true, env);
        Check(cp.Args.Contains("app-server") && cp.Env["HEJO_CODEX"] == @"C:\codex.exe" && cp.Env["HEJO_MODE"] == "chatgpt" && cp.Args[^1] == "--no-voice", "ChatGPT 모드: app-server + Codex, 글로만이면 --no-voice");
        Check(BrainProc.MakePlan(new SetupState { Mode = "chatgpt", Voice = "murdic" }, dir, sup, null, false, env).Args[^1] == "--no-voice", "받아쓰기 모델이 없으면 --no-voice");
        Check(!Bundle.HasBrain(System.IO.Path.GetTempPath()), "묶음 브레인이 없으면 앱이 브레인을 켜지 않음");

        // 메시지(3·4절)
        Check(App.ModeMessage("local").ToJsonString() == "{\"type\":\"mode\",\"mode\":\"local\"}" && App.ModeMessage(null) == null, "mode 메시지 꼴");
        var tm = App.TextMessage("  " + new string('가', 2100));
        Check((string)tm["type"] == "text" && ((string)tm["text"]).Length == 2000, "text 메시지: 2000자까지");

        // 마이크(레지스트리 값만)
        Check(Mic.Allowed(null, null, null) && Mic.Allowed("Allow", "Allow", "Allow"), "마이크: 값 없음·허용 → 켜짐");
        Check(!Mic.Allowed("Deny", "Allow", "Allow") && !Mic.Allowed("Allow", "Deny", null) && !Mic.Allowed(null, "Allow", "Deny"), "마이크: 셋 중 하나라도 Deny → 꺼짐");

        // Codex
        Check(CodexCheck.Parse(0, "Logged in using ChatGPT") == CodexCheck.State.LoggedIn && CodexCheck.Parse(1, "Not logged in") == CodexCheck.State.LoggedOut
              && CodexCheck.Parse(0, "Not logged in") == CodexCheck.State.LoggedOut && CodexCheck.Parse(0, "") == CodexCheck.State.Unknown, "codex login status 판정");
        Func<string, string> cenv = k => k == "HEJO_CODEX" ? @"D:\c.exe" : k == "APPDATA" ? @"C:\R" : k == "LOCALAPPDATA" ? @"C:\L" : null;
        var bins = new[] { (@"C:\L\OpenAI\Codex\bin\aaa\codex.exe", new DateTime(2026, 5, 1)), (@"C:\L\OpenAI\Codex\bin\bbb\codex.exe", new DateTime(2026, 10, 28)) };
        var cands = CodexCheck.Candidates(cenv, _ => bins, () => new[] { @"C:\WA\OpenAI.Codex_26.1218.6710.0_x64__x" });
        int at(string s) => cands.FindIndex(c => c.Contains(s));
        Check(cands[0] == @"D:\c.exe" && cands[1] == @"C:\WA\OpenAI.Codex_26.1218.6710.0_x64__x\app\resources\codex.exe"
              && cands[2].Contains(@"\bin\bbb\") && cands[3].Contains(@"\bin\aaa\") && at(@"\ChatGPT\") == 4
              && at(@"codex-win32-x64") > at(@"\ChatGPT\") && at(@"codex\vendor") > at(@"codex-win32-x64") && cands[^1] == @"C:\L\OpenAI\Codex\bin\codex.exe"
              && cands.All(c => c.EndsWith(".exe")), "Codex 찾는 순서: 환경변수 → Codex 스토어 앱 안 → Codex 앱 bin 새것부터 → ChatGPT 앱 → 새 npm → 옛 npm → Codex 앱 옛 실행 파일");
        Check(CodexCheck.ParseVersion("codex-cli 0.165.0-alpha.1.2") == new Version(0, 165, 0) && CodexCheck.ParseVersion("codex-cli 0.130.0-alpha.5") == new Version(0, 130, 0)
              && CodexCheck.ParseVersion("") == null && CodexCheck.ParseVersion("oops") == null, "codex --version 읽기");
        var vers = new Dictionary<string, string> { [@"D:\c.exe"] = "codex-cli 0.130.0-alpha.5", [cands[1]] = "codex-cli 0.165.0-alpha.1.2", [bins[1].Item1] = null, [bins[0].Item1] = "codex-cli 0.180.0-alpha.5.1" };
        Check(CodexCheck.Pick(cands, p => vers.ContainsKey(p), p => vers[p]) == bins[0].Item1, "Codex 고르기: 0.180 보다 옛 판(0.130·0.165)과 --version 이 안 되는 것은 건너뜀");
        Check(CodexCheck.Pick(cands, _ => false, _ => null) == null, "Codex 고르기: 없으면 null");

        // 서버 주소
        Check(ServerProbe.Normalize(" 192.0.2.10:8080/v1/ ") == "http://192.0.2.10:8080/v1" && ServerProbe.Normalize("") == null, "서버 주소 다듬기");

        // 다른 해조
        Check(OtherApp.Others(new[] { (10, "hejo-win"), (11, "hejo-win"), (12, "notepad") }, 10).SequenceEqual(new[] { 11 }), "다른 해조 찾기(나·다른 앱은 뺌)");
        Check(OtherApp.Others(new[] { (10, "hejo-win") }, 10).Count == 0, "혼자 켜져 있으면 말하기 키를 듣는다");

        // 타자 중 맨 앞 창이 바뀌면 멈춤
        {
            var ex2 = new Executor { PostEvents = false };
            int calls = 0;
            ex2.FrontWindow = () => ++calls <= 3 ? (IntPtr)100 : (IntPtr)200;
            var rr = RunBatch(ex2, "tf1", A("{\"op\":\"text\",\"text\":\"abcd\"}"), geo: geo);
            Check(rr.Count == 1 && Err(rr[0]).StartsWith("front changed: typed 2 of 4 chars"), "타자 중 맨 앞 창이 바뀌면 멈추고 친 글자 수를 알림");
            calls = -100;
            ex2.FrontWindow = () => (IntPtr)100;
            rr = RunBatch(ex2, "tf2", A("{\"op\":\"text\",\"text\":\"abcd\"}"), geo: geo);
            Check(rr.Count == 1 && Err(rr[0]) == "ok", "창이 그대로면 끝까지 침");
            int n2 = 0;
            ex2.FrontWindow = () => ++n2 == 1 ? (IntPtr)100 : (IntPtr)300;   // 단축키가 옮긴 초점은 우리 것
            rr = RunBatch(ex2, "tf3", A("{\"op\":\"hotkey\",\"keys\":[\"ctrl\",\"t\"]}", "{\"op\":\"text\",\"text\":\"ab\"}"), geo: geo);
            Check(rr.Count == 2 && rr.All(x => Err(x) == "ok"), "단축키 뒤 바뀐 초점에서는 이어서 침");
            ex2.FrontWindow = () => IntPtr.Zero;   // 이 앱의 창이 맨 앞이면 판단하지 않음
            rr = RunBatch(ex2, "tf4", A("{\"op\":\"text\",\"text\":\"ab\"}"), geo: geo);
            Check(rr.Count == 1 && Err(rr[0]) == "ok", "이 앱 창이 맨 앞이면 멈추지 않음");
        }
    }

    /// 1초 찍기: 입력창이 열려 있고 쉬는 때면 찍지 않음, 닫히면 다시 찍음, 1초 찍기에서는 브라우저를 읽지 않음, 요청 찍기는 읽음.
    static void CaptureTests()
    {
        var oldLock = Guard.IsLocked; Guard.IsLocked = () => false;
        try
        {
            var sent = new List<JsonObject>();
            bool askOpen = true;
            var c = new Capture { Send = m => { lock (sent) sent.Add(m); }, WantsBrowser = () => true, PausePoll = () => askOpen };
            c.Poll(); c.Poll();
            Check(c.PollShots == 0 && sent.Count(m => (string)m["type"] == "frame") == 0, "1초 찍기: 입력창이 열려 있고 쉬는 때면 찍지 않음");
            askOpen = false; c.Poll();
            Check(c.PollShots == 1, "1초 찍기: 입력창을 닫으면 다시 찍음");
            c.Poll();
            Check(c.BrowserReads == 0, "1초 찍기: 브라우저를 읽지 않음(바뀌지 않은 프레임 포함)");
            askOpen = true;
            c.Grab(true, "type_open");
            var last = sent.LastOrDefault(m => (string)m["type"] == "frame");
            Console.WriteLine($"     (참고) 요청 찍기 프레임 {(last == null ? "없음(화면 없는 세션)" : (string)last["reason"])}");
            Check(c.BrowserReads == 1 && (last == null || (string)last["reason"] == "type_open"), "요청 찍기(입력창 열기·작업 중 capture): 쉬는 중에도 새 화면을 찍고 브라우저를 읽음");
        }
        finally { Guard.IsLocked = oldLock; }
    }

    public static int Run()
    {
        Environment.SetEnvironmentVariable("HEJO_DRYRUN", "1");
        Log.Test = true;
        bool locked = false, secure = false;
        Guard.IsLocked = () => locked; Guard.FocusedIsSecure = () => secure;
        SendGuard.FrontProc = () => "notepad";
        Executor.HeldModifiers = () => "";            // 실제 키보드 상태를 읽지 않는다
        NameCheck.NamesAt = _ => new List<string>();  // 실제 접근성을 읽지 않는다(못 읽음 = 전처럼 누름)
        var geo = FrameGeometry.Make("D1", new Rectangle(0, 0, 1920, 1080), 1, 1056);

        // 좌표
        Check(geo.FrameW == 1056 && geo.FrameH == 594, "프레임 크기 1056x594");
        var p = geo.ToGlobal(528, 297);
        Check(Math.Abs(p.X - 960) < 0.01 && Math.Abs(p.Y - 540) < 0.01, "프레임 가운데 → 화면 가운데");
        var p2 = geo.ToGlobal(5000, -5);
        Check(p2.X < 1920 && p2.Y == 0, "프레임 밖 좌표는 가장자리로");
        // 굴리기
        var st = Scroll.Steps(300, geo.PixelsPerPx, 100);
        Check(st.Sum() == (int)Math.Round(300 * geo.PixelsPerPx / 100 * 120) && st.All(x => x <= 120 && x > 0), "굴리기: 합이 맞고 한 번에 120 이하");
        Check(Scroll.Sign("up") == 1 && Scroll.Sign("down") == -1 && Scroll.Sign("x") == null, "굴리기 방향");
        // 끝 알림
        Check(FinishView.Decide(true, "5535", "") == (false, "5535"), "짧은 성공 답 → 상태 띠");
        Check(FinishView.Decide(true, string.Join("\n", Enumerable.Range(1, 13).Select(i => "줄" + i)), "").Long, "13줄 답 → 결과 창");
        Check(FinishView.Decide(false, "", "screen locked").Text == "화면이 잠겨서 멈췄어요.", "잠김 실패 문장");
        Check(FinishView.Decide(false, new string('가', 41), "").Long, "41자 실패 → 결과 창");
        // 이름표
        Check(Ink.Resolve("5535", null) == InkStyle.Hand && Ink.Resolve("안녕", null) == InkStyle.Label && Ink.Resolve("a\nb", null) == InkStyle.Label, "손글씨/이름표 고르기");
        var win = new RectangleF(400, 200, 800, 500);
        var at = LabelLayout.Place(new SizeF(200, 60), new PointF(600, 300), new RectangleF(0, 0, 1920, 1080), win);
        Check(!new RectangleF(at, new SizeF(200, 60)).IntersectsWith(win), "이름표는 맨 앞 창을 가리지 않는 자리");
        // 키
        Check(KeyNames.Vk("cmd") == KeyNames.Vk("ctrl") && KeyNames.Vk("return") == 0x0D && KeyNames.Vk("f13") == 0x7C && KeyNames.Vk("nope") == null, "키 이름(cmd → ctrl)");
        Check(new Config().TalkVk == 0xA3, "말하기 키 기본값 오른쪽 Ctrl");
        {
            var c = new Config();
            Check(c.IsTalk(0xA3, 0x1D) && c.IsTalk(0x19, 0x1D), "오른쪽 Ctrl: VK_RCONTROL 과 1종 키보드 VK_HANJA(스캔 0x1D)");
            Check(!c.IsTalk(0x19, 0xF1) && !c.IsTalk(0x15, 0x38) && !c.IsTalk(0xA5, 0x38), "한자 전용 키·오른쪽 Alt(murdic)·한/영은 말하기 키가 아님");
            c.talk_key = "right_alt";
            Check(c.IsTalk(0xA5, 0x38) && c.IsTalk(0x15, 0x38) && !c.IsTalk(0x15, 0x72), "오른쪽 Alt 로 바꾸면 1종 한/영(0x38)만, 따로 있는 한/영 키(0x72)는 아님");
        }

        var ex = new Executor { PostEvents = false };
        // 실행 줄
        var r = RunBatch(ex, "t1", A("{\"op\":\"click\",\"x\":10,\"y\":10}", "{\"op\":\"text\",\"text\":\"ab\"}"), geo: geo);
        Check(r.Count == 2 && r.All(x => (bool)x["ok"]), "클릭·글 넣기 결과 둘");
        r = RunBatch(ex, "t2", A("{\"op\":\"press\",\"key\":\"nokey\"}", "{\"op\":\"press\",\"key\":\"a\"}"), geo: geo);
        Check(r.Count == 2 && !(bool)r[0]["ok"] && Err(r[1]) == "skipped", "하나가 실패하면 남은 것은 skipped");
        r = RunBatch(ex, "t3", A("{\"op\":\"press\",\"key\":\"a\"}"), expire: 0.000001, geo: geo);
        Check(r.Count == 1 && Err(r[0]) == "expired", "만료된 묶음은 expired");
        ex.Cancel("t4");
        r = RunBatch(ex, "t4", A("{\"op\":\"press\",\"key\":\"a\"}"), geo: geo);
        Check(r.Count == 1 && Err(r[0]) == "cancelled", "취소된 작업의 묶음은 cancelled");
        locked = true;
        r = RunBatch(ex, "t5", A("{\"op\":\"press\",\"key\":\"a\"}", "{\"op\":\"press\",\"key\":\"b\"}"), geo: geo);
        Check(r.Count == 2 && r.All(x => Err(x) == "screen locked"), "잠기면 screen locked, 남은 것도");
        locked = false; secure = true;
        r = RunBatch(ex, "t6", A("{\"op\":\"text\",\"text\":\"pw\"}", "{\"op\":\"click\",\"x\":1,\"y\":1}"), geo: geo);
        Check(r.Count == 2 && Err(r[0]) == "secure field" && Err(r[1]) == "secure field", "암호 칸이면 secure field");
        secure = false;
        // 멈춤: 긴 글 도중 CancelAll → 남은 결과를 보내지 않는다
        int n0 = ex.PostedCount;
        r = RunBatch(ex, "t7", A("{\"op\":\"text\",\"text\":\"" + new string('x', 200) + "\"}", "{\"op\":\"press\",\"key\":\"a\"}"), during: () => { Thread.Sleep(100); ex.CancelAll(); }, geo: geo);
        Check(r.Count <= 1 && r.All(x => Err(x) == "stopped") && ex.PostedCount - n0 < 200, "멈추면 도는 동작은 stopped, 남은 동작·결과 없음");
        // 끌기 도중 멈춤 → leftUp
        int before = ex.PostedLog.Count;
        ex.DragHook = i => { if (i == 2) ex.CancelAll(); };
        RunBatch(ex, "t8", A("{\"op\":\"drag\",\"x\":10,\"y\":10,\"x2\":500,\"y2\":500}"), geo: geo);
        ex.DragHook = null;
        var log = ex.PostedLog;
        Check(log.Count > 0 && log[^1].kind == 0 && (log[^1].v & N.MOUSEEVENTF_LEFTUP) != 0, "끌기 도중 멈춰도 leftUp");
        // 끌기 정상
        r = RunBatch(ex, "t9", A("{\"op\":\"drag\",\"x\":10,\"y\":10,\"x2\":500,\"y2\":500}"), geo: geo);
        log = ex.PostedLog;
        Check(r.Count == 1 && (bool)r[0]["ok"] && log.Count(x => x.kind == 0 && (x.v & N.MOUSEEVENTF_LEFTUP) != 0) >= 1, "끌기 끝에 leftUp");
        // 한 획 끌기(drag path): 반지름 120 원 17점(끝 점 = 첫 점)
        {
            string circle = "[" + string.Join(",", Enumerable.Range(0, 17).Select(i =>
            {
                double a = 2 * Math.PI * (i % 16) / 16;
                return $"[{528 + 120 * Math.Cos(a):0.##},{297 + 120 * Math.Sin(a):0.##}]";
            })) + "]";
            string Path(string pts) => "{\"op\":\"drag\",\"path\":" + pts + "}";
            var pts0 = Executor.PathPoints((JsonArray)JsonNode.Parse(circle), geo);
            var steps = Executor.PathSteps(pts0, geo.Scale);
            double secs = Executor.PathSeconds(pts0, geo.Scale);
            int b0 = ex.PostedLog.Count;
            var sw = System.Diagnostics.Stopwatch.StartNew();
            r = RunBatch(ex, "p1", A(Path(circle)), geo: geo);
            double took = sw.Elapsed.TotalSeconds;
            var ev = ex.PostedLog.Skip(b0).Where(x => x.kind == 0).Select(x => x.v).ToList();
            bool order = ev.Count == steps.Count + 3 && (ev[0] & (N.MOUSEEVENTF_LEFTDOWN | N.MOUSEEVENTF_LEFTUP)) == 0
                && (ev[1] & N.MOUSEEVENTF_LEFTDOWN) != 0 && ev.Skip(2).Take(steps.Count).All(v => (v & (N.MOUSEEVENTF_LEFTDOWN | N.MOUSEEVENTF_LEFTUP)) == 0)
                && (ev[^1] & N.MOUSEEVENTF_LEFTUP) != 0;
            Check(r.Count == 1 && (bool)r[0]["ok"] && order, "path: 옮김 → 누름 → 중간 점 × PathSteps → 뗌");
            Check(took >= secs && took <= secs + 0.6 + 0.1, $"path: 시간이 길이에 맞음({took:0.00}초, 기준 {secs:0.00})");
            bool corners = pts0.Skip(1).All(c => steps.Any(q => Math.Abs(q.X - c.X) < 0.01 && Math.Abs(q.Y - c.Y) < 0.01));
            Check(corners && Math.Abs(steps[^1].X - pts0[^1].X) < 0.01 && Math.Abs(steps[^1].Y - pts0[^1].Y) < 0.01, "path: 꼭짓점을 모두 지나고 끝 점에서 끝남");
            var shortP = Executor.PathPoints((JsonArray)JsonNode.Parse("[[10,10],[12,10]]"), geo);
            var zig = Executor.PathPoints((JsonArray)JsonNode.Parse("[" + string.Join(",", Enumerable.Range(0, 40).Select(i => $"[{(i % 2 == 0 ? 10 : 1000)},{10 + i * 10}]")) + "]"), geo);
            Check(Executor.PathSeconds(shortP, 1) == 0.3 && Executor.PathSeconds(zig, 1) == 2.0, "path: 짧은 획 0.3초, 긴 지그재그 2.0초");
            string many = "[" + string.Join(",", Enumerable.Range(0, 65).Select(i => $"[{i},{i}]")) + "]";
            var bad = new[] { "[[10,10]]", many, "[[-1,5],[10,10]]", $"[[{geo.FrameW},5],[10,10]]", $"[[5,{geo.FrameH + 3}],[10,10]]",
                "[[NaN,5],[10,10]]", "[[1e999,5],[10,10]]", "[[true,5],[10,10]]", "[[\"5\",5],[10,10]]", "[[1,2,3],[10,10]]", "[[1],[10,10]]" };
            bool allBad = true;
            foreach (var b in bad)
            {
                int c0 = ex.PostedLog.Count;
                List<JsonObject> rr;
                try { rr = RunBatch(ex, "pb", A(Path(b)), geo: geo); }
                catch { rr = new List<JsonObject> { new JsonObject { ["error"] = Executor.BadPath, ["ok"] = false } }; }   // NaN 은 JSON 으로 못 읽음 = 보낼 수 없음
                if (!(rr.Count == 1 && Err(rr[0]) == Executor.BadPath && ex.PostedLog.Count == c0)) { allBad = false; Log.W("틀린 path 통과: " + b); }
            }
            Check(allBad, "path: 틀린 점 목록은 path 틀림, 넣은 입력 0");
            bool Ends(string task, Action<int> hook, Action after = null, string more = null)
            {
                int c0 = ex.PostedLog.Count;
                ex.DragHook = hook;
                var items = more == null ? A(Path(circle)) : A(Path(circle), more);
                var rr = RunBatch(ex, task, items, geo: geo);
                ex.DragHook = null; after?.Invoke();
                var e = ex.PostedLog.Skip(c0).Where(x => x.kind == 0).Select(x => x.v).ToList();
                bool ok = e.Count > 0 && (e[^1] & N.MOUSEEVENTF_LEFTUP) != 0 && e.Count(v => (v & N.MOUSEEVENTF_LEFTDOWN) != 0) == 1;
                if (more != null) ok = ok && rr.Count == 2 && Err(rr[1]) == "skipped";
                return ok;
            }
            Check(Ends("pc1", i => { if (i == 3) ex.CancelAll(); }), "path 도중 멈춤(CancelAll·연결 끊김): 뗌 1번");
            Check(Ends("pc2", i => { if (i == 3) ex.Cancel("pc2"); }), "path 도중 이 작업 취소: 뗌");
            Check(Ends("pc3", i => { if (i == 3) locked = true; }, () => locked = false), "path 도중 잠김: 뗌");
            Check(Conn.Caps.Contains("path") && Conn.Caps.Contains("front_title") && Conn.Caps.Contains("send_guard"), "hello caps 에 path");
            Check(Ends("pc4", i => { if (i == 3) throw new ExecError("hook"); }, null, "{\"op\":\"press\",\"key\":\"a\"}"), "path 도중 오류: 뗌, 뒤 동작 skipped");
        }
        // 단축키: 누른 수정키를 모두 뗀다
        int k0 = ex.PostedLog.Count;
        RunBatch(ex, "t10", A("{\"op\":\"hotkey\",\"keys\":[\"ctrl\",\"shift\",\"s\"]}"), geo: geo);
        var ks = ex.PostedLog.Skip(Math.Max(0, k0 - 0)).Where(x => x.kind == 1).ToList();
        Check(ks.Count(x => (x.v & 0x10000) == 0) == ks.Count(x => (x.v & 0x10000) != 0), "단축키: 누른 만큼 뗀다");
        // 확인 창 열린 동안 기다리다 만료
        bool copen = true; ex.ConfirmOpen = () => copen;
        r = RunBatch(ex, "t11", A("{\"op\":\"press\",\"key\":\"a\"}"), expire: 0.3, geo: geo);
        Check(r.Count == 1 && Err(r[0]) == "expired", "확인 창을 기다리다 만료되면 expired");
        copen = false; ex.ConfirmOpen = () => false;
        // 확인 창: 앱이 만든 클릭 막기
        Check(ConfirmPanel.IsFromApp(true, 0, 100) && ConfirmPanel.IsFromApp(false, 99.9, 100) && !ConfirmPanel.IsFromApp(false, 0, 100), "확인 창: injected·0.3초 안 클릭은 막음");
        // Esc 두 번
        var kw = new KeyWatcher(); int stops = 0; var talks = new List<bool>();
        kw.OnStop = () => stops++; kw.OnTalk = d => talks.Add(d);
        kw.Handle(0x1B, true, false, false, 10.0); kw.Handle(0x1B, false, true, false, 10.05); kw.Handle(0x1B, true, false, false, 10.2);
        Check(stops == 1, "Esc 두 번 → 멈춤");
        kw.Handle(0x1B, true, false, true, 20.0); kw.Handle(0x1B, true, false, true, 20.1);
        Check(stops == 1 && kw.IgnoredSynthetic == 2, "앱이 넣은 Esc 는 멈춤으로 보지 않음");
        kw.Handle(0x1B, true, false, false, 30.0); kw.Handle(0x1B, true, false, false, 30.3);
        Check(stops == 1, "Esc 눌러 둠(자동 반복)은 두 번이 아님");
        kw.Handle(0x1B, false, true, false, 30.4);
        kw.Handle(0x1B, true, false, false, 40.0); kw.Handle(0x1B, false, true, false, 40.05); kw.Handle(0x41, true, false, false, 40.1); kw.Handle(0x1B, true, false, false, 40.2);
        Check(stops == 1, "사이에 다른 키가 끼면 두 번이 아님");
        kw.Handle(0xA3, true, false, false, 50); kw.Handle(0xA3, true, false, false, 50.1); kw.Handle(0xA3, false, true, false, 51);
        Check(talks.SequenceEqual(new[] { true, false }), "말하기 키 누름·뗌");

        // 보내기 관문
        string title = "나와의 채팅", kind = "edit", value = "안녕"; string nameAt = null;
        SendGuard.FocusedTitle = () => title; SendGuard.FocusedKind = () => kind; SendGuard.FocusedValue = () => value; SendGuard.NameAt = _ => nameAt;
        SendGuard.FrontProc = () => "notepad";
        Check(SendGuard.Decide(J("{\"op\":\"press\",\"key\":\"enter\"}")).v == SendGuard.V.Pass, "메신저가 아니면 통과");
        SendGuard.FrontProc = () => "kakaotalk";
        var d = SendGuard.Decide(J("{\"op\":\"press\",\"key\":\"enter\"}"));
        Check(d.v == SendGuard.V.Block && d.title == title, "메신저 Enter, 허락 없음 → 막고 제목");
        Check(SendGuard.Decide(J("{\"op\":\"press\",\"key\":\"enter\",\"send_ok\":\"나와의 채팅\"}")).v == SendGuard.V.SendAllowed, "제목이 같으면 보냄");
        Check(SendGuard.Decide(J("{\"op\":\"press\",\"key\":\"enter\",\"send_ok\":\"나와의 채팅 \"}")).v == SendGuard.V.Block, "글자까지 다르면 막음");
        Check(SendGuard.Decide(J("{\"op\":\"hotkey\",\"keys\":[\"shift\",\"enter\"]}")).v == SendGuard.V.Pass, "shift+Enter 는 줄바꿈");
        value = "  ";
        Check(SendGuard.Decide(J("{\"op\":\"press\",\"key\":\"enter\",\"send_ok\":\"나와의 채팅\"}")).v == SendGuard.V.NoInput, "빈 글 칸 Enter → input not focused");
        value = "안녕"; kind = "search";
        Check(SendGuard.Decide(J("{\"op\":\"press\",\"key\":\"enter\"}")).v == SendGuard.V.Pass, "찾기 칸 Enter 는 보내기 아님");
        kind = "edit"; title = "카카오톡";
        Check(SendGuard.Decide(J("{\"op\":\"press\",\"key\":\"enter\"}")).v == SendGuard.V.Pass, "카카오톡 본 창 Enter 는 보내기 아님");
        title = "나와의 채팅"; nameAt = "전송";
        Check(SendGuard.Decide(J("{\"op\":\"click\",\"x\":1,\"y\":1}"), new PointF(1, 1)).v == SendGuard.V.Block, "「전송」 단추 클릭도 관문");
        title = null; nameAt = null;
        Check(SendGuard.Decide(J("{\"op\":\"press\",\"key\":\"enter\",\"send_ok\":\"x\"}")).v == SendGuard.V.Block, "제목을 못 읽으면 막음");
        title = "다른 방";
        Check(!SendGuard.TextAllowed(J("{\"op\":\"text\",\"text\":\"a\",\"text_to\":\"나와의 채팅\"}")) && SendGuard.TextAllowed(J("{\"op\":\"text\",\"text\":\"a\"}")), "text_to: 다른 방에는 글을 넣지 않음");
        Check(SendGuard.SentVerdict("a", "") == true && SendGuard.SentVerdict("a", "a") == false && SendGuard.SentVerdict("a", "b") == null, "보낸 뒤 글 칸 판정");
        // 실행 줄에서: 메신저 맨 Enter 는 막고 send_to
        title = "나와의 채팅"; value = "안녕"; kind = "edit";
        r = RunBatch(ex, "t12", A("{\"op\":\"press\",\"key\":\"enter\"}"), geo: geo);
        Check(r.Count == 1 && Err(r[0]) == "send needs confirm" && (string)r[0]["send_to"] == "나와의 채팅", "실행 줄: send needs confirm + send_to");
        value = "";
        int ret0 = ex.BareReturns;
        Executor.SentWait = 0.2;
        SendGuard.FocusedValue = () => value;
        value = "안녕";
        var vals = new Queue<string>(new[] { "안녕", "" });
        SendGuard.FocusedValue = () => vals.Count > 0 ? vals.Dequeue() : "";
        r = RunBatch(ex, "t13", A("{\"op\":\"press\",\"key\":\"enter\",\"send_ok\":\"나와의 채팅\"}"), geo: geo);
        Check(r.Count == 1 && (bool)r[0]["ok"] && (bool)r[0]["send"] && r[0]["sent"] is JsonValue sv && sv.GetValue<bool>(), "허락된 보내기: send:true, sent:true");
        SendGuard.FocusedValue = () => "안녕";
        r = RunBatch(ex, "t14", A("{\"op\":\"text\",\"text\":\"a\\nb\"}"), geo: geo);
        var ks2 = ex.PostedLog.Where(x => x.kind == 1).ToList();
        Check(r.Count == 1 && (bool)r[0]["ok"] && ex.BareReturns == ret0 + 1, "메신저 글의 줄바꿈은 shift+Enter(맨 Enter 는 허락된 보내기 하나뿐)");
        SendGuard.FrontProc = () => "notepad";
        r = RunBatch(ex, "t15", A("{\"op\":\"press\",\"key\":\"enter\",\"messenger_only\":true}"), geo: geo);
        Check(r.Count == 1 && Err(r[0]) == "front app is not a messenger", "messenger_only: 메신저가 아니면 넣지 않음");

        // 앱 찾기
        AppFinder.List = () => new List<AppFinder.Candidate> { new("계산기", "calc!App"), new("메모장", "np!App"), new("파일 탐색기", "Microsoft.Windows.Explorer"), new("카카오톡", "kakao"), new("설정", "windows.immersivecontrolpanel_cw5n1h2txyewy!microsoft.windows.immersivecontrolpanel") };
        Check(AppFinder.Find("Calculator")?.Name == "계산기" && AppFinder.Find("메모장")?.Name == "메모장" && AppFinder.Find("Finder")?.Name == "파일 탐색기", "앱 찾기: 영문·한글·별명");
        Check(AppFinder.Find("카카오톡") == null && AppFinder.Find("KakaoTalk") == null, "카카오톡은 열지 않음");
        Check(AppFinder.Find("푸른고래노트") == null, "없는 앱은 못 찾음");
        r = RunBatch(ex, "t16", A("{\"op\":\"open_app\",\"name\":\"푸른고래노트\"}"), geo: geo);
        Check(r.Count == 1 && Err(r[0]) == "app not found", "없는 앱 → app not found");

        BoxTests();
        UpgradeTests();
        SetupTests(geo);
        LiveTests(geo);
        CaptureTests();

        Console.WriteLine($"{total - fails}/{total} 통과");
        return fails == 0 ? 0 : 1;
    }
}

/// HEJO_TEST_HOOKS=1 일 때 브레인 시험이 부르는 것(실제 화면은 건드리지 않는다).
static class TestHooks
{
    public static void Run(App app, JsonObject m)
    {
        var cmd = (string)m["cmd"] ?? "";
        var rep = new JsonObject { ["type"] = "_test_report", ["cmd"] = cmd };
        switch (cmd)
        {
            case "user_esc_esc":
                {
                    double t0 = Clock.Now();
                    app.keys.Handle(0x1B, true, false, false, t0); app.keys.Handle(0x1B, false, true, false, t0 + 0.05); app.keys.Handle(0x1B, true, false, false, t0 + 0.15);
                    Task.Run(() => { while (app.exec.Busy) Thread.Sleep(1); app.conn.Send(new JsonObject { ["type"] = "_test_report", ["cmd"] = cmd, ["t_esc"] = t0, ["t_idle"] = Clock.Now() }); });
                    return;
                }
            case "set_guard":
                if (m["locked"] is JsonValue l) { bool v = l.GetValue<bool>(); Guard.IsLocked = () => v; }
                if (m["secure"] is JsonValue s) { bool v = s.GetValue<bool>(); Guard.FocusedIsSecure = () => v; }
                rep["posted"] = app.exec.PostedCount; break;
            case "posted": rep["posted"] = app.exec.PostedCount; break;
            case "last":
                rep["posted"] = app.exec.PostedCount; rep["open_app"] = app.exec.LastOpenApp;
                if (app.lastFinish is var (lg, tx)) rep["finish"] = new JsonObject { ["kind"] = lg ? "long" : "short", ["text"] = tx };
                if (app.result.LastShown is var (rt, ok)) rep["result_window"] = new JsonObject { ["text"] = rt, ["ok"] = ok };
                break;
            case "confirm_answer": app.confirm.Close(m["allow"] is JsonValue a && a.GetValue<bool>()); return;
        }
        app.conn.Send(rep);
    }
}
