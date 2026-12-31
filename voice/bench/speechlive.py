"""TASK_speechlive 시간 재기: 「마지막 말소리 → 최종 글」을 전(키를 뗀 뒤 전체 받아쓰기)과 후(말하는 도중 미리 받아쓰기)로 잰다.

`say`(Yuna)로 만든 한국어 문장 WAV 를 앱 흘려 넣기 모드(hejo --feed-bench)가 실제 속도로 보내고,
이 스크립트 안의 브레인(실제 받아쓰기, 가짜 플래너)이 accepted 를 내는 시각을 control 연결로 받는다.
마이크·화면·켜져 있는 앱은 쓰지 않는다.

uv run --offline python ../voice/bench/speechlive.py <앱 바이너리> <출력 폴더> [반복=3]
"""
import asyncio
import json
import os
import statistics
import subprocess
import sys
import time
import wave
from pathlib import Path

SENTENCES = [
    "크롬 열어서 오늘 날씨 찾아 줘",
    "메모 앱 열고 [[slnc 500]] 장보기 목록 써 줘",
    "계산기 열어 줘",
    "유튜브에서 고양이 영상 틀어 줘",
    "파인더에서 다운로드 폴더 열어 줘",
    "크롬 열고 [[slnc 600]] 그다음에 네이버 들어가 줘",
    "캘린더에 내일 오후 세 시 회의 넣어 줘",
    "이 창 닫아 줘",
    "사파리에서 [[slnc 400]] 서울 맛집 검색해 줘",
    "음악 앱 열어서 재생 눌러 줘",
]
RELEASES = [0.2, 0.4, 0.7]


