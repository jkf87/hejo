using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace OsdWin;

/// 앱이 넣은 입력에 붙이는 표식(dwExtraInfo). "OPENSKYD" 8바이트.
static class Mark { public static readonly IntPtr Value = unchecked((IntPtr)0x4F50454E534B5944L); }

static class Upgrade
{
    public const string OldName = "openskydive";

    // Windows 환경 변수는 대소문자를 구별하지 않는다. 새 값은 빈 문자열이어도 그대로 둔다.
    public static Dictionary<string, string> Fallbacks(System.Collections.IDictionary variables)
    {
        const string prefix = "OPENSKYDIVE_";
        var keys = new HashSet<string>(variables.Keys.Cast<string>(), StringComparer.OrdinalIgnoreCase);
        var missing = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        foreach (var key in keys)
        {
            if (!key.StartsWith(prefix, StringComparison.OrdinalIgnoreCase) || key.Length == prefix.Length) continue;
            string name = "HEJO_" + key[prefix.Length..].ToUpperInvariant();
            if (!keys.Contains(name)) missing[name] = (string)variables[key];
        }
        return missing;
    }

    public static string SupportDir(string local, string name, string custom) =>
        string.IsNullOrWhiteSpace(custom) ? Path.Combine(local, name) : custom;

    // 먼저 검증한 바이트만 새 폴더에 쓴다. 두 프로세스가 함께 시작해도 기존 파일을 덮지 않는다.
    public static string PrepareConfig(string local, string name, string custom)
    {
        string dest = Path.Combine(SupportDir(local, name, custom), "config.json");
        if (custom != null || name != "hejo" || File.Exists(dest)) return dest;
        string source = Path.Combine(local, OldName, "config.json");
        if (!File.Exists(source)) return dest;
        string tmp = dest + "." + Guid.NewGuid().ToString("N") + ".tmp";
        try
        {
            byte[] bytes = File.ReadAllBytes(source);
            using var input = new MemoryStream(bytes);
            using var reader = new StreamReader(input, new UTF8Encoding(false, true));
            using var doc = JsonDocument.Parse(reader.ReadToEnd());
            if (doc.RootElement.ValueKind != JsonValueKind.Object) return dest;
            var keys = new HashSet<string>(StringComparer.Ordinal);
            foreach (var item in doc.RootElement.EnumerateObject())
                if (!keys.Add(item.Name)) return dest;  // 중복 키는 JsonObject에서 읽을 수 없다.
            Directory.CreateDirectory(Path.GetDirectoryName(dest));
            File.WriteAllBytes(tmp, bytes);
            File.Move(tmp, dest, overwrite: false);
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or JsonException or ArgumentException or InvalidOperationException)
        {
            // 읽지 못하거나 깨진 옛 설정은 그대로 둔다. Config.Load가 새 설치 기본값을 쓴다.
        }
        finally { try { File.Delete(tmp); } catch (IOException) { } catch (UnauthorizedAccessException) { } }
        return dest;
    }
}

static class Paths
{
    // SupportName과 ConnectionFile만 부르는 시험은 실제 설정 폴더에 접근하지 않는다.
    static class Current
    {
        public static readonly string Support;
        public static readonly Lazy<string> Config;
        static Current()
        {
            string local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
            string name = SupportName(AppContext.BaseDirectory);
            string custom = Environment.GetEnvironmentVariable("HEJO_SUPPORT_DIR") ?? Environment.GetEnvironmentVariable("HEJO_HOME");
            Support = Upgrade.SupportDir(local, name, custom);
            Directory.CreateDirectory(Support);
            // 뮤텍스 확인·--quit은 설정을 읽지 않는다. 옛 앱이 끝난 뒤 처음 설정을 읽을 때 이어받는다.
            Config = new(() => Upgrade.PrepareConfig(local, name, custom));
        }
    }
    /// %LOCALAPPDATA%\hejo (맥의 ~/Library/Application Support/hejo 자리)
    public static string Support => Current.Support;
    /// 설정 폴더 이름. 시험 설치(hejo-setuptest)는 설치 폴더의 support_name.txt 로 이름을 바꾼다(맥의 다른 번들 ID 자리).
    public static string SupportName(string exeDir)
    {
        try
        {
            var f = Path.Combine(exeDir, "support_name.txt");
            if (File.Exists(f))
            {
                var n = File.ReadAllText(f).Trim();
                if (System.Text.RegularExpressions.Regex.IsMatch(n, "^hejo[a-z0-9-]{0,30}$")) return n;
            }
        }
        catch { }
        return "hejo";
    }
    /// 브레인이 연 TCP 자리와 이번 실행의 토큰(브레인이 씀).
    public static string ConnectionFile(string support, string custom) =>
        string.IsNullOrEmpty(custom) ? Path.Combine(support, "brain.json") : custom;
    public static string BrainConn => ConnectionFile(Support, Environment.GetEnvironmentVariable("HEJO_CONN"));
    public static string Config => Current.Config.Value;
    public static string AudioDir { get { var p = Path.Combine(Support, "audio"); Directory.CreateDirectory(p); return p; } }
}

