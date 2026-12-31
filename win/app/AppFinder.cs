using System.Diagnostics;

namespace OsdWin;

/// 앱 찾기: 시작 메뉴의 앱 목록(shell:AppsFolder)에서 이름으로 찾는다. 한글·영문 이름과 몇 가지 별명을 받는다.
/// 카카오톡은 이 앱이 열지 않는다(PC 로그인은 한 대뿐이라 맥 카톡이 끊길 수 있다).
static class AppFinder
{
    public record Candidate(string Name, string Id);

    static readonly Dictionary<string, string[]> Alias = new()
    {
        ["계산기"] = new[] { "calculator", "calc", "계산기" },
        ["메모장"] = new[] { "notepad", "메모장", "텍스트 편집기", "textedit" },
        ["설정"] = new[] { "settings", "설정", "시스템 설정", "system settings", "제어판 설정" },
        ["파일 탐색기"] = new[] { "file explorer", "explorer", "탐색기", "파일 탐색기", "finder", "파인더" },
        ["Microsoft Edge"] = new[] { "edge", "microsoft edge", "엣지", "브라우저", "browser", "safari", "사파리" },
        ["그림판"] = new[] { "paint", "mspaint", "그림판" },
    };
    static readonly string[] Blocked = { "kakaotalk", "카카오톡", "kakao", "카카오" };

    static List<Candidate> cache; static double cacheAt;
    public static Func<List<Candidate>> List = RealList;

    static string Norm(string s) => new string((s ?? "").ToLowerInvariant().Where(c => !char.IsWhiteSpace(c) && c != '.' && c != '-').ToArray());

    public static bool IsBlocked(string name)
    {
        var n = Norm(name);
        return Blocked.Any(b => n.Contains(Norm(b)));
    }

    public static Candidate Find(string name)
    {
        if (string.IsNullOrWhiteSpace(name)) return null;
        if (IsBlocked(name)) { Log.W("앱 열기 막음(카카오톡)"); return null; }
        var apps = List();
        var n = Norm(name);
        if (n.EndsWith("exe")) n = n[..^3];
        // 별명 → 대표 이름
        var targets = new List<string> { n };
        foreach (var (k, v) in Alias) if (v.Any(a => Norm(a) == n) || Norm(k) == n) targets.Add(Norm(k));
        foreach (var t in targets)
        {
            var hit = apps.FirstOrDefault(a => Norm(a.Name) == t);
            if (hit != null && !IsBlocked(hit.Name)) return hit;
        }
        foreach (var t in targets)
        {
            var hit = apps.Where(a => Norm(a.Name).StartsWith(t) && t.Length >= 2).OrderBy(a => a.Name.Length).FirstOrDefault();
            if (hit != null && !IsBlocked(hit.Name)) return hit;
        }
        return null;
    }

    static List<Candidate> RealList()
    {
        if (cache != null && Clock.Now() - cacheAt < 120) return cache;
        var o = new List<Candidate>();
        var th = new Thread(() =>
        {
            try
            {
                var t = Type.GetTypeFromProgID("Shell.Application");
                dynamic sh = Activator.CreateInstance(t);
                dynamic folder = sh.NameSpace("shell:AppsFolder");
                foreach (dynamic it in folder.Items())
                {
                    string name = it.Name, path = it.Path;
                    if (!string.IsNullOrEmpty(name) && !string.IsNullOrEmpty(path)) o.Add(new Candidate(name, path));
                }
            }
            catch (Exception e) { Log.W("앱 목록 읽기 실패: " + e.Message); }
        });
        th.SetApartmentState(ApartmentState.STA);
        th.Start();
        th.Join(8000);
        if (o.Count > 0) { cache = o; cacheAt = Clock.Now(); }
        return o;
    }

    /// 연다(켜져 있으면 그 앱이 앞으로 온다). 맨 앞 창이 바뀔 때까지 최대 3초 기다린다. nap 은 멈춤을 본다.
    public static void Open(Candidate app, Action nap)
    {
        var before = N.GetForegroundWindow();
        Process.Start(new ProcessStartInfo("explorer.exe", "shell:AppsFolder\\" + app.Id) { UseShellExecute = false });
        double end = Clock.Now() + 3;
        while (Clock.Now() < end)
        {
            nap();
            var fg = N.GetForegroundWindow();
            if (fg != IntPtr.Zero && fg != before && N.IsWindowVisible(fg)) { Thread.Sleep(250); return; }
        }
        Log.W("앱 창이 3초 안에 앞에 오지 않음: " + app.Name);
    }
}
