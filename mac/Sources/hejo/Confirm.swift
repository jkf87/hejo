import AppKit

/// 확인 창. 앱이 만든 키·클릭으로는 허용되지 않는다.
/// - 단추는 키보드로 누를 수 없다(키 동등물 없음, 첫 응답자 거부).
/// - 클릭 이벤트에 HEJO 표식이 있거나, 보낸 프로세스가 이 앱이거나,
///   이 앱이 마지막으로 이벤트를 넣은 지 0.3초 안이면 무시한다.
final class GuardedButton: NSButton {
    var lastSyntheticPost: () -> Double = { 0 }
    var rejected = 0
    override var acceptsFirstResponder: Bool { false }
    override func performKeyEquivalent(with event: NSEvent) -> Bool { false }

    static func isFromApp(_ ev: NSEvent?, lastPost: Double, at t: Double = now()) -> Bool {
        guard let cg = ev?.cgEvent else { return true }   // 출처를 모르면 막는다
        if cg.getIntegerValueField(.eventSourceUserData) == HEJO { return true }
        if cg.getIntegerValueField(.eventSourceUnixProcessID) == Int64(getpid()) { return true }
        if t - lastPost < 0.3 { return true }
        return false
    }

    override func mouseDown(with event: NSEvent) {
        if Self.isFromApp(event, lastPost: lastSyntheticPost()) { rejected += 1; log("확인 창: 앱이 만든 클릭을 막음"); return }
        super.mouseDown(with: event)
    }
}

final class ConfirmPanel: NSObject {
    var reply: ((_ id: Any, _ allow: Bool) -> Void)?
    var lastSyntheticPost: () -> Double = { 0 }
    private var panel: NSPanel?
    private var currentID: Any?
    private var autoClose: DispatchWorkItem?
    /// 실행 줄(다른 스레드)에서도 읽는다.
    private let flagLock = NSLock()
    private var _open = false
    var isOpen: Bool { flagLock.lock(); defer { flagLock.unlock() }; return _open }
    private func setOpen(_ v: Bool) { flagLock.lock(); _open = v; flagLock.unlock() }
    /// 브레인이 기다리는 시간(confirm.wait_s)에 이만큼 더 기다린 뒤 답 없이 닫는다. wait_s 가 없으면 기본값.
    static let defaultWait = 30.0
    static let slack = 2.0
    var currentIDString: String? { currentID.map { "\($0)" } }
    /// 시험 인스턴스: 창을 만들되 화면에 띄우지 않는다.
    var headless = false

    func show(id: Any, text: String, wait: Double? = nil) {
        close(answer: nil)
        currentID = id
        setOpen(true)
        // 앱 쪽 상한: 브레인이 죽어 confirm_close 가 오지 않아도 창이 남지 않는다.
        let w = DispatchWorkItem { [weak self] in
            guard let self, let cur = self.currentIDString, cur == "\(id)" else { return }
            log("확인 창: 답이 없어 닫음"); self.close(answer: nil)
        }
        autoClose = w
        DispatchQueue.main.asyncAfter(deadline: .now() + (wait ?? Self.defaultWait) + Self.slack, execute: w)
        if headless { return }   // 시험: 창을 만들지 않고 열림 표시만 둔다
        let v = ConfirmView(text: text)
        wire(v)
        let p = NSPanel(contentRect: NSRect(origin: .zero, size: v.frame.size),
                        styleMask: [.titled, .fullSizeContentView, .nonactivatingPanel], backing: .buffered, defer: false)
        p.title = "\(SetupLook.appName) 확인"
        p.titleVisibility = .hidden; p.titlebarAppearsTransparent = true
        for b in [NSWindow.ButtonType.closeButton, .miniaturizeButton, .zoomButton] { p.standardWindowButton(b)?.isHidden = true }
        p.isOpaque = false; p.backgroundColor = .clear; p.hasShadow = true
        p.isMovableByWindowBackground = true
        p.level = .modalPanel
        p.isFloatingPanel = true
        p.hidesOnDeactivate = false
        p.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        p.sharingType = Look.sharing
        p.contentView = v
        if let scr = NSScreen.screens.first(where: { NSMouseInRect(NSEvent.mouseLocation, $0.frame, false) }) ?? NSScreen.main {
            p.setFrameOrigin(NSPoint(x: scr.frame.midX - v.frame.width / 2, y: scr.frame.midY))
        }
        panel = p
        p.orderFrontRegardless()
        NSSound.beep()
    }

