using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.Drawing.Text;
using System.Runtime.InteropServices;
using System.Text.Json.Nodes;
using System.Windows.Forms;

namespace OsdWin;

/// 초점을 뺏지 않고 늘 위에 뜨는 창. 화면 잡기에서 빠진다.
class FloatForm : Form
{
    protected bool ClickThrough;
    /// 화면 잡기 제외를 걸었는지(시험용).
    public bool Excluded { get; private set; }
    protected override bool ShowWithoutActivation => true;
    protected override CreateParams CreateParams
    {
        get
        {
            var cp = base.CreateParams;
            cp.ExStyle |= Look.ExNoActivate | Look.ExToolWindow | Look.ExTopmost;
            if (ClickThrough) cp.ExStyle |= Look.ExTransparent | Look.ExLayered;
            return cp;
        }
    }
    /// 시험용: 창을 만들 때 쓰는 확장 꼴.
    public int ExStyleFlags => CreateParams.ExStyle;
    protected override void OnHandleCreated(EventArgs e) { base.OnHandleCreated(e); N.ExcludeFromCapture(Handle); Excluded = true; }
    public FloatForm() { ShowInTaskbar = false; TopMost = true; StartPosition = FormStartPosition.Manual; }
    /// 클릭 통과를 바꾼다(만든 뒤에도).
    public void SetThrough(bool on) { ClickThrough = on; if (IsHandleCreated) Look.SetClickThrough(Handle, on); }
}

/// 진짜 컨트롤(글 칸)을 얹는 둥근 카드 창: 뒤판(CardBack)이 둥근 모서리·그림자를 그리고, 이 창은 카드 안쪽에 놓인다.
/// 흐려지기는 겹침 창 투명도로 한다. 화면 잡기에서 빠진다.
class CardForm : Form
{
    [DllImport("user32.dll")] static extern bool SetLayeredWindowAttributes(IntPtr h, int key, byte alpha, int flags);
    public readonly CardBack Back = new();
    public float K = 1;
    protected float Rad = 14;
    protected int Ins = 6;
    bool through;
    byte alpha = 255;
    public readonly Fader Fade;
    public bool Excluded { get; private set; }

    public CardForm()
    {
        FormBorderStyle = FormBorderStyle.None; ShowInTaskbar = false; TopMost = true; StartPosition = FormStartPosition.Manual;
        BackColor = Look.InkSolid; DoubleBuffered = true;
        Fade = new Fader(a => SetAlpha(a));
        Owner = Back;   // 이 창이 늘 뒤판 위에 온다
    }
    protected override CreateParams CreateParams
    {
        get
        {
            var cp = base.CreateParams;
            cp.ExStyle |= Look.ExLayered | Look.ExToolWindow;
            if (through) cp.ExStyle |= Look.ExTransparent;
            return cp;
        }
    }
    public int ExStyleFlags => CreateParams.ExStyle;
    protected override void OnHandleCreated(EventArgs e)
    {
        base.OnHandleCreated(e);
        SetLayeredWindowAttributes(Handle, 0, alpha, 2 /*LWA_ALPHA*/);
        N.ExcludeFromCapture(Handle); Excluded = true;
    }
    void SetAlpha(double a)
    {
        alpha = (byte)Math.Round(Math.Clamp(a, 0, 1) * 255);
        if (IsHandleCreated) SetLayeredWindowAttributes(Handle, 0, alpha, 2);
        Back.SetAlpha(a);
    }
    public bool Through { get => through; set { through = value; if (IsHandleCreated) Look.SetClickThrough(Handle, value); } }

    /// card: 카드 자리(화면 물리 픽셀).
    public void PlaceCard(Rectangle card)
    {
        Ins = CardBack.Inset(Rad);
        Back.Place(card, Rad, K);
        Bounds = new Rectangle(card.X + Ins, card.Y + Ins, card.Width - 2 * Ins, card.Height - 2 * Ins);
    }
    public Rectangle Card => new(Left - Ins, Top - Ins, Width + 2 * Ins, Height + 2 * Ins);
    /// 이 창 좌표계에서 카드 사각형.
    protected RectangleF CardLocal => new(-Ins, -Ins, Width + 2 * Ins, Height + 2 * Ins);
    protected override void OnLocationChanged(EventArgs e)
    {
        base.OnLocationChanged(e);
        int m = (int)CardBack.Margin(K);
        if (Back.PicSize != Size.Empty) Back.MoveTo(new Point(Left - Ins - m, Top - Ins - m));
    }
    protected override void OnVisibleChanged(EventArgs e)
    {
        base.OnVisibleChanged(e);
        if (Visible) { if (!Back.Visible) Back.Show(); }
        else Back.HideNow();
    }
    /// 흐려지며 나타난다.
    public void Appear()
    {
        bool was = Visible;
        if (!was) SetAlpha(0);
        if (!Back.Visible) Back.Show();
        if (!was) Show();
        Fade.Run(was ? Fade.Value : 0, 1);
    }
    public void Vanish(Action done = null)
    {
        if (!Visible) { done?.Invoke(); return; }
        Fade.Run(Fade.Value, 0, () => { Hide(); SetAlpha(1); done?.Invoke(); });
    }
    public void HideNow() { Fade.Stop(); Hide(); SetAlpha(1); }
}

/// 확인 창의 단추(그림 단추). 사람의 마우스 클릭만 받는다: 앱이 만든 클릭(표식·injected·마지막으로 넣은 입력 0.3초 안)은 받지 않는다.
/// 키보드로 누를 길이 없다(확인 창은 초점을 갖지 않고, 키는 모두 먹는다).
class GuardedButton
{
    public Func<bool> FromApp = () => true;
    public int Rejected;
    public Action Action;
    public readonly string Name;
    public GuardedButton(string name) { Name = name; }
    /// 마우스로 눌렸을 때. 받았으면 true.
    public bool Press()
    {
        if (FromApp()) { Rejected++; Log.W("확인 창: 앱이 만든 클릭을 막음"); return false; }
        Action?.Invoke(); return true;
    }
}

