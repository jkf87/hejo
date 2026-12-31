import AppKit
import CoreText
import QuartzCore

/// 답을 보이는 방식. 근거: docs/evidence_skydive.md (손글씨 394번·121초·한글 오자 ↔ 이름표 20번·20초·오자 없음).
enum InkStyle: String {
    case hand, label

    /// 정하지 않으면: 한글이 있거나 두 줄 이상이면 label, 숫자·짧은 영문 한 줄이면 hand.
    static let handMaxChars = 20
    static func resolve(_ text: String, _ style: String?) -> InkStyle {
        if let s = style, let v = InkStyle(rawValue: s) { return v }
        let t = text.trimmingCharacters(in: .whitespacesAndNewlines)
        if t.contains(where: \.isNewline) { return .label }
        if t.unicodeScalars.contains(where: { (0xAC00...0xD7A3).contains($0.value) || (0x1100...0x11FF).contains($0.value) || (0x3130...0x318F).contains($0.value) }) { return .label }
        return t.count <= handMaxChars ? .hand : .label
    }

    /// 이름표에 넣을 줄. 빈 줄은 뺀다.
    static func lines(_ text: String) -> [String] {
        text.split(whereSeparator: \.isNewline).map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }
    }
}

/// 이름표 한 줄의 모양(hejo 고유): 짙은 먹색 둥근 카드, 따뜻한 흰 글자, 첫 줄만 민트, 옅은 그림자.
/// 긴 줄은 두 줄까지 접고, 그래도 넘치면 둘째 줄 끝을 말줄임한다. 크기는 Look.scale(설정 ui_scale)을 따른다.
/// 첫 카드 오른쪽에는 닫기 X 자리를 비워 둔다(X 는 누를 수 있는 TapView 가 그린다).
enum LabelCard {
    static var k: CGFloat { Look.scale }
    static var fontSize: CGFloat { round(20 * k * 2) / 2 }
    static var padX: CGFloat { round(18 * k) }
    static var padY: CGFloat { round(11 * k) }
    static var radius: CGFloat { Look.s(16) }
    static var gap: CGFloat { round(8 * k) }
    static var maxWidth: CGFloat { round(660 * k) }
    static var lineH: CGFloat { ceil(fontSize * 1.32) }
    /// 닫기 X 지름(24pt 이상).
    static var closeSize: CGFloat { max(24, round(28 * k)) }
    static var closeRoom: CGFloat { closeSize + round(8 * k) }
    /// 그림자 자리(카드 그림 둘레 여백).
    static var margin: CGFloat { round(16 * k) }
    static let maxLines = 2

    static var font: CTFont { NSFont.systemFont(ofSize: fontSize, weight: .semibold) as CTFont }
    static func color(first: Bool) -> NSColor { first ? Look.mint : Look.text }

    static func width(_ l: CTLine) -> CGFloat { CGFloat(CTLineGetTypographicBounds(l, nil, nil, nil) - CTLineGetTrailingWhitespaceWidth(l)) }

    /// 글을 폭 안에 maxLines 줄까지 접는다. 남으면 마지막 줄 끝을 말줄임.
    static func wrap(_ s: String, width avail: CGFloat, first: Bool, maxLines: Int = maxLines) -> [CTLine] {
        let at: [NSAttributedString.Key: Any] = [.font: font, .foregroundColor: color(first: first)]
        let attr = NSAttributedString(string: s, attributes: at)
        let ts = CTTypesetterCreateWithAttributedString(attr)
        let n = attr.length
        var out: [CTLine] = [], start = 0
        while start < n && out.count < maxLines {
            if out.count == maxLines - 1 {
                let rest = CTTypesetterCreateLine(ts, CFRange(location: start, length: n - start))
                if width(rest) <= avail { out.append(rest) }
                else {
                    let dots = CTLineCreateWithAttributedString(NSAttributedString(string: "…", attributes: at))
                    out.append(CTLineCreateTruncatedLine(rest, Double(avail), .end, dots) ?? rest)
                }
                break
            }
            var cnt = CTTypesetterSuggestLineBreak(ts, start, Double(avail))
            if cnt <= 0 { cnt = n - start }
            out.append(CTTypesetterCreateLine(ts, CFRange(location: start, length: cnt)))
            start += cnt
            // 다음 줄 앞의 빈칸은 건너뛴다.
            let ns = attr.string as NSString
            while start < n, ns.character(at: start) == 0x20 { start += 1 }
        }
        return out
    }

    static func textWidth(close: Bool) -> CGFloat { maxWidth - padX * 2 - (close ? closeRoom : 0) }

    static func lines(_ s: String, first: Bool = false, close: Bool = false, wrapLines: Bool = true) -> [CTLine] {
        wrap(s, width: textWidth(close: close), first: first, maxLines: wrapLines ? maxLines : 1)
    }

    static func size(_ s: String, first: Bool = false, close: Bool = false, wrapLines: Bool = true) -> CGSize {
        let ls = lines(s, first: first, close: close, wrapLines: wrapLines)
        let w = ls.map(width).max() ?? 0
        let h = lineH * CGFloat(max(1, ls.count)) + padY * 2
        return CGSize(width: ceil(w + padX * 2 + (close ? closeRoom : 0)), height: ceil(max(h, close ? closeSize + padY : 0)))
    }

