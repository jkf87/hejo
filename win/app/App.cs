using System.Drawing;
using System.Text.Json.Nodes;
using System.Windows.Forms;

namespace OsdWin;

/// 본체: 알림 영역 아이콘, 브레인 메시지 처리, 멈춤·잠김·말하기(맥 App.swift 와 같은 일).
class App : ApplicationContext
{
    public readonly Conn conn = new();
    public readonly Executor exec = new();
    public readonly Capture capture = new();
    public readonly KeyWatcher keys = new();
    readonly Recorder recorder = new();
    public readonly InkOverlay ink = new();
    public readonly BoxOverlay marks = new();
    public readonly ConfirmPanel confirm = new();
    readonly StatusHUD hud = new();
    public readonly ResultWindow result = new();
    readonly StatusWindow statusWin;
    readonly NotifyIcon tray;
    readonly ToolStripMenuItem stateLine = new("상태: 시작") { Enabled = false };
    public readonly Control ui;   // 메인(UI) 스레드로 넘기는 자리
    readonly bool dryRun = Environment.GetEnvironmentVariable("HEJO_DRYRUN") == "1";
    readonly bool testHooks = Environment.GetEnvironmentVariable("HEJO_TEST_HOOKS") == "1";
    bool? lastLock;
    // 셋업·두 모드(규격 3·6·7절)
    public readonly BrainProc brain = new();
    public SetupState state = SetupState.Load();
    SetupForm setupForm;
    TextAskForm askForm;
    bool keysOn;
    string brainState = "idle";
    readonly ToolStripMenuItem modeLine = new("모드: -") { Enabled = false };
    readonly ToolStripMenuItem modeChatgpt = new("ChatGPT로 쓰기"), modeLocal = new("로컬로 쓰기");
    readonly ToolStripMenuItem deleteItem = new("삭제 전에 묻기");
    readonly object settingsLock = new();
    volatile bool deletePrompt;
    readonly ToolStripMenuItem recheck = new("다른 해조 다시 확인") { Visible = false };
    public (bool Long, string Text)? lastFinish;
    /// 브레인 첫 status 의 caps(audio_partial·type_open·browser_info …). 없으면 옛 브레인으로 본다.
    public HashSet<string> brainCaps = new();
    LiveSpeech live;
    double talkDownAt;
    bool talkRecording;
    System.Threading.Timer serverTimer;
    bool? serverOk;
    public string lastStatusText = "";

