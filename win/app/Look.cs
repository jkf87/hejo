using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.Drawing.Text;
using System.Runtime.InteropServices;
using System.Windows.Forms;
using Media = System.Windows.Media;
using Wpf = System.Windows;

namespace OsdWin;

/// 글자 굵기(맥 .regular/.medium → R, .semibold → Semi, .bold → Bold).
enum Wt { R, Semi, Bold }

/// 상태 띠 종류(맥 HUDKind 와 같은 뜻).
enum HudKind { Listening, Thinking, Acting, Done, Fail, Stopped }

/// 화면 상자(이름표·상태 띠·결과 창·확인 창·타이핑 칸·상태 창·셋업)가 같이 쓰는 모양. 맥 Look.swift 와 같은 값.
/// 짙은 먹색 카드 + 따뜻한 흰 글자 + 민트 강조. 크기는 (모니터 배율 × 설정 ui_scale) 로 한 번에 바꾼다.
/// 글꼴: 앱 안에 넣은 Pretendard(OFL 1.1, fonts\OFL-Pretendard.txt). 시스템에 설치하지 않고 이 프로세스에서만 불러 쓴다.
static class Look
{
    public const float MinScale = 0.8f, MaxScale = 1.6f;
    public static float ClampScale(double v) => (float)Math.Clamp(double.IsFinite(v) ? v : 1, MinScale, MaxScale);
    public static float UiScale => ClampScale(Config.Shared.ui_scale);

    public static readonly Color InkSolid = Color.FromArgb(0x12, 0x18, 0x1C);
    public static readonly Color Ink = Color.FromArgb(240, 0x12, 0x18, 0x1C);          // 0.94
    public static readonly Color Text = Color.FromArgb(247, 242, 232);
    public static readonly Color Dim = Color.FromArgb(158, 247, 242, 232);               // 0.62
    public static readonly Color Mint = Color.FromArgb(0x7F, 0xE3, 0xD0);
    public static readonly Color Coral = Color.FromArgb(255, 122, 115);
    public static readonly Color Sky = Color.FromArgb(140, 194, 255);
    // 상태 창 안 2. 카드 위 글자는 바탕과 섞이지 않게 불투명하게 그린다.
    public static readonly Color Secondary = Color.FromArgb(0xBC, 0xC9, 0xCE);
    public static readonly Color Warning = Color.FromArgb(0xFF, 0x99, 0x8F);
    public static readonly Color Rule = Color.FromArgb(0x3A, 0x49, 0x4F);
    public static readonly Color Panel = Color.FromArgb(0x20, 0x29, 0x2E);
    public static readonly Color Info = Color.FromArgb(0x19, 0x3C, 0x3C);
    public static readonly Color Notice = Color.FromArgb(0xA8, 0xF8, 0xE6);
    public static readonly Color OnMint = Color.FromArgb(0x10, 0x23, 0x29);
    public static readonly Color Edge = Color.FromArgb(26, 255, 255, 255);              // 0.10
    public static readonly Color Well = Color.FromArgb(15, 255, 255, 255);              // 0.06
    /// 먹색 바탕 위에 얹은 색을 불투명 색으로(글 칸 같은 진짜 컨트롤용).
    public static Color On(Color top, Color bg) { float a = top.A / 255f; return Color.FromArgb((int)(top.R * a + bg.R * (1 - a)), (int)(top.G * a + bg.G * (1 - a)), (int)(top.B * a + bg.B * (1 - a))); }
    public static Color DimSolid => On(Dim, InkSolid);
    public static Color WellSolid => On(Well, InkSolid);

    // ---- 배율 ----
    [DllImport("shcore.dll")] static extern int GetDpiForMonitor(IntPtr hmon, int type, out uint x, out uint y);
    [DllImport("user32.dll")] static extern IntPtr MonitorFromPoint(N.POINT pt, uint flags);
    /// 그 자리 모니터의 배율(100% = 1). 모르면 1.
    public static float Dpi(Point p)
    {
        try { var m = MonitorFromPoint(new N.POINT { X = p.X, Y = p.Y }, 2); if (GetDpiForMonitor(m, 0, out var x, out _) == 0 && x > 0) return x / 96f; } catch { }
        return 1;
    }
    public static float K(Point p) => Dpi(p) * UiScale;
    public static float K(Rectangle screen) => K(new Point(screen.X + screen.Width / 2, screen.Y + screen.Height / 2));
    /// 커서가 있는 모니터.
    public static Screen CursorScreen() { try { return Screen.FromPoint(Cursor.Position); } catch { return Screen.PrimaryScreen; } }

    // ---- 글꼴 ----
    [DllImport("gdi32.dll")] static extern IntPtr AddFontMemResourceEx(IntPtr pb, uint cb, IntPtr pdv, ref uint n);
    public static readonly string[] FontFiles = { "Pretendard-Regular.ttf", "Pretendard-SemiBold.ttf", "Pretendard-Bold.ttf" };
    static PrivateFontCollection pfc;
    static FontFamily famR, famS;
    static readonly object FL = new();
    static readonly Dictionary<(int, Wt), Font> cache = new();
    /// 넣은 글꼴을 다 불렀으면 true. 못 부르면 맑은 고딕으로 그린다.
    public static bool Pretendard { get { LoadFonts(); return famR != null && famS != null; } }
    public static string FamilyName { get { LoadFonts(); return famR?.Name ?? "Malgun Gothic"; } }

