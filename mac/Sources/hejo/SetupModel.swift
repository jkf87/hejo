import AppKit
import ApplicationServices
import CoreGraphics
import CryptoKit

// MARK: 권한

/// 셋업이 한 번에 하나씩 보여 주는 권한. 앱은 스위치를 대신 켜거나 권한 창을 누르지 않는다.
struct SetupPerm {
    enum ID: String, CaseIterable { case screen, accessibility, input, mic }
    let id: ID
    let name: String
    let why: String
    let pane: String          // 시스템 설정 쪽 주소
    let draggable: Bool       // 앱 아이콘을 목록으로 끌어다 놓는 권한
    let needsRelaunch: Bool   // 켜도 다시 켜야 보이는 권한
    let check: () -> Bool

    static let all: [SetupPerm] = [
        .init(id: .screen, name: "화면 기록", why: "화면에서 단추를 찾습니다.",
              pane: "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture",
              draggable: true, needsRelaunch: true, check: { CGPreflightScreenCaptureAccess() }),
        .init(id: .accessibility, name: "손쉬운 사용", why: "단추를 누르고 글자를 입력합니다.",
              pane: "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility",
              draggable: true, needsRelaunch: false, check: { AXIsProcessTrusted() }),
        .init(id: .input, name: "입력 감시", why: "말하기 키와 멈춤 키를 감지합니다.",
              pane: "x-apple.systempreferences:com.apple.preference.security?Privacy_ListenEvent",
              draggable: true, needsRelaunch: true, check: { CGPreflightListenEventAccess() }),
        .init(id: .mic, name: "마이크", why: "말하기 키를 누르는 동안만 녹음합니다.",
              pane: "x-apple.systempreferences:com.apple.preference.security?Privacy_Microphone",
              draggable: false, needsRelaunch: false, check: { Recorder.micAllowed }),
    ]
    static let required = Set(all.filter(\.draggable).map(\.id))
    static var granted: Set<ID> { Set(all.filter { $0.check() }.map(\.id)) }

    static func current(granted: Set<ID>, skipMic: Bool) -> ID? {
        all.first { !granted.contains($0.id) && !($0.id == .mic && skipMic) }?.id
    }

    static func get(_ id: ID) -> SetupPerm { all.first { $0.id == id }! }
}

// MARK: 셋업 단계

enum SetupStep: String, CaseIterable {
    case move, perms, mode, model, voice, tryit, done
    static let uiVersion = 2

    /// 설치 위치가 먼저다. 마이크는 처음 시작을 막지 않는다.
    static func start(config: Config, needsMove: Bool, granted: Set<SetupPerm.ID>) -> SetupStep {
        if needsMove { return .move }
        if config.setup_ui < uiVersion || !SetupPerm.required.isSubset(of: granted) { return .perms }
        if !config.setup_done && config.setup_step == perms.rawValue { return .perms }
        return afterPermissions(config: config)
    }

    static func afterPermissions(config: Config) -> SetupStep {
        if config.setup_done { return .done }
        guard config.mode != nil else { return .mode }
        // 설정 도중 권한을 끈 경우에도 원래 하던 단계는 기억한다.
        if let saved = config.setup_step.flatMap(SetupStep.init(rawValue:)),
           [.mode, .model, .voice, .tryit].contains(saved) { return saved }
        return .mode
    }

    /// 창을 보여 준 시점에 기록한다. 옛 파일의 암묵적인 모드·완료 값도 보존한다.
    static func seenPermissions(_ config: Config) -> [String: Any?] {
        var changes: [String: Any?] = [:]
        if config.setup_ui < uiVersion {
            changes["setup_ui"] = uiVersion
            changes["setup_done"] = config.setup_done
            if let mode = config.mode { changes["mode"] = mode }
        }
        if !config.setup_done && config.mode == nil && config.setup_step != perms.rawValue {
            changes["setup_step"] = perms.rawValue
        }
        return changes
    }

    var next: SetupStep {
        switch self {
        case .move: return .perms
        case .perms: return .mode
        case .mode: return .model
        case .model: return .voice
        case .voice: return .tryit
        case .tryit, .done: return .done
        }
    }
}

