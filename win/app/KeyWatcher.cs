using System.Drawing;
using System.Runtime.InteropServices;

namespace OsdWin;

/// 전역 키·마우스 감시(저수준 훅, UI 스레드에서 건다). 앱이 넣은 입력(표식)은 멈춤·말하기로 보지 않는다.
/// 마우스 훅은 확인 창이 「사람의 클릭」만 받도록, 마지막 누름이 넣어진(injected) 것인지 기록한다.
class KeyWatcher
{
    public Action<bool> OnTalk;
    public Action OnStop;
    /// 말하기 키를 짧게 두 번 톡톡: 타이핑 칸(LIVE_CONTRACT 더한 약속). 한 번 누름 0.25초 안, 사이 0.4초 안, 사이에 다른 키 없음.
    public Action OnDoubleTap;
    /// 상자(box) 지우기: 사람이 굴림(이 앱이 넣은 굴림은 실행기가 따로 지운다), 사람이 Esc 를 누름(한 번만 눌러도).
    public Action OnUserScroll, OnEsc;
    /// 사람이 굴린 세로 휠(화면 점, 값). true 를 돌려주면 휠을 먹는다(결과 창이 받음: 뒤 창은 움직이지 않는다).
    public Func<Point, int, bool> OnWheelAt;
    /// 굴림 메시지이고 이 앱이 넣은 것(표식)이 아니면 true.
    public static bool IsUserScroll(int msg, IntPtr extra) => (msg == 0x020A || msg == 0x020E) && extra != Mark.Value;
    public const double TapMax = 0.25, TapGap = 0.4;
    double talkDownAt, lastTapUp = double.NegativeInfinity;
    bool secondTap, otherKey;
    public int IgnoredSynthetic;
    public volatile bool LastDownInjected;
    public double LastDownAt;
    double lastEsc;
    bool talkDown, escHeld;
    IntPtr kh, mh;
    N.HookProc kp, mp;   // GC 막기

    public bool Start()
    {
        kp = KeyProc; mp = MouseProc;
        var mod = N.GetModuleHandle(null);
        kh = N.SetWindowsHookEx(N.WH_KEYBOARD_LL, kp, mod, 0);
        mh = N.SetWindowsHookEx(N.WH_MOUSE_LL, mp, mod, 0);
        return kh != IntPtr.Zero && mh != IntPtr.Zero;
    }
    public void Stop() { if (kh != IntPtr.Zero) N.UnhookWindowsHookEx(kh); if (mh != IntPtr.Zero) N.UnhookWindowsHookEx(mh); }

    IntPtr KeyProc(int code, IntPtr w, IntPtr l)
    {
        if (code >= 0)
        {
            var k = Marshal.PtrToStructure<N.KBDLLHOOKSTRUCT>(l);
            int msg = (int)w;
            bool down = msg == 0x0100 || msg == 0x0104, up = msg == 0x0101 || msg == 0x0105;
            try { Handle((int)k.vkCode, down, up, k.dwExtraInfo == Mark.Value, Clock.Now(), (int)k.scanCode); } catch { }
        }
        return N.CallNextHookEx(IntPtr.Zero, code, w, l);
    }

    IntPtr MouseProc(int code, IntPtr w, IntPtr l)
    {
        if (code >= 0)
        {
            int msg = (int)w;
            if (msg == 0x020A || msg == 0x020E)
            {
                var s = Marshal.PtrToStructure<N.MSLLHOOKSTRUCT>(l);
                if (msg == 0x020A && s.dwExtraInfo != Mark.Value && OnWheelAt != null)
                {
                    bool ate = false;
                    try { ate = OnWheelAt(new Point(s.pt.X, s.pt.Y), (short)(s.mouseData >> 16)); } catch { }
                    if (ate) return (IntPtr)1;
                }
                if (IsUserScroll(msg, s.dwExtraInfo)) try { OnUserScroll?.Invoke(); } catch { }
            }
            if (msg == 0x0201 || msg == 0x0204 || msg == 0x0207)   // 왼·오른·가운데 누름
            {
                var m = Marshal.PtrToStructure<N.MSLLHOOKSTRUCT>(l);
                LastDownInjected = (m.flags & 0x01) != 0 || m.dwExtraInfo == Mark.Value;   // LLMHF_INJECTED
                LastDownAt = Clock.Now();
            }
        }
        return N.CallNextHookEx(IntPtr.Zero, code, w, l);
    }

    /// 훅과 시험이 같이 쓰는 판정.
    public void Handle(int vk, bool down, bool up, bool synthetic, double t, int scan = 0)
    {
        if (synthetic)
        {
            if (vk == 0x1B && down) IgnoredSynthetic++;
            return;
        }
        if (Config.Shared.IsTalk(vk, scan))
        {
            bool? d = down ? true : up ? false : null;
            if (d is bool dd && dd != talkDown)
            {
                talkDown = dd;
                if (dd) { secondTap = t - lastTapUp <= TapGap; talkDownAt = t; otherKey = false; }
                OnTalk?.Invoke(dd);
                if (!dd)
                {
                    bool tap = t - talkDownAt <= TapMax && !otherKey;
                    if (tap && secondTap) { lastTapUp = double.NegativeInfinity; OnDoubleTap?.Invoke(); }
                    else lastTapUp = tap ? t : double.NegativeInfinity;
                }
            }
            return;
        }
        if (down) { otherKey = true; lastTapUp = double.NegativeInfinity; }   // 단축키(오른쪽 Ctrl+C 등)는 톡톡으로 세지 않는다
        if (vk == 0x1B && up) { escHeld = false; return; }
        if (vk == 0x1B && down)
        {
            if (escHeld) return;   // 자동 반복(눌러 둠)은 두 번으로 치지 않는다
            escHeld = true;
            OnEsc?.Invoke();
            if (t - lastEsc <= Config.Shared.stop_double_ms / 1000.0) { lastEsc = 0; OnStop?.Invoke(); }
            else lastEsc = t;
        }
        else if (down) lastEsc = 0;
    }
}
