import CoreText
import ImageIO
import AppKit
import Carbon

/// 앱을 초기화하기 전에 검사한다. macOS가 붙인 -NS…, -Apple…, -psn_…는 그대로 둔다.
enum LaunchOptions {
    static let commands = [
        "--help", "--selftest", "--setup-plan", "--setup-board <출력.png> [배율]",
        "--perms", "--which-display", "--web-probe [횟수]", "--askbar-focus-check",
        "--askbar-board <출력.png>", "--ui-board <출력.png> [배율]",
        "--ink-png <글> <출력.png>", "--label-png <글> <출력.png> [창 x y w h] [점 x y]",
        "--box-png <입력> <출력.png> <JSON> [폭] [색]", "--make-icon <폴더>",
        "--icon-png <px> <출력.png>", "--status-board <출력.png>",
        "--dmg-background <출력.png>", "--feed-bench <소켓> <wav> <초> <0|1> <폴더>"
    ]
    static func usageExit(_ args: [String]) -> Int32? {
        let flags = args.indices.filter { args[$0].hasPrefix("--") }
        guard let i = flags.first else { return nil }
        let option = args[i]
        guard flags.count == 1, let syntax = commands.first(where: { $0 == option || $0.hasPrefix(option + " ") }) else { return 2 }
        let required = syntax.split(separator: " ").filter { $0.hasPrefix("<") }.count
        guard args.count - i - 1 >= required else { return 2 }
        return args[i] == "--help" ? 0 : nil
    }
}