    static void LoadFonts()
    {
        lock (FL)
        {
            if (pfc != null) return;
            pfc = new PrivateFontCollection();
            var asm = typeof(Look).Assembly;
            foreach (var f in FontFiles)
            {
                try
                {
                    using var s = asm.GetManifestResourceStream("font." + f);
                    if (s == null) { Log.W("글꼴 없음: " + f); continue; }
                    var data = new byte[s.Length]; s.ReadExactly(data);
                    var mem = Marshal.AllocCoTaskMem(data.Length);   // 앱이 끝날 때까지 둔다(글꼴이 이 메모리를 쓴다)
                    Marshal.Copy(data, 0, mem, data.Length);
                    pfc.AddMemoryFont(mem, data.Length);
                    uint n = 0; AddFontMemResourceEx(mem, (uint)data.Length, IntPtr.Zero, ref n);   // 글 칸(GDI)도 같은 글꼴을 쓰게(이 프로세스 안에서만)
                }
                catch (Exception ex) { Log.W("글꼴 부르기 실패 " + f + ": " + ex.Message); }
            }
            famR = pfc.Families.FirstOrDefault(x => x.Name == "Pretendard");
            famS = pfc.Families.FirstOrDefault(x => x.Name == "Pretendard SemiBold");
        }
    }

    /// 글꼴(픽셀 크기). 같은 크기·굵기는 하나를 같이 쓴다(지우지 말 것).
    public static Font Font(float px, Wt w = Wt.R)
    {
        LoadFonts();
        px = MathF.Max(6, MathF.Round(px * 2) / 2);
        lock (FL)
        {
            var key = ((int)(px * 2), w);
            if (cache.TryGetValue(key, out var f)) return f;
            f = w switch
            {
                Wt.Semi when famS != null => new Font(famS, px, FontStyle.Regular, GraphicsUnit.Pixel),
                Wt.R when famR != null => new Font(famR, px, FontStyle.Regular, GraphicsUnit.Pixel),
                Wt.Bold or Wt.Semi when famR != null => new Font(famR, px, FontStyle.Bold, GraphicsUnit.Pixel),
                _ => new Font("Malgun Gothic", px, w == Wt.R ? FontStyle.Regular : FontStyle.Bold, GraphicsUnit.Pixel),
            };
            cache[key] = f;
            return f;
        }
    }

    // ---- 글 재기·그리기 ----
    public static readonly StringFormat TF = MakeTF();
    static StringFormat MakeTF()
    {
        var f = (StringFormat)StringFormat.GenericTypographic.Clone();
        f.FormatFlags |= StringFormatFlags.MeasureTrailingSpaces | StringFormatFlags.NoWrap | StringFormatFlags.NoClip;
        f.Trimming = StringTrimming.None;
        return f;
    }
    static readonly Bitmap mbmp = new(1, 1);
    static readonly Graphics mg = MakeMG();
    static Graphics MakeMG() { var g = Graphics.FromImage(mbmp); g.TextRenderingHint = TextRenderingHint.AntiAlias; return g; }
    public static float Width(string s, Font f) { if (string.IsNullOrEmpty(s)) return 0; lock (mg) return mg.MeasureString(s, f, PointF.Empty, TF).Width; }
    /// 글꼴 한 줄 높이(오름+내림, Pretendard 는 1.19em).
    public static float LineH(Font f) => f.FontFamily.GetLineSpacing(f.Style) * f.Size / f.FontFamily.GetEmHeight(f.Style);

    /// 폭을 넘으면 끝을 「…」로 줄인다.
    public static string Fit(string s, Font f, float maxW)
    {
        s ??= "";
        if (Width(s, f) <= maxW) return s;
        var els = new List<string>();
        var e = System.Globalization.StringInfo.GetTextElementEnumerator(s);
        while (e.MoveNext()) els.Add((string)e.Current);
        int lo = 0, hi = els.Count;
        while (lo < hi) { int mid = (lo + hi + 1) / 2; if (Width(string.Concat(els.Take(mid)).TrimEnd() + "…", f) <= maxW) lo = mid; else hi = mid - 1; }
        return string.Concat(els.Take(lo)).TrimEnd() + "…";
    }

    /// 띄어쓰기 단위로 접고(TextWrap), maxLines 를 넘으면 마지막 줄 끝을 말줄임.
    public static List<string> Wrap(string s, Font f, float maxW, int maxLines = int.MaxValue)
    {
        var ls = TextWrap.Lines(s ?? "", t => Width(t, f), maxW);
        if (ls.Count <= maxLines) return ls;
        var head = ls.Take(Math.Max(0, maxLines - 1)).ToList();
        head.Add(Fit(string.Join(" ", ls.Skip(maxLines - 1)), f, maxW));
        return head;
    }

    /// 한 줄을 (x, 줄 위 top, 줄 높이 lineH) 칸 세로 가운데에 그린다.
    public static void Line(Graphics g, string s, Font f, Color c, float x, float top, float lineH)
    {
        using var b = new SolidBrush(c);
        g.DrawString(s, f, b, x, top + (lineH - LineH(f)) / 2, TF);
    }

    public static void Prep(Graphics g)
    {
        g.SmoothingMode = SmoothingMode.AntiAlias;
        g.PixelOffsetMode = PixelOffsetMode.HighQuality;
        g.TextRenderingHint = TextRenderingHint.AntiAlias;   // 투명 바탕에도 테두리가 깨끗한 회색조
        g.CompositingQuality = CompositingQuality.AssumeLinear;   // 감마 섞기를 하면 반투명 먹색이 회색으로 뜬다(맥과 같은 sRGB 섞기)
    }

