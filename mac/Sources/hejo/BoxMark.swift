import AppKit
import ApplicationServices
import CoreText
import ImageIO
import QuartzCore

/// 화면 위 테두리(box). 페이지·파일을 바꾸지 않고, 클릭을 막지 않는 덧그림으로 대상을 두른다(TASK_box).
/// 좌표는 전역 CG(주 화면 왼쪽 위 원점, y 아래로, 포인트).
struct BoxSpec: Equatable {
    var rect: CGRect          // 선의 가운데가 지나는 사각형(바깥 여백 포함, 모니터 안으로 자름)
    var color: String         // red·blue·green·yellow
    var text: String?
    var display: CGDirectDisplayID
    var clipped: Bool         // 모니터 밖으로 나가 잘랐다
}

enum BoxMark {
    static let line: CGFloat = 3        // 선 두께(pt)
    static let pad: CGFloat = 5         // 대상 바깥 여백(pt)
    static let radius: CGFloat = 7
    static let drawSeconds = 0.25       // 선이 한 바퀴 그려지는 시간
    static let colors = ["red", "blue", "green", "yellow"]
    static var labelFont: CTFont { NSFont.systemFont(ofSize: 13, weight: .semibold) as CTFont }

    static func cg(_ name: String) -> CGColor {
        switch name {
        case "blue": return CGColor(srgbRed: 0.10, green: 0.42, blue: 0.98, alpha: 1)
        case "green": return CGColor(srgbRed: 0.10, green: 0.70, blue: 0.30, alpha: 1)
        case "yellow": return CGColor(srgbRed: 1.00, green: 0.80, blue: 0.00, alpha: 1)
        default: return CGColor(srgbRed: 0.95, green: 0.16, blue: 0.16, alpha: 1)
        }
    }
    static func textColor(_ name: String) -> CGColor { name == "yellow" ? CGColor(gray: 0.08, alpha: 1) : CGColor(gray: 1, alpha: 1) }

    /// 프레임 픽셀 상자(x,y 왼쪽 위 · x2,y2 오른쪽 아래) → 전역 포인트. 바깥 여백을 두고, 그 모니터 안으로 잘라 맞춘다.
    /// 모니터 밖에 통째로 있으면 nil. 여백은 늘 바깥으로 두되 모니터 끝에서 선 반 두께만큼 안쪽에서 멈춘다.
    static func spec(x: Double, y: Double, x2: Double, y2: Double, geo: FrameGeometry, color: String = "red", text: String? = nil) -> BoxSpec? {
        guard [x, y, x2, y2].allSatisfy({ $0.isFinite }) else { return nil }
        let a = geo.toGlobal(x: min(x, x2), y: min(y, y2)), b = geo.toGlobal(x: max(x, x2), y: max(y, y2))
        let inner = CGRect(x: a.x, y: a.y, width: b.x - a.x, height: b.y - a.y)
        let outer = inner.insetBy(dx: -pad, dy: -pad)
        let limit = geo.bounds.insetBy(dx: line / 2, dy: line / 2)
        let r = outer.intersection(limit)
        guard !r.isNull, r.width >= 2, r.height >= 2 else { return nil }
        let clipped = !limit.contains(outer)
        return BoxSpec(rect: r, color: colors.contains(color) ? color : "red", text: (text?.isEmpty ?? true) ? nil : text,
                       display: geo.displayID, clipped: clipped)
    }

    /// 상자 이름표(작은 알약)의 크기.
    static func labelSize(_ s: String) -> CGSize {
        let l = CTLineCreateWithAttributedString(NSAttributedString(string: s, attributes: [.font: labelFont]))
        let w = CTLineGetTypographicBounds(l, nil, nil, nil)
        return CGSize(width: ceil(w) + 12, height: 20)
    }

