import AppKit
import ApplicationServices
import Carbon.HIToolbox
import CoreGraphics

/// 브레인이 보낸 동작을 순서대로 CGEvent 로 실행한다. 멈춤은 세대 번호로 즉시 끊는다.
final class Executor {
    var send: (([String: Any]) -> Void)?
    var geometry: () -> FrameGeometry? = { nil }
    var requestFrame: ((_ reason: String, _ done: @escaping (Bool) -> Void) -> Void)?
    var showInk: ((_ text: String, _ at: CGPoint, _ style: String?) -> Void)?
    /// 테두리 덧그림(메인 스레드에서 부른다). fresh: 앞 상자를 지우고 그린다.
    var showBox: ((_ spec: BoxSpec, _ fresh: Bool) -> Void)?
    /// 화면 내용을 바꿀 수 있는 동작을 시작하기 전에 상자를 지운다(상자가 엉뚱한 곳을 가리키지 않게).
    var clearBoxes: ((_ why: String) -> Void)?
    /// 지금 키 입력이 들어갈 곳(맨 앞 앱·창). 시험에서 갈아 끼운다.
    var keyTarget: () -> KeyTarget? = { KeyTarget.current() }
    var onStateChange: ((Bool) -> Void)?
    /// 실제로 이벤트를 넣는다. 시험에서는 끈다.
    var postEvents = true

    private let q = DispatchQueue(label: "osd.exec")
    private let lock = NSLock()
    private var gen = 0
    private var pending = 0
    private let source = CGEventSource(stateID: .hidSystemState)
    var confirmOpen: () -> Bool = { false }

    var generation: Int { lock.lock(); defer { lock.unlock() }; return gen }
    var busy: Bool { lock.lock(); defer { lock.unlock() }; return pending > 0 }

    /// 실행 줄을 비운다. 돌고 있는 동작은 다음 확인 지점(키 하나, 5ms)에서 멈춘다.
    func cancelAll() {
        lock.lock(); gen += 1; lock.unlock()
    }

    private var pendingTasks: [String: Int] = [:]
    private var deadTasks: [String] = []
    /// 브레인의 cancel·finish: 그 작업(nil 이면 모두)의 줄을 비우고 도는 동작을 멈춘다(끌기 중이면 leftUp).
    /// 그 작업으로 나중에 오는 묶음도 실행하지 않는다(FIX_W7_1).
    func cancel(task: String?) {
        lock.lock()
        let hit = task == nil || (pendingTasks[task!] ?? 0) > 0
        if hit { gen += 1 }
        if let t = task, !t.isEmpty, !deadTasks.contains(t) { deadTasks.append(t); if deadTasks.count > 64 { deadTasks.removeFirst() } }
        lock.unlock()
    }
    /// 시험용: cancel(task:) 로 죽인 작업 이름을 다시 쓸 수 있게 한다.
    func reviveForTest(_ t: String) { lock.lock(); deadTasks.removeAll { $0 == t }; lock.unlock() }
    private func isDead(_ t: String) -> Bool { lock.lock(); defer { lock.unlock() }; return deadTasks.contains(t) }

    /// 묶음을 받은 뒤 이 시간이 지난 동작은 스스로 버리고 expired 로 돌려보낸다(브레인 result_wait 20초보다 짧게).
    /// 브레인이 죽거나 취소가 오지 않아도, 확인 창을 나중에 눌러 옛 동작이 실행되는 일이 없다.
    static let expireDefault = 15.0
    static let expired = "expired"
    static let cancelled = "cancelled"

    /// geo: 이 묶음의 좌표를 바꿀 기준(모델이 본 프레임의 geometry). 묶음을 받을 때 정해 두고, 도중에 다른 모니터 프레임이 나가도 바꾸지 않는다.
    func enqueue(taskID: String, batch: Any?, items: [[String: Any]], geo: Result<FrameGeometry, ExecError>? = nil, expire: Double? = nil) {
        let g = generation
        let deadline = now() + max(0, expire ?? Self.expireDefault)
        let dead = isDead(taskID)
        let batchGeo = geo ?? (geometry().map { .success($0) } ?? .failure(ExecError(text: "프레임 없음: 좌표를 바꿀 수 없다")))
        lock.lock(); pending += 1; pendingTasks[taskID, default: 0] += 1; lock.unlock()
        onStateChange?(true)
        q.async {
            defer {
                self.lock.lock(); self.pending -= 1; let idle = self.pending == 0
                self.pendingTasks[taskID, default: 1] -= 1; if self.pendingTasks[taskID] == 0 { self.pendingTasks[taskID] = nil }
                self.lock.unlock()
                if idle { self.onStateChange?(false) }
            }
            self.keyMark = nil           // 묶음마다 새로 잰다
            var blocked: String? = nil   // screen locked · secure field: 남은 묶음을 넣지 않는다
            var failed = false           // 하나가 실패하면 남은 동작은 하지 않고 skipped 로 돌려보낸다(Skydive 04_menu_b)
            if dead { blocked = Self.cancelled }   // 취소된 작업의 묶음: 하나도 넣지 않는다
            // 사람이 수정키를 누르고 있으면 떨어질 때까지(상한 modifierWait) 기다린다. 그래도 눌려 있으면 하나도 넣지 않는다.
            if blocked == nil && items.contains(where: { Self.inputOps.contains($0["op"] as? String ?? "") }),
               let held = self.waitModifiersUp(gen: g) {
                log("수정키가 눌린 채라 묶음을 실행하지 않음: \(held)")
                blocked = Self.modifiersHeld + ": " + held
            }
            for (i, item) in items.enumerated() {
                if self.generation != g { return }   // 멈춤 뒤 남은 동작은 결과도 보내지 않고 버린다
                if self.isDead(taskID) && blocked == nil { blocked = Self.cancelled }
                let id: Any = item["id"] ?? i
                let t0 = now()
                if blocked == nil && t0 > deadline { blocked = Self.expired }
                var err: String? = blocked ?? (failed ? Self.skipped : nil)
                var info: [String: Any] = [:]
                if err == nil {
                    do { info = try self.run(item, gen: g, geo: batchGeo, deadline: deadline) } catch let e as ExecError { err = e.text; info = e.info } catch { err = "\(error)" }
                    if err == Self.locked || err == Self.secure || err == Self.expired { blocked = err }
                    else if err != nil { failed = true }
                }
                if self.generation != g && err == nil { err = "stopped" }
                var r: [String: Any] = ["type": "result", "task_id": taskID, "id": id, "ok": err == nil,
                                        "t_start": t0, "t_end": now()]
                r["error"] = err ?? NSNull()
                for (k, v) in info { r[k] = v }   // send_to·send 같은 덧붙임(SendGuard)
                if let b = batch { r["batch"] = b }
                self.send?(r)
                if self.generation != g { return }
            }
        }
    }

