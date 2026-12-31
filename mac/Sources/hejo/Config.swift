import Foundation

/// 앱이 넣은 이벤트에 붙이는 표식. eventSourceUserData 에 들어간다. "OPENSKYD" 8바이트.
let HEJO: Int64 = 0x4F50_454E_534B_5944

enum LaunchEnvironment {
    static let values = resolve(ProcessInfo.processInfo.environment)

    static func resolve(_ env: [String: String]) -> [String: String] {
        var result = env
        let prefix = "OPENSKYDIVE_"
        for (key, value) in env where key.hasPrefix(prefix) {
            let name = "HEJO_" + key.dropFirst(prefix.count)
            if env[name] == nil { result[name] = value }
        }
        return result
    }
}

enum Paths {
    /// 설정 폴더 이름. 시험 앱(번들 ID local.hejo.setuptest)은 다른 폴더를 써서 사용자 설정과 섞이지 않는다.
    /// HEJO_SUPPORT_DIR 이 있으면 그 폴더를 쓴다(깨끗한 설정 폴더 시험).
    static func supportName(bundleID: String?) -> String {
        bundleID == "local.hejo.setuptest" ? "hejo-setuptest" : "hejo"
    }
    static let support = prepareSupport(
        in: FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Application Support"),
        bundleID: Bundle.main.bundleIdentifier, override: LaunchEnvironment.values["HEJO_SUPPORT_DIR"])

    /// 옛 폴더에서는 올바른 설정 파일 하나만 읽는다. 시험판과 경로를 따로 준 실행은 제외한다.
    static func prepareSupport(in root: URL, bundleID: String?, override: String?) -> URL {
        let name = supportName(bundleID: bundleID)
        let u: URL
        if let d = override, !d.isEmpty {
            u = URL(fileURLWithPath: d, isDirectory: true)
        } else {
            u = root.appendingPathComponent(name, isDirectory: true)
        }
        let fm = FileManager.default
        try? fm.createDirectory(at: u, withIntermediateDirectories: true)
        let dest = u.appendingPathComponent("config.json")
        guard override == nil, name == "hejo", !fm.fileExists(atPath: dest.path) else { return u }
        let source = root.appendingPathComponent("openskydive/config.json")
        if let data = try? Data(contentsOf: source),
           (try? JSONSerialization.jsonObject(with: data)) is [String: Any] {
            try? data.write(to: dest, options: .withoutOverwriting)
        }
        return u
    }
    static var socket: String {
        LaunchEnvironment.values["HEJO_SOCK"] ?? Config.shared.socket ?? support.appendingPathComponent("agent.sock").path
    }
    static let audioDir: URL = {
        let u = support.appendingPathComponent("audio", isDirectory: true)
        try? FileManager.default.createDirectory(at: u, withIntermediateDirectories: true)
        return u
    }()
    static var config: URL { support.appendingPathComponent("config.json") }
}

/// 설정 파일: ~/Library/Application Support/hejo/config.json
struct Config: Codable {
    var talk_key: String = "right_command"   // 기본 오른쪽 Command. right_option | right_control | right_command | fn | f13..f19 | keycode:NN
    var stop_double_ms: Int = 500           // Esc 두 번 사이 최대 간격
    var key_interval_ms: Int = 35           // 키 사이 간격
    var frame_long_edge: Int = 1056
    var frame_poll_ms: Int = 1000           // 화면 바뀜 확인 주기
    var jpeg_quality: Double = 0.7
    var socket: String? = nil
    var ui_scale: Double = 1.0              // 모든 상자 글자 크기 배율(0.8~1.6)
    var show_in_recording: Bool = false     // 켜면 상자가 화면 녹화에 찍힌다(모델이 보는 화면에는 여전히 안 들어간다)
    var confirm_delete: Bool = true
    // 0.2.0 셋업·두 모드
    var mode: String? = nil                 // "chatgpt" | "local". nil = 아직 고르지 않음(새 설치)
    var setup_done: Bool = false            // 셋업을 끝까지 갔는지
    var setup_ui: Int = 0                  // 마지막으로 본 권한 안내 판
    var setup_step: String? = nil           // 다시 켜기 뒤 이어 갈 셋업 단계
    var local_where: String? = nil          // "this_mac" | "server"
    var local_server: String? = nil         // 다른 컴퓨터의 OpenAI 호환 서버 주소(…/v1)
    var local_model: String? = nil          // models.json 의 id
    var voice: String? = nil                // "murdic"(머딕 엔진·모델 같이 씀) | "own"(앱 폴더에 받은 모델) | "text_only"
    var brain_autostart: Bool? = nil        // nil = 앱 안에 브레인이 들어 있으면 켬

    static var shared: Config = load()

    static func load(from file: URL = Paths.config) -> Config {
        guard let d = try? Data(contentsOf: file) else {
            // 새 설치: 모드는 정하지 않는다(셋업에서 사용자가 고른다).
            let c = Config()
            if let out = try? JSONEncoder.pretty.encode(c) { try? out.write(to: file, options: .withoutOverwriting) }
            return c
        }
        return decode((try? JSONSerialization.jsonObject(with: d)) as? [String: Any] ?? [:])
    }