/// 앱이 놓인 자리. DMG 안·내려받기 폴더·격리 복사(translocation)면 먼저 Applications 로 옮기라고 한다.
enum AppPlace {
    static func needsMove(_ path: String, home: String = NSHomeDirectory()) -> Bool {
        if path.contains("/AppTranslocation/") { return true }
        if path.hasPrefix("/Volumes/") { return true }
        if path.hasPrefix(home + "/Downloads/") || path.hasPrefix(home + "/Desktop/") { return true }
        return false
    }
    static var current: String { Bundle.main.bundlePath }
    /// 저장소에서 빌드한 개발용 앱은 옮기라고 하지 않는다(브레인도 앱이 켜지 않는다).
    static var isBundledRelease: Bool { Brain.bundledPython != nil }
}

// MARK: 중복 실행

/// 말하기 키를 두 번 처리하지 않도록 앞서 켠 앱을 찾는다. 다른 앱을 종료하지 않는다.
enum OtherInstance {
    static let bundleIDs: Set<String> = ["local.hejo.mac", "local.hejo.setuptest"]
    static let legacyIDs: Set<String> = ["local.openskydive.mac", "local.openskydive.setuptest"]
    struct Proc {
        let pid: pid_t; let bundleID: String?; let exe: String?; let name: String
        var legacy: Bool { legacyIDs.contains(bundleID ?? "") || exe == "openskydive" }
    }
    /// 순수 함수(시험용). 자기 자신은 뺀다.
    static func others(_ procs: [Proc], selfPID: pid_t) -> [Proc] {
        procs.filter { $0.pid != selfPID && ($0.legacy || bundleIDs.contains($0.bundleID ?? "") || $0.exe == "hejo") }
    }
    static func running() -> [Proc] {
        let ps = NSWorkspace.shared.runningApplications.map {
            Proc(pid: $0.processIdentifier, bundleID: $0.bundleIdentifier, exe: $0.executableURL?.lastPathComponent,
                 name: $0.localizedName ?? $0.executableURL?.lastPathComponent ?? SetupLook.appName)
        }
        return others(ps, selfPID: getpid())
    }
}

// MARK: 이 맥

enum Machine {
    static var ramGB: Double { Double(ProcessInfo.processInfo.physicalMemory) / 1_073_741_824 }
    static var freeDiskGB: Double {
        let v = try? URL(fileURLWithPath: NSHomeDirectory()).resourceValues(forKeys: [.volumeAvailableCapacityForImportantUsageKey])
        return Double(v?.volumeAvailableCapacityForImportantUsage ?? 0) / 1_000_000_000
    }
    static var isAppleSilicon: Bool {
        var v: Int32 = 0; var n = MemoryLayout<Int32>.size
        return sysctlbyname("hw.optional.arm64", &v, &n, nil, 0) == 0 && v == 1
    }
}

// MARK: 모델 목록 (models.json)

struct ModelFile: Codable { let path: String; let size: Int64; let sha256: String?; let url: String }
struct LocalModel: Codable {
    let id: String; let name: String; let status: String; let measured: Bool
    let about: String; let source: String; let license: String; let min_ram_gb: Double
    let files: [ModelFile]
}
struct VoiceModel: Codable {
    let id: String; let name: String; let repo: String; let revision: String
    let source: String; let license: String; let folder: String; let marker: String
    let files: [ModelFile]
    var totalBytes: Int64 { files.reduce(0) { $0 + $1.size } }
}
struct ModelCatalog: Codable {
    let version: Int
    let local_models: [LocalModel]
    let voice_models: [VoiceModel]

    static func load(_ data: Data) -> ModelCatalog? { try? JSONDecoder().decode(ModelCatalog.self, from: data) }
    static let shared: ModelCatalog? = {
        var cands = [Bundle.main.url(forResource: "models", withExtension: "json")]
        if let e = LaunchEnvironment.values["HEJO_MODELS_JSON"] { cands.insert(URL(fileURLWithPath: e), at: 0) }
        // 저장소에서 빌드한 실행 파일: 위로 올라가며 mac/Resources/models.json 을 찾는다.
        var dir = URL(fileURLWithPath: CommandLine.arguments[0]).resolvingSymlinksInPath().deletingLastPathComponent()
        for _ in 0..<6 { cands.append(dir.appendingPathComponent("Resources/models.json")); dir.deleteLastPathComponent() }
        for u in cands.compactMap({ $0 }) { if let d = try? Data(contentsOf: u), let c = load(d) { return c } }
        return nil
    }()
    var voice: VoiceModel? { voice_models.first }
}

