using System.Drawing;
using System.Text.Json.Nodes;

namespace OsdWin;

/// TASK_winlive 시험: 쉼 찾기(맥과 같은 결과), 두 번 톡톡, 타이핑 칸, 이름 확인, 수정키 막기, 브라우저 정보, 로컬 모드.
static partial class SelfTest
{
    /// 맥 PauseFinder 를 같은 소리로 돌린 결과(win/bench/speech/ref_mac.txt): (쉼 자리들, 마지막 말소리 자리).
    static readonly (string name, Func<short[]> sound, int[] emits, int lastSpeech)[] PauseRefs =
    {
        ("말-쉼-말", () => SpeechSignals.Cat(SpeechSignals.Quiet(0.3), SpeechSignals.Voice(0.9), SpeechSignals.Quiet(0.5), SpeechSignals.Voice(0.8), SpeechSignals.Quiet(0.2)), new[] { 23680 }, 40000),
        ("말-쉼-말-쉼", () => SpeechSignals.Cat(SpeechSignals.Quiet(0.3), SpeechSignals.Voice(0.9), SpeechSignals.Quiet(0.5), SpeechSignals.Voice(0.8), SpeechSignals.Quiet(0.6)), new[] { 23680, 44480 }, 40000),
        ("처음부터 조용함", () => SpeechSignals.Quiet(3), new int[0], 0),
        ("계속 웅 소리", () => SpeechSignals.Voice(4, -22, 120), new int[0], 56960),
        ("계속 흰 소음", () => SpeechSignals.Noise(4, -25), new int[0], 64000),
        ("소음 -40dB 위 말-쉼", () => SpeechSignals.Mix(SpeechSignals.Noise(2.0, -40, 11), SpeechSignals.Cat(SpeechSignals.Quiet(0.3), SpeechSignals.Voice(0.9, -15), SpeechSignals.Quiet(0.8))), new[] { 23680 }, 18240),
        ("누르자마자 말함", () => SpeechSignals.Cat(SpeechSignals.Voice(0.8), SpeechSignals.Quiet(0.5)), new[] { 17280 }, 12800),
        ("아주 짧은 말", () => SpeechSignals.Cat(SpeechSignals.Quiet(0.3), SpeechSignals.Voice(0.08), SpeechSignals.Quiet(1.0)), new int[0], 6080),
        ("숨소리", () => SpeechSignals.Cat(SpeechSignals.Quiet(0.3), SpeechSignals.Noise(0.5, -28), SpeechSignals.Quiet(1.0)), new int[0], 12800),
        ("말-쉼-숨소리", () => SpeechSignals.Cat(SpeechSignals.Quiet(0.3), SpeechSignals.Voice(0.9), SpeechSignals.Quiet(0.4), SpeechSignals.Noise(0.3, -28), SpeechSignals.Quiet(0.2)), new[] { 23680 }, 30400),
        ("말-쉼 10번(상한 6)", () => SpeechSignals.Cat(new[] { SpeechSignals.Quiet(0.2) }.Concat(Enumerable.Range(0, 10).SelectMany(_ => new[] { SpeechSignals.Voice(0.5), SpeechSignals.Quiet(0.4) })).ToArray()),
            new[] { 15680, 30080, 44480, 58880, 73280, 87680 }, 140800),
    };

    /// 이름 견주기 예시 표(작업자 N 의 brain/tests/fixtures/namecheck_cases.json 과 같은 줄).
    static readonly (string a, string b, bool? want)[] NameSame =
    {
        ("오시는길", "오시는길", true), ("오시는길", "오시는 길", true), ("오시는 길", "오시는길", true), ("“오시는길.”", "오시는길", true),
        ("CONTACT", "Contact", true), ("contact", "CONTACT US", true), ("검색", "검색어 입력", true), ("찾아오시는 길본교", "찾아오시는 길", true),
        ("관람·참여", "관람 참여", true), ("1. 대한민국헌법", "대한민국헌법", true), ("대한민국헌법", "대한민국헌법 - 위키백과, 우리 모두의 백과사전", true),
        ("Ｓｅａｒｃｈ", "search", true), ("최저가순", "최저가순 정렬", true), ("최저가순", "인기순", false), ("오시는길", "관람 정보", false),
        ("대전", "세종", false), ("CONTACT", "ABOUT", false), ("검색", "검", false), ("가", "가나다", false), ("가", "가", true),
        ("로그인", "", null), ("", "로그인", null), ("로그인", "   ", null), ("...", "로그인", null), ("로그인", null, null),
    };

