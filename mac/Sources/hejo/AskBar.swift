import AppKit

/// 타이핑 칸(FIX_speechlive_1). 말하기 키 두 번 톡톡이나 메뉴 「글로 지시하기…」로 연다.
/// 화면 아래 가운데의 한 줄 칸이고 네 줄까지 늘어난다. Enter 보냄, Shift+Enter 줄 바꿈, Esc 닫음, 위 화살표 앞 지시.
/// 앞 앱을 밀어내지 않는다(nonactivating 패널): 닫으면 키 초점이 앞서 쓰던 창으로 그대로 돌아간다.

/// 글자를 받는 nonactivating 패널. 앱을 앞으로 올리지 않고 키 창만 된다.
final class AskPanel: NSPanel {
    override var canBecomeKey: Bool { true }
    override var canBecomeMain: Bool { false }
    static func make(_ frame: NSRect) -> AskPanel {
        let p = AskPanel(contentRect: frame, styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
        p.isOpaque = false; p.backgroundColor = .clear; p.hasShadow = false
        p.hidesOnDeactivate = false; p.isFloatingPanel = true; p.becomesKeyOnlyIfNeeded = false
        p.isReleasedWhenClosed = false; p.level = .statusBar
        p.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .transient]
        p.sharingType = Look.sharing   // 화면 갈무리 제외: HUD 와 같은 방법(모델 화면은 Capture 가 이 앱째 뺀다)
        return p
    }
}

/// 칸의 글 상자. Enter 는 입력기에 먼저 준다(interpretKeyEvents). 입력기가 글자를 확정하고 insertNewline: 을 넘기면
/// 그때의 글 전체를 보낸다(한글은 Enter 한 번). 입력기가 Enter 를 먹으면(일본어·중국어 후보 고르기) 보내지 않는다.
final class AskTextView: NSTextView {
    var onSubmit: (() -> Void)?
    var onCancel: (() -> Void)?
    var onHistory: ((Int) -> Bool)?   // -1 앞(위), +1 뒤(아래). 썼으면 true
    private var shiftEnter = false

    override func keyDown(with e: NSEvent) {
        shiftEnter = [36, 76].contains(Int(e.keyCode)) && e.modifierFlags.contains(.shift)
        super.keyDown(with: e)   // 입력기가 먼저 받는다
        shiftEnter = false
    }

    /// 남은 조합 글자를 글에 확정한다(빠지지도 두 번 들어가지도 않게 한 번만).
    func commitMarked() { if hasMarkedText() { unmarkText() } }

    /// 보낸 뒤: 글과 입력 문맥의 조합 글자를 비운다.
    func clearAll() {
        if hasMarkedText() { unmarkText() }
        inputContext?.discardMarkedText()
        string = ""
    }

    override func doCommand(by sel: Selector) {
        switch sel {
        case #selector(insertNewline(_:)):
            commitMarked()   // 입력기가 확정하지 않고 Enter 를 넘긴 경우에도 마지막 글자를 넣는다
            if shiftEnter { insertText("\n", replacementRange: selectedRange()); return }
            onSubmit?()
        case #selector(insertLineBreak(_:)), #selector(insertNewlineIgnoringFieldEditor(_:)):
            commitMarked()
            insertText("\n", replacementRange: selectedRange())          // Shift·Option+Enter
        case #selector(cancelOperation(_:)):
            if hasMarkedText() { super.doCommand(by: sel); return }
            onCancel?()
        case #selector(moveUp(_:)):
            if onFirstLine, onHistory?(-1) == true { return }
            super.doCommand(by: sel)
        case #selector(moveDown(_:)):
            if onLastLine, onHistory?(1) == true { return }
            super.doCommand(by: sel)
        default:
            super.doCommand(by: sel)
        }
    }

    private var caretLineRect: NSRect? {
        guard let lm = layoutManager, let tc = textContainer else { return nil }
        let loc = min(selectedRange().location, (string as NSString).length)
        if (string as NSString).length == 0 { return .zero }
        let g = lm.glyphIndexForCharacter(at: max(0, loc == (string as NSString).length ? loc - 1 : loc))
        var r = lm.lineFragmentRect(forGlyphAt: g, effectiveRange: nil)
        if loc == (string as NSString).length && string.hasSuffix("\n") { r = lm.extraLineFragmentRect }
        _ = tc
        return r
    }
    var onFirstLine: Bool { guard let r = caretLineRect else { return true }; return r.minY <= 1 }
    var onLastLine: Bool {
        guard let r = caretLineRect, let lm = layoutManager, let tc = textContainer else { return true }
        return r.maxY >= lm.usedRect(for: tc).maxY - 1
    }
}

