import CoreGraphics

/// 키 이름 → 가상 키 코드(ANSI 배열). 이름은 소문자로 본다.
enum Keys {
    static let table: [String: CGKeyCode] = {
        var t: [String: CGKeyCode] = [
            "a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7, "c": 8, "v": 9, "b": 11, "q": 12,
            "w": 13, "e": 14, "r": 15, "y": 16, "t": 17, "1": 18, "2": 19, "3": 20, "4": 21, "6": 22, "5": 23,
            "=": 24, "equal": 24, "9": 25, "7": 26, "-": 27, "minus": 27, "8": 28, "0": 29, "]": 30, "o": 31, "u": 32,
            "[": 33, "i": 34, "p": 35, "l": 37, "j": 38, "'": 39, "k": 40, ";": 41, "\\": 42, ",": 43, "/": 44,
            "n": 45, "m": 46, ".": 47, "`": 50,
            "return": 36, "enter": 36, "tab": 48, "space": 49, "delete": 51, "backspace": 51, "escape": 53, "esc": 53,
            "cmd": 55, "command": 55, "shift": 56, "capslock": 57, "option": 58, "alt": 58, "ctrl": 59, "control": 59,
            "right_shift": 60, "right_option": 61, "right_control": 62, "fn": 63,
            "forwarddelete": 117, "home": 115, "end": 119, "pageup": 116, "pagedown": 121,
            "left": 123, "right": 124, "down": 125, "up": 126,
            "kp_enter": 76, "kp_plus": 69, "kp_minus": 78, "kp_multiply": 67, "kp_divide": 75, "kp_equal": 81,
            "kp_decimal": 65, "kp_clear": 71,
        ]
        let fk: [CGKeyCode] = [122, 120, 99, 118, 96, 97, 98, 100, 101, 109, 103, 111, 105, 107, 113, 106, 64, 79, 80]
        for (i, c) in fk.enumerated() { t["f\(i + 1)"] = c }
        let kp: [CGKeyCode] = [82, 83, 84, 85, 86, 87, 88, 89, 91, 92]
        for (i, c) in kp.enumerated() { t["kp_\(i)"] = c }
        return t
    }()

    static func code(_ name: String) -> CGKeyCode? { table[name.lowercased()] }

    static func modifierFlag(_ name: String) -> CGEventFlags? {
        switch name.lowercased() {
        case "cmd", "command": return .maskCommand
        case "shift": return .maskShift
        case "option", "alt": return .maskAlternate
        case "ctrl", "control": return .maskControl
        case "fn": return .maskSecondaryFn
        default: return nil
        }
    }
}
