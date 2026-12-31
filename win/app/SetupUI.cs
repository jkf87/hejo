using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.Drawing.Text;
using System.Text.Json.Nodes;
using System.Windows.Forms;

namespace OsdWin;

/// 셋업 화면이 그리는 데 쓰는 상태 한 벌. 창과 보드(--setup-board)가 같은 값으로 같은 그림을 그린다.
class SetupView
{
    public SetupStep Step = SetupStep.mode;
    public string Mode;                         // 고른 모드
    public bool MicOk, MicOpened;
    public bool? CodexFound; public CodexCheck.State? CodexState; public bool LoggingIn;
    public string LocalWhere;                   // this_pc | server
    public string ServerText = "";
    public (bool ok, string text)? ServerResult; public bool Testing;
    public bool MurdicFound; public string Voice;
    public string ServerModel;                  // 연결 시험에서 읽은 모델 이름
    public bool Connected;
    public bool OtherApp;
    public double RamGB, DiskGB;
    public bool TextOnly => Voice == "text_only";
}

/// 맥 Look·SetupLook 과 같은 색·글 크기(맥 2판: 제목 27, 안내 16, 본문·카드 15, 권한 이름 17). 창 680x520.
static class SetupLook
{
    public const int W = 680, H = 520, Pad = 36;
    public static Color Ink => Look.InkSolid;
    public static Color Text => Look.Text;
    public static Color Dim => Look.Dim;
    public static Color Mint => Look.Mint;
    public static Color Coral => Look.Coral;
    public static Color Sky => Look.Sky;
    public static Color Edge => Look.Edge;
    public static Color Well => Look.Well;
    /// 줄바꿈 시험이 재는 시스템 글꼴. 셋업 그림은 Look.Font(앱에 넣은 Pretendard)로 그린다.
    public const string FontName = "맑은 고딕";
    /// 셋업 글꼴(지워도 되는 복사본).
    public static Font F(float px, bool bold = false) => (Font)Look.Font(px, bold ? Wt.Bold : Wt.R).Clone();
}

/// 한국어 줄바꿈: 띄어쓰기 단위로 줄을 나눈다. 한 낱말이 칸보다 길 때만 글자 단위로 끊는다.
/// GDI+ 기본 줄바꿈은 한글을 글자마다 끊어 「않습니다」가 「않습니」/「다」로 갈라진다. 그리기와 높이 재기가 이 함수 하나를 쓴다.
static class TextWrap
{
    public static List<string> Lines(string s, Func<string, float> width, float maxW)
    {
        var lines = new List<string>();
        if (string.IsNullOrEmpty(s)) return lines;
        foreach (var para in s.Replace("\r", "").Split('\n'))
        {
            string cur = "";
            foreach (var word in para.Split(' '))
            {
                string cand = cur.Length == 0 ? word : cur + " " + word;
                if (width(cand) <= maxW) { cur = cand; continue; }
                if (cur.Trim().Length > 0) { lines.Add(cur.TrimEnd()); cur = ""; }
                if (width(word) <= maxW) { cur = word; continue; }
                // 낱말 하나가 칸보다 길다: 글자(서로게이트 쌍은 한 글자로) 단위로 끊는다.
                var e = System.Globalization.StringInfo.GetTextElementEnumerator(word);
                while (e.MoveNext())
                {
                    string ch = (string)e.Current;
                    if (cur.Length > 0 && width(cur + ch) > maxW) { lines.Add(cur); cur = ""; }
                    cur += ch;
                }
            }
            lines.Add(cur.TrimEnd());
        }
        return lines;
    }
}

/// 셋업 한 장을 그린다. 단추·카드 자리(Hits)와 주소 칸 자리(Field)를 함께 돌려준다. 순수하게 그리기만 한다.
class SetupPainter
{
    readonly Graphics g; readonly float k;
    public readonly List<(RectangleF r, string id, bool enabled)> Hits = new();
    public RectangleF? Field;
    float y;

    public SetupPainter(Graphics g, float scale) { this.g = g; k = scale; }

    Font F(float size, bool bold = false) => SetupLook.F(size * k, bold);
    RectangleF R(float x, float yy, float w, float h) => new(x * k, yy * k, w * k, h * k);
    static GraphicsPath Round(RectangleF r, float rad)
    {
        var p = new GraphicsPath(); float d = Math.Min(rad * 2, Math.Min(r.Width, r.Height));
        p.AddArc(r.X, r.Y, d, d, 180, 90); p.AddArc(r.Right - d, r.Y, d, d, 270, 90);
        p.AddArc(r.Right - d, r.Bottom - d, d, d, 0, 90); p.AddArc(r.X, r.Bottom - d, d, d, 90, 90);
        p.CloseFigure(); return p;
    }

