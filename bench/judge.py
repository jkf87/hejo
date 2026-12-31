"""판정기. 모델의 말이 아니라 따로 읽은 값(손쉬운 사용으로 읽은 표시값, sw_vers)으로 판정한다.
순수 함수는 (ok, 까닭) 을 돌려준다. 읽기 함수는 실제 맥에서만 쓴다."""
from __future__ import annotations
import re, subprocess, time

CALC_EXPECT = 5535
AX_DENIED = "손쉬운 사용 권한 없음(작업반장이 허용해야 함)"


def norm_number(s: str | None):
    if s is None:
        return None
    s = re.sub(r"[\u200e\u200f\u202a-\u202e\s,]", "", s).replace("−", "-")
    try:
        f = float(s)
    except ValueError:
        return None
    return int(f) if f == int(f) else f


def judge_calc(display: str | None, expect: int = CALC_EXPECT, entered: bool | None = None):
    """entered: 이번 실행에서 계산기가 뜬 뒤 숫자를 넣은 동작이 있었는가(None이면 확인 안 함 = 쓰지 말 것)."""
    if entered is False:
        return False, "이번 실행에서 숫자를 넣은 동작이 없음(전에 남은 값을 읽었을 수 있음)"
    if display is None:
        return False, "계산기 표시값을 읽지 못함"
    v = norm_number(display)
    if v is None:
        return False, f"표시값이 숫자가 아님: {display!r}"
    if v != expect:
        return False, f"표시값 {v} ≠ {expect}"
    return True, f"표시값 {v}"


def judge_version(answer: str | None, sw_vers: str, settings_opened: bool):
    if not settings_opened:
        return False, "시스템 설정이 새로 열리지 않음"
    if not answer:
        return False, "답이 비어 있음"
    found = re.findall(r"\d+(?:\.\d+){1,2}", answer)
    # 26.5 와 26.5.0 은 같은 버전으로 본다.
    def key(v): 
        p = v.split("."); p += ["0"] * (3 - len(p)); return tuple(p[:3])
    if not any(key(v) == key(sw_vers) for v in found):
        return False, f"답 속 버전 {found} 에 {sw_vers} 없음"
    return True, f"버전 {sw_vers} 일치, 설정 열림"


# ---- 실제 맥 ----
def sh(*a, timeout=20):
    return subprocess.run(a, capture_output=True, text=True, timeout=timeout)


def running(name: str) -> bool:
    return sh("pgrep", "-x", name).returncode == 0


def sw_vers() -> str:
    return sh("sw_vers", "-productVersion").stdout.strip()


_JXA_DISPLAY = r'''
function walk(e, out) {
  try { var r = e.role(); } catch (x) { return; }
  if (r === "AXStaticText") { try { out.push([e.description(), e.value()]); } catch (x) {} }
  var kids = []; try { kids = e.uiElements(); } catch (x) {}
  for (var i = 0; i < kids.length; i++) walk(kids[i], out);
}
var se = Application("System Events"), p = se.processes.byName("Calculator"), out = [];
p.windows[0].role();  // 권한이 없으면 여기서 오류가 나서 바깥에서 알 수 있다
walk(p.windows[0], out);
JSON.stringify(out);
'''


def read_calc_display():
    """계산기 표시값 문자열. 못 읽으면 (None, 까닭)."""
    r = sh("osascript", "-l", "JavaScript", "-e", _JXA_DISPLAY)
    if r.returncode != 0:
        err = r.stderr.strip()
        return None, (AX_DENIED if any(k in err for k in ("-25211", "-1719", "-1743", "보조 접근", "not allowed", "assistive")) else err[:200])
    import json
    try:
        items = json.loads(r.stdout)
    except ValueError:
        return None, "AX 출력 해석 실패"
    for d, v in items:
        if d and "display" in str(d).lower():
            return str(v), ""
    nums = [str(v) for d, v in items if norm_number(str(v)) is not None]
    return (nums[-1], "") if nums else (None, "표시 글자를 못 찾음")


def quit_app(name: str, wait=8.0):
    sh("osascript", "-e", f'tell application "{name}" to quit')
    end = time.time() + wait
    while time.time() < end and running(name):
        time.sleep(0.3)
    if running(name):
        sh("pkill", "-x", name)  # 이름이 정확히 같은 프로세스만
        time.sleep(0.5)
    return not running(name)


