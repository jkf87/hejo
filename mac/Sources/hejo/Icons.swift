import AppKit
import ImageIO

/// 시안의 절대 좌표를 그대로 쓴다. 좌표 원점은 왼쪽 위.
private extension CGMutablePath {
    func m(_ x: CGFloat, _ y: CGFloat) { move(to: CGPoint(x: x, y: y)) }
    func l(_ x: CGFloat, _ y: CGFloat) { addLine(to: CGPoint(x: x, y: y)) }
    func q(_ a: CGFloat, _ b: CGFloat, _ x: CGFloat, _ y: CGFloat) {
        addQuadCurve(to: CGPoint(x: x, y: y), control: CGPoint(x: a, y: b))
    }
    func c(_ a: CGFloat, _ b: CGFloat, _ d: CGFloat, _ e: CGFloat, _ x: CGFloat, _ y: CGFloat) {
        addCurve(to: CGPoint(x: x, y: y), control1: CGPoint(x: a, y: b), control2: CGPoint(x: d, y: e))
    }
}

private func vectorImage(side: CGFloat, units: CGFloat, draw: @escaping (CGContext) -> Void) -> NSImage {
    NSImage(size: NSSize(width: side, height: side), flipped: false) { r in
        guard let ctx = NSGraphicsContext.current?.cgContext else { return false }
        ctx.saveGState()
        ctx.translateBy(x: r.minX, y: r.maxY)
        ctx.scaleBy(x: r.width / units, y: -r.height / units)
        draw(ctx)
        ctx.restoreGState()
        return true
    }
}

enum AppIcon {
    static func image(_ side: CGFloat) -> NSImage {
        side <= 32 ? vectorImage(side: side, units: 16, draw: small) : vectorImage(side: side, units: 1024, draw: large)
    }

    private static func small(_ ctx: CGContext) {
        ctx.setFillColor(Look.rgb(0xfff4d8).cgColor)
        ctx.addPath(CGPath(roundedRect: CGRect(x: 1.5, y: 1.5, width: 13, height: 13), cornerWidth: 3, cornerHeight: 3, transform: nil))
        ctx.fillPath()
        let p = CGMutablePath()
        p.m(8,13); p.c(3,12,5,8,3,6); p.q(6,6,6,9); p.l(8,13)
        p.c(8,10,4,4,10,3); p.c(7,7,11,9,8,13); p.c(11,10,9,7,13,6); p.c(11,9,13,12,8,13)
        ctx.setFillColor(Look.rgb(0x00644d).cgColor); ctx.addPath(p); ctx.fillPath()
    }

    private static func large(_ ctx: CGContext) {
        let space = CGColorSpace(name: CGColorSpace.sRGB)!
        let tile = CGRect(x: 100, y: 100, width: 824, height: 824)
        let sand = CGGradient(colorsSpace: space, colors: [Look.rgb(0xfffef4).cgColor, Look.rgb(0xf8f2d9).cgColor,
                              Look.rgb(0xe9dfb9).cgColor] as CFArray, locations: [0, 0.65, 1])!
        let center = CGPoint(x: tile.minX + 0.35 * tile.width, y: tile.minY + 0.22 * tile.height)
        ctx.saveGState()
        ctx.addPath(CGPath(roundedRect: tile, cornerWidth: 186, cornerHeight: 186, transform: nil)); ctx.clip()
        ctx.drawRadialGradient(sand, startCenter: center, startRadius: 0, endCenter: center,
                               endRadius: 0.89 * tile.width, options: .drawsAfterEndLocation)
        ctx.restoreGState()
        ctx.setStrokeColor(Look.rgb(0x785c24).withAlphaComponent(0.14).cgColor); ctx.setLineWidth(6)
        ctx.addPath(CGPath(roundedRect: tile.insetBy(dx: 3, dy: 3), cornerWidth: 183, cornerHeight: 183, transform: nil))
        ctx.strokePath()

        let left = CGMutablePath()
        left.m(499,789); left.c(368,764,265,693,282,554); left.c(291,487,286,445,244,383)
        left.c(234,368,248,351,268,355); left.c(358,369,414,447,401,551); left.c(390,641,413,710,499,789)
        ctx.setFillColor(Look.rgb(0x48aa72).cgColor); ctx.addPath(left); ctx.fillPath()
        let right = CGMutablePath()
        right.m(501,790); right.c(568,731,601,686,608,601); right.c(617,481,656,425,767,403)
        right.c(790,399,798,419,784,435); right.c(739,488,742,541,730,607); right.c(714,705,633,778,501,790)
        ctx.setFillColor(Look.rgb(0x077468).cgColor); ctx.addPath(right); ctx.fillPath()
        let leaf = CGMutablePath()
        leaf.m(501,790); leaf.c(559,732,603,639,560,518); leaf.c(521,407,540,319,616,244)
        leaf.c(634,226,617,205,594,210); leaf.c(451,242,390,381,433,520); leaf.c(466,620,431,683,501,790)
        let green = CGGradient(colorsSpace: space, colors: [Look.rgb(0x1fa784).cgColor, Look.rgb(0x005244).cgColor] as CFArray,
                               locations: [0, 1])!
        // SVG objectBoundingBox는 잎의 가로와 세로를 따로 1로 맞춘 좌표계다.
        let box = leaf.boundingBoxOfPath
        ctx.saveGState()
        ctx.addPath(leaf); ctx.clip()
        ctx.translateBy(x: box.minX, y: box.minY); ctx.scaleBy(x: box.width, y: box.height)
        ctx.drawLinearGradient(green, start: CGPoint(x: 0.3, y: 0), end: CGPoint(x: 0.7, y: 1),
                               options: [.drawsBeforeStartLocation, .drawsAfterEndLocation])
        ctx.restoreGState()
        let base = CGMutablePath()
        base.m(501,790); base.c(465,724,490,669,475,585); base.c(520,657,515,708,501,790)
        ctx.setFillColor(Look.rgb(0x004d45).cgColor); ctx.addPath(base); ctx.fillPath()
    }