    // ---- 모양 ----
    public static GraphicsPath Round(RectangleF r, float rad)
    {
        var p = new GraphicsPath(); float d = Math.Min(rad * 2, Math.Min(r.Width, r.Height));
        if (d <= 0.5f) { p.AddRectangle(r); return p; }
        p.AddArc(r.X, r.Y, d, d, 180, 90); p.AddArc(r.Right - d, r.Y, d, d, 270, 90);
        p.AddArc(r.Right - d, r.Bottom - d, d, d, 0, 90); p.AddArc(r.X, r.Bottom - d, d, d, 90, 90);
        p.CloseFigure(); return p;
    }

    /// 부드러운 그림자(맥 NSShadow 흉내: 흐림 blur, 아래로 dy, 진하기 alpha). 겹친 둥근 상자로 흐림을 낸다.
    public static void Shadow(Graphics g, RectangleF r, float rad, float k, float blur = 14, float dy = 3, float alpha = 0.30f)
    {
        const int n = 10;
        float b = blur * k;
        for (int i = n; i >= 1; i--)
        {
            float e = b * i / n * 0.75f;
            var rr = RectangleF.Inflate(r, e, e); rr.Offset(0, dy * k);
            using var p = Round(rr, rad + e);
            using var br = new SolidBrush(Color.FromArgb(Math.Max(1, (int)(alpha * 255 / n * 1.15f)), 0, 0, 0));
            g.FillPath(br, p);
        }
    }

    /// 둥근 먹색 카드(그림자·얇은 밝은 테두리). solid: 진짜 컨트롤을 위에 얹을 카드(불투명).
    public static void Card(Graphics g, RectangleF r, float rad, float k, bool shadow = true, bool solid = false, Color? fill = null)
    {
        if (shadow) Shadow(g, r, rad, k);
        using (var p = Round(r, rad)) using (var b = new SolidBrush(fill ?? (solid ? InkSolid : Ink))) g.FillPath(b, p);
        using (var p = Round(RectangleF.Inflate(r, -0.5f, -0.5f), rad - 0.5f)) using (var pen = new Pen(Rule, 1)) g.DrawPath(pen, p);
    }

    /// 닫기 X(동그라미 안의 ×). active=false 면 흐리게(작업 중이라 눌리지 않을 때).
    public static void Close(Graphics g, RectangleF r, bool active)
    {
        float a = active ? 1 : 0.45f;
        using (var b = new SolidBrush(Color.FromArgb((int)(255 * a), Panel))) g.FillEllipse(b, r);
        using (var edge = new Pen(Color.FromArgb((int)(255 * a), Rule), 1)) g.DrawEllipse(edge, r);
        float k = r.Width * 0.19f, cx = r.X + r.Width / 2, cy = r.Y + r.Height / 2;
        using var pen = new Pen(Color.FromArgb((int)(255 * a), Text), Math.Max(1.6f, r.Width * 0.075f)) { StartCap = LineCap.Round, EndCap = LineCap.Round };
        g.DrawLine(pen, cx - k, cy - k, cx + k, cy + k);
        g.DrawLine(pen, cx - k, cy + k, cx + k, cy - k);
    }

    public enum PillStyle { Primary, Ghost, Copy }
    public static GraphicsPath PillShape(RectangleF r) => Round(r, r.Height / 2);
    /// 둥근 단추. Primary 민트 + 먹색 글, Ghost 테두리, Copy(복사) 짙은 바탕.
    public static void Pill(Graphics g, RectangleF r, string text, PillStyle st, Font f, bool active = true)
    {
        int a = active ? 255 : 115;
        using var p = PillShape(r);
        Color tc;
        switch (st)
        {
            case PillStyle.Primary:
                using (var b = new SolidBrush(Color.FromArgb(a, Mint))) g.FillPath(b, p);
                tc = Color.FromArgb(a, OnMint); break;
            case PillStyle.Ghost:
                using (var b = new SolidBrush(Color.FromArgb(20 * a / 255, 255, 255, 255))) g.FillPath(b, p);
                using (var pen = new Pen(Color.FromArgb(107 * a / 255, 255, 255, 255), 1.5f)) g.DrawPath(pen, p);
                tc = Color.FromArgb(a, Text); break;
            default:
                using (var b = new SolidBrush(Color.FromArgb(a, Panel))) g.FillPath(b, p);
                using (var pen = new Pen(Rule, 1)) g.DrawPath(pen, p);
                tc = Color.FromArgb(a, Text); break;
        }
        float extra = st == PillStyle.Copy ? 1.5f * f.Size : 0;
        float x = r.X + (r.Width - Width(text, f) - extra) / 2;
        if (extra > 0) Glyphs.Draw(g, Glyphs.G.Copy, new RectangleF(x, r.Y + (r.Height - f.Size) / 2, f.Size, f.Size), tc);
        Line(g, text, f, tc, x + extra, r.Y, r.Height);
    }

    /// 말하기 키를 쉬운 말로(설정 이름 right_control → 「오른쪽 Ctrl」).
    public static string TalkKeyName(string k) => (k ?? "").ToLowerInvariant() switch
    {
        "right_control" => "오른쪽 Ctrl",
        "right_alt" => "오른쪽 Alt",
        "right_shift" => "오른쪽 Shift",
        var s when s.Length >= 2 && s[0] == 'f' && int.TryParse(s[1..], out _) => s.ToUpperInvariant(),
        var s when s.StartsWith("vk:") => "키 코드 " + s[3..],
        var s => s.Length == 0 ? "말하기 키" : s,
    };

