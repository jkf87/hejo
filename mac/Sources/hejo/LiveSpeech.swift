import Foundation

/// 말하는 도중의 쉼 찾기. 16kHz 모노 샘플을 20ms 덩어리로 보고, 말소리 뒤에 일정 시간 조용하면 그 자리를 돌려준다.
/// 순수 계산만 한다(시험이 그대로 부른다). 한 누름에 하나씩 만든다.
struct PauseFinder {
    static let frame = 320                 // 20ms
    var quietFrames = 14                   // 280ms 조용하면 쉼
    var minVoicedFrames = 8                // 쉼 앞에 목소리(유성음) 160ms 이상
    var minSamples = 6400                  // 0.4초보다 짧은 녹음은 보내지 않는다
    var maxEmits = 6                       // 한 누름에 보내는 상한
    var loudOverFloor = 12.0               // 바닥 소음보다 12dB 크면 소리
    var quietOverFloor = 6.0               // 바닥 소음 + 6dB 아래면 조용
    var quietUnderPeak = 12.0              // 그리고 말소리 최고보다 12dB 아래(일정한 소음은 쉼이 아니다)
    var maxVoicedZCR = 0.25                // 영점 교차 비율. 숨소리·바람 소리는 높고 목소리는 낮다

    private(set) var floorDB: Double?      // 주변 소음 크기(dBFS)
    private(set) var emits: [Int] = []     // 쉼을 알린 자리(샘플 번호)
    /// 마지막 말소리(40ms 넘게 이어진 큰 소리나 유성음)가 끝난 자리. 꼬리가 조용했는지 본다.
    private(set) var lastSpeechEnd = 0
    private var pos = 0
    private var rest: [Int16] = []
    private var voiced = 0, quiet = 0, loudRun = 0
    private var peakDB = -120.0

    /// 새 샘플을 넣고, 이번에 찾은 쉼 자리를 돌려준다.
    mutating func feed(_ s: UnsafeBufferPointer<Int16>) -> [Int] {
        var out: [Int] = []
        var i = 0
        if !rest.isEmpty {
            let need = Self.frame - rest.count
            let take = min(need, s.count)
            rest.append(contentsOf: s[0..<take]); i = take
            if rest.count == Self.frame {
                let r = rest; rest.removeAll(keepingCapacity: true)
                r.withUnsafeBufferPointer { if let e = step($0) { out.append(e) } }
            }
        }
        while i + Self.frame <= s.count {
            if let e = step(UnsafeBufferPointer(rebasing: s[i..<(i + Self.frame)])) { out.append(e) }
            i += Self.frame
        }
        if i < s.count { rest.append(contentsOf: s[i..<s.count]) }
        return out
    }

    mutating func feed(_ a: [Int16]) -> [Int] { a.withUnsafeBufferPointer { feed($0) } }

    static func measure(_ f: UnsafeBufferPointer<Int16>) -> (db: Double, zcr: Double) {
        var sum = 0.0, cross = 0
        var prev = f.first ?? 0
        for v in f {
            let x = Double(v); sum += x * x
            if (v >= 0) != (prev >= 0) { cross += 1 }
            prev = v
        }
        let rms = (sum / Double(max(1, f.count))).squareRoot()
        return (20 * log10(max(rms, 1) / 32768), Double(cross) / Double(max(1, f.count - 1)))
    }

    private mutating func step(_ f: UnsafeBufferPointer<Int16>) -> Int? {
        pos += f.count
        let (db, zcr) = Self.measure(f)
        if floorDB == nil { floorDB = min(db, -45) }   // 처음부터 말해도 바닥을 말소리로 잡지 않는다
        let fl = floorDB!
        let loud = db > fl + loudOverFloor && db > -60
        let isVoiced = loud && zcr < maxVoicedZCR
        // 바닥: 내려갈 때는 바로, 올라갈 때는 천천히(소리 없는 덩어리는 빠르게, 소리 덩어리는 아주 느리게)
        if db < fl { floorDB = max(db, -90) } else { floorDB = fl + (db - fl) * (loud ? 0.002 : 0.05) }
        loudRun = loud ? loudRun + 1 : 0
        if isVoiced || loudRun >= 2 { lastSpeechEnd = pos }
        if isVoiced { voiced += 1; peakDB = max(peakDB, db) }
        let isQuiet = db < fl + quietOverFloor && db < peakDB - quietUnderPeak
        quiet = isQuiet ? quiet + 1 : 0
        guard quiet >= quietFrames, voiced >= minVoicedFrames, pos >= minSamples, emits.count < maxEmits else { return nil }
        emits.append(pos)
        voiced = 0; peakDB = -120   // 같은 쉼에서 두 번 알리지 않는다: 새 말소리가 있어야 다음 쉼
        return pos
    }
}

