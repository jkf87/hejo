import AppKit

/// 앱을 이름(한글·영문·번들 이름)으로 찾는다. 찾기만 하고 열지 않는다.
enum AppFinder {
    struct Candidate { let url: URL; let bundleID: String; let names: [String] }

    static var searchDirs: [URL] {
        let home = FileManager.default.homeDirectoryForCurrentUser
        return ["/Applications", "/Applications/Utilities", "/System/Applications", "/System/Applications/Utilities"]
            .map { URL(fileURLWithPath: $0) } + [home.appendingPathComponent("Applications")]
    }

    /// 찾는 폴더 밖에 있지만 사용자가 여는 앱. CoreServices 전체는 넣지 않는다(사용자가 여는 앱이 아닌 것이 많다).
    static let extraApps = ["/System/Library/CoreServices/Finder.app"]
    /// 번들에 없는 흔한 음역 이름 → 번들 ID.
    static let aliases: [String: String] = ["파인더": "com.apple.finder", "사파리": "com.apple.Safari",
                                            "텍스트에디트": "com.apple.TextEdit", "앱스토어": "com.apple.AppStore",
                                            "메일": "com.apple.mail", "페이스타임": "com.apple.FaceTime",
                                            "퀵타임": "com.apple.QuickTimePlayerX", "포토부스": "com.apple.PhotoBooth"]

    /// 대소문자·공백을 무시하고, 한글 파일 이름(NFD)도 같게 견준다.
    static func norm(_ s: String) -> String {
        s.precomposedStringWithCanonicalMapping.lowercased().filter { !$0.isWhitespace }
    }

    /// 경로·`/`·빈 이름은 거절한다.
    static func validName(_ s: String) -> Bool {
        let t = s.trimmingCharacters(in: .whitespacesAndNewlines)
        return !t.isEmpty && !t.contains("/") && !t.contains(":") && !t.hasPrefix("~") && !t.hasPrefix(".") && t.count <= 80
    }

    /// 정확히 같은 것 → 앞부분이 같은 것 순. 앞부분만 같은 후보가 둘 이상이면 못 찾음.
    static func choose(_ name: String, in cands: [Candidate]) -> Candidate? {
        guard validName(name) else { return nil }
        let q = norm(name)
        guard !q.isEmpty else { return nil }
        if let bid = aliases.first(where: { norm($0.key) == q })?.value, let c = cands.first(where: { $0.bundleID == bid }) { return c }
        func uniq(_ xs: [Candidate]) -> [Candidate] {
            var seen = Set<String>(); return xs.filter { seen.insert($0.bundleID.isEmpty ? $0.url.path : $0.bundleID).inserted }
        }
        let exact = uniq(cands.filter { $0.names.contains { norm($0) == q } })
        if let e = exact.first { return e }
        let prefix = uniq(cands.filter { $0.names.contains { norm($0).hasPrefix(q) } })
        return prefix.count == 1 ? prefix[0] : nil
    }

    static func candidates() -> [Candidate] {
        let fm = FileManager.default
        var out: [Candidate] = []
        for d in searchDirs {
            guard let items = try? fm.contentsOfDirectory(at: d, includingPropertiesForKeys: nil) else { continue }
            for u in items where u.pathExtension == "app" {
                // 자체 시험은 시스템 기본 앱과 시험에 쓰는 두 앱만 조회한다.
                if CommandLine.arguments.contains("--selftest") && !u.path.hasPrefix("/System/") &&
                    !["/Applications/Safari.app", "/Applications/KakaoTalk.app"].contains(u.path) { continue }
                out.append(candidate(u))
            }
        }
        for p in extraApps where fm.fileExists(atPath: p) { out.append(candidate(URL(fileURLWithPath: p))) }
        return out
    }