/// 크기를 사람이 읽는 글로. 1000 단위(디스크와 같게).
func sizeText(_ b: Int64) -> String {
    let g = Double(b) / 1e9
    return g >= 1 ? String(format: "%.2f GB", g) : String(format: "%.0f MB", Double(b) / 1e6)
}

// MARK: 받아쓰기 자리

enum VoicePlace {
    static var murdicDir: URL { FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Application Support/murdic") }
    static var murdicSock: URL { murdicDir.appendingPathComponent("engine.sock") }
    /// 우리 앱이 받는 받아쓰기 폴더(dictate --config-dir). 머딕 폴더에는 쓰지 않는다.
    static var ownDir: URL { Paths.support.appendingPathComponent("voice", isDirectory: true) }

    /// 완성된 모델 폴더인지(표식 파일의 revision 이 맞는지).
    static func complete(_ dir: URL, _ m: VoiceModel) -> Bool {
        let mk = dir.appendingPathComponent("models/\(m.folder)/\(m.marker)")
        return (try? String(contentsOf: mk, encoding: .utf8))?.trimmingCharacters(in: .whitespacesAndNewlines) == m.revision
    }
    enum Found: String { case murdicEngine, murdicModel, own, none }
    static func find(_ m: VoiceModel?) -> Found {
        if FileManager.default.fileExists(atPath: murdicSock.path) { return .murdicEngine }
        guard let m else { return .none }
        if complete(murdicDir, m) { return .murdicModel }
        if complete(ownDir, m) { return .own }
        return .none
    }
}

// MARK: Codex (ChatGPT 모드)

/// Codex 가 있는지, 로그인됐는지만 본다. 비밀번호·토큰은 묻지도 읽지도 않는다(`codex login status` 의 끝값만 본다).
enum CodexCheck {
    static func candidates(home: String = NSHomeDirectory(), env: [String: String] = LaunchEnvironment.values) -> [String] {
        var c: [String] = []
        if let e = env["HEJO_CODEX"], !e.isEmpty { c.append(e) }
        c += ["/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex",
              "/Applications/Codex.app/Contents/Resources/codex",
              home + "/.local/bin/codex", "/opt/homebrew/bin/codex", "/usr/local/bin/codex", home + "/.npm-global/bin/codex"]
        return c
    }
    static func find() -> String? { candidates().first { FileManager.default.isExecutableFile(atPath: $0) } }

    enum State: Equatable { case missing, loggedOut, loggedIn, unknown(String) }

    /// 시간 제한 10초. 메인 스레드에서 부르지 않는다.
    static func status(_ bin: String) -> State {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: bin)
        p.arguments = ["login", "status"]
        p.standardInput = FileHandle.nullDevice
        let out = Pipe(); p.standardOutput = out; p.standardError = out
        do { try p.run() } catch { return .unknown("실행 못 함") }
        let deadline = Date().addingTimeInterval(10)
        while p.isRunning && Date() < deadline { Thread.sleep(forTimeInterval: 0.1) }
        if p.isRunning { p.terminate(); return .unknown("답이 늦음") }
        let txt = String(data: out.fileHandleForReading.readDataToEndOfFile(), encoding: .utf8) ?? ""
        return parse(code: p.terminationStatus, output: txt)
    }
    /// 끝값과 첫 줄의 「Logged in」 여부만 본다. 출력을 기록하지 않는다.
    static func parse(code: Int32, output: String) -> State {
        let low = output.lowercased()
        if code == 0 && low.contains("logged in") && !low.contains("not logged in") { return .loggedIn }
        if low.contains("not logged in") || code != 0 { return .loggedOut }
        return .unknown("알 수 없는 답")
    }

    /// 브라우저 로그인을 연다. 로그인은 사용자가 브라우저에서 직접 한다.
    static func startLogin(_ bin: String) -> Process? {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: bin)
        p.arguments = ["login"]
        p.standardInput = FileHandle.nullDevice
        p.standardOutput = FileHandle.nullDevice; p.standardError = FileHandle.nullDevice
        return (try? p.run()) != nil ? p : nil
    }
}

// MARK: 내려받기 (이어받기 · sha256 · 취소)

