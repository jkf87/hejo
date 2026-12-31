using System.Drawing;
using System.Windows.Forms;

namespace OsdWin;

/// 타이핑 칸의 판정(순수 함수, 시험이 그대로 부른다).
static class TypeLogic
{
    public const int MaxLen = 2000, HistoryMax = 10, MaxLines = 4;
    public enum EnterDo { Send, CommitThenSend, Newline, LeaveToIme }

    /// Enter 를 어떻게 할지(LIVE_CONTRACT 10:00 고침). 한글은 Enter 한 번으로 마지막 글자를 확정하고 바로 보낸다(카카오톡과 같다).
    /// 입력기가 Enter 를 스스로 먹은 때(VK_PROCESSKEY)는 한글이 아니면(일본어·중국어 후보 고르기) 보내지 않는다.
    public static EnterDo OnEnter(bool shift, bool composing, bool imeAte, bool korean)
    {
        if (imeAte && !korean) return EnterDo.LeaveToIme;
        if (shift) return EnterDo.Newline;
        return composing ? EnterDo.CommitThenSend : EnterDo.Send;
    }
    public static bool IsKorean(IntPtr hkl) => ((long)hkl & 0xFFFF) == 0x0412;

    public static string Clip(string s) { s = (s ?? "").Trim(); return s.Length > MaxLen ? s[..MaxLen] : s; }

    /// 최근 보낸 지시(메모리에만, 새것이 뒤). 같은 글은 한 번만.
    public static void Push(List<string> h, string t)
    {
        h.Remove(t); h.Add(t);
        while (h.Count > HistoryMax) h.RemoveAt(0);
    }

    /// 칸 높이 줄 수(1~4).
    public static int Lines(int lineCount) => Math.Clamp(lineCount, 1, MaxLines);

    /// 보낸 뒤 앞서 쓰던 창으로 초점을 돌려주고, 돌아온 것을 확인할 때까지(상한) 기다린다.
    /// 돌아왔으면 true. 창이 없어졌거나 시간 안에 못 돌아오면 false(그래도 지시는 보낸다: 브레인이 화면을 보고 정한다).
    public static async Task<bool> RestoreFocus(IntPtr prev, Func<IntPtr> getFront, Func<IntPtr, bool> setFront, Func<IntPtr, bool> alive, int timeoutMs = 800)
    {
        if (prev == IntPtr.Zero || !alive(prev)) return false;
        setFront(prev);
        var end = Environment.TickCount64 + timeoutMs;
        while (Environment.TickCount64 < end)
        {
            if (getFront() == prev) { await Task.Delay(30); return getFront() == prev; }   // 한 번 더 보고 확정
            await Task.Delay(15);
            setFront(prev);
        }
        return false;
    }
}

/// 한글 조합 상태를 아는 글 칸.
class ImeTextBox : TextBox
{
    public bool Composing;
    protected override void WndProc(ref Message m)
    {
        if (m.Msg == 0x010D) Composing = true;            // WM_IME_STARTCOMPOSITION
        else if (m.Msg == 0x010E) Composing = false;      // WM_IME_ENDCOMPOSITION
        base.WndProc(ref m);
    }
    /// 조합 중인 글자를 확정한다(확정 글자는 WM_CHAR 로 칸에 들어온다). 한 번만 들어가고 빠지지 않게 입력기에 맡긴다.
    public void Commit()
    {
        var c = N.ImmGetContext(Handle);
        if (c == IntPtr.Zero) return;
        try { N.ImmNotifyIME(c, 0x0015 /*NI_COMPOSITIONSTR*/, 0x0001 /*CPS_COMPLETE*/, 0); }
        finally { N.ImmReleaseContext(Handle, c); }
    }
    /// 지금 조합 중인 글자가 있는지(IMM 으로 한 번 더 본다).
    public bool HasComposition()
    {
        if (Composing) return true;
        var c = N.ImmGetContext(Handle);
        if (c == IntPtr.Zero) return false;
        try { return N.ImmGetCompositionStringW(c, 0x0008, IntPtr.Zero, 0) > 0; }   // GCS_COMPSTR
        finally { N.ImmReleaseContext(Handle, c); }
    }
}

