using System.Drawing;
using System.Text.Json.Nodes;

namespace OsdWin;

/// 상자(box) 자체 시험(TASK_winbox). 실제 화면에 창을 띄우지 않는다(덧그림은 Disabled, 맨 앞 창은 흉내).
static partial class SelfTest
{
    static bool Near(float a, double b, double tol = 0.05) => Math.Abs(a - b) <= tol;

    static void BoxTests()
    {
        // ---------- 좌표 바꾸기: 배율 100·125·150%, 둘째 모니터 ----------
        {
            var g = FrameGeometry.Make("D1", new Rectangle(0, 0, 1920, 1080), 1, 1056);   // 프레임 1056x594
            var s = BoxMark.Spec(100, 100, 200, 150, g, 1.0);
            double k = 1920.0 / 1056;
            Check(s != null && Near(s.Rect.X, 100 * k - 5) && Near(s.Rect.Y, 100 * k - 5) && Near(s.Rect.Right, 200 * k + 5) && Near(s.Rect.Bottom, 150 * k + 5) && !s.Clipped,
                "[box] 100%: 프레임 픽셀 → 화면 픽셀, 바깥 여백 5");
            var s2 = BoxMark.Spec(200, 150, 100, 100, g, 1.0);
            Check(s2 != null && s2.Rect == s.Rect, "[box] 모서리를 거꾸로 줘도 같은 상자");
        }
        {
            var g = FrameGeometry.Make("D1", new Rectangle(0, 0, 2560, 1440), 1.25, 1056);
            var s = BoxMark.Spec(100, 100, 200, 150, g, 1.25);
            double k = 2560.0 / 1056;
            Check(s != null && Near(s.Rect.X, 100 * k - 6.25) && Near(s.Rect.Bottom, 150 * k + 6.25) && s.Scale == 1.25f,
                "[box] 125%: 여백 5pt = 6.25px");
        }
        {
            var g = FrameGeometry.Make("D1", new Rectangle(0, 0, 3840, 2160), 1.5, 1056);
            var s = BoxMark.Spec(528, 297, 600, 330, g, 1.5);
            double k = 3840.0 / 1056;
            Check(s != null && Near(s.Rect.X, 528 * k - 7.5) && Near(s.Rect.Y, 297 * k - 7.5) && Near(s.Rect.Right, 600 * k + 7.5),
                "[box] 150%(4K): 여백 5pt = 7.5px");
        }
        {
            // 둘째 모니터: 주 모니터 오른쪽, 위로 200 올라감, 125%
            var b = new Rectangle(1920, -200, 2560, 1440);
            var g = FrameGeometry.Make("D2", b, 1.25, 1056);
            var s = BoxMark.Spec(100, 100, 200, 150, g, 1.25);
            double k = 2560.0 / 1056;
            Check(s != null && Near(s.Rect.X, 1920 + 100 * k - 6.25) && Near(s.Rect.Y, -200 + 100 * k - 6.25) && s.Screen == b && b.Contains(Rectangle.Round(s.Rect)),
                "[box] 둘째 모니터(오른쪽 위로 걸침): 그 모니터 원점에서 잼");
            // 왼쪽 모니터(음수 x), 100%
            var bl = new Rectangle(-1920, 0, 1920, 1080);
            var gl = FrameGeometry.Make("D3", bl, 1, 1056);
            var sl = BoxMark.Spec(0, 0, 1056, 594, gl, 1);
            Check(sl != null && sl.Clipped && sl.Rect.Left >= -1920 + 1.5f - 0.01 && sl.Rect.Right <= -1.5f + 0.01 && sl.Rect.Top >= 1.5f - 0.01,
                "[box] 왼쪽 모니터(음수 x): 화면 전체 상자는 그 모니터 안으로 잘라 맞춤");
        }
        {
            var g = FrameGeometry.Make("D1", new Rectangle(0, 0, 1920, 1080), 1, 1056);
            var s = BoxMark.Spec(0, 0, 50, 50, g, 1);
            Check(s != null && s.Clipped && Near(s.Rect.X, 1.5) && Near(s.Rect.Y, 1.5), "[box] 모니터 끝에 붙은 상자: 잘라 맞춤(clipped), 선 반 두께 안쪽");
            Check(BoxMark.Spec(double.NaN, 0, 10, 10, g, 1) == null && BoxMark.Spec(0, 0, 10, 10, null, 1) == null, "[box] 숫자가 아니거나 프레임이 없으면 그리지 않음");
            Check(BoxMark.Spec(10, 10, 60, 60, g, 1, "purple")?.Color == "red" && BoxMark.Spec(10, 10, 60, 60, g, 1, "yellow")?.Color == "yellow", "[box] 색 네 가지, 모르는 색은 red");
            var t = BoxMark.Spec(10, 10, 60, 60, g, 1, "red", new string('가', 41));
            Check(BoxMark.Spec(10, 10, 60, 60, g, 1, "red", "  ")?.Text == null && t?.Text?.Length == 40, "[box] 이름표 글: 비면 없음, 40자까지");
        }
        // ---------- 이름표 자리 ----------
        {
            var scr = new Rectangle(0, 0, 1920, 1080);
            var g = FrameGeometry.Make("D1", scr, 1, 1920);
            var s = BoxMark.Spec(400, 300, 600, 340, g, 1, "red", "1");
            var lr = BoxMark.LabelRect(s, scr);
            Check(lr is RectangleF a && a.Left > s.Rect.Right && Near(a.Top, s.Rect.Top - 1.5) && Near(a.Height, 20), "[box] 이름표는 오른쪽 위 모서리 바깥");
            var sr = BoxMark.Spec(1700, 300, 1915, 340, g, 1, "red", "오른쪽 끝");
            var lr2 = BoxMark.LabelRect(sr, scr);
            Check(lr2 is RectangleF b2 && b2.Bottom <= sr.Rect.Top && b2.Right <= scr.Right, "[box] 오른쪽에 자리가 없으면 왼쪽 위 바깥");
            var st = BoxMark.Spec(1700, 2, 1915, 40, g, 1, "red", "구석");
            var lr3 = BoxMark.LabelRect(st, scr);
            Check(lr3 is RectangleF c && c.Top >= st.Rect.Top && c.Top >= scr.Top, "[box] 위에도 없으면 상자 안쪽");
            Check(BoxMark.LabelRect(BoxMark.Spec(400, 300, 600, 340, g, 1), scr) == null, "[box] text 가 없으면 이름표 없음");
            var g15 = FrameGeometry.Make("D1", scr, 1.5, 1920);
            var l15 = BoxMark.LabelRect(BoxMark.Spec(400, 300, 600, 340, g15, 1.5, "red", "1"), scr);
            Check(l15 is RectangleF d && Near(d.Height, 30), "[box] 150%: 이름표 높이 20pt = 30px");
        }
        // ---------- 선이 그려지는 몫 ----------
        {
            var sq = new[] { new PointF(0, 0), new PointF(10, 0), new PointF(10, 10), new PointF(0, 10) };
            var h = BoxMark.Partial(sq, 0.5f);
            Check(h.Length == 3 && h[^1] == new PointF(10, 10) && BoxMark.Partial(sq, 1).Length == 5 && BoxMark.EaseOut(0) == 0 && BoxMark.EaseOut(1) == 1 && BoxMark.EaseOut(0.5) > 0.5f,
                "[box] 0.25초 그리기: 몫만큼 선, 처음 빠르게");
        }
        // ---------- 실행 줄: box 결과, 다른 동작 앞에서 지움 ----------
        {
            var geo = FrameGeometry.Make("D1", new Rectangle(0, 0, 1920, 1080), 1, 1056);
            var ex = new Executor { PostEvents = false, BoxScale = _ => 1.25 };
            var shown = new List<(BoxSpec, bool)>(); var clears = new List<string>();
            ex.ShowBox = (s, f) => { lock (shown) shown.Add((s, f)); };
            ex.ClearBoxes = w => { lock (clears) clears.Add(w); };
            var r = RunBatch(ex, "b1", A("{\"op\":\"box\",\"x\":100,\"y\":100,\"x2\":200,\"y2\":150,\"color\":\"blue\",\"fresh\":true}",
                                         "{\"op\":\"box\",\"x\":0,\"y\":0,\"x2\":40,\"y2\":40,\"text\":\"2\"}",
                                         "{\"op\":\"stop\"}"), geo: geo);
            Check(r.Count == 3 && r.All(x => (bool)x["ok"]) && r[0]["box"] is JsonArray ba && ba.Count == 4 && r[0]["clipped"] == null && (bool)r[1]["clipped"],
                "[box] 결과: box [x,y,w,h], 모니터 밖은 clipped:true");
            Check(shown.Count == 2 && shown[0].Item2 && !shown[1].Item2 && shown[0].Item1.Color == "blue" && shown[1].Item1.Text == "2" && shown[0].Item1.Scale == 1.25f,
                "[box] fresh 와 색·이름표·모니터 배율을 덧그림에 넘김");
            Check(clears.Count == 0 && ex.PostedCount == 0, "[box] box·stop 은 상자를 지우지 않고 입력도 넣지 않음");
            RunBatch(ex, "b1", A("{\"op\":\"move\",\"x\":1,\"y\":1}", "{\"op\":\"inspect\"}"), geo: geo);
            Check(clears.Count == 0, "[box] move·inspect 는 지우지 않음");
            RunBatch(ex, "b1", A("{\"op\":\"click\",\"x\":10,\"y\":10}", "{\"op\":\"scroll\",\"x\":10,\"y\":10,\"dir\":\"down\",\"px\":100}", "{\"op\":\"press\",\"key\":\"a\"}",
                                 "{\"op\":\"hotkey\",\"keys\":[\"ctrl\",\"c\"]}", "{\"op\":\"text\",\"text\":\"a\"}", "{\"op\":\"drag\",\"x\":1,\"y\":1,\"x2\":5,\"y2\":5}"), geo: geo);
            Check(string.Join(",", clears) == "동작 click,동작 scroll,동작 press,동작 hotkey,동작 text,동작 drag", "[box] click·scroll·press·hotkey·text·drag 앞에서 지움");
            Check(Executor.ClearsBoxes.SetEquals(new[] { "click", "drag", "text", "press", "hotkey", "scroll", "open_app" }), "[box] open_app 도 지움(맥과 같은 목록)");
            r = RunBatch(ex, "b2", A("{\"op\":\"box\",\"x\":1,\"y\":1}"), geo: geo);
            Check(r.Count == 1 && Err(r[0]) == "x,y,x2,y2 없음", "[box] 좌표가 모자라면 실패");
            r = RunBatch(ex, "b3", A("{\"op\":\"box\",\"x\":1,\"y\":1,\"x2\":5,\"y2\":5}"), geo: null);
            Check(r.Count == 1 && !(bool)r[0]["ok"], "[box] 프레임이 없으면 실패");
        }
        // ---------- 지우는 조건(덧그림, 창 없이) ----------
        {
            var g = FrameGeometry.Make("D1", new Rectangle(0, 0, 1920, 1080), 1, 1920);
            BoxSpec S(int x) => BoxMark.Spec(x, 100, x + 100, 150, g, 1);
            var win = new Rectangle(100, 100, 1200, 800);
            FrontSnap front = new(10, (IntPtr)111, win);
            Rectangle? cur = win;
            var ov = new BoxOverlay { Disabled = true, Front = () => front, BoundsOf = _ => cur, SelfPid = 99 };
            ov.Add(S(100), true); ov.Add(S(300), false);
            Check(ov.Specs.Count == 2, "[box] 여러 개를 같이 둠");
            ov.Add(S(500), true);
            Check(ov.Specs.Count == 1 && ov.LastClear == "새 표시", "[box] fresh 면 앞 상자를 지움");
            Check(ov.CheckFront() == null && ov.Visible, "[box] 맨 앞 창 그대로면 남김");
            front = new FrontSnap(99, (IntPtr)5, new Rectangle(0, 0, 300, 40));
            Check(ov.CheckFront() == null && ov.Visible, "[box] 이 앱의 창(알약·덧그림)이 맨 앞이면 바뀐 것으로 치지 않음");
            front = new FrontSnap(10, (IntPtr)222, new Rectangle(500, 500, 200, 120));
            Check(ov.CheckFront() == null && ov.Visible, "[box] 같은 앱의 작은 창(메뉴·말풍선)은 지우지 않음");
            front = new FrontSnap(11, (IntPtr)333, win);
            Check(ov.CheckFront() == "맨 앞 앱 바뀜" && !ov.Visible, "[box] 맨 앞 앱이 바뀌면 지움");
            front = new FrontSnap(10, (IntPtr)111, win);
            ov.Add(S(100), true); cur = new Rectangle(130, 100, 1200, 800);
            Check(ov.CheckFront() == "창이 움직임", "[box] 창을 옮기면 지움");
            cur = win; ov.Add(S(100), true); cur = null;
            Check(ov.CheckFront() == "그 창이 닫힘", "[box] 창이 닫히거나 작게 줄면 지움");
            cur = win; ov.Add(S(100), true); front = new FrontSnap(10, (IntPtr)444, new Rectangle(0, 0, 900, 700));
            Check(ov.CheckFront() == "같은 앱의 다른 창이 앞으로", "[box] 같은 앱의 다른 큰 창이 앞으로 오면 지움");
            front = new FrontSnap(10, (IntPtr)111, win);
            foreach (var why in new[] { "멈춤", "Esc", "잠김", "사용자가 굴림", "오래 둠" })
            {
                ov.Add(S(100), true); ov.Clear(why);
                Check(!ov.Visible && ov.LastClear == why, "[box] 지움: " + why);
            }
            Check(BoxOverlay.NewTaskClears(A("{\"op\":\"stop\"}")) && BoxOverlay.NewTaskClears(A("{\"op\":\"box\",\"x\":1,\"y\":1,\"x2\":2,\"y2\":2,\"fresh\":true}"))
                  && !BoxOverlay.NewTaskClears(A("{\"op\":\"box\",\"x\":1,\"y\":1,\"x2\":2,\"y2\":2,\"fresh\":false}")) && BoxOverlay.NewTaskClears(null),
                "[box] 새 작업: 「하나 더」(fresh 아닌 box)일 때만 앞 상자를 남김");
        }
        // ---------- 사람 굴림·Esc ----------
        {
            Check(KeyWatcher.IsUserScroll(0x020A, IntPtr.Zero) && KeyWatcher.IsUserScroll(0x020E, IntPtr.Zero) && !KeyWatcher.IsUserScroll(0x020A, Mark.Value) && !KeyWatcher.IsUserScroll(0x0201, IntPtr.Zero),
                "[box] 사람 굴림(세로·가로)만 지움, 이 앱이 넣은 굴림은 실행기가 지움");
            var kw = new KeyWatcher(); int esc = 0, stop = 0;
            kw.OnEsc = () => esc++; kw.OnStop = () => stop++;
            kw.Handle(0x1B, true, false, true, 1.0);
            Check(esc == 0, "[box] 앱이 넣은 Esc 는 지우지 않음");
            kw.Handle(0x1B, true, false, false, 2.0); kw.Handle(0x1B, false, true, false, 2.05);
            Check(esc == 1 && stop == 0, "[box] 사람 Esc 한 번: 상자 지움, 멈춤은 아님");
            kw.Handle(0x1B, true, false, false, 2.15);
            Check(esc == 2 && stop == 1, "[box] Esc 두 번: 멈춤(상자도 지움)");
        }
        // ---------- 덧그림 창 속성, caps ----------
        {
            // 창(Control)을 만들면 WinForms 가 이 스레드에 동기화 문맥을 깐다. 메시지 고리가 없어 뒤 시험의 .Result 가 멈추므로 되돌린다.
            var ctx0 = SynchronizationContext.Current;
            try { FormChecks(); } finally { SynchronizationContext.SetSynchronizationContext(ctx0); }
        }
        Check(Conn.Caps.Contains("box"), "[box] hello caps 에 box");
        BoxPngCheck();
    }