class ConfirmPanel
{
    public Action<JsonNode, bool> Reply;
    public Func<double> LastSyntheticPost = () => 0;
    public KeyWatcher Watcher;
    public bool Headless;
    public const double DefaultWait = 30, Slack = 2;
    readonly object F = new();
    bool open;
    JsonNode currentID;
    System.Windows.Forms.Timer auto;
    ConfirmForm panel;
    public bool IsOpen { get { lock (F) return open; } }

    /// 사람의 클릭인가: 마지막 누름이 injected·표식이면, 또는 앱이 0.3초 안에 입력을 넣었으면 앱의 것으로 본다.
    public static bool IsFromApp(bool lastDownInjected, double lastPost, double t) => lastDownInjected || t - lastPost < 0.3;
    bool FromApp() => IsFromApp(Watcher?.LastDownInjected ?? true, LastSyntheticPost(), Clock.Now());

    public void Show(JsonNode id, string text, double? wait)
    {
        Close(null);
        currentID = id?.DeepClone();
        lock (F) open = true;
        string myId = id?.ToJsonString();
        auto = new System.Windows.Forms.Timer { Interval = (int)(((wait ?? DefaultWait) + Slack) * 1000) };
        auto.Tick += (_, _) => { if (currentID?.ToJsonString() == myId) { Log.W("확인 창: 답이 없어 닫음"); Close(null); } };
        auto.Start();
        if (Headless) return;
        var scr = Look.CursorScreen();
        var f = new ConfirmForm(text, Look.K(scr.Bounds), FromApp);
        f.Allow.Action = () => Close(true);
        f.Deny.Action = () => Close(false);
        f.XButton.Action = () => Close(false);   // X 는 「하지 않기」와 같다
        var wa = scr.WorkingArea;
        var sz = f.PicSize;
        f.Place(new Point(wa.X + (wa.Width - sz.Width) / 2, wa.Y + wa.Height / 2 - sz.Height + (int)f.M));
        panel = f;
        f.Appear();
        System.Media.SystemSounds.Beep.Play();
    }

    /// answer=null 이면 답 없이 닫는다.
    public void Close(bool? answer)
    {
        if (answer is bool a && currentID != null) Reply?.Invoke(currentID, a);
        auto?.Stop(); auto?.Dispose(); auto = null;
        var p = panel; panel = null;
        if (p != null) p.Fade.Run(p.Fade.Value, 0, () => { p.Close(); p.Dispose(); });
        currentID = null;
        lock (F) open = false;
    }
    public void Close(JsonNode id)
    {
        if (currentID == null) return;
        if (id == null || id.ToJsonString() == currentID.ToJsonString()) Close((bool?)null);
    }
    public void Cancel() { if (currentID != null) Close(false); }
}

/// 확인 창 화면: 카드 한 장을 그림으로 그린 겹침 창. 초점을 갖지 않고, 키는 모두 먹는다(키로 답하지 않음).
/// 단추 셋(보내기/허용·하지 않기·X)은 GuardedButton: 같은 단추 위에서 눌렀다 뗀 사람의 클릭만 받는다.
class ConfirmForm : LayerForm
{
    public readonly ConfirmLayout L;
    public readonly GuardedButton Allow = new("allow"), Deny = new("deny"), XButton = new("x");
    public readonly float M;
    string down;
    public ConfirmForm(string text, float k, Func<bool> fromApp) : base(false)
    {
        KeyPreview = true;
        L = ConfirmLayout.Make(text, k);
        M = CardBack.Margin(k);
        foreach (var b in new[] { Allow, Deny, XButton }) b.FromApp = fromApp;
        Text = "해조 확인";
    }
    public new Size PicSize => new((int)(L.W + M * 2), (int)(L.H + M * 2));
    public void Place(Point topLeftOfPicture)
    {
        var bmp = new Bitmap(PicSize.Width, PicSize.Height, PixelFormat.Format32bppPArgb);
        using (var g = Graphics.FromImage(bmp)) { Look.Prep(g); g.Clear(Color.Transparent); L.Paint(g, new PointF(M, M)); }
        Set(bmp, topLeftOfPicture);
    }
    PointF Local(Point p) => new(p.X - M, p.Y - M);
    protected override void OnMouseDown(MouseEventArgs e)
    {
        down = L.Hit(Local(e.Location));
        if (down == null && e.Button == MouseButtons.Left) Look.Drag(Handle);   // 바탕을 끌어 옮긴다
        base.OnMouseDown(e);
    }
    protected override void OnMouseUp(MouseEventArgs e)
    {
        var up = L.Hit(Local(e.Location));
        if (e.Button == MouseButtons.Left && up != null && up == down) Button(up).Press();
        down = null;
        base.OnMouseUp(e);
    }
    public GuardedButton Button(string id) => id == "allow" ? Allow : id == "deny" ? Deny : XButton;
    /// 키로는 답하지 않는다.
    protected override bool ProcessCmdKey(ref Message m, Keys k) => true;
    protected override bool ProcessDialogKey(Keys k) => true;
    public bool EatsKey(Keys k) { var m = new Message(); return ProcessCmdKey(ref m, k) && ProcessDialogKey(k); }
}

/// 상태 띠(맥 StatusHUD): 커서가 있는 화면 위 가운데 둥근 알약. 클릭이 통과하고, 키 초점을 갖지 않는다.
class StatusHUD
{
    public bool Disabled;
    LayerForm win;
    System.Windows.Forms.Timer hideT;
    public bool Timed => hideT != null;
    public bool Visible { get; private set; }
    public (string text, HudKind kind)? LastShown;
    public LayerForm Window => win;