/// 칸 모양. 위에 지금 상태 한 줄, 아래에 글 상자. 그림 보드도 이 뷰를 그대로 찍는다.
final class AskBarView: NSView {
    static var width: CGFloat { Look.s(640) }
    static var textFont: NSFont { Look.font(16) }
    static var statusFont: NSFont { Look.font(13, .medium) }
    static let maxLines = 4
    static let hint = "Enter 보냄 · Shift+Enter 줄 바꿈 · Esc 닫기 · ↑ 앞 지시"
    let status = NSTextField(labelWithString: "")
    let scroll = NSScrollView()
    let text = AskTextView(frame: .zero)
    var working = false { didSet { needsDisplay = true } }
    var onResize: ((NSSize) -> Void)?

    override init(frame: NSRect) {
        super.init(frame: frame)
        status.font = Self.statusFont; status.textColor = Look.dim; status.lineBreakMode = .byTruncatingTail
        addSubview(status)
        text.font = Self.textFont; text.textColor = Look.text; text.insertionPointColor = Look.mint
        text.drawsBackground = false; text.isRichText = false; text.allowsUndo = true
        text.isAutomaticQuoteSubstitutionEnabled = false; text.isAutomaticDashSubstitutionEnabled = false
        text.isAutomaticTextReplacementEnabled = false; text.isAutomaticSpellingCorrectionEnabled = false
        text.textContainerInset = NSSize(width: 0, height: 0)
        text.textContainer?.lineFragmentPadding = 0
        text.textContainer?.widthTracksTextView = true
        text.isVerticallyResizable = true; text.isHorizontallyResizable = false
        text.autoresizingMask = [.width]
        scroll.documentView = text
        scroll.drawsBackground = false; scroll.hasVerticalScroller = false; scroll.borderType = .noBorder
        addSubview(scroll)
        NotificationCenter.default.addObserver(forName: NSText.didChangeNotification, object: text, queue: .main) { [weak self] _ in self?.relayout() }
        relayout()
    }
    required init?(coder: NSCoder) { fatalError() }
    override var isFlipped: Bool { false }

    var lineHeight: CGFloat { ceil(Self.textFont.ascender - Self.textFont.descender + Self.textFont.leading) + 2 }
    var pad: CGFloat { Look.s(16) }
    var statusH: CGFloat { ceil(Self.statusFont.ascender - Self.statusFont.descender) + Look.s(6) }

    /// 글 줄 수(1~4로 자른 것과 실제).
    var lines: (shown: Int, real: Int) {
        guard let lm = text.layoutManager, let tc = text.textContainer else { return (1, 1) }
        tc.containerSize = NSSize(width: Self.width - pad * 2, height: .greatestFiniteMagnitude)
        lm.ensureLayout(for: tc)
        var h = lm.usedRect(for: tc).height
        if text.string.hasSuffix("\n") { h += lm.extraLineFragmentRect.height }
        let n = max(1, Int(round(h / max(1, (Self.textFont.ascender - Self.textFont.descender + Self.textFont.leading)))))
        return (min(n, Self.maxLines), n)
    }

    func set(text t: String, status s: String, working w: Bool) {
        text.string = t; status.stringValue = s; working = w
        relayout()
    }

    func relayout() {
        let n = lines.shown
        let textH = CGFloat(n) * lineHeight
        let H = pad + textH + Look.s(10) + statusH + Look.s(10)
        let size = NSSize(width: Self.width, height: ceil(H))
        if frame.size != size { setFrameSize(size); onResize?(size) }
        scroll.frame = NSRect(x: pad, y: pad - 2, width: Self.width - pad * 2, height: textH)
        text.frame = NSRect(x: 0, y: 0, width: Self.width - pad * 2, height: max(textH, text.frame.height))
        text.minSize = NSSize(width: Self.width - pad * 2, height: textH)
        text.maxSize = NSSize(width: Self.width - pad * 2, height: .greatestFiniteMagnitude)
        text.sizeToFit()
        text.scrollRangeToVisible(text.selectedRange())
        status.frame = NSRect(x: pad + Look.s(14), y: size.height - Look.s(10) - statusH, width: Self.width - pad * 2 - Look.s(14), height: statusH)
        needsDisplay = true
    }

