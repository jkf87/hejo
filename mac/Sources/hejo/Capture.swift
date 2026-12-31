import AppKit
import CoreGraphics
import ImageIO
import ScreenCaptureKit
import UniformTypeIdentifiers

/// 포인터가 있는 화면을 잡는다. 이 앱의 창(손글씨 판·상태 표시·확인 창)은 뺀다.
final class Capture {
    /// 모델이 보는 화면에서 뺄 앱: 이 앱 자신. 설정(show_in_recording)과 상관없이 늘 뺀다.
    /// 상자 창의 sharingType 은 화면 녹화용일 뿐, 모델 화면은 이 앱째 빼서 찍는다.
    static func selfOnly<T>(_ apps: [T], pid: (T) -> pid_t, me: pid_t = ProcessInfo.processInfo.processIdentifier) -> [T] {
        apps.filter { pid($0) == me }
    }

    var send: (([String: Any]) -> Void)?
    /// 브레인이 caps 에 browser_info 를 알렸는가(KORMo). 그때만 프레임에 browser 를 붙인다(TASK_namecheck).
    var wantsBrowser: () -> Bool = { false }
    let browserProbe = BrowserProbe()
    /// 마지막으로 보낸 프레임의 geometry.
    private(set) var geometry: FrameGeometry?
    /// 보낸 프레임마다의 geometry(최근 64장). 동작이 frame_seq 를 주면 그 프레임 기준으로 바꾼다.
    private var history: [(seq: Int, geo: FrameGeometry)] = []
    private let hlock = NSLock()
    var enabled = true
    /// 브레인이 요청해서 보낸(capture·inspect·connect) 마지막 프레임의 모니터.
    private var requestedDisplay: CGDirectDisplayID?
    /// 브레인이 요청하지 않은 프레임(바뀜 감지)으로 모니터가 바뀌었고, 그 뒤 브레인이 새 프레임을 요청하지 않았다.
    var unconfirmedSwitch: Bool {
        hlock.lock(); defer { hlock.unlock() }
        guard let l = history.last?.geo.displayID, let r = requestedDisplay else { return false }
        return l != r
    }
    /// 보낼 프레임 하나를 장부에 적고 seq 를 돌려준다.
    func record(_ geo: FrameGeometry, reason: String) -> Int {
        hlock.lock(); defer { hlock.unlock() }
        seq += 1
        history.append((seq, geo)); if history.count > 64 { history.removeFirst() }
        if reason != "change" { requestedDisplay = geo.displayID }
        return seq
    }
    func geometry(forSeq seq: Int) -> FrameGeometry? {
        hlock.lock(); defer { hlock.unlock() }
        return history.last(where: { $0.seq == seq })?.geo
    }
    var latest: FrameGeometry? { hlock.lock(); defer { hlock.unlock() }; return history.last?.geo ?? geometry }
    private var seq = 0
    private var lastSig: [UInt8] = []
    private var timer: Timer?
    private var busy = false
    private var lastScreen: (Double, Double, Double)?

    static func scale(of id: CGDirectDisplayID) -> Double {
        guard let m = CGDisplayCopyDisplayMode(id) else { return 1 }
        return Double(m.pixelWidth) / Double(max(1, m.width))
    }

    func startPolling() {
        timer?.invalidate()
        timer = Timer.scheduledTimer(withTimeInterval: Double(Config.shared.frame_poll_ms) / 1000, repeats: true) { [weak self] _ in
            self?.grab(force: false, reason: "change") { _ in }
        }
    }

    /// 맨 위 메뉴 막대 높이(포인트). 막대를 자동으로 숨기면 0. 브레인 안전 관문이 메뉴 제목 클릭을 가릴 때 쓴다.
    static func menubarHeight(of id: CGDirectDisplayID) -> Double {
        guard let scr = NSScreen.screens.first(where: {
            ($0.deviceDescription[NSDeviceDescriptionKey("NSScreenNumber")] as? NSNumber)?.uint32Value == id
        }) else { return 0 }
        return max(0, Double(scr.frame.maxY - scr.visibleFrame.maxY))
    }

    func sendScreen(force: Bool = false) {
        let id = DisplayChooser.pick()
        let b = CGDisplayBounds(id), s = Self.scale(of: id)
        let v = (Double(b.width), Double(b.height), s)
        if !force, let l = lastScreen, l == v { return }
        lastScreen = v
        Menubar.refresh()
        send?(["type": "screen", "w": v.0, "h": v.1, "scale": v.2, "menubar": Self.menubarHeight(of: id)])
    }

