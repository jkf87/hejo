import AppKit
import ApplicationServices
import CoreGraphics
import os

final class App: NSObject, NSApplicationDelegate {
    let conn = Connection(path: Paths.socket)
    let exec = Executor()
    let capture = Capture()
    let keys = KeyWatcher()
    let recorder = Recorder()
    let ink = InkOverlay()
    let marks = BoxOverlay()
    let confirm = ConfirmPanel()
    lazy var abandon = Abandon(exec: exec, confirm: confirm)
    let hud = StatusHUD()
    let result = ResultWindow()
    lazy var boxes = Boxes(ink: ink, result: result, hud: hud)
    var brainState: String { get { boxes.brainState } set { boxes.brainState = newValue } }
    var item: NSStatusItem!
    var stateLine = NSMenuItem(title: "상태: 시작", action: nil, keyEquivalent: "")
    var permLine = NSMenuItem(title: "", action: nil, keyEquivalent: "")
    var modeLine = NSMenuItem(title: "", action: nil, keyEquivalent: "")
    private let deleteItem = NSMenuItem(title: "삭제 전에 묻기", action: #selector(toggleDeleteConfirmation), keyEquivalent: "")
    private let deletePrompt = OSAllocatedUnfairLock(initialState: false)
    let dryRun = LaunchEnvironment.values["HEJO_DRYRUN"] == "1"
    let testHooks = LaunchEnvironment.values["HEJO_TEST_HOOKS"] == "1"
    var tapOK = false
    let statusWin = StatusWindow()
    let setup = SetupController()
    let brain = Brain()
    let askBar = AskBar()
    var modeItems: [NSMenuItem] = []
    var talkStart = 0.0
    /// 브레인 첫 status 의 caps. "talk_down" 이 있을 때만 키 누름을 알린다(옛 브레인에는 보내지 않는다).
    var brainCaps: Set<String> = []

    func applicationDidFinishLaunching(_ n: Notification) {
        log("시작. 소켓=\(Paths.socket) 말하기 키=\(Config.shared.talk_key) dryRun=\(dryRun)")
        setup.onRecheckOthers = { [weak self] in self?.recheckOthers() }
        recheckOthers()
    }

    /// 앞서 켠 앱이 끝날 때까지 키 감시·화면 캡처·브레인 연결을 모두 미룬다.
    @objc private func recheckOthers() {
        let others = dryRun ? [] : OtherInstance.running()
        if !others.isEmpty {
            if item == nil { setupMenu(waiting: true) }
            log("먼저 켠 앱이 있어 기다림: \(others.map(\.name))")
            setup.showBlocked(others)
            return
        }
        let waiting = setup.blocked != nil
        setup.blocked = nil
        setupMenu(waiting: false)
        startServices()
        if !dryRun { startNormally(windowOpen: waiting) }
    }

    private func startServices() {
        exec.postEvents = !dryRun
        exec.send = { [weak self] in self?.conn.send($0) }
        exec.geometry = { [weak self] in
            if let g = self?.capture.latest { return g }
            return DisplayChooser.geometry(DisplayChooser.pick())
        }
        exec.requestFrame = { [weak self] reason, done in
            DispatchQueue.main.async {
                guard let self, self.screenOK else { done(false); return }
                self.capture.grab(force: true, reason: reason, done: done)
            }
        }
        exec.showInk = { [weak self] s, p, st in self?.ink.show(s, at: p, style: st) }
        exec.showBox = { [weak self] sp, fresh in self?.marks.add(sp, fresh: fresh) }
        exec.clearBoxes = { [weak self] why in DispatchQueue.main.async { self?.marks.clear(why) } }
        boxes.marks = marks
        ink.onUserClose = { [weak self] in self?.marks.clear("닫기") }
        exec.confirmOpen = { [weak self] in
            guard let self else { return false }
            return self.confirm.isOpen || self.deletePrompt.withLock { $0 }
        }
        exec.onStateChange = { [weak self] busy in DispatchQueue.main.async { self?.setIcon(busy ? "acting" : "idle"); self?.refreshWorking() } }
        let lastPost = { [weak self] in self?.exec.lastPostTime ?? 0 }
        ink.lastPost = lastPost; result.lastPost = lastPost; hud.lastPost = lastPost
        capture.send = { [weak self] in self?.conn.send($0) }
        capture.wantsBrowser = { [weak self] in guard let self else { return false }; return App.sendsBrowser(caps: self.brainCaps) }
        // 브레인이 끊기면 돌던 동작을 멈춘다(끌기 중이면 leftUp 을 넣는다).
        conn.onDisconnect = { [weak self] in
            self?.abandon.disconnected()
            DispatchQueue.main.async { self?.brainCaps = []; self?.boxes.brainReset("끊김"); self?.setIcon("idle") }
        }
        boxes.localBusy = { [weak self] in guard let self else { return false }; return self.exec.busy || self.recorder.recording }
        ink.onPlaced = { [weak self] info in
            guard let self else { return }
            var m = info; m["type"] = "ink_placed"; m["task_id"] = self.ink.currentTask ?? NSNull()
            self.conn.send(m)
        }
        Menubar.refresh()
        NotificationCenter.default.addObserver(forName: NSApplication.didChangeScreenParametersNotification, object: nil, queue: .main) { _ in Menubar.refresh() }
        confirm.lastSyntheticPost = { [weak self] in self?.exec.lastPostTime ?? 0 }
        confirm.reply = { [weak self] id, allow in self?.conn.send(["type": "confirm_reply", "id": id, "allow": allow]) }
        keys.onStop = { [weak self] in self?.userStop() }
        keys.canDismiss = { [weak self] in self?.boxes.canDismiss ?? false }
        keys.onDismiss = { [weak self] in self?.boxes.dismissAll() }
        keys.onTalk = { [weak self] down in self?.talk(down) }
        conn.onMessage = { [weak self] m in DispatchQueue.main.async { self?.handle(m) } }
        conn.onConnect = { [weak self] in
            guard let self else { return }
            self.brainCaps = []
            self.boxes.brainReset("새로 붙음")   // onConnect 는 메인 스레드에서 온다
            self.sendLock(force: true)
            if let m = Config.shared.mode { self.conn.send(["type": "mode", "mode": m]) }
            self.conn.send(Config.shared.settingsMessage)
            self.capture.sendScreen(force: true)
            if self.screenOK { self.capture.grab(force: true, reason: "connect") { _ in } }
        }
        if dryRun && testHooks {
            // 시험 인스턴스는 실제 맥이 잠겨 있어도 같은 결과가 나오게 판정을 흉내로 시작한다(set_guard 로 바꾼다).
            Guard.isLocked = { false }; Guard.focusedIsSecure = { false }
        }
        if dryRun {
            // 시험 인스턴스: 실제 키 감시·화면 잡기·화면 위 창을 쓰지 않는다(떠 있는 앱과 겹치지 않게).
            capture.enabled = false
            ink.disabled = true; marks.disabled = true; hud.disabled = true; confirm.headless = true; result.headless = true
        } else {
            tapOK = CGPreflightListenEventAccess() && keys.start()
        }
        refreshPerms()
        startLockWatch()
        conn.start()
        if screenOK && !dryRun { capture.startPolling() }
        statusWin.inputMonitoring = { [weak self] in self?.tapOK ?? false }
        statusWin.connected = { [weak self] in self?.conn.connected ?? false }
        setup.connected = { [weak self] in self?.conn.connected ?? false }
        setup.onPermissionsReady = { [weak self] in
            guard let self, !self.dryRun else { return }
            if !self.tapOK && CGPreflightListenEventAccess() { self.tapOK = self.keys.start() }
            if self.screenOK { self.capture.startPolling() }
            self.refreshPerms()
            self.statusWin.refresh()
        }
        setup.onModeChosen = { [weak self] _ in self?.restartBrain() }
        setup.onVoiceChosen = { [weak self] in self?.restartBrain() }
        setup.onFinish = { [weak self] in self?.refreshModeMenu() }
        askBar.headless = dryRun
        askBar.send = { [weak self] t in
            guard let self, self.conn.connected else { return false }
            // 칸을 접어 앞 창이 키를 다시 가진 뒤에 보낸다(그 뒤에 동작이 시작된다).
            DispatchQueue.main.asyncAfter(deadline: .now() + App.sendAfterClose) { self.conn.send(["type": "text", "text": t]) }
            return true
        }
        askBar.onClose = { [weak self] why in
            guard let self else { return }
            if why != "talk" && App.sendsTypeOpen(caps: self.brainCaps, connected: self.conn.connected) { self.conn.send(["type": "type_close"]) }
        }
        keys.onDoubleTap = { [weak self] in self?.openAsk(from: "double_tap") }
    }

    func startNormally(windowOpen: Bool = false) {
        // 앱 안에 브레인이 들어 있으면(배포판) 같이 켠다. 저장소 빌드는 지금처럼 따로 켠다.
        brain.start(config: Config.shared)
        let first = firstStep()
        if first != .done {
            setup.show(at: first)
        } else if windowOpen {
            setup.close(); statusWin.show()
        } else {
            // 마이크는 선택이다. 브레인 연결과 키 감시를 기다리되 권한 창 위에 상태 창을 띄우지 않는다.
            DispatchQueue.main.asyncAfter(deadline: .now() + 2) {
                guard !self.setup.isOpen else { return }
                if self.firstStep() == .perms { self.setup.show(at: .perms) }
                else if !self.conn.connected || !self.tapOK { self.statusWin.show() }
            }
        }
    }

    private func firstStep() -> SetupStep {
        SetupStep.start(config: Config.shared, needsMove: AppPlace.isBundledRelease && AppPlace.needsMove(AppPlace.current),
                        granted: SetupPerm.granted)
    }

    /// 이미 켜진 앱을 다시 열면(Finder 더블클릭·open) 늘 띄운다.
    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        if !dryRun {
            if setup.blocked != nil { recheckOthers(); return false }
            refreshPerms()
            let first = firstStep()
            if setup.isOpen && (first != .perms || setup.step == .perms) { setup.reveal() }
            else if first != .done { setup.show(at: first) }
            else { statusWin.show() }
        }
        return false
    }

