import AppKit
import CoreText
import QuartzCore

/// 클릭이 통과하는 투명 창. 손글씨를 획(글리프 윤곽) 순서대로 그린다.
/// 글꼴: Apple SD Gothic Neo (macOS 기본 글꼴). 앱에 넣어 배포하지 않고 시스템에서 불러 쓴다.
final class InkOverlay {
    private var windows: [CGDirectDisplayID: NSWindow] = [:]
    private var hideWork: DispatchWorkItem?
    /// 지금 보이는 답(시험용으로 disabled 여도 남긴다).
    private(set) var visibleText: String?
    private(set) var visibleStyle: InkStyle?
    private var taskID: String?
    /// 답은 다음 작업의 첫 묶음이 올 때 지운다(Skydive: 앞 답이 170~230초 남음). 그 전 상한.
    var maxHold = 600.0
    var lineStagger = 0.25
    var fontName = "AppleSDGothicNeo-Bold"
    var fontSize: CGFloat = 44
    var strokeSeconds = 0.06
    var disabled = false
    /// 작업 중에는 false: 이름표가 클릭을 통과시킨다(앱이 화면을 누르는 것을 가로채지 않게). 작업이 끝나면 true.
    var interactive = true { didSet { applyInteractive() } }
    /// 이 앱이 마지막으로 이벤트를 넣은 시각(앱이 만든 클릭을 가리는 데 쓴다).
    var lastPost: () -> Double = { 0 }
    private var labelPanel: BoxPanel?
    private var labelClose: TapView?
    /// 이름표를 놓은 뒤 부른다: 놓인 사각형·모니터·맨 앞 창(전역 CG 좌표). 화면 캡처에 안 찍히므로 기록으로 남긴다.
    var onPlaced: (([String: Any]) -> Void)?
    /// 사람이 이름표를 닫았을 때(X·누르기). 테두리도 같이 지운다.
    var onUserClose: (() -> Void)?
    var currentTask: String? { taskID }
    static func placedInfo(text: String, style: InkStyle, rect: CGRect, display: CGDirectDisplayID, displayRect: CGRect, window: CGRect?) -> [String: Any] {
        func a(_ r: CGRect) -> [Double] { [r.minX, r.minY, r.width, r.height].map { (Double($0) * 10).rounded() / 10 } }
        return ["text": text, "style": style.rawValue, "rect": a(rect), "display": Int(display), "display_rect": a(displayRect),
                "window": window.map { a($0) as Any } ?? NSNull()]
    }

    private func window(for p: CGPoint) -> (NSWindow, NSScreen)? {
        let screens = NSScreen.screens
        guard let primary = screens.first else { return nil }
        let cocoa = FrameGeometry.toCocoa(p, primaryHeight: primary.frame.height)
        let scr = screens.first(where: { NSPointInRect(cocoa, $0.frame) }) ?? primary
        let id = (scr.deviceDescription[NSDeviceDescriptionKey("NSScreenNumber")] as? NSNumber)?.uint32Value ?? 0
        if let w = windows[id] { w.setFrame(scr.frame, display: false); return (w, scr) }
        let w = NSWindow(contentRect: scr.frame, styleMask: .borderless, backing: .buffered, defer: false)
        w.isOpaque = false; w.backgroundColor = .clear; w.hasShadow = false
        w.ignoresMouseEvents = true
        w.level = .screenSaver
        w.collectionBehavior = [.canJoinAllSpaces, .stationary, .ignoresCycle, .fullScreenAuxiliary]
        w.sharingType = Look.sharing   // 화면 녹화에서 빠지게(show_in_recording 이면 찍힘). 모델 화면은 Capture 가 앱째 뺀다
        let v = NSView(frame: NSRect(origin: .zero, size: scr.frame.size)); v.wantsLayer = true
        w.contentView = v
        windows[id] = w
        return (w, scr)
    }

