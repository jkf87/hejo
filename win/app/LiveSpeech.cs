using System.Collections.Concurrent;
using System.Text.Json.Nodes;

namespace OsdWin;

/// 말하는 도중의 쉼 찾기(맥 LiveSpeech.swift PauseFinder 를 그대로 옮김, 수도 같다).
/// 16kHz 모노 샘플을 20ms 덩어리로 보고, 말소리 뒤에 일정 시간 조용하면 그 자리를 돌려준다. 순수 계산만 한다.
class PauseFinder
{
    public const int Frame = 320;                 // 20ms
    public int QuietFrames = 14;                  // 280ms 조용하면 쉼
    public int MinVoicedFrames = 8;               // 쉼 앞에 목소리(유성음) 160ms 이상
    public int MinSamples = 6400;                 // 0.4초보다 짧은 녹음은 보내지 않는다
    public int MaxEmits = 6;                      // 한 누름에 보내는 상한
    public double LoudOverFloor = 12.0;           // 바닥 소음보다 12dB 크면 소리
    public double QuietOverFloor = 6.0;           // 바닥 소음 + 6dB 아래면 조용
    public double QuietUnderPeak = 12.0;          // 그리고 말소리 최고보다 12dB 아래
    public double MaxVoicedZCR = 0.25;            // 영점 교차 비율. 숨소리는 높고 목소리는 낮다

    public double? FloorDB { get; private set; }
    public readonly List<int> Emits = new();
    /// 마지막 말소리(40ms 넘게 이어진 큰 소리나 유성음)가 끝난 자리.
    public int LastSpeechEnd { get; private set; }
    int pos, restN, voiced, quiet, loudRun;
    readonly short[] rest = new short[Frame];
    double peakDB = -120;

    /// 새 샘플을 넣고, 이번에 찾은 쉼 자리(샘플 번호)를 돌려준다.
    public List<int> Feed(ReadOnlySpan<short> s)
    {
        var o = new List<int>();
        int i = 0;
        if (restN > 0)
        {
            int take = Math.Min(Frame - restN, s.Length);
            s[..take].CopyTo(rest.AsSpan(restN)); restN += take; i = take;
            if (restN == Frame) { restN = 0; if (Step(rest) is int e) o.Add(e); }
        }
        while (i + Frame <= s.Length) { if (Step(s.Slice(i, Frame)) is int e) o.Add(e); i += Frame; }
        if (i < s.Length) { s[i..].CopyTo(rest.AsSpan(restN)); restN += s.Length - i; }
        return o;
    }

    public static (double db, double zcr) Measure(ReadOnlySpan<short> f)
    {
        double sum = 0; int cross = 0;
        short prev = f.Length > 0 ? f[0] : (short)0;
        foreach (var v in f)
        {
            double x = v; sum += x * x;
            if ((v >= 0) != (prev >= 0)) cross++;
            prev = v;
        }
        double rms = Math.Sqrt(sum / Math.Max(1, f.Length));
        return (20 * Math.Log10(Math.Max(rms, 1) / 32768), cross / (double)Math.Max(1, f.Length - 1));
    }

    int? Step(ReadOnlySpan<short> f)
    {
        pos += f.Length;
        var (db, zcr) = Measure(f);
        FloorDB ??= Math.Min(db, -45);   // 처음부터 말해도 바닥을 말소리로 잡지 않는다
        double fl = FloorDB.Value;
        bool loud = db > fl + LoudOverFloor && db > -60;
        bool isVoiced = loud && zcr < MaxVoicedZCR;
        // 바닥: 내려갈 때는 바로, 올라갈 때는 천천히
        FloorDB = db < fl ? Math.Max(db, -90) : fl + (db - fl) * (loud ? 0.002 : 0.05);
        loudRun = loud ? loudRun + 1 : 0;
        if (isVoiced || loudRun >= 2) LastSpeechEnd = pos;
        if (isVoiced) { voiced++; peakDB = Math.Max(peakDB, db); }
        bool isQuiet = db < fl + QuietOverFloor && db < peakDB - QuietUnderPeak;
        quiet = isQuiet ? quiet + 1 : 0;
        if (!(quiet >= QuietFrames && voiced >= MinVoicedFrames && pos >= MinSamples && Emits.Count < MaxEmits)) return null;
        Emits.Add(pos);
        voiced = 0; peakDB = -120;   // 같은 쉼에서 두 번 알리지 않는다
        return pos;
    }
}