    /// 앱이 끝날 때 앱이 켠 브레인도 끈다.
    func applicationWillTerminate(_ n: Notification) { brain.stop() }

    func restartBrain() {
        guard Brain.bundledPython != nil else { return }
        brain.start(config: Config.shared)
    }

    // MARK: 모드

    @objc func chooseMode(_ sender: NSMenuItem) {
        let m = sender.representedObject as? String ?? "chatgpt"
        guard m != Config.shared.mode else { return }
        if working { hud.show("작업 중에는 모드를 바꾸지 않아요. 끝난 뒤 다시 골라 주세요.", kind: .fail, for: 5); return }
        Config.save(["mode": m])
        conn.send(["type": "mode", "mode": m])
        log("모드 바꿈 → \(m)")
        refreshModeMenu()
        // 로컬로 처음 바꾸면 서버·모델을 고르게 셋업의 모델 단계를 연다.
        if m == "local" && Config.shared.local_where == nil { Config.save(["setup_step": "model"]); setup.show(at: .model) }
        else if m == "chatgpt" && CodexCheck.find() == nil { setup.show(at: .model) }
        restartBrain()
    }

    func refreshModeMenu() {
        let m = Config.shared.mode
        for i in modeItems { i.state = (i.representedObject as? String) == m ? .on : .off }
        modeLine.title = "모드: \(m == "local" ? "로컬 (화면이 밖으로 나가지 않음)" : m == "chatgpt" ? "ChatGPT (화면이 OpenAI로 감)" : "아직 안 고름")"
    }
    @objc private func toggleDeleteConfirmation() {
        let enabled = !Config.shared.confirm_delete
        if !enabled {
            // 설정 창에 실행 중인 작업의 클릭·키가 들어가지 않게 한다.
            deletePrompt.withLock { $0 = true }
            defer { deletePrompt.withLock { $0 = false } }
            let alert = NSAlert()
            alert.messageText = "삭제 전에 묻지 않을까요?"
            alert.informativeText = "지우기 단추와 삭제 단축키를 바로 누릅니다. 결제·보내기·계정·비밀번호는 계속 묻습니다."
            alert.addButton(withTitle: "취소").keyEquivalent = "\r"
            alert.addButton(withTitle: "묻지 않기").keyEquivalent = ""
            alert.window.sharingType = Look.sharing
            let monitor = NSEvent.addLocalMonitorForEvents(matching: [.leftMouseDown, .keyDown]) { [weak self] event in
                GuardedButton.isFromApp(event, lastPost: self?.exec.lastPostTime ?? 0) ? nil : event
            }
            defer { if let monitor { NSEvent.removeMonitor(monitor) } }
            NSApp.activate(ignoringOtherApps: true)
            guard alert.runModal() == .alertSecondButtonReturn else { return }
        }
        guard Config.save(["confirm_delete": enabled]) else {
            hud.show("삭제 확인 설정을 저장하지 못했습니다.", kind: .fail, for: 5)
            return
        }
        deleteItem.state = enabled ? .on : .off
        conn.send(Config.shared.settingsMessage)
        statusWin.refresh()
    }