def make_wavs(out: Path) -> list[Path]:
    """say → 16kHz 모노 → 끝의 조용한 부분을 잘라 마지막 말소리에서 끝나게 한다. 길이·최댓값을 먼저 본다."""
    import array
    paths = []
    for i, s in enumerate(SENTENCES):
        aiff, raw, wav = out / f"s{i}.aiff", out / f"s{i}_raw.wav", out / f"s{i}.wav"
        subprocess.run(["say", "-v", "Yuna", "-o", str(aiff), s], check=True)
        subprocess.run(["afconvert", "-f", "WAVE", "-d", "LEI16@16000", "-c", "1", str(aiff), str(raw)], check=True)
        with wave.open(str(raw)) as w:
            a = array.array("h", w.readframes(w.getnframes()))
        peak = max((abs(x) for x in a), default=0)
        if len(a) < 8000 or peak < 1000:
            raise SystemExit(f"say 결과가 비었다: {s!r} 길이 {len(a)} 최댓값 {peak}")
        end = len(a)
        while end > 0 and max(abs(x) for x in a[max(0, end - 160):end]) < peak * 0.03:   # 10ms 단위로 끝 조용함 자르기
            end -= 160
        with wave.open(str(wav), "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000)
            w.writeframes(a[:end].tobytes())
        aiff.unlink(); raw.unlink()
        paths.append(wav)
    return paths


class FakePlanner:
    def __init__(self, **kw):
        pass

    def prefetch(self, frame):
        pass

    def prepare(self, text, frame):
        pass

    def drop_prepared(self):
        pass

    def plan(self, *a, **k):
        raise RuntimeError("bench")

    def close(self):
        pass


async def main(app: str, out: Path, reps: int):
    out.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("HEJO_SOCK", str(out / "b.sock"))
    os.environ.setdefault("HEJO_RUNS", str(out / "runs"))
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "brain" / "src"))
    from hejo import voice
    from hejo.protocol import decode, encode, sock_path
    from hejo.server import Brain, Limits

    wavs = make_wavs(out)
    calls = []

    def transcribe(path):
        t0 = time.time()
        r = voice.transcribe(path)
        calls.append({"path": Path(path).name, "t0": t0, "t1": time.time(), "text": r.get("text", "")})
        return r

    brain = Brain(FakePlanner, Limits(frame_wait=0.2, result_wait=1, confirm_wait=0.3, settle_delay=0.02, settle_max=0.1),
                  transcribe)
    brain.talk_down = voice.talk_down
    await brain.start()
    r, w = await asyncio.open_unix_connection(str(sock_path()))
    w.write(encode({"type": "hello", "role": "control", "v": 1}))
    await w.drain()
    accepted: list[dict] = []

    async def reader():
        while True:
            line = await r.readline()
            if not line:
                return
            m = decode(line)
            if m and m.get("type") == "accepted":
                accepted.append({**m, "t": time.time()})
    rt = asyncio.create_task(reader())
    transcribe(str(wavs[0]))   # 엔진 데우기(재지 않는다)
    rows = []
    rawf = open(out / "raw.jsonl", "w")
    for rep in range(reps):
        for si, wav in enumerate(wavs):
            for rel in RELEASES:
                for mode in ("before", "after"):
                    n_acc, n_calls = len(accepted), len(calls)
                    p = await asyncio.create_subprocess_exec(
                        app, "--feed-bench", str(sock_path()), str(wav), str(rel), "1" if mode == "after" else "0",
                        str(out / "audio"), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
                    so, _ = await asyncio.wait_for(p.communicate(), 60)
                    feed = json.loads(so.decode().strip().splitlines()[-1])
                    for _ in range(100):
                        if len(accepted) > n_acc:
                            break
                        await asyncio.sleep(0.02)
                    acc = accepted[n_acc] if len(accepted) > n_acc else None
                    mine = calls[n_calls:]
                    row = {"rep": rep, "s": si, "release": rel, "mode": mode,
                           "latency": round(acc["t"] - feed["t_speech_end"], 3) if acc else None,
                           "after_release": round(acc["t"] - feed["t_release"], 3) if acc else None,
                           "text": acc["text"] if acc else None,
                           "reused": mode == "after" and not any(c["path"].startswith("talk_") for c in mine),
                           "partials": len(feed.get("pauses", [])), "stt_calls": [c["path"] for c in mine],
                           # 마지막 말소리 기준 초: 쉼을 찾은 때, 받아쓰기 시작·끝
                           "pause_at": [round(x[2] - feed["t_speech_end"], 3) for x in feed.get("pauses", [])],
                           "stt": [[c["path"][:7], round(c["t0"] - feed["t_speech_end"], 3), round(c["t1"] - feed["t_speech_end"], 3)] for c in mine]}
                    rows.append(row)
                    rawf.write(json.dumps(row, ensure_ascii=False) + "\n"); rawf.flush()
                    print(json.dumps(row, ensure_ascii=False), flush=True)
                    await asyncio.sleep(0.3)
    rt.cancel()
    w.close()
    await brain.close()
    summarize(rows, out)


def summarize(rows, out: Path):
    lines = ["| 키를 뗀 때(말 끝 뒤) | 전 중앙값(초) | 후 중앙값(초) | 줄어든 값 | 후에서 미리 받은 글을 쓴 비율 | 횟수 |", "|---|---|---|---|---|---|"]
    for rel in RELEASES:
        b = [x["latency"] for x in rows if x["release"] == rel and x["mode"] == "before" and x["latency"] is not None]
        a = [x["latency"] for x in rows if x["release"] == rel and x["mode"] == "after" and x["latency"] is not None]
        ru = [x["reused"] for x in rows if x["release"] == rel and x["mode"] == "after"]
        if b and a:
            mb, ma = statistics.median(b), statistics.median(a)
            lines.append(f"| {rel} | {mb:.2f} | {ma:.2f} | {mb - ma:.2f} | {sum(ru)}/{len(ru)} | {len(b)}+{len(a)} |")
    same = tot = 0
    for x in rows:
        if x["mode"] != "after":
            continue
        y = next((z for z in rows if z["mode"] == "before" and z["rep"] == x["rep"] and z["s"] == x["s"] and z["release"] == x["release"]), None)
        if y and x["text"] is not None and y["text"] is not None:
            tot += 1
            same += x["text"] == y["text"]
    lines.append("")
    lines.append(f"최종 글이 전과 같은 비율: {same}/{tot}")
    (out / "summary.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1], Path(sys.argv[2]), int(sys.argv[3]) if len(sys.argv) > 3 else 3))
