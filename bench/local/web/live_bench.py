"""TASK_kormolive 1단계: 서버만으로 「말 끝 → 첫 토큰·판단 끝」을 가·나·다로 잰다. 브라우저 없음.

python live_bench.py time --reps 10            # 가·나1·나2·다 × 말 길이 1·2·4초
python live_bench.py miss --reps 10            # 다에서 도중 글이 달라 취소하고 다시 하는 값(말 2초)
그림: 지난 최종 측정(kormo_C_settle)의 과제별 첫 화면 s00.png 다섯 장. 매번 왼쪽 위 점 하나를 바꿔
서버가 지난 회의 그림을 다시 쓰지 못하게 한다(-np 1, --cache-ram 0 이라 남는 캐시는 그 슬롯 하나뿐).
시각 기준: 0 = 키 누름, s = 말 끝 = 최종 지시 도착. 다는 같은 글이 LEAD초 먼저 왔다고 본다.
"""
from __future__ import annotations

import argparse
import base64
import http.client
import io
import json
import pathlib
import random
import statistics
import sys
import threading
import time

from PIL import Image

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import kormo_run as kr  # noqa: E402
import webcommon as wc  # noqa: E402

HOST, PORT = "127.0.0.1", 18080
LEAD = 0.8
OUT = wc.RES / "live"
PLACEHOLDER = "The request is given after the observation."


def shots():
    d = wc.RES / "kormo_C_settle"
    return [(tid, (d / f"{tid}_r1" / "s00.png").read_bytes()) for tid in ("T1", "T2", "T3", "T4", "T5")]


def perturb(png: bytes) -> bytes:
    im = Image.open(io.BytesIO(png)).convert("RGB")
    im.putpixel((0, 0), tuple(random.randrange(256) for _ in range(3)))
    im.putpixel((1, 0), tuple(random.randrange(256) for _ in range(3)))
    b = io.BytesIO(); im.save(b, "PNG"); return b.getvalue()


