using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.Text.Json.Nodes;
using System.Windows.Forms;

namespace OsdWin;

/// 포인터가 있는 모니터를 GDI 로 잡는다. 이 앱의 창(손글씨 판·상태 띠·확인 창·결과 창)은
/// WDA_EXCLUDEFROMCAPTURE 로 빠진다. 포인터는 그려 넣는다(맥 showsCursor 와 같다).
class Capture
{
    public Action<JsonObject> Send;
    public bool Enabled = true;
    /// 브레인이 caps 에 browser_info 를 알렸고 로컬 모드일 때만 true. 그때만 frame 에 browser 를 붙인다.
    public Func<bool> WantsBrowser = () => false;
    /// true 면 1초 찍기를 쉰다(입력창이 열려 있고 작업이 돌지 않을 때). 요청 찍기(force)는 그대로 한다.
    public Func<bool> PausePoll = () => false;
    /// 시험용: 1초 찍기가 실제로 찍은 횟수, 브라우저를 읽은 횟수.
    public int PollShots, BrowserReads;
    readonly object H = new();
    readonly List<(int seq, FrameGeometry geo)> history = new();
    string requestedDisplay;
    int seq;
    byte[] lastSig = Array.Empty<byte>();
    FrameGeometry geometry;
    (double, double, double)? lastScreen;
    System.Threading.Timer timer;
    int busy;

    public bool UnconfirmedSwitch { get { lock (H) { if (history.Count == 0 || requestedDisplay == null) return false; return history[^1].geo.Display != requestedDisplay; } } }
    int Record(FrameGeometry g, string reason)
    {
        lock (H)
        {
            seq++;
            history.Add((seq, g)); if (history.Count > 64) history.RemoveAt(0);
            if (reason != "change") requestedDisplay = g.Display;
            return seq;
        }
    }
    public FrameGeometry ForSeq(int s) { lock (H) { var h = history.LastOrDefault(x => x.seq == s); return h.geo; } }
    public FrameGeometry Latest { get { lock (H) return history.Count > 0 ? history[^1].geo : geometry; } }

    public static Screen Pick()
    {
        N.GetCursorPos(out var p);
        return Screen.FromPoint(new Point(p.X, p.Y));
    }
    public static FrameGeometry GeometryOf(Screen s) => FrameGeometry.Make(s.DeviceName, s.Bounds, Dpi(s), Config.Shared.frame_long_edge);
    static double Dpi(Screen s)
    {
        try { using var g = Graphics.FromHwnd(IntPtr.Zero); return g.DpiX / 96.0; } catch { return 1; }
    }

    public void StartPolling()
    {
        timer?.Dispose();
        timer = new System.Threading.Timer(_ => Poll(), null, Config.Shared.frame_poll_ms, Config.Shared.frame_poll_ms);
    }
    /// 1초 찍기 한 번. 쉬는 중이면 찍지 않는다.
    public bool Poll()
    {
        bool pause = false; try { pause = PausePoll(); } catch { }
        return !pause && Grab(false, "change");
    }

    /// 화면 크기(규격의 포인트 = 물리 픽셀 / 배율). 윈도에는 맨 위 메뉴 막대가 없어 menubar 는 0.
    public void SendScreen(bool force = false)
    {
        var s = Pick();
        double sc = Dpi(s);
        var v = (s.Bounds.Width / sc, s.Bounds.Height / sc, sc);
        if (!force && lastScreen == v) return;
        lastScreen = v;
        Send?.Invoke(new JsonObject { ["type"] = "screen", ["w"] = v.Item1, ["h"] = v.Item2, ["scale"] = v.Item3, ["menubar"] = 0 });
    }

