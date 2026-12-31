import AppKit

// 셋업 화면. 모양은 Look(먹색 카드·따뜻한 흰 글자·민트)을 따른다. Skydive 의 그림·글은 쓰지 않는다.
// 쪽마다 고정 크기 NSView 를 만들고, 보드(--setup-board)도 같은 그리기 코드로 그림을 만든다.

enum SetupLook {
    static let appName = "해조"
    static let permissionName = "\(appName)(hejo)"
    static let size = NSSize(width: 680, height: 520)
    static let pad: CGFloat = 36
    static var width: CGFloat { size.width - pad * 2 }
}

/// 위에서 아래로 쌓는 뒤집힌 판.
class FlippedView: NSView { override var isFlipped: Bool { true } }

/// 먹색 바탕 쪽. 위에 단계 점, 아래에 단추 줄.
final class SetupPage: FlippedView {
    var y: CGFloat = 30
    let stepIndex: Int, stepCount: Int

    init(step: Int, of count: Int) {
        stepIndex = step; stepCount = count
        super.init(frame: NSRect(origin: .zero, size: SetupLook.size))
        wantsLayer = true
    }
    required init?(coder: NSCoder) { fatalError() }

    override func draw(_ dirtyRect: NSRect) {
        Look.ink.setFill()
        bounds.fill()
        // 단계 점
        guard stepCount > 0 else { return }
        let d: CGFloat = 8, gap: CGFloat = 10
        let total = (CGFloat(stepCount) + 1.4) * d + CGFloat(stepCount - 1) * gap
        var x = bounds.midX - total / 2
        for i in 0..<stepCount {
            let r = NSRect(x: x, y: 14, width: i == stepIndex ? d * 2.4 : d, height: d)
            (i == stepIndex ? Look.mint : (i < stepIndex ? Look.mint.withAlphaComponent(0.45) : NSColor(white: 1, alpha: 0.16))).setFill()
            NSBezierPath(roundedRect: r, xRadius: d / 2, yRadius: d / 2).fill()
            x += r.width + gap
        }
    }

    @discardableResult
    func text(_ s: String, size: CGFloat, weight: NSFont.Weight = .regular, color: NSColor = Look.text,
              x: CGFloat = SetupLook.pad, width: CGFloat = SetupLook.width, after: CGFloat = 10) -> NSTextField {
        let l = NSTextField(wrappingLabelWithString: s)
        l.font = .systemFont(ofSize: size, weight: weight)
        l.textColor = color
        l.isSelectable = false
        l.preferredMaxLayoutWidth = width
        let h = l.sizeThatFits(NSSize(width: width, height: 1000)).height
        l.frame = NSRect(x: x, y: y, width: width, height: ceil(h))
        addSubview(l)
        y += ceil(h) + after
        return l
    }
    func title(_ s: String) { text(s, size: 27, weight: .bold, after: 8) }
    func lead(_ s: String) { text(s, size: 16, color: Look.dim, after: 20) }
    func space(_ h: CGFloat) { y += h }

    /// 아래쪽 단추 줄(오른쪽 정렬). 마지막이 주 단추.
    func buttons(_ items: [SetupButton]) {
        var x = bounds.width - SetupLook.pad
        for b in items.reversed() {
            x -= b.frame.width
            b.setFrameOrigin(NSPoint(x: x, y: bounds.height - SetupLook.pad - b.frame.height + 8))
            addSubview(b)
            x -= 10
        }
    }
    /// 아래 왼쪽의 작은 글(「나중에 메뉴에서 바꿀 수 있습니다」 등).
    func footnote(_ s: String) {
        let l = NSTextField(labelWithString: s)
        l.font = .systemFont(ofSize: 13); l.textColor = Look.dim
        l.sizeToFit()
        l.setFrameOrigin(NSPoint(x: SetupLook.pad, y: bounds.height - SetupLook.pad - 4))
        addSubview(l)
    }
}

/// 둥근 단추. 주 단추는 민트 바탕. 키보드 초점은 받지 않는다.
final class SetupButton: NSView {
    enum Style { case primary, secondary, quiet }
    var title: String { didSet { needsDisplay = true } }
    let style: Style
    var enabled = true { didSet { needsDisplay = true } }
    var action: (() -> Void)?

    init(_ title: String, _ style: Style = .secondary, action: (() -> Void)? = nil) {
        self.title = title; self.style = style; self.action = action
        let w = (title as NSString).size(withAttributes: [.font: NSFont.systemFont(ofSize: 15, weight: .semibold)]).width + 38
        super.init(frame: NSRect(x: 0, y: 0, width: max(96, ceil(w)), height: 36))
    }
    required init?(coder: NSCoder) { fatalError() }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }

    override func draw(_ dirtyRect: NSRect) {
        let r = bounds.insetBy(dx: 0.5, dy: 0.5)
        let p = NSBezierPath(roundedRect: r, xRadius: r.height / 2, yRadius: r.height / 2)
        let a: CGFloat = enabled ? 1 : 0.4
        switch style {
        case .primary: Look.mint.withAlphaComponent(a).setFill(); p.fill()
        case .secondary: NSColor(white: 1, alpha: 0.10 * a).setFill(); p.fill(); Look.edge.setStroke(); p.stroke()
        case .quiet: break
        }
        let color: NSColor = style == .primary ? Look.onMint.withAlphaComponent(a)
                                               : (style == .quiet ? Look.dim : Look.text.withAlphaComponent(a))
        let at: [NSAttributedString.Key: Any] = [.font: NSFont.systemFont(ofSize: 15, weight: .semibold), .foregroundColor: color]
        let sz = (title as NSString).size(withAttributes: at)
        (title as NSString).draw(at: NSPoint(x: bounds.midX - sz.width / 2, y: bounds.midY - sz.height / 2), withAttributes: at)
    }
    override func mouseDown(with event: NSEvent) {
        // 앱이 넣은 클릭(표식·방금 넣은 입력)으로는 누르지 않는다.
        guard enabled, BoxClick.isUser(event, lastPost: 0) else { return }
        action?()
    }
}

