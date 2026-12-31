import AppKit
import CoreGraphics
import ImageIO

/// TASK_box: 테두리 덧그림·지우는 때·타자 중 창 바뀜. 실제 화면에 그리거나 키를 넣지 않는다(덧그림은 disabled, 그림은 파일).
extension SelfTest {
    static func box(_ ex: Executor, _ gx: FrameGeometry, _ runBatch: ([[String: Any]], (() -> Void)?) -> [[String: Any]]) {
        // 1. 좌표 바꾸기: 2배 화면(1470x956pt → 1056x687)
        check(gx.frameW == 1056 && gx.frameH == 687, "[box] 시험 화면 1056x687")
        let k = 1470.0 / 1056
        var s = BoxMark.spec(x: 100, y: 100, x2: 300, y2: 150, geo: gx)!
        check(abs(s.rect.minX - (100 * k - 5)) < 0.01 && abs(s.rect.maxX - (300 * k + 5)) < 0.01 && abs(s.rect.minY - (100 * 956.0 / 687 - 5)) < 0.01,
              "[box] 2배 화면: 프레임 px → pt, 바깥 여백 5pt (\(s.rect))")
        check(!s.clipped && s.color == "red" && s.text == nil && s.display == gx.displayID, "[box] 기본 빨강, 이름 없음, 그 모니터")
        let rev = BoxMark.spec(x: 300, y: 150, x2: 100, y2: 100, geo: gx)!
        check(rev.rect == s.rect, "[box] 모서리 순서가 바뀌어도 같은 상자")
        // 둘째 모니터(오른쪽, 5K 배율 2)
        let gR = FrameGeometry(displayID: 4, bounds: CGRect(x: 1470, y: 0, width: 2560, height: 1440), scale: 2, longEdge: 1056)
        s = BoxMark.spec(x: 528, y: 297, x2: 600, y2: 320, geo: gR, color: "blue", text: "표")!
        check(s.rect.minX > 1470 + 1270 && s.display == 4 && s.color == "blue" && s.text == "표", "[box] 둘째 모니터: 전역 x 가 그 모니터 안 (\(s.rect))")
        // 음수 좌표 모니터(왼쪽·위로 200)
        let gL = FrameGeometry(displayID: 3, bounds: CGRect(x: -1920, y: -200, width: 1920, height: 1080), scale: 1, longEdge: 1056)
        s = BoxMark.spec(x: 0, y: 0, x2: 100, y2: 50, geo: gL)!
        check(s.clipped && s.rect.minX >= -1920 + 1.5 - 0.001 && s.rect.minY >= -200 + 1.5 - 0.001 && s.rect.maxX > -1920 + 100 * 1920 / 1056,
              "[box] 음수 좌표 모니터: 왼쪽 위 모서리 상자 → 잘라 맞춤 (\(s.rect))")
        // 잘라 맞추기: 오른쪽 아래 끝
        s = BoxMark.spec(x: 1000, y: 650, x2: 1055, y2: 686, geo: gx)!
        check(s.clipped && s.rect.maxX <= 1470 - 1.5 + 0.001 && s.rect.maxY <= 956 - 1.5 + 0.001, "[box] 화면 끝 넘침 → 모니터 안으로 자름 (\(s.rect))")
        check(BoxMark.spec(x: .nan, y: 1, x2: 2, y2: 3, geo: gx) == nil, "[box] 숫자 아님 → 없음")
        check(BoxMark.spec(x: 1, y: 1, x2: 9, y2: 9, geo: gx, color: "purple")?.color == "red", "[box] 모르는 색 → 빨강")
        // 이름표: 상자 모서리에 붙음(창을 피해 옮기지 않음). 위에 자리가 없으면 안쪽 위
        let scr = gx.bounds
        let mid = BoxMark.spec(x: 400, y: 300, x2: 600, y2: 340, geo: gx, text: "① GQA")!
        let lr = BoxMark.labelRect(for: mid, screen: scr)!
        check(lr.minX > mid.rect.maxX && abs(lr.minY - (mid.rect.minY - BoxMark.line / 2)) < 0.01 && !lr.intersects(mid.rect.insetBy(dx: -1, dy: 0).offsetBy(dx: 0, dy: -30).union(mid.rect).insetBy(dx: 1, dy: 0).intersection(CGRect(x: 0, y: 0, width: mid.rect.maxX, height: 2000))),
              "[box] 이름표는 상자 오른쪽 위 모서리 바깥(윗줄 글을 가리지 않음)")
        let edge = BoxMark.spec(x: 900, y: 300, x2: 1055, y2: 340, geo: gx, text: "오른쪽 끝")!
        let le = BoxMark.labelRect(for: edge, screen: scr)!
        check(le.maxY <= edge.rect.minY && le.maxX <= scr.maxX, "[box] 오른쪽에 자리가 없으면 왼쪽 위 바깥")
        let top = BoxMark.spec(x: 900, y: 0, x2: 1055, y2: 40, geo: gx, text: "맨 위")!
        let lt = BoxMark.labelRect(for: top, screen: scr)!
        check(lt.minY >= top.rect.minY && lt.minY >= scr.minY && lt.maxX <= scr.maxX, "[box] 오른쪽 위 구석 상자 → 이름표는 상자 안쪽 위")
        check(BoxMark.labelRect(for: BoxMark.spec(x: 1, y: 1, x2: 9, y2: 9, geo: gx)!, screen: scr) == nil, "[box] 이름 없으면 이름표 없음")

        // 2. 여러 개 · fresh · 지우는 때
        let ov = BoxOverlay(); ov.disabled = true
        var frontPID: pid_t? = 500
        var wins = [FrontSnapshot.Win(pid: 500, number: 11, layer: 0, bounds: CGRect(x: 0, y: 33, width: 1470, height: 865))]
        ov.front = { FrontSnapshot.make(frontPID: frontPID, windows: wins) }
        ov.frontNow = { (frontPID, wins) }
        ov.add(mid, fresh: true); ov.add(top, fresh: false)
        check(ov.specs.count == 2, "[box] 여러 개를 같이 둠")
        ov.add(mid, fresh: true)
        check(ov.specs.count == 1 && ov.lastClear == "새 표시", "[box] fresh → 앞 상자를 지우고 그림")
        ov.add(top, fresh: false)
        check(ov.checkFront() == nil && ov.specs.count == 2, "[box] 맨 앞 창 그대로 → 남김")
        let me = ProcessInfo.processInfo.processIdentifier
        frontPID = me
        check(ov.checkFront() == nil && ov.visible, "[box] 이 앱(덧그림·알약 창)이 맨 앞 → 바뀐 것으로 치지 않음")
        frontPID = 500
        wins.insert(.init(pid: 500, number: 12, layer: 0, bounds: CGRect(x: 600, y: 300, width: 220, height: 120)), at: 0)
        check(ov.checkFront() == nil && ov.visible, "[box] 같은 앱의 작은 창(목록·팝업)이 위에 → 남김")
        wins.insert(.init(pid: 500, number: 13, layer: 0, bounds: CGRect(x: 1470, y: 0, width: 1200, height: 800)), at: 0)
        check(ov.checkFront() == "같은 앱의 다른 창이 앞으로" && !ov.visible, "[box] 같은 앱의 큰 창이 앞으로(다른 모니터 창) → 지움")
        wins.removeFirst(2)
        ov.add(mid, fresh: true)
        wins[0].bounds.origin.x += 40
        check(ov.checkFront() == "창이 움직임" && !ov.visible, "[box] 창이 움직임 → 지움")
        ov.add(mid, fresh: true)
        wins[0].bounds.size.height -= 100
        check(ov.checkFront() == "창이 움직임" && !ov.visible, "[box] 창 크기 바뀜 → 지움")
        ov.add(mid, fresh: true)
        frontPID = 777
        check(ov.checkFront() == "맨 앞 앱 바뀜" && !ov.visible, "[box] 다른 앱으로 옮김 → 지움")
        frontPID = 500
        ov.add(mid, fresh: true); wins = []
        check(ov.checkFront() == "그 창이 닫힘" && !ov.visible, "[box] 그 창이 닫힘 → 지움")
        let userScroll = CGEvent(scrollWheelEvent2Source: nil, units: .pixel, wheelCount: 1, wheel1: -5, wheel2: 0, wheel3: 0)!
        let appScroll = userScroll.copy()!; appScroll.setIntegerValueField(.eventSourceUserData, value: HEJO)
        check(BoxOverlay.isUserScroll(userScroll) && !BoxOverlay.isUserScroll(appScroll), "[box] 사람 굴림만 지움(이 앱이 넣은 굴림은 실행기가 지움)")

        // 3. 실행기: box 결과, 다른 동작 시작 전에 지움
        var shown: [(BoxSpec, Bool)] = [], clears: [String] = []
        ex.showBox = { shown.append(($0, $1)) }
        ex.clearBoxes = { clears.append($0) }
        defer { ex.showBox = nil; ex.clearBoxes = nil }
        var r = runBatch([["id": "b1", "op": "box", "x": 100, "y": 100, "x2": 300, "y2": 150, "color": "green", "text": "①", "fresh": true],
                          ["id": "b2", "op": "box", "x": 100, "y": 200, "x2": 300, "y2": 250]], nil)
        RunLoop.main.run(until: Date().addingTimeInterval(0.1))   // showBox 는 메인 큐에서 돈다(시험은 메인에서 기다림)
        let bx = r.first?["box"] as? [Double] ?? []
        check(r.allSatisfy { ($0["ok"] as? Bool) == true } && shown.count == 2 && shown[0].1 && !shown[1].1 && shown[0].0.color == "green"
              && bx.count == 4 && abs(bx[0] - (100 * k - 5)) < 0.1, "[box] 실행기: 상자 둘, 첫째만 fresh, 결과에 놓인 자리 (\(bx))")
        let b0 = ex.postedCount
        r = runBatch([["id": "b3", "op": "box", "x": 1000, "y": 650, "x2": 1055, "y2": 686]], nil)
        check((r.first?["clipped"] as? Bool) == true && ex.postedCount == b0, "[box] 잘라 맞추면 clipped, 이벤트는 하나도 넣지 않음")
        r = runBatch([["id": "b4", "op": "box", "x": 1, "y": 1]], nil)
        check((r.first?["ok"] as? Bool) == false, "[box] x2,y2 없음 → 실패")
        clears = []
        _ = runBatch([["id": "m1", "op": "move", "x": 5, "y": 5]], nil)
        _ = runBatch([["id": "m3", "op": "ink", "text": "답", "x": 5, "y": 5]], nil)
        check(clears.isEmpty, "[box] move·ink 는 상자를 남김")
        for op in ["click", "scroll", "press", "hotkey", "text"] {
            clears = []
            var it: [String: Any] = ["id": "c-\(op)", "op": op, "x": 5, "y": 5]
            if op == "scroll" { it["dir"] = "down"; it["px"] = 100 }
            if op == "press" { it["key"] = "tab" }
            if op == "hotkey" { it["keys"] = ["cmd", "c"] }
            if op == "text" { it["text"] = "a" }
            _ = runBatch([it], nil)
            check(clears == ["동작 \(op)"], "[box] \(op) 시작 전에 상자를 지움")
        }

        // 4. 타자 중 다른 창으로 바뀜
        var pidNow: pid_t = 500
        let realPID = KeyTarget.frontPID
        KeyTarget.frontPID = { pidNow }
        ex.keyTarget = { KeyTarget(pid: pidNow, window: nil) }
        defer { KeyTarget.frontPID = realPID; ex.keyTarget = { KeyTarget.current() } }
        let text30 = String(repeating: "a", count: 30)
        let p0 = ex.postedCount
        r = runBatch([["id": "t1", "op": "text", "text": text30], ["id": "t2", "op": "press", "key": "return"]]) {
            Thread.sleep(forTimeInterval: 0.25); pidNow = 777
        }
        let err = r.first?["error"] as? String ?? ""
        let typed = r.first?["typed"] as? Int ?? -1
        check(err.hasPrefix("front changed: typed \(typed) of 30 chars") && typed > 0 && typed < 30 && (r.last?["error"] as? String) == "skipped",
              "[box] 타자 중 다른 앱으로 → 바로 멈춤, 친 글자 수 알림 (\(err))")
        check(ex.postedCount - p0 == typed * 2, "[box] 바뀐 뒤 글자를 하나도 더 넣지 않음 (넣은 이벤트 \(ex.postedCount - p0), 친 글자 \(typed))")
        pidNow = 500
        r = runBatch([["id": "t3", "op": "text", "text": text30]]) {
            Thread.sleep(forTimeInterval: 0.2); pidNow = me; Thread.sleep(forTimeInterval: 0.2); pidNow = 500
        }
        check((r.first?["ok"] as? Bool) == true, "[box] 이 앱 창(덧그림·알약)이 잠깐 맨 앞 → 계속 침")
        // 글을 다 친 뒤 Enter 앞에서 바뀜: 글은 ok, Enter 는 막음
        let base = ex.postedCount
        ex.keyTarget = { KeyTarget(pid: ex.postedCount - base >= 20 ? 777 : 500, window: nil) }
        KeyTarget.frontPID = { ex.postedCount - base >= 20 ? 777 : 500 }
        r = runBatch([["id": "t4", "op": "text", "text": String(repeating: "b", count: 10)], ["id": "t5", "op": "press", "key": "return"]], nil)
        check((r.first?["ok"] as? Bool) == true && ((r.last?["error"] as? String) ?? "").hasPrefix("front changed: nothing typed"),
              "[box] 글 다 친 뒤 창이 바뀌면 이어지는 Enter 를 넣지 않음 (\(r.last?["error"] ?? "-"))")
        KeyTarget.frontPID = { pidNow }; ex.keyTarget = { KeyTarget(pid: pidNow, window: nil) }
        // 클릭 뒤에는 새로 잰다(클릭으로 다른 앱을 연 것은 우리 동작)
        pidNow = 500
        r = runBatch([["id": "t6", "op": "click", "x": 5, "y": 5], ["id": "t7", "op": "text", "text": "ab"]]) { pidNow = 600 }
        check(r.allSatisfy { ($0["ok"] as? Bool) == true }, "[box] 클릭 뒤 글: 클릭이 바꾼 맨 앞 앱에 침")
        // 같은 앱의 다른 창(초점 창 바뀜)
        let a1 = AXUIElementCreateApplication(1), a2 = AXUIElementCreateApplication(2)
        check(KeyTarget.changed(KeyTarget(pid: 5, window: a1), KeyTarget(pid: 5, window: a2)) == "초점 창 바뀜"
              && KeyTarget.changed(KeyTarget(pid: 5, window: a1), KeyTarget(pid: 5, window: a2), windows: false) == nil
              && KeyTarget.changed(KeyTarget(pid: 5, window: a1), KeyTarget(pid: 5, window: nil)) == nil,
              "[box] 초점 창 비교: 다르면 바뀜, 못 읽으면 앱만 봄")
        // 확인이 타자를 느리게 하지 않음: 글자마다 부르는 앱 번호 읽기(실제) 1000번
        KeyTarget.frontPID = realPID
        var t0 = now()
        for _ in 0..<1000 { _ = KeyTarget.pidOnly() }
        let perChar = (now() - t0) / 1000
        t0 = now()
        for _ in 0..<20 { _ = KeyTarget.current() }   // 0.15초마다 한 번만 부르는 초점 창 읽기(읽기만 함)
        let perWin = (now() - t0) / 20
        check(perChar < 0.002 && perWin < 0.05, "[box] 확인 비용: 글자마다 \(String(format: "%.3f", perChar * 1000))ms, 창 확인 \(String(format: "%.1f", perWin * 1000))ms (글자 간격 \(Config.shared.key_interval_ms)ms)")
        KeyTarget.frontPID = { pidNow }

        // 5. 긴 글: 만료 시각은 동작을 시작할 때만 본다. 긴 글은 끝까지 치고 뒤 동작이 만료된다(브레인이 expire_s 를 늘려 준다)
        var got: [[String: Any]] = []; let sem = DispatchSemaphore(value: 0); let lk = NSLock()
        ex.send = { m in lk.lock(); got.append(m); let n = got.count; lk.unlock(); if n == 2 { sem.signal() } }
        ex.enqueue(taskID: "t", batch: 1, items: [["id": "l1", "op": "text", "text": String(repeating: "c", count: 12)], ["id": "l2", "op": "press", "key": "return"]],
                   geo: .success(gx), expire: 0.1)
        _ = sem.wait(timeout: .now() + 5)
        check((got.first?["ok"] as? Bool) == true && (got.last?["error"] as? String) == Executor.expired, "[box] 만료 0.1초: 시작한 긴 글은 끝까지, 뒤 Enter 는 expired")

        // 6. 그림 파일에 그려 보기(실제 화면 아님)
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent("osd-box-\(getpid())")
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        let inP = dir.appendingPathComponent("in.png").path, outP = dir.appendingPathComponent("out.png").path
        let W = 1056, H = 687
        let c = CGContext(data: nil, width: W, height: H, bitsPerComponent: 8, bytesPerRow: 0, space: CGColorSpace(name: CGColorSpace.sRGB)!,
                          bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
        c.setFillColor(CGColor(gray: 1, alpha: 1)); c.fill(CGRect(x: 0, y: 0, width: W, height: H))
        let d = CGImageDestinationCreateWithURL(URL(fileURLWithPath: inP) as CFURL, "public.png" as CFString, 1, nil)!
        CGImageDestinationAddImage(d, c.makeImage()!, nil); CGImageDestinationFinalize(d)
        let sp = BoxMark.renderPNG(input: inP, output: outP, boxes: [[200, 200, 400, 260], [500, 400, 700, 460]], texts: ["①", nil], color: "red", pointsW: 1470)
        var redOnLine = false, whiteInside = false
        if let src = CGImageSourceCreateWithURL(URL(fileURLWithPath: outP) as CFURL, nil), let img = CGImageSourceCreateImageAtIndex(src, 0, nil),
           let data = img.dataProvider?.data, let p = CFDataGetBytePtr(data) {
            func px(_ x: Int, _ y: Int) -> (Int, Int, Int) { let o = y * img.bytesPerRow + x * 4; return (Int(p[o]), Int(p[o + 1]), Int(p[o + 2])) }
            let lineX = Int(((sp?.first?.rect.minX ?? 0) / k).rounded())
            let (rr, gg, bb) = px(lineX, 230)
            redOnLine = rr > 180 && gg < 110 && bb < 110
            let (r2, g2, b2) = px(300, 230)
            whiteInside = r2 > 240 && g2 > 240 && b2 > 240
        }
        check(sp?.count == 2 && redOnLine && whiteInside, "[box] 그림 파일: 선 자리는 빨강, 안쪽은 그대로(덮지 않음)")
        // 2배 그림(2940 폭)도 그림 픽셀 그대로 받는다
        let c2 = CGContext(data: nil, width: 2940, height: 1912, bitsPerComponent: 8, bytesPerRow: 0, space: CGColorSpace(name: CGColorSpace.sRGB)!,
                           bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
        let d2 = CGImageDestinationCreateWithURL(URL(fileURLWithPath: inP) as CFURL, "public.png" as CFString, 1, nil)!
        CGImageDestinationAddImage(d2, c2.makeImage()!, nil); CGImageDestinationFinalize(d2)
        let sp2 = BoxMark.renderPNG(input: inP, output: outP, boxes: [[1000, 400, 1400, 500]], texts: [nil], color: "red", pointsW: 1470)
        check(sp2.map { abs($0[0].rect.minX - (500 - 5)) < 0.01 && !$0[0].clipped } ?? false, "[box] 2배 그림: 그림 1000px → 500pt (\(sp2?.first?.rect ?? .zero))")
        try? FileManager.default.removeItem(at: dir)
    }
}