    // ---- 창 도우미 ----
    [DllImport("user32.dll", EntryPoint = "GetWindowLongPtrW")] public static extern IntPtr GetWindowLongPtr(IntPtr h, int i);
    [DllImport("user32.dll", EntryPoint = "SetWindowLongPtrW")] static extern IntPtr SetWindowLongPtr(IntPtr h, int i, IntPtr v);
    [DllImport("user32.dll")] public static extern bool ReleaseCapture();
    [DllImport("user32.dll")] public static extern IntPtr SendMessage(IntPtr h, int msg, IntPtr w, IntPtr l);
    [DllImport("dwmapi.dll")] static extern int DwmSetWindowAttribute(IntPtr h, int attr, ref int v, int size);
    public const int ExTransparent = 0x20, ExLayered = 0x80000, ExNoActivate = 0x08000000, ExToolWindow = 0x80, ExTopmost = 0x8;
    public static long ExStyle(IntPtr h) => (long)GetWindowLongPtr(h, -20);
    /// 클릭 통과를 켜고 끈다(겹침 창이어야 다른 앱 창으로 클릭이 간다).
    public static void SetClickThrough(IntPtr h, bool on)
    {
        if (h == IntPtr.Zero) return;
        long ex = ExStyle(h) | ExLayered;
        ex = on ? ex | ExTransparent : ex & ~ExTransparent;
        SetWindowLongPtr(h, -20, (IntPtr)ex);
    }
    /// 제목 막대를 어둡게(윈도우 10 1809+·11). 실패해도 그냥 둔다.
    public static void DarkTitle(IntPtr h)
    {
        try
        {
            int v = 1;
            if (DwmSetWindowAttribute(h, 20, ref v, 4) != 0) DwmSetWindowAttribute(h, 19, ref v, 4);
            // Windows 11에서는 시스템 테마가 밝아도 제목과 닫기 단추가 먹색 위에 보이게 한다.
            int bg = ColorTranslator.ToWin32(InkSolid), fg = ColorTranslator.ToWin32(Text);
            DwmSetWindowAttribute(h, 35 /*CAPTION_COLOR*/, ref bg, 4);
            DwmSetWindowAttribute(h, 36 /*TEXT_COLOR*/, ref fg, 4);
        }
        catch { }
    }
    /// 창 바탕을 끌어 옮긴다(사람이 누른 때만 부른다).
    public static void Drag(IntPtr h) { ReleaseCapture(); SendMessage(h, 0xA1 /*WM_NCLBUTTONDOWN*/, (IntPtr)2 /*HTCAPTION*/, IntPtr.Zero); }
}

/// 상자를 누른 것이 사람인지(맥 BoxClick). 확인 창과 같은 판정: injected·표식 클릭, 앱이 0.3초 안에 넣은 입력이면 앱의 것.
static class BoxClick
{
    /// App 이 키 감시·실행 줄과 잇는다. 잇기 전에는 모두 앱의 것으로 본다(닫히지 않음).
    public static Func<bool> FromApp = () => true;
    public static bool IsUser() => !FromApp();
}

/// 나타나고 사라질 때 짧게 흐려지기(0.15~0.2초). 화려한 움직임은 넣지 않는다.
class Fader
{
    public const int Ms = 170;
    readonly Action<double> apply;
    System.Windows.Forms.Timer t;
    double from, to; long start; Action done;
    public double Value { get; private set; } = 1;
    public Fader(Action<double> apply) { this.apply = apply; }
    public void Run(double a, double b, Action finished = null)
    {
        Stop();
        from = a; to = b; done = finished; start = Environment.TickCount64;
        Set(a);
        t = new System.Windows.Forms.Timer { Interval = 15 };
        t.Tick += (_, _) =>
        {
            double u = Math.Clamp((Environment.TickCount64 - start) / (double)Ms, 0, 1);
            u = 1 - (1 - u) * (1 - u);   // 처음 빠르고 끝 느리게
            Set(from + (to - from) * u);
            if (u >= 1) { var d = done; Stop(); d?.Invoke(); }
        };
        t.Start();
    }
    void Set(double v) { Value = v; try { apply(v); } catch { } }
    public void Stop() { t?.Stop(); t?.Dispose(); t = null; done = null; }
}

/// 그림 한 장으로 그리는 떠 있는 창(UpdateLayeredWindow). 모서리·그림자가 윈도우 10·11 모두 매끈하다.
/// clickThrough 면 클릭이 아래 창으로 간다. 아니면 투명하지 않은 점만 클릭을 받는다.
class LayerForm : FloatForm
{
    [DllImport("user32.dll")] static extern bool UpdateLayeredWindow(IntPtr h, IntPtr dst, IntPtr pos, IntPtr size, IntPtr src, IntPtr srcPos, int key, ref N.BLENDFUNCTION blend, int flags);
    Bitmap cur; Point pos;
    public byte Alpha = 255;
    public readonly Fader Fade;
    public Size PicSize => cur?.Size ?? Size.Empty;
    public LayerForm(bool clickThrough)
    {
        ClickThrough = clickThrough; FormBorderStyle = FormBorderStyle.None;
        Fade = new Fader(a => { Alpha = (byte)Math.Round(a * 255); PushAlpha(); });
    }
    protected override CreateParams CreateParams { get { var cp = base.CreateParams; cp.ExStyle |= Look.ExLayered; return cp; } }

