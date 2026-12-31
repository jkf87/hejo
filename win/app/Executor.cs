using System.Collections.Concurrent;
using System.Drawing;
using System.Runtime.InteropServices;
using System.Text.Json.Nodes;

namespace OsdWin;

class ExecError : Exception
{
    public JsonObject Info;
    public ExecError(string text, JsonObject info = null) : base(text) { Info = info; }
}

/// 브레인이 보낸 동작을 순서대로 SendInput 으로 실행한다. 멈춤은 세대 번호로 즉시 끊는다(맥 Executor 와 같은 규칙).
class Executor
{
    public Action<JsonObject> Send;
    public Func<FrameGeometry> Geometry = () => null;
    public Func<string, bool> RequestFrame;          // inspect: 새 프레임을 보냈으면 true
    public Action<string, PointF, string> ShowInk;  // 메인 스레드에서 그린다(0.5초 상한으로 기다림)
    public Action<BoxSpec, bool> ShowBox;            // 상자(box) 그리기: 메인 스레드, 0.5초 상한으로 기다림. bool = fresh
    public Action<string> ClearBoxes;                // 화면을 바꿀 수 있는 동작을 시작하기 전에 상자를 지운다(까닭)
    /// 상자 크기(여백·선)에 쓸 모니터 배율. 시험에서 갈아 끼운다.
    public Func<FrameGeometry, double> BoxScale = g => N.MonitorScale(g.Bounds) ?? g.Scale;
    public static readonly HashSet<string> ClearsBoxes = new() { "click", "drag", "text", "press", "hotkey", "scroll", "open_app" };
    BoxSpec lastBox;
    /// 시험용: 마지막으로 그린 상자.
    public BoxSpec LastBox { get { lock (L) return lastBox; } }
    public Action<bool> OnStateChange;
    public Func<bool> ConfirmOpen = () => false;
    public bool PostEvents = true;

    public const double ExpireDefault = 15.0;
    public const string Expired = "expired", Cancelled = "cancelled", Locked = "screen locked", Secure = "secure field",
        AppNotFound = "app not found", Skipped = "skipped";
    public const double DragSeconds = 0.3;
    public const int DragSteps = 6;
    // 한 획 끌기(drag path). 맥 Executor.swift 와 같은 수.
    public const int PathMin = 2, PathMax = 64;
    public const double PathMinSeconds = 0.3, PathMaxSeconds = 2.0;
    public const double PathSpeed = 800.0;      // 논리 픽셀/초(맥 포인트/초와 같다). 물리 픽셀은 × geo.Scale
    public const double PathTick = 1.0 / 60;
    public const string BadPath = "path 틀림";
    public static double SentWait = 1.5;
    // 눌린 수정키 막기(TASK_winlive 4): 묶음을 시작하기 전에 실제 Ctrl·Alt·Shift·Win 이 떨어질 때까지 기다린다.
    public const string ModHeld = "modifier keys held";
    public static double ModWait = 1.5;
    /// 지금 눌린 수정키 이름("Ctrl+Shift", 없으면 ""). 시험에서 갈아 끼운다.
    public static Func<string> HeldModifiers = RealHeldModifiers;
    static string RealHeldModifiers()
    {
        static bool D(int vk) => (N.GetAsyncKeyState(vk) & 0x8000) != 0;
        var l = new List<string>();
        if (D(0xA2) || D(0xA3)) l.Add("Ctrl");
        if (D(0xA4) || D(0xA5)) l.Add("Alt");
        if (D(0xA0) || D(0xA1)) l.Add("Shift");
        if (D(0x5B) || D(0x5C)) l.Add("Win");
        return string.Join("+", l);
    }
    /// 떨어지면 null, 상한까지 눌려 있으면 그 키 이름.
    string WaitModsUp(int g)
    {
        double end = Clock.Now() + ModWait;
        while (true)
        {
            var h = HeldModifiers() ?? "";
            if (h.Length == 0) return null;
            if (Clock.Now() >= end || Generation != g) { Log.W("수정키가 눌려 있어 묶음을 실행하지 않음: " + h); return h; }
            Thread.Sleep(20);
        }
    }
    readonly NameRetry nameRetry = new();

    readonly object L = new();
    int gen, pending;
    readonly Dictionary<string, int> pendingTasks = new();
    readonly List<string> deadTasks = new();
    readonly BlockingCollection<Action> q = new();
    double lastPost;
    int posted, bareReturns;
    bool lockedSeen;
    public string LastOpenApp;
    public (PointF, int[])? LastScroll;
    public Action<int> DragHook;   // 시험용

    public Executor()
    {
        var t = new Thread(() => { foreach (var a in q.GetConsumingEnumerable()) a(); }) { IsBackground = true, Name = "osd-exec" };
        t.Start();
    }

    public int Generation { get { lock (L) return gen; } }
    public bool Busy { get { lock (L) return pending > 0; } }
    public double LastPostTime { get { lock (L) return lastPost; } }
    public int PostedCount { get { lock (L) return posted; } }
    public int BareReturns { get { lock (L) return bareReturns; } }