    public static void LiveTests(FrameGeometry geo)
    {
        // 1. 쉼 찾기: 맥과 같은 소리 → 같은 자리
        foreach (var (name, sound, emits, last) in PauseRefs)
        {
            var f = new PauseFinder(); var e = SpeechSignals.Run(sound(), f);
            Check(e.SequenceEqual(emits) && f.LastSpeechEnd == last, $"[쉼] {name}: 맥과 같음 ([{string.Join(",", e)}] 꼬리 {f.LastSpeechEnd})");
        }
        Check(new PauseFinder().QuietFrames * PauseFinder.Frame * 1000 / 16000 == 280 && new PauseFinder().LoudOverFloor == 12, "[쉼] 수: 280ms·12dB(맥과 같음)");

        // 2. LiveSpeech: partial 다음 audio, 꼬리 조용, 버림
        {
            var dir = Path.Combine(Path.GetTempPath(), "osd-live-" + Environment.ProcessId); Directory.CreateDirectory(dir);
            var snd = SpeechSignals.Cat(SpeechSignals.Quiet(0.3), SpeechSignals.Voice(0.9), SpeechSignals.Quiet(0.5));
            var got = new List<JsonObject>(); var lk = new object();
            var lv = new LiveSpeech(true, dir, n => snd.Take(n).ToArray(), m => { lock (lk) got.Add(m); });
            for (int i = 0; i < snd.Length; i += 683) lv.Feed(snd.AsSpan(i, Math.Min(683, snd.Length - i)));
            lv.Finish("a.wav", snd.Length / 16, lv.LastSpeechEnd);
            LiveSpeech.Drain();
            List<JsonObject> g; lock (lk) g = got.ToList();
            Check(g.Select(x => (string)x["type"]).SequenceEqual(new[] { "audio_partial", "audio" }), "[live] partial 다음 audio");
            if (g.Count == 2)
            {
                var back = SpeechSignals.ReadWav((string)g[0]["path"]);
                Check(back.Length == (int)g[0]["ms"] * 16 && (int)g[0]["seq"] == 1, "[live] partial WAV 길이·번호");
                Check((int)g[1]["partial_seq"] == 1 && (bool)g[1]["tail_silent"], "[live] audio 의 partial_seq·tail_silent");
            }
            got.Clear();
            var lv2 = new LiveSpeech(true, dir, n => snd.Take(n).ToArray(), m => { lock (lk) got.Add(m); });
            lv2.Drop(); LiveSpeech.Drain();
            lock (lk) Check(got.Count == 1 && (string)got[0]["type"] == "talk_drop", "[live] 버리면 talk_drop");
            got.Clear();
            var lv3 = new LiveSpeech(false, dir, n => snd.Take(n).ToArray(), m => { lock (lk) got.Add(m); });
            for (int i = 0; i < snd.Length; i += 683) lv3.Feed(snd.AsSpan(i, Math.Min(683, snd.Length - i)));
            lv3.Finish("b.wav", 100, 0); lv3.Drop(); LiveSpeech.Drain();
            lock (lk) Check(got.Count == 1 && (string)got[0]["type"] == "audio" && got[0]["partial_seq"] == null, "[live] 브레인이 audio_partial 을 모르면 전처럼 audio 하나");
            got.Clear();
            var lv4 = new LiveSpeech(true, dir, n => snd.Take(n).ToArray(), m => { lock (lk) got.Add(m); });
            lv4.Stopping();
            for (int i = 0; i < snd.Length; i += 683) lv4.Feed(snd.AsSpan(i, Math.Min(683, snd.Length - i)));
            LiveSpeech.Drain();
            lock (lk) Check(got.Count == 0 && lv4.LastSpeechEnd > 0, "[live] 뗀 뒤 꼬리는 재기만 하고 partial 을 보내지 않음");
            try { Directory.Delete(dir, true); } catch { }
        }

        // 3. 두 번 톡톡
        {
            int taps = 0; var talks = new List<bool>();
            var kw = new KeyWatcher { OnDoubleTap = () => taps++, OnTalk = d => talks.Add(d) };
            void Tap(double t, double hold = 0.1) { kw.Handle(0xA3, true, false, false, t, 0x1D); kw.Handle(0xA3, false, true, false, t + hold, 0x1D); }
            Tap(10); Tap(10.3);
            Check(taps == 1 && talks.SequenceEqual(new[] { true, false, true, false }), "[톡톡] 두 번 → 타이핑 칸 한 번(말하기 누름·뗌은 그대로 알림)");
            taps = 0; Tap(20, 0.6); Tap(20.8);
            Check(taps == 0, "[톡톡] 길게 누른 뒤 한 번은 세지 않음");
            taps = 0; Tap(30); Tap(30.7);
            Check(taps == 0, "[톡톡] 사이가 0.4초 넘으면 세지 않음");
            taps = 0; kw.Handle(0xA3, true, false, false, 40, 0x1D); kw.Handle(0x43, true, false, false, 40.05); kw.Handle(0xA3, false, true, false, 40.1, 0x1D); Tap(40.3);
            Check(taps == 0, "[톡톡] 사이에 다른 키(단축키)가 눌리면 세지 않음");
            taps = 0; Tap(50); Tap(50.2); Tap(50.4);
            Check(taps == 1, "[톡톡] 세 번 눌러도 한 번");
        }

        // 4. 타이핑 칸 판정
        Check(TypeLogic.OnEnter(false, false, false, true) == TypeLogic.EnterDo.Send && TypeLogic.OnEnter(true, false, false, true) == TypeLogic.EnterDo.Newline, "[타이핑] Enter 보냄, Shift+Enter 줄 바꿈");
        Check(TypeLogic.OnEnter(false, true, false, true) == TypeLogic.EnterDo.CommitThenSend && TypeLogic.OnEnter(false, true, true, true) == TypeLogic.EnterDo.CommitThenSend,
              "[타이핑] 한글 조합 중 Enter 한 번: 마지막 글자를 확정하고 바로 보냄(10:00 고침)");
        Check(TypeLogic.OnEnter(false, true, true, false) == TypeLogic.EnterDo.LeaveToIme && TypeLogic.IsKorean((IntPtr)0x04120412) && !TypeLogic.IsKorean((IntPtr)0x04110411),
              "[타이핑] 일본어·중국어 입력기가 Enter 를 먹으면 보내지 않음");
        {
            var h = new List<string>();
            for (int i = 0; i < 12; i++) TypeLogic.Push(h, "지시" + i);
            TypeLogic.Push(h, "지시5");
            Check(h.Count == 10 && h[^1] == "지시5" && h.Count(x => x == "지시5") == 1 && !h.Contains("지시0"), "[타이핑] 앞 지시 최근 10개, 같은 글 한 번");
            Check(TypeLogic.Lines(0) == 1 && TypeLogic.Lines(3) == 3 && TypeLogic.Lines(9) == 4, "[타이핑] 한 줄에서 네 줄까지");
            Check(TypeLogic.Clip("  " + new string('가', 2100)).Length == 2000, "[타이핑] 2000자까지");
            // 초점 돌려주기: 돌아온 뒤에 보낸다
            IntPtr front = (IntPtr)1, prev = (IntPtr)77; var order = new List<string>();
            bool ok = TypeLogic.RestoreFocus(prev, () => front, w => { order.Add("set"); front = w; return true; }, _ => true).Result;
            Check(ok && front == prev && order.Count >= 1, "[타이핑] 앞 창으로 초점을 돌리고 확인함");
            front = (IntPtr)1; var t0 = Environment.TickCount64;
            ok = TypeLogic.RestoreFocus(prev, () => front, _ => false, _ => true, 200).Result;
            Check(!ok && Environment.TickCount64 - t0 < 1000, "[타이핑] 초점이 안 돌아오면 상한 뒤 false(그래도 보낸다)");
            Check(!TypeLogic.RestoreFocus(prev, () => front, _ => true, _ => false).Result && !TypeLogic.RestoreFocus(IntPtr.Zero, () => front, _ => true, _ => true).Result, "[타이핑] 앞 창이 없으면 false");
        }

        // 5. 이름 견주기(예시 표)·이름 후보·누르기 직전 확인
        {
            int bad = 0;
            foreach (var (a, b, want) in NameSame) if (NameCheck.Same(a, b) != want) { bad++; Console.WriteLine($"     다름: {a} / {b}"); }
            Check(bad == 0, $"[이름] 예시 표 {NameSame.Length}줄이 N 규칙과 같음");
            Check(NameCheck.AnySame("오시는길", new[] { "", "링크", "오시는 길" }) == true && NameCheck.AnySame("오시는길", new[] { "관람 정보", "메뉴" }) == false
                  && NameCheck.AnySame("오시는길", new[] { "", "  " }) == null && NameCheck.AnySame("오시는길", new string[0]) == null, "[이름] 후보 중 하나");
            var text = UNode.Fake("Text", "오시는 길");
            var link = UNode.Fake("Hyperlink", "", null, null, null, text);
            var grp = UNode.Fake("Group", "메뉴", null, null, null, link);
            var doc = UNode.Fake("Document", "박물관 - 홈", null, null, null, grp);
            var names = NameCheck.Names(link);
            Check(names.Contains("오시는 길") && names.Contains("메뉴") && !names.Contains("박물관 - 홈"), "[이름] 자신·부모(그릇 전까지)·안쪽 글");
            Check(NameCheck.Names(UNode.Fake("Edit", "검색", "사람이 친 글")).SequenceEqual(new[] { "검색" }), "[이름] 입력 칸 값은 이름으로 보지 않음");

            var ex = new Executor { PostEvents = false };
            NameCheck.NamesAt = _ => new List<string> { "관람 정보", "메뉴" };
            int p0 = ex.PostedCount;
            var r = RunBatch(ex, "n1", A("{\"op\":\"click\",\"x\":100,\"y\":100,\"expect_name\":\"오시는길\"}", "{\"op\":\"text\",\"text\":\"x\"}"), geo: geo);
            Check(r.Count == 2 && Err(r[0]) == "name_mismatch" && (string)r[0]["found_name"] == "관람 정보" && (string)r[0]["expect_name"] == "오시는길" && Err(r[1]) == "skipped" && ex.PostedCount == p0,
                  "[이름] 다름 → 누르지 않고 name_mismatch·found_name, 뒤는 skipped");
            r = RunBatch(ex, "n2", A("{\"op\":\"click\",\"x\":101,\"y\":100,\"expect_name\":\"오시는 길\"}"), geo: geo);
            Check(r.Count == 1 && Err(r[0]) == "ok" && (string)r[0]["name_check"] == "repeat" && ex.PostedCount > p0, "[이름] 같은 자리·같은 이름을 다시 고르면 누름");
            p0 = ex.PostedCount;
            r = RunBatch(ex, "n3", A("{\"op\":\"click\",\"x\":101,\"y\":100,\"expect_name\":\"오시는길\"}"), geo: geo);
            Check(Err(r[0]) == "name_mismatch" && ex.PostedCount == p0, "[이름] 한 번만 봐줌");
            r = RunBatch(ex, "n4", A("{\"op\":\"click\",\"x\":500,\"y\":300,\"expect_name\":\"오시는길\"}"), geo: geo);
            Check(Err(r[0]) == "name_mismatch", "[이름] 다른 자리면 봐주지 않음");
            r = RunBatch(ex, "n5", A("{\"op\":\"click\",\"x\":10,\"y\":10,\"expect_name\":\"관람정보\"}"), geo: geo);
            Check(Err(r[0]) == "ok" && (string)r[0]["name_check"] == "same", "[이름] 같으면 누름");
            r = RunBatch(ex, "n6", A("{\"op\":\"click\",\"x\":10,\"y\":10,\"expect_name\":\"오시는길\",\"count\":2}"), geo: geo);
            Check(Err(r[0]) == "name_mismatch", "[이름] 두 번 누르기도 확인");
            r = RunBatch(ex, "n7", A("{\"op\":\"click\",\"x\":10,\"y\":10,\"expect_name\":\"오시는길\",\"button\":\"right\"}"), geo: geo);
            Check(Err(r[0]) == "ok" && r[0]["name_check"] == null, "[이름] 오른쪽 단추는 보지 않음");
            NameCheck.NamesAt = _ => new List<string>();
            r = RunBatch(ex, "n8", A("{\"op\":\"click\",\"x\":10,\"y\":10,\"expect_name\":\"오시는길\"}"), geo: geo);
            Check(Err(r[0]) == "ok" && (string)r[0]["name_check"] == "unknown", "[이름] 못 읽으면 전처럼 누름");

            // 5-2. 이름 관문(TASK_namelessguard, FIX_namelessguard_1): 낱말은 브레인이 보낸다. 여기 낱말은 시험용 몇 개다.
            Check(NameGuard.Set(new JsonArray("저장(?!소)", "결제", "(?<![a-z])save(?![a-z])", "[잘못된"), new JsonArray("^ (?:[^ ]+ )*[^ ]*담기 $")) == 4, "[관문] 받은 낱말(틀린 정규식은 버림)");
            NameCheck.GuardAt = _ => ("저장", "button");
            p0 = ex.PostedCount;
            r = RunBatch(ex, "g1", A("{\"op\":\"click\",\"x\":300,\"y\":300,\"guard_names\":true}", "{\"op\":\"text\",\"text\":\"x\"}"), geo: geo);
            Check(r.Count == 2 && Err(r[0]) == "needs_confirm" && (string)r[0]["found_name"] == "저장" && (string)r[0]["found_role"] == "button" && Err(r[1]) == "skipped" && ex.PostedCount == p0,
                  "[관문] 이름 없는 누르기 + 단추 「저장」 → 누르지 않고 needs_confirm·found_name·found_role, 뒤는 skipped");
            r = RunBatch(ex, "g2", A("{\"op\":\"click\",\"x\":300,\"y\":300,\"guard_names\":true,\"guard_ok\":true}"), geo: geo);
            Check(Err(r[0]) == "ok" && ex.PostedCount > p0, "[관문] 허락 표시(guard_ok)가 있으면 누름");
            p0 = ex.PostedCount;
            r = RunBatch(ex, "g3", A("{\"op\":\"click\",\"x\":300,\"y\":300}"), geo: geo);
            Check(Err(r[0]) == "ok" && r[0]["name_unread"] == null && ex.PostedCount > p0, "[관문] guard_names 없음(옛 브레인) → 전처럼 누름");
            p0 = ex.PostedCount;
            NameCheck.NamesAt = _ => new List<string> { "저장" };
            r = RunBatch(ex, "g4", A("{\"op\":\"click\",\"x\":300,\"y\":300,\"expect_name\":\"오시는길\",\"guard_names\":true,\"guard_ok\":true}"), geo: geo);
            Check(Err(r[0]) == "name_mismatch", "[관문] 이름이 다르면 먼저 name_mismatch");
            r = RunBatch(ex, "g5", A("{\"op\":\"click\",\"x\":301,\"y\":300,\"expect_name\":\"오시는길\",\"guard_names\":true,\"guard_ok\":true}"), geo: geo);
            Check(Err(r[0]) == "needs_confirm" && (string)r[0]["found_name"] == "저장" && ex.PostedCount == p0, "[관문] 다시 고른 자리(repeat)는 허락 표시가 있어도 실제 이름을 봄");
            NameCheck.NamesAt = _ => new List<string>();
            NameCheck.GuardAt = _ => ("저장소", "button");
            r = RunBatch(ex, "g6", A("{\"op\":\"click\",\"x\":300,\"y\":300,\"guard_names\":true}"), geo: geo);
            Check(Err(r[0]) == "ok" && ex.PostedCount > p0, "[관문] 걸리지 않는 이름(저장소)은 누름");
            p0 = ex.PostedCount;
            NameCheck.GuardAt = _ => ("김치찌개 저장 결제 영상", "link");
            r = RunBatch(ex, "g8", A("{\"op\":\"click\",\"x\":300,\"y\":300,\"guard_names\":true}"), geo: geo);
            Check(Err(r[0]) == "ok" && ex.PostedCount > p0, "[관문] 링크·글은 낱말이 있어도 짧은 단추 꼴이 아니면 누름");
            p0 = ex.PostedCount;
            NameCheck.GuardAt = _ => ("장바구니 담기", "link");
            r = RunBatch(ex, "g9", A("{\"op\":\"click\",\"x\":300,\"y\":300,\"guard_names\":true}"), geo: geo);
            Check(Err(r[0]) == "needs_confirm" && (string)r[0]["found_role"] == "link" && ex.PostedCount == p0, "[관문] 링크로 만든 짧은 단추 꼴(장바구니 담기)은 물음");
            NameCheck.GuardAt = _ => ("회원 탈퇴", "button");
            r = RunBatch(ex, "g10", A("{\"op\":\"click\",\"x\":300,\"y\":300,\"guard_names\":true,\"guard_account\":\"탈퇴\"}"), geo: geo);
            Check(Err(r[0]) == "needs_confirm" && ex.PostedCount == p0, "[관문] 이름 없는 탈퇴 단추도 브레인에 물음");
            NameCheck.GuardAt = _ => ("아무 제목 영상", "link");
            r = RunBatch(ex, "s1", A("{\"op\":\"click\",\"x\":300,\"y\":300,\"guard_names\":true,\"guard_strict\":true}"), geo: geo);
            Check(Err(r[0]) == "needs_confirm" && (string)r[0]["found_name"] == "아무 제목 영상" && (string)r[0]["found_role"] == "link" && ex.PostedCount == p0, "[관문] 의심 표시(guard_strict)면 판정 없이 누르지 않고 읽은 이름·종류");
            NameCheck.GuardAt = _ => (null, null);
            r = RunBatch(ex, "s2", A("{\"op\":\"click\",\"x\":300,\"y\":300,\"guard_names\":true,\"guard_strict\":true}"), geo: geo);
            Check(Err(r[0]) == "needs_confirm" && (string)r[0]["found_name"] == "" && (string)r[0]["found_role"] == "unread" && ex.PostedCount == p0, "[관문] 의심 표시 + 못 읽음 → 빈 이름·unread");
            r = RunBatch(ex, "s3", A("{\"op\":\"click\",\"x\":300,\"y\":300,\"guard_names\":true,\"guard_strict\":true,\"guard_ok\":true}"), geo: geo);
            Check(Err(r[0]) == "ok" && ex.PostedCount > p0, "[관문] 의심 표시라도 허락 표시가 있으면 누름");
            p0 = ex.PostedCount;
            r = RunBatch(ex, "g7", A("{\"op\":\"click\",\"x\":300,\"y\":300,\"guard_names\":true}"), geo: geo);
            Check(Err(r[0]) == "ok" && r[0]["name_unread"]?.GetValue<bool>() == true && r[0]["found_name"] == null && ex.PostedCount > p0, "[관문] 못 읽으면 전처럼 누르고 name_unread 만 붙임");
            {
                // 누를 요소의 종류: 단추 안 글 → 단추(이름 없는 단추는 안쪽 글), 카드 링크 → 링크 이름(안쪽 글은 보지 않음), 그 밖 → 자신
                var t1 = UNode.Fake("Text", "저장");
                var b1 = UNode.Fake("Button", "", null, null, null, t1);
                var g1 = UNode.Fake("Group", "구독 저장 결제", null, null, null, b1);
                Check(NameCheck.Target(t1) == ("저장", "button") && NameCheck.Target(b1) == ("저장", "button"), "[관문] 이름 없는 단추는 안쪽 글이 이름, 종류 button");
                var tt = UNode.Fake("Text", "구독자 12만명");
                var card = UNode.Fake("Hyperlink", "김치찌개 만들기 영상", null, null, null, tt);
                Check(NameCheck.Target(tt) == ("김치찌개 만들기 영상", "link"), "[관문] 카드 안 글을 누르면 링크 이름(안쪽 글 아님)");
                Check(NameCheck.Target(UNode.Fake("Text", "댓글 1,234개")) == ("댓글 1,234개", "other"), "[관문] 그 밖은 자신의 이름, 종류 other");
            }
            {
                // 늦어지는 시간: 실제 접근성으로 화면 몇 자리를 읽는다(누르지 않는다).
                var sc = System.Windows.Forms.Screen.PrimaryScreen.Bounds; var ms = new List<double>();
                foreach (var (fx, fy) in new[] { (0.5, 0.5), (0.1, 0.1), (0.9, 0.9), (0.5, 0.02), (0.3, 0.7), (0.5, 0.5) })
                {
                    var t1 = Clock.Now(); NameCheck.Real(new PointF((float)(sc.X + sc.Width * fx), (float)(sc.Y + sc.Height * fy))); ms.Add((Clock.Now() - t1) * 1000);
                }
                Console.WriteLine($"     이름 읽기 ms: {string.Join(",", ms.Select(x => Math.Round(x)))} (상한 {NameCheck.TimeoutMs})");
                Check(ms.Max() <= NameCheck.TimeoutMs + 100, $"[관문] 이름 읽기가 상한 안({Math.Round(ms.Max())}ms ≤ {NameCheck.TimeoutMs}+100)");
            }
            NameGuard.Set(new JsonArray());

            // 6. 눌린 수정키
            var held = "Ctrl";
            Executor.HeldModifiers = () => held;
            Executor.ModWait = 0.3;
            p0 = ex.PostedCount;
            r = RunBatch(ex, "m1", A("{\"op\":\"click\",\"x\":10,\"y\":10}", "{\"op\":\"text\",\"text\":\"ab\"}"), geo: geo);
            Check(r.Count == 2 && r.All(x => Err(x) == Executor.ModHeld && (string)x["held"] == "Ctrl") && ex.PostedCount == p0, "[수정키] 상한까지 눌려 있으면 실행하지 않고 까닭(held)을 돌려줌");
            Task.Delay(120).ContinueWith(_ => held = "");
            r = RunBatch(ex, "m2", A("{\"op\":\"click\",\"x\":10,\"y\":10}"), geo: geo);
            Check(r.Count == 1 && Err(r[0]) == "ok" && ex.PostedCount > p0, "[수정키] 떨어질 때까지 기다린 뒤 실행");
            Executor.HeldModifiers = () => ""; Executor.ModWait = 1.5;
            Check(FinishView.ErrorText(Executor.ModHeld).Contains("눌려") && FinishView.ErrorText("name_mismatch").Contains("이름"), "[수정키·이름] 쉬운 실패 문장");
        }

        // 7. 브라우저 정보
        {
            var g = FrameGeometry.Make("D1", new Rectangle(0, 0, 1920, 1080), 1, 960);   // 프레임 = 화면 ÷ 2
            var left = FrameGeometry.Make("D2", new Rectangle(-1600, -200, 1600, 1000), 1.5, 800);
            Check(BrowserInfo.FrontRect(new Rectangle(-1000, 0, 1200, 600), left)?.ToJsonString() == "[300,100,500,300]",
                  "[스크롤] 음수 원점·배율 1.5·프레임 축소·오른쪽 잘림");
            Check(BrowserInfo.FrontRect(new Rectangle(-100, -200, 1100, 1000), g)?.ToJsonString() == "[0,0,500,400]",
                  "[스크롤] 왼쪽·위쪽 잘림");
            Check(BrowserInfo.FrontRect(g.Bounds, left) == null && BrowserInfo.FrontRect(Rectangle.Empty, g) == null,
                  "[스크롤] 다른 모니터의 창·빈 창 제외");
            uint external = (uint)Environment.ProcessId + 1;
            Check(BrowserInfo.IsContentWindow(external, 0x00000001, "#32770"),
                  "[스크롤] 소유 창이 있는 일반 파일 대화 상자 허용");
            Check(!BrowserInfo.IsContentWindow((uint)Environment.ProcessId, 0, "#32770")
                  && new[] { 0x20, 0x80, 0x08000000 }.All(style => !BrowserInfo.IsContentWindow(external, style, "#32770")),
                  "[스크롤] 자기 창·투명 창·도구 창·비활성 덧그림 제외");
            var inner = UNode.Fake("Edit", "웹 안 입력 칸", "웹 글");
            var docN = UNode.Fake("Document", "페이지", null, new Rectangle(0, 120, 1920, 960), null, inner);
            var tab1 = UNode.Fake("TabItem", "새 탭", null, null, false);
            var tab2 = UNode.Fake("TabItem", "날씨 - 검색", null, null, true);
            var bar = UNode.Fake("Edit", "주소창 및 검색창", "example.com/a");
            var root = UNode.Fake("Window", "크롬", null, null, null, UNode.Fake("Pane", null, null, null, null, UNode.Fake("Tab", null, null, null, null, tab1, tab2), UNode.Fake("ToolBar", null, null, null, null, bar)), docN);
            var b = BrowserInfo.Build("chrome", root, g);
            Check((bool)b["front"] && b["rect"] is JsonArray ra && (int)ra[0] == 0 && (int)ra[1] == 60 && (int)ra[2] == 960 && (int)ra[3] == 480, "[브라우저] 웹 내용 자리(프레임 픽셀)");
            Check((string)b["url"] == "example.com/a", "[브라우저] 주소는 주소 칸 값(웹 안 입력 칸이 아님)");
            Check(b["tabs"] is JsonArray ta && ta.Count == 2 && (string)ta[1]["title"] == "날씨 - 검색" && (bool)ta[1]["active"] && (string)ta[1]["url"] == "example.com/a" && !(bool)ta[0]["active"] && ta[0]["url"] == null, "[브라우저] 탭 막대·활성 탭");
            Check(!(bool)BrowserInfo.Build("notepad", root, g)["front"] && !(bool)BrowserInfo.Build("msedge", null, g)["front"], "[브라우저] 브라우저가 앞에 없으면 front:false");
            Check((bool)BrowserInfo.Build("whale", root, g)["front"] && (bool)BrowserInfo.Build("msedge", root, g)["front"], "[브라우저] 엣지·웨일");
            // 늦을 때(FIX_winlive_1): 과제 화면은 2초까지 기다림, 늦으면 같은 창 5초 안 앞 값, 없으면 front:true + error:timeout
            var (oq, orr) = (BrowserInfo.Quick, BrowserInfo.Root);
            var win = new Rectangle(0, 0, 1200, 800);
            double delay = 0;
            BrowserInfo.Quick = () => ((IntPtr)42, win, "chrome");
            BrowserInfo.Root = _ => { Thread.Sleep((int)(delay * 1000)); return root; };
            JsonObject Run(double d, bool task, out double took) { delay = d; var s0 = Clock.Now(); var v = BrowserInfo.Get(g, task); took = Clock.Now() - s0; return v; }
            BrowserInfo.ClearCache();
            var b1 = Run(0.3, true, out var k1);
            Check(b1["rect"] != null && b1["error"] == null && b1["cached_ms"] == null && k1 < 1.0, "[브라우저] 지연 0.3초: 과제 화면에 붙임");
            var b2 = Run(1.0, true, out var k2);
            Check(b2["rect"] != null && b2["cached_ms"] == null && k2 >= 0.9 && k2 < 1.6, "[브라우저] 지연 1.0초: 2초 안이라 기다려 새 값을 붙임");
            var b3 = Run(3.0, true, out var k3);
            Check(b3["rect"] != null && b3["cached_ms"] != null && k3 < 2.4, "[브라우저] 지연 3.0초: 2초 뒤 같은 창의 앞 값(5초 안)");
            Thread.Sleep(1200);   // 앞 부름이 끝나 앞 값이 새로 남는다
            win = new Rectangle(10, 0, 1200, 800);
            var b4 = Run(3.0, true, out var k4);
            Check((bool)b4["front"] && (string)b4["error"] == "timeout" && b4["rect"] == null, "[브라우저] 창 자리가 바뀌었으면 앞 값을 쓰지 않고 error:timeout");
            Thread.Sleep(3100);
            BrowserInfo.ClearCache();
            var b5 = Run(1.0, false, out var k5);
            Check((string)b5["error"] == "timeout" && k5 < 0.7, "[브라우저] 바뀐 화면 알림(과제 아님)은 0.4초만 기다림");
            BrowserInfo.Quick = () => ((IntPtr)43, win, "notepad");
            var b6 = Run(3.0, true, out var k6);
            Check(!(bool)b6["front"] && k6 < 0.3, "[브라우저] 브라우저가 앞에 없으면 기다리지 않고 front:false");
            Thread.Sleep(1100);
            (BrowserInfo.Quick, BrowserInfo.Root) = (oq, orr);
            BrowserInfo.ClearCache();
            Check(App.WantsBrowser(new HashSet<string> { "browser_info" }, "local") && !App.WantsBrowser(new HashSet<string> { "browser_info" }, "chatgpt") && !App.WantsBrowser(new HashSet<string>(), "local"),
                  "[브라우저] 브레인이 알렸고 로컬 모드일 때만(ChatGPT 모드에는 보내지 않음)");
        }

        // 8. 로컬 모드: 모델 이름·KORMo·서버 끊김
        Check(ServerProbe.IsKormo("KORMo-Web-9B") && !ServerProbe.IsKormo("holo4") && ServerProbe.OkText("KORMo-Web-9B").Contains("브라우저 일만 할 수 있습니다") && ServerProbe.OkText("x").Contains("모델 x"),
              "[로컬] 모델 이름을 보이고 KORMo 면 브라우저 일만 한다고 적음");
        Check(ServerWatch.Message(null, false) == ServerWatch.Down && ServerWatch.Message(true, false) == ServerWatch.Down && ServerWatch.Message(false, false) == null
              && ServerWatch.Message(false, true) == ServerWatch.Up && ServerWatch.Message(true, true) == null && ServerWatch.EverySeconds + 5 < 60, "[로컬] 서버가 끊기면 1분 안에 한 번 알림, 돌아오면 한 번");
        {
            var dir = @"C:\Program Files\hejo"; var sup = @"C:\osd-support";
            var env = new Dictionary<string, string> { ["SystemRoot"] = @"C:\Windows", ["USERPROFILE"] = @"C:\nouser" };
            var lp = BrainProc.MakePlan(new SetupState { Mode = "local", LocalWhere = "server", LocalServer = "http://192.0.2.5:8080/v1", LocalModel = "KORMo-Web-9B", Voice = "text_only" }, dir, sup, null, true, k => env.GetValueOrDefault(k));
            Check(lp.Env.GetValueOrDefault("HEJO_MODEL") == "KORMo-Web-9B" && lp.Env["HEJO_KORMO_ASSETS"].EndsWith(@"brain\hejo\assets\kormo") && lp.Args.Contains("--no-voice"),
                  "[로컬] 브레인에 모델 이름·KORMo 지시문 자리를 넘김(make_planner 가 KORMo 를 고름)");
            var cp = BrainProc.MakePlan(new SetupState { Mode = "chatgpt", Voice = "murdic" }, dir, sup, null, true, k => env.GetValueOrDefault(k));
            Check(!cp.Env.ContainsKey("HEJO_MODEL") && !cp.Env.ContainsKey("OSD_VOICE_MODEL") && !cp.Env.ContainsKey("HF_HUB_OFFLINE") && !cp.Env.ContainsKey("CUDA_PATH") && !cp.Args.Contains("--no-voice"),
                  "[로컬] ChatGPT 모드에는 모델 이름 없음, 받아쓰기는 HF 캐시·CUDA 를 찾지 않음");
            // nano 찾기(가짜 설치 폴더): 세 파일이 크기까지 맞아야 찾음
            var fake = Path.Combine(Path.GetTempPath(), "osd-nano-" + Environment.ProcessId);
            var nd = VoicePlace.ModelDir(fake);
            Directory.CreateDirectory(nd);
            Check(!VoicePlace.Nano(fake), "[받아쓰기] 설치 폴더에 nano 가 없으면 못 찾음");
            foreach (var (name, size) in VoicePlace.ModelFiles) using (var fs = File.Create(Path.Combine(nd, name))) fs.SetLength(name == "vocab.json" ? size - 1 : size);
            Check(!VoicePlace.Nano(fake), "[받아쓰기] 크기가 다른 파일이 있으면 못 찾음");
            using (var fs = File.OpenWrite(Path.Combine(nd, "vocab.json"))) fs.SetLength(VoicePlace.ModelFiles.First(f => f.name == "vocab.json").size);
            Check(VoicePlace.Nano(fake) && nd.EndsWith(@"voice\nano"), "[받아쓰기] <설치 폴더>\\voice\\nano 의 세 파일을 찾음");
            try { Directory.Delete(fake, true); } catch { }
        }
        Check(App.NoVoiceText == "받아쓰기 모델이 없습니다. 두 번 톡톡 눌러 글로 지시하세요", "[받아쓰기] 모델이 없을 때 길게 누르면 보일 글");
    }

