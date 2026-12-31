import Foundation

/// 시간 재기: `--feed-bench <소켓> <wav> <뗄 때까지 초> <partial 0|1> <쓸 폴더>`
/// WAV(마지막 말소리에서 자른 것)를 683 샘플씩 실제 속도로 넣고, 끝난 뒤 조용함을 <뗄 때까지 초> 만큼 더 넣고 키를 뗀다.
/// 찍는 것: 한 줄 JSON {t_speech_end, t_release, pauses:[[seq, 초, 찍은 시각]]}. 브레인의 finish 를 받으면 끝난다.
enum FeedBench {
    static func run(_ a: [String]) -> Int32 {
        guard a.count >= 5, let rel = Double(a[2]) else { print("쓰는 법: --feed-bench <소켓> <wav> <초> <0|1> <폴더>"); return 2 }
        let partial = a[3] == "1"
        let dir = URL(fileURLWithPath: a[4], isDirectory: true)
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        guard let d = try? Data(contentsOf: URL(fileURLWithPath: a[1])), let wav = SpeechSignals.readWAV(d) else { print("WAV 못 읽음"); return 2 }
        let conn = Connection(path: a[0])
        if !partial { conn.caps = ["front_title", "send_guard", "path", "talk_down", "box"] }   // 전: 옛 앱과 같다
        let ready = DispatchSemaphore(value: 0), done = DispatchSemaphore(value: 0)
        var caps: Set<String> = []
        var gotStatus = false
        conn.onMessage = { m in
            let t = m["type"] as? String ?? ""
            if t == "status", !gotStatus { gotStatus = true; caps = Set(m["caps"] as? [String] ?? []); ready.signal() }
            if t == "finish" { done.signal() }
        }
        conn.start()
        guard ready.wait(timeout: .now() + 5) == .success else { print("브레인에 못 붙음"); return 3 }
        let lock = NSLock()
        var samples: [Int16] = []
        var pauses: [[Double]] = []
        let live = LiveSpeech(enabled: partial && caps.contains("audio_partial"), dir: dir,
                              snapshot: { n in lock.lock(); defer { lock.unlock() }; return Array(samples.prefix(n)) },
                              send: { conn.send($0) })
        live.onPause = { s, end in pauses.append([Double(s), Double(end) / 16000, now()]) }
        if caps.contains("talk_down") { conn.send(["type": "talk_down"]) }
        let silence = [Int16](repeating: 0, count: Int(rel * 16000))
        let all = SpeechSignals.quiet(0.25) + wav, total = all + silence
        let t0 = now(), chunk = 683
        var i = 0, tSpeechEnd = 0.0
        while i < total.count {
            let j = min(total.count, i + chunk)
            let due = t0 + Double(j) / 16000
            let wait = due - now()
            if wait > 0 { Thread.sleep(forTimeInterval: wait) }
            let part = Array(total[i..<j])
            lock.lock(); samples.append(contentsOf: part); part.withUnsafeBufferPointer { live.feed($0) }; lock.unlock()
            if i < all.count && j >= all.count { tSpeechEnd = t0 + Double(all.count) / 16000 }
            i = j
        }
        let tRelease = now()
        let url = dir.appendingPathComponent(String(format: "talk_%.0f.wav", tRelease * 1000))
        lock.lock(); let snap = samples; lock.unlock()
        do { try Recorder.writeWAV(snap, to: url) } catch { print("WAV 쓰기 실패"); return 4 }
        if partial { live.finish(path: url.path, ms: snap.count / 16, lastSpeech: live.lastSpeechEnd) }
        else { conn.send(["type": "audio", "path": url.path, "ms": snap.count / 16]) }
        let fin = done.wait(timeout: .now() + 20) == .success
        let o: [String: Any] = ["t_speech_end": tSpeechEnd, "t_release": tRelease, "pauses": pauses, "finished": fin, "partial": live.enabled]
        if let j = try? JSONSerialization.data(withJSONObject: o), let s = String(data: j, encoding: .utf8) { print(s) }
        conn.close()
        return 0
    }
}
