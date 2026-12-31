"""실제 import + 합성 음성 시험. `python3 tests/test_voice.py` (모델 로드 때문에 처음 한 번 오래 걸린다)."""
import subprocess, sys, tempfile, wave, array, pathlib, time
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from hejo_voice import transcribe, check_wav, VoiceError, warmup  # 실제 import 한 줄

def synth(text, out):
    d = pathlib.Path(out).parent
    aiff = d / "s.aiff"
    subprocess.run(["say", "-v", "Yuna", "-o", str(aiff), text], check=True)
    subprocess.run(["afconvert", "-f", "WAVE", "-d", "LEI16@16000", "-c", "1", str(aiff), str(out)], check=True)
    return check_wav(out)  # 길이·최댓값부터 검사

def main():
    d = pathlib.Path(tempfile.mkdtemp())
    # 1) 빈 음성은 걸러진다
    z = d / "zero.wav"
    with wave.open(str(z), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); w.writeframes(b"\0\0" * 16000)
    try: check_wav(z); raise SystemExit("FAIL: 무음 통과")
    except VoiceError as e: print("ok 무음 거절:", e)
    # 2) 합성 + 전사
    wav = d / "calc.wav"
    info = synth("계산기를 열어서 백이십삼 곱하기 사십오를 계산해 줘", wav)
    print("합성", info)
    assert info["seconds"] > 1.0 and info["peak"] > 0.05
    print("load_ms", round(warmup()))
    r = transcribe(wav); print(r)
    assert "계산기" in r["text"], r
    t = time.perf_counter(); r2 = transcribe(wav); print("두 번째", r2, "ms", round((time.perf_counter()-t)*1000))
    assert r2["ms"] < 20000
    print("PASS")

if __name__ == "__main__":
    main()
