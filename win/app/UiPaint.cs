using System.Drawing;
using System.Drawing.Drawing2D;

namespace OsdWin;

/// 상태 띠 그림(맥 HUDView): 먹색 알약 + 아이콘 + 글 + 오른쪽 「Esc 두 번 멈춤」. 글 길이에 맞는 폭.
static class HudPaint
{
    public const string HintText = "Esc 두 번 멈춤";
    public static bool Working(HudKind k) => k is HudKind.Listening or HudKind.Thinking or HudKind.Acting;
    public static Font TextFont(float k) => Look.Font(18 * k, Wt.Semi);
    public static Font HintFont(float k) => Look.Font(16 * k, Wt.R);
    public static float H(float k) => MathF.Round(48 * k);
    public static float MaxText(float k) => MathF.Round(560 * k);
    static float HintRoom(HudKind kind, float k) => Working(kind) ? MathF.Ceiling(Look.Width(HintText, HintFont(k))) + 28 * k : 0;
    public static float TextX(float k) => (16 + 24 + 12) * k;

    public static SizeF Size(string text, HudKind kind, float k)
    {
        float tw = MathF.Min(MathF.Ceiling(Look.Width(OneLine(text), TextFont(k))), MaxText(k));
        return new SizeF(MathF.Ceiling(TextX(k) + tw + HintRoom(kind, k) + 20 * k), H(k));
    }
    static string OneLine(string s) => (s ?? "").ReplaceLineEndings(" ");
    /// 실제로 보이는 글(넘치면 말줄임).
    public static string Shown(string text, HudKind kind, float k, float width) => Look.Fit(OneLine(text), TextFont(k), TextRoom(kind, k, width));
    public static float TextRoom(HudKind kind, float k, float width) => Math.Max(0, width - 20 * k - HintRoom(kind, k) - TextX(k));

    public static void Paint(Graphics g, RectangleF r, string text, HudKind kind, float k)
    {
        Look.Card(g, r, r.Height / 2, k, shadow: false, solid: true);
        float mid = r.Y + r.Height / 2;
        Glyphs.Draw(g, Glyphs.Of(kind), new RectangleF(r.X + 16 * k, mid - 12 * k, 24 * k, 24 * k), Glyphs.ColorOf(kind));
        var tf = TextFont(k);
        Look.Line(g, Shown(text, kind, k, r.Width), tf, Look.Text, r.X + TextX(k), r.Y, r.Height);
        if (Working(kind))
        {
            var hf = HintFont(k);
            float hw = MathF.Ceiling(Look.Width(HintText, hf)), hx = r.Right - 20 * k - hw;
            using (var b = new SolidBrush(Look.Rule)) g.FillRectangle(b, hx - 14 * k, mid - 12 * k, Math.Max(1, k), 24 * k);
            Look.Line(g, HintText, hf, Look.Secondary, hx, r.Y, r.Height);
        }
    }
}

/// 이름표 한 줄의 모양(맥 LabelCard): 먹색 둥근 카드, 따뜻한 흰 글자, 첫 줄만 민트, 옅은 그림자.
/// 긴 줄은 두 줄까지 접고, 그래도 넘치면 둘째 줄 끝을 말줄임한다. 첫 카드 오른쪽에 닫기 X 자리.
static class LabelCard
{
    public static Font Font(float k) => Look.Font(20 * k, Wt.Semi);
    public static float PadX(float k) => MathF.Round(18 * k);
    public static float PadY(float k) => MathF.Round(11 * k);
    public static float Radius(float k) => MathF.Round(16 * k);
    public static float Gap(float k) => MathF.Round(8 * k);
    public static float MaxWidth(float k) => MathF.Round(660 * k);
    public static float LineH(float k) => MathF.Ceiling(Font(k).Size * 1.32f);
    public static float CloseSize(float k) => MathF.Max(22, MathF.Round(28 * k));
    public static float CloseRoom(float k) => CloseSize(k) + MathF.Round(8 * k);
    public static float Margin(float k) => MathF.Round(16 * k);
    public const int MaxLines = 2;

