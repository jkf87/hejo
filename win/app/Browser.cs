using System.Drawing;
using System.Globalization;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;
using System.Text.Json.Nodes;
using System.Windows.Automation;

namespace OsdWin;

/// 접근성 요소를 갈아 끼울 수 있게 감싼 꼴(시험은 가짜 나무를 쓴다). 묻는 값은 모두 실패하면 null.
class UNode
{
    public Func<string> Type = () => null;        // "Document" "Edit" "TabItem" "Button" "Text" "Window" …
    public Func<string> Name = () => null;
    public Func<string> Value = () => null;       // ValuePattern
    public Func<string> Label = () => null;       // LabeledBy 의 이름
    public Func<Rectangle?> Rect = () => null;    // 화면 물리 픽셀
    public Func<bool?> Selected = () => null;     // SelectionItemPattern
    public Func<UNode> Parent = () => null;
    public Func<List<UNode>> Children = () => new();

    public static UNode Fake(string type, string name = null, string value = null, Rectangle? rect = null, bool? selected = null, params UNode[] kids)
    {
        var n = new UNode { Type = () => type, Name = () => name, Value = () => value, Rect = () => rect, Selected = () => selected };
        var list = kids.ToList();
        foreach (var k in list) { var me = n; k.Parent = () => me; }
        n.Children = () => list;
        return n;
    }

    static T Try<T>(Func<T> f) { try { return f(); } catch { return default; } }

    /// 실제 UI Automation 요소(ControlView).
    public static UNode Of(AutomationElement e)
    {
        if (e == null) return null;
        var w = TreeWalker.ControlViewWalker;
        return new UNode
        {
            Type = () => Try(() => e.Current.ControlType.ProgrammaticName?.Replace("ControlType.", "")),
            Name = () => Try(() => e.Current.Name),
            Value = () => Try(() => e.TryGetCurrentPattern(ValuePattern.Pattern, out var p) ? ((ValuePattern)p).Current.Value : null),
            Label = () => Try(() => e.Current.LabeledBy?.Current.Name),
            Rect = () => Try<Rectangle?>(() =>
            {
                var r = e.Current.BoundingRectangle;
                if (r.IsEmpty || double.IsInfinity(r.Width)) return null;
                return new Rectangle((int)r.X, (int)r.Y, (int)r.Width, (int)r.Height);
            }),
            Selected = () => Try<bool?>(() => e.TryGetCurrentPattern(SelectionItemPattern.Pattern, out var p) ? ((SelectionItemPattern)p).Current.IsSelected : null),
            Parent = () => Try(() => Of(w.GetParent(e))),
            Children = () => Try(() =>
            {
                var l = new List<UNode>();
                var c = w.GetFirstChild(e);
                while (c != null && l.Count < 200) { l.Add(Of(c)); c = w.GetNextSibling(c); }
                return l;
            }) ?? new List<UNode>(),
        };
    }
}

/// 누르기 직전 이름 확인. 견주는 규칙은 맥 NameCheck.swift·브레인 namecheck.py 와 같다(같은 예시 표로 시험).
static class NameCheck
{
    public const int NameMax = 80, MinContain = 2;
    public const string Mismatch = "name_mismatch";
    public const int ParentLevels = 3, InnerDepth = 3, InnerMax = 24;
    public static int TimeoutMs = 150;
    /// 이 꼴의 부모는 보지 않는다(페이지·창처럼 많은 이름을 품는다).
    static readonly HashSet<string> Containers = new() { "Document", "Window", "Pane" };   // 맥 AXWebArea·AXWindow·AXScrollArea 에 해당
    static readonly HashSet<string> OwnValue = new() { "Text", "Hyperlink", "Button", "MenuItem", "ComboBox", "Header", "HeaderItem", "DataItem", "TabItem", "RadioButton", "CheckBox", "ListItem", "TreeItem", "SplitButton" };

