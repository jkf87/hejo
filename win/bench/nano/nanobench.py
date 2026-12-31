"""nano 받아쓰기 재기(CPU). 깔린 앱(또는 묶음 폴더)의 파이썬으로 부른다. 소리·글은 이 PC 밖으로 보내지 않는다.
  python -s nanobench.py <앱 폴더> <wav 폴더> <결과 jsonl> [스레드=엔진 기본]
앱 폴더의 voice\\nano 모델과 voice\\win 코드를 쓴다. 50초가 지나면 새 파일을 시작하지 않는다(한 번에 1분 안쪽).
우선순위는 「보통 아래」. 이미 한 파일은 건너뛴다. 첫 줄에 올리기 시간, 줄마다 파일·시간·글·길·메모리 최댓값."""
import ctypes, glob, json, os, sys, time
T0 = time.perf_counter()
k32 = ctypes.windll.kernel32
k32.GetCurrentProcess.restype = ctypes.c_void_p
k32.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
k32.SetPriorityClass(k32.GetCurrentProcess(), 0x4000)   # BELOW_NORMAL
app, D, out_path = sys.argv[1], sys.argv[2], sys.argv[3]
if len(sys.argv) > 4:
    os.environ["OSD_VOICE_THREADS"] = sys.argv[4]
os.environ["OSD_NANO_DIR"] = os.path.join(app, "voice", "nano")
sys.path[:0] = [os.path.join(app, "voice", "win"), os.path.join(app, "voice")]


class PMC(ctypes.Structure):
    _fields_ = [("cb", ctypes.c_ulong), ("PageFaultCount", ctypes.c_ulong)] + [(k, ctypes.c_size_t) for k in (
        "PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage", "QuotaPagedPoolUsage",
        "QuotaPeakNonPagedPoolUsage", "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage")]


def mem():
    c = PMC(); c.cb = ctypes.sizeof(PMC)
    k32.K32GetProcessMemoryInfo(ctypes.c_void_p(k32.GetCurrentProcess()), ctypes.byref(c), c.cb)
    return round(c.PeakWorkingSetSize / 2**20), round(c.PeakPagefileUsage / 2**20)


done = set()
if os.path.exists(out_path):
    done = {json.loads(l).get("file") for l in open(out_path, encoding="utf-8") if l.strip()}
files = [f for f in sorted(glob.glob(os.path.join(D, "*.wav"))) if os.path.basename(f) not in done]
if not files:
    print("남은 일 0"); sys.exit(0)
m0 = mem()
t = time.perf_counter()
from murdic_win.engine import Pipeline
from nano_win import NanoEngine
eng = NanoEngine(); eng.warm()
pipe = Pipeline(engine=eng, preset="none")
load_ms = round((time.perf_counter() - t) * 1000)
with open(out_path, "a", encoding="utf-8") as out:
    out.write(json.dumps({"file": None, "load_ms": load_ms, "threads": eng.threads, "mem_start_mb": m0[0], "mem_after_load_mb": mem()[0]}) + "\n")
    n = 0
    for f in files:
        if time.perf_counter() - T0 > 50:
            break
        t = time.perf_counter()
        try:
            r = pipe.run(f); text, route, err = r["text"], r["route"], ""
        except Exception as e:
            text, route, err = "", "error", str(e)[:200]
        ms = round((time.perf_counter() - t) * 1000)
        ws, pf = mem()
        out.write(json.dumps({"file": os.path.basename(f), "ms": ms, "text": text, "route": route, "err": err,
                              "peak_ws_mb": ws, "peak_commit_mb": pf}, ensure_ascii=False) + "\n")
        out.flush(); n += 1
print(f"올리기 {load_ms}ms 스레드 {eng.threads} 파일 {n}개 남음 {len(files) - n} 메모리 최댓값 {mem()[0]}MB")