    @objc func openSetup() { setup.show(at: .perms, replay: true) }
    @objc func openTextAsk() { openAsk(from: "menu") }

    /// 칸을 접은 뒤 text 를 보내기까지 기다리는 시간(앞 창이 키 초점을 다시 받는 시간).
    static let sendAfterClose = 0.06
    /// 칸을 열 때 브레인에 type_open 을 알릴지. 브레인이 caps 로 type_open 을 알렸고 붙어 있을 때만.
    static func sendsTypeOpen(caps: Set<String>, connected: Bool) -> Bool { connected && caps.contains("type_open") }
    /// 칸을 열어도 되는지: 잠금 화면·비밀번호 칸에서는 열지 않는다.
    static func askAllowed(locked: Bool, secure: Bool) -> Bool { !locked && !secure }

    /// 타이핑 칸 열기(두 번 톡톡·메뉴). 일하는 중이어도 연다(보내면 도중 바로잡기).
    func openAsk(from: String) {
        guard App.askAllowed(locked: Guard.isLocked(), secure: Guard.focusedIsSecure()) else {
            hud.show("잠금 화면·비밀번호 칸에서는 글 칸을 열지 않아요", kind: .fail, for: 3); return
        }
        if askBar.isOpen { return }
        if App.sendsTypeOpen(caps: brainCaps, connected: conn.connected) { conn.send(["type": "type_open"]) }
        askBar.open(status: brainState == "idle" ? "" : stateLine.title.replacingOccurrences(of: "상태: ", with: ""), working: brainState != "idle")
        log("글 칸 열기(\(from))")
    }