    /// 몇 키만 바꿔 쓴다. 파일에 있던 다른 키(모르는 키 포함)는 그대로 둔다.
    static func merged(_ original: [String: Any], _ changes: [String: Any?]) -> [String: Any] {
        var o = original
        for (k, v) in changes { if let v { o[k] = v } else { o.removeValue(forKey: k) } }
        return o
    }

    @discardableResult
    static func save(_ changes: [String: Any?]) -> Bool {
        let old = ((try? Data(contentsOf: Paths.config)).flatMap { try? JSONSerialization.jsonObject(with: $0) } as? [String: Any]) ?? [:]
        let o = merged(old, changes)
        guard let d = try? JSONSerialization.data(withJSONObject: o, options: [.prettyPrinted, .sortedKeys]),
              (try? d.write(to: Paths.config, options: .atomic)) != nil else { return false }
        shared = decode(o)
        return true
    }

    var settingsMessage: [String: Any] {
        ["type": "settings", "confirm_delete": confirm_delete]
    }

    /// 빠진 키는 기본값으로 채운다.
    static func decode(_ o: [String: Any]) -> Config {
        var c = Config()
        do {
            if let v = o["talk_key"] as? String { c.talk_key = v }
            if let v = o["stop_double_ms"] as? Int { c.stop_double_ms = v }
            if let v = o["key_interval_ms"] as? Int { c.key_interval_ms = v }
            if let v = o["frame_long_edge"] as? Int { c.frame_long_edge = v }
            if let v = o["frame_poll_ms"] as? Int { c.frame_poll_ms = v }
            if let v = o["jpeg_quality"] as? Double { c.jpeg_quality = v }
            if let v = o["socket"] as? String { c.socket = v }
            if let v = o["ui_scale"] as? Double { c.ui_scale = v }
            if let v = o["show_in_recording"] as? Bool { c.show_in_recording = v }
            // JSON 숫자 0도 as? Bool로 바뀔 수 있어 실제 불리언인지 먼저 본다.
            if let v = o["confirm_delete"] as? NSNumber, CFGetTypeID(v) == CFBooleanGetTypeID() {
                c.confirm_delete = v.boolValue
            }
            if let v = o["mode"] as? String, ["chatgpt", "local"].contains(v) { c.mode = v }
            if let v = o["setup_done"] as? Bool { c.setup_done = v }
            if let v = o["setup_ui"] as? Int { c.setup_ui = v }
            if let v = o["setup_step"] as? String { c.setup_step = v }
            if let v = o["local_where"] as? String { c.local_where = v }
            if let v = o["local_server"] as? String { c.local_server = v }
            if let v = o["local_model"] as? String { c.local_model = v }
            if let v = o["voice"] as? String { c.voice = v }
            if let v = o["brain_autostart"] as? Bool { c.brain_autostart = v }
            // 0.1.1 에서 이어지는 사람: 설정 파일은 있는데 mode 가 없다 → 지금까지처럼 ChatGPT, 셋업은 끝난 것으로 본다.
            if o["mode"] == nil && o["setup_done"] == nil && !o.isEmpty { c.mode = "chatgpt"; c.setup_done = true }
        }
        return c
    }

    /// talk_key 를 (키 코드, 기기별 수정키 마스크) 로 바꾼다. 마스크가 0 이면 keyDown/keyUp 으로 본다.
    var talkKey: (code: Int64, mask: UInt64) {
        switch talk_key {
        case "right_option": return (61, 0x40)      // NX_DEVICERALTKEYMASK
        case "right_control": return (62, 0x2000)   // NX_DEVICERCTLKEYMASK
        case "right_command": return (54, 0x10)     // NX_DEVICERCMDKEYMASK
        case "right_shift": return (60, 0x04)       // NX_DEVICERSHIFTKEYMASK
        case "fn": return (63, 0x800000)            // NSEvent.ModifierFlags.function
        default:
            if let k = Keys.code(talk_key) { return (Int64(k), 0) }
            if talk_key.hasPrefix("keycode:"), let n = Int64(talk_key.dropFirst(8)) { return (n, 0) }
            return (61, 0x40)
        }
    }
}

extension JSONEncoder {
    static let pretty: JSONEncoder = { let e = JSONEncoder(); e.outputFormatting = [.prettyPrinted, .sortedKeys]; return e }()
}

func now() -> Double { Date().timeIntervalSince1970 }

func log(_ s: String) {
    let line = String(format: "%.3f ", now()) + s + "\n"
    FileHandle.standardError.write(line.data(using: .utf8)!)
    // 시험 인스턴스(DRYRUN)는 떠 있는 앱의 기록과 섞이지 않게 따로 쓴다.
    let url = Paths.support.appendingPathComponent(LaunchEnvironment.values["HEJO_DRYRUN"] == "1" ? "app_test.log" : "app.log")
    if let h = try? FileHandle(forWritingTo: url) { h.seekToEndOfFile(); h.write(line.data(using: .utf8)!); try? h.close() }
    else { try? line.data(using: .utf8)!.write(to: url) }
}
