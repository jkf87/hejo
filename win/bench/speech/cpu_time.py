"""CPU 받아쓰기 시간 재기: python -s cpu_time.py <묶음> <wav 폴더>. OSD_VOICE_DEVICE=cpu 로 부른다."""
import json, os, sys, time, platform
S, D = sys.argv[1], sys.argv[2]
sys.path[:0] = [os.path.join(S, "brain"), os.path.join(S, "voice", "win")]
import hejo_voice_win as v
t0 = time.perf_counter(); v.warmup(); load = round((time.perf_counter() - t0) * 1000)
out = {"device": v.device, "load_ms": load, "model": os.environ.get("OSD_VOICE_MODEL") or "murdic small", "runs": []}
for f in sorted(x for x in os.listdir(D) if x.endswith(".wav")):
    for rep in range(3):
        r = v.transcribe(os.path.join(D, f))
        out["runs"].append({"file": f, "rep": rep, "ms": r["ms"], "text": r["text"]})
import ctranslate2
out["cpu_threads"] = os.cpu_count(); out["ct2"] = ctranslate2.__version__
print(json.dumps(out, ensure_ascii=False))