    public App()
    {
        ui = new Control(); ui.CreateControl(); _ = ui.Handle;
        Log.W($"시작. 브레인={Paths.BrainConn} 말하기 키={Config.Shared.talk_key} dryRun={dryRun}");
        if (Config.Shared.TalkVk == 0xA5 && System.Diagnostics.Process.GetProcessesByName("murdic").Length > 0)
        {
            Log.W("말하기 키가 오른쪽 Alt 인데 murdic 이 켜져 있다(murdic 기본 키와 겹침). config.json 의 talk_key 를 right_control 로 두세요.");
            OnUi(() => hud.Show("말하기 키가 murdic(오른쪽 Alt)과 겹칩니다. 설정에서 바꾸세요.", HudKind.Fail, 12));
        }
        exec.PostEvents = !dryRun;
        exec.Send = conn.Send;
        exec.Geometry = () => capture.Latest ?? Capture.GeometryOf(Capture.Pick());
        exec.RequestFrame = reason => capture.Grab(true, reason);
        exec.ShowInk = (s, p, st) =>
        {
            // 이름표 자리(ink_placed)가 결과보다 먼저 가도록 잠깐(상한 0.5초) 기다린다.
            var done = new ManualResetEventSlim();
            ui.BeginInvoke(() => { try { if (!Guard.IsLocked()) ink.Show(s, p, st); } finally { done.Set(); } });
            done.Wait(500);
        };
        exec.ShowBox = (sp, fresh) =>
        {
            // 결과(box 자리)가 그린 뒤에 가도록 잠깐(상한 0.5초) 기다린다.
            var done = new ManualResetEventSlim();
            ui.BeginInvoke(() => { try { if (!Guard.IsLocked()) marks.Add(sp, fresh); } finally { done.Set(); } });
            done.Wait(500);
        };
        exec.ClearBoxes = why => OnUi(() => marks.Clear(why));
        keys.OnUserScroll = () => { if (marks.Visible) OnUi(() => marks.Clear("사용자가 굴림")); };
        keys.OnEsc = () => OnUi(() => marks.Clear("Esc"));
        exec.ConfirmOpen = () => confirm.IsOpen || deletePrompt;
        exec.OnStateChange = busy => OnUi(() => SetIcon(busy ? "acting" : "idle"));
        capture.Send = conn.Send;
        statusWin = new StatusWindow(() => new StatusInfo(state.Mode, conn.Connected, Look.TalkKeyName(Config.Shared.talk_key),
            Config.Shared.confirm_delete, Paths.Config, Path.Combine(Paths.Support, "app.log"))
        {
            TextOnly = state.Voice == "text_only", VoiceReady = this.VoiceReady,
            MicAllowed = state.Voice == "text_only" || Mic.Check(),
            StartedHere = brain.Running, Model = state.LocalModel,
            ServerDown = serverOk == false, OtherRunning = !keysOn && !dryRun,
        });
        conn.OnDisconnect = () => { exec.CancelAll(); OnUi(() => { confirm.Close((bool?)null); brainCaps = new(); statusWin.RefreshIfVisible(); }); };
        capture.WantsBrowser = () => WantsBrowser(brainCaps, state.Mode);
        // 입력창이 열려 있고 작업이 돌지 않으면 1초 찍기를 쉰다: 그동안 찍은 화면은 쓰이지 않는다
        // (열 때 한 번 새로 찍고, 보내면 브레인이 settled_frame 으로 새 화면을 요청한다).
        capture.PausePoll = () => askOpen && brainState == "idle" && !exec.Busy;
        ink.OnPlaced = info => { info["type"] = "ink_placed"; info["task_id"] = ink.CurrentTask; conn.Send(info); };
        confirm.LastSyntheticPost = () => exec.LastPostTime;
        confirm.Watcher = keys;
        BoxClick.FromApp = () => ConfirmPanel.IsFromApp(keys.LastDownInjected, exec.LastPostTime, Clock.Now());
        result.Interactive = true; ink.Interactive = true;
        Executor.BeforeMouse = p =>
        {
            if (!result.Covers(p)) return;
            if (!ui.InvokeRequired) { result.Yield(); return; }
            var done = new ManualResetEventSlim();
            ui.BeginInvoke(() => { try { result.Yield(); } finally { done.Set(); } });
            done.Wait(500);
        };
        keys.OnWheelAt = (pt, d) =>
        {
            if (!result.IsOpen || result.Yielded || !result.Form.Card.Contains(pt)) return false;
            result.Form.Wheel(d); return true;
        };
        confirm.Reply = (id, allow) => conn.Send(new JsonObject { ["type"] = "confirm_reply", ["id"] = id?.DeepClone(), ["allow"] = allow });
        keys.OnStop = () => OnUi(UserStop);
        keys.OnTalk = d => OnUi(() => Talk(d));
        keys.OnDoubleTap = () => OnUi(() => AskText());
        conn.OnMessage = m => OnUi(() => Handle(m));
        conn.OnConnect = () =>
        {
            SendMode();   // 붙을 때 지금 모드를 알린다. 앱은 로컬인데 브레인이 로컬이 아니면 브레인이 작업을 거절한다
            SendSettings();
            SendLock(true);
            OnUi(statusWin.RefreshIfVisible);
            capture.SendScreen(true);
            Task.Run(() => capture.Grab(true, "connect"));
        };
        if (dryRun && testHooks) { Guard.IsLocked = () => false; Guard.FocusedIsSecure = () => false; }
        if (dryRun)
        {
            capture.Enabled = false;
            ink.Disabled = true; marks.Disabled = true; hud.Disabled = true; confirm.Headless = true; result.Headless = true;
        }
        else TryStartKeys();
        var t = new System.Windows.Forms.Timer { Interval = 500 };
        t.Tick += (_, _) => SendLock(false);
        t.Start();
        conn.Start();
        if (!dryRun) capture.StartPolling();
        if (!dryRun) serverTimer = new System.Threading.Timer(_ => CheckServer(), null, 5000, (int)(ServerWatch.EverySeconds * 1000));

        tray = new NotifyIcon { Text = "해조", Icon = Glyphs.Tray("idle"), Visible = !dryRun };
        var m = new ContextMenuStrip();
        m.Items.Add(stateLine);
        m.Items.Add(modeLine);
        var modeMenu = new ToolStripMenuItem("모드 바꾸기");
        modeChatgpt.Click += (_, _) => ChangeMode("chatgpt");
        modeLocal.Click += (_, _) => ChangeMode("local");
        modeMenu.DropDownItems.AddRange(new ToolStripItem[] { modeChatgpt, modeLocal });
        m.Items.Add(modeMenu);
        deleteItem.Click += (_, _) => ToggleDeleteConfirmation();
        m.Items.Add(deleteItem);
        m.Items.Add("글로 지시하기…", null, (_, _) => AskText());
        m.Items.Add("셋업 다시 열기", null, (_, _) => OpenSetup(Steps.Parse(state.SetupStepName) ?? SetupStep.mode));
        recheck.Click += (_, _) => { TryStartKeys(); statusWin.RefreshIfVisible(); };
        m.Items.Add(recheck);
        m.Items.Add(new ToolStripSeparator());
        m.Items.Add("멈춤 (Esc 두 번)", null, (_, _) => UserStop());
        m.Items.Add("상태 창 열기", null, (_, _) => statusWin.Show());
        m.Items.Add("설정 파일 열기", null, (_, _) => { try { System.Diagnostics.Process.Start("notepad.exe", Paths.Config); } catch { } });
        m.Items.Add(new ToolStripSeparator());
        m.Items.Add("해조 끝내기", null, (_, _) => Quit());
        // `hejo-win.exe --quit`(같은 설정 폴더)도 「끝내기」와 같은 길로 끝낸다(시험·제거기용).
        var quitEv = new EventWaitHandle(false, EventResetMode.AutoReset, Program.QuitEventName);
        ThreadPool.RegisterWaitForSingleObject(quitEv, (_, _) => OnUi(Quit), null, -1, true);
        DarkMenu.Apply(m, Look.K(Screen.PrimaryScreen.Bounds));
        tray.ContextMenuStrip = m;
        m.Opening += (_, _) => ShowMode();
        statusWin.Recheck = TryStartKeys;
        ShowMode();
        if (!dryRun)
        {
            if (state.Mode != null) brain.Start(state);
            var start = Steps.Start(state);
            if (start != SetupStep.done) OpenSetup(start);
        }
        if (!dryRun)
        {
            var once = new System.Windows.Forms.Timer { Interval = 3000 };
            once.Tick += (_, _) => { once.Stop(); if (!conn.Connected) statusWin.Show(); };
            once.Start();
        }
    }

