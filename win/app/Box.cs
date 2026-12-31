using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.Drawing.Text;
using System.Text.Json.Nodes;
using System.Windows.Forms;

namespace OsdWin;

/// 화면 위 테두리(box) 하나(맥 BoxSpec 과 같다, TASK_winbox). 좌표는 화면 물리 픽셀(가상 화면 왼쪽 위 원점).
/// Rect: 선의 가운데가 지나는 사각형(바깥 여백 포함, 모니터 안으로 자름). Scale: 그 모니터의 배율(1 = 100%).
record BoxSpec(RectangleF Rect, string Color, string Text, Rectangle Screen, double Scale, bool Clipped);

/// 상자 계산과 그리기. 크기 상수는 맥과 같은 pt 값이고, 물리 픽셀은 × 모니터 배율이다.
static class BoxMark
{
    public const float Line = 3, Pad = 5, Radius = 7, LabelH = 20, LabelFont = 13;
    public const double DrawSeconds = 0.25, LabelFade = 0.12;
    public const int TextMax = 40;
    public static readonly string[] Colors = { "red", "blue", "green", "yellow" };
    public const string FontName = "맑은 고딕";

    public static Color Col(string n) => n switch
    {
        "blue" => Color.FromArgb(255, 26, 107, 250),
        "green" => Color.FromArgb(255, 26, 179, 77),
        "yellow" => Color.FromArgb(255, 255, 204, 0),
        _ => Color.FromArgb(255, 242, 41, 41),
    };
    public static Color TextCol(string n) => n == "yellow" ? Color.FromArgb(255, 20, 20, 20) : Color.White;

    /// 이름표 글: 앞뒤 공백을 지우고 40자(글자 단위)까지. 비면 null.
    public static string CleanText(string t)
    {
        t = (t ?? "").Replace("\r", " ").Replace("\n", " ").Trim();
        if (t.Length == 0) return null;
        var si = new System.Globalization.StringInfo(t);
        return si.LengthInTextElements > TextMax ? si.SubstringByTextElements(0, TextMax) : t;
    }

    /// 프레임 픽셀 상자(x,y 왼쪽 위 · x2,y2 오른쪽 아래) → 화면 픽셀. 바깥 여백을 두고 그 모니터 안으로 잘라 맞춘다.
    /// 여백은 늘 바깥으로 두되 모니터 끝에서 선 반 두께만큼 안쪽에서 멈춘다. 그릴 것이 없으면 null.
    public static BoxSpec Spec(double x, double y, double x2, double y2, FrameGeometry geo, double scale, string color = "red", string text = null)
    {
        if (geo == null || !new[] { x, y, x2, y2 }.All(double.IsFinite)) return null;
        float k = (float)(scale > 0 && double.IsFinite(scale) ? scale : 1);
        var a = geo.ToGlobal(Math.Min(x, x2), Math.Min(y, y2));
        var b = geo.ToGlobal(Math.Max(x, x2), Math.Max(y, y2));
        var outer = RectangleF.FromLTRB(a.X, a.Y, b.X, b.Y);
        outer.Inflate(Pad * k, Pad * k);
        RectangleF limit = geo.Bounds;
        limit.Inflate(-Line * k / 2, -Line * k / 2);
        var r = RectangleF.Intersect(outer, limit);
        if (r.Width < 2 || r.Height < 2) return null;
        bool clipped = !limit.Contains(outer);
        return new BoxSpec(r, Colors.Contains(color) ? color : "red", CleanText(text), geo.Bounds, k, clipped);
    }

    static readonly object MeasureLock = new();
    static Bitmap measureBmp;
    static Graphics measureG;
    public static Font MakeFont(double scale) => new(FontName, (float)(LabelFont * scale), FontStyle.Bold, GraphicsUnit.Pixel);

