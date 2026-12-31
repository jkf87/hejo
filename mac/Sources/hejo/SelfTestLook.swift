import AppKit

extension SelfTest {
    /// 실제 뷰의 글자·단추 영역과 메뉴 템플릿의 알파 채널을 검사한다. 권한·메뉴 막대에는 접근하지 않는다.
    static func lookTests() {
        _ = NSApplication.shared
        func test(_ ok: Bool, _ title: String) { check(ok, "[모양] " + title) }
        var state = StatusState(granted: [], connected: false, mode: nil, textOnly: false, talkKey: "fn", confirmDelete: true, scale: 1)
        test(state.headline == .permissions(4), "권한이 모드와 연결보다 먼저")
        state.granted = [.screen, .input]
        test(state.headline.text == "권한 2개가 필요해요", "필요한 권한 수")
        state.textOnly = true
        test(state.headline == .permissions(1) && state.missing == [.accessibility], "글로만 쓰면 마이크 제외")
        state.granted = SetupPerm.required
        test(state.headline == .chooseMode && state.headline.text == "모드를 골라 주세요", "모드 선택이 연결보다 먼저")
        state.mode = "chatgpt"
        test(state.headline == .waiting && state.headline.text == "연결을 기다리고 있어요", "연결 대기")
        state.connected = true
        test(state.headline == .ready && state.headline.text == "준비됐어요", "글로만 쓰고 필수 권한 셋 허용")
        state.textOnly = false
        test(state.missing == [.mic], "말로 지시하면 마이크 필요")
        state.granted.insert(.mic)
        test(state.headline == .ready && state.modeInfo.message == "화면 그림이 OpenAI로 갑니다.", "모두 됨과 ChatGPT 안내")
        state.mode = "local"
        test(state.modeInfo.message.contains("화면이 밖으로 나가지 않습니다.") && state.modeInfo.message.contains("서버"), "로컬 서버 범위 안내")

        func fits(_ card: StatusCard) -> Bool {
            let inside = card.bounds.insetBy(dx: 24, dy: 24)
            let views = card.subviews
            for (i, v) in views.enumerated() {
                guard inside.contains(v.frame), !views.prefix(i).contains(where: { v.frame.intersects($0.frame) }) else { return false }
                if let l = v as? NSTextField {
                    let needed = l.sizeThatFits(NSSize(width: l.frame.width, height: .greatestFiniteMagnitude))
                    guard l.frame.height >= ceil(needed.height), (l.font?.pointSize ?? 0) >= 12 else { return false }
                }
            }
            return true
        }
        for k: CGFloat in [0.8, 1, 1.25, 1.6] {
            let cards = StatusBoard.samples.map { pair -> StatusCard in
                var example = pair.1; example.scale = k
                return StatusCard(example)
            }
            test(cards.allSatisfy(fits), "배율 \(k) 상태 8개 · 글자 높이, 겹침, 24pt 여백")
            test(cards.allSatisfy { card in
                let buttons = card.subviews.compactMap { $0 as? PermissionButton }
                return Set(buttons.map(\.id)) == card.state.missing && buttons.count == card.state.missing.count
            }, "배율 \(k) 필요한 권한에만 설정 단추")
            test(cards.last!.frame.height > cards[0].frame.height, "배율 \(k) 긴 키는 줄을 바꿔 높이를 늘림")
        }
        var masks = Set<[UInt8]>()
        for state in MenuIcon.allCases {
            let mask = state.raster(18).map { image -> [UInt8] in
                let rep = NSBitmapImageRep(cgImage: image)
                return (0..<324).map { i in UInt8(255 * (rep.colorAt(x: i % 18, y: i / 18)?.alphaComponent ?? 0)) }
            } ?? []
            test(state.template.isTemplate && mask.contains(where: { $0 > 127 }) && mask.contains(0), "18px 메뉴 템플릿 · \(state.title)")
            masks.insert(mask)
        }
        test(masks.count == 4, "메뉴 네 상태의 실제 픽셀이 모두 다름")
        test(UIBoard.huds.map(\.1) == HUDKind.allCases && HUDKind.from(state: "stopped") == .stopped, "띠 여섯 상태와 멈춤")
        let size = HUDView.size(text: String(repeating: "계속", count: 200), kind: .acting)
        test(size.width - HUDView.textStart - HUDView.reserved(.acting) == HUDView.maxText &&
             HUDView.reserved(.acting) > HUDView.hintWidth, "긴 지시 뒤에도 멈춤 안내 자리 확보")
        let result = ResultView(frame: NSRect(origin: .zero, size: ResultWindow.defaultSize))
        result.set(text: UIBoard.result, ok: true)
        test(result.text == UIBoard.result, "결과 첫 문단 간격을 바꿔도 복사할 원문 보존")
        test(LaunchOptions.usageExit(["--status-board"]) == 2 && LaunchOptions.usageExit(["--icon-png", "24"]) == 2 &&
             LaunchOptions.usageExit(["--status-board", "x.png"]) == nil && LaunchOptions.usageExit(["--icon-png", "48", "x.png"]) == nil,
             "새 그림 옵션의 필수 인수")
        func luminance(_ c: NSColor) -> CGFloat {
            func channel(_ v: CGFloat) -> CGFloat { v <= 0.04045 ? v / 12.92 : pow((v + 0.055) / 1.055, 2.4) }
            return 0.2126 * channel(c.redComponent) + 0.7152 * channel(c.greenComponent) + 0.0722 * channel(c.blueComponent)
        }
        var combinations = [(Look.mint, Look.onMint), (Look.notice, Look.info)]
        for bg in [Look.well, Look.ink] {
            for fg in [Look.text, Look.dim, Look.mint, Look.coral] { combinations.append((fg, bg)) }
        }
        let contrast = combinations.map { (luminance($0.0) + 0.05) / (luminance($0.1) + 0.05) }.min()!
        test(contrast >= 4.5, "상태 글자·단추 최소 명암비 " + String(format: "%.2f:1", Double(contrast)))
    }
}