    /// 글자의 획(윤곽선)을 순서대로 모은다. 같은 글자 안에서는 글꼴이 담은 윤곽 순서를 따른다.
    static func strokes(for text: String, font: CTFont) -> [CGPath] {
        let attr = NSAttributedString(string: text, attributes: [.font: font])
        let line = CTLineCreateWithAttributedString(attr)
        var out: [CGPath] = []
        for run in (CTLineGetGlyphRuns(line) as! [CTRun]) {
            let n = CTRunGetGlyphCount(run)
            var glyphs = [CGGlyph](repeating: 0, count: n), pos = [CGPoint](repeating: .zero, count: n)
            CTRunGetGlyphs(run, CFRange(location: 0, length: n), &glyphs)
            CTRunGetPositions(run, CFRange(location: 0, length: n), &pos)
            let rf = (CTRunGetAttributes(run) as NSDictionary)[kCTFontAttributeName] as! CTFont
            for i in 0..<n {
                guard let gp = CTFontCreatePathForGlyph(rf, glyphs[i], nil) else { continue }
                var t = CGAffineTransform(translationX: pos[i].x, y: pos[i].y)
                guard let moved = gp.copy(using: &t) else { continue }
                out.append(contentsOf: subpaths(moved))
            }
        }
        return out
    }

    static func subpaths(_ p: CGPath) -> [CGPath] {
        var res: [CGPath] = []
        var cur = CGMutablePath()
        p.applyWithBlock { el in
            let e = el.pointee
            switch e.type {
            case .moveToPoint:
                if !cur.isEmpty { res.append(cur) }
                cur = CGMutablePath(); cur.move(to: e.points[0])
            case .addLineToPoint: cur.addLine(to: e.points[0])
            case .addQuadCurveToPoint: cur.addQuadCurve(to: e.points[1], control: e.points[0])
            case .addCurveToPoint: cur.addCurve(to: e.points[2], control1: e.points[0], control2: e.points[1])
            case .closeSubpath: cur.closeSubpath()
            @unknown default: break
            }
        }
        if !cur.isEmpty { res.append(cur) }
        return res
    }

    /// 새 작업의 첫 묶음이 오면 부른다. 작업이 바뀌었으면 앞 답을 지운다.
    func noteTask(_ id: String) {
        if taskID == id { return }
        taskID = id
        if visibleText != nil { clear() }
    }

    /// p: 전역 CG 좌표(글의 왼쪽 위). style: "hand"|"label"|nil(앱이 고름).
    func show(_ text: String, at p: CGPoint, style: String? = nil) {
        let st = InkStyle.resolve(text, style)
        if visibleText != nil { clear() }
        visibleText = text; visibleStyle = st
        if disabled { log("ink(그리지 않음, \(st.rawValue)): \(text.count)자 @\(Int(p.x)),\(Int(p.y))"); return }
        guard let primary = NSScreen.screens.first else { return }
        let scr = Self.screen(for: p)
        let win = LabelLayout.frontWindow()
        let rect: CGRect
        if st == .label {
            rect = showLabels(InkStyle.lines(text), anchor: p, screen: scr, primaryHeight: primary.frame.height, window: win)
        } else {
            guard let (w, _) = window(for: p), let layer = w.contentView?.layer else { return }
            layer.sublayers?.forEach { $0.removeFromSuperlayer() }
            rect = showHand(InkStyle.lines(text).joined(separator: "  "), at: p, layer: layer, screen: scr, primaryHeight: primary.frame.height)
            w.orderFrontRegardless()
        }
        let f = scr.frame
        let id = (scr.deviceDescription[NSDeviceDescriptionKey("NSScreenNumber")] as? NSNumber)?.uint32Value ?? 0
        let info = Self.placedInfo(text: text, style: st, rect: rect, display: id,
                                   displayRect: CGRect(x: f.minX, y: primary.frame.height - f.maxY, width: f.width, height: f.height), window: win)
        log("이름표 자리: \(st.rawValue) \(info["rect"]!) 모니터 \(id) \(info["display_rect"]!) 맨 앞 창 \(info["window"]!)")
        onPlaced?(info)
        hideWork?.cancel()
        let work = DispatchWorkItem { [weak self] in self?.clear() }
        hideWork = work
        DispatchQueue.main.asyncAfter(deadline: .now() + maxHold, execute: work)
    }

