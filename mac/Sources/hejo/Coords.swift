import CoreGraphics

/// 프레임 픽셀 ↔ 전역 화면 좌표(포인트, 주 화면 왼쪽 위가 원점, y 아래로).
struct FrameGeometry: Equatable {
    var displayID: CGDirectDisplayID
    var bounds: CGRect      // CGDisplayBounds: 전역 포인트
    var scale: Double       // 픽셀/포인트
    var frameW: Int         // 보낸 그림 크기(픽셀)
    var frameH: Int

    /// 긴 변을 longEdge 로 맞춘 그림 크기. 화면 픽셀이 더 작으면 늘리지 않는다.
    static func frameSize(bounds: CGRect, scale: Double, longEdge: Int) -> (Int, Int) {
        let pw = bounds.width * scale, ph = bounds.height * scale
        let k = min(1.0, Double(longEdge) / max(pw, ph))
        return (Int((pw * k).rounded()), Int((ph * k).rounded()))
    }

    init(displayID: CGDirectDisplayID, bounds: CGRect, scale: Double, longEdge: Int) {
        self.displayID = displayID; self.bounds = bounds; self.scale = scale
        (frameW, frameH) = FrameGeometry.frameSize(bounds: bounds, scale: scale, longEdge: longEdge)
    }

    func toGlobal(x: Double, y: Double) -> CGPoint {
        let cx = min(max(x, 0), Double(frameW - 1)), cy = min(max(y, 0), Double(frameH - 1))
        return CGPoint(x: bounds.minX + cx * bounds.width / Double(frameW),
                       y: bounds.minY + cy * bounds.height / Double(frameH))
    }

    func toFrame(_ p: CGPoint) -> (Double, Double) {
        ((p.x - bounds.minX) * Double(frameW) / bounds.width, (p.y - bounds.minY) * Double(frameH) / bounds.height)
    }

    /// 전역 CG 좌표 → Cocoa 좌표(주 화면 왼쪽 아래 원점, y 위로).
    static func toCocoa(_ p: CGPoint, primaryHeight: Double) -> CGPoint { CGPoint(x: p.x, y: primaryHeight - p.y) }
}