    /// 단추 셋을 이 창에 잇는다. X 는 「하지 않기」와 같다.
    func wire(_ v: ConfirmView) {
        for b in [v.deny, v.allow, v.xButton] { b.keyEquivalent = ""; b.lastSyntheticPost = lastSyntheticPost; b.target = self }
        v.allow.action = #selector(allowTap)
        v.deny.action = #selector(denyTap)
        v.xButton.action = #selector(denyTap)
    }

    @objc private func allowTap() { close(answer: true) }
    @objc private func denyTap() { close(answer: false) }

    /// answer=nil 이면 답 없이 닫는다.
    func close(answer: Bool?) {
        if let a = answer, let id = currentID { reply?(id, a) }
        autoClose?.cancel(); autoClose = nil
        panel?.orderOut(nil); panel = nil; currentID = nil
        setOpen(false)
    }
    /// 브레인의 confirm_close: 그 창이 아직 떠 있으면 답 없이 닫는다(답을 보내지 않는다).
    func close(id: Any?) {
        guard let cur = currentIDString else { return }
        if id == nil || "\(id!)" == cur { close(answer: nil) }
    }
    /// 멈춤 때: 열린 창은 거부로 답하고 닫는다.
    func cancel() { if panel != nil { close(answer: false) } }
}

/// 확인 창 글 나누기. 브레인 글 꼴: 「[보내기] 받는 곳: …\n보낼 글: …\n보낼까요?」 또는 「[삭제] … — 실행할까요?」.
enum ConfirmText {
    struct Parts: Equatable { var tag: String?; var to: String?; var body: String?; var main: String; var question: String }

    static func parse(_ text: String) -> Parts {
        var t = text.trimmingCharacters(in: .whitespacesAndNewlines)
        var tag: String? = nil
        if t.hasPrefix("["), let e = t.firstIndex(of: "]") {
            tag = String(t[t.index(after: t.startIndex)..<e]).trimmingCharacters(in: .whitespaces)
            t = String(t[t.index(after: e)...]).trimmingCharacters(in: .whitespaces)
        }
        if let r1 = t.range(of: "받는 곳:"), let r2 = t.range(of: "보낼 글:"), r1.upperBound <= r2.lowerBound {
            let to = t[r1.upperBound..<r2.lowerBound].trimmingCharacters(in: .whitespacesAndNewlines)
            var body = String(t[r2.upperBound...])
            var q = "보낼까요?"
            if let qr = body.range(of: "\n", options: .backwards) {
                let last = body[qr.upperBound...].trimmingCharacters(in: .whitespaces)
                if last.hasSuffix("?") { q = last; body = String(body[..<qr.lowerBound]) }
            }
            return Parts(tag: tag, to: to, body: body.trimmingCharacters(in: .whitespacesAndNewlines), main: "", question: q)
        }
        var q = ""
        for sep in [" — ", " - "] {
            if let r = t.range(of: sep, options: .backwards), t[r.upperBound...].hasSuffix("?") {
                q = String(t[r.upperBound...]); t = String(t[..<r.lowerBound]); break
            }
        }
        return Parts(tag: tag, to: nil, body: nil, main: t, question: q.isEmpty ? "실행할까요?" : q)
    }