    /// 그림과 자리(화면 물리 픽셀)를 바꾼다. 그림은 이 창이 갖는다.
    public void Set(Bitmap bmp, Point p)
    {
        _ = Handle;
        cur?.Dispose(); cur = bmp; pos = p;
        Push();
    }
    public void MoveTo(Point p) { pos = p; Push(); }
    void Push()
    {
        if (cur == null || !IsHandleCreated) return;
        IntPtr screenDc = N.GetDC(IntPtr.Zero), mem = N.CreateCompatibleDC(screenDc), hb = cur.GetHbitmap(Color.FromArgb(0)), old = N.SelectObject(mem, hb);
        try
        {
            var size = new N.SIZE { cx = cur.Width, cy = cur.Height };
            var src = new N.POINT(); var dst = new N.POINT { X = pos.X, Y = pos.Y };
            var blend = new N.BLENDFUNCTION { op = 0, flags = 0, alpha = Alpha, format = 1 };
            N.UpdateLayeredWindow(Handle, screenDc, ref dst, ref size, mem, ref src, 0, ref blend, 2 /*ULW_ALPHA*/);
        }
        finally { N.SelectObject(mem, old); N.DeleteObject(hb); N.DeleteDC(mem); N.ReleaseDC(IntPtr.Zero, screenDc); }
    }
    /// 그림은 그대로 두고 투명도만 바꾼다(흐려지기용, 큰 그림도 가볍다).
    void PushAlpha()
    {
        if (cur == null || !IsHandleCreated) return;
        var blend = new N.BLENDFUNCTION { op = 0, flags = 0, alpha = Alpha, format = 1 };
        if (!UpdateLayeredWindow(Handle, IntPtr.Zero, IntPtr.Zero, IntPtr.Zero, IntPtr.Zero, IntPtr.Zero, 0, ref blend, 2)) Push();
    }

    public void SetAlpha(double a) { Alpha = (byte)Math.Round(Math.Clamp(a, 0, 1) * 255); PushAlpha(); }
    /// 흐려지며 나타난다(이미 보이면 그대로).
    public void Appear()
    {
        bool was = Visible;
        double from = was ? Fade.Value : 0;
        if (was && from >= 1) { Fade.Stop(); Push(); return; }
        Alpha = (byte)Math.Round(from * 255); Push();
        if (!was) Show();
        Fade.Run(from, 1);   // 사라지던 중이면 그 자리에서 다시 밝아진다
    }
    /// 흐려지며 사라진다.
    public void Vanish()
    {
        if (!Visible) return;
        Fade.Run(Fade.Value, 0, () => { Hide(); Alpha = 255; });
    }
    public void HideNow() { Fade.Stop(); Hide(); Alpha = 255; }
    protected override void Dispose(bool disposing) { if (disposing) { Fade.Stop(); cur?.Dispose(); cur = null; } base.Dispose(disposing); }
}

/// 진짜 컨트롤(글 칸)을 얹는 창의 뒤판: 둥근 먹색 카드와 그림자만 그린다. 클릭은 통과한다.
/// 위 창은 카드 안쪽(모서리 둥글기를 피한 자리)에 놓여 모서리가 각지지 않는다.
class CardBack : LayerForm
{
    public CardBack() : base(true) { }
    public static float Margin(float k) => MathF.Ceiling(18 * k);
    /// 카드 둥글기 r 일 때 위 창을 넣을 안쪽 여백(모서리 곡선 밖으로 나가지 않게).
    public static int Inset(float rad) => (int)MathF.Ceiling(rad * 0.3f) + 1;
    /// card: 카드 자리(화면 물리 픽셀).
    public void Place(Rectangle card, float rad, float k)
    {
        float m = Margin(k);
        var bmp = new Bitmap(card.Width + (int)m * 2, card.Height + (int)m * 2, PixelFormat.Format32bppPArgb);
        using (var g = Graphics.FromImage(bmp)) { Look.Prep(g); g.Clear(Color.Transparent); Look.Card(g, new RectangleF(m, m, card.Width, card.Height), rad, k, shadow: true, solid: true); }
        Set(bmp, new Point(card.X - (int)m, card.Y - (int)m));
    }
}

/// 상태 띠·메뉴 아이콘. 선과 도형으로 새로 그린다(다른 앱 그림을 가져오지 않는다).
static class Glyphs
{
    public enum G { Mic, Dots, Arrow, Check, Warn, Stop, Screen, Link, Document, Copy }
    enum TrayMark { Seaweed, Listening, Thinking, Acting }

    public static G Of(HudKind k) => k switch
    {
        HudKind.Listening => G.Mic, HudKind.Thinking => G.Dots, HudKind.Acting => G.Arrow,
        HudKind.Done => G.Check, HudKind.Fail => G.Warn, _ => G.Stop,
    };
    public static Color ColorOf(HudKind k) => k switch
    {
        HudKind.Listening or HudKind.Fail => Look.Warning, HudKind.Thinking => Look.Notice,
        HudKind.Acting or HudKind.Done => Look.Mint, _ => Look.Secondary,
    };

