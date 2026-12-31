import Foundation

/// 브레인의 Unix 소켓에 붙는 한 줄 JSON 연결. 끊기면 다시 붙는다.
final class Connection {
    var onMessage: (([String: Any]) -> Void)?
    var onDisconnect: (() -> Void)?
    var onConnect: (() -> Void)?
    private(set) var connected = false
    private var fd: Int32 = -1
    private let writeQ = DispatchQueue(label: "osd.write")
    private let readQ = DispatchQueue(label: "osd.read")
    private var stopped = false
    let path: String
    /// hello 에 알리는 앱 기능. audio_partial: 말하는 도중 미리 받아쓰기(TASK_speechlive)
    /// name_check: click 의 expect_name 을 누르기 직전에 본다. browser_info: 브레인이 알리면 프레임에 browser 를 붙인다(TASK_namecheck)
    /// read_name: 브레인이 guard_names 를 붙인 왼쪽 누르기는 누르기 직전 그 자리 이름을 읽어 guard_words 에 걸리면 묻게 한다(TASK_namelessguard)
    var caps = ["front_title", "send_guard", "path", "talk_down", "box", "audio_partial", "name_check", "browser_info", "read_name"]

    init(path: String) { self.path = path }

    func start() { readQ.async { self.loop() } }
    func close() { stopped = true; if fd >= 0 { Darwin.shutdown(fd, SHUT_RDWR) } }

    private func connectOnce() -> Int32 {
        let s = socket(AF_UNIX, SOCK_STREAM, 0)
        guard s >= 0 else { return -1 }
        var addr = sockaddr_un()
        addr.sun_family = sa_family_t(AF_UNIX)
        let bytes = Array(path.utf8)
        guard bytes.count < MemoryLayout.size(ofValue: addr.sun_path) else { Darwin.close(s); return -1 }
        withUnsafeMutableBytes(of: &addr.sun_path) { p in
            for (i, b) in bytes.enumerated() { p[i] = b }
            p[bytes.count] = 0
        }
        let len = socklen_t(MemoryLayout<sockaddr_un>.size)
        let r = withUnsafePointer(to: &addr) { $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { Darwin.connect(s, $0, len) } }
        if r != 0 { Darwin.close(s); return -1 }
        var one: Int32 = 1
        setsockopt(s, SOL_SOCKET, SO_NOSIGPIPE, &one, socklen_t(MemoryLayout<Int32>.size))
        return s
    }

    private func loop() {
        var backoff = 0.2
        while !stopped {
            let s = connectOnce()
            if s < 0 { Thread.sleep(forTimeInterval: backoff); backoff = min(backoff * 2, 2.0); continue }
            backoff = 0.2
            writeQ.sync { fd = s; connected = true }
            log("소켓 연결: \(path)")
            send(["type": "hello", "role": "mac", "v": 1, "caps": caps])
            DispatchQueue.main.async { self.onConnect?() }
            var buf = Data()
            var chunk = [UInt8](repeating: 0, count: 65536)
            while !stopped {
                let n = Darwin.read(s, &chunk, chunk.count)
                if n <= 0 { break }
                buf.append(chunk, count: n)
                while let nl = buf.firstIndex(of: 0x0A) {
                    let line = buf.subdata(in: buf.startIndex..<nl)
                    buf.removeSubrange(buf.startIndex...nl)
                    if line.isEmpty { continue }
                    if let o = try? JSONSerialization.jsonObject(with: line) as? [String: Any] { onMessage?(o) }
                    else { log("잘못된 줄: \(String(data: line, encoding: .utf8) ?? "?")") }
                }
            }
            writeQ.sync { connected = false; fd = -1 }
            Darwin.close(s)
            onDisconnect?()   // 브레인이 끊기면 돌던 동작을 멈춘다(끌기 중이면 leftUp)
            log("소켓 끊김. 다시 붙는다")
        }
    }

    func send(_ o: [String: Any]) {
        guard let d = try? JSONSerialization.data(withJSONObject: o, options: [.withoutEscapingSlashes]) else { return }
        writeQ.async {
            guard self.fd >= 0 else { return }
            var out = d; out.append(0x0A)
            out.withUnsafeBytes { p in
                var off = 0
                while off < out.count {
                    let n = Darwin.write(self.fd, p.baseAddress! + off, out.count - off)
                    if n <= 0 { break }
                    off += n
                }
            }
        }
    }
}
