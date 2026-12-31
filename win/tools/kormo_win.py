"""윈도우 묶음 시험: 로컬 모드 + 서버 모델 이름 KORMo → 묶음 브레인이 KORMo 플래너로 도는지 본다(TASK_winlive 5).

    <설치>\\python\\python.exe -s win\\tools\\kormo_win.py <설치 폴더> <저장소 brain\\tests 폴더> <임시 폴더>

- 앱(BrainProc.MakePlan)과 같은 환경: HEJO_MODEL=KORMo-Web-9B, HEJO_KORMO_ASSETS=<설치>\\brain\\hejo\\assets\\kormo.
- 가짜 llama-server(127.0.0.1)와 가짜 앱을 쓴다. 가짜 앱 프레임에는 browser 가 없다 → KORMo 는 누르지 않고
  「브라우저 일만 할 수 있습니다」로 끝내야 한다(지시문 파일을 읽지 못하면 오류로 끝난다).
- 바깥 연결 0개, 가짜 codex 0번.
"""
from __future__ import annotations

import asyncio
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, __import__("os").path.dirname(__file__))
import local_mode_win as L  # noqa: E402  (인자 셋을 같이 읽는다)


class _KSrv:
    """가짜 llama-server: 무엇을 물어도 「wait 1초」 도구 호출 하나."""

    def __init__(self):
        self.n = 0
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, obj):
                b = json.dumps(obj).encode()
                self.send_response(200); self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

            def do_GET(self):
                outer.n += 1
                self._send({"media_marker": "<__media__>", "data": [{"id": "KORMo-Web-9B"}]})

            def do_POST(self):
                outer.n += 1
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])) or b"{}")
                if self.path.endswith("apply-template"):
                    return self._send({"prompt": "p"})
                self._send({"content": "<tool_call>\n<function=wait>\n<parameter=seconds>\n1\n</parameter>\n</function>\n</tool_call>",
                            "timings": {"prompt_n": 1, "predicted_n": 1}})

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.httpd.server_port}/v1"


def main() -> int:
    L.TMP.mkdir(parents=True, exist_ok=True)
    mark = L.TMP / "codex_ran_k.txt"
    codex = L.TMP / "codex_k.cmd"
    codex.write_text(f'@echo ran>>"{mark}"\r\n', encoding="ascii")
    srv = _KSrv()
    d = L.TMP / "kormo"; d.mkdir(exist_ok=True)
    env = L.brain_env(d, codex, "local", srv.url)
    env["HEJO_MODEL"] = "KORMo-Web-9B"
    env["HEJO_KORMO_ASSETS"] = str(L.INST / "brain" / "hejo" / "assets" / "kormo")
    env["HEJO_ALLOW_REMOTE"] = "1"
    fin, conns, _ = asyncio.run(L.run_task(env, "openai", d, "local"))
    srv.httpd.shutdown()
    log = (d / "brain-openai.log").read_text(encoding="utf-8", errors="replace")
    res = {"finish": {k: fin.get(k) for k in ("ok", "answer", "error")}, "outside_conns": conns, "codex_ran": mark.exists(),
           "assets_exist": (L.INST / "brain" / "hejo" / "assets" / "kormo" / "tools.json").exists(),
           "kormo_in_log": "kormo" in log.lower() or "KORMo" in log}
    text = (fin.get("answer") or "") + (fin.get("error") or "")
    res["pass"] = "브라우저 일만" in text and conns == [] and not res["codex_ran"] and res["assets_exist"]
    print(json.dumps(res, ensure_ascii=False))
    return 0 if res["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