def obs_parts(url: str, png: bytes):
    head = (f"<observation>\nscreen size: {wc.W} x {wc.H}\nCurrent tab: 0\nAvailable tabs:\n- Tab 0 (active): {url}\n\n"
            f"url: {url}\nscreenshot:\n")
    return [{"type": "text", "text": head},
            {"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(png).decode()}},
            {"type": "text", "text": "\n</observation>"}]


def first_user(form: str, task: str | None, url: str, png: bytes):
    """form: ga = 지시 → 그림(학습 형식). na1 = 자리표시 지시 → 그림 → 진짜 지시. na2 = 그림 → 지시.
    task=None 이면 나의 미리 읽기(그림까지만)."""
    o = obs_parts(url, png)
    if form == "ga":
        o[0]["text"] = f"<user_request>\n{task}\n</user_request>\n" + o[0]["text"]
        return o
    if form == "na1":
        o[0]["text"] = f"<user_request>\n{PLACEHOLDER}\n</user_request>\n" + o[0]["text"]
    if task is not None:
        o[-1]["text"] += f"\n<user_request>\n{task}\n</user_request>"
    return o


_MK = None


def _get(path, b=None):
    c = http.client.HTTPConnection(HOST, PORT, timeout=60)
    c.request("POST" if b is not None else "GET", path, json.dumps(b) if b is not None else None, {"Content-Type": "application/json"})
    return json.loads(c.getresponse().read())


def render(content):
    """채팅 틀을 서버에서 펼쳐 글 하나로 만든다(채팅 주소와 같은 토큰). 그림 표시는 서버의 media_marker."""
    global _MK
    if _MK is None:
        _MK = _get("/props")["media_marker"]
    p = _get("/apply-template", {"messages": [{"role": "system", "content": kr.SYSTEM}, {"role": "user", "content": content}],
                                 "tools": kr.TOOLS, "chat_template_kwargs": {"enable_thinking": True}})["prompt"]
    import re
    p = re.sub(r"<__media_[A-Za-z0-9]+__>", _MK, p)
    imgs = [c["image_url"]["url"].split(",", 1)[1] for c in content if c["type"] == "image_url"]
    return p, imgs


def body(content, max_tokens=4096, stream=True, prefix=False):
    """prefix=True: 그림 표시까지만(미리 읽기, 출력 없음)."""
    p, imgs = render(content)
    if prefix:
        p, max_tokens = p[: p.index(_MK) + len(_MK)], 0
    return {"prompt": {"prompt_string": p, "multimodal_data": imgs}, "n_predict": max_tokens, "temperature": 0.6,
            "top_p": 0.95, "top_k": 20, "repeat_penalty": 1.0, "presence_penalty": 0, "cache_prompt": True,
            "stream": stream}


class Req:
    """뒤에서 도는 요청 하나. first/end 는 time.monotonic(), cancel() 은 연결을 끊는다."""

    def __init__(self, b):
        self.b, self.first, self.end, self.timings, self.text, self.err = b, None, None, {}, "", None
        self.conn = http.client.HTTPConnection(HOST, PORT, timeout=300)
        self.t0 = time.monotonic()
        self.th = threading.Thread(target=self._run, daemon=True); self.th.start()

    def _run(self):
        try:
            self.conn.request("POST", "/completion", json.dumps(self.b), {"Content-Type": "application/json"})
            self.sock = self.conn.sock   # getresponse() 뒤에는 conn.sock 이 None
            r = self.conn.getresponse()
            if not self.b.get("stream"):
                d = json.loads(r.read()); self.timings = d.get("timings") or {}; self.first = self.end = time.monotonic(); return
            parts = []
            for raw in r:
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                d = json.loads(data)
                if d.get("timings"):
                    self.timings = d["timings"]
                piece = d.get("content") or ""
                if piece:
                    if True:
                        if self.first is None:
                            self.first = time.monotonic()
                        parts.append(piece)
            self.text = "".join(parts)
            self.end = time.monotonic()
            r.close(); self.conn.close()   # 끊은 경우 여기서 fd 가 닫히며 RST 가 나간다
        except Exception as e:  # noqa: BLE001
            self.err = f"{e.__class__.__name__}: {e}"
            self.end = time.monotonic()

    def cancel(self):
        """RST 로 끊는다(SO_LINGER 0 + 닫기). 반만 닫으면 서버가 생성을 이어 간다."""
        import socket as so, struct
        s = getattr(self, "sock", None)
        if s is None:
            return
        try:
            s.setsockopt(so.SOL_SOCKET, so.SO_LINGER, struct.pack("ii", 1, 0))
            s.shutdown(so.SHUT_RDWR)
        except OSError:
            pass
        try:
            s.close()
        except OSError:
            pass

    def wait(self):
        self.th.join()
        return self


def one(method: str, s: float, tid: str, png: bytes, task: str, url: str):
    png = perturb(png)
    b_pre = body(first_user(method, None, url, png), stream=False, prefix=True) if method in ("na1", "na2") else None
    b_main = body(first_user("ga" if method in ("ga", "da") else method, task, url, png))
    t0 = time.monotonic()
    pre = Req(b_pre) if b_pre else None
    if method == "da":
        time.sleep(max(0.0, s - LEAD))
        main = Req(b_main)
        time.sleep(max(0.0, t0 + s - time.monotonic()))
    else:
        time.sleep(max(0.0, t0 + s - time.monotonic()))
        main = Req(b_main)
    arrive = t0 + s
    main.wait()
    if pre is not None:
        pre.wait()
    tm = main.timings
    return {"method": method, "s": s, "tid": tid, "first_s": round((main.first or main.end) - arrive, 3),
            "end_s": round(main.end - arrive, 3), "prompt_n": tm.get("prompt_n"), "prompt_ms": tm.get("prompt_ms"),
            "predicted_n": tm.get("predicted_n"), "predicted_ms": tm.get("predicted_ms"),
            "pre_prompt_n": (pre.timings or {}).get("prompt_n") if pre else None,
            "pre_done_s": round(pre.end - t0, 3) if pre else None, "err": main.err, "text": main.text[-400:]}


def one_miss(s: float, tid: str, png: bytes, task: str, url: str, form: str):
    """다에서 도중 글이 달랐을 때: 도중 글로 LEAD초 먼저 시작 → 최종 글 도착 때 끊고 새로."""
    png = perturb(png)
    wrong = task[: max(4, len(task) // 2)]
    b_pre = body(first_user(form, None, url, png), stream=False, prefix=True) if form.startswith("na") else None
    b_spec, b_main = body(first_user(form, wrong, url, png)), body(first_user(form, task, url, png))
    t0 = time.monotonic()
    pre = Req(b_pre) if b_pre else None
    time.sleep(max(0.0, s - LEAD))
    spec = Req(b_spec)
    time.sleep(max(0.0, t0 + s - time.monotonic()))
    arrive = time.monotonic()
    spec.cancel()
    main = Req(b_main).wait()
    tm = main.timings
    return {"method": f"miss_{form}", "s": s, "tid": tid, "first_s": round((main.first or main.end) - arrive, 3),
            "end_s": round(main.end - arrive, 3), "prompt_n": tm.get("prompt_n"), "prompt_ms": tm.get("prompt_ms"),
            "predicted_n": tm.get("predicted_n"), "err": main.err}


def summ(rows):
    g = {}
    for r in rows:
        g.setdefault((r["method"], r["s"]), []).append(r)
    for (m, s), rs in sorted(g.items()):
        ok = [r for r in rs if not r.get("err")]
        med = lambda k: statistics.median([r[k] for r in ok if r.get(k) is not None]) if ok else None  # noqa: E731
        print(f"{m:8s} s={s:3.1f} n={len(ok)}/{len(rs)} first={med('first_s')} end={med('end_s')} prompt_n={med('prompt_n')} "
              f"prompt_ms={med('prompt_ms')} pre_prompt_n={med('pre_prompt_n') if m.startswith('na') else '-'}", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["time", "miss", "summ"])
    ap.add_argument("--reps", type=int, default=10)
    ap.add_argument("--methods", default="ga,na1,na2,da")
    ap.add_argument("--secs", default="1,2,4")
    ap.add_argument("--tag", default="")
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    out = OUT / f"{a.mode}{a.tag}.jsonl"
    if a.mode == "summ":
        summ([json.loads(x) for x in open(OUT / f"time{a.tag}.jsonl")]); return
    imgs = shots()
    rows = []
    jobs = []
    for rep in range(a.reps):
        tid, png = imgs[rep % len(imgs)]
        start, task = wc.TASKS[tid]
        if a.mode == "time":
            for s in [float(x) for x in a.secs.split(",")]:
                for m in a.methods.split(","):
                    jobs.append((m, s, tid, png, task, start))
        else:
            for form in ("ga", "na2"):
                jobs.append((form, 2.0, tid, png, task, start))
    random.seed(7); random.shuffle(jobs)
    for j in jobs:
        r = one(*j) if a.mode == "time" else one_miss(j[1], j[2], j[3], j[4], j[5], j[0])
        rows.append(r)
        with open(out, "a") as f:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
        print(json.dumps({k: r.get(k) for k in ("method", "s", "tid", "first_s", "end_s", "prompt_n", "pre_prompt_n", "err")}), flush=True)
        time.sleep(0.3)
    summ(rows)


if __name__ == "__main__":
    main()