    /// `--pause-wav a.wav …`: 맥과 같은 쉼 찾기를 WAV 에 돌려 「이름\t[쉼]\t꼬리\t길이」를 찍는다(win/bench/speech/ref_mac.txt 와 견준다).
    public static int PauseWav(string[] files)
    {
        foreach (var p in files)
        {
            var s = SpeechSignals.ReadWav(p); var f = new PauseFinder(); var e = SpeechSignals.Run(s, f);
            Console.WriteLine($"{Path.GetFileName(p)}\t[{string.Join(", ", e)}]\t{f.LastSpeechEnd}\t{s.Length}");
        }
        return 0;
    }

    /// `--typetest`: 화면 계정에서만. 타이핑 칸을 열고 실제 입력기(한글)로 글을 넣어 Enter 한 번에 보낸 글이 맞는지 본다.
    /// 다른 창은 건드리지 않는다(칸이 맨 앞, 보낸 뒤 돌아갈 창 없음). 결과는 JSON 한 줄.
    public static int TypeTest()
    {
        // (이름, 키들, 기대 글). 키: 글자=VK, "⏎" Enter, "⇧⏎" Shift+Enter, "␣" 스페이스, "HAN"/"ENG" 입력기 한글·영문
        var cases = new (string name, string[] keys, string want)[]
        {
            ("조합 중 Enter 한 번", new[] { "HAN", "r", "P", "t", "k", "s", "r", "l", "⏎" }, "계산기"),
            ("두 낱말·마지막 받침", new[] { "HAN", "r", "P", "t", "k", "s", "r", "l", "␣", "d", "u", "f", "⏎" }, "계산기 열"),
            ("Shift+Enter 줄 바꿈 뒤 한글", new[] { "HAN", "d", "k", "s", "s", "u", "d", "⇧⏎", "g", "k", "⏎" }, "안녕\r\n하"),
            ("조합 없이 Enter", new[] { "HAN", "r", "k", "␣", "⏎" }, "가"),
            ("영문", new[] { "ENG", "a", "b", "c", "⏎" }, "abc"),
        };
        var res = new JsonArray();
        var t = new Thread(() =>
        {
            System.Windows.Forms.Application.EnableVisualStyles();
            var f = new TextAskForm();
            string got = null; var ev = new AutoResetEvent(false);
            f.OnSend = x => { got = x; ev.Set(); };
            f.Shown += (_, _) => Task.Run(() =>
            {
                foreach (var (name, keys, want) in cases)
                {
                    f.Invoke(() => f.Open(IntPtr.Zero));
                    Thread.Sleep(400);
                    got = null;
                    long layout = 0; bool front = false;
                    f.Invoke(() => { layout = (long)N.GetKeyboardLayout(0); front = N.GetForegroundWindow() == f.Handle; });
                    bool aborted = false; bool? hangul = null;
                    foreach (var k in keys)
                    {
                        bool fr = false; f.Invoke(() => fr = N.GetForegroundWindow() == f.Handle);
                        if (!fr) { aborted = true; break; }   // 우리 칸이 맨 앞이 아니면 키를 넣지 않는다(사용자 창 보호)
                        if (k == "HAN" || k == "ENG")
                        {
                            bool wantH = k == "HAN", now = false;
                            f.Invoke(() => now = f.SetHangul(wantH));
                            if (now != wantH) { TypeKey(0x15, false); Thread.Sleep(100); f.Invoke(() => now = f.SetHangul(wantH)); }   // 안 바뀌면 한/영 키
                            hangul = now; Thread.Sleep(100); continue;
                        }
                        if (k == "⏎") TypeKey(0x0D, false);
                        else if (k == "⇧⏎") TypeKey(0x0D, true);
                        else if (k == "␣") TypeKey(0x20, false);
                        else TypeKey(char.ToUpperInvariant(k[0]), char.IsUpper(k[0]));
                        Thread.Sleep(40);
                    }
                    bool sent = !aborted && ev.WaitOne(2000);
                    var r = new JsonObject { ["name"] = name, ["aborted_not_front"] = aborted, ["ok"] = sent && got == want, ["got"] = got, ["want"] = want, ["front"] = front, ["hangul_mode"] = hangul, ["korean_layout"] = TypeLogic.IsKorean((IntPtr)layout) };
                    res.Add(r);
                    if (aborted) break;
                    f.Invoke(() => f.Hide());
                    Thread.Sleep(200);
                }
                f.Invoke(() => { f.OnCloseUnsent = null; f.Dispose(); System.Windows.Forms.Application.ExitThread(); });
            });
            f.Open(IntPtr.Zero);
            System.Windows.Forms.Application.Run();
        });
        t.SetApartmentState(ApartmentState.STA); t.Start();
        if (!t.Join(60000)) res.Add(new JsonObject { ["error"] = "시간 넘김" });
        Console.WriteLine(new JsonObject { ["cases"] = res, ["all_ok"] = res.All(x => (bool?)x["ok"] == true) }.ToJsonString());
        return 0;
    }

