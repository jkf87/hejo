import AppKit
import ImageIO

/// 실제 상태 뷰에만 예시 데이터를 넣는다. 창과 시스템 설정, 권한 요청은 만들지 않는다.
enum StatusBoard {
    static let samples: [(String, StatusState)] = {
        let ready = StatusState(granted: Set(SetupPerm.ID.allCases), connected: true, mode: "chatgpt", textOnly: false,
                                talkKey: "right_command", confirmDelete: true, scale: 1)
        var missing = ready; missing.granted = [.screen, .input]
        var choosing = ready; choosing.mode = nil
        var waiting = ready; waiting.connected = false
        var local = ready; local.mode = "local"
        var text = ready; text.textOnly = true; text.granted = SetupPerm.required; text.confirmDelete = false
        var large = missing; large.scale = 1.6
        var long = ready; long.scale = 0.8
        long.talkKey = "오른쪽 Command + 오른쪽 Shift + Control + Option + KeyboardFunctionKeyWithAnExtraLongName"
        return [("01    모두 됨", ready), ("02    권한 2개 필요", missing),
                ("03    모드 선택 전", choosing), ("04    연결 대기", waiting),
                ("05    로컬 모드", local), ("06    글로만", text),
                ("07    ui_scale 1.6", large), ("08    긴 키 이름  ·  ui_scale 0.8", long)]
    }()

    static func render(to path: String) -> Bool {
        _ = NSApplication.shared
        let cards = samples.map { StatusCard($0.1) }
        let rows = stride(from: 0, to: cards.count, by: 2)
        let gap: CGFloat = 40, title: CGFloat = 38, caption: CGFloat = 36, top: CGFloat = 88
        let col = rows.map { cards[$0].frame.width + cards[$0+1].frame.width }.max()! + 3 * gap
        let height = rows.reduce(top) { $0 + max(cards[$1].frame.height, cards[$1+1].frame.height) + caption + title + gap }
        guard let ctx = CGContext(data: nil, width: Int(col * 2), height: Int(height), bitsPerComponent: 8, bytesPerRow: 0,
                                  space: CGColorSpace(name: CGColorSpace.sRGB)!, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { return false }
        let c = UIBoard.Canvas(ctx: ctx, height: height)
        for dark in [false, true] {
            let start: CGFloat = dark ? col : 0
            let ink = dark ? Look.text : Look.onMint
            ctx.setFillColor(Look.rgb(dark ? 0x222e35 : 0xf4f6f5).cgColor)
            ctx.fill(CGRect(x: start, y: 0, width: col, height: height))
            c.text(dark ? "해조 상태    /    어두운 화면" : "해조 상태    /    밝은 화면",
                   at: CGPoint(x: start + gap, y: 26), size: 24, color: ink)
            var y = top
            for i in rows {
                let a = cards[i].frame, b = cards[i+1].frame
                let space = floor((col - a.width - b.width) / 3)
                for j in [i, i+1] {
                    let card = cards[j]
                    let x = start + (i == j ? space : space * 2 + a.width)
                    c.text(samples[j].0, at: CGPoint(x: x, y: y), size: 18, color: ink, weight: .semibold)
                    let r = CGRect(x: x, y: y + caption, width: card.frame.width, height: title + card.frame.height)
                    // 보드의 제목 막대만 모의 그림이다. 실제 창은 macOS 표준 닫기 단추와 제목을 쓴다.
                    let outline = CGPath(roundedRect: c.cg(r), cornerWidth: 22, cornerHeight: 22, transform: nil)
                    ctx.saveGState()
                    ctx.setShadow(offset: CGSize(width: 0, height: -5), blur: 16, color: CGColor(gray: 0, alpha: 0.19))
                    ctx.setFillColor(Look.ink.cgColor); ctx.addPath(outline); ctx.fillPath()
                    ctx.restoreGState()
                    ctx.setFillColor(Look.rgb(0xff625c).cgColor)
                    ctx.fillEllipse(in: c.cg(CGRect(x: x + 16, y: r.minY + 13, width: 12, height: 12)))
                    c.text(SetupLook.appName, at: CGPoint(x: r.midX - 14, y: r.minY + 10), size: 15, color: Look.text)
                    card.appearance = NSAppearance(named: dark ? .darkAqua : .aqua)
                    guard let img = card.snapshot() else { return false }
                    ctx.saveGState(); ctx.addPath(outline); ctx.clip()
                    c.image(img, CGRect(origin: CGPoint(x: x, y: r.minY + title), size: card.frame.size))
                    ctx.restoreGState()
                    ctx.setStrokeColor(Look.edge.cgColor); ctx.addPath(outline); ctx.strokePath()
                    if j == cards.count - 1 {
                        guard menu(c, x: x, y: r.maxY + gap, width: r.width, dark: dark) else { return false }
                    }
                }
                y += max(a.height, b.height) + caption + title + gap
            }
        }
        guard let img = ctx.makeImage(), let dst = CGImageDestinationCreateWithURL(URL(fileURLWithPath: path) as CFURL, "public.png" as CFString, 1, nil) else { return false }
        CGImageDestinationAddImage(dst, img, nil)
        return CGImageDestinationFinalize(dst)
    }

    /// 메뉴 막대도 앱에 쓰는 템플릿을 그대로 찍는다. 아래쪽은 같은 경로를 네 배로 그린다.
    private static func menu(_ c: UIBoard.Canvas, x: CGFloat, y: CGFloat, width: CGFloat, dark: Bool) -> Bool {
        let ink = dark ? NSColor.white : Look.onMint
        let ctx = c.ctx
        c.text("메뉴 막대   ·   18px / 72px", at: CGPoint(x: x, y: y), size: 18, color: ink)
        let bar = CGRect(x: x, y: y + 42, width: width, height: 174)
        ctx.setFillColor(Look.rgb(dark ? 0x12181c : 0xe1e8e8).cgColor)
        ctx.addPath(CGPath(roundedRect: c.cg(bar), cornerWidth: 14, cornerHeight: 14, transform: nil)); ctx.fillPath()
        for (i, state) in MenuIcon.allCases.enumerated() {
            let mid = x + (CGFloat(i) + 0.5) * width / 4
            for side: CGFloat in [18, 72] {
                guard let mask = state.raster(side) else { return false }
                let box = c.cg(CGRect(x: mid - side / 2, y: bar.minY + (side == 18 ? 16 : 52), width: side, height: side))
                ctx.saveGState(); ctx.clip(to: box, mask: mask); ctx.setFillColor(ink.cgColor); ctx.fill(box); ctx.restoreGState()
            }
            let w = (state.title as NSString).size(withAttributes: [.font: NSFont.systemFont(ofSize: 15, weight: .semibold)]).width
            c.text(state.title, at: CGPoint(x: mid - w / 2, y: bar.minY + 136), size: 15, color: ink, weight: .semibold)
        }
        return true
    }
}