    public void CancelAll() { lock (L) gen++; }

    /// 그 작업(null 이면 모두)의 줄을 비우고 도는 동작을 멈춘다. 그 작업으로 나중에 오는 묶음도 실행하지 않는다.
    public void Cancel(string task)
    {
        lock (L)
        {
            bool hit = task == null || (pendingTasks.TryGetValue(task, out int n) && n > 0);
            if (hit) gen++;
            if (!string.IsNullOrEmpty(task) && !deadTasks.Contains(task)) { deadTasks.Add(task); if (deadTasks.Count > 64) deadTasks.RemoveAt(0); }
        }
    }
    bool IsDead(string t) { lock (L) return deadTasks.Contains(t); }

    public void Enqueue(string taskID, JsonNode batch, JsonArray items, Func<FrameGeometry> geo = null, double? expire = null)
    {
        int g = Generation;
        double deadline = Clock.Now() + Math.Max(0, expire ?? ExpireDefault);
        bool dead = IsDead(taskID);
        // 묶음을 받을 때 좌표 기준을 정해 둔다. 도중에 다른 프레임이 나가도 바꾸지 않는다.
        FrameGeometry bg = null; string geoErr = null;
        try { bg = geo != null ? geo() : Geometry(); if (bg == null) geoErr = "프레임 없음: 좌표를 바꿀 수 없다"; }
        catch (ExecError e) { geoErr = e.Message; }
        lock (L) { pending++; pendingTasks[taskID] = pendingTasks.GetValueOrDefault(taskID) + 1; }
        OnStateChange?.Invoke(true);
        var list = items.Select(x => x as JsonObject).ToList();
        q.Add(() =>
        {
            try
            {
                keyMark = IntPtr.Zero;   // 묶음마다 새로 잰다
                string held = dead ? null : WaitModsUp(g);
                string blocked = dead ? Cancelled : held != null ? ModHeld : null;
                bool failed = false;
                for (int i = 0; i < list.Count; i++)
                {
                    if (Generation != g) return;   // 멈춤 뒤 남은 동작은 결과도 보내지 않고 버린다
                    if (IsDead(taskID) && blocked == null) blocked = Cancelled;
                    var item = list[i] ?? new JsonObject();
                    JsonNode id = item["id"]?.DeepClone() ?? JsonValue.Create(i);
                    double t0 = Clock.Now();
                    if (blocked == null && t0 > deadline) blocked = Expired;
                    string err = blocked ?? (failed ? Skipped : null);
                    JsonObject info = new();
                    if (err == null)
                    {
                        try { info = Run(item, g, bg, geoErr, deadline) ?? new JsonObject(); }
                        catch (ExecError e) { err = e.Message; info = e.Info ?? new JsonObject(); }
                        catch (Exception e) { err = e.Message; }
                        if (err == Locked || err == Secure || err == Expired) blocked = err;
                        else if (err != null) failed = true;
                    }
                    if (Generation != g && err == null) err = "stopped";
                    var r = new JsonObject
                    {
                        ["type"] = "result", ["task_id"] = taskID, ["id"] = id, ["ok"] = err == null,
                        ["t_start"] = t0, ["t_end"] = Clock.Now(), ["error"] = err,
                    };
                    foreach (var kv in info.ToList()) { info.Remove(kv.Key); r[kv.Key] = kv.Value; }
                    if (err == ModHeld) r["held"] = held;
                    if (batch != null) r["batch"] = batch.DeepClone();
                    Send?.Invoke(r);
                    if (Generation != g) return;
                }
            }
            finally
            {
                bool idle;
                lock (L)
                {
                    pending--; idle = pending == 0;
                    pendingTasks[taskID] = pendingTasks.GetValueOrDefault(taskID, 1) - 1;
                    if (pendingTasks[taskID] <= 0) pendingTasks.Remove(taskID);
                }
                if (idle) OnStateChange?.Invoke(false);
            }
        });
    }

    double KeyGap => Config.Shared.key_interval_ms / 1000.0;

    void EnsureUnlocked() { if (Guard.IsLocked()) throw new ExecError(Locked); }

    /// 멈춤을 5ms 마다 보면서 잔다.
    void Nap(double s, int g)
    {
        double end = Clock.Now() + s;
        while (Clock.Now() < end)
        {
            if (Generation != g) throw new ExecError("stopped");
            if (lockedSeen || Guard.IsLocked()) { lockedSeen = false; throw new ExecError(Locked); }
            Thread.Sleep((int)Math.Max(1, Math.Min(5, (end - Clock.Now()) * 1000)));
        }
    }

    void WaitConfirmClosed(int g, double deadline)
    {
        while (ConfirmOpen())
        {
            if (Clock.Now() > deadline) throw new ExecError(Expired);
            Nap(0.05, g);
        }
    }