    /// force=true 면 바뀌지 않아도 보낸다(capture 요청·inspect).
    func grab(force: Bool, reason: String, done: @escaping (Bool) -> Void) {
        // 잠긴 동안에는 찍지도 보내지도 않는다(폴링·capture·inspect 모두).
        if !enabled || Guard.isLocked() || (busy && !force) { done(false); return }
        busy = true
        Task { @MainActor in
            var sent = false
            defer { self.busy = false; done(sent) }
            do {
                let picked = DisplayChooser.pickFrame()
                let content = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: true)
                guard let disp = content.displays.first(where: { $0.displayID == picked.id }) ?? content.displays.first else { return }
                // 모니터가 바뀌면 바뀜 판정과 상관없이 보낸다.
                let switched = self.geometry.map { $0.displayID != disp.displayID } ?? true
                let mine = Capture.selfOnly(content.applications, pid: \.processID)
                let filter = SCContentFilter(display: disp, excludingApplications: mine, exceptingWindows: [])
                let bounds = CGDisplayBounds(disp.displayID), scale = Self.scale(of: disp.displayID)
                let geo = FrameGeometry(displayID: disp.displayID, bounds: bounds, scale: scale, longEdge: Config.shared.frame_long_edge)
                let cfg = SCStreamConfiguration()
                cfg.width = geo.frameW; cfg.height = geo.frameH
                cfg.showsCursor = true
                cfg.scalesToFit = true
                // 브라우저 정보는 찍는 동안 뒤에서 읽는다(상한 BrowserInfo.timeout, 화면 보내기를 늦추지 않게)
                let pend = self.wantsBrowser() ? self.browserProbe.begin() : nil
                let img = try await SCScreenshotManager.captureImage(contentFilter: filter, configuration: cfg)
                let sig = Self.signature(img)
                let changed = geo != self.geometry || Self.differs(sig, self.lastSig)
                if !force && !changed && !switched { return }
                self.lastSig = sig
                if geo != self.geometry { self.sendScreen(force: true) }
                self.geometry = geo
                if Guard.isLocked() { return }   // 찍는 사이 잠겼으면 버린다
                guard let jpeg = Self.jpeg(img, q: Config.shared.jpeg_quality) else { return }
                let seq = self.record(geo, reason: reason)
                var msg: [String: Any] = ["type": "frame", "seq": seq, "t": now(), "w": img.width, "h": img.height,
                                          "jpeg_b64": jpeg.base64EncodedString(), "reason": reason]
                if let pend {
                    msg["browser"] = self.browserProbe.finish(pend, geo: geo)   // 주소·탭 제목은 로그에 쓰지 않는다
                    msg["display_id"] = geo.displayID
                    if let win = picked.front {
                        msg["front_id"] = win.number
                        msg["front_rect"] = BrowserInfo.frameRect(win.bounds, geo: geo)
                    }
                }
                self.send?(msg)
                sent = true
            } catch {
                log("화면 잡기 실패: \(error.localizedDescription)")
            }
        }
    }

    static func jpeg(_ img: CGImage, q: Double) -> Data? {
        let d = NSMutableData()
        guard let dst = CGImageDestinationCreateWithData(d, UTType.jpeg.identifier as CFString, 1, nil) else { return nil }
        CGImageDestinationAddImage(dst, img, [kCGImageDestinationLossyCompressionQuality: q] as CFDictionary)
        return CGImageDestinationFinalize(dst) ? d as Data : nil
    }

    /// 64×36 흑백 축소본. 바뀜 판정용.
    static func signature(_ img: CGImage) -> [UInt8] {
        let w = 64, h = 36
        var px = [UInt8](repeating: 0, count: w * h)
        guard let ctx = CGContext(data: &px, width: w, height: h, bitsPerComponent: 8, bytesPerRow: w,
                                  space: CGColorSpaceCreateDeviceGray(), bitmapInfo: CGImageAlphaInfo.none.rawValue) else { return px }
        ctx.interpolationQuality = .low
        ctx.draw(img, in: CGRect(x: 0, y: 0, width: w, height: h))
        return px
    }

    /// 칸 중 0.3% 넘게 밝기가 6 넘게 바뀌면 바뀐 것으로 본다.
    static func differs(_ a: [UInt8], _ b: [UInt8]) -> Bool {
        guard a.count == b.count, !a.isEmpty else { return true }
        var n = 0
        for i in 0..<a.count where abs(Int(a[i]) - Int(b[i])) > 6 { n += 1 }
        return Double(n) / Double(a.count) > 0.003
    }
}