    struct ExecError: Error { let text: String; var info: [String: Any] = [:] }
    /// 이벤트를 넣는 동작(수정키 확인을 한다). box·ink·inspect·stop 은 넣지 않는다.
    static let inputOps: Set<String> = ["click", "move", "drag", "scroll", "text", "press", "hotkey", "open_app"]
    static let modifiersHeld = "modifier keys held"
    static var modifierWait = 1.5
    /// 지금 눌린 수정키(하드웨어 상태). 시험에서 갈아 끼운다.
    var heldModifiers: () -> CGEventFlags = {
        CGEventSource.flagsState(.hidSystemState).intersection([.maskCommand, .maskControl, .maskAlternate, .maskShift])
    }
    static func modifierNames(_ f: CGEventFlags) -> String {
        [(CGEventFlags.maskCommand, "command"), (.maskControl, "control"), (.maskAlternate, "option"), (.maskShift, "shift")]
            .filter { f.contains($0.0) }.map { $0.1 }.joined(separator: "+")
    }
    /// 다 떨어지면 nil, 상한까지 눌려 있으면 그 이름. 멈춤·잠김이면 바로 nil(다음 확인 지점이 처리한다).
    private func waitModifiersUp(gen g: Int) -> String? {
        let end = now() + Self.modifierWait
        while true {
            let f = heldModifiers()
            if f.isEmpty { return nil }
            if now() >= end { return Self.modifierNames(f) }
            if generation != g { return nil }
            Thread.sleep(forTimeInterval: 0.02)
        }
    }
    static let locked = "screen locked"
    static let secure = "secure field"
    static let appNotFound = "app not found"
    static let skipped = "skipped"
    static var windowCheckEvery = 0.15
    /// 끌기: 걸리는 시간과 중간 점 수(Skydive 03_drag_a: 0.33초, leftDrag 4번).
    static let dragSeconds = 0.3
    static let dragSteps = 6
    /// 메뉴 막대 클릭: 옮긴 뒤 머무는 시간, 누르고 있는 시간.
    static let menubarDwell = 0.12
    static let menubarPress = 0.08
    /// path 끌기(한 획): 점 개수, 전체 시간(길이에 맞춤), 빠르기(포인트/초), 중간 점 간격 상한(초).
    static let pathMin = 2, pathMax = 64
    static let pathMinSeconds = 0.3, pathMaxSeconds = 2.0
    static let pathSpeed = 800.0
    static let pathTick = 1.0 / 60
    static let badPath = "path 틀림"
    /// 시험용: 끌기 중간 점마다 부른다(오류 길 흉내).
    var dragHook: ((Int) throws -> Void)?
    /// 시험용: 넣은(또는 넣었을) 이벤트 종류, 최근 400개.
    private var _postedTypes: [CGEventType] = []
    var postedTypes: [CGEventType] { lock.lock(); defer { lock.unlock() }; return _postedTypes }
    /// 시험용: 마지막 굴리기(포인터 자리와 나눈 값), 마지막으로 연(DRYRUN 은 찾은) 앱.
    private(set) var lastScroll: (CGPoint, [Int32])?
    private(set) var lastOpenApp: String?
    /// 넣은(또는 DRYRUN 에서 넣었을) 이벤트 수. 시험용.
    private var _posted = 0
    /// 넣은 맨 Return·Enter(shift·option 없이) 누름 수. 시험용.
    private var _bareReturns = 0
    var bareReturns: Int { lock.lock(); defer { lock.unlock() }; return _bareReturns }
    var postedCount: Int { lock.lock(); defer { lock.unlock() }; return _posted }

    /// 이벤트 하나를 넣기 직전마다 부른다.
    private func ensureUnlocked() throws { if Guard.isLocked() { throw ExecError(text: Self.locked) } }

    private var keyGap: Double { Double(Config.shared.key_interval_ms) / 1000 }

    /// 멈춤을 5ms 마다 보면서 잔다.
    private func nap(_ s: Double, gen g: Int) throws {
        let end = now() + s
        while now() < end {
            if generation != g { throw ExecError(text: "stopped") }
            if lockedSeen || Guard.isLocked() { lockedSeen = false; throw ExecError(text: Self.locked) }
            Thread.sleep(forTimeInterval: min(0.005, max(0, end - now())))
        }
    }

    /// 확인 창이 닫힐 때까지 기다리되, 묶음의 만료 시각을 넘기면 그만두고 expired 로 끝낸다(끝없이 기다리지 않는다).
    private func waitConfirmClosed(gen g: Int, deadline: Double) throws {
        while confirmOpen() {
            if now() > deadline { throw ExecError(text: Self.expired) }
            try nap(0.05, gen: g)
        }
    }

    private func point(_ item: [String: Any], _ geo: Result<FrameGeometry, ExecError>) throws -> CGPoint {
        guard let x = (item["x"] as? NSNumber)?.doubleValue, let y = (item["y"] as? NSNumber)?.doubleValue else {
            throw ExecError(text: "x,y 없음")
        }
        return try geo.get().toGlobal(x: x, y: y)
    }