    /// 누르기 직전 이름 확인(LIVE_CONTRACT 더한 약속). expect_name 이 없거나 왼쪽 단추가 아니면 null(보지 않음).
    /// 같음 "same", 못 읽음 "unknown"(전처럼 누른다), 같은 자리·이름을 다시 고름 "repeat".
    /// 분명히 다름 → 누르지 않고 name_mismatch(found_name 은 그 자리의 첫 이름, 80자까지). 이름은 로그에 쓰지 않는다.
    string NameGate(JsonObject item, PointF p, string button, FrameGeometry geo, out List<string> names)
    {
        names = null;
        if (button != "left" || item["expect_name"] is not JsonValue wv || wv.GetValueKind() != System.Text.Json.JsonValueKind.String) return null;
        var want = wv.GetValue<string>();
        if (NameCheck.Norm(want).Length == 0) return null;
        names = NameCheck.NamesAt(p) ?? new List<string>();
        switch (NameCheck.AnySame(want, names))
        {
            case true: return "same";
            case null: return "unknown";
        }
        if (nameRetry.AllowRepeat(p, want, geo?.Scale ?? 1, Clock.Now())) { Log.W("이름 확인: 같은 자리를 다시 골라 누름"); return "repeat"; }
        nameRetry.Blocked(p, want, Clock.Now());
        Log.W("이름 확인: 다름, 누르지 않음");
        throw new ExecError(NameCheck.Mismatch, new JsonObject { ["found_name"] = NameCheck.Clip(names.FirstOrDefault() ?? ""), ["expect_name"] = NameCheck.Clip(want) });
    }

    static bool Flag(JsonObject item, string k) => item[k] is JsonValue v && v.GetValueKind() == System.Text.Json.JsonValueKind.True;

    /// 이름 관문(TASK_namelessguard). 브레인이 guard_names 를 붙인 왼쪽 누르기만 본다(옛 브레인은 붙이지 않는다).
    /// 허락 표시(guard_ok)가 있으면 보지 않는다. 다만 다시 고른 자리(repeat)는 실제 이름이 모델이 말한 것과 다르니 그래도 본다.
    /// 보는 것은 누를 요소 하나의 (이름, 종류)다(NameCheck.Target: 단추·링크·그 밖, FIX_namelessguard_1). 이름 확인과 같은 읽기를 다시 쓴다.
    /// 못 읽으면 전처럼 누르고 true(name_unread)를 돌려준다. 이름은 로그에 쓰지 않는다.
    static bool GuardNames(JsonObject item, PointF p, string button, string nc)
    {
        if (button != "left" || !Flag(item, "guard_names")) return false;
        if (Flag(item, "guard_ok") && nc != "repeat") return false;
        if (Flag(item, "guard_strict"))
        {
            // 의심 표시(FIX_namelessguard_2): 판정 없이 누르지 않고 읽은 이름·종류를 돌려준다. 못 읽음은 빈 글·unread.
            var (sn, sr) = NameCheck.GuardAt(p);
            bool none = string.IsNullOrWhiteSpace(sn);
            Log.W("이름 관문: 의심 표시, 누르지 않고 브레인에 물음");
            throw new ExecError(NameGuard.NeedsConfirm, new JsonObject { ["found_name"] = none ? "" : NameCheck.Clip(sn), ["found_role"] = none ? "unread" : (sr ?? "other") });
        }
        if (NameGuard.Count == 0) return false;
        var (name, role) = NameCheck.GuardAt(p);
        if (string.IsNullOrWhiteSpace(name)) return true;
        bool account = item["guard_account"] is JsonValue v && v.TryGetValue(out string pattern)
            && System.Text.RegularExpressions.Regex.IsMatch(NameGuard.Norm(name), pattern,
                System.Text.RegularExpressions.RegexOptions.CultureInvariant, TimeSpan.FromMilliseconds(20));
        if (!account && !NameGuard.Hit(name, role)) return false;
        Log.W("이름 관문: 묻는 낱말에 걸림, 누르지 않음 (" + role + ")");
        throw new ExecError(NameGuard.NeedsConfirm, new JsonObject { ["found_name"] = NameCheck.Clip(name), ["found_role"] = role ?? "other" });
    }

    static PointF Pt(JsonObject item, FrameGeometry geo, string geoErr)
    {
        if (item["x"] is not JsonValue xv || item["y"] is not JsonValue yv) throw new ExecError("x,y 없음");
        if (geo == null) throw new ExecError(geoErr ?? "프레임 없음");
        return geo.ToGlobal(xv.GetValue<double>(), yv.GetValue<double>());
    }

    /// 메신저 보내기 관문. 이벤트를 넣기 바로 앞에서 부른다(사이에 기다림 없음).
    JsonObject SendGuardCheck(JsonObject item, PointF? point = null)
    {
        if (item["messenger_only"] is JsonValue mo && mo.GetValue<bool>() && !SendGuard.IsMessenger(SendGuard.FrontProc()))
        {
            Log.W("보내기 관문: 맨 앞 앱이 메신저가 아님(브레인은 메신저로 알고 보냄)");
            throw new ExecError(SendGuard.NotMessenger);
        }
        var (v, pre, title) = SendGuard.Decide(item, point);
        switch (v)
        {
            case SendGuard.V.Pass: return new JsonObject();
            case SendGuard.V.NoInput:
                Log.W("보내기 관문: 글 칸에 초점 없음 또는 빈 칸");
                throw new ExecError(SendGuard.InputNotFocused);
            case SendGuard.V.SendAllowed:
                Log.W($"보내기 관문: 일치 (글 칸 {pre?.Length ?? -1}자)");
                return new JsonObject { ["send"] = true, ["_pre"] = pre };
            default:
                Log.W("보내기 관문: " + (title == null ? "못 읽음" : item["send_ok"] == null ? "허락 없음" : "불일치"));
                throw new ExecError(SendGuard.NeedsConfirm, new JsonObject { ["send_to"] = title });
        }
    }