    static func screen(for p: CGPoint) -> NSScreen {
        let screens = NSScreen.screens
        let cocoa = FrameGeometry.toCocoa(p, primaryHeight: Double(screens.first?.frame.height ?? 0))
        return screens.first(where: { NSPointInRect(cocoa, $0.frame) }) ?? screens.first ?? NSScreen.main!
    }

    /// 이름표를 사람이 눌렀을 때(X·카드 아무 데나). 작업 중이거나 앱이 만든 클릭이면 닫지 않는다. 닫았으면 true.
    @discardableResult
    func userClick(_ ev: NSEvent?, at t: Double = now()) -> Bool {
        guard interactive, visibleText != nil, BoxClick.isUser(ev, lastPost: lastPost(), at: t) else { return false }
        log("이름표: 사람이 눌러 닫음"); clear(); onUserClose?(); return true
    }

    /// 지금 이름표 창이 클릭을 통과시키는지(시험용). 창이 없으면 interactive 의 반대.
    var clickThrough: Bool { labelPanel?.ignoresMouseEvents ?? !interactive }

    private func applyInteractive() {
        labelPanel?.ignoresMouseEvents = !interactive
        labelClose?.active = interactive
    }

    /// 이름표: 줄마다 카드 하나, lineStagger 초 간격으로 차례로 나타난다. 맨 앞 창을 덜 가리는 자리에 놓는다.
    /// 이름표 덩어리만 한 작은 창(키 초점을 갖지 않음)에 띄운다. 작업 중에는 클릭을 통과시킨다.
    @discardableResult
    private func showLabels(_ lines: [String], anchor p: CGPoint, screen scr: NSScreen, primaryHeight: CGFloat, window: CGRect?) -> CGRect {
        guard !lines.isEmpty else { return CGRect(origin: p, size: .zero) }
        let f = scr.frame
        let scrCG = CGRect(x: f.minX, y: primaryHeight - f.maxY, width: f.width, height: f.height)
        let maxH = scrCG.height - 60
        let (sizes, wrap) = LabelCard.cards(lines, maxHeight: maxH)
        let block = LabelCard.blockSize(lines, maxHeight: maxH)
        let o = LabelLayout.place(block: block, anchor: p, screen: scrCG, window: window)
        let m = LabelCard.margin, k = scr.backingScaleFactor
        let frame = NSRect(x: o.x - m, y: primaryHeight - (o.y + block.height) - m, width: block.width + m * 2, height: block.height + m * 2)
        let panel = BoxPanel.make(frame)
        panel.level = .screenSaver
        let v = LabelBlockView(frame: NSRect(origin: .zero, size: frame.size))
        v.wantsLayer = true
        v.onTap = { [weak self] ev in self?.userClick(ev) }
        panel.contentView = v
        var top = m + block.height
        for (i, l) in lines.enumerated() {
            let sz = sizes[i], bottom = top - sz.height
            let card = CALayer()
            card.contents = LabelCard.image(l, first: i == 0, close: i == 0, wrapLines: wrap, scale: k); card.contentsScale = k
            card.frame = CGRect(x: 0, y: bottom - m, width: sz.width + m * 2, height: sz.height + m * 2)
            card.opacity = 0
            v.layer?.addSublayer(card)
            let t = CACurrentMediaTime() + Double(i) * lineStagger
            let a = CABasicAnimation(keyPath: "opacity"); a.fromValue = 0; a.toValue = 1
            a.beginTime = t; a.duration = 0.22; a.fillMode = .forwards; a.isRemovedOnCompletion = false
            let s = CABasicAnimation(keyPath: "position.y"); s.fromValue = card.position.y + 6; s.toValue = card.position.y
            s.beginTime = t; s.duration = 0.22; s.fillMode = .backwards; s.timingFunction = CAMediaTimingFunction(name: .easeOut)
            card.add(a, forKey: "in"); card.add(s, forKey: "slide")
            if i == 0 {
                let x = TapView(.close, frame: LabelCard.closeRect(card: sz).offsetBy(dx: m, dy: bottom))
                x.lastPost = lastPost
                x.action = { [weak self] in log("이름표: X 로 닫음"); self?.clear(); self?.onUserClose?() }
                v.addSubview(x); labelClose = x
            }
            top = bottom - LabelCard.gap
        }
        labelPanel = panel
        applyInteractive()
        panel.orderFrontRegardless()   // makeKey 하지 않는다
        return CGRect(origin: o, size: block)
    }