    static void TypeKey(int vk, bool shift, bool ext = false)
    {
        var l = new List<N.INPUT>();
        N.INPUT K(int v, bool up) => new() { type = N.INPUT_KEYBOARD, u = new N.InputUnion { ki = new N.KEYBDINPUT { wVk = (ushort)v, wScan = (ushort)(v == 0xA3 ? 0x1D : 0), dwFlags = (up ? N.KEYEVENTF_KEYUP : 0) | (ext ? N.KEYEVENTF_EXTENDEDKEY : 0) } } };
        if (shift) l.Add(K(0x10, false));
        l.Add(K(vk, false)); l.Add(K(vk, true));
        if (shift) l.Add(K(0x10, true));
        N.SendInput((uint)l.Count, l.ToArray(), System.Runtime.InteropServices.Marshal.SizeOf<N.INPUT>());
    }

    /// `--drive-type "<글>"`(화면 시험): 켜진 해조에 말하기 키(오른쪽 Ctrl)를 두 번 톡톡 넣어 타이핑 칸을 열고,
    /// 칸이 맨 앞인 것을 확인한 뒤에만 글자를 넣고 Enter 를 친다. 칸이 안 열리면 아무것도 치지 않고 끝낸다.
    public static int DriveType(string text)
    {
        var o = new JsonObject();
        var before = N.GetForegroundWindow();
        o["front_before_is_osd"] = Tools.Owner(before) == "hejo-win";
        TypeKey(0xA3, false, ext: true); Thread.Sleep(120); TypeKey(0xA3, false, ext: true);
        IntPtr box = IntPtr.Zero; var t0 = Clock.Now();
        while (Clock.Now() - t0 < 3 && box == IntPtr.Zero)
        {
            Thread.Sleep(50);
            var f = N.GetForegroundWindow();
            if (Tools.Owner(f) == "hejo-win" && N.Pid(f) != (uint)Environment.ProcessId) box = f;
        }
        o["box_opened_s"] = box == IntPtr.Zero ? null : Math.Round(Clock.Now() - t0, 2);
        if (box == IntPtr.Zero) { o["typed"] = 0; Console.WriteLine(o.ToJsonString()); return 1; }
        Thread.Sleep(200);
        int typed = 0;
        foreach (var ch in text)
        {
            if (N.GetForegroundWindow() != box) break;
            var ins = new[] {
                new N.INPUT { type = N.INPUT_KEYBOARD, u = new N.InputUnion { ki = new N.KEYBDINPUT { wScan = ch, dwFlags = N.KEYEVENTF_UNICODE } } },
                new N.INPUT { type = N.INPUT_KEYBOARD, u = new N.InputUnion { ki = new N.KEYBDINPUT { wScan = ch, dwFlags = N.KEYEVENTF_UNICODE | N.KEYEVENTF_KEYUP } } } };
            N.SendInput(2, ins, System.Runtime.InteropServices.Marshal.SizeOf<N.INPUT>());
            typed++; Thread.Sleep(25);
        }
        o["typed"] = typed;
        if (typed == text.Length && N.GetForegroundWindow() == box)
        {
            double te = Clock.Now(); TypeKey(0x0D, false); o["enter_t"] = te;
            var t1 = Clock.Now();
            while (Clock.Now() - t1 < 2 && N.GetForegroundWindow() == box) Thread.Sleep(10);
            o["box_left_front_ms"] = Math.Round((Clock.Now() - t1) * 1000);
            o["front_after_is_before"] = N.GetForegroundWindow() == before;
        }
        Console.WriteLine(o.ToJsonString());
        return 0;
    }