/// 고르는 카드(모드·로컬 자리·받아쓰기). 고르면 민트 테두리.
final class OptionCard: FlippedView {
    var selected = false { didSet { needsDisplay = true } }
    var action: (() -> Void)?
    let heading: String, lines: [(String, String)], badge: String?

    init(frame: NSRect, heading: String, lines: [(String, String)], badge: String? = nil) {
        self.heading = heading; self.lines = lines; self.badge = badge
        super.init(frame: frame)
    }
    required init?(coder: NSCoder) { fatalError() }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    override func mouseDown(with event: NSEvent) { if BoxClick.isUser(event, lastPost: 0) { action?() } }

    static func height(width: CGFloat, lines: [(String, String)]) -> CGFloat {
        var h: CGFloat = 18 + 26 + 10
        for (k, v) in lines { h += textHeight(k, v, width - 32) + 8 }
        return h + 12
    }
    static func textHeight(_ k: String, _ v: String, _ w: CGFloat) -> CGFloat {
        attr(k, v).boundingRect(with: NSSize(width: w, height: 1000), options: [.usesLineFragmentOrigin]).height
    }
    static func attr(_ k: String, _ v: String) -> NSAttributedString {
        let s = NSMutableAttributedString(string: k + "  ", attributes: [.font: NSFont.systemFont(ofSize: 14, weight: .semibold), .foregroundColor: Look.mint])
        s.append(NSAttributedString(string: v, attributes: [.font: NSFont.systemFont(ofSize: 15), .foregroundColor: Look.text]))
        return s
    }

    override func draw(_ dirtyRect: NSRect) {
        let r = bounds.insetBy(dx: 1, dy: 1)
        let p = NSBezierPath(roundedRect: r, xRadius: 14, yRadius: 14)
        Look.well.setFill(); p.fill()
        (selected ? Look.mint : Look.edge).setStroke(); p.lineWidth = selected ? 2 : 1; p.stroke()
        // 고름 동그라미
        let c = NSRect(x: bounds.width - 38, y: 20, width: 20, height: 20)
        let cp = NSBezierPath(ovalIn: c); cp.lineWidth = 1.6
        if selected {
            Look.mint.setFill(); cp.fill()
            let ck = NSBezierPath(); ck.move(to: NSPoint(x: c.minX + 5, y: c.midY)); ck.line(to: NSPoint(x: c.minX + 8.5, y: c.maxY - 5.5)); ck.line(to: NSPoint(x: c.maxX - 4.5, y: c.minY + 5.5))
            ck.lineWidth = 2; ck.lineCapStyle = .round; Look.ink.setStroke(); ck.stroke()
        } else { NSColor(white: 1, alpha: 0.3).setStroke(); cp.stroke() }
        (heading as NSString).draw(at: NSPoint(x: 16, y: 18), withAttributes: [.font: NSFont.systemFont(ofSize: 19, weight: .bold), .foregroundColor: Look.text])
        if let badge {
            let at: [NSAttributedString.Key: Any] = [.font: NSFont.systemFont(ofSize: 11, weight: .semibold), .foregroundColor: Look.sky]
            let hw = (heading as NSString).size(withAttributes: [.font: NSFont.systemFont(ofSize: 19, weight: .bold)]).width
            (badge as NSString).draw(at: NSPoint(x: 16 + hw + 10, y: 23), withAttributes: at)
        }
        var y: CGFloat = 18 + 26 + 10
        for (k, v) in lines {
            let h = OptionCard.textHeight(k, v, bounds.width - 32)
            OptionCard.attr(k, v).draw(with: NSRect(x: 16, y: y, width: bounds.width - 32, height: h), options: [.usesLineFragmentOrigin])
            y += h + 8
        }
    }
}

/// 이름 옆에 상태를 쓰고, 색을 구별하기 어려워도 체크·현재 위치를 알아볼 수 있게 한다.
final class PermRow: FlippedView {
    enum State: String { case done = "이미 받았습니다", current = "지금 차례", waiting = "아직", skipped = "건너뜀" }
    let perm: SetupPerm
    let state: State

    init(frame: NSRect, perm: SetupPerm, state: State) {
        self.perm = perm; self.state = state
        super.init(frame: frame)
        setAccessibilityElement(true)
        setAccessibilityRole(.staticText)
        setAccessibilityLabel("\(perm.name) \(state.rawValue). \(perm.why)")
    }
    required init?(coder: NSCoder) { fatalError() }

    override func draw(_ dirtyRect: NSRect) {
        let active = state == .current
        let r = NSBezierPath(roundedRect: bounds.insetBy(dx: 1, dy: 1), xRadius: 12, yRadius: 12)
        (active ? Look.mint.withAlphaComponent(0.11) : Look.well).setFill(); r.fill()
        if active { Look.mint.setStroke(); r.lineWidth = 1.5; r.stroke() }
        let c = NSRect(x: 14, y: bounds.midY - 10, width: 20, height: 20)
        let p = NSBezierPath(ovalIn: c)
        let accent = state == .done || active ? Look.mint : Look.dim
        accent.setStroke(); accent.setFill()
        switch state {
        case .done:
            p.fill()
            let ck = NSBezierPath()
            ck.move(to: NSPoint(x: c.minX + 5, y: c.midY)); ck.line(to: NSPoint(x: c.minX + 8, y: c.midY + 3))
            ck.line(to: NSPoint(x: c.maxX - 5, y: c.minY + 6))
            ck.lineWidth = 2.2; ck.lineCapStyle = .round; Look.ink.setStroke(); ck.stroke()
        case .current:
            p.lineWidth = 2; p.stroke(); NSBezierPath(ovalIn: c.insetBy(dx: 6, dy: 6)).fill()
        case .waiting, .skipped:
            p.lineWidth = 1.3; Look.dim.withAlphaComponent(0.35).setStroke(); p.stroke()
        }
        let title = perm.id == .mic ? "마이크 · 선택" : perm.name
        (title as NSString).draw(at: NSPoint(x: 46, y: 7), withAttributes: [
            .font: NSFont.systemFont(ofSize: 16, weight: active ? .bold : .medium), .foregroundColor: Look.text])
        (perm.why as NSString).draw(at: NSPoint(x: 46, y: 30), withAttributes: [
            .font: NSFont.systemFont(ofSize: 13), .foregroundColor: Look.dim])
        let at: [NSAttributedString.Key: Any] = [.font: NSFont.systemFont(ofSize: 13, weight: .semibold), .foregroundColor: accent]
        let label = state.rawValue as NSString
        label.draw(at: NSPoint(x: bounds.width - 15 - label.size(withAttributes: at).width, y: 9), withAttributes: at)
    }
}

