import AppKit

/// 화면 상자(이름표·상태 띠·결과 창·확인 창)가 같이 쓰는 모양.
/// 짙은 먹색 카드 + 따뜻한 흰 글자 + 민트 강조. 글꼴은 시스템 글꼴. 크기는 설정 ui_scale 로 한 번에 바꾼다.
enum Look {
    static let minScale: CGFloat = 0.8, maxScale: CGFloat = 1.6
    static func clampScale(_ v: Double) -> CGFloat { min(max(CGFloat(v.isFinite ? v : 1), minScale), maxScale) }
    static var scale: CGFloat { clampScale(Config.shared.ui_scale) }

    static func rgb(_ hex: Int) -> NSColor {
        NSColor(srgbRed: CGFloat(hex >> 16 & 255) / 255, green: CGFloat(hex >> 8 & 255) / 255,
                blue: CGFloat(hex & 255) / 255, alpha: 1)
    }

    static let ink = rgb(0x12181c)
    static let text = rgb(0xf7f2e8)
    static let dim = rgb(0xbcc9ce)
    static let mint = rgb(0x7fe3d0)
    static let coral = rgb(0xff998f)
    static let sky = rgb(0x8cc2ff)
    static let edge = rgb(0x3a494f)
    static let well = rgb(0x20292e)
    static let onMint = rgb(0x102329)
    static let info = rgb(0x193c3c)
    static let notice = rgb(0xa8f8e6)

    static func font(_ size: CGFloat, _ weight: NSFont.Weight = .regular) -> NSFont { .systemFont(ofSize: round(size * scale * 2) / 2, weight: weight) }
    static func s(_ v: CGFloat) -> CGFloat { round(v * scale) }

    /// show_in_recording 이 켜져 있으면 화면 녹화에 찍히게(.readOnly), 아니면 빠지게(.none).
    /// 모델이 보는 화면은 이 값과 상관없이 Capture 가 자기 앱을 빼서 찍는다(Capture.selfOnly).
    static func sharing(_ showInRecording: Bool) -> NSWindow.SharingType { showInRecording ? .readOnly : .none }
    static var sharing: NSWindow.SharingType { sharing(Config.shared.show_in_recording) }

    /// 둥근 먹색 상자 하나를 그린다(그림자·테두리 포함). 뒤집히지 않은 좌표.
    static func fillCard(_ r: NSRect, radius: CGFloat, shadow: Bool = true) {
        let path = NSBezierPath(roundedRect: r, xRadius: radius, yRadius: radius)
        if shadow {
            NSGraphicsContext.saveGraphicsState()
            let sh = NSShadow(); sh.shadowBlurRadius = s(14); sh.shadowOffset = NSSize(width: 0, height: -s(3))
            sh.shadowColor = NSColor(white: 0, alpha: 0.30); sh.set()
            ink.setFill(); path.fill()
            NSGraphicsContext.restoreGraphicsState()
        } else { ink.setFill(); path.fill() }
        edge.setStroke(); path.lineWidth = 1
        NSBezierPath(roundedRect: r.insetBy(dx: 0.5, dy: 0.5), xRadius: radius - 0.5, yRadius: radius - 0.5).stroke()
    }

    /// 닫기 X(동그라미 안의 ×). active=false 면 흐리게(작업 중이라 눌리지 않을 때).
    static func drawClose(_ r: NSRect, active: Bool) {
        let a: CGFloat = active ? 1 : 0.45
        well.withAlphaComponent(a).setFill(); NSBezierPath(ovalIn: r).fill()
        edge.withAlphaComponent(a).setStroke(); NSBezierPath(ovalIn: r).stroke()
        let k = r.width * 0.21
        let p = NSBezierPath()
        p.move(to: NSPoint(x: r.midX - k, y: r.midY - k)); p.line(to: NSPoint(x: r.midX + k, y: r.midY + k))
        p.move(to: NSPoint(x: r.midX - k, y: r.midY + k)); p.line(to: NSPoint(x: r.midX + k, y: r.midY - k))
        p.lineWidth = max(1.6, r.width * 0.075); p.lineCapStyle = .round
        text.withAlphaComponent(a).setStroke(); p.stroke()
    }
}

/// 상자를 누른 것이 사람인지. 앱이 만든 클릭(HEJO 표식·이 앱 프로세스·앱 입력 0.3초 안)으로는 닫히지 않는다.
/// 판정은 확인 창 GuardedButton 과 같은 함수를 쓴다.
enum BoxClick {
    static func isUser(_ ev: NSEvent?, lastPost: Double, at t: Double = now()) -> Bool {
        !GuardedButton.isFromApp(ev, lastPost: lastPost, at: t)
    }
}

/// 키 초점을 갖지 않는 떠 있는 상자 창(이름표·상태 띠).
final class BoxPanel: NSPanel {
    override var canBecomeKey: Bool { false }
    override var canBecomeMain: Bool { false }

    static func make(_ frame: NSRect) -> BoxPanel {
        let p = BoxPanel(contentRect: frame, styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
        p.isOpaque = false; p.backgroundColor = .clear; p.hasShadow = false
        p.hidesOnDeactivate = false
        p.isFloatingPanel = true
        p.becomesKeyOnlyIfNeeded = true
        p.isReleasedWhenClosed = false
        p.collectionBehavior = [.canJoinAllSpaces, .stationary, .ignoresCycle, .fullScreenAuxiliary]
        p.sharingType = Look.sharing
        return p
    }
}

/// 누르면 동작하는 작은 그림 단추(닫기 X·복사). 키보드로는 누를 수 없고, 앱이 만든 클릭은 무시한다.
final class TapView: NSView {
    enum Kind { case close, pill(String) }
    var kind: Kind
    var active = true { didSet { needsDisplay = true } }
    var lastPost: () -> Double = { 0 }
    var action: (() -> Void)?
    private(set) var ignored = 0