    /// force: 바뀌지 않아도 보낸다(capture·inspect·connect). 보냈으면 true.
    public bool Grab(bool force, string reason)
    {
        if (!Enabled || Guard.IsLocked()) return false;
        if (Interlocked.Exchange(ref busy, 1) == 1)
        {
            if (!force) return false;
            var end = Clock.Now() + 3;
            while (Interlocked.Exchange(ref busy, 1) == 1) { if (Clock.Now() > end) return false; Thread.Sleep(10); }
        }
        try
        {
            var scr = Pick();
            var geo = GeometryOf(scr);
            bool switched = geometry == null || geometry.Display != geo.Display;
            // 브라우저는 요청 찍기(force: 작업 중 capture·inspect·연결·입력창 열기)에서만 읽는다. 1초 찍기에서는 읽지 않는다.
            bool wantsBrowser = WantsBrowser();
            var bTask = force && wantsBrowser ? BrowserInfo.Begin(geo) : null;   // 찍는 동안 같이 읽는다
            var front = wantsBrowser ? BrowserInfo.FrontWindow(bTask) : default;
            if (bTask != null) Interlocked.Increment(ref BrowserReads);
            if (!force) Interlocked.Increment(ref PollShots);
            using var full = Shot(scr.Bounds);
            using var small = new Bitmap(geo.FrameW, geo.FrameH, PixelFormat.Format24bppRgb);
            using (var g = Graphics.FromImage(small))
            {
                g.InterpolationMode = InterpolationMode.HighQualityBilinear;
                g.PixelOffsetMode = PixelOffsetMode.HighQuality;
                g.DrawImage(full, new Rectangle(0, 0, geo.FrameW, geo.FrameH));
            }
            var sig = Signature(small);
            bool changed = geo != geometry || Differs(sig, lastSig);
            if (!force && !changed && !switched) return false;
            lastSig = sig;
            if (geo != geometry) SendScreen(true);
            geometry = geo;
            if (Guard.IsLocked()) return false;
            var jpeg = Jpeg(small, Config.Shared.jpeg_quality);
            int s = Record(geo, reason);
            var msg = new JsonObject
            {
                ["type"] = "frame", ["seq"] = s, ["t"] = Clock.Now(), ["w"] = geo.FrameW, ["h"] = geo.FrameH,
                ["jpeg_b64"] = Convert.ToBase64String(jpeg), ["reason"] = reason,
            };
            if (bTask != null && BrowserInfo.Finish(bTask, force) is JsonObject bi) msg["browser"] = bi;   // 주소·탭 제목은 로그에 쓰지 않는다
            if (wantsBrowser)
            {
                msg["display_id"] = geo.Display;
                if (front.H != IntPtr.Zero) msg["front_id"] = front.H.ToInt64();
                if (front.Bounds is Rectangle win && BrowserInfo.FrontRect(win, geo) is JsonArray rect) msg["front_rect"] = rect;
            }
            Send?.Invoke(msg);
            return true;
        }
        catch (Exception e) { Log.W("화면 잡기 실패: " + e.Message); return false; }
        finally { Interlocked.Exchange(ref busy, 0); }
    }

    public static Bitmap Shot(Rectangle b)
    {
        var bmp = new Bitmap(b.Width, b.Height, PixelFormat.Format24bppRgb);
        using var g = Graphics.FromImage(bmp);
        IntPtr dst = g.GetHdc();
        IntPtr src = N.GetDC(IntPtr.Zero);
        try { N.BitBlt(dst, 0, 0, b.Width, b.Height, src, b.X, b.Y, N.SRCCOPY | N.CAPTUREBLT); }
        finally { N.ReleaseDC(IntPtr.Zero, src); }
        // 포인터
        var ci = new N.CURSORINFO { cbSize = System.Runtime.InteropServices.Marshal.SizeOf<N.CURSORINFO>() };
        if (N.GetCursorInfo(ref ci) && (ci.flags & 1) != 0 && N.GetIconInfo(ci.hCursor, out var ii))
        {
            N.DrawIconEx(dst, ci.pt.X - b.X - ii.xHotspot, ci.pt.Y - b.Y - ii.yHotspot, ci.hCursor, 0, 0, 0, IntPtr.Zero, 3);
            if (ii.hbmMask != IntPtr.Zero) N.DeleteObject(ii.hbmMask);
            if (ii.hbmColor != IntPtr.Zero) N.DeleteObject(ii.hbmColor);
        }
        g.ReleaseHdc(dst);
        return bmp;
    }

    public static byte[] Jpeg(Bitmap b, int q)
    {
        var enc = ImageCodecInfo.GetImageEncoders().First(e => e.FormatID == ImageFormat.Jpeg.Guid);
        var ps = new EncoderParameters(1) { Param = { [0] = new EncoderParameter(System.Drawing.Imaging.Encoder.Quality, (long)q) } };
        using var ms = new MemoryStream();
        b.Save(ms, enc, ps);
        return ms.ToArray();
    }

    /// 64×36 흑백 축소본. 바뀜 판정용.
    public static byte[] Signature(Bitmap b)
    {
        const int w = 64, h = 36;
        using var s = new Bitmap(w, h, PixelFormat.Format24bppRgb);
        using (var g = Graphics.FromImage(s)) { g.InterpolationMode = InterpolationMode.Bilinear; g.DrawImage(b, 0, 0, w, h); }
        var o = new byte[w * h];
        var d = s.LockBits(new Rectangle(0, 0, w, h), ImageLockMode.ReadOnly, PixelFormat.Format24bppRgb);
        unsafe
        {
            for (int y = 0; y < h; y++)
            {
                byte* row = (byte*)d.Scan0 + y * d.Stride;
                for (int x = 0; x < w; x++) o[y * w + x] = (byte)((row[x * 3] * 29 + row[x * 3 + 1] * 150 + row[x * 3 + 2] * 77) >> 8);
            }
        }
        s.UnlockBits(d);
        return o;
    }

    /// 칸 중 0.3% 넘게 밝기가 6 넘게 바뀌면 바뀐 것으로 본다.
    public static bool Differs(byte[] a, byte[] b)
    {
        if (a.Length != b.Length || a.Length == 0) return true;
        int n = 0;
        for (int i = 0; i < a.Length; i++) if (Math.Abs(a[i] - b[i]) > 6) n++;
        return n / (double)a.Length > 0.003;
    }
}
