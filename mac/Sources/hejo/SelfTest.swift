import AppKit
import CoreGraphics
import CoreText

/// 권한 없이 도는 단위 시험. `hejo --selftest`
enum SelfTest {
    static var fails = 0
    static func check(_ ok: Bool, _ name: String) {
        print((ok ? "PASS " : "FAIL ") + name); if !ok { fails += 1 }
    }
    static func near(_ a: CGPoint, _ b: CGPoint, _ eps: Double = 0.01) -> Bool { abs(a.x - b.x) < eps && abs(a.y - b.y) < eps }

    static func scrollRects() {
        typealias W = DisplayChooser.Win
        let left = DisplayChooser.Disp(id: 2, bounds: CGRect(x: -1600, y: -200, width: 1600, height: 1000))
        let right = DisplayChooser.Disp(id: 1, bounds: CGRect(x: 0, y: 0, width: 1200, height: 800))
        let mine = W(pid: 99, owner: "hejo", layer: 0, bounds: right.bounds)
        let hud = W(pid: 42, owner: "HUD", layer: 3, bounds: right.bounds)
        let win = W(pid: 42, owner: "Editor", layer: 0, bounds: CGRect(x: -1000, y: 0, width: 1200, height: 600), number: 71)
        let picked = DisplayChooser.choose(windows: [mine, hud, win], frontPID: 99, selfPID: 99,
                                           displays: [right, left], mouse: .zero)
        check(picked?.id == left.id && picked?.front == win, "[스크롤] 자기 창·덧그림 제외, 가장 많이 보이는 모니터")
        var other = win
        other.number = 72
        let next = DisplayChooser.choose(windows: [other, win], frontPID: 42, selfPID: 99,
                                         displays: [right, left], mouse: .zero)
        check(next?.front?.number == 72 && picked?.front?.number == 71, "[스크롤] 같은 앱·같은 위치의 다른 창 구분")
        let geo = FrameGeometry(displayID: left.id, bounds: left.bounds, scale: 2, longEdge: 800)
        check(picked?.front.flatMap { BrowserInfo.frameRect($0.bounds, geo: geo) } == [300, 100, 500, 300],
              "[스크롤] 음수 원점·배율 2·프레임 축소·오른쪽 잘림")
        check(BrowserInfo.frameRect(right.bounds, geo: geo) == nil, "[스크롤] 다른 모니터의 창 제외")
    }