    /// 이름표 자리: 상자 오른쪽 위 모서리 바깥에 붙인다(위에 두면 윗줄 글을 가렸다, 12-28 그림 확인).
    /// 오른쪽에 자리가 없으면 왼쪽 위 바깥, 위에도 없으면 상자 안쪽 왼쪽 위. 창을 피해 옮기지 않는다.
    static func labelRect(for spec: BoxSpec, screen: CGRect) -> CGRect? {
        guard let t = spec.text else { return nil }
        let sz = labelSize(t)
        let top = spec.rect.minY - line / 2
        let right = CGRect(x: spec.rect.maxX + line / 2 + 3, y: top, width: sz.width, height: sz.height)
        if right.maxX <= screen.maxX && right.maxY <= screen.maxY { return right }
        var x = spec.rect.minX - line / 2
        var y = top - sz.height - 2
        if y < screen.minY { y = spec.rect.minY + line / 2 + 2; x += line + 2 }
        x = min(max(x, screen.minX), screen.maxX - sz.width)
        return CGRect(x: x, y: y, width: sz.width, height: sz.height)
    }

    /// 상자의 테두리 경로(좌표계는 부르는 쪽: origin·flip 을 넘긴다).
    static func path(_ r: CGRect) -> CGPath {
        CGPath(roundedRect: r, cornerWidth: radius, cornerHeight: radius, transform: nil)
    }

    /// 그림 하나에 상자들을 그린다. 그림 좌표 = 전역 CG 에서 origin 을 뺀 것 × scale(왼쪽 위 원점 그림, CGContext 는 아래 원점).
    static func draw(_ specs: [BoxSpec], in ctx: CGContext, origin: CGPoint, height: CGFloat, scale: CGFloat, screen: CGRect) {
        func local(_ r: CGRect) -> CGRect {
            CGRect(x: (r.minX - origin.x) * scale, y: height - (r.maxY - origin.y) * scale, width: r.width * scale, height: r.height * scale)
        }
        for s in specs {
            ctx.saveGState()
            ctx.setShadow(offset: .zero, blur: 3 * scale, color: CGColor(gray: 0, alpha: 0.35))
            ctx.addPath(CGPath(roundedRect: local(s.rect), cornerWidth: radius * scale, cornerHeight: radius * scale, transform: nil))
            ctx.setStrokeColor(cg(s.color)); ctx.setLineWidth(line * scale); ctx.strokePath()
            ctx.restoreGState()
            if let lr = labelRect(for: s, screen: screen), let t = s.text { drawLabel(t, color: s.color, in: ctx, rect: local(lr), scale: scale) }
        }
    }

    /// 이름표 알약 하나(rect 는 그림 픽셀, 아래 원점).
    static func drawLabel(_ t: String, color: String, in ctx: CGContext, rect r: CGRect, scale: CGFloat) {
        ctx.addPath(CGPath(roundedRect: r, cornerWidth: 5 * scale, cornerHeight: 5 * scale, transform: nil))
        ctx.setFillColor(cg(color)); ctx.fillPath()
        let f = CTFontCreateCopyWithAttributes(labelFont, CTFontGetSize(labelFont) * scale, nil, nil)
        let l = CTLineCreateWithAttributedString(NSAttributedString(string: t, attributes: [
            .font: f, .foregroundColor: NSColor(cgColor: textColor(color)) ?? .white]))
        ctx.textPosition = CGPoint(x: r.minX + 6 * scale, y: r.minY + (r.height - (CTFontGetAscent(f) + CTFontGetDescent(f))) / 2 + CTFontGetDescent(f))
        CTLineDraw(l, ctx)
    }