    /// 허용 단추 글. 보내기 확인이면 「보내기」, 그 밖은 「허용」.
    static func allowTitle(_ p: Parts) -> String { p.tag == "보내기" || p.to != nil ? "보내기" : "허용" }
    static let denyTitle = "하지 않기"
}

/// 둥근 단추 바탕(단추 자체는 GuardedButton 이 그 위에 투명하게 놓인다).
final class PillBG: NSView {
    enum Style { case primary, ghost, close }
    let style: Style
    init(_ style: Style, frame: NSRect) { self.style = style; super.init(frame: frame) }
    required init?(coder: NSCoder) { fatalError() }
    override func hitTest(_ point: NSPoint) -> NSView? { nil }   // 클릭은 위의 GuardedButton 이 받는다
    override func draw(_ dirtyRect: NSRect) {
        switch style {
        case .close: Look.drawClose(bounds.insetBy(dx: 1, dy: 1), active: true)
        case .primary:
            Look.mint.setFill()
            NSBezierPath(roundedRect: bounds, xRadius: bounds.height / 2, yRadius: bounds.height / 2).fill()
        case .ghost:
            let r = bounds.insetBy(dx: 0.75, dy: 0.75)
            let p = NSBezierPath(roundedRect: r, xRadius: r.height / 2, yRadius: r.height / 2)
            Look.well.setFill(); p.fill()
            p.lineWidth = 1; Look.edge.setStroke(); p.stroke()
        }
    }
}

/// 확인 창 내용. 받는 곳과 보낼 글을 나눠 보이고, 「보내기/허용」과 「하지 않기」를 뚜렷하게.
/// 단추 셋(허용·하지 않기·X)은 모두 GuardedButton(키보드로 못 누름, 앱이 만든 클릭 거절, 0.3초 규칙).
final class ConfirmView: NSView {
    let allow: GuardedButton
    let deny: GuardedButton
    let xButton: GuardedButton
    let parts: ConfirmText.Parts
    override var isFlipped: Bool { true }
    override var mouseDownCanMoveWindow: Bool { true }

    static func label(_ s: String, _ font: NSFont, _ color: NSColor, width: CGFloat, lines: Int = 0) -> NSTextField {
        let l = NSTextField(wrappingLabelWithString: s)
        l.font = font; l.textColor = color
        l.maximumNumberOfLines = lines
        l.lineBreakMode = .byWordWrapping   // 여러 줄로 접고, lines 를 넘으면 마지막 줄 끝을 말줄임
        l.cell?.truncatesLastVisibleLine = true
        l.preferredMaxLayoutWidth = width
        let h = l.sizeThatFits(NSSize(width: width, height: 10_000)).height
        l.frame = NSRect(x: 0, y: 0, width: width, height: ceil(h))
        return l
    }

    static func button(_ title: String, _ font: NSFont, _ color: NSColor) -> GuardedButton {
        let b = GuardedButton(title: title, target: nil, action: nil)
        b.isBordered = false
        let ps = NSMutableParagraphStyle(); ps.alignment = .center
        b.attributedTitle = NSAttributedString(string: title, attributes: [.font: font, .foregroundColor: color, .paragraphStyle: ps])
        return b
    }

