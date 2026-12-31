#!/usr/bin/env python3
"""가짜 `codex app-server`(FIX_accountguard_1 3 되살리기). 모드는 FAKE_APPSERVER_MODE, 띄운 횟수는 FAKE_APPSERVER_COUNT 파일.
ok: 바로 답 · silent: turn/start 는 받고 아무 알림도 없음 · silent_once: 첫 프로세스만 silent · retry: willRetry 오류만 계속
badbytes: 깨진 바이트 한 줄 뒤 답 · slow_progress: 진행 알림 뒤 1.0초에 답."""
import json
import os
import sys
import time

def main():
    mode = os.environ.get("FAKE_APPSERVER_MODE", "ok")
    cnt = os.environ.get("FAKE_APPSERVER_COUNT")
    n = 0
    if cnt:
        n = int(open(cnt).read() or 0) if os.path.exists(cnt) else 0
        open(cnt, "w").write(str(n + 1))
    if mode == "silent_once":
        mode = "silent" if n == 0 else "ok"
    global out
    out = sys.stdout.buffer


    def send(o):
        out.write((json.dumps(o, ensure_ascii=False) + "\n").encode("utf-8"))
        out.flush()


    def answer():
        send({"method": "item/completed", "params": {"item": {"type": "agentMessage", "text": json.dumps({"note": "ok", "memo": "", "items": [{"op": "stop", "ok": True, "answer": "끝"}]})}}})
        send({"method": "turn/completed", "params": {"turn": {"status": "completed"}}})


    for line in sys.stdin:
        m = json.loads(line)
        if "id" not in m:
            continue
        meth = m.get("method")
        if meth == "thread/start":
            send({"id": m["id"], "result": {"thread": {"id": "th1"}}})
        elif meth == "turn/start":
            send({"id": m["id"], "result": {}})
            if mode == "ok":
                answer()
            elif mode == "badbytes":
                out.write(b'{"method": "x", "params": {"t": "\xff\xfe"}}\n'); out.flush()
                answer()
            elif mode == "retry":
                for _ in range(50):
                    send({"method": "error", "params": {"willRetry": True, "error": {"message": "stream disconnected"}}})
                    time.sleep(0.1)
            elif mode == "slow_progress":
                send({"method": "item/started", "params": {"item": {"type": "reasoning"}}})
                time.sleep(1.0)
                answer()
            # silent: 아무것도 보내지 않는다
        else:
            send({"id": m["id"], "result": {}})


if __name__ == "__main__":
    main()
