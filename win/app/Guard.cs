using System.Runtime.InteropServices;
using System.Text;
using System.Windows.Automation;

namespace OsdWin;

/// 잠긴 화면·암호 칸 판정. 시험에서 갈아 끼울 수 있다. 앱은 잠금을 풀려고 하지 않는다.
static class Guard
{
    public static Func<bool> IsLocked = RealLocked;
    public static Func<bool> FocusedIsSecure = RealSecureFocus;

    /// 잠김: 세션 잠김 표시, 또는 입력 바탕 화면이 Default 가 아니면(잠금 화면·UAC 보안 바탕 화면·로그인 창) 잠긴 것으로 본다.
    public static bool RealLocked()
    {
        try
        {
            IntPtr d = N.OpenInputDesktop(0, false, 0x0001 /*DESKTOP_READOBJECTS*/);
            if (d == IntPtr.Zero) return true;
            try
            {
                var sb = new StringBuilder(256);
                if (!N.GetUserObjectInformation(d, 2 /*UOI_NAME*/, sb, sb.Capacity * 2, out _)) return true;
                if (!string.Equals(sb.ToString(), "Default", StringComparison.OrdinalIgnoreCase)) return true;
            }
            finally { N.CloseDesktop(d); }
            if (SessionFlagLocked()) return true;
            return false;
        }
        catch { return true; }
    }

    /// WTSSessionInfoEx 의 SessionFlags: 0 = 잠김(윈도 8 이후).
    static bool SessionFlagLocked()
    {
        if (!N.WTSQuerySessionInformation(IntPtr.Zero, -1 /*WTS_CURRENT_SESSION*/, 25 /*WTSSessionInfoEx*/, out IntPtr buf, out int n)) return false;
        try
        {
            if (n < 20) return false;
            int level = Marshal.ReadInt32(buf, 0);
            if (level != 1) return false;
            // WTSINFOEXW: Level(4) + 공용체(LARGE_INTEGER 때문에 8에 맞춤): SessionId(4) SessionState(4) SessionFlags(4)
            int flags = Marshal.ReadInt32(buf, 8 + 8);
            return flags == 0;
        }
        finally { N.WTSFreeMemory(buf); }
    }

    public static bool RealSecureFocus()
    {
        var el = Uia.Focused();
        if (el == null) return false;
        try { return el.Current.IsPassword; } catch { return false; }
    }
}

/// UI 자동화 호출. 남의 앱이 늦게 답해도 실행 줄이 묶이지 않게 시간 제한을 둔다.
static class Uia
{
    public static T Try<T>(Func<T> f, int ms = 1500)
    {
        try
        {
            var t = Task.Run(f);
            return t.Wait(ms) ? t.Result : default;
        }
        catch { return default; }
    }
    public static AutomationElement Focused() => Try(() => AutomationElement.FocusedElement);
    public static AutomationElement At(System.Drawing.PointF p) => Try(() => AutomationElement.FromPoint(new System.Windows.Point(p.X, p.Y)));

    /// 글 칸 값(ValuePattern, 없으면 TextPattern). 못 읽으면 null.
    public static string Value(AutomationElement el) => Try(() =>
    {
        if (el == null) return null;
        if (el.TryGetCurrentPattern(ValuePattern.Pattern, out object vp)) return ((ValuePattern)vp).Current.Value;
        if (el.TryGetCurrentPattern(TextPattern.Pattern, out object tp)) return ((TextPattern)tp).DocumentRange.GetText(-1);
        return null;
    });
    public static string Kind(AutomationElement el) => Try(() =>
    {
        if (el == null) return null;
        var ct = el.Current.ControlType;
        if (ct == ControlType.Edit)
        {
            var n = (el.Current.Name ?? "") + " " + (el.Current.AutomationId ?? "");
            if (System.Text.RegularExpressions.Regex.IsMatch(n, "search|검색|찾기", System.Text.RegularExpressions.RegexOptions.IgnoreCase)) return "search";
            return "edit";
        }
        if (ct == ControlType.Document) return "document";
        return ct.ProgrammaticName;
    });
}