    /// design/build.py의 24 단위 기호. 어두운 바탕 위에 선과 안쪽 무늬를 같은 밝기로 그린다.
    public static void Draw(Graphics g, G gl, RectangleF r, Color c)
    {
        float s = Math.Min(r.Width, r.Height) / 24;
        float x0 = r.X + r.Width / 2 - 12 * s, y0 = r.Y + r.Height / 2 - 12 * s;
        PointF P(float x, float y) => new(x0 + x * s, y0 + y * s);
        RectangleF R(float x, float y, float w, float h) => new(x0 + x * s, y0 + y * s, w * s, h * s);
        using var pen = new Pen(c, 2 * s) { StartCap = LineCap.Round, EndCap = LineCap.Round, LineJoin = LineJoin.Round };
        using var br = new SolidBrush(c);
        switch (gl)
        {
            case G.Mic:
                using (var cap = Look.Round(R(9, 2, 6, 13), 3 * s)) g.DrawPath(pen, cap);
                g.DrawArc(pen, R(5, 4, 14, 14), 0, 180);
                g.DrawLine(pen, P(12, 18), P(12, 22));
                g.DrawLine(pen, P(9, 22), P(15, 22));
                break;
            case G.Dots:
                g.DrawEllipse(pen, R(2, 2, 20, 20));
                foreach (var x in new[] { 6f, 10.5f, 15f }) g.FillEllipse(br, R(x, 10.5f, 3, 3));
                break;
            case G.Arrow:
                g.DrawPolygon(pen, new[] { P(4, 2), P(20, 11), P(13, 12), P(17, 20), P(13, 22), P(9, 14), P(4, 19) });
                break;
            case G.Check:
                g.DrawEllipse(pen, R(3, 3, 18, 18));
                g.DrawLines(pen, new[] { P(8, 12), P(11, 15), P(16, 9) });
                break;
            case G.Warn:
                g.DrawPolygon(pen, new[] { P(12, 2), P(22.5f, 21), P(1.5f, 21) });
                g.DrawLine(pen, P(12, 9), P(12, 13));
                g.FillEllipse(br, R(10.8f, 15.8f, 2.4f, 2.4f));
                break;
            case G.Stop:
                g.DrawEllipse(pen, R(2, 2, 20, 20));
                using (var sq = Look.Round(R(8, 8, 8, 8), s)) g.FillPath(br, sq);
                break;
            case G.Screen:
                using (var panel = Look.Round(R(2, 4, 20, 14), 3 * s)) g.DrawPath(pen, panel);
                g.DrawLine(pen, P(9, 21), P(15, 21));
                g.DrawLine(pen, P(12, 18), P(12, 21));
                g.DrawLines(pen, new[] { P(8, 12), P(12, 8), P(16, 12) });
                g.DrawLine(pen, P(12, 9), P(12, 15));
                break;
            case G.Link:
                g.DrawArc(pen, R(10.5f, 3.5f, 10, 10), 225, 180);
                g.DrawLine(pen, P(10, 7), P(12, 5));
                g.DrawLine(pen, P(19, 12), P(16, 15));
                g.DrawArc(pen, R(3.5f, 10.5f, 10, 10), 45, 180);
                g.DrawLine(pen, P(14, 17), P(12, 19));
                g.DrawLine(pen, P(5, 12), P(8, 9));
                g.DrawLine(pen, P(8, 16), P(16, 8));
                break;
            case G.Document:
                g.DrawPolygon(pen, new[] { P(5, 2), P(15, 2), P(20, 7), P(20, 22), P(5, 22) });
                g.DrawLines(pen, new[] { P(14, 2), P(14, 8), P(20, 8) });
                g.DrawLine(pen, P(9, 12), P(16, 12));
                g.DrawLine(pen, P(9, 16), P(14, 16));
                break;
            case G.Copy:
                using (var page = Look.Round(R(8, 8, 13, 13), 3 * s)) g.DrawPath(pen, page);
                g.DrawLines(pen, new[] { P(5, 16), P(3, 15), P(3, 4), P(4, 3), P(15, 3), P(16, 5) });
                break;
        }
    }

    // 앱이 이미 쓰는 WPF로 원본의 SVG 경로와 상대 좌표 그라데이션을 그대로 그린다.
    static Media.Color Rgb(string hex) => (Media.Color)Media.ColorConverter.ConvertFromString(hex);
    static Media.SolidColorBrush Brush(string hex) => new(Rgb(hex));
    static Bitmap Vector(int px, double units, Action<Media.DrawingContext> draw)
    {
        var visual = new Media.DrawingVisual();
        using (var dc = visual.RenderOpen())
        {
            dc.PushTransform(new Media.ScaleTransform(px / units, px / units));
            draw(dc);
            dc.Pop();
        }
        var src = new Media.Imaging.RenderTargetBitmap(px, px, 96, 96, Media.PixelFormats.Pbgra32);
        src.Render(visual);
        var bmp = new Bitmap(px, px, PixelFormat.Format32bppPArgb);
        var bits = bmp.LockBits(new Rectangle(0, 0, px, px), ImageLockMode.WriteOnly, bmp.PixelFormat);
        try { src.CopyPixels(Wpf.Int32Rect.Empty, bits.Scan0, bits.Stride * px, bits.Stride); }
        finally { bmp.UnlockBits(bits); }
        return bmp;
    }