/// 타이핑 칸(LIVE_CONTRACT 더한 약속): 화면 아래 가운데 둥근 막대(맥 AskBar 모양), 네 줄까지 늘어난다.
/// Enter 보냄 · Shift+Enter 줄 바꿈 · Esc 닫기 · 위 화살표로 앞 지시. 보낸 뒤 앞서 쓰던 창으로 초점을 돌린 다음 OnSend 를 부른다.
/// 화면 갈무리에 찍히지 않는다. 둥근 모서리·그림자는 뒤판(CardBack)이 그리고, 이 창은 카드 안쪽에 놓인다.
class TextAskForm : CardForm
{
    public const int MaxLen = TypeLogic.MaxLen;
    public Action<string> OnSend;
    public Action OnOpen, OnCloseUnsent;
    public static readonly List<string> History = new();
    public static string Clip(string s) => TypeLogic.Clip(s);
    public string LastStatus => string.IsNullOrWhiteSpace(statusText) ? Hint : statusText;
    readonly ImeTextBox tb;
    string statusText = "";
    bool working;
    IntPtr prev;
    int histIdx = -1;
    bool sending;
    int cardX, cardBottom, cardW;
    const string Hint = AskPaint.Hint;

    public TextAskForm()
    {
        KeyPreview = true;
        K = Look.K(Look.CursorScreen().Bounds);
        Rad = AskPaint.Radius(K); Ins = CardBack.Inset(Rad);
        tb = new ImeTextBox
        {
            Multiline = true, AcceptsReturn = true, WordWrap = true, MaxLength = MaxLen, BorderStyle = BorderStyle.None,
            Font = AskPaint.TextFont(K), BackColor = Look.WellSolid, ForeColor = Look.Text, ScrollBars = ScrollBars.None,
            PlaceholderText = AskPaint.Placeholder,
        };
        Controls.Add(tb);
        tb.KeyDown += OnKey;
        tb.TextChanged += (_, _) => Fit();
        Deactivate += (_, _) => LostFocusSoon();
        Text = "해조 글로 지시하기";
        cardW = (int)AskPaint.Width(K);
        Fit();
    }

    protected override bool ShowWithoutActivation => false;

    /// 모니터 배율·ui_scale 이 바뀌었으면 글꼴·크기를 다시 맞춘다.
    void Rescale(float k)
    {
        if (Math.Abs(k - K) < 0.001f) return;
        K = k; Rad = AskPaint.Radius(K); Ins = CardBack.Inset(Rad);
        tb.Font = AskPaint.TextFont(K);
    }

    /// 앞서 쓰던 창(prevFront)을 기억하고 칸을 연다.
    public void Open(IntPtr prevFront)
    {
        prev = prevFront;
        histIdx = -1; sending = false;
        var scr = prev != IntPtr.Zero ? Screen.FromHandle(prev) : Screen.PrimaryScreen;
        var wa = scr.WorkingArea;
        Rescale(Look.K(scr.Bounds));
        cardW = (int)Math.Min(wa.Width - 40, AskPaint.Width(K));
        cardX = wa.X + (wa.Width - cardW) / 2;
        cardBottom = wa.Bottom - (int)(72 * K);
        Fit(true);
        openedAt = Clock.Now();
        if (!Visible) Appear();
        ForceFront();
        Settle(0);
        OnOpen?.Invoke();
    }

    /// 여는 동안(OpenGrace) 초점이 잠깐 흔들리는 것은 「다른 창으로 옮겨 감」으로 보지 않는다.
    /// 2026-12-28: 켜고 처음 두 번 눌렀을 때 Show 직후의 Deactivate 로 열리자마자 스스로 닫혔다.
    public const double OpenGrace = 0.6;
    double openedAt = double.NegativeInfinity;
    public static bool ShouldClose(bool visible, bool sending, bool front, double sinceOpen) => visible && !sending && !front && sinceOpen >= OpenGrace;
    bool IsFront => IsHandleCreated && N.GetForegroundWindow() == Handle;