    public void Show(string text, HudKind kind = HudKind.Thinking, double? seconds = null)
    {
        hideT?.Stop(); hideT?.Dispose(); hideT = null;
        LastShown = (text, kind); Visible = true;
        if (seconds is double s)
        {
            hideT = new System.Windows.Forms.Timer { Interval = (int)(s * 1000) };
            hideT.Tick += (_, _) => Hide();
            hideT.Start();
        }
        if (Disabled) return;
        var scr = Look.CursorScreen();
        float k = Look.K(scr.Bounds);
        var wa = scr.WorkingArea;
        var bmp = Render(text, kind, k, out float m, wa.Width);
        int w = bmp.Width - (int)(m * 2);
        win ??= new LayerForm(true);
        win.Set(bmp, new Point(wa.X + (wa.Width - w) / 2 - (int)m, wa.Y + (int)(8 * k) - (int)m));
        win.Appear();
    }

    /// 띠 그림(그림자 여백 m 포함). 폭은 글 길이에 맞추되 화면 폭 상한(최대 글 560).
    public static Bitmap Render(string text, HudKind kind, float k, out float m, float maxWidth = float.MaxValue)
    {
        m = MathF.Round(16 * k);
        var sz = HudPaint.Size(text, kind, k);
        sz.Width = Math.Min(sz.Width, maxWidth);
        var bmp = new Bitmap((int)(sz.Width + m * 2), (int)(sz.Height + m * 2), PixelFormat.Format32bppPArgb);
        using var g = Graphics.FromImage(bmp);
        Look.Prep(g); g.Clear(Color.Transparent);
        var r = new RectangleF(m, m, sz.Width, sz.Height);
        Look.Shadow(g, r, r.Height / 2, k, blur: 14, dy: 3, alpha: 0.26f);
        HudPaint.Paint(g, r, text, kind, k);
        return bmp;
    }

    public void Hide() { hideT?.Stop(); hideT?.Dispose(); hideT = null; Visible = false; win?.Vanish(); }
}

/// 긴 답을 보여 주는 떠 있는 창(맥 ResultWindow): 테두리 없는 둥근 먹색 카드, 제목·닫기·복사·Esc 닫기.
/// 글자를 골라 복사할 수 있다. 저절로 사라지지 않는다. 끌어 옮길 수 있다. 앞 창의 초점을 뺏지 않는다.
/// 휠·터치패드·막대 끌기·막대 빈 곳·위아래·PageUp/Down·Home/End 로 스크롤된다.
/// 작업 중(Working)에도 스크롤·X 가 된다. 다만 앱이 누를 자리가 이 창 위면(Covers) 그 작업이 끝날 때까지 클릭을 통과시킨다(Yield).
/// 타이핑 칸과 겹치면 위로 비키거나 높이를 줄이고(Avoid), 칸이 닫히면 돌아온다(Unavoid).
class ResultWindow
{
    public bool Headless;
    public (string text, bool ok)? LastShown;
    ResultForm form;
    bool interactive = true, working, yielded;
    Rectangle? home;   // 비키기 전 자리
    public ResultForm Form => form;
    /// 옛 이름: false 면 바로 비킨다(클릭 통과), true 면 작업이 끝난 것으로 본다.
    public bool Interactive { get => interactive; set { interactive = value; if (value) { working = false; yielded = false; } else yielded = true; Apply(); } }
    /// 작업 중인지. 작업 중에도 창은 눌린다(앱 클릭이 이 창 위로 갈 때만 Yield).
    public bool Working { get => working; set { working = value; if (!value) { yielded = false; interactive = true; } Apply(); } }
    public bool Yielded => yielded;

    public void Show(string text, bool ok)
    {
        LastShown = (text, ok);
        if (Headless) return;
        var scr = Look.CursorScreen();
        float k = Look.K(scr.Bounds);
        if (form == null || form.IsDisposed || Math.Abs(form.K - k) > 0.001f) { form?.Back.Dispose(); form?.Dispose(); form = new ResultForm(k) { OnClose = Close }; }
        form.Set(text, ok);
        var sz = ResultPaint.Default(k);
        var wa = scr.WorkingArea;
        home = null;
        form.PlaceCard(new Rectangle((int)(wa.Right - sz.Width - 16 * k), (int)(wa.Top + 16 * k), (int)sz.Width, (int)sz.Height));
        yielded = false;
        Apply();
        form.Appear();
    }
    void Apply() { if (form != null && !form.IsDisposed) form.SetActive(!yielded); }
    public bool IsOpen => form != null && !form.IsDisposed && form.Visible;
    public void Close() { if (IsOpen) { Log.W("결과 창: 닫음"); form.Vanish(); } }

    /// 화면 점 p 가 이 창(카드) 위인지. 아무 스레드에서나 부른다(자리만 읽는다).
    public bool Covers(PointF p) { var f = form; try { return f != null && !f.IsDisposed && f.Visible && !yielded && f.Card.Contains(Point.Round(p)); } catch { return false; } }
    /// 앱이 누를 자리가 이 창 위다: 이 작업이 끝날 때까지 클릭을 통과시킨다.
    public void Yield() { if (yielded) return; yielded = true; Log.W("결과 창: 앱이 누를 자리라 작업이 끝날 때까지 클릭 통과"); Apply(); }

    /// 타이핑 칸(ask 카드)과 겹치지 않게 결과 창 카드 자리를 정한다(순수 함수, 시험이 그대로 부른다).
    /// 먼저 위로 옮긴다. 그래도 겹치면 높이를 줄인다(최소 minH). 겹치지 않으면 그대로.
    public static Rectangle AvoidRect(Rectangle res, Rectangle ask, Rectangle wa, int gap, int minH)
    {
        if (!res.IntersectsWith(Rectangle.Inflate(ask, 0, gap))) return res;
        int limit = ask.Top - gap;                 // 결과 창 아래끝이 넘지 말아야 할 줄
        var r = res;
        r.Y = Math.Max(wa.Top + gap, Math.Min(r.Y, limit - r.Height));
        if (r.Bottom > limit) r.Height = Math.Max(minH, limit - r.Y);
        // 그래도 겹치면(화면이 아주 작음) 좌우로라도 비킨다
        if (r.Bottom > limit && r.IntersectsWith(ask))
            r.X = ask.Left - r.Width - gap >= wa.Left ? ask.Left - r.Width - gap : Math.Min(wa.Right - r.Width, ask.Right + gap);
        return r;
    }
    public void Avoid(Rectangle ask)
    {
        if (!IsOpen) return;
        var cur = form.Card;
        var basis = home ?? cur;
        var wa = Screen.FromHandle(form.Handle).WorkingArea;
        var r = AvoidRect(basis, ask, wa, (int)(12 * form.K), (int)(ResultPaint.MinHeight(form.K)));
        if (r == cur) return;
        home ??= cur;
        if (r == basis) { home = null; }
        form.PlaceCard(r);
        Log.W($"결과 창: 타이핑 칸을 피해 옮김 {r.Width}x{r.Height}");
    }
    public void Unavoid()
    {
        if (home is not Rectangle h) return;
        home = null;
        if (form != null && !form.IsDisposed) form.PlaceCard(h);
    }
}