    /// 메신저 보내기 관문(SendGuard). 제목을 읽고 곧바로 넣도록, 이벤트를 넣기 바로 앞에서 부른다(사이에 기다림 없음).
    /// 막으면 send needs confirm + send_to(읽은 제목, 못 읽으면 null). 허락된 보내기면 결과에 send:true 를 붙인다.
    private func sendGuard(_ item: [String: Any], point: CGPoint? = nil) throws -> [String: Any] {
        if (item["messenger_only"] as? Bool) == true && !SendGuard.isMessenger(SendGuard.frontBundle()) {
            log("보내기 관문: 맨 앞 앱이 메신저가 아님(브레인은 메신저로 알고 보냄)")
            throw ExecError(text: SendGuard.notMessenger)
        }
        switch SendGuard.decide(item, point: point) {
        case .pass: return [:]
        case .noInput:
            log("보내기 관문: 글 칸에 초점 없음 또는 빈 칸")
            throw ExecError(text: SendGuard.inputNotFocused)
        case .sendAllowed(let pre):
            log("보내기 관문: 일치 (글 칸 \(pre?.count ?? -1)자)")
            return ["send": true, "_pre": pre ?? NSNull()]
        case .block(let t):
            log("보내기 관문: " + (t == nil ? "못 읽음" : (item["send_ok"] == nil ? "허락 없음" : "불일치")))
            throw ExecError(text: SendGuard.needsConfirm, info: ["send_to": t ?? NSNull()])
        }
    }

    let nameRetry = NameRetry()
    /// 누르기 직전 이름 확인(TASK_namecheck). expect_name 이 없거나 왼쪽 단추가 아니면 nil(보지 않음).
    /// 같음 → "same", 못 읽음 → "unknown"(전처럼 누른다), 다시 고른 같은 자리·이름 → "repeat".
    /// 분명히 다름 → 누르지 않고 name_mismatch(found_name 은 그 자리에서 읽은 첫 이름, 80자까지).
    private func nameCheck(_ item: [String: Any], at p: CGPoint, button: String) throws -> String? {
        guard button == "left", let want = item["expect_name"] as? String, !NameCheck.norm(want).isEmpty else { return nil }
        let names = NameCheck.namesAt(p)
        switch NameCheck.anySame(want, names) {
        case true?: return "same"
        case nil: return "unknown"
        case false?:
            if nameRetry.allowRepeat(p, want, now: now()) { log("이름 확인: 같은 자리를 다시 골라 누름"); return "repeat" }
            nameRetry.blocked(p, want, now: now())
            log("이름 확인: 다름, 누르지 않음")   // 이름은 로그에 쓰지 않는다(웹 글일 수 있다)
            throw ExecError(text: NameCheck.mismatch, info: ["found_name": NameCheck.clip(names.first ?? ""),
                                                             "expect_name": NameCheck.clip(want)])
        }
    }

    /// 이름 관문(TASK_namelessguard). 브레인이 guard_names 를 붙인 왼쪽 누르기만 본다(옛 브레인은 붙이지 않는다).
    /// 허락 표시(guard_ok)가 있으면 보지 않는다. 다만 다시 고른 자리(repeat)는 실제 이름이 모델이 말한 것과 다르니 그래도 본다.
    /// 이미 읽은 이름(read)은 다시 읽지 않는다. 못 읽으면 전처럼 누르고 true(name_unread)를 돌려준다. 이름은 로그에 쓰지 않는다.
    /// 보는 것은 누를 요소 하나의 (이름, 종류)다(NameCheck.target: 단추·링크·그 밖, FIX_namelessguard_1).
    private func guardNames(_ item: [String: Any], at p: CGPoint, button: String, check nc: String?) throws -> Bool {
        guard button == "left", item["guard_names"] as? Bool == true else { return false }
        if item["guard_ok"] as? Bool == true && nc != "repeat" { return false }
        if item["guard_strict"] as? Bool == true {
            // 의심 표시(FIX_namelessguard_2): 판정 없이 누르지 않고 읽은 이름·종류를 돌려준다. 못 읽음은 빈 글·unread.
            let (sn, sr) = NameCheck.guardAt(p)
            let none = (sn ?? "").trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
            log("이름 관문: 의심 표시, 누르지 않고 브레인에 물음")
            throw ExecError(text: NameGuard.needsConfirm, info: ["found_name": none ? "" : NameCheck.clip(sn ?? ""), "found_role": none ? "unread" : (sr ?? "other")])
        }
        guard NameGuard.count > 0 else { return false }
        let (name, role) = NameCheck.guardAt(p)
        guard let name, !name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { return true }
        let account = (item["guard_account"] as? String).map {
            NameGuard.norm(name).range(of: $0, options: .regularExpression) != nil
        } ?? false
        guard account || NameGuard.hit(name, role: role) else { return false }
        log("이름 관문: 묻는 낱말에 걸림, 누르지 않음 (\(role ?? "other"))")
        throw ExecError(text: NameGuard.needsConfirm, info: ["found_name": NameCheck.clip(name), "found_role": role ?? "other"])
    }

    /// 허락된 보내기 직후 최대 sentWait 초 동안 글 칸을 본다. sent: true(비었음)·false(넣기 전 글 그대로)·null(모름).
    static var sentWait = 1.5
    private func afterSend(_ info: [String: Any], gen g: Int) throws -> [String: Any] {
        guard (info["send"] as? Bool) == true else { return info }
        var out = info
        let pre = info["_pre"] as? String
        out["_pre"] = nil
        var v: Bool? = nil
        let end = now() + Self.sentWait
        repeat {
            v = SendGuard.sentVerdict(pre: pre, now: SendGuard.focusedValue())
            if v == true { break }
            if now() >= end { break }
            try nap(0.1, gen: g)
        } while true
        log("보내기 확인: " + (v == true ? "비움" : v == false ? "같음(안 나감)" : "다름 또는 못 읽음"))
        out["sent"] = v.map { $0 as Any } ?? NSNull()
        return out
    }