    /// 앞에 왔는지 0.1초마다 보고, 아니면 다시 앞으로 부른다(다섯 번까지). 그래도 못 오면 칸은 띄워 둔다(누르면 쓸 수 있다).
    void Settle(int n)
    {
        After(100, () =>
        {
            if (!Visible || sending) return;
            if (IsFront) { Log.W("타이핑 칸 엶" + (n == 0 ? "" : $"(다시 부름 {n}번)")); return; }
            if (n >= 5) { Log.W("타이핑 칸을 열었지만 앞으로 오지 못함"); return; }
            ForceFront(); Settle(n + 1);
        });
    }
    /// 초점을 잃은 뒤 잠깐 기다렸다가 정말 다른 창으로 갔을 때만 닫는다.
    void LostFocusSoon()
    {
        double wait = Math.Max(0.12, OpenGrace - (Clock.Now() - openedAt) + 0.02);
        After((int)(wait * 1000), () =>
        {
            if (!ShouldClose(Visible, sending, IsFront, Clock.Now() - openedAt)) return;
            Log.W("타이핑 칸 닫음: 다른 창으로 옮겨 감"); CloseUnsent(false);
        });
    }
    static void After(int ms, Action a)
    {
        var t = new System.Windows.Forms.Timer { Interval = Math.Max(1, ms) };
        t.Tick += (_, _) => { t.Stop(); t.Dispose(); a(); };
        t.Start();
    }

    [System.Runtime.InteropServices.DllImport("user32.dll")] static extern bool IsHungAppWindow(IntPtr h);
    /// 이미 떠 있는 칸을 다시 앞으로 부른다.
    public void Raise() { ForceFront(); Settle(0); }

    void ForceFront()
    {
        var fg = N.GetForegroundWindow();
        uint fgT = N.GetWindowThreadProcessId(fg, out _), me = N.GetCurrentThreadId();
        bool att = fgT != 0 && fgT != me && !IsHungAppWindow(fg) && N.AttachThreadInput(fgT, me, true);   // 멈춘 창에 붙으면 우리도 멈춘다
        try { Activate(); N.SetForegroundWindow(Handle); tb.Focus(); }
        finally { if (att) N.AttachThreadInput(fgT, me, false); }
    }

    /// 시험용: 글 칸 입력기를 한글(true)·영문으로 바꾸고, 바뀐 뒤 상태를 돌려준다.
    public bool SetHangul(bool on)
    {
        var c = N.ImmGetContext(tb.Handle);
        if (c == IntPtr.Zero) return false;
        try
        {
            N.ImmSetOpenStatus(c, true);
            N.ImmGetConversionStatus(c, out int conv, out int sent);
            N.ImmSetConversionStatus(c, on ? (conv | 1) : (conv & ~1), sent);
            N.ImmGetConversionStatus(c, out conv, out _);
            return (conv & 1) == 1;
        }
        finally { N.ImmReleaseContext(tb.Handle, c); }
    }

    /// 칸 위 한 줄 상태. 비면 쓰는 법. 상태가 있으면 일하는 중(점이 민트, 이어서 지시하기).
    public void SetStatus(string s)
    {
        statusText = string.IsNullOrWhiteSpace(s) ? "" : s;
        working = statusText.Length > 0;
        tb.PlaceholderText = working ? AskPaint.PlaceholderWorking : AskPaint.Placeholder;
        Invalidate();
    }

    int LineH => TextRenderer.MeasureText("가", tb.Font).Height;

    void Fit(bool force = false)
    {
        int n = tb.TextLength == 0 ? 1 : tb.GetLineFromCharIndex(tb.TextLength) + 1;
        int lines = TypeLogic.Lines(n);
        int lh = LineH;
        tb.ScrollBars = n > TypeLogic.MaxLines ? ScrollBars.Vertical : ScrollBars.None;
        int h = (int)AskPaint.Height(lines, lh, K);
        if (cardBottom == 0) { var wa = Screen.PrimaryScreen.WorkingArea; cardX = wa.X + (wa.Width - cardW) / 2; cardBottom = wa.Bottom - (int)(72 * K); }
        var card = new Rectangle(cardX, cardBottom - h, cardW, h);
        if (force || card != Card) PlaceCard(card);   // 위로 늘어난다
        float p = AskPaint.Pad(K);
        tb.Bounds = new Rectangle((int)(p - Ins), (int)(AskPaint.TextTop(K) - Ins), (int)(cardW - p * 2), lines * lh);
        Invalidate();
    }