    JsonObject AfterSend(JsonObject info, int g)
    {
        if (!(info["send"] is JsonValue s && s.GetValue<bool>())) return info;
        var pre = (string)info["_pre"];
        info.Remove("_pre");
        bool? v = null;
        double end = Clock.Now() + SentWait;
        while (true)
        {
            v = SendGuard.SentVerdict(pre, SendGuard.FocusedValue());
            if (v == true || Clock.Now() >= end) break;
            Nap(0.1, g);
        }
        Log.W("보내기 확인: " + (v == true ? "비움" : v == false ? "같음(안 나감)" : "다름 또는 못 읽음"));
        info["sent"] = v;
        return info;
    }

    public JsonObject Run(JsonObject item, int g, FrameGeometry geo, string geoErr, double deadline = double.PositiveInfinity)
    {
        var info = new JsonObject();
        WaitConfirmClosed(g, deadline);
        if (Clock.Now() > deadline) throw new ExecError(Expired);
        if (Generation != g) throw new ExecError("stopped");
        lockedSeen = false;
        EnsureUnlocked();
        var op = (string)item["op"] ?? "";
        if (ClearsBoxes.Contains(op)) ClearBoxes?.Invoke("동작 " + op);
        if ((op == "text" || op == "press" || op == "hotkey") && Guard.FocusedIsSecure()) throw new ExecError(Secure);
        if (op is "click" or "drag" or "open_app" or "scroll") keyMark = IntPtr.Zero;   // 초점을 옮길 수 있는 동작 뒤에는 새로 잰다
        if (op is "text" or "press" or "hotkey") CheckKeyTarget();
        switch (op)
        {
            case "hotkey":
                {
                    var keys = item["keys"]?.AsArray().Select(x => (string)x).ToList();
                    if (keys == null || keys.Count == 0) throw new ExecError("keys 없음");
                    info = SendGuardCheck(item);
                    Hotkey(keys, g);
                    keyMark = FrontWindow();   // 이 단축키가 옮긴 초점(새 탭 등)은 우리 것이다
                    info = AfterSend(info, g);
                    break;
                }
            case "press":
                {
                    var k = (string)item["key"] ?? throw new ExecError("key 없음");
                    info = SendGuardCheck(item);
                    Hotkey(new List<string> { k }, g);
                    keyMark = FrontWindow();
                    info = AfterSend(info, g);
                    break;
                }
            case "text":
                {
                    var s = (string)item["text"] ?? throw new ExecError("text 없음");
                    SendGuardCheck(item);
                    if (!SendGuard.TextAllowed(item))
                    {
                        Log.W("보내기 관문: 허락된 받는 곳이 아닌 대화 창에 글 넣기 막음");
                        throw new ExecError(SendGuard.TextNeedsTarget);
                    }
                    TypeText(s, g, SendGuard.IsMessenger(SendGuard.FrontProc()), guardTarget: true);
                    break;
                }
            case "move":
                MouseMove(Pt(item, geo, geoErr)); Nap(KeyGap, g); break;
            case "click":
                {
                    var p = Pt(item, geo, geoErr);
                    var btn = ((string)item["button"] ?? "left").ToLowerInvariant();
                    int count = Math.Max(1, item["count"] is JsonValue c ? c.GetValue<int>() : 1);
                    var nc = NameGate(item, p, btn, geo, out _);
                    var unread = GuardNames(item, p, btn, nc);
                    info = SendGuardCheck(item, p);
                    Click(p, btn, count, g);
                    info = AfterSend(info, g);
                    if (nc != null) { info ??= new JsonObject(); info["name_check"] = nc; }
                    if (unread) { info ??= new JsonObject(); info["name_unread"] = true; }
                    break;
                }
            case "drag":
                {
                    if (item["path"] is JsonArray raw)
                    {
                        if (geo == null) throw new ExecError(geoErr ?? "프레임 없음");
                        var pts = PathPoints(raw, geo);   // 틀리면 누르기 전에 BadPath
                        DragAlong(pts, geo.Scale, g);
                        break;
                    }
                    var a = Pt(item, geo, geoErr);
                    if (item["x2"] is not JsonValue x2 || item["y2"] is not JsonValue y2) throw new ExecError("x2,y2 없음");
                    var b = geo.ToGlobal(x2.GetValue<double>(), y2.GetValue<double>());
                    Drag(a, b, g);
                    break;
                }
            case "scroll":
                {
                    var p = Pt(item, geo, geoErr);
                    var sign = Scroll.Sign((string)item["dir"] ?? "") ?? throw new ExecError("dir 은 up 또는 down");
                    if (item["px"] is not JsonValue pxv) throw new ExecError("px 없음");
                    var steps = Scroll.Steps(pxv.GetValue<double>(), geo.PixelsPerPx, Config.Shared.wheel_px_per_notch);
                    if (item["title_is"] is JsonValue ti)
                    {
                        var (m, t) = SendGuard.TitleAt(p);
                        if (m) info["title_match"] = t == null ? null : SendGuard.Same(t, ti.GetValue<string>());
                    }
                    ScrollAt(p, steps.Select(x => x * sign).ToArray(), g);
                    break;
                }
            case "open_app":
                {
                    var name = (string)item["name"] ?? "";
                    var app = AppFinder.Find(name);
                    if (app == null) { Log.W("앱 못 찾음: " + name); throw new ExecError(AppNotFound); }
                    Log.W($"앱 열기: {name} → {app.Name}");
                    lock (L) LastOpenApp = app.Id;
                    if (PostEvents) { EnsureUnlocked(); AppFinder.Open(app, () => Nap(0.05, g)); }
                    break;
                }
            case "inspect":
                {
                    if (RequestFrame == null) throw new ExecError("화면 잡기 없음");
                    if (!RequestFrame("inspect")) throw new ExecError("프레임을 보내지 못함");
                    break;
                }
            case "ink":
                {
                    var s = (string)item["text"] ?? "";
                    var p = Pt(item, geo, geoErr);
                    ShowInk?.Invoke(s, p, (string)item["style"]);
                    break;
                }
            case "box":
                {
                    // 프레임 픽셀 → 화면 픽셀(바깥 여백, 모니터 안으로 자름). 그리는 것만 하고 입력은 넣지 않는다.
                    static double? Num(JsonObject o, string k) => o[k] is JsonValue v && v.GetValueKind() == System.Text.Json.JsonValueKind.Number ? v.GetValue<double>() : null;
                    static string Str(JsonObject o, string k) => o[k] is JsonValue v && v.GetValueKind() == System.Text.Json.JsonValueKind.String ? v.GetValue<string>() : null;
                    if (Num(item, "x") is not double x || Num(item, "y") is not double y || Num(item, "x2") is not double x2 || Num(item, "y2") is not double y2)
                        throw new ExecError("x,y,x2,y2 없음");
                    if (geo == null) throw new ExecError(geoErr ?? "프레임 없음");
                    var sp = BoxMark.Spec(x, y, x2, y2, geo, BoxScale(geo), Str(item, "color") ?? "red", Str(item, "text")) ?? throw new ExecError("상자가 화면 밖");
                    bool fresh = item["fresh"] is JsonValue fv && fv.GetValueKind() == System.Text.Json.JsonValueKind.True;
                    ShowBox?.Invoke(sp, fresh);
                    lock (L) lastBox = sp;
                    info["box"] = BoxMark.Placed(sp);
                    if (sp.Clipped) info["clipped"] = true;
                    break;
                }
            case "stop": break;
            default: throw new ExecError("모르는 op: " + op);
        }
        return info;
    }

