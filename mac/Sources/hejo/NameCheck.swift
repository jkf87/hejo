import AppKit
import ApplicationServices

/// 누르기 직전 이름 확인(TASK_namecheck). 누를 곳은 모델이 정한다. 앱은 그 자리 이름이 맞는지만 본다.
/// 견주는 규칙은 브레인 namecheck.py 와 같다(같은 예시 표 brain/tests/fixtures/namecheck_cases.json 으로 시험).
enum NameCheck {
    static let nameMax = 80
    static let minContain = 2
    static let mismatch = "name_mismatch"

    /// NFKC, 소문자, 글자(L)·숫자(N)만 남긴다.
    static func norm(_ s: String?) -> String {
        guard let s, !s.isEmpty else { return "" }
        let t = s.precomposedStringWithCompatibilityMapping.lowercased()
        var out = String.UnicodeScalarView()
        for u in t.unicodeScalars {
            switch u.properties.generalCategory {
            case .uppercaseLetter, .lowercaseLetter, .titlecaseLetter, .modifierLetter, .otherLetter,
                 .decimalNumber, .letterNumber, .otherNumber:
                out.append(u)
            default: break
            }
        }
        return String(out)
    }

    /// true 같음(같거나 한 쪽이 다른 쪽을 품음, 품기는 쪽 2자 이상) · false 분명히 다름 · nil 못 읽음.
    static func same(_ expect: String?, _ found: String?) -> Bool? {
        let a = norm(expect), b = norm(found)
        if a.isEmpty || b.isEmpty { return nil }
        if a == b { return true }
        let (short, long) = a.unicodeScalars.count <= b.unicodeScalars.count ? (a, b) : (b, a)
        return short.unicodeScalars.count >= minContain && long.contains(short)
    }

    /// 후보 중 하나라도 같으면 true. 읽은 후보가 있는데 모두 다르면 false. 읽은 것이 없으면 nil.
    static func anySame(_ expect: String?, _ candidates: [String]) -> Bool? {
        var seen = false
        for c in candidates {
            switch same(expect, c) {
            case true?: return true
            case false?: seen = true
            case nil: break
            }
        }
        return seen ? false : nil
    }

    static func clip(_ s: String, _ n: Int = nameMax) -> String {
        String(s.split(whereSeparator: { $0.isWhitespace }).joined(separator: " ").prefix(n))
    }

    // MARK: 그 자리의 이름(접근성)

    /// 한 자리의 이름 후보: 첫 값이 그 요소의 이름(실패 글에 쓴다). 그다음 부모 몇 단계, 안쪽 글.
    /// 못 읽으면 빈 배열. 시험에서 갈아 끼운다.
    static var namesAt: (CGPoint) -> [String] = { realRead($0).names }
    /// 이름 관문이 볼 (이름, 종류). 종류는 "button"·"link"·"other". 못 읽으면 이름 nil. 시험에서 갈아 끼운다(FIX_namelessguard_1).
    static var guardAt: (CGPoint) -> (name: String?, role: String?) = { realRead($0).target }

    /// 한 번의 접근성 읽기로 이름 후보와 관문 대상을 같이 얻는다. 같은 자리를 0.5초 안에 또 물으면 앞 값을 쓴다.
    private static let readLock = NSLock()
    private static var lastRead: (p: CGPoint, t: Double, names: [String], target: (name: String?, role: String?))?
    static func realRead(_ p: CGPoint) -> (names: [String], target: (name: String?, role: String?)) {
        readLock.lock()
        if let l = lastRead, l.p == p, ProcessInfo.processInfo.systemUptime - l.t < 0.5 { readLock.unlock(); return (l.names, l.target) }
        readLock.unlock()
        let sys = AXUIElementCreateSystemWide()
        AXUIElementSetMessagingTimeout(sys, axTimeout)
        var el: AXUIElement?
        var out: (names: [String], target: (name: String?, role: String?)) = ([], (nil, nil))
        if AXUIElementCopyElementAtPosition(sys, Float(p.x), Float(p.y), &el) == .success, let el {
            let n = AXNode(el); out = (names(of: n), target(of: n))
        }
        readLock.lock(); lastRead = (p, ProcessInfo.processInfo.systemUptime, out.names, out.target); readLock.unlock()
        return out
    }

    /// 이 역할(자신 또는 부모)이면 단추로 본다: 단추·메뉴 항목·체크·토글·메뉴 단추.
    static let buttonRoles: Set<String> = ["AXButton", "AXMenuItem", "AXCheckBox", "AXMenuButton", "AXRadioButton", "AXToggle", "AXSwitch"]

