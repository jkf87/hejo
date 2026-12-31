using System.Diagnostics;
using System.Drawing;
using System.Text.Json.Nodes;
using System.Windows.Automation;
using System.Windows.Forms;

namespace OsdWin;

/// 측정 실행기가 쓰는 모드. 화면 계정에서 돈다. 결과는 표준 출력 JSON 한 줄.
/// 창 제목은 우리가 시험에 쓰는 앱(계산기·메모장·설정·탐색기)만 낸다.
static class Tools
{
    static readonly HashSet<string> TestProcs = new() { "calculatorapp", "notepad", "systemsettings", "explorer", "applicationframehost" };
    static readonly HashSet<string> SkipClasses = new() { "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "Progman", "WorkerW", "Windows.UI.Core.CoreWindow" };

    public static List<IntPtr> TopWindows()
    {
        var o = new List<IntPtr>();
        N.EnumWindows((h, _) =>
        {
            if (N.IsWindowVisible(h) && !N.Cloaked(h) && N.GetWindow(h, 4 /*GW_OWNER*/) == IntPtr.Zero)
            {
                var r = N.Frame(h);
                if (r.W > 40 && r.H > 40 && !SkipClasses.Contains(N.ClassName(h)) && (N.GetWindowLong(h, -20) & 0x80) == 0) o.Add(h);
            }
            return true;
        }, IntPtr.Zero);
        return o;
    }

    /// 창 소유 프로세스. UWP 틀(ApplicationFrameHost)이면 안의 앱 프로세스.
    public static string Owner(IntPtr h)
    {
        var p = N.ProcName(N.Pid(h));
        if (p != "applicationframehost") return p;
        string inner = p;
        N.EnumChildWindows(h, (c, _) => { var q = N.ProcName(N.Pid(c)); if (q != "applicationframehost") { inner = q; return false; } return true; }, IntPtr.Zero);
        return inner;
    }

    public static JsonObject WinInfo(IntPtr h)
    {
        var r = N.Frame(h); var own = Owner(h);
        var o = new JsonObject { ["hwnd"] = (long)h, ["proc"] = own, ["class"] = N.ClassName(h), ["rect"] = new JsonArray(r.L, r.T, r.W, r.H), ["min"] = N.IsIconic(h) };
        if (TestProcs.Contains(own)) o["title"] = N.WindowText(h);
        return o;
    }

    public static int Run(string[] a)
    {
        try
        {
            switch (a[0])
            {
                case "--windows":
                    Console.WriteLine(new JsonObject { ["front"] = WinInfo(N.GetForegroundWindow()), ["windows"] = new JsonArray(TopWindows().Select(h => (JsonNode)WinInfo(h)).ToArray()), ["locked"] = Guard.RealLocked() }.ToJsonString());
                    return 0;
                case "--tidy": return Tidy(a[1], a[2]);
                case "--probe": Console.WriteLine(Probe(a[1]).ToJsonString()); return 0;
                case "--close": return Close(a[1], a.Length > 2 ? a[2] : null);
                case "--ime":
                    if (a[1] == "on") Ime.SetNative(true); else if (a[1] == "off") Ime.SetNative(false);
                    Console.WriteLine(new JsonObject { ["mode"] = Ime.Mode() }.ToJsonString()); return 0;
                case "--imetest": Console.WriteLine(ImeTest(a.Length > 1 ? a[1] : "notepad").ToJsonString()); return 0;
                case "--shot":
                    {
                        // 확인용 화면 그림(측정 기록 폴더에만, 저장소에는 넣지 않는다)
                        var g = Capture.GeometryOf(Capture.Pick());
                        using var full = Capture.Shot(g.Bounds);
                        using var small = new Bitmap(full, g.FrameW, g.FrameH);
                        File.WriteAllBytes(a[1], Capture.Jpeg(small, 70));
                        Console.WriteLine("{\"ok\":true}"); return 0;
                    }
            }
        }
        catch (Exception e) { Console.WriteLine(new JsonObject { ["error"] = e.Message }.ToJsonString()); return 1; }
        return 2;
    }

    /// hide: 보이는 창을 모두 내려 두고 목록을 파일에 쓴다. show: 그 창 가운데 아직 내려가 있는 것만 되돌린다.
    static int Tidy(string mode, string file)
    {
        if (mode == "hide")
        {
            var hs = TopWindows().Where(h => N.Pid(h) != (uint)Environment.ProcessId && !N.IsIconic(h)).ToList();
            File.WriteAllLines(file, hs.Select(h => ((long)h).ToString()));
            foreach (var h in hs) N.ShowWindow(h, 6 /*SW_MINIMIZE*/);
            Console.WriteLine(new JsonObject { ["hidden"] = hs.Count }.ToJsonString());
            return 0;
        }
        int n = 0;
        if (File.Exists(file))
            foreach (var l in File.ReadAllLines(file).Reverse())
                if (long.TryParse(l, out long v) && N.IsIconic((IntPtr)v)) { N.ShowWindow((IntPtr)v, 4 /*SW_SHOWNOACTIVATE*/); n++; }
        Console.WriteLine(new JsonObject { ["restored"] = n }.ToJsonString());
        return 0;
    }

    static AutomationElement WindowOf(string proc) =>
        TopWindows().Where(h => Owner(h) == proc).Select(h => Uia.Try(() => AutomationElement.FromHandle(h), 3000)).FirstOrDefault(e => e != null);

    static string NameById(AutomationElement root, string id) => Uia.Try(() =>
        root?.FindFirst(TreeScope.Descendants, new PropertyCondition(AutomationElement.AutomationIdProperty, id))?.Current.Name, 4000);

    public static JsonObject Probe(string what)
    {
        var o = new JsonObject { ["what"] = what };
        switch (what)
        {
            case "calc":
                {
                    var h = TopWindows().FirstOrDefault(x => Owner(x) == "calculatorapp");
                    o["open"] = h != IntPtr.Zero;
                    if (h == IntPtr.Zero) break;
                    var r = N.Frame(h);
                    o["rect"] = new JsonArray(r.L, r.T, r.W, r.H);
                    var scr = Screen.FromHandle(h).Bounds;
                    o["screen"] = new JsonArray(scr.X, scr.Y, scr.Width, scr.Height);
                    var el = Uia.Try(() => AutomationElement.FromHandle(h), 3000);
                    o["display"] = NameById(el, "CalculatorResults");
                    o["mode"] = NameById(el, "Header");
                    o["expression"] = NameById(el, "CalculatorExpression");
                    break;
                }
            case "notepad":
                {
                    var arr = new JsonArray();
                    foreach (var h in TopWindows().Where(x => Owner(x) == "notepad"))
                    {
                        var el = Uia.Try(() => AutomationElement.FromHandle(h), 3000);
                        var doc = Uia.Try(() => el?.FindFirst(TreeScope.Descendants, new OrCondition(
                            new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.Document),
                            new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.Edit))), 4000);
                        var tabs = Uia.Try(() => el?.FindAll(TreeScope.Descendants, new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.TabItem))
                            .Cast<AutomationElement>().Select(t => t.Current.Name).ToList(), 4000) ?? new List<string>();
                        arr.Add(new JsonObject { ["title"] = N.WindowText(h), ["text"] = Uia.Value(doc), ["tabs"] = new JsonArray(tabs.Select(t => (JsonNode)t).ToArray()) });
                    }
                    o["windows"] = arr;
                    break;
                }
            case "settings":
                {
                    var el = WindowOf("systemsettings");
                    o["open"] = el != null;
                    var names = Uia.Try(() => el?.FindAll(TreeScope.Descendants, new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.ListItem))
                        .Cast<AutomationElement>().Select(t => t.Current.Name).Where(n => !string.IsNullOrWhiteSpace(n)).ToList(), 8000);
                    o["items"] = new JsonArray((names ?? new List<string>()).Select(n => (JsonNode)n).ToArray());
                    break;
                }
            case "explorer":
                {
                    var arr = new JsonArray();
                    StaRun(() =>
                    {
                        dynamic sh = Activator.CreateInstance(Type.GetTypeFromProgID("Shell.Application"));
                        foreach (dynamic w in sh.Windows())
                        {
                            try
                            {
                                string url = w.LocationURL; int mode = -1, count = -1; string path = "";
                                try { mode = Convert.ToInt32(w.Document.CurrentViewMode); } catch { }
                                try { path = w.Document.Folder.Self.Path; count = w.Document.Folder.Items().Count; } catch { }
                                arr.Add(new JsonObject { ["url"] = url, ["path"] = path, ["view"] = mode, ["count"] = count, ["hwnd"] = (long)w.HWND });
                            }
                            catch { }
                        }
                    });
                    o["windows"] = arr;
                    break;
                }
        }
        return o;
    }

    static void StaRun(Action f)
    {
        var t = new Thread(() => { try { f(); } catch { } });
        t.SetApartmentState(ApartmentState.STA); t.Start(); t.Join(10000);
    }

    /// 치우기: 우리가 시험에서 연 것만. calc·settings 는 창을 닫는다. notepad 는 탭마다 닫고 「저장 안 함」을 누른다.
    /// explorer 는 arg 폴더를 보는 창만 닫는다. (시험 전용 Edge 는 측정 실행기가 끈다.)
    static int Close(string what, string arg)
    {
        int n = 0;
        switch (what)
        {
            case "calc":
            case "settings":
                foreach (var h in TopWindows().Where(h => Owner(h) == (what == "calc" ? "calculatorapp" : "systemsettings")))
                {
                    if (arg == "center")
                    {
                        // 계산기는 닫을 때 자리를 기억한다. 다음 회차가 옮겨진 자리에서 시작하지 않게 가운데로 옮긴 뒤 닫는다.
                        var r = N.Frame(h); var wa = Screen.FromHandle(h).WorkingArea;
                        N.GetWindowRect(h, out var wr);
                        N.MoveWindow(h, wa.X + (wa.Width - wr.W) / 2, wa.Y + (wa.Height - wr.H) / 2, wr.W, wr.H, true);
                        Thread.Sleep(400);
                    }
                    N.PostMessage(h, N.WM_CLOSE, IntPtr.Zero, IntPtr.Zero); n++;
                }
                break;
            case "notepad":
                n = CloseNotepad();
                break;
            case "explorer":
                StaRun(() =>
                {
                    dynamic sh = Activator.CreateInstance(Type.GetTypeFromProgID("Shell.Application"));
                    var list = new List<dynamic>();
                    foreach (dynamic w in sh.Windows()) list.Add(w);
                    foreach (var w in list)
                    {
                        try
                        {
                            string p = w.Document.Folder.Self.Path;
                            if (p.StartsWith(arg, StringComparison.OrdinalIgnoreCase))
                            {
                                try { w.Document.CurrentViewMode = 1u; Thread.Sleep(300); } catch { }   // 다음 회차를 위해 아이콘 보기로 되돌린다
                                w.Quit(); n++;
                            }
                        }
                        catch { }
                    }
                });
                break;
        }
        Console.WriteLine(new JsonObject { ["closed"] = n }.ToJsonString());
        return 0;
    }

    /// 한글 입력기 시험: 대상 칸(메모장 새 탭·설정 검색 칸)에 입력기 한글/영문 × 앱 입력기 전환 켬/끔 네 경우로 글을 넣고 읽어 대조한다.
    static JsonObject ImeTest(string target)
    {
        var o = new JsonObject { ["target"] = target };
        var ex = new Executor { PostEvents = true };
        const string sample = "abc 123 가나다 x=1";
        IntPtr win = IntPtr.Zero;
        if (target == "notepad")
        {
            Process.Start(new ProcessStartInfo("notepad.exe") { UseShellExecute = true });
            for (int i = 0; i < 40 && win == IntPtr.Zero; i++) { Thread.Sleep(250); var f = N.GetForegroundWindow(); if (Owner(f) == "notepad") win = f; }
        }
        else
        {
            Process.Start(new ProcessStartInfo("ms-settings:fonts") { UseShellExecute = true });
            for (int i = 0; i < 40 && win == IntPtr.Zero; i++) { Thread.Sleep(250); var f = N.GetForegroundWindow(); if (Owner(f) == "systemsettings") win = f; }
            Thread.Sleep(1500);
        }
        if (win == IntPtr.Zero) { o["error"] = "창이 앞에 오지 않음"; return o; }
        AutomationElement Field()
        {
            var el = Uia.Try(() => AutomationElement.FromHandle(win), 3000);
            if (target == "notepad") return Uia.Focused();
            return Uia.Try(() => el?.FindAll(TreeScope.Descendants, new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.Edit))
                .Cast<AutomationElement>().FirstOrDefault(e => System.Text.RegularExpressions.Regex.IsMatch(e.Current.Name ?? "", "글꼴|검색|search", System.Text.RegularExpressions.RegexOptions.IgnoreCase)), 5000);
        }
        var arr = new JsonArray();
        foreach (bool native in new[] { false, true })
            foreach (bool sw in new[] { false, true })
            {
                var fld = Field();
                if (fld == null) { arr.Add(new JsonObject { ["error"] = "칸 없음" }); continue; }
                Uia.Try(() => { fld.SetFocus(); return true; }, 2000);
                Thread.Sleep(300);
                ex.Hotkey(new List<string> { "ctrl", "a" }, ex.Generation); ex.Hotkey(new List<string> { "backspace" }, ex.Generation);
                // 입력기 상태 맞추기: WM_IME_CONTROL, 안 바뀌면 한/영 키
                Ime.SetNative(native); Thread.Sleep(150);
                if (((Ime.Mode() ?? 0) & 1) != (native ? 1 : 0)) { ex.Hotkey(new List<string> { "hangul" }, ex.Generation); Thread.Sleep(200); }
                long before = Ime.Mode() ?? -1;
                Ime.Enabled = sw;
                ex.TypeText(sample, ex.Generation);
                Ime.Enabled = true;
                Thread.Sleep(400);
                var got = Uia.Value(Field()) ?? "";
                arr.Add(new JsonObject { ["ime_native"] = native, ["mode_before"] = before, ["switch"] = sw, ["got"] = got.Trim(), ["ok"] = got.Trim() == sample });
            }
        o["cases"] = arr;
        var last = Field();
        if (last != null) { Uia.Try(() => { last.SetFocus(); return true; }, 2000); ex.Hotkey(new List<string> { "ctrl", "a" }, ex.Generation); ex.Hotkey(new List<string> { "backspace" }, ex.Generation); }
        Ime.SetNative(false);
        return o;
    }

    /// 메모장: 앞으로 가져와 ctrl+w 로 탭을 하나씩 닫는다. 저장을 묻는 창이 뜨면 「저장 안 함」을 누른다(우리 시험 글만 있는 탭).
    static int CloseNotepad()
    {
        var ex = new Executor { PostEvents = true };
        int n = 0;
        for (int i = 0; i < 30; i++)
        {
            var h = TopWindows().FirstOrDefault(x => Owner(x) == "notepad");
            if (h == IntPtr.Zero) break;
            if (N.IsIconic(h)) N.ShowWindow(h, 9);
            N.SetForegroundWindow(h);
            Thread.Sleep(250);
            if (N.GetForegroundWindow() != h) { Log.W("메모장을 앞으로 가져오지 못함"); break; }
            ex.Hotkey(new List<string> { "ctrl", "w" }, ex.Generation);
            Thread.Sleep(600);
            var el = Uia.Try(() => AutomationElement.FromHandle(h), 3000);
            var dont = Uia.Try(() => el?.FindAll(TreeScope.Descendants, new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.Button))
                .Cast<AutomationElement>().FirstOrDefault(b => b.Current.Name is "저장 안 함" or "Don't save" or "저장하지 않음"), 4000);
            if (dont != null && dont.TryGetCurrentPattern(InvokePattern.Pattern, out object ip)) { ((InvokePattern)ip).Invoke(); Thread.Sleep(400); }
            n++;
        }
        return n;
    }
}