    /// 이름표(작은 알약) 크기(화면 픽셀).
    public static SizeF LabelSize(string s, double scale)
    {
        float k = (float)scale, w;
        lock (MeasureLock)
        {
            measureBmp ??= new Bitmap(4, 4);
            measureG ??= Graphics.FromImage(measureBmp);
            using var f = MakeFont(scale);
            w = measureG.MeasureString(s, f, new SizeF(100000, 1000), StringFormat.GenericTypographic).Width;
        }
        return new SizeF((float)Math.Ceiling(w) + 12 * k, LabelH * k);
    }

    /// 이름표 자리: 상자 오른쪽 위 모서리 바깥. 오른쪽에 자리가 없으면 왼쪽 위 바깥, 위에도 없으면 상자 안쪽 왼쪽 위(맥과 같다).
    public static RectangleF? LabelRect(BoxSpec s, RectangleF screen)
    {
        if (s.Text == null) return null;
        float k = (float)s.Scale, hl = Line * k / 2;
        var sz = LabelSize(s.Text, s.Scale);
        float top = s.Rect.Top - hl;
        var right = new RectangleF(s.Rect.Right + hl + 3 * k, top, sz.Width, sz.Height);
        if (right.Right <= screen.Right && right.Bottom <= screen.Bottom) return right;
        float x = s.Rect.Left - hl, y = top - sz.Height - 2 * k;
        if (y < screen.Top) { y = s.Rect.Top + hl + 2 * k; x += Line * k + 2 * k; }
        x = Math.Min(Math.Max(x, screen.Left), screen.Right - sz.Width);
        return new RectangleF(x, y, sz.Width, sz.Height);
    }

    public static GraphicsPath Round(RectangleF r, float rad)
    {
        var p = new GraphicsPath();
        rad = Math.Max(0.5f, Math.Min(rad, Math.Min(r.Width, r.Height) / 2));
        float d = rad * 2;
        p.AddArc(r.X, r.Y, d, d, 180, 90); p.AddArc(r.Right - d, r.Y, d, d, 270, 90);
        p.AddArc(r.Right - d, r.Bottom - d, d, d, 0, 90); p.AddArc(r.X, r.Bottom - d, d, d, 90, 90);
        p.CloseFigure(); return p;
    }

    /// 닫힌 테두리의 앞쪽 frac 만큼의 점들(선이 한 바퀴 그려지는 모양).
    public static PointF[] Partial(PointF[] pts, float frac)
    {
        if (pts.Length < 2) return pts;
        var ring = pts.Append(pts[0]).ToArray();
        double total = 0;
        for (int i = 1; i < ring.Length; i++) total += Dist(ring[i - 1], ring[i]);
        double want = total * Math.Clamp(frac, 0, 1), got = 0;
        var o = new List<PointF> { ring[0] };
        for (int i = 1; i < ring.Length; i++)
        {
            double d = Dist(ring[i - 1], ring[i]);
            if (got + d >= want)
            {
                double t = d <= 0 ? 0 : (want - got) / d;
                o.Add(new PointF((float)(ring[i - 1].X + (ring[i].X - ring[i - 1].X) * t), (float)(ring[i - 1].Y + (ring[i].Y - ring[i - 1].Y) * t)));
                return o.ToArray();
            }
            got += d; o.Add(ring[i]);
        }
        return o.ToArray();
    }
    static double Dist(PointF a, PointF b) => Math.Sqrt((a.X - b.X) * (a.X - b.X) + (a.Y - b.Y) * (a.Y - b.Y));

    /// 줄어드는 움직임(CoreAnimation easeOut 에 가깝게).
    public static float EaseOut(double t) { t = Math.Clamp(t, 0, 1); return (float)(1 - (1 - t) * (1 - t)); }

