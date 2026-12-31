import AppKit
import CoreText
import ImageIO

/// 상자 모양 확인 보드. 화면에 창을 띄우지 않고 그림으로만 그린다(`hejo --ui-board <출력.png> [배율]`).
/// 밝은 바탕 · 어두운 바탕 두 칸에 이름표 1·3·12줄, 긴 줄, 상태 띠 여섯 상태, 결과 창, 확인 창 둘.
/// 예시 글은 모두 지어낸 것이다.
enum UIBoard {
    static let one = "도서관 세미나실 예약은 오후 3시예요"
    static let three = ["가장 싼 곳: 바람문구 4,200원", "배송비까지 합치면 6,700원", "내일 오후에 도착해요"]
    static let long = "이번 주 토요일 오전 열 시에 동네 도서관 세미나실에서 독서 모임이 열리고, 끝나면 근처 빵집에 들러 다음 달에 읽을 책을 함께 고르기로 했어요"
    static let twelve = ["장보기 목록 12가지를 메모에 적었어요", "우유 1팩", "달걀 10구", "식빵 한 봉지", "사과 4개", "양파 3개",
                         "두부 2모", "건전지 AA 4개", "주방 세제 리필", "키친타월 6롤", "현미 4kg — 지난번보다 1,200원 쌈", "고양이 사료 2kg"]
    static let huds: [(String, HUDKind)] = [
        ("듣는 중 · 오른쪽 Command 떼면 보냄", .listening),
        ("생각 중…", .thinking),
        ("메모 앱을 열고 장보기 목록을 적는 중 — 우유, 달걀, 식빵, 사과, 양파, 두부, 건전지, 세제까지 아주 길게 이어지는 지시문", .acting),
        ("끝났어요.", .done),
        ("앱을 찾지 못했어요.", .fail),
        ("멈췄어요", .stopped),
    ]
    static let result = """
    지난주 독서 모임 메모를 정리했어요(지어낸 예시).

    1. 다음 모임: 1월 10일 토요일 오전 10시, 동네 도서관 세미나실
    2. 읽을 책: 『바다로 간 우체부』 1~4장
    3. 발제: 민트반 두 사람이 나눠 맡기로 함
    4. 간식: 빵집 쿠폰 3장이 남아 있음
    5. 회비: 한 사람 5,000원, 12월분까지 모두 걷힘
    6. 다음 달 후보 책 세 권을 투표로 고름
    7. 주차는 도서관 뒤편 공영 주차장(2시간 무료)
    8. 늦는 사람은 단톡이 아니라 문자로 알리기
    9. 사진은 공유 앨범에만 올리기
    10. 봄 소풍 장소 후보: 호수 공원, 식물원
    11. 새 회원 안내문은 다음 모임 전에 다시 씀
    12. 출석부는 종이 대신 표 문서로 옮김
    13. 다음 정리 담당: 돌아가며 맡음
    """
    static let confirmSend = "[보내기] 받는 곳: 동네 독서 모임\n보낼 글: 이번 주 토요일 열 시, 도서관 세미나실에서 만나요. 늦으면 먼저 시작할게요! 간식은 제가 챙겨 갈게요.\n보낼까요?"
    static let confirmOther = "[삭제] 다운로드 폴더의 임시 파일 12개 — 실행할까요?"

    struct Canvas {
        let ctx: CGContext, height: CGFloat
        /// 위에서부터 잰 rect 를 CG(아래 원점) 로.
        func cg(_ r: CGRect) -> CGRect { CGRect(x: r.minX, y: height - r.maxY, width: r.width, height: r.height) }
        func image(_ img: CGImage?, _ r: CGRect, shadow: Bool = false) {
            guard let img else { return }
            ctx.saveGState()
            if shadow { ctx.setShadow(offset: CGSize(width: 0, height: -6), blur: 22, color: CGColor(gray: 0, alpha: 0.35)) }
            ctx.draw(img, in: cg(r))
            ctx.restoreGState()
        }
        func text(_ s: String, at p: CGPoint, size: CGFloat, color: NSColor, weight: NSFont.Weight = .bold) {
            let line = CTLineCreateWithAttributedString(NSAttributedString(string: s, attributes: [.font: NSFont.systemFont(ofSize: size, weight: weight), .foregroundColor: color]))
            ctx.textPosition = CGPoint(x: p.x, y: height - p.y - size)
            CTLineDraw(line, ctx)
        }
    }