    init(text: String) {
        let pr = ConfirmText.parse(text)
        parts = pr
        let W = Look.s(500), P = Look.s(26), inner = W - P * 2
        allow = Self.button(ConfirmText.allowTitle(pr), Look.font(17, .bold), Look.onMint)
        deny = Self.button(ConfirmText.denyTitle, Look.font(17, .semibold), Look.text)
        xButton = Self.button("", Look.font(12), .clear)
        super.init(frame: NSRect(x: 0, y: 0, width: W, height: 100))
        var y = P
        var views: [NSView] = []
        func put(_ v: NSView, x: CGFloat = P, gapAfter: CGFloat) { v.frame.origin = NSPoint(x: x, y: y); views.append(v); y += v.frame.height + gapAfter }
        // 색에 기대지 않고 주의 표시와 확인할 동작을 함께 보인다.
        let headText = (pr.tag.map { "\($0) 확인" } ?? "확인") + " · 내가 눌러야 진행돼요"
        let head = Self.label(headText, Look.font(17, .semibold), Look.text, width: inner - Look.s(62))
        put(head, x: P + Look.s(30), gapAfter: Look.s(18))
        if let to = pr.to {
            put(Self.label("받는 곳", Look.font(15, .semibold), Look.dim, width: inner), gapAfter: Look.s(4))
            put(Self.label(to, Look.font(21, .bold), Look.mint, width: inner, lines: 2), gapAfter: Look.s(16))
            put(Self.label("보낼 글", Look.font(15, .semibold), Look.dim, width: inner), gapAfter: Look.s(6))
            let pad = Look.s(14)
            let body = Self.label(pr.body ?? "", Look.font(17), Look.text, width: inner - pad * 2, lines: 7)
            let well = WellView(frame: NSRect(x: P, y: y, width: inner, height: body.frame.height + pad * 2))
            body.frame.origin = NSPoint(x: pad, y: pad)
            well.addSubview(body)
            views.append(well); y += well.frame.height + Look.s(16)
        } else {
            put(Self.label(pr.main, Look.font(19, .semibold), Look.text, width: inner, lines: 6), gapAfter: Look.s(12))
        }
        put(Self.label(pr.question, Look.font(16), Look.dim, width: inner), gapAfter: Look.s(20))
        // 단추 줄: 오른쪽 끝에 허용(민트), 그 왼쪽에 하지 않기(테두리)
        let bh = Look.s(46), bw = Look.s(140)
        let aFrame = NSRect(x: W - P - bw, y: y, width: bw, height: bh)
        let dFrame = NSRect(x: aFrame.minX - Look.s(12) - bw, y: y, width: bw, height: bh)
        y += bh + P
        let cs = max(24, Look.s(28))
        let xFrame = NSRect(x: W - Look.s(14) - cs, y: Look.s(14), width: cs, height: cs)
        for (bg, b, f) in [(PillBG(.primary, frame: aFrame), allow, aFrame), (PillBG(.ghost, frame: dFrame), deny, dFrame), (PillBG(.close, frame: xFrame), xButton, xFrame)] {
            views.append(bg); b.frame = f; views.append(b)
        }
        frame.size.height = y
        views.forEach(addSubview)
    }
    required init?(coder: NSCoder) { fatalError() }

    override func draw(_ dirtyRect: NSRect) {
        Look.fillCard(bounds, radius: Look.s(16), shadow: false)
        let p = Look.s(26), d = Look.s(21)
        Mark.warning.draw(in: NSRect(x: p, y: p, width: d, height: d), color: Look.coral)
    }
}

final class WellView: NSView {
    override var isFlipped: Bool { true }
    override func hitTest(_ point: NSPoint) -> NSView? { nil }
    override func draw(_ dirtyRect: NSRect) {
        let r = Look.s(12)
        let path = NSBezierPath(roundedRect: bounds.insetBy(dx: 0.5, dy: 0.5), xRadius: r, yRadius: r)
        Look.well.setFill(); path.fill()
        Look.edge.setStroke(); path.stroke()
    }
}

/// 상태 띠 종류. 왼쪽 아이콘과 색, 「Esc 두 번 멈춤」을 보일지.
enum HUDKind: String, CaseIterable {
    case listening, thinking, acting, done, fail, stopped

    static func from(state: String) -> HUDKind {
        switch state {
        case "listening": return .listening
        case "acting": return .acting
        case "done", "finish": return .done
        case "error", "fail": return .fail
        case "stopped": return .stopped
        default: return .thinking
        }
    }
    var mark: Mark {
        switch self {
        case .listening: return .mic
        case .thinking: return .thinking
        case .acting: return .pointer
        case .done: return .ok
        case .fail: return .warning
        case .stopped: return .stopped
        }
    }
    var color: NSColor {
        switch self {
        case .listening, .fail: return Look.coral
        case .acting, .thinking, .done: return Look.mint
        case .stopped: return Look.dim
        }
    }
    /// 일하는 중(듣기·생각·움직임)이면 「Esc 두 번 멈춤」을 보인다.
    var working: Bool { self == .listening || self == .thinking || self == .acting }
}