    /// 상자 하나를 그린다. origin: 그림 왼쪽 위의 화면 좌표. progress: 선이 그려진 몫(0~1), labelAlpha: 이름표 불투명(0~1).
    public static void Draw(Graphics g, BoxSpec s, PointF origin, float progress, float labelAlpha)
    {
        float k = (float)s.Scale;
        var r = new RectangleF(s.Rect.X - origin.X, s.Rect.Y - origin.Y, s.Rect.Width, s.Rect.Height);
        using var path = Round(r, Radius * k);
        var flat = (GraphicsPath)path.Clone();
        flat.Flatten(null, 0.25f);
        var pts = flat.PathPoints; flat.Dispose();
        bool whole = progress >= 0.999f;
        var part = whole ? pts : Partial(pts, progress);
        void Stroke(Pen pen)
        {
            if (whole) g.DrawPath(pen, path);
            else if (part.Length >= 2) g.DrawLines(pen, part);
        }
        // 그림자(맥: 흐림 3pt, 검정 35%)를 두 겹 넓은 선으로 흉내 낸다
        using (var sh = new Pen(Color.FromArgb(38, 0, 0, 0), (Line + 4) * k) { LineJoin = LineJoin.Round, StartCap = LineCap.Round, EndCap = LineCap.Round }) Stroke(sh);
        using (var sh = new Pen(Color.FromArgb(46, 0, 0, 0), (Line + 2) * k) { LineJoin = LineJoin.Round, StartCap = LineCap.Round, EndCap = LineCap.Round }) Stroke(sh);
        using (var pen = new Pen(Col(s.Color), Line * k) { LineJoin = LineJoin.Round, StartCap = LineCap.Round, EndCap = LineCap.Round }) Stroke(pen);
        if (labelAlpha <= 0 || LabelRect(s, s.Screen) is not RectangleF lr) return;
        var l = new RectangleF(lr.X - origin.X, lr.Y - origin.Y, lr.Width, lr.Height);
        int a = (int)Math.Round(255 * Math.Clamp(labelAlpha, 0, 1));
        using (var lp = Round(l, 5 * k)) using (var b = new SolidBrush(Color.FromArgb(a, Col(s.Color)))) g.FillPath(b, lp);
        using var f = MakeFont(s.Scale);
        var th = g.MeasureString(s.Text, f, new SizeF(100000, 1000), StringFormat.GenericTypographic).Height;
        using var tb = new SolidBrush(Color.FromArgb(a, TextCol(s.Color)));
        g.DrawString(s.Text, f, tb, l.X + 6 * k, l.Y + (l.Height - th) / 2, StringFormat.GenericTypographic);
    }

    /// 상자와 이름표를 모두 덮는 사각형(그림자 여유 포함).
    public static RectangleF Extent(BoxSpec s)
    {
        float m = (Line + 6) * (float)s.Scale;
        var e = s.Rect; e.Inflate(m, m);
        if (LabelRect(s, s.Screen) is RectangleF lr) e = RectangleF.Union(e, lr);
        e.Inflate(2, 2);
        return e;
    }

    public static Graphics Prepare(Bitmap bmp)
    {
        var g = Graphics.FromImage(bmp);
        g.SmoothingMode = SmoothingMode.AntiAlias; g.TextRenderingHint = TextRenderingHint.AntiAliasGridFit;
        g.PixelOffsetMode = PixelOffsetMode.HighQuality;
        return g;
    }

    /// 파일로 확인: 화면 그림(모니터 하나 전체, 그림 픽셀 = 화면 픽셀 = 프레임 픽셀) 위에 상자를 그려 PNG 로 쓴다.
    /// 실제 화면·창은 쓰지 않는다. boxes: (x,y,x2,y2,text). scale: 그 모니터 배율(1.25 = 125%).
    public static List<BoxSpec> RenderPNG(string input, string output, List<(double x, double y, double x2, double y2, string text)> boxes, string color, double scale)
    {
        using var src = new Bitmap(input);
        int w = src.Width, h = src.Height;
        var geo = FrameGeometry.Make("png", new Rectangle(0, 0, w, h), scale, Math.Max(w, h));
        var specs = boxes.Select(b => Spec(b.x, b.y, b.x2, b.y2, geo, scale, color, b.text)).Where(s => s != null).ToList();
        using var bmp = new Bitmap(w, h, PixelFormat.Format32bppArgb);
        using (var g = Prepare(bmp))
        {
            g.DrawImage(src, new Rectangle(0, 0, w, h));
            foreach (var s in specs) Draw(g, s, PointF.Empty, 1, 1);
        }
        bmp.Save(output, ImageFormat.Png);
        return specs;
    }

