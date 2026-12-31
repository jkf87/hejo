using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;

namespace OsdWin;

/// 상자 모양 확인 보드(맥 UIBoard). 창을 띄우지 않고 그림으로만 그린다(`hejo-win.exe --ui-board <출력.png> [배율]`).
/// 밝은·어두운 바탕 두 칸에 맥 보드와 같은 글: 이름표 1·3·12줄과 긴 줄, 상태 띠 여섯, 결과 창, 확인 창 둘.
/// 그 아래 윈도우판만: 타이핑 칸 셋, 상태 창 네 갈래, 아이콘 메뉴, 앱·작업 표시줄 아이콘. 예시 글은 모두 지어낸 것이다.
static class UiBoard
{
    static readonly string one = "도서관 세미나실 예약은 오후 3시예요";
    static readonly string[] three = { "가장 싼 곳: 바람문구 4,200원", "배송비까지 합치면 6,700원", "내일 오후에 도착해요" };
    static readonly string longLine = "이번 주 토요일 오전 열 시에 동네 도서관 세미나실에서 독서 모임이 열리고, 끝나면 근처 빵집에 들러 다음 달에 읽을 책을 함께 고르기로 했어요";
    static readonly string[] twelve = { "장보기 목록 12가지를 메모에 적었어요", "우유 1팩", "달걀 10구", "식빵 한 봉지", "사과 4개", "양파 3개",
                                        "두부 2모", "건전지 AA 4개", "주방 세제 리필", "키친타월 6롤", "현미 4kg — 지난번보다 1,200원 쌈", "고양이 사료 2kg" };
    static readonly (string, HudKind)[] huds =
    {
        ("듣는 중 · " + Look.TalkKeyName("right_control") + " 떼면 보냄", HudKind.Listening),
        ("생각 중…", HudKind.Thinking),
        ("메모 앱을 열고 장보기 목록을 적는 중 — 우유, 달걀, 식빵, 사과, 양파, 두부, 건전지, 세제까지 아주 길게 이어지는 지시문", HudKind.Acting),
        ("끝났어요.", HudKind.Done),
        ("앱을 찾지 못했어요.", HudKind.Fail),
        ("멈췄어요", HudKind.Stopped),
    };
    static readonly string result = string.Join("\n", new[]
    {
        "지난주 독서 모임 메모를 정리했어요(지어낸 예시).", "",
        "1. 다음 모임: 1월 10일 토요일 오전 10시, 동네 도서관 세미나실", "2. 읽을 책: 『바다로 간 우체부』 1~4장", "3. 발제: 민트반 두 사람이 나눠 맡기로 함",
        "4. 간식: 빵집 쿠폰 3장이 남아 있음", "5. 회비: 한 사람 5,000원, 12월분까지 모두 걷힘", "6. 다음 달 후보 책 세 권을 투표로 고름",
        "7. 주차는 도서관 뒤편 공영 주차장(2시간 무료)", "8. 늦는 사람은 단톡이 아니라 문자로 알리기", "9. 사진은 공유 앨범에만 올리기",
        "10. 봄 소풍 장소 후보: 호수 공원, 식물원", "11. 새 회원 안내문은 다음 모임 전에 다시 씀", "12. 출석부는 종이 대신 표 문서로 옮김", "13. 다음 정리 담당: 돌아가며 맡음",
    });
    static readonly string confirmSend = "[보내기] 받는 곳: 동네 독서 모임\n보낼 글: 이번 주 토요일 열 시, 도서관 세미나실에서 만나요. 늦으면 먼저 시작할게요! 간식은 제가 챙겨 갈게요.\n보낼까요?";
    static readonly string confirmOther = "[삭제] 다운로드 폴더의 임시 파일 12개 — 실행할까요?";
    static readonly string fail = "실패: 메모 앱이 응답하지 않아 목록을 적지 못했어요. 메모 앱을 한 번 열어 둔 뒤 다시 시켜 주세요.";

    // 검토 보드에서는 사용자 파일·실제 마이크 권한을 읽지 않는다.
    public static StatusInfo[] StatusCases()
    {
        var ready = new StatusInfo("chatgpt", true, "오른쪽 Ctrl", false, @"%LOCALAPPDATA%\hejo\config.json", @"%LOCALAPPDATA%\hejo\app.log");
        return new[]
        {
            ready,
            ready with { Mode = null, Connected = false, ConfirmDelete = true, TextOnly = true },
            ready with { MicAllowed = false, ConfirmDelete = true, StartedHere = true },
            ready with
            {
                Mode = "local", Connected = false, Model = "KORMo-Web-9B", VoiceReady = false,
                ConfigPath = @"C:\Example\해조\Documents\아주 긴 폴더 이름\해조 설정과 기록\config.json",
                LogPath = @"C:\Example\해조\Documents\아주 긴 폴더 이름\해조 설정과 기록\app.log",
            },
        };
    }