    /// 글을 감싸 그리고 높이(논리 단위)를 돌려준다. 줄은 TextWrap.Lines 로 띄어쓰기 단위로 나눈다.
    float Write(string s, float size, Color c, float x, float yy, float w, bool bold = false)
    {
        using var f = F(size, bold); using var b = new SolidBrush(c);
        var lines = WrapLines(s, f, w);
        float lh = f.GetHeight(g);
        for (int i = 0; i < lines.Count; i++) g.DrawString(lines[i], f, b, x * k, yy * k + i * lh, Typo);
        return lines.Count * lh / k;
    }
    /// 글자 사이를 GDI+ 기본보다 좁게(맥과 비슷하게). 줄 높이는 글꼴 그대로.
    static readonly StringFormat Typo = MakeTypo();
    static StringFormat MakeTypo() { var f = (StringFormat)StringFormat.GenericTypographic.Clone(); f.FormatFlags |= StringFormatFlags.MeasureTrailingSpaces | StringFormatFlags.NoWrap; f.Trimming = StringTrimming.None; return f; }
    List<string> WrapLines(string s, Font f, float w) => TextWrap.Lines(s, t => g.MeasureString(t, f, new SizeF(100000, 100000), Typo).Width, w * k);
    /// 높이 재기도 그리기와 같은 줄 나누기를 쓴다.
    float Measure(string s, float size, float w, bool bold = false) { using var f = F(size, bold); return WrapLines(s, f, w).Count * f.GetHeight(g) / k; }
    void Text(string s, float size, Color? c = null, bool bold = false, float x = SetupLook.Pad, float w = SetupLook.W - SetupLook.Pad * 2, float after = 8)
        => y += Write(s, size, c ?? SetupLook.Text, x, y, w, bold) + after;

    void Dots(int index)
    {
        float total = 4 * 14 + 22, x0 = SetupLook.W / 2f - total / 2, yy = 16;
        for (int i = 0; i < 5; i++)
        {
            var c = i == index ? SetupLook.Mint : i < index ? Color.FromArgb(115, SetupLook.Mint) : Color.FromArgb(41, 255, 255, 255);
            float w = i == index ? 22 : 8;
            using var b = new SolidBrush(c); using var p = Round(R(x0, yy, w, 8), 4 * k);
            g.FillPath(b, p);
            x0 += w + 6;
        }
    }

    void Title(string t, string lead)
    {
        y = 44;
        Text(t, 27, bold: true, after: 6);
        Text(lead, 16, SetupLook.Dim, after: 18);
    }

    float btnLeft = SetupLook.W - SetupLook.Pad;
    /// 단추를 그린 뒤에 부른다. 폭은 가장 왼쪽 단추 앞까지(겹치지 않게), 단추 줄 세로 가운데.
    void Footnote(string s)
    {
        float w = btnLeft - SetupLook.Pad - 14, h = Measure(s, 13, w);
        Write(s, 13, SetupLook.Dim, SetupLook.Pad, SetupLook.H - 56 + 17 - h / 2, w);
    }

    /// 오른쪽 아래부터 단추를 놓는다. style: primary | secondary | quiet
    void Buttons(params (string label, string id, string style, bool enabled)[] bs)
    {
        float x = SetupLook.W - SetupLook.Pad, yy = SetupLook.H - 56, h = 34;
        using var f = F(15, true);
        foreach (var bt in bs.Reverse())
        {
            float w = Math.Max(90, g.MeasureString(bt.label, f, 1000, Typo).Width / k + 36);
            x -= w;
            var r = R(x, yy, w, h);
            int a = bt.enabled ? 255 : 115;
            using var p = Round(r, h * k / 2);
            if (bt.style == "primary") { using var b = new SolidBrush(Color.FromArgb(a, SetupLook.Mint)); g.FillPath(b, p); }
            else if (bt.style == "secondary")
            {
                using var b = new SolidBrush(Color.FromArgb((int)(26 * a / 255f), 255, 255, 255)); g.FillPath(b, p);
                using var pen = new Pen(SetupLook.Edge, 1 * k); g.DrawPath(pen, p);
            }
            var tc = bt.style == "primary" ? Color.FromArgb(a, SetupLook.Ink) : Color.FromArgb(bt.style == "quiet" ? (int)(158 * a / 255f) : a, SetupLook.Text);
            using (var b = new SolidBrush(tc))
            using (var sf = new StringFormat { Alignment = StringAlignment.Center, LineAlignment = StringAlignment.Center })
                g.DrawString(bt.label, f, b, r, sf);
            Hits.Add((r, bt.id, bt.enabled));
            btnLeft = x;
            x -= 10;
        }
    }

    /// 카드 높이: 제목 + (이름 한 줄 + 값 여러 줄) 들. 글이 카드 밖으로 넘치지 않게 먼저 잰다.
    float CardHeight(float w, (string k, string v)[] lines)
    {
        float h = 48;
        foreach (var (key, val) in lines) h += Measure(key, 14, w - 32, true) + 2 + Measure(val, 15, w - 32) + 8;
        return h + 8;
    }