    static func run() -> Int32 {
        renameTests()
        setupTests()
        deleteSettingTests()
        // 1. 좌표 변환
        let g1 = FrameGeometry(displayID: 1, bounds: CGRect(x: 0, y: 0, width: 1920, height: 1080), scale: 1, longEdge: 1056)
        check(g1.frameW == 1056 && g1.frameH == 594, "배율1 프레임 크기 1056x594 (\(g1.frameW)x\(g1.frameH))")
        check(near(g1.toGlobal(x: 528, y: 297), CGPoint(x: 960, y: 540)), "배율1 가운데")
        check(near(g1.toGlobal(x: 0, y: 0), .zero), "배율1 왼쪽 위")
        let g2 = FrameGeometry(displayID: 2, bounds: CGRect(x: 0, y: 0, width: 1512, height: 982), scale: 2, longEdge: 1056)
        check(g2.frameW == 1056 && g2.frameH == 686, "배율2 프레임 크기 1056x686 (\(g2.frameW)x\(g2.frameH))")
        let p2 = g2.toGlobal(x: 1056 / 2, y: 686 / 2)
        check(abs(p2.x - 756) < 0.01 && abs(p2.y - 491) < 0.8, "배율2 가운데 → (756,491) (\(p2))")
        let (fx, fy) = g2.toFrame(CGPoint(x: 100, y: 200))
        check(near(g2.toGlobal(x: fx, y: fy), CGPoint(x: 100, y: 200)), "배율2 왕복")
        let gl = FrameGeometry(displayID: 3, bounds: CGRect(x: -1920, y: -200, width: 1920, height: 1080), scale: 1, longEdge: 1056)
        check(near(gl.toGlobal(x: 0, y: 0), CGPoint(x: -1920, y: -200)), "보조 화면(왼쪽·위로 200) 왼쪽 위")
        check(near(gl.toGlobal(x: 1056, y: 594), CGPoint(x: -1920 + 1918.18, y: -200 + 1078.18), 0.1), "보조 화면 끝은 화면 안으로 자름")
        let gr = FrameGeometry(displayID: 4, bounds: CGRect(x: 1512, y: 0, width: 2560, height: 1440), scale: 2, longEdge: 1056)
        check(gr.frameW == 1056 && gr.frameH == 594, "보조 화면 배율2 5K 프레임 크기")
        check(near(gr.toGlobal(x: 528, y: 297), CGPoint(x: 1512 + 1280, y: 720)), "보조 화면(오른쪽) 가운데")
        let small = FrameGeometry(displayID: 5, bounds: CGRect(x: 0, y: 0, width: 800, height: 600), scale: 1, longEdge: 1056)
        check(small.frameW == 800 && small.frameH == 600, "작은 화면은 늘리지 않음")
        check(near(FrameGeometry.toCocoa(CGPoint(x: 10, y: 20), primaryHeight: 982), CGPoint(x: 10, y: 962)), "Cocoa 좌표 뒤집기")

        // 2. 멈춤 판정과 표식
        let kw = KeyWatcher(); var stops = 0; kw.onStop = { stops += 1 }
        func esc(_ marked: Bool) -> CGEvent {
            let e = CGEvent(keyboardEventSource: nil, virtualKey: 53, keyDown: true)!
            if marked { e.setIntegerValueField(.eventSourceUserData, value: HEJO) }
            return e
        }
        kw.handle(type: .keyDown, event: esc(false), at: 100.0); kw.handle(type: .keyDown, event: esc(false), at: 100.2)
        check(stops == 1, "사용자 Esc 두 번(0.2초) → 멈춤")
        kw.handle(type: .keyDown, event: esc(false), at: 200.0); kw.handle(type: .keyDown, event: esc(false), at: 200.7)
        check(stops == 1, "Esc 두 번(0.7초) → 멈춤 아님")
        kw.handle(type: .keyDown, event: esc(true), at: 300.0); kw.handle(type: .keyDown, event: esc(true), at: 300.1)
        check(stops == 1 && kw.ignoredSynthetic == 2, "앱이 넣은 Esc 두 번 → 멈춤 아님")
        kw.handle(type: .keyDown, event: esc(false), at: 400.0)
        kw.handle(type: .keyDown, event: CGEvent(keyboardEventSource: nil, virtualKey: 0, keyDown: true)!, at: 400.1)
        kw.handle(type: .keyDown, event: esc(false), at: 400.2)
        check(stops == 1, "Esc·a·Esc → 멈춤 아님")
        kw.handle(type: .keyDown, event: esc(true), at: 500.0); kw.handle(type: .keyDown, event: esc(false), at: 500.1)
        check(stops == 1, "앱 Esc + 사용자 Esc → 멈춤 아님")

        // 말하기 키(오른쪽 Option = 61, 기기 마스크 0x40)
        let savedKey = Config.shared.talk_key
        Config.shared.talk_key = "right_option"   // 메모리에서만. 설정 파일은 건드리지 않는다
        defer { Config.shared.talk_key = savedKey }
        var talks: [Bool] = []; kw.onTalk = { talks.append($0) }
        let fdn = CGEvent(keyboardEventSource: nil, virtualKey: 61, keyDown: true)!
        fdn.type = .flagsChanged; fdn.flags = CGEventFlags(rawValue: CGEventFlags.maskAlternate.rawValue | 0x40)
        let fup = CGEvent(keyboardEventSource: nil, virtualKey: 61, keyDown: false)!
        fup.type = .flagsChanged; fup.flags = []
        let synth = fdn.copy()!; synth.setIntegerValueField(.eventSourceUserData, value: HEJO)
        kw.handle(type: .flagsChanged, event: synth)
        kw.handle(type: .flagsChanged, event: fdn); kw.handle(type: .flagsChanged, event: fup)
        check(talks == [true, false], "오른쪽 Option 누름·뗌, 앱이 넣은 것은 무시 (\(talks))")

        // 3. 확인 창: 앱이 만든 클릭 막기
        let me = CGEvent(mouseEventSource: nil, mouseType: .leftMouseDown, mouseCursorPosition: .zero, mouseButton: .left)!
        me.setIntegerValueField(.eventSourceUserData, value: HEJO)
        check(GuardedButton.isFromApp(NSEvent(cgEvent: me), lastPost: 0), "확인 창: 표식 있는 클릭 막음")
        let plain = CGEvent(mouseEventSource: nil, mouseType: .leftMouseDown, mouseCursorPosition: .zero, mouseButton: .left)!
        check(GuardedButton.isFromApp(NSEvent(cgEvent: plain), lastPost: now() - 0.1), "확인 창: 앱 입력 0.3초 안의 클릭 막음")
        check(GuardedButton.isFromApp(nil, lastPost: 0), "확인 창: 출처 모르는 이벤트 막음")

        // 4. 손글씨 획
        let font = CTFontCreateWithName("AppleSDGothicNeo-Bold" as CFString, 44, nil)
        let name = CTFontCopyPostScriptName(font) as String
        check(name == "AppleSDGothicNeo-Bold", "글꼴 Apple SD Gothic Neo 로드 (\(name))")
        let sh = InkOverlay.strokes(for: "한글", font: font), sn = InkOverlay.strokes(for: "0123456789", font: font)
        check(sh.count >= 6, "한글 획 \(sh.count)개")
        check(sn.count >= 10, "숫자 획 \(sn.count)개")
        let mixed = InkOverlay.strokes(for: "답: 42", font: font)
        let xs = mixed.map { $0.boundingBox.minX }
        check(mixed.count > 0 && xs.first! < xs.last!, "획이 왼쪽에서 오른쪽 순서")

        // 5. WAV
        let url = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("osd_selftest.wav")
        try? Recorder.writeWAV([Int16](repeating: 100, count: 16000), to: url)
        let d = (try? Data(contentsOf: url)) ?? Data()
        let rate = d.count > 28 ? d.subdata(in: 24..<28).withUnsafeBytes { $0.load(as: UInt32.self) } : 0
        check(d.count == 44 + 32000 && rate == 16000, "WAV 16kHz 모노 1초 = 32044바이트")
        try? FileManager.default.removeItem(at: url)

        // 6. 키 이름
        check(Keys.code("cmd") == 55 && Keys.code("space") == 49 && Keys.code("f12") == 111 && Keys.code("return") == 36, "키 이름 표")
        check(Config().talkKey.code == 54, "기본 말하기 키 = 오른쪽 Command(54)")

        // 7. 모니터 고르기 (FIX_W1_1)
        scrollRects()
        typealias W = DisplayChooser.Win
        let m1 = DisplayChooser.Disp(id: 1, bounds: CGRect(x: 0, y: 0, width: 1470, height: 956))
        let m2 = DisplayChooser.Disp(id: 2, bounds: CGRect(x: -450, y: -1080, width: 1920, height: 1080))
        let disps = [m1, m2]
        let selfPid: Int32 = 900, calc: Int32 = 100, term: Int32 = 200
        let menubar = W(pid: 50, owner: "Spotlight", layer: 25, bounds: CGRect(x: 1300, y: 0, width: 30, height: 24))
        let calcWin = W(pid: calc, owner: "Calculator", layer: 0, bounds: CGRect(x: -205, y: -1057, width: 230, height: 408))
        let termWin = W(pid: term, owner: "Terminal", layer: 0, bounds: CGRect(x: -400, y: -1000, width: 900, height: 600))
        let mouse1 = CGPoint(x: 700, y: 500)
        var c = DisplayChooser.choose(windows: [menubar, calcWin, termWin], frontPID: calc, selfPID: selfPid, displays: disps, mouse: mouse1)
        check(c?.id == 2 && c?.reason == .frontWindow, "실측 배치: 마우스 모니터1·계산기 모니터2 → 2 (\(String(describing: c)))")
        let spot = W(pid: 50, owner: "Spotlight", layer: 25, bounds: CGRect(x: 435, y: 200, width: 600, height: 56))
        c = DisplayChooser.choose(windows: [menubar, spot, calcWin, termWin], frontPID: calc, selfPID: selfPid, displays: disps, mouse: CGPoint(x: -100, y: -500))
        check(c?.id == 1 && c?.reason == .spotlight, "Spotlight 검색창이 모니터1 → 1 (\(String(describing: c)))")
        c = DisplayChooser.choose(windows: [menubar, termWin], frontPID: 300, selfPID: selfPid, displays: disps, mouse: mouse1)
        check(c?.id == 1 && c?.reason == .mouse, "맨 앞 앱에 창 없음 → 마우스 모니터 (\(String(describing: c)))")
        c = DisplayChooser.choose(windows: [menubar], frontPID: 300, selfPID: selfPid, displays: disps, mouse: CGPoint(x: 0, y: -10))
        check(c?.id == 2 && c?.reason == .mouse, "마우스가 모니터2 → 2")
        let span = W(pid: calc, owner: "Calculator", layer: 0, bounds: CGRect(x: 100, y: -300, width: 800, height: 900))   // 위 300, 아래 600
        c = DisplayChooser.choose(windows: [span], frontPID: calc, selfPID: selfPid, displays: disps, mouse: CGPoint(x: 0, y: -10))
        check(c?.id == 1, "두 모니터에 걸친 창 → 많이 겹친 쪽(모니터1) (\(String(describing: c)))")
        let span2 = W(pid: calc, owner: "Calculator", layer: 0, bounds: CGRect(x: 100, y: -700, width: 800, height: 900))  // 위 700, 아래 200
        c = DisplayChooser.choose(windows: [span2], frontPID: calc, selfPID: selfPid, displays: disps, mouse: mouse1)
        check(c?.id == 2, "두 모니터에 걸친 창 → 많이 겹친 쪽(모니터2)")
        let mine = W(pid: selfPid, owner: "hejo", layer: 0, bounds: CGRect(x: 500, y: 300, width: 420, height: 300))
        c = DisplayChooser.choose(windows: [mine, calcWin, termWin], frontPID: selfPid, selfPID: selfPid, displays: disps, mouse: mouse1)
        check(c?.id == 2 && c?.reason == .frontWindow, "맨 앞이 자기 앱 → 자기 창을 뺀 다음 창(계산기, 모니터2)")
        let hud = W(pid: calc, owner: "Calculator", layer: 3, bounds: CGRect(x: 100, y: 100, width: 400, height: 400))
        c = DisplayChooser.choose(windows: [hud, calcWin], frontPID: calc, selfPID: selfPid, displays: disps, mouse: mouse1)
        check(c?.id == 2, "layer 0 이 아닌 창은 세지 않음")
        // 음수 좌표 모니터의 클릭 좌표 변환 (모니터2: 1920x1080 배율 2 → 1056x594)
        let gm2 = FrameGeometry(displayID: 2, bounds: m2.bounds, scale: 2, longEdge: 1056)
        check(gm2.frameW == 1056 && gm2.frameH == 594, "모니터2 프레임 1056x594")
        let pc = gm2.toGlobal(x: 528, y: 297)
        check(near(pc, CGPoint(x: 510, y: -540)), "모니터2 가운데 클릭 → (510,-540) (\(pc))")
        let calcCenter = gm2.toFrame(CGPoint(x: calcWin.bounds.midX, y: calcWin.bounds.midY))
        check(calcWin.bounds.contains(gm2.toGlobal(x: calcCenter.0, y: calcCenter.1)), "모니터2 계산기 가운데 왕복")
        let gm1 = FrameGeometry(displayID: 1, bounds: m1.bounds, scale: 2, longEdge: 1056)
        check(gm1.frameW == 1056 && gm1.frameH == 687, "모니터1 프레임 1056x687 (\(gm1.frameW)x\(gm1.frameH))")

        // 8. 프레임별 geometry 와 모니터 바뀜 막기
        let cap = Capture()
        let s1 = cap.record(gm1, reason: "capture")
        check(!cap.unconfirmedSwitch, "요청 프레임 뒤에는 바뀜 없음")
        let s2 = cap.record(gm2, reason: "change")
        check(cap.unconfirmedSwitch, "바뀜 감지 프레임으로 모니터가 바뀌면 막음 표시")
        check(cap.geometry(forSeq: s1) == gm1 && cap.geometry(forSeq: s2) == gm2, "frame_seq 로 그 프레임의 geometry")
        _ = cap.record(gm2, reason: "capture")
        check(!cap.unconfirmedSwitch, "브레인이 새 프레임을 요청하면 풀림")

        // 9. 잠긴 화면·암호 칸 (FIX_W1_2)
        check(Guard.isSecure(role: "AXTextField", subrole: "AXSecureTextField"), "암호 칸: 하위 역할 AXSecureTextField")
        check(Guard.isSecure(role: "AXSecureTextField", subrole: nil), "암호 칸: 역할 AXSecureTextField")
        check(!Guard.isSecure(role: "AXTextField", subrole: nil) && !Guard.isSecure(role: nil, subrole: nil), "보통 칸·초점 없음은 막지 않음")
        let realLocked = Guard.isLocked, realSecure = Guard.focusedIsSecure
        var lockedFlag = false, secureFlag = false
        Guard.isLocked = { lockedFlag }; Guard.focusedIsSecure = { secureFlag }
        defer { Guard.isLocked = realLocked; Guard.focusedIsSecure = realSecure }
        // 실제 맨 앞 앱(카카오톡일 수도 있다)과 상관없이 돌도록 메신저가 아닌 앱으로 고정한다(W8 시험은 따로 갈아 끼운다).
        let realFront = SendGuard.frontBundle
        SendGuard.frontBundle = { "com.apple.TextEdit" }
        defer { SendGuard.frontBundle = realFront }
        let ex = Executor(); ex.postEvents = false
        let gx = FrameGeometry(displayID: 1, bounds: CGRect(x: 0, y: 0, width: 1470, height: 956), scale: 2, longEdge: 1056)
        func runBatch(_ items: [[String: Any]], during: (() -> Void)? = nil) -> [[String: Any]] {
            var got: [[String: Any]] = []; let sem = DispatchSemaphore(value: 0); let lk = NSLock()
            ex.send = { m in lk.lock(); got.append(m); let n = got.count; lk.unlock(); if n == items.count { sem.signal() } }
            ex.enqueue(taskID: "t", batch: 1, items: items, geo: .success(gx))
            during?()
            _ = sem.wait(timeout: .now() + 5)
            lk.lock(); defer { lk.unlock() }; return got
        }
        let batch: [[String: Any]] = [["id": "k1", "op": "text", "text": String(repeating: "가", count: 20)],
                                      ["id": "k2", "op": "press", "key": "return"],
                                      ["id": "k3", "op": "click", "x": 10, "y": 10],
                                      ["id": "k4", "op": "ink", "text": "답", "x": 10, "y": 10]]
        var postedAtLock = 0
        var r = runBatch(batch) {
            Thread.sleep(forTimeInterval: 0.2)
            lockedFlag = true; postedAtLock = ex.postedCount
        }
        let errs = r.map { $0["error"] as? String ?? "ok" }
        check(errs == ["screen locked", "screen locked", "screen locked", "screen locked"], "묶음 중간에 잠김 → 남은 동작 모두 screen locked (\(errs))")
        check(ex.postedCount == postedAtLock && postedAtLock > 0, "잠긴 뒤 넣은 이벤트 0개 (잠길 때 \(postedAtLock), 끝 \(ex.postedCount))")
        let before = ex.postedCount
        r = runBatch([["id": "l1", "op": "move", "x": 1, "y": 1], ["id": "l2", "op": "inspect"]])
        check(r.allSatisfy { ($0["error"] as? String) == "screen locked" } && ex.postedCount == before, "잠긴 동안 온 묶음: 하나도 넣지 않음")
        let capL = Capture(); var sentFrames = 0, doneOK: Bool? = nil
        capL.send = { _ in sentFrames += 1 }
        capL.grab(force: true, reason: "capture") { doneOK = $0 }
        check(doneOK == false && sentFrames == 0, "잠긴 동안 capture → 프레임 0장")
        lockedFlag = false; secureFlag = true
        let b2 = ex.postedCount
        r = runBatch([["id": "s1", "op": "text", "text": "pw"], ["id": "s2", "op": "press", "key": "return"]])
        check(r.map { $0["error"] as? String ?? "ok" } == ["secure field", "secure field"] && ex.postedCount == b2, "암호 칸 → text·press 넣지 않음")
        r = runBatch([["id": "s3", "op": "hotkey", "keys": ["cmd", "v"]]])
        check((r.first?["error"] as? String) == "secure field", "암호 칸 → hotkey 넣지 않음")
        r = runBatch([["id": "s4", "op": "click", "x": 5, "y": 5]])
        check((r.first?["ok"] as? Bool) == true, "암호 칸이어도 클릭은 막지 않음")
        secureFlag = false
        let b3 = ex.postedCount
        r = runBatch([["id": "u1", "op": "text", "text": "12"], ["id": "u2", "op": "press", "key": "return"]])
        check(r.allSatisfy { ($0["ok"] as? Bool) == true } && ex.postedCount > b3, "풀리면 다시 넣음")

        // 8. 스크롤·앱 찾기·끝 보이기 (FIX_W1_3). 실제 화면에 굴리거나 앱을 열지 않는다.
        let st = Scroll.steps(px: 500, pointsPerPx: gx.pointsPerPx)
        let want = Int((500 * 956.0 / Double(gx.frameH)).rounded())
        check(st.reduce(0, +) == Int32(want) && st.allSatisfy { $0 > 0 && $0 <= 30 }, "500px 굴리기 → \(want)pt 를 30pt 이하 \(st.count)번으로")
        check(Scroll.steps(px: 5, pointsPerPx: 1).reduce(0, +) == 20 && Scroll.steps(px: 9999, pointsPerPx: 1).reduce(0, +) == 2000, "px 는 20~2000 으로 자름")
        check(Scroll.sign("up") == 1 && Scroll.sign("down") == -1 && Scroll.sign("left") == nil, "up=양수(지난 내용), down=음수, 다른 값 거절")
        let gR = FrameGeometry(displayID: 4, bounds: CGRect(x: 1512, y: 0, width: 2560, height: 1440), scale: 2, longEdge: 1056)
        check(abs(gR.pointsPerPx - 1440.0 / 594) < 1e-9, "보조 화면 프레임 1px = \(gR.pointsPerPx)pt")
        r = runBatch([["id": "sc1", "op": "scroll", "x": 528, "y": 300, "dir": "up", "px": 300]])
        if let (sp, ss) = ex.lastScroll {
            check((r.first?["ok"] as? Bool) == true && near(sp, gx.toGlobal(x: 528, y: 300)) && ss.allSatisfy { $0 > 0 }, "scroll: click 과 같은 좌표 변환, up 은 양수 (\(sp), \(ss.reduce(0, +))pt)")
        } else { check(false, "scroll 실행") }
        let bScroll = ex.postedCount
        r = runBatch([["id": "sc2", "op": "scroll", "x": 10, "y": 10, "dir": "down", "px": 100]])
        check((ex.lastScroll?.1.allSatisfy { $0 < 0 } ?? false) && ex.postedCount - bScroll == 1 + (ex.lastScroll?.1.count ?? 0), "down 은 음수, 넣은 이벤트 = 포인터 옮김 1 + 굴림 \(ex.lastScroll?.1.count ?? 0) (클릭 없음)")
        r = runBatch([["id": "sc3", "op": "scroll", "x": 10, "y": 10, "dir": "sideways", "px": 100]])
        check((r.first?["ok"] as? Bool) == false, "scroll dir 잘못 → error")
        lockedFlag = true
        r = runBatch([["id": "lk1", "op": "scroll", "x": 10, "y": 10, "dir": "up", "px": 300], ["id": "lk2", "op": "open_app", "name": "계산기"]])
        check(r.map { $0["error"] as? String ?? "ok" } == ["screen locked", "screen locked"], "잠기면 scroll·open_app 모두 screen locked")
        lockedFlag = false; secureFlag = true
        r = runBatch([["id": "sf1", "op": "scroll", "x": 10, "y": 10, "dir": "up", "px": 100]])
        check((r.first?["ok"] as? Bool) == true, "암호 칸이어도 scroll 은 click 처럼 막지 않음")
        secureFlag = false

        func mk(_ n: String, _ names: [String]) -> AppFinder.Candidate { .init(url: URL(fileURLWithPath: "/Applications/\(n).app"), bundleID: "b.\(n)", names: names) }
        let fake = [mk("TextEdit", ["TextEdit", "텍스트 편집기"]), mk("Terminal", ["Terminal", "터미널"]), mk("KakaoTalk", ["KakaoTalk", "카카오톡"])]
        check(AppFinder.choose("텍스트편집기", in: fake)?.bundleID == "b.TextEdit", "공백 무시: 텍스트편집기 → TextEdit")
        check(AppFinder.choose("textedit", in: fake)?.bundleID == "b.TextEdit", "대소문자 무시")
        check(AppFinder.choose("카카오", in: fake)?.bundleID == "b.KakaoTalk", "앞부분 하나만 같으면 그것")
        check(AppFinder.choose("te", in: fake) == nil, "앞부분 같은 후보 둘(TextEdit·Terminal) → 못 찾음")
        check(AppFinder.choose("카톡", in: fake) == nil, "카톡 → 못 찾음")
        let nfd = "카카오톡".decomposedStringWithCanonicalMapping
        check(AppFinder.choose("카카오톡", in: [mk("K", [nfd])])?.bundleID == "b.K", "파일 이름이 NFD 한글이어도 같게 봄")
        for bad in ["/System/Applications/Calculator.app", "../Calculator", "~/Applications/x", "a/b", "", "  "] {
            check(AppFinder.choose(bad, in: fake) == nil && !AppFinder.validName(bad), "경로·빈 이름 거절: '\(bad)'")
        }
        // 이 맥의 실제 앱 폴더에서 찾기만 한다(열지 않음).
        let real = AppFinder.candidates()
        func found(_ n: String) -> String { AppFinder.choose(n, in: real)?.url.lastPathComponent ?? "없음" }
        let hasKakao = FileManager.default.fileExists(atPath: "/Applications/KakaoTalk.app")
        check(!hasKakao || (found("카카오톡") == "KakaoTalk.app" && found("KakaoTalk") == "KakaoTalk.app" && found("kakao talk") == "KakaoTalk.app"), "실제: 카카오톡·KakaoTalk·kakao talk → \(found("카카오톡"))")
        check(found("카톡") == "없음", "실제: 카톡 → app not found")
        check(found("계산기") == "Calculator.app" && found("Calculator") == "Calculator.app", "실제: 계산기·Calculator → \(found("계산기"))")
        check(found("텍스트 편집기") == "TextEdit.app" && found("TextEdit") == "TextEdit.app", "실제: 텍스트 편집기·TextEdit → \(found("텍스트 편집기"))")
        check(found("터미널") == "Terminal.app", "실제: Utilities 안 터미널 → \(found("터미널"))")
        // W7: 실패 뒤 나머지는 skipped 이므로 하나씩 돌린다.
        r = [["id": "oa1", "op": "open_app", "name": "계산기"], ["id": "oa2", "op": "open_app", "name": "카톡"], ["id": "oa3", "op": "open_app", "name": "/System/Applications/Calculator.app"]].flatMap { runBatch([$0]) }
        check(r.map { $0["error"] as? String ?? "ok" } == ["ok", "app not found", "app not found"] && (ex.lastOpenApp ?? "").hasSuffix("Calculator.app"), "open_app(시험이라 열지 않음): 계산기 ok, 카톡·경로 app not found")

        w7(ex, gx, runBatch, setLocked: { lockedFlag = $0 })
        curve(ex, gx, runBatch, setLocked: { lockedFlag = $0 })
        fix1(ex, gx)
        fix2(ex, gx)
        w8(ex, runBatch)
        box(ex, gx, runBatch)

        var fv = FinishView.decide(ok: true, answer: "42", error: "")
        check(fv.kind == .short && fv.text == "42", "짧은 답 → 상태 띠")
        fv = FinishView.decide(ok: true, answer: String(repeating: "가", count: 61), error: "")
        check(fv.kind == .long, "[W7] 결과 창 기준: 성공 61자 한 줄 → 결과 창")
        check(FinishView.decide(ok: true, answer: String(repeating: "가", count: 60), error: "").kind == .short, "[W7] 결과 창 기준: 성공 60자 → 이름표(상태 띠엔 그대로)")
        fv = FinishView.decide(ok: true, answer: "첫 줄\n둘째 줄", error: "")
        check(fv.kind == .short && fv.text == "첫 줄 …", "[W7] 결과 창 기준: 성공 두 줄 → 이름표, 상태 띠엔 첫 줄 (\(fv.text))")
        check(FinishView.decide(ok: true, answer: Array(repeating: "줄", count: 13).joined(separator: "\n"), error: "").kind == .long, "[W7] 결과 창 기준: 13줄 → 결과 창")
        check(FinishView.decide(ok: false, answer: "첫 줄\n둘째 줄", error: "x").kind == .long, "실패 두 줄 → 결과 창")
        fv = FinishView.decide(ok: false, answer: "앱을 찾지 못해 멈췄어요", error: "app not found")
        check(fv.kind == .short && fv.text == "실패: 앱을 찾지 못해 멈췄어요", "짧은 실패 답 → 상태 띠 (\(fv.text))")
        fv = FinishView.decide(ok: false, answer: "", error: "screen locked")
        check(fv.kind == .short && fv.text == "화면이 잠겨서 멈췄어요.", "answer 없는 실패 → error 를 한국어 한 줄 (\(fv.text))")
        fv = FinishView.decide(ok: false, answer: "", error: "step limit\ntrace")
        check(fv.kind == .short && fv.text == "실패: step limit", "모르는 error 는 첫 줄만")
        fv = FinishView.decide(ok: false, answer: String(repeating: "실패 이유 ", count: 10), error: "x")
        check(fv.kind == .long, "긴 실패 답 → 결과 창")

        ui()
        lookTests()
        speechTests()
        askTests()
        nameTests()
        print(fails == 0 ? "ALL PASS" : "\(fails) FAIL")
        return fails == 0 ? 0 : 1
    }