/// 파일 여러 개를 차례로 받는다. 받는 중에는 `<파일>.part` 에 쓰고, 끝나면 sha256 을 맞춰 본 뒤 이름을 바꾼다.
/// 멈췄다 다시 받으면 .part 의 길이부터 Range 로 이어 받는다.
final class Downloader: NSObject, URLSessionDataDelegate {
    let files: [ModelFile]
    let dest: URL
    var onProgress: ((Int64, Int64) -> Void)?      // 받은 바이트, 전체
    var onDone: ((Error?) -> Void)?
    private(set) var cancelled = false
    private var session: URLSession!
    private var index = 0
    private var handle: FileHandle?
    private var doneBefore: Int64 = 0
    private var current: Int64 = 0
    private var task: URLSessionDataTask?

    struct Failure: LocalizedError { let errorDescription: String? }

    init(files: [ModelFile], dest: URL) {
        self.files = files; self.dest = dest
        super.init()
        session = URLSession(configuration: .default, delegate: self, delegateQueue: nil)
    }
    var total: Int64 { files.reduce(0) { $0 + $1.size } }

    func start() {
        try? FileManager.default.createDirectory(at: dest, withIntermediateDirectories: true)
        index = 0; doneBefore = 0
        next()
    }
    func cancel() { cancelled = true; task?.cancel(); try? handle?.close(); handle = nil }

    private func finalURL(_ f: ModelFile) -> URL { dest.appendingPathComponent(f.path) }
    private func partURL(_ f: ModelFile) -> URL { dest.appendingPathComponent(f.path + ".part") }

    private func next() {
        if cancelled { return }
        while index < files.count {
            let f = files[index]
            if let a = try? FileManager.default.attributesOfItem(atPath: finalURL(f).path), (a[.size] as? Int64) == f.size,
               Downloader.verify(finalURL(f), f.sha256) {
                doneBefore += f.size; index += 1; continue
            }
            break
        }
        guard index < files.count else { onProgress?(total, total); onDone?(nil); return }
        let f = files[index]
        let part = partURL(f)
        try? FileManager.default.createDirectory(at: part.deletingLastPathComponent(), withIntermediateDirectories: true)
        if !FileManager.default.fileExists(atPath: part.path) { FileManager.default.createFile(atPath: part.path, contents: nil) }
        let have = (try? FileManager.default.attributesOfItem(atPath: part.path)[.size] as? Int64) ?? 0
        guard let u = URL(string: f.url) else { onDone?(Failure(errorDescription: "주소가 잘못됨")); return }
        var req = URLRequest(url: u)
        if have > 0 && have < f.size { req.setValue("bytes=\(have)-", forHTTPHeaderField: "Range") }
        handle = try? FileHandle(forWritingTo: part)
        current = have < f.size ? have : 0
        if have >= f.size { try? handle?.truncate(atOffset: 0); current = 0 }
        task = session.dataTask(with: req)
        task?.resume()
    }

    func urlSession(_ s: URLSession, dataTask: URLSessionDataTask, didReceive response: URLResponse,
                    completionHandler: @escaping (URLSession.ResponseDisposition) -> Void) {
        let code = (response as? HTTPURLResponse)?.statusCode ?? 0
        if code == 200 { try? handle?.truncate(atOffset: 0); current = 0 }   // 서버가 Range 를 무시하면 처음부터
        else if code == 206 { try? handle?.seekToEnd() }
        else { completionHandler(.cancel); onDone?(Failure(errorDescription: "서버 답 \(code)")); return }
        completionHandler(.allow)
    }
    func urlSession(_ s: URLSession, dataTask: URLSessionDataTask, didReceive data: Data) {
        handle?.write(data); current += Int64(data.count)
        onProgress?(doneBefore + current, total)
    }
    func urlSession(_ s: URLSession, task: URLSessionTask, didCompleteWithError error: Error?) {
        try? handle?.close(); handle = nil
        if cancelled { onDone?(Failure(errorDescription: "취소함")); return }
        if let error { onDone?(error); return }
        let f = files[index]
        let part = partURL(f)
        let size = (try? FileManager.default.attributesOfItem(atPath: part.path)[.size] as? Int64) ?? -1
        guard size == f.size, Downloader.verify(part, f.sha256) else {
            try? FileManager.default.removeItem(at: part)
            onDone?(Failure(errorDescription: "\(f.path): 크기나 sha256 이 맞지 않아 지웠습니다. 다시 받기를 누르세요.")); return
        }
        try? FileManager.default.removeItem(at: finalURL(f))
        try? FileManager.default.moveItem(at: part, to: finalURL(f))
        doneBefore += f.size; index += 1
        next()
    }

