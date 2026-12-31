import CoreGraphics
import Foundation

/// 전역 키 감시(입력 감시 권한 필요). 앱이 넣은 키(HEJO 표식)는 멈춤·말하기로 보지 않는다.
final class KeyWatcher {
    var onTalk: ((Bool) -> Void)?
    /// 말하기 키 두 번 톡톡(타이핑 칸 열기). 누름은 늦추지 않는다: onTalk 는 전처럼 바로 간다.
    var onDoubleTap: (() -> Void)?
    var taps = TapCounter()
    var onStop: (() -> Void)?
    /// 일이 끝나 답 상자가 떠 있으면 true. 그때 Esc 한 번은 상자 닫기(onDismiss)이고 두 번 세기에 넣지 않는다.
    var canDismiss: () -> Bool = { false }
    var onDismiss: (() -> Void)?
    /// 앱이 넣은 Esc 를 본 횟수(시험용).
    private(set) var ignoredSynthetic = 0
    private var tap: CFMachPort?
    private var lastEsc: Double = 0
    private var talkDown = false

    /// 탭을 건다. 권한이 없으면 false.
    func start() -> Bool {
        let mask = (1 << CGEventType.keyDown.rawValue) | (1 << CGEventType.flagsChanged.rawValue) | (1 << CGEventType.keyUp.rawValue)
        let me = Unmanaged.passUnretained(self).toOpaque()
        guard let t = CGEvent.tapCreate(tap: .cgSessionEventTap, place: .headInsertEventTap, options: .listenOnly,
                                        eventsOfInterest: CGEventMask(mask), callback: { _, type, ev, ref in
            let w = Unmanaged<KeyWatcher>.fromOpaque(ref!).takeUnretainedValue()
            if type == .tapDisabledByTimeout || type == .tapDisabledByUserInput {
                if let t = w.tap { CGEvent.tapEnable(tap: t, enable: true) }
            } else { w.handle(type: type, event: ev) }
            return Unmanaged.passUnretained(ev)
        }, userInfo: me) else { return false }
        tap = t
        let src = CFMachPortCreateRunLoopSource(nil, t, 0)
        CFRunLoopAddSource(CFRunLoopGetMain(), src, .commonModes)
        CGEvent.tapEnable(tap: t, enable: true)
        return true
    }

    static func isSynthetic(_ ev: CGEvent) -> Bool {
        ev.getIntegerValueField(.eventSourceUserData) == HEJO
    }

    /// 탭과 시험이 같이 쓰는 판정.
    func handle(type: CGEventType, event ev: CGEvent, at t: Double = now()) {
        let code = ev.getIntegerValueField(.keyboardEventKeycode)
        if Self.isSynthetic(ev) {
            if code == 53 && type == .keyDown { ignoredSynthetic += 1 }
            return
        }
        let talk = Config.shared.talkKey
        if code == talk.code {
            var down: Bool? = nil
            if talk.mask != 0 {
                if type == .flagsChanged { down = ev.flags.rawValue & talk.mask != 0 }
            } else if type == .keyDown { down = true } else if type == .keyUp { down = false }
            if let d = down, d != talkDown {
                talkDown = d; onTalk?(d)
                if taps.key(down: d, at: t) { onDoubleTap?() }
            }
            return
        }
        if type == .keyDown { taps.otherKey(at: t) }   // 말하기 키와 같이 누른 단축키는 톡으로 세지 않는다
        if code == 53 && type == .keyDown {
            if ev.getIntegerValueField(.keyboardEventAutorepeat) != 0 { return }
            if t - lastEsc <= Double(Config.shared.stop_double_ms) / 1000 { lastEsc = 0; onStop?() }
            else if canDismiss() { lastEsc = 0; onDismiss?() }   // 닫기에 쓴 Esc 는 멈춤 두 번에 세지 않는다
            else { lastEsc = t }
        } else if type == .keyDown {
            lastEsc = 0   // 다른 키가 끼면 두 번으로 치지 않는다
        }
    }
}

/// 말하기 키 두 번 톡톡 판정. 한 번 누름 0.25초 안, 첫 뗌과 둘째 누름 사이 0.4초 안. 그 사이 다른 키가 끼면 세지 않는다.
struct TapCounter {
    var maxPress = 0.25, maxGap = 0.4
    private var downAt: Double?
    private var mixed = false
    private var lastTapUp: Double?

    /// 말하기 키 누름·뗌. 두 번째 톡을 뗀 순간 true.
    mutating func key(down: Bool, at t: Double) -> Bool {
        if down {
            if let u = lastTapUp, t - u > maxGap { lastTapUp = nil }
            downAt = t; mixed = false
            return false
        }
        guard let d = downAt else { return false }
        downAt = nil
        guard !mixed, t - d <= maxPress else { lastTapUp = nil; return false }
        if let u = lastTapUp, d - u <= maxGap { lastTapUp = nil; return true }
        lastTapUp = t
        return false
    }

    /// 다른 키를 눌렀다. 누르는 중이면 이번 누름을, 톡 사이면 앞 톡을 세지 않는다.
    mutating func otherKey(at t: Double) {
        if downAt != nil { mixed = true }
        lastTapUp = nil
    }
}