    /// FIX_W7_2: Finder·기본 앱 이름, 메뉴 막대 클릭, 이름표 자리 기록.
    static func fix2(_ ex: Executor, _ gx: FrameGeometry) {
        // 1. 맥 기본 앱 이름 전부(번들의 한글·영문 이름) → AppFinder 가 그 앱을 찾는가. 찾기만 하고 열지 않는다.
        let real = AppFinder.candidates()
        var dirs = ["/System/Applications", "/System/Applications/Utilities"].flatMap { d in
            ((try? FileManager.default.contentsOfDirectory(atPath: d)) ?? []).filter { $0.hasSuffix(".app") }.map { "\(d)/\($0)" }
        }
        dirs += AppFinder.extraApps + ["/Applications/Safari.app"].filter { FileManager.default.fileExists(atPath: $0) }
        var total = 0, bad: [String] = []
        for path in dirs {
            let c = AppFinder.candidate(URL(fileURLWithPath: path))
            for n in c.names {
                total += 1
                let got = AppFinder.choose(n, in: real)
                if got?.url.path != path { bad.append("\(n) → \(got?.url.lastPathComponent ?? "없음") (원래 \((path as NSString).lastPathComponent))") }
            }
        }
        let hangul = dirs.flatMap { AppFinder.candidate(URL(fileURLWithPath: $0)).names }.filter { $0.unicodeScalars.contains { (0xAC00...0xD7A3).contains($0.value) || (0x1100...0x11FF).contains($0.value) } }
        let noKo = dirs.filter { p in !AppFinder.candidate(URL(fileURLWithPath: p)).names.contains { $0.unicodeScalars.contains { (0xAC00...0xD7A3).contains($0.value) || (0x1100...0x11FF).contains($0.value) } } }
        print("  [FIX2] 기본 앱 \(dirs.count)개 이름 \(total)개(한글 \(hangul.count)개) 중 못 찾거나 다른 앱: \(bad.count)")
        print("  [FIX2] 한글 이름이 없는 앱 \(noKo.count)개: \(noKo.map { ($0 as NSString).lastPathComponent }.joined(separator: ", "))")
        for b in bad { print("    - \(b)") }
        check(bad.isEmpty && total > 100 && hangul.count >= 40, "[FIX2] 맥 기본 앱 이름 전부 찾음(\(dirs.count)개 앱, \(total)개 이름)")
        func found(_ n: String) -> String { AppFinder.choose(n, in: real)?.url.path ?? "없음" }
        check(found("Finder") == "/System/Library/CoreServices/Finder.app" && found("파인더") == "/System/Library/CoreServices/Finder.app",
              "[FIX2] Finder·파인더 → CoreServices/Finder.app (\(found("파인더")))")
        check(!real.contains { $0.url.path.hasPrefix("/System/Library/CoreServices/") && $0.bundleID != Executor.finderID },
              "[FIX2] CoreServices 는 Finder 하나만 넣음")
        let unresolved = AppFinder.aliases.keys.filter { found($0) == "없음" }.sorted()
        check(unresolved.isEmpty, "[FIX2] 음역 별명 \(AppFinder.aliases.count)개 모두 앱을 찾음 (못 찾음: \(unresolved))")
        check(found("사파리").hasSuffix("Safari.app") || !FileManager.default.fileExists(atPath: "/Applications/Safari.app"), "[FIX2] 사파리 → Safari")

        // 2. 메뉴 막대 클릭: 옮긴 뒤 머물고 길게 누름. 다른 클릭은 느려지지 않음.
        let bar = gx.toGlobal(x: 133, y: 8), body = gx.toGlobal(x: 141, y: 118)
        Menubar.set([CGRect(x: gx.bounds.minX, y: gx.bounds.minY, width: gx.bounds.width, height: 24)])
        defer { Menubar.refresh() }
        check(Menubar.contains(bar) && !Menubar.contains(body), "[FIX2] 메뉴 막대 자리: (133,8) 안, (141,118) 밖")
        let lk = NSLock(); var n = 0; let sem = DispatchSemaphore(value: 0)
        ex.send = { _ in lk.lock(); n += 1; lk.unlock(); sem.signal() }
        func timed(_ x: Double, _ y: Double) -> Double {
            let t0 = now(); ex.enqueue(taskID: "m", batch: 1, items: [["id": "m1", "op": "click", "x": x, "y": y]], geo: .success(gx))
            _ = sem.wait(timeout: .now() + 3); return now() - t0
        }
        let tb = timed(133, 8), tn = timed(141, 118)
        check(tb >= Executor.menubarDwell + Executor.menubarPress && tb < 0.4, "[FIX2] 메뉴 막대 클릭: 머묾 \(Executor.menubarDwell)초 + 누름 \(Executor.menubarPress)초 (\(String(format: "%.3f", tb))초)")
        check(tn < 0.15, "[FIX2] 보통 클릭은 그대로 빠름 (\(String(format: "%.3f", tn))초)")

        // 3. 이름표 자리 기록 모양
        let info = InkOverlay.placedInfo(text: "가\n나", style: .label, rect: CGRect(x: 1010.04, y: 60, width: 200, height: 70), display: 2,
                                         displayRect: CGRect(x: -450, y: -1080, width: 1920, height: 1080), window: CGRect(x: 100, y: 60, width: 900, height: 600))
        check((info["rect"] as? [Double]) == [1010.0, 60, 200, 70] && (info["display_rect"] as? [Double]) == [-450, -1080, 1920, 1080]
              && (info["window"] as? [Double])?.count == 4 && info["style"] as? String == "label" && info["display"] as? Int == 2,
              "[FIX2] 이름표 자리 기록: 사각형·모니터·맨 앞 창(전역 좌표)")
        let none = InkOverlay.placedInfo(text: "1", style: .hand, rect: .zero, display: 1, displayRect: .zero, window: nil)
        check(none["window"] is NSNull, "[FIX2] 맨 앞 창이 없으면 null")
    }

    /// FIX_W7_1: 확인 창이 앱을 멈추게 하고, 버려진 동작이 나중에 실행될 수 있던 문제. 이벤트는 넣지 않는다(postEvents=false).
    static func fix1(_ ex: Executor, _ gx: FrameGeometry) {
        let cp = ConfirmPanel(); cp.headless = true
        var replies: [Bool] = []; cp.reply = { _, a in replies.append(a) }
        let ab = Abandon(exec: ex, confirm: cp)
        let savedOpen = ex.confirmOpen
        ex.confirmOpen = { cp.isOpen }
        defer { ex.confirmOpen = savedOpen }
        let lk = NSLock(); var got: [[String: Any]] = []
        ex.send = { m in lk.lock(); got.append(m); lk.unlock() }
        func results(_ task: String) -> [[String: Any]] { lk.lock(); defer { lk.unlock() }; return got.filter { ($0["task_id"] as? String) == task } }
        func spin(_ s: Double) { RunLoop.main.run(until: Date().addingTimeInterval(s)) }
        func idle() { let end = now() + 5; while ex.busy && now() < end { spin(0.02) } }
        let old: [[String: Any]] = [["id": "x1", "op": "click", "x": 100, "y": 100], ["id": "x2", "op": "text", "text": "옛 글자"]]

        // 1. 확인 창에 답이 없음 → 창이 닫히고, 그다음 작업이 정상으로 돈다
        cp.show(id: "c1", text: "[삭제] 포맷 메뉴 — 실행할까요?", wait: 0.2)
        let opened = cp.isOpen
        spin(0.2 + ConfirmPanel.slack + 0.3)
        check(opened && !cp.isOpen && replies.isEmpty, "[FIX1] 확인 창 답 없음 → 앱 상한(브레인 wait_s + \(ConfirmPanel.slack)초) 뒤 닫힘, 답은 보내지 않음")
        var b = ex.postedCount
        ex.enqueue(taskID: "n1", batch: 1, items: [["id": "n1a", "op": "click", "x": 10, "y": 10]], geo: .success(gx))
        idle()
        check((results("n1").first?["ok"] as? Bool) == true && ex.postedCount > b, "[FIX1] 확인 창 답 없음 → 그다음 작업은 정상으로 돈다")
        cp.show(id: "c2", text: "x", wait: 60)
        ab.handle(["type": "confirm_close", "id": "c-other"]); let stay = cp.isOpen
        ab.handle(["type": "confirm_close", "id": "c2"])
        check(stay && !cp.isOpen && replies.isEmpty, "[FIX1] confirm_close: 같은 id 의 창만 답 없이 닫음")

        // 2. 결과를 포기한 묶음은 그 뒤 어떤 순서로도 실행되지 않는다(넣은 이벤트 수로 확인)
        func abandoned(_ name: String, _ task: String, expire: Double = 60, _ after: () -> Void, newTask: [[String: Any]]? = nil) {
            cp.show(id: "w-\(task)", text: "확인", wait: 60)
            let b0 = ex.postedCount
            ex.enqueue(taskID: task, batch: 1, items: old, geo: .success(gx), expire: expire)
            spin(0.15)
            let waiting = ex.busy && ex.postedCount == b0   // 실행 줄이 확인 창을 기다리는 중
            after()
            spin(0.2); idle()
            var extra = 0
            if let nt = newTask {   // 새 작업 묶음은 정상으로 돈다. 그 이벤트만 늘어야 한다
                let b1 = ex.postedCount
                ex.enqueue(taskID: task + "-new", batch: 1, items: nt, geo: .success(gx)); idle()
                extra = ex.postedCount - b1
                check(extra > 0 && results(task + "-new").allSatisfy { ($0["ok"] as? Bool) == true }, "[FIX1] 버려진 뒤 새 작업 묶음은 돈다: \(name)")
            }
            let oldOK = results(task).filter { ($0["ok"] as? Bool) == true }.count
            check(waiting && ex.postedCount - b0 == extra && oldOK == 0 && !cp.isOpen,
                  "[FIX1] 버려진 동작 이벤트 0개: \(name) (늘어난 이벤트 \(ex.postedCount - b0 - extra), 옛 성공 \(oldOK))")
        }
        abandoned("취소 → 다음 확인 창 허용", "o1", {
            ab.handle(["type": "cancel", "task_id": "o1", "reason": "result timeout"])
            cp.show(id: "late", text: "x", wait: 60); cp.close(answer: true)
        })
        abandoned("취소 → 확인 창 거부", "o2", {
            ab.handle(["type": "cancel", "task_id": "o2", "reason": "result timeout"]); cp.close(answer: false)
        })
        abandoned("finish → 새 작업", "o3", {
            ab.handle(["type": "finish", "task_id": "o3", "ok": false])
        }, newTask: [["id": "n3", "op": "move", "x": 5, "y": 5]])
        abandoned("새 작업 시작(cancel 모두) → 새 작업", "o4", {
            ab.handle(["type": "cancel", "task_id": NSNull(), "reason": "new task"])
        }, newTask: [["id": "n4", "op": "move", "x": 6, "y": 6]])
        abandoned("연결 끊김 → 다시 연결 → 확인 창 허용", "o5", {
            ab.disconnected(); cp.show(id: "re", text: "x", wait: 60); cp.close(answer: true)
        })
        // 브레인이 죽어 아무것도 오지 않음: 만료 뒤 사용자가 창을 허용해도 옛 동작은 버린다
        abandoned("브레인 없음 → 만료 뒤 확인 창 허용", "o6", expire: 0.3, {
            spin(0.4); cp.close(answer: true)
        })
        check(results("o6").map { $0["error"] as? String ?? "ok" } == [Executor.expired, Executor.expired], "[FIX1] 만료: 확인 창을 기다리던 묶음 → expired (\(results("o6").map { $0["error"] ?? "-" }))")
        // 취소된 작업으로 늦게 온 묶음
        b = ex.postedCount
        ex.enqueue(taskID: "o1", batch: 2, items: old, geo: .success(gx)); idle()
        check(ex.postedCount == b && results("o1").suffix(2).allSatisfy { ($0["error"] as? String) == Executor.cancelled }, "[FIX1] 취소된 작업으로 늦게 온 묶음 → cancelled, 이벤트 0개")

        // 3. 만료된 동작은 이벤트 0개
        b = ex.postedCount
        ex.enqueue(taskID: "e1", batch: 1, items: old, geo: .success(gx), expire: 0); spin(0.05); idle()
        check(ex.postedCount == b && results("e1").map { $0["error"] as? String ?? "ok" } == [Executor.expired, Executor.expired], "[FIX1] 만료된 동작 → expired, 이벤트 0개")
        // finish 가 task_id 없이 오면(busy 답) 다른 작업 줄을 건드리지 않는다
        b = ex.postedCount
        ab.handle(["type": "finish", "task_id": NSNull(), "ok": false])
        ex.enqueue(taskID: "k1", batch: 1, items: [["id": "k1a", "op": "move", "x": 7, "y": 7]], geo: .success(gx)); idle()
        check(ex.postedCount > b, "[FIX1] task_id 없는 finish 는 실행 줄을 건드리지 않음")
        check(Executor.expireDefault < 20, "[FIX1] 앱 만료 기본 \(Executor.expireDefault)초 < 브레인 result_wait 20초")
    }

