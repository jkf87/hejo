using System.Net.Sockets;
using System.Text;
using System.Text.Json.Nodes;

namespace OsdWin;

/// 브레인의 127.0.0.1 TCP 자리에 붙는 한 줄 JSON 연결. 자리와 토큰은 브레인이 실행마다 새로 쓰는 brain.json 에서 읽는다.
/// 끊기면 다시 붙는다(파일을 다시 읽는다).
class Conn
{
    /// hello 의 caps. path: drag 에 점 목록(한 획 끌기)을 받는다. audio_partial: 말하는 도중 쉼마다 녹음을 보내고 hearing 을 보인다.
    /// name_check: click 의 expect_name 을 누르기 직전에 본다. browser_info: 브레인이 알리면 로컬 모드 frame 에 browser 를 붙인다.
    /// type_open: 타이핑 칸을 열고 닫을 때 알린다(브레인 caps 에 type_open 이 있을 때만 보낸다).
    /// box: 화면 위 테두리(클릭 통과 덧그림, TASK_winbox). 알리면 브레인이 지시문·출력 틀에 box 를 넣는다.
    /// read_name: 브레인이 guard_names 를 붙인 왼쪽 누르기는 누르기 직전 그 자리 이름을 읽어 guard_words 에 걸리면 묻게 한다(TASK_namelessguard).
    public static readonly string[] Caps = { "front_title", "send_guard", "path", "audio_partial", "name_check", "browser_info", "type_open", "box", "read_name" };

    public Action<JsonObject> OnMessage;
    public Action OnDisconnect, OnConnect;
    public volatile bool Connected;
    readonly object W = new();
    NetworkStream stream;
    volatile bool stopped;

    public void Start() => new Thread(Loop) { IsBackground = true, Name = "osd-conn" }.Start();
    public void Close() { stopped = true; try { stream?.Close(); } catch { } }

    static (string host, int port, string token)? ReadConn()
    {
        try
        {
            var o = JsonNode.Parse(File.ReadAllText(Paths.BrainConn)) as JsonObject;
            var host = (string)o?["host"] ?? "127.0.0.1";
            if (host != "127.0.0.1" && host != "localhost") { Log.W("brain.json 의 host 가 로컬이 아님: 붙지 않음"); return null; }
            return (host, (int)o["port"], (string)o["token"]);
        }
        catch { return null; }
    }

    void Loop()
    {
        double backoff = 0.2;
        while (!stopped)
        {
            TcpClient c = null;
            var conf = ReadConn();
            try
            {
                if (conf == null) throw new IOException("brain.json 없음");
                c = new TcpClient { NoDelay = true };
                c.Connect("127.0.0.1", conf.Value.port);
            }
            catch
            {
                c?.Dispose();
                Thread.Sleep((int)(backoff * 1000)); backoff = Math.Min(backoff * 2, 2.0); continue;
            }
            backoff = 0.2;
            lock (W) { stream = c.GetStream(); Connected = true; }
            Log.W($"브레인 연결: 127.0.0.1:{conf.Value.port}");
            Send(new JsonObject
            {
                ["type"] = "hello", ["role"] = "mac", ["v"] = 1, ["os"] = "windows", ["token"] = conf.Value.token,
                ["caps"] = new JsonArray(Caps.Select(c => (JsonNode)c).ToArray()),
            });
            OnConnect?.Invoke();
            var buf = new List<byte>();
            var chunk = new byte[65536];
            try
            {
                while (!stopped)
                {
                    int n = stream.Read(chunk, 0, chunk.Length);
                    if (n <= 0) break;
                    for (int i = 0; i < n; i++)
                    {
                        if (chunk[i] != 0x0A) { buf.Add(chunk[i]); continue; }
                        if (buf.Count > 0)
                        {
                            var line = Encoding.UTF8.GetString(buf.ToArray());
                            buf.Clear();
                            JsonObject o = null;
                            try { o = JsonNode.Parse(line) as JsonObject; } catch { Log.W("잘못된 줄"); }
                            if (o != null) { try { OnMessage?.Invoke(o); } catch (Exception e) { Log.W("메시지 처리 오류: " + e.Message); } }
                        }
                    }
                }
            }
            catch { }
            lock (W) { Connected = false; stream = null; }
            try { c.Dispose(); } catch { }
            OnDisconnect?.Invoke();
            Log.W("브레인 끊김. 다시 붙는다");
        }
    }

    public void Send(JsonObject o)
    {
        var d = Encoding.UTF8.GetBytes(o.ToJsonString() + "\n");
        lock (W)
        {
            if (stream == null) return;
            try { stream.Write(d, 0, d.Length); } catch { }
        }
    }
}