    void OnUi(Action a) { try { ui.BeginInvoke(a); } catch { } }

    /// 끝내기: 말하기 키·연결을 닫고, 앱이 켠 브레인을 끈 뒤(규격 7절) 끝낸다.
    public void Quit() { tray.Visible = false; serverTimer?.Dispose(); keys.Stop(); conn.Close(); brain.Stop(); ExitThread(); }

    /// frame 에 browser 를 붙일지: 브레인이 browser_info 를 알렸고 로컬 모드일 때만(ChatGPT 모드에는 보내지 않는다).
    public static bool WantsBrowser(ICollection<string> caps, string mode) => mode == "local" && caps.Contains("browser_info");

    /// 로컬 모드 서버를 20초마다 본다. 끊기면 1분 안에 쉬운 말로 한 번 알리고, 돌아오면 한 번 알린다.
    async void CheckServer()
    {
        try
        {
            var st = state;
            if (st.Mode != "local" || st.LocalWhere != "server" || string.IsNullOrEmpty(st.LocalServer)) { serverOk = null; return; }
            var r = await ServerProbe.Probe(st.LocalServer);
            var msg = ServerWatch.Message(serverOk, r.ok);
            if (serverOk != r.ok) { serverOk = r.ok; OnUi(statusWin.RefreshIfVisible); }
            if (msg != null) { Log.W("로컬 서버 " + (r.ok ? "돌아옴" : "끊김")); OnUi(() => hud.Show(msg, r.ok ? HudKind.Done : HudKind.Fail, r.ok ? 4 : 12)); }
        }
        catch { }
    }

