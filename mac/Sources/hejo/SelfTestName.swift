import AppKit
import CoreGraphics

/// TASK_namecheck 시험: 이름 견주기(브레인과 같은 표) · 가짜 접근성 나무 · 누르기 직전 확인 · 수정키 · 브라우저 정보.
/// 실제 화면·마우스·키보드는 쓰지 않는다(postEvents=false, 접근성 조회는 갈아 끼운다).
extension SelfTest {
    static func nameTests() {
        // 1. 브레인과 같은 예시 표
        // 소스 경로(#filePath)를 쓰면 빌드한 사람의 홈 경로가 실행 파일에 남는다. 실행 파일 위쪽 폴더에서 저장소를 찾는다.
        let rel = "brain/tests/fixtures/namecheck_cases.json"
        var dir = URL(fileURLWithPath: CommandLine.arguments[0]).standardizedFileURL.resolvingSymlinksInPath().deletingLastPathComponent()
        while dir.path != "/", !FileManager.default.fileExists(atPath: dir.appendingPathComponent(rel).path) { dir.deleteLastPathComponent() }
        let table = dir.appendingPathComponent(rel)
        if dir.path == "/" { print("건너뜀 [이름] 예시 표: 저장소 밖에서 실행") } else
        if let d = try? Data(contentsOf: table), let j = try? JSONSerialization.jsonObject(with: d) as? [String: Any],
           let same = j["same"] as? [[Any]], let anyT = j["any"] as? [[Any]] {
            var bad: [String] = []
            for row in same {
                let a = row[0] as? String, b = row[1] as? String
                let want: Bool? = row[2] is NSNull ? nil : (row[2] as? Bool)
                if NameCheck.same(a, b) != want { bad.append("\(a ?? "nil")~\(b ?? "nil")") }
            }
            for row in anyT {
                let a = row[0] as? String, c = row[1] as? [String] ?? []
                let want: Bool? = row[2] is NSNull ? nil : (row[2] as? Bool)
                if NameCheck.anySame(a, c) != want { bad.append("any \(a ?? "")") }
            }
            check(bad.isEmpty && same.count >= 20, "[이름] 브레인과 같은 예시 표 \(same.count + anyT.count)줄 모두 같은 판정 \(bad)")
        } else { check(false, "[이름] 예시 표 읽기 \(table.path)") }

        // 2. 가짜 접근성 나무에서 이름 후보
        typealias N = NameCheck.AXNode
        let web = N.fake(role: "AXWebArea", ["AXTitle": "대한민국헌법 - 위키백과"])
        let nav = N.fake(role: "AXGroup", ["AXDescription": "주 메뉴"], parent: web)
        let link = N.fake(role: "AXLink", [:], children: [N.fake(role: "AXStaticText", ["AXValue": "오시는 길"])], parent: nav)
        var names = NameCheck.names(of: link)
        check(names == ["주 메뉴", "오시는 길"] || names == ["오시는 길", "주 메뉴"], "[이름] 링크: 부모 설명 + 안쪽 글, 웹 영역 제목은 보지 않음 \(names)")
        check(NameCheck.anySame("오시는길", names) == true && NameCheck.anySame("대한민국헌법", names) == false, "[이름] 링크 안쪽 글로 같음/다름")
        let field = N.fake(role: "AXTextField", ["AXValue": "사람이 친 글", "AXTitleUIElement": "검색어"])
        names = NameCheck.names(of: field)
        check(names == ["검색어"], "[이름] 입력 칸: 값은 이름이 아님, 라벨 요소 글은 이름 \(names)")
        let pop = N.fake(role: "AXPopUpButton", ["AXValue": "전국", "AXTitleUIElement": "지역"])
        check(NameCheck.anySame("지역", NameCheck.names(of: pop)) == true && NameCheck.names(of: pop).first == "지역",
              "[이름] 드롭다운: 라벨 「지역」도 후보(값 「전국」만 보면 헛 다름)")
        check(NameCheck.names(of: N.fake(role: "AXGroup")).isEmpty, "[이름] 이름 없는 요소 → 빈 후보(못 읽음)")
        let deep = (0..<6).reduce(N.fake(role: "AXButton", ["AXTitle": "맨 위"])) { p, _ in N.fake(role: "AXGroup", parent: p) }
        check(!NameCheck.names(of: deep).contains("맨 위"), "[이름] 부모는 \(NameCheck.parentLevels)단계까지만")
        check(NameCheck.clip(String(repeating: "가", count: 200)).count == 80 && NameCheck.clip(" a \n b ") == "a b", "[이름] 80자 자르기·공백 하나로")

        // 3. 누르기 직전 확인(Executor)
        let ex = Executor(); ex.postEvents = false
        ex.heldModifiers = { [] }
        let gx = FrameGeometry(displayID: 1, bounds: CGRect(x: 0, y: 0, width: 1470, height: 956), scale: 2, longEdge: 1056)
        func batch(_ items: [[String: Any]]) -> [[String: Any]] {
            var got: [[String: Any]] = []; let sem = DispatchSemaphore(value: 0); let lk = NSLock()
            ex.send = { m in lk.lock(); got.append(m); let n = got.count; lk.unlock(); if n == items.count { sem.signal() } }
            ex.enqueue(taskID: "n", batch: 1, items: items, geo: .success(gx))
            _ = sem.wait(timeout: .now() + 5)
            lk.lock(); defer { lk.unlock() }; return got
        }
        let savedNames = NameCheck.namesAt
        defer { NameCheck.namesAt = savedNames }
        var asked: [CGPoint] = []
        var here: [String] = ["관람 정보"]
        NameCheck.namesAt = { p in asked.append(p); return here }
        func downs() -> Int { ex.postedTypes.filter { $0 == .leftMouseDown }.count }

        var d0 = downs()
        var r = batch([["id": 1, "op": "click", "x": 100, "y": 100, "expect_name": "오시는길"], ["id": 2, "op": "text", "text": "x"]])
        check(r.count == 2 && r[0]["error"] as? String == "name_mismatch" && r[0]["found_name"] as? String == "관람 정보"
              && r[0]["expect_name"] as? String == "오시는길" && downs() == d0, "[이름] 다름 → 누르지 않고 name_mismatch·found_name·expect_name")
        check(r[1]["error"] as? String == Executor.skipped, "[이름] 다름 뒤 남은 동작은 skipped")
        d0 = downs()
        r = batch([["id": 3, "op": "click", "x": 101, "y": 100, "expect_name": "오시는 길"]])
        check(r.first?["ok"] as? Bool == true && r.first?["name_check"] as? String == "repeat" && downs() == d0 + 1,
              "[이름] 같은 자리·같은 이름을 다시 고르면 두 번째에는 누름")
        d0 = downs()
        r = batch([["id": 4, "op": "click", "x": 101, "y": 100, "expect_name": "오시는길"]])
        check(r.first?["error"] as? String == "name_mismatch" && downs() == d0, "[이름] 다시 누른 뒤 또 고르면 다시 막음(한 번만 봐줌)")
        r = batch([["id": 5, "op": "click", "x": 400, "y": 300, "expect_name": "오시는길"]])
        check(r.first?["error"] as? String == "name_mismatch", "[이름] 다른 자리면 봐주지 않음")
        here = ["오시는 길 안내"]; d0 = downs()
        r = batch([["id": 6, "op": "click", "x": 10, "y": 10, "expect_name": "오시는길"]])
        check(r.first?["ok"] as? Bool == true && r.first?["name_check"] as? String == "same" && downs() == d0 + 1, "[이름] 같음 → 누름")
        here = []; d0 = downs()
        r = batch([["id": 7, "op": "click", "x": 10, "y": 10, "expect_name": "오시는길"]])
        check(r.first?["ok"] as? Bool == true && r.first?["name_check"] as? String == "unknown" && downs() == d0 + 1, "[이름] 못 읽음 → 전처럼 누름")
        here = ["다른 것"]; d0 = downs()
        r = batch([["id": 8, "op": "click", "x": 10, "y": 10, "expect_name": "오시는길", "count": 2]])
        check(r.first?["error"] as? String == "name_mismatch" && downs() == d0, "[이름] 두 번 누르기도 확인")
        asked = []
        r = batch([["id": 9, "op": "click", "x": 10, "y": 10, "expect_name": "오시는길", "button": "right"],
                   ["id": 10, "op": "click", "x": 10, "y": 10]])
        check(r.allSatisfy { $0["ok"] as? Bool == true } && asked.isEmpty, "[이름] 오른쪽 단추·expect_name 없음 → 보지 않음")
        let gp = gx.toGlobal(x: 528, y: 343)
        _ = batch([["id": 11, "op": "click", "x": 528, "y": 343, "expect_name": "z"]])
        check(asked.last.map { abs($0.x - gp.x) < 0.01 && abs($0.y - gp.y) < 0.01 } ?? false, "[이름] 누를 자리(전역 좌표)의 이름을 봄")

        // 3-2. 이름 관문(TASK_namelessguard, FIX_namelessguard_1): 낱말은 브레인이 보낸다. 여기 낱말은 시험용 몇 개다.
        check(NameGuard.set(["저장(?!소)", "결제", "(?<![a-z])save(?![a-z])", "[잘못된"], short: ["^ (?:[^ ]+ )*[^ ]*담기 $"]) == 4, "[관문] 받은 낱말(틀린 정규식은 버림)")
        defer { NameGuard.set([]) }
        let savedGuard = NameCheck.guardAt
        defer { NameCheck.guardAt = savedGuard }
        var tg: (name: String?, role: String?) = ("저장", "button")
        NameCheck.guardAt = { _ in tg }
        here = []; d0 = downs()
        r = batch([["id": 31, "op": "click", "x": 300, "y": 300, "guard_names": true], ["id": 32, "op": "text", "text": "x"]])
        check(r.count == 2 && r[0]["error"] as? String == "needs_confirm" && r[0]["found_name"] as? String == "저장" && r[0]["found_role"] as? String == "button"
              && r[1]["error"] as? String == Executor.skipped && downs() == d0, "[관문] 이름 없는 누르기 + 단추 「저장」 → 누르지 않고 needs_confirm·found_name·found_role, 뒤는 skipped")
        r = batch([["id": 33, "op": "click", "x": 300, "y": 300, "guard_names": true, "guard_ok": true]])
        check(r.first?["ok"] as? Bool == true && downs() == d0 + 1, "[관문] 허락 표시(guard_ok)가 있으면 누름")
        d0 = downs()
        r = batch([["id": 34, "op": "click", "x": 300, "y": 300]])
        check(r.first?["ok"] as? Bool == true && r.first?["name_unread"] == nil && downs() == d0 + 1, "[관문] guard_names 없음(옛 브레인) → 전처럼 누름")
        d0 = downs(); here = ["저장"]
        r = batch([["id": 35, "op": "click", "x": 300, "y": 300, "expect_name": "오시는길", "guard_names": true, "guard_ok": true]])
        check(r.first?["error"] as? String == "name_mismatch", "[관문] 이름이 다르면 먼저 name_mismatch")
        r = batch([["id": 36, "op": "click", "x": 301, "y": 300, "expect_name": "오시는길", "guard_names": true, "guard_ok": true]])
        check(r.first?["error"] as? String == "needs_confirm" && r.first?["found_name"] as? String == "저장" && downs() == d0,
              "[관문] 다시 고른 자리(repeat)는 허락 표시가 있어도 실제 이름을 봄")
        here = []; tg = ("저장소", "button")
        r = batch([["id": 37, "op": "click", "x": 300, "y": 300, "guard_names": true]])
        check(r.first?["ok"] as? Bool == true && downs() == d0 + 1, "[관문] 걸리지 않는 이름(저장소)은 누름")
        d0 = downs(); tg = ("김치찌개 저장 결제 영상", "link")
        r = batch([["id": 39, "op": "click", "x": 300, "y": 300, "guard_names": true]])
        check(r.first?["ok"] as? Bool == true && downs() == d0 + 1, "[관문] 링크·글은 낱말이 있어도 짧은 단추 꼴이 아니면 누름")
        d0 = downs(); tg = ("장바구니 담기", "link")
        r = batch([["id": 40, "op": "click", "x": 300, "y": 300, "guard_names": true]])
        check(r.first?["error"] as? String == "needs_confirm" && r.first?["found_role"] as? String == "link" && downs() == d0, "[관문] 링크로 만든 짧은 단추 꼴(장바구니 담기)은 물음")
        tg = ("회원 탈퇴", "button")
        r = batch([["id": 44, "op": "click", "x": 300, "y": 300, "guard_names": true, "guard_account": "탈퇴"]])
        check(r.first?["error"] as? String == "needs_confirm" && downs() == d0, "[관문] 이름 없는 탈퇴 단추도 브레인에 물음")
        tg = ("아무 제목 영상", "link")
        r = batch([["id": 41, "op": "click", "x": 300, "y": 300, "guard_names": true, "guard_strict": true]])
        check(r.first?["error"] as? String == "needs_confirm" && r.first?["found_name"] as? String == "아무 제목 영상" && r.first?["found_role"] as? String == "link" && downs() == d0,
              "[관문] 의심 표시(guard_strict)면 판정 없이 누르지 않고 읽은 이름·종류")
        tg = (nil, nil)
        r = batch([["id": 42, "op": "click", "x": 300, "y": 300, "guard_names": true, "guard_strict": true]])
        check(r.first?["error"] as? String == "needs_confirm" && r.first?["found_name"] as? String == "" && r.first?["found_role"] as? String == "unread" && downs() == d0,
              "[관문] 의심 표시 + 못 읽음 → 빈 이름·unread")
        r = batch([["id": 43, "op": "click", "x": 300, "y": 300, "guard_names": true, "guard_strict": true, "guard_ok": true]])
        check(r.first?["ok"] as? Bool == true && downs() == d0 + 1, "[관문] 의심 표시라도 허락 표시가 있으면 누름")
        d0 = downs()
        r = batch([["id": 38, "op": "click", "x": 300, "y": 300, "guard_names": true]])
        check(r.first?["ok"] as? Bool == true && r.first?["name_unread"] as? Bool == true && r.first?["found_name"] == nil && downs() == d0 + 1,
              "[관문] 못 읽으면 전처럼 누르고 name_unread 만 붙임")
        do {
            // 누를 요소의 종류: 단추 안 글 → 단추(이름 없는 단추는 안쪽 글), 카드 링크 → 링크 이름(안쪽 글은 보지 않음), 그 밖 → 자신
            let bt = N.fake(role: "AXButton", [:], children: [N.fake(role: "AXStaticText", ["AXValue": "저장"])])
            let t1 = NameCheck.target(of: bt)
            check(t1.name == "저장" && t1.role == "button", "[관문] 이름 없는 단추는 안쪽 글이 이름, 종류 button \(t1)")
            let card = N.fake(role: "AXLink", ["AXTitle": "김치찌개 만들기 영상"], children: [N.fake(role: "AXStaticText", ["AXValue": "구독자 12만명"])])
            let inCard = N.fake(role: "AXStaticText", ["AXValue": "구독자 12만명"], parent: card)
            let t2 = NameCheck.target(of: inCard)
            check(t2.name == "김치찌개 만들기 영상" && t2.role == "link", "[관문] 카드 안 글을 누르면 링크 이름(안쪽 글 아님) \(t2)")
            let t3 = NameCheck.target(of: N.fake(role: "AXStaticText", ["AXValue": "댓글 1,234개"]))
            check(t3.name == "댓글 1,234개" && t3.role == "other", "[관문] 그 밖은 자신의 이름, 종류 other")
            let inBtn = N.fake(role: "AXImage", [:], parent: N.fake(role: "AXButton", ["AXDescription": "이 동영상이 마음에 듭니다"]))
            check(NameCheck.target(of: inBtn).role == "button" && NameCheck.target(of: inBtn).name == "이 동영상이 마음에 듭니다", "[관문] 단추 안 그림을 누르면 부모 단추")
        }
        do {
            // 늦어지는 시간: 실제 접근성으로 화면 몇 자리를 읽는다(누르지 않는다). 권한이 없으면 바로 빈 값이 온다.
            let sc = NSScreen.main?.frame ?? CGRect(x: 0, y: 0, width: 1470, height: 956)
            var ms: [Double] = []
            for (fx, fy) in [(0.5, 0.5), (0.1, 0.1), (0.9, 0.9), (0.5, 0.02), (0.3, 0.7), (0.5, 0.5)] {
                let t1 = now(); _ = NameCheck.axNames(at: CGPoint(x: sc.width * fx, y: sc.height * fy)); ms.append((now() - t1) * 1000)
            }
            print("     이름 읽기 ms: \(ms.map { Int($0.rounded()) }) (한 번 묻는 상한 \(Int(NameCheck.axTimeout * 1000))ms, 권한 \(AXIsProcessTrusted()))")
            check(ms.max()! < 400, "[관문] 이름 읽기 시간 \(Int(ms.max()!.rounded()))ms")
        }

        // 4. 마우스 이벤트 flags 는 비어 있다
        _ = batch([["id": 12, "op": "drag", "x": 10, "y": 10, "x2": 50, "y2": 50],
                   ["id": 13, "op": "scroll", "x": 10, "y": 10, "dir": "down", "px": 200],
                   ["id": 14, "op": "move", "x": 20, "y": 20]])
        check(!ex.mouseFlags.isEmpty && ex.mouseFlags.allSatisfy { $0 == 0 }, "[수정키] 마우스·끌기·스크롤 이벤트 flags 비움(\(ex.mouseFlags.count)개)")

        // 5. 수정키가 눌려 있으면 기다리고, 안 떨어지면 하지 않는다
        let savedWait = Executor.modifierWait
        defer { Executor.modifierWait = savedWait }
        Executor.modifierWait = 0.2
        ex.heldModifiers = { [.maskCommand] }
        var n0 = ex.postedCount
        let t0 = now()
        r = batch([["id": 15, "op": "click", "x": 10, "y": 10], ["id": 16, "op": "text", "text": "a"]])
        let waited = now() - t0
        check(r.count == 2 && r.allSatisfy { ($0["error"] as? String)?.hasPrefix("modifier keys held: command") == true }
              && ex.postedCount == n0 && waited >= 0.19, "[수정키] Command 가 안 떨어지면 하나도 하지 않고 까닭(\(String(format: "%.2f", waited))초)")
        let up = now() + 0.08
        ex.heldModifiers = { now() < up ? [.maskShift, .maskAlternate] : [] }
        n0 = ex.postedCount
        r = batch([["id": 17, "op": "click", "x": 10, "y": 10]])
        check(r.first?["ok"] as? Bool == true && ex.postedCount > n0, "[수정키] 곧 떨어지면 기다렸다가 함")
        ex.heldModifiers = { [.maskControl] }
        r = batch([["id": 18, "op": "box", "x": 10, "y": 10, "x2": 200, "y2": 200]])
        check(r.first?["ok"] as? Bool == true, "[수정키] 이벤트를 넣지 않는 box 는 막지 않음")
        check(Executor.modifierNames([.maskCommand, .maskShift]) == "command+shift", "[수정키] 이름")
        ex.heldModifiers = { [] }

        // 6. 브라우저 정보
        check(["com.google.Chrome", "com.apple.Safari", "com.microsoft.edgemac", "com.naver.Whale", "company.thebrowser.Browser", "com.brave.Browser"]
              .allSatisfy { BrowserInfo.isBrowser($0) } && !BrowserInfo.isBrowser("com.apple.finder") && !BrowserInfo.isBrowser(nil),
              "[브라우저] 크롬·사파리·엣지·웨일·아크·브레이브")
        check(BrowserInfo.isChromium("com.naver.Whale") && !BrowserInfo.isChromium("com.apple.Safari"), "[브라우저] 크롬 계열 가르기")
        // 1470x956 포인트 화면, 프레임 1056x687: 웹 자리 (0,100)-(1470,956) → 픽셀
        let fr = BrowserInfo.frameRect(CGRect(x: 0, y: 100, width: 1470, height: 856), geo: gx)
        check(fr == [0, 72, gx.frameW, gx.frameH - 72], "[브라우저] 웹 자리 → 프레임 픽셀 \(fr ?? [])")
        check(BrowserInfo.frameRect(CGRect(x: -100, y: -100, width: 50, height: 50), geo: gx) == nil, "[브라우저] 화면 밖 자리 → 없음")
        let raw = BrowserInfo.Raw(web: CGRect(x: 0, y: 100, width: 1470, height: 856), url: "https://example.com/",
                                  tabs: [("가", false), ("나", true)])
        let m = BrowserInfo.message(raw, geo: gx)
        let tabs = m["tabs"] as? [[String: Any]] ?? []
        check(m["front"] as? Bool == true && m["url"] as? String == "https://example.com/" && m["rect"] as? [Int] == fr
              && tabs.count == 2 && tabs[1]["active"] as? Bool == true && tabs[0]["title"] as? String == "가",
              "[브라우저] 보낼 꼴 {front, rect, url, tabs[{title, active}]}(kormo.py 와 같음)")

        let sv = (BrowserInfo.read, BrowserInfo.front, BrowserInfo.windowRect, BrowserInfo.timeout)
        defer { (BrowserInfo.read, BrowserInfo.front, BrowserInfo.windowRect, BrowserInfo.timeout) = sv }
        var frontB: (pid: pid_t, bundle: String?)? = (77, "com.google.Chrome")
        var win: CGRect? = CGRect(x: 0, y: 0, width: 800, height: 600)
        var delay = 0.0
        BrowserInfo.front = { frontB }
        BrowserInfo.windowRect = { _ in win }
        BrowserInfo.read = { _, _ in Thread.sleep(forTimeInterval: delay); return raw }
        BrowserInfo.timeout = 0.08
        let probe = BrowserProbe()
        var t = now(); var b = probe.finish(probe.begin(), geo: gx)
        check(probe.lastSource == "fresh" && b["rect"] != nil, "[브라우저] 빠른 읽기 → 새 값")
        delay = 0.4
        t = now(); b = probe.finish(probe.begin(), geo: gx)
        let late = now() - t
        check(probe.lastSource == "cached" && b["rect"] as? [Int] == fr && late < 0.15, "[브라우저] 느린 읽기 → 80ms 에 끊고 창 자리가 같은 지난 값(\(Int(late * 1000))ms)")
        Thread.sleep(forTimeInterval: 0.45)
        win = CGRect(x: 50, y: 0, width: 800, height: 600)
        b = probe.finish(probe.begin(), geo: gx)
        check(probe.lastSource == "none" && b["rect"] == nil && b["front"] as? Bool == true, "[브라우저] 창이 옮겨졌으면 지난 값을 쓰지 않음(rect 없음)")
        Thread.sleep(forTimeInterval: 0.45)
        frontB = (78, "com.apple.finder")
        b = probe.finish(probe.begin(), geo: gx)
        check(b.count == 1 && b["front"] as? Bool == false, "[브라우저] 브라우저가 앞에 없으면 {front:false}")
        frontB = nil
        check((probe.finish(probe.begin(), geo: gx)["front"] as? Bool) == false, "[브라우저] 맨 앞 앱 없음 → front:false")
        check(App.sendsBrowser(caps: ["talk_down", "browser_info"]) && !App.sendsBrowser(caps: ["talk_down", "audio_partial"]),
              "[브라우저] 브레인이 browser_info 를 알렸을 때만 붙임(ChatGPT 모드 아님)")
        check(Connection(path: "/nonexistent").caps.contains("name_check"), "[이름] 앱 hello caps 에 name_check")
    }
}
