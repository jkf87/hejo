import AppKit

/// 긴 답을 보여 주는 떠 있는 창. 제목 막대 없는 둥근 먹색 창, 글자 18pt, 오른쪽 위 X, 아래 「복사」.
/// 글자를 골라 복사할 수 있다. 저절로 사라지지 않는다. 크기 조절·끌어 옮기기가 된다.
/// 키 입력 초점을 빼앗지 않게 nonactivating 패널을 앞에만 올린다(makeKey 안 함).
/// 화면 녹화에서는 빠지고(show_in_recording 이면 찍힘), 모델이 보는 화면에서는 늘 빠진다(Capture 가 자기 앱 제외).
/// 닫기: X · Esc 한 번(작업이 끝났을 때) · 새 작업. 작업 중에는 클릭을 통과시킨다.
final class ResultWindow: NSObject {
    var headless = false
    /// 시험용: 마지막으로 보인 글과 성공 여부.
    private(set) var lastShown: (text: String, ok: Bool)?
    private var panel: NSPanel?
    private var view: ResultView?
    private var shown = false
    var lastPost: () -> Double = { 0 }
    /// 작업 중에는 false: 클릭을 통과시킨다.
    var interactive = true { didSet { apply() } }

    var isOpen: Bool { headless ? shown : (panel?.isVisible ?? false) }
    var clickThrough: Bool { panel?.ignoresMouseEvents ?? !interactive }

    func show(_ text: String, ok: Bool) {
        lastShown = (text, ok)
        shown = true
        if headless { return }
        if panel == nil { build() }
        view?.set(text: text, ok: ok)
        if let scr = NSScreen.main, let p = panel {
            let f = scr.visibleFrame
            p.setFrameTopLeftPoint(NSPoint(x: f.maxX - p.frame.width - 16, y: f.maxY - 16))
        }
        apply()
        panel?.orderFrontRegardless()   // makeKey 하지 않는다
    }

    static var defaultSize: NSSize { NSSize(width: Look.s(560), height: Look.s(400)) }

    private func build() {
        let sz = Self.defaultSize
        let p = NSPanel(contentRect: NSRect(origin: .zero, size: sz),
                        styleMask: [.titled, .fullSizeContentView, .resizable, .nonactivatingPanel],
                        backing: .buffered, defer: false)
        p.title = "\(SetupLook.appName) 결과"
        p.titleVisibility = .hidden; p.titlebarAppearsTransparent = true
        for b in [NSWindow.ButtonType.closeButton, .miniaturizeButton, .zoomButton] { p.standardWindowButton(b)?.isHidden = true }
        p.isOpaque = false; p.backgroundColor = .clear; p.hasShadow = true
        p.isMovableByWindowBackground = true
        p.minSize = NSSize(width: Look.s(320), height: Look.s(200))
        p.level = .floating
        p.hidesOnDeactivate = false
        p.becomesKeyOnlyIfNeeded = true
        p.isReleasedWhenClosed = false
        p.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        p.sharingType = Look.sharing
        let v = ResultView(frame: NSRect(origin: .zero, size: sz))
        v.autoresizingMask = [.width, .height]
        v.close.lastPost = lastPost; v.copy.lastPost = lastPost
        v.close.action = { [weak self] in log("결과 창: X 로 닫음"); self?.close() }
        p.contentView = v
        panel = p; view = v
    }

    private func apply() {
        panel?.ignoresMouseEvents = !interactive
        view?.close.active = interactive; view?.copy.active = interactive
    }

    func close() { shown = false; panel?.orderOut(nil) }
}

/// 결과 창 내용(보드 그림에도 그대로 쓴다).
final class ResultView: NSView {
    let close: TapView
    let copy: TapView
    private let scroll = NSScrollView()
    private let tv = NSTextView()
    private let head = NSTextField(labelWithString: "")
    private let hint = NSTextField(labelWithString: "Esc 닫기")
    private var ok = true