def reset_state():
    """실행 전 초기화. (ok, 로그). 계산기는 켜서 표시값이 5535가 아닌지 보고 지운 뒤 끈다."""
    log = []
    ok = quit_app("System Settings") and quit_app("Calculator")
    log.append(f"설정·계산기 종료 {ok}")
    sh("open", "-a", "Calculator"); time.sleep(1.5)
    disp, why = read_calc_display()
    if disp is None:
        quit_app("Calculator")
        return False, log + [f"계산기 표시값을 못 읽어 초기화 확인 불가: {why}"]
    if norm_number(disp) == CALC_EXPECT:
        sh("osascript", "-e", 'tell application "Calculator" to activate', "-e", 'delay 0.5',
           "-e", 'tell application "System Events" to tell process "Calculator" to keystroke "c"'); time.sleep(0.5)  # c = 지우기, 계산기 앞에 올린 뒤에만
        disp, why = read_calc_display()
    log.append(f"시작 표시값 {disp!r}")
    quit_app("Calculator")
    if disp is None or norm_number(disp) == CALC_EXPECT:
        return False, log + ["5535가 남아 있음"]
    return ok, log


# ---- 실행 기록(runs/<task_id>) 분석: 입력 동작과 마지막 프레임 ----
import json
from pathlib import Path

RUNS = Path.home() / "hejo/runs"
_KEYS = set("0123456789+-*/x=.,") | {"plus", "minus", "enter", "return", "equals"}


def load_events(task_id, runs=None):
    p = Path(runs or RUNS) / task_id / "events.jsonl"
    out = []
    if p.exists():
        for l in p.read_text().splitlines():
            try: out.append(json.loads(l))
            except ValueError: pass
    return out


def entered_numbers(events):
    """계산기가 뜬 뒤 숫자를 넣은 동작이 있었는지 (있음?, 까닭).
    뜬 시각 = 첫 press enter/return이 끝난 시각(스포트라이트로 열기). 없으면 실행 시작부터.
    숫자 동작 = 성공한 text(숫자 포함)·press(숫자·연산 키)·click."""
    ops = {}
    for e in events:
        if e.get("type") == "actions":
            for it in e.get("items", []): ops[it.get("id")] = it
    results = [e for e in events if e.get("type") == "result" and e.get("ok")]
    launch = 0.0
    for r in results:
        it = ops.get(r.get("id"), {})
        if it.get("op") == "press" and str(it.get("key", "")).lower() in ("enter", "return"):
            launch = r.get("t_end") or 0.0; break
    n = 0
    for r in results:
        it = ops.get(r.get("id"), {}); op = it.get("op")
        if (r.get("t_start") or 0) < launch: continue
        if op == "text" and re.search(r"\d", str(it.get("text", ""))): n += 1
        elif op == "press" and str(it.get("key", "")).lower() in _KEYS and str(it.get("key", "")).lower() not in ("enter", "return"): n += 1
        elif op == "press" and str(it.get("key", "")).lower() in ("enter", "return") and n: n += 1
        elif op == "click": n += 1
    return n > 0, f"계산기가 뜬 뒤 숫자 입력 동작 {n}개"


def last_frame(task_id, runs=None):
    """실행의 마지막 프레임 파일 경로(없으면 None)."""
    ev = [e for e in load_events(task_id, runs) if e.get("type") == "frame" and e.get("jpeg_path")]
    for e in reversed(ev):
        p = Path(e["jpeg_path"])
        if not p.is_absolute(): p = Path(runs or RUNS) / task_id / p
        if p.exists(): return p
    d = Path(runs or RUNS) / task_id / "frames"
    fr = sorted(d.glob("*.jpg")) if d.exists() else []
    return fr[-1] if fr else None


def read_display_ocr(task_id, runs=None):
    """(표시값|None, 까닭). 실행 기록의 마지막 프레임에서 계산기 창 안의 표시 줄만 읽는다(calcread).
    전체 화면 OCR은 뒤에 있는 다른 창의 숫자를 고를 수 있어 쓰지 않는다."""
    import calcread
    f = last_frame(task_id, runs)
    if f is None: return None, "프레임이 없음"
    r = calcread.read_calc(f)
    return (r["value"], "") if r["value"] is not None else (None, f"{f.name}: {r['reason']}")