    public static float TextWidth(bool close, float k) => MaxWidth(k) - PadX(k) * 2 - (close ? CloseRoom(k) : 0);
    public static List<string> Lines(string s, bool close, bool wrap, float k) => Look.Wrap(s, Font(k), TextWidth(close, k), wrap ? MaxLines : 1);

    public static SizeF Size(string s, bool close, bool wrap, float k)
    {
        var ls = Lines(s, close, wrap, k);
        float w = ls.Count == 0 ? 0 : ls.Max(l => Look.Width(l, Font(k)));
        float h = LineH(k) * Math.Max(1, ls.Count) + PadY(k) * 2;
        return new SizeF(MathF.Ceiling(w + PadX(k) * 2 + (close ? CloseRoom(k) : 0)), MathF.Ceiling(MathF.Max(h, close ? CloseSize(k) + PadY(k) : 0)));
    }

    /// 줄마다 카드 하나. 덩어리가 maxHeight 를 넘으면 접지 않고 한 줄로 줄인다.
    public static (List<SizeF> sizes, bool wrap) Cards(IList<string> lines, float k, float maxHeight = float.MaxValue, bool close = true)
    {
        List<SizeF> Make(bool w) => lines.Select((l, i) => Size(l, close && i == 0, w, k)).ToList();
        var a = Make(true);
        if (a.Sum(s => s.Height) + Gap(k) * Math.Max(0, a.Count - 1) <= maxHeight) return (a, true);
        return (Make(false), false);
    }
    public static SizeF Block(IList<string> lines, float k, float maxHeight = float.MaxValue, bool close = true)
    {
        var ss = Cards(lines, k, maxHeight, close).sizes;
        return new SizeF(ss.Count == 0 ? 0 : ss.Max(s => s.Width), ss.Sum(s => s.Height) + Gap(k) * Math.Max(0, ss.Count - 1));
    }
    /// 카드 안 닫기 X 자리(카드 왼쪽 위 원점).
    public static RectangleF CloseRect(SizeF card, float k)
    {
        float cs = CloseSize(k), single = LineH(k) + PadY(k) * 2;
        float inset = MathF.Max(MathF.Round(6 * k), (single - cs) / 2);
        return new RectangleF(card.Width - inset - cs, inset, cs, cs);
    }

    public static void Draw(Graphics g, string s, PointF o, bool first, bool close, bool wrap, bool xMark, bool active, float k)
    {
        var sz = Size(s, close, wrap, k);
        var r = new RectangleF(o, sz);
        Look.Shadow(g, r, Radius(k), k, blur: 12, dy: 3, alpha: 0.30f);
        Look.Card(g, r, Radius(k), k, shadow: false, solid: true);
        var f = Font(k); float lh = LineH(k);
        var ls = Lines(s, close, wrap, k);
        for (int i = 0; i < ls.Count; i++) Look.Line(g, ls[i], f, first ? Look.Mint : Look.Text, o.X + PadX(k), o.Y + PadY(k) + i * lh, lh);
        if (close && xMark) { var cr = CloseRect(sz, k); cr.Offset(o); Look.Close(g, cr, active); }
    }

    /// 덩어리 전체를 그린다. 돌려주는 값: 카드 자리들(덩어리 왼쪽 위 기준이 아니라 g 좌표).
    public static List<RectangleF> DrawBlock(Graphics g, IList<string> lines, PointF topLeft, float k, bool xMark = true, bool active = true, float maxHeight = float.MaxValue)
    {
        var (ss, w) = Cards(lines, k, maxHeight);
        var rs = new List<RectangleF>();
        float y = topLeft.Y;
        for (int i = 0; i < lines.Count; i++)
        {
            Draw(g, lines[i], new PointF(topLeft.X, y), i == 0, i == 0, w, xMark, active, k);
            rs.Add(new RectangleF(topLeft.X, y, ss[i].Width, ss[i].Height));
            y += ss[i].Height + Gap(k);
        }
        return rs;
    }
}