    override init(frame: NSRect) {
        let cs = max(24, Look.s(28))
        close = TapView(.close, frame: NSRect(x: frame.width - Look.s(14) - cs, y: frame.height - Look.s(12) - cs, width: cs, height: cs))
        copy = TapView(.pill("복사"), frame: NSRect(x: frame.width - Look.s(18) - Look.s(94), y: Look.s(14), width: Look.s(94), height: Look.s(32)))
        super.init(frame: frame)
        close.autoresizingMask = [.minXMargin, .minYMargin]
        copy.autoresizingMask = [.minXMargin, .maxYMargin]
        copy.action = { [weak self] in self?.copyText() }
        head.font = Look.font(22, .bold); head.textColor = Look.text
        head.frame = NSRect(x: Look.s(52), y: close.frame.midY - Look.s(15), width: frame.width - Look.s(120), height: Look.s(30))
        head.autoresizingMask = [.width, .minYMargin]
        hint.font = Look.font(15, .medium); hint.textColor = Look.dim
        hint.sizeToFit()
        hint.frame.origin = NSPoint(x: Look.s(22), y: Look.s(14) + (Look.s(32) - hint.frame.height) / 2)
        hint.autoresizingMask = [.maxXMargin, .maxYMargin]
        let top = Look.s(12) + cs + Look.s(12), bottom = Look.s(14) + Look.s(32) + Look.s(20)
        scroll.frame = NSRect(x: Look.s(8), y: bottom, width: frame.width - Look.s(16), height: frame.height - top - bottom)
        scroll.autoresizingMask = [.width, .height]
        scroll.hasVerticalScroller = true; scroll.scrollerStyle = .overlay; scroll.scrollerKnobStyle = .light
        scroll.drawsBackground = false; scroll.borderType = .noBorder
        tv.frame = scroll.contentView.bounds
        tv.isEditable = false; tv.isSelectable = true; tv.drawsBackground = false
        tv.textContainerInset = NSSize(width: Look.s(14), height: Look.s(4))
        tv.textContainer?.lineFragmentPadding = 0
        tv.autoresizingMask = [.width]
        tv.isVerticallyResizable = true
        tv.textContainer?.widthTracksTextView = true
        tv.selectedTextAttributes = [.backgroundColor: Look.mint.withAlphaComponent(0.35)]
        scroll.documentView = tv
        for v in [scroll, head, hint, close, copy] as [NSView] { addSubview(v) }
    }
    required init?(coder: NSCoder) { fatalError() }
    override var mouseDownCanMoveWindow: Bool { true }

    func set(text: String, ok: Bool) {
        self.ok = ok
        head.stringValue = "\(SetupLook.appName) · " + (ok ? "결과" : "실패")
        head.textColor = ok ? Look.text : Look.coral
        let ps = NSMutableParagraphStyle(); ps.lineSpacing = Look.s(5); ps.paragraphSpacing = Look.s(8)
        let body = NSMutableAttributedString(string: text, attributes: [.font: Look.font(18), .foregroundColor: Look.text, .paragraphStyle: ps])
        // 첫 문단과 목록 사이 빈 줄은 작게 그리되 선택·복사할 원문은 보존한다.
        if let gap = text.range(of: "\n\n") {
            let first = NSRange(text.startIndex..<gap.lowerBound, in: text)
            body.addAttribute(.font, value: Look.font(18, .semibold), range: first)
            body.addAttributes([.font: Look.font(5), .paragraphStyle: NSParagraphStyle.default],
                               range: NSRange(location: first.length + 1, length: 1))
        }
        tv.textStorage?.setAttributedString(body)
        tv.scrollToBeginningOfDocument(nil)
        needsDisplay = true
    }

    var text: String { tv.string }

    private func copyText() {
        let pb = NSPasteboard.general
        pb.clearContents(); pb.setString(tv.string, forType: .string)
        copy.kind = .pill("복사됨"); copy.needsDisplay = true
        DispatchQueue.main.asyncAfter(deadline: .now() + 1.2) { [weak self] in self?.copy.kind = .pill("복사"); self?.copy.needsDisplay = true }
    }

    override func draw(_ dirtyRect: NSRect) {
        Look.fillCard(bounds, radius: Look.s(16), shadow: false)
        let d = Look.s(22)
        (ok ? Mark.document : .warning).draw(in: NSRect(x: Look.s(22), y: close.frame.midY - d / 2, width: d, height: d),
                                             color: ok ? Look.text : Look.coral)
        Look.edge.setFill()
        NSRect(x: Look.s(22), y: copy.frame.maxY + Look.s(10), width: bounds.width - 2 * Look.s(22), height: 1).fill()
    }
}