    /// W8: 메신저 보내기 관문(SendGuard). 맨 앞 앱·창 제목·초점 칸·단추 이름을 갈아 끼운다. 이벤트는 넣지 않는다(postEvents=false).
    static func w8(_ ex: Executor, _ runBatch: ([[String: Any]], (() -> Void)?) -> [[String: Any]]) {
        let saved = (SendGuard.frontBundle, SendGuard.focusedTitle, SendGuard.focusedRole, SendGuard.nameAt)
        let saved2 = (SendGuard.focusedValue, SendGuard.titleAt, SendGuard.windowTitles, Executor.sentWait)
        defer {
            (SendGuard.frontBundle, SendGuard.focusedTitle, SendGuard.focusedRole, SendGuard.nameAt) = saved
            (SendGuard.focusedValue, SendGuard.titleAt, SendGuard.windowTitles, Executor.sentWait) = saved2
        }
        var bundle: String? = SendGuard.kakao, title: String? = "가나 모임", role: String? = "AXTextArea", name: String? = nil
        // 글 칸 값: 차례로 돌려줄 값들(마지막 값을 계속). 기본은 「글」이 늘 남아 있음.
        var values: [String?] = ["글"]
        SendGuard.frontBundle = { bundle }; SendGuard.focusedTitle = { title }
        SendGuard.focusedRole = { role }; SendGuard.nameAt = { _ in name }
        SendGuard.focusedValue = { values.count > 1 ? values.removeFirst() : values.first ?? nil }
        Executor.sentWait = 0.3
        func one(_ it: [String: Any]) -> [String: Any] { runBatch([it], nil).first ?? [:] }
        func err(_ r: [String: Any]) -> String { r["error"] as? String ?? "ok" }
        let enter: [String: Any] = ["id": "e", "op": "press", "key": "return"]

        // 1. label 없는 Enter: 메신저 대화 창에서 막힘, 이벤트 0개
        var b = ex.postedCount
        var r = one(enter)
        check(err(r) == SendGuard.needsConfirm && (r["send_to"] as? String) == "가나 모임" && ex.postedCount == b,
              "[W8] 카톡 대화 창 Enter(허락 없음) → send needs confirm, send_to 제목, 이벤트 0개 (\(err(r)))")
        for keys in [["cmd", "return"], ["ctrl", "enter"], ["kp_enter"], ["fn", "return"]] {
            r = one(["id": "h", "op": "hotkey", "keys": keys])
            check(err(r) == SendGuard.needsConfirm, "[W8] 메신저 \(keys.joined(separator: "+")) → 막힘")
        }
        for keys in [["shift", "return"], ["option", "return"]] {
            r = one(["id": "h", "op": "hotkey", "keys": keys])
            check(err(r) == "ok", "[W8] 메신저 \(keys.joined(separator: "+")) → 줄바꿈이라 넣음")
        }
        bundle = "com.tinyspeck.slackmacgap"
        check(err(one(enter)) == SendGuard.needsConfirm, "[W8] Slack 대화 창 Enter → 막힘")
        // 2. 다른 앱의 Enter 는 그대로
        bundle = "com.apple.TextEdit"; b = ex.postedCount
        r = one(enter)
        check(err(r) == "ok" && ex.postedCount > b && r["send"] == nil, "[W8] 다른 앱(TextEdit) Enter → 그대로 넣음")
        // 3. 카톡 본 창(목록)·찾기 칸의 Enter 는 보내기가 아님
        bundle = SendGuard.kakao; title = "카카오톡"; role = "AXTextField"
        check(err(one(enter)) == "ok", "[W8] 카톡 본 창(목록) 찾기 칸 Enter → 넣음")
        title = "가나 모임"; role = "AXSearchField"
        check(err(one(enter)) == "ok", "[W8] 찾기 칸(AXSearchField) Enter → 넣음")
        role = "AXTextArea"
        // 4. 허락이 제목과 글자까지 같으면 넣고 send:true
        b = ex.postedCount
        r = one(["id": "e", "op": "press", "key": "return", "send_ok": "가나 모임"])
        check(err(r) == "ok" && (r["send"] as? Bool) == true && ex.postedCount > b, "[W8] send_ok == 제목 → 넣음, 결과에 send:true")
        // 5. 허락 뒤 창 제목이 바뀌면 막힘
        title = "나"; b = ex.postedCount
        r = one(["id": "e", "op": "press", "key": "return", "send_ok": "가나 모임"])
        check(err(r) == SendGuard.needsConfirm && (r["send_to"] as? String) == "나" && ex.postedCount == b, "[W8] 허락 뒤 제목이 바뀜 → 막힘, send_to 새 제목")
        // 6. 제목을 못 읽으면 send_ok 가 있어도 막힘
        title = nil
        r = one(["id": "e", "op": "press", "key": "return", "send_ok": "나"])
        check(err(r) == SendGuard.needsConfirm && r["send_to"] is NSNull, "[W8] 제목 못 읽음 → send_to null, send_ok 있어도 막힘")
        bundle = SendGuard.kakao; title = nil; role = "AXTextField"
        check(err(one(enter)) == SendGuard.needsConfirm, "[W8] 카톡 제목 못 읽음 → 본 창인지 몰라 막힘")
        role = "AXTextArea"
        // 7. 앞뒤 빈칸·비슷한 이름·정규화만 다른 이름은 다른 곳
        for (ok, real) in [("나", "나 "), ("나 ", "나"), ("나", "나, 가"), ("가나 모임", "가나 모임".decomposedStringWithCanonicalMapping)] {
            title = real
            r = one(["id": "e", "op": "press", "key": "return", "send_ok": ok])
            check(err(r) == SendGuard.needsConfirm, "[W8] 허락 「\(ok)」 ≠ 제목 「\(real)」(\(real.unicodeScalars.count)자) → 막힘")
        }
        title = "가나 모임"
        // 8. 줄바꿈 든 글: 메신저에서는 맨 Return 0개(shift+Return), 다른 앱은 그대로 Return
        var br = ex.bareReturns
        r = one(["id": "t", "op": "text", "text": "[시험 1/5] 첫 줄\n둘째 줄\r\n셋째 줄\n"])
        check(err(r) == "ok" && ex.bareReturns == br, "[W8] 메신저: 줄바꿈 든 글 → 맨 Return 0개 (\(ex.bareReturns - br))")
        bundle = "com.apple.TextEdit"; br = ex.bareReturns
        r = one(["id": "t", "op": "text", "text": "a\nb\nc"])
        check(err(r) == "ok" && ex.bareReturns == br + 2, "[W8] 다른 앱: 줄바꿈은 그대로 Return (\(ex.bareReturns - br)개)")
        bundle = SendGuard.kakao
        // 9. 전송 단추 클릭
        name = "전송"; b = ex.postedCount
        r = one(["id": "c", "op": "click", "x": 10, "y": 10])
        check(err(r) == SendGuard.needsConfirm && ex.postedCount == b, "[W8] 메신저 「전송」 단추 클릭 → 막힘, 이벤트 0개")
        name = "Send message"
        check(err(one(["id": "c", "op": "click", "x": 10, "y": 10])) == SendGuard.needsConfirm, "[W8] 「Send message」 단추 클릭 → 막힘")
        name = "친구"
        check(err(one(["id": "c", "op": "click", "x": 10, "y": 10])) == "ok", "[W8] 다른 단추 클릭 → 넣음")
        name = "보내기"
        r = one(["id": "c", "op": "click", "x": 10, "y": 10, "send_ok": "가나 모임"])
        check(err(r) == "ok" && (r["send"] as? Bool) == true, "[W8] 허락된 보내기 단추 클릭 → 넣음")
        name = nil
        // FIX_W8_1-1 보내기 직전: 초점이 글 칸이 아니거나 비었으면 넣지 않음(보내기 아님, 허락도 묻지 않음)
        role = "AXButton"; b = ex.postedCount
        r = one(["id": "e", "op": "press", "key": "return", "send_ok": "가나 모임"])
        check(err(r) == SendGuard.inputNotFocused && ex.postedCount == b, "[FIX_W8_1] 초점이 글 칸이 아닌 Enter → input not focused, 이벤트 0개")
        role = "AXTextArea"; values = ["  \n"]
        r = one(enter)
        check(err(r) == SendGuard.inputNotFocused && r["send_to"] == nil, "[FIX_W8_1] 빈 글 칸 Enter(허락 없음) → 묻지 않고 input not focused")
        values = [nil]
        check(err(one(enter)) == SendGuard.inputNotFocused, "[FIX_W8_1] 글 칸 값을 못 읽음 → input not focused")
        // FIX_W8_1-1 보내기 직후: 비움 → sent true, 그대로 → false, 못 읽음·다름 → null
        func sent(_ vs: [String?]) -> Any? {
            values = vs
            let r = one(["id": "e", "op": "press", "key": "return", "send_ok": "가나 모임"])
            return err(r) == "ok" ? r["sent"] : "ERR \(err(r))"
        }
        check((sent(["요약 글", "요약 글", ""]) as? Bool) == true, "[FIX_W8_1] Enter 뒤 글 칸 비움 → sent true")
        check((sent(["요약 글"]) as? Bool) == false, "[FIX_W8_1] Enter 뒤 글 그대로 → sent false")
        check(sent(["요약 글", nil]) is NSNull, "[FIX_W8_1] Enter 뒤 못 읽음 → sent null")
        check(sent(["요약 글", "요약 글 더"]) is NSNull, "[FIX_W8_1] Enter 뒤 다른 글 → sent null(안 나갔다고 하지 않음)")
        values = ["글"]
        // FIX_W8_1-2 --send-only-to 작업: 받는 곳이 아닌 대화 창에는 글을 치지 않는다
        title = "가나 모임"; b = ex.postedCount
        r = one(["id": "t", "op": "text", "text": "초안", "text_to": "나"])
        check(err(r) == SendGuard.textNeedsTarget && ex.postedCount == b, "[FIX_W8_1] 단체방 창에 text → text needs target, 이벤트 0개")
        title = "나"
        check(err(one(["id": "t", "op": "text", "text": "초안", "text_to": "나"])) == "ok", "[FIX_W8_1] 허락된 창에 text → 넣음")
        title = "카카오톡"; role = "AXTextField"
        check(err(one(["id": "t", "op": "text", "text": "가나", "text_to": "나"])) == "ok", "[FIX_W8_1] 본 창 찾기 칸에 text → 넣음")
        title = "가나 모임"; role = "AXSearchField"
        check(err(one(["id": "t", "op": "text", "text": "가나", "text_to": "나"])) == "ok", "[FIX_W8_1] 대화 창 안 찾기 칸에 text → 넣음")
        title = nil; role = "AXTextArea"
        check(err(one(["id": "t", "op": "text", "text": "초안", "text_to": "나"])) == SendGuard.textNeedsTarget, "[FIX_W8_1] 제목 못 읽음 → text 막음")
        title = "가나 모임"
        // FIX_W8_1-5 scroll 자리의 창 제목 일치만 돌려줌
        var at: (messenger: Bool, title: String?) = (true, "가나 모임")
        SendGuard.titleAt = { _ in at }
        r = one(["id": "s", "op": "scroll", "x": 10, "y": 10, "dir": "up", "px": 100, "title_is": "가나 모임"])
        check((r["title_match"] as? Bool) == true && r["title"] == nil, "[FIX_W8_1] 앞 창이 아닌 방 위 scroll → title_match true(제목은 안 냄)")
        at = (true, "다른 방")
        check((one(["id": "s", "op": "scroll", "x": 10, "y": 10, "dir": "up", "px": 100, "title_is": "가나 모임"])["title_match"] as? Bool) == false, "[FIX_W8_1] 다른 방 위 scroll → false")
        at = (false, nil)
        check(one(["id": "s", "op": "scroll", "x": 10, "y": 10, "dir": "up", "px": 100, "title_is": "가나 모임"])["title_match"] == nil, "[FIX_W8_1] 메신저 아닌 창 위 scroll → 칸 없음")
        // FIX_W8_1-4 열린 창: 찾는 제목만
        SendGuard.windowTitles = { [("가나 모임", CGRect(x: 1, y: 2, width: 3, height: 4)), ("다른 방", .zero), ("나", .zero)] }
        let ow = SendGuard.openWindows(want: ["가나 모임", "나 "])
        check(ow.count == 1 && (ow[0]["title"] as? String) == "가나 모임", "[FIX_W8_1] 열린 창: 찾는 제목만 냄(다른 방·「나 」≠「나」 안 냄)")
        // 10. 막히면 묶음의 나머지는 skipped
        let rs = runBatch([enter, ["id": "t2", "op": "text", "text": "x"]], nil)
        check(rs.map { err($0) } == [SendGuard.needsConfirm, Executor.skipped], "[W8] 막힌 뒤 나머지 skipped (\(rs.map { err($0) }))")
        // 11. 브레인이 메신저로 알고 보낸 동작인데 맨 앞이 다른 앱 → 넣지 않음
        bundle = "com.apple.mail"; b = ex.postedCount
        r = one(["id": "m", "op": "press", "key": "return", "messenger_only": true])
        check(err(r) == SendGuard.notMessenger && ex.postedCount == b, "[W8] messenger_only 인데 맨 앞이 메일 → 넣지 않음")
        // 12. front_title 은 메신저에서만 제목
        check(SendGuard.frontTitle().messenger == false && SendGuard.frontTitle().title == nil, "[W8] front_title: 메신저 아니면 제목 null")
        bundle = SendGuard.kakao
        check(SendGuard.frontTitle().title == "가나 모임", "[W8] front_title: 메신저면 제목")
    }