    @discardableResult
    func run(_ item: [String: Any], gen g: Int, geo: Result<FrameGeometry, ExecError>, deadline: Double = .infinity) throws -> [String: Any] {
        var info: [String: Any] = [:]
        try waitConfirmClosed(gen: g, deadline: deadline)
        if now() > deadline { throw ExecError(text: Self.expired) }
        if generation != g { throw ExecError(text: "stopped") }
        lockedSeen = false
        try ensureUnlocked()
        let op = item["op"] as? String ?? ""
        if Self.clearsBoxes.contains(op) { clearBoxes?("동작 \(op)") }
        if ["click", "drag", "open_app", "scroll"].contains(op) { keyMark = nil }   // 초점을 옮길 수 있는 동작 뒤에는 새로 잰다
        // 키를 넣는 동작은 초점 칸이 암호 칸이면 넣지 않는다.
        if ["text", "press", "hotkey"].contains(op) && Guard.focusedIsSecure() { throw ExecError(text: Self.secure) }
        switch op {
        case "hotkey":
            guard let keys = item["keys"] as? [String], !keys.isEmpty else { throw ExecError(text: "keys 없음") }
            info = try sendGuard(item)
            try checkKeyTarget()
            try hotkey(keys, gen: g)
            keyMark = keyTarget()   // 이 단축키가 옮긴 초점(새 탭 등)은 우리 것이다
            info = try afterSend(info, gen: g)
        case "press":
            guard let k = item["key"] as? String else { throw ExecError(text: "key 없음") }
            info = try sendGuard(item)
            try checkKeyTarget()
            try hotkey([k], gen: g)
            keyMark = keyTarget()
            info = try afterSend(info, gen: g)
        case "text":
            guard let s = item["text"] as? String else { throw ExecError(text: "text 없음") }
            _ = try sendGuard(item)
            if !SendGuard.textAllowed(item) {
                log("보내기 관문: 허락된 받는 곳이 아닌 대화 창에 글 넣기 막음")
                throw ExecError(text: SendGuard.textNeedsTarget)
            }
            try checkKeyTarget()
            try typeText(s, gen: g, messenger: SendGuard.isMessenger(SendGuard.frontBundle()), guardTarget: true)
            // 표시는 글을 치기 시작할 때 그대로 둔다: 다 친 뒤 바로 옮겨도 다음 키(Enter 등)에서 잡는다.
        case "move":
            let p = try point(item, geo)
            post(mouse: .mouseMoved, at: p, button: .left)
            try nap(keyGap, gen: g)
        case "click":
            let p = try point(item, geo)
            let btn = (item["button"] as? String ?? "left").lowercased()
            let count = max(1, (item["count"] as? NSNumber)?.intValue ?? 1)
            info = try sendGuard(item, point: p)   // 보내기 관문이 먼저 돈다
            let nc = try nameCheck(item, at: p, button: btn)
            if let nc { info["name_check"] = nc }
            if try guardNames(item, at: p, button: btn, check: nc) { info["name_unread"] = true }
            try click(at: p, button: btn, count: count, gen: g)
            info = try afterSend(info, gen: g)
        case "drag":
            if let raw = item["path"], !(raw is NSNull) {
                // 한 획: 점이 하나라도 틀리거나 프레임 밖이면 누르기 전에 오류(브레인 검사와 같거나 더 엄하게).
                let pts = try Self.pathPoints(raw, geo: try geo.get())
                try drag(along: pts, gen: g)
                break
            }
            let a = try point(item, geo)
            guard let x2 = (item["x2"] as? NSNumber)?.doubleValue, let y2 = (item["y2"] as? NSNumber)?.doubleValue else {
                throw ExecError(text: "x2,y2 없음")
            }
            let b = try geo.get().toGlobal(x: x2, y: y2)
            try drag(from: a, to: b, gen: g)
        case "scroll":
            let p = try point(item, geo)
            guard let sign = Scroll.sign(item["dir"] as? String ?? "") else { throw ExecError(text: "dir 은 up 또는 down") }
            guard let px = (item["px"] as? NSNumber)?.doubleValue else { throw ExecError(text: "px 없음") }
            let steps = Scroll.steps(px: px, pointsPerPx: try geo.get().pointsPerPx)
            if let want = item["title_is"] as? String {
                // 읽을 방 판정용: 그 자리 메신저 창 제목이 같은지만 돌려준다(제목은 내지 않는다).
                let at = SendGuard.titleAt(p)
                if at.messenger { info["title_match"] = at.title.map { SendGuard.same($0, want) } ?? NSNull() }
            }
            try scroll(at: p, steps: steps.map { $0 * sign }, gen: g)
        case "open_app":
            let name = item["name"] as? String ?? ""
            guard let app = AppFinder.find(name) else { log("앱 못 찾음: \(name)"); throw ExecError(text: Self.appNotFound) }
            log("앱 열기: \(name) → \(app.url.lastPathComponent)")
            lock.lock(); lastOpenApp = app.url.path; lock.unlock()
            try openApp(app, gen: g)
        case "inspect":
            let sem = DispatchSemaphore(value: 0)
            guard let rf = requestFrame else { throw ExecError(text: "화면 잡기 없음") }
            var sent = false
            rf("inspect") { ok in sent = ok; sem.signal() }
            if sem.wait(timeout: .now() + 5) == .timedOut { throw ExecError(text: "프레임 시간 초과") }
            if !sent { throw ExecError(text: "프레임을 보내지 못함(화면 기록 권한?)") }
        case "ink":
            let s = item["text"] as? String ?? ""
            let p = try point(item, geo)
            let style = item["style"] as? String
            if let show = showInk {
                // 이름표가 놓인 자리(ink_placed)가 결과보다 먼저 브레인에 가도록 잠깐(상한 0.5초) 기다린다.
                let sem = DispatchSemaphore(value: 0)
                DispatchQueue.main.async { if !Guard.isLocked() { show(s, p, style) }; sem.signal() }
                _ = sem.wait(timeout: .now() + 0.5)
            }
        case "box":
            // 프레임 픽셀 → 전역 포인트(바깥 여백, 모니터 안으로 자름). 그리는 것만 하고 이벤트는 넣지 않는다.
            func num(_ k: String) -> Double? { (item[k] as? NSNumber).flatMap { CFGetTypeID($0) == CFBooleanGetTypeID() ? nil : $0.doubleValue } }
            guard let x = num("x"), let y = num("y"), let x2 = num("x2"), let y2 = num("y2") else { throw ExecError(text: "x,y,x2,y2 없음") }
            guard let sp = BoxMark.spec(x: x, y: y, x2: x2, y2: y2, geo: try geo.get(), color: item["color"] as? String ?? "red",
                                        text: item["text"] as? String) else { throw ExecError(text: "상자가 화면 밖") }
            let fresh = (item["fresh"] as? Bool) ?? false
            if let show = showBox {
                let sem = DispatchSemaphore(value: 0)
                DispatchQueue.main.async { if !Guard.isLocked() { show(sp, fresh) }; sem.signal() }
                _ = sem.wait(timeout: .now() + 0.5)
            }
            lock.lock(); _lastBox = sp; lock.unlock()
            let r = sp.rect
            info["box"] = [r.minX, r.minY, r.width, r.height].map { (Double($0) * 10).rounded() / 10 }
            if sp.clipped { info["clipped"] = true }
        case "stop":
            break
        default:
            throw ExecError(text: "모르는 op: \(op)")
        }
        return info
    }

