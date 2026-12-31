using System.Drawing;
using System.Drawing.Imaging;
using System.Reflection;
using System.Windows.Forms;

namespace OsdWin;

/// 화면 모양 시험(`--selftest look`). 창은 만들기만 하고 띄우지 않는다. 화면·입력을 건드리지 않는다.
static class SelfTestLook
{
    static int fails, total;
    [System.Runtime.InteropServices.DllImport("user32.dll", EntryPoint = "SendMessageW")] static extern IntPtr SendMsg(IntPtr h, int m, IntPtr w, IntPtr l);
    static void Check(bool ok, string name) { total++; if (!ok) fails++; Console.WriteLine((ok ? "ok   " : "FAIL ") + name); }
    static string Ko(int n) => string.Concat(Enumerable.Range(0, n).Select(i => i % 7 == 6 ? ' ' : "가나다라마바사아자차카타파하"[i % 14]));

    public static int Run()
    {
        Log.Test = true;
        Environment.SetEnvironmentVariable("HEJO_DRYRUN", "1");
        Application.EnableVisualStyles();

        // 글꼴
        var asm = typeof(Look).Assembly;
        Check(Look.FontFiles.All(f => asm.GetManifestResourceStream("font." + f) != null), "글꼴: Pretendard 세 굵기가 앱 안에 들어 있음");
        Check(Look.Pretendard && Look.Font(20, Wt.Semi).FontFamily.Name == "Pretendard SemiBold" && Look.Font(20, Wt.Bold).Bold, "글꼴: 시스템에 설치하지 않고 불러 씀(Regular·SemiBold·Bold)");

        // 배율·키 이름
        Check(Look.ClampScale(0.5) == 0.8f && Look.ClampScale(3) == 1.6f && Look.ClampScale(double.NaN) == 1 && Look.ClampScale(1.25) == 1.25f, "ui_scale: 0.8~1.6 으로 묶음, 이상한 값은 1");
        Check(Look.TalkKeyName("right_control") == "오른쪽 Ctrl" && Look.TalkKeyName("right_alt") == "오른쪽 Alt" && Look.TalkKeyName("f13") == "F13" && Look.TalkKeyName("vk:165") == "키 코드 165",
              "말하기 키 이름: right_control → 「오른쪽 Ctrl」");
        Check(App.HudFor("listening") == HudKind.Listening && App.HudFor("acting") == HudKind.Acting && App.HudFor("finish") == HudKind.Done && App.HudFor("error") == HudKind.Fail && App.HudFor("x") == HudKind.Thinking,
              "상태 띠 종류: 브레인 상태 → 아이콘");

        // 글 길이마다 폭·줄 수(100%)
        {
            int[] lens = { 1, 10, 20, 40, 80, 200 };
            var lines = lens.Select(n => LabelCard.Lines(Ko(n), false, true, 1).Count).ToArray();
            var widths = lens.Select(n => LabelCard.Size(Ko(n), false, true, 1).Width).ToArray();
            Console.WriteLine("     이름표 글자 수→줄 수·폭: " + string.Join(", ", lens.Select((n, i) => $"{n}자 {lines[i]}줄 {widths[i]:0}")));
            Check(lines[0] == 1 && lines[1] == 1 && lines[2] == 1 && lines[5] == 2 && widths.Zip(widths.Skip(1)).All(p => p.First <= p.Second + 0.5f) && widths.Max() <= LabelCard.MaxWidth(1),
                  "이름표: 짧은 글은 한 줄, 긴 글은 두 줄, 폭은 글 길이에 따라 늘고 660 을 넘지 않음");
            var hw = lens.Select(n => HudPaint.Size(Ko(n), HudKind.Acting, 1).Width).ToArray();
            Console.WriteLine("     상태 띠 글자 수→폭: " + string.Join(", ", lens.Select((n, i) => $"{n}자 {hw[i]:0}")));
            Check(hw.Zip(hw.Skip(1)).All(p => p.First <= p.Second + 0.5f) && hw[0] < hw[3] && hw[5] == HudPaint.Size(Ko(2000), HudKind.Acting, 1).Width, "상태 띠: 폭이 글 길이에 맞고, 긴 글은 상한(글 560)에서 멈춤");
            Check(HudPaint.Size("끝났어요.", HudKind.Done, 1).Width < HudPaint.Size("끝났어요.", HudKind.Thinking, 1).Width, "상태 띠: 일하는 중에만 「Esc 두 번 멈춤」 자리");
        }

        CheckHeadlines();

        // 배율 네 가지(100·125·150·200%)와 ui_scale 0.8·1.6 에서 글 잘림 0
        foreach (var k in new[] { 0.8f, 1f, 1.25f, 1.5f, 1.6f, 2f, 3.2f })
        {
            int cut = 0;
            void Fits(string s, Font f, float w) { if (Look.Width(s, f) > w + 0.5f) { cut++; Console.WriteLine($"     넘침 k={k}: {s} ({Look.Width(s, f):0.0} > {w:0.0})"); } }
            // 이름표
            foreach (var t in new[] { "도서관 세미나실 예약은 오후 3시예요", "이번 주 토요일 오전 열 시에 동네 도서관 세미나실에서 독서 모임이 열리고, 끝나면 근처 빵집에 들러 다음 달에 읽을 책을 함께 고르기로 했어요", Ko(400), "현미 4kg — 지난번보다 1,200원 쌈" })
                foreach (var close in new[] { true, false })
                    foreach (var l in LabelCard.Lines(t, close, true, k)) Fits(l, LabelCard.Font(k), LabelCard.TextWidth(close, k));
            bool vert = LabelCard.LineH(k) >= Look.LineH(LabelCard.Font(k)) && LabelCard.CloseRect(LabelCard.Size("가", true, true, k), k).Right <= LabelCard.Size("가", true, true, k).Width;
            // 상태 띠
            foreach (var kind in Enum.GetValues<HudKind>())
                foreach (var t in new[] { "끝났어요.", Ko(300) })
                {
                    var sz = HudPaint.Size(t, kind, k);
                    Fits(HudPaint.Shown(t, kind, k, sz.Width), HudPaint.TextFont(k), HudPaint.TextRoom(kind, k, sz.Width));
                }
            // 확인 창
            foreach (var t in new[] { "[보내기] 받는 곳: 동네 독서 모임\n보낼 글: " + Ko(500) + "\n보낼까요?", "[삭제] " + Ko(400) + " — 실행할까요?", "[보내기] 받는 곳: " + Ko(90) + "\n보낼 글: 짧은 글\n보낼까요?" })
            {
                var L = ConfirmLayout.Make(t, k);
                float P = MathF.Round(26 * k), inner = L.W - P * 2;
                foreach (var (ls, f, c, x, y, lh) in L.Texts) foreach (var l in ls) Fits(l, f, L.W - x - P + 0.5f);
                Fits(L.AllowTitle, Look.Font(17 * k, Wt.Bold), L.Allow.Width - 16 * k);
                Fits(ConfirmText.DenyTitle, Look.Font(17 * k, Wt.Semi), L.Deny.Width - 16 * k);
                vert &= L.Allow.Bottom <= L.H && L.Deny.X > 0 && L.X.Right <= L.W && L.Texts.All(q => q.lh >= Look.LineH(q.f));
            }
            // 결과 창
            var rs = ResultPaint.Default(k);
            Fits("복사됨", ResultPaint.CopyFont(k), ResultPaint.CopyR(rs.Width, rs.Height, k).Width - 36 * k);
            Fits("해조 · 실패", ResultPaint.HeadFont(k), ResultPaint.CloseR(rs.Width, k).X - 56 * k);
            vert &= ResultPaint.TextR(rs.Width, rs.Height, k).Height > 100 * k && ResultPaint.TextR(rs.Width, 200 * k, k).Height > 40 * k;
            // 타이핑 칸
            Fits(AskPaint.Placeholder, AskPaint.TextFont(k), AskPaint.Width(k) - AskPaint.Pad(k) * 2);
            Fits(AskPaint.PlaceholderWorking, AskPaint.TextFont(k), AskPaint.Width(k) - AskPaint.Pad(k) * 2);
            Fits(AskPaint.Hint, AskPaint.StatusFont(k), AskPaint.Width(k) - AskPaint.Pad(k) * 2 - 14 * k);
            CheckStatusLayout(k);
            float width = 360 * k;
            var shown = HudPaint.Shown(Ko(300) + "\n다음 줄", HudKind.Acting, k, width);
            Fits(shown, HudPaint.TextFont(k), HudPaint.TextRoom(HudKind.Acting, k, width));
            vert &= shown.EndsWith("…") && !shown.Contains('\n') && HudPaint.TextX(k) + Look.Width(shown, HudPaint.TextFont(k))
                    + Look.Width(HudPaint.HintText, HudPaint.HintFont(k)) + 44 * k <= width;
            Check(cut == 0 && vert, $"배율 {k * 100:0}%: 이름표·상태 띠·확인·결과·타이핑 칸·상태 창 글이 칸을 넘지 않음(넘침 {cut})");
        }

        // 사람 클릭 판정
        {
            var gb = new GuardedButton("allow"); int ran = 0; gb.Action = () => ran++;
            gb.FromApp = () => true; bool a1 = gb.Press();
            gb.FromApp = () => false; bool a2 = gb.Press();
            Check(!a1 && gb.Rejected == 1 && a2 && ran == 1, "확인 단추: 앱이 만든 클릭은 막고 사람 클릭만 받음");

            int answered = 0;
            using var cf = new ConfirmForm("[보내기] 받는 곳: 동네 독서 모임\n보낼 글: 만나요\n보낼까요?", 1, () => true);
            cf.Allow.Action = () => answered++;
            PointF Mid(RectangleF r) => new(r.X + r.Width / 2, r.Y + r.Height / 2);
            Check(cf.L.Hit(Mid(cf.L.Allow)) == "allow" && cf.L.Hit(Mid(cf.L.Deny)) == "deny" && cf.L.Hit(Mid(cf.L.X)) == "x" && cf.L.Hit(new PointF(5, 5)) == null && cf.L.AllowTitle == "보내기",
                  "확인 창: 보내기·하지 않기·X 자리, 바탕은 단추가 아님");
            Check(!cf.Button("allow").Press() && answered == 0, "확인 창: 앱이 만든 클릭으로는 보내지 않음");
            Check(cf.EatsKey(Keys.Enter) && cf.EatsKey(Keys.Space) && cf.EatsKey(Keys.Y) && cf.EatsKey(Keys.Escape) && cf.Controls.Count == 0, "확인 창: 키로 답하지 않음(Enter·Space·Y·Esc 모두 먹음, 누를 수 있는 컨트롤 없음)");
            Check((cf.ExStyleFlags & Look.ExNoActivate) != 0 && (cf.ExStyleFlags & Look.ExTransparent) == 0, "확인 창: 초점을 뺏지 않고, 클릭은 받음");

            using var rf = new ResultForm(1); int closed = 0; rf.OnClose = () => closed++;
            _ = rf.Handle;
            const string original = "정리했어요.\n\n1. 다음 모임\n2. 읽을 책";
            rf.Set(original, true);
            Check(rf.ShownText == original, "결과 창: 첫 문단·목록 여백을 조절해도 복사할 원문과 빈 줄이 유지됨");
            BoxClick.FromApp = () => true; bool r1 = rf.Press("x");
            BoxClick.FromApp = () => false; bool r2 = rf.Press("x");
            rf.SetActive(false); bool r3 = rf.Press("x");
            Check(!r1 && r2 && !r3 && closed == 1 && rf.Ignored == 2, "결과 창 X: 사람 클릭만, 작업 중에는 눌리지 않음");
            Check((Look.ExStyle(rf.Handle) & Look.ExTransparent) != 0, "결과 창: 작업 중에는 클릭이 통과");
            rf.SetActive(true);
            Check((Look.ExStyle(rf.Handle) & Look.ExTransparent) == 0, "결과 창: 끝나면 다시 클릭을 받음");
            var swa = rf.GetType().GetProperty("ShowWithoutActivation", BindingFlags.NonPublic | BindingFlags.Instance)?.GetValue(rf) as bool?;
            Check(swa == true, "결과 창: 뜰 때 앞 창의 초점을 뺏지 않음");

            // 결과 창 스크롤 다섯 가지(휠·터치패드·막대 끌기·막대 빈 곳·키)
            {
                using var sf = new ResultForm(1); _ = sf.Handle;
                sf.PlaceCard(new Rectangle(100, 100, 560, 400)); sf.Set(SelfTest.Korean(3000), true); sf.PerformLayout();
                int max = sf.MaxScroll; float lp = sf.LinePx;
                sf.ScrollTo(0); SendMsg(sf.Controls[0].Handle, 0x020A, (IntPtr)(-120 << 16), IntPtr.Zero);
                int w1 = sf.ScrollY;
                Console.WriteLine($"     결과 창 3000자: 끝까지 {max}px, 휠 한 칸 {w1}px = {w1 / lp:0.0}줄");
                Check(max > 0 && w1 > 0 && Math.Abs(w1 - SystemInformation.MouseWheelScrollLines * lp) <= 2, "결과 창 스크롤: 휠 한 칸에 시스템 설정 줄 수만큼(막대를 숨겨도)");
                sf.ScrollTo(0); for (int i = 0; i < 12; i++) sf.Wheel(-10);
                Check(Math.Abs(sf.ScrollY - 12 * 10 / 120f * SystemInformation.MouseWheelScrollLines * lp) <= 2, "결과 창 스크롤: 터치패드의 잘게 나뉜 휠도 모아서 굴림");
                sf.ScrollTo(0); var t0 = sf.Thumb().Value;
                Check(sf.BarHit.Width >= 16 && ResultPaint.BarW(1) is >= 6 and <= 10, "결과 창 막대: 보이는 폭 8px 안팎, 잡히는 폭 16px 이상");
                var mid = new Point((int)(t0.X + t0.Width / 2), (int)(t0.Y + 5));
                sf.BarDown(mid); sf.BarDrag(new Point(mid.X, mid.Y + 60)); sf.BarUp();
                int sd1 = sf.ScrollY;
                Check(sd1 > 0, "결과 창 스크롤: 막대 손잡이를 끌면 따라 움직임");
                sf.ScrollTo(0); var t1 = sf.Thumb().Value; sf.BarDown(new Point((int)(t1.X + 4), (int)(sf.BarHit.Bottom - 4))); sf.BarUp();
                Check(sf.ScrollY > lp * 3, "결과 창 스크롤: 막대 빈 곳을 누르면 한 쪽 넘어감");
                sf.ScrollTo(0); sf.ScrollKey(Keys.Down); int k1 = sf.ScrollY; sf.ScrollKey(Keys.PageDown); int k2 = sf.ScrollY; sf.ScrollKey(Keys.End); int k3 = sf.ScrollY; sf.ScrollKey(Keys.Up); int k4 = sf.ScrollY; sf.ScrollKey(Keys.Home);
                Check(Math.Abs(k1 - lp) <= 2 && k2 > k1 + lp && k3 == max && k4 < k3 && sf.ScrollY == 0, "결과 창 스크롤: 위아래·PageUp/Down·Home/End 키");
                // 끝난 뒤 눌림·작업 중에도 눌림·앱이 누를 자리면 비킴
                var rw = new ResultWindow(); rw.Show("가", true);
                rw.Working = true; bool wAct = rw.Form.Active;
                bool cov = rw.Covers(new PointF(rw.Form.Card.X + 30, rw.Form.Card.Y + 30)); rw.Yield();
                bool through = (Look.ExStyle(rw.Form.Handle) & Look.ExTransparent) != 0;
                rw.Working = false;
                Check(wAct && cov && through && rw.Form.Active && (Look.ExStyle(rw.Form.Handle) & Look.ExTransparent) == 0,
                      "결과 창: 작업 중에도 눌리고, 앱이 누를 자리면 그 작업 동안만 통과, 끝나면 언제나 눌림");
                rw.Form.HideNow(); rw.Form.Back.Dispose(); rw.Form.Dispose();
            }
            // 1024x768 에서 타이핑 칸과 겹치지 않음
            {
                var wa = new Rectangle(0, 0, 1024, 728);
                var def = ResultPaint.Default(1); var res = new Rectangle((int)(wa.Right - def.Width - 16), 16, (int)def.Width, (int)def.Height);
                var ask4 = new Rectangle(232, 728 - 72 - 170, 560, 170);   // 네 줄로 늘어난 칸
                var low = new Rectangle(300, 300, (int)def.Width, (int)def.Height);   // 사람이 아래로 끌어 둔 결과 창
                var ar1 = ResultWindow.AvoidRect(res, ask4, wa, 12, (int)ResultPaint.MinHeight(1));
                var ar2 = ResultWindow.AvoidRect(low, ask4, wa, 12, (int)ResultPaint.MinHeight(1));
                var big = ResultWindow.AvoidRect(new Rectangle(0, 0, 1024, 728), ask4, wa, 12, (int)ResultPaint.MinHeight(1));
                Console.WriteLine($"     1024x768: 기본 {ar1}, 끌어 둔 것 {ar2}, 큰 것 {big}");
                Check(!ar1.IntersectsWith(ask4) && !ar2.IntersectsWith(ask4) && !big.IntersectsWith(ask4) && wa.Contains(ar2) && ar2.Height >= ResultPaint.MinHeight(1) && ar2.Width == low.Width,
                      "결과 창: 1024x768 에서 타이핑 칸과 겹치면 위로 비키거나 높이를 줄임");
                Check(ResultWindow.AvoidRect(res, new Rectangle(232, 600, 560, 56), new Rectangle(0, 0, 1920, 1040), 12, 220) == res, "결과 창: 겹치지 않으면 그대로");
            }

            using var dot = new CloseDot(); int dc = 0; dot.OnClose = () => dc++;
            dot.Place(new RectangleF(100, 100, 28, 28), true);
            BoxClick.FromApp = () => true; bool d1 = dot.Press();
            BoxClick.FromApp = () => false; bool d2 = dot.Press();
            dot.SetActive(false); bool d3 = dot.Press();
            Check(!d1 && d2 && !d3 && dc == 1, "이름표 X: 사람 클릭만, 작업 중에는 눌리지 않음");
            Check((Look.ExStyle(dot.Handle) & Look.ExTransparent) != 0, "이름표 X: 작업 중에는 클릭이 통과");
            dot.SetActive(true);
            Check((Look.ExStyle(dot.Handle) & Look.ExTransparent) == 0 && dot.PicSize.Width <= 32, "이름표 X: 끝나면 X 자리(28px 남짓)만 클릭을 받음");
            BoxClick.FromApp = () => true;
        }

        // 클릭 통과 자리·화면 잡기 제외·초점
        {
            using var overlay = new LayerForm(true); _ = overlay.Handle;
            using var back = new CardBack(); _ = back.Handle;
            using var ask = new TextAskForm(); _ = ask.Handle;
            using var rf = new ResultForm(1); _ = rf.Handle;
            using var cf = new ConfirmForm("[삭제] 임시 파일 — 실행할까요?", 1, () => true); _ = cf.Handle;
            using var dot = new CloseDot(); _ = dot.Handle;
            var sw = new StatusWindow(() => UiBoard.StatusCases()[0]); using var sf = new StatusForm(sw); _ = sf.Handle;
            int ov = (int)Look.ExStyle(overlay.Handle);
            Check((ov & Look.ExTransparent) != 0 && (ov & Look.ExLayered) != 0 && (ov & Look.ExNoActivate) != 0, "이름표·상태 띠 창: 클릭이 통과하고 초점을 뺏지 않음");
            Check((Look.ExStyle(back.Handle) & Look.ExTransparent) != 0, "카드 뒤판(그림자): 클릭이 통과");
            Check(overlay.Excluded && back.Excluded && ask.Excluded && rf.Excluded && rf.Back.Excluded && cf.Excluded && dot.Excluded && sf.Excluded && ask.Back.Excluded,
                  "화면 잡기 제외: 이름표·X·상태 띠·결과 창·확인 창·타이핑 칸·뒤판·상태 창 모두");
            uint aff = 0; bool got = GetWindowDisplayAffinity(overlay.Handle, out aff);
            Console.WriteLine($"     (참고) 창 표시 제외 값 {(got ? "0x" + aff.ToString("X") : "읽지 못함(화면 없는 세션)")}");
            var askSwa = ask.GetType().GetProperty("ShowWithoutActivation", BindingFlags.NonPublic | BindingFlags.Instance)?.GetValue(ask) as bool?;
            Check(askSwa == false && (ask.ExStyleFlags & Look.ExNoActivate) == 0, "타이핑 칸: 지금처럼 앞으로 와서 초점을 받음");
            Check(ask.LastStatus == AskPaint.Hint, "타이핑 칸: 상태가 없으면 쓰는 법을 보임");
            ask.SetStatus("메모 앱을 여는 중"); Check(ask.LastStatus == "메모 앱을 여는 중", "타이핑 칸: 일하는 중 상태 한 줄");
        }

        // 확인 창 글 나누기
        {
            var p = ConfirmText.Parse("[보내기] 받는 곳: 동네 독서 모임\n보낼 글: 이번 주 토요일에 만나요.\n보낼까요?");
            Check(p.Tag == "보내기" && p.To == "동네 독서 모임" && p.Body == "이번 주 토요일에 만나요." && p.Question == "보낼까요?", "확인 글: 받는 곳·보낼 글·물음 나누기");
            var q = ConfirmText.Parse("[삭제] 다운로드 폴더의 임시 파일 12개 — 실행할까요?");
            Check(q.Tag == "삭제" && q.To == null && q.Main == "다운로드 폴더의 임시 파일 12개" && q.Question == "실행할까요?" && ConfirmText.AllowTitle(q) == "허용", "확인 글: 그 밖의 확인은 「허용」");
            Check(ConfirmText.Parse("알 수 없는 꼴").Question == "실행할까요?", "확인 글: 모르는 꼴도 물음을 붙임");
        }

        CheckIcons();

        Check(!TextAskForm.ShouldClose(true, false, false, 0.05), "타이핑 칸: 여는 동안 초점이 흔들려도 닫지 않는다");
        Check(TextAskForm.ShouldClose(true, false, false, 1.0), "타이핑 칸: 다 열린 뒤 다른 창으로 옮기면 닫는다");
        Check(!TextAskForm.ShouldClose(true, false, true, 5) && !TextAskForm.ShouldClose(true, true, false, 5) && !TextAskForm.ShouldClose(false, false, false, 5), "타이핑 칸: 앞에 있거나 보내는 중이거나 안 보이면 닫지 않는다");

        Console.WriteLine($"{total - fails}/{total} 통과");
        return fails == 0 ? 0 : 1;
    }