    var screenOK: Bool { CGPreflightScreenCaptureAccess() }

    /// 일하는 중: 실행 줄이 돌거나, 녹음 중이거나, 브레인이 idle 이 아니라고 알렸다. 그동안 답 상자는 클릭을 통과시킨다.
    var working: Bool { exec.busy || recorder.recording || brainState != "idle" }
    func refreshWorking() { boxes.refresh() }

    func refreshPerms() {
        let ax = AXIsProcessTrusted()
        let listen = CGPreflightListenEventAccess()
        let txt = "권한 — 손쉬운 사용 \(ax ? "O" : "X") · 입력 감시 \(listen && tapOK ? "O" : "X") · 화면 기록 \(screenOK ? "O" : "X") · 마이크 \(Recorder.micAllowed ? "O" : "X")"
        permLine.title = txt
        log(txt)
    }

    private func setupMenu(waiting: Bool) {
        if dryRun { return }   // 시험 인스턴스는 메뉴 막대 아이콘을 만들지 않는다
        if item == nil { item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength) }
        item.button?.toolTip = SetupLook.appName
        setIcon("idle")
        let m = NSMenu()
        let quit = NSMenuItem(title: "\(SetupLook.appName) 끝내기", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        if waiting {
            m.addItem(withTitle: "다시 확인", action: #selector(recheckOthers), keyEquivalent: "").target = self
            m.addItem(quit)
            item.menu = m
            return
        }
        m.addItem(stateLine)
        m.addItem(permLine)
        m.addItem(modeLine)
        m.addItem(.separator())
        for (id, title) in [("chatgpt", "ChatGPT로 쓰기"), ("local", "로컬로 쓰기")] {
            let it = NSMenuItem(title: title, action: #selector(chooseMode(_:)), keyEquivalent: "")
            it.representedObject = id; modeItems.append(it); m.addItem(it)
        }
        deleteItem.state = Config.shared.confirm_delete ? .on : .off
        m.addItem(deleteItem)
        m.addItem(NSMenuItem(title: "글로 지시하기…", action: #selector(openTextAsk), keyEquivalent: ""))
        m.addItem(.separator())
        m.addItem(NSMenuItem(title: "멈춤 (Esc 두 번)", action: #selector(menuStop), keyEquivalent: ""))
        m.addItem(NSMenuItem(title: "상태 창 열기", action: #selector(openStatus), keyEquivalent: ""))
        m.addItem(NSMenuItem(title: "권한 요청…", action: #selector(askPerms), keyEquivalent: ""))
        m.addItem(NSMenuItem(title: "설정 파일 열기", action: #selector(openConfig), keyEquivalent: ""))
        m.addItem(NSMenuItem(title: "셋업 다시 보기…", action: #selector(openSetup), keyEquivalent: ""))
        m.addItem(.separator())
        m.addItem(quit)
        for i in m.items where i.action != nil && i.action != #selector(NSApplication.terminate(_:)) { i.target = self }
        item.menu = m
        refreshModeMenu()
    }

    func setIcon(_ state: String) {
        item?.button?.image = (MenuIcon(rawValue: state) ?? .idle).template
    }

    @objc func menuStop() { userStop() }
    @objc func openStatus() { statusWin.show() }
    @objc func openConfig() { NSWorkspace.shared.open(Paths.config) }
    /// 권한을 한꺼번에 요청하지 않는다. 마이크도 화면에서 사람이 고른 때에만 묻는다.
    @objc func askPerms() { setup.show(at: .perms, requestMic: true) }

    // MARK: 멈춤

    var stopMarks: [String: Double] = [:]
    func userStop() {
        let t = now()
        exec.cancelAll()            // 실행 줄을 바로 비운다(브레인 응답을 기다리지 않는다)
        marks.clear("멈춤 키")
        confirm.cancel()
        conn.send(["type": "stop", "t": t])
        stopMarks["t_stop"] = t
        hud.show("멈췄어요", kind: .stopped, for: 1.5)
        setIcon("idle")
        brainState = "idle"; refreshWorking()
        log("멈춤")
    }

    // MARK: 잠김

    var lastLock: Bool?
    func startLockWatch() {
        let dn = DistributedNotificationCenter.default()
        for n in ["com.apple.screenIsLocked", "com.apple.screenIsUnlocked"] {
            dn.addObserver(forName: Notification.Name(n), object: nil, queue: .main) { [weak self] _ in self?.sendLock(force: false) }
        }
        // 알림을 놓쳐도 0.5초 안에 잡는다.
        Timer.scheduledTimer(withTimeInterval: 0.5, repeats: true) { [weak self] _ in self?.sendLock(force: false) }
    }

    /// 연결 직후 한 번(force), 그다음은 바뀔 때만 보낸다.
    func sendLock(force: Bool) {
        let v = Guard.isLocked()
        if !force && v == lastLock { return }
        if v != lastLock { log("잠김 \(v)") }
        lastLock = v
        if v {
            if recorder.recording { _ = recorder.stop(discard: true); recorder.live?.drop(); log("잠겨서 녹음을 버림") }
            ink.clear(); marks.clear("잠김"); hud.hide(); confirm.cancel(); askBar.close(why: "lock")
        }
        conn.send(["type": "lock", "locked": v])
    }

    // MARK: 말하기

    /// 키 누름을 브레인에 알릴지. 브레인이 caps 로 talk_down 을 알렸고 연결돼 있을 때만.
    static func sendsTalkDown(caps: Set<String>, connected: Bool) -> Bool { connected && caps.contains("talk_down") }
    /// 말하는 도중 쉼마다 audio_partial 을 보낼지. 브레인이 caps 로 audio_partial 을 알렸을 때만.
    static func sendsPartial(caps: Set<String>, connected: Bool) -> Bool { connected && caps.contains("audio_partial") }
    /// 프레임에 브라우저 정보(웹 내용 자리·주소·탭)를 붙일지. 브레인이 caps 로 browser_info 를 알렸을 때만(ChatGPT 모드에는 없다).
    static func sendsBrowser(caps: Set<String>) -> Bool { caps.contains("browser_info") }
    /// 도중 글을 「듣는 중」 띠에 보일 글.
    static func hearingText(_ t: String) -> String { "듣는 중 · \(t)" }

    func talk(_ down: Bool) {
        if Guard.isLocked() {   // 잠긴 동안 말하기 녹음을 받지 않는다
            if !down, recorder.recording { _ = recorder.stop(discard: true); recorder.live?.drop() }
            return
        }
        if down {
            // 브레인이 audio_partial 을 알렸을 때만 쉼을 찾아 미리 보낸다(옛 브레인과 섞여도 전처럼 돈다).
            let partial = App.sendsPartial(caps: brainCaps, connected: conn.connected)
            let rec = recorder
            if !recorder.recording { recorder.live = LiveSpeech(enabled: partial, dir: Paths.audioDir, snapshot: { [weak rec] n in rec?.snapshot(n) ?? [] },
                                       send: { [weak self] m in self?.conn.send(m) }) }
            if partial { LiveSpeech.sweep(Paths.audioDir) }
            if recorder.start() {
                talkStart = now(); setIcon("listening"); refreshWorking(); hud.show("듣는 중 · \(StatusWindow.talkKeyName(Config.shared.talk_key)) 떼면 보냄", kind: .listening)
                // 녹음이 시작된 뒤에 보낸다. send 는 쓰기 큐에 넣고 바로 돌아온다(브레인 답을 기다리지 않음).
                if App.sendsTalkDown(caps: brainCaps, connected: conn.connected) { conn.send(["type": "talk_down"]) }
            }
            else { hud.show("마이크를 쓸 수 없음 — 메뉴의 권한 요청", kind: .fail) }
        } else if let r = recorder.stop() {
            log("보냄 \(r.ms)ms")
            let live = recorder.live
            if r.ms <= 250 { log("너무 짧은 녹음 \(r.ms)ms, 보내지 않음"); live?.drop(); hud.hide(); setIcon("idle"); refreshWorking(); return }
            let c = conn.connected
            setIcon(c ? "thinking" : "idle")
            boxes.sentAudio(connected: c)
            if c && askBar.isOpen { askBar.close(why: "talk") }   // 말로 지시했다: 칸을 접는다(브레인은 talk_down 에서 미리 만든 것을 이어 받았다)
            if !c { log("브레인에 연결되지 않아 말을 보내지 않음") }
            else if let live { live.finish(path: r.path, ms: r.ms, lastSpeech: live.lastSpeechEnd) }
            else { conn.send(["type": "audio", "path": r.path, "ms": r.ms]) }
        }
    }

    // MARK: 브레인 메시지

    func handle(_ m: [String: Any]) {
        switch m["type"] as? String ?? "" {
        case "capture":
            if screenOK { capture.grab(force: true, reason: "capture") { _ in } } else { log("화면 기록 권한 없음: capture 무시") }
        case "actions":
            let items = m["items"] as? [[String: Any]] ?? []
            // frame_seq 를 주면 그 프레임의 geometry 로 바꾼다(규격 밖 추가 필드, 없으면 마지막으로 보낸 프레임).
            var geo: Result<FrameGeometry, Executor.ExecError>? = nil
            if let fs = (m["frame_seq"] as? NSNumber)?.intValue {
                if let g = capture.geometry(forSeq: fs) { geo = .success(g) }
                else { geo = .failure(.init(text: "frame_seq \(fs) 의 geometry 없음")) }
            }
            if geo == nil && capture.unconfirmedSwitch && items.contains(where: { ["click", "move", "ink"].contains($0["op"] as? String ?? "") }) {
                // 브레인이 보지 못한 모니터로 바뀌었다. 옛 프레임 좌표로 누르지 않는다.
                log("모니터가 바뀐 뒤 브레인이 새 프레임을 요청하지 않음: 좌표 동작을 실패로 돌려보냄")
                geo = .failure(.init(text: "display switched: capture a new frame and plan again"))
            }
            boxes.beginBatch(task: "\(m["task_id"] ?? "")")   // 새 작업의 첫 묶음: 앞 답(이름표·손글씨·결과 창)을 닫고, 상자는 클릭 통과
            exec.enqueue(taskID: "\(m["task_id"] ?? "")", batch: m["batch"], items: items, geo: geo,
                         expire: (m["expire_s"] as? NSNumber)?.doubleValue)
        case "confirm":
            confirm.show(id: m["id"] ?? NSNull(), text: m["text"] as? String ?? "", wait: (m["wait_s"] as? NSNumber)?.doubleValue)
        case "cancel", "confirm_close":
            abandon.handle(m)
        case "front_title":
            // 메신저일 때만 초점 창 제목을 돌려준다(SendGuard). 다른 앱은 messenger:false, title:null. 기록에는 남기지 않는다.
            let ft = SendGuard.frontTitle()
            // want: 브레인이 찾는 제목(허락된 받는 곳·읽을 방). 그 제목과 같은 열린 창만 제목·자리를 준다.
            let want = (m["want"] as? [String]) ?? []
            conn.send(["type": "front_title", "id": m["id"] ?? NSNull(), "messenger": ft.messenger, "title": ft.title ?? NSNull(),
                       "windows": SendGuard.openWindows(want: want)])
        case "hearing":
            // 말하는 도중 받아쓴 글: 아직 누르고 있을 때만 「듣는 중」 띠를 바꾼다(뗀 뒤에는 브레인 status 가 바꾼다).
            if recorder.recording, let tx = m["text"] as? String, !tx.isEmpty { hud.show(App.hearingText(tx), kind: .listening) }
        case "ping":
            // 비교 실행기용: 동작 없이 답한다. 실행 줄이 돌고 있거나 확인 창이 떠 있으면 알린다.
            conn.send(["type": "pong", "id": m["id"] ?? NSNull(), "busy": exec.busy, "confirm": confirm.isOpen])
        case "status":
            if let caps = m["caps"] as? [String] { brainCaps = Set(caps) }
            if let gw = m["guard_words"] as? [String] { log("이름 관문 낱말 \(NameGuard.set(gw, short: m["guard_short"] as? [String] ?? []))개") }
            let st = m["state"] as? String ?? "idle", tx = m["text"] as? String ?? ""
            stateLine.title = "상태: \(st) \(tx)"
            setIcon(st)
            brainState = st; refreshWorking()
            askBar.setStatus(st == "idle" ? "" : (tx.isEmpty ? st : tx), working: st != "idle")
            if st == "idle" { if !hud.timed { hud.hide() } } else { hud.show(tx.isEmpty ? st : tx, kind: .from(state: st)) }
        case "finish":
            abandon.handle(m)   // 그 작업에 남은 줄·확인 창을 비운다
            setIcon("idle")
            brainState = "idle"
            showFinish(ok: (m["ok"] as? Bool) ?? false, answer: m["answer"] as? String ?? "", error: m["error"] as? String ?? "")
        case "_test" where testHooks:
            testHook(m)
        default:
            break
        }
    }

    var lastFinish: (kind: FinishView.Kind, text: String)?
    /// 성공·실패 모두 보인다. 길면 결과 창(저절로 안 사라짐), 짧으면 상태 띠 8초.
    func showFinish(ok: Bool, answer: String, error: String) {
        let v = FinishView.decide(ok: ok, answer: answer, error: error)
        lastFinish = v
        log("finish ok=\(ok) 보임=\(v.kind.rawValue) \(v.text.count)자")
        switch v.kind {
        case .long: hud.hide(); result.show(v.text, ok: ok)
        case .short: hud.show(v.text, kind: ok ? .done : .fail, for: 8)
        }
        refreshWorking()
    }

    /// 시험 전용(HEJO_TEST_HOOKS=1). 실제 키를 넣지 않고 키 감시 판정에 가짜 이벤트를 넣는다.
    func testHook(_ m: [String: Any]) {
        let cmd = m["cmd"] as? String ?? ""
        func esc(_ marked: Bool) -> CGEvent {
            let e = CGEvent(keyboardEventSource: nil, virtualKey: 53, keyDown: true)!
            if marked { e.setIntegerValueField(.eventSourceUserData, value: HEJO) }
            return e
        }
        switch cmd {
        case "user_esc_esc":
            let t0 = now()
            keys.handle(type: .keyDown, event: esc(false), at: t0)
            keys.handle(type: .keyDown, event: esc(false), at: t0 + 0.15)
            // 실행 줄이 실제로 멈춘 시각을 잰다.
            DispatchQueue.global().async {
                while self.exec.busy { Thread.sleep(forTimeInterval: 0.001) }
                self.conn.send(["type": "_test_report", "cmd": cmd, "t_esc": t0, "t_idle": now(), "posted_last": self.exec.lastPostTime])
            }
        case "synthetic_esc_esc":
            let t0 = now()
            keys.handle(type: .keyDown, event: esc(true), at: t0)
            keys.handle(type: .keyDown, event: esc(true), at: t0 + 0.15)
            conn.send(["type": "_test_report", "cmd": cmd, "busy": exec.busy, "ignored": keys.ignoredSynthetic])
        case "confirm_synthetic_click":
            let e = CGEvent(mouseEventSource: nil, mouseType: .leftMouseDown, mouseCursorPosition: .zero, mouseButton: .left)!
            e.setIntegerValueField(.eventSourceUserData, value: HEJO)
            let ns = NSEvent(cgEvent: e)
            let plain = NSEvent(cgEvent: CGEvent(mouseEventSource: nil, mouseType: .leftMouseDown, mouseCursorPosition: .zero, mouseButton: .left)!)
            conn.send(["type": "_test_report", "cmd": cmd, "open": confirm.isOpen,
                       "marked_blocked": GuardedButton.isFromApp(ns, lastPost: 0),
                       "recent_post_blocked": GuardedButton.isFromApp(plain, lastPost: now() - 0.1),
                       "plain_blocked": GuardedButton.isFromApp(plain, lastPost: 0)])
        case "set_guard":
            // 잠김·암호 칸 흉내. 실제 화면은 건드리지 않는다.
            if let l = m["locked"] as? Bool { Guard.isLocked = { l } }
            if let sec = m["secure"] as? Bool { Guard.focusedIsSecure = { sec } }
            sendLock(force: false)
            conn.send(["type": "_test_report", "cmd": cmd, "posted": exec.postedCount])
        case "find_app":
            // 찾기만 한다. 열지 않는다.
            var out: [String: Any] = [:]
            for n in m["names"] as? [String] ?? [] { out[n] = AppFinder.find(n)?.url.path ?? NSNull() }
            conn.send(["type": "_test_report", "cmd": cmd, "found": out])
        case "last":
            var r: [String: Any] = ["type": "_test_report", "cmd": cmd, "posted": exec.postedCount,
                                    "open_app": exec.lastOpenApp ?? NSNull()]
            if let (p, st) = exec.lastScroll { r["scroll"] = ["x": p.x, "y": p.y, "steps": st.map { Int($0) }] }
            if let f = lastFinish { r["finish"] = ["kind": f.kind.rawValue, "text": f.text] }
            if let w = result.lastShown { r["result_window"] = ["text": w.text, "ok": w.ok] }
            conn.send(r)
        case "posted":
            conn.send(["type": "_test_report", "cmd": cmd, "posted": exec.postedCount])
        case "confirm_answer":
            confirm.close(answer: m["allow"] as? Bool ?? false)
        case "geometry":
            let g = exec.geometry()!
            conn.send(["type": "_test_report", "cmd": cmd, "frameW": g.frameW, "frameH": g.frameH,
                       "bounds": [g.bounds.minX, g.bounds.minY, g.bounds.width, g.bounds.height], "scale": g.scale])
        default: break
        }
    }
}

import AVFoundation
enum AVCaptureRequest {
    static func ask() {
        if AVCaptureDevice.authorizationStatus(for: .audio) == .denied,
           let url = URL(string: SetupPerm.get(.mic).pane) {
            NSWorkspace.shared.open(url)
        } else {
            AVCaptureDevice.requestAccess(for: .audio) { _ in }
        }
    }
}
