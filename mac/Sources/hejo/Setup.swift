import AppKit
import ImageIO

/// 셋업 창. 단계(SetupStep)를 오가며 쪽을 다시 그린다. 0.5초마다 권한을 본다.
final class SetupController: NSObject, NSWindowDelegate {
    private var win: NSWindow?
    private(set) var step: SetupStep = .perms
    private var timer: Timer?
    private var followTimer: Timer?
    private let helper = DragHelper()
    var onPermissionsReady: (() -> Void)?
    var connected: () -> Bool = { false }
    var onModeChosen: ((String) -> Void)?
    var onVoiceChosen: (() -> Void)?
    var onFinish: (() -> Void)?

    // 단계 안 상태
    private var mode: String? = Config.shared.mode
    private var opened: SetupPerm.ID?
    private var micSkipped = false
    private var replay = false
    private var granted: Set<SetupPerm.ID> = []
    private var feedback = DragFeedback.ready
    private var codexPath: String?
    private var codexState: CodexCheck.State?
    private var loginProc: Process?
    private var localWhere: String? = Config.shared.local_where
    private var serverTest: String?
    private let serverField = NSTextField(string: Config.shared.local_server ?? "")
    private var voiceChoice: String? = Config.shared.voice
    private var consent = false
    private var downloader: Downloader?
    private var fraction = 0.0
    private var dlError: String?

    var isOpen: Bool { win?.isVisible ?? false }

    func show(at s: SetupStep, requestMic: Bool = false, replay: Bool = false) {
        stopFollowing(restoreSetup: false)
        step = s
        mode = Config.shared.mode
        self.replay = replay
        if s == .perms && blocked == nil {
            granted = SetupPerm.granted
            micSkipped = !requestMic && (returning || Config.shared.voice == "text_only")
            opened = nil; feedback = .ready
        }
        if win == nil {
            let w = NSWindow(contentRect: NSRect(origin: .zero, size: SetupLook.size), styleMask: [.titled, .closable, .fullSizeContentView],
                             backing: .buffered, defer: false)
            w.title = "\(SetupLook.appName) 설정"
            w.titlebarAppearsTransparent = true; w.titleVisibility = .hidden
            w.appearance = NSAppearance(named: .darkAqua)
            w.isReleasedWhenClosed = false; w.delegate = self
            w.backgroundColor = Look.ink
            serverField.font = .systemFont(ofSize: 13)
            win = w
            w.center()
        }
        render()
        reveal()
        if step == .perms && blocked == nil {
            let changes = SetupStep.seenPermissions(Config.shared)
            if !changes.isEmpty && !Config.save(changes) { log("권한 안내 판을 저장하지 못함") }
            helper.open = { [weak self] in self?.openPane() }
            helper.drag = { [weak self] state in self?.dragChanged(state) }
            followSettings()
            let follow = Timer(timeInterval: 0.15, repeats: true) { [weak self] _ in self?.followSettings() }
            followTimer = follow
            RunLoop.main.add(follow, forMode: .common)
        }
        timer?.invalidate()
        timer = Timer.scheduledTimer(withTimeInterval: 0.5, repeats: true) { [weak self] _ in self?.poll() }
        if step == .model && mode == "chatgpt" { recheckCodex() }
    }

    func reveal() {
        NSApp.activate(ignoringOtherApps: true)
        win?.makeKeyAndOrderFront(nil)
    }

    func close() { win?.close() }

    func windowWillClose(_ n: Notification) {
        timer?.invalidate()
        stopFollowing(restoreSetup: false)
        win?.contentView = nil   // 보이지 않는 아이콘의 애니메이션도 멈춘다.
    }

    private func stopFollowing(restoreSetup: Bool = true) {
        followTimer?.invalidate(); followTimer = nil
        helper.hide(restoreSetup: restoreSetup)
    }

    private func go(_ s: SetupStep) {
        step = s
        if s != .move && s != .done { Config.save(["setup_step": s.rawValue]) }
        stopFollowing()
        if s == .model && mode == "chatgpt" { recheckCodex() }
        if s == .done { finish(); return }
        render()
    }

    private func finish() {
        Config.save(["setup_done": true, "setup_step": nil])
        close()
        onFinish?()
    }

    // MARK: 권한

    private var returning: Bool { Config.shared.setup_done && !replay }
    private var currentPerm: SetupPerm.ID? { SetupPerm.current(granted: granted, skipMic: micSkipped) }

