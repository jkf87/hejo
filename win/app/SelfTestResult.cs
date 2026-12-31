using System.Diagnostics;
using System.Drawing;
using System.Runtime.InteropServices;
using System.Text.Json.Nodes;
using System.Windows.Forms;

namespace OsdWin;

/// 결과 창 측정(--resultprobe): 휠 한 칸에 움직인 줄, 입력창 여는 시간, 글자마다 화면 스레드가 멈춘 시간.
/// 결과 창 없음 · 400자 · 3,000자 · 400자를 입력창 자리에 겹쳐 둠, 네 경우를 같은 방법으로 잰다.
/// 실제 키·휠을 넣으니 화면 계정이 한가할 때만 돌린다. 키는 우리 칸이 맨 앞일 때만 넣는다.
static partial class SelfTest
{
    [DllImport("user32.dll")] static extern bool SetCursorPos(int x, int y);
    [DllImport("user32.dll")] static extern bool GetCursorPos(out Point p);
    [DllImport("user32.dll")] static extern IntPtr WindowFromPoint(Point p);
    [DllImport("user32.dll")] static extern IntPtr GetAncestor(IntPtr h, uint f);
    [DllImport("user32.dll")] static extern IntPtr SendMessageTimeout(IntPtr h, uint m, IntPtr w, IntPtr l, uint f, uint t, out IntPtr r);
    [DllImport("user32.dll")] static extern IntPtr SendMessage(IntPtr h, int msg, IntPtr w, ref Point l);

    public static string Korean(int n)
    {
        const string s = "오늘 오후 회의는 세 시에 시작합니다. 자료는 공유 폴더에 올려 두었고, 지난주에 정한 순서대로 발표를 합니다. 질문은 발표가 끝난 뒤에 받겠습니다. ";
        var b = new System.Text.StringBuilder();
        int i = 0;
        while (b.Length < n) { b.Append(s); if (++i % 3 == 0) b.Append('\n'); }
        return b.ToString(0, n);
    }

    static void Wheel(int delta)
    {
        var inp = new N.INPUT { type = N.INPUT_MOUSE, u = new N.InputUnion { mi = new N.MOUSEINPUT { mouseData = unchecked((uint)delta), dwFlags = 0x0800 /*WHEEL*/ } } };
        N.SendInput(1, new[] { inp }, Marshal.SizeOf<N.INPUT>());
    }
    static int RtbScroll(RichTextBox rb) { var p = new Point(); SendMessage(rb.Handle, 0x400 + 221, IntPtr.Zero, ref p); return p.Y; }