    /// sha256 이 없으면(목록에 안 적힘) 크기만 본 것으로 친다.
    static func verify(_ u: URL, _ want: String?) -> Bool {
        guard let want else { return true }
        return sha256(u) == want.lowercased()
    }
    static func sha256(_ u: URL) -> String? {
        guard let h = try? FileHandle(forReadingFrom: u) else { return nil }
        defer { try? h.close() }
        var hasher = SHA256()
        while let d = try? h.read(upToCount: 8 << 20), !d.isEmpty { hasher.update(data: d) }
        return hasher.finalize().map { String(format: "%02x", $0) }.joined()
    }
}

// MARK: 브레인 켜고 끄기

/// 앱 안에 든 브레인(Contents/Resources/python + brain)을 앱과 같이 켜고 끈다.
/// 저장소에서 빌드한 개발용 앱은 브레인을 켜지 않는다(지금처럼 `hejo.command` 로 따로 켠다).
final class Brain {
    private(set) var proc: Process?
    private(set) var startedMode: String?
    var onExit: ((Int32) -> Void)?

    static var resources: URL? { Bundle.main.resourceURL }
    static var bundledPython: URL? {
        guard let r = resources else { return nil }
        let p = r.appendingPathComponent("python/bin/python3")
        return FileManager.default.isExecutableFile(atPath: p.path) && FileManager.default.fileExists(atPath: r.appendingPathComponent("brain/hejo/cli.py").path) ? p : nil
    }

    /// 켤 명령과 환경. 순수 함수(시험용): 로컬 모드에서는 Codex 경로를 넣지 않고 HEJO_MODE=local 을 준다.
    static func plan(config: Config, resources: URL, python: URL, socket: String, codex: String?, voice: VoicePlace.Found)
        -> (args: [String], env: [String: String]) {
        let local = config.mode == "local"
        var env: [String: String] = [
            "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
            "HOME": NSHomeDirectory(),
            "LANG": "en_US.UTF-8",
            "PYTHONNOUSERSITE": "1", "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONPATH": resources.appendingPathComponent("brain").path,
            "HEJO_SOCK": socket,
            "HEJO_MODE": local ? "local" : "chatgpt",
            "OSD_VOICE_DIR": resources.appendingPathComponent("voice").path,
            "OSD_MURDIC_DIR": resources.path,                 // dictate 꾸러미가 Resources/dictate 에 있다
            "OSD_MURDIC_PYTHON": python.path,
            "HF_HUB_OFFLINE": "1",                            // 받아쓰기 엔진이 모델 허브에 묻지 않게(모델은 셋업에서 받음)
        ]
        if voice == .own { env["OSD_MURDIC_CONFIG"] = VoicePlace.ownDir.path }
        var args = [python.path, "-s", "-m", "hejo.cli", "serve"]
        if local {
            args += ["--backend", "openai"]
            if config.local_where == "server", let s = config.local_server, !s.isEmpty {
                env["HEJO_BASE_URL"] = s
                env["HEJO_ALLOW_REMOTE"] = "1"   // 사용자가 셋업에서 직접 넣은 주소만
            }
        } else {
            args += ["--backend", "app-server"]
            if let codex { env["HEJO_CODEX"] = codex }
        }
        if config.voice == "text_only" || voice == .none { args.append("--no-voice") }
        return (args, env)
    }

    var running: Bool { proc?.isRunning ?? false }

    /// 그 Unix 소켓에 듣는 프로세스가 있는지(연결만 해 보고 바로 닫는다).
    static func someoneListening(_ path: String) -> Bool {
        guard FileManager.default.fileExists(atPath: path) else { return false }
        let fd = socket(AF_UNIX, SOCK_STREAM, 0); guard fd >= 0 else { return false }
        defer { close(fd) }
        var addr = sockaddr_un(); addr.sun_family = sa_family_t(AF_UNIX)
        let bytes = Array(path.utf8.prefix(103))
        withUnsafeMutableBytes(of: &addr.sun_path) { raw in for (i, b) in bytes.enumerated() { raw[i] = b }; raw[bytes.count] = 0 }
        let r = withUnsafePointer(to: &addr) { $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { connect(fd, $0, socklen_t(MemoryLayout<sockaddr_un>.size)) } }
        return r == 0
    }

