import AppKit
import ApplicationServices
import CoreGraphics

/// 메신저 「보내기」 관문(마지막 방어선). 브레인이 붙인 label 을 믿지 않고, 동작을 넣기 직전에 앱이 스스로 본다.
///
/// - 맨 앞 앱이 메신저(번들 ID 목록)일 때만 본다.
/// - 보내기가 될 수 있는 동작: Return/Enter(수식키 없음, cmd·ctrl 붙음), 이름이 전송·보내기·Send 인 단추 클릭.
///   메신저에서 text 의 줄바꿈은 shift+Return 으로 넣으므로(Executor.typeText) 보내기가 되지 않는다.
/// - 받는 곳 = 초점 창의 제목(손쉬운 사용 API). `Display.swift` 의 「창 제목은 읽지 않는다」 원칙의 유일한 예외다.
///   제목은 이 판정과 브레인에 돌려보내는 `send_to`·`front_title` 에만 쓰고, app.log 에는 「일치/불일치/못 읽음」만 남긴다.
/// - 보내기인데 item 의 `send_ok` 가 실제 제목과 글자(유니코드 스칼라)까지 같지 않으면 넣지 않는다. 제목을 못 읽으면 넣지 않는다.
/// - 판단이 안 서면 보내기로 본다.
enum SendGuard {
    static let kakao = "com.kakao.KakaoTalkMac"
    static let messengers: Set<String> = [
        kakao,
        "com.apple.MobileSMS",                                   // 메시지
        "com.tinyspeck.slackmacgap",                             // Slack
        "com.hnc.Discord",                                       // Discord
        "ru.keepcoder.Telegram", "org.telegram.desktop", "com.tdesktop.Telegram",   // Telegram
        "net.whatsapp.WhatsApp", "desktop.WhatsApp",             // WhatsApp
        "jp.naver.line.mac",                                     // LINE
        "com.microsoft.teams", "com.microsoft.teams2",           // Teams
    ]
    /// 카카오톡 본 창(친구·채팅 목록)의 제목. 이 창에는 글 쓰는 칸이 없다.
    static let kakaoMainTitles: Set<String> = ["카카오톡", "KakaoTalk"]
    static let sendNames = ["전송", "보내기", "send"]
    static let needsConfirm = "send needs confirm"
    static let notMessenger = "front app is not a messenger"
    static let inputNotFocused = "input not focused"
    static let textNeedsTarget = "text needs target"
    /// 글 칸으로 보는 역할(찾기 칸 AXSearchField 는 앞에서 이미 뺐다).
    static let inputRoles: Set<String> = ["AXTextArea", "AXTextField"]

    // 시험에서 갈아 끼우는 자리(기본: 실제 시스템).
    static var frontBundle: () -> String? = { NSWorkspace.shared.frontmostApplication?.bundleIdentifier }
    static var focusedTitle: () -> String? = realFocusedTitle
    static var focusedRole: () -> String? = realFocusedRole
    static var nameAt: (CGPoint) -> String? = realNameAt
    /// 초점 칸의 값(글 칸에 든 글). 못 읽으면 nil.
    static var focusedValue: () -> String? = realFocusedValue
    /// 그 자리 창의 (메신저인가, 제목). 제목은 일치 판정에만 쓴다.
    static var titleAt: (CGPoint) -> (messenger: Bool, title: String?) = realTitleAt
    /// 맨 앞 메신저 앱의 열린 창 제목들(일치 판정에만 쓴다).
    static var windowTitles: () -> [(title: String, rect: CGRect)] = realWindowTitles

    static func isMessenger(_ bundle: String?) -> Bool { bundle.map { messengers.contains($0) } ?? false }

    /// 글자까지 같은가: 유니코드 정규화도 하지 않는다(Swift `==` 는 NFC·NFD 를 같다고 본다).
    static func same(_ a: String, _ b: String) -> Bool { Array(a.unicodeScalars) == Array(b.unicodeScalars) }

    /// Return/Enter 가 보내기가 될 수 있는가. shift·option 만 붙은 Return 은 줄바꿈으로 본다.
    static func isSendKey(_ keys: [String]) -> Bool {
        let ks = keys.map { $0.lowercased() }
        guard let main = ks.last, ["return", "enter", "kp_enter"].contains(main) else { return false }
        let mods = Set(ks.dropLast())
        if mods.isEmpty { return true }
        if mods.contains("cmd") || mods.contains("command") || mods.contains("ctrl") || mods.contains("control") { return true }
        let newline: Set<String> = ["shift", "option", "alt", "right_shift", "right_option"]
        return !mods.isSubset(of: newline)   // 모르는 수식키(fn 등)는 보내기로 본다
    }

