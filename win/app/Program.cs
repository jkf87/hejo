using System.Text;
using System.Windows.Forms;

namespace OsdWin;

static class Program
{
    /// 같은 설정 폴더로 켠 앱 하나를 가리키는 이름 끝(설정 폴더 경로의 해시).
    public static string SupportTag(string path) => Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(Encoding.UTF8.GetBytes(path.ToLowerInvariant())))[..12];
    static string Tag => SupportTag(Paths.Support);
    public static string QuitEventName => "Local\\hejo-win-quit-" + Tag;

    [STAThread]
    static int Main(string[] args)
    {
        // Paths, Config, Log 등에서 처음 환경을 읽기 전에 현재 프로세스에만 적용한다.
        foreach (var (name, value) in Upgrade.Fallbacks(Environment.GetEnvironmentVariables()))
            Environment.SetEnvironmentVariable(name, value);

        // 창 앱이라 콘솔이 없다. 돌려 받은 표준 출력에 UTF-8 로 쓴다.
        try { Console.SetOut(new StreamWriter(Console.OpenStandardOutput(), new UTF8Encoding(false)) { AutoFlush = true }); } catch { }
        N.SetProcessDpiAwarenessContext((IntPtr)(-4));   // 모니터별 DPI 인식 v2: 좌표는 모두 물리 픽셀
        if (args.Length > 0)
        {
            if (args[0] == "--selftest")
            {
                var temp = Directory.CreateTempSubdirectory("hejo-selftest-");
                try
                {
                    Environment.SetEnvironmentVariable("HEJO_SUPPORT_DIR", temp.FullName);
                    return args.Length > 1 && args[1] == "look" ? SelfTestLook.Run() : SelfTest.Run();
                }
                finally { temp.Delete(true); }
            }
            if (args[0] == "--ui-board") return UiBoard.Render(args.Length > 1 ? args[1] : "ui_board_win.png", args.Length > 2 && float.TryParse(args[2], System.Globalization.NumberStyles.Float, System.Globalization.CultureInfo.InvariantCulture, out var bs) ? bs : 1, args.Length > 3 ? args[3] : "all");
            if (args[0] == "--make-icon") { Glyphs.WriteIco(args.Length > 1 ? args[1] : "hejo.ico"); return 0; }
            if (args[0] == "--typetest") return SelfTest.TypeTest();
            if (args[0] == "--resultprobe") return SelfTest.ResultProbe(args[1]);
            if (args[0] == "--captureprobe") return SelfTest.CaptureProbe(args[1]);
            if (args[0] == "--drive-type") return SelfTest.DriveType(args[1]);
            if (args[0] == "--browser-probe") return SelfTest.BrowserProbe();
            if (args[0] == "--pause-wav") return SelfTest.PauseWav(args.Skip(1).ToArray());
            if (args[0] == "--setup-plan") return SetupPlanCmd.Run();
            if (args[0] == "--quit")
            {
                // 켜져 있는 앱(같은 설정 폴더)에 「끝내기」를 보낸다. 없으면 1.
                if (!EventWaitHandle.TryOpenExisting(QuitEventName, out var ev)) { Console.WriteLine("not running"); return 1; }
                using (ev) ev.Set();
                Console.WriteLine("quit sent"); return 0;
            }
            if (args[0] == "--box-png" && args.Length >= 4)
            {
                // 화면 그림 위에 테두리를 그려 PNG 로 쓴다(창을 띄우지 않는다, 맥 --box-png 와 같다).
                // --box-png <입력 그림> <출력.png> <JSON [[x,y,x2,y2,"이름"],…] 또는 @JSON파일> [모니터 배율, 기본 1] [색]
                // 그림 픽셀 = 화면 픽셀 = 프레임 픽셀. 배율은 여백·선·이름표 크기에만 쓴다(1.25 = 125%).
                // PowerShell 5 는 인자 속 큰따옴표를 지우므로 @파일 로도 받는다.
                var json = args[3].StartsWith("@") ? File.ReadAllText(args[3][1..], System.Text.Encoding.UTF8) : args[3];
                var raw = System.Text.Json.Nodes.JsonNode.Parse(json) as System.Text.Json.Nodes.JsonArray ?? new();
                var boxes = raw.OfType<System.Text.Json.Nodes.JsonArray>().Where(b => b.Count >= 4)
                    .Select(b => ((double)b[0], (double)b[1], (double)b[2], (double)b[3], b.Count > 4 ? (string)b[4] : null)).ToList();
                double sc = args.Length > 4 && double.TryParse(args[4], System.Globalization.NumberStyles.Float, System.Globalization.CultureInfo.InvariantCulture, out var v) ? v : 1;
                var specs = BoxMark.RenderPNG(args[1], args[2], boxes, args.Length > 5 ? args[5] : "red", sc);
                foreach (var s in specs) Console.WriteLine($"상자 {(int)s.Rect.X},{(int)s.Rect.Y} {(int)s.Rect.Width}x{(int)s.Rect.Height}{(s.Clipped ? " 잘라 맞춤" : "")}");
                Console.WriteLine("→ " + args[2]);
                return 0;
            }
            if (args[0] == "--setup-board") { SetupPainter.Board(args.Length > 1 ? args[1] : "setup_board_win.png"); return 0; }
            if (args[0] == "--notice")
            {
                Application.EnableVisualStyles();
                var f = new NoticeForm(args.Length > 2 ? args[2] : "해조 시험", int.Parse(args[1]));
                Application.Run(f);
                return f.Code;
            }
            return Tools.Run(args);
        }
        // 같은 설정 폴더로 두 번 켜지 않는다. 다른 폴더(시험 앱)는 켜지되, 말하기 키는 듣지 않고 알린다(App.TryStartKeys).
        using var single = new Mutex(true, "Local\\hejo-win-app-" + Tag, out bool first);
        if (!first) { Log.W("이미 켜져 있음"); return 3; }
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        // 키 감시·화면 캡처·브레인 시작 전에 기다린다. 취소하면 이번 실행만 끝낸다.
        while (Environment.GetEnvironmentVariable("HEJO_DRYRUN") != "1" && OtherApp.LegacyRunning())
        {
            if (MessageBox.Show("옛 앱을 먼저 끝내 주세요.\n알림 영역에서 옛 앱을 끝낸 뒤 「다시 시도」를 누르세요.",
                                "해조", MessageBoxButtons.RetryCancel, MessageBoxIcon.Warning) != DialogResult.Retry)
                return 3;
        }
        Application.Run(new App());
        return 0;
    }
}