    /// 이 동작들은 화면 내용·초점을 바꿀 수 있다. 시작 전에 상자를 지운다. box·ink·move·inspect 는 남긴다.
    static let clearsBoxes: Set<String> = ["click", "drag", "text", "press", "hotkey", "scroll", "open_app"]
    private var _lastBox: BoxSpec?
    /// 시험용: 마지막으로 그린 상자.
    var lastBox: BoxSpec? { lock.lock(); defer { lock.unlock() }; return _lastBox }

    // MARK: 키가 들어갈 곳

    /// 글·키를 넣기 시작할 때의 맨 앞 앱(가능하면 초점 창). 묶음 안에서 click·drag·open_app·scroll 이 오면 비운다.
    private var keyMark: KeyTarget?
    static let frontChanged = "front changed"
    /// 키 입력 사이에 사람이 다른 창으로 옮겼으면 멈춘다(남은 글자가 엉뚱한 창에 들어가지 않게).
    private func checkKeyTarget(typed: Int = 0, of total: Int = 0) throws {
        guard let m = keyMark else { keyMark = keyTarget(); return }
        guard let now = keyTarget() else { return }
        if let why = KeyTarget.changed(m, now) {
            let tail = total > 0 ? ": typed \(typed) of \(total) chars, do not retype them" : ": nothing typed by this action"
            log("키 입력 멈춤: \(why) (\(typed)/\(total)자)")
            throw ExecError(text: Self.frontChanged + tail, info: ["typed": typed])
        }
    }

    // MARK: 이벤트

    private func mark(_ e: CGEvent) -> CGEvent {
        e.setIntegerValueField(.eventSourceUserData, value: HEJO)
        return e
    }

    private var _lastPost = 0.0
    /// 마지막으로 이벤트를 넣은 시각. 확인 창이 앱이 만든 클릭을 가려낼 때 쓴다.
    var lastPostTime: Double { lock.lock(); defer { lock.unlock() }; return _lastPost }

    /// 잠김을 보면 이벤트를 넣지 않고 true 를 남긴다. 다음 확인 지점에서 screen locked 로 끝난다.
    private var lockedSeen = false
    /// force: 잠겨 있어도 넣는다(누른 마우스 단추를 떼는 leftUp 만 쓴다).
    private func post(_ e: CGEvent?, force: Bool = false) {
        guard let e else { return }
        if !force && Guard.isLocked() { lockedSeen = true; return }
        // 마우스·끌기·스크롤에 눌린 수정키(말하기 키 오른쪽 Command 등)가 섞이지 않게 flags 를 비운다(TASK_namecheck)
        if Self.mouseTypes.contains(e.type) { e.flags = [] }
        lock.lock(); _lastPost = now(); _posted += 1
        if Self.mouseTypes.contains(e.type) { _mouseFlags.append(e.flags.rawValue); if _mouseFlags.count > 400 { _mouseFlags.removeFirst() } }
        if e.type == .keyDown, [36, 76].contains(e.getIntegerValueField(.keyboardEventKeycode)),
           e.flags.intersection([.maskShift, .maskAlternate]).isEmpty { _bareReturns += 1 }
        _postedTypes.append(e.type); if _postedTypes.count > 400 { _postedTypes.removeFirst(_postedTypes.count - 400) }
        lock.unlock()
        if postEvents { mark(e).post(tap: .cghidEventTap) }
    }

    static let mouseTypes: Set<CGEventType> = [.mouseMoved, .leftMouseDown, .leftMouseUp, .rightMouseDown, .rightMouseUp,
                                               .otherMouseDown, .otherMouseUp, .leftMouseDragged, .rightMouseDragged,
                                               .otherMouseDragged, .scrollWheel]
    private var _mouseFlags: [UInt64] = []
    /// 시험용: 넣은 마우스·스크롤 이벤트의 flags(최근 400개).
    var mouseFlags: [UInt64] { lock.lock(); defer { lock.unlock() }; return _mouseFlags }