    public static int ResultProbe(string outPath)
    {
        var res = new JsonArray();
        var t = new Thread(() =>
        {
            Application.EnableVisualStyles();
            var host = new Form { ShowInTaskbar = false, Opacity = 0, Size = new Size(1, 1), StartPosition = FormStartPosition.Manual, Location = new Point(-2000, -2000) };
            host.Shown += (_, _) => Task.Run(() =>
            {
                GetCursorPos(out var cur0);
                foreach (var (name, n, overlap) in new[] { ("none", 0, false), ("r400", 400, false), ("r3000", 3000, false), ("r400_overlap", 400, true) })
                {
                    var r = new JsonObject { ["case"] = name };
                    ResultWindow rw = null; TextAskForm ask = null;
                    try
                    {
                        host.Invoke(() => { ask = new TextAskForm(); _ = ask.Handle; });
                        if (n > 0)
                        {
                            host.Invoke(() => { rw = new ResultWindow(); rw.Show(Korean(n), true); rw.Interactive = true; });
                            if (overlap) host.Invoke(() =>
                            {
                                // 작은 화면처럼: 결과 창을 입력창이 뜰 자리와 겹치게 둔다
                                var wa = Screen.PrimaryScreen.WorkingArea; var c = rw.Form.Card;
                                rw.Form.PlaceCard(new Rectangle(wa.X + (wa.Width - c.Width) / 2, wa.Bottom - c.Height - 40, c.Width, c.Height));
                            });
                            Thread.Sleep(700);
                            // 휠 한 칸
                            RichTextBox rb = null; Rectangle rr = default; IntPtr fh = IntPtr.Zero;
                            host.Invoke(() => { rb = rw.Form.Controls.OfType<RichTextBox>().First(); rr = rb.RectangleToScreen(rb.ClientRectangle); fh = rw.Form.Handle; });
                            var pt = new Point(rr.X + rr.Width / 2, rr.Y + rr.Height / 2);
                            SetCursorPos(pt.X, pt.Y); Thread.Sleep(150);
                            IntPtr under = IntPtr.Zero; host.Invoke(() => under = GetAncestor(WindowFromPoint(pt), 2));
                            int y0 = 0, y1 = 0; host.Invoke(() => y0 = RtbScroll(rb));
                            Wheel(-120); Thread.Sleep(350);
                            host.Invoke(() => y1 = RtbScroll(rb));
                            float pitch = ResultPaint.Pitch(rw.Form.K);
                            r["wheel_px"] = y1 - y0; r["wheel_lines"] = Math.Round((y1 - y0) / pitch, 2); r["under_is_result"] = under == fh;
                            SetCursorPos(cur0.X, cur0.Y);
                        }
                        // 입력창 열기
                        var sw = Stopwatch.StartNew();
                        host.Invoke(() => ask.Open(N.GetForegroundWindow()));
                        long invokeMs = sw.ElapsedMilliseconds; bool front = false;
                        while (sw.ElapsedMilliseconds < 1500) { host.Invoke(() => front = N.GetForegroundWindow() == ask.Handle); if (front) break; Thread.Sleep(5); }
                        r["open_invoke_ms"] = invokeMs; r["open_front_ms"] = front ? sw.ElapsedMilliseconds : -1;
                        Thread.Sleep(700);   // Settle 이 끝나게
                        if (rw != null) { Rectangle a = default, b = default; host.Invoke(() => { a = ask.Card; b = rw.Form.Card; }); r["overlap"] = a.IntersectsWith(b); }
                        // 글자 20개: 다른 스레드가 5ms마다 화면 스레드에 빈 메시지를 보내 걸린 시간을 잰다
                        IntPtr ah = IntPtr.Zero; host.Invoke(() => ah = ask.Handle);
                        var pings = new List<(long t, long lat)>(); bool stop = false; var clock = Stopwatch.StartNew();
                        var pinger = new Thread(() =>
                        {
                            while (!stop)
                            {
                                long s0 = clock.ElapsedTicks; SendMessageTimeout(ah, 0, IntPtr.Zero, IntPtr.Zero, 0, 2000, out _);
                                long s1 = clock.ElapsedTicks; lock (pings) pings.Add((s0, s1 - s0)); Thread.Sleep(2);
                            }
                        }) { IsBackground = true };
                        pinger.Start(); Thread.Sleep(200);
                        var keyT = new List<long>(); int typed = 0;
                        for (int i = 0; i < 20; i++)
                        {
                            bool fr = false; host.Invoke(() => fr = N.GetForegroundWindow() == ask.Handle);
                            if (!fr) break;
                            keyT.Add(clock.ElapsedTicks); TypeKey('A' + (i % 26), false); typed++;
                            Thread.Sleep(120);
                        }
                        Thread.Sleep(150); stop = true; pinger.Join(3000);
                        double tick = 1000.0 / Stopwatch.Frequency;
                        var per = new List<double>();
                        for (int i = 0; i < keyT.Count; i++)
                        {
                            long a0 = keyT[i], a1 = i + 1 < keyT.Count ? keyT[i + 1] : clock.ElapsedTicks;
                            double mx = 0; lock (pings) foreach (var (pt0, lat) in pings) if (pt0 >= a0 && pt0 < a1) mx = Math.Max(mx, lat * tick);
                            per.Add(mx);
                        }
                        per.Sort();
                        r["typed"] = typed;
                        r["stall_median_ms"] = per.Count > 0 ? Math.Round(per[per.Count / 2], 1) : -1;
                        r["stall_max_ms"] = per.Count > 0 ? Math.Round(per[^1], 1) : -1;
                        string got = ""; host.Invoke(() => got = ask.Controls.OfType<TextBox>().First().Text); r["text_len"] = got.Length;
                    }
                    catch (Exception e) { r["error"] = e.Message; }
                    finally
                    {
                        host.Invoke(() => { if (ask != null) { ask.OnCloseUnsent = null; ask.HideNow(); ask.Back.Dispose(); ask.Dispose(); } if (rw?.Form != null) { rw.Form.HideNow(); rw.Form.Back.Dispose(); rw.Form.Dispose(); } });
                        SetCursorPos(cur0.X, cur0.Y);
                        Thread.Sleep(300);
                    }
                    res.Add(r);
                }
                host.Invoke(() => { host.Close(); Application.ExitThread(); });
            });
            Application.Run(host);
        });
        t.SetApartmentState(ApartmentState.STA); t.Start();
        if (!t.Join(90000)) res.Add(new JsonObject { ["error"] = "시간 넘김" });
        var o = new JsonObject { ["screen"] = Screen.PrimaryScreen.Bounds.Size.ToString(), ["cases"] = res };
        File.WriteAllText(outPath, o.ToJsonString(new System.Text.Json.JsonSerializerOptions { WriteIndented = true, Encoder = System.Text.Encodings.Web.JavaScriptEncoder.UnsafeRelaxedJsonEscaping }));
        return 0;
    }