    /// 줄마다 카드 하나. 첫 카드는 민트 글자에 닫기 X 자리. 덩어리가 maxHeight 를 넘으면 접지 않고 한 줄로 줄인다.
    static func cards(_ lines: [String], close: Bool = true, maxHeight: CGFloat = .infinity) -> (sizes: [CGSize], wrap: Bool) {
        func make(_ w: Bool) -> [CGSize] { lines.enumerated().map { size($0.element, first: $0.offset == 0, close: close && $0.offset == 0, wrapLines: w) } }
        let a = make(true)
        if a.map(\.height).reduce(0, +) + gap * CGFloat(max(0, a.count - 1)) <= maxHeight { return (a, true) }
        return (make(false), false)
    }

    static func blockSize(_ lines: [String], close: Bool = true, maxHeight: CGFloat = .infinity) -> CGSize {
        let ss = cards(lines, close: close, maxHeight: maxHeight).sizes
        return CGSize(width: ss.map(\.width).max() ?? 0, height: ss.map(\.height).reduce(0, +) + gap * CGFloat(max(0, ss.count - 1)))
    }

    /// 카드 안 닫기 X 자리(카드 왼쪽 아래 원점, CG 좌표).
    static func closeRect(card sz: CGSize) -> CGRect {
        let single = lineH + padY * 2
        let inset = max(round(6 * k), (single - closeSize) / 2)
        return CGRect(x: sz.width - inset - closeSize, y: sz.height - inset - closeSize, width: closeSize, height: closeSize)
    }

    /// 카드 하나를 그린다. ctx 는 왼쪽 아래가 원점(CG 기본). xMark: X 도 그림에 넣는다(보드·PNG 용).
    static func draw(_ s: String, first: Bool = false, close: Bool = false, wrapLines: Bool = true, xMark: Bool = false, active: Bool = true,
                     in ctx: CGContext, at o: CGPoint) {
        let sz = size(s, first: first, close: close, wrapLines: wrapLines)
        let r = CGRect(origin: o, size: sz)
        let path = CGPath(roundedRect: r, cornerWidth: radius, cornerHeight: radius, transform: nil)
        ctx.saveGState()
        ctx.setShadow(offset: CGSize(width: 0, height: -round(3 * k)), blur: round(12 * k), color: CGColor(red: 0, green: 0, blue: 0, alpha: 0.30))
        ctx.addPath(path); ctx.setFillColor(Look.ink.cgColor); ctx.fillPath()
        ctx.restoreGState()
        ctx.addPath(CGPath(roundedRect: r.insetBy(dx: 0.5, dy: 0.5), cornerWidth: radius - 0.5, cornerHeight: radius - 0.5, transform: nil))
        ctx.setStrokeColor(Look.edge.cgColor); ctx.setLineWidth(1); ctx.strokePath()
        let f = font
        let asc = CTFontGetAscent(f), desc = CTFontGetDescent(f)
        for (i, l) in lines(s, first: first, close: close, wrapLines: wrapLines).enumerated() {
            let top = o.y + sz.height - padY - CGFloat(i) * lineH
            ctx.textPosition = CGPoint(x: o.x + padX, y: top - (lineH - asc - desc) / 2 - asc)
            CTLineDraw(l, ctx)
        }
        if close && xMark {
            NSGraphicsContext.saveGraphicsState()
            NSGraphicsContext.current = NSGraphicsContext(cgContext: ctx, flipped: false)
            Look.drawClose(closeRect(card: sz).offsetBy(dx: o.x, dy: o.y).insetBy(dx: 1, dy: 1), active: active)
            NSGraphicsContext.restoreGraphicsState()
        }
    }

    /// 카드 한 장 그림(레이어 내용·PNG 용). 둘레에 margin 만큼 그림자 자리.
    static func image(_ s: String, first: Bool = false, close: Bool = false, wrapLines: Bool = true, scale: CGFloat) -> CGImage? {
        let sz = size(s, first: first, close: close, wrapLines: wrapLines)
        let m = margin
        guard let ctx = CGContext(data: nil, width: Int((sz.width + m * 2) * scale), height: Int((sz.height + m * 2) * scale), bitsPerComponent: 8, bytesPerRow: 0,
                                  space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { return nil }
        ctx.scaleBy(x: scale, y: scale)
        draw(s, first: first, close: close, wrapLines: wrapLines, in: ctx, at: CGPoint(x: m, y: m))
        return ctx.makeImage()
    }

    /// 덩어리 전체를 ctx 에 그린다. top: 덩어리 왼쪽 위(CG 좌표, 아래가 원점이므로 위쪽 y).
    static func drawBlock(_ lines: [String], in ctx: CGContext, topLeft: CGPoint, xMark: Bool = true, active: Bool = true, maxHeight: CGFloat = .infinity) {
        let (ss, w) = cards(lines, maxHeight: maxHeight)
        var y = topLeft.y
        for (i, l) in lines.enumerated() {
            y -= ss[i].height
            draw(l, first: i == 0, close: i == 0, wrapLines: w, xMark: xMark, active: active, in: ctx, at: CGPoint(x: topLeft.x, y: y))
            y -= gap
        }
    }
}

/// 이름표 덩어리를 놓을 자리. 근거: 01_b 창 아래 빈 바탕, 08_b 창 오른쪽 여백.
/// 좌표는 모두 전역 CG(왼쪽 위 원점, y 아래로). 돌려주는 값은 덩어리의 왼쪽 위.
enum LabelLayout {
    static let gap: CGFloat = 12