    static func writePNG(_ px: Int, to url: URL) -> Bool {
        guard (1...4096).contains(px),
              let ctx = CGContext(data: nil, width: px, height: px, bitsPerComponent: 8, bytesPerRow: 0,
                                  space: CGColorSpace(name: CGColorSpace.sRGB)!, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue),
              let dst = CGImageDestinationCreateWithURL(url as CFURL, "public.png" as CFString, 1, nil) else { return false }
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = NSGraphicsContext(cgContext: ctx, flipped: false)
        image(CGFloat(px)).draw(in: CGRect(x: 0, y: 0, width: px, height: px))
        NSGraphicsContext.restoreGraphicsState()
        guard let img = ctx.makeImage() else { return false }
        CGImageDestinationAddImage(dst, img, nil)
        return CGImageDestinationFinalize(dst)
    }

    static func writeIconset(_ dir: String) -> Bool {
        try? FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
        for base in [16, 32, 128, 256, 512] {
            for k in [1, 2] {
                let name = "icon_\(base)x\(base)\(k == 2 ? "@2x" : "").png"
                if !writePNG(base * k, to: URL(fileURLWithPath: dir).appendingPathComponent(name)) { return false }
            }
        }
        return true
    }
}

/// 메뉴 막대는 직접 그린 한 색 템플릿을 macOS가 바탕에 맞춰 칠한다.
enum MenuIcon: String, CaseIterable {
    case idle, listening, thinking, acting

    var title: String {
        switch self {
        case .idle: return "쉼"
        case .listening: return "듣는 중"
        case .thinking: return "생각 중"
        case .acting: return "움직이는 중"
        }
    }

    var template: NSImage {
        let img = vectorImage(side: 18, units: 18, draw: draw)
        img.isTemplate = true
        img.accessibilityDescription = "\(SetupLook.appName) · \(title)"
        return img
    }

    func raster(_ side: CGFloat) -> CGImage? {
        let n = Int(side)
        guard let bitmap = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: n, pixelsHigh: n, bitsPerSample: 8,
                                              samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB,
                                              bytesPerRow: 0, bitsPerPixel: 0) else { return nil }
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: bitmap)
        template.draw(in: NSRect(x: 0, y: 0, width: side, height: side))
        NSGraphicsContext.restoreGraphicsState()
        return bitmap.cgImage
    }

    private func draw(_ ctx: CGContext) {
        let p = CGMutablePath()
        switch self {
        case .idle:
            p.m(8.9,17); p.c(1,15,4.5,10,0.8,5); p.q(6,5,6.2,10); p.q(6.2,14,8.9,17)
            p.m(8.9,17); p.c(9.6,12,2,3,12,0.8); p.c(6.8,7,14.5,10,8.9,17)
            p.m(8.9,17); p.c(13,13,10.5,6,17.4,5.2); p.c(14.3,10,17,15,8.9,17)
        case .listening:
            p.m(2,6); p.q(5,7,5,13); p.q(2,12,2,6)
            p.m(16,6); p.q(13,7,13,13); p.q(16,12,16,6)
            p.m(6,4); p.c(6,0,12,0,12,4); p.l(12,9); p.c(12,13,6,13,6,9)
            p.m(7,13); p.l(11,13); p.l(9,17)
        case .thinking:
            p.m(9,17); p.q(3,16,2,8); p.q(6,9,9,17)
            p.m(9,17); p.q(15,16,16,8); p.q(12,9,9,17)
            p.m(9,15); p.q(6,9,9,7); p.q(12,9,9,15)
            for x: CGFloat in [5,9,13] { p.addEllipse(in: CGRect(x: x - 1.3, y: 2.7, width: 2.6, height: 2.6)) }
        case .acting:
            p.m(1,7); p.q(6,7,8,17); p.q(2,15,1,7)
            p.m(11,17); p.q(13,10,17,10); p.q(16,16,11,17)
            p.m(6,1); p.l(16,7); p.l(11,8); p.l(9,12)
        }
        ctx.setFillColor(CGColor(gray: 0, alpha: 1)); ctx.addPath(p); ctx.fillPath()
    }
}