    public static string ModeName(string m) => m == "local" ? "로컬" : m == "chatgpt" ? "ChatGPT" : "아직 안 고름";

    /// 다른 해조가 켜져 있으면 말하기 키를 듣지 않고 알린다. 앱은 다른 앱을 끄지 않는다.
    void TryStartKeys()
    {
        if (keysOn) return;
        if (OtherApp.Find().Count > 0)
        {
            Log.W("다른 해조가 켜져 있어 말하기 키를 듣지 않음");
            hud.Show(OtherApp.Notice, HudKind.Fail, 8);
            recheck.Visible = true;
            return;
        }
        if (!keys.Start()) { Log.W("키 감시를 걸지 못함"); return; }
        keysOn = true; recheck.Visible = false;
        Log.W("말하기 키 듣기 시작");
    }

    void ShowMode()
    {
        modeLine.Text = "모드: " + ModeName(state.Mode);
        modeChatgpt.Checked = state.Mode == "chatgpt"; modeLocal.Checked = state.Mode == "local";
        deleteItem.Checked = Config.Shared.confirm_delete;
        bool busy = exec.Busy || brainState != "idle";
        modeChatgpt.Enabled = modeLocal.Enabled = !busy;
    }

    public static JsonObject ModeMessage(string mode) => mode == null ? null : new JsonObject { ["type"] = "mode", ["mode"] = mode };
    void SendMode() { if (ModeMessage(state.Mode) is JsonObject o) conn.Send(o); }

    public static JsonObject SettingsMessage(bool enabled) => new() { ["type"] = "settings", ["confirm_delete"] = enabled };
    void SendSettings()
    {
        // 연결 스레드가 메뉴에서 방금 보낸 값 뒤에 이전 값을 보내지 않게 한다.
        lock (settingsLock) conn.Send(SettingsMessage(Config.Shared.confirm_delete));
    }

    void ToggleDeleteConfirmation()
    {
        bool enabled = !Config.Shared.confirm_delete;
        if (!enabled)
        {
            deletePrompt = true;
            try { if (!DeletePrompt.Ask()) return; }
            finally { deletePrompt = false; }
        }
        try { SetupState.Save(new() { ["confirm_delete"] = enabled }); }
        catch (Exception) { hud.Show("삭제 확인 설정을 저장하지 못했습니다.", HudKind.Fail, 5); return; }
        Config.Shared.confirm_delete = enabled;
        deleteItem.Checked = enabled;
        SendSettings();
        statusWin.RefreshIfVisible();
    }

    /// 모드 바꾸기: 작업 중에는 바꾸지 않는다. 저장 → 앱이 켠 브레인이면 다시 켬 → mode 메시지.
    void ChangeMode(string mode)
    {
        if (exec.Busy || brainState != "idle") { hud.Show("작업 중에는 모드를 바꾸지 않습니다.", HudKind.Fail, 4); return; }
        if (mode == "local" && state.LocalWhere != "server" && state.Mode != "local")
        {
            // 로컬 모드는 서버 주소가 있어야 돈다. 없으면 셋업의 모델 단계를 연다.
            state.Mode = mode; SetupState.Save(new() { ["mode"] = mode });
            statusWin.RefreshIfVisible();
            OpenSetup(SetupStep.model);
            return;
        }
        ApplyMode(mode);
    }

    void ApplyMode(string mode)
    {
        try { SetupState.Save(new() { ["mode"] = mode }); } catch (Exception ex) { Log.W("모드 저장 실패: " + ex.Message); }
        state = SetupState.Load(); state.Mode = mode;
        Log.W("모드: " + mode);
        if (!dryRun) brain.Start(state);   // 묶음 안 브레인만 켠다(저장소에서 따로 켠 브레인이 있으면 켜지 않음)
        SendMode();
        ShowMode();
        statusWin.RefreshIfVisible();
        hud.Show("모드: " + ModeName(mode), HudKind.Done, 3);
    }