/// 시험 전 알림: 가운데에 N초 세는 창. Esc 두 번이면 1 로 끝난다(시작하지 않음).
class NoticeForm : FloatForm
{
    public int Code;
    public NoticeForm(string text, int sec)
    {
        FormBorderStyle = FormBorderStyle.None; BackColor = Color.FromArgb(20, 70, 75); Size = new Size(640, 150);
        var wa = Screen.PrimaryScreen.WorkingArea; Location = new Point(wa.X + (wa.Width - 640) / 2, wa.Y + 60);
        var lb = new Label { Dock = DockStyle.Fill, ForeColor = Color.White, Font = new Font("맑은 고딕", 14f, FontStyle.Bold), TextAlign = ContentAlignment.MiddleCenter };
        Controls.Add(lb);
        var kw = new KeyWatcher();
        kw.OnStop = () => { Code = 1; Close(); };
        Shown += (_, _) => kw.Start();
        FormClosed += (_, _) => kw.Stop();
        double end = Clock.Now() + sec;
        var t = new System.Windows.Forms.Timer { Interval = 200 };
        t.Tick += (_, _) =>
        {
            int left = (int)Math.Ceiling(end - Clock.Now());
            lb.Text = $"{text}\n{left}초 뒤 시작 · 멈추려면 Esc 두 번";
            if (left <= 0) { t.Stop(); Close(); }
        };
        t.Start();
    }
}