    /// design/icon_B_16.svg(32px 이하)와 design/icon_B.svg.
    public static Bitmap AppBitmap(int px) => Vector(px, px <= 32 ? 16 : 1024, dc =>
    {
        if (px <= 32)
        {
            dc.DrawRoundedRectangle(Brush("#fff4d8"), null, new Wpf.Rect(1.5, 1.5, 13, 13), 3, 3);
            dc.DrawGeometry(Brush("#00644d"), null, Media.Geometry.Parse("M8 13C3 12 5 8 3 6Q6 6 6 9L8 13C8 10 4 4 10 3C7 7 11 9 8 13C11 10 9 7 13 6C11 9 13 12 8 13Z"));
            return;
        }
        var sand = new Media.RadialGradientBrush
        {
            Center = new Wpf.Point(.35, .22), GradientOrigin = new Wpf.Point(.35, .22), RadiusX = .89, RadiusY = .89,
            GradientStops = { new Media.GradientStop(Rgb("#fffef4"), 0), new Media.GradientStop(Rgb("#f8f2d9"), .65), new Media.GradientStop(Rgb("#e9dfb9"), 1) },
        };
        var leaf = new Media.LinearGradientBrush(Rgb("#1fa784"), Rgb("#005244"), new Wpf.Point(.3, 0), new Wpf.Point(.7, 1));
        dc.DrawRoundedRectangle(sand, null, new Wpf.Rect(100, 100, 824, 824), 186, 186);
        var edge = Brush("#785c24"); edge.Opacity = .14;
        dc.DrawRoundedRectangle(null, new Media.Pen(edge, 6), new Wpf.Rect(103, 103, 818, 818), 183, 183);
        dc.DrawGeometry(Brush("#48aa72"), null, Media.Geometry.Parse("M499 789C368 764 265 693 282 554C291 487 286 445 244 383C234 368 248 351 268 355C358 369 414 447 401 551C390 641 413 710 499 789Z"));
        dc.DrawGeometry(Brush("#077468"), null, Media.Geometry.Parse("M501 790C568 731 601 686 608 601C617 481 656 425 767 403C790 399 798 419 784 435C739 488 742 541 730 607C714 705 633 778 501 790Z"));
        dc.DrawGeometry(leaf, null, Media.Geometry.Parse("M501 790C559 732 603 639 560 518C521 407 540 319 616 244C634 226 617 205 594 210C451 242 390 381 433 520C466 620 431 683 501 790Z"));
        dc.DrawGeometry(Brush("#004d45"), null, Media.Geometry.Parse("M501 790C465 724 490 669 475 585C520 657 515 708 501 790Z"));
    });

    /// design/menu_B.svg와 design/build.py의 B. 작업 표시줄 테마와 무관하게 한 색 그림 뒤에 먹색 판과 밝은 테두리를 둔다.
    public static Bitmap TrayBitmap(string state, int px) => Vector(px, 18, dc =>
    {
        var mark = state switch { "listening" => TrayMark.Listening, "thinking" => TrayMark.Thinking, "acting" => TrayMark.Acting, _ => TrayMark.Seaweed };
        var path = mark switch
        {
            TrayMark.Listening => "M2 6Q5 7 5 13Q2 12 2 6M16 6Q13 7 13 13Q16 12 16 6M6 4C6 0 12 0 12 4V9C12 13 6 13 6 9ZM7 13H11L9 17Z",
            TrayMark.Thinking => "M9 17Q3 16 2 8Q6 9 9 17M9 17Q15 16 16 8Q12 9 9 17M9 15Q6 9 9 7Q12 9 9 15",
            TrayMark.Acting => "M1 7Q6 7 8 17Q2 15 1 7M11 17Q13 10 17 10Q16 16 11 17M6 1L16 7L11 8L9 12Z",
            _ => "M8.9 17C1 15 4.5 10 .8 5Q6 5 6.2 10Q6.2 14 8.9 17ZM8.9 17C9.6 12 2 3 12 .8C6.8 7 14.5 10 8.9 17ZM8.9 17C13 13 10.5 6 17.4 5.2C14.3 10 17 15 8.9 17Z",
        };
        dc.DrawRoundedRectangle(Brush("#12181c"), new Media.Pen(Brush("#bcc9ce"), 1), new Wpf.Rect(.5, .5, 17, 17), 4, 4);
        dc.PushTransform(new Media.ScaleTransform(.82, .82, 9, 9));
        var ink = Brush("#a8f8e6");
        dc.DrawGeometry(ink, null, Media.Geometry.Parse("F1 " + path));
        if (mark == TrayMark.Thinking)
            foreach (int x in new[] { 5, 9, 13 }) dc.DrawEllipse(ink, null, new Wpf.Point(x, 4), 1.3, 1.3);
        dc.Pop();
    });

    [DllImport("user32.dll")] static extern bool DestroyIcon(IntPtr h);
    static Icon ToIcon(Bitmap bmp)
    {
        var h = bmp.GetHicon();
        try { return (Icon)Icon.FromHandle(h).Clone(); }
        finally { DestroyIcon(h); }
    }
    static readonly Lazy<Icon> windowIcon = new(() => { using var bmp = AppBitmap(32); return ToIcon(bmp); });
    public static Icon WindowIcon => windowIcon.Value;
    static readonly Dictionary<(string, int), Icon> trayCache = new();
    /// 작업 표시줄 아이콘(크기는 지금 모니터 배율에 맞춘 작은 아이콘 크기).
    public static Icon Tray(string state)
    {
        int px = SystemInformation.SmallIconSize.Width;
        try { px = Math.Max(16, (int)Math.Round(16 * Look.Dpi(Screen.PrimaryScreen.Bounds.Location + new Size(1, 1)))); } catch { }
        string st = state is "listening" or "thinking" or "acting" ? state : "idle";
        if (trayCache.TryGetValue((st, px), out var ic)) return ic;
        using var bmp = TrayBitmap(st, px);
        ic = ToIcon(bmp);
        trayCache[(st, px)] = ic;
        return ic;
    }

    /// 앱·설치 파일 아이콘(.ico, 16~256 PNG 여러 장). tools/make_ico.py와 같은 크기 순서.
    public static void WriteIco(string path)
    {
        int[] sizes = { 16, 24, 32, 48, 64, 128, 256 };
        var pngs = sizes.Select(px => { using var b = AppBitmap(px); using var ms = new MemoryStream(); b.Save(ms, ImageFormat.Png); return ms.ToArray(); }).ToList();
        using var f = new BinaryWriter(File.Create(path));
        f.Write((short)0); f.Write((short)1); f.Write((short)sizes.Length);
        int off = 6 + 16 * sizes.Length;
        for (int i = 0; i < sizes.Length; i++)
        {
            f.Write((byte)(sizes[i] >= 256 ? 0 : sizes[i])); f.Write((byte)(sizes[i] >= 256 ? 0 : sizes[i]));
            f.Write((byte)0); f.Write((byte)0); f.Write((short)1); f.Write((short)32);
            f.Write(pngs[i].Length); f.Write(off); off += pngs[i].Length;
        }
        foreach (var p in pngs) f.Write(p);
    }
}