    static func isSendName(_ name: String?) -> Bool {
        guard let n = name?.trimmingCharacters(in: .whitespacesAndNewlines).lowercased(), !n.isEmpty else { return false }
        return sendNames.contains { n == $0 || n.hasPrefix($0 + " ") || n.hasSuffix(" " + $0) || n.contains($0) }
    }

    enum Verdict: Equatable {
        case pass                 // 보내기가 아니거나 메신저가 아니다
        case sendAllowed(String?) // 보내기이고 send_ok 가 제목과 같다. 넣기 직전 글 칸 값(직후 확인용)
        case block(String?)       // 보내기인데 허락이 없거나 다르다. 읽은 제목(못 읽으면 nil)
        case noInput              // 보내기 Enter 인데 초점이 글 칸이 아니거나 글 칸이 비었다(보내기로 세지 않는다)
    }

    /// 순수 판정. point 는 click 의 화면 좌표.
    static func decide(_ item: [String: Any], point: CGPoint? = nil) -> Verdict {
        let bundle = frontBundle()
        guard isMessenger(bundle) else { return .pass }
        let op = item["op"] as? String ?? ""
        var send = false
        switch op {
        case "press": send = isSendKey([item["key"] as? String ?? ""])
        case "hotkey": send = isSendKey(item["keys"] as? [String] ?? [])
        case "click": if let p = point { send = isSendName(nameAt(p)) }
        default: send = false
        }
        guard send else { return .pass }
        let title = focusedTitle()
        // 카카오톡 본 창(목록)의 Enter·클릭은 방을 여는 것이다. 찾기 칸(AXSearchField)의 Enter 도 보내기가 아니다.
        if op != "click" {
            let role = focusedRole()
            if role == "AXSearchField" { return .pass }
            if bundle == kakao, let t = title, kakaoMainTitles.contains(t) { return .pass }
        }
        // 보내기 Enter 는 초점이 글 칸이고 글이 들어 있을 때만(초점이 빠진 Enter 는 허공으로 간다, FIX_W8_1).
        var pre: String? = nil
        if op != "click" {
            let v = focusedValue()
            guard let role = focusedRole(), inputRoles.contains(role), let v,
                  !v.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { return .noInput }
            pre = v
        } else {
            pre = focusedValue()
        }
        guard let t = title else { return .block(nil) }
        guard let ok = item["send_ok"] as? String, same(ok, t) else { return .block(t) }
        return .sendAllowed(pre)
    }

    /// 보낸 뒤 글 칸 판정: 비었으면 true(나감), 넣기 전 글과 글자까지 같으면 false(안 나감이 확실), 그 밖은 nil.
    static func sentVerdict(pre: String?, now: String?) -> Bool? {
        guard let pre, let now else { return nil }
        if now.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty { return true }
        return same(now, pre) ? false : nil
    }

    /// --send-only-to 작업에서 메신저 대화 창에 text 를 넣어도 되는가(받는 곳이 아닌 방에 초안을 남기지 않는다).
    /// 본 창(카카오톡)·찾기 칸은 된다. 제목을 못 읽으면 넣지 않는다.
    static func textAllowed(_ item: [String: Any]) -> Bool {
        guard let want = item["text_to"] as? String else { return true }
        let bundle = frontBundle()
        guard isMessenger(bundle) else { return true }
        if focusedRole() == "AXSearchField" { return true }
        guard let t = focusedTitle() else { return false }
        if bundle == kakao && kakaoMainTitles.contains(t) { return true }
        return same(t, want)
    }

    // MARK: 실제 시스템(손쉬운 사용)

    private static func attr(_ el: AXUIElement, _ name: String) -> CFTypeRef? {
        var v: CFTypeRef?
        guard AXUIElementCopyAttributeValue(el, name as CFString, &v) == .success else { return nil }
        return v
    }

    static func realFocusedTitle() -> String? {
        guard let pid = NSWorkspace.shared.frontmostApplication?.processIdentifier else { return nil }
        let app = AXUIElementCreateApplication(pid)
        guard let w = attr(app, kAXFocusedWindowAttribute as String), CFGetTypeID(w) == AXUIElementGetTypeID() else { return nil }
        return attr(w as! AXUIElement, kAXTitleAttribute as String) as? String
    }