/// 한 번 누름의 audio_partial 보내기. 쉼 찾기는 녹음 스레드, 파일 쓰기·보내기는 따로 된 줄(queue)에서 한다.
/// 최종 audio 도 같은 줄로 보내 partial 보다 먼저 가지 않는다.
final class LiveSpeech {
    static let queue = DispatchQueue(label: "hejo.partial", qos: .userInitiated)
    let enabled: Bool
    private let send: ([String: Any]) -> Void
    private let snapshot: (Int) -> [Int16]
    private let dir: URL
    private var finder = PauseFinder()      // 녹음 스레드(Recorder 잠금 안)에서만
    private var seq = 0                     // 녹음 스레드
    private var sentSeq = 0, sentEnd = 0    // queue
    private var finalized = false           // queue
    private let tag = String(format: "%.0f", now() * 1000)
    /// 시험·시간 재기용: 쉼을 찾은 순간(seq, 샘플 자리).
    var onPause: ((Int, Int) -> Void)?

    init(enabled: Bool, dir: URL, snapshot: @escaping (Int) -> [Int16], send: @escaping ([String: Any]) -> Void, finder: PauseFinder = PauseFinder()) {
        self.enabled = enabled; self.dir = dir; self.snapshot = snapshot; self.send = send; self.finder = finder
    }

    /// 녹음 스레드에서: 새 샘플. 쉼을 찾으면 쓰기를 줄에 넣고 바로 돌아온다.
    func feed(_ p: UnsafeBufferPointer<Int16>) {
        guard enabled else { return }
        for end in finder.feed(p) {
            seq += 1
            let s = seq
            onPause?(s, end)
            Self.queue.async { self.writePartial(seq: s, end: end) }
        }
    }

    private func writePartial(seq: Int, end: Int) {
        guard !finalized else { return }
        let samples = snapshot(end)
        guard samples.count == end else { return }
        let url = dir.appendingPathComponent("partial_\(tag)_\(seq).wav")
        do { try Recorder.writeWAV(samples, to: url) } catch { log("partial WAV 저장 실패: \(error)"); return }
        sentSeq = seq; sentEnd = end
        send(["type": "audio_partial", "path": url.path, "ms": end * 1000 / 16000, "seq": seq])
    }

    /// 녹음이 멈춘 뒤(녹음 스레드가 더 부르지 않는다) 마지막 말소리 자리.
    var lastSpeechEnd: Int { finder.lastSpeechEnd }

    /// 키를 뗐을 때: 최종 audio 를 앞 partial 들 뒤에 보낸다. 마지막 partial 뒤로 말소리가 없었으면 tail_silent.
    func finish(path: String, ms: Int, lastSpeech: Int) {
        guard enabled else { send(["type": "audio", "path": path, "ms": ms]); return }
        Self.queue.async {
            self.finalized = true
            self.send(["type": "audio", "path": path, "ms": ms, "partial_seq": self.sentSeq,
                       "tail_silent": self.sentSeq > 0 && lastSpeech <= self.sentEnd])
        }
    }

    /// 녹음을 버렸다(너무 짧음·잠김): 남은 partial 을 보내지 않고 브레인에 알린다.
    func drop() {
        guard enabled else { return }
        Self.queue.async { self.finalized = true; self.send(["type": "talk_drop"]) }
    }

    /// 10분 넘은 partial 파일을 지운다(녹음 폴더가 쌓이지 않게).
    static func sweep(_ dir: URL) {
        queue.async {
            let fm = FileManager.default
            guard let names = try? fm.contentsOfDirectory(atPath: dir.path) else { return }
            for n in names where n.hasPrefix("partial_") && n.hasSuffix(".wav") {
                let u = dir.appendingPathComponent(n)
                if let d = (try? fm.attributesOfItem(atPath: u.path))?[.modificationDate] as? Date, d.timeIntervalSinceNow < -600 {
                    try? fm.removeItem(at: u)
                }
            }
        }
    }
}