    private func poll() {
        guard step == .perms, blocked == nil else {
            if step == .tryit { render() }
            return
        }
        guard feedback != .dragging else { return }
        let now = SetupPerm.granted
        guard now != granted else { return }
        let previous = currentPerm
        granted = now
        if previous != currentPerm { opened = nil; feedback = .ready }
        render()
        followSettings()
    }

    /// 설정 창을 직접 연 경우에도 찾는 즉시 붙이고, 권한이 바뀌거나 창을 닫으면 뗀다.
    private func followSettings() {
        guard let win, win.isVisible, step == .perms, blocked == nil,
              let id = currentPerm, SetupPerm.get(id).draggable, let frame = SettingsWindow.frame() else {
            if feedback != .dragging { helper.hide() }
            return
        }
        helper.follow(settings: frame, setup: win, perm: SetupPerm.get(id), feedback: feedback)
    }

    private func openPane() {
        guard let id = currentPerm, let url = URL(string: SetupPerm.get(id).pane) else { return }
        if NSWorkspace.shared.open(url) { opened = id }
        if feedback != .dragging { render() }
        followSettings()
    }

    private func dragChanged(_ state: DragFeedback) {
        guard step == .perms && isOpen else { return }
        feedback = state
        if state == .dragging {
            if opened != currentPerm || SettingsWindow.frame() == nil { openPane() }
            return
        }
        // AppKit이 드래그를 끝낸 뒤에만 원본 뷰를 바꾼다.
        DispatchQueue.main.async { [weak self] in
            guard let self, self.isOpen, self.step == .perms else { return }
            self.poll()
            self.render()
            self.followSettings()
        }
    }

    private func permissionsReady() {
        poll()
        guard currentPerm == nil else { return }
        onPermissionsReady?()
        let next = replay ? SetupStep.mode : SetupStep.afterPermissions(config: Config.shared)
        if next == .done { close() } else { go(next) }
    }

    // MARK: Codex

    private func recheckCodex() {
        codexPath = CodexCheck.find(); codexState = nil
        render()
        guard let path = codexPath else { return }
        DispatchQueue.global().async {
            let st = CodexCheck.status(path)
            DispatchQueue.main.async {
                self.codexState = st
                if st == .loggedIn { self.loginProc = nil }
                self.render()
            }
        }
    }
    private func login() {
        guard let path = codexPath, loginProc == nil else { return }
        loginProc = CodexCheck.startLogin(path)
        loginProc?.terminationHandler = { _ in DispatchQueue.main.async { self.loginProc = nil; self.recheckCodex() } }
        render()
    }

    // MARK: 로컬 서버 시험

    /// GET <주소>/models. 화면 그림은 보내지 않는다. 사용자가 넣은 주소에만 묻는다.
    private func testServer() {
        let s = serverField.stringValue.trimmingCharacters(in: .whitespaces)
        guard let u = URL(string: s.hasSuffix("/") ? s + "models" : s + "/models"), ["http", "https"].contains(u.scheme ?? "") else {
            serverTest = "✗ 주소가 잘못됐습니다. 예: http://192.168.0.10:8080/v1"; render(); return
        }
        serverTest = "… 묻는 중"; render()
        var req = URLRequest(url: u); req.timeoutInterval = 5
        URLSession.shared.dataTask(with: req) { d, r, e in
            let code = (r as? HTTPURLResponse)?.statusCode ?? 0
            var msg: String
            if let e { msg = "✗ 연결 안 됨: \(e.localizedDescription)" }
            else if code == 200 {
                let ids = ((try? JSONSerialization.jsonObject(with: d ?? Data())) as? [String: Any])?["data"] as? [[String: Any]]
                msg = "✓ 연결됨" + ((ids?.compactMap { $0["id"] as? String }.first).map { " · 모델 \($0)" } ?? "")
                Config.save(["local_server": s])
            } else { msg = "✗ 서버 답 \(code)" }
            DispatchQueue.main.async { self.serverTest = msg; self.render() }
        }.resume()
    }

    // MARK: 받아쓰기 모델