    static void CheckHeadlines()
    {
        var cases = UiBoard.StatusCases();
        var titles = cases.Select(c => StatusInfo.Headline(c.MissingPermissions, c.Mode, c.Connected).Title);
        Check(titles.SequenceEqual(new[] { "준비됐어요", "모드를 골라 주세요", "권한 1개가 필요해요", "연결을 기다리고 있어요" }),
              "상태 창: 보드의 첫 줄 네 갈래");
        var missing = StatusInfo.Headline(1, null, false);
        Check(missing.Mark == Glyphs.G.Warn && missing.Title == "권한 1개가 필요해요" &&
              StatusInfo.Headline(0, null, true).Title == "모드를 골라 주세요", "권한 → 모드 → 연결 순으로 판단");
        Check(StatusInfo.Headline(0, "chatgpt", false).Detail == "브레인이 켜지면 저절로 붙습니다." &&
              StatusInfo.Headline(0, "local", true).Mark == Glyphs.G.Check, "브레인 연결 전 안내와 준비 체크");
        var typing = cases[0] with { TextOnly = true, MicAllowed = false };
        Check(typing.MissingPermissions == 0 && !typing.CanTalk && typing.Notes().Contains(App.VoiceOffText),
              "글로만 쓰면 마이크 차단을 권한 부족으로 세지 않음");
        Check(cases[0].Destination == "화면 그림이 OpenAI로 갑니다." && cases[3].Destination.Contains("서버") &&
              cases[3].Destination.Contains("OpenAI로 가지 않습니다.") && !cases[1].Destination.Contains("갑니다"),
              "모드별 전송 안내: 선택 전·ChatGPT·로컬 서버 구분");
    }