    /// TASK_curve: 한 번 누른 채 여러 점을 지나가는 끌기(drag path). 직선 drag 의 시험을 path 로 되풀이한다. 이벤트는 넣지 않는다.
    static func curve(_ ex: Executor, _ gx: FrameGeometry, _ runBatch: ([[String: Any]], (() -> Void)?) -> [[String: Any]], setLocked: @escaping (Bool) -> Void) {
        func circle(_ cx: Double, _ cy: Double, _ r: Double, _ n: Int) -> [[Double]] {
            var p = (0..<n).map { i -> [Double] in let a = 2 * Double.pi * Double(i) / Double(n); return [cx + r * cos(a), cy + r * sin(a)] }
            p.append(p[0]); return p
        }
        let ring = circle(500, 340, 120, 16)
        func pd(_ id: String, _ path: Any) -> [String: Any] {
            ["id": id, "op": "drag", "x": 620, "y": 340, "x2": 620, "y2": 340, "path": path]
        }
        let glob = try! Executor.pathPoints(ring, geo: gx)
        let steps = Executor.pathSteps(glob)
        let secs = Executor.pathSeconds(glob)

        // 이벤트 순서: move → down → 중간 점 N개 → up, 시간은 길이에 맞춤
        let t0 = now(), n0 = ex.postedTypes.count
        var r = runBatch([pd("c1", ring)], nil)
        let dt = now() - t0
        var ty = Array(ex.postedTypes.suffix(ex.postedTypes.count - min(n0, ex.postedTypes.count)))
        if ty.count > 400 { ty = [] }
        let want: [CGEventType] = [.mouseMoved, .leftMouseDown] + Array(repeating: .leftMouseDragged, count: steps.count) + [.leftMouseUp]
        check((r.first?["ok"] as? Bool) == true && ty == want, "[curve] 한 획 이벤트 순서 move·down·drag×\(steps.count)·up")
        check(dt >= secs && dt < secs + 0.6, "[curve] 한 획 시간 \(String(format: "%.2f", dt))초 (길이에 맞춘 \(String(format: "%.2f", secs))초)")
        check(steps.count >= 16 && steps.last == glob.last, "[curve] 꼭짓점을 모두 지나고 끝 점에서 끝남 (\(steps.count)점)")
        check(glob.dropFirst().allSatisfy { v in steps.contains(where: { abs($0.x - v.x) < 1e-6 && abs($0.y - v.y) < 1e-6 }) }, "[curve] 꼭짓점 모두 지남")
        let gaps = zip([glob[0]] + steps, steps).map { hypot($1.x - $0.x, $1.y - $0.y) }
        check((gaps.max() ?? 0) < 60, "[curve] 점 사이를 고르게 채움 (가장 큰 간격 \(String(format: "%.1f", gaps.max() ?? 0))pt)")

        // 시간 0.3~2.0초
        let tiny = try! Executor.pathPoints([[10, 10], [12, 11]], geo: gx)
        let zigRaw: [[Double]] = (0..<20).map { (i: Int) -> [Double] in [i % 2 == 0 ? 10.0 : 1000.0, 20.0 + Double(i) * 30.0] }
        let zig = try! Executor.pathPoints(zigRaw, geo: gx)
        let sTiny: Double = Executor.pathSeconds(tiny), sZig: Double = Executor.pathSeconds(zig)
        let clampOK: Bool = sTiny == Executor.pathMinSeconds && sZig == Executor.pathMaxSeconds
        check(clampOK, "[curve] 시간 0.3~2.0초로 묶음 (\(sTiny), \(sZig))")
        let worst: Double = Executor.pathMaxSeconds * 6 + 1
        check(worst < Executor.expireDefault, "[curve] 한 묶음 6획(각 2초)도 만료 15초 안")

        // 틀린 path: 누르기 전에 오류, 이벤트 0
        let bads: [Any] = [[[10.0, 10.0]], Array(repeating: [10.0, 10.0], count: 65), [[10.0, 10.0], [-1.0, 5.0]],
                           [[10.0, 10.0], [Double(gx.frameW), 5.0]], [[10.0, 10.0], [5.0, Double(gx.frameH) + 3]],
                           [[10.0, 10.0], [Double.nan, 5.0]], [[10.0, 10.0], [Double.infinity, 5.0]],
                           [[10, 10], [true, 5]], [[10, 10], ["5", 5]], [[10, 10], [5, 5, 5]], "10,10 20,20"]
        var badOK = true
        for b in bads {
            let before = ex.postedCount
            r = runBatch([pd("cb", b)], nil)
            if (r.first?["error"] as? String) != Executor.badPath || ex.postedCount != before { badOK = false; print("  bad path 통과: \(b) → \(r)") }
        }
        check(badOK, "[curve] 틀린 path(개수·화면 밖·NaN·무한·참거짓·글자) → 누르기 전에 오류, 이벤트 0")
        check((Executor.pathMin, Executor.pathMax) == (2, 64), "[curve] 점 개수 2~64")
        r = runBatch([pd("cn", NSNull())], nil)
        check((r.first?["ok"] as? Bool) == true, "[curve] path null → 직선 drag")

        func lastUpAfter(_ start: Int) -> (Bool, Int) {
            let t = ex.postedTypes; let tail = Array(t.suffix(max(0, t.count - start)))
            return (tail.last == .leftMouseUp, tail.filter { $0 == .leftMouseDown }.count)
        }
        var mark = ex.postedTypes.count
        r = runBatch([pd("c3", ring)]) { Thread.sleep(forTimeInterval: 0.25); ex.cancelAll() }
        var (up, downs) = lastUpAfter(mark)
        check(up && downs == 1 && (r.first?["ok"] as? Bool) != true, "[curve] 한 획 도중 멈춤(Esc 두 번) → leftUp")
        mark = ex.postedTypes.count
        r = runBatch([pd("c4", ring)]) { Thread.sleep(forTimeInterval: 0.25); ex.cancel(task: "t") }
        (up, downs) = lastUpAfter(mark)
        check(up && downs == 1 && (r.first?["ok"] as? Bool) != true, "[curve] 한 획 도중 새 취소(cancel task) → leftUp")
        ex.reviveForTest("t")
        mark = ex.postedTypes.count
        r = runBatch([pd("c5", ring)]) { Thread.sleep(forTimeInterval: 0.25); setLocked(true) }
        (up, downs) = lastUpAfter(mark)
        check(up && downs == 1 && (r.first?["error"] as? String) == Executor.locked, "[curve] 한 획 도중 잠김 → leftUp(잠겨도 leftUp 만은 넣음)")
        setLocked(false)
        mark = ex.postedTypes.count
        ex.dragHook = { i in if i == 5 { throw Executor.ExecError(text: "boom") } }
        r = runBatch([pd("c6", ring), ["id": "c7", "op": "click", "x": 1, "y": 1]], nil)
        ex.dragHook = nil
        (up, downs) = lastUpAfter(mark)
        check(up && downs == 1 && r.map { $0["error"] as? String ?? "ok" } == ["boom", "skipped"], "[curve] 한 획 도중 오류 → leftUp(뒤 click 은 skipped)")

        // 연결 끊김
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent("osdcv-\(getpid())")
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        let sp = dir.appendingPathComponent("a.sock").path
        unlink(sp)
        let ls = socket(AF_UNIX, SOCK_STREAM, 0)
        var addr = sockaddr_un(); addr.sun_family = sa_family_t(AF_UNIX)
        withUnsafeMutableBytes(of: &addr.sun_path) { b in _ = sp.utf8CString.withUnsafeBytes { memcpy(b.baseAddress!, $0.baseAddress!, min(b.count - 1, $0.count)) } }
        let bound = withUnsafePointer(to: &addr) { $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { bind(ls, $0, socklen_t(MemoryLayout<sockaddr_un>.size)) } }
        listen(ls, 1)
        let conn = Connection(path: sp)
        conn.onDisconnect = { ex.cancelAll() }
        conn.start()
        let cfd = accept(ls, nil, nil)
        var hello = [UInt8](repeating: 0, count: 512)
        let hn = cfd >= 0 ? read(cfd, &hello, 512) : 0
        let helloText = hn > 0 ? String(decoding: hello[0..<hn], as: UTF8.self) : ""
        check(helloText.contains("\"path\""), "[curve] hello caps 에 path")
        check(helloText.contains("\"talk_down\""), "[voice] hello caps 에 talk_down")
        check(App.sendsTalkDown(caps: ["talk_down"], connected: true) && !App.sendsTalkDown(caps: [], connected: true)
              && !App.sendsTalkDown(caps: ["talk_down"], connected: false), "[voice] 옛 브레인(caps 없음)·끊김이면 talk_down 을 보내지 않음")
        check(helloText.contains("\"box\""), "[box] hello caps 에 box")
        mark = ex.postedTypes.count
        r = runBatch([pd("c8", ring)]) { Thread.sleep(forTimeInterval: 0.25); close(cfd) }
        conn.close(); close(ls); unlink(sp); try? FileManager.default.removeItem(at: dir)
        (up, downs) = lastUpAfter(mark)
        check(bound == 0 && cfd >= 0 && up && downs == 1, "[curve] 한 획 도중 연결 끊김 → leftUp")
    }

    /// W7: Skydive 근거(docs/evidence_skydive.md)에 맞춘 시험. 이벤트는 넣지 않는다(postEvents=false).
    static func w7(_ ex: Executor, _ gx: FrameGeometry, _ runBatch: ([[String: Any]], (() -> Void)?) -> [[String: Any]], setLocked: @escaping (Bool) -> Void) {
        // 실패 뒤 나머지 skipped (04_menu_b 6.7초)
        let before = ex.postedCount
        var r = runBatch([["id": "f1", "op": "click"], ["id": "f2", "op": "move", "x": 5, "y": 5], ["id": "f3", "op": "press", "key": "a"]], nil)
        let errs = r.map { $0["error"] as? String ?? "ok" }
        check(errs == ["x,y 없음", "skipped", "skipped"] && ex.postedCount == before, "[W7] 실패 뒤 나머지 skipped, 넣은 이벤트 0 (\(errs))")

        // 끌기 이벤트 순서 (03_drag_a: move → down → drag 4번 → up, 0.33초)
        let t0 = now()
        let n0 = ex.postedTypes.count
        r = runBatch([["id": "d1", "op": "drag", "x": 100, "y": 100, "x2": 600, "y2": 400]], nil)
        let dt = now() - t0
        var ty = Array(ex.postedTypes.suffix(ex.postedTypes.count - min(n0, ex.postedTypes.count)))
        if ty.count > 400 { ty = [] }
        let want: [CGEventType] = [.mouseMoved, .leftMouseDown] + Array(repeating: .leftMouseDragged, count: Executor.dragSteps) + [.leftMouseUp]
        check((r.first?["ok"] as? Bool) == true && ty == want, "[W7] 끌기 이벤트 순서 move·down·drag×\(Executor.dragSteps)·up (\(ty.map { $0.rawValue }))")
        check(dt > 0.3 && dt < 0.8, "[W7] 끌기 시간 \(String(format: "%.2f", dt))초 (0.3~0.8)")
        r = runBatch([["id": "d2", "op": "drag", "x": 100, "y": 100]], nil)
        check((r.first?["error"] as? String) == "x2,y2 없음" && ex.postedTypes.last == .leftMouseUp, "[W7] 끌기 끝점 없음 → 누르기 전에 오류")

        func lastUpAfter(_ start: Int) -> (Bool, Int) {
            let t = ex.postedTypes; let tail = Array(t.suffix(max(0, t.count - start)))
            return (tail.last == .leftMouseUp, tail.filter { $0 == .leftMouseDown }.count)
        }
        // 끌기 멈춤·잠금·오류 뒤 leftUp
        var mark = ex.postedTypes.count
        r = runBatch([["id": "d3", "op": "drag", "x": 100, "y": 100, "x2": 600, "y2": 400]]) {
            Thread.sleep(forTimeInterval: 0.12); ex.cancelAll()
        }
        var (up, downs) = lastUpAfter(mark)
        check(up && downs == 1, "[W7] 끌기 멈춤·잠금·오류 뒤 leftUp: Esc 두 번(cancelAll) (\(ex.postedTypes.suffix(3).map { $0.rawValue }))")
        mark = ex.postedTypes.count
        r = runBatch([["id": "d4", "op": "drag", "x": 100, "y": 100, "x2": 600, "y2": 400]]) {
            Thread.sleep(forTimeInterval: 0.12); setLocked(true)
        }
        (up, downs) = lastUpAfter(mark)
        check(up && downs == 1 && (r.first?["error"] as? String) == Executor.locked, "[W7] 끌기 멈춤·잠금·오류 뒤 leftUp: 잠김(잠겨도 leftUp 만은 넣음) (\(r.first?["error"] ?? "-"))")
        setLocked(false)
        mark = ex.postedTypes.count
        ex.dragHook = { i in if i == 3 { throw Executor.ExecError(text: "boom") } }
        r = runBatch([["id": "d5", "op": "drag", "x": 100, "y": 100, "x2": 600, "y2": 400], ["id": "d6", "op": "click", "x": 1, "y": 1]], nil)
        ex.dragHook = nil
        (up, downs) = lastUpAfter(mark)
        check(up && downs == 1 && r.map { $0["error"] as? String ?? "ok" } == ["boom", "skipped"], "[W7] 끌기 멈춤·잠금·오류 뒤 leftUp: 오류(뒤 click 은 skipped)")

        // 연결 끊김: 임시 소켓의 가짜 브레인이 끌기 도중 끊는다 → onDisconnect → cancelAll → leftUp
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent("osdw7-\(getpid())")
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        let sp = dir.appendingPathComponent("a.sock").path
        unlink(sp)
        let ls = socket(AF_UNIX, SOCK_STREAM, 0)
        var addr = sockaddr_un(); addr.sun_family = sa_family_t(AF_UNIX)
        withUnsafeMutableBytes(of: &addr.sun_path) { b in _ = sp.utf8CString.withUnsafeBytes { memcpy(b.baseAddress!, $0.baseAddress!, min(b.count - 1, $0.count)) } }
        let bound = withUnsafePointer(to: &addr) { $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { bind(ls, $0, socklen_t(MemoryLayout<sockaddr_un>.size)) } }
        listen(ls, 1)
        let conn = Connection(path: sp)
        conn.onDisconnect = { ex.cancelAll() }
        conn.start()
        let cfd = accept(ls, nil, nil)
        mark = ex.postedTypes.count
        r = runBatch([["id": "d7", "op": "drag", "x": 100, "y": 100, "x2": 600, "y2": 400]]) {
            Thread.sleep(forTimeInterval: 0.12); close(cfd)
        }
        conn.close(); close(ls); unlink(sp); try? FileManager.default.removeItem(at: dir)
        (up, downs) = lastUpAfter(mark)
        check(bound == 0 && cfd >= 0 && up && downs == 1, "[W7] 연결 끊김 → 멈춤, leftUp (bind \(bound), fd \(cfd))")

        // 이름표 모양 고르기
        check(InkStyle.resolve("391", nil) == .hand && InkStyle.resolve("17 x 23 = 391", nil) == .hand, "[W7] 이름표 모양 고르기: 숫자·짧은 영문 한 줄 → hand")
        check(InkStyle.resolve("안녕", nil) == .label && InkStyle.resolve("a\nb", nil) == .label, "[W7] 이름표 모양 고르기: 한글·두 줄 → label")
        check(InkStyle.resolve("append extend insert remove pop", nil) == .label, "[W7] 이름표 모양 고르기: 긴 영문 → label")
        check(InkStyle.resolve("안녕", "hand") == .hand && InkStyle.resolve("1", "label") == .label && InkStyle.resolve("1", "x") == .hand, "[W7] 이름표 모양 고르기: style 을 주면 따른다")
        check(InkStyle.lines("첫째\n\n 둘째 \n셋째") == ["첫째", "둘째", "셋째"], "[W7] 이름표 줄 나누기")
        let one = LabelCard.size("가나다"), blk = LabelCard.blockSize(["가나다", "가나다라마바사"])
        check(one.height > 20 && blk.height == one.height * 2 + LabelCard.gap && blk.width > one.width, "[W7] 이름표 줄 나누기: 덩어리 크기")
        check(LabelCard.size(String(repeating: "가", count: 200)).width <= LabelCard.maxWidth + 1, "[W7] 이름표 한 줄 폭 상한 \(LabelCard.maxWidth)")

        // 이름표 자리
        let scr = CGRect(x: 0, y: 0, width: 1512, height: 982)
        let win = CGRect(x: 100, y: 60, width: 900, height: 600)
        let b3 = LabelCard.blockSize(["스카이다이빙은 높은 곳에서 뛰어내리는 스포츠", "둘째 줄", "셋째 줄"])
        let o = LabelLayout.place(block: b3, anchor: CGPoint(x: 500, y: 300), screen: scr, window: win)
        check(!CGRect(origin: o, size: b3).intersects(win), "[W7] 이름표 자리: 창 밖 (\(o))")
        check(scr.contains(CGRect(origin: o, size: b3)), "[W7] 이름표 자리: 화면 안")
        let full = CGRect(x: 0, y: 25, width: 1512, height: 957)   // 창이 화면을 다 덮으면 화면 안에서 덜 가리는 곳
        let o2 = LabelLayout.place(block: b3, anchor: CGPoint(x: 1500, y: 970), screen: scr, window: full)
        check(scr.contains(CGRect(origin: o2, size: b3)), "[W7] 이름표 자리: 화면 안(꽉 찬 창, 화면 구석 점) (\(o2))")
        let o3 = LabelLayout.place(block: b3, anchor: CGPoint(x: 200, y: 200), screen: scr, window: nil)
        check(abs(o3.x - 200) < 1 && abs(o3.y - 200) < 1, "[W7] 이름표 자리: 창이 없으면 준 점")

        // 새 작업이 오면 이름표 지움 (04_menu_b 첫 ink 무렵 앞 답이 사라짐)
        let ink = InkOverlay(); ink.disabled = true
        ink.noteTask("t1"); ink.show("가\n나", at: .zero)
        check(ink.visibleText == "가\n나" && ink.visibleStyle == .label, "[W7] 새 작업이 오면 이름표 지움: 보임")
        ink.noteTask("t1")
        check(ink.visibleText != nil, "[W7] 새 작업이 오면 이름표 지움: 같은 작업 묶음이면 남김")
        ink.noteTask("t2")
        check(ink.visibleText == nil, "[W7] 새 작업이 오면 이름표 지움: 다음 작업 첫 묶음에 지움")
        check(ink.maxHold >= 230, "[W7] 상한 \(Int(ink.maxHold))초 ≥ Skydive 관측 230초")
    }