/// 진행 막대.
final class ProgressBar: NSView {
    var fraction: Double = 0 { didSet { needsDisplay = true } }
    override func draw(_ dirtyRect: NSRect) {
        let r = bounds.insetBy(dx: 0.5, dy: 0.5)
        NSColor(white: 1, alpha: 0.10).setFill(); NSBezierPath(roundedRect: r, xRadius: r.height / 2, yRadius: r.height / 2).fill()
        let f = NSRect(x: r.minX, y: r.minY, width: max(r.height, r.width * CGFloat(min(max(fraction, 0), 1))), height: r.height)
        Look.mint.setFill(); NSBezierPath(roundedRect: f, xRadius: r.height / 2, yRadius: r.height / 2).fill()
    }
}

/// 말하기 키 그림(오른쪽 Command).
final class KeyCapView: NSView {
    override func draw(_ dirtyRect: NSRect) {
        let r = bounds.insetBy(dx: 2, dy: 2)
        let base = NSBezierPath(roundedRect: r, xRadius: 12, yRadius: 12)
        NSColor(white: 1, alpha: 0.08).setFill(); base.fill()
        Look.mint.setStroke(); base.lineWidth = 2; base.stroke()
        let at: [NSAttributedString.Key: Any] = [.font: NSFont.systemFont(ofSize: 30, weight: .medium), .foregroundColor: Look.text]
        let s = "⌘" as NSString; let sz = s.size(withAttributes: at)
        s.draw(at: NSPoint(x: r.maxX - sz.width - 14, y: r.maxY - sz.height - 8), withAttributes: at)
        let at2: [NSAttributedString.Key: Any] = [.font: NSFont.systemFont(ofSize: 14, weight: .semibold), .foregroundColor: Look.dim]
        ("command" as NSString).draw(at: NSPoint(x: r.minX + 14, y: r.minY + 10), withAttributes: at2)
        ("오른쪽" as NSString).draw(at: NSPoint(x: r.minX + 14, y: r.maxY - 26), withAttributes: at2)
    }
}

// MARK: 끌어다 놓기

enum DragFeedback {
    case ready, dragging, dropped, failed

    var hint: String {
        switch self {
        case .ready: return "이 아이콘을 끌어다 놓으세요"
        case .dragging: return "목록 위에서 놓으세요"
        case .dropped: return "스위치를 켜 주세요"
        case .failed: return "목록에 다시 놓아 주세요"
        }
    }
}

/// 셋업 창과 도우미가 같은 드래그 소스를 쓴다. 목록에 놓았다는 사실과 권한 승인은 별개다.
final class AppIconDrag: FlippedView, NSDraggingSource {
    var arrow: SettingsWindow.Arrow = .up
    var targetY: CGFloat?   // 큰 아이콘에서 현재 권한 줄을 가리킨다.
    var phase: CGFloat = 0.35 { didSet { needsDisplay = true } }
    var onDrag: ((DragFeedback) -> Void)?
    private var animation: Timer?
    private(set) var dragging = false

    // Finder의 캐시와 관계없이 앱 패키지와 같은 벡터를 쓴다. 끌기에는 실제 앱 URL을 싣는다.
    static let icon = AppIcon.image(144)

    var box: NSRect {
        if targetY != nil { return NSRect(x: 14, y: 32, width: 144, height: 144) }
        return NSRect(x: arrow == .left ? bounds.width - 74 : 12, y: bounds.midY - 31, width: 62, height: 62)
    }

    override func viewDidMoveToWindow() {
        super.viewDidMoveToWindow()
        animation?.invalidate()
        guard window != nil, !NSWorkspace.shared.accessibilityDisplayShouldReduceMotion else { return }
        let timer = Timer(timeInterval: 1 / 24, repeats: true) { [weak self] _ in
            self?.phase = (1 - cos(ProcessInfo.processInfo.systemUptime * 4)) * 0.5
        }
        animation = timer
        RunLoop.main.add(timer, forMode: .common)
    }
    deinit { animation?.invalidate() }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    override func resetCursorRects() { addCursorRect(bounds, cursor: .openHand) }

    override func draw(_ dirtyRect: NSRect) {
        let box = self.box
        let large = targetY != nil
        let radius: CGFloat = large ? 30 : 14
        let card = NSBezierPath(roundedRect: box.insetBy(dx: -6, dy: -6), xRadius: radius, yRadius: radius)
        (dragging ? Look.mint.withAlphaComponent(0.17) : Look.well).setFill(); card.fill()
        card.setLineDash([5, 4], count: 2, phase: 0); card.lineWidth = large ? 2 : 1.4
        Look.mint.withAlphaComponent(0.8).setStroke(); card.stroke()
        Self.icon.draw(in: box, from: .zero, operation: .sourceOver, fraction: dragging ? 0.4 : 1, respectFlipped: true, hints: nil)

        let a = NSBezierPath()
        if arrow == .up {
            let x = box.maxX + 26, y = box.minY + 17 - 14 * phase
            a.move(to: NSPoint(x: x, y: y + 34)); a.line(to: NSPoint(x: x, y: y))
            a.move(to: NSPoint(x: x - 8, y: y + 9)); a.line(to: NSPoint(x: x, y: y)); a.line(to: NSPoint(x: x + 8, y: y + 9))
        } else {
            let d: CGFloat = arrow == .left ? -1 : 1
            let x = (arrow == .left ? box.minX : box.maxX) + d * (14 + 10 * phase)
            let end = x + d * (large ? 44 : 24)
            let y = targetY ?? box.midY
            a.move(to: NSPoint(x: x, y: box.midY))
            a.curve(to: NSPoint(x: end, y: y), controlPoint1: NSPoint(x: x + d * 24, y: box.midY),
                    controlPoint2: NSPoint(x: end - d * 24, y: y))
            a.move(to: NSPoint(x: end - d * 9, y: y - 8)); a.line(to: NSPoint(x: end, y: y)); a.line(to: NSPoint(x: end - d * 9, y: y + 8))
        }
        a.lineWidth = large ? 3.5 : 2.6; a.lineCapStyle = .round; a.lineJoinStyle = .round
        Look.mint.setStroke(); a.stroke()
    }