    /// 고르는 카드(맥 OptionCard). 줄은 (이름, 값): 이름은 민트 한 줄, 값은 그 아래 본문색. h 가 0 이면 내용에 맞춘다.
    float Card(float x, float yy, float w, float h, string heading, (string k, string v)[] lines, bool selected, string id, bool enabled = true)
    {
        if (h <= 0) h = CardHeight(w, lines);
        var r = R(x, yy, w, h);
        using (var p = Round(r, 12 * k))
        {
            using (var b = new SolidBrush(SetupLook.Well)) g.FillPath(b, p);
            using var pen = new Pen(selected ? SetupLook.Mint : SetupLook.Edge, (selected ? 2 : 1) * k);
            g.DrawPath(pen, p);
        }
        var cr = R(x + w - 34, yy + 16, 20, 20);
        if (selected)
        {
            using (var b = new SolidBrush(SetupLook.Mint)) g.FillEllipse(b, cr);
            using var pen = new Pen(SetupLook.Ink, 2.2f * k) { StartCap = LineCap.Round, EndCap = LineCap.Round, LineJoin = LineJoin.Round };
            g.DrawLines(pen, new[] { new PointF(cr.X + 5 * k, cr.Y + 10 * k), new PointF(cr.X + 9 * k, cr.Y + 14 * k), new PointF(cr.X + 15 * k, cr.Y + 6.5f * k) });
        }
        else if (enabled) { using var pen = new Pen(Color.FromArgb(77, 255, 255, 255), 1.5f * k); g.DrawEllipse(pen, cr); }
        Write(heading, 19, enabled ? SetupLook.Text : SetupLook.Dim, x + 16, yy + 14, w - 60, bold: true);
        float ly = yy + 48;
        foreach (var (key, val) in lines)
        {
            ly += Write(key, 14, SetupLook.Mint, x + 16, ly, w - 32, bold: true) + 2;
            ly += Write(val, 15, enabled ? SetupLook.Text : SetupLook.Dim, x + 16, ly, w - 32) + 8;
        }
        if (enabled) Hits.Add((r, id, true));
        return h;
    }

    // ---------- 단계별 화면 ----------

    public void Draw(SetupView v)
    {
        g.SmoothingMode = SmoothingMode.AntiAlias; g.TextRenderingHint = TextRenderingHint.AntiAliasGridFit;
        g.Clear(SetupLook.Ink);
        Hits.Clear(); Field = null;
        int idx = Array.IndexOf(Steps.Shown, v.Step);
        Dots(idx < 0 ? 4 : idx);
        switch (v.Step)
        {
            case SetupStep.mode: Mode(v); break;
            case SetupStep.perms: Perms(v); break;
            case SetupStep.model: if (v.Mode == "local") Local(v); else Codex(v); break;
            case SetupStep.voice: Voice(v); break;
            default: TryIt(v); break;
        }
        if (v.OtherApp)
        {
            var r = R(SetupLook.Pad, SetupLook.H - 96, SetupLook.W - SetupLook.Pad * 2, 30);
            using (var p = Round(r, 8 * k)) using (var b = new SolidBrush(Color.FromArgb(46, SetupLook.Coral))) g.FillPath(b, p);
            Write(OtherApp.Notice, 14, SetupLook.Coral, SetupLook.Pad + 12, SetupLook.H - 90, SetupLook.W - SetupLook.Pad * 2 - 24);
        }
    }

    public static string LocalSkill() => "시험 단계입니다. 답이 틀려도 끝났다고 할 수 있으니 결과를 직접 확인하세요.";

    void Mode(SetupView v)
    {
        Title("해조를 어떻게 쓸까요?", "두 가지 중 하나를 고르세요. 나중에 알림 영역 메뉴에서 바꿀 수 있습니다.");
        float w = (SetupLook.W - SetupLook.Pad * 2 - 14) / 2f;
        var a = new[] {
            ("필요한 것", "ChatGPT 계정과 Codex. 로그인은 브라우저에서 직접 합니다."),
            ("화면이 가는 곳", "판단할 때마다 화면 그림이 OpenAI로 갑니다."),
            ("잘하는 정도", "과제 10개를 3번씩, 30번 모두 해냈습니다(2026-12-27 측정).") };
        var b = new[] {
            ("필요한 것", "이 PC에서 모델을 돌리거나, 다른 컴퓨터의 모델 서버 주소."),
            ("화면이 가는 곳", "OpenAI로 가지 않습니다. 이 PC나 고른 서버 안에서만 봅니다."),
            ("잘하는 정도", LocalSkill()) };
        float h = Math.Max(CardHeight(w, a), CardHeight(w, b));
        Card(SetupLook.Pad, y, w, h, "ChatGPT로 쓰기", a, v.Mode == "chatgpt", "mode:chatgpt");
        Card(SetupLook.Pad + w + 14, y, w, h, "로컬로 쓰기", b, v.Mode == "local", "mode:local");
        Buttons(("다음", "next", "primary", v.Mode != null));
        Footnote("작업 중에는 모드를 바꾸지 않습니다.");
    }

