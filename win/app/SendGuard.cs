using System.Drawing;
using System.Text.Json.Nodes;

namespace OsdWin;

/// 메신저 보내기 관문(맥 SendGuard.swift 와 같은 판정). 맨 앞 앱이 메신저이고 동작이 보내기가 될 수 있으면
/// 넣기 직전에 초점 창 제목을 읽고, send_ok 가 글자까지 같을 때만 넣는다. 제목은 판정·send_to·front_title 에만 쓴다.
static class SendGuard
{
    public const string Kakao = "kakaotalk";
    public static readonly HashSet<string> Messengers = new()
    {
        Kakao, "slack", "discord", "telegram", "whatsapp", "whatsapp.root", "line", "ms-teams", "teams",
    };
    public static readonly HashSet<string> KakaoMainTitles = new() { "카카오톡", "KakaoTalk" };
    static readonly string[] SendNames = { "전송", "보내기", "send" };
    public const string NeedsConfirm = "send needs confirm", NotMessenger = "front app is not a messenger",
        InputNotFocused = "input not focused", TextNeedsTarget = "text needs target";
    static readonly HashSet<string> InputKinds = new() { "edit", "document" };

    // 시험에서 갈아 끼운다.
    public static Func<string> FrontProc = () => N.ProcName(N.Pid(N.GetForegroundWindow()));
    public static Func<string> FocusedTitle = () => { var h = N.GetForegroundWindow(); return h == IntPtr.Zero ? null : N.WindowText(h); };
    public static Func<string> FocusedKind = () => Uia.Kind(Uia.Focused());
    public static Func<PointF, string> NameAt = RealNameAt;
    public static Func<string> FocusedValue = () => Uia.Value(Uia.Focused());
    public static Func<PointF, (bool, string)> TitleAt = RealTitleAt;
    public static Func<List<(string, Rectangle)>> WindowTitles = RealWindowTitles;

    public static bool IsMessenger(string proc) => proc != null && Messengers.Contains(proc);
    /// 글자까지 같은가(정규화하지 않는다).
    public static bool Same(string a, string b) => a != null && b != null && string.Equals(a, b, StringComparison.Ordinal);

    /// Enter 가 보내기가 될 수 있는가. shift·alt 만 붙은 Enter 는 줄바꿈으로 본다.
    public static bool IsSendKey(IList<string> keys)
    {
        var ks = keys.Select(k => (k ?? "").ToLowerInvariant()).ToList();
        if (ks.Count == 0 || !new[] { "return", "enter", "kp_enter" }.Contains(ks[^1])) return false;
        var mods = ks.Take(ks.Count - 1).ToHashSet();
        if (mods.Count == 0) return true;
        if (mods.Overlaps(new[] { "cmd", "command", "ctrl", "control", "right_control" })) return true;
        var nl = new HashSet<string> { "shift", "option", "alt", "right_shift", "right_alt", "right_option" };
        return !mods.IsSubsetOf(nl);
    }

    public static bool IsSendName(string name)
    {
        var n = (name ?? "").Trim().ToLowerInvariant();
        if (n.Length == 0) return false;
        return SendNames.Any(s => n == s || n.StartsWith(s + " ") || n.EndsWith(" " + s) || n.Contains(s));
    }

    public enum V { Pass, SendAllowed, Block, NoInput }

    /// 순수 판정. pre: 넣기 직전 글 칸 값(SendAllowed), title: 읽은 제목(Block).
    public static (V v, string pre, string title) Decide(JsonObject item, PointF? point = null)
    {
        var proc = FrontProc();
        if (!IsMessenger(proc)) return (V.Pass, null, null);
        var op = (string)item["op"] ?? "";
        bool send = op switch
        {
            "press" => IsSendKey(new[] { (string)item["key"] ?? "" }),
            "hotkey" => IsSendKey(item["keys"]?.AsArray().Select(x => (string)x).ToList() ?? new List<string>()),
            "click" => point is PointF p && IsSendName(NameAt(p)),
            _ => false,
        };
        if (!send) return (V.Pass, null, null);
        var title = FocusedTitle();
        if (op != "click")
        {
            var kind = FocusedKind();
            if (kind == "search") return (V.Pass, null, null);
            if (proc == Kakao && title != null && KakaoMainTitles.Contains(title)) return (V.Pass, null, null);
        }
        string pre;
        if (op != "click")
        {
            var kind = FocusedKind();
            var v = FocusedValue();
            if (kind == null || !InputKinds.Contains(kind) || v == null || v.Trim().Length == 0) return (V.NoInput, null, null);
            pre = v;
        }
        else pre = FocusedValue();
        if (title == null) return (V.Block, null, null);
        var ok = (string)item["send_ok"];
        if (ok == null || !Same(ok, title)) return (V.Block, null, title);
        return (V.SendAllowed, pre, title);
    }