    /// NFKC, 소문자, 글자(L)·숫자(N)만 남긴다.
    public static string Norm(string s)
    {
        if (string.IsNullOrEmpty(s)) return "";
        var t = s.Normalize(NormalizationForm.FormKC).ToLowerInvariant();
        var b = new StringBuilder();
        for (int i = 0; i < t.Length; i++)
        {
            var cat = CharUnicodeInfo.GetUnicodeCategory(t, i);
            int len = char.IsSurrogatePair(t, i) ? 2 : 1;
            switch (cat)
            {
                case UnicodeCategory.UppercaseLetter: case UnicodeCategory.LowercaseLetter: case UnicodeCategory.TitlecaseLetter:
                case UnicodeCategory.ModifierLetter: case UnicodeCategory.OtherLetter:
                case UnicodeCategory.DecimalDigitNumber: case UnicodeCategory.LetterNumber: case UnicodeCategory.OtherNumber:
                    b.Append(t, i, len); break;
            }
            i += len - 1;
        }
        return b.ToString();
    }
    static int Scalars(string s) => s.EnumerateRunes().Count();

    /// true 같음(같거나 한 쪽이 다른 쪽을 품음, 품기는 쪽 2자 이상) · false 분명히 다름 · null 못 읽음.
    public static bool? Same(string expect, string found)
    {
        string a = Norm(expect), b = Norm(found);
        if (a.Length == 0 || b.Length == 0) return null;
        if (a == b) return true;
        var (sh, lo) = Scalars(a) <= Scalars(b) ? (a, b) : (b, a);
        return Scalars(sh) >= MinContain && lo.Contains(sh, StringComparison.Ordinal);
    }

    public static bool? AnySame(string expect, IEnumerable<string> cands)
    {
        bool seen = false;
        foreach (var c in cands)
        {
            var r = Same(expect, c);
            if (r == true) return true;
            if (r == false) seen = true;
        }
        return seen ? false : null;
    }

    public static string Clip(string s, int n = NameMax)
    {
        var j = string.Join(" ", (s ?? "").Split((char[])null, StringSplitOptions.RemoveEmptyEntries));
        return j.Length > n ? j[..n] : j;
    }

    /// 한 자리의 이름 후보: 첫 값이 그 요소의 이름. 그다음 부모 몇 단계, 안쪽 글. 시험에서 갈아 끼운다.
    public static Func<PointF, List<string>> NamesAt = RealNamesAt;
    /// 실제 접근성으로 읽기(시험에서 걸린 시간을 잰다).
    public static readonly Func<PointF, List<string>> Real = RealNamesAt;

    static List<string> RealNamesAt(PointF p) => RealRead(p).names;

    /// 이름 관문이 볼 (이름, 종류). 종류는 "button"·"link"·"other". 못 읽으면 이름이 빈 값. 시험에서 갈아 끼운다.
    public static Func<PointF, (string name, string role)> GuardAt = p => RealRead(p).target;

    /// 한 번의 접근성 읽기로 이름 후보와 관문 대상을 같이 얻는다. 같은 자리를 0.5초 안에 또 물으면 앞 값을 쓴다(누르기 한 번에 한 번만 읽음).
    static (PointF p, double t, List<string> names, (string, string) target)? lastRead;
    static readonly object readLock = new();
    static (List<string> names, (string name, string role) target) RealRead(PointF p)
    {
        lock (readLock) if (lastRead is var (lp, lt, ln, lg) && lp == p && Clock.Now() - lt < 0.5) return (ln, lg);
        var t = Task.Run(() => { var n = UNode.Of(AutomationElement.FromPoint(new System.Windows.Point(p.X, p.Y))); return (Names(n), Target(n)); });
        var r = t.Wait(TimeoutMs) && t.Status == TaskStatus.RanToCompletion ? t.Result : (new List<string>(), ((string)null, (string)null));
        lock (readLock) lastRead = (p, Clock.Now(), r.Item1, r.Item2);
        return r;
    }