    private func post(mouse type: CGEventType, at p: CGPoint, button: CGMouseButton, clicks: Int = 1) {
        let e = CGEvent(mouseEventSource: source, mouseType: type, mouseCursorPosition: p, mouseButton: button)
        e?.setIntegerValueField(.mouseEventClickState, value: Int64(clicks))
        post(e)
    }

    private func click(at p: CGPoint, button: String, count: Int, gen g: Int) throws {
        let (down, up, b): (CGEventType, CGEventType, CGMouseButton) = {
            switch button {
            case "right": return (.rightMouseDown, .rightMouseUp, .right)
            case "middle": return (.otherMouseDown, .otherMouseUp, .center)
            default: return (.leftMouseDown, .leftMouseUp, .left)
            }
        }()
        // 메뉴 막대: 10ms 누름은 때로 받아들여지지 않았다(FIX_W7_2, 04_menu 같은 클릭 세 번 중 세 번째만 열림).
        // 포인터를 옮긴 뒤 잠깐 머물고 길게 누른다. 다른 클릭은 그대로.
        let bar = Menubar.contains(p)
        post(mouse: .mouseMoved, at: p, button: b)
        try nap(bar ? Self.menubarDwell : 0.02, gen: g)
        for c in 1...count {
            post(mouse: down, at: p, button: b, clicks: c)
            try nap(bar ? Self.menubarPress : 0.01, gen: g)
            post(mouse: up, at: p, button: b, clicks: c)
            if c < count { try nap(0.06, gen: g) }
        }
        try nap(keyGap, gen: g)
    }

    /// 끌기: 시작점으로 옮김 → 누름 → 중간 점 dragSteps 개(dragSeconds 동안) → 끝점에서 뗌.
    /// 멈춤(Esc 두 번)·잠김·연결 끊김(cancelAll)·오류 어느 길로 끝나도 leftUp 을 넣는다.
    private func drag(from a: CGPoint, to b: CGPoint, gen g: Int) throws {
        post(mouse: .mouseMoved, at: a, button: .left)
        try nap(0.05, gen: g)
        var cur = a
        let down = CGEvent(mouseEventSource: source, mouseType: .leftMouseDown, mouseCursorPosition: a, mouseButton: .left)
        down?.setIntegerValueField(.mouseEventClickState, value: 1)
        post(down)
        defer {
            let up = CGEvent(mouseEventSource: source, mouseType: .leftMouseUp, mouseCursorPosition: cur, mouseButton: .left)
            up?.setIntegerValueField(.mouseEventClickState, value: 1)
            post(up, force: true)
        }
        if lockedSeen { lockedSeen = false; throw ExecError(text: Self.locked) }
        let n = Self.dragSteps
        for i in 1...n {
            try nap(Self.dragSeconds / Double(n), gen: g)
            let t = Double(i) / Double(n)
            let e = t * t * (3 - 2 * t)   // 천천히 떼고 천천히 놓는다
            cur = CGPoint(x: a.x + (b.x - a.x) * e, y: a.y + (b.y - a.y) * e)
            post(mouse: .leftMouseDragged, at: cur, button: .left)
            try dragHook?(i)
        }
        try nap(0.03, gen: g)
    }

    /// path [[x,y],…](프레임 픽셀) → 전역 좌표. 개수 2~64, 숫자(유한), 프레임 안(0..w-1, 0..h-1)이 아니면 오류.
    /// toGlobal 처럼 화면 끝으로 당겨 맞추지 않는다: 눌린 채 지나가는 점이 엉뚱한 곳에 가지 않게 한다.
    static func pathPoints(_ raw: Any, geo: FrameGeometry) throws -> [CGPoint] {
        guard let arr = raw as? [Any], (pathMin...pathMax).contains(arr.count) else { throw ExecError(text: badPath) }
        return try arr.map { p in
            guard let xy = p as? [Any], xy.count == 2,
                  let xn = xy[0] as? NSNumber, let yn = xy[1] as? NSNumber,
                  CFGetTypeID(xn) != CFBooleanGetTypeID(), CFGetTypeID(yn) != CFBooleanGetTypeID() else { throw ExecError(text: badPath) }
            let x = xn.doubleValue, y = yn.doubleValue
            guard x.isFinite, y.isFinite, x >= 0, y >= 0, x <= Double(geo.frameW - 1), y <= Double(geo.frameH - 1) else {
                throw ExecError(text: badPath)
            }
            return geo.toGlobal(x: x, y: y)
        }
    }

    /// 한 획의 전체 시간: 길이(포인트)/빠르기, 0.3~2.0초.
    static func pathSeconds(_ pts: [CGPoint]) -> Double {
        let len = zip(pts, pts.dropFirst()).reduce(0.0) { $0 + hypot($1.1.x - $1.0.x, $1.1.y - $1.0.y) }
        return min(pathMaxSeconds, max(pathMinSeconds, len / pathSpeed))
    }

    /// 한 획에서 지나갈 중간 점(첫 점 뺌, 끝 점 포함). 꼭짓점은 모두 지나고, 그 사이는 길이에 비례해 고르게 채운다.
    /// 점 사이 시간은 pathTick(1/60초) 안팎.
    static func pathSteps(_ pts: [CGPoint]) -> [CGPoint] {
        let segs = zip(pts, pts.dropFirst()).map { ($0, $1, hypot($1.x - $0.x, $1.y - $0.y)) }
        let total = segs.reduce(0.0) { $0 + $1.2 }
        let n = max(segs.count, Int((pathSeconds(pts) / pathTick).rounded()))
        var out: [CGPoint] = []
        for (a, b, l) in segs {
            let k = total > 0 ? max(1, Int((Double(n) * l / total).rounded())) : 1
            for j in 1...k {
                let t = Double(j) / Double(k)
                out.append(CGPoint(x: a.x + (b.x - a.x) * t, y: a.y + (b.y - a.y) * t))
            }
        }
        return out
    }