/// 확인 창 글 나누기(맥 ConfirmText). 「[보내기] 받는 곳: …\n보낼 글: …\n보낼까요?」 또는 「[삭제] … — 실행할까요?」.
static class ConfirmText
{
    public record Parts(string Tag, string To, string Body, string Main, string Question);

    public static Parts Parse(string text)
    {
        var t = (text ?? "").Trim();
        string tag = null;
        int e = t.IndexOf(']');
        if (t.StartsWith("[") && e > 0) { tag = t[1..e].Trim(); t = t[(e + 1)..].Trim(); }
        int r1 = t.IndexOf("받는 곳:", StringComparison.Ordinal), r2 = t.IndexOf("보낼 글:", StringComparison.Ordinal);
        if (r1 >= 0 && r2 >= 0 && r1 + 5 <= r2)
        {
            var to = t[(r1 + 5)..r2].Trim();
            var body = t[(r2 + 5)..];
            var q = "보낼까요?";
            int nl = body.LastIndexOf('\n');
            if (nl >= 0)
            {
                var last = body[(nl + 1)..].Trim();
                if (last.EndsWith("?")) { q = last; body = body[..nl]; }
            }
            return new Parts(tag, to, body.Trim(), "", q);
        }
        var qq = "";
        foreach (var sep in new[] { " — ", " - " })
        {
            int i = t.LastIndexOf(sep, StringComparison.Ordinal);
            if (i >= 0 && t[(i + sep.Length)..].EndsWith("?")) { qq = t[(i + sep.Length)..]; t = t[..i]; break; }
        }
        return new Parts(tag, null, null, t, qq.Length == 0 ? "실행할까요?" : qq);
    }
    public static string AllowTitle(Parts p) => p.Tag == "보내기" || p.To != null ? "보내기" : "허용";
    public const string DenyTitle = "하지 않기";
}

/// 확인 창 배치(맥 ConfirmView). 그리기와 클릭 자리가 같은 값을 쓴다.
class ConfirmLayout
{
    public float W, H, K;
    public ConfirmText.Parts P;
    public RectangleF Allow, Deny, X, Well;
    public bool HasWell;
    public string AllowTitle;
    public readonly List<(List<string> lines, Font f, Color c, float x, float y, float lh)> Texts = new();

    public static float Radius(float k) => MathF.Round(16 * k);

    public static ConfirmLayout Make(string text, float k)
    {
        var L = new ConfirmLayout { K = k, P = ConfirmText.Parse(text) };
        var pr = L.P;
        float W = MathF.Round(500 * k), P = MathF.Round(26 * k), inner = W - P * 2;
        L.W = W; L.AllowTitle = ConfirmText.AllowTitle(pr);
        float y = P;
        void Put(string s, Font f, Color c, float x, float w, int lines, float gapAfter)
        {
            var ls = Look.Wrap(s, f, w, lines);
            float lh = MathF.Ceiling(Look.LineH(f));
            L.Texts.Add((ls, f, c, x, y, lh));
            y += lh * Math.Max(1, ls.Count) + gapAfter;
        }
        var head = (pr.Tag != null ? pr.Tag + " 확인" : "확인") + " · 내가 눌러야 진행돼요";
        Put(head, Look.Font(16 * k, Wt.Semi), Look.Secondary, P + 30 * k, inner - 72 * k, 1, 16 * k);
        if (pr.To != null)
        {
            Put("받는 곳", Look.Font(16 * k, Wt.Semi), Look.Secondary, P, inner, 1, 4 * k);
            Put(pr.To, Look.Font(21 * k, Wt.Bold), Look.Mint, P, inner, 2, 16 * k);
            Put("보낼 글", Look.Font(16 * k, Wt.Semi), Look.Secondary, P, inner, 1, 6 * k);
            float pad = 14 * k, top = y;
            y += pad;
            Put(pr.Body ?? "", Look.Font(17 * k, Wt.R), Look.Text, P + pad, inner - pad * 2, 7, 0);
            y += pad;
            L.Well = new RectangleF(P, top, inner, y - top); L.HasWell = true;
            y += 16 * k;
        }
        else Put(pr.Main, Look.Font(19 * k, Wt.Semi), Look.Text, P, inner, 6, 12 * k);
        Put(pr.Question, Look.Font(16 * k, Wt.R), Look.Secondary, P, inner, 2, 20 * k);
        float bh = MathF.Round(46 * k), bw = MathF.Round(140 * k);
        L.Allow = new RectangleF(W - P - bw, y, bw, bh);
        L.Deny = new RectangleF(L.Allow.X - 12 * k - bw, y, bw, bh);
        y += bh + P;
        float cs = MathF.Max(22, MathF.Round(28 * k));
        L.X = new RectangleF(W - 14 * k - cs, 14 * k, cs, cs);
        L.H = MathF.Ceiling(y);
        return L;
    }