    // ---------- 입력 넣기 ----------

    /// 잠김을 보면 넣지 않고 표시만 남긴다. force: 잠겨 있어도 넣는다(누른 단추 떼기만).
    void Post(N.INPUT[] ins, bool force = false)
    {
        if (!force && Guard.IsLocked()) { lockedSeen = true; return; }
        lock (L)
        {
            lastPost = Clock.Now(); posted += ins.Length;
            foreach (var i in ins) { postedLog.Add(i.type == N.INPUT_MOUSE ? (0, i.u.mi.dwFlags) : (1, i.u.ki.wVk | ((i.u.ki.dwFlags & N.KEYEVENTF_KEYUP) != 0 ? 0x10000u : 0))); }
            if (postedLog.Count > 400) postedLog.RemoveRange(0, postedLog.Count - 400);
            foreach (var i in ins)
                if (i.type == N.INPUT_KEYBOARD && i.u.ki.wVk == 0x0D && (i.u.ki.dwFlags & N.KEYEVENTF_KEYUP) == 0 && !modShiftAlt) bareReturns++;
        }
        if (!PostEvents) return;
        for (int k = 0; k < ins.Length; k++)
        {
            if (ins[k].type == N.INPUT_MOUSE) ins[k].u.mi.dwExtraInfo = Mark.Value; else ins[k].u.ki.dwExtraInfo = Mark.Value;
        }
        N.SendInput((uint)ins.Length, ins, Marshal.SizeOf<N.INPUT>());
    }
    bool modShiftAlt;
    readonly List<(int kind, uint v)> postedLog = new();
    /// 시험용: 넣은(또는 넣었을) 입력. 마우스는 (0, 플래그), 키는 (1, vk | 뗌 0x10000).
    public List<(int kind, uint v)> PostedLog { get { lock (L) return postedLog.ToList(); } }