/// 휠을 스스로 처리하는 글 칸(스크롤 막대를 숨겨도 휠이 먹게). 휠은 OnWheel 로 넘긴다.
class WheelRichText : RichTextBox
{
    public Action<int> OnWheel;
    protected override void WndProc(ref Message m)
    {
        if (m.Msg == 0x020A && OnWheel != null) { OnWheel((short)((long)m.WParam >> 16)); m.Result = IntPtr.Zero; return; }   // WM_MOUSEWHEEL
        base.WndProc(ref m);
    }
}

class ResultForm : CardForm
{
    readonly WheelRichText tb;
    bool ok = true, active = true, copied;
    string down;
    public Action OnClose;
    public int Ignored;
    public string ShownText => tb.Text;
    public bool Active => active;

    public ResultForm(float k)
    {
        K = k; Rad = ResultPaint.Radius(k); Ins = CardBack.Inset(Rad);
        KeyPreview = true;
        tb = new WheelRichText
        {
            BorderStyle = BorderStyle.None, ReadOnly = true, BackColor = Look.InkSolid, ForeColor = Look.Text, ScrollBars = RichTextBoxScrollBars.None,
            Font = ResultPaint.TextFont(k), DetectUrls = false, TabStop = false, HideSelection = true, WordWrap = true,
        };
        tb.VScroll += (_, _) => Invalidate(BarArea());
        tb.OnWheel = Wheel;
        tb.KeyDown += (_, e) =>
        {
            if (e.KeyCode == Keys.Escape) { e.SuppressKeyPress = true; OnClose?.Invoke(); return; }
            if (!e.Shift && ScrollKey(e.KeyCode)) { e.Handled = true; e.SuppressKeyPress = true; }
        };
        Controls.Add(tb);
        Text = "해조 결과";
    }
    protected override bool ShowWithoutActivation => true;

