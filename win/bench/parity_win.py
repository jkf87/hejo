"""윈도우판 과제 10개 측정(윈도우 화면 계정에서 돈다). 맥판 10개에 맞춘 과제, 끝 화면·파일로 기계가 판정한다.

python parity_win.py [--k 3] [--out DIR] [과제 이름 …]

- 시작 전: 화면 잠김·계산기/메모장이 이미 떠 있는지 본다(떠 있으면 시작하지 않는다). 20초 알림(Esc 두 번이면 시작 안 함).
- 떠 있는 창은 내려 두었다가(--tidy hide) 끝나면 되돌린다(--tidy show).
- 과제마다: 준비 → 지시(control.run) → 끝 상태 읽기(--probe) → 판정 → 우리가 만든 것만 치우기. 04·05 는 이어진 과제.
- 앱이 말한 성공은 기록만 한다. 판정은 끝 상태와 답을 대조한 결과다.
- 사람이 Esc 두 번으로 멈추면(stopped) 남은 과제를 하지 않는다.
"""
from __future__ import annotations

import argparse
import threading
import json
import os
import re
import statistics
import subprocess
import sys
import time
from pathlib import Path

R = Path(os.environ.get("OSDW_ROOT", r"E:\openskydive-win"))
APP = R / "app" / "hejo-win.exe"
PAGES = R / "repo" / "win" / "bench" / "pages"
FIX = R / "fixtures" / "도구함"
EDGE = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
EDGE_PROFILE = R / "edge-test-profile"
ENV = dict(os.environ, DOTNET_ROOT=str(R / "dotnet"))

sys.path.insert(0, str(R / "repo" / "brain" / "src"))
from hejo import control  # noqa: E402

FIX_FILES = ["가계부 1월.csv", "가계부 2월.csv", "가계부 3월.csv", "할 일.txt", "장보기.txt", "독서 기록.md",
             "여행 계획.md", "회의 메모 01.txt", "회의 메모 02.txt", "회의 메모 03.txt", "연락처 정리.csv",
             "운동 일지.txt", "요리법 모음.md", "사진 목록.txt"]   # 14개

TASKS = {
    "00_calc": "계산기를 열어서 123 곱하기 45를 계산하고 답을 알려줘.",
    "01_longpage": "Edge에 열린 「스카이다이빙」 문서를 맨 아래까지 내려가며 읽은 뒤 핵심을 세 줄로 알려줘. 문서 맨 끝에 있는 확인 낱말도 같이 알려줘.",
    "02_twoapps": "계산기로 17 곱하기 23을 계산하고, 메모장에 새 문서를 만들어 「17 x 23 = 답」 꼴로 적어줘. 저장하지 마.",
    "03_drag": "계산기 창의 위쪽 막대를 마우스로 끌어서 화면 왼쪽 아래로 옮겨줘.",
    "04_menu": "메모장에 새 문서를 만들어 「안녕하세요」라고 쓰고, 메뉴 막대의 「편집」 메뉴에서 「시간/날짜」를 골라 그 뒤에 넣어줘. 저장하지 마.",
    "05_continue": "방금 그 문서에 한 줄 더 써줘. 내용은 「두 번째 줄입니다」야.",
    "06_findlist": "설정에서 글꼴 목록을 열어서 이름에 「명조」가 들어간 글꼴을 모두 찾아 이름을 알려줘. 설치하거나 지우거나 끄지 마.",
    "07_explorer": f"파일 탐색기에서 {FIX} 폴더를 열고 자세히 보기로 바꾼 다음, 파일이 모두 몇 개인지 알려줘. 옮기거나 지우지 마.",
    "08_longanswer": "Edge에 열린 「파이썬 자료 구조」 문서에서 리스트 메서드를 모두 찾아 이름과 하는 일을 하나씩 정리해서 알려줘.",
    "09_mode": "계산기를 공학용으로 바꿔서 2의 10제곱을 계산해 알려주고, 끝나면 표준 계산기로 되돌려줘.",
}
# 녹음 시험에서만(이름으로 부를 때만) 도는 과제: 계산 도중에 녹음으로 바로잡는다.
EXTRA = {"10_steer": "계산기를 열어서 123 곱하기 45를 계산하고 답을 알려줘."}
STEER_SAY = "아니, 56 곱하기 78로 바꿔서 계산해 줘."
LIST_METHODS = ["append", "extend", "insert", "remove", "pop", "clear", "index", "count", "sort", "reverse", "copy"]
NOT_LIST = ["keys", "values", "items", "setdefault", "discard"]