    /// 앱이 마우스를 넣기 직전(화면 점). 결과 창이 그 자리면 클릭을 통과시키게 한다.
    public static Action<PointF> BeforeMouse;
    static N.INPUT MouseIn(uint flags, PointF p, uint data = 0)
    {
        try { BeforeMouse?.Invoke(p); } catch { }
        int vx = N.GetSystemMetrics(76), vy = N.GetSystemMetrics(77), vw = N.GetSystemMetrics(78), vh = N.GetSystemMetrics(79);
        int nx = (int)Math.Round((p.X - vx) * 65535.0 / Math.Max(1, vw - 1));
        int ny = (int)Math.Round((p.Y - vy) * 65535.0 / Math.Max(1, vh - 1));
        return new N.INPUT
        {
            type = N.INPUT_MOUSE,
            u = new N.InputUnion { mi = new N.MOUSEINPUT { dx = nx, dy = ny, mouseData = data, dwFlags = flags | N.MOUSEEVENTF_ABSOLUTE | N.MOUSEEVENTF_VIRTUALDESK | N.MOUSEEVENTF_MOVE } },
        };
    }
    static N.INPUT KeyIn(int vk, bool up, ushort scan = 0, bool unicode = false)
    {
        uint f = (up ? N.KEYEVENTF_KEYUP : 0) | (unicode ? N.KEYEVENTF_UNICODE : 0) | (!unicode && KeyNames.Extended(vk) ? N.KEYEVENTF_EXTENDEDKEY : 0);
        return new N.INPUT { type = N.INPUT_KEYBOARD, u = new N.InputUnion { ki = new N.KEYBDINPUT { wVk = (ushort)vk, wScan = scan, dwFlags = f } } };
    }

    void MouseMove(PointF p) => Post(new[] { MouseIn(0, p) });

    void Click(PointF p, string button, int count, int g)
    {
        (uint down, uint up) = button switch
        {
            "right" => (N.MOUSEEVENTF_RIGHTDOWN, N.MOUSEEVENTF_RIGHTUP),
            "middle" => (N.MOUSEEVENTF_MIDDLEDOWN, N.MOUSEEVENTF_MIDDLEUP),
            _ => (N.MOUSEEVENTF_LEFTDOWN, N.MOUSEEVENTF_LEFTUP),
        };
        MouseMove(p);
        Nap(0.02, g);
        for (int c = 1; c <= count; c++)
        {
            Post(new[] { MouseIn(down, p) });
            Nap(0.01, g);
            Post(new[] { MouseIn(up, p) });
            if (c < count) Nap(0.06, g);
        }
        Nap(KeyGap, g);
    }

    /// 끌기: 시작점 → 누름 → 중간 점 6개(0.3초) → 끝점에서 뗌. 어느 길로 끝나도 leftUp 을 넣는다.
    void Drag(PointF a, PointF b, int g)
    {
        MouseMove(a);
        Nap(0.05, g);
        var cur = a;
        Post(new[] { MouseIn(N.MOUSEEVENTF_LEFTDOWN, a) });
        try
        {
            if (lockedSeen) { lockedSeen = false; throw new ExecError(Locked); }
            for (int i = 1; i <= DragSteps; i++)
            {
                Nap(DragSeconds / DragSteps, g);
                double t = i / (double)DragSteps, e = t * t * (3 - 2 * t);
                cur = new PointF((float)(a.X + (b.X - a.X) * e), (float)(a.Y + (b.Y - a.Y) * e));
                Post(new[] { MouseIn(0, cur) });
                DragHook?.Invoke(i);
            }
            Nap(0.03, g);
        }
        finally { Post(new[] { MouseIn(N.MOUSEEVENTF_LEFTUP, cur) }, force: true); }
    }

    /// path 점 검사: 2~64개, 점마다 숫자 두 칸, 유한, 프레임 안(끝으로 당겨 맞추지 않는다). 통과한 점만 화면 좌표로 바꾼다.
    public static List<PointF> PathPoints(JsonArray raw, FrameGeometry geo)
    {
        if (raw.Count < PathMin || raw.Count > PathMax) throw new ExecError(BadPath);
        var out_ = new List<PointF>();
        foreach (var node in raw)
        {
            if (node is not JsonArray xy || xy.Count != 2) throw new ExecError(BadPath);
            double x = Num(xy[0]), y = Num(xy[1]);
            if (!double.IsFinite(x) || !double.IsFinite(y) || x < 0 || y < 0 || x > geo.FrameW - 1 || y > geo.FrameH - 1)
                throw new ExecError(BadPath);
            out_.Add(geo.ToGlobal(x, y));
        }
        return out_;
        static double Num(JsonNode n)
        {
            if (n is JsonValue v && v.GetValueKind() == System.Text.Json.JsonValueKind.Number && v.TryGetValue<double>(out var d)) return d;
            throw new ExecError(BadPath);
        }
    }

    static double Round(double v) => Math.Round(v, MidpointRounding.AwayFromZero);   // Swift rounded() 와 같다