/// 24칸 좌표의 선 그림. 작은 크기에서도 경고와 완료 표시의 안쪽이 흐려지지 않게 같은 색으로 긋는다.
enum Mark {
    case ok, warning, screen, link, off, mode, mic, thinking, pointer, stopped, document, copy

    func draw(in r: NSRect, color: NSColor) {
        guard let graphics = NSGraphicsContext.current else { return }
        let ctx = graphics.cgContext
        ctx.saveGState()
        defer { ctx.restoreGState() }
        ctx.translateBy(x: r.minX, y: graphics.isFlipped ? r.minY : r.maxY)
        ctx.scaleBy(x: r.width / 24, y: (graphics.isFlipped ? 1 : -1) * r.height / 24)
        ctx.setStrokeColor(color.cgColor); ctx.setLineWidth(2)
        ctx.setLineJoin(.round); ctx.setLineCap(.round)
        let p = CGMutablePath()
        func circle() { p.addEllipse(in: CGRect(x: 2, y: 2, width: 20, height: 20)) }
        func rounded(_ x: CGFloat, _ y: CGFloat, _ w: CGFloat, _ h: CGFloat) {
            p.addRoundedRect(in: CGRect(x: x, y: y, width: w, height: h), cornerWidth: 3, cornerHeight: 3)
        }
        switch self {
        case .ok:
            circle(); p.m(7,12); p.l(11,16); p.l(17,9)
        case .warning:
            p.m(10,4); p.q(12,1,14,4); p.l(22,18); p.q(23,21,20,21); p.l(4,21); p.q(1,21,2,18); p.closeSubpath()
            p.m(12,9); p.l(12,13); p.m(12,17); p.l(12.01,17)
        case .off:
            circle(); p.m(7,12); p.l(17,12)
        case .mode:
            rounded(2,3,20,18); p.m(12,3); p.l(12,21)
            p.m(5,11); p.l(7,13); p.l(9,10)
        case .screen:
            rounded(2,4,20,14); p.m(9,21); p.l(15,21); p.m(12,18); p.l(12,21)
            p.m(8,12); p.l(12,8); p.l(16,12); p.m(12,9); p.l(12,15)
        case .link:
            p.m(10,7); p.l(12,5); p.c(17,0,24,7,19,12); p.l(16,15)
            p.m(14,17); p.l(12,19); p.c(7,24,0,17,5,12); p.l(8,9); p.m(8,16); p.l(16,8)
        case .mic:
            rounded(9,2,6,13); p.m(5,11); p.c(5,20.3,19,20.3,19,11)
            p.m(12,18); p.l(12,22); p.m(9,22); p.l(15,22)
        case .thinking:
            circle()
            ctx.setFillColor(color.cgColor)
            for x: CGFloat in [7.5,12,16.5] { ctx.fillEllipse(in: CGRect(x: x - 1.4, y: 10.6, width: 2.8, height: 2.8)) }
        case .pointer:
            p.m(4,2); p.l(20,11); p.l(13,12); p.l(17,20); p.l(13,22); p.l(9,14); p.l(4,19); p.closeSubpath()
        case .stopped:
            circle(); p.addRect(CGRect(x: 9, y: 9, width: 6, height: 6))
        case .document:
            p.m(5,2); p.l(15,2); p.l(20,7); p.l(20,22); p.l(5,22); p.closeSubpath()
            p.m(9,12); p.l(16,12); p.m(9,16); p.l(14,16); p.m(14,2); p.l(14,8); p.l(20,8)
        case .copy:
            rounded(8,8,13,13); p.m(5,16); p.q(3,16,3,14); p.l(3,5); p.q(3,3,5,3); p.l(14,3); p.q(16,3,16,5)
        }
        ctx.addPath(p); ctx.strokePath()
    }
}