    void Perms(SetupView v)
    {
        Title("권한 한 가지", "Windows에서는 마이크만 켭니다. 스위치는 직접 켜 주세요. 앱이 대신 누르지 않습니다.");
        // 왼쪽 목록(한 줄)
        float ly = y;
        var dot = R(SetupLook.Pad, ly + 3, 18, 18);
        if (v.MicOk)
        {
            using (var b = new SolidBrush(SetupLook.Mint)) g.FillEllipse(b, dot);
            using var pen = new Pen(SetupLook.Ink, 2 * k) { StartCap = LineCap.Round, EndCap = LineCap.Round };
            g.DrawLines(pen, new[] { new PointF(dot.X + 4.5f * k, dot.Y + 9 * k), new PointF(dot.X + 8 * k, dot.Y + 12.5f * k), new PointF(dot.X + 13.5f * k, dot.Y + 6 * k) });
        }
        else
        {
            using var pen = new Pen(SetupLook.Mint, 2 * k); g.DrawEllipse(pen, dot);
            using var b = new SolidBrush(SetupLook.Mint); g.FillEllipse(b, RectangleF.Inflate(dot, -5 * k, -5 * k));
        }
        Write("마이크", 17, SetupLook.Text, SetupLook.Pad + 28, ly, 120, bold: true);
        // 오른쪽 설명
        float dx = 228, dw = SetupLook.W - dx - SetupLook.Pad;
        if (!v.MicOk)
        {
            Text("마이크", 21, bold: true, x: dx, w: dw, after: 4);
            Text("말하기 키를 누르는 동안만 녹음합니다. 글로만 쓰면 건너뜁니다.", 15, SetupLook.Dim, x: dx, w: dw, after: 14);
            Text("1. 「설정 열기」를 누르면 Windows 설정의 「개인 정보 및 보안 › 마이크」가 열립니다.", 15, x: dx, w: dw, after: 6);
            Text("2. 「마이크 액세스」와 「데스크톱 앱이 마이크에 액세스하도록 허용」을 켭니다.", 15, x: dx, w: dw, after: 6);
            Text("3. 켜지면 여기 체크가 붙고 다음으로 넘어갈 수 있습니다.", 15, x: dx, w: dw, after: 10);
            Text("앱은 스위치를 켜지 않습니다. 켜졌는지만 확인합니다.", 14, SetupLook.Dim, x: dx, w: dw, after: 10);
            Text("말하지 않고 글로만 쓸 거면 건너뛰어도 됩니다.", 14, SetupLook.Sky, x: dx, w: dw);
            Buttons(("건너뛰기", "skip_mic", "quiet", true), (v.MicOpened ? "설정 다시 열기" : "설정 열기", "open_mic", "primary", true));
        }
        else
        {
            Text("마이크가 켜져 있습니다", 21, bold: true, x: dx, w: dw, after: 6);
            Text("다음으로 모델을 준비합니다.", 15, SetupLook.Dim, x: dx, w: dw);
            Buttons(("다음", "next", "primary", true));
        }
        Footnote("권한은 언제든 설정 › 개인 정보 및 보안 › 마이크에서 끌 수 있습니다.");
    }

    void Codex(SetupView v)
    {
        Title("Codex 확인", "ChatGPT 모드는 이 PC의 Codex로 판단합니다. 로그인은 브라우저에서 직접 합니다. 이 앱은 비밀번호나 토큰을 묻지도 읽지도 않습니다.");
        bool found = v.CodexFound == true;
        Text(v.CodexFound == null ? "…  Codex 찾는 중" : found ? "✓  Codex 찾음" : "✗  Codex 없음", 16, found ? SetupLook.Text : v.CodexFound == null ? SetupLook.Dim : SetupLook.Coral, bold: true, after: 4);
        if (v.CodexFound == false)
            Text("ChatGPT 데스크톱 앱을 설치하면 Codex가 함께 들어옵니다. 설치한 뒤 「다시 확인」을 누르세요.", 15, SetupLook.Dim, x: SetupLook.Pad + 22, after: 14);
        else y += 10;
        if (found)
        {
            var (st, col) = v.CodexState switch
            {
                CodexCheck.State.LoggedIn => ("✓  로그인됨", SetupLook.Text),
                CodexCheck.State.LoggedOut => ("✗  로그인 안 됨", SetupLook.Coral),
                CodexCheck.State.Unknown => ("?  확인 못 함", SetupLook.Sky),
                _ => ("…  확인 중", SetupLook.Dim),
            };
            Text(st, 16, col, bold: true, after: 4);
            if (v.LoggingIn) Text("브라우저에서 로그인을 마치면 저절로 바뀝니다.", 15, SetupLook.Sky, x: SetupLook.Pad + 22);
        }
        var bs = new List<(string, string, string, bool)> { ("다시 확인", "codex_recheck", "secondary", true) };
        if (v.CodexFound == false) bs.Insert(0, ("설치 안내 열기", "codex_get", "secondary", true));
        else if (found && v.CodexState != CodexCheck.State.LoggedIn) bs.Add(("브라우저로 로그인", "codex_login", "secondary", true));
        bs.Add(("다음", "next", "primary", v.CodexState == CodexCheck.State.LoggedIn));
        Buttons(bs.ToArray());
    }