    static func candidate(_ u: URL) -> Candidate {
        var names = [u.deletingPathExtension().lastPathComponent, FileManager.default.displayName(atPath: u.path)]
        var bid = ""
        if let b = Bundle(url: u) {
            bid = b.bundleIdentifier ?? ""
            let keys = ["CFBundleDisplayName", "CFBundleName"]
            for k in keys { if let v = b.infoDictionary?[k] as? String { names.append(v) } }
            // 지역화 이름: 사용자가 고른 언어들 + ko·en. InfoPlist.strings 와 InfoPlist.loctable 을 둘 다 본다.
            let langs = Array(Set(Locale.preferredLanguages.map { String($0.prefix(2)) } + ["ko", "en"]))
            let table = b.url(forResource: "InfoPlist", withExtension: "loctable").flatMap { NSDictionary(contentsOf: $0) as? [String: Any] }
            for l in langs {
                if let t = table?[l] as? [String: Any] { for k in keys { if let v = t[k] as? String { names.append(v) } } }
                for loc in [l] + b.localizations.filter({ $0.hasPrefix(l) }) {
                    if let su = b.url(forResource: "InfoPlist", withExtension: "strings", subdirectory: nil, localization: loc),
                       let s = NSDictionary(contentsOf: su) as? [String: Any] {
                        for k in keys { if let v = s[k] as? String { names.append(v) } }
                    }
                }
            }
        }
        var seen = Set<String>()
        return Candidate(url: u, bundleID: bid, names: names.filter { !$0.isEmpty && seen.insert($0).inserted })
    }

    static func find(_ name: String) -> Candidate? { choose(name, in: candidates()) }
}

/// finish 를 어디에 보일지 정한다.
enum FinishView {
    enum Kind: String { case short, long }

    static func errorText(_ e: String) -> String {
        let line = e.split(whereSeparator: \.isNewline).first.map(String.init) ?? ""
        switch line.lowercased() {
        case "": return "실패했어요."
        case "screen locked": return "화면이 잠겨서 멈췄어요."
        case "stopped": return "멈췄어요."
        case "app not found": return "앱을 찾지 못했어요."
        case "secure field": return "암호 칸이라 글자를 넣지 않았어요."
        case let s where s.contains("timeout") || s.contains("time limit"): return "시간이 다 되어 멈췄어요."
        default: return "실패: " + line
        }
    }

    /// 이름표에 드는 답: 12줄 이하, 줄마다 60자 이하(Skydive 08_b 12줄). 브레인 server.ink_fits 와 같다.
    static let labelLines = 12, labelLineChars = 60
    static func fitsLabel(_ a: String) -> Bool {
        let ls = a.components(separatedBy: "\n")
        return !a.isEmpty && ls.count <= labelLines && ls.allSatisfy { $0.count <= labelLineChars }
    }

    /// 성공: 이름표에 드는 답은 화면에 붙었으니 상태 띠에 첫 줄만, 넘치면 결과 창.
    /// 실패: 40자를 넘거나 줄바꿈이 있으면 결과 창. answer 가 비면 error 를 한국어 한 줄로.
    static func decide(ok: Bool, answer: String, error: String) -> (kind: Kind, text: String) {
        let a = answer.trimmingCharacters(in: .whitespacesAndNewlines)
        if a.isEmpty { return (.short, ok ? "끝났어요." : errorText(error)) }
        if ok {
            guard fitsLabel(a) else { return (.long, a) }
            let first = a.components(separatedBy: "\n")[0]
            return (.short, a.contains("\n") ? first + " …" : a)
        }
        if a.count > 40 || a.contains(where: \.isNewline) { return (.long, a) }
        return (.short, "실패: " + a)
    }
}

/// 굴리기 계산.
enum Scroll {
    static let stepPoints = 30.0
    /// 프레임 px 를 화면 포인트로 바꿔 한 번에 stepPoints 이하로 나눈다. 합은 전체 포인트와 같다.
    static func steps(px: Double, pointsPerPx: Double) -> [Int32] {
        let total = Int((min(max(px, 20), 2000) * pointsPerPx).rounded())
        guard total > 0 else { return [] }
        let n = Int((Double(total) / stepPoints).rounded(.up))
        return (0..<n).map { i in Int32(total * (i + 1) / n - total * i / n) }
    }
    /// up(지난 내용 보이기) = 양수. 합성 스크롤 이벤트에는 자연 스크롤 뒤집기가 걸리지 않는다.
    static func sign(_ dir: String) -> Int32? { dir == "up" ? 1 : dir == "down" ? -1 : nil }
}

extension FrameGeometry {
    /// 프레임 픽셀 하나가 화면 몇 포인트인지(세로 기준).
    var pointsPerPx: Double { bounds.height / Double(frameH) }
}