    void OpenSetup(SetupStep start)
    {
        if (setupForm != null && !setupForm.IsDisposed) { setupForm.Activate(); return; }
        setupForm = new SetupForm(SetupState.Load(), start == SetupStep.done ? SetupStep.mode : start)
        {
            Connected = () => conn.Connected,
            OtherRunning = () => !keysOn && OtherApp.Find().Count > 0,
        };
        setupForm.OnModeChosen = m => ApplyMode(m);
        setupForm.OnFinished = () => { state = SetupState.Load(); ShowMode(); TryStartKeys(); statusWin.RefreshIfVisible(); };
        setupForm.Show();
    }

    /// 타이핑 칸(두 번 톡톡·메뉴). 잠금 화면·비밀번호 칸에서는 열지 않는다.
    void AskText()
    {
        if (Guard.IsLocked()) return;
        if (Guard.FocusedIsSecure()) { hud.Show("비밀번호 칸에서는 글 칸을 열지 않습니다.", HudKind.Fail, 3); return; }
        var prev = N.GetForegroundWindow();
        if (capture.WantsBrowser()) BrowserInfo.Warm(() => Capture.GeometryOf(Capture.Pick()));   // 칸이 앞에 오기 전에 브라우저를 미리 읽어 둔다
        if (askForm == null || askForm.IsDisposed)
        {
            askHooked = false;
            askForm = new TextAskForm
            {
                OnSend = t => { conn.Send(TextMessage(t)); hud.Show("보냄: " + (t.Length > 30 ? t[..30] + "…" : t), HudKind.Thinking, 3); },
                OnOpen = () =>
                {
                    askOpen = true;
                    // 새 화면을 먼저 보낸 뒤 type_open: 브레인의 미리 읽히기(_early_planner)가 self.frame 을 쓴다
                    bool tell = brainCaps.Contains("type_open");
                    Task.Run(() => { capture.Grab(true, "type_open"); if (tell) conn.Send(new JsonObject { ["type"] = "type_open" }); });
                },
                OnCloseUnsent = () => { if (brainCaps.Contains("type_open")) conn.Send(new JsonObject { ["type"] = "type_close" }); },
            };
        }
        else if (askForm.Visible) { askForm.Raise(); return; }
        if (!askHooked)
        {
            askHooked = true;   // 타이핑 칸이 결과 창과 겹치지 않게(작은 화면), 닫히면 결과 창이 돌아온다
            void follow() { askOpen = askForm.Visible; if (askForm.Visible) result.Avoid(askForm.Card); else result.Unavoid(); }
            askForm.LocationChanged += (_, _) => follow(); askForm.SizeChanged += (_, _) => follow(); askForm.VisibleChanged += (_, _) => follow();
        }
        if (prev == askForm.Handle) prev = IntPtr.Zero;
        askForm.SetStatus(brainState == "idle" ? "" : lastStatusText);
        askForm.Open(prev);
        result.Avoid(askForm.Card);
    }
    bool askHooked;
    volatile bool askOpen;

    /// 받아쓰기를 쓸 수 있는지(모델이 있고 글로만 쓰기를 고르지 않음).
    bool VoiceReady => state.Voice != "text_only" && VoicePlace.Any();
    public const string NoVoiceText = "받아쓰기 모델이 없습니다. 두 번 톡톡 눌러 글로 지시하세요";
    public const string VoiceOffText = "받아쓰기를 끈 상태입니다. 두 번 톡톡 눌러 글로 지시하세요";
    public static JsonObject TextMessage(string t) => new() { ["type"] = "text", ["text"] = TextAskForm.Clip(t) };

    void SetIcon(string state)
    {
        tray.Text = "해조 · " + state;
        tray.Icon = Glyphs.Tray(state);
        // 작업 중에는 답 상자(이름표 X·결과 창)가 클릭을 통과시킨다(맥 Boxes.setWorking).
        bool idle = state is not ("listening" or "thinking" or "acting");
        // 결과 창은 작업 중에도 스크롤·X 가 된다. 앱이 누를 자리가 결과 창 위일 때만 그 작업 동안 비킨다(Executor.BeforeMouse).
        ink.Interactive = idle; result.Working = !idle;
    }

    void UserStop()
    {
        double t = Clock.Now();
        exec.CancelAll();   // 실행 줄을 바로 비운다(브레인 응답을 기다리지 않는다)
        confirm.Cancel();
        marks.Clear("멈춤");
        conn.Send(new JsonObject { ["type"] = "stop", ["t"] = t });
        hud.Show("멈췄어요", HudKind.Stopped, 1.5);
        SetIcon("idle");
        Log.W("멈춤");
    }