    /// TASK_ui: 상자 모양·닫기·클릭 통과·ui_scale·show_in_recording. 창을 화면에 띄우지 않는다.
    static func ui() {
        _ = NSApplication.shared
        let saved = Config.shared
        defer { Config.shared = saved }
        Config.shared.ui_scale = 1.0; Config.shared.show_in_recording = false
        func ev(_ marked: Bool) -> NSEvent? {
            let e = CGEvent(mouseEventSource: nil, mouseType: .leftMouseDown, mouseCursorPosition: .zero, mouseButton: .left)!
            if marked { e.setIntegerValueField(.eventSourceUserData, value: HEJO) }
            else { e.setIntegerValueField(.eventSourceUnixProcessID, value: 1) }   // 사람 클릭 흉내: 이 앱이 아닌 프로세스에서 온 이벤트
            return NSEvent(cgEvent: e)
        }
        let user = ev(false), app = ev(true)

        // 글자 크기와 ui_scale
        check(LabelCard.fontSize == 20 && HUDView.textFont.pointSize == 17 && Look.font(18).pointSize == 18, "[UI] 기본 글자: 이름표 20 · 상태 띠 17 · 결과 창 18")
        check(Look.clampScale(0.5) == 0.8 && Look.clampScale(2.0) == 1.6 && Look.clampScale(1.25) == 1.25 && Look.clampScale(.nan) == 1, "[UI] ui_scale 0.8~1.6 으로 자름")
        check(Config.decode(["ui_scale": 1.3, "show_in_recording": true]).ui_scale == 1.3 && Config.decode(["ui_scale": 1]).ui_scale == 1.0
              && Config.decode([:]).ui_scale == 1.0 && Config.decode(["show_in_recording": true]).show_in_recording && !Config.decode([:]).show_in_recording,
              "[UI] 설정 ui_scale·show_in_recording 읽기(없으면 1.0·꺼짐)")
        let w1 = LabelCard.size("가나다라 마바사").width
        Config.shared.ui_scale = 1.5
        check(LabelCard.fontSize == 30 && HUDView.textFont.pointSize == 25.5 && Look.font(18).pointSize == 27 && LabelCard.size("가나다라 마바사").width > w1 * 1.4,
              "[UI] ui_scale 1.5 → 이름표 30 · 상태 띠 25.5 · 결과 창 27, 카드도 커짐")
        Config.shared.ui_scale = 0.8
        check(LabelCard.closeSize >= 24, "[UI] 가장 작게(0.8)도 닫기 X 지름 \(LabelCard.closeSize) ≥ 24")
        Config.shared.ui_scale = 1.0

        // 긴 줄: 두 줄까지 접고, 넘치면 둘째 줄 말줄임. 글은 카드 안에 든다.
        let long = "이번 주 토요일 오전 열 시에 동네 도서관 세미나실에서 독서 모임이 열리고 끝나면 근처 빵집에 들릅니다 그리고 다음 달 모임 장소도 정합니다"
        let ls = LabelCard.lines(long, first: true, close: true)
        check(ls.count == 2 && ls.allSatisfy { LabelCard.width($0) <= LabelCard.textWidth(close: true) + 0.5 }, "[UI] 긴 줄은 두 줄로 접고 폭 안에 든다 (\(ls.count)줄)")
        let cut = LabelCard.lines(String(repeating: long + " ", count: 3))
        let lastRange = CTLineGetStringRange(cut.last!)
        check(cut.count == 2 && lastRange.length < (String(repeating: long + " ", count: 3) as NSString).length, "[UI] 아주 긴 줄은 둘째 줄 끝을 말줄임")
        let csz = LabelCard.size("짧은 답", first: true, close: true), cr = LabelCard.closeRect(card: csz)
        check(cr.minX >= LabelCard.padX + LabelCard.width(LabelCard.lines("짧은 답", first: true, close: true)[0]) && CGRect(origin: .zero, size: csz).contains(cr),
              "[UI] 닫기 X 는 첫 카드 안 오른쪽, 글과 겹치지 않음")
        let twelve = (1...12).map { "\($0)번째 줄: 지어낸 예시 답입니다" }
        let fold = LabelCard.cards(twelve.map { $0 + " 조금 더 길게 써서 접히는지 봅니다 조금 더 길게 써서 접히는지 봅니다" }, maxHeight: 900)
        check(!fold.wrap && LabelCard.blockSize(twelve, maxHeight: 900).height <= 900, "[UI] 12줄이 화면보다 길면 접지 않고 한 줄씩")

        // 상자들: 작업 중 클릭 통과, 끝나면 눌림
        let ink = InkOverlay(); ink.disabled = true
        let rw = ResultWindow(); rw.headless = true
        let hud = StatusHUD(); hud.disabled = true
        let bx = Boxes(ink: ink, result: rw, hud: hud)
        var lastPost = 0.0
        ink.lastPost = { lastPost }; hud.lastPost = { lastPost }
        bx.setWorking(true)
        check(ink.clickThrough && rw.clickThrough && hud.clickThrough, "[UI] 작업 중: 이름표·결과 창·상태 띠 모두 클릭 통과")
        ink.show("가\n나", at: .zero)
        check(!ink.userClick(user) && ink.visibleText != nil, "[UI] 작업 중 이름표를 눌러도 닫히지 않음")
        bx.setWorking(false)
        check(!ink.clickThrough && !rw.clickThrough && !hud.clickThrough, "[UI] 작업이 끝나면 상자가 눌림")

        // 닫기 ① X ② 아무 데나 누르기
        check(!ink.userClick(app) && ink.visibleText != nil, "[UI] 앱이 만든 클릭(표식)으로는 이름표가 닫히지 않음")
        lastPost = now() - 0.1
        check(!ink.userClick(user) && ink.visibleText != nil, "[UI] 앱 입력 0.3초 안의 클릭으로는 닫히지 않음")
        lastPost = 0
        check(ink.userClick(user) && ink.visibleText == nil, "[UI] 닫기 ②: 이름표 아무 데나 누르면 닫힘")
        let x = TapView(.close, frame: NSRect(x: 0, y: 0, width: 28, height: 28)); var xd = 0
        x.action = { xd += 1 }
        x.press(app); x.active = false; x.press(user); x.active = true
        check(xd == 0 && x.ignored == 2, "[UI] X: 앱이 만든 클릭·작업 중 누름은 무시")
        x.press(user)
        check(xd == 1, "[UI] 닫기 ①: X 를 사람이 누르면 닫힘")
        let rv = ResultView(frame: NSRect(x: 0, y: 0, width: 560, height: 400)); var rclosed = false
        rv.close.action = { rclosed = true }
        rv.close.press(user)
        check(rclosed && rv.close.frame.width >= 24 && rv.bounds.contains(rv.close.frame), "[UI] 결과 창 X: 24pt 이상, 창 안, 누르면 닫힘")
        hud.show("끝났어요.", kind: .done, for: 8)
        check(hud.visible && hud.timed && !hud.userClick(app) && hud.visible, "[UI] 짧은 알림: 앱이 만든 클릭으로는 안 닫힘")
        check(hud.userClick(user) && !hud.visible, "[UI] 짧은 알림: 사람이 누르면 바로 닫힘")

        // 닫기 ③ Esc 한 번(끝난 뒤) / 일하는 중 두 번은 멈춤 — 두 뜻이 섞이지 않는다
        let kw = KeyWatcher(); var stops = 0, dis = 0
        kw.onStop = { stops += 1 }; kw.canDismiss = { bx.canDismiss }; kw.onDismiss = { dis += 1; bx.dismissAll() }
        func esc(_ marked: Bool) -> CGEvent {
            let e = CGEvent(keyboardEventSource: nil, virtualKey: 53, keyDown: true)!
            if marked { e.setIntegerValueField(.eventSourceUserData, value: HEJO) }
            return e
        }
        ink.show("답", at: .zero); rw.show("긴 답", ok: true)
        kw.handle(type: .keyDown, event: esc(true), at: 1000.0)
        check(dis == 0 && ink.visibleText != nil && rw.isOpen, "[UI] 앱이 만든 Esc 로는 상자가 닫히지 않음")
        kw.handle(type: .keyDown, event: esc(false), at: 1001.0)
        check(dis == 1 && stops == 0 && ink.visibleText == nil && !rw.isOpen, "[UI] 닫기 ③: 끝난 뒤 Esc 한 번 → 이름표·결과 창 닫힘, 멈춤 아님")
        ink.show("답", at: .zero)
        kw.handle(type: .keyDown, event: esc(false), at: 1010.0); kw.handle(type: .keyDown, event: esc(false), at: 1010.15)
        check(dis == 2 && stops == 0, "[UI] 끝난 뒤 Esc 두 번: 첫 번은 닫기, 둘째는 멈춤으로 세지 않음")
        ink.show("답", at: .zero); bx.setWorking(true)
        kw.handle(type: .keyDown, event: esc(false), at: 1020.0)
        check(dis == 2 && stops == 0 && ink.visibleText != nil, "[UI] 일하는 중 Esc 한 번 → 아무것도 안 함(상자 남음)")
        kw.handle(type: .keyDown, event: esc(false), at: 1020.2)
        check(dis == 2 && stops == 1, "[UI] 일하는 중 Esc 두 번 → 멈춤(상자 닫기 아님)")

        // 닫기 ④ 새 작업 첫 묶음 전에 앞 답 상자를 닫는다
        bx.setWorking(false)
        ink.noteTask("u1"); ink.show("이전 답", at: .zero); rw.show("이전 긴 답", ok: true)
        bx.beginBatch(task: "u1")
        check(ink.visibleText != nil && rw.isOpen && bx.working && ink.clickThrough, "[UI] 같은 작업의 다음 묶음: 답 남김, 클릭 통과")
        bx.beginBatch(task: "u2")
        check(ink.visibleText == nil && !rw.isOpen && ink.clickThrough && rw.clickThrough, "[UI] 닫기 ④: 새 작업 첫 묶음 → 이름표·결과 창 닫힘, 클릭 통과")

        // FIX_ui_1: 브레인이 끊기거나 새로 붙으면 일하는 중을 풀어 상자가 다시 닫힌다
        bx.setWorking(false); bx.brainState = "idle"; bx.refresh()
        hud.show("생각 중…", kind: .thinking); bx.brainState = "thinking"; bx.refresh()
        ink.show("답", at: .zero)
        check(bx.working && !bx.canDismiss && ink.clickThrough, "[UI-FIX1] 브레인이 생각 중이면 일하는 중(상자 클릭 통과)")
        bx.brainReset("끊김")
        check(!bx.working && bx.brainState == "idle" && !ink.clickThrough && bx.canDismiss && !hud.visible, "[UI-FIX1] 끊기면 idle 로 되돌림, 「생각 중」 지움, 상자가 다시 눌리고 Esc 로 닫힘")
        check(ink.userClick(user) && ink.visibleText == nil, "[UI-FIX1] 끊긴 뒤 이름표를 누르면 닫힘")
        hud.show("끝났어요.", kind: .done, for: 8); bx.brainState = "acting"; bx.brainReset("새로 붙음")
        check(!bx.working && hud.visible && hud.timed, "[UI-FIX1] 새로 붙어도 idle, 시간 정한 끝 알림은 남김")
        hud.hide()
        bx.sentAudio(connected: false)
        check(!bx.working && hud.visible && hud.timed && hud.lastShown?.kind == .fail && hud.lastShown?.text == "브레인에 연결되지 않음",
              "[UI-FIX1] 안 붙은 채 말함 → 일하는 중 아님, 「브레인에 연결되지 않음」 실패 8초")
        bx.sentAudio(connected: true)
        check(bx.working && bx.brainState == "thinking" && hud.lastShown?.kind == .thinking, "[UI-FIX1] 붙은 채 말함 → 생각 중")
        bx.localBusy = { true }; bx.brainReset("끊김")
        check(bx.working, "[UI-FIX1] 끊겨도 실행 줄이 돌면 아직 일하는 중")
        bx.localBusy = { false }; bx.refresh(); hud.hide()
        check(HUDView.hintFont.pointSize >= 14 && Look.font(14.5).pointSize >= 14, "[UI-FIX1] 작은 글자(안내·받는 곳·보낼 글) 14pt 이상")

        // 확인 창: 받는 곳·보낼 글 나누기, 단추 글, 안전장치 그대로
        let sendText = "[보내기] 받는 곳: 지어낸 모임방\n보낼 글: 토요일 열 시에 만나요\n둘째 줄\n보낼까요?"
        let pr = ConfirmText.parse(sendText)
        check(pr.tag == "보내기" && pr.to == "지어낸 모임방" && pr.body == "토요일 열 시에 만나요\n둘째 줄" && pr.question == "보낼까요?", "[UI] 확인 창: 받는 곳과 보낼 글을 나눔")
        let gp = ConfirmText.parse("[삭제] 휴지통 비우기 — 실행할까요?")
        check(gp.tag == "삭제" && gp.main == "휴지통 비우기" && gp.question == "실행할까요?" && gp.to == nil, "[UI] 확인 창: 보내기 아닌 확인")
        check(ConfirmText.allowTitle(pr) == "보내기" && ConfirmText.allowTitle(gp) == "허용" && ConfirmText.denyTitle == "하지 않기", "[UI] 확인 창 단추: 보내기/허용 · 하지 않기")
        let cv = ConfirmView(text: sendText)
        let cp = ConfirmPanel(); cp.headless = true
        var answers: [Bool] = []; cp.reply = { _, a in answers.append(a) }
        cp.show(id: "cx", text: sendText, wait: 5); cp.wire(cv)
        let btns = [cv.allow, cv.deny, cv.xButton]
        check(btns.allSatisfy { $0.keyEquivalent == "" && !$0.acceptsFirstResponder && !$0.performKeyEquivalent(with: NSEvent()) },
              "[UI] 확인 창 단추 셋: 키 동등물 없음, 첫 응답자 거부, 키로 못 누름")
        check(cv.xButton.action == cv.deny.action && cv.allow.action != cv.deny.action && cv.xButton.frame.width >= 24, "[UI] 확인 창 X = 「하지 않기」, 24pt 이상")
        cv.xButton.performClick(nil)
        check(answers == [false] && !cp.isOpen, "[UI] 확인 창 X → 거부로 답하고 닫힘")
        let cpost = CGEvent(mouseEventSource: nil, mouseType: .leftMouseDown, mouseCursorPosition: .zero, mouseButton: .left)!
        check(GuardedButton.isFromApp(app, lastPost: 0) && GuardedButton.isFromApp(NSEvent(cgEvent: cpost), lastPost: now() - 0.1) && GuardedButton.isFromApp(nil, lastPost: 0),
              "[UI] GuardedButton 규칙 그대로(표식·0.3초·출처 모름 막음)")

        // 상태 띠
        check(HUDKind.from(state: "listening") == .listening && HUDKind.from(state: "acting") == .acting && HUDKind.from(state: "thinking") == .thinking,
              "[UI] 상태 띠: 브레인 상태 → 종류")
        check(HUDKind.allCases.filter(\.working) == [.listening, .thinking, .acting], "[UI] 상태 띠: 「esc 두 번 멈춤」은 일하는 중에만")
        let hs = HUDView.size(text: String(repeating: "아주 긴 지시문 ", count: 40), kind: .acting)
        check(hs.width <= HUDView.maxText + Look.s(200) && hs.height == HUDView.height, "[UI] 상태 띠: 긴 지시문은 폭 상한에서 말줄임 (\(Int(hs.width)))")

        // 키 초점·화면 녹화·모델 화면
        let bp = BoxPanel.make(NSRect(x: 0, y: 0, width: 10, height: 10))
        check(!bp.canBecomeKey && !bp.canBecomeMain && bp.styleMask.contains(.nonactivatingPanel), "[UI] 상자 창은 키 초점을 갖지 않음(nonactivating)")
        check(bp.sharingType == .none && Look.sharing(false) == .none, "[UI] show_in_recording 꺼짐: 상자는 화면 녹화에서 빠짐")
        Config.shared.show_in_recording = true
        let bp2 = BoxPanel.make(NSRect(x: 0, y: 0, width: 10, height: 10))
        check(bp2.sharingType == .readOnly && Look.sharing == .readOnly, "[UI] show_in_recording 켜짐: 상자 창이 화면 녹화에 찍힘(.readOnly)")
        let me = ProcessInfo.processInfo.processIdentifier
        check(Capture.selfOnly([pid_t(1), me, pid_t(3)], pid: { $0 }) == [me], "[UI] show_in_recording 켜도 모델 화면은 이 앱을 뺌(Capture.selfOnly 는 설정을 보지 않음)")
        Config.shared.show_in_recording = false
        check(Capture.selfOnly([pid_t(1), me], pid: { $0 }) == [me], "[UI] 꺼도 같음")
    }
}