    protected override void OnPaint(PaintEventArgs e)
    {
        var g = e.Graphics; Look.Prep(g);
        AskPaint.PaintChrome(g, CardLocal, statusText, working, K);
    }

    void OnKey(object s, KeyEventArgs e)
    {
        if (e.KeyCode == Keys.Escape) { e.SuppressKeyPress = true; CloseUnsent(); return; }
        bool imeAte = e.KeyCode == Keys.ProcessKey;
        if (e.KeyCode == Keys.Enter || (imeAte && N.ImmGetVirtualKey(tb.Handle) == 0x0D))
        {
            bool comp = tb.HasComposition();
            bool korean = TypeLogic.IsKorean(N.GetKeyboardLayout(0));
            switch (TypeLogic.OnEnter(e.Shift, comp, imeAte, korean))
            {
                case TypeLogic.EnterDo.LeaveToIme: return;
                case TypeLogic.EnterDo.Newline:
                    e.SuppressKeyPress = true;
                    if (comp) tb.Commit();
                    BeginInvoke(() => tb.SelectedText = "\r\n");   // 확정 글자 뒤에 줄을 바꾼다
                    return;
                case TypeLogic.EnterDo.CommitThenSend:
                    e.SuppressKeyPress = true;
                    tb.Commit();
                    BeginInvoke(Send);   // 확정 글자(WM_CHAR)가 칸에 들어온 뒤에 읽는다
                    return;
                default:
                    e.SuppressKeyPress = true;
                    Send();
                    return;
            }
        }
        if (e.KeyCode == Keys.Up && tb.GetLineFromCharIndex(tb.SelectionStart) == 0 && History.Count > 0 && !tb.HasComposition())
        {
            e.SuppressKeyPress = true;
            histIdx = histIdx < 0 ? History.Count - 1 : Math.Max(0, histIdx - 1);
            tb.Text = History[histIdx]; tb.SelectionStart = tb.TextLength;
            return;
        }
        if (e.KeyCode == Keys.Down && histIdx >= 0 && tb.GetLineFromCharIndex(tb.SelectionStart) == tb.GetLineFromCharIndex(tb.TextLength))
        {
            e.SuppressKeyPress = true;
            histIdx++;
            if (histIdx >= History.Count) { histIdx = -1; tb.Text = ""; } else { tb.Text = History[histIdx]; tb.SelectionStart = tb.TextLength; }
        }
    }

    async void Send()
    {
        var t = Clip(tb.Text);
        if (t.Length == 0) return;
        sending = true;
        TypeLogic.Push(History, t);
        tb.Text = "";
        HideNow();   // 칸은 접힌다(초점을 바로 돌려주려고 흐려지기 없이)
        bool back = await TypeLogic.RestoreFocus(prev, N.GetForegroundWindow, N.SetForegroundWindow, N.IsWindow);
        Log.W("타이핑: 보냄 " + t.Length + "자, 앞 창으로 초점 " + (back ? "돌아감" : "못 돌림"));
        sending = false;
        OnSend?.Invoke(t);   // 초점을 돌려준 뒤에 보낸다(그 뒤에 동작이 시작된다)
    }

    /// giveBack: 앞서 쓰던 창으로 초점을 돌려준다(사람이 이미 다른 창을 골랐으면 건드리지 않는다).
    void CloseUnsent(bool giveBack = true)
    {
        if (!Visible) return;
        HideNow();
        if (giveBack && prev != IntPtr.Zero && N.IsWindow(prev)) N.SetForegroundWindow(prev);
        OnCloseUnsent?.Invoke();
    }

    protected override void OnFormClosing(FormClosingEventArgs e)
    {
        if (e.CloseReason == CloseReason.UserClosing) { e.Cancel = true; CloseUnsent(); return; }
        base.OnFormClosing(e);
    }
}
