import AppKit
import CoreGraphics

/// 찍을 모니터 고르기. 고르는 부분(choose)은 순수 함수라 --selftest 에서 시험한다.
/// 창 제목(kCGWindowName)은 읽지도 기록하지도 않는다.
/// 예외 하나: 메신저에서 보내기가 될 수 있는 동작을 넣는 순간(SendGuard.swift)만 손쉬운 사용으로 초점 창 제목을 읽는다.
/// 그 제목은 받는 곳 판정·브레인 답(send_to·front_title)에만 쓰고 app.log 에는 남기지 않는다(PROTOCOL.md).
enum DisplayChooser {
    struct Win: Equatable {
        var pid: Int32
        var owner: String
        var layer: Int
        var bounds: CGRect   // 전역 CG 좌표
        var alpha: Double = 1
        var number: CGWindowID? = nil
    }
    struct Disp: Equatable { var id: CGDirectDisplayID; var bounds: CGRect }

    enum Reason: Int { case spotlight = 1, frontWindow = 2, mouse = 3 }
    typealias Choice = (id: CGDirectDisplayID, reason: Reason, front: Win?)

    /// windows 는 앞에서 뒤 순서(CGWindowListCopyWindowInfo 순서).
    static func choose(windows: [Win], frontPID: Int32?, selfPID: Int32, displays: [Disp], mouse: CGPoint)
        -> Choice? {
        guard !displays.isEmpty else { return nil }
        func best(_ r: CGRect) -> CGDirectDisplayID? {
            var pick: CGDirectDisplayID? = nil, area: CGFloat = 0
            for d in displays {
                let i = d.bounds.intersection(r)
                if i.isNull { continue }
                let a = i.width * i.height
                if a > area { area = a; pick = d.id }
            }
            return pick
        }
        // 1. Spotlight 검색창(메뉴 막대 아이콘 창은 크기로 뺀다)
        if let s = windows.first(where: { $0.owner == "Spotlight" && $0.alpha > 0 && $0.bounds.width >= 300 && $0.bounds.height >= 40 }),
           let id = best(s.bounds) {
            return (id, .spotlight, nil)
        }
        // 2. 맨 앞 앱의 가장 위 일반 창. 맨 앞이 자기 앱이면 자기 창을 뺀 가장 위 일반 창.
        if let f = frontPID {
            let normal = windows.filter { $0.layer == 0 && $0.alpha > 0 && $0.bounds.width >= 50 && $0.bounds.height >= 50 }
            let top = f == selfPID ? normal.first(where: { $0.pid != selfPID }) : normal.first(where: { $0.pid == f })
            if let w = top, let id = best(w.bounds) { return (id, .frontWindow, w) }
        }
        // 3. 마우스가 있는 모니터
        if let d = displays.first(where: { $0.bounds.contains(mouse) }) { return (d.id, .mouse, nil) }
        return (displays[0].id, .mouse, nil)
    }

    // MARK: 실제 시스템에서 읽기

    static func currentWindows() -> [Win] {
        guard let list = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]] else { return [] }
        return list.compactMap { d in
            guard let pid = (d[kCGWindowOwnerPID as String] as? NSNumber)?.int32Value,
                  let bd = d[kCGWindowBounds as String] as? NSDictionary,
                  let r = CGRect(dictionaryRepresentation: bd) else { return nil }
            return Win(pid: pid, owner: d[kCGWindowOwnerName as String] as? String ?? "",
                       layer: (d[kCGWindowLayer as String] as? NSNumber)?.intValue ?? 0, bounds: r,
                       alpha: (d[kCGWindowAlpha as String] as? NSNumber)?.doubleValue ?? 1,
                       number: (d[kCGWindowNumber as String] as? NSNumber)?.uint32Value)
        }
    }

    static func currentDisplays() -> [Disp] {
        var n: UInt32 = 0
        CGGetActiveDisplayList(0, nil, &n)
        var ids = [CGDirectDisplayID](repeating: 0, count: Int(n))
        CGGetActiveDisplayList(n, &ids, &n)
        return ids.prefix(Int(n)).map { Disp(id: $0, bounds: CGDisplayBounds($0)) }
    }

    static func current() -> Choice {
        let mouse = CGEvent(source: nil)?.location ?? .zero
        let front = NSWorkspace.shared.frontmostApplication?.processIdentifier
        return choose(windows: currentWindows(), frontPID: front, selfPID: ProcessInfo.processInfo.processIdentifier,
                      displays: currentDisplays(), mouse: mouse) ?? (CGMainDisplayID(), .mouse, nil)
    }

    /// 고른 모니터가 바뀔 때만 app.log 에 한 줄.
    private static var last: CGDirectDisplayID?
    private static let lock = NSLock()
    static func pick() -> CGDirectDisplayID { pickFrame().id }

    /// 모니터를 고를 때 이미 찾은 일반 창을 그대로 쓴다. 덧그림과 자기 앱 창은 제외한 값이다.
    static func pickFrame() -> Choice {
        let c = current()
        lock.lock(); let changed = last != c.id; last = c.id; lock.unlock()
        if changed {
            let b = CGDisplayBounds(c.id)
            log("모니터 변경: \(c.id) (\(Int(b.minX)),\(Int(b.minY)) \(Int(b.width))x\(Int(b.height))) 까닭 \(c.reason.rawValue)")
        }
        return c
    }

    static func geometry(_ id: CGDirectDisplayID) -> FrameGeometry {
        FrameGeometry(displayID: id, bounds: CGDisplayBounds(id), scale: Capture.scale(of: id), longEdge: Config.shared.frame_long_edge)
    }
}