    private func startDownload() {
        guard let m = ModelCatalog.shared?.voice else { return }
        let dest = VoicePlace.ownDir.appendingPathComponent("models/\(m.folder)")
        let d = Downloader(files: m.files, dest: dest)
        d.onProgress = { got, total in DispatchQueue.main.async { self.fraction = Double(got) / Double(max(total, 1)); self.renderSoon() } }
        d.onDone = { err in
            DispatchQueue.main.async {
                self.downloader = nil
                if let err { self.dlError = err.localizedDescription }
                else {
                    try? (m.revision + "\n").write(to: dest.appendingPathComponent(m.marker), atomically: true, encoding: .utf8)
                    self.dlError = nil
                    self.onVoiceChosen?()
                }
                self.render()
            }
        }
        downloader = d; dlError = nil
        d.start(); render()
    }
    private var renderPending = false
    private func renderSoon() {
        if renderPending { return }; renderPending = true
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) { self.renderPending = false; self.render() }
    }

    // MARK: 그리기

    func render() {
        guard let w = win, step != .perms || feedback != .dragging else { return }
        w.contentView = page()
    }

    /// 앞서 켠 앱이 있으면 대기 화면을 보인다.
    var blocked: [OtherInstance.Proc]?
    var onRecheckOthers: (() -> Void)?
    func showBlocked(_ others: [OtherInstance.Proc]) {
        blocked = others
        show(at: step)
    }

    func page() -> SetupPage {
        if let b = blocked { return SetupPages.otherRunning(b, recheck: { [weak self] in self?.onRecheckOthers?() }) }
        switch step {
        case .move:
            return SetupPages.move(path: AppPlace.current, reveal: { NSWorkspace.shared.activateFileViewerSelecting([Bundle.main.bundleURL]) },
                                   quit: { NSApp.terminate(nil) })
        case .mode:
            return SetupPages.mode(selected: mode, choose: { [weak self] m in self?.mode = m; self?.render() }, next: { [weak self] in
                guard let self, let m = self.mode else { return }
                Config.save(["mode": m])
                self.onModeChosen?(m)
                self.go(.model)
            })
        case .perms:
            return SetupPages.perms(granted: granted, skipMic: micSkipped, returning: returning,
                                    opened: opened != nil, feedback: feedback,
                                    drag: { [weak self] state in self?.dragChanged(state) },
                                    open: { [weak self] in self?.openPane() },
                                    relaunch: { Relaunch.now(step: .perms) },
                                    askMic: { AVCaptureRequest.ask() },
                                    skip: { [weak self] in self?.micSkipped = true; self?.render() },
                                    next: { [weak self] in self?.permissionsReady() })
        case .model:
            if mode == "local" {
                let info = SetupPages.LocalInfo(whereTo: localWhere, server: Config.shared.local_server ?? "", testResult: serverTest,
                                                models: ModelCatalog.shared?.local_models ?? [], ramGB: Machine.ramGB, diskGB: Machine.freeDiskGB, consent: false)
                return SetupPages.modelLocal(info, serverField: serverField, choose: { [weak self] w in
                    self?.localWhere = w; Config.save(["local_where": w]); self?.render()
                }, test: { [weak self] in self?.testServer() }, next: { [weak self] in
                    self?.onModeChosen?("local")   // 서버 주소가 바뀌었으면 브레인을 다시 켠다
                    self?.go(.voice)
                })
            }
            return SetupPages.modelChatGPT(.init(path: codexPath, state: codexState, loggingIn: loginProc != nil),
                                           login: { [weak self] in self?.login() }, recheck: { [weak self] in self?.recheckCodex() },
                                           getCodex: { NSWorkspace.shared.open(URL(string: "https://chatgpt.com/download")!) },
                                           next: { [weak self] in self?.go(.voice) })
        case .voice:
            let found = VoicePlace.find(ModelCatalog.shared?.voice)
            if voiceChoice == nil { voiceChoice = found == .none ? nil : (found == .own ? "own" : "murdic") }
            return SetupPages.voice(.init(found: found, model: ModelCatalog.shared?.voice, choice: voiceChoice, consent: consent,
                                          downloading: downloader != nil, fraction: fraction, error: dlError),
                                    choose: { [weak self] c in self?.voiceChoice = c; self?.render() },
                                    toggleConsent: { [weak self] in self?.consent.toggle(); self?.render() },
                                    download: { [weak self] in self?.startDownload() },
                                    cancel: { [weak self] in self?.downloader?.cancel() },
                                    next: { [weak self] in
                                        guard let self else { return }
                                        Config.save(["voice": self.voiceChoice])
                                        self.onVoiceChosen?()
                                        self.go(.tryit)
                                    })
        case .tryit, .done:
            return SetupPages.tryit(textOnly: Config.shared.voice == "text_only", connected: connected(), mode: mode ?? "chatgpt",
                                    finish: { [weak self] in self?.go(.done) })
        }
    }
}

