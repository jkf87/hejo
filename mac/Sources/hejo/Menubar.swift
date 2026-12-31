import AppKit

/// 모니터마다 맨 위 메뉴 막대 자리(전역 CG 좌표). 실행 줄(다른 스레드)이 읽으므로 잠금으로 지킨다.
/// 메인 스레드에서 refresh 한다(screen 메시지를 보낼 때, 앱 시작, 모니터 바뀜).
enum Menubar {
    private static let lock = NSLock()
    private static var bars: [CGRect] = []

    static func refresh() {
        let screens = NSScreen.screens
        guard let primaryH = screens.first?.frame.height else { return }
        var out: [CGRect] = []
        for s in screens {
            let h = s.frame.maxY - s.visibleFrame.maxY
            if h > 0 { out.append(CGRect(x: s.frame.minX, y: primaryH - s.frame.maxY, width: s.frame.width, height: h)) }
        }
        set(out)
    }
    /// 시험용으로도 쓴다.
    static func set(_ r: [CGRect]) { lock.lock(); bars = r; lock.unlock() }
    static func contains(_ p: CGPoint) -> Bool { lock.lock(); defer { lock.unlock() }; return bars.contains { $0.contains(p) } }
}