    /// 이 꼴(자신 또는 부모)이면 단추로 본다: 단추·메뉴 항목·체크·나눔 단추·라디오(토글 단추는 UIA 에서 Button 이다).
    static readonly HashSet<string> ButtonTypes = new() { "Button", "MenuItem", "CheckBox", "SplitButton", "RadioButton" };

    /// 이름 관문 대상(FIX_namelessguard_1): 자신·부모(그릇 전까지 ParentLevels 단계) 가운데 단추가 있으면 그 단추의 이름(없으면 안쪽 글·그림 이름),
    /// 아니면 링크의 이름, 아니면 자신의 이름. 카드 링크의 안쪽 글은 보지 않는다.
    public static (string name, string role) Target(UNode node)
    {
        if (node == null) return (null, null);
        static string Own(UNode n) { var a = Clip(n.Name() ?? ""); return a.Length > 0 ? a : Clip(n.Label() ?? ""); }
        UNode btn = null, link = null; var cur = node; int level = 0;
        while (cur != null && level <= ParentLevels)
        {
            var ty = cur.Type() ?? "";
            if (level > 0 && Containers.Contains(ty)) break;
            if (ButtonTypes.Contains(ty)) { btn = cur; break; }
            if (ty == "Hyperlink" && link == null) link = cur;
            cur = cur.Parent(); level++;
        }
        if (btn != null)
        {
            var nm = Own(btn);
            if (nm.Length == 0)
            {
                var parts = new List<string>(); int seen = 0;
                void Inner(UNode n, int d)
                {
                    if (d > InnerDepth || seen >= InnerMax) return;
                    foreach (var ch in n.Children())
                    {
                        if (seen++ >= InnerMax) return;
                        var ty = ch.Type();
                        if ((ty == "Text" || ty == "Image") && Clip(ch.Name() ?? "") is { Length: > 0 } c && !parts.Contains(c)) parts.Add(c);
                        Inner(ch, d + 1);
                    }
                }
                Inner(btn, 1);
                nm = Clip(string.Join(" ", parts));
            }
            return (nm, "button");
        }
        if (link != null) return (Own(link), "link");
        return (Own(node), "other");
    }

    /// 요소 자신(이름·라벨·글 값) → 부모 ParentLevels 단계(그릇 꼴이면 멈춤) → 안쪽 글.
    public static List<string> Names(UNode node)
    {
        var o = new List<string>();
        if (node == null) return o;
        void Add(string s) { var c = Clip(s ?? ""); if (c.Length > 0 && !o.Contains(c)) o.Add(c); }
        void Own(UNode n)
        {
            Add(n.Name()); Add(n.Label());
            if (OwnValue.Contains(n.Type() ?? "")) Add(n.Value());   // 입력 칸의 값은 사람이 친 글이라 이름이 아니다
        }
        Own(node);
        var cur = node.Parent(); int level = 0;
        while (cur != null && level < ParentLevels)
        {
            if (Containers.Contains(cur.Type() ?? "")) break;
            Own(cur); cur = cur.Parent(); level++;
        }
        int seen = 0;
        void Inner(UNode n, int d)
        {
            if (d > InnerDepth || seen >= InnerMax) return;
            foreach (var ch in n.Children())
            {
                if (seen >= InnerMax) return;
                seen++;
                var ty = ch.Type();
                if (ty == "Text" || ty == "Image") Add(ch.Name());
                Inner(ch, d + 1);
            }
        }
        Inner(node, 1);
        return o;
    }
}