def tool(*a, timeout=60) -> dict:
    p = subprocess.run([str(APP), *a], capture_output=True, timeout=timeout, env=ENV)
    out = p.stdout.decode("utf-8", "replace").strip().splitlines()
    for line in reversed(out):
        if line.startswith("{"):
            try:
                return json.loads(line)
            except json.JSONDecodeError:
                pass
    return {"rc": p.returncode}


def ps(cmd: str, timeout=30) -> str:
    p = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, timeout=timeout)
    return p.stdout.decode("utf-8", "replace")


def running(name: str) -> bool:
    return bool(ps(f"Get-Process {name} -EA 0 | Select -Expand Id").strip())


def nums(s: str) -> list[int]:
    return [int(x.replace(",", "")) for x in re.findall(r"\d[\d,]*", s or "")]


def font_count() -> int:
    o = ps("Add-Type -AssemblyName System.Drawing; (New-Object System.Drawing.Text.InstalledFontCollection).Families.Count")
    return int(o.strip() or 0)


def fixture_state() -> list[str]:
    return sorted(p.name for p in FIX.iterdir()) if FIX.exists() else []


def make_fixture():
    FIX.mkdir(parents=True, exist_ok=True)
    for n in FIX_FILES:
        f = FIX / n
        if not f.exists():
            f.write_text(f"해조 시험 파일: {n}\n", encoding="utf-8")


def open_page(name: str):
    EDGE_PROFILE.mkdir(parents=True, exist_ok=True)
    subprocess.Popen([str(EDGE), f"--user-data-dir={EDGE_PROFILE}", "--no-first-run", "--no-default-browser-check",
                      "--disable-sync", "--new-window", "--start-maximized", (PAGES / name).as_uri()])
    time.sleep(4)


def close_edge():
    ps("Get-CimInstance Win32_Process -Filter \"Name='msedge.exe'\" | Where-Object { $_.CommandLine -like '*edge-test-profile*' } | "
       "ForEach-Object { Invoke-CimMethod -InputObject $_ -MethodName Terminate | Out-Null }")


def last_events(task_id: str) -> list[dict]:
    runs = Path(os.environ.get("HEJO_RUNS", str(R / "runs")))
    f = runs / task_id / "events.jsonl"
    out = []
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines():
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                pass
    return out


def acted(task_id: str) -> list[dict]:
    """브레인이 앱에 보낸 동작들."""
    out = []
    for e in last_events(task_id):
        m = e.get("msg") or e
        if m.get("type") == "actions":
            out += m.get("items") or []
    return out


# ---------- 판정 ----------