let args = CommandLine.arguments
if let code = LaunchOptions.usageExit(Array(args.dropFirst())) {
    print("사용법  \(URL(fileURLWithPath: args[0]).lastPathComponent) [옵션]\n  " + LaunchOptions.commands.joined(separator: "\n  "))
    exit(code)
}
if args.contains("--selftest") {
    exit(SelfTest.run())
}
if args.contains("--askbar-focus-check") { exit(SelfTest.askFocusCheck()) }
if let i = args.firstIndex(of: "--askbar-board"), i + 1 < args.count {
    // 타이핑 칸 세 모양(빈 칸·긴 글 네 줄·일하는 중)을 그림으로만 그린다. --askbar-board <출력.png>
    exit(UIBoard.renderAsk(to: args[i + 1]) ? 0 : 1)
}
if let i = args.firstIndex(of: "--feed-bench") {
    // 시간 재기 전용: WAV 를 실제 속도로 흘려 넣어 앱처럼 talk_down·audio_partial·audio 를 보낸다. 마이크·화면은 쓰지 않는다.
    exit(FeedBench.run(Array(args.dropFirst(i + 1))))
}
if args.contains("--which-display") {
    // 지금 고를 모니터와 까닭만 찍는다. 화면을 찍지 않고 권한을 묻지 않는다.
    let c = DisplayChooser.current()
    let b = CGDisplayBounds(c.id)
    let why = ["", "Spotlight 검색창", "맨 앞 앱의 가장 위 창", "마우스"][c.reason.rawValue]
    print("display \(c.id) bounds \(Int(b.minX)),\(Int(b.minY)) \(Int(b.width))x\(Int(b.height)) scale \(Capture.scale(of: c.id)) reason \(c.reason.rawValue) (\(why)) front \(NSWorkspace.shared.frontmostApplication?.localizedName ?? "-")")
    exit(0)
}
if let i = args.firstIndex(of: "--web-probe") {
    // 진단(TASK_namecheck): 맨 앞 브라우저의 웹 내용 자리·탭 수·포인터 아래 이름을 찍는다. 아무것도 누르지 않는다.
    // 주소와 탭 제목은 찍지 않는다(주소는 있음/없음만). --web-probe [횟수, 기본 5] : 1초마다 한 번.
    let n = i + 1 < args.count ? max(1, Int(args[i + 1]) ?? 5) : 5
    print("손쉬운 사용 \(AXIsProcessTrusted())")
    let probe = BrowserProbe()
    for k in 1...n {
        let disp = DisplayChooser.pick()
        let geo = DisplayChooser.geometry(disp)
        let t0 = now()
        let pend = probe.begin()
        let m = probe.finish(pend, geo: geo)
        let ms = Int((now() - t0) * 1000)
        let front = NSWorkspace.shared.frontmostApplication
        let mouse = CGEvent(source: nil)?.location ?? .zero
        let t1 = now()
        let names = NameCheck.axNames(at: mouse)
        let nms = Int((now() - t1) * 1000)
        let rect = (m["rect"] as? [Int]).map { "\($0)" } ?? "없음"
        let tabs = (m["tabs"] as? [[String: Any]]) ?? []
        let active = tabs.firstIndex { ($0["active"] as? Bool) == true }.map { "\($0)" } ?? "-"
        let url = ((m["url"] as? String) ?? "").isEmpty ? "없음" : "있음"
        print("[\(k)] 앞 앱 \(front?.bundleIdentifier ?? "-") 브라우저 \(m["front"] as? Bool ?? false) · 읽기 \(ms)ms(\(probe.lastSource)) · 프레임 \(geo.frameW)x\(geo.frameH) · 웹 자리 \(rect) · 탭 \(tabs.count)개(앞 \(active)) · 주소 \(url)")
        print("    포인터 아래 이름 \(names.count)개(\(nms)ms): \(names.prefix(4).map { "「" + String($0.prefix(30)) + "」" }.joined(separator: " "))")
        if k < n { Thread.sleep(forTimeInterval: 1) }
    }
    exit(0)
}
if args.contains("--perms") {
    print("손쉬운 사용 \(AXIsProcessTrusted()) · 입력 감시 \(CGPreflightListenEventAccess()) · 화면 기록 \(CGPreflightScreenCaptureAccess()) · 마이크 \(Recorder.micAllowed) · 입력기 \(InputSource.currentID) · 잠김 \(Guard.realLocked()) · 입력 보안 \(IsSecureEventInputEnabled())")
    exit(0)
}
if let i = args.firstIndex(of: "--ink-png"), i + 2 < args.count {
    // 손글씨 획을 PNG 로 그려 본다(화면 권한 없이 확인용). --ink-png <글> <출력.png>
    let font = CTFontCreateWithName("AppleSDGothicNeo-Bold" as CFString, 88, nil)
    let paths = InkOverlay.strokes(for: args[i + 1], font: font)
    let box = paths.reduce(CGRect.null) { $0.union($1.boundingBox) }.insetBy(dx: -20, dy: -20)
    let n = paths.count, cols = 4
    let W = Int(box.width), H = Int(box.height)
    let ctx = CGContext(data: nil, width: W * cols, height: H * 2, bitsPerComponent: 8, bytesPerRow: 0,
                        space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
    ctx.setFillColor(.white); ctx.fill(CGRect(x: 0, y: 0, width: W * cols, height: H * 2))
    // 칸마다 획을 앞에서부터 1/8, 2/8 … 까지 그린다(획 순서 확인).
    for k in 0..<8 {
        let upto = max(1, n * (k + 1) / 8)
        ctx.saveGState()
        ctx.translateBy(x: CGFloat((k % cols) * W) - box.minX, y: CGFloat((1 - k / cols) * H) - box.minY)
        for (j, p) in paths.prefix(upto).enumerated() {
            ctx.addPath(p)
            ctx.setStrokeColor(j == upto - 1 ? CGColor(red: 0.9, green: 0.2, blue: 0.1, alpha: 1) : CGColor(red: 0, green: 0.55, blue: 0.55, alpha: 1))
            ctx.setLineWidth(3); ctx.strokePath()
        }
        ctx.restoreGState()
    }
    let url = URL(fileURLWithPath: args[i + 2]) as CFURL
    let dst = CGImageDestinationCreateWithURL(url, "public.png" as CFString, 1, nil)!
    CGImageDestinationAddImage(dst, ctx.makeImage()!, nil); CGImageDestinationFinalize(dst)
    print("획 \(n)개 → \(args[i + 2])")
    exit(0)
}
if let i = args.firstIndex(of: "--label-png"), i + 2 < args.count {
    // 이름표를 가상 화면(창 하나)에 놓아 PNG 로 그린다. 실제 화면·창은 쓰지 않는다. --label-png <글(\n 줄바꿈)> <출력.png> [창 x y w h] [점 x y]
    let lines = InkStyle.lines(args[i + 1].replacingOccurrences(of: "\\n", with: "\n"))
    let nums = args.dropFirst(i + 3).compactMap { Double($0) }.map { CGFloat($0) }
    let win = nums.count >= 4 ? CGRect(x: nums[0], y: nums[1], width: nums[2], height: nums[3]) : CGRect(x: 180, y: 90, width: 900, height: 620)
    let anchor = nums.count >= 6 ? CGPoint(x: nums[4], y: nums[5]) : CGPoint(x: win.midX, y: win.minY + 160)
    if let o = LabelLayout.demoPNG(lines: lines, window: win, anchor: anchor, to: args[i + 2]) {
        print("이름표 \(lines.count)줄 @\(Int(o.x)),\(Int(o.y)) → \(args[i + 2])"); exit(0)
    }
    exit(1)
}
if let i = args.firstIndex(of: "--box-png"), i + 3 < args.count {
    // 화면 그림 위에 테두리를 그려 PNG 로 쓴다(창을 띄우지 않는다). --box-png <입력 그림> <출력.png> <JSON [[x,y,x2,y2,"이름"],…]> [모니터 폭 pt, 기본 1470] [색]
    let raw = (try? JSONSerialization.jsonObject(with: Data(args[i + 3].utf8))) as? [[Any]] ?? []
    let boxes = raw.map { $0.prefix(4).compactMap { ($0 as? NSNumber)?.doubleValue } }
    let texts = raw.map { $0.count > 4 ? $0[4] as? String : nil }
    let pw = i + 4 < args.count ? Double(args[i + 4]) ?? 1470 : 1470
    let col = i + 5 < args.count ? args[i + 5] : "red"
    if let sp = BoxMark.renderPNG(input: args[i + 1], output: args[i + 2], boxes: boxes, texts: texts, color: col, pointsW: pw) {
        for s in sp { print("상자 \(Int(s.rect.minX)),\(Int(s.rect.minY)) \(Int(s.rect.width))x\(Int(s.rect.height))\(s.clipped ? " 잘라 맞춤" : "")") }
        print("→ \(args[i + 2])"); exit(0)
    }
    print("상자 그림 실패"); exit(1)
}
if let i = args.firstIndex(of: "--setup-board"), i + 1 < args.count {
    // 셋업 화면과 설정 창 배치를 그림으로만 그린다(창을 띄우지 않는다). --setup-board <출력.png> [배율]
    let sc = i + 2 < args.count ? CGFloat(Double(args[i + 2]) ?? 1) : 1
    let ok = SetupBoard.render(to: args[i + 1], scale: sc)
    print(ok ? "셋업 보드 → \(args[i + 1])" : "셋업 보드 실패"); exit(ok ? 0 : 1)
}
if let i = args.firstIndex(of: "--status-board") {
    exit(StatusBoard.render(to: args[i + 1]) ? 0 : 1)
}
if let i = args.firstIndex(of: "--icon-png") {
    guard let px = Int(args[i + 1]), (1...4096).contains(px) else { exit(2) }
    exit(AppIcon.writePNG(px, to: URL(fileURLWithPath: args[i + 2])) ? 0 : 1)
}
if let i = args.firstIndex(of: "--make-icon"), i + 1 < args.count {
    // 앱 아이콘 PNG 묶음(iconset)을 쓴다. 빌드 스크립트가 iconutil 로 icns 를 만든다.
    let ok = AppIcon.writeIconset(args[i + 1]); print(ok ? "아이콘 → \(args[i + 1])" : "아이콘 실패"); exit(ok ? 0 : 1)
}
if let i = args.firstIndex(of: "--dmg-background"), i + 1 < args.count {
    // DMG 창 바탕(640x400 pt, 2배 그림). 앱 아이콘(왼쪽) → Applications(오른쪽) 화살표와 한 줄 안내.
    _ = NSApplication.shared
    let W = 640, H = 400, k = 2
    let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: W * k, pixelsHigh: H * k, bitsPerSample: 8, samplesPerPixel: 4,
                               hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
    rep.size = NSSize(width: W, height: H)
    NSGraphicsContext.saveGraphicsState(); NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
    NSColor(srgbRed: 0.96, green: 0.95, blue: 0.92, alpha: 1).setFill(); NSRect(x: 0, y: 0, width: W, height: H).fill()
    // 아이콘은 Finder 좌표 y=200(위에서) → 바탕 좌표 220. 안내 글은 위쪽, 라이선스 파일은 오른쪽 아래 구석(575, 318).
    let a = NSBezierPath(); a.move(to: NSPoint(x: 262, y: 222)); a.line(to: NSPoint(x: 378, y: 222))
    a.move(to: NSPoint(x: 378, y: 222)); a.line(to: NSPoint(x: 360, y: 238)); a.move(to: NSPoint(x: 378, y: 222)); a.line(to: NSPoint(x: 360, y: 206))
    a.lineWidth = 6; a.lineCapStyle = .round; a.lineJoinStyle = .round
    NSColor(srgbRed: 0.20, green: 0.62, blue: 0.55, alpha: 1).setStroke(); a.stroke()
    func line(_ t: String, _ y: CGFloat, _ size: CGFloat, _ w: NSFont.Weight, _ c: NSColor) {
        let at: [NSAttributedString.Key: Any] = [.font: NSFont.systemFont(ofSize: size, weight: w), .foregroundColor: c]
        let sz = (t as NSString).size(withAttributes: at); (t as NSString).draw(at: NSPoint(x: (CGFloat(W) - sz.width) / 2, y: y), withAttributes: at)
    }
    line("\(SetupLook.appName)를 Applications 폴더로 끌어다 놓으세요", CGFloat(H) - 52, 17, .semibold, NSColor(white: 0.18, alpha: 1))
    line("그다음 Applications에서 열면 셋업 화면이 안내합니다", CGFloat(H) - 78, 13, .regular, NSColor(white: 0.38, alpha: 1))
    NSGraphicsContext.restoreGraphicsState()
    let ok = (try? rep.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: args[i + 1]))) != nil
    print(ok ? "DMG 바탕 → \(args[i + 1])" : "DMG 바탕 실패"); exit(ok ? 0 : 1)
}
if args.contains("--setup-plan") {
    // 처음 켤 때 무엇을 할지만 찍는다(창·권한 창을 띄우지 않는다). 깨끗한 설정 폴더 시험용.
    let c = Config.shared
    let granted = SetupPerm.granted
    let st = SetupStep.start(config: c, needsMove: AppPlace.isBundledRelease && AppPlace.needsMove(AppPlace.current), granted: granted)
    var o: [String: Any] = ["support": Paths.support.lastPathComponent, "config_exists": FileManager.default.fileExists(atPath: Paths.config.path),
                            "mode": c.mode ?? NSNull(), "setup_done": c.setup_done, "setup_ui": c.setup_ui, "start_step": st.rawValue,
                            "missing_required": SetupPerm.required.subtracting(granted).map(\.rawValue).sorted(),
                            "bundled_brain": Brain.bundledPython != nil, "bundle_id": Bundle.main.bundleIdentifier ?? NSNull(),
                            "voice_found": VoicePlace.find(ModelCatalog.shared?.voice).rawValue, "models_json": ModelCatalog.shared != nil]
    if let py = Brain.bundledPython, let res = Brain.resources, c.mode != nil {
        let pl = Brain.plan(config: c, resources: res, python: py, socket: Paths.socket, codex: c.mode == "chatgpt" ? CodexCheck.find() : nil,
                            voice: VoicePlace.find(ModelCatalog.shared?.voice))
        o["brain_args"] = Array(pl.args.dropFirst()); o["brain_env_keys"] = pl.env.keys.sorted()
        o["brain_has_codex"] = pl.env["HEJO_CODEX"] != nil
    }
    let d = try! JSONSerialization.data(withJSONObject: o, options: [.sortedKeys])
    print(String(data: d, encoding: .utf8)!); exit(0)
}
if let i = args.firstIndex(of: "--ui-board"), i + 1 < args.count {
    // 상자 모양 보드를 그림으로만 그린다(창을 띄우지 않는다). --ui-board <출력.png> [배율]
    let sc = i + 2 < args.count ? CGFloat(Double(args[i + 2]) ?? 1) : 1
    let ok = UIBoard.render(to: args[i + 1], scale: sc)
    print(ok ? "보드 → \(args[i + 1])" : "보드 실패"); exit(ok ? 0 : 1)
}
let app = NSApplication.shared
let delegate = App()
app.delegate = delegate
app.setActivationPolicy(.accessory)
app.run()