    [DllImport("dwmapi.dll")] static extern int DwmFlush();

    /// --captureprobe: (결과 창 없음 · 결과 창+입력창) × (찍기 끔 · 1초 찍기 · 1초 찍기+브라우저 읽기), 조건마다 6초 글 치기.
    /// 화면이 고르게 그려지나(DwmFlush 간격), 화면 스레드 멈춤, BitBlt·브라우저 읽기 한 번 걸린 시간.
    /// 마지막 조건 new_pause 는 고친 앱의 Capture.Poll(입력창 열림·쉬는 때 → 찍지 않음)을 그대로 부른다.
    public static int CaptureProbe(string outPath)
    {
        var res = new JsonArray();
        var t = new Thread(() =>
        {
            Application.EnableVisualStyles();
            var host = new Form { ShowInTaskbar = false, Opacity = 0, Size = new Size(1, 1), StartPosition = FormStartPosition.Manual, Location = new Point(-2000, -2000) };
            host.Shown += (_, _) => Task.Run(() =>
            {
                var conds = new List<(string, bool, string)>();
                foreach (var win in new[] { false, true }) foreach (var cap in new[] { "off", "shot", "shot_browser" }) conds.Add(((win ? "result+ask" : "ask") + "/" + cap, win, cap));
                conds.Add(("result+ask/new_pause", true, "new_pause"));
                foreach (var (name, win, cap) in conds)
                {
                    var r = new JsonObject { ["case"] = name };
                    ResultWindow rw = null; TextAskForm ask = null;
                    try
                    {
                        host.Invoke(() => { ask = new TextAskForm(); _ = ask.Handle; });
                        if (win) { host.Invoke(() => { rw = new ResultWindow(); rw.Show(Korean(400), true); }); Thread.Sleep(600); }
                        host.Invoke(() => ask.Open(N.GetForegroundWindow()));
                        Thread.Sleep(700);
                        IntPtr ah = IntPtr.Zero; host.Invoke(() => ah = ask.Handle);
                        bool stop = false; var clock = Stopwatch.StartNew(); double tick = 1000.0 / Stopwatch.Frequency;
                        var pings = new List<(long t, long lat)>(); var dwm = new List<double>(); var blt = new List<double>(); var brs = new List<double>();
                        var pinger = new Thread(() => { while (!stop) { long a = clock.ElapsedTicks; SendMessageTimeout(ah, 0, IntPtr.Zero, IntPtr.Zero, 0, 2000, out _); long b = clock.ElapsedTicks; lock (pings) pings.Add((a, b - a)); Thread.Sleep(2); } }) { IsBackground = true };
                        var dw = new Thread(() => { long last = clock.ElapsedTicks; while (!stop) { DwmFlush(); long now = clock.ElapsedTicks; lock (dwm) dwm.Add((now - last) * tick); last = now; } }) { IsBackground = true };
                        var capT = new Capture { Send = _ => { }, PausePoll = () => true };
                        var cp = new Thread(() =>
                        {
                            while (!stop)
                            {
                                Thread.Sleep(1000); if (stop) break;
                                if (cap == "off") continue;
                                if (cap == "new_pause") { capT.Poll(); continue; }
                                var scr = Capture.Pick(); var geo = Capture.GeometryOf(scr);
                                long b0 = clock.ElapsedTicks;
                                BrowserInfo.Pending bp = cap == "shot_browser" ? BrowserInfo.Begin(geo) : null;
                                using (var full = Capture.Shot(scr.Bounds)) using (var small = new Bitmap(full, geo.FrameW, geo.FrameH)) { }
                                long b1 = clock.ElapsedTicks; lock (blt) blt.Add((b1 - b0) * tick);
                                if (bp != null) { BrowserInfo.Finish(bp, false); lock (brs) brs.Add((clock.ElapsedTicks - b0) * tick); }
                            }
                        }) { IsBackground = true };
                        pinger.Start(); dw.Start(); cp.Start(); Thread.Sleep(150);
                        var keyT = new List<long>();
                        for (int i = 0; i < 40; i++)
                        {
                            bool fr = false; host.Invoke(() => fr = N.GetForegroundWindow() == ask.Handle);
                            if (!fr) break;
                            keyT.Add(clock.ElapsedTicks); TypeKey('A' + (i % 26), false);
                            Thread.Sleep(150);
                        }
                        stop = true; pinger.Join(3000); dw.Join(3000); cp.Join(3000);
                        var per = new List<double>();
                        for (int i = 0; i < keyT.Count; i++)
                        {
                            long a0 = keyT[i], a1 = i + 1 < keyT.Count ? keyT[i + 1] : clock.ElapsedTicks; double mx = 0;
                            lock (pings) foreach (var (pt0, lat) in pings) if (pt0 >= a0 && pt0 < a1) mx = Math.Max(mx, lat * tick);
                            per.Add(mx);
                        }
                        per.Sort();
                        r["typed"] = keyT.Count;
                        r["stall_median_ms"] = per.Count > 0 ? Math.Round(per[per.Count / 2], 1) : -1;
                        r["stall_max_ms"] = per.Count > 0 ? Math.Round(per[^1], 1) : -1;
                        r["dwm_frames"] = dwm.Count; r["dwm_over33"] = dwm.Count(x => x > 33); r["dwm_max_ms"] = dwm.Count > 0 ? Math.Round(dwm.Max(), 1) : -1;
                        r["shots"] = cap == "new_pause" ? capT.PollShots : blt.Count;
                        r["bitblt_ms"] = blt.Count > 0 ? Math.Round(blt.Average(), 1) : 0;
                        r["browser_ms"] = brs.Count > 0 ? Math.Round(brs.Average(), 1) : 0;
                    }
                    catch (Exception e) { r["error"] = e.Message; }
                    finally
                    {
                        host.Invoke(() => { if (ask != null) { ask.OnCloseUnsent = null; ask.HideNow(); ask.Back.Dispose(); ask.Dispose(); } if (rw?.Form != null) { rw.Form.HideNow(); rw.Form.Back.Dispose(); rw.Form.Dispose(); } });
                        Thread.Sleep(300);
                    }
                    res.Add(r);
                }
                host.Invoke(() => { host.Close(); Application.ExitThread(); });
            });
            Application.Run(host);
        });
        t.SetApartmentState(ApartmentState.STA); t.Start();
        if (!t.Join(150000)) res.Add(new JsonObject { ["error"] = "시간 넘김" });
        bool browserUp = Process.GetProcesses().Any(p => { try { return p.ProcessName is "chrome" or "msedge" or "firefox" or "whale" && p.MainWindowHandle != IntPtr.Zero; } catch { return false; } });
        var o = new JsonObject { ["screen"] = Screen.PrimaryScreen.Bounds.Size.ToString(), ["browser_window_up"] = browserUp, ["cases"] = res };
        File.WriteAllText(outPath, o.ToJsonString(new System.Text.Json.JsonSerializerOptions { WriteIndented = true, Encoder = System.Text.Encodings.Web.JavaScriptEncoder.UnsafeRelaxedJsonEscaping }));
        return 0;
    }
}