    /// 한 획 끌기: 첫 점으로 옮김 → 누름 → 중간 점(pathSteps)을 고르게 지나감 → 끝 점에서 뗌.
    /// 멈춤(Esc 두 번)·잠김·연결 끊김(cancelAll)·오류·새 취소 어느 길로 끝나도 leftUp 을 넣는다(직선 drag 와 같다).
    private func drag(along pts: [CGPoint], gen g: Int) throws {
        guard let a = pts.first else { throw ExecError(text: Self.badPath) }
        let steps = Self.pathSteps(pts)
        let dt = Self.pathSeconds(pts) / Double(max(1, steps.count))
        post(mouse: .mouseMoved, at: a, button: .left)
        try nap(0.05, gen: g)
        var cur = a
        let down = CGEvent(mouseEventSource: source, mouseType: .leftMouseDown, mouseCursorPosition: a, mouseButton: .left)
        down?.setIntegerValueField(.mouseEventClickState, value: 1)
        post(down)
        defer {
            let up = CGEvent(mouseEventSource: source, mouseType: .leftMouseUp, mouseCursorPosition: cur, mouseButton: .left)
            up?.setIntegerValueField(.mouseEventClickState, value: 1)
            post(up, force: true)
        }
        if lockedSeen { lockedSeen = false; throw ExecError(text: Self.locked) }
        let t0 = now()
        for (i, p) in steps.enumerated() {
            try nap(max(0.001, t0 + dt * Double(i + 1) - now()), gen: g)   // 정한 시각에 맞춰 밀림이 쌓이지 않게
            cur = p
            post(mouse: .leftMouseDragged, at: cur, button: .left)
            try dragHook?(i + 1)
        }
        try nap(0.03, gen: g)
    }

    /// 포인터를 옮긴 뒤 픽셀 단위 스크롤을 나눠 넣는다. 클릭은 하지 않는다.
    private func scroll(at p: CGPoint, steps: [Int32], gen g: Int) throws {
        lock.lock(); lastScroll = (p, steps); lock.unlock()
        post(mouse: .mouseMoved, at: p, button: .left)
        try nap(0.03, gen: g)
        for d in steps {
            let e = CGEvent(scrollWheelEvent2Source: source, units: .pixel, wheelCount: 1, wheel1: d, wheel2: 0, wheel3: 0)
            e?.location = p
            post(e)
            try nap(0.012, gen: g)
        }
        try nap(keyGap, gen: g)
    }

    /// NSWorkspace 로 연다(켜져 있으면 앞으로). 앱 창이 앞에 올 때까지 최대 3초 기다린다.
    private func openApp(_ app: AppFinder.Candidate, gen g: Int) throws {
        guard postEvents else { return }   // 시험 인스턴스는 찾기만 한다
        try ensureUnlocked()
        let cfg = NSWorkspace.OpenConfiguration(); cfg.activates = true
        var openErr: Error?; var done = false
        let dl = NSLock()
        NSWorkspace.shared.openApplication(at: app.url, configuration: cfg) { _, e in dl.lock(); openErr = e; done = true; dl.unlock() }
        let start = now(), end = start + 3
        var newWindow = false
        while now() < end {
            try nap(0.05, gen: g)
            dl.lock(); let d = done, e = openErr; dl.unlock()
            if let e { throw ExecError(text: "앱을 열지 못함: \(e.localizedDescription)") }
            if d && Self.frontHasWindow(bundleID: app.bundleID) { return }
            // Finder 는 늘 떠 있다. 앞으로 가져왔는데 창이 없으면 새 창을 연다(개인 폴더 대신 /Applications).
            if d && !newWindow && app.bundleID == Self.finderID && now() - start > 0.6 {
                newWindow = true
                NSWorkspace.shared.open(URL(fileURLWithPath: "/Applications"))
                log("Finder 창이 없어 새 창을 엶")
            }
        }
        log("앱 창이 3초 안에 앞에 오지 않음: \(app.url.lastPathComponent)")
    }

    static let finderID = "com.apple.finder"