/// 이름 없이 누르는 것 막기(TASK_namelessguard). 낱말은 브레인(safety.guard_words)이 연결할 때 보낸 정규식만 쓴다(여기 베끼지 않는다).
/// 앱은 거칠게 거른다: 걸리면 누르지 않고 needs_confirm·found_name 을 돌려주고, 물을지는 브레인이 정한다.
static class NameGuard
{
    public const string NeedsConfirm = "needs_confirm";
    static volatile List<Regex> words = new(), shorts = new();
    public static int Count => words.Count;
    static List<Regex> Compile(JsonArray a)
    {
        var l = new List<Regex>();
        foreach (var n in a ?? new JsonArray())
        {
            if (n is not JsonValue v || v.GetValueKind() != JsonValueKind.String) continue;
            try { l.Add(new Regex(v.GetValue<string>(), RegexOptions.CultureInvariant, TimeSpan.FromMilliseconds(20))); } catch (Exception) { }
        }
        return l;
    }
    /// 받은 낱말로 바꾼다. words 는 단추 이름에, shortForms 는 링크·그 밖 이름(단추처럼 생긴 짧은 이름)에 견준다. 틀린 정규식은 버린다. 받은 개수를 돌려준다.
    public static int Set(JsonArray a, JsonArray shortForms = null)
    {
        words = Compile(a); shorts = Compile(shortForms);
        return words.Count + shorts.Count;
    }
    /// 이 (이름, 종류)에서 묻는가. 단추는 낱말만, 링크·그 밖은 짧은 단추 꼴만.
    public static bool Hit(string name, string role)
    {
        var t = Norm(name);
        foreach (var w in role == "button" ? words : shorts)
        {
            try { if (w.IsMatch(t)) return true; } catch (RegexMatchTimeoutException) { }
        }
        return false;
    }
    /// 브레인 _norm 과 같다: 소문자, 빈칸 하나로, 앞뒤 빈칸.
    public static string Norm(string s) => " " + Regex.Replace((s ?? "").ToLowerInvariant(), @"\s+", " ") + " ";
}

/// 이름이 달라 누르지 않은 자리를 기억한다. 같은 자리·같은 이름을 다시 고르면 두 번째에는 누른다(맥 NameRetry).
class NameRetry
{
    public const double Radius = 12.0, Window = 120.0;   // 화면 물리 픽셀 × 배율, 초
    (PointF p, string name, double t)? last;
    readonly object L = new();
    public bool AllowRepeat(PointF p, string expect, double scale, double now)
    {
        lock (L)
        {
            if (last is not var (lp, ln, lt) || now - lt > Window || NameCheck.Norm(expect) != ln) return false;
            if (Math.Sqrt(Math.Pow(p.X - lp.X, 2) + Math.Pow(p.Y - lp.Y, 2)) > Radius * Math.Max(1, scale)) return false;
            last = null; return true;
        }
    }
    public void Blocked(PointF p, string expect, double now) { lock (L) last = (p, NameCheck.Norm(expect), now); }
}

/// 맨 앞 브라우저(크롬·엣지·웨일)의 웹 내용 자리·주소·탭(UI Automation). frame 의 browser 필드로 보낸다.
/// 주소·탭 제목은 로그에 쓰지 않는다.
static class BrowserInfo
{
    public static readonly string[] Procs = { "chrome", "msedge", "whale" };
    public static int MaxNodes = 600, MaxTabs = 30;
    /// 기다리는 상한(ms). 브라우저가 맨 앞일 때 과제 화면(capture·inspect·connect)은 2초까지 기다려 붙인다. 바뀐 화면 알림은 0.4초.
    public static int PollMs = 400, TaskMs = 2000;
    /// 늦을 때 쓰는 앞 값: 같은 창·같은 창 자리에서 5초 안에 읽은 것.
    public static double CacheSeconds = 5;
    public const string Timeout = "timeout";

    /// 맨 앞 창: 핸들, 창 자리, 프로세스 이름(접근성 없이 바로 안다). 시험에서 갈아 끼운다.
    public static Func<(IntPtr h, System.Drawing.Rectangle win, string proc)> Quick = RealQuick;
    /// 그 창의 접근성 최상위 요소(느릴 수 있다). 시험에서 갈아 끼운다.
    public static Func<IntPtr, UNode> Root = h => UNode.Of(AutomationElement.FromHandle(h));