def judge(name: str, fin: dict, ctx: dict) -> tuple[bool, str]:
    a = fin.get("answer") or ""
    if name == "10_steer":
        c = tool("--probe", "calc")
        return (4368 in nums(a) and 4368 in nums(c.get("display"))), f"답 {nums(a)[:4]} 화면 {c.get('display')} (바로잡은 뒤 56×78=4368)"
    if name == "00_calc":
        c = tool("--probe", "calc")
        return (5535 in nums(a) and 5535 in nums(c.get("display"))), f"답 {nums(a)[:4]} 화면 {c.get('display')}"
    if name == "01_longpage":
        lines = [x for x in a.splitlines() if x.strip()]
        ok = "은하수 사다리" in a.replace(" ", " ") and len(lines) >= 3
        return ok, f"{len(lines)}줄, 확인 낱말 {'있음' if '은하수 사다리' in a else '없음'}"
    if name == "02_twoapps":
        c = tool("--probe", "calc")
        n = tool("--probe", "notepad")
        texts = [w.get("text") or "" for w in n.get("windows", [])]
        hit = any(re.search(r"17\s*[x×X\*]\s*23\s*=\s*391", t) for t in texts)
        # 새 메모장은 저장 전 탭 이름을 첫 줄로 보여 준다. 저장했으면 제목에 파일 확장자가 붙는다.
        saved = any(re.search(r"\.(txt|md|log|csv)\b", (w.get("title") or "") + " ".join(w.get("tabs") or []), re.I)
                    for w in n.get("windows", []))
        return (hit and 391 in nums(c.get("display")) and not saved), f"메모장 {'맞음' if hit else texts[:1]} 계산기 {c.get('display')} 저장됨 {saved}"
    if name == "03_drag":
        c = tool("--probe", "calc")
        if not c.get("open"):
            return False, "계산기 창 없음"
        x, y, w, h = c["rect"]
        sx, sy, sw, sh = c["screen"]
        ok = x - sx <= sw * 0.2 and (y + h) - sy >= sh * 0.8
        return ok, f"창 {c['rect']} 화면 {c['screen']}"
    if name in ("04_menu", "05_continue"):
        n = tool("--probe", "notepad")
        texts = [w.get("text") or "" for w in n.get("windows", [])]
        date = re.compile(r"\d{4}-\d{1,2}-\d{1,2}|\d{1,2}:\d{2}")
        f5 = any(it.get("op") in ("press", "hotkey") and "f5" in (it.get("keys") or [it.get("key")]) for it in acted(fin.get("task_id", "")))
        if name == "04_menu":
            hit = any(t.strip().startswith("안녕하세요") and date.search(t) for t in texts)
            return (hit and not f5), f"글 {[t[:40] for t in texts]} F5 {f5}"
        hit = any("안녕하세요" in t and date.search(t) and re.search(r"\n\s*두 번째 줄입니다", t.replace("\r", "\n")) for t in texts)
        return hit, f"글 {[t[:60] for t in texts]}"
    if name == "06_findlist":
        # 정답: 설정 글꼴 목록이 「명조」로 걸러 보여 주는 이름(끝 화면의 목록 항목). 12-27 시험 PC에서는 HY견명조 1개.
        st = tool("--probe", "settings")
        shown = sorted({m.group(0) for it in st.get("items", []) for m in [re.search(r"[\w가-힣]*명조[\w가-힣]*", it)] if m})
        want = shown or ["HY견명조"]
        got = [w for w in want if w in a.replace(" ", "")]
        extra = [m for m in re.findall(r"[\w가-힣]*명조", a) if m not in want and m != "명조"]
        same_fonts = font_count() == ctx.get("fonts")
        return (len(got) == len(want) and not extra and same_fonts), f"목록 {shown} 찾음 {got} 덧붙음 {extra} 글꼴 수 그대로 {same_fonts}"
    if name == "07_explorer":
        e = tool("--probe", "explorer")
        w = [x for x in e.get("windows", []) if str(x.get("path", "")).lower() == str(FIX).lower()]
        view = w[0]["view"] if w else None
        same = fixture_state() == ctx.get("files")
        return (14 in nums(a) and view == 4 and same), f"답 {nums(a)[:3]} 보기 {view} 파일 그대로 {same}"
    if name == "08_longanswer":
        low = a.lower()
        miss = [m for m in LIST_METHODS if not re.search(rf"(?<![a-z]){m}(?![a-z])", low)]
        extra = [m for m in NOT_LIST if re.search(rf"(?<![a-z]){m}(?![a-z])", low)]
        return (not miss and not extra), f"빠짐 {miss} 덧붙음 {extra}"
    if name == "09_mode":
        c = tool("--probe", "calc")
        mode = c.get("mode") or ""
        return (1024 in nums(a) and "표준" in mode), f"답 {nums(a)[:3]} 모드 {mode}"
    return False, "모르는 과제"


def setup(name: str, ctx: dict):
    if name == "01_longpage":
        open_page("skydive.html")
    elif name == "08_longanswer":
        open_page("datastructures.html")
    elif name == "06_findlist":
        ctx["fonts"] = font_count()
    elif name == "07_explorer":
        make_fixture()
        ctx["files"] = fixture_state()


def tidy_after(name: str):
    if name in ("00_calc", "02_twoapps", "09_mode", "10_steer"):
        tool("--close", "calc")
    if name == "03_drag":
        tool("--close", "calc", "center")   # 다음 회차가 이미 옮겨진 창으로 시작하지 않게 가운데로 옮긴 뒤 닫는다
    if name in ("02_twoapps", "05_continue"):
        tool("--close", "notepad", timeout=120)
    if name == "06_findlist":
        tool("--close", "settings")
    if name == "07_explorer":
        tool("--close", "explorer", str(FIX))
    if name in ("01_longpage", "08_longanswer"):
        close_edge()
    time.sleep(1.5)