    public void Set(string text, bool ok)
    {
        this.ok = ok; copied = false;
        tb.Text = (text ?? "").Replace("\r\n", "\n");
        // 복사할 원문은 그대로 둔다. 첫 문단과 목록 사이의 빈 줄은 16px 여백에 포함한다.
        var body = ResultPaint.TextFont(K);
        int pitch = (int)Math.Round(20 * ResultPaint.Pitch(K) / Look.LineH(body));
        int Twips(float px) => (int)Math.Round(px * 1440 / (96 * Look.Dpi(Location)));
        tb.SelectAll();
        tb.SelectionFont = body;
        LineSpacing(tb, pitch, Twips(ResultPaint.ParaGap(K)));
        var content = tb.Text;
        int end = content.IndexOf('\n');
        if (end > 0)
        {
            bool blank = end + 1 < content.Length && content[end + 1] == '\n';
            int gap = Twips(ResultPaint.LeadGap(K));
            tb.Select(0, end);
            tb.SelectionFont = ResultPaint.LeadFont(K);
            LineSpacing(tb, pitch, blank ? 0 : gap);
            if (blank)
            {
                tb.Select(end + 1, 0);
                LineSpacing(tb, gap, 0, exact: true);
            }
        }
        tb.SelectionStart = 0; tb.SelectionLength = 0; tb.ScrollToCaret();
        Invalidate();
    }

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Auto)]
    struct PARAFORMAT2
    {
        public int cbSize; public uint dwMask; public short wNumbering, wReserved; public int dxStartIndent, dxRightIndent, dxOffset; public short wAlignment, cTabCount;
        [MarshalAs(UnmanagedType.ByValArray, SizeConst = 32)] public int[] rgxTabs;
        public int dySpaceBefore, dySpaceAfter, dyLineSpacing; public short sStyle; public byte bLineSpacingRule, bOutlineLevel; public short wShadingWeight, wShadingStyle, wNumberingStart, wNumberingStyle, wNumberingTab, wBorderSpace, wBorderWidth, wBorders;
    }
    [DllImport("user32.dll")] static extern IntPtr SendMessage(IntPtr h, int msg, IntPtr w, ref PARAFORMAT2 l);
    static void LineSpacing(RichTextBox rb, int spacing, int afterTwips, bool exact = false)
    {
        var pf = new PARAFORMAT2 { cbSize = Marshal.SizeOf<PARAFORMAT2>(), dwMask = 0x100 | 0x80 /*LINESPACING|SPACEAFTER*/, bLineSpacingRule = (byte)(exact ? 4 : 5), dyLineSpacing = Math.Max(20, spacing), dySpaceAfter = afterTwips, rgxTabs = new int[32] };
        SendMessage(rb.Handle, 0x400 + 71 /*EM_SETPARAFORMAT*/, IntPtr.Zero, ref pf);
    }

    // ── 스크롤(글 칸 막대는 숨기고 직접 굴린다) ──
    [DllImport("user32.dll")] static extern IntPtr SendMessage(IntPtr h, int msg, IntPtr w, ref Point l);
    static int ScrollPos(RichTextBox rb) { var p = new Point(); SendMessage(rb.Handle, 0x400 + 221 /*EM_GETSCROLLPOS*/, IntPtr.Zero, ref p); return p.Y; }
    float wheelRest;
    /// 지금 위치·글 전체 높이·보이는 높이(픽셀).
    public (int pos, float total, float vis) Metrics()
    {
        int sp = ScrollPos(tb);
        float total = tb.TextLength == 0 ? 0 : tb.GetPositionFromCharIndex(tb.TextLength - 1).Y + sp + Look.LineH(ResultPaint.TextFont(K)) * 1.6f;
        return (sp, total, tb.ClientSize.Height);
    }
    public int MaxScroll { get { var (_, t, v) = Metrics(); return (int)Math.Max(0, t - v); } }
    public int ScrollY => ScrollPos(tb);
    public float LinePx => ResultPaint.Pitch(K);
    public void ScrollTo(float y)
    {
        var p = new Point(0, (int)Math.Round(Math.Clamp(y, 0, MaxScroll)));
        SendMessage(tb.Handle, 0x400 + 222 /*EM_SETSCROLLPOS*/, IntPtr.Zero, ref p);
        Invalidate(BarArea());
    }
    public void ScrollBy(float dy) => ScrollTo(ScrollPos(tb) + dy);
    /// 휠 한 칸(120)에 시스템 설정 줄 수(보통 3줄). 터치패드의 잘게 나뉜 값도 모아서 굴린다.
    public void Wheel(int delta)
    {
        int lines = SystemInformation.MouseWheelScrollLines;
        float page = Math.Max(LinePx, tb.ClientSize.Height - LinePx);
        float px = lines < 0 ? page : Math.Max(1, lines) * LinePx;
        wheelRest += -delta / 120f * px;
        int step = (int)wheelRest; wheelRest -= step;
        if (step != 0) ScrollBy(step);
    }
    /// 위아래·PageUp/Down·Home/End. 처리했으면 true.
    public bool ScrollKey(Keys k)
    {
        float page = Math.Max(LinePx, tb.ClientSize.Height - LinePx);
        switch (k)
        {
            case Keys.Up: ScrollBy(-LinePx); return true;
            case Keys.Down: ScrollBy(LinePx); return true;
            case Keys.PageUp: ScrollBy(-page); return true;
            case Keys.PageDown: case Keys.Space: ScrollBy(page); return true;
            case Keys.Home: ScrollTo(0); return true;
            case Keys.End: ScrollTo(MaxScroll); return true;
        }
        return false;
    }
    /// 막대 자리(이 창 좌표): 잡히는 띠·보이는 막대·손잡이. 넘치지 않으면 손잡이 없음.
    public RectangleF BarHit => new(Width - ResultPaint.BarHitW(K), tb.Top, ResultPaint.BarHitW(K), tb.Height);
    RectangleF BarTrack => new(Width - 5 * K - ResultPaint.BarW(K), tb.Top, ResultPaint.BarW(K), tb.Height);
    public RectangleF? Thumb()
    {
        var (sp, total, vis) = Metrics();
        if (total <= vis + 1) return null;
        var tr = BarTrack; float frac = vis / total;
        float th = MathF.Max(tr.Width * 4, tr.Height * frac);
        float y = tr.Y + (tr.Height - th) * Math.Clamp(sp / Math.Max(1, total - vis), 0, 1);
        return new RectangleF(BarHit.X, y, BarHit.Width, th);
    }
    float? dragOff;
    /// 막대를 눌렀을 때: 손잡이면 끌기 시작, 빈 곳이면 한 쪽씩 넘긴다. 막대 자리면 true.
    public bool BarDown(Point p)
    {
        if (!BarHit.Contains(p) || Thumb() is not RectangleF t) return false;
        if (t.Contains(p)) { dragOff = p.Y - t.Y; return true; }
        float page = Math.Max(LinePx, tb.ClientSize.Height - LinePx);
        ScrollBy(p.Y < t.Y ? -page : page);
        return true;
    }
    public void BarDrag(Point p)
    {
        if (dragOff is not float off || Thumb() is not RectangleF t) return;
        var tr = BarTrack;
        float room = Math.Max(1, tr.Height - t.Height);
        ScrollTo((p.Y - off - tr.Y) / room * MaxScroll);
    }
    public void BarUp() => dragOff = null;

    protected override void OnLayout(LayoutEventArgs e)
    {
        base.OnLayout(e);
        if (tb == null) return;
        var c = CardLocal;
        var tr = ResultPaint.TextR(c.Width, c.Height, K);
        tb.Bounds = Rectangle.Round(new RectangleF(tr.X - Ins, tr.Y - Ins, tr.Width, tr.Height));
    }

    public void SetActive(bool on)
    {
        active = on;
        Through = !on;
        Invalidate();
    }

    RectangleF CloseRect => Off(ResultPaint.CloseR(CardLocal.Width, K));
    RectangleF CopyR => Off(ResultPaint.CopyR(CardLocal.Width, CardLocal.Height, K));
    RectangleF Off(RectangleF r) { r.Offset(-Ins, -Ins); return r; }
    Rectangle BarArea() => new(Width - (int)ResultPaint.BarHitW(K) - 1, tb.Top - 2, (int)ResultPaint.BarHitW(K) + 1, tb.Height + 4);

    protected override void OnPaint(PaintEventArgs e)
    {
        var g = e.Graphics; Look.Prep(g);
        ResultPaint.PaintChrome(g, CardLocal, ok, K, active, copied);
        // 스크롤 막대(글 칸 막대는 숨기고 직접 그린다): 보이는 폭 7, 잡히는 폭 18
        if (tb.TextLength > 0 && Thumb() is RectangleF th)
        {
            var tr = BarTrack;
            var (sp, total, vis) = Metrics();
            ResultPaint.ScrollBar(g, tr, sp / Math.Max(1, total - vis), vis / total);
        }
    }

    string HitAt(Point p) => CloseRect.Contains(p) ? "x" : CopyR.Contains(p) ? "copy" : null;
    protected override void OnMouseDown(MouseEventArgs e)
    {
        down = HitAt(e.Location);
        if (down == null && e.Button == MouseButtons.Left && active && BarDown(e.Location)) { base.OnMouseDown(e); return; }
        if (down == null && e.Button == MouseButtons.Left) Look.Drag(Handle);
        base.OnMouseDown(e);
    }
    protected override void OnMouseMove(MouseEventArgs e) { if (dragOff != null && e.Button == MouseButtons.Left) BarDrag(e.Location); base.OnMouseMove(e); }
    protected override void OnMouseWheel(MouseEventArgs e) { Wheel(e.Delta); base.OnMouseWheel(e); }
    protected override void OnMouseUp(MouseEventArgs e)
    {
        BarUp();
        var up = HitAt(e.Location);
        if (e.Button == MouseButtons.Left && up != null && up == down) Press(up);
        down = null;
        base.OnMouseUp(e);
    }
    /// X·복사를 눌렀을 때. 앱이 만든 클릭이거나 작업 중이면 무시한다(맥 TapView.press). 동작했으면 true.
    public bool Press(string id)
    {
        if (!active || !BoxClick.IsUser()) { Ignored++; return false; }
        if (id == "x") { Log.W("결과 창: X 로 닫음"); OnClose?.Invoke(); return true; }
        try { Clipboard.SetText(tb.Text.Length == 0 ? " " : tb.Text); } catch { }
        copied = true; Invalidate();
        var t = new System.Windows.Forms.Timer { Interval = 1200 };
        t.Tick += (_, _) => { t.Stop(); t.Dispose(); copied = false; Invalidate(); };
        t.Start();
        return true;
    }
    protected override bool ProcessCmdKey(ref Message m, Keys k)
    {
        if (k == Keys.Escape) { OnClose?.Invoke(); return true; }
        if (ScrollKey(k)) return true;
        return base.ProcessCmdKey(ref m, k);
    }
}

