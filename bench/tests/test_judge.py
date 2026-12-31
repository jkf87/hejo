"""판정기·통계·내보내기 시험. `python3 bench/tests/test_judge.py` (화면 조작 없음, 1초 안)."""
import json, sys, tempfile, pathlib
B = pathlib.Path(__file__).resolve().parents[1]; sys.path.insert(0, str(B))
import judge, passk

def expect(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond: sys.exit(1)

# 계산기: 맞는 값은 통과, 일부러 틀린 값은 실패
expect(judge.judge_calc("5535")[0], "5535 통과")
expect(judge.judge_calc("5,535")[0], "5,535 통과")
expect(judge.judge_calc("\u200e5,535")[0], "방향 표시 낀 5,535 통과")
expect(not judge.judge_calc("5534")[0], "5534 실패")
expect(not judge.judge_calc("55350")[0], "55350 실패")
expect(not judge.judge_calc("0")[0], "0 실패")
expect(not judge.judge_calc(None)[0], "못 읽음 실패")
expect(not judge.judge_calc("오류")[0], "숫자 아님 실패")
expect(not judge.judge_calc("5535", entered=False)[0] and judge.judge_calc("5535", entered=True)[0], "5535여도 입력 동작 없음이면 실패")
# 버전
expect(judge.judge_version("macOS 26.5 입니다", "26.5", True)[0], "버전 일치+설정 열림 통과")
expect(judge.judge_version("버전은 26.5.0", "26.5", True)[0], "26.5.0 = 26.5")
expect(not judge.judge_version("macOS 26.4 입니다", "26.5", True)[0], "다른 버전 실패")
expect(not judge.judge_version("macOS 26.5 입니다", "26.5", False)[0], "설정을 안 연 경우 실패(답은 맞음)")
expect(not judge.judge_version("", "26.5", True)[0], "빈 답 실패")
expect(not judge.judge_version("26.50 입니다", "26.5", True)[0], "26.50 ≠ 26.5")
# Pass^k
expect(passk.pass_stats([True]*5) == {"k":5,"ran":5,"n_pass":5,"pass_hat_k":1,"pass_at_k":1,"rate":1.0}, "5/5 → Pass^5=1")
s = passk.pass_stats([True,True,False,True,True]); expect(s["pass_hat_k"]==0 and s["pass_at_k"]==1 and s["n_pass"]==4, "4/5 → Pass^5=0, pass@5=1")
s = passk.pass_stats([False]*5); expect(s["pass_at_k"]==0, "0/5 → pass@5=0")
# 내보내기: 가짜 run 폴더, 그림은 올라가지 않아야 한다
if (B / "export.py").is_file():
    import export
    d = pathlib.Path(tempfile.mkdtemp()); export.RUNS = d
    (d/"t1").mkdir()
    (d/"t1/summary.json").write_text(json.dumps({"task_id":"t1","text":"계산","t_start":100.0,"t_end":110.0,"answer":"5535","actions":2,"model_calls":2,"tokens":900,"stt_ms":300}))
    ev = [{"type":"actions","items":[{"id":1,"op":"hotkey","keys":["cmd","space"]},{"id":2,"op":"text","text":"계산기"}]},
          {"type":"frame","jpeg_path":"x.jpg","jpeg_b64":"AAAA"},
          {"type":"result","id":1,"ok":True,"t_start":101.0,"t_end":101.2},{"type":"result","id":2,"ok":False,"t_start":102.0,"t_end":102.5,"error":"x"}]
    (d/"t1/events.jsonl").write_text("\n".join(json.dumps(e) for e in ev))
    rp = d/"res.json"; rp.write_text(json.dumps({"macos":"26.5","tasks":{"calc":{"runs":[{"i":0,"task_id":"t1","input":"글 입력","ok":True,"judge":"표시값 5535","read_value":"5535"}]}}}))
    sp = export.build_spans(rp)
    expect(len(sp)==3 and sp[0]["parent"] is None and sp[1]["attrs"]["tool.name"]=="hotkey", "스팬 3개(루트 1 + 동작 2)")
    expect(sp[2]["attrs"]["output.value"].startswith("fail"), "실패한 동작은 fail로 기록")
    expect("jpeg_b64" not in json.dumps(sp) and "AAAA" not in json.dumps(sp), "그림 데이터가 스팬에 없음")
    expect(abs(sp[0]["end"]-sp[0]["start"]-10)<1e-6, "루트 시간 10초")
else:
    print("SKIP 공개본에는 내보내기 도구가 없습니다.")
# 서식 표
md = passk.table({"tasks":{"calc":{"input_mode":"글 입력","stats":s,"runs":[{"i":0,"ok":False,"fail":"x"}]}}}); expect("| 1 | 실패 |" in md, "표 출력")
print("ALL PASS")