/// 한 번 누름의 audio_partial 보내기. 쉼 찾기는 녹음 스레드, 파일 쓰기·보내기는 한 줄(queue)에서 한다.
/// 최종 audio 도 같은 줄로 보내 partial 보다 먼저 가지 않는다(맥 LiveSpeech 와 같은 꼴).
class LiveSpeech
{
    static readonly BlockingCollection<Action> q = new();
    static LiveSpeech()
    {
        new Thread(() => { foreach (var a in q.GetConsumingEnumerable()) { try { a(); } catch (Exception e) { Log.W("partial 줄 오류: " + e.Message); } } })
        { IsBackground = true, Name = "osd-partial" }.Start();
    }
    public static void Post(Action a) => q.Add(a);

    public readonly bool Enabled;
    readonly Action<JsonObject> send;
    readonly Func<int, short[]> snapshot;
    readonly string dir;
    readonly PauseFinder finder;
    int seq;                      // 녹음 스레드
    int sentSeq, sentEnd;         // 줄
    bool finalized;               // 줄
    volatile bool stopping;       // 녹음이 멈추는 중: 남은 샘플로 꼬리만 재고 partial 은 보내지 않는다
    readonly string tag = ((long)(Clock.Now() * 1000)).ToString();
    public Action<int, int> OnPause;   // 시험용: (seq, 샘플 자리)

    public LiveSpeech(bool enabled, string dir, Func<int, short[]> snapshot, Action<JsonObject> send, PauseFinder finder = null)
    { Enabled = enabled; this.dir = dir; this.snapshot = snapshot; this.send = send; this.finder = finder ?? new PauseFinder(); }

    /// 녹음 스레드에서: 새 샘플. 쉼을 찾으면 쓰기를 줄에 넣고 바로 돌아온다.
    public void Feed(ReadOnlySpan<short> p)
    {
        if (!Enabled) return;
        foreach (var end in finder.Feed(p))
        {
            if (stopping) continue;
            int s = ++seq;
            OnPause?.Invoke(s, end);
            q.Add(() => WritePartial(s, end));
        }
    }
    public void Stopping() => stopping = true;

    void WritePartial(int s, int end)
    {
        if (finalized) return;
        var samples = snapshot(end);
        if (samples.Length != end) return;
        var path = Path.Combine(dir, $"partial_{tag}_{s}.wav");
        try { using var fs = File.Create(path); Recorder.WriteWav(fs, samples); }
        catch (Exception e) { Log.W("partial WAV 저장 실패: " + e.Message); return; }
        sentSeq = s; sentEnd = end;
        send(new JsonObject { ["type"] = "audio_partial", ["path"] = path, ["ms"] = end * 1000 / 16000, ["seq"] = s });
    }

    public int LastSpeechEnd => finder.LastSpeechEnd;

    /// 키를 뗐을 때: 최종 audio 를 앞 partial 들 뒤에 보낸다. 마지막 partial 뒤로 말소리가 없었으면 tail_silent.
    public void Finish(string path, int ms, int lastSpeech)
    {
        if (!Enabled) { send(new JsonObject { ["type"] = "audio", ["path"] = path, ["ms"] = ms }); return; }
        q.Add(() =>
        {
            finalized = true;
            send(new JsonObject
            {
                ["type"] = "audio", ["path"] = path, ["ms"] = ms, ["partial_seq"] = sentSeq,
                ["tail_silent"] = sentSeq > 0 && lastSpeech <= sentEnd,
            });
        });
    }