    static void CheckStatusLayout(float k)
    {
        var cases = UiBoard.StatusCases();
        string dir = @"C:\Example\해조\" + new string('가', 88) + @"\설정  폴더\";
        var longPaths = cases[0] with { ConfigPath = dir + "config.json", LogPath = dir + "app.log" };
        var normal = new StatusPaint(cases[0], k);
        var tall = new StatusPaint(longPaths, k);
        var all = string.Concat(tall.Lines.Select(l => l.Text));
        Check(tall.Height > normal.Height && all.Contains(longPaths.ConfigPath) && all.Contains(longPaths.LogPath),
              $"상태 창 {k}: 긴 두 경로의 공백·확장자까지 보이고 높이가 늘어남");
        bool fits = true, hit = true;
        var narrow = new StatusPaint(cases[3] with { ServerDown = true, OtherRunning = true }, k, (int)(340 * k));
        foreach (var layout in cases.Select(c => new StatusPaint(c, k)).Append(tall).Append(narrow))
        {
            var b = layout.Button;
            float p = 24 * k, cy = b.Y + b.Height / 2;
            fits &= layout.Width - b.Right >= p && layout.Height - b.Bottom >= p && layout.ModeBox.Bottom < b.Top
                    && Look.Width("다시 확인", layout.ButtonFont) < b.Width - 12 * k;
            for (int i = 0; i < layout.Lines.Count; i++)
            {
                var line = layout.Lines[i];
                var r = line.Bounds;
                fits &= r.X >= p - .1f && r.Right <= layout.Width - p + .1f && r.Top >= p && r.Bottom < b.Top
                        && r.Height >= Look.LineH(line.Font);
                for (int j = 0; j < i; j++)
                    fits &= !RectangleF.Inflate(r, -.1f, -.1f).IntersectsWith(layout.Lines[j].Bounds);
            }
            hit &= layout.Hit(new PointF(b.X + b.Width / 2, cy)) && layout.Hit(new PointF(b.X + 2, cy))
                   && !layout.Hit(new PointF(b.X + 1, b.Y + 1)) && !layout.Hit(new PointF(b.Right + 2, cy))
                   && !layout.Hit(new PointF(b.X + b.Width / 2, b.Top - 2));
        }
        // 마지막 화면만 잘라 그린 뒤, 실제 칠한 픽셀과 같은 창 좌표로 누른다.
        int viewH = (int)Math.Ceiling(90 * k);
        var offset = new Point(0, viewH - tall.Height);
        using var bitmap = new Bitmap(tall.Width, viewH);
        using (var g = Graphics.FromImage(bitmap)) { Look.Prep(g); g.Clear(Look.InkSolid); tall.Paint(g, offset); }
        var spot = Point.Round(new PointF(tall.Button.X + 8 * k, tall.Button.Y + tall.Button.Height / 2 + offset.Y));
        hit &= bitmap.GetPixel(spot.X, spot.Y).ToArgb() == Look.Mint.ToArgb() && tall.Hit(spot, offset) && !tall.Hit(spot);
        Check(fits, $"상태 창 {k}: 첫 줄·값·안내·긴 경로가 겹치지 않고 외곽 24px 여백 유지");
        Check(hit, $"상태 창 {k}: 다시 확인의 가운데·둥근 끝만 눌리고 모서리·바깥은 무시");
    }