    @discardableResult
    private func showHand(_ text: String, at p: CGPoint, layer: CALayer, screen scr: NSScreen, primaryHeight: CGFloat) -> CGRect {
        let primaryH = primaryHeight
        let font = CTFontCreateWithName(fontName as CFString, fontSize, nil)
        let paths = Self.strokes(for: text, font: font)
        let cocoa = FrameGeometry.toCocoa(p, primaryHeight: primaryH)
        // 글의 기준선을 왼쪽 위 점 아래로 둔다. 화면 밖으로 나가지 않게 당긴다.
        let width = CTLineGetTypographicBounds(CTLineCreateWithAttributedString(NSAttributedString(string: text, attributes: [.font: font])), nil, nil, nil)
        var ox = cocoa.x - scr.frame.minX, oy = cocoa.y - scr.frame.minY - fontSize
        ox = min(max(8, ox), scr.frame.width - CGFloat(width) - 8)
        oy = min(max(8, oy), scr.frame.height - fontSize - 8)
        let group = CALayer(); group.frame = layer.bounds
        layer.addSublayer(group)
        let color = NSColor(calibratedRed: 0.0, green: 0.55, blue: 0.55, alpha: 0.95).cgColor
        for (i, sp) in paths.enumerated() {
            let s = CAShapeLayer()
            var t = CGAffineTransform(translationX: ox, y: oy)
            s.path = sp.copy(using: &t)
            s.strokeColor = color; s.fillColor = NSColor.clear.cgColor
            s.lineWidth = 2.2; s.lineJoin = .round; s.lineCap = .round
            s.strokeEnd = 0
            group.addSublayer(s)
            let a = CABasicAnimation(keyPath: "strokeEnd")
            a.fromValue = 0; a.toValue = 1
            a.beginTime = CACurrentMediaTime() + Double(i) * strokeSeconds
            a.duration = strokeSeconds; a.fillMode = .forwards; a.isRemovedOnCompletion = false
            s.add(a, forKey: "draw")
            // 획이 다 그려지면 속을 채운다.
            let f = CABasicAnimation(keyPath: "fillColor")
            f.fromValue = NSColor.clear.cgColor; f.toValue = NSColor(cgColor: color)!.withAlphaComponent(0.35).cgColor
            f.beginTime = a.beginTime + strokeSeconds; f.duration = 0.15
            f.fillMode = .forwards; f.isRemovedOnCompletion = false
            s.add(f, forKey: "fill")
        }
        // 전역 CG 좌표로 돌려준다(글 한 줄 상자).
        return CGRect(x: scr.frame.minX + ox, y: primaryH - (scr.frame.minY + oy + fontSize * 1.25), width: CGFloat(width), height: fontSize * 1.25)
    }

    func clear() {
        hideWork?.cancel(); visibleText = nil; visibleStyle = nil
        windows.values.forEach { $0.contentView?.layer?.sublayers?.forEach { $0.removeFromSuperlayer() }; $0.orderOut(nil) }
        labelPanel?.orderOut(nil); labelPanel = nil; labelClose = nil
    }
}

/// 이름표 덩어리 창의 내용. 사람이 아무 데나 누르면 닫힌다(판정은 InkOverlay.userClick).
final class LabelBlockView: NSView {
    var onTap: ((NSEvent) -> Void)?
    override var acceptsFirstResponder: Bool { false }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    override func mouseDown(with event: NSEvent) { onTap?(event) }
}