    /// part: "all"(기본) 또는 "core"(상태 띠·이름표·결과·확인 네 가지, 맥 보드와 같은 높이).
    public static int Render(string path, float scale = 1, string part = "all")
    {
        const float colW = 1260, pad = 40, k = 1;
        bool core = part == "core";
        var cards = core ? Array.Empty<StatusPaint>() : StatusCases().Select(info => new StatusPaint(info, k)).ToArray();
        const float titleBar = 40, cardGap = 40, statusTop = 2860;
        float H = core ? 2080 : statusTop + cards.Chunk(2).Sum(row => row.Max(c => c.Height) + titleBar + cardGap) + pad;
        using var bmp = new Bitmap((int)(colW * 2 * scale), (int)(H * scale), PixelFormat.Format32bppArgb);
        using var g = Graphics.FromImage(bmp);
        Look.Prep(g);
        g.ScaleTransform(scale, scale);
        for (int col = 0; col < 2; col++)
        {
            bool dark = col == 1;
            float x0 = col * colW;
            Backdrop(g, new RectangleF(x0, 0, colW, H), dark);
            Title(g, dark ? "어두운 화면" : "밝은 화면", x0 + pad, 24, 22, dark);
            float y = 76;
            y = Block(g, new[] { one }, x0 + pad, y, k) + 28;
            y = Block(g, new[] { longLine }, x0 + pad, y, k) + 28;
            y = Block(g, three, x0 + pad, y, k) + 36;
            float y12 = y, bottom12 = Block(g, twelve, x0 + pad, y12, k);
            float hx = x0 + pad + LabelCard.Block(twelve, k).Width + 40, hy = y12;
            foreach (var (t, kind) in huds)
            {
                var sz = HudPaint.Size(t, kind, k);
                float w = Math.Min(sz.Width, x0 + colW - pad - hx);
                var r = new RectangleF(hx, hy, w, sz.Height);
                Look.Shadow(g, r, r.Height / 2, k, blur: 14, dy: 3, alpha: 0.26f);
                HudPaint.Paint(g, r, t, kind, k);
                hy += sz.Height + 18;
            }
            y = Math.Max(bottom12, hy) + 40;
            var rs = ResultPaint.Default(k);
            ResultPaint.Paint(g, new RectangleF(x0 + pad, y, rs.Width, rs.Height), result, true, k);
            var c1 = ConfirmLayout.Make(confirmSend, k);
            float cx = x0 + pad + rs.Width + 40;
            c1.Paint(g, new PointF(cx, y));
            float y2 = Math.Max(y + rs.Height, y + c1.H) + 40;
            var c2 = ConfirmLayout.Make(confirmOther, k);
            c2.Paint(g, new PointF(cx, y2));
            ResultPaint.Paint(g, new RectangleF(x0 + pad, y2, rs.Width, MathF.Round(200 * k)), fail, false, k);
            if (core) continue;

            // ---- 윈도우판만 ----
            float ye = Math.Max(y2 + c2.H, y2 + 200 * k) + 70, ty = ye;
            var states = new (string name, string text, string status, bool working)[]
            {
                ("타이핑 칸 — 빈 칸", "", "", false),
                ("타이핑 칸 — 긴 글(네 줄에서 멈추고 넘치면 칸 안에서 넘김)", longLine + " 그리고 모임 공지 글도 단톡에 올릴 수 있게 미리 써 두고, 지난달 회비 정리표도 열어서 빠진 사람이 있는지 봐 줘. 다 되면 결과를 한 줄로 알려 주고, 다음 달 모임 날짜 후보도 두세 개 골라 줘.", "", false),
                ("타이핑 칸 — 일하는 중(이어서 지시)", "아니, 메모 말고 노트 앱에 적어 줘", "메모 앱을 열고 장보기 목록을 적는 중", true),
            };
            foreach (var (name, text, status, working) in states)
            {
                Title(g, name, x0 + pad, ty, 15, dark);
                ty += 28;
                ty += AskPaint.Paint(g, new PointF(x0 + pad, ty), text, status, working, k).Height + 30;
            }
            float sx = x0 + pad + AskPaint.Width(k) + 40;
            Title(g, "바다풀 아이콘 메뉴 · 모드 바꾸기", sx, ye, 15, dark);
            var menuSize = Menu(g, new PointF(sx, ye + 30), k);
            float my = Math.Max(ty, ye + 30 + menuSize.Height + 30);
            Title(g, "알림 영역 · 16, 24, 32, 48px", x0 + pad, my, 15, dark);
            Tray(g, new PointF(x0 + pad, my + 30));
            Title(g, "해조 앱 · 32px 이하 전용 그림과 기본 그림", sx, my, 15, dark);
            float ax = sx;
            foreach (int px in new[] { 16, 24, 32, 48, 64, 128 })
            {
                using var icon = Glyphs.AppBitmap(px);
                g.DrawImage(icon, new RectangleF(ax, my + 112 - px / 2, px, px));
                ax += px + 20;
            }

            float sy = statusTop;
            foreach (var pair in cards.Chunk(2))
            {
                float left = x0 + (colW - pair.Sum(c => c.Width) - cardGap) / 2;
                foreach (var card in pair)
                {
                    var r = new RectangleF(left, sy, card.Width, card.Height + titleBar);
                    Look.Card(g, r, 8, k, solid: true);
                    // 보드용 Windows 제목 막대. 실제 창은 시스템의 닫기·최소화 단추를 쓴다.
                    using var icon = Glyphs.AppBitmap(20);
                    g.DrawImage(icon, new RectangleF(left + 14, sy + 10, 20, 20));
                    Look.Line(g, "해조 상태", Look.Font(16, Wt.Semi), Look.Text, left + 40, sy, titleBar);
                    using var pen = new Pen(Look.Rule);
                    g.DrawLine(pen, left, sy + titleBar, r.Right, sy + titleBar);
                    using var control = new Pen(Look.Text, 1.5f);
                    g.DrawLine(control, r.Right - 122, sy + 20, r.Right - 110, sy + 20);
                    g.DrawRectangle(pen, r.Right - 75, sy + 15, 10, 10);
                    g.DrawLine(control, r.Right - 29, sy + 15, r.Right - 19, sy + 25);
                    g.DrawLine(control, r.Right - 29, sy + 25, r.Right - 19, sy + 15);
                    card.Paint(g, new PointF(left, sy + titleBar));
                    left += card.Width + cardGap;
                }
                sy += pair.Max(c => c.Height) + titleBar + cardGap;
            }
        }
        bmp.Save(path, ImageFormat.Png);
        Console.WriteLine($"board {bmp.Width}x{bmp.Height} font={(Look.Pretendard ? "Pretendard" : "Malgun Gothic")} → {path}");
        return 0;
    }

