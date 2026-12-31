import Foundation

/// TASK_speechlive: 쉼 찾기 시험. 코드로 만든 소리와 `say` 한국어 WAV 를 쓴다. 마이크는 켜지 않는다.
enum SpeechSignals {
    static let rate = 16000
    /// 목소리 흉내: 기본음 + 배음 몇 개, 음절처럼 세기가 오르내린다(영점 교차가 낮다).
    static func voice(_ sec: Double, db: Double = -18, f0: Double = 140) -> [Int16] {
        let n = Int(sec * Double(rate)), amp = 32767 * pow(10, db / 20)
        return (0..<n).map { i in
            let t = Double(i) / Double(rate)
            let env = 0.6 + 0.4 * sin(2 * .pi * 4 * t)
            let x = sin(2 * .pi * f0 * t) + 0.5 * sin(2 * .pi * 2 * f0 * t) + 0.3 * sin(2 * .pi * 3 * f0 * t)
            return Int16(clamping: Int(amp * env * x / 1.8))
        }
    }
    /// 흰 소음(숨소리·바람). 같은 결과가 나오게 씨앗을 고정한다.
    static func noise(_ sec: Double, db: Double, seed: UInt64 = 7) -> [Int16] {
        var s = seed &* 6364136223846793005 &+ 1442695040888963407
        let amp = 32767 * pow(10, db / 20) * 1.7
        return (0..<Int(sec * Double(rate))).map { _ in
            s = s &* 6364136223846793005 &+ 1442695040888963407
            let u = Double(s >> 11) / Double(1 << 53) * 2 - 1
            return Int16(clamping: Int(amp * u))
        }
    }
    /// 조용한 방: 아주 작은 소음.
    static func quiet(_ sec: Double) -> [Int16] { noise(sec, db: -66, seed: 3) }
    /// 소음 위에 소리를 얹는다.
    static func mix(_ a: [Int16], _ b: [Int16]) -> [Int16] {
        var out = [Int16](repeating: 0, count: max(a.count, b.count))
        for i in 0..<out.count {
            let x: Int = i < a.count ? Int(a[i]) : 0
            let y: Int = i < b.count ? Int(b[i]) : 0
            out[i] = Int16(clamping: x + y)
        }
        return out
    }

    /// 녹음 스레드처럼 683 샘플(48kHz 2048 버퍼를 16kHz 로)씩 넣는다.
    static func run(_ s: [Int16], _ f: inout PauseFinder) -> [Int] {
        var out: [Int] = []
        var i = 0
        while i < s.count {
            let j = min(s.count, i + 683)
            out += Array(s[i..<j]).withUnsafeBufferPointer { f.feed($0) }
            i = j
        }
        return out
    }

    /// `say` 로 한국어 WAV(16kHz 모노 16비트)를 만든다. 길이 0초 파일을 오류 없이 만들 수 있어 길이·최댓값을 먼저 본다.
    static func say(_ text: String, to wav: URL) -> (samples: [Int16], why: String) {
        let aiff = wav.deletingPathExtension().appendingPathExtension("aiff")
        func sh(_ a: [String]) -> Int32 {
            let p = Process(); p.executableURL = URL(fileURLWithPath: a[0]); p.arguments = Array(a.dropFirst())
            p.standardOutput = FileHandle.nullDevice; p.standardError = FileHandle.nullDevice
            do { try p.run() } catch { return -1 }
            p.waitUntilExit(); return p.terminationStatus
        }
        guard sh(["/usr/bin/say", "-v", "Yuna", "-o", aiff.path, text]) == 0 else { return ([], "say 실패") }
        guard sh(["/usr/bin/afconvert", "-f", "WAVE", "-d", "LEI16@16000", "-c", "1", aiff.path, wav.path]) == 0 else { return ([], "afconvert 실패") }
        try? FileManager.default.removeItem(at: aiff)
        guard let d = try? Data(contentsOf: wav), let s = readWAV(d) else { return ([], "WAV 읽기 실패") }
        let peak = s.map { abs(Int($0)) }.max() ?? 0
        if s.count < rate / 2 { return ([], "say 결과가 \(s.count) 샘플(0.5초 미만)") }
        if peak < 1000 { return ([], "say 결과 최댓값 \(peak)(소리 없음)") }
        return (s, "")
    }