    void Local(SetupView v)
    {
        Title("로컬 모델 준비", "화면 그림은 OpenAI로 가지 않습니다. 막히면 「모르겠다」로 끝내고, ChatGPT로 넘기지 않습니다.");
        float w = (SetupLook.W - SetupLook.Pad * 2 - 14) / 2f;
        var ca = new[] {
            ("이 PC", $"메모리 {v.RamGB:F0} GB · 빈 디스크 {v.DiskGB:F0} GB"),
            ("모델", "아직 준비된 모델이 없습니다. 목록이 나오면 크기·출처·라이선스를 보여 드리고 동의를 받은 뒤 받습니다.") };
        var cb = new[] {
            ("필요한 것", "같은 망의 컴퓨터에서 도는 OpenAI 호환 서버 주소(…/v1)."),
            ("화면이 가는 곳", "그 컴퓨터로 갑니다. 믿을 수 있는 내 컴퓨터만 넣으세요.") };
        float h = Math.Max(CardHeight(w, ca), CardHeight(w, cb));
        Card(SetupLook.Pad, y, w, h, "이 PC에서 돌리기", ca, v.LocalWhere == "this_pc", "where:this_pc");
        Card(SetupLook.Pad + w + 14, y, w, h, "다른 컴퓨터의 서버", cb, v.LocalWhere == "server", "where:server");
        y += h + 16;
        bool ok = false;
        if (v.LocalWhere == "server")
        {
            float fw = SetupLook.W - SetupLook.Pad * 2 - 120;
            var fr = R(SetupLook.Pad, y, fw, 34);
            using (var p = Round(fr, 8 * k))
            {
                using (var b = new SolidBrush(Color.FromArgb(20, 255, 255, 255))) g.FillPath(b, p);
                using var pen = new Pen(SetupLook.Edge, 1 * k); g.DrawPath(pen, p);
            }
            Field = fr;
            // 창에서는 이 자리에 진짜 입력 칸이 올라간다. 보드는 글만 그린다(안쪽 여백 12, 세로 가운데).
            using (var f = F(15)) using (var b = new SolidBrush(v.ServerText.Length > 0 ? SetupLook.Text : SetupLook.Dim))
            using (var sf = new StringFormat { LineAlignment = StringAlignment.Center })
                g.DrawString(v.ServerText.Length > 0 ? v.ServerText : "http://192.0.2.10:8080/v1", f, b, new RectangleF(fr.X + 12 * k, fr.Y, fr.Width - 24 * k, fr.Height), sf);
            Hits.Add((R(SetupLook.W - SetupLook.Pad - 108, y, 108, 34), "server_test", !v.Testing));
            using (var p = Round(R(SetupLook.W - SetupLook.Pad - 108, y, 108, 34), 17 * k))
            {
                using (var b = new SolidBrush(Color.FromArgb(26, 255, 255, 255))) g.FillPath(b, p);
                using var pen = new Pen(SetupLook.Edge, 1 * k); g.DrawPath(pen, p);
            }
            using (var f = F(15, true)) using (var b = new SolidBrush(SetupLook.Text))
            using (var sf = new StringFormat { Alignment = StringAlignment.Center, LineAlignment = StringAlignment.Center })
                g.DrawString(v.Testing ? "시험 중…" : "연결 시험", f, b, R(SetupLook.W - SetupLook.Pad - 108, y, 108, 34), sf);
            y += 44;
            if (v.ServerResult is var (rok, rtext)) Text((rok ? "✓  " : "✗  ") + rtext, 15, rok ? SetupLook.Mint : SetupLook.Coral);
            ok = v.ServerResult?.ok == true;
        }
        else if (v.LocalWhere == "this_pc")
            Text("이 PC에서 돌릴 모델은 다음 판에서 넣습니다. 지금은 「다른 컴퓨터의 서버」를 쓰거나, ChatGPT 모드로 시작하세요.", 13, SetupLook.Sky);
        Buttons(("다음", "next", "primary", ok));
    }