    /// 연결 직후 한 번(force), 그다음은 바뀔 때만 보낸다.
    void SendLock(bool force)
    {
        bool v = Guard.IsLocked();
        if (!force && v == lastLock) return;
        if (v != lastLock) Log.W("잠김 " + v);
        lastLock = v;
        if (v)
        {
            if (recorder.Recording) { recorder.Stop(true); live?.Drop(); live = null; Log.W("잠겨서 녹음을 버림"); }
            if (askForm != null && askForm.Visible) askForm.Hide();
            ink.Clear(); marks.Clear("잠김"); hud.Hide(); confirm.Cancel();
        }
        conn.Send(new JsonObject { ["type"] = "lock", ["locked"] = v });
    }

    void Talk(bool down)
    {
        if (!keysOn) return;
        if (Guard.IsLocked()) { if (!down && recorder.Recording) { recorder.Stop(true); live?.Drop(); live = null; } return; }
        if (down)
        {
            talkDownAt = Clock.Now();
            talkRecording = false;
            if (capture.WantsBrowser()) BrowserInfo.Warm(() => Capture.GeometryOf(Capture.Pick()));
            if (!VoiceReady) return;   // 뗄 때 길게 눌렀으면 알린다(두 번 톡톡은 그대로 타이핑 칸)
            // 브레인이 audio_partial 을 알렸을 때만 쉼을 찾아 미리 보낸다(옛 브레인과 섞여도 전처럼 돈다).
            bool partial = conn.Connected && brainCaps.Contains("audio_partial");
            live = new LiveSpeech(partial, Paths.AudioDir, n => recorder.Snapshot(n), conn.Send);
            if (partial) LiveSpeech.Sweep(Paths.AudioDir);
            recorder.Live = live;
            if (recorder.Start()) { talkRecording = true; SetIcon("listening"); hud.Show($"듣는 중 · {Look.TalkKeyName(Config.Shared.talk_key)} 떼면 보냄", HudKind.Listening); }
            else { live = null; hud.Show("마이크를 쓸 수 없음", HudKind.Fail, 5); }
            return;
        }
        double held = Clock.Now() - talkDownAt;
        if (!talkRecording)
        {
            if (held > KeyWatcher.TapMax && !VoiceReady) hud.Show(state.Voice == "text_only" ? VoiceOffText : NoVoiceText, HudKind.Fail, 5);
            return;
        }
        talkRecording = false;
        var lv = live; live = null;
        if (recorder.Stop() is var (path, ms))
        {
            if (ms < 250) { Log.W($"너무 짧은 녹음 {ms}ms, 보내지 않음"); lv?.Drop(); hud.Hide(); SetIcon("idle"); return; }
            if (!conn.Connected) { Log.W("브레인에 연결되지 않아 말을 보내지 않음"); hud.Show("브레인에 연결되지 않아 보내지 않았습니다.", HudKind.Fail, 4); SetIcon("idle"); return; }
            SetIcon("thinking"); hud.Show("생각 중…", HudKind.Thinking);
            if (lv != null) lv.Finish(path, ms, lv.LastSpeechEnd);
            else conn.Send(new JsonObject { ["type"] = "audio", ["path"] = path, ["ms"] = ms });
        }
    }