    /// 이름 관문 대상: 자신·부모(그릇 전까지 parentLevels 단계) 가운데 단추가 있으면 그 단추의 이름(없으면 안쪽 글·그림 이름),
    /// 아니면 링크의 이름, 아니면 자신의 이름. 카드 링크의 안쪽 글은 보지 않는다.
    static func target(of node: AXNode) -> (name: String?, role: String?) {
        func own(_ n: AXNode) -> String {
            for a in ["AXTitle", "AXDescription", "AXTitleUIElement", "AXValue"] {
                if a == "AXValue" && !["AXStaticText", "AXLink", "AXButton", "AXMenuItem", "AXCheckBox"].contains(n.role() ?? "") { continue }
                let c = clip(n.attr(a) ?? ""); if !c.isEmpty { return c }
            }
            return ""
        }
        var btn: AXNode?, link: AXNode?, cur: AXNode? = node, level = 0
        while let c = cur, level <= parentLevels {
            let r = c.role() ?? ""
            if level > 0 && containerRoles.contains(r) { break }
            if buttonRoles.contains(r) { btn = c; break }
            if r == "AXLink" && link == nil { link = c }
            cur = c.parent(); level += 1
        }
        if let b = btn {
            var nm = own(b)
            if nm.isEmpty {
                var parts: [String] = [], seen = 0
                func inner(_ n: AXNode, _ d: Int) {
                    guard d <= innerDepth, seen < innerMax else { return }
                    for ch in n.children() {
                        if seen >= innerMax { return }
                        seen += 1
                        if ch.role() == "AXStaticText" || ch.role() == "AXImage" {
                            for a in ["AXValue", "AXDescription"] { let c = clip(ch.attr(a) ?? ""); if !c.isEmpty && !parts.contains(c) { parts.append(c) } }
                        }
                        inner(ch, d + 1)
                    }
                }
                inner(b, 1)
                nm = clip(parts.joined(separator: " "))
            }
            return (nm, "button")
        }
        if let l = link { return (own(l), "link") }
        return (own(node), "other")
    }

    /// 부모로 올라갈 단계, 안쪽 글을 볼 깊이·개수, 한 번 묻는 시간 상한.
    static let parentLevels = 3, innerDepth = 3, innerMax = 24
    static let axTimeout: Float = 0.05
    /// 이 역할의 부모는 보지 않는다(페이지 제목처럼 많은 이름을 품어 아무것과 같다고 나올 수 있다).
    static let containerRoles: Set<String> = ["AXWebArea", "AXWindow", "AXApplication", "AXScrollArea", "AXSplitGroup", "AXBrowser"]

    static func axNames(at p: CGPoint) -> [String] {
        let sys = AXUIElementCreateSystemWide()
        AXUIElementSetMessagingTimeout(sys, axTimeout)
        var el: AXUIElement?
        guard AXUIElementCopyElementAtPosition(sys, Float(p.x), Float(p.y), &el) == .success, let el else { return [] }
        return names(of: AXNode(el))
    }

    /// 접근성 요소를 갈아 끼울 수 있게 감싼 꼴(시험은 가짜 나무를 쓴다).
    struct AXNode {
        var role: () -> String?
        var attr: (String) -> String?
        var parent: () -> AXNode?
        var children: () -> [AXNode]
    }

    /// 요소 자신(제목·설명·라벨 요소·글 값) → 부모 parentLevels 단계(그릇 역할은 멈춤) → 안쪽 글.
    static func names(of node: AXNode) -> [String] {
        var out: [String] = []
        func add(_ s: String?) {
            guard let s else { return }
            let c = clip(s); if !c.isEmpty && !out.contains(c) { out.append(c) }
        }
        func own(_ n: AXNode) {
            add(n.attr("AXTitle")); add(n.attr("AXDescription"))
            add(n.attr("AXTitleUIElement"))   // 라벨 요소의 글(드롭다운 「지역」 같은 이름표)
            // 글 값은 글자 요소만(입력 칸의 값은 사람이 친 글이라 이름이 아니다)
            let r = n.role() ?? ""
            if ["AXStaticText", "AXLink", "AXButton", "AXMenuItem", "AXPopUpButton", "AXHeading", "AXCell", "AXTab", "AXRadioButton", "AXCheckBox"].contains(r) {
                add(n.attr("AXValue"))
            }
        }
        own(node)
        var cur = node.parent(), level = 0
        while let c = cur, level < parentLevels {
            if containerRoles.contains(c.role() ?? "") { break }
            own(c); cur = c.parent(); level += 1
        }
        var seen = 0
        func inner(_ n: AXNode, _ d: Int) {
            guard d <= innerDepth, seen < innerMax else { return }
            for ch in n.children() {
                if seen >= innerMax { return }
                seen += 1
                if ch.role() == "AXStaticText" || ch.role() == "AXImage" { add(ch.attr("AXValue")); add(ch.attr("AXDescription")) }
                inner(ch, d + 1)
            }
        }
        inner(node, 1)
        return out
    }
}