/// 설정 파일: %LOCALAPPDATA%\hejo\config.json. 빠진 키는 기본값.
class Config
{
    public string talk_key = "right_control";   // right_control | right_alt | right_shift | f13..f24 | vk:NN
    public int stop_double_ms = 500;
    public int key_interval_ms = 35;
    public int frame_long_edge = 1056;
    public int frame_poll_ms = 1000;
    public int jpeg_quality = 70;
    public double wheel_px_per_notch = 100;      // 휠 한 칸(120)이 굴리는 화면 픽셀(추정값)
    public double ui_scale = 1.0;                // 화면 상자 크기(0.8~1.6, 맥과 같음)
    public bool confirm_delete = true;

    public static Config Shared = Load();

    public static Config Load()
    {
        var c = new Config();
        try
        {
            if (!File.Exists(Paths.Config))
            {
                // 새 설치: setup_done false 로 만들고 mode 는 쓰지 않는다(규격 2절)
                var fresh = (JsonObject)JsonNode.Parse(c.ToJson()); fresh["setup_done"] = false;
                File.WriteAllText(Paths.Config, fresh.ToJsonString(new JsonSerializerOptions { WriteIndented = true }), new UTF8Encoding(false));
                return c;
            }
            var o = JsonNode.Parse(File.ReadAllText(Paths.Config)) as JsonObject;
            if (o == null) return c;
            if (o["talk_key"] is JsonValue a && a.TryGetValue(out string tk)) c.talk_key = tk;
            if (o["stop_double_ms"] is JsonValue b && b.TryGetValue(out int sd)) c.stop_double_ms = sd;
            if (o["key_interval_ms"] is JsonValue d && d.TryGetValue(out int ki)) c.key_interval_ms = ki;
            if (o["frame_long_edge"] is JsonValue e && e.TryGetValue(out int fl)) c.frame_long_edge = fl;
            if (o["frame_poll_ms"] is JsonValue f && f.TryGetValue(out int fp)) c.frame_poll_ms = fp;
            if (o["jpeg_quality"] is JsonValue g && g.TryGetValue(out int jq)) c.jpeg_quality = jq;
            if (o["wheel_px_per_notch"] is JsonValue h && h.TryGetValue(out double wp)) c.wheel_px_per_notch = wp;
            if (o["ui_scale"] is JsonValue us && us.TryGetValue(out double uv)) c.ui_scale = Look.ClampScale(uv);
            c.confirm_delete = ReadConfirmDelete(o);
        }
        catch (Exception ex) { Log.W("설정 읽기 실패: " + ex.Message); }
        return c;
    }

    public static bool ReadConfirmDelete(JsonObject o) =>
        o["confirm_delete"] is JsonValue v && v.TryGetValue(out bool enabled) ? enabled : true;

    public string ToJson() => new JsonObject
    {
        ["talk_key"] = talk_key, ["stop_double_ms"] = stop_double_ms, ["key_interval_ms"] = key_interval_ms,
        ["frame_long_edge"] = frame_long_edge, ["frame_poll_ms"] = frame_poll_ms, ["jpeg_quality"] = jpeg_quality,
        ["wheel_px_per_notch"] = wheel_px_per_notch, ["ui_scale"] = ui_scale,
        ["confirm_delete"] = confirm_delete,
    }.ToJsonString(new JsonSerializerOptions { WriteIndented = true });

    /// 말하기 키 → 가상 키 코드.
    /// 말하기 키인가. 한국어 1종 키보드(kbd101a)는 오른쪽 Ctrl 자리가 VK_HANJA(스캔 0x1D),
    /// 오른쪽 Alt 자리가 VK_HANGUL(스캔 0x38)을 보낸다(murdic hotkey.py 와 같은 판정). 따로 있는 한/영·한자 키는 아니다.
    /// 키를 삼키지 않으므로 한/영·한자 동작은 그대로 간다.
    public bool IsTalk(int vk, int scan)
    {
        int t = TalkVk;
        if (vk == t) return true;
        if (t == 0xA3 && vk == 0x19 && scan == 0x1D) return true;
        if (t == 0xA5 && vk == 0x15 && scan == 0x38) return true;
        return false;
    }

    public int TalkVk => talk_key switch
    {
        "right_control" => 0xA3, "right_alt" => 0xA5, "right_shift" => 0xA1, "left_control" => 0xA2,
        _ when talk_key.StartsWith("vk:") && int.TryParse(talk_key[3..], out int v) => v,
        _ => KeyNames.Vk(talk_key) is int k ? k : 0xA3,
    };
}

static class Clock
{
    static readonly double baseT = (DateTime.UtcNow - DateTime.UnixEpoch).TotalSeconds;
    static readonly System.Diagnostics.Stopwatch sw = System.Diagnostics.Stopwatch.StartNew();
    /// epoch 초(소수). 시작 때 맞춘 벽시계 + 고해상도 경과 시간.
    public static double Now() => baseT + sw.Elapsed.TotalSeconds;
}

static class Log
{
    static readonly object L = new();
    public static bool Test = Environment.GetEnvironmentVariable("HEJO_DRYRUN") == "1";
    public static void W(string s)
    {
        var line = Clock.Now().ToString("F3") + " " + s + "\n";
        lock (L)
        {
            try { File.AppendAllText(Path.Combine(Paths.Support, Test ? "app_test.log" : "app.log"), line, new UTF8Encoding(false)); } catch { }
            try { Console.Error.Write(line); } catch { }
        }
    }
}
