import AppKit
import ApplicationServices

/// 맨 앞 앱이 브라우저일 때 웹 내용 자리(AXWebArea)·주소·탭을 프레임에 붙인다(TASK_namecheck).
/// 브레인이 caps 에 browser_info 를 알렸을 때만 쓴다(KORMo). 주소·탭 제목은 기록·로그에 남기지 않는다.
///
/// 크롬 계열 접근성 켜기: 앱 요소에 AXRole 을 한 번 묻고(크롬은 이때 기본 모드 kNativeAPIs 를 켠다),
/// AXManualAccessibility=true 를 넣는다(Electron 계열 표시, 모르는 앱은 무시한다).
/// AXEnhancedUserInterface 는 넣지 않는다: 크롬이 화면 낭독기 전체 모드를 켜 메모리를 더 쓰고,
/// 소노마에서는 켜짐·꺼짐이 헛되이 바뀌어 크롬이 2초 늦춰 받는다(chromium 34d5b59, chrome_browser_application_mac.mm).
enum BrowserInfo {
    static let bundles: Set<String> = [
        "com.google.Chrome", "com.google.Chrome.beta", "com.google.Chrome.dev", "com.google.Chrome.canary",
        "com.apple.Safari", "com.apple.SafariTechnologyPreview",
        "com.microsoft.edgemac", "com.microsoft.edgemac.Beta", "com.microsoft.edgemac.Dev", "com.microsoft.edgemac.Canary",
        "com.naver.Whale", "company.thebrowser.Browser",
        "com.brave.Browser", "com.brave.Browser.beta", "com.brave.Browser.nightly"]
    static func isBrowser(_ b: String?) -> Bool { b.map { bundles.contains($0) } ?? false }
    static func isChromium(_ b: String?) -> Bool { isBrowser(b) && !(b ?? "").hasPrefix("com.apple.") }

    /// 접근성 물음 시간 상한. 넘으면 지난 값 중 창 자리가 같은 것만 쓴다.
    static var timeout = 0.08
    /// 웹 내용을 찾을 때 볼 요소 수·깊이 상한.
    static let maxNodes = 600, maxDepth = 14

    /// 한 번 읽은 결과(전역 포인트). rect 는 프레임마다 바꾼다.
    struct Raw: Equatable {
        var web: CGRect?
        var url: String
        var tabs: [(title: String, active: Bool)]
        static func == (a: Raw, b: Raw) -> Bool { a.web == b.web && a.url == b.url && a.tabs.map { $0.title } == b.tabs.map { $0.title } }
    }

    /// 브레인에 보낼 꼴. rect 는 프레임 픽셀 [x,y,w,h](프레임 안으로 자름).
    static func message(_ raw: Raw?, geo: FrameGeometry) -> [String: Any] {
        var m: [String: Any] = ["front": true, "url": raw?.url ?? "",
                                "tabs": (raw?.tabs ?? []).map { ["title": $0.title, "active": $0.active] as [String: Any] }]
        if let r = raw?.web, let fr = frameRect(r, geo: geo) { m["rect"] = fr }
        return m
    }

    static func frameRect(_ r: CGRect, geo: FrameGeometry) -> [Int]? {
        let (x0, y0) = geo.toFrame(CGPoint(x: r.minX, y: r.minY))
        let (x1, y1) = geo.toFrame(CGPoint(x: r.maxX, y: r.maxY))
        let a = max(0, Int(x0.rounded())), b = max(0, Int(y0.rounded()))
        let c = min(geo.frameW, Int(x1.rounded())), d = min(geo.frameH, Int(y1.rounded()))
        guard c - a >= 1, d - b >= 1 else { return nil }
        return [a, b, c - a, d - b]
    }

    // MARK: 접근성 읽기(갈아 끼울 수 있다)