/// 화면 위 답(이름표·손글씨). 클릭이 통과하고(닫기 X 자리만 받는다), 화면 잡기에서 빠진다. 다음 작업의 첫 묶음이 오면 지운다(상한 10분).
class InkOverlay
{
    public bool Disabled;
    public Action<JsonObject> OnPlaced;
    public string CurrentTask;
    public string VisibleText;
    public const double MaxHold = 600;
    LayerForm win;
    CloseDot xwin;
    bool interactive = true;
    System.Windows.Forms.Timer hold;
    public LayerForm Window => win;
    public CloseDot X => xwin;
    /// 작업 중에는 false: X 가 흐려지고 클릭이 통과한다.
    public bool Interactive { get => interactive; set { interactive = value; xwin?.SetActive(value); } }

    public void NoteTask(string id)
    {
        if (CurrentTask == id) return;
        CurrentTask = id;
        if (VisibleText != null) Clear();
    }

    public static readonly Color HandC = Color.FromArgb(242, 0x7F, 0xE3, 0xD0);

    /// p: 화면 좌표(글의 왼쪽 위).
    public void Show(string text, PointF p, string style)
    {
        var st = Ink.Resolve(text, style);
        VisibleText = text;
        var scr = Screen.FromPoint(Point.Round(p));
        var front = FrontWindow();
        float k = Look.K(scr.Bounds);
        RectangleF rect; Bitmap bmp; Point pos; RectangleF? xr = null;
        if (st == InkStyle.Label)
        {
            var lines = Ink.Lines(text);
            if (lines.Count == 0) lines = new List<string> { text.Trim() };
            float maxH = scr.Bounds.Height - 36 * k;
            var block = LabelCard.Block(lines, k, maxH);
            var o = LabelLayout.Place(block, p, scr.Bounds, front);
            o = new PointF(MathF.Round(o.X), MathF.Round(o.Y));
            rect = new RectangleF(o, block);
            float m = LabelCard.Margin(k);
            bmp = new Bitmap((int)MathF.Ceiling(block.Width + m * 2), (int)MathF.Ceiling(block.Height + m * 2), PixelFormat.Format32bppPArgb);
            using (var g = Graphics.FromImage(bmp)) { Look.Prep(g); g.Clear(Color.Transparent); LabelCard.DrawBlock(g, lines, new PointF(m, m), k, xMark: false, maxHeight: maxH); }
            pos = new Point((int)(o.X - m), (int)(o.Y - m));
            var first = LabelCard.Cards(lines, k, maxH).sizes[0];
            var cr = LabelCard.CloseRect(first, k); cr.Offset(o); xr = cr;
        }
        else
        {
            var s = string.Join("  ", Ink.Lines(text));
            using var hand = new Font(FontFamily.Families.Any(f => f.Name == "Ink Free") ? "Ink Free" : "Segoe Print", 34f * k, FontStyle.Bold, GraphicsUnit.Pixel);
            var sz = Look.Width(s, hand) + 8; var h = Look.LineH(hand) + 8;
            var o = new PointF(Math.Clamp(p.X, scr.Bounds.Left + 8, scr.Bounds.Right - sz - 8), Math.Clamp(p.Y, scr.Bounds.Top + 8, scr.Bounds.Bottom - h - 8));
            rect = new RectangleF(o, new SizeF(sz, h));
            bmp = new Bitmap((int)MathF.Ceiling(sz) + 8, (int)MathF.Ceiling(h) + 8, PixelFormat.Format32bppPArgb);
            using (var g = Graphics.FromImage(bmp)) { Look.Prep(g); g.Clear(Color.Transparent); using var b = new SolidBrush(HandC); g.DrawString(s, hand, b, 4, 4, Look.TF); }
            pos = new Point((int)o.X - 4, (int)o.Y - 4);
        }
        var info = PlacedInfo(text, st, rect, scr.Bounds, front);
        Log.W($"이름표 자리: {(st == InkStyle.Label ? "label" : "hand")} {info["rect"]} 맨 앞 창 {info["window"]?.ToJsonString() ?? "null"}");
        OnPlaced?.Invoke(info);
        if (Disabled) { bmp.Dispose(); return; }
        win ??= new LayerForm(true);
        win.Set(bmp, pos);
        win.Appear();
        if (xr is RectangleF x)
        {
            xwin ??= new CloseDot { OnClose = Clear };
            xwin.Place(x, interactive);
            xwin.Appear();
        }
        else xwin?.HideNow();
        hold?.Stop(); hold?.Dispose();
        hold = new System.Windows.Forms.Timer { Interval = (int)(MaxHold * 1000) };
        hold.Tick += (_, _) => Clear();
        hold.Start();
    }