    static func render(to path: String, scale: CGFloat = 1) -> Bool {
        _ = NSApplication.shared
        let colW: CGFloat = 1260, pad: CGFloat = 40
        let W = colW * 2, H: CGFloat = 2080
        guard let ctx = CGContext(data: nil, width: Int(W * scale), height: Int(H * scale), bitsPerComponent: 8, bytesPerRow: 0,
                                  space: CGColorSpace(name: CGColorSpace.sRGB)!, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { return false }
        ctx.scaleBy(x: scale, y: scale)
        let c = Canvas(ctx: ctx, height: H)
        for (i, dark) in [false, true].enumerated() {
            let x0 = CGFloat(i) * colW
            backdrop(c, CGRect(x: x0, y: 0, width: colW, height: H), dark: dark)
            c.text(dark ? "어두운 화면" : "밝은 화면", at: CGPoint(x: x0 + pad, y: 24), size: 22, color: dark ? .white : .black)
            var y: CGFloat = 76
            // 이름표 1줄, 긴 줄
            y = block(c, [one], x: x0 + pad, y: y) + 28
            y = block(c, [long], x: x0 + pad, y: y) + 28
            // 이름표 3줄
            y = block(c, three, x: x0 + pad, y: y) + 36
            // 이름표 12줄(왼쪽) + 상태 띠 여섯(오른쪽)
            let y12 = y
            let bottom12 = block(c, twelve, x: x0 + pad, y: y12)
            var hy = y12
            let hx = x0 + pad + LabelCard.blockSize(twelve).width + 40
            for (t, k) in huds {
                let v = HUDView(text: t, kind: k, glass: false)
                let w = min(v.frame.width, x0 + colW - pad - hx)
                v.setFrameSize(NSSize(width: w, height: v.frame.height))
                c.image(v.snapshot(scale: scale * 2), CGRect(x: hx, y: hy, width: w, height: v.frame.height), shadow: true)
                hy += v.frame.height + 18
            }
            y = max(bottom12, hy) + 40
            // 결과 창 + 확인 창(보내기)
            let rs = ResultWindow.defaultSize
            let rv = ResultView(frame: NSRect(origin: .zero, size: rs)); rv.set(text: result, ok: true)
            c.image(rv.snapshot(scale: scale * 2), CGRect(x: x0 + pad, y: y, width: rs.width, height: rs.height), shadow: true)
            let cv = ConfirmView(text: confirmSend)
            let cx = x0 + pad + rs.width + 40
            c.image(cv.snapshot(scale: scale * 2), CGRect(x: cx, y: y, width: cv.frame.width, height: cv.frame.height), shadow: true)
            let cv2 = ConfirmView(text: confirmOther)
            let y2 = max(y + rs.height, y + cv.frame.height) + 40
            c.image(cv2.snapshot(scale: scale * 2), CGRect(x: cx, y: y2, width: cv2.frame.width, height: cv2.frame.height), shadow: true)
            let rf = ResultView(frame: NSRect(origin: .zero, size: NSSize(width: rs.width, height: Look.s(200))))
            rf.set(text: "실패: 메모 앱이 응답하지 않아 목록을 적지 못했어요. 메모 앱을 한 번 열어 둔 뒤 다시 시켜 주세요.", ok: false)
            c.image(rf.snapshot(scale: scale * 2), CGRect(x: x0 + pad, y: y2, width: rs.width, height: rf.frame.height), shadow: true)
        }
        guard let img = ctx.makeImage(), let dst = CGImageDestinationCreateWithURL(URL(fileURLWithPath: path) as CFURL, "public.png" as CFString, 1, nil) else { return false }
        CGImageDestinationAddImage(dst, img, nil)
        return CGImageDestinationFinalize(dst)
    }

    /// 이름표 덩어리를 (x, y 위에서) 놓고 아래 끝 y 를 돌려준다.
    static func block(_ c: Canvas, _ lines: [String], x: CGFloat, y: CGFloat) -> CGFloat {
        let sz = LabelCard.blockSize(lines)
        LabelCard.drawBlock(lines, in: c.ctx, topLeft: CGPoint(x: x, y: c.height - y))
        return y + sz.height
    }

    /// 바탕: 앱 창 흉내(줄 무늬) + 사진 같은 색 띠. 상자가 어떤 바탕 위에서도 읽히는지 보려고.
    static func backdrop(_ c: Canvas, _ r: CGRect, dark: Bool) {
        let ctx = c.ctx
        ctx.setFillColor(dark ? CGColor(srgbRed: 0.11, green: 0.12, blue: 0.14, alpha: 1) : CGColor(srgbRed: 0.91, green: 0.93, blue: 0.94, alpha: 1))
        ctx.fill(c.cg(r))
        let win = r.insetBy(dx: 20, dy: 60).offsetBy(dx: 0, dy: 20)
        ctx.setFillColor(dark ? CGColor(srgbRed: 0.17, green: 0.19, blue: 0.21, alpha: 1) : CGColor(gray: 1, alpha: 1))
        ctx.fill(c.cg(win))
        for i in 0..<Int(win.height / 34) {
            let w = win.width * (i % 4 == 3 ? 0.42 : 0.86)
            ctx.setFillColor(dark ? CGColor(srgbRed: 0.27, green: 0.30, blue: 0.33, alpha: 1) : CGColor(gray: 0.80, alpha: 1))
            ctx.fill(c.cg(CGRect(x: win.minX + 30, y: win.minY + 30 + CGFloat(i) * 34, width: w, height: 10)))
        }
        // 색 띠(사진 흉내): 밝은 노랑~하늘색
        let band = CGRect(x: r.maxX - 360, y: r.minY + 300, width: 320, height: 900)
        let cols = dark ? [CGColor(srgbRed: 0.25, green: 0.18, blue: 0.40, alpha: 1), CGColor(srgbRed: 0.05, green: 0.30, blue: 0.35, alpha: 1)]
                        : [CGColor(srgbRed: 1.0, green: 0.88, blue: 0.45, alpha: 1), CGColor(srgbRed: 0.55, green: 0.80, blue: 0.98, alpha: 1)]
        if let g = CGGradient(colorsSpace: CGColorSpace(name: CGColorSpace.sRGB), colors: cols as CFArray, locations: [0, 1]) {
            ctx.saveGState(); ctx.clip(to: c.cg(band))
            let b = c.cg(band)
            ctx.drawLinearGradient(g, start: CGPoint(x: b.minX, y: b.maxY), end: CGPoint(x: b.maxX, y: b.minY), options: [])
            ctx.restoreGState()
        }
    }

    /// 타이핑 칸 보드: 밝은·어두운 바탕에 빈 칸, 긴 글 네 줄, 일하는 중(이어서 지시). 예시 글은 지어낸 것이다.
    static func renderAsk(to path: String, scale: CGFloat = 2) -> Bool {
        _ = NSApplication.shared
        let colW: CGFloat = 820, H: CGFloat = 640, pad: CGFloat = 40
        let W = colW * 2
        guard let ctx = CGContext(data: nil, width: Int(W * scale), height: Int(H * scale), bitsPerComponent: 8, bytesPerRow: 0,
                                  space: CGColorSpace(name: CGColorSpace.sRGB)!, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { return false }
        ctx.scaleBy(x: scale, y: scale)
        let c = Canvas(ctx: ctx, height: H)
        let states: [(String, String, String, Bool)] = [
            ("빈 칸", "", "", false),
            ("긴 글(네 줄에서 멈추고 넘치면 칸 안에서 넘김)", long + " 그리고 모임 공지 글도 단톡에 올릴 수 있게 미리 써 두고, 지난달 회비 정리표도 열어서 빠진 사람이 있는지 봐 줘. 다 되면 결과를 한 줄로 알려 주고, 다음 달 모임 날짜 후보도 두세 개 골라 줘.", "", false),
            ("일하는 중(이어서 지시)", "아니, 메모 말고 노트 앱에 적어 줘", "메모 앱을 열고 장보기 목록을 적는 중", true),
        ]
        for (i, dark) in [false, true].enumerated() {
            let x0 = CGFloat(i) * colW
            backdrop(c, CGRect(x: x0, y: 0, width: colW, height: H), dark: dark)
            c.text(dark ? "어두운 화면" : "밝은 화면", at: CGPoint(x: x0 + pad, y: 20), size: 20, color: dark ? .white : .black)
            var y: CGFloat = 64
            for (name, text, status, working) in states {
                c.text(name, at: CGPoint(x: x0 + pad, y: y), size: 15, color: dark ? .white : .black, weight: .medium)
                y += 26
                let v = AskBarView(frame: NSRect(x: 0, y: 0, width: AskBarView.width, height: 80))
                v.appearance = NSAppearance(named: .darkAqua)
                v.set(text: text, status: status.isEmpty ? AskBarView.hint : status, working: working)
                c.image(v.snapshot(scale: scale), CGRect(x: x0 + pad, y: y, width: v.frame.width, height: v.frame.height), shadow: true)
                y += v.frame.height + 30
            }
        }
        guard let img = ctx.makeImage(), let dst = CGImageDestinationCreateWithURL(URL(fileURLWithPath: path) as CFURL, "public.png" as CFString, 1, nil) else { return false }
        CGImageDestinationAddImage(dst, img, nil)
        return CGImageDestinationFinalize(dst)
    }
}
