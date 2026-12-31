using System.Drawing;

namespace OsdWin;

/// 프레임 픽셀 ↔ 화면 좌표(물리 픽셀, 가상 화면 왼쪽 위 원점). 앱은 모니터별 DPI 인식으로 돈다.
record FrameGeometry(string Display, Rectangle Bounds, double Scale, int FrameW, int FrameH)
{
    public static (int, int) FrameSize(Rectangle b, int longEdge)
    {
        double k = Math.Min(1.0, longEdge / (double)Math.Max(b.Width, b.Height));
        return ((int)Math.Round(b.Width * k), (int)Math.Round(b.Height * k));
    }
    public static FrameGeometry Make(string display, Rectangle b, double scale, int longEdge)
    {
        var (w, h) = FrameSize(b, longEdge);
        return new FrameGeometry(display, b, scale, w, h);
    }
    public PointF ToGlobal(double x, double y)
    {
        double cx = Math.Clamp(x, 0, FrameW - 1), cy = Math.Clamp(y, 0, FrameH - 1);
        return new PointF((float)(Bounds.X + cx * Bounds.Width / FrameW), (float)(Bounds.Y + cy * Bounds.Height / FrameH));
    }
    /// 프레임 픽셀 하나가 화면 몇 픽셀인지(세로 기준).
    public double PixelsPerPx => Bounds.Height / (double)FrameH;
}

/// 굴리기 계산. 휠 한 칸(120)이 wheel_px_per_notch 화면 픽셀을 굴린다고 보고 나눈다.
static class Scroll
{
    public const int Notch = 120;
    /// 120 단위 이하로 나눈 휠 값들. 합은 전체와 같다. up(지난 내용 보이기) = 양수.
    public static int[] Steps(double px, double screenPerPx, double pxPerNotch)
    {
        double screen = Math.Clamp(px, 20, 2000) * screenPerPx;
        int total = (int)Math.Round(screen / pxPerNotch * Notch);
        if (total <= 0) return Array.Empty<int>();
        int n = (int)Math.Ceiling(total / (double)Notch);
        var o = new int[n];
        for (int i = 0; i < n; i++) o[i] = total * (i + 1) / n - total * i / n;
        return o;
    }
    public static int? Sign(string dir) => dir == "up" ? 1 : dir == "down" ? -1 : null;
}

/// 끝 알림을 어디에 보일지(맥 FinishView 와 같다).
static class FinishView
{
    public const int LabelLines = 12, LabelLineChars = 60;
    public static string ErrorText(string e)
    {
        var line = (e ?? "").Split('\n')[0];
        var l = line.ToLowerInvariant();
        if (l == "") return "실패했어요.";
        if (l == "screen locked") return "화면이 잠겨서 멈췄어요.";
        if (l == "stopped") return "멈췄어요.";
        if (l == "app not found") return "앱을 찾지 못했어요.";
        if (l.StartsWith("modifier keys held")) return "Ctrl·Alt·Shift·Win 키가 눌려 있어서 실행하지 않았어요. 키를 떼고 다시 시키세요.";
        if (l == "name_mismatch") return "누를 자리의 이름이 달라서 누르지 않았어요.";
        if (l == "secure field") return "암호 칸이라 글자를 넣지 않았어요.";
        if (l.Contains("timeout") || l.Contains("time limit")) return "시간이 다 되어 멈췄어요.";
        return "실패: " + line;
    }
    public static bool FitsLabel(string a)
    {
        var ls = a.Split('\n');
        return a.Length > 0 && ls.Length <= LabelLines && ls.All(x => new System.Globalization.StringInfo(x).LengthInTextElements <= LabelLineChars);
    }
    /// 성공: 이름표에 드는 답은 화면에 붙었으니 상태 띠에 첫 줄만, 넘치면 결과 창. 실패: 40자 넘거나 줄바꿈이면 결과 창.
    public static (bool Long, string Text) Decide(bool ok, string answer, string error)
    {
        var a = (answer ?? "").Trim();
        if (a.Length == 0) return (false, ok ? "끝났어요." : ErrorText(error));
        if (ok)
        {
            if (!FitsLabel(a)) return (true, a);
            var first = a.Split('\n')[0];
            return (false, a.Contains('\n') ? first + " …" : a);
        }
        if (new System.Globalization.StringInfo(a).LengthInTextElements > 40 || a.Contains('\n')) return (true, a);
        return (false, "실패: " + a);
    }
}

enum InkStyle { Hand, Label }

static class Ink
{
    public const int HandMaxChars = 20;
    /// 정하지 않으면: 한글이 있거나 두 줄 이상이면 label, 숫자·짧은 영문 한 줄이면 hand.
    public static InkStyle Resolve(string text, string style)
    {
        if (style == "hand") return InkStyle.Hand;
        if (style == "label") return InkStyle.Label;
        var t = (text ?? "").Trim();
        if (t.Contains('\n') || t.Contains('\r')) return InkStyle.Label;
        foreach (var ch in t)
            if ((ch >= 0xAC00 && ch <= 0xD7A3) || (ch >= 0x1100 && ch <= 0x11FF) || (ch >= 0x3130 && ch <= 0x318F)) return InkStyle.Label;
        return t.Length <= HandMaxChars ? InkStyle.Hand : InkStyle.Label;
    }
    public static List<string> Lines(string text) =>
        (text ?? "").Replace("\r\n", "\n").Split('\n').Select(s => s.Trim()).Where(s => s.Length > 0).ToList();
}

/// 이름표 덩어리 자리: 맨 앞 창을 덜 가리는 곳(맥 LabelLayout.place 와 같은 후보·비용).
static class LabelLayout
{
    public const float Gap = 12;
    public static PointF Place(SizeF block, PointF anchor, RectangleF screen, RectangleF? window)
    {
        PointF Clamp(PointF p) => new(
            Math.Min(Math.Max(screen.Left + 8, p.X), screen.Right - block.Width - 8),
            Math.Min(Math.Max(screen.Top + 28, p.Y), screen.Bottom - block.Height - 8));
        var c = new List<PointF>();
        if (window is RectangleF w)
        {
            float ay = Math.Min(Math.Max(anchor.Y, w.Top), w.Bottom - block.Height);
            c.Add(new PointF(w.Right + Gap, ay));
            c.Add(new PointF(w.Left, w.Bottom + Gap));
            c.Add(new PointF(w.Left - Gap - block.Width, ay));
            c.Add(new PointF(w.Left, w.Top - Gap - block.Height));
            c.Add(new PointF(w.Right - block.Width - Gap, w.Top + 48));
        }
        c.Add(anchor);
        (double, double) Cost(PointF p)
        {
            var r = new RectangleF(p, block);
            double over = 0;
            if (window is RectangleF ww) { var i = RectangleF.Intersect(r, ww); over = i.IsEmpty ? 0 : i.Width * i.Height; }
            double cx = r.X + r.Width / 2 - anchor.X, cy = r.Y + r.Height / 2 - anchor.Y;
            return (over, Math.Sqrt(cx * cx + cy * cy));
        }
        return c.Select(Clamp).OrderBy(p => Cost(p).Item1).ThenBy(p => Cost(p).Item2).First();
    }
}
