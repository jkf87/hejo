"""TASK_winbox 4: 로컬 모드(KORMo-Web-9B)에 「화면에 표시해 줘」를 시키면 무엇을 하는지 잰다. 실험 스크립트만(실제 모델은 작업반장이 때를 봐서 돌린다).

견줄 안 두 가지(요청은 안마다 5개, 모두 10개):
  (가) highlight  도구 목록에 `highlight`(인자 꼴은 hover 와 같음) 하나를 더하고 지시문의 「22 tools」를 「23 tools」로 바꾼다.
                  맞음 = 첫 호출이 highlight 이고 짚은 점이 목표 글상자 안.
  (나) uia        도구는 그대로 둔다. 모델이 hover·click 으로 짚은 자리를 앱이 UIA 요소 테두리로 그린다고 본다.
                  맞음 = 첫 호출이 hover 또는 click 이고 짚은 점이 목표 글상자 안(click 은 실제로는 누르므로 따로 센다).
어디를 표시할지는 언제나 모델이 화면을 보고 정한다. 말에서 낱말을 골라 바로 실행하는 지름길은 없다.

화면: bench/box 의 시험 페이지 5장(지어낸 내용, 1056x687). 없으면 먼저
  uv run --project brain python bench/box/make_pages.py

안전:
- 요청마다 먼저 /slots 를 보고, 도는 슬롯이 있으면 최대 6초 기다린 뒤 그래도 바쁘면 그 요청을 건너뛴다(사용자 일을 밀어내지 않는다).
  /slots 를 못 읽으면 아무 요청도 보내지 않고 끝낸다.
- 전체 상한 110초. 요청 하나는 남은 시간과 25초 중 짧은 쪽에서 끊는다(연결을 RST 로 끊어 서버도 생성을 멈춘다).
- 한 걸음(첫 도구 호출)만 본다. 앱에 동작을 보내지 않는다.

  uv run --project brain python bench/winbox/kormo_mark.py --base-url http://<서버>:<포트>/v1   # 실제(작업반장)
  uv run --project brain python bench/winbox/kormo_mark.py --fake                               # 가짜 서버로 스크립트만 확인
결과: bench/winbox/out/kormo_mark.json (--fake 면 kormo_mark_fake.json)
"""
from __future__ import annotations

import argparse
import base64
import copy
import http.client
import io
import json
import pathlib
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from hejo import kormo
from PIL import Image

ROOT = pathlib.Path(__file__).resolve().parents[2]
PAGES = ROOT / "bench/box/out"
OUT = pathlib.Path(__file__).parent / "out"
TOTAL_S, PER_REQ_S, BUSY_WAIT_S, MAX_TOKENS = 110, 25, 6, 1024
PER_ARM = 5


def arm_assets(arm: str):
    """(지시문, 도구 목록). highlight 안은 도구 하나와 개수만 바꾼다."""
    system, tools = kormo.load_assets()
    if arm != "highlight":
        return system, tools
    assert "22 tools" in system
    hover = next(t for t in tools if t["function"]["name"] == "hover")
    hl = copy.deepcopy(hover)
    hl["function"]["name"] = "highlight"
    hl["function"]["description"] = "Draw an outline on the screen around the element at this point, without clicking or changing the page."
    return system.replace("22 tools", "23 tools"), tools + [hl]


def targets():
    """페이지마다 첫 목표 하나 → 5개. (페이지 이름, 목표 id, 말, 글상자 [x,y,x2,y2] 프레임 px)."""
    truth = json.loads((PAGES / "truth.json").read_text(encoding="utf-8"))
    out = []
    for page in sorted(truth)[:PER_ARM]:
        t = truth[page]["targets"][0]
        out.append((page, t["id"], t["say"], t["box"]))
    return out


def page_png(page: str):
    im = Image.open(PAGES / f"{page}.jpg").convert("RGB")
    b = io.BytesIO()
    im.save(b, "PNG")
    return base64.b64encode(b.getvalue()).decode(), im.size


def get_json(host, port, path, timeout=5):
    c = http.client.HTTPConnection(host, port, timeout=timeout)
    try:
        c.request("GET", path)
        r = c.getresponse()
        data = r.read()
        if r.status != 200:
            raise RuntimeError(f"HTTP {r.status} {path}")
        return json.loads(data)
    finally:
        c.close()


def slots_idle(host, port):
    """True(빔) · False(바쁨). 못 읽으면 예외."""
    s = get_json(host, port, "/slots")
    return not any(x.get("is_processing") for x in s)


def wait_idle(host, port, deadline):
    end = min(deadline, time.monotonic() + BUSY_WAIT_S)
    while True:
        if slots_idle(host, port):
            return True
        if time.monotonic() >= end:
            return False
        time.sleep(0.5)


def inside(pt, box, tol=3.0):
    x, y = pt
    return box[0] - tol <= x <= box[2] + tol and box[1] - tol <= y <= box[3] + tol