    static void CheckIcons()
    {
        foreach (var px in new[] { 16, 20, 24, 32, 48 })
        {
            var masks = new HashSet<string>();
            bool visible = true;
            foreach (var st in new[] { "idle", "listening", "thinking", "acting" })
            {
                using var b = Glyphs.TrayBitmap(st, px);
                int dark = 0, bright = 0;
                var mask = new char[px * px];
                for (int y = 0; y < px; y++) for (int x = 0; x < px; x++)
                {
                    var c = b.GetPixel(x, y);
                    if (c.A < 200) continue;
                    if (c.GetBrightness() < .2f) dark++;
                    // 테두리만 있는 빈 판은 통과하지 못한다. 안쪽의 민트색 실루엣만 비교한다.
                    if (c.G > 135 && c.G - c.R > 30) { bright++; mask[y * px + x] = '1'; }
                }
                visible &= dark >= px * px / 8 && bright >= px * px / 30;
                masks.Add(new string(mask));
            }
            Check(visible && masks.Count == 4, $"알림 영역 {px}px: 먹색 바탕 위 네 그림이 비지 않고 모양이 서로 다름");
        }
        var ico = Path.Combine(Paths.Support, "look_test.ico");
        Glyphs.WriteIco(ico);
        using var ic = new Icon(ico, 32, 32);
        var bytes = File.ReadAllBytes(ico);
        var sides = Enumerable.Range(0, 7).Select(i => (int)bytes[6 + 16 * i]);
        Check(ic.Width == 32 && BitConverter.ToUInt16(bytes, 4) == 7 && sides.SequenceEqual(new[] { 16, 24, 32, 48, 64, 128, 0 }),
              "앱 아이콘: 16~256px 일곱 크기와 Windows 읽기");
    }

    [System.Runtime.InteropServices.DllImport("user32.dll")] static extern bool GetWindowDisplayAffinity(IntPtr h, out uint a);
}