    /// 실행 결과에 붙이는 놓인 자리 [x,y,w,h](화면 픽셀, 소수 한 자리).
    public static JsonArray Placed(BoxSpec s) =>
        new(Math.Round(s.Rect.X, 1), Math.Round(s.Rect.Y, 1), Math.Round(s.Rect.Width, 1), Math.Round(s.Rect.Height, 1));
}

/// 맨 앞 창의 지문. 상자를 그린 뒤 이것이 바뀌면(다른 앱·다른 창·창 옮김·크기 바뀜·닫힘) 상자를 지운다. 창 제목은 읽지 않는다.
record FrontSnap(uint Pid, IntPtr Window, Rectangle? Bounds)
{
    /// 맨 앞 창(가장 위 조상)의 지문. 맨 앞 창이 없으면 null.
    public static FrontSnap Current()
    {
        var h = N.GetForegroundWindow();
        if (h == IntPtr.Zero) return null;
        var root = N.GetAncestor(h, 2 /*GA_ROOT*/);
        if (root != IntPtr.Zero) h = root;
        return new FrontSnap(N.Pid(h), h, BoundsOf(h));
    }

    /// 그 창이 보이면 둘레, 닫혔거나 숨었거나 작게 줄었으면 null.
    public static Rectangle? BoundsOf(IntPtr h)
    {
        if (h == IntPtr.Zero || !N.IsWindow(h) || !N.IsWindowVisible(h) || N.IsIconic(h)) return null;
        var r = N.Frame(h);
        return new Rectangle(r.L, r.T, r.W, r.H);
    }

    /// 그린 때(old)와 지금(now)을 견준다. oldNow: 그 창의 지금 둘레(닫힘·숨음이면 null). selfPid(이 앱의 덧그림·알약 창)가 맨 앞이면 바뀐 것으로 치지 않는다.
    /// - 맨 앞 앱이 다르다 → 바뀜
    /// - 그 창이 닫혔다 / 2pt 넘게 옮겨졌거나 크기가 바뀌었다 → 바뀜
    /// - 같은 앱의 큰 창(300x200pt 이상)이 맨 앞이 되었다 → 바뀜(메뉴·말풍선 같은 작은 창은 아님)
    public static string Changed(FrontSnap old, FrontSnap now, Rectangle? oldNow, uint selfPid, double scale = 1)
    {
        if (old == null || now == null || now.Pid == selfPid) return null;
        if (now.Pid != old.Pid) return "맨 앞 앱 바뀜";
        if (old.Window == IntPtr.Zero || old.Bounds is not Rectangle ob) return null;
        if (oldNow is not Rectangle b) return "그 창이 닫힘";
        double tol = 2 * scale;
        if (Math.Abs(b.X - ob.X) > tol || Math.Abs(b.Y - ob.Y) > tol || Math.Abs(b.Width - ob.Width) > tol || Math.Abs(b.Height - ob.Height) > tol) return "창이 움직임";
        if (now.Window != old.Window && now.Bounds is Rectangle nb && nb.Width >= 300 * scale && nb.Height >= 200 * scale) return "같은 앱의 다른 창이 앞으로";
        return null;
    }
}