    /// 파일로 확인: PNG(또는 JPEG) 화면 그림 위에 상자를 그려 PNG 로 쓴다. 그림 = 모니터 하나 전체(frame 크기).
    /// 실제 화면·창은 쓰지 않는다. boxes: [[x,y,x2,y2]] 프레임 픽셀(그림 픽셀과 같게 둔다).
    static func renderPNG(input: String, output: String, boxes: [[Double]], texts: [String?], color: String, pointsW: Double) -> [BoxSpec]? {
        guard let src = CGImageSourceCreateWithURL(URL(fileURLWithPath: input) as CFURL, nil),
              let img = CGImageSourceCreateImageAtIndex(src, 0, nil) else { return nil }
        let fw = img.width, fh = img.height
        let k = pointsW / Double(fw)
        // 그림 픽셀 = 프레임 픽셀: 배율을 그림 폭/모니터 폭으로 두면 프레임 크기가 그림 크기와 같아진다.
        let geo = FrameGeometry(displayID: 1, bounds: CGRect(x: 0, y: 0, width: pointsW, height: Double(fh) * k), scale: 1 / k, longEdge: max(fw, fh))
        let specs = boxes.enumerated().compactMap { i, b in
            b.count == 4 ? spec(x: b[0], y: b[1], x2: b[2], y2: b[3], geo: geo, color: color, text: i < texts.count ? texts[i] : nil) : nil
        }
        let sc = CGFloat(1 / k)
        guard let ctx = CGContext(data: nil, width: fw, height: fh, bitsPerComponent: 8, bytesPerRow: 0,
                                  space: CGColorSpace(name: CGColorSpace.sRGB)!, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { return nil }
        ctx.draw(img, in: CGRect(x: 0, y: 0, width: fw, height: fh))
        draw(specs, in: ctx, origin: .zero, height: CGFloat(fh), scale: sc, screen: geo.bounds)
        guard let out = ctx.makeImage(), let dst = CGImageDestinationCreateWithURL(URL(fileURLWithPath: output) as CFURL, "public.png" as CFString, 1, nil) else { return nil }
        CGImageDestinationAddImage(dst, out, nil)
        return CGImageDestinationFinalize(dst) ? specs : nil
    }
}

/// 맨 앞 창의 지문. 상자를 그린 뒤 이것이 바뀌면(다른 앱·다른 창·창 옮김·크기 바뀜) 상자를 지운다.
/// 창 둘레·번호는 CGWindowList 로 읽는다(새 권한이 필요 없다. 창 제목은 읽지 않는다).
struct FrontSnapshot: Equatable {
    var pid: pid_t
    var window: Int?          // 그 앱의 가장 위 layer 0 창 번호
    var bounds: CGRect?

    struct Win { var pid: pid_t; var number: Int; var layer: Int; var bounds: CGRect }

    static func make(frontPID: pid_t?, windows: [Win]) -> FrontSnapshot? {
        guard let p = frontPID else { return nil }
        let w = windows.first { $0.pid == p && $0.layer == 0 && $0.bounds.width > 80 && $0.bounds.height > 60 }
        return FrontSnapshot(pid: p, window: w?.number, bounds: w?.bounds)
    }

    /// 그린 때(old)와 지금을 견준다. selfPID(이 앱의 덧그림·알약 창)가 맨 앞이면 바뀐 것으로 치지 않는다.
    /// - 맨 앞 앱이 다르다 → 바뀜
    /// - 그 창이 사라졌다 / 2pt 넘게 옮겨졌거나 크기가 바뀌었다 → 바뀜
    /// - 같은 앱의 큰 창(300x200 이상)이 그 창 위로 올라왔다 → 바뀜(같은 앱의 다른 창으로 옮김)
    static func changed(from old: FrontSnapshot, frontPID: pid_t?, windows: [Win], selfPID: pid_t) -> String? {
        guard let p = frontPID, p != selfPID else { return nil }
        if p != old.pid { return "맨 앞 앱 바뀜" }
        guard let num = old.window, let ob = old.bounds else { return nil }
        let mine = windows.filter { $0.pid == p && $0.layer == 0 }
        guard let i = mine.firstIndex(where: { $0.number == num }) else { return "그 창이 닫힘" }
        let b = mine[i].bounds
        if abs(b.minX - ob.minX) > 2 || abs(b.minY - ob.minY) > 2 || abs(b.width - ob.width) > 2 || abs(b.height - ob.height) > 2 { return "창이 움직임" }
        if mine[..<i].contains(where: { $0.bounds.width >= 300 && $0.bounds.height >= 200 }) { return "같은 앱의 다른 창이 앞으로" }
        return nil
    }

    static func currentWindows() -> [Win] {
        let list = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]] ?? []
        return list.compactMap { d in
            guard let pid = d[kCGWindowOwnerPID as String] as? Int32, let n = d[kCGWindowNumber as String] as? Int,
                  let bd = d[kCGWindowBounds as String] as? NSDictionary, let r = CGRect(dictionaryRepresentation: bd) else { return nil }
            return Win(pid: pid, number: n, layer: d[kCGWindowLayer as String] as? Int ?? 0, bounds: r)
        }
    }
    static func current() -> FrontSnapshot? {
        make(frontPID: NSWorkspace.shared.frontmostApplication?.processIdentifier, windows: currentWindows())
    }
}