// MARK: 보드 (관문 1)

/// 실제 셋업 뷰와 배치 함수를 쓰되 권한과 시스템 설정 창은 예시로 그린다. 창을 띄우지 않는다.
enum SetupBoard {
    static func render(to path: String, scale: CGFloat = 1) -> Bool {
        _ = NSApplication.shared
        let tw = SetupLook.size.width, th = SetupLook.size.height
        let gap: CGFloat = 42, top: CGFloat = 80, capH: CGFloat = 36
        let desktop = CGRect(x: 0, y: 0, width: 1470, height: 956)
        let W = 3 * gap + tw + desktop.width, H = top + 4 * (th + capH + gap)
        guard let ctx = CGContext(data: nil, width: Int(W * scale), height: Int(H * scale), bitsPerComponent: 8, bytesPerRow: 0,
                                  space: CGColorSpace(name: CGColorSpace.sRGB)!, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { return false }
        ctx.scaleBy(x: scale, y: scale)
        let c = UIBoard.Canvas(ctx: ctx, height: H)
        ctx.setFillColor(CGColor(srgbRed: 0.88, green: 0.90, blue: 0.91, alpha: 1)); ctx.fill(CGRect(x: 0, y: 0, width: W, height: H))
        c.text("\(SetupLook.appName)    /    macOS 첫 실행과 권한 안내", at: CGPoint(x: gap, y: 24), size: 24, color: .black)
        let noop = {}
        func perms(_ granted: Set<SetupPerm.ID>, returning: Bool = false, opened: Bool = false, feedback: DragFeedback = .ready) -> SetupPage {
            SetupPages.perms(granted: granted, skipMic: returning, returning: returning, opened: opened, feedback: feedback,
                             drag: { _ in }, open: noop, relaunch: noop, askMic: noop, skip: noop, next: noop)
        }
        func slot(_ col: Int, _ row: Int, _ label: String, _ page: NSView) {
            let x = gap + CGFloat(col) * (W - 2 * gap - tw) / 2, y = top + CGFloat(row) * (th + capH + gap)
            c.text(label, at: CGPoint(x: x, y: y), size: 18, color: .black, weight: .semibold)
            c.image(page.snapshot(scale: scale * 2), CGRect(x: x, y: y + capH, width: tw, height: th), shadow: true)
        }
        slot(0, 0, "01    첫 실행  ·  받은 권한 없음", perms([]))
        let tile = desktop.offsetBy(dx: gap * 2 + tw, dy: top + capH)
        c.text("02    시스템 설정을 연 뒤  ·  1470 × 956 pt 배치 예시", at: CGPoint(x: tile.minX, y: top), size: 18, color: .black, weight: .semibold)
        ctx.setFillColor(CGColor(srgbRed: 0.24, green: 0.31, blue: 0.36, alpha: 1)); ctx.fill(c.cg(tile))
        let win = CGRect(x: 728, y: 80, width: 715, height: 620)
        let setup = CGRect(origin: CGPoint(x: 395, y: 218), size: SetupLook.size)
        let pl = SettingsWindow.place(settings: win, setup: setup, screens: [desktop], primaryHeight: desktop.height)
        func onBoard(_ r: CGRect) -> CGRect {
            CGRect(x: tile.minX + r.minX, y: tile.minY + desktop.height - r.maxY, width: r.width, height: r.height)
        }
        guard let moved = pl.setup else { return false }
        c.image(perms([], opened: true).snapshot(scale: scale * 2), onBoard(moved), shadow: true)
        mockSettings(c, win.offsetBy(dx: tile.minX, dy: tile.minY), k: 1)
        func helper(_ r: CGRect, _ arrow: SettingsWindow.Arrow, _ feedback: DragFeedback, _ id: SetupPerm.ID) {
            let v = DragHelper.content(perm: SetupPerm.get(id), icon: AppIconDrag(frame: .zero), width: r.width,
                                       arrow: arrow, feedback: feedback, open: noop)
            c.image(v.snapshot(scale: scale * 2), r, shadow: true)
        }
        helper(onBoard(pl.frame), pl.arrow, .ready, .screen)
        let y = tile.maxY + 14
        for (x, label, width, arrow, state) in [
            (0.0, "끌기 시작", 350.0, SettingsWindow.Arrow.left, DragFeedback.dragging),
            (514.0, "놓기 실패", 350.0, .right, .failed),
            (1028.0, "전체 화면", 164.0, .right, .dropped)
        ] {
            c.text(label, at: CGPoint(x: tile.minX + x, y: y + 60), size: 16, color: .darkGray, weight: .semibold)
            helper(CGRect(x: tile.minX + x + 98, y: y, width: width, height: DragHelper.height), arrow, state, .accessibility)
        }
        slot(0, 1, "03    일부 받음  ·  목록에 놓은 뒤 스위치 대기", perms([.screen], opened: true, feedback: .dropped))
        slot(0, 2, "04    옛 판에서 온 사용자  ·  모두 받음", perms(Set(SetupPerm.ID.allCases), returning: true))
        slot(1, 2, "05    마이크  ·  선택 사항", perms(SetupPerm.required))
        slot(2, 2, "06    모드 고르기", SetupPages.mode(selected: "local", choose: { _ in }, next: noop))
        slot(0, 3, "06    모델 준비  ·  로컬 서버", SetupPages.modelLocal(.init(whereTo: "server", server: "", testResult: "✓ 연결됨 · 모델 holo-demo",
              models: ModelCatalog.shared?.local_models ?? [], ramGB: 24, diskGB: 120, consent: false),
              serverField: NSTextField(string: "http://192.168.0.10:8080/v1"), choose: { _ in }, test: noop, next: noop))
        slot(1, 3, "06    받아쓰기  ·  모델 다운로드", SetupPages.voice(.init(found: .none, model: ModelCatalog.shared?.voice,
              choice: "own", consent: true, downloading: true, fraction: 0.41, error: nil), choose: { _ in }, toggleConsent: noop,
              download: noop, cancel: noop, next: noop))
        slot(2, 3, "06    첫 지시", SetupPages.tryit(textOnly: false, connected: true, mode: "local", finish: noop))
        guard let img = ctx.makeImage(), let dst = CGImageDestinationCreateWithURL(URL(fileURLWithPath: path) as CFURL, "public.png" as CFString, 1, nil) else { return false }
        CGImageDestinationAddImage(dst, img, nil)
        return CGImageDestinationFinalize(dst)
    }

    /// 설정 창 흉내: 왼쪽 옆줄 + 오른쪽 목록(스위치) + 목록 아래 +/−. 실제 모양을 베끼지 않은 단순 상자.
    static func mockSettings(_ c: UIBoard.Canvas, _ r: CGRect, k: CGFloat) {
        let ctx = c.ctx
        ctx.setFillColor(CGColor(gray: 0.97, alpha: 1)); ctx.fill(c.cg(r))
        let side = CGRect(x: r.minX, y: r.minY, width: min(215, r.width / k * 0.4) * k, height: r.height)
        ctx.setFillColor(CGColor(gray: 0.90, alpha: 1)); ctx.fill(c.cg(side))
        c.text("설정 (흉내)", at: CGPoint(x: side.minX + 8, y: side.minY + 10), size: 11, color: .darkGray, weight: .regular)
        let lx = side.maxX + 14 * k, lw = r.maxX - lx - 14 * k
        c.text("화면 기록", at: CGPoint(x: lx, y: r.minY + 14), size: 13, color: .black)
        for i in 0..<5 {
            let row = CGRect(x: lx, y: r.minY + (60 + CGFloat(i) * 44) * k, width: lw, height: 34 * k)
            ctx.setFillColor(CGColor(gray: 0.93, alpha: 1)); ctx.fill(c.cg(row))
            let sw = CGRect(x: row.maxX - 44 * k, y: row.midY - 9 * k, width: 34 * k, height: 18 * k)
            ctx.setFillColor(CGColor(gray: 0.78, alpha: 1)); ctx.addPath(CGPath(roundedRect: c.cg(sw), cornerWidth: 9 * k, cornerHeight: 9 * k, transform: nil)); ctx.fillPath()
        }
        let pm = CGRect(x: lx, y: r.minY + (60 + 5 * 44) * k, width: 56 * k, height: 26 * k)
        ctx.setFillColor(CGColor(gray: 0.86, alpha: 1)); ctx.fill(c.cg(pm))
        c.text("+  −", at: CGPoint(x: pm.minX + 6, y: pm.minY + 1), size: 13, color: .black)
    }
}

// MARK: 글로 지시하기

/// 말 대신 글로 지시를 보낸다. 앱 → 브레인 `text` {text}.