def one(arm, page, tid, say, box, base_url, deadline):
    system, tools = arm_assets(arm)
    p = kormo.KormoPlanner(base_url=base_url, assets=(system, tools), max_tokens=MAX_TOKENS)
    spec = {t["function"]["name"]: t["function"]["parameters"] for t in tools}
    png, size = page_png(page)
    browser = {"url": f"http://127.0.0.1:8000/{page}.html", "tabs": [{"url": f"http://127.0.0.1:8000/{page}.html", "active": True}]}
    msgs = [{"role": "system", "content": system}, p._first_user(say, png, browser, size)]
    body = p._body(msgs)
    t0 = time.monotonic()
    call = kormo._Call(p.host, p.port, body, timeout=PER_REQ_S + 5)
    call.wait(max(1.0, min(PER_REQ_S, deadline - t0)))
    rec = {"arm": arm, "page": page, "target": tid, "say": say, "truth": box}
    if not call.done.is_set():
        call.cancel()
        call.wait(3)
        rec.update(error="timeout", secs=round(time.monotonic() - t0, 1))
        return rec
    rec["secs"] = round(time.monotonic() - t0, 1)
    rec["tokens"] = (call.timings or {}).get("predicted_n")
    if call.err:
        rec["error"] = str(call.err)[:200]
        return rec
    try:
        name, a = kormo.parse_call(call.text, spec)
    except ValueError as e:
        rec.update(error=f"parse: {e}", tail=call.text[-300:])
        return rec
    rec.update(tool=name, args=a)
    if "x" in a and "y" in a:
        pt = kormo.to_frame_xy(a["x"], a["y"], size, (0, 0))
        rec["point"] = list(pt)
        rec["in_box"] = inside(pt, box)
    want = {"highlight"} if arm == "highlight" else {"hover", "click"}
    rec["marked"] = name in want and bool(rec.get("in_box"))
    if arm == "uia" and name == "click":
        rec["note"] = "click 은 실제로는 누른다(페이지가 바뀔 수 있음)"
    return rec


def run(base_url, out_path, arms=("highlight", "uia")):
    u = urllib.parse.urlparse(base_url)
    host, port = u.hostname or "127.0.0.1", u.port or 80
    t_start = time.monotonic()
    deadline = t_start + TOTAL_S
    try:
        slots_idle(host, port)
    except Exception as e:  # noqa: BLE001
        print(f"/slots 를 읽지 못해 아무것도 보내지 않고 끝냄: {e}")
        return None
    recs, tg = [], targets()
    # 안을 번갈아 보낸다(시간이 모자라 끊겨도 두 안이 비슷하게 남게)
    order = [(arm, t) for t in tg for arm in arms]
    for arm, (page, tid, say, box) in order:
        if time.monotonic() > deadline - 3:
            recs.append({"arm": arm, "page": page, "target": tid, "error": "skipped: total time"})
            continue
        if not wait_idle(host, port, deadline):
            recs.append({"arm": arm, "page": page, "target": tid, "error": "skipped: server busy"})
            print(f"{arm:9s} {page} 서버가 바빠 건너뜀")
            continue
        r = one(arm, page, tid, say, box, base_url, deadline)
        recs.append(r)
        print(f"{arm:9s} {page} {r.get('tool', r.get('error'))} {r.get('point', '')} 표시={r.get('marked')} {r.get('secs')}초")
    summary = {}
    for arm in arms:
        rs = [r for r in recs if r["arm"] == arm]
        done = [r for r in rs if "tool" in r]
        summary[arm] = {"sent": len([r for r in rs if not str(r.get("error", "")).startswith("skipped")]),
                        "answered": len(done), "marked": sum(1 for r in done if r.get("marked")),
                        "tools": {n: sum(1 for r in done if r["tool"] == n) for n in sorted({r["tool"] for r in done})},
                        "clicks": sum(1 for r in done if r["tool"] == "click"),
                        "secs_median": sorted(r["secs"] for r in done)[len(done) // 2] if done else None}
    res = {"base_url": base_url, "total_s": round(time.monotonic() - t_start, 1), "max_tokens": MAX_TOKENS,
           "summary": summary, "records": recs}
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False))
    print(f"→ {out_path} ({res['total_s']}초)")
    return res


# ------------------------------------------------------------------ 가짜 서버(스크립트 확인용)
class _Fake(BaseHTTPRequestHandler):
    busy_left = 0     # 이 수만큼 /slots 에 바쁨을 돌려준다

    def log_message(self, *a):
        pass

    def _send(self, code, obj=None, raw=None, ctype="application/json"):
        data = raw if raw is not None else json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/slots":
            busy = _Fake.busy_left > 0
            _Fake.busy_left = max(0, _Fake.busy_left - 1)
            return self._send(200, [{"id": 0, "is_processing": busy}])
        self._send(404, {"error": "no"})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        names = {t["function"]["name"] for t in body.get("tools", [])}
        name = "highlight" if "highlight" in names else "hover"
        args = json.dumps({"x": 300, "y": 240})
        chunks = [{"choices": [{"delta": {"reasoning_content": "목표 문장을 찾았다."}}]},
                  {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"name": name, "arguments": args}}]}}]},
                  {"choices": [{"delta": {}}], "timings": {"predicted_n": 42}}]
        raw = b"".join(b"data: " + json.dumps(c).encode() + b"\n\n" for c in chunks) + b"data: [DONE]\n\n"
        self._send(200, raw=raw, ctype="text/event-stream")


def fake():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    _Fake.busy_left = 2   # 시작 확인 + 첫 요청 앞에서 한 번 바쁨 → 0.5초 기다렸다가 보냄
    try:
        return run(f"http://127.0.0.1:{srv.server_port}/v1", OUT / "kormo_mark_fake.json")
    finally:
        srv.shutdown()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url")
    ap.add_argument("--fake", action="store_true")
    a = ap.parse_args()
    if not (PAGES / "truth.json").exists() or not (PAGES / "page1.jpg").exists():
        raise SystemExit("시험 페이지가 없다: uv run --project brain python bench/box/make_pages.py")
    if a.fake:
        fake()
    elif a.base_url:
        run(a.base_url.rstrip("/"), OUT / "kormo_mark.json")
    else:
        raise SystemExit("--base-url 또는 --fake")