    /// o: 카드 왼쪽 위. 그림자는 카드 밖에 그린다(창 그림에 여백이 있어야 한다).
    public void Paint(Graphics g, PointF o)
    {
        var k = K;
        var r = new RectangleF(o.X, o.Y, W, H);
        Look.Card(g, r, Radius(k), k, shadow: true, solid: true);
        float pad = MathF.Round(26 * k);
        Glyphs.Draw(g, Glyphs.G.Warn, new RectangleF(o.X + pad, o.Y + pad + Texts[0].lh / 2 - 11 * k, 22 * k, 22 * k), Look.Warning);
        if (HasWell)
        {
            var w = Well; w.Offset(o);
            using var p = Look.Round(w, 12 * k);
            using var b = new SolidBrush(Look.Panel); g.FillPath(b, p);
            using var pen = new Pen(Look.Rule); g.DrawPath(pen, p);
        }
        foreach (var (lines, f, c, x, y, lh) in Texts)
            for (int i = 0; i < lines.Count; i++) Look.Line(g, lines[i], f, c, o.X + x, o.Y + y + i * lh, lh);
        RectangleF At(RectangleF q) { q.Offset(o); return q; }
        Look.Pill(g, At(Deny), ConfirmText.DenyTitle, Look.PillStyle.Ghost, Look.Font(17 * k, Wt.Semi));
        Look.Pill(g, At(Allow), AllowTitle, Look.PillStyle.Primary, Look.Font(17 * k, Wt.Bold));
        Look.Close(g, RectangleF.Inflate(At(X), -1, -1), true);
    }

    /// 누른 자리: "allow" · "deny" · "x" · null.
    public string Hit(PointF p) => Allow.Contains(p) ? "allow" : Deny.Contains(p) ? "deny" : X.Contains(p) ? "x" : null;
}