/// 상자 덧그림: 모니터마다 클릭이 통과하는 투명 창 하나. 화면 녹화·모델 화면에서는 빠진다(Capture 가 앱째 뺀다).
/// 지우는 때: 사용자가 굴림 · 맨 앞 앱/창이 바뀌거나 움직임 · 다른 동작 시작 · 멈춤 키 · 닫기 · Esc · 잠김 · 10분.
final class BoxOverlay {
    private var windows: [CGDirectDisplayID: NSWindow] = [:]
    private(set) var specs: [BoxSpec] = []
    private var snapshot: FrontSnapshot?
    private var poll: Timer?
    private var scrollMon: Any?
    private var activateObs: NSObjectProtocol?
    private var hideWork: DispatchWorkItem?
    var maxHold = 600.0
    /// 시험·DRYRUN: 창을 띄우지 않고 specs 만 남긴다.
    var disabled = false
    /// 지운 까닭(시험·기록).
    private(set) var lastClear: String?
    var visible: Bool { !specs.isEmpty }
    /// 지금 맨 앞 창 지문(시험에서 갈아 끼운다).
    var front: () -> FrontSnapshot? = { FrontSnapshot.current() }
    var frontNow: () -> (pid_t?, [FrontSnapshot.Win]) = { (NSWorkspace.shared.frontmostApplication?.processIdentifier, FrontSnapshot.currentWindows()) }

    /// 상자 하나를 더한다(메인 스레드). fresh 면 앞 상자를 먼저 지운다.
    func add(_ s: BoxSpec, fresh: Bool) {
        if fresh && visible { clear("새 표시") }
        specs.append(s)
        if specs.count == 1 { snapshot = front() }   // 첫 상자를 그릴 때의 맨 앞 창
        log("상자: \(s.color) \(Int(s.rect.minX)),\(Int(s.rect.minY)) \(Int(s.rect.width))x\(Int(s.rect.height))\(s.clipped ? " (잘라 맞춤)" : "") 모두 \(specs.count)개")
        if !disabled { draw(s) }
        watch()
        hideWork?.cancel()
        let w = DispatchWorkItem { [weak self] in self?.clear("오래 둠") }
        hideWork = w
        DispatchQueue.main.asyncAfter(deadline: .now() + maxHold, execute: w)
    }

    func clear(_ why: String) {
        guard visible || !windows.isEmpty else { return }
        if visible { log("상자 지움: \(why) (\(specs.count)개)") }
        lastClear = why
        specs = []; snapshot = nil
        hideWork?.cancel()
        windows.values.forEach { $0.contentView?.layer?.sublayers?.forEach { $0.removeFromSuperlayer() }; $0.orderOut(nil) }
        unwatch()
    }

    /// 굴림 이벤트가 사람이 한 것인가(이 앱이 넣은 것은 HEJO 표식).
    static func isUserScroll(_ cg: CGEvent?) -> Bool {
        guard let e = cg else { return true }
        return e.getIntegerValueField(.eventSourceUserData) != HEJO
    }

    /// 맨 앞 창을 다시 본다(타이머·앱 바뀜 알림). 바뀌었으면 지운다. 시험에서 직접 부른다.
    @discardableResult
    func checkFront() -> String? {
        guard visible, let old = snapshot else { return nil }
        let (p, wins) = frontNow()
        if let why = FrontSnapshot.changed(from: old, frontPID: p, windows: wins, selfPID: ProcessInfo.processInfo.processIdentifier) {
            clear(why); return why
        }
        return nil
    }

    private func watch() {
        guard !disabled else { return }
        if poll == nil {
            poll = Timer.scheduledTimer(withTimeInterval: 0.25, repeats: true) { [weak self] _ in self?.checkFront() }
        }
        if scrollMon == nil {
            // 전역 마우스 감시는 새 권한이 필요 없다(키 감시만 필요). 이 앱이 넣은 굴림은 실행기가 따로 지운다.
            scrollMon = NSEvent.addGlobalMonitorForEvents(matching: .scrollWheel) { [weak self] ev in
                guard Self.isUserScroll(ev.cgEvent) else { return }
                DispatchQueue.main.async { self?.clear("사용자가 굴림") }
            }
        }
        if activateObs == nil {
            activateObs = NSWorkspace.shared.notificationCenter.addObserver(forName: NSWorkspace.didActivateApplicationNotification, object: nil, queue: .main) { [weak self] _ in
                self?.checkFront()
            }
        }
    }