    static (IntPtr, System.Drawing.Rectangle, string) RealQuick()
    {
        var h = N.GetForegroundWindow();
        N.GetWindowRect(h, out var r);
        return (h, new System.Drawing.Rectangle(r.L, r.T, r.W, r.H), Tools.Owner(h));
    }
    public static bool IsBrowser(string proc) => Procs.Contains(proc ?? "", StringComparer.OrdinalIgnoreCase);

    static readonly object CL = new();
    static (IntPtr h, System.Drawing.Rectangle win, double t, JsonObject v)? cache;
    static Task<JsonObject> warming;

    public record Pending(Task<JsonObject> Task, double Started, IntPtr H, System.Drawing.Rectangle Win, bool Browser);

    /// 소유 창이 있는 파일 열기 대화 상자도 입력 대상이다. 소유 관계로 덧그림을 판별하지 않는다.
    public static bool IsContentWindow(uint pid, int exStyle, string className)
    {
        const int overlays = 0x00000020 | 0x00000080 | 0x08000000; // WS_EX_TRANSPARENT, TOOLWINDOW, NOACTIVATE
        return pid != (uint)Environment.ProcessId && (exStyle & overlays) == 0
            && className is not ("Shell_TrayWnd" or "Shell_SecondaryTrayWnd" or "Progman" or "WorkerW");
    }

    /// 요청 프레임은 Begin이 읽은 창을 쓴다. 폴링 때는 접근성 조회 없이 창 위치만 읽는다.
    public static (IntPtr H, Rectangle? Bounds) FrontWindow(Pending pending)
    {
        static bool Normal(IntPtr h) => N.IsWindowVisible(h) && !N.IsIconic(h) && !N.Cloaked(h)
            && IsContentWindow(N.Pid(h), N.GetWindowLong(h, -20), N.ClassName(h));

        var h = pending?.H ?? N.GetForegroundWindow();
        if (h == IntPtr.Zero) return default;
        if (Normal(h)) return (h, pending?.Win ?? FrontSnap.BoundsOf(h));
        // Tools.TopWindows는 소유 창이 있는 후보를 제외하므로 여기서는 앞에서부터 직접 찾는다.
        IntPtr behind = IntPtr.Zero;
        N.EnumWindows((candidate, _) =>
        {
            if (!Normal(candidate)) return true;
            behind = candidate;
            return false;
        }, IntPtr.Zero);
        return (behind, FrontSnap.BoundsOf(behind));
    }

    /// 창·모니터는 물리 픽셀이다. 보이는 양 끝을 프레임으로 옮긴다(DPI를 다시 곱하지 않는다).
    public static JsonArray FrontRect(Rectangle win, FrameGeometry geo)
    {
        var b = geo.Bounds;
        var r = Rectangle.Intersect(win, b);
        if (r.Width <= 0 || r.Height <= 0) return null;
        int X(int x) => (int)Math.Round((x - b.Left) * (double)geo.FrameW / b.Width);
        int Y(int y) => (int)Math.Round((y - b.Top) * (double)geo.FrameH / b.Height);
        int x = X(r.Left), y = Y(r.Top), w = X(r.Right) - x, h = Y(r.Bottom) - y;
        return w > 0 && h > 0 ? new JsonArray(x, y, w, h) : null;
    }

    /// 화면을 찍기 전에 시작해 찍는 동안 같이 돈다. 다 읽으면 앞 값으로 남긴다.
    public static Pending Begin(FrameGeometry geo)
    {
        var (h, win, proc) = Quick();
        bool br = IsBrowser(proc);
        var t = Task.Run(() =>
        {
            var v = Build(proc, br ? Root(h) : null, geo);
            if (br && v["rect"] != null) lock (CL) cache = (h, win, Clock.Now(), v);
            return v;
        });
        return new Pending(t, Clock.Now(), h, win, br);
    }

    /// 타이핑 칸을 열 때·말하기 키를 누를 때 미리 한 번 읽어 둔다(앞 값을 채운다). 돌고 있으면 또 부르지 않는다.
    public static void Warm(Func<FrameGeometry> geo)
    {
        lock (CL) { if (warming != null && !warming.IsCompleted) return; }
        try { var p = Begin(geo()); lock (CL) warming = p.Task; } catch { }
    }