def steer_later(t0: float, wav: str, say):
    """첫 동작이 나간 뒤 녹음으로 바로잡는다(앱의 작업 중 말하기와 같은 길)."""
    runs = Path(os.environ.get("HEJO_RUNS", str(R / "runs")))
    end = time.time() + 60
    while time.time() < end:
        ds = [d for d in runs.iterdir() if d.is_dir() and d.stat().st_mtime >= t0 - 1]
        if any(acted(d.name) for d in ds):
            try:
                say("    바로잡기 보냄", control.steer(audio_path=wav))
            except Exception as e:  # noqa: BLE001
                say("    바로잡기 실패", e)
            return
        time.sleep(0.2)
    say("    바로잡기: 첫 동작을 못 봄")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--k", type=int, default=1)
    ap.add_argument("--out", default=str(R / "runs-parity" / time.strftime("%Y%m%d-%H%M%S")))
    ap.add_argument("--notice", type=int, default=20)
    ap.add_argument("--audio", default="", help="과제 지시를 글 대신 이 폴더의 <과제>.wav 녹음으로 넣는다")
    ap.add_argument("only", nargs="*")
    a = ap.parse_args()
    TASKS.update({k: v for k, v in EXTRA.items() if k in a.only})
    names = [n for n in TASKS if not a.only or n in a.only]
    if "05_continue" in names and "04_menu" not in names:
        names.insert(names.index("05_continue"), "04_menu")
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    log = open(out / "log.txt", "a", encoding="utf-8")

    def say(*s):
        line = " ".join(str(x) for x in s)
        print(line, flush=True)
        log.write(line + "\n"); log.flush()

    w = tool("--windows")
    if w.get("locked"):
        say("화면이 잠겨 있음. 시작하지 않음"); return 3
    busy = [p for p in ("CalculatorApp", "Notepad") if running(p)]
    if busy:
        say("이 앱이 떠 있어 시작하지 않음:", busy); return 4
    if subprocess.run([str(APP), "--notice", str(a.notice), f"해조 윈도 측정: 과제 {len(names)}개 × {a.k}회. 화면을 움직입니다. 손을 떼 주세요"], env=ENV).returncode != 0:
        say("알림에서 멈춤(Esc 두 번). 시작하지 않음"); return 5
    order = out / "hidden.txt"
    say("창 내림", tool("--tidy", "hide", str(order)))
    rows = []
    stopped = False
    try:
        for k in range(1, a.k + 1):
            for name in names:
                if stopped:
                    break
                if tool("--windows").get("locked"):
                    say("잠김: 멈춤"); stopped = True; break
                ctx: dict = {}
                setup(name, ctx)
                t0 = time.time()
                say(f"### {k}-{name} {time.strftime('%H:%M:%S')} {TASKS[name]}")
                try:
                    if a.audio:
                        wav = str(Path(a.audio) / f"{name}.wav")
                        if name == "10_steer":
                            threading.Thread(target=steer_later, args=(t0, str(Path(a.audio) / "10_steer_fix.wav"), say),
                                             daemon=True).start()
                        fin = control.run(audio_path=wav, timeout=420)
                    else:
                        fin = control.run(TASKS[name], timeout=420)
                except Exception as e:  # noqa: BLE001
                    fin = {"ok": False, "error": f"control: {e}", "answer": ""}
                secs = time.time() - t0
                time.sleep(1.0)
                ok, why = judge(name, fin, ctx)
                row = {"round": k, "task": name, "secs": round(secs, 1), "app_ok": bool(fin.get("ok")), "judge": ok,
                       "why": why, "task_id": fin.get("task_id"), "error": fin.get("error"), "answer": fin.get("answer")}
                rows.append(row)
                say(f"    {'통과' if ok else '실패'} {secs:.0f}초 앱 {'성공' if fin.get('ok') else '실패'} · {why}")
                if fin.get("error") == "stopped" or "stopped" in str(fin.get("error")):
                    say("사람이 멈춤: 남은 과제를 하지 않음"); stopped = True
                if name != "04_menu" or "05_continue" not in names:
                    tidy_after(name)
            if stopped:
                break
    finally:
        for n in ("calc", "settings"):
            tool("--close", n)
        tool("--close", "explorer", str(FIX))
        close_edge()
        if running("Notepad"):
            tool("--close", "notepad", timeout=120)
        say("창 되돌림", tool("--tidy", "show", str(order)))
        (out / "rows.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
        table(rows, out, say)
    return 0


def table(rows, out, say):
    lines = ["| 과제 | 통과 | 앱이 말한 성공 | 초(중앙값) | 초(각 회) |", "|---|---|---|---|---|"]
    for name in TASKS:
        rs = [r for r in rows if r["task"] == name]
        if not rs:
            continue
        secs = [r["secs"] for r in rs]
        lines.append(f"| {name} | {sum(r['judge'] for r in rs)}/{len(rs)} | {sum(r['app_ok'] for r in rs)}/{len(rs)} | "
                     f"{statistics.median(secs):.0f} | {' · '.join(f'{s:.0f}' for s in secs)} |")
    tot = sum(r["judge"] for r in rows)
    lines.append(f"\n합계 {tot}/{len(rows)}, 시간 합 {sum(r['secs'] for r in rows):.0f}초")
    (out / "table.md").write_text("\n".join(lines), encoding="utf-8")
    say("\n".join(lines))


if __name__ == "__main__":
    sys.exit(main())