    void Voice(SetupView v)
    {
        Title("받아쓰기", "말로 지시하려면 받아쓰기 모델이 필요합니다. 소리는 이 PC 안에서만 글로 바뀝니다.");
        float w = SetupLook.W - SetupLook.Pad * 2, h;
        if (v.MurdicFound)
            h = Card(SetupLook.Pad, y, w, 0, "말로 지시하기", new[] { ("받아쓰기", "설치할 때 같이 깔린 한국어 받아쓰기 모델(약 250MB)을 씁니다. 그래픽카드 없이 이 PC의 CPU로 돌고, 더 받을 것이 없습니다.") }, v.Voice == "murdic", "voice:murdic");
        else
            h = Card(SetupLook.Pad, y, w, 0, "받아쓰기 모델 없음", new[] { ("다시 설치", "설치 폴더에 받아쓰기 모델이 없습니다. 설치 파일로 다시 깔면 들어옵니다. 지금은 글로만 써도 끝까지 쓸 수 있습니다.") }, false, "voice:none", enabled: false);
        y += h + 12;
        Card(SetupLook.Pad, y, w, 0, "글로만 쓰기", new[] { ("쓰는 법", "말하기 키를 두 번 톡톡 누르거나 알림 영역 메뉴의 「글로 지시하기…」를 누르면 화면 아래에 글 칸이 열립니다. 마이크가 필요 없습니다.") }, v.Voice == "text_only", "voice:text_only");
        Buttons(("다음", "next", "primary", v.Voice == "text_only" || (v.Voice == "murdic" && v.MurdicFound)));
    }

    void TryIt(SetupView v)
    {
        Title("첫 지시 해 보기", v.TextOnly ? "알림 영역의 바다풀 아이콘 › 「글로 지시하기…」에 아래 예를 적어 보세요."
                                              : "오른쪽 Ctrl 키를 누른 채로 말하고, 다 말했으면 떼세요.");
        if (!v.TextOnly)
        {
            var r = R(SetupLook.Pad, y, 140, 88);
            using (var p = Round(r, 12 * k))
            {
                using (var b = new SolidBrush(Color.FromArgb(20, 255, 255, 255))) g.FillPath(b, p);
                using var pen = new Pen(SetupLook.Mint, 2 * k); g.DrawPath(pen, p);
            }
            Write("오른쪽", 13, SetupLook.Dim, SetupLook.Pad + 14, y + 10, 100);
            Write("Ctrl", 30, SetupLook.Text, SetupLook.Pad + 14, y + 36, 120, bold: true);
            Write("누르는 동안 듣고, 떼면 보냅니다.\n멈추려면 Esc를 두 번 누르세요.", 16, SetupLook.Text, SetupLook.Pad + 164, y + 22, 400);
            y += 88 + 22;
        }
        Text("해 볼 말", 13, SetupLook.Mint, bold: true, after: 4);
        Text("「계산기 열어 줘」", 26, bold: true, after: 4);
        Text("앱 하나를 여는 것뿐이라 다른 파일이나 창을 바꾸지 않습니다.", 15, SetupLook.Dim, after: 16);
        Text($"{(v.Connected ? "✓  준비됨" : "…  준비 중")} · 모드: {(v.Mode == "local" ? "로컬" : "ChatGPT")}", 15, v.Connected ? SetupLook.Mint : SetupLook.Dim);
        Buttons(("끝", "finish", "primary", true));
    }

    // ---------- 보드 ----------

    /// 셋업 다섯 장을 한 장에 굽는다(--setup-board). 창을 띄우지 않는다. 예시 상태는 맥 보드와 같은 자리.
    public static void Board(string path, float scale = 1.5f)
    {
        var views = new (string label, SetupView v)[]
        {
            ("1 모드 고르기 (ChatGPT 고름)", new SetupView { Step = SetupStep.mode, Mode = "chatgpt" }),
            ("2 권한: 마이크 (설정을 연 뒤)", new SetupView { Step = SetupStep.perms, MicOpened = true }),
            ("3 모델 준비: 로컬 · 다른 컴퓨터 서버", new SetupView { Step = SetupStep.model, Mode = "local", LocalWhere = "server", ServerText = "http://192.0.2.10:8080/v1", ServerResult = (true, ServerProbe.OkText("KORMo-Web-9B")), RamGB = 64, DiskGB = 120 }),
            ("3' 모델 준비: ChatGPT · Codex", new SetupView { Step = SetupStep.model, Mode = "chatgpt", CodexFound = true, CodexState = CodexCheck.State.LoggedOut, LoggingIn = true }),
            ("4 받아쓰기: 말로 지시하기", new SetupView { Step = SetupStep.voice, Mode = "chatgpt", MurdicFound = true, Voice = "murdic" }),
            ("5 첫 지시 해 보기", new SetupView { Step = SetupStep.tryit, Mode = "chatgpt", Connected = true, Voice = "murdic" }),
        };
        int cols = 3, rows = 2; float gap = 34, head = 34, top = 52;
        int pw = (int)(SetupLook.W * scale), ph = (int)(SetupLook.H * scale);
        int W = (int)(cols * pw + (cols + 1) * gap), H = (int)(top + rows * (ph + head) + rows * gap);
        using var bmp = new Bitmap(W, H, PixelFormat.Format32bppArgb);
        using (var g = Graphics.FromImage(bmp))
        {
            g.Clear(Color.FromArgb(224, 230, 232));
            g.TextRenderingHint = TextRenderingHint.AntiAliasGridFit;
            using var hf = SetupLook.F(15 * scale, true);
            using var lf = SetupLook.F(11 * scale, true);
            g.DrawString("해조 0.3.0-beta11 윈도우 셋업 — 앱의 실제 그리기 코드로 그림 (예시 상태)", hf, Brushes.Black, gap, 14);
            for (int i = 0; i < views.Length; i++)
            {
                float x = gap + (i % cols) * (pw + gap), yy = top + (i / cols) * (ph + head + gap);
                g.DrawString(views[i].label, lf, Brushes.Black, x, yy);
                using var tile = new Bitmap(pw, ph);
                using (var tg = Graphics.FromImage(tile)) new SetupPainter(tg, scale).Draw(views[i].v);
                g.DrawImage(tile, x, yy + head);
            }
        }
        bmp.Save(path, ImageFormat.Png);
    }
}