    public static JsonObject PlacedInfo(string text, InkStyle st, RectangleF rect, Rectangle display, RectangleF? window)
    {
        JsonArray A(RectangleF r) => new(Math.Round(r.X, 1), Math.Round(r.Y, 1), Math.Round(r.Width, 1), Math.Round(r.Height, 1));
        return new JsonObject
        {
            ["text"] = text, ["style"] = st == InkStyle.Label ? "label" : "hand", ["rect"] = A(rect),
            ["display"] = 0, ["display_rect"] = A(display), ["window"] = window is RectangleF w ? A(w) : null,
        };
    }

    /// 맨 앞 보통 창 둘레(이 앱의 창은 뺀다). 창 제목은 읽지 않는다.
    public static RectangleF? FrontWindow()
    {
        var h = N.GetForegroundWindow();
        if (h == IntPtr.Zero || N.Pid(h) == (uint)Environment.ProcessId || !N.IsWindowVisible(h) || N.IsIconic(h)) return null;
        var r = N.Frame(h);
        if (r.W > 80 && r.H > 60) return new RectangleF(r.L, r.T, r.W, r.H);
        return null;
    }

    public void Clear()
    {
        hold?.Stop(); hold?.Dispose(); hold = null;
        VisibleText = null;
        win?.Vanish(); xwin?.Vanish();
    }
}

/// 이름표의 닫기 X(작은 겹침 창). 동그라미 안만 클릭을 받고, 앱이 넣은 클릭으로는 닫히지 않는다(맥 BoxClick).
class CloseDot : LayerForm
{
    public Action OnClose;
    public int Ignored;
    bool active = true;
    RectangleF r;
    public bool Active => active;
    public CloseDot() : base(false) { }
    public void Place(RectangleF rect, bool on) { r = rect; active = on; Redraw(); SetThrough(!on); }
    public void SetActive(bool on) { if (active == on) return; active = on; SetThrough(!on); if (r.Width > 0) Redraw(); }
    void Redraw()
    {
        int s = (int)MathF.Ceiling(r.Width) + 2;
        var bmp = new Bitmap(s, s, PixelFormat.Format32bppPArgb);
        using (var g = Graphics.FromImage(bmp)) { Look.Prep(g); g.Clear(Color.Transparent); Look.Close(g, new RectangleF(1, 1, r.Width - 2, r.Height - 2), active); }
        Set(bmp, new Point((int)MathF.Round(r.X) - 1, (int)MathF.Round(r.Y) - 1));
    }
    protected override void OnMouseUp(MouseEventArgs e) { if (e.Button == MouseButtons.Left) Press(); base.OnMouseUp(e); }
    /// 눌렸을 때. 닫았으면 true.
    public bool Press()
    {
        if (!active || !BoxClick.IsUser()) { Ignored++; return false; }
        Log.W("이름표: X 로 닫음"); OnClose?.Invoke(); return true;
    }
}

/// 삭제 확인을 끌 때만 연다. Enter·Esc·닫기는 취소, 끄기는 사람이 누른 클릭만 받는다.
static class DeletePrompt
{
    public static bool Ask()
    {
        var screen = Look.CursorScreen();
        float k = Look.K(screen.Bounds);
        int Px(float v) => (int)MathF.Round(v * k);
        using var f = new Form
        {
            Text = "해조", Icon = Glyphs.WindowIcon, FormBorderStyle = FormBorderStyle.FixedDialog,
            StartPosition = FormStartPosition.Manual, AutoScaleMode = AutoScaleMode.None,
            MaximizeBox = false, MinimizeBox = false, ShowInTaskbar = false, TopMost = true,
            BackColor = Look.InkSolid, ForeColor = Look.Text, ClientSize = new Size(Px(460), Px(204)),
        };
        var area = screen.WorkingArea;
        f.Location = new Point(area.Left + (area.Width - f.Width) / 2, area.Top + (area.Height - f.Height) / 2);
        f.HandleCreated += (_, _) => { Look.DarkTitle(f.Handle); N.ExcludeFromCapture(f.Handle); };
        f.Controls.Add(new Label
        {
            Text = "삭제 전에 묻지 않을까요?", Font = Look.Font(20 * k, Wt.Bold),
            Bounds = new Rectangle(Px(24), Px(20), Px(412), Px(32)),
        });
        f.Controls.Add(new Label
        {
            Text = "지우기 단추와 삭제 단축키를 바로 누릅니다.\n결제·보내기·계정·비밀번호는 계속 묻습니다.",
            Font = Look.Font(16 * k), ForeColor = Look.DimSolid,
            Bounds = new Rectangle(Px(24), Px(60), Px(412), Px(68)),
        });
        Button MakeButton(string text, int x, bool primary)
        {
            var b = new Button
            {
                Text = text, FlatStyle = FlatStyle.Flat, Font = Look.Font(16 * k, Wt.Semi),
                ForeColor = primary ? Look.InkSolid : Look.Text, BackColor = primary ? Look.Mint : Look.WellSolid,
                Bounds = new Rectangle(Px(x), Px(138), Px(132), Px(42)),
            };
            b.FlatAppearance.BorderSize = 0;
            f.Controls.Add(b);
            return b;
        }
        var cancel = MakeButton("취소", 304, true);
        cancel.DialogResult = DialogResult.Cancel;
        f.AcceptButton = f.CancelButton = cancel;
        f.ActiveControl = cancel;
        var disable = MakeButton("묻지 않기", 160, false);
        disable.MouseClick += (_, e) =>
        {
            if (e.Button == MouseButtons.Left && BoxClick.IsUser()) f.DialogResult = DialogResult.OK;
        };
        return f.ShowDialog() == DialogResult.OK;
    }
}