    /// 브라우저가 앞에 없으면 front:false 를 바로. 브라우저면 상한까지 기다리고, 늦으면 앞 값, 그것도 없으면 front:true + error:timeout.
    public static JsonObject Finish(Pending p, bool task)
    {
        int limit = p.Browser ? (task ? TaskMs : PollMs) : PollMs;
        int left = Math.Max(0, limit - (int)((Clock.Now() - p.Started) * 1000));
        try { if (p.Task.Wait(left)) return p.Task.Result; } catch { }
        if (!p.Browser) return new JsonObject { ["front"] = false };
        lock (CL)
            if (cache is var (h, win, t, v) && h == p.H && win == p.Win && Clock.Now() - t <= CacheSeconds)
            {
                Log.W("브라우저 정보: 늦어서 같은 창의 앞 값을 씀");
                var o = (JsonObject)v.DeepClone(); o["cached_ms"] = (int)((Clock.Now() - t) * 1000); return o;
            }
        Log.W("브라우저 정보: 시간 안에 못 읽음(timeout)");
        return new JsonObject { ["front"] = true, ["error"] = Timeout };
    }
    public static JsonObject Get(FrameGeometry geo, bool task = true) => Finish(Begin(geo), task);
    public static void ClearCache() { lock (CL) cache = null; }

    public static JsonObject Build(string proc, UNode root, FrameGeometry geo)
    {
        if (root == null || !Procs.Contains(proc ?? "", StringComparer.OrdinalIgnoreCase)) return new JsonObject { ["front"] = false };
        var (doc, url, tabs) = Walk(root);
        var o = new JsonObject { ["front"] = true };
        if (doc is Rectangle r && geo != null)
        {
            double kx = geo.FrameW / (double)geo.Bounds.Width, ky = geo.FrameH / (double)geo.Bounds.Height;
            int x = (int)Math.Round((r.X - geo.Bounds.X) * kx), y = (int)Math.Round((r.Y - geo.Bounds.Y) * ky);
            int w = (int)Math.Round(r.Width * kx), hh = (int)Math.Round(r.Height * ky);
            o["rect"] = new JsonArray(x, y, w, hh);
        }
        o["url"] = url ?? "";
        // 활성 탭에는 주소 칸 값을 url 로 같이 준다(KORMo 관찰 글은 탭마다 url, 없으면 title 을 쓴다)
        o["tabs"] = new JsonArray(tabs.Select(tb => (JsonNode)(tb.active && !string.IsNullOrEmpty(url)
            ? new JsonObject { ["title"] = tb.title, ["url"] = url, ["active"] = true }
            : new JsonObject { ["title"] = tb.title, ["active"] = tb.active })).ToArray());
        return o;
    }

    /// 너비 우선으로 MaxNodes 개까지 본다. 웹 내용(Document) 안으로는 들어가지 않는다.
    /// 웹 내용 = 처음 만난 Document, 주소 = Document 밖의 처음 Edit 값, 탭 = TabItem(선택된 것이 active).
    public static (Rectangle? doc, string url, List<(string title, bool active)> tabs) Walk(UNode root)
    {
        Rectangle? doc = null; string url = null; var tabs = new List<(string, bool)>();
        var qu = new Queue<UNode>(); qu.Enqueue(root); int seen = 0;
        while (qu.Count > 0 && seen < MaxNodes)
        {
            var n = qu.Dequeue(); seen++;
            var ty = n.Type();
            if (ty == "Document") { if (doc == null) doc = n.Rect(); continue; }
            if (ty == "Edit" && url == null) url = n.Value() ?? "";
            if (ty == "TabItem") { if (tabs.Count < MaxTabs) tabs.Add((NameCheck.Clip(n.Name() ?? "", 120), n.Selected() == true)); continue; }
            foreach (var c in n.Children()) qu.Enqueue(c);
        }
        return (doc, url, tabs);
    }
}