    override func mouseDown(with event: NSEvent) {}
    override func mouseDragged(with event: NSEvent) {
        guard !dragging, BoxClick.isUser(event, lastPost: 0) else { return }
        let item = NSDraggingItem(pasteboardWriter: Bundle.main.bundleURL as NSURL)
        item.setDraggingFrame(box, contents: Self.icon)
        beginDraggingSession(with: [item], event: event, source: self)
    }
    func draggingSession(_ session: NSDraggingSession, willBeginAt screenPoint: NSPoint) {
        dragging = true; needsDisplay = true
        onDrag?(.dragging)
    }
    func draggingSession(_ s: NSDraggingSession, sourceOperationMaskFor context: NSDraggingContext) -> NSDragOperation {
        context == .outsideApplication ? [.copy, .link, .generic] : []
    }
    func draggingSession(_ s: NSDraggingSession, endedAt p: NSPoint, operation: NSDragOperation) {
        dragging = false; needsDisplay = true
        onDrag?(operation.isEmpty ? .failed : .dropped)
    }
}

/// 설정 창을 가리지 않는 보조 판. 셋업이 뒤로 간 경우에도 다음 권한 칸을 열 수 있다.
final class DragHelper {
    static let height: CGFloat = 144
    private var panel: NSPanel?
    private weak var behind: NSWindow?
    private var lastArrow: SettingsWindow.Arrow?
    private var lastPerm: SetupPerm.ID?
    private var lastFeedback: DragFeedback?
    private weak var icon: AppIconDrag?
    var open: (() -> Void)?
    var drag: ((DragFeedback) -> Void)?

    static func content(perm: SetupPerm, icon: AppIconDrag, width: CGFloat, arrow: SettingsWindow.Arrow,
                        feedback: DragFeedback, open: @escaping () -> Void) -> FlippedView {
        let v = HelperCard(frame: NSRect(x: 0, y: 0, width: width, height: height))
        let compact = width < 300
        icon.arrow = arrow
        let iconOnRight = arrow == .right && !compact
        icon.frame = NSRect(x: compact ? (width - 128) / 2 : (iconOnRight ? width - 132 : 4),
                            y: compact ? 2 : 24, width: 128, height: compact ? 78 : 96)
        let b = SetupButton("\(perm.name) 열기", .secondary, action: open)
        let x: CGFloat = compact ? 4 : (iconOnRight ? 12 : 134)
        let w = width - (compact ? 8 : 146)
        b.frame = NSRect(x: x + (w - b.frame.width) / 2, y: compact ? 105 : 86, width: b.frame.width, height: compact ? 30 : 36)
        let hint = compact && feedback == .ready ? "목록에 놓으세요" : feedback.hint
        let l = NSTextField(labelWithString: hint)
        l.font = .systemFont(ofSize: compact ? 13 : 15, weight: .semibold)
        l.textColor = feedback == .failed ? Look.coral : Look.text
        l.alignment = .center
        l.frame = NSRect(x: x, y: compact ? 82 : 25, width: w, height: 21)
        v.addSubview(icon); v.addSubview(l); v.addSubview(b)
        v.hint = l
        if !compact {
            let note = NSTextField(labelWithString: feedback == .dropped ? "암호나 Touch ID를 물을 수 있습니다" : "+ 단추로 골라도 됩니다")
            note.font = .systemFont(ofSize: 12); note.textColor = Look.dim; note.alignment = .center
            note.frame = NSRect(x: x, y: 52, width: w, height: 20)
            v.addSubview(note)
        }
        return v
    }

    final class HelperCard: FlippedView {
        weak var hint: NSTextField?
        override func draw(_ dirtyRect: NSRect) { Look.fillCard(bounds.insetBy(dx: 1, dy: 1), radius: 14, shadow: false) }
    }

    func follow(settings: CGRect, setup: NSWindow, perm: SetupPerm, feedback: DragFeedback) {
        let screens = NSScreen.screens
        guard let primary = screens.first else { return }
        let pl = SettingsWindow.place(settings: settings, setup: setup.frame, screens: screens.map(\.visibleFrame),
                                      primaryHeight: primary.frame.height)
        if panel == nil {
            let p = NSPanel(contentRect: pl.frame, styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
            p.isOpaque = false; p.backgroundColor = .clear; p.hasShadow = true
            p.isFloatingPanel = true; p.level = .floating; p.hidesOnDeactivate = false; p.isReleasedWhenClosed = false
            p.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .canJoinAllApplications, .ignoresCycle]
            panel = p
        }
        guard let p = panel else { return }
        if let free = pl.setup {
            if setup.frame != free { setup.setFrameOrigin(free.origin) }
            restore()
        } else if behind == nil {
            setup.orderBack(nil)
            behind = setup
        }
        // 드래그 도중 원본 뷰를 교체하면 AppKit이 드래그를 끝낼 수 있다.
        if feedback == .dragging && icon?.dragging == true {
            (p.contentView as? HelperCard)?.hint?.stringValue = feedback.hint
            return
        }
        if lastArrow != pl.arrow || lastPerm != perm.id || p.frame.width != pl.frame.width || lastFeedback != feedback {
            let source = AppIconDrag(frame: .zero)
            p.contentView = Self.content(perm: perm, icon: source, width: pl.frame.width, arrow: pl.arrow,
                                         feedback: feedback, open: { [weak self] in self?.open?() })
            source.onDrag = drag
            icon = source
            lastArrow = pl.arrow; lastPerm = perm.id; lastFeedback = feedback
        }
        if p.frame != pl.frame { p.setFrame(pl.frame, display: true) }
        if !p.isVisible { p.orderFrontRegardless() }
    }
    private func restore() {
        behind?.orderFrontRegardless()
        behind = nil
    }
    func hide(restoreSetup: Bool = true) {
        if lastPerm != nil {
            panel?.orderOut(nil)
            panel?.contentView = nil
            lastPerm = nil
        }
        if restoreSetup { restore() } else { behind = nil }
    }
}