    static float Block(Graphics g, IList<string> lines, float x, float y, float k)
    {
        var sz = LabelCard.Block(lines, k);
        LabelCard.DrawBlock(g, lines, new PointF(x, y), k);
        return y + sz.Height;
    }

    static void Title(Graphics g, string s, float x, float y, float size, bool dark)
    {
        var f = Look.Font(size, size > 18 ? Wt.Bold : Wt.Semi);
        using var b = new SolidBrush(dark ? Color.White : Color.Black);
        g.DrawString(s, f, b, x, y, Look.TF);
    }

    /// 바탕: 앱 창 흉내(줄 무늬) + 사진 같은 색 띠(맥 보드와 같은 값).
    static void Backdrop(Graphics g, RectangleF r, bool dark)
    {
        using (var b = new SolidBrush(dark ? Color.FromArgb(28, 31, 36) : Color.FromArgb(232, 237, 240))) g.FillRectangle(b, r);
        var win = RectangleF.Inflate(r, -20, -60); win.Offset(0, 20);
        using (var b = new SolidBrush(dark ? Color.FromArgb(43, 48, 54) : Color.White)) g.FillRectangle(b, win);
        using (var b = new SolidBrush(dark ? Color.FromArgb(69, 77, 84) : Color.FromArgb(204, 204, 204)))
            for (int i = 0; i < (int)(win.Height / 34); i++)
                g.FillRectangle(b, win.X + 30, win.Y + 30 + i * 34, win.Width * (i % 4 == 3 ? 0.42f : 0.86f), 10);
        var band = new RectangleF(r.Right - 360, r.Y + 300, 320, 900);
        var (c1, c2) = dark ? (Color.FromArgb(64, 46, 102), Color.FromArgb(13, 77, 89)) : (Color.FromArgb(255, 224, 115), Color.FromArgb(140, 204, 250));
        using var lg = new LinearGradientBrush(new PointF(band.Left, band.Top), new PointF(band.Right, band.Bottom), c1, c2);
        g.FillRectangle(lg, band);
    }

