import AppKit

/// 한 번 읽은 값으로 첫 줄과 네 권한 칸을 함께 갱신한다. 보드·시험은 시스템 권한을 조회하지 않는다.
struct StatusState: Equatable {
    enum Headline: Equatable {
        case permissions(Int), chooseMode, waiting, ready

        var text: String {
            switch self {
            case .permissions(let count): return "권한 \(count)개가 필요해요"
            case .chooseMode: return "모드를 골라 주세요"
            case .waiting: return "연결을 기다리고 있어요"
            case .ready: return "준비됐어요"
            }
        }
    }

    var granted: Set<SetupPerm.ID>
    var connected: Bool
    var mode: String?
    var textOnly: Bool
    var talkKey: String
    var confirmDelete: Bool
    var scale: CGFloat

    var missing: Set<SetupPerm.ID> {
        let required = textOnly ? SetupPerm.required : SetupPerm.required.union([.mic])
        return required.subtracting(granted)
    }

    var headline: Headline {
        if !missing.isEmpty { return .permissions(missing.count) }
        guard mode == "chatgpt" || mode == "local" else { return .chooseMode }
        return connected ? .ready : .waiting
    }

    var modeInfo: (title: String, message: String) {
        switch mode {
        case "chatgpt": return ("ChatGPT 모드", "화면 그림이 OpenAI로 갑니다.")
        case "local": return ("로컬 모드", "화면이 밖으로 나가지 않습니다.\n이 맥이나 선택한 모델 서버에서만 봅니다.")
        default: return ("모드 선택 전", "ChatGPT 또는 로컬 모드를 고르세요.")
        }
    }
}

/// 시스템 설정의 해당 쪽만 여는 표준 단추. 보드도 같은 크기와 그리기를 쓴다.
final class PermissionButton: NSButton {
    let id: SetupPerm.ID
    init(_ perm: SetupPerm, font: NSFont, pad: CGFloat, height: CGFloat) {
        id = perm.id
        super.init(frame: .zero)
        title = "설정 열기"; self.font = font
        isBordered = false
        target = self; action = #selector(openSettings)
        setAccessibilityLabel("\(perm.name) 설정 열기")
        let size = (title as NSString).size(withAttributes: [.font: font])
        frame.size = NSSize(width: ceil(size.width) + 2 * pad, height: max(height, ceil(size.height) + 8))
    }
    required init?(coder: NSCoder) { fatalError() }

    override func draw(_ dirtyRect: NSRect) {
        let radius = bounds.height / 2
        (isHighlighted ? Look.notice : Look.mint).setFill()
        NSBezierPath(roundedRect: bounds, xRadius: radius, yRadius: radius).fill()
        let attrs: [NSAttributedString.Key: Any] = [.font: font!, .foregroundColor: Look.onMint]
        let size = (title as NSString).size(withAttributes: attrs)
        (title as NSString).draw(at: NSPoint(x: bounds.midX - size.width / 2, y: bounds.midY - size.height / 2), withAttributes: attrs)
    }

    @objc private func openSettings() {
        if let url = URL(string: SetupPerm.get(id).pane) { NSWorkspace.shared.open(url) }
    }
}

final class StatusCard: FlippedView {
    let state: StatusState
    private var panels: [NSRect] = []
    private var rules: [NSRect] = []
    private var marks: [(Mark, NSRect, NSColor)] = []
    private var notice = NSRect.zero
    private var scale: CGFloat { state.scale }
    private func s(_ pt: CGFloat) -> CGFloat { round(pt * scale) }
    private var pad: CGFloat { max(24, s(24)) }

    init(_ state: StatusState, maxWidth: CGFloat = .infinity) {
        self.state = state
        let width = min(max(440, round(508 * state.scale)), maxWidth)
        super.init(frame: NSRect(x: 0, y: 0, width: width, height: 1))
        build()
    }
    required init?(coder: NSCoder) { fatalError() }

    /// 먼저 쓸 수 있는 폭에서 높이를 재고, 한 줄 안의 항목은 큰 쪽을 기준으로 정렬한다.
    private func label(_ text: String, _ size: CGFloat, _ weight: NSFont.Weight, _ color: NSColor,
                       width: CGFloat, right: Bool = false) -> NSTextField {
        let l = NSTextField(wrappingLabelWithString: text)
        l.font = .systemFont(ofSize: max(size < 15 ? 12 : 13, s(size)), weight: weight)
        l.textColor = color
        l.alignment = right ? .right : .left
        l.lineBreakMode = .byWordWrapping
        l.preferredMaxLayoutWidth = width
        l.frame.size = NSSize(width: width, height: ceil(l.sizeThatFits(NSSize(width: width, height: .greatestFiniteMagnitude)).height))
        addSubview(l)
        return l
    }