    init(_ kind: Kind, frame: NSRect) { self.kind = kind; super.init(frame: frame) }
    required init?(coder: NSCoder) { fatalError() }
    override var acceptsFirstResponder: Bool { false }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }

    override func draw(_ dirtyRect: NSRect) {
        switch kind {
        case .close: Look.drawClose(bounds.insetBy(dx: 1, dy: 1), active: active)
        case .pill(let t):
            let r = bounds.insetBy(dx: 0.5, dy: 0.5)
            let p = NSBezierPath(roundedRect: r, xRadius: r.height / 2, yRadius: r.height / 2)
            Look.well.setFill(); p.fill()
            Look.edge.setStroke(); p.stroke()
            let at: [NSAttributedString.Key: Any] = [.font: Look.font(15, .semibold), .foregroundColor: Look.text]
            let sz = (t as NSString).size(withAttributes: at)
            let d = Look.s(16), gap = Look.s(6)
            let x = bounds.midX - (d + gap + sz.width) / 2
            Mark.copy.draw(in: NSRect(x: x, y: bounds.midY - d / 2, width: d, height: d), color: Look.text)
            (t as NSString).draw(at: NSPoint(x: x + d + gap, y: bounds.midY - sz.height / 2), withAttributes: at)
        }
    }

    /// 시험과 mouseDown 이 같이 쓴다. 눌렸으면 true.
    @discardableResult
    func press(_ ev: NSEvent?, at t: Double = now()) -> Bool {
        guard active, BoxClick.isUser(ev, lastPost: lastPost(), at: t) else { ignored += 1; return false }
        action?(); return true
    }
    override func mouseDown(with event: NSEvent) { press(event) }
}

/// 뷰 하나를 그림으로(화면에 띄우지 않는다). 보드·시험용.
extension NSView {
    func snapshot(scale: CGFloat = 2) -> CGImage? {
        layoutSubtreeIfNeeded()
        guard let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: Int(bounds.width * scale), pixelsHigh: Int(bounds.height * scale),
                                         bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
                                         colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0) else { return nil }
        rep.size = bounds.size
        cacheDisplay(in: bounds, to: rep)
        return rep.cgImage
    }
}

/// 답 상자(이름표·결과 창·짧은 알림)를 함께 다룬다.
/// - 작업 중(working)에는 모두 클릭을 통과시키고, Esc 한 번으로도 닫지 않는다(두 번은 멈춤).
/// - 작업이 끝나면 X·누르기·Esc 한 번으로 닫힌다.
/// - 새 작업의 첫 묶음이 실행되기 전에 앞 답 상자를 모두 닫는다.
final class Boxes {
    let ink: InkOverlay, result: ResultWindow, hud: StatusHUD
    /// 테두리 덧그림(App 이 붙인다). Esc 한 번·닫기로 같이 지운다.
    var marks: BoxOverlay?
    private(set) var working = false
    /// 브레인이 알린 상태(status). idle 이 아니면 일하는 중. 끊기거나 새로 붙으면 idle 로 되돌린다.
    var brainState = "idle"
    /// 브레인 말고 일하는 중인지(실행 줄이 돎·녹음 중).
    var localBusy: () -> Bool = { false }
    init(ink: InkOverlay, result: ResultWindow, hud: StatusHUD) { self.ink = ink; self.result = result; self.hud = hud }

    func refresh() { setWorking(localBusy() || brainState != "idle") }

    /// 브레인이 끊기거나 새로 붙었다(메인 스레드). 기다리던 상태를 버려, 상자가 클릭·Esc 를 다시 받게 한다.
    /// 상태 띠의 일하는 중 글(생각 중 등)은 지우고, 시간 정한 알림(끝·실패)은 남긴다.
    func brainReset(_ why: String) {
        if brainState != "idle" { log("브레인 \(why): 상태 \(brainState) → idle") }
        brainState = "idle"
        if hud.visible, !hud.timed, hud.lastShown?.kind.working == true { hud.hide() }
        refresh()
    }

    /// 말을 보낸 뒤. 브레인에 안 붙어 있으면 기다리지 않고 실패 알림 8초.
    func sentAudio(connected: Bool) {
        if connected { brainState = "thinking"; hud.show("생각 중…", kind: .thinking) }
        else { brainState = "idle"; hud.show("브레인에 연결되지 않음", kind: .fail, for: 8) }
        refresh()
    }

    func setWorking(_ w: Bool) {
        working = w
        ink.interactive = !w; result.interactive = !w; hud.interactive = !w
    }

    /// Esc 한 번으로 닫을 것이 있는지. 일하는 중이면 false(그때 Esc 는 멈춤 두 번에만 쓴다).
    var canDismiss: Bool { !working && (ink.visibleText != nil || result.isOpen || (hud.visible && hud.timed) || (marks?.visible ?? false)) }

    func dismissAll() {
        log("상자: Esc 로 닫음")
        ink.clear(); result.close(); marks?.clear("Esc")
        if hud.timed { hud.hide() }
    }

    /// 묶음이 실행되기 전에 부른다(메인 스레드, enqueue 앞). 작업이 바뀌었으면 앞 답 상자를 닫는다.
    func beginBatch(task: String) {
        setWorking(true)
        let isNew = ink.currentTask != task
        ink.noteTask(task)
        if isNew && result.isOpen { log("새 작업: 결과 창 닫음"); result.close() }
    }
}
