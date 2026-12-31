// 화면이 잠겼는지 읽는다(읽기만, 새 권한 없음). 출력: locked | unlocked, 끝값 0. 읽지 못하면 unknown, 끝값 2.
import Foundation
import CoreGraphics
guard let d = CGSessionCopyCurrentDictionary() as? [String: Any] else { print("unknown"); exit(2) }
let v = d["CGSSessionScreenIsLocked"]
if let b = v as? Bool, b { print("locked") }
else if let n = v as? NSNumber, n.boolValue { print("locked") }
else { print("unlocked") }