/// 상태 띠 내용: 유리 알약(NSVisualEffectView) + 먹색 덧칠 + 아이콘 + 글 + 오른쪽 「Esc 두 번 멈춤」.
final class HUDView: NSView {
    let text: String, kind: HUDKind
    static let hintText = "Esc 두 번 멈춤"
    static var height: CGFloat { Look.s(48) }
    static var maxText: CGFloat { Look.s(560) }
    static var textFont: NSFont { Look.font(17, .semibold) }
    static var hintFont: NSFont { Look.font(15, .medium) }
    static var hintWidth: CGFloat { ceil((hintText as NSString).size(withAttributes: [.font: hintFont]).width) }
    static var textStart: CGFloat { Look.s(18) + Look.s(22) + Look.s(10) }
    static func reserved(_ kind: HUDKind) -> CGFloat { Look.s(20) + (kind.working ? hintWidth + Look.s(28) : 0) }

    static func size(text: String, kind: HUDKind) -> NSSize {
        let tw = min(ceil((text as NSString).size(withAttributes: [.font: textFont]).width), maxText)
        return NSSize(width: textStart + tw + reserved(kind), height: height)
    }

    init(text: String, kind: HUDKind, glass: Bool = true) {
        self.text = text; self.kind = kind
        super.init(frame: NSRect(origin: .zero, size: Self.size(text: text, kind: kind)))
        if glass {
            let fx = NSVisualEffectView(frame: bounds)
            fx.material = .hudWindow; fx.blendingMode = .behindWindow; fx.state = .active
            fx.appearance = NSAppearance(named: .vibrantDark)
            fx.wantsLayer = true; fx.layer?.cornerRadius = bounds.height / 2; fx.layer?.masksToBounds = true
            fx.autoresizingMask = [.width, .height]
            addSubview(fx)
        }
        let c = HUDContent(frame: bounds); c.owner = self; c.autoresizingMask = [.width, .height]
        addSubview(c)
    }
    required init?(coder: NSCoder) { fatalError() }
}

final class HUDContent: NSView {
    weak var owner: HUDView?
    override func draw(_ dirtyRect: NSRect) {
        guard let o = owner else { return }
        let r = bounds.insetBy(dx: 0.5, dy: 0.5)
        let pill = NSBezierPath(roundedRect: r, xRadius: r.height / 2, yRadius: r.height / 2)
        Look.ink.setFill(); pill.fill()
        Look.edge.setStroke(); pill.lineWidth = 1; pill.stroke()
        let icon = Look.s(22)
        o.kind.mark.draw(in: NSRect(x: Look.s(18), y: bounds.midY - icon / 2, width: icon, height: icon), color: o.kind.color)
        let ps = NSMutableParagraphStyle(); ps.lineBreakMode = .byTruncatingTail
        let at: [NSAttributedString.Key: Any] = [.font: HUDView.textFont, .foregroundColor: Look.text, .paragraphStyle: ps]
        let x0 = HUDView.textStart
        let right = bounds.width - HUDView.reserved(o.kind)
        let th = ceil(HUDView.textFont.ascender - HUDView.textFont.descender + HUDView.textFont.leading)
        (o.text as NSString).draw(with: NSRect(x: x0, y: bounds.midY - th / 2, width: max(0, right - x0), height: th),
                                  options: [.usesLineFragmentOrigin, .truncatesLastVisibleLine], attributes: at)
        if o.kind.working {
            let hx = bounds.width - Look.s(20) - HUDView.hintWidth
            Look.edge.setFill()
            NSBezierPath(rect: NSRect(x: hx - Look.s(14), y: bounds.midY - Look.s(9), width: 1, height: Look.s(18))).fill()
            let ha: [NSAttributedString.Key: Any] = [.font: HUDView.hintFont, .foregroundColor: Look.dim]
            let hh = (HUDView.hintText as NSString).size(withAttributes: ha).height
            (HUDView.hintText as NSString).draw(at: NSPoint(x: hx, y: bounds.midY - hh / 2), withAttributes: ha)
        }
    }
}