    /// 보낸 뒤 글 칸: 비었으면 true, 넣기 전 글과 같으면 false, 그 밖은 null.
    public static bool? SentVerdict(string pre, string now)
    {
        if (pre == null || now == null) return null;
        if (now.Trim().Length == 0) return true;
        return Same(now, pre) ? false : null;
    }

    /// send_only_to 작업에서 메신저 대화 창에 text 를 넣어도 되는가. 본 창(카카오톡)·찾기 칸은 된다.
    public static bool TextAllowed(JsonObject item)
    {
        var want = (string)item["text_to"];
        if (want == null) return true;
        var proc = FrontProc();
        if (!IsMessenger(proc)) return true;
        if (FocusedKind() == "search") return true;
        var t = FocusedTitle();
        if (t == null) return false;
        if (proc == Kakao && KakaoMainTitles.Contains(t)) return true;
        return Same(t, want);
    }

    static string RealNameAt(PointF p) => Uia.Try(() =>
    {
        var el = System.Windows.Automation.AutomationElement.FromPoint(new System.Windows.Point(p.X, p.Y));
        var walker = System.Windows.Automation.TreeWalker.ControlViewWalker;
        for (int i = 0; i < 3 && el != null; i++)
        {
            foreach (var n in new[] { el.Current.Name, el.Current.HelpText })
                if (IsSendName(n)) return n;
            el = walker.GetParent(el);
        }
        return null;
    });

    /// 그 자리 창이 메신저면 (true, 제목).
    static (bool, string) RealTitleAt(PointF p)
    {
        var h = WindowFromPointTop(p);
        if (h == IntPtr.Zero) return (false, null);
        if (!IsMessenger(N.ProcName(N.Pid(h)))) return (false, null);
        return (true, N.WindowText(h));
    }

    [System.Runtime.InteropServices.DllImport("user32.dll")] static extern IntPtr WindowFromPoint(N.POINT p);
    [System.Runtime.InteropServices.DllImport("user32.dll")] static extern IntPtr GetAncestor(IntPtr h, uint flags);
    static IntPtr WindowFromPointTop(PointF p)
    {
        var h = WindowFromPoint(new N.POINT { X = (int)p.X, Y = (int)p.Y });
        return h == IntPtr.Zero ? h : GetAncestor(h, 2 /*GA_ROOT*/);
    }

    static List<(string, Rectangle)> RealWindowTitles()
    {
        var o = new List<(string, Rectangle)>();
        var front = N.GetForegroundWindow();
        uint pid = N.Pid(front);
        if (!IsMessenger(N.ProcName(pid))) return o;
        N.EnumWindows((h, _) =>
        {
            if (N.Pid(h) == pid && N.IsWindowVisible(h) && !N.Cloaked(h))
            {
                var t = N.WindowText(h);
                if (t.Length > 0) { var r = N.Frame(h); o.Add((t, new Rectangle(r.L, r.T, r.W, r.H))); }
            }
            return true;
        }, IntPtr.Zero);
        return o;
    }

    public static JsonArray OpenWindows(IList<string> want)
    {
        var a = new JsonArray();
        if (want == null || want.Count == 0 || !IsMessenger(FrontProc())) return a;
        foreach (var (t, r) in WindowTitles())
            if (want.Any(x => Same(x, t))) a.Add(new JsonObject { ["title"] = t, ["rect"] = new JsonArray(r.X, r.Y, r.Width, r.Height) });
        return a;
    }

    public static (bool, string) FrontTitle()
    {
        bool m = IsMessenger(FrontProc());
        return (m, m ? FocusedTitle() : null);
    }
}