    func start(config: Config) {
        guard let py = Brain.bundledPython, let res = Brain.resources, config.mode != nil else { return }
        if config.brain_autostart == false { log("브레인 자동 켜기 꺼짐"); return }
        stop()
        if Brain.someoneListening(Paths.socket) { log("소켓에 이미 브레인이 있어 켜지 않음(저장소에서 따로 켠 브레인)"); return }
        let codex = config.mode == "chatgpt" ? CodexCheck.find() : nil
        let pl = Brain.plan(config: config, resources: res, python: py, socket: Paths.socket, codex: codex,
                            voice: VoicePlace.find(ModelCatalog.shared?.voice))
        let p = Process()
        p.executableURL = URL(fileURLWithPath: pl.args[0])
        p.arguments = Array(pl.args.dropFirst())
        p.environment = pl.env
        p.currentDirectoryURL = res
        p.standardInput = FileHandle.nullDevice
        let logURL = Paths.support.appendingPathComponent("brain.log")
        if !FileManager.default.fileExists(atPath: logURL.path) { FileManager.default.createFile(atPath: logURL.path, contents: nil) }
        if let h = try? FileHandle(forWritingTo: logURL) { h.seekToEndOfFile(); p.standardOutput = h; p.standardError = h }
        p.terminationHandler = { [weak self] pr in
            log("브레인 끝남 \(pr.terminationStatus)")
            DispatchQueue.main.async { self?.onExit?(pr.terminationStatus) }
        }
        do { try p.run(); proc = p; startedMode = config.mode; log("브레인 켬 mode=\(config.mode ?? "-") pid=\(p.processIdentifier)") }
        catch { log("브레인을 켜지 못함: \(error)") }
    }

    /// SIGTERM → 2.5초 안에 안 끝나면 SIGKILL. 브레인은 2초 안에 자식(음성·codex)을 정리하고 끝난다.
    func stop() {
        guard let p = proc else { return }
        proc = nil
        p.terminationHandler = nil
        if p.isRunning {
            p.terminate()
            let deadline = Date().addingTimeInterval(2.5)
            while p.isRunning && Date() < deadline { Thread.sleep(forTimeInterval: 0.05) }
            if p.isRunning { kill(p.processIdentifier, SIGKILL) }
        }
        log("브레인 끔")
    }
}

// MARK: 다시 켜기

enum Relaunch {
    /// 지금 단계를 적어 두고 앱을 다시 연다. 새 앱은 그 단계에서 이어 간다.
    static func now(step: SetupStep) {
        Config.save(["setup_step": step.rawValue])
        let path = Bundle.main.bundlePath
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/bin/sh")
        p.arguments = ["-c", "sleep 1; /usr/bin/open -n \"$0\"", path]
        try? p.run()
        NSApp.terminate(nil)
    }
}

// MARK: 시스템 설정 창 자리

/// 시스템 설정 창의 자리를 CGWindowList 로 찾는다. 창 제목은 읽지 않는다(화면 기록 권한 없이 되는 값만 쓴다: 주인 PID·창 자리·층).
enum SettingsWindow {
    static let bundleIDs = ["com.apple.systempreferences", "com.apple.Settings"]
    /// 다른 Space의 일반 창도 후보로 둔다. 현재 화면의 창이 우선이다.
    static func frame() -> CGRect? {
        guard let app = NSWorkspace.shared.runningApplications.first(where: { bundleIDs.contains($0.bundleIdentifier ?? "") }),
              !app.isHidden,
              let list = CGWindowListCopyWindowInfo([.optionAll, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]] else { return nil }
        return pick(list, pid: app.processIdentifier)
    }
    static func pick(_ list: [[String: Any]], pid: pid_t) -> CGRect? {
        var best: CGRect?
        var onScreen = false
        for w in list {
            guard (w[kCGWindowOwnerPID as String] as? NSNumber)?.int32Value == pid,
                  (w[kCGWindowLayer as String] as? NSNumber)?.intValue == 0,
                  let b = w[kCGWindowBounds as String] as? [String: Any],
                  let r = CGRect(dictionaryRepresentation: b as CFDictionary), r.width > 200, r.height > 200 else { continue }
            let visible = w[kCGWindowIsOnscreen as String] as? Bool ?? false
            if let best, visible == onScreen && r.width * r.height <= best.width * best.height { continue }
            if onScreen && !visible { continue }
            best = r
            onScreen = visible
        }
        return best
    }