/// 상태 표시: 화면 위 가운데(메뉴 막대 바로 아래) 유리 알약. 작업 중에는 클릭이 통과하고,
/// 끝난 뒤 짧은 알림(seconds)은 사람이 누르면 바로 닫힌다. 키 초점을 갖지 않는다.
final class StatusHUD {
    var disabled = false
    private var win: BoxPanel?
    private var hideWork: DispatchWorkItem?
    private(set) var lastShown: (text: String, kind: HUDKind)?
    private(set) var visible = false
    var lastPost: () -> Double = { 0 }
    /// 작업 중에는 false: 클릭을 통과시킨다.
    var interactive = true { didSet { win?.ignoresMouseEvents = !interactive } }
    var clickThrough: Bool { win?.ignoresMouseEvents ?? !interactive }

    /// 정해진 시간 뒤 숨기기를 기다리는 중(끝 알림 등). status idle 이 와도 먼저 지우지 않는다.
    var timed: Bool { hideWork.map { !$0.isCancelled } ?? false }
    /// seconds 를 주면 그만큼 뒤에 숨긴다. 그 사이 새 글이 오면 앞의 숨기기는 취소한다.
    func show(_ text: String, kind: HUDKind = .thinking, for seconds: Double? = nil) {
        hideWork?.cancel(); hideWork = nil
        lastShown = (text, kind); visible = true
        if let s = seconds {
            let w = DispatchWorkItem { [weak self] in self?.hideWork = nil; self?.visible = false; self?.win?.orderOut(nil) }
            hideWork = w
            DispatchQueue.main.asyncAfter(deadline: .now() + s, execute: w)
        }
        if disabled { return }
        let v = HUDView(text: text, kind: kind)
        let scr = NSScreen.main ?? NSScreen.screens.first
        let vf = scr?.visibleFrame ?? .zero
        if vf.width > 0 {
            v.setFrameSize(NSSize(width: min(v.frame.width, vf.width - 32), height: v.frame.height))
        }
        let tap = HUDTap(frame: v.bounds); tap.autoresizingMask = [.width, .height]
        tap.onTap = { [weak self] ev in self?.userClick(ev) }
        v.addSubview(tap)
        let frame = NSRect(x: round(vf.midX - v.frame.width / 2), y: vf.maxY - Look.s(8) - v.frame.height, width: v.frame.width, height: v.frame.height)
        if win == nil {
            let w = BoxPanel.make(frame)
            w.level = .statusBar
            win = w
        }
        win?.setFrame(frame, display: false)
        win?.contentView = v
        win?.ignoresMouseEvents = !interactive
        win?.orderFrontRegardless()
    }

    /// 사람이 누르면 닫는다. 작업 중이거나 앱이 만든 클릭이면 무시. 닫았으면 true.
    @discardableResult
    func userClick(_ ev: NSEvent?, at t: Double = now()) -> Bool {
        guard interactive, visible, BoxClick.isUser(ev, lastPost: lastPost(), at: t) else { return false }
        hide(); return true
    }

    func hide() { hideWork?.cancel(); hideWork = nil; visible = false; win?.orderOut(nil) }
}

final class HUDTap: NSView {
    var onTap: ((NSEvent) -> Void)?
    override var acceptsFirstResponder: Bool { false }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    override func mouseDown(with event: NSEvent) { onTap?(event) }
}