/// 상자 덧그림(UI 스레드). 모니터마다 클릭이 통과하는 투명 창 하나(상자가 있는 자리만큼). 화면 잡기에서 빠진다(ink 와 같은 WDA_EXCLUDEFROMCAPTURE).
/// 지우는 때: 다른 동작 시작 · 사람이 굴림 · 맨 앞 앱/창이 바뀌거나 움직임(0.25초마다) · 멈춤 키 · Esc · 잠김 · 새 작업 · 10분.
class BoxOverlay
{
    public bool Disabled;
    public double MaxHold = 600;
    public string LastClear;
    public readonly List<BoxSpec> Specs = new();
    readonly List<double> starts = new();
    public bool Visible => Specs.Count > 0;
    /// 지금 맨 앞 창 지문(시험에서 갈아 끼운다).
    public Func<FrontSnap> Front = FrontSnap.Current;
    public Func<IntPtr, Rectangle?> BoundsOf = FrontSnap.BoundsOf;
    public uint SelfPid = (uint)Environment.ProcessId;
    FrontSnap snap;
    System.Windows.Forms.Timer poll, anim, hold;
    readonly Dictionary<Rectangle, MarkForm> wins = new();

    /// 새 작업의 첫 묶음: 「하나 더」(fresh 가 아닌 box)가 없으면 앞 상자를 지운다.
    public static bool NewTaskClears(JsonArray items) =>
        !(items ?? new JsonArray()).Any(i => (string)i?["op"] == "box" && !(i["fresh"] is JsonValue f && f.GetValueKind() == System.Text.Json.JsonValueKind.True));

    /// 상자 하나를 더한다. fresh 면 앞 상자를 먼저 지운다.
    public void Add(BoxSpec s, bool fresh)
    {
        if (fresh && Visible) Clear("새 표시");
        Specs.Add(s); starts.Add(Clock.Now());
        if (Specs.Count == 1) snap = Front();   // 첫 상자를 그릴 때의 맨 앞 창
        Log.W($"상자: {s.Color} {(int)s.Rect.X},{(int)s.Rect.Y} {(int)s.Rect.Width}x{(int)s.Rect.Height} 배율 {s.Scale:0.##}{(s.Clipped ? " (잘라 맞춤)" : "")} 모두 {Specs.Count}개");
        if (Disabled) return;
        Watch();
        Paint();
        hold?.Stop(); hold?.Dispose();
        hold = new System.Windows.Forms.Timer { Interval = (int)(MaxHold * 1000) };
        hold.Tick += (_, _) => Clear("오래 둠");
        hold.Start();
    }

    public void Clear(string why)
    {
        if (!Visible && wins.Values.All(w => !w.Visible)) return;
        if (Visible) Log.W($"상자 지움: {why} ({Specs.Count}개)");
        LastClear = why;
        Specs.Clear(); starts.Clear(); snap = null;
        hold?.Stop(); anim?.Stop(); poll?.Stop();
        foreach (var w in wins.Values) w.Hide();
    }

    /// 맨 앞 창을 다시 본다(타이머). 바뀌었으면 지우고 까닭을 돌려준다. 시험에서 직접 부른다.
    public string CheckFront()
    {
        if (!Visible || snap == null) return null;
        var now = Front();
        var why = FrontSnap.Changed(snap, now, snap.Window == IntPtr.Zero ? null : BoundsOf(snap.Window), SelfPid, Specs[0].Scale);
        if (why != null) Clear(why);
        return why;
    }

    void Watch()
    {
        poll ??= new System.Windows.Forms.Timer { Interval = 250 };
        poll.Tick -= OnPoll; poll.Tick += OnPoll;
        poll.Start();
    }
    void OnPoll(object _, EventArgs __) { try { CheckFront(); } catch (Exception e) { Log.W("상자 맨 앞 창 보기 오류: " + e.Message); } }