    public void Handle(JsonObject m)
    {
        switch ((string)m["type"] ?? "")
        {
            case "capture":
                Task.Run(() => capture.Grab(true, "capture"));
                break;
            case "actions":
                {
                    var items = m["items"] as JsonArray ?? new JsonArray();
                    Func<FrameGeometry> geo = null;
                    if (m["frame_seq"] is JsonValue fsv)
                    {
                        int fs = fsv.GetValue<int>();
                        var g = capture.ForSeq(fs);
                        geo = g != null ? () => g : () => throw new ExecError($"frame_seq {fs} 의 geometry 없음");
                    }
                    if (geo == null && capture.UnconfirmedSwitch && items.Any(i => (string)i?["op"] is "click" or "move" or "ink" or "box"))
                    {
                        Log.W("모니터가 바뀐 뒤 브레인이 새 프레임을 요청하지 않음: 좌표 동작을 실패로 돌려보냄");
                        geo = () => throw new ExecError("display switched: capture a new frame and plan again");
                    }
                    var tid = m["task_id"]?.ToString() ?? "";
                    if (ink.CurrentTask != tid && BoxOverlay.NewTaskClears(items)) marks.Clear("새 작업");
                    ink.NoteTask(tid);
                    exec.Enqueue(tid, m["batch"], items, geo, m["expire_s"] is JsonValue ev ? ev.GetValue<double>() : null);
                    break;
                }
            case "confirm":
                confirm.Show(m["id"], (string)m["text"] ?? "", m["wait_s"] is JsonValue w ? w.GetValue<double>() : null);
                break;
            case "cancel":
                exec.Cancel((string)m["task_id"]); confirm.Close((bool?)null);
                Log.W($"취소: {(string)m["task_id"] ?? "모두"} {(string)m["reason"]}");
                break;
            case "confirm_close":
                confirm.Close(m["id"]);
                break;
            case "front_title":
                {
                    var want = m["want"] is JsonArray wa ? wa.Select(x => (string)x).Where(x => x != null).ToList() : new List<string>();
                    var id = m["id"]?.DeepClone();
                    Task.Run(() =>
                    {
                        var (msg, title) = SendGuard.FrontTitle();
                        conn.Send(new JsonObject { ["type"] = "front_title", ["id"] = id, ["messenger"] = msg, ["title"] = title, ["windows"] = SendGuard.OpenWindows(want) });
                    });
                    break;
                }
            case "ping":
                conn.Send(new JsonObject { ["type"] = "pong", ["id"] = m["id"]?.DeepClone(), ["busy"] = exec.Busy, ["confirm"] = confirm.IsOpen });
                break;
            case "hearing":
                // 말하는 도중 받아쓴 글: 아직 누르고 있을 때만 「듣는 중」 띠를 바꾼다.
                if (recorder.Recording && (string)m["text"] is string ht && ht.Length > 0) hud.Show("듣는 중 · " + ht, HudKind.Listening);
                break;
            case "status":
                {
                    if (m["caps"] is JsonArray ca) { brainCaps = ca.Select(x => (string)x).Where(x => x != null).ToHashSet(); Log.W("브레인 caps: " + string.Join(",", brainCaps)); }
                    if (m["guard_words"] is JsonArray gw) Log.W($"이름 관문 낱말 {NameGuard.Set(gw, m["guard_short"] as JsonArray)}개");
                    var st = (string)m["state"] ?? "idle"; var tx = (string)m["text"] ?? "";
                    lastStatusText = tx.Length == 0 ? st : tx;
                    if (askForm != null && askForm.Visible) askForm.SetStatus(st == "idle" ? "" : lastStatusText);
                    stateLine.Text = $"상태: {st} {tx}";
                    brainState = st;
                    SetIcon(st);
                    if (st == "idle") { if (!hud.Timed) hud.Hide(); } else hud.Show(tx.Length == 0 ? st : tx, HudFor(st));
                    break;
                }
            case "finish":
                {
                    var tid = (string)m["task_id"];
                    if (!string.IsNullOrEmpty(tid)) { exec.Cancel(tid); confirm.Close((bool?)null); }
                    SetIcon("idle");
                    ShowFinish(m["ok"] is JsonValue ok && ok.GetValue<bool>(), (string)m["answer"] ?? "", (string)m["error"] ?? "");
                    break;
                }
            case "_test" when testHooks:
                TestHooks.Run(this, m);
                break;
        }
    }

    /// 브레인 상태 → 상태 띠 종류(맥 HUDKind.from).
    public static HudKind HudFor(string st) => st switch
    {
        "listening" => HudKind.Listening, "acting" => HudKind.Acting, "done" or "finish" => HudKind.Done,
        "error" or "fail" => HudKind.Fail, _ => HudKind.Thinking,
    };

    void ShowFinish(bool ok, string answer, string error)
    {
        var v = FinishView.Decide(ok, answer, error);
        lastFinish = v;
        Log.W($"finish ok={ok} 보임={(v.Long ? "long" : "short")} {v.Text.Length}자");
        if (v.Long) { hud.Hide(); result.Show(v.Text, ok); } else hud.Show(v.Text, ok ? HudKind.Done : HudKind.Fail, 8);
    }
}