    /// 한 획의 전체 시간: 길이/(빠르기 × 배율), 0.3~2.0초.
    public static double PathSeconds(List<PointF> p, double scale)
    {
        double len = 0;
        for (int i = 1; i < p.Count; i++) len += Math.Sqrt(Math.Pow(p[i].X - p[i - 1].X, 2) + Math.Pow(p[i].Y - p[i - 1].Y, 2));
        return Math.Min(PathMaxSeconds, Math.Max(PathMinSeconds, len / (PathSpeed * Math.Max(0.01, scale))));
    }

    /// 지나갈 중간 점(첫 점 뺌, 끝 점 포함). 꼭짓점은 모두 지나고, 사이는 길이에 비례해 고르게 채운다.
    public static List<PointF> PathSteps(List<PointF> p, double scale)
    {
        var segs = new List<(PointF a, PointF b, double l)>();
        for (int i = 1; i < p.Count; i++) segs.Add((p[i - 1], p[i], Math.Sqrt(Math.Pow(p[i].X - p[i - 1].X, 2) + Math.Pow(p[i].Y - p[i - 1].Y, 2))));
        double total = segs.Sum(s => s.l);
        int n = Math.Max(segs.Count, (int)Round(PathSeconds(p, scale) / PathTick));
        var out_ = new List<PointF>();
        foreach (var (a, b, l) in segs)
        {
            int k = total > 0 ? Math.Max(1, (int)Round(n * l / total)) : 1;
            for (int j = 1; j <= k; j++)
            {
                double t = j / (double)k;
                out_.Add(new PointF((float)(a.X + (b.X - a.X) * t), (float)(a.Y + (b.Y - a.Y) * t)));
            }
        }
        return out_;
    }

    /// 한 획 끌기: 첫 점 → 누름 → 중간 점을 정한 시각에 지나감 → 끝 점에서 뗌.
    /// 멈춤·잠김·연결 끊김·오류·새 취소 어느 길로 끝나도 leftUp 을 넣는다(직선 Drag 와 같다).
    void DragAlong(List<PointF> pts, double scale, int g)
    {
        var steps = PathSteps(pts, scale);
        double dt = PathSeconds(pts, scale) / Math.Max(1, steps.Count);
        MouseMove(pts[0]);
        Nap(0.05, g);
        var cur = pts[0];
        Post(new[] { MouseIn(N.MOUSEEVENTF_LEFTDOWN, cur) });
        try
        {
            if (lockedSeen) { lockedSeen = false; throw new ExecError(Locked); }
            double t0 = Clock.Now();
            for (int i = 0; i < steps.Count; i++)
            {
                Nap(Math.Max(0.001, t0 + dt * (i + 1) - Clock.Now()), g);   // 정한 시각에 맞춰 밀림이 쌓이지 않게
                cur = steps[i];
                Post(new[] { MouseIn(0, cur) });
                DragHook?.Invoke(i + 1);
            }
            Nap(0.03, g);
        }
        finally { Post(new[] { MouseIn(N.MOUSEEVENTF_LEFTUP, cur) }, force: true); }
    }

    void ScrollAt(PointF p, int[] steps, int g)
    {
        lock (L) LastScroll = (p, steps);
        MouseMove(p);
        Nap(0.03, g);
        foreach (var d in steps)
        {
            Post(new[] { MouseIn(N.MOUSEEVENTF_WHEEL, p, unchecked((uint)d)) });
            Nap(0.012, g);
        }
        Nap(KeyGap, g);
    }

    public void Hotkey(List<string> keys, int g)
    {
        var mods = new List<int>(); int? main = null;
        foreach (var k in keys)
        {
            var vk = KeyNames.Vk(k) ?? throw new ExecError("모르는 키: " + k);
            if (KeyNames.IsModifier(vk)) mods.Add(vk); else main = vk;
        }
        var pressed = new List<int>();
        modShiftAlt = mods.Any(m => m is 0xA0 or 0xA1 or 0xA4 or 0xA5);
        try
        {
            foreach (var m in mods) { Post(new[] { KeyIn(m, false) }); pressed.Add(m); Nap(KeyGap, g); }
            if (main is int mk)
            {
                Post(new[] { KeyIn(mk, false) });
                Nap(0.01, g);
                Post(new[] { KeyIn(mk, true) });
                Nap(KeyGap, g);
            }
        }
        finally
        {
            for (int i = pressed.Count - 1; i >= 0; i--) { Post(new[] { KeyIn(pressed[i], true) }, force: true); Thread.Sleep(5); }
            modShiftAlt = false;
        }
    }

    // 키가 들어갈 곳(맥 keyMark 와 같은 규칙). 글·키를 넣기 시작할 때의 맨 앞 창. 이 앱의 창은 뺀다.
    public const string FrontChanged = "front changed";
    IntPtr keyMark = IntPtr.Zero;
    /// 맨 앞 창. 이 앱의 창(확인 창 등)이면 Zero(판단하지 않음). 시험은 바꿔 끼운다.
    public Func<IntPtr> FrontWindow = () =>
    {
        var h = N.GetForegroundWindow();
        return h == IntPtr.Zero || N.Pid(h) == (uint)Environment.ProcessId ? IntPtr.Zero : h;
    };
    void CheckKeyTarget()
    {
        if (keyMark == IntPtr.Zero) { keyMark = FrontWindow(); return; }
        var cur = FrontWindow();
        if (cur != IntPtr.Zero && cur != keyMark)
        {
            Log.W("키 입력 멈춤: 맨 앞 창이 바뀜 (0/0자)");
            throw new ExecError(FrontChanged + ": nothing typed by this action", new JsonObject { ["typed"] = 0 });
        }
    }