/// 결과 창 그림 값(맥 ResultView). 진짜 창과 보드가 같은 값을 쓴다.
static class ResultPaint
{
    public static SizeF Default(float k) => new(MathF.Round(560 * k), MathF.Round(400 * k));
    public static float Radius(float k) => MathF.Round(16 * k);
    /// 타이핑 칸을 피해 줄일 때 가장 낮은 높이(글 세 줄 남짓).
    public static float MinHeight(float k) => MathF.Round(220 * k);
    /// 스크롤 막대: 보이는 폭·잡히는 폭(창 오른쪽 끝에서).
    public static float BarW(float k) => MathF.Round(7 * k);
    public static float BarHitW(float k) => MathF.Max(16, MathF.Round(18 * k));
    public static float CloseSize(float k) => MathF.Round(32 * k);
    public static RectangleF CloseR(float W, float k) { float cs = CloseSize(k); return new(W - 18 * k - cs, 14 * k, cs, cs); }
    public static RectangleF CopyR(float W, float H, float k) => new(W - 120 * k, H - 52 * k, 96 * k, 36 * k);
    public static Font HeadFont(float k) => Look.Font(22 * k, Wt.Bold);
    public static Font HintFont(float k) => Look.Font(16 * k, Wt.R);
    public static Font TextFont(float k) => Look.Font(18 * k, Wt.R);
    public static Font LeadFont(float k) => Look.Font(18 * k, Wt.Semi);
    public static Font CopyFont(float k) => Look.Font(16 * k, Wt.Semi);
    public static RectangleF TextR(float W, float H, float k)
    {
        float top = CloseR(W, k).Bottom + 16 * k;
        return new RectangleF(24 * k, top, W - 48 * k, CopyR(W, H, k).Top - 26 * k - top);
    }
    public static float Pitch(float k) => Look.LineH(TextFont(k)) + 7 * k;
    public static float ParaGap(float k) => MathF.Round(6 * k);
    public static float LeadGap(float k) => MathF.Round(16 * k);

    public static void PaintChrome(Graphics g, RectangleF r, bool ok, float k, bool active, bool copied = false)
    {
        var cr = CloseR(r.Width, k); cr.Offset(r.Location);
        Glyphs.Draw(g, ok ? Glyphs.G.Document : Glyphs.G.Warn, new RectangleF(r.X + 24 * k, cr.Y + (cr.Height - 24 * k) / 2, 24 * k, 24 * k),
                    ok ? Look.Text : Look.Warning);
        Look.Line(g, ok ? "해조 · 결과" : "해조 · 실패", HeadFont(k), Look.Text, r.X + 56 * k, cr.Y, cr.Height);
        Look.Close(g, cr, active);
        var pr = CopyR(r.Width, r.Height, k); pr.Offset(r.Location);
        using (var pen = new Pen(Look.Rule, Math.Max(1, k))) g.DrawLine(pen, r.X + 24 * k, pr.Y - 12 * k, pr.Right, pr.Y - 12 * k);
        Look.Pill(g, pr, copied ? "복사됨" : "복사", Look.PillStyle.Copy, CopyFont(k), active);
        Look.Line(g, "Esc 닫기", HintFont(k), Look.Secondary, r.X + 24 * k, pr.Y, pr.Height);
    }

    /// 보드용. 첫 문단 뒤의 빈 줄은 실제 글 칸과 마찬가지로 첫 문단 여백에 포함한다.
    public static void Paint(Graphics g, RectangleF r, string text, bool ok, float k)
    {
        Look.Card(g, r, Radius(k), k, shadow: true, solid: true);
        PaintChrome(g, r, ok, k, true);
        var tr = TextR(r.Width, r.Height, k); tr.Offset(r.Location);
        var st = g.Save();
        g.SetClip(tr);
        float y = tr.Y;
        var paragraphs = (text ?? "").Replace("\r", "").Split('\n');
        for (int i = 0; i < paragraphs.Length; i++)
        {
            if (i == 1 && paragraphs[i].Length == 0) continue;
            var f = i == 0 && paragraphs.Length > 1 ? LeadFont(k) : TextFont(k);
            var lines = Look.Wrap(paragraphs[i], f, tr.Width);
            if (lines.Count == 0) lines.Add("");
            foreach (var l in lines) { Look.Line(g, l, f, Look.Text, tr.X, y, Look.LineH(f)); y += Pitch(k); }
            y += i == 0 ? LeadGap(k) : ParaGap(k);
        }
        g.Restore(st);
        if (y > tr.Bottom) ScrollBar(g, new RectangleF(r.Right - 10 * k, tr.Y, 4 * k, tr.Height), 0, tr.Height / (y - tr.Y));
    }