extension SelfTest {
    static func deleteSettingTests() {
        func roundTrip(_ obj: [String: Any]) -> [String: Any] {
            let data = try! JSONSerialization.data(withJSONObject: obj)
            return try! JSONSerialization.jsonObject(with: data) as! [String: Any]
        }
        check(Config().confirm_delete && Config.decode([:]).confirm_delete, "삭제 확인 기본값 켬")
        let invalid: [Any] = [0, 1, "false", NSNull(), [false], ["value": false]]
        check(invalid.allSatisfy { Config.decode(roundTrip(["confirm_delete": $0])).confirm_delete },
              "삭제 확인에 불리언이 아닌 값은 무시")
        var obj: [String: Any] = ["mystery": 7, "mode": "local"]
        for enabled in [false, true] {
            obj = roundTrip(Config.merged(obj, ["confirm_delete": enabled]))
            let config = Config.decode(obj)
            check(config.confirm_delete == enabled && (obj["mystery"] as? Int) == 7 && config.mode == "local",
                  "삭제 확인 \(enabled) 저장·다시 읽기와 다른 키 보존")
            let data = try! JSONSerialization.data(withJSONObject: config.settingsMessage, options: .sortedKeys)
            check(String(decoding: data, as: UTF8.self) == "{\"confirm_delete\":\(enabled),\"type\":\"settings\"}",
                  "삭제 확인 \(enabled) settings 메시지")
        }
    }