    override func draw(_ r: NSRect) {
        Look.fillCard(bounds.insetBy(dx: 1, dy: 1), radius: Look.s(14), shadow: false)
        // 상태 점: 일하는 중은 민트, 기다리는 중은 흐린 흰색
        let d = Look.s(8)
        let dot = NSRect(x: pad, y: status.frame.midY - d / 2, width: d, height: d)
        (working ? Look.mint : Look.dim).setFill(); NSBezierPath(ovalIn: dot).fill()
        // 글 칸 바탕
        let well = NSRect(x: pad - Look.s(8), y: pad - Look.s(6), width: Self.width - (pad - Look.s(8)) * 2, height: scroll.frame.height + Look.s(10))
        Look.well.setFill(); NSBezierPath(roundedRect: well, xRadius: Look.s(8), yRadius: Look.s(8)).fill()
        if text.string.isEmpty && !text.hasMarkedText() {
            let ph = working ? "이어서 지시하기 (예: 아니, 메모 말고 노트에)" : "무엇을 할까요? (예: 크롬에서 오늘 날씨 찾아 줘)"
            (ph as NSString).draw(at: NSPoint(x: pad, y: pad - 2 + scroll.frame.height - lineHeight + 1),
                                  withAttributes: [.font: Self.textFont, .foregroundColor: Look.dim])
        }
    }
}

/// 칸 열기·닫기·보내기·앞 지시.
final class AskBar: NSObject {
    private(set) var panel: AskPanel?
    let view = AskBarView(frame: NSRect(x: 0, y: 0, width: AskBarView.width, height: 80))
    /// 보낼 글. 보냈으면 true(브레인에 붙어 있지 않으면 false).
    var send: ((String) -> Bool)?
    /// 보내지 않고 닫혔다(Esc·말하기로 바꿈 등). sent=false.
    var onClose: ((_ why: String) -> Void)?
    /// 시험·그림 보드: 화면에 띄우지 않는다.
    var headless = false
    private(set) var history: [String] = []
    private var histPos: Int?
    private var draft = ""
    var isOpen: Bool { headless ? openFlag : (panel?.isVisible ?? false) }
    private var openFlag = false

    override init() {
        super.init()
        view.text.onSubmit = { [weak self] in self?.submit() }
        view.text.onCancel = { [weak self] in self?.close(why: "esc") }
        view.text.onHistory = { [weak self] d in self?.recall(d) ?? false }
        view.onResize = { [weak self] _ in self?.place() }
    }

    /// 연다. 지금 상태 한 줄을 보인다.
    func open(status: String, working: Bool) {
        view.set(text: "", status: status.isEmpty ? AskBarView.hint : status, working: working)
        histPos = nil; draft = ""
        openFlag = true
        if headless { return }
        if panel == nil { panel = AskPanel.make(.zero); panel?.contentView = view }
        place()
        panel?.orderFrontRegardless()
        panel?.makeKey()                       // 앱을 앞으로 올리지 않는다(NSApp.activate 를 부르지 않는다)
        panel?.makeFirstResponder(view.text)
    }

    func setStatus(_ s: String, working: Bool) {
        guard isOpen else { return }
        view.status.stringValue = s.isEmpty ? AskBarView.hint : s; view.working = working
    }

    private func place() {
        guard let p = panel else { return }
        let scr = NSScreen.screens.first(where: { NSMouseInRect(NSEvent.mouseLocation, $0.frame, false) }) ?? NSScreen.main
        let vf = scr?.visibleFrame ?? .zero
        let s = view.frame.size
        p.setFrame(NSRect(x: round(vf.midX - s.width / 2), y: vf.minY + Look.s(72), width: s.width, height: s.height), display: true)
    }

    /// 보내지 않고 닫는다(Esc·잠김·말하기 등). why 를 onClose 로 알린다.
    func close(why: String) {
        guard isOpen else { return }
        hide()
        onClose?(why)
    }

    private func hide() {
        openFlag = false
        panel?.orderOut(nil)   // nonactivating: 키 초점은 앞서 쓰던 앱 창으로 그대로 돌아간다
    }

    func submit() {
        view.text.commitMarked()
        let t = view.text.string.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !t.isEmpty else { return }
        view.text.clearAll()
        // 먼저 접어서 초점을 돌려준 뒤 보낸다: 동작은 앞 창이 다시 키를 가진 뒤에 시작된다.
        hide()
        if send?(t) ?? false {
            history.removeAll { $0 == t }; history.append(t)
            if history.count > 10 { history.removeFirst(history.count - 10) }
        } else {
            open(status: "브레인에 연결되지 않아 보내지 못했어요", working: false)
            view.text.string = t; view.relayout()
        }
    }

    /// 앞 지시 꺼내기. d=-1 앞, +1 뒤. 맨 뒤를 지나면 쓰던 글로 돌아온다.
    func recall(_ d: Int) -> Bool {
        guard !history.isEmpty else { return false }
        if histPos == nil { if d > 0 { return false }; draft = view.text.string; histPos = history.count }
        let n = histPos! + d
        if n < 0 { return true }
        if n >= history.count { histPos = nil; view.text.string = draft; view.relayout(); return true }
        histPos = n
        view.text.string = history[n]
        view.text.setSelectedRange(NSRange(location: (history[n] as NSString).length, length: 0))
        view.relayout()
        return true
    }
}