    /// 얇은 스크롤 막대. pos 0~1, frac = 보이는 비율.
    public static void ScrollBar(Graphics g, RectangleF track, float pos, float frac)
    {
        if (frac >= 1) return;
        float th = MathF.Max(track.Width * 6, track.Height * frac);
        float y = track.Y + (track.Height - th) * Math.Clamp(pos, 0, 1);
        using var p = Look.Round(new RectangleF(track.X, y, track.Width, th), track.Width / 2);
        using var b = new SolidBrush(Color.FromArgb(90, 255, 255, 255)); g.FillPath(b, p);
    }
}

/// 타이핑 칸 그림 값(맥 AskBarView): 둥근 먹색 막대, 위에 상태 점·한 줄, 아래 글 칸(옅은 바탕).
static class AskPaint
{
    public const string Hint = "Enter 보냄 · Shift+Enter 줄 바꿈 · Esc 닫기 · ↑ 앞 지시";
    public const string Placeholder = "무엇을 할까요? (예: 크롬에서 오늘 날씨 찾아 줘)";
    public const string PlaceholderWorking = "이어서 지시하기 (예: 아니, 메모 말고 노트에)";
    public static float Width(float k) => MathF.Round(640 * k);
    public static float Pad(float k) => MathF.Round(16 * k);
    public static float Radius(float k) => MathF.Round(14 * k);
    public static Font TextFont(float k) => Look.Font(16 * k, Wt.R);
    public static Font StatusFont(float k) => Look.Font(13 * k, Wt.R);
    public static float StatusH(float k) => MathF.Ceiling(Look.LineH(StatusFont(k)) + 6 * k);
    /// 글 자리 위 끝(카드 기준).
    public static float TextTop(float k) => 10 * k + StatusH(k) + 10 * k + 2;
    public static float Height(int lines, float lineH, float k) => MathF.Ceiling(Pad(k) + lines * lineH + 10 * k + StatusH(k) + 10 * k);
    public static RectangleF WellR(float W, float H, float k) { float p = Pad(k); return new(p - 8 * k, StatusH(k) + 16 * k, W - (p - 8 * k) * 2, H - p + 6 * k - (StatusH(k) + 16 * k)); }

    /// 카드 바탕 없이 위 줄과 글 칸 바탕(진짜 창은 이것만 그리고 글은 글 칸이 그린다).
    public static void PaintChrome(Graphics g, RectangleF r, string status, bool working, float k)
    {
        float d = 8 * k, p = Pad(k), sh = StatusH(k);
        using (var b = new SolidBrush(working ? Look.Mint : Look.Dim)) g.FillEllipse(b, r.X + p, r.Y + 10 * k + sh / 2 - d / 2, d, d);
        var sf = StatusFont(k);
        Look.Line(g, Look.Fit(string.IsNullOrWhiteSpace(status) ? Hint : status, sf, r.Width - p * 2 - 14 * k), sf, Look.Dim, r.X + p + 14 * k, r.Y + 10 * k, sh);
        var w = WellR(r.Width, r.Height, k); w.Offset(r.Location);
        using var path = Look.Round(w, 8 * k); using var wb = new SolidBrush(Look.Well); g.FillPath(wb, path);
    }

    /// 보드용: 글까지 그린다(네 줄까지, 넘치면 마지막 줄 끝 말줄임).
    public static SizeF Paint(Graphics g, PointF o, string text, string status, bool working, float k)
    {
        var f = TextFont(k); float lh = MathF.Ceiling(Look.LineH(f) * 1.08f), W = Width(k), p = Pad(k);
        var ls = string.IsNullOrEmpty(text) ? new List<string>() : Look.Wrap(text, f, W - p * 2, TypeLogic.MaxLines);
        int n = Math.Max(1, ls.Count);
        float H = Height(n, lh, k);
        var r = new RectangleF(o.X, o.Y, W, H);
        Look.Card(g, r, Radius(k), k, shadow: true);
        PaintChrome(g, r, status, working, k);
        float ty = o.Y + TextTop(k);
        if (ls.Count == 0) Look.Line(g, working ? PlaceholderWorking : Placeholder, f, Look.Dim, o.X + p, ty, lh);
        for (int i = 0; i < ls.Count; i++) Look.Line(g, ls[i], f, Look.Text, o.X + p, ty + i * lh, lh);
        return new SizeF(W, H);
    }
}