    private func header(at top: CGFloat) -> CGFloat {
        let width = bounds.width - 2 * pad
        let linked = state.connected
        let color = linked ? Look.mint : Look.coral
        let badge = label(linked ? "연결됨" : "연결 안 됨", 15, .semibold, color, width: s(92), right: true)
        badge.sizeToFit()
        let x = bounds.width - pad - badge.frame.width
        let d = s(32), tx = pad + d + s(10)
        let title = label(state.headline.text, 28, .bold, Look.text, width: x - s(36) - tx)
        let h = max(d, title.frame.height, badge.frame.height)
        let mid = top + h / 2
        title.frame.origin = NSPoint(x: tx, y: mid - title.frame.height / 2)
        badge.frame.origin = NSPoint(x: x, y: mid - badge.frame.height / 2)
        marks.append((linked ? .link : .off, NSRect(x: x - s(23), y: mid - s(10), width: s(20), height: s(20)), color))
        let glyph: Mark
        switch state.headline {
        case .permissions: glyph = .warning
        case .chooseMode: glyph = .mode
        case .waiting: glyph = .thinking
        case .ready: glyph = .ok
        }
        marks.append((glyph, NSRect(x: pad, y: mid - d / 2, width: d, height: d), glyph == .warning ? Look.coral : Look.mint))
        var y = top + h
        if state.headline == .waiting {
            let hint = label("브레인이 켜지면 저절로 붙습니다.", 14, .regular, Look.dim, width: width)
            hint.frame.origin = NSPoint(x: pad, y: y + s(6))
            y = hint.frame.maxY
        }
        return y
    }

    private func permission(_ perm: SetupPerm, at origin: NSPoint, width: CGFloat) -> CGFloat {
        let inset = s(12), inner = width - inset * 2
        let x = origin.x + inset
        let name = label(perm.name, 16, .semibold, Look.text, width: inner)
        name.frame.origin = NSPoint(x: x, y: origin.y + inset)
        name.toolTip = perm.why
        let needed = state.missing.contains(perm.id)
        let off = perm.id == .mic && state.textOnly
        let color = off ? Look.dim : (needed ? Look.coral : Look.mint)
        let button = needed ? PermissionButton(perm, font: .systemFont(ofSize: max(13, s(14)), weight: .semibold),
                                               pad: s(12), height: s(32)) : nil
        let d = s(20), gap = s(4)
        let space = inner - d - gap
        let bw = button.map { $0.frame.width + gap } ?? 0
        let stacked = space - bw < max(46, s(50))
        let badge = label(off ? "꺼짐 · 글로만" : (needed ? "필요함" : "허용됨"), 15, .semibold, color,
                          width: stacked ? space : space - bw)
        let y = name.frame.maxY + s(5)
        let h = max(s(32), badge.frame.height, stacked ? 0 : button?.frame.height ?? 0)
        badge.frame.origin = NSPoint(x: x + d + gap, y: y + (h - badge.frame.height) / 2)
        marks.append((off ? .off : (needed ? .warning : .ok), NSRect(x: x, y: y + (h - d) / 2, width: d, height: d), color))
        var bottom = y + h
        if let button {
            button.frame.origin = NSPoint(x: x + inner - button.frame.width, y: stacked ? bottom + gap : y + (h - button.frame.height) / 2)
            addSubview(button)
            bottom = max(bottom, button.frame.maxY)
        }
        return bottom + inset - origin.y
    }

    private func build() {
        let width = bounds.width - 2 * pad
        let gap = s(8), tile = (width - gap) / 2
        var y = header(at: pad) + s(16)
        for i in stride(from: 0, to: SetupPerm.all.count, by: 2) {
            let a = NSPoint(x: pad, y: y), b = NSPoint(x: pad + tile + gap, y: y)
            let h = max(permission(SetupPerm.all[i], at: a, width: tile), permission(SetupPerm.all[i+1], at: b, width: tile))
            for p in [a, b] { panels.append(NSRect(origin: p, size: NSSize(width: tile, height: h))) }
            y += h + gap
        }
        y += gap
        let key = StatusWindow.talkKeyName(state.talkKey)
        let rows = [("말하기 키", state.textOnly ? "\(key) 두 번 · 글로 지시" : "\(key) 누르는 동안"),
                    ("멈춤", "Esc 두 번"), ("삭제 전에 묻기", state.confirmDelete ? "켬" : "끔")]
        for (i, row) in rows.enumerated() {
            if i > 0 { rules.append(NSRect(x: pad, y: y, width: width, height: 1)) }
            let left = label(row.0, 16, .medium, Look.dim, width: s(110))
            let right = label(row.1, 16, .semibold, Look.text, width: width - s(122), right: true)
            let h = max(s(40), max(left.frame.height, right.frame.height) + s(16))
            left.frame.origin = NSPoint(x: pad, y: y + (h - left.frame.height) / 2)
            right.frame.origin = NSPoint(x: pad + s(122), y: y + (h - right.frame.height) / 2)
            y += h
        }
        y += s(14)
        let info = state.modeInfo
        let x = pad + s(52), w = width - s(68)
        let title = label(info.title, 17, .bold, Look.notice, width: w)
        title.frame.origin = NSPoint(x: x, y: y + s(14))
        let message = label(info.message, 16, .medium, Look.notice, width: w)
        message.frame.origin = NSPoint(x: x, y: title.frame.maxY + s(3))
        let change = label("메뉴 막대의 바다풀 아이콘을 눌러 모드를 바꿉니다.", 14, .regular, Look.notice, width: w)
        change.frame.origin = NSPoint(x: x, y: message.frame.maxY + s(6))
        notice = NSRect(x: pad, y: y, width: width, height: change.frame.maxY + s(14) - y)
        marks.append((.screen, NSRect(x: pad + s(16), y: title.frame.midY - s(12), width: s(24), height: s(24)), Look.notice))
        let note = label("아이콘이 안 보이면 메뉴 막대가 꽉 찬 것입니다.\n\(SetupLook.appName)를 다시 열면 이 창이 뜹니다.", 14, .regular, Look.dim, width: width)
        note.frame.origin = NSPoint(x: pad, y: notice.maxY + s(16))
        frame.size.height = ceil(note.frame.maxY + pad)
    }

