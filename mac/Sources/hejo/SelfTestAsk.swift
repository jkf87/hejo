import AppKit
import CoreGraphics

/// FIX_speechlive_1: 두 번 톡톡 판정과 타이핑 칸 시험. 칸은 화면에 띄우지 않는다(보이지 않는 창 안에서 키 처리만 본다).
extension SelfTest {
    static func askTests() {
        // 1. 톡톡 판정(순수 계산)
        var tc = TapCounter()
        var r = [tc.key(down: true, at: 0), tc.key(down: false, at: 0.1), tc.key(down: true, at: 0.3), tc.key(down: false, at: 0.4)]
        check(r == [false, false, false, true], "톡톡: 0.1초 누름 두 번, 사이 0.2초 → 열기")
        tc = TapCounter()
        r = [tc.key(down: true, at: 0), tc.key(down: false, at: 0.1), tc.key(down: true, at: 0.55), tc.key(down: false, at: 0.6)]
        check(!r.contains(true), "톡톡: 사이 0.45초 → 아님")
        tc = TapCounter()
        r = [tc.key(down: true, at: 0), tc.key(down: false, at: 0.3), tc.key(down: true, at: 0.4), tc.key(down: false, at: 0.5)]
        check(!r.contains(true), "톡톡: 첫 누름 0.3초(길게) → 아님")
        tc = TapCounter()
        r = [tc.key(down: true, at: 0), tc.key(down: false, at: 0.1), tc.key(down: true, at: 0.2), tc.key(down: false, at: 0.5)]
        check(!r.contains(true), "톡톡: 둘째 누름 0.3초(말하기) → 아님")
        tc = TapCounter()
        _ = tc.key(down: true, at: 0); tc.otherKey(at: 0.05); _ = tc.key(down: false, at: 0.1)
        r = [tc.key(down: true, at: 0.2), tc.key(down: false, at: 0.3)]
        check(!r.contains(true), "톡톡: 첫 누름 중 다른 키(오른쪽 Command+C) → 아님")
        tc = TapCounter()
        _ = tc.key(down: true, at: 0); _ = tc.key(down: false, at: 0.1); tc.otherKey(at: 0.15)
        r = [tc.key(down: true, at: 0.2), tc.key(down: false, at: 0.3)]
        check(!r.contains(true), "톡톡: 톡 사이에 다른 키 → 아님")
        tc = TapCounter()
        r = (0..<3).flatMap { i in [tc.key(down: true, at: Double(i) * 0.3), tc.key(down: false, at: Double(i) * 0.3 + 0.1)] }
        check(r.filter { $0 }.count == 1, "톡톡톡: 한 번만 연다")

        // 2. KeyWatcher: 누름은 늦추지 않는다(onTalk 가 바로), 톡톡이면 onDoubleTap 한 번
        let kw = KeyWatcher()
        let saved = Config.shared.talk_key
        Config.shared.talk_key = "right_command"   // 메모리에서만
        defer { Config.shared.talk_key = saved }
        var talks: [Bool] = [], opens = 0
        kw.onTalk = { talks.append($0) }; kw.onDoubleTap = { opens += 1 }
        func flag(_ down: Bool) -> CGEvent {
            let e = CGEvent(keyboardEventSource: nil, virtualKey: 54, keyDown: down)!
            e.type = .flagsChanged; e.flags = down ? CGEventFlags(rawValue: CGEventFlags.maskCommand.rawValue | 0x10) : []
            return e
        }
        kw.handle(type: .flagsChanged, event: flag(true), at: 10)
        check(talks == [true], "오른쪽 Command 누르는 순간 녹음 시작(톡톡을 기다리지 않음)")
        kw.handle(type: .flagsChanged, event: flag(false), at: 10.1)
        kw.handle(type: .flagsChanged, event: flag(true), at: 10.3)
        kw.handle(type: .flagsChanged, event: flag(false), at: 10.4)
        check(talks == [true, false, true, false] && opens == 1, "오른쪽 Command 톡톡 → 칸 한 번 (\(talks), \(opens))")
        kw.handle(type: .flagsChanged, event: flag(true), at: 20)
        kw.handle(type: .keyDown, event: CGEvent(keyboardEventSource: nil, virtualKey: 8, keyDown: true)!, at: 20.05)
        kw.handle(type: .flagsChanged, event: flag(false), at: 20.1)
        kw.handle(type: .flagsChanged, event: flag(true), at: 20.2)
        kw.handle(type: .flagsChanged, event: flag(false), at: 20.3)
        check(opens == 1, "오른쪽 Command+C 뒤 톡 → 칸 안 열림")

        // 3. 칸: 보이지 않는 창에서 키 처리
        let bar = AskBar(); bar.headless = true
        var sent: [String] = [], closed: [String] = []
        bar.send = { sent.append($0); return true }
        bar.onClose = { closed.append($0) }
        let win = NSWindow(contentRect: NSRect(x: -20000, y: -20000, width: 700, height: 200), styleMask: [.borderless], backing: .buffered, defer: true)
        win.contentView?.addSubview(bar.view)
        bar.open(status: "", working: false)
        win.makeFirstResponder(bar.view.text)
        let tv = bar.view.text
        func key(_ code: UInt16, _ chars: String, _ mods: NSEvent.ModifierFlags = []) {
            if let e = NSEvent.keyEvent(with: .keyDown, location: .zero, modifierFlags: mods, timestamp: 0, windowNumber: win.windowNumber,
                                        context: nil, characters: chars, charactersIgnoringModifiers: chars, isARepeat: false, keyCode: code) {
                tv.keyDown(with: e)
            }
        }
        // 가짜 입력기: 마지막 글자 「줘」가 조합 중일 때 Enter.
        func composing() {
            bar.open(status: "", working: false); win.makeFirstResponder(tv)
            tv.insertText("계산기 열어 ", replacementRange: tv.selectedRange())
            tv.setMarkedText("줘", selectedRange: NSRange(location: 1, length: 0), replacementRange: NSRange(location: NSNotFound, length: 0))
        }
        // (가) 확정하고 넘기는 입력기(한글): 「줘」를 확정한 뒤 insertNewline:
        composing()
        check(tv.hasMarkedText(), "조합 중 글자 있음")
        tv.insertText("줘", replacementRange: NSRange(location: NSNotFound, length: 0)); tv.doCommand(by: #selector(NSResponder.insertNewline(_:)))
        check(sent == ["계산기 열어 줘"] && !bar.isOpen && tv.string.isEmpty && !tv.hasMarkedText(), "한글: 조합 중 Enter 한 번 → 「계산기 열어 줘」 그대로 보냄, 칸 비움 (\(sent))")
        // (나) 먹는 입력기(일본어·중국어 후보 고르기): 확정만 하고 insertNewline: 은 오지 않는다
        composing()
        tv.insertText("줘", replacementRange: NSRange(location: NSNotFound, length: 0))
        check(sent.count == 1 && bar.isOpen && tv.string == "계산기 열어 줘", "입력기가 Enter 를 먹음 → 보내지 않고 글은 남음")
        // (다) 확정하지 않고 넘기는 입력기: 남은 조합 글자를 한 번만 넣어 보낸다
        tv.setMarkedText("요", selectedRange: NSRange(location: 1, length: 0), replacementRange: NSRange(location: NSNotFound, length: 0))
        tv.doCommand(by: #selector(NSResponder.insertNewline(_:)))
        check(sent.last == "계산기 열어 줘요" && !tv.hasMarkedText() && tv.string.isEmpty, "확정 없이 넘긴 Enter → 마지막 글자 한 번만 (\(sent.last ?? ""))")
        // 실제 키 이벤트 길(입력기 없음): 그대로 보낸다. Esc 는 조합 중이면 조합만 끝낸다
        sent = []
        composing(); tv.unmarkText()
        key(36, "\r", .shift)
        check(sent.isEmpty && tv.string.hasSuffix("\n"), "Shift+Enter → 줄 바꿈, 보내지 않음")
        key(36, "\r")
        check(sent == ["계산기 열어 줘"] && !bar.isOpen, "Enter → 보냄, 칸 접힘 (\(sent))")
        composing()
        tv.doCommand(by: #selector(NSResponder.cancelOperation(_:)))
        check(bar.isOpen && closed.isEmpty, "조합 중 Esc → 조합만 끝냄, 칸은 열림")
        tv.unmarkText(); bar.close(why: "x"); closed = []; sent = ["계산기 열어 줘"]
        bar.open(status: "", working: false); win.makeFirstResponder(tv)
        key(36, "\r")
        check(sent.count == 1 && bar.isOpen, "빈 칸 Enter → 보내지 않음")
        key(126, String(UnicodeScalar(UInt16(NSUpArrowFunctionKey))!))
        check(tv.string == "계산기 열어 줘", "위 화살표 → 앞 지시 (\(tv.string))")
        key(125, String(UnicodeScalar(UInt16(NSDownArrowFunctionKey))!))
        check(tv.string == "", "아래 화살표 → 쓰던 글로 돌아옴")
        key(53, "\u{1b}")
        check(!bar.isOpen && closed == ["esc"] && sent.count == 1, "Esc → 닫음, type_close 이유 esc")
        for i in 1...12 { _ = bar.send; bar.open(status: "", working: false); tv.string = "지시 \(i)"; bar.submit() }
        check(bar.history.count == 10 && bar.history.last == "지시 12", "앞 지시는 최근 10개 (\(bar.history.count))")
        // 늘어나기: 한 줄 → 네 줄에서 멈춤
        bar.open(status: "", working: false)
        let h1 = bar.view.frame.height
        bar.view.set(text: UIBoard.long + " " + UIBoard.long + " " + UIBoard.long, status: "", working: false)
        check(bar.view.lines.shown == 4 && bar.view.lines.real > 4 && bar.view.frame.height > h1, "긴 글 → 네 줄까지 늘어남 (\(bar.view.lines))")
        check(AskBarView.textFont.pointSize >= 15, "칸 글자 15pt 이상 (\(AskBarView.textFont.pointSize))")
        bar.close(why: "test")

        // 4. 잠금·비밀번호 칸, 옛 브레인
        check(App.askAllowed(locked: false, secure: false) && !App.askAllowed(locked: true, secure: false) && !App.askAllowed(locked: false, secure: true),
              "잠금 화면·비밀번호 칸에서는 열지 않음")
        check(App.sendsTypeOpen(caps: ["talk_down", "type_open"], connected: true) && !App.sendsTypeOpen(caps: ["talk_down"], connected: true)
              && !App.sendsTypeOpen(caps: ["type_open"], connected: false), "옛 브레인(type_open 없음)·안 붙음 → type_open 안 보냄")
        // 5. 패인 꼴: 앞 앱을 밀어내지 않는 패널
        let p = AskPanel.make(.zero)
        check(p.styleMask.contains(.nonactivatingPanel) && p.canBecomeKey && !p.canBecomeMain && p.sharingType == Look.sharing,
              "칸 창: nonactivating·키만 됨·갈무리 제외는 HUD 와 같음")
    }

    /// `--askbar-focus-check`: 칸을 화면 밖 자리에 열고 닫아, 맨 앞 앱이 바뀌지 않는지만 본다. 키·마우스는 넣지 않는다.
    static func askFocusCheck() -> Int32 {
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.accessory)
        RunLoop.main.run(until: Date().addingTimeInterval(0.2))
        let before = NSWorkspace.shared.frontmostApplication?.processIdentifier
        let activeBefore = NSApp.isActive
        let p = AskPanel.make(NSRect(x: -30000, y: -30000, width: 640, height: 80))
        p.contentView = AskBarView(frame: NSRect(x: 0, y: 0, width: 640, height: 80))
        p.orderFrontRegardless(); p.makeKey()
        RunLoop.main.run(until: Date().addingTimeInterval(0.3))
        let during = NSWorkspace.shared.frontmostApplication?.processIdentifier
        let key = p.isKeyWindow, active = NSApp.isActive
        p.orderOut(nil)
        RunLoop.main.run(until: Date().addingTimeInterval(0.3))
        let after = NSWorkspace.shared.frontmostApplication?.processIdentifier
        let me = ProcessInfo.processInfo.processIdentifier
        let ok = before == during && during == after && before != me && during != me
        print("맨 앞 앱 같음: \(before == during && during == after) · 맨 앞이 이 앱: \(during == me) · NSApp.isActive 전 \(activeBefore) 중 \(active) · 칸이 키 창: \(key)")
        print(ok ? "FOCUS PASS" : "FOCUS FAIL")
        return ok ? 0 : 1
    }
}