/// 상태 창의 실제 글꼴로 한 번만 잰다. 창과 보드, 누른 자리 판정이 이 배치를 공유한다.
sealed class StatusPaint
{
    public readonly int Width, Height;
    public readonly RectangleF Button, ModeBox;
    public readonly Font ButtonFont;
    public readonly List<(string Text, Font Font, Color Ink, RectangleF Bounds)> Lines = new();
    readonly List<float> rules = new();
    readonly List<(Glyphs.G Mark, RectangleF Bounds, Color Ink)> marks = new();
    readonly float k, pad;

    // 경로의 공백도 파일 이름의 일부다. 띄어쓰기나 확장자를 버리지 않고 글자 경계에서만 접는다.
    static List<string> PathLines(string path, Font font, float width)
    {
        var lines = new List<string>();
        var elements = System.Globalization.StringInfo.GetTextElementEnumerator(path);
        string line = "";
        while (elements.MoveNext())
        {
            var ch = elements.GetTextElement();
            if (line.Length > 0 && Look.Width(line + ch, font) > width) { lines.Add(line); line = ""; }
            line += ch;
        }
        lines.Add(line);
        return lines;
    }

    public StatusPaint(StatusInfo info, float scale, int maxWidth = int.MaxValue)
    {
        k = scale;
        pad = MathF.Ceiling(24 * k);
        Width = Math.Min(maxWidth, (int)MathF.Round(508 * k));
        float right = Width - pad, inner = right - pad, y = pad;
        var title = Look.Font(32 * k, Wt.Bold);
        var body = Look.Font(18 * k, Wt.Semi);
        var small = Look.Font(16 * k);
        var label = Look.Font(16 * k, Wt.Semi);
        float Pitch(Font f) => MathF.Ceiling(Math.Max(Look.LineH(f), f.Size * 1.35f));
        void Line(string text, Font f, Color c, float x, float top, float height, bool alignRight = false)
        {
            float w = Look.Width(text, f);
            Lines.Add((text, f, c, new RectangleF(alignRight ? x - w : x, top, w, height)));
        }
        void Paragraph(string text, Font f, Color c, float x, float width)
        {
            float h = Pitch(f);
            foreach (var line in Look.Wrap(text, f, width)) { Line(line, f, c, x, y, h); y += h; }
        }

        var (heading, mark, detail) = StatusInfo.Headline(info.MissingPermissions, info.Mode, info.Connected);
        string connection = info.Connected ? "연결됨" : "연결 안 됨";
        float badge = Look.Width(connection, label), icon = 36 * k, start = pad + icon + 10 * k;
        float headWidth = right - start - badge - (info.Connected ? 40 : 16) * k;
        bool stack = Look.Width(heading, title) > headWidth;
        marks.Add((mark, new RectangleF(pad, y + (Pitch(title) - icon) / 2, icon, icon),
                   mark == Glyphs.G.Warn ? Look.Warning : Look.Mint));
        float top = y;
        Paragraph(heading, title, Look.Text, start, stack ? right - start : headWidth);
        float badgeTop = stack ? y : top, badgeH = stack ? Pitch(label) : Pitch(title);
        if (info.Connected)
            marks.Add((Glyphs.G.Link, new RectangleF(right - badge - 24 * k, badgeTop + badgeH / 2 - 10 * k, 20 * k, 20 * k), Look.Mint));
        Line(connection, label, info.Connected ? Look.Mint : Look.Warning, right, badgeTop, badgeH, true);
        if (stack) y += Pitch(label);
        if (detail.Length > 0) { y += 6 * k; Paragraph(detail, small, Look.Secondary, pad, inner); }
        y += 12 * k;

        float keyWidth = Look.Width("삭제 전에 묻기", label);
        bool firstRow = true;
        void Row(string name, string value, bool path = false)
        {
            if (!firstRow) rules.Add(y);
            firstRow = false;
            var f = path ? small : body;
            float w = inner - keyWidth - 16 * k;
            bool below = w < 8 * f.Size;
            if (below) w = inner;
            var lines = path ? PathLines(value, f, w) : Look.Wrap(value, f, w);
            float h = Math.Max(Pitch(label), Pitch(f));
            y += 8 * k;
            Line(name, label, Look.Secondary, pad, y, h);
            if (below) y += h;
            foreach (var line in lines) { Line(line, f, Look.Text, right, y, h, true); y += h; }
            if (lines.Count == 0) y += h;
            y += 8 * k;
        }
        Row("말하기", info.TalkKey + (info.CanTalk ? " 누르고 말한 뒤 떼기" : " 두 번 · 글로 지시"));
        Row("멈춤", "Esc 두 번");
        Row("삭제 전에 묻기", info.ConfirmDelete ? "켬" : "끔");
        Row("설정 파일", info.ConfigPath, path: true);
        Row("기록", info.LogPath, path: true);
        if (info.Mode == "local" && !string.IsNullOrEmpty(info.Model))
            Row("모델", info.Model + (ServerProbe.IsKormo(info.Model) ? " · " + ServerProbe.KormoNote : ""));

        y += 16 * k;
        float boxTop = y, noticeX = pad + 52 * k, noticeWidth = right - 16 * k - noticeX;
        y += 12 * k;
        Paragraph(info.ModeTitle, Look.Font(18 * k, Wt.Bold), Look.Notice, noticeX, noticeWidth);
        Paragraph(info.Destination, Look.Font(18 * k), Look.Notice, noticeX, noticeWidth);
        y += 12 * k;
        ModeBox = new RectangleF(pad, boxTop, inner, y - boxTop);
        marks.Add((Glyphs.G.Screen, new RectangleF(pad + 16 * k, boxTop + ModeBox.Height / 2 - 12 * k, 24 * k, 24 * k), Look.Notice));
        y += 10 * k;
        Paragraph("알림 영역의 바다풀 아이콘을 우클릭한 뒤 「모드 바꾸기」를 고르세요.", small, Look.Secondary, pad, inner);
        foreach (var note in info.Notes()) { y += 4 * k; Paragraph(note, small, Look.Secondary, pad, inner); }

        ButtonFont = Look.Font(16 * k, Wt.Bold);
        float bw = MathF.Round(132 * k), bh = MathF.Round(40 * k);
        Button = new RectangleF(right - bw, MathF.Ceiling(y + 16 * k), bw, bh);
        Height = (int)MathF.Ceiling(Button.Bottom + pad);
    }

    public bool Hit(PointF p, PointF origin = default)
    {
        using var shape = Look.PillShape(Button);
        return shape.IsVisible(p.X - origin.X, p.Y - origin.Y);
    }

    public void Paint(Graphics g, PointF origin)
    {
        var saved = g.Save();
        g.TranslateTransform(origin.X, origin.Y);
        using (var pen = new Pen(Look.Rule, Math.Max(1, k)))
            foreach (var y in rules) g.DrawLine(pen, pad, y, Width - pad, y);
        using (var box = Look.Round(ModeBox, 12 * k))
        using (var fill = new SolidBrush(Look.Info)) g.FillPath(fill, box);
        foreach (var (mark, r, color) in marks) Glyphs.Draw(g, mark, r, color);
        foreach (var (text, font, color, r) in Lines) Look.Line(g, text, font, color, r.X, r.Y, r.Height);
        Look.Pill(g, Button, "다시 확인", Look.PillStyle.Primary, ButtonFont);
        g.Restore(saved);
    }
}