    /// 녹음을 버렸다(너무 짧음·잠김): 남은 partial 을 보내지 않고 브레인에 알린다.
    public void Drop()
    {
        if (!Enabled) return;
        q.Add(() => { finalized = true; send(new JsonObject { ["type"] = "talk_drop" }); });
    }

    /// 10분 넘은 partial 파일을 지운다.
    public static void Sweep(string dir) => q.Add(() =>
    {
        foreach (var f in Directory.EnumerateFiles(dir, "partial_*.wav"))
            try { if (DateTime.Now - File.GetLastWriteTime(f) > TimeSpan.FromMinutes(10)) File.Delete(f); } catch { }
    });

    /// 줄에 앞서 넣은 일이 다 끝날 때까지 기다린다(시험용).
    public static void Drain(int ms = 2000) { var ev = new ManualResetEventSlim(); q.Add(ev.Set); ev.Wait(ms); }
}

/// 시험용 소리(맥 SelfTestSpeech.swift SpeechSignals 와 같은 식·같은 씨앗).
static class SpeechSignals
{
    public const int Rate = 16000;
    static short Clamp(double v) => (short)Math.Clamp((long)v, short.MinValue, short.MaxValue);
    public static short[] Voice(double sec, double db = -18, double f0 = 140)
    {
        int n = (int)(sec * Rate); double amp = 32767 * Math.Pow(10, db / 20);
        var o = new short[n];
        for (int i = 0; i < n; i++)
        {
            double t = (double)i / Rate;
            double env = 0.6 + 0.4 * Math.Sin(2 * Math.PI * 4 * t);
            double x = Math.Sin(2 * Math.PI * f0 * t) + 0.5 * Math.Sin(2 * Math.PI * 2 * f0 * t) + 0.3 * Math.Sin(2 * Math.PI * 3 * f0 * t);
            o[i] = Clamp(amp * env * x / 1.8);
        }
        return o;
    }
    public static short[] Noise(double sec, double db, ulong seed = 7)
    {
        unchecked
        {
            ulong s = seed * 6364136223846793005UL + 1442695040888963407UL;
            double amp = 32767 * Math.Pow(10, db / 20) * 1.7;
            var o = new short[(int)(sec * Rate)];
            for (int i = 0; i < o.Length; i++)
            {
                s = s * 6364136223846793005UL + 1442695040888963407UL;
                double u = (s >> 11) / (double)(1UL << 53) * 2 - 1;
                o[i] = Clamp(amp * u);
            }
            return o;
        }
    }
    public static short[] Quiet(double sec) => Noise(sec, -66, 3);
    public static short[] Mix(short[] a, short[] b)
    {
        var o = new short[Math.Max(a.Length, b.Length)];
        for (int i = 0; i < o.Length; i++) o[i] = Clamp((i < a.Length ? a[i] : 0) + (i < b.Length ? b[i] : 0));
        return o;
    }
    public static short[] Cat(params short[][] parts) => parts.SelectMany(x => x).ToArray();
    /// 녹음 스레드처럼 683 샘플씩 넣는다(맥과 같은 덩어리).
    public static List<int> Run(short[] s, PauseFinder f)
    {
        var o = new List<int>();
        for (int i = 0; i < s.Length; i += 683) o.AddRange(f.Feed(s.AsSpan(i, Math.Min(683, s.Length - i))));
        return o;
    }
    public static short[] ReadWav(string path)
    {
        var d = File.ReadAllBytes(path);
        int i = 12;
        while (i + 8 <= d.Length)
        {
            var id = System.Text.Encoding.ASCII.GetString(d, i, 4); int n = BitConverter.ToInt32(d, i + 4);
            if (id == "data") { var o = new short[Math.Min(n, d.Length - i - 8) / 2]; Buffer.BlockCopy(d, i + 8, o, 0, o.Length * 2); return o; }
            i += 8 + n + (n & 1);
        }
        return Array.Empty<short>();
    }
}
