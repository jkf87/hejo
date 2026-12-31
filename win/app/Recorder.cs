using System.Runtime.InteropServices;

namespace OsdWin;

/// 말하기 키를 누른 동안 마이크를 16kHz 모노 16비트로 받아 WAV 로 쓴다(winmm waveIn).
class Recorder
{
    [StructLayout(LayoutKind.Sequential)] struct WAVEFORMATEX { public ushort wFormatTag, nChannels; public uint nSamplesPerSec, nAvgBytesPerSec; public ushort nBlockAlign, wBitsPerSample, cbSize; }
    [StructLayout(LayoutKind.Sequential)] struct WAVEHDR { public IntPtr lpData; public uint dwBufferLength, dwBytesRecorded; public IntPtr dwUser; public uint dwFlags, dwLoops; public IntPtr lpNext, reserved; }
    [DllImport("winmm.dll")] static extern int waveInOpen(out IntPtr h, int dev, ref WAVEFORMATEX f, IntPtr cb, IntPtr inst, int flags);
    [DllImport("winmm.dll")] static extern int waveInPrepareHeader(IntPtr h, IntPtr hdr, int size);
    [DllImport("winmm.dll")] static extern int waveInUnprepareHeader(IntPtr h, IntPtr hdr, int size);
    [DllImport("winmm.dll")] static extern int waveInAddBuffer(IntPtr h, IntPtr hdr, int size);
    [DllImport("winmm.dll")] static extern int waveInStart(IntPtr h);
    [DllImport("winmm.dll")] static extern int waveInReset(IntPtr h);
    [DllImport("winmm.dll")] static extern int waveInClose(IntPtr h);
    [DllImport("winmm.dll")] static extern int waveInGetNumDevs();

    const int Rate = 16000, BufBytes = 3200, NBuf = 600;   // 0.1초씩 최대 60초
    IntPtr h; IntPtr[] hdrs; IntPtr[] datas;
    public bool Recording;
    public static bool MicAvailable => waveInGetNumDevs() > 0;
    /// 이번 누름의 쉼 찾기(없으면 null). 녹음 중에는 거두는 스레드가 새 샘플을 넣는다.
    public LiveSpeech Live;
    readonly object S = new();
    short[] samples = new short[Rate * 4]; int count;   // 지금까지 받은 샘플(S 잠금)
    int next;                                            // 다음에 거둘 버퍼 번호(거두는 스레드)
    Thread poller; volatile bool polling;

    public bool Start()
    {
        if (Recording) return true;
        var f = new WAVEFORMATEX { wFormatTag = 1, nChannels = 1, nSamplesPerSec = Rate, wBitsPerSample = 16, nBlockAlign = 2, nAvgBytesPerSec = Rate * 2 };
        if (waveInOpen(out h, -1, ref f, IntPtr.Zero, IntPtr.Zero, 0) != 0) { Log.W("마이크를 열지 못함"); return false; }
        int hs = Marshal.SizeOf<WAVEHDR>();
        hdrs = new IntPtr[NBuf]; datas = new IntPtr[NBuf];
        for (int i = 0; i < NBuf; i++)
        {
            datas[i] = Marshal.AllocHGlobal(BufBytes);
            hdrs[i] = Marshal.AllocHGlobal(hs);
            Marshal.StructureToPtr(new WAVEHDR { lpData = datas[i], dwBufferLength = BufBytes }, hdrs[i], false);
            waveInPrepareHeader(h, hdrs[i], hs);
            waveInAddBuffer(h, hdrs[i], hs);
        }
        lock (S) count = 0;
        next = 0;
        waveInStart(h);
        Recording = true;
        polling = true;
        poller = new Thread(Poll) { IsBackground = true, Name = "osd-rec", Priority = ThreadPriority.AboveNormal };
        poller.Start();
        return true;
    }

    /// 다 찬 버퍼(WHDR_DONE)를 차례대로 거둬 샘플에 붙이고 쉼 찾기에 넣는다(20ms마다).
    void Poll()
    {
        while (polling) { Harvest(false); Thread.Sleep(20); }
    }

    void Harvest(bool all)
    {
        while (next < NBuf)
        {
            var hd = Marshal.PtrToStructure<WAVEHDR>(hdrs[next]);
            if ((hd.dwFlags & 1) == 0) { if (!all) return; }   // WHDR_DONE 아님
            int n = (int)hd.dwBytesRecorded / 2;
            if (n == 0 && (hd.dwFlags & 1) == 0) return;
            var b = new short[n];
            if (n > 0) Marshal.Copy(datas[next], b, 0, n);
            next++;
            if (n == 0) continue;
            lock (S)
            {
                if (count + n > samples.Length) Array.Resize(ref samples, Math.Max(samples.Length * 2, count + n));
                Array.Copy(b, 0, samples, count, n); count += n;
            }
            try { Live?.Feed(b); } catch (Exception e) { Log.W("쉼 찾기 오류: " + e.Message); }
        }
    }

    /// 처음 n 샘플(아직 그만큼 없으면 있는 만큼).
    public short[] Snapshot(int n) { lock (S) { var o = new short[Math.Min(n, count)]; Array.Copy(samples, o, o.Length); return o; } }

    /// 멈추고 WAV 를 쓴다. discard 면 버린다.
    public (string path, int ms)? Stop(bool discard = false)
    {
        if (!Recording) return null;
        Recording = false;
        polling = false;
        poller?.Join(500);
        Live?.Stopping();
        waveInReset(h);
        Harvest(true);   // 꼬리: 쉼 찾기의 마지막 말소리 자리까지 잰다(partial 은 더 보내지 않는다)
        int hs = Marshal.SizeOf<WAVEHDR>();
        for (int i = 0; i < NBuf; i++)
        {
            waveInUnprepareHeader(h, hdrs[i], hs);
            Marshal.FreeHGlobal(hdrs[i]); Marshal.FreeHGlobal(datas[i]);
        }
        waveInClose(h);
        if (discard) return null;
        short[] all; lock (S) { all = new short[count]; Array.Copy(samples, all, count); }
        int ms = (int)((long)all.Length * 1000 / Rate);
        var path = Path.Combine(Paths.AudioDir, $"talk-{DateTime.Now:yyyyMMdd-HHmmss-fff}.wav");
        using (var fs = File.Create(path)) WriteWav(fs, all);
        return (path, ms);
    }

    public static void WriteWav(Stream s, short[] pcm16)
    {
        var pcm = new byte[pcm16.Length * 2]; Buffer.BlockCopy(pcm16, 0, pcm, 0, pcm.Length);
        using var w = new BinaryWriter(s);
        w.Write("RIFF"u8.ToArray()); w.Write(36 + pcm.Length); w.Write("WAVE"u8.ToArray());
        w.Write("fmt "u8.ToArray()); w.Write(16); w.Write((short)1); w.Write((short)1); w.Write(Rate); w.Write(Rate * 2); w.Write((short)2); w.Write((short)16);
        w.Write("data"u8.ToArray()); w.Write(pcm.Length); w.Write(pcm);
    }
}