// MARK: 쪽 만들기

/// 셋업 쪽을 만든다. 상태는 SetupController 가 넣는다. 보드도 같은 함수를 부른다.
enum SetupPages {
    static let steps = SetupStep.allCases.filter { $0 != .move && $0 != .done }
    static func index(_ s: SetupStep) -> Int { steps.firstIndex(of: s) ?? 0 }

    static func move(path: String, reveal: @escaping () -> Void, quit: @escaping () -> Void) -> SetupPage {
        let p = SetupPage(step: -1, of: 0)
        p.space(20)
        p.title("먼저 Applications 폴더로 옮겨 주세요")
        p.lead("지금 앱이 디스크 이미지나 내려받기 폴더에서 열렸습니다. 이 자리에서는 macOS가 권한을 기억하지 못합니다.")
        p.text("1. 이 앱을 끝냅니다.", size: 16)
        p.text("2. 디스크 이미지 창에서 \(SetupLook.appName)를 Applications 폴더로 끌어다 놓습니다.", size: 16)
        p.text("3. Applications 폴더에서 \(SetupLook.appName)를 다시 엽니다.", size: 16, after: 18)
        p.text("지금 자리: \(shortPath(path))", size: 13, color: Look.dim)
        p.buttons([SetupButton("Finder에서 보기", action: reveal), SetupButton("끝내기", .primary, action: quit)])
        return p
    }

    /// 로컬 모드의 잘하는 정도. LOCAL_MODEL.md 값이 models.json 에 들어오기 전에는 「시험 중」.
    static var localSkill: String {
        let m = ModelCatalog.shared?.local_models.first { $0.measured }
        return m.map { "\($0.name): \($0.about)" } ?? "시험 중입니다. 잰 값이 나오면 여기에 적습니다."
    }

    static func mode(selected: String?, choose: @escaping (String) -> Void, next: @escaping () -> Void) -> SetupPage {
        let p = SetupPage(step: index(.mode), of: steps.count)
        p.space(12)
        p.title("어떻게 쓸까요?")
        p.lead("두 가지 중 하나를 고르세요. 나중에 메뉴 막대에서 바꿀 수 있습니다.")
        let w = (SetupLook.width - 14) / 2
        let a: [(String, String)] = [("필요한 것", "ChatGPT 계정과 Codex. 로그인은 브라우저에서 직접 합니다."),
                                     ("화면이 가는 곳", "판단할 때마다 화면 그림이 OpenAI로 갑니다."),
                                     ("잘하는 정도", "과제 10개를 3번씩, 30번 모두 해냈습니다(2026-12-27 측정).")]
        let b: [(String, String)] = [("필요한 것", "이 맥에서 모델을 돌리거나, 다른 컴퓨터의 모델 서버 주소."),
                                     ("화면이 가는 곳", "OpenAI로 가지 않습니다. 이 맥이나 고른 서버 안에서만 봅니다."),
                                     ("잘하는 정도", localSkill)]
        let h = max(OptionCard.height(width: w, lines: a), OptionCard.height(width: w, lines: b))
        let ca = OptionCard(frame: NSRect(x: SetupLook.pad, y: p.y, width: w, height: h), heading: "ChatGPT로 쓰기", lines: a)
        let cb = OptionCard(frame: NSRect(x: SetupLook.pad + w + 14, y: p.y, width: w, height: h), heading: "로컬로 쓰기", lines: b)
        ca.selected = selected == "chatgpt"; cb.selected = selected == "local"
        ca.action = { choose("chatgpt") }; cb.action = { choose("local") }
        p.addSubview(ca); p.addSubview(cb)
        p.y += h + 12
        let nb = SetupButton("다음", .primary, action: next); nb.enabled = selected != nil
        p.footnote("작업 중에는 모드를 바꾸지 않습니다.")
        p.buttons([nb])
        return p
    }