    /// 선이 DrawSeconds 동안 한 바퀴 그려진다. 이름표는 선이 다 그려질 무렵 나타난다.
    void Paint()
    {
        double now = Clock.Now(), last = 0;
        var byScreen = Specs.Select((s, i) => (s, t: now - starts[i])).GroupBy(x => x.s.Screen);
        foreach (var grp in byScreen)
        {
            var area = grp.Select(x => BoxMark.Extent(x.s)).Aggregate(RectangleF.Union);
            area.Intersect(grp.Key);
            var rect = Rectangle.Round(area);
            if (rect.Width < 1 || rect.Height < 1) continue;
            using var bmp = new Bitmap(rect.Width, rect.Height, PixelFormat.Format32bppPArgb);
            using (var g = BoxMark.Prepare(bmp))
            {
                g.Clear(Color.Transparent);
                foreach (var (s, t) in grp)
                {
                    float la = (float)Math.Clamp((t - BoxMark.DrawSeconds * 0.8) / BoxMark.LabelFade, 0, 1);
                    BoxMark.Draw(g, s, rect.Location, BoxMark.EaseOut(t / BoxMark.DrawSeconds), la);
                    last = Math.Max(last, t);
                }
            }
            if (!wins.TryGetValue(grp.Key, out var w) || w.IsDisposed) wins[grp.Key] = w = new MarkForm();
            w.Bounds = rect;
            if (!w.Visible) w.Show();
            w.SetBitmap(bmp, rect.Location);
        }
        foreach (var kv in wins) if (!Specs.Any(s => s.Screen == kv.Key) && kv.Value.Visible) kv.Value.Hide();
        bool moving = Specs.Select((s, i) => now - starts[i]).Any(t => t < BoxMark.DrawSeconds * 0.8 + BoxMark.LabelFade + 0.02);
        if (moving)
        {
            if (anim == null) { anim = new System.Windows.Forms.Timer { Interval = 15 }; anim.Tick += (_, _) => { if (Visible) Paint(); else anim.Stop(); }; }
            anim.Start();
        }
        else anim?.Stop();
    }

    /// 클릭이 통과하고, 초점을 뺏지 않고, 화면 잡기에서 빠지는 덧그림 창(FloatForm, ClickThrough).
    public class MarkForm : FloatForm
    {
        public MarkForm() { ClickThrough = true; FormBorderStyle = FormBorderStyle.None; AutoScaleMode = AutoScaleMode.None; }
        /// 시험용: 창 속성 비트(손잡이를 만들지 않고 읽는다).
        public int ExStyleBits => CreateParams.ExStyle;
        protected override void WndProc(ref Message m)
        {
            if (m.Msg == 0x02E0 /*WM_DPICHANGED*/) return;   // 자리·크기는 UpdateLayeredWindow 가 정한다(배율이 다른 모니터로 옮겨도 늘리지 않음)
            if (m.Msg == 0x0084 /*WM_NCHITTEST*/) { m.Result = (IntPtr)(-1); return; }   // HTTRANSPARENT
            base.WndProc(ref m);
        }
        public void SetBitmap(Bitmap bmp, Point pos)
        {
            IntPtr screenDc = N.GetDC(IntPtr.Zero), mem = N.CreateCompatibleDC(screenDc), hb = bmp.GetHbitmap(Color.FromArgb(0)), old = N.SelectObject(mem, hb);
            try
            {
                var size = new N.SIZE { cx = bmp.Width, cy = bmp.Height };
                var src = new N.POINT(); var dst = new N.POINT { X = pos.X, Y = pos.Y };
                var blend = new N.BLENDFUNCTION { op = 0, flags = 0, alpha = 255, format = 1 };
                N.UpdateLayeredWindow(Handle, screenDc, ref dst, ref size, mem, ref src, 0, ref blend, 2 /*ULW_ALPHA*/);
            }
            finally { N.SelectObject(mem, old); N.DeleteObject(hb); N.DeleteDC(mem); N.ReleaseDC(IntPtr.Zero, screenDc); }
        }
    }
}