    private func unwatch() {
        poll?.invalidate(); poll = nil
        if let m = scrollMon { NSEvent.removeMonitor(m); scrollMon = nil }
        if let o = activateObs { NSWorkspace.shared.notificationCenter.removeObserver(o); activateObs = nil }
    }

    private func window(for id: CGDirectDisplayID) -> (NSWindow, NSScreen)? {
        guard let scr = NSScreen.screens.first(where: { ($0.deviceDescription[NSDeviceDescriptionKey("NSScreenNumber")] as? NSNumber)?.uint32Value == id }) ?? NSScreen.screens.first else { return nil }
        if let w = windows[id] { w.setFrame(scr.frame, display: false); return (w, scr) }
        let w = NSWindow(contentRect: scr.frame, styleMask: .borderless, backing: .buffered, defer: false)
        w.isOpaque = false; w.backgroundColor = .clear; w.hasShadow = false
        w.ignoresMouseEvents = true                      // 클릭을 막지 않는다
        w.level = .screenSaver
        w.collectionBehavior = [.canJoinAllSpaces, .stationary, .ignoresCycle, .fullScreenAuxiliary]
        w.sharingType = Look.sharing
        let v = NSView(frame: NSRect(origin: .zero, size: scr.frame.size)); v.wantsLayer = true
        w.contentView = v
        windows[id] = w
        return (w, scr)
    }

    /// 선이 drawSeconds 동안 한 바퀴 그려진다. 이름표는 선이 다 그려질 때 나타난다.
    private func draw(_ s: BoxSpec) {
        guard let (w, scr) = window(for: s.display), let layer = w.contentView?.layer, let primary = NSScreen.screens.first else { return }
        let ph = primary.frame.height
        let sf = scr.frame
        // 전역 CG → 이 창(모니터) 안 Cocoa 좌표
        func local(_ r: CGRect) -> CGRect { CGRect(x: r.minX - sf.minX, y: (ph - r.maxY) - sf.minY, width: r.width, height: r.height) }
        let sh = CAShapeLayer()
        sh.path = BoxMark.path(local(s.rect))
        sh.strokeColor = BoxMark.cg(s.color); sh.fillColor = nil; sh.lineWidth = BoxMark.line
        sh.lineJoin = .round; sh.lineCap = .round
        sh.shadowColor = CGColor(gray: 0, alpha: 1); sh.shadowOpacity = 0.35; sh.shadowRadius = 2; sh.shadowOffset = .zero
        let a = CABasicAnimation(keyPath: "strokeEnd"); a.fromValue = 0; a.toValue = 1; a.duration = BoxMark.drawSeconds
        a.timingFunction = CAMediaTimingFunction(name: .easeOut)
        sh.add(a, forKey: "draw")
        layer.addSublayer(sh)
        let scrCG = CGRect(x: sf.minX, y: ph - sf.maxY, width: sf.width, height: sf.height)
        if let lr = BoxMark.labelRect(for: s, screen: scrCG) {
            let k = scr.backingScaleFactor
            let lab = CALayer(); lab.frame = local(lr); lab.contentsScale = k
            if let ctx = CGContext(data: nil, width: Int(lr.width * k), height: Int(lr.height * k), bitsPerComponent: 8, bytesPerRow: 0,
                                   space: CGColorSpace(name: CGColorSpace.sRGB)!, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) {
                BoxMark.drawLabel(s.text ?? "", color: s.color, in: ctx, rect: CGRect(x: 0, y: 0, width: lr.width * k, height: lr.height * k), scale: k)
                lab.contents = ctx.makeImage()
            }
            lab.opacity = 0
            let f = CABasicAnimation(keyPath: "opacity"); f.fromValue = 0; f.toValue = 1
            f.beginTime = CACurrentMediaTime() + BoxMark.drawSeconds * 0.8; f.duration = 0.12; f.fillMode = .forwards; f.isRemovedOnCompletion = false
            lab.add(f, forKey: "in")
            layer.addSublayer(lab)
        }
        w.orderFrontRegardless()
    }
}