    /// 아이콘 메뉴 그림(DarkMenu 와 같은 색·줄 높이). 항목 이름과 순서는 App 메뉴 그대로.
    static SizeF Menu(Graphics g, PointF o, float k)
    {
        var f = Look.Font(14.5f * k);
        float ih = MathF.Ceiling(Look.LineH(f)) + 12 * k + 4, sep = 9 * k, W = 290 * k, margin = 30 * k;
        var items = new (string t, bool enabled, bool sub, bool hover)[]
        {
            ("상태: idle", false, false, false), ("모드: ChatGPT", false, false, false), ("모드 바꾸기", true, true, false),
            ("삭제 전에 묻기", true, false, false), ("글로 지시하기…", true, false, true), ("셋업 다시 열기", true, false, false), ("-", true, false, false),
            ("멈춤 (Esc 두 번)", true, false, false), ("상태 창 열기", true, false, false), ("설정 파일 열기", true, false, false),
            ("-", true, false, false), ("해조 끝내기", true, false, false),
        };
        float H = 12 * k + items.Sum(i => i.t == "-" ? sep : ih);
        float subY = 0;
        Panel(g, new RectangleF(o.X, o.Y, W, H));
        float y = o.Y + 6 * k;
        foreach (var (t, en, sub, hover) in items)
        {
            if (t == "-") { using var p = new Pen(DarkMenu.Sep); g.DrawLine(p, o.X + 10, y + sep / 2, o.X + W - 10, y + sep / 2); y += sep; continue; }
            if (hover) { using var path = Look.Round(new RectangleF(o.X + 4, y + 1, W - 8, ih - 2), 8); using var b = new SolidBrush(DarkMenu.Hover); g.FillPath(b, path); }
            Look.Line(g, t, f, en ? Look.Text : Look.DimSolid, o.X + margin + 4 * k, y, ih);
            if (sub)
            {
                subY = y;
                using var b = new SolidBrush(Look.DimSolid);
                float ax = o.X + W - 18 * k, ay = y + ih / 2;
                g.FillPolygon(b, new[] { new PointF(ax, ay - 4 * k), new PointF(ax + 4 * k, ay), new PointF(ax, ay + 4 * k) });
            }
            y += ih;
        }
        // 펼친 하위 메뉴: ChatGPT로 쓰기(표시) · 로컬로 쓰기
        float sx = o.X + W - 4, sh = 12 * k + ih * 2;
        Panel(g, new RectangleF(sx, subY - 6 * k, 200 * k, sh));
        float yy = subY;
        foreach (var (t, check) in new[] { ("ChatGPT로 쓰기", true), ("로컬로 쓰기", false) })
        {
            if (check)
            {
                float s = 16 * k, cx = sx + (margin - s) / 2 + 2, cy = yy + (ih - s) / 2;
                using var pen = new Pen(Look.Mint, Math.Max(1.6f, s * 0.13f)) { StartCap = LineCap.Round, EndCap = LineCap.Round, LineJoin = LineJoin.Round };
                g.DrawLines(pen, new[] { new PointF(cx + s * 0.18f, cy + s * 0.52f), new PointF(cx + s * 0.42f, cy + s * 0.74f), new PointF(cx + s * 0.84f, cy + s * 0.28f) });
            }
            Look.Line(g, t, f, Look.Text, sx + margin + 4 * k, yy, ih);
            yy += ih;
        }
        return new SizeF(W, H);
    }
    static void Panel(Graphics g, RectangleF r)
    {
        Look.Shadow(g, r, 2, 1, blur: 10, dy: 3, alpha: 0.25f);
        using (var b = new SolidBrush(Look.InkSolid)) g.FillRectangle(b, r);
        using var p = new Pen(DarkMenu.Border); g.DrawRectangle(p, r.X, r.Y, r.Width - 1, r.Height - 1);
    }

    /// 작업 표시줄 흉내(밝은·어두운) 위에 네 상태 아이콘.
    static void Tray(Graphics g, PointF o)
    {
        var states = new[] { ("idle", "쉼"), ("listening", "듣는 중"), ("thinking", "생각 중"), ("acting", "움직이는 중") };
        float y = o.Y;
        foreach (var (bg, name) in new[] { (Color.FromArgb(243, 243, 243), "밝은 작업 표시줄"), (Color.FromArgb(32, 32, 32), "어두운 작업 표시줄") })
        {
            var strip = new RectangleF(o.X, y, 470, 140);
            using (var b = new SolidBrush(bg)) g.FillRectangle(b, strip);
            var tc = bg.R > 128 ? Color.Black : Color.White;
            Look.Line(g, name, Look.Font(14, Wt.Semi), tc, o.X + 10, y + 4, 18);
            float x = o.X + 12;
            foreach (var (st, label) in states)
            {
                float yy = y + 30;
                foreach (var px in new[] { 16, 24, 32 })
                {
                    using var ic = Glyphs.TrayBitmap(st, px);
                    var old = g.InterpolationMode; g.InterpolationMode = InterpolationMode.NearestNeighbor;
                    g.DrawImage(ic, new RectangleF(x, yy, px, px));
                    g.InterpolationMode = old;
                    x += px + 6;
                }
                using (var big = Glyphs.TrayBitmap(st, 48)) g.DrawImage(big, new RectangleF(x - 80, yy + 36, 48, 48));
                Look.Line(g, label, Look.Font(14), tc, x - 85, yy + 86, 20);
                x += 22;
            }
            y += 150;
        }
    }
}