    /// 앱 번호 → 읽은 값. 시험에서 갈아 끼운다(느린 읽기 흉내 등).
    static var read: (pid_t, String?) -> Raw? = { readAX(pid: $0, bundle: $1) }
    /// 맨 앞 앱(번호·번들). 시험에서 갈아 끼운다.
    static var front: () -> (pid: pid_t, bundle: String?)? = {
        NSWorkspace.shared.frontmostApplication.map { ($0.processIdentifier, $0.bundleIdentifier) }
    }
    /// 맨 앞 앱의 가장 위 창 자리(창 목록, 접근성 없이). 지난 값을 쓸지 가를 때 쓴다.
    static var windowRect: (pid_t) -> CGRect? = { pid in
        let list = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]] ?? []
        guard let w = list.first(where: { ($0[kCGWindowOwnerPID as String] as? Int32) == pid && ($0[kCGWindowLayer as String] as? Int) == 0 }),
              let d = w[kCGWindowBounds as String] as? NSDictionary else { return nil }
        return CGRect(dictionaryRepresentation: d as CFDictionary)
    }

    private static var enabled: Set<pid_t> = []
    /// 크롬 계열: 앱마다 한 번. 결과를 기다리지 않는다.
    static func enableChromium(_ app: AXUIElement, pid: pid_t) {
        if enabled.contains(pid) { return }
        enabled.insert(pid)
        var v: CFTypeRef?
        _ = AXUIElementCopyAttributeValue(app, kAXRoleAttribute as CFString, &v)
        _ = AXUIElementSetAttributeValue(app, "AXManualAccessibility" as CFString, kCFBooleanTrue)
    }

    static func readAX(pid: pid_t, bundle: String?) -> Raw? {
        let app = AXUIElementCreateApplication(pid)
        AXUIElementSetMessagingTimeout(app, 0.05)
        if isChromium(bundle) { enableChromium(app, pid: pid) }
        func copy(_ e: AXUIElement, _ a: String) -> CFTypeRef? {
            var v: CFTypeRef?
            return AXUIElementCopyAttributeValue(e, a as CFString, &v) == .success ? v : nil
        }
        func el(_ v: CFTypeRef?) -> AXUIElement? { v.flatMap { CFGetTypeID($0) == AXUIElementGetTypeID() ? ($0 as! AXUIElement) : nil } }
        guard let win = el(copy(app, kAXFocusedWindowAttribute)) ?? el(copy(app, kAXMainWindowAttribute)) else { return nil }
        AXUIElementSetMessagingTimeout(win, 0.05)
        var web: AXUIElement?, tabGroup: AXUIElement?
        var queue: [(AXUIElement, Int)] = [(win, 0)], seen = 0
        while !queue.isEmpty && seen < maxNodes && (web == nil || tabGroup == nil) {
            let (e, d) = queue.removeFirst(); seen += 1
            AXUIElementSetMessagingTimeout(e, 0.05)
            let role = copy(e, kAXRoleAttribute) as? String
            if role == "AXWebArea" { if web == nil { web = e }; continue }   // 웹 안은 내려가지 않는다
            if role == "AXTabGroup" && tabGroup == nil { tabGroup = e }
            if d < maxDepth, let ch = copy(e, kAXChildrenAttribute) as? [AnyObject] {
                for o in ch where CFGetTypeID(o) == AXUIElementGetTypeID() { queue.append((o as! AXUIElement, d + 1)) }
            }
        }
        var raw = Raw(web: nil, url: "", tabs: [])
        if let w = web {
            var pos = CGPoint.zero, size = CGSize.zero
            if let pv = copy(w, kAXPositionAttribute), CFGetTypeID(pv) == AXValueGetTypeID() { AXValueGetValue(pv as! AXValue, .cgPoint, &pos) }
            if let sv = copy(w, kAXSizeAttribute), CFGetTypeID(sv) == AXValueGetTypeID() { AXValueGetValue(sv as! AXValue, .cgSize, &size) }
            if size.width > 0 && size.height > 0 { raw.web = CGRect(origin: pos, size: size) }
            if let u = copy(w, "AXURL") { raw.url = (u as? URL)?.absoluteString ?? (u as? String) ?? "" }
        }
        if let tg = tabGroup, let ch = copy(tg, kAXChildrenAttribute) as? [AnyObject] {
            for o in ch.prefix(60) where CFGetTypeID(o) == AXUIElementGetTypeID() {
                let t = o as! AXUIElement
                AXUIElementSetMessagingTimeout(t, 0.05)
                let r = copy(t, kAXRoleAttribute) as? String
                guard r == "AXRadioButton" || r == "AXTab" else { continue }
                let title = (copy(t, kAXTitleAttribute) as? String) ?? (copy(t, kAXDescriptionAttribute) as? String) ?? ""
                let active = (copy(t, kAXValueAttribute) as? NSNumber)?.boolValue ?? false
                raw.tabs.append((title, active))
            }
        }
        return raw
    }
}