/// 셋업 창. 그림은 SetupPainter 가 그리고, 주소 칸만 진짜 입력 칸을 올린다.
class SetupForm : Form
{
    public readonly SetupView V = new();
    public Action<string> OnModeChosen;       // 모드를 고르고 「다음」을 눌렀을 때
    public Action OnFinished;
    public Func<bool> Connected = () => false;
    public Func<bool> OtherRunning = () => false;
    readonly TextBox field;
    readonly System.Windows.Forms.Timer poll = new() { Interval = 1000 };
    List<(RectangleF r, string id, bool enabled)> hits = new();
    float k => DeviceDpi / 96f * Look.UiScale;

    public SetupForm(SetupState st, SetupStep start)
    {
        Text = "해조 셋업"; Icon = Glyphs.WindowIcon;
        FormBorderStyle = FormBorderStyle.FixedSingle; MaximizeBox = false; StartPosition = FormStartPosition.CenterScreen;
        DoubleBuffered = true; BackColor = SetupLook.Ink; KeyPreview = true;
        ClientSize = new Size((int)(SetupLook.W * k), (int)(SetupLook.H * k));
        V.Step = start; V.Mode = st.Mode; V.LocalWhere = st.LocalWhere; V.ServerText = st.LocalServer ?? ""; V.Voice = st.Voice;
        V.MurdicFound = VoicePlace.Any();
        V.RamGB = Machine.RamGB; V.DiskGB = Machine.FreeDiskGB;
        field = new TextBox { BorderStyle = BorderStyle.None, BackColor = Color.FromArgb(0x1E, 0x24, 0x28), ForeColor = SetupLook.Text, Visible = false,
                              PlaceholderText = "http://192.0.2.10:8080/v1", Text = V.ServerText };
        field.TextChanged += (_, _) => { V.ServerText = field.Text; V.ServerResult = null; Invalidate(); };
        Controls.Add(field);
        poll.Tick += (_, _) => Tick();
        poll.Start();
        GoTo(start);
    }

    protected override void OnHandleCreated(EventArgs e) { base.OnHandleCreated(e); Look.DarkTitle(Handle); N.ExcludeFromCapture(Handle); }
    protected override void OnFormClosed(FormClosedEventArgs e) { poll.Stop(); base.OnFormClosed(e); }

    protected override void OnPaint(PaintEventArgs e)
    {
        var p = new SetupPainter(e.Graphics, k);
        V.OtherApp = OtherRunning();
        p.Draw(V);
        hits = p.Hits;
        if (p.Field is RectangleF fr)
        {
            using var f = SetupLook.F(15 * k);
            field.Font = f.Clone() as Font;
            int fh = field.PreferredHeight;
            field.Bounds = new Rectangle((int)(fr.X + 12 * k), (int)(fr.Y + (fr.Height - fh) / 2), (int)(fr.Width - 24 * k), fh);   // 안쪽 여백 + 세로 가운데
            if (!field.Visible) field.Visible = true;
        }
        else if (field.Visible) field.Visible = false;
    }

    protected override void OnMouseMove(MouseEventArgs e)
    {
        Cursor = hits.Any(h => h.enabled && h.r.Contains(e.Location)) ? Cursors.Hand : Cursors.Default;
        base.OnMouseMove(e);
    }

    protected override void OnMouseClick(MouseEventArgs e)
    {
        base.OnMouseClick(e);
        var h = hits.LastOrDefault(x => x.enabled && x.r.Contains(e.Location));
        if (h.id != null) Do(h.id);
    }

