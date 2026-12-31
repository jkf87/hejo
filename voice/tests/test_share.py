"""머딕 엔진 같이 쓰기: 가짜 머딕 소켓 + 가짜 `dictate serve`(모델 없음). `python3 -m unittest voice/tests/test_share.py`"""
import json
import math
import os
import pathlib
import shutil
import socket
import struct
import sys
import tempfile
import threading
import time
import unittest
import wave

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import hejo_voice as V  # noqa: E402

FAKE_MAIN = r'''
import json, os, sys
print(json.dumps({"event": "ready", "selected": "cohere2_ko", "models": []}), flush=True)
for line in sys.stdin:
    r = json.loads(line)
    with open(os.environ["FAKE_OWN_LOG"], "a") as f:
        f.write(json.dumps(r) + "\n")
    if r.get("op") == "warm":
        print(json.dumps({"event": "error", "message": "'wav'"}), flush=True)   # 옛 엔진은 warm 을 모른다
        continue
    print(json.dumps({"event": "result", "text": "own:" + os.path.basename(r["wav"]), "processing_ms": 1, "audio_s": 1}), flush=True)
'''


class FakeShared:
    """머딕 엔진 소켓 흉내. mode: ok | mismatch | drop(받고 끊음) | slow"""

    def __init__(self, path, mode="ok"):
        self.path, self.mode, self.got = str(path), mode, []
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.bind(self.path)
        self.sock.listen(8)
        self.stopped = False
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while not self.stopped:
            try:
                c, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._client, args=(c,), daemon=True).start()

    def _client(self, c):
        with c:
            buf = b""
            while True:
                try:
                    chunk = c.recv(65536)
                except OSError:
                    return
                if not chunk:
                    return
                buf += chunk
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    r = json.loads(line)
                    op = r.get("op")
                    self.got.append(op)
                    if op == "ping":
                        model = "small" if self.mode == "mismatch" else "cohere2_ko"
                        out = {"event": "pong", "model": model, "protocol": 1, "busy": False}
                    elif op == "warm":
                        out = {"event": "warmed", "skipped": False, "ms": 5}
                    elif self.mode == "drop":
                        return                     # 받아쓰는 도중에 끊김
                    elif self.mode == "slow":
                        time.sleep(1.0)
                        out = {"event": "result", "text": "late", "processing_ms": 1, "audio_s": 1}
                    else:
                        out = {"event": "result", "text": "shared:" + os.path.basename(r["wav"]),
                               "processing_ms": 1, "audio_s": 1}
                    out["id"] = r.get("id")
                    try:
                        c.sendall((json.dumps(out) + "\n").encode())
                    except OSError:
                        return

    def stop(self):
        self.stopped = True
        self.sock.close()
        try:
            os.unlink(self.path)
        except OSError:
            pass


def make_wav(path):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000)
        w.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(i / 8))) for i in range(16000)))