    enum Arrow { case up, left, right }
    struct Placement: Equatable {
        let frame: CGRect
        let arrow: Arrow
        let setup: CGRect?   // nil이면 셋업 창을 뒤로 보낸다.
    }

    /// settings만 주 화면 위쪽 원점(CG). 나머지는 NSScreen.visibleFrame과 같은 아래쪽 원점이다.
    static func place(settings cg: CGRect, setup: CGRect, screens: [CGRect], primaryHeight: CGFloat) -> Placement {
        let win = CGRect(x: cg.minX, y: primaryHeight - cg.maxY, width: cg.width, height: cg.height)
        func overlap(_ screen: CGRect) -> CGFloat {
            let r = screen.intersection(win)
            return r.isNull ? 0 : r.width * r.height
        }
        let screen = screens.max { overlap($0) < overlap($1) } ?? win
        let safe = screen.insetBy(dx: 6, dy: 6)
        let sidebar = min(215, win.width * 0.4)
        let h = DragHelper.height
        let gap: CGFloat = 8
        let frame: CGRect, arrow: Arrow
        if win.minY - gap - h >= safe.minY {
            let w = min(safe.width, min(500, max(350, win.width - sidebar - 24)))
            let x = min(max(safe.minX, win.midX + sidebar / 2 - w / 2), safe.maxX - w)
            frame = CGRect(x: x, y: min(win.minY - gap - h, safe.maxY - h), width: w, height: h)
            arrow = .up
        } else {
            // 옆이 좁으면 작은 판을 쓴다. 전체 화면에서는 왼쪽 탐색 영역에만 겹친다.
            let right = safe.maxX - win.maxX - gap, left = win.minX - gap - safe.minX
            let w: CGFloat = max(right, left) >= 350 ? 350 : 164
            let x: CGFloat
            if right >= w {
                x = win.maxX + gap
                arrow = .left
            } else {
                x = left >= w ? win.minX - gap - w : win.minX + (sidebar - w) / 2
                arrow = .right
            }
            // 세로로 긴 설정 창 옆에서는 셋업을 위에 쌓을 수 있게 아래쪽에 붙인다.
            let y = max(safe.minY, win.minY) + 20
            frame = CGRect(x: min(max(safe.minX, x), safe.maxX - w),
                           y: min(y, safe.maxY - h), width: w, height: h)
        }
        let free = freeFrame(setup, avoiding: [win, frame], screens: screens)
        return Placement(frame: frame, arrow: arrow, setup: free)
    }

    /// 지금 자리가 안전하면 그대로 둔다. 겹치면 두 창의 가장자리와 화면 끝에서 가장 가까운 빈자리를 찾는다.
    private static func freeFrame(_ setup: CGRect, avoiding windows: [CGRect], screens: [CGRect]) -> CGRect? {
        let obstacles = windows.map { $0.insetBy(dx: -8, dy: -8) }
        func free(_ r: CGRect) -> Bool { !obstacles.contains { $0.intersects(r) } }
        if screens.contains(where: { $0.contains(setup) }) && free(setup) { return setup }
        var best: CGRect?
        var distance = CGFloat.infinity
        for screen in screens where screen.width >= setup.width && screen.height >= setup.height {
            var xs = [setup.minX, screen.minX, screen.maxX - setup.width]
            var ys = [setup.minY, screen.minY, screen.maxY - setup.height]
            for r in obstacles {
                xs += [r.minX - setup.width, r.maxX]
                ys += [r.minY - setup.height, r.maxY]
            }
            for x in xs {
                for y in ys {
                    let r = CGRect(origin: CGPoint(x: x, y: y), size: setup.size)
                    guard screen.contains(r), free(r) else { continue }
                    let d = hypot(x - setup.minX, y - setup.minY)
                    if d < distance { best = r; distance = d }
                }
            }
        }
        return best
    }
}