/// 한 번에 읽은 상태. 화면에 쓸 문장에서 모드나 연결 여부를 역으로 추측하지 않는다.
sealed record StatusInfo(string Mode, bool Connected, string TalkKey, bool ConfirmDelete, string ConfigPath, string LogPath)
{
    public bool TextOnly { get; init; }
    public bool VoiceReady { get; init; } = true;
    public bool MicAllowed { get; init; } = true;
    public bool StartedHere { get; init; }
    public string Model { get; init; }
    public bool ServerDown { get; init; }
    public bool OtherRunning { get; init; }

    public int MissingPermissions => !TextOnly && !MicAllowed ? 1 : 0;
    public bool CanTalk => !TextOnly && VoiceReady && MicAllowed;
    public string ModeTitle => Mode switch { "chatgpt" => "ChatGPT 모드", "local" => "로컬 모드", _ => "모드 선택" };
    public string Destination => Mode switch
    {
        "chatgpt" => "화면 그림이 OpenAI로 갑니다.",
        "local" => "화면 그림은 OpenAI로 가지 않습니다. 이 PC나 선택한 서버에서만 처리합니다.",
        _ => "ChatGPT 또는 로컬 모드를 골라 주세요.",
    };

    public static (string Title, Glyphs.G Mark, string Detail) Headline(int missing, string mode, bool connected)
    {
        if (missing > 0) return ($"권한 {missing}개가 필요해요", Glyphs.G.Warn, "Windows 설정에서 데스크톱 앱의 마이크 액세스를 켜 주세요.");
        if (mode is not ("chatgpt" or "local")) return ("모드를 골라 주세요", Glyphs.G.Screen, "");
        if (!connected) return ("연결을 기다리고 있어요", Glyphs.G.Dots, "브레인이 켜지면 저절로 붙습니다.");
        return ("준비됐어요", Glyphs.G.Check, "");
    }

    public IEnumerable<string> Notes()
    {
        if (StartedHere) yield return "앱이 켠 브레인을 사용합니다.";
        else if (!Connected && Mode != null) yield return "브레인을 직접 켜려면 hejo serve를 실행하세요.";
        if (TextOnly) yield return App.VoiceOffText;
        else if (!VoiceReady) yield return App.NoVoiceText;
        if (Mode == "local" && ServerDown) yield return ServerWatch.Down;
        if (OtherRunning) yield return OtherApp.Notice;
    }
}

class StatusWindow
{
    public readonly Func<StatusInfo> Content;
    public Action Recheck;
    StatusForm f;
    public StatusWindow(Func<StatusInfo> content) { Content = content; }
    public void RefreshIfVisible() { if (f is { Visible: true }) f.Refresh2(); }

    public void Show()
    {
        if (f == null || f.IsDisposed) f = new StatusForm(this);
        if (f.WindowState == FormWindowState.Minimized) f.WindowState = FormWindowState.Normal;
        f.Refresh2();
        f.Show();
    }
}

class StatusForm : Form
{
    readonly StatusWindow owner;
    StatusPaint layout;
    bool refreshOnRestore;
    public bool Excluded { get; private set; }
    public StatusForm(StatusWindow o)
    {
        owner = o;
        Text = "해조 상태"; Icon = Glyphs.WindowIcon;
        FormBorderStyle = FormBorderStyle.FixedSingle; MaximizeBox = false; MinimizeBox = true; StartPosition = FormStartPosition.CenterScreen; TopMost = true;
        AutoScaleMode = AutoScaleMode.None;
        AutoScroll = true;
        BackColor = Look.InkSolid; DoubleBuffered = true;
    }
    protected override void OnHandleCreated(EventArgs e) { base.OnHandleCreated(e); Look.DarkTitle(Handle); N.ExcludeFromCapture(Handle); Excluded = true; }
    public void Refresh2()
    {
        if (WindowState == FormWindowState.Minimized) { refreshOnRestore = true; return; }
        refreshOnRestore = false;
        var area = (IsHandleCreated ? Screen.FromHandle(Handle) : Look.CursorScreen()).WorkingArea;
        float k = (IsHandleCreated ? DeviceDpi / 96f : Look.Dpi(area.Location)) * Look.UiScale;
        var frame = SizeFromClientSize(Size.Empty);
        int maxWidth = area.Width - frame.Width, maxHeight = area.Height - frame.Height;
        var info = owner.Content();
        layout = new StatusPaint(info, k, maxWidth);
        int scrollWidth = layout.Height > maxHeight ? SystemInformation.VerticalScrollBarWidth : 0;
        if (layout.Width + scrollWidth > maxWidth) layout = new StatusPaint(info, k, maxWidth - scrollWidth);
        // 세로로 다 못 담는 화면에서는 글 크기를 유지하고 단추까지 스크롤한다.
        SuspendLayout();
        AutoScrollMinSize = Size.Empty;
        ClientSize = new Size(layout.Width + scrollWidth, Math.Min(layout.Height, maxHeight));
        AutoScrollMinSize = new Size(0, layout.Height);
        ResumeLayout();
        if (Visible) Location = new Point(Math.Clamp(Left, area.Left, Math.Max(area.Left, area.Right - Width)),
                                          Math.Clamp(Top, area.Top, Math.Max(area.Top, area.Bottom - Height)));
        Invalidate();
    }
    protected override void OnResize(EventArgs e)
    {
        base.OnResize(e);
        if (refreshOnRestore && WindowState == FormWindowState.Normal) Refresh2();
    }
    protected override void OnDpiChanged(DpiChangedEventArgs e) { base.OnDpiChanged(e); Refresh2(); }
    protected override void OnPaint(PaintEventArgs e)
    {
        var g = e.Graphics; Look.Prep(g); g.Clear(Look.InkSolid);
        layout?.Paint(g, AutoScrollPosition);
    }
    protected override void OnMouseUp(MouseEventArgs e)
    {
        if (layout != null && layout.Hit(e.Location, AutoScrollPosition))
        {
            owner.Recheck?.Invoke();
            Refresh2();
        }
        base.OnMouseUp(e);
    }
}