def read_display(task_id, runs=None):
    """(표시값, 까닭, 읽은 방법). 손쉬운 사용이 되면 그것으로, 안 되면 마지막 프레임 OCR."""
    v, why = read_calc_display()
    if v is not None: return v, "", "손쉬운 사용"
    v2, why2 = read_display_ocr(task_id, runs) if task_id else (None, "task_id 없음")
    return v2, (why2 if v2 is None else ""), "OCR(마지막 프레임)"


def reset_by_brain(run_task, runs=None):
    """손쉬운 사용이 안 될 때의 초기화: 브레인에 AC를 시키고 마지막 프레임 OCR로 0 확인.
    run_task(payload)->(task_id, finish). 반환 (ok, 로그, reset_task_id). 이 실행은 측정 횟수에 안 넣는다."""
    quit_app("System Settings")
    sh("open", "-a", "Calculator"); time.sleep(1.5)
    try:
        tid, fin = run_task({"text": "계산기에서 AC를 눌러 0으로 지워 줘."})
    except OSError as e:
        return False, [f"초기화 지시 실패: {e}"], None
    if "stopped by user" in str(fin.get("error", "")):
        return False, ["사용자가 멈춤"], tid
    import calcread
    f = last_frame(tid, runs)
    if f is None: return False, ["초기화 확인 불가: 프레임이 없음"], tid
    rc = calcread.reset_check(f)
    if not rc["cleared"]: return False, [f"초기화 확인 불가({f.name}): {rc['reason']}"], tid
    return True, [f"브레인 AC → 표시 줄 0 확인({rc['reason']})"], tid


def ax_available() -> bool:
    """손쉬운 사용으로 UI를 읽을 수 있는가(Finder 메뉴바 역할 읽기). 권한 창은 건드리지 않는다."""
    r = sh("osascript", "-e", 'tell application "System Events" to tell process "Finder" to get role of menu bar 1')
    return r.returncode == 0


def last_frame_info(task_id, runs=None):
    """마지막 프레임이 finish보다 앞선지 따진다. (경로|None, 프레임 시각, finish 시각, 앞선 초, 설명)
    브레인 기록의 마지막 프레임이 finish보다 앞서면 실행이 끝난 뒤의 화면이 아니다 — 결과에 그렇게 적는다."""
    ev = load_events(task_id, runs)
    f = last_frame(task_id, runs)
    if f is None: return None, None, None, None, "프레임이 없음"
    ft = next((e.get("t") for e in reversed(ev) if e.get("type") == "frame" and e.get("jpeg_path") and Path(e["jpeg_path"]).name == f.name), None)
    fin = next((e.get("t_log") for e in reversed(ev) if e.get("type") == "finish"), None)
    if ft is None or fin is None: return f, ft, fin, None, "프레임·finish 시각을 몰라 앞섬 여부를 모름"
    lag = round(fin - ft, 2)
    return f, ft, fin, lag, (f"마지막 프레임({f.name})이 finish보다 {lag}초 앞섬(끝난 뒤 화면 아님)" if lag > 0.05 else f"마지막 프레임({f.name})이 finish 이후")


# ---- 화면 잠김 확인(새 권한 없음). 시험에서는 judge.screen_state를 갈아 끼운다 ----
LOCKED_BIN = Path(__file__).resolve().parent / "tools" / "locked"


def screen_state() -> str:
    """"locked" | "unlocked" | "unknown". CGSessionCopyCurrentDictionary()의 CGSSessionScreenIsLocked를 읽는다.
    도구가 없으면 컴파일하고, 실패하거나 이상한 출력이면 unknown(= 모름 → 재지 않는다)."""
    try:
        if not LOCKED_BIN.exists():
            r = subprocess.run(["swiftc", "-O", str(LOCKED_BIN.with_suffix(".swift")), "-o", str(LOCKED_BIN)], capture_output=True, text=True, timeout=300)
            if r.returncode != 0: return "unknown"
        r = subprocess.run([str(LOCKED_BIN)], capture_output=True, text=True, timeout=10)
        out = r.stdout.strip()
        return out if r.returncode == 0 and out in ("locked", "unlocked") else "unknown"
    except Exception:
        return "unknown"