class ShareTests(unittest.TestCase):
    def setUp(self):
        self.dir = pathlib.Path(tempfile.mkdtemp(prefix="osv", dir="/tmp"))
        fake = self.dir / "murdic"
        (fake / "dictate").mkdir(parents=True)
        (fake / "dictate" / "__init__.py").write_text("")
        (fake / "dictate" / "__main__.py").write_text(FAKE_MAIN)
        self.own_log = self.dir / "own.log"
        os.environ["FAKE_OWN_LOG"] = str(self.own_log)
        self.saved = (V.MURDIC_DIR, V.MURDIC_PY, V.MODEL_DIR, V.SHARED_SOCK, V.SHARED_RUN_S)
        V.MURDIC_DIR, V.MURDIC_PY, V.MODEL_DIR = fake, pathlib.Path(sys.executable), self.dir
        V.SHARED_SOCK = self.dir / "engine.sock"
        self.wav = self.dir / "a.wav"
        make_wav(self.wav)
        self.t = V.Transcriber()
        self.server = None

    def tearDown(self):
        self.t.close()
        if self.server:
            self.server.stop()
        V.MURDIC_DIR, V.MURDIC_PY, V.MODEL_DIR, V.SHARED_SOCK, V.SHARED_RUN_S = self.saved
        shutil.rmtree(self.dir, ignore_errors=True)

    def own_lines(self):
        return [json.loads(x) for x in self.own_log.read_text().splitlines()] if self.own_log.exists() else []

    def test_transcribe_over_socket(self):
        self.server = FakeShared(V.SHARED_SOCK)
        r = self.t.transcribe(self.wav)
        self.assertEqual((r["text"], r["via"]), ("shared:a.wav", "shared"))
        self.assertIsNone(self.t.proc)                       # 자기 모델을 올리지 않았다
        self.assertEqual(self.server.got, ["ping", "transcribe"])

    def test_no_socket_starts_own_only_when_needed(self):
        self.assertTrue(self.t.shared.usable() is False)
        self.assertIsNone(self.t.proc)                       # 켜자마자 올리지 않는다
        self.assertEqual(self.t.warm(), "none")               # 키 누름도 자기 모델을 새로 올리지 않는다
        self.assertIsNone(self.t.proc)
        r = self.t.transcribe(self.wav)
        self.assertEqual((r["text"], r["via"]), ("own:a.wav", "own"))
        self.assertIsNotNone(self.t.proc)

    def test_model_mismatch_uses_own(self):
        self.server = FakeShared(V.SHARED_SOCK, "mismatch")
        r = self.t.transcribe(self.wav)
        self.assertEqual(r["via"], "own")
        self.assertNotIn("transcribe", self.server.got)

    def test_drop_midway_falls_back_once(self):
        self.server = FakeShared(V.SHARED_SOCK, "drop")
        r = self.t.transcribe(self.wav)
        self.assertEqual((r["text"], r["via"]), ("own:a.wav", "own"))
        self.assertEqual(self.server.got.count("transcribe"), 1)
        self.assertEqual([x.get("wav") for x in self.own_lines()], [str(self.wav.resolve())])  # 자기 쪽도 한 번

    def test_late_answer_falls_back_and_is_dropped(self):
        V.SHARED_RUN_S = 0.3
        self.server = FakeShared(V.SHARED_SOCK, "slow")
        r = self.t.transcribe(self.wav)
        self.assertEqual(r["text"], "own:a.wav")
        time.sleep(1.2)                                       # 늦은 답이 와도 다음 요청에 섞이지 않는다
        self.server.mode = "ok"
        self.assertEqual(self.t.transcribe(self.wav)["text"], "shared:a.wav")

    def test_socket_back_closes_own_process(self):
        self.t.transcribe(self.wav)                           # 소켓 없음 → 자기 프로세스
        proc = self.t.proc
        self.assertIsNotNone(proc)
        self.server = FakeShared(V.SHARED_SOCK)
        r = self.t.transcribe(self.wav)
        self.assertEqual(r["via"], "shared")
        self.assertIsNone(self.t.proc)
        self.assertIsNotNone(proc.poll())                     # 메모리를 돌려주었다

    def test_warm_goes_to_socket_and_60_second_rule(self):
        self.server = FakeShared(V.SHARED_SOCK)
        self.assertEqual(self.t.warm(), "shared")
        self.assertEqual(self.server.got, ["warm"])
        self.t.transcribe(self.wav)
        self.assertEqual(self.t.warm(), "recent")             # 방금 썼다: 보내지 않는다
        self.assertEqual(self.server.got.count("warm"), 1)

    def test_warm_own_process_reads_its_reply(self):
        self.t.transcribe(self.wav)                           # 자기 프로세스
        self.t.last_used -= 61
        self.assertEqual(self.t.warm(), "own")
        self.assertEqual(self.t.transcribe(self.wav)["text"], "own:a.wav")   # 줄이 밀리지 않았다
        self.assertEqual([x.get("op") for x in self.own_lines()], [None, "warm", None])

    def test_module_functions(self):
        V._default = None
        try:
            self.assertEqual(V.probe(), "own")
            self.server = FakeShared(V.SHARED_SOCK)
            self.assertEqual(V.probe(), "shared")
            self.assertEqual(V.talk_down(), "shared")
            self.assertEqual(V.transcribe(self.wav)["text"], "shared:a.wav")
        finally:
            V.close()
            V._default = None


if __name__ == "__main__":
    unittest.main()