    /// 맨 앞 앱이 그 번들이고 화면에 layer 0 창이 있는가(창 제목은 읽지 않는다).
    static func frontHasWindow(bundleID: String) -> Bool {
        guard let front = NSWorkspace.shared.frontmostApplication, front.bundleIdentifier == bundleID else { return false }
        let list = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]] ?? []
        return list.contains { ($0[kCGWindowOwnerPID as String] as? Int32) == front.processIdentifier && ($0[kCGWindowLayer as String] as? Int) == 0 }
    }

    func hotkey(_ keys: [String], gen g: Int) throws {
        var flags: CGEventFlags = []
        var mods: [(CGKeyCode, CGEventFlags)] = []
        var main: CGKeyCode? = nil
        for k in keys {
            if let f = Keys.modifierFlag(k), let c = Keys.code(k) { flags.insert(f); mods.append((c, f)) }
            else if let c = Keys.code(k) { main = c }
            else { throw ExecError(text: "모르는 키: \(k)") }
        }
        // 수정키를 차례로 누른다. 멈춰도 누른 수정키는 반드시 뗀다.
        var held: CGEventFlags = []
        var pressed: [CGKeyCode] = []
        defer {
            for c in pressed.reversed() {
                let e = CGEvent(keyboardEventSource: source, virtualKey: c, keyDown: false); e?.flags = []; post(e)
                Thread.sleep(forTimeInterval: 0.005)
            }
        }
        for (c, f) in mods {
            held.insert(f)
            let e = CGEvent(keyboardEventSource: source, virtualKey: c, keyDown: true); e?.flags = held; post(e)
            pressed.append(c)
            try nap(keyGap, gen: g)
        }
        if let m = main {
            let d = CGEvent(keyboardEventSource: source, virtualKey: m, keyDown: true); d?.flags = flags; post(d)
            try nap(0.01, gen: g)
            let u = CGEvent(keyboardEventSource: source, virtualKey: m, keyDown: false); u?.flags = flags; post(u)
            try nap(keyGap, gen: g)
        }
    }

    /// 글자를 유니코드 문자열 이벤트로 넣는다. 한글 입력기가 켜져 있으면 잠시 ABC 계열 입력기로 바꿨다가 되돌린다.
    /// messenger: 줄바꿈을 shift+Return 으로 넣는다(맨 Return 은 보내기라 절대 넣지 않는다). 다른 앱은 그대로 Return.
    /// guardTarget: 글자마다 맨 앞 앱을, 0.15초마다 초점 창을 본다. 바뀌면 바로 멈추고 친 글자 수를 돌려준다.
    func typeText(_ s: String, gen g: Int, messenger: Bool = false, guardTarget: Bool = false) throws {
        let saved = postEvents ? InputSource.switchToASCII() : nil
        defer { if let saved { InputSource.restore(saved) } }
        let total = s.count
        var typed = 0, lastWin = now()
        for ch in s {
            if generation != g { throw ExecError(text: "stopped") }
            try ensureUnlocked()
            if guardTarget, let m = keyMark {
                // 앱 번호는 늘 본다(값 하나). 초점 창(AX)은 0.15초마다만 묻는다: 타자를 느리게 하지 않는다.
                let full = now() - lastWin >= Self.windowCheckEvery
                if let cur = full ? keyTarget() : KeyTarget.pidOnly(), let why = KeyTarget.changed(m, cur, windows: full) {
                    log("타자 멈춤: \(why) (\(typed)/\(total)자)")
                    throw ExecError(text: Self.frontChanged + ": typed \(typed) of \(total) chars, do not retype them", info: ["typed": typed])
                }
                if full { lastWin = now() }
            }
            defer { typed += 1 }
            if ch == "\n" || ch == "\r\n" || ch == "\r" || ch == "\u{2028}" || ch == "\u{2029}" {
                try hotkey(messenger ? ["shift", "return"] : ["return"], gen: g); continue
            }
            if ch == "\t" { try hotkey(["tab"], gen: g); continue }
            let u = Array(String(ch).utf16)
            for down in [true, false] {
                let e = CGEvent(keyboardEventSource: source, virtualKey: 0, keyDown: down)
                e?.flags = []
                u.withUnsafeBufferPointer { e?.keyboardSetUnicodeString(stringLength: u.count, unicodeString: $0.baseAddress) }
                post(e)
                if down { Thread.sleep(forTimeInterval: 0.004) }
            }
            try nap(keyGap, gen: g)
        }
    }
}

/// 입력기 바꾸기(메인 스레드에서 한다).
enum InputSource {
    static func switchToASCII() -> TISInputSource? {
        var saved: TISInputSource? = nil
        let work = {
            let cur = TISCopyCurrentKeyboardInputSource().takeRetainedValue()
            let ascii = TISCopyCurrentASCIICapableKeyboardInputSource().takeRetainedValue()
            if !sameID(cur, ascii) {
                saved = cur
                TISSelectInputSource(ascii)
            }
        }
        if Thread.isMainThread { work() } else { DispatchQueue.main.sync(execute: work) }
        if saved != nil { Thread.sleep(forTimeInterval: 0.03) }
        return saved
    }
    static func restore(_ s: TISInputSource) {
        Thread.sleep(forTimeInterval: 0.03)
        let work = { _ = TISSelectInputSource(s) }
        if Thread.isMainThread { work() } else { DispatchQueue.main.sync(execute: work) }
    }
    static func id(_ s: TISInputSource) -> String {
        guard let p = TISGetInputSourceProperty(s, kTISPropertyInputSourceID) else { return "" }
        return Unmanaged<CFString>.fromOpaque(p).takeUnretainedValue() as String
    }
    static func sameID(_ a: TISInputSource, _ b: TISInputSource) -> Bool { id(a) == id(b) }
    static var currentID: String { id(TISCopyCurrentKeyboardInputSource().takeRetainedValue()) }
}

/// 키가 들어갈 곳: 맨 앞 앱 번호 + 그 앱의 초점 창(AX, 손쉬운 사용 권한은 이미 있다).
/// 이 앱(덧그림·알약 창)이 맨 앞이 된 것은 바뀐 것으로 치지 않는다.
struct KeyTarget {
    var pid: pid_t
    var window: AXUIElement?

    static var selfPID: pid_t = ProcessInfo.processInfo.processIdentifier
    /// 시험에서 갈아 끼운다(글자마다 부르는 값싼 판정).
    static var frontPID: () -> pid_t? = { NSWorkspace.shared.frontmostApplication?.processIdentifier }

    static func pidOnly() -> KeyTarget? { frontPID().map { KeyTarget(pid: $0, window: nil) } }

    static func current() -> KeyTarget? {
        guard let p = frontPID() else { return nil }
        let app = AXUIElementCreateApplication(p)
        AXUIElementSetMessagingTimeout(app, 0.05)
        var v: CFTypeRef?
        let ok = AXUIElementCopyAttributeValue(app, kAXFocusedWindowAttribute as CFString, &v) == .success
        return KeyTarget(pid: p, window: ok && v != nil && CFGetTypeID(v!) == AXUIElementGetTypeID() ? (v as! AXUIElement) : nil)
    }

    /// 바뀐 까닭 또는 nil. windows: 초점 창까지 견준다(둘 다 읽었을 때만).
    static func changed(_ a: KeyTarget, _ b: KeyTarget, windows: Bool = true) -> String? {
        if b.pid == selfPID || a.pid == selfPID { return nil }
        if a.pid != b.pid { return "맨 앞 앱 바뀜" }
        if windows, let wa = a.window, let wb = b.window, !CFEqual(wa, wb) { return "초점 창 바뀜" }
        return nil
    }
}