    /// 16비트 모노 WAV 의 data 덩어리를 읽는다.
    static func readWAV(_ d: Data) -> [Int16]? {
        guard d.count > 12, String(data: d.subdata(in: 0..<4), encoding: .ascii) == "RIFF" else { return nil }
        var i = 12
        while i + 8 <= d.count {
            let id = String(data: d.subdata(in: i..<(i + 4)), encoding: .ascii) ?? ""
            let n = Int(d.subdata(in: (i + 4)..<(i + 8)).withUnsafeBytes { $0.loadUnaligned(as: UInt32.self) })
            if id == "data" {
                let body = d.subdata(in: (i + 8)..<min(d.count, i + 8 + n))
                return body.withUnsafeBytes { Array($0.bindMemory(to: Int16.self)) }
            }
            i += 8 + n + (n & 1)
        }
        return nil
    }
}

extension SelfTest {
    static func speechTests() {
        typealias S = SpeechSignals
        let sec = { (n: Int) in Double(n) / 16000 }
        var f = PauseFinder()
        // 말-쉼-말: 첫 쉼에서 한 번. 두 번째 말 뒤 0.2초에 키를 떼면 꼬리에 말소리가 있다.
        var e = S.run(S.quiet(0.3) + S.voice(0.9) + S.quiet(0.5) + S.voice(0.8) + S.quiet(0.2), &f)
        check(e.count == 1 && abs(sec(e[0]) - 1.2 - 0.28) < 0.05, "말-쉼-말: 쉼 한 번, 말 끝 0.28초 뒤 (\(e.map(sec)))")
        check(f.lastSpeechEnd > e[0], "말-쉼-말: 마지막 partial 뒤에 말소리 → tail_silent 아님")
        f = PauseFinder()
        e = S.run(S.quiet(0.3) + S.voice(0.9) + S.quiet(0.5) + S.voice(0.8) + S.quiet(0.6), &f)
        check(e.count == 2 && f.lastSpeechEnd <= e[1], "말-쉼-말-쉼: 두 번, 꼬리 조용 (\(e.map(sec)))")
        // 처음부터 조용함
        f = PauseFinder(); e = S.run(S.quiet(3), &f)
        check(e.isEmpty && f.lastSpeechEnd == 0, "처음부터 조용함: 보내지 않음")
        // 계속 시끄러움: 일정한 웅 소리(목소리처럼 영점 교차가 낮다)와 흰 소음
        f = PauseFinder(); e = S.run(S.voice(4, db: -22, f0: 120), &f)
        check(e.isEmpty, "계속 웅 소리 4초: 보내지 않음 (\(e.map(sec)))")
        f = PauseFinder(); e = S.run(S.noise(4, db: -25), &f)
        check(e.isEmpty, "계속 흰 소음 4초: 보내지 않음 (\(e.map(sec)))")
        // 시끄러운 방(-40dB 소음) 위의 말-쉼: 소음에 맞춘 기준으로 찾는다
        f = PauseFinder()
        e = S.run(S.mix(S.noise(2.0, db: -40, seed: 11), S.quiet(0.3) + S.voice(0.9, db: -15) + S.quiet(0.8)), &f)
        check(e.count == 1, "소음 -40dB 위 말-쉼: 한 번 (\(e.map(sec)) 바닥 \(Int(f.floorDB ?? 0))dB)")
        // 처음부터 말함(바닥을 말소리로 잡지 않는다)
        f = PauseFinder(); e = S.run(S.voice(0.8) + S.quiet(0.5), &f)
        check(e.count == 1, "누르자마자 말함: 한 번 (\(e.map(sec)))")
        // 아주 짧은 말
        f = PauseFinder(); e = S.run(S.quiet(0.3) + S.voice(0.08) + S.quiet(1.0), &f)
        check(e.isEmpty, "아주 짧은 말(80ms): 보내지 않음")
        // 숨소리: 크지만 영점 교차가 높다
        f = PauseFinder(); e = S.run(S.quiet(0.3) + S.noise(0.5, db: -28) + S.quiet(1.0), &f)
        check(e.isEmpty, "숨소리 0.5초: 보내지 않음 (\(e.map(sec)))")
        f = PauseFinder()
        e = S.run(S.quiet(0.3) + S.voice(0.9) + S.quiet(0.4) + S.noise(0.3, db: -28) + S.quiet(0.2), &f)
        check(e.count == 1 && f.lastSpeechEnd > e[0], "말-쉼-숨소리: 숨소리도 꼬리 말소리로 본다(새로 받아쓴다)")
        // 상한
        var many: [Int16] = S.quiet(0.2)
        for _ in 0..<10 { many += S.voice(0.5) + S.quiet(0.4) }
        f = PauseFinder(); e = S.run(many, &f)
        check(e.count == 6 && Set(e).count == 6, "말-쉼 10번: 상한 6번, 같은 자리 두 번 없음 (\(e.count))")

        // say 한국어 WAV
        let tmp = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("osd_speech_selftest", isDirectory: true)
        try? FileManager.default.createDirectory(at: tmp, withIntermediateDirectories: true)
        let one = S.say("크롬 열어서 날씨 찾아 줘", to: tmp.appendingPathComponent("one.wav"))
        check(one.why.isEmpty, "say 한국어 WAV 만들기 \(one.why)")
        if one.why.isEmpty {
            f = PauseFinder(); e = S.run(S.quiet(0.3) + one.samples + S.quiet(0.6), &f)
            check(e.count >= 1 && f.lastSpeechEnd <= e.last!, "say 한 문장 + 0.6초 쉼: 꼬리 조용 (\(e.map(sec)), 길이 \(sec(one.samples.count)))")
        }
        let two = S.say("크롬 열고 [[slnc 700]] 날씨 찾아 줘", to: tmp.appendingPathComponent("two.wav"))
        if two.why.isEmpty {
            f = PauseFinder(); e = S.run(S.quiet(0.3) + two.samples + S.quiet(0.15), &f)
            check(e.count >= 1 && f.lastSpeechEnd > e.last!, "say 「크롬 열고 … 날씨」: 도중 쉼에서 보내고, 0.15초에 떼면 꼬리에 말소리 (\(e.map(sec)))")
        } else { check(false, "say 두 마디 WAV \(two.why)") }

        // LiveSpeech: 파일 쓰기·보내기는 다른 줄, 최종 audio 는 partial 뒤, 버리면 talk_drop
        let all = S.quiet(0.3) + S.voice(0.9) + S.quiet(0.5)
        var sent: [[String: Any]] = []
        let lk = NSLock()
        let live = LiveSpeech(enabled: true, dir: tmp, snapshot: { n in Array(all.prefix(n)) },
                              send: { m in lk.lock(); sent.append(m); lk.unlock() })
        all.withUnsafeBufferPointer { live.feed($0) }
        live.finish(path: "/x/final.wav", ms: all.count / 16, lastSpeech: live.lastSpeechEnd)
        LiveSpeech.queue.sync {}
        let types = sent.map { $0["type"] as? String ?? "" }
        check(types == ["audio_partial", "audio"], "LiveSpeech: partial 다음 audio (\(types))")
        if types.count == 2 {
            let p = sent[0], a = sent[1]
            let path = p["path"] as? String ?? ""
            let back = (try? Data(contentsOf: URL(fileURLWithPath: path))).flatMap(S.readWAV) ?? []
            check(back.count > 0 && back.count == (p["ms"] as? Int ?? 0) * 16 && p["seq"] as? Int == 1, "LiveSpeech: partial WAV 길이·번호")
            check(a["partial_seq"] as? Int == 1 && a["tail_silent"] as? Bool == true, "LiveSpeech: audio 에 partial_seq 1, tail_silent")
            try? FileManager.default.removeItem(atPath: path)
        }
        sent = []
        let off = LiveSpeech(enabled: false, dir: tmp, snapshot: { _ in [] }, send: { m in lk.lock(); sent.append(m); lk.unlock() })
        all.withUnsafeBufferPointer { off.feed($0) }
        off.finish(path: "/x/f.wav", ms: 1700, lastSpeech: 0); off.drop()
        LiveSpeech.queue.sync {}
        check(sent.count == 1 && sent[0].count == 3, "옛 브레인(audio_partial 없음): audio 만, 덧붙인 칸 없음 (\(sent))")
        sent = []
        let dropped = LiveSpeech(enabled: true, dir: tmp, snapshot: { n in Array(all.prefix(n)) }, send: { m in lk.lock(); sent.append(m); lk.unlock() })
        dropped.drop()
        all.withUnsafeBufferPointer { dropped.feed($0) }   // 버린 뒤에 늦게 찾은 쉼은 보내지 않는다
        LiveSpeech.queue.sync {}
        check(sent.map { $0["type"] as? String ?? "" } == ["talk_drop"], "녹음 버림: talk_drop 만, 늦은 partial 없음")
        check(App.sendsPartial(caps: ["talk_down", "audio_partial"], connected: true) && !App.sendsPartial(caps: ["talk_down"], connected: true)
              && !App.sendsPartial(caps: ["audio_partial"], connected: false), "audio_partial 은 브레인이 알리고 붙어 있을 때만")
        try? FileManager.default.removeItem(at: tmp)
    }
}