extension NameCheck.AXNode {
    /// 실제 접근성 요소. 묻기마다 시간 상한(axTimeout)을 둔다.
    init(_ e: AXUIElement) {
        AXUIElementSetMessagingTimeout(e, NameCheck.axTimeout)
        func copy(_ a: String) -> CFTypeRef? {
            var v: CFTypeRef?
            return AXUIElementCopyAttributeValue(e, a as CFString, &v) == .success ? v : nil
        }
        role = { copy("AXRole") as? String }
        attr = { a in
            guard let v = copy(a) else { return nil }
            if let s = v as? String { return s }
            if CFGetTypeID(v) == AXUIElementGetTypeID() {   // 라벨 요소: 그 글 값·제목
                let le = v as! AXUIElement
                AXUIElementSetMessagingTimeout(le, NameCheck.axTimeout)
                for k in ["AXValue", "AXTitle", "AXDescription"] {
                    var w: CFTypeRef?
                    if AXUIElementCopyAttributeValue(le, k as CFString, &w) == .success, let s = w as? String, !s.isEmpty { return s }
                }
            }
            return nil
        }
        parent = {
            guard let v = copy("AXParent"), CFGetTypeID(v) == AXUIElementGetTypeID() else { return nil }
            return NameCheck.AXNode(v as! AXUIElement)
        }
        children = {
            guard let v = copy("AXChildren") as? [AnyObject] else { return [] }
            return v.prefix(NameCheck.innerMax).compactMap { o in
                CFGetTypeID(o) == AXUIElementGetTypeID() ? NameCheck.AXNode(o as! AXUIElement) : nil
            }
        }
    }

    /// 시험용 가짜 요소.
    static func fake(role: String, _ attrs: [String: String] = [:], children: [NameCheck.AXNode] = [], parent: NameCheck.AXNode? = nil) -> NameCheck.AXNode {
        NameCheck.AXNode(role: { role }, attr: { attrs[$0] }, parent: { parent }, children: { children })
    }
}

/// 이름이 달라 누르지 않은 자리를 기억한다. 같은 자리·같은 이름을 모델이 다시 고르면 두 번째에는 누른다(막혀서 못 나가지 않게).
final class NameRetry {
    static let radius = 12.0      // 포인트
    static let window = 120.0     // 초
    private var last: (p: CGPoint, name: String, t: Double)?
    private let lk = NSLock()

    /// 이 자리·이름이 바로 전에 막힌 것과 같으면 true(그리고 잊는다).
    func allowRepeat(_ p: CGPoint, _ expect: String, now t: Double) -> Bool {
        lk.lock(); defer { lk.unlock() }
        guard let l = last, t - l.t <= Self.window, NameCheck.norm(expect) == l.name,
              hypot(p.x - l.p.x, p.y - l.p.y) <= Self.radius else { return false }
        last = nil
        return true
    }
    func blocked(_ p: CGPoint, _ expect: String, now t: Double) {
        lk.lock(); last = (p, NameCheck.norm(expect), t); lk.unlock()
    }
}

/// 이름 없이 누르는 것 막기(TASK_namelessguard). 낱말은 브레인(safety.guard_words)이 연결할 때 보낸 정규식만 쓴다(여기 베끼지 않는다).
/// 앱은 거칠게 거른다: 걸리면 누르지 않고 needs_confirm·found_name 을 돌려주고, 물을지는 브레인이 정한다.
enum NameGuard {
    static let needsConfirm = "needs_confirm"
    private static let lock = NSLock()
    private static var words: [NSRegularExpression] = [], shorts: [NSRegularExpression] = []
    static var count: Int { lock.lock(); defer { lock.unlock() }; return words.count }
    /// 받은 낱말로 바꾼다. list 는 단추 이름에, short 는 링크·그 밖 이름(단추처럼 생긴 짧은 이름)에 견준다. 틀린 정규식은 버린다.
    @discardableResult
    static func set(_ list: [String], short: [String] = []) -> Int {
        let l = list.compactMap { try? NSRegularExpression(pattern: $0) }, s = short.compactMap { try? NSRegularExpression(pattern: $0) }
        lock.lock(); words = l; shorts = s; lock.unlock()
        return l.count + s.count
    }
    /// 이 (이름, 종류)에서 묻는가. 단추는 낱말만, 링크·그 밖은 짧은 단추 꼴만.
    static func hit(_ name: String, role: String?) -> Bool {
        lock.lock(); let ws = role == "button" ? words : shorts; lock.unlock()
        let t = norm(name), r = NSRange(t.startIndex..., in: t)
        return ws.contains(where: { $0.firstMatch(in: t, range: r) != nil })
    }
    /// 브레인 _norm 과 같다: 소문자, 빈칸 하나로, 앞뒤 빈칸.
    static func norm(_ s: String) -> String {
        " " + s.lowercased().split(whereSeparator: { $0.isWhitespace }).joined(separator: " ") + " "
    }
}