/// 프레임마다 묻는다. 접근성 읽기는 뒤 줄에서 돌리고 timeout 까지만 기다린다.
/// 넘으면 지난 값 중 (앱·창 자리가 같은 것)만 쓴다. 그것도 없으면 rect 없이 front:true 만 보낸다(KORMo 는 누르지 않는다).
final class BrowserProbe {
    private let q = DispatchQueue(label: "osd.browser")
    private let lk = NSLock()
    private var cache: (pid: pid_t, win: CGRect?, raw: Raw)?
    private var running = false
    typealias Raw = BrowserInfo.Raw

    /// 시험·진단용: 마지막 판정(새 값·지난 값·없음).
    private(set) var lastSource = ""

    struct Pending {
        let front: Bool
        let pid: pid_t
        let win: CGRect?
        let t0: Double
        let sem: DispatchSemaphore
        let box: Box
    }
    final class Box { var raw: Raw?; var done = false }

    /// 찍기 시작할 때 부른다(읽기를 뒤에서 시작).
    func begin() -> Pending {
        guard let f = BrowserInfo.front(), BrowserInfo.isBrowser(f.bundle) else {
            return Pending(front: false, pid: 0, win: nil, t0: now(), sem: DispatchSemaphore(value: 0), box: Box())
        }
        let win = BrowserInfo.windowRect(f.pid)
        let sem = DispatchSemaphore(value: 0), box = Box()
        lk.lock(); let busy = running; if !busy { running = true }; lk.unlock()
        if busy {
            sem.signal()   // 앞 읽기가 아직 돈다(크롬이 느림): 기다리지 않고 지난 값을 본다
        } else {
            q.async { [weak self] in
                let r = BrowserInfo.read(f.pid, f.bundle)
                guard let self else { return }
                self.lk.lock()
                box.raw = r; box.done = true; self.running = false
                if let r { self.cache = (f.pid, BrowserInfo.windowRect(f.pid) ?? win, r) }
                self.lk.unlock()
                sem.signal()
            }
        }
        return Pending(front: true, pid: f.pid, win: win, t0: now(), sem: sem, box: box)
    }

    /// 보낼 값. begin 부터 timeout 까지만 기다린다.
    func finish(_ p: Pending, geo: FrameGeometry) -> [String: Any] {
        guard p.front else { lastSource = "not_browser"; return ["front": false] }
        let left = max(0, p.t0 + BrowserInfo.timeout - now())
        _ = p.sem.wait(timeout: .now() + left)
        lk.lock(); defer { lk.unlock() }
        if p.box.done, let r = p.box.raw { lastSource = "fresh"; return BrowserInfo.message(r, geo: geo) }
        if let c = cache, c.pid == p.pid, let w = p.win, c.win == w {
            lastSource = "cached"; return BrowserInfo.message(c.raw, geo: geo)
        }
        lastSource = "none"
        return BrowserInfo.message(nil, geo: geo)
    }
}