    static func realFocusedRole() -> String? {
        let sys = AXUIElementCreateSystemWide()
        guard let f = attr(sys, kAXFocusedUIElementAttribute as String), CFGetTypeID(f) == AXUIElementGetTypeID() else { return nil }
        let el = f as! AXUIElement
        return (attr(el, kAXSubroleAttribute as String) as? String) == "AXSearchField" ? "AXSearchField" : attr(el, kAXRoleAttribute as String) as? String
    }

    /// 그 자리의 단추 이름(제목·설명·도움말). 단추 안 그림·글자를 짚었으면 부모 단추까지 두 단계 올라간다.
    static func realNameAt(_ p: CGPoint) -> String? {
        let sys = AXUIElementCreateSystemWide()
        var el: AXUIElement?
        guard AXUIElementCopyElementAtPosition(sys, Float(p.x), Float(p.y), &el) == .success, var cur = el else { return nil }
        for _ in 0..<3 {
            let names = [kAXTitleAttribute, kAXDescriptionAttribute, kAXHelpAttribute].compactMap { attr(cur, $0 as String) as? String }
            if let n = names.first(where: { isSendName($0) }) { return n }
            guard let parent = attr(cur, kAXParentAttribute as String), CFGetTypeID(parent) == AXUIElementGetTypeID() else { break }
            cur = parent as! AXUIElement
        }
        return nil
    }

    static func realFocusedValue() -> String? {
        let sys = AXUIElementCreateSystemWide()
        guard let f = attr(sys, kAXFocusedUIElementAttribute as String), CFGetTypeID(f) == AXUIElementGetTypeID() else { return nil }
        return attr(f as! AXUIElement, kAXValueAttribute as String) as? String
    }

    static func realTitleAt(_ p: CGPoint) -> (messenger: Bool, title: String?) {
        let sys = AXUIElementCreateSystemWide()
        var el: AXUIElement?
        guard AXUIElementCopyElementAtPosition(sys, Float(p.x), Float(p.y), &el) == .success, let e = el else { return (false, nil) }
        var pid: pid_t = 0
        AXUIElementGetPid(e, &pid)
        guard isMessenger(NSRunningApplication(processIdentifier: pid)?.bundleIdentifier) else { return (false, nil) }
        guard let w = attr(e, kAXWindowAttribute as String), CFGetTypeID(w) == AXUIElementGetTypeID() else { return (true, nil) }
        return (true, attr(w as! AXUIElement, kAXTitleAttribute as String) as? String)
    }

    static func realWindowTitles() -> [(title: String, rect: CGRect)] {
        guard let front = NSWorkspace.shared.frontmostApplication, isMessenger(front.bundleIdentifier) else { return [] }
        let app = AXUIElementCreateApplication(front.processIdentifier)
        guard let ws = attr(app, kAXWindowsAttribute as String) as? [AXUIElement] else { return [] }
        return ws.compactMap { w in
            guard let t = attr(w, kAXTitleAttribute as String) as? String else { return nil }
            var r = CGRect.zero
            if let pv = attr(w, kAXPositionAttribute as String), CFGetTypeID(pv) == AXValueGetTypeID() { AXValueGetValue(pv as! AXValue, .cgPoint, &r.origin) }
            if let sv = attr(w, kAXSizeAttribute as String), CFGetTypeID(sv) == AXValueGetTypeID() { AXValueGetValue(sv as! AXValue, .cgSize, &r.size) }
            return (t, r)
        }
    }

    /// want 에 든 제목과 글자까지 같은 열린 창만 낸다(다른 방 제목은 내지 않는다).
    static func openWindows(want: [String]) -> [[String: Any]] {
        guard !want.isEmpty, isMessenger(frontBundle()) else { return [] }
        return windowTitles().filter { w in want.contains { same($0, w.title) } }.map {
            ["title": $0.title, "rect": [$0.rect.minX, $0.rect.minY, $0.rect.width, $0.rect.height]]
        }
    }

    /// 브레인의 front_title 물음: 메신저일 때만 제목을 낸다.
    static func frontTitle() -> (messenger: Bool, title: String?) {
        let m = isMessenger(frontBundle())
        return (m, m ? focusedTitle() : nil)
    }
}