    static func perms(granted: Set<SetupPerm.ID>, skipMic: Bool, returning: Bool, opened: Bool,
                      feedback: DragFeedback, drag: @escaping (DragFeedback) -> Void, open: @escaping () -> Void,
                      relaunch: @escaping () -> Void, askMic: @escaping () -> Void,
                      skip: @escaping () -> Void, next: @escaping () -> Void) -> SetupPage {
        let p = SetupPage(step: index(.perms), of: steps.count)
        let current = SetupPerm.current(granted: granted, skipMic: skipMic)
        let top: CGFloat = 132, pitch: CGFloat = 62
        let left: CGFloat = 286
        for (i, perm) in SetupPerm.all.enumerated() {
            let state: PermRow.State = granted.contains(perm.id) ? .done : perm.id == current ? .current :
                (perm.id == .mic && skipMic ? .skipped : .waiting)
            let rect = NSRect(x: left, y: top + CGFloat(i) * pitch, width: SetupLook.size.width - SetupLook.pad - left, height: 56)
            p.addSubview(PermRow(frame: rect, perm: perm, state: state))
        }
        p.y = 44
        if let id = current, id != .mic {
            let perm = SetupPerm.get(id)
            let title = p.text(feedback.hint, size: 27, weight: .bold, color: feedback == .failed ? Look.coral : Look.text, after: 8)
            p.lead(feedback == .dropped ? "‘\(perm.name)’ 목록에서 \(SetupLook.permissionName)를 찾으세요."
                   : "시스템 설정의 ‘\(perm.name)’ 목록에 놓고 스위치를 직접 켜 주세요.")
            let icon = AppIconDrag(frame: NSRect(x: SetupLook.pad, y: top, width: 240, height: 188))
            icon.arrow = .right
            icon.targetY = CGFloat(SetupPerm.all.firstIndex { $0.id == id } ?? 0) * pitch + 28
            icon.onDrag = { state in
                title.stringValue = state.hint
                drag(state)
            }
            icon.toolTip = "\(SetupLook.appName) 앱을 ‘\(perm.name)’ 목록으로 끌기"
            p.addSubview(icon)
            p.y = top + 196
            p.text(SetupLook.permissionName, size: 16, weight: .semibold, x: SetupLook.pad, width: 172).alignment = .center
            var buttons: [SetupButton] = []
            if opened || feedback != .ready {
                p.y = 391
                p.text("+ 단추로 골라도 됩니다. 스위치를 켤 때 암호나 Touch ID를 물을 수 있습니다.", size: 13, color: Look.dim, after: 4)
                if perm.needsRelaunch {
                    p.text("macOS가 물으면 ‘종료 후 다시 열기’를 선택하세요.", size: 13, color: Look.sky)
                    buttons.append(SetupButton("다시 켜기", .quiet, action: relaunch))
                } else if id == .accessibility {
                    p.text("macOS 버전에 따라 ‘기기 제어 및 데이터 접근’으로 표시됩니다.", size: 13, color: Look.sky)
                }
            }
            let button = SetupButton("시스템 설정 열기", .primary, action: open)
            button.setFrameSize(NSSize(width: 208, height: 44))
            p.buttons(buttons + [button])
        } else {
            let mic = current == .mic
            p.title(mic ? "마이크를 사용할까요?" : "이미 모두 받았습니다")
            p.lead(mic ? "글로만 지시하려면 건너뛰세요." : "필수 권한 세 가지가 모두 켜져 있습니다.")
            let symbol = NSImage(systemSymbolName: mic ? "mic.fill" : "checkmark.circle.fill", accessibilityDescription: nil)
            let image = NSImageView(frame: NSRect(x: SetupLook.pad + 28, y: top + 57, width: 126, height: 126))
            image.image = symbol; image.imageScaling = .scaleProportionallyUpOrDown
            image.contentTintColor = Look.mint
            p.addSubview(image)
            if mic {
                p.buttons([SetupButton("건너뛰기", .quiet, action: skip), SetupButton("마이크 허용", .primary, action: askMic)])
            } else {
                p.buttons([SetupButton(returning ? "시작하기" : "다음", .primary, action: next)])
            }
        }
        return p
    }

    // 모델 준비
    struct CodexInfo { let path: String?; let state: CodexCheck.State?; let loggingIn: Bool }
    static func modelChatGPT(_ c: CodexInfo, login: @escaping () -> Void, recheck: @escaping () -> Void,
                             getCodex: @escaping () -> Void, next: @escaping () -> Void) -> SetupPage {
        let p = SetupPage(step: index(.model), of: steps.count)
        p.space(12)
        p.title("Codex 확인")
        p.lead("ChatGPT 모드는 이 맥의 Codex로 판단합니다. 로그인은 브라우저에서 직접 합니다. 이 앱은 비밀번호나 토큰을 묻지도 읽지도 않습니다.")
        let found = c.path != nil
        p.text("\(found ? "✓" : "✗")  Codex \(found ? "찾음" : "없음")", size: 16, weight: .semibold, color: found ? Look.text : Look.coral, after: 4)
        if let path = c.path { p.text(shortPath(path), size: 13, color: Look.dim, x: SetupLook.pad + 22, after: 14) }
        else { p.text("ChatGPT 데스크톱 앱을 설치하면 Codex가 함께 들어옵니다. 설치한 뒤 「다시 확인」을 누르세요.", size: 15, color: Look.dim, x: SetupLook.pad + 22, after: 14) }
        if found {
            let st: String, col: NSColor
            switch c.state {
            case .loggedIn?: st = "✓  로그인됨"; col = Look.text
            case .loggedOut?: st = "✗  로그인 안 됨"; col = Look.coral
            case .unknown(let w)?: st = "?  확인 못 함 (\(w))"; col = Look.sky
            default: st = "…  확인 중"; col = Look.dim
            }
            p.text(st, size: 16, weight: .semibold, color: col, after: 4)
            if c.loggingIn { p.text("브라우저에서 로그인을 마치면 저절로 바뀝니다.", size: 15, color: Look.sky, x: SetupLook.pad + 22) }
        }
        var bs = [SetupButton("다시 확인", action: recheck)]
        if !found { bs.insert(SetupButton("설치 안내 열기", action: getCodex), at: 0) }
        else if c.state != .loggedIn { bs.append(SetupButton("브라우저로 로그인", action: login)) }
        let nb = SetupButton("다음", .primary, action: next); nb.enabled = c.state == .loggedIn
        bs.append(nb)
        p.buttons(bs)
        return p
    }