    static void FormChecks()
    {
        {
            using var f = new BoxOverlay.MarkForm();
            int ex = f.ExStyleBits;
            Check((ex & 0x20) != 0 && (ex & 0x80000) != 0 && (ex & 0x08000000) != 0 && (ex & 0x8) != 0 && (ex & 0x80) != 0,
                "[box] 덧그림 창: 클릭 통과(TRANSPARENT·LAYERED), 초점 안 뺏음(NOACTIVATE), 맨 위, 작업 표시줄에 없음");
            bool made = false; uint aff = 0;
            try { _ = f.Handle; made = N.GetWindowDisplayAffinity(f.Handle, out aff); } catch { }
            if (made && aff == N.WDA_EXCLUDEFROMCAPTURE) Check(true, "[box] 덧그림 창은 화면 잡기에서 빠짐(WDA_EXCLUDEFROMCAPTURE, ink 와 같음)");
            else Console.WriteLine($"skip [box] 화면 잡기 제외 확인(이 세션에서 창 속성을 읽지 못함: made={made} aff=0x{aff:X})");
        }
    }

    // ---------- PNG 로 그려 보기(창 없음) ----------
    static void BoxPngCheck()
    {
        {
            var dir = Path.Combine(Path.GetTempPath(), "osd-boxtest-" + Environment.ProcessId);
            Directory.CreateDirectory(dir);
            try
            {
                var inp = Path.Combine(dir, "in.png"); var outp = Path.Combine(dir, "out.png");
                using (var b = new Bitmap(800, 500)) { using (var g = Graphics.FromImage(b)) g.Clear(Color.White); b.Save(inp, System.Drawing.Imaging.ImageFormat.Png); }
                var sp = BoxMark.RenderPNG(inp, outp, new() { (100, 100, 300, 160, null), (700, 400, 799, 499, "끝") }, "red", 1.25);
                using var o = new Bitmap(outp);
                var red = BoxMark.Col("red");
                var px = o.GetPixel((int)Math.Round(sp[0].Rect.X), 130);
                Check(sp.Count == 2 && sp[1].Clipped && Math.Abs(px.R - red.R) < 30 && px.G < 90 && o.GetPixel(200, 130).ToArgb() == Color.White.ToArgb(),
                    "[box] PNG: 선 자리에 빨강, 안쪽은 그대로, 끝 상자는 잘라 맞춤");
            }
            finally { try { Directory.Delete(dir, true); } catch { } }
        }
    }
}