    /// 임시 폴더에 두 판의 설정을 만들어 이어받기를 확인한다.
    static func renameTests() {
        let env = LaunchEnvironment.resolve(["OPENSKYDIVE_SOCK": "old", "HEJO_SOCK": "new",
                                             "OPENSKYDIVE_CODEX": "old", "HEJO_CODEX": "",
                                             "OPENSKYDIVE_SUPPORT_DIR": "custom", "OSD_TEST": "1"])
        check(env["HEJO_SOCK"] == "new" && env["HEJO_CODEX"] == "" && env["HEJO_SUPPORT_DIR"] == "custom" &&
              env["HEJO_TEST"] == nil && env["OSD_TEST"] == "1", "[이름] 새 환경 변수 우선, 없는 키만 이어받음")
        let fm = FileManager.default
        let root = fm.temporaryDirectory.appendingPathComponent("hejo-\(UUID().uuidString)")
        let old = root.appendingPathComponent("openskydive")
        let source = old.appendingPathComponent("config.json")
        let original = Data(#"{"mode":"local","confirm_delete":false,"extra":9}"#.utf8)
        func config(_ dir: String, _ id: String = "local.hejo.mac", override: String? = nil) -> URL {
            let base = root.appendingPathComponent(dir)
            return Paths.prepareSupport(in: base, bundleID: id, override: override).appendingPathComponent("config.json")
        }
        do {
            try fm.createDirectory(at: old, withIntermediateDirectories: true)
            defer { try? fm.removeItem(at: root) }
            try original.write(to: source)
            for other in ["brain.json", "agent.sock", "audio", "app.log", "token", "runs", "signing.keychain-db"] {
                try Data("ignored".utf8).write(to: old.appendingPathComponent(other))
            }
            let test = config("", "local.hejo.setuptest")
            check(test.deletingLastPathComponent().lastPathComponent == "hejo-setuptest" && !fm.fileExists(atPath: test.path),
                  "[이름] 시험 앱은 설정을 이어받지 않음")
            let custom = config("", override: root.appendingPathComponent(env["HEJO_SUPPORT_DIR"]!).path)
            check(!fm.fileExists(atPath: custom.path) && !fm.fileExists(atPath: config("", override: "").path),
                  "[이름] 설정 경로 지정 시 이어받지 않음")
            let dest = config("")
            let files = try fm.contentsOfDirectory(atPath: dest.deletingLastPathComponent().path)
            check(files == ["config.json"] && (try? Data(contentsOf: dest)) == original && (try? Data(contentsOf: source)) == original &&
                  !Config.load(from: dest).confirm_delete, "[이름] 설정 하나만 원문 그대로 복사, 옛 파일 보존")
            let current = Data(#"{"mode":"chatgpt"}"#.utf8)
            try current.write(to: dest)
            check((try? Data(contentsOf: config(""))) == current, "[이름] 이미 있는 설정을 덮어쓰지 않음")
            for (index, broken) in ["{", "[]"].enumerated() {
                let folder = "broken-\(index)"
                let bad = root.appendingPathComponent(folder).appendingPathComponent("openskydive")
                try fm.createDirectory(at: bad, withIntermediateDirectories: true)
                try Data(broken.utf8).write(to: bad.appendingPathComponent("config.json"))
                let path = config(folder)
                check(!fm.fileExists(atPath: path.path) && Config.load(from: path).mode == nil && Config.load(from: path).confirm_delete,
                      "[이름] 깨진 설정은 복사하지 않고 기본값으로 시작 (\(index))")
            }
        } catch { check(false, "[이름] 임시 설정 시험 실패: \(error)") }
    }

    /// 0.2.0 셋업·두 모드. 창·권한 창을 띄우지 않고, 설정 파일을 쓰지 않는다.
    static func setupTests() {
        func permissionCheck(_ ok: Bool, _ name: String) { check(ok, "[권한] " + name) }
        let screen = CGRect(x: 0, y: 0, width: 1470, height: 956)
        let centered = CGRect(origin: CGPoint(x: 395, y: 218), size: SetupLook.size)
        func layout(_ cg: CGRect, _ screens: [CGRect] = [], setup: CGRect? = nil) -> SettingsWindow.Placement {
            SettingsWindow.place(settings: cg, setup: setup ?? centered,
                                 screens: screens.isEmpty ? [screen] : screens, primaryHeight: screen.height)
        }
        let right = CGRect(x: 728, y: 80, width: 715, height: 620)
        let below = layout(right)
        let win = CGRect(x: right.minX, y: screen.height - right.maxY, width: right.width, height: right.height)
        permissionCheck(below.arrow == .up && below.frame.maxY == win.minY - 8 &&
                        below.frame.midX == win.midX + 215 / 2 && screen.contains(below.frame), "1470×956 목록 아래 중앙")
        permissionCheck(below.setup.map { screen.contains($0) && !$0.intersects(win) && !$0.intersects(below.frame) } == true,
                        "셋업을 왼쪽 빈자리로 옮겨 세 창이 겹치지 않음")
        let stable = CGRect(origin: CGPoint(x: 20, y: 300), size: SetupLook.size)
        permissionCheck(layout(right, setup: stable).setup == stable, "빈자리에 있는 셋업은 움직이지 않음")
        let narrow = layout(CGRect(x: 380, y: 90, width: 715, height: 620))
        permissionCheck(narrow.setup == nil && screen.contains(narrow.frame), "비킬 자리가 없으면 셋업만 뒤로")
        let side = layout(CGRect(x: 0, y: 96, width: 715, height: 860))
        permissionCheck(side.arrow == .left && side.frame.minX >= 715 && screen.contains(side.frame), "왼쪽 아래 끝 → 오른쪽 도우미")
        let edge = layout(CGRect(x: 755, y: 96, width: 715, height: 860))
        permissionCheck(edge.arrow == .right && edge.frame.maxX <= 755 && screen.contains(edge.frame), "오른쪽 아래 끝 → 왼쪽 도우미")
        permissionCheck(side.setup.map { $0.minX >= 715 && $0.minY > side.frame.maxY } == true &&
                        edge.setup.map { $0.maxX <= 755 && $0.minY > edge.frame.maxY } == true, "세로로 긴 설정 창 양쪽 끝에서 셋업과 도우미를 위아래로 배치")
        let full = layout(screen)
        permissionCheck(full.frame.maxX <= 215 && full.arrow == .right && screen.contains(full.frame) && full.setup == nil,
                        "전체 화면 → 왼쪽 탐색 영역만 사용")
        let second = CGRect(x: -1600, y: 156, width: 1600, height: 1000)
        let dual = layout(CGRect(x: -1400, y: -165, width: 710, height: 600), [screen, second])
        permissionCheck(second.contains(dual.frame) && dual.frame.maxY == 956 - 435 - 8 && dual.setup == centered,
                        "왼쪽 위 보조 모니터의 음수 원점 변환, 주 화면 셋업 유지")
        let split = layout(CGRect(x: -640, y: 50, width: 735, height: 540), [screen, second])
        permissionCheck(second.contains(split.frame), "두 화면에 걸치면 더 넓게 보이는 쪽으로")
        let other = layout(screen, [screen, second])
        permissionCheck(other.setup.map(second.contains) == true, "주 화면이 차면 셋업은 빈 모니터로")
        let visible = CGRect(x: 0, y: 64, width: 1470, height: 860)
        var valid = true
        for x in stride(from: -80, through: 880, by: 40) {
            for y in stride(from: 20, through: 380, by: 40) {
                let cg = CGRect(x: x, y: y, width: 715, height: 640)
                let settings = CGRect(x: cg.minX, y: screen.height - cg.maxY, width: cg.width, height: cg.height)
                let pl = layout(cg, [visible])
                valid = valid && visible.contains(pl.frame) && !settings.intersects(pl.frame)
                if let setup = pl.setup {
                    valid = valid && visible.contains(setup) && !setup.intersects(settings) && !setup.intersects(pl.frame)
                }
            }
        }
        permissionCheck(valid, "메뉴 막대·Dock 제외, 위치 250곳에서 설정·도우미·셋업 겹침 없음")
        let list: [[String: Any]] = [[kCGWindowOwnerPID as String: 42, kCGWindowLayer as String: 0,
                                      kCGWindowBounds as String: ["X": 10, "Y": 20, "Width": 700, "Height": 500]],
                                     [kCGWindowOwnerPID as String: 42, kCGWindowLayer as String: 25,
                                      kCGWindowBounds as String: ["X": 0, "Y": 0, "Width": 900, "Height": 900]],
                                     [kCGWindowOwnerPID as String: 7, kCGWindowLayer as String: 0,
                                      kCGWindowBounds as String: ["X": 0, "Y": 0, "Width": 999, "Height": 999]]]
        check(SettingsWindow.pick(list, pid: 42) == CGRect(x: 10, y: 20, width: 700, height: 500), "설정 창 찾기: 그 PID·보통 층 창만")

        var spaces = list
        spaces.append([kCGWindowOwnerPID as String: 42, kCGWindowLayer as String: 0,
                       kCGWindowIsOnscreen as String: true, kCGWindowBounds as String: ["X": 2, "Y": 5, "Width": 600, "Height": 400]])
        permissionCheck(SettingsWindow.pick(spaces, pid: 42)?.minX == 2, "다른 Space보다 현재 보이는 설정 창 우선")

        let required: Set<SetupPerm.ID> = [.screen, .accessibility, .input]
        func start(_ c: Config, _ granted: Set<SetupPerm.ID> = []) -> SetupStep {
            SetupStep.start(config: c, needsMove: false, granted: granted)
        }
        let order: [SetupStep] = [.move, .perms, .mode, .model, .voice, .tryit, .done]
        permissionCheck(SetupStep.allCases == order && order.dropLast().map(\.next) == Array(order.dropFirst()) &&
                        SetupPages.steps == Array(order.dropFirst().dropLast()), "순서와 쪽 표시 점")
        let fresh = Config.decode(["talk_key": "right_command", "setup_done": false])
        permissionCheck(start(Config()) == .perms && fresh.mode == nil && start(fresh, required) == .perms, "새 설치 → 모드 없이 권한부터")
        permissionCheck(SetupStep.start(config: fresh, needsMove: true, granted: []) == .move, "DMG → 옮기기 먼저")
        permissionCheck(SetupStep.afterPermissions(config: fresh) == .mode, "새 설치 권한 확인 뒤 모드 선택")
        let legacy: [String: Any] = ["talk_key": "right_command", "ui_scale": 1.2, "custom": 97]
        let old = Config.decode(legacy)
        permissionCheck(old.mode == "chatgpt" && old.setup_done && start(old, required) == .perms && start(old) == .perms,
                        "0.1.1 설정 → ChatGPT 유지, 권한 유무와 관계없이 한 번 표시")
        let saved = Config.merged(legacy, SetupStep.seenPermissions(old))
        let upgraded = Config.decode(saved)
        permissionCheck(saved["custom"] as? Int == 97 && upgraded.setup_ui == 2 && upgraded.mode == "chatgpt" &&
                        upgraded.setup_done && SetupStep.seenPermissions(upgraded).isEmpty, "판 2 저장, 기존 키 보존, 중복 기록 없음")
        permissionCheck(SetupStep.afterPermissions(config: upgraded) == .done && start(upgraded, required) == .done,
                        "기존 사용자는 권한 확인 뒤 종료, 마이크 없어도 두 번째 실행 건너뜀")
        for missing in SetupPerm.ID.allCases where required.contains(missing) {
            permissionCheck(start(upgraded, required.subtracting([missing]).union([.mic])) == .perms,
                            "\(missing.rawValue) 한 개만 철회해도 완료자에게 표시")
        }
        let combinations = (0..<16).map { mask in
            Set(SetupPerm.ID.allCases.enumerated().compactMap { i, id in mask & (1 << i) == 0 ? nil : id })
        }
        permissionCheck(combinations.allSatisfy { permissions in
            let complete = required.isSubset(of: permissions)
            return start(upgraded, permissions) == (complete ? .done : .perms) &&
                   start(old, permissions) == .perms && start(fresh, permissions) == .perms &&
                   (SetupPerm.current(granted: permissions, skipMic: true) == nil) == complete
        }, "네 권한의 16가지 조합에서 새 설치·옛 판·재실행과 마이크 건너뛰기 판정")
        let older = Config.decode(["mode": "local", "setup_done": true, "setup_ui": 1])
        permissionCheck(start(older, required) == .perms && SetupStep.afterPermissions(config: older) == .done, "이전 안내 판도 다시 한 번")
        let newer = Config.decode(["mode": "local", "setup_done": true, "setup_ui": 3])
        permissionCheck(start(newer, required) == .done && SetupStep.seenPermissions(newer).isEmpty, "미래 판 값 유지")
        let resume = Config.decode(["mode": "local", "setup_done": false, "setup_ui": 2, "setup_step": "voice"])
        permissionCheck(start(resume, required) == .voice && start(resume) == .perms &&
                        SetupStep.afterPermissions(config: resume) == .voice, "중간에 권한이 빠지면 확인 후 원래 단계 복귀")
        let waiting = Config.decode(Config.merged(["setup_done": false], SetupStep.seenPermissions(fresh)))
        permissionCheck(start(waiting, required) == .perms && !waiting.setup_done && waiting.mode == nil, "권한 적용 재시작, 새 설치 상태 유지")
        let mode = Config.decode(["setup_ui": 2, "setup_done": false, "setup_step": "mode"])
        permissionCheck(start(mode, required) == .mode, "권한 뒤 모드에서 닫으면 모드부터 재개")
        permissionCheck(SetupPerm.current(granted: [.screen, .input], skipMic: false) == .accessibility &&
                        SetupPerm.current(granted: [.screen, .accessibility], skipMic: false) == .input, "받은 권한 자동 건너뛰기")
        permissionCheck(SetupPerm.current(granted: required, skipMic: false) == .mic &&
                        SetupPerm.current(granted: required, skipMic: true) == nil && !SetupPerm.get(.mic).draggable, "마이크 단추와 건너뛰기")
        permissionCheck(LaunchOptions.usageExit(["--help"]) == 0 && LaunchOptions.usageExit(["--unknown"]) == 2 &&
                        LaunchOptions.usageExit(["--selftest", "--unknown"]) == 2, "도움말·모르는 옵션은 앱을 시작하기 전에 종료")
        permissionCheck(LaunchOptions.usageExit(["--setup-board"]) == 2 && LaunchOptions.usageExit(["--box-png", "in", "out"]) == 2,
                        "인자 부족 시 사용법 출력")
        permissionCheck(LaunchOptions.usageExit(["-NSDocumentRevisionsDebugMode", "YES", "-psn_0_1", "-AppleLanguages", "(ko)"]) == nil &&
                        LaunchOptions.usageExit([]) == nil && LaunchOptions.usageExit(["--setup-board", "out.png"]) == nil, "macOS 인자와 정상 옵션 통과")
        check(Config.decode(["mode": "openai"]).mode == nil || Config.decode(["mode": "openai"]).mode == "chatgpt", "모르는 모드 이름은 받지 않음")

        // 앱 자리
        check(AppPlace.needsMove("/private/var/folders/x/AppTranslocation/ABC/d/hejo.app"), "격리 복사(translocation) → 옮기기")
        check(AppPlace.needsMove("/Volumes/hejo/hejo.app"), "DMG 안 → 옮기기")
        check(AppPlace.needsMove("/Users/u/Downloads/hejo.app", home: "/Users/u"), "내려받기 폴더 → 옮기기")
        check(!AppPlace.needsMove("/Applications/hejo.app", home: "/Users/u"), "Applications → 그대로")
        check(!AppPlace.needsMove("/Users/u/Applications/hejo.app", home: "/Users/u"), "~/Applications → 그대로")

        // Codex 로그인 판정(끝값·글만 본다)
        check(CodexCheck.parse(code: 0, output: "Logged in using ChatGPT\n") == .loggedIn, "codex login status: 로그인됨")
        check(CodexCheck.parse(code: 1, output: "Not logged in\n") == .loggedOut, "codex login status: 안 됨")
        check(CodexCheck.candidates(home: "/h", env: [:]).allSatisfy { !$0.contains(".codex/auth") }, "codex 후보에 토큰 파일 없음")

        // 브레인 켜는 명령: 로컬 모드는 Codex 를 넣지 않는다
        let res = URL(fileURLWithPath: "/A/hejo.app/Contents/Resources"), py = res.appendingPathComponent("python/bin/python3")
        var lc = Config.decode(["mode": "local", "setup_done": true, "local_where": "server", "local_server": "http://10.0.0.5:8080/v1"])
        var pl = Brain.plan(config: lc, resources: res, python: py, socket: "/s.sock", codex: "/x/codex", voice: .murdicEngine)
        check(pl.env["HEJO_CODEX"] == nil && pl.env["HEJO_MODE"] == "local" && pl.args.contains("openai"), "로컬 모드: codex 경로 없음·MODE=local·backend openai")
        check(pl.env["HEJO_BASE_URL"] == "http://10.0.0.5:8080/v1" && pl.env["HEJO_ALLOW_REMOTE"] == "1", "로컬 모드·서버: 사용자가 넣은 주소만")
        lc.local_where = "this_mac"
        pl = Brain.plan(config: lc, resources: res, python: py, socket: "/s.sock", codex: nil, voice: .none)
        check(pl.env["HEJO_ALLOW_REMOTE"] == nil && pl.args.contains("--no-voice"), "로컬·이 맥: 바깥 주소 허락 없음, 모델 없으면 --no-voice")
        let cc = Config.decode(["mode": "chatgpt", "setup_done": true, "voice": "murdic"])
        pl = Brain.plan(config: cc, resources: res, python: py, socket: "/s.sock", codex: "/x/codex", voice: .murdicModel)
        check(pl.env["HEJO_CODEX"] == "/x/codex" && pl.args.contains("app-server") && !pl.args.contains("--no-voice"), "ChatGPT 모드: app-server·codex 경로")
        check(pl.env.values.allSatisfy { !$0.contains("/opt/homebrew") } && pl.env["PYTHONNOUSERSITE"] == "1", "브레인 환경: 번들 밖 파이썬 경로 없음")
        pl = Brain.plan(config: Config.decode(["mode": "chatgpt", "setup_done": true]), resources: res, python: py, socket: "/s", codex: nil, voice: .own)
        check(pl.env["OSD_MURDIC_CONFIG"] != nil, "받아 둔 모델 → dictate --config-dir 를 앱 폴더로")

        // models.json
        if let cat = ModelCatalog.shared, let v = cat.voice {
            check(v.totalBytes == 2_569_746_291 && v.license == "Apache-2.0" && v.revision.hasPrefix("fe198f2"), "models.json 받아쓰기 모델 크기·라이선스·revision")
            check(v.files.allSatisfy { $0.sha256?.count == 64 && $0.url.contains(v.revision) }, "models.json 파일마다 sha256·고정 revision 주소")
            check(cat.local_models.allSatisfy { !$0.measured || $0.status != "placeholder" }, "models.json: 재지 않은 자리는 measured=false")
        } else { check(false, "models.json 읽기") }
        check(!SetupPages.localSkill.contains("추천"), "로컬 잘하는 정도에 「추천」 없음")

        check(!Brain.someoneListening("/nonexistent/osd.sock"), "소켓 없음 → 듣는 브레인 없음")
        // 중복 실행 (같이 들으면 두 번 한다)
        let procs: [OtherInstance.Proc] = [
            .init(pid: 10, bundleID: "local.hejo.mac", exe: "hejo", name: "hejo"),
            .init(pid: 11, bundleID: "local.hejo.setuptest", exe: "hejo", name: "hejo-setuptest"),
            .init(pid: 12, bundleID: nil, exe: "hejo", name: "hejo"),            // 저장소에서 바로 켠 실행 파일
            .init(pid: 15, bundleID: "local.openskydive.mac", exe: nil, name: "old"),
            .init(pid: 16, bundleID: "local.openskydive.setuptest", exe: nil, name: "test"),
            .init(pid: 17, bundleID: nil, exe: "openskydive", name: "old"),
            .init(pid: 13, bundleID: "com.apple.Safari", exe: "Safari", name: "Safari"),
            .init(pid: 14, bundleID: "local.murmur.dictate", exe: "murdic", name: "murdic")]
        let others = OtherInstance.others(procs, selfPID: 10)
        check(others.map(\.pid) == [11, 12, 15, 16, 17], "[이름] 시험판과 실행 파일도 찾고 자신은 제외")
        check(others.filter(\.legacy).map(\.pid) == [15, 16, 17], "[이름] 옛 앱의 두 번들 ID와 실행 파일 구별")
        check(OtherInstance.others(procs, selfPID: 99).count == 6, "[이름] 두 판의 앱을 모두 찾음")
        check(OtherInstance.others(Array(procs.suffix(2)), selfPID: 10).isEmpty, "[이름] 다른 앱(Safari·murdic)은 제외")
        // 내려받기 sha256
        let tmp = FileManager.default.temporaryDirectory.appendingPathComponent("osd-sha-\(getpid())")
        try? Data("abc".utf8).write(to: tmp)
        check(Downloader.sha256(tmp) == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad", "sha256 계산")
        try? FileManager.default.removeItem(at: tmp)
    }
}