    static func place(block: CGSize, anchor: CGPoint, screen: CGRect, window: CGRect?) -> CGPoint {
        func clamp(_ p: CGPoint) -> CGPoint {
            CGPoint(x: min(max(screen.minX + 8, p.x), screen.maxX - block.width - 8),
                    y: min(max(screen.minY + 28, p.y), screen.maxY - block.height - 8))
        }
        var cands: [CGPoint] = []
        if let w = window {
            let ay = min(max(anchor.y, w.minY), w.maxY - block.height)
            cands += [CGPoint(x: w.maxX + gap, y: ay),                       // 창 밖 오른쪽
                      CGPoint(x: w.minX, y: w.maxY + gap),                     // 창 밖 아래(왼쪽 맞춤)
                      CGPoint(x: w.minX - gap - block.width, y: ay),           // 창 밖 왼쪽
                      CGPoint(x: w.minX, y: w.minY - gap - block.height),      // 창 밖 위
                      CGPoint(x: w.maxX - block.width - gap, y: w.minY + 48)]  // 창 안 오른쪽 여백
        }
        cands.append(anchor)
        func cost(_ p: CGPoint) -> (CGFloat, CGFloat) {
            let r = CGRect(origin: p, size: block)
            let over = window.map { r.intersection($0) }.map { $0.isNull ? 0 : $0.width * $0.height } ?? 0
            return (over, hypot(r.midX - anchor.x, r.midY - anchor.y))
        }
        return cands.map(clamp).min { cost($0) < cost($1) }!
    }

    /// 맨 앞 앱의 가장 위 보통 창(layer 0) 둘레. 창 제목은 읽지 않는다.
    static func frontWindow() -> CGRect? {
        guard let front = NSWorkspace.shared.frontmostApplication else { return nil }
        let list = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]] ?? []
        for w in list where (w[kCGWindowOwnerPID as String] as? Int32) == front.processIdentifier && (w[kCGWindowLayer as String] as? Int) == 0 {
            if let b = w[kCGWindowBounds as String] as? NSDictionary, let r = CGRect(dictionaryRepresentation: b), r.width > 80, r.height > 60 { return r }
        }
        return nil
    }

    /// 확인용 그림: 가상 화면(1512x982)에 창 하나와 이름표를 놓아 PNG 로. 실제 화면은 쓰지 않는다.
    static func demoPNG(lines: [String], window: CGRect, anchor: CGPoint, to path: String) -> CGPoint? {
        let scr = CGRect(x: 0, y: 0, width: 1512, height: 982), scale: CGFloat = 2
        guard let ctx = CGContext(data: nil, width: Int(scr.width * scale), height: Int(scr.height * scale), bitsPerComponent: 8, bytesPerRow: 0,
                                  space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { return nil }
        ctx.scaleBy(x: scale, y: scale)
        let flip = { (r: CGRect) in CGRect(x: r.minX, y: scr.height - r.maxY, width: r.width, height: r.height) }
        ctx.setFillColor(CGColor(red: 0.42, green: 0.55, blue: 0.62, alpha: 1)); ctx.fill(scr)        // 바탕
        ctx.setFillColor(CGColor(gray: 0.97, alpha: 1)); ctx.fill(flip(window))                       // 창
        ctx.setFillColor(CGColor(gray: 0.86, alpha: 1)); ctx.fill(flip(CGRect(x: window.minX, y: window.minY, width: window.width, height: 28)))
        for i in 0..<12 {   // 본문 줄 흉내
            ctx.setFillColor(CGColor(gray: 0.78, alpha: 1))
            ctx.fill(flip(CGRect(x: window.minX + 30, y: window.minY + 60 + CGFloat(i) * 26, width: window.width * (i % 3 == 2 ? 0.45 : 0.8), height: 9)))
        }
        ctx.setFillColor(CGColor(red: 0.85, green: 0.2, blue: 0.1, alpha: 1)); ctx.fillEllipse(in: flip(CGRect(x: anchor.x - 4, y: anchor.y - 4, width: 8, height: 8)))
        let block = LabelCard.blockSize(lines)
        let o = place(block: block, anchor: anchor, screen: scr, window: window)
        LabelCard.drawBlock(lines, in: ctx, topLeft: CGPoint(x: o.x, y: scr.height - o.y))
        guard let img = ctx.makeImage(), let dst = CGImageDestinationCreateWithURL(URL(fileURLWithPath: path) as CFURL, "public.png" as CFString, 1, nil) else { return nil }
        CGImageDestinationAddImage(dst, img, nil); CGImageDestinationFinalize(dst)
        return o
    }
}