    struct LocalInfo {
        let whereTo: String?; let server: String; let testResult: String?; let models: [LocalModel]
        let ramGB: Double; let diskGB: Double; let consent: Bool
    }
    static func modelLocal(_ l: LocalInfo, serverField: NSTextField, choose: @escaping (String) -> Void,
                           test: @escaping () -> Void, next: @escaping () -> Void) -> SetupPage {
        let p = SetupPage(step: index(.model), of: steps.count)
        p.space(12)
        p.title("로컬 모델 준비")
        p.lead("화면 그림은 OpenAI로 가지 않습니다. 막히면 「모르겠다」로 끝내고, ChatGPT로 넘기지 않습니다.")
        let w = (SetupLook.width - 14) / 2
        let ready = l.models.filter { $0.status != "placeholder" }
        let a: [(String, String)] = [("이 맥", String(format: "메모리 %.0f GB · 빈 디스크 %.0f GB", l.ramGB, l.diskGB)),
                                     ("모델", ready.isEmpty ? "아직 준비된 모델이 없습니다. 목록이 나오면 크기·출처·라이선스를 보여 드리고 동의를 받은 뒤 받습니다." : ready.map { "\($0.name)\($0.measured ? "" : " (재지 않음)")" }.joined(separator: ", "))]
        let b: [(String, String)] = [("필요한 것", "같은 망의 컴퓨터에서 도는 OpenAI 호환 서버 주소(…/v1)."),
                                     ("화면이 가는 곳", "그 컴퓨터로 갑니다. 믿을 수 있는 내 컴퓨터만 넣으세요.")]
        let h = max(OptionCard.height(width: w, lines: a), OptionCard.height(width: w, lines: b))
        let ca = OptionCard(frame: NSRect(x: SetupLook.pad, y: p.y, width: w, height: h), heading: "이 맥에서 돌리기", lines: a)
        let cb = OptionCard(frame: NSRect(x: SetupLook.pad + w + 14, y: p.y, width: w, height: h), heading: "다른 컴퓨터의 서버", lines: b)
        ca.selected = l.whereTo == "this_mac"; cb.selected = l.whereTo == "server"
        ca.action = { choose("this_mac") }; cb.action = { choose("server") }
        p.addSubview(ca); p.addSubview(cb)
        p.y += h + 16
        var ok = false
        if l.whereTo == "server" {
            serverField.frame = NSRect(x: SetupLook.pad, y: p.y, width: SetupLook.width - 130, height: 32)
            serverField.placeholderString = "http://192.168.0.10:8080/v1"
            SetupPages.darkField(serverField)
            if serverField.stringValue.isEmpty { serverField.stringValue = l.server }
            p.addSubview(serverField)
            let tb = SetupButton("연결 시험", action: test)
            tb.setFrameOrigin(NSPoint(x: SetupLook.pad + SetupLook.width - 118, y: p.y - 2)); p.addSubview(tb)
            p.y += 40
            if let r = l.testResult { p.text(r, size: 15, color: r.hasPrefix("✓") ? Look.mint : Look.coral) }
            ok = l.testResult?.hasPrefix("✓") ?? false
        } else if l.whereTo == "this_mac" {
            p.text(ready.isEmpty ? "이 맥에서 돌릴 모델은 다음 판에서 넣습니다. 지금은 「다른 컴퓨터의 서버」를 쓰거나, ChatGPT 모드로 시작하세요."
                                 : "모델을 고르면 크기·출처·라이선스를 보여 드립니다.", size: 13, color: Look.sky)
            ok = !ready.isEmpty && l.consent
        }
        let nb = SetupButton("다음", .primary, action: next); nb.enabled = ok
        p.buttons([nb])
        return p
    }

    struct VoiceInfo { let found: VoicePlace.Found; let model: VoiceModel?; let choice: String?; let consent: Bool
        let downloading: Bool; let fraction: Double; let error: String? }
    static func voice(_ v: VoiceInfo, choose: @escaping (String) -> Void, toggleConsent: @escaping () -> Void,
                      download: @escaping () -> Void, cancel: @escaping () -> Void, next: @escaping () -> Void) -> SetupPage {
        let p = SetupPage(step: index(.voice), of: steps.count)
        p.space(12)
        p.title("받아쓰기")
        p.lead("말로 지시하려면 받아쓰기 모델이 필요합니다. 소리는 이 맥 안에서만 글로 바뀝니다.")
        let w = SetupLook.width
        var cards: [(String, String, [(String, String)])] = []
        switch v.found {
        case .murdicEngine, .murdicModel:
            cards.append(("murdic", "머딕과 같이 쓰기", [("찾음", v.found == .murdicEngine ? "켜져 있는 머딕 엔진을 같이 씁니다. 모델을 하나 더 올리지 않습니다." : "이 맥에 있는 머딕 받아쓰기 모델을 읽기만 합니다.")]))
        case .own:
            cards.append(("own", "받아 둔 모델 쓰기", [("찾음", "이 앱 폴더에 받아 둔 모델을 씁니다.")]))
        case .none:
            if let m = v.model {
                cards.append(("own", "받아쓰기 모델 받기", [("크기", sizeText(m.totalBytes)), ("출처", m.source), ("라이선스", m.license + " · revision " + String(m.revision.prefix(7)))]))
            }
        }
        cards.append(("text_only", "글로만 쓰기", [("쓰는 법", "메뉴 막대의 「글로 지시하기…」에 적습니다. 마이크가 필요 없습니다.")]))
        for (id, head, lines) in cards {
            let h = OptionCard.height(width: w, lines: lines)
            let c = OptionCard(frame: NSRect(x: SetupLook.pad, y: p.y, width: w, height: h), heading: head, lines: lines)
            c.selected = v.choice == id; c.action = { choose(id) }
            p.addSubview(c); p.y += h + 10
        }
        var ok = v.choice != nil
        if v.choice == "own" && v.found == .none {
            ok = false
            if v.downloading || v.fraction > 0 {
                let bar = ProgressBar(frame: NSRect(x: SetupLook.pad, y: p.y + 4, width: SetupLook.width, height: 10))
                bar.fraction = v.fraction; p.addSubview(bar); p.y += 22
                let got = Int64(Double(v.model?.totalBytes ?? 0) * v.fraction)
                p.text("\(sizeText(got)) / \(sizeText(v.model?.totalBytes ?? 0))\(v.downloading ? "" : " · 멈춤 (다시 받으면 이어 받습니다)")", size: 13, color: Look.dim)
            } else {
                let box = OptionCard.attr(v.consent ? "☑" : "☐", "위 크기·출처·라이선스를 확인했고 받는 데 동의합니다.")
                let l = NSTextField(labelWithAttributedString: box); l.frame = NSRect(x: SetupLook.pad, y: p.y, width: SetupLook.width, height: 20)
                let hit = SetupButton("", .quiet, action: toggleConsent); hit.frame = l.frame
                p.addSubview(l); p.addSubview(hit); p.y += 26
            }
            if let e = v.error { p.text(e, size: 13, color: Look.coral) }
        }
        var bs: [SetupButton] = []
        if v.choice == "own" && v.found == .none {
            if v.downloading { bs.append(SetupButton("취소", action: cancel)) }
            else { let d = SetupButton(v.fraction > 0 ? "이어 받기" : "받기", action: download); d.enabled = v.consent; bs.append(d) }
        }
        let nb = SetupButton("다음", .primary, action: next); nb.enabled = ok
        bs.append(nb)
        p.buttons(bs)
        return p
    }