    override func draw(_ dirtyRect: NSRect) {
        Look.ink.setFill(); bounds.fill()
        let r = s(12)
        Look.well.setFill()
        for tile in panels { NSBezierPath(roundedRect: tile, xRadius: r, yRadius: r).fill() }
        Look.edge.setFill()
        for line in rules { line.fill() }
        Look.info.setFill(); NSBezierPath(roundedRect: notice, xRadius: r, yRadius: r).fill()
        for (mark, rect, color) in marks { mark.draw(in: rect, color: color) }
    }
}

/// 창의 제목과 닫기 단추는 macOS가 그린다. 긴 키 이름이나 작은 화면에서는 내용만 스크롤한다.
final class StatusWindow: NSObject {
    var inputMonitoring: () -> Bool = { false }
    var connected: () -> Bool = { false }
    private var win: NSWindow?
    private var timer: Timer?

    static func talkKeyName(_ k: String) -> String {
        switch k {
        case "right_option": return "오른쪽 Option"
        case "right_control": return "오른쪽 Control"
        case "right_command": return "오른쪽 Command"
        case "right_shift": return "오른쪽 Shift"
        case "fn": return "fn"
        default: return k.uppercased()
        }
    }

    func show() {
        if win == nil {
            let w = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 508, height: 500), styleMask: [.titled, .closable],
                             backing: .buffered, defer: false)
            w.title = SetupLook.appName
            w.appearance = NSAppearance(named: .darkAqua)
            w.backgroundColor = Look.ink; w.titlebarAppearsTransparent = true
            w.isReleasedWhenClosed = false; w.level = .floating
            let scroll = NSScrollView(frame: w.contentView!.bounds)
            scroll.drawsBackground = false; scroll.borderType = .noBorder
            scroll.scrollerStyle = .overlay; scroll.scrollerKnobStyle = .light
            w.contentView = scroll
            win = w
        }
        refresh()
        NSApp.activate(ignoringOtherApps: true)
        win?.center()
        win?.makeKeyAndOrderFront(nil)
        timer?.invalidate()
        timer = Timer.scheduledTimer(withTimeInterval: 1, repeats: true) { [weak self] _ in
            guard let self, let w = self.win, w.isVisible else { self?.timer?.invalidate(); return }
            self.refresh()
        }
    }

    func refresh() {
        guard let w = win, let scroll = w.contentView as? NSScrollView else { return }
        var granted = SetupPerm.granted
        if !inputMonitoring() { granted.remove(.input) }
        let c = Config.shared
        let state = StatusState(granted: granted, connected: connected(), mode: c.mode, textOnly: c.voice == "text_only",
                                talkKey: c.talk_key, confirmDelete: c.confirm_delete, scale: Look.scale)
        let visible = (w.screen ?? NSScreen.main)?.visibleFrame ?? w.frame
        let old = scroll.documentView as? StatusCard
        let maxH = visible.height - (w.frame.height - scroll.frame.height) - 24
        // 같은 상태를 매초 다시 그려 단추 초점이나 스크롤 위치를 잃지 않는다.
        if let old, old.state == state, old.frame.width <= visible.width,
           scroll.frame.height == min(old.frame.height, maxH) { return }
        let card = StatusCard(state, maxWidth: visible.width)
        let offset = scroll.contentView.bounds.origin
        let height = min(card.frame.height, maxH)
        scroll.hasVerticalScroller = height < card.frame.height
        let frame = w.frameRect(forContentRect: NSRect(x: 0, y: 0, width: card.frame.width, height: height))
        let origin = NSPoint(x: w.frame.midX - frame.width / 2, y: w.frame.maxY - frame.height)
        let newFrame = NSRect(origin: origin, size: frame.size)
        w.setFrame(w.constrainFrameRect(newFrame, to: w.screen), display: false)
        scroll.documentView = card
        card.scroll(offset)
    }
}
