import ApplicationServices
import Carbon
import CoreGraphics
import Foundation

/// 잠긴 화면·암호 칸 판정. 시험에서 갈아 끼울 수 있게 떼어 둔다.
/// 앱은 잠금을 풀려고 하지 않는다. 잠긴 동안에는 아무것도 넣지 않고 찍지도 않는다.
enum Guard {
    /// 잠김 판정(기본: 실제 세션). 시험은 바꿔 끼운다.
    static var isLocked: () -> Bool = realLocked
    /// 초점이 있는 칸이 암호 칸인가(기본: 손쉬운 사용으로 실제 확인).
    static var focusedIsSecure: () -> Bool = realSecureFocus

    static func realLocked() -> Bool {
        guard let d = CGSessionCopyCurrentDictionary() as? [String: Any] else { return false }
        return (d["CGSSessionScreenIsLocked"] as? Bool) ?? ((d["CGSSessionScreenIsLocked"] as? NSNumber)?.boolValue ?? false)
    }

    static func realSecureFocus() -> Bool {
        logSecureInputIfChanged()
        let sys = AXUIElementCreateSystemWide()
        var focused: CFTypeRef?
        let err = AXUIElementCopyAttributeValue(sys, kAXFocusedUIElementAttribute as CFString, &focused)
        guard err == .success, let f = focused, CFGetTypeID(f) == AXUIElementGetTypeID() else {
            if err != .noValue { log("초점 칸을 읽지 못함(AX \(err.rawValue))") }
            return false
        }
        let el = f as! AXUIElement
        return isSecure(role: attr(el, kAXRoleAttribute), subrole: attr(el, kAXSubroleAttribute))
    }

    /// 순수 판정: 역할이나 하위 역할이 AXSecureTextField 면 암호 칸.
    static func isSecure(role: String?, subrole: String?) -> Bool {
        role == "AXSecureTextField" || subrole == "AXSecureTextField"
    }

    private static func attr(_ el: AXUIElement, _ name: String) -> String? {
        var v: CFTypeRef?
        guard AXUIElementCopyAttributeValue(el, name as CFString, &v) == .success else { return nil }
        return v as? String
    }

    /// IsSecureEventInputEnabled 는 막는 데 쓰지 않는다(터미널 「키보드 입력 보안」이면 늘 참). 바뀔 때만 기록한다.
    private static var lastSecureInput: Bool?
    static func logSecureInputIfChanged() {
        let v = IsSecureEventInputEnabled()
        if v != lastSecureInput { lastSecureInput = v; log("IsSecureEventInputEnabled = \(v) (기록만, 막지 않음)") }
    }
}