    /// 글자를 유니코드 입력(KEYEVENTF_UNICODE)으로 넣는다. 메신저면 줄바꿈을 shift+Enter 로(맨 Enter 를 넣지 않는다).
    public void TypeText(string s, int g, bool messenger = false, bool guardTarget = false)
    {
        var saved = PostEvents ? Ime.SwitchToAlpha() : null;
        try
        {
            var norm = s.Replace("\r\n", "\n");
            int total = new System.Globalization.StringInfo(norm).LengthInTextElements, typed = 0;
            var e = System.Globalization.StringInfo.GetTextElementEnumerator(norm);
            while (e.MoveNext())
            {
                var ch = (string)e.Current;
                if (Generation != g) throw new ExecError("stopped");
                EnsureUnlocked();
                if (guardTarget && keyMark != IntPtr.Zero)
                {
                    // 맨 앞 창을 글자마다 본다(값싼 호출). 사람이 다른 창으로 옮겼으면 남은 글자를 넣지 않는다.
                    var cur = FrontWindow();
                    if (cur != IntPtr.Zero && cur != keyMark)
                    {
                        Log.W($"타자 멈춤: 맨 앞 창이 바뀜 ({typed}/{total}자)");
                        throw new ExecError($"{FrontChanged}: typed {typed} of {total} chars, do not retype them", new JsonObject { ["typed"] = typed });
                    }
                }
                typed++;
                if (ch == "\n" || ch == "\r" || ch == "\u2028" || ch == "\u2029")
                { Hotkey(messenger ? new List<string> { "shift", "return" } : new List<string> { "return" }, g); continue; }
                if (ch == "\t") { Hotkey(new List<string> { "tab" }, g); continue; }
                foreach (var u in ch)
                {
                    Post(new[] { KeyIn(0, false, u, true) });
                    Thread.Sleep(4);
                    Post(new[] { KeyIn(0, true, u, true) });
                }
                Nap(KeyGap, g);
            }
        }
        finally { if (saved != null) Ime.Restore(saved); }
    }
}

/// 입력기: 한글 입력 상태면 잠시 영문으로 바꿨다가 되돌린다(맥 InputSource 와 같은 일). 남의 창에 WM_IME_CONTROL 을 보낸다.
static class Ime
{
    public static bool Enabled = Environment.GetEnvironmentVariable("HEJO_IME_SWITCH") != "0";
    public record Saved(IntPtr Wnd, IntPtr Mode);
    public static Saved SwitchToAlpha()
    {
        if (!Enabled) return null;
        try
        {
            var fg = N.GetForegroundWindow();
            var ime = N.ImmGetDefaultIMEWnd(fg);
            if (ime == IntPtr.Zero) return null;
            N.SendMessageTimeout(ime, N.WM_IME_CONTROL, (IntPtr)N.IMC_GETCONVERSIONMODE, IntPtr.Zero, 2, 200, out IntPtr mode);
            if (((long)mode & 1) == 0) return null;   // IME_CMODE_NATIVE(한글) 아님
            N.SendMessageTimeout(ime, N.WM_IME_CONTROL, (IntPtr)N.IMC_SETCONVERSIONMODE, (IntPtr)((long)mode & ~1L), 2, 200, out _);
            Thread.Sleep(30);
            Log.W("입력기: 한글 → 영문(글 넣는 동안)");
            return new Saved(ime, mode);
        }
        catch { return null; }
    }
    public static void Restore(Saved s)
    {
        try { Thread.Sleep(30); N.SendMessageTimeout(s.Wnd, N.WM_IME_CONTROL, (IntPtr)N.IMC_SETCONVERSIONMODE, s.Mode, 2, 200, out _); }
        catch { }
    }
    public static long? Mode()
    {
        var ime = N.ImmGetDefaultIMEWnd(N.GetForegroundWindow());
        if (ime == IntPtr.Zero) return null;
        N.SendMessageTimeout(ime, N.WM_IME_CONTROL, (IntPtr)N.IMC_GETCONVERSIONMODE, IntPtr.Zero, 2, 200, out IntPtr m);
        return (long)m;
    }
    public static void SetNative(bool on)
    {
        var ime = N.ImmGetDefaultIMEWnd(N.GetForegroundWindow());
        if (ime == IntPtr.Zero) return;
        N.SendMessageTimeout(ime, N.WM_IME_CONTROL, (IntPtr)N.IMC_GETCONVERSIONMODE, IntPtr.Zero, 2, 200, out IntPtr m);
        long v = on ? ((long)m | 1) : ((long)m & ~1L);
        N.SendMessageTimeout(ime, N.WM_IME_CONTROL, (IntPtr)N.IMC_SETCONVERSIONMODE, (IntPtr)v, 2, 200, out _);
    }
}