    static func tryit(textOnly: Bool, connected: Bool, mode: String, finish: @escaping () -> Void) -> SetupPage {
        let p = SetupPage(step: index(.tryit), of: steps.count)
        p.space(12)
        p.title("첫 지시 해 보기")
        p.lead(textOnly ? "메뉴 막대의 바다풀 아이콘 › 「글로 지시하기…」에 아래 예를 적어 보세요."
                        : "오른쪽 Command 키를 누른 채로 말하고, 다 말했으면 떼세요.")
        if !textOnly {
            let k = KeyCapView(frame: NSRect(x: SetupLook.pad, y: p.y, width: 150, height: 96)); p.addSubview(k)
            let l = NSTextField(wrappingLabelWithString: "누르는 동안 듣고, 떼면 보냅니다.\n멈추려면 Esc를 두 번 누르세요.")
            l.font = .systemFont(ofSize: 16); l.textColor = Look.text
            l.frame = NSRect(x: SetupLook.pad + 170, y: p.y + 22, width: SetupLook.width - 170, height: 52); p.addSubview(l)
            p.y += 112
        }
        p.text("해 볼 말", size: 13, weight: .semibold, color: Look.mint, after: 4)
        p.text("「계산기 열어 줘」", size: 26, weight: .bold, after: 4)
        p.text("앱 하나를 여는 것뿐이라 다른 파일이나 창을 바꾸지 않습니다.", size: 15, color: Look.dim, after: 16)
        p.text("\(connected ? "✓  준비됨" : "…  준비 중") · 모드: \(mode == "local" ? "로컬" : "ChatGPT")", size: 15,
               color: connected ? Look.mint : Look.sky)
        p.buttons([SetupButton("끝", .primary, action: finish)])
        return p
    }

    /// 어두운 입력 칸: 카드와 같은 바탕, 따뜻한 흰 글자, 흐린 자리 글.
    static func darkField(_ f: NSTextField) {
        if !(f.cell is PaddedFieldCell) {
            let c = PaddedFieldCell(textCell: f.stringValue); c.isEditable = true; c.isSelectable = true; c.isScrollable = true
            f.cell = c
        }
        f.isBordered = false; f.isBezeled = false; f.focusRingType = .none
        f.drawsBackground = true
        f.backgroundColor = NSColor(srgbRed: 0.16, green: 0.20, blue: 0.23, alpha: 1)
        f.textColor = Look.text; f.font = .systemFont(ofSize: 15)
        f.wantsLayer = true; f.layer?.cornerRadius = 8; f.layer?.borderWidth = 1
        f.layer?.borderColor = NSColor(white: 1, alpha: 0.18).cgColor
        if let ph = f.placeholderString {
            f.placeholderAttributedString = NSAttributedString(string: ph, attributes: [.foregroundColor: Look.dim, .font: NSFont.systemFont(ofSize: 15)])
        }
        (f.cell as? NSTextFieldCell)?.usesSingleLineMode = true
    }

    static func otherRunning(_ others: [OtherInstance.Proc], recheck: @escaping () -> Void) -> SetupPage {
        let p = SetupPage(step: -1, of: 0)
        p.space(20)
        p.title(others.contains(where: \.legacy) ? "옛 앱을 먼저 끝내 주세요" : "다른 \(SetupLook.appName)가 켜져 있습니다")
        p.lead("두 앱이 말하기 키에 함께 반응하지 않도록 이 앱은 기다리고 있습니다.")
        p.text("실행 중인 앱: " + others.map(\.name).joined(separator: ", "), size: 16, weight: .semibold, after: 14)
        p.text("1. 먼저 켠 앱의 메뉴 막대 아이콘을 누르고 끝내기를 고릅니다.", size: 16)
        p.text("2. 여기 「다시 확인」을 누릅니다.", size: 16, after: 14)
        p.text("이 앱은 다른 앱을 끄지 않습니다.", size: 14, color: Look.dim)
        p.buttons([SetupButton("다시 확인", .primary, action: recheck)])
        return p
    }

    static func shortPath(_ p: String) -> String {
        let h = NSHomeDirectory()
        return p.hasPrefix(h) ? "~" + p.dropFirst(h.count) : p
    }
}

/// 안쪽 여백(왼쪽·오른쪽 10pt)과 세로 가운데 맞춤을 주는 입력 칸.
final class PaddedFieldCell: NSTextFieldCell {
    static let padX: CGFloat = 10
    func centered(_ r: NSRect) -> NSRect {
        var x = r.insetBy(dx: PaddedFieldCell.padX, dy: 0)
        let h = ceil((font ?? .systemFont(ofSize: 15)).boundingRectForFont.height)
        if h < r.height { x.origin.y = r.minY + floor((r.height - h) / 2); x.size.height = h }
        return x
    }
    override func drawingRect(forBounds r: NSRect) -> NSRect { centered(super.drawingRect(forBounds: r)) }
    override func titleRect(forBounds r: NSRect) -> NSRect { centered(super.titleRect(forBounds: r)) }
    override func edit(withFrame r: NSRect, in v: NSView, editor t: NSText, delegate d: Any?, event e: NSEvent?) {
        super.edit(withFrame: centered(r), in: v, editor: t, delegate: d, event: e)
    }
    override func select(withFrame r: NSRect, in v: NSView, editor t: NSText, delegate d: Any?, start s: Int, length l: Int) {
        super.select(withFrame: centered(r), in: v, editor: t, delegate: d, start: s, length: l)
    }
}