    void Save(params (string k, JsonNode v)[] kv) { try { SetupState.Save(kv.ToDictionary(x => x.k, x => x.v)); } catch (Exception ex) { Log.W("설정 저장 실패: " + ex.Message); } }

    /// 단계에 들어갈 때 할 일. 다시 켜면 이 단계에서 이어 간다(setup_step).
    void GoTo(SetupStep s)
    {
        V.Step = s;
        if (s != SetupStep.mode && s != SetupStep.done) Save(("setup_step", Steps.Name(s)));
        if (s == SetupStep.perms) V.MicOk = Mic.Check();
        if (s == SetupStep.model && V.Mode != "local") CheckCodex();
        Invalidate();
    }

    void Tick()
    {
        bool dirty = false;
        if (V.Step == SetupStep.perms) { var m = Mic.Check(); if (m != V.MicOk) { V.MicOk = m; dirty = true; } }
        if (V.Step == SetupStep.tryit) { var c = Connected(); if (c != V.Connected) { V.Connected = c; dirty = true; } }
        var o = OtherRunning(); if (o != V.OtherApp) dirty = true;
        if (dirty) Invalidate();
    }

    int codexGen;
    void CheckCodex(bool loop = false)
    {
        int myGen = ++codexGen;
        if (!loop) { V.CodexFound = null; V.CodexState = null; }
        Task.Run(() =>
        {
            var bin = CodexCheck.Find();
            var st = bin == null ? CodexCheck.State.Missing : CodexCheck.Status(bin);
            BeginInvoke(() =>
            {
                if (myGen != codexGen) return;
                V.CodexFound = bin != null; V.CodexState = bin == null ? null : st;
                if (st == CodexCheck.State.LoggedIn) V.LoggingIn = false;
                Invalidate();
                // 브라우저 로그인 중이면 3초마다 다시 본다(로그인 상태의 끝값만 본다)
                if (V.LoggingIn && V.Step == SetupStep.model) { var t = new System.Windows.Forms.Timer { Interval = 3000 }; t.Tick += (_, _) => { t.Stop(); t.Dispose(); if (myGen == codexGen) CheckCodex(true); }; t.Start(); }
            });
        });
    }

    void Do(string id)
    {
        switch (id)
        {
            case "mode:chatgpt": V.Mode = "chatgpt"; break;
            case "mode:local": V.Mode = "local"; break;
            case "open_mic": Mic.OpenSettings(); V.MicOpened = true; break;
            case "skip_mic": GoTo(Steps.Next(SetupStep.perms)); return;
            case "codex_recheck": V.LoggingIn = false; CheckCodex(); return;
            case "codex_get": try { System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo(CodexCheck.DownloadUrl) { UseShellExecute = true }); } catch { } break;
            case "codex_login":
                { var bin = CodexCheck.Find(); if (bin != null) { CodexCheck.StartLogin(bin); V.LoggingIn = true; CheckCodex(true); } break; }
            case "where:this_pc": V.LocalWhere = "this_pc"; V.ServerResult = null; break;
            case "where:server": V.LocalWhere = "server"; break;
            case "server_test":
                {
                    V.Testing = true; var url = V.ServerText;
                    Task.Run(async () => { var r = await ServerProbe.Probe(url); BeginInvoke(() => { V.Testing = false; V.ServerResult = (r.ok, r.text); V.ServerModel = r.model; Invalidate(); }); });
                    break;
                }
            case "voice:murdic": V.Voice = "murdic"; break;
            case "voice:text_only": V.Voice = "text_only"; break;
            case "next": Next(); return;
            case "finish":
                Save(("setup_done", JsonValue.Create(true)), ("setup_step", null));
                V.Step = SetupStep.done;
                OnFinished?.Invoke();
                Close();
                return;
        }
        Invalidate();
    }

    void Next()
    {
        switch (V.Step)
        {
            case SetupStep.mode:
                Save(("mode", JsonValue.Create(V.Mode)));
                OnModeChosen?.Invoke(V.Mode);
                break;
            case SetupStep.model when V.Mode == "local":
                Save(("local_where", JsonValue.Create(V.LocalWhere)), ("local_server", V.LocalWhere == "server" ? JsonValue.Create(ServerProbe.Normalize(V.ServerText)) : null),
                     ("local_model", V.LocalWhere == "server" && V.ServerModel != null ? JsonValue.Create(V.ServerModel) : null));
                OnModeChosen?.Invoke(V.Mode);   // 서버 주소가 바뀌었으니 브레인을 다시 켠다
                break;
            case SetupStep.voice:
                Save(("voice", JsonValue.Create(V.Voice)));
                OnModeChosen?.Invoke(V.Mode);   // 받아쓰기 켜기·끄기가 바뀐다
                break;
        }
        GoTo(Steps.Next(V.Step));
    }
}