/// 아이콘 메뉴: 먹색 바탕, 넉넉한 줄 높이, 민트 표시. 항목 이름과 순서는 바꾸지 않는다.
class DarkMenu : ToolStripProfessionalRenderer
{
    public static readonly Color Hover = Color.FromArgb(0x24, 0x2C, 0x31), Sep = Color.FromArgb(0x2A, 0x31, 0x36), Border = Color.FromArgb(0x33, 0x3A, 0x3F);
    public DarkMenu() : base(new Colors()) { RoundedEdges = false; }

    public static void Apply(ToolStripDropDown m, float k)
    {
        m.Renderer = new DarkMenu();
        m.BackColor = Look.InkSolid; m.ForeColor = Look.Text;
        m.Font = Look.Font(14.5f * k, Wt.R);
        m.Padding = new Padding(0, (int)(6 * k), 0, (int)(6 * k));
        foreach (ToolStripItem it in m.Items) Item(it, k);
    }
    static void Item(ToolStripItem it, float k)
    {
        it.ForeColor = Look.Text;
        if (it is ToolStripSeparator) return;
        it.Padding = new Padding((int)(4 * k), (int)(6 * k), (int)(10 * k), (int)(6 * k));
        if (it is ToolStripMenuItem mi && mi.HasDropDownItems)
        {
            var dd = mi.DropDown;
            dd.Renderer = new DarkMenu(); dd.BackColor = Look.InkSolid; dd.ForeColor = Look.Text; dd.Font = Look.Font(14.5f * k, Wt.R);
            dd.Padding = new Padding(0, (int)(6 * k), 0, (int)(6 * k));
            foreach (ToolStripItem c in mi.DropDownItems) Item(c, k);
        }
    }

    protected override void OnRenderToolStripBackground(ToolStripRenderEventArgs e) { using var b = new SolidBrush(Look.InkSolid); e.Graphics.FillRectangle(b, e.AffectedBounds); }
    protected override void OnRenderToolStripBorder(ToolStripRenderEventArgs e) { using var p = new Pen(Border); var r = e.AffectedBounds; e.Graphics.DrawRectangle(p, r.X, r.Y, r.Width - 1, r.Height - 1); }
    protected override void OnRenderImageMargin(ToolStripRenderEventArgs e) { using var b = new SolidBrush(Look.InkSolid); e.Graphics.FillRectangle(b, e.AffectedBounds); }
    protected override void OnRenderMenuItemBackground(ToolStripItemRenderEventArgs e)
    {
        var g = e.Graphics; var r = new Rectangle(Point.Empty, e.Item.Size);
        using (var b = new SolidBrush(Look.InkSolid)) g.FillRectangle(b, r);
        if (e.Item.Selected && e.Item.Enabled)
        {
            Look.Prep(g);
            float h = r.Height;
            using var p = Look.Round(new RectangleF(4, 1, r.Width - 8, h - 2), Math.Min(8, h / 3));
            using var b = new SolidBrush(Hover); g.FillPath(b, p);
        }
    }
    protected override void OnRenderItemText(ToolStripItemTextRenderEventArgs e)
    {
        e.TextColor = e.Item.Enabled ? Look.Text : Look.DimSolid;
        e.Graphics.TextRenderingHint = TextRenderingHint.AntiAliasGridFit;
        base.OnRenderItemText(e);
    }
    protected override void OnRenderItemCheck(ToolStripItemImageRenderEventArgs e)
    {
        var g = e.Graphics; Look.Prep(g);
        var r = e.ImageRectangle; float s = Math.Min(r.Width, r.Height);
        float x = r.X + (r.Width - s) / 2, y = r.Y + (r.Height - s) / 2;
        using var pen = new Pen(Look.Mint, Math.Max(1.6f, s * 0.13f)) { StartCap = LineCap.Round, EndCap = LineCap.Round, LineJoin = LineJoin.Round };
        g.DrawLines(pen, new[] { new PointF(x + s * 0.18f, y + s * 0.52f), new PointF(x + s * 0.42f, y + s * 0.74f), new PointF(x + s * 0.84f, y + s * 0.28f) });
    }
    protected override void OnRenderSeparator(ToolStripSeparatorRenderEventArgs e)
    {
        var r = new Rectangle(Point.Empty, e.Item.Size);
        using (var b = new SolidBrush(Look.InkSolid)) e.Graphics.FillRectangle(b, r);
        using var p = new Pen(Sep); int y = r.Height / 2; e.Graphics.DrawLine(p, 10, y, r.Width - 10, y);
    }
    protected override void OnRenderArrow(ToolStripArrowRenderEventArgs e) { e.ArrowColor = Look.DimSolid; base.OnRenderArrow(e); }

    class Colors : ProfessionalColorTable
    {
        public override Color MenuBorder => Border;
        public override Color ToolStripDropDownBackground => Look.InkSolid;
        public override Color ImageMarginGradientBegin => Look.InkSolid;
        public override Color ImageMarginGradientMiddle => Look.InkSolid;
        public override Color ImageMarginGradientEnd => Look.InkSolid;
        public override Color MenuItemSelected => Hover;
        public override Color MenuItemBorder => Hover;
        public override Color SeparatorDark => Sep;
        public override Color SeparatorLight => Sep;
    }
}