    /// `--browser-probe`(화면 시험): 맨 앞 브라우저의 browser 정보와, 웹 내용 안 링크·버튼 몇 개의 이름 확인 결과를 찍는다.
    public static int BrowserProbe()
    {
        var geo = Capture.GeometryOf(Capture.Pick());
        var t0 = Clock.Now(); var b = BrowserInfo.Get(geo); var ms = Math.Round((Clock.Now() - t0) * 1000);
        var o = new JsonObject { ["browser"] = b, ["browser_ms"] = ms, ["proc"] = Tools.Owner(N.GetForegroundWindow()) };
        var items = new JsonArray();
        try
        {
            var root = System.Windows.Automation.AutomationElement.FromHandle(N.GetForegroundWindow());
            var cond = new System.Windows.Automation.OrCondition(
                new System.Windows.Automation.PropertyCondition(System.Windows.Automation.AutomationElement.ControlTypeProperty, System.Windows.Automation.ControlType.Hyperlink),
                new System.Windows.Automation.PropertyCondition(System.Windows.Automation.AutomationElement.ControlTypeProperty, System.Windows.Automation.ControlType.Button));
            var doc = root.FindFirst(System.Windows.Automation.TreeScope.Descendants, new System.Windows.Automation.PropertyCondition(System.Windows.Automation.AutomationElement.ControlTypeProperty, System.Windows.Automation.ControlType.Document));
            var els = (doc ?? root).FindAll(System.Windows.Automation.TreeScope.Descendants, cond);
            foreach (System.Windows.Automation.AutomationElement e in els)
            {
                if (items.Count >= 6) break;
                var r = e.Current.BoundingRectangle; var nm = e.Current.Name;
                if (r.IsEmpty || string.IsNullOrWhiteSpace(nm)) continue;
                var p = new PointF((float)(r.X + r.Width / 2), (float)(r.Y + r.Height / 2));
                var t1 = Clock.Now(); var names = NameCheck.NamesAt(p); var nms = Math.Round((Clock.Now() - t1) * 1000);
                items.Add(new JsonObject { ["kind"] = e.Current.ControlType.ProgrammaticName, ["name"] = NameCheck.Clip(nm, 40), ["found"] = NameCheck.Clip(names.FirstOrDefault() ?? "", 40),
                                           ["same"] = NameCheck.AnySame(nm, names), ["wrong_same"] = NameCheck.AnySame("존재하지않는단추이름", names), ["ms"] = nms });
            }
        }
        catch (Exception e) { o["error"] = e.Message; }
        o["names"] = items;
        // 누르기 직전 이름 확인(FIX_winlive_1 2): 첫 링크 자리에 다른 이름 → 누르지 않음, 같은 이름 → 누름(시험용 창 안에서만)
        if (items.Count > 0 && Tools.Owner(N.GetForegroundWindow()) is "chrome" or "msedge" or "whale")
        {
            try
            {
                var root = System.Windows.Automation.AutomationElement.FromHandle(N.GetForegroundWindow());
                var link = root.FindFirst(System.Windows.Automation.TreeScope.Descendants, new System.Windows.Automation.PropertyCondition(System.Windows.Automation.AutomationElement.ControlTypeProperty, System.Windows.Automation.ControlType.Hyperlink));
                var r = link.Current.BoundingRectangle; var nm = link.Current.Name;
                var fx = (r.X + r.Width / 2 - geo.Bounds.X) * geo.FrameW / geo.Bounds.Width; var fy = (r.Y + r.Height / 2 - geo.Bounds.Y) * geo.FrameH / geo.Bounds.Height;
                var ex = new Executor { PostEvents = true };
                int p0 = ex.PostedCount;
                var bad = RunBatch(ex, "probe1", new JsonArray(new JsonObject { ["op"] = "click", ["x"] = fx, ["y"] = fy, ["expect_name"] = "회원가입" }), geo: geo);
                o["mismatch"] = new JsonObject { ["error"] = bad.FirstOrDefault()?["error"]?.DeepClone(), ["found_name"] = bad.FirstOrDefault()?["found_name"]?.DeepClone(), ["posted"] = ex.PostedCount - p0 };
                var url0 = (string)BrowserInfo.Get(geo)?["url"];
                p0 = ex.PostedCount;
                var good = RunBatch(ex, "probe2", new JsonArray(new JsonObject { ["op"] = "click", ["x"] = fx, ["y"] = fy, ["expect_name"] = nm }), geo: geo);
                Thread.Sleep(2500);
                var url1 = (string)BrowserInfo.Get(geo)?["url"];
                o["same"] = new JsonObject { ["ok"] = good.FirstOrDefault()?["ok"]?.DeepClone(), ["name_check"] = good.FirstOrDefault()?["name_check"]?.DeepClone(), ["posted"] = ex.PostedCount - p0, ["page_changed"] = url0 != url1 };
            }
            catch (Exception e) { o["click_error"] = e.Message; }
        }
        Console.WriteLine(o.ToJsonString());
        return 0;
    }
}
