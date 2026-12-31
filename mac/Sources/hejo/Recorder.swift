import AVFoundation

/// 말하기 키를 누르는 동안 녹음해 16kHz 모노 16비트 WAV 로 저장한다.
final class Recorder {
    private let engine = AVAudioEngine()
    private var converter: AVAudioConverter?
    private var samples: [Int16] = []
    private let lock = NSLock()
    private(set) var recording = false
    /// 이번 누름의 쉼 찾기(audio_partial). 녹음 스레드에서 잠금 안에서 부른다.
    var live: LiveSpeech?
    private var t0 = 0.0
    static let target = AVAudioFormat(commonFormat: .pcmFormatInt16, sampleRate: 16000, channels: 1, interleaved: true)!

    static var micAllowed: Bool { AVCaptureDevice.authorizationStatus(for: .audio) == .authorized }

    func start() -> Bool {
        guard !recording else { return true }
        // 마이크 권한 창은 앱이 먼저 띄우지 않는다. 메뉴의 「권한 요청」에서만 묻는다.
        guard Self.micAllowed else { log("마이크 권한 없음"); return false }
        let input = engine.inputNode
        let fmt = input.outputFormat(forBus: 0)
        guard fmt.sampleRate > 0, let conv = AVAudioConverter(from: fmt, to: Self.target) else { return false }
        converter = conv
        lock.lock(); samples.removeAll(keepingCapacity: true); lock.unlock()
        input.installTap(onBus: 0, bufferSize: 2048, format: fmt) { [weak self] buf, _ in self?.convert(buf) }
        do { try engine.start() } catch { input.removeTap(onBus: 0); log("녹음 시작 실패: \(error)"); return false }
        recording = true; t0 = now()
        return true
    }

    private func convert(_ buf: AVAudioPCMBuffer) {
        guard let conv = converter else { return }
        let cap = AVAudioFrameCount(Double(buf.frameLength) * 16000 / buf.format.sampleRate) + 32
        guard let out = AVAudioPCMBuffer(pcmFormat: Self.target, frameCapacity: cap) else { return }
        var fed = false
        var err: NSError?
        conv.convert(to: out, error: &err) { _, status in
            if fed { status.pointee = .noDataNow; return nil }
            fed = true; status.pointee = .haveData; return buf
        }
        guard let p = out.int16ChannelData?[0] else { return }
        let chunk = UnsafeBufferPointer(start: p, count: Int(out.frameLength))
        lock.lock(); samples.append(contentsOf: chunk); live?.feed(chunk); lock.unlock()
    }

    /// 앞에서부터 n 샘플(partial 쓰기용). 버린 녹음이면 더 짧게 돌아온다.
    func snapshot(_ n: Int) -> [Int16] {
        lock.lock(); defer { lock.unlock() }
        return Array(samples.prefix(n))
    }

    /// 녹음을 멈추고 WAV 경로와 길이(ms)를 돌려준다.
    func stop(discard: Bool = false) -> (path: String, ms: Int)? {
        guard recording else { return nil }
        recording = false
        engine.inputNode.removeTap(onBus: 0)
        engine.stop()
        if discard { lock.lock(); samples.removeAll(); lock.unlock(); return nil }
        lock.lock(); let s = samples; lock.unlock()
        let ms = s.count * 1000 / 16000
        let name = String(format: "talk_%.0f.wav", now() * 1000)
        let url = Paths.audioDir.appendingPathComponent(name)
        do { try Self.writeWAV(s, to: url) } catch { log("WAV 저장 실패: \(error)"); return nil }
        return (url.path, ms)
    }

    static func writeWAV(_ s: [Int16], to url: URL, rate: Int = 16000) throws {
        var d = Data()
        func u32(_ v: UInt32) { var x = v.littleEndian; d.append(Data(bytes: &x, count: 4)) }
        func u16(_ v: UInt16) { var x = v.littleEndian; d.append(Data(bytes: &x, count: 2)) }
        let bytes = UInt32(s.count * 2)
        d.append("RIFF".data(using: .ascii)!); u32(36 + bytes); d.append("WAVE".data(using: .ascii)!)
        d.append("fmt ".data(using: .ascii)!); u32(16); u16(1); u16(1); u32(UInt32(rate)); u32(UInt32(rate * 2)); u16(2); u16(16)
        d.append("data".data(using: .ascii)!); u32(bytes)
        s.withUnsafeBufferPointer { d.append(Data(buffer: $0)) }
        try d.write(to: url)
    }
}
