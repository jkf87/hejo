"""hejo serve | run "지시" | run --audio x.wav | stop | doctor | mcp

결과는 JSON 한 개로 stdout 에 낸다. 끝값: 성공 0, 실패 1.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import signal
import subprocess
import sys
import threading


def _out(obj: dict, ok: bool) -> int:
    print(json.dumps(obj, ensure_ascii=False))
    return 0 if ok else 1


def _kill_children_on_exit() -> None:
    """윈도: 이 프로세스를 「닫히면 모두 끝냄」 Job 개체에 넣는다. 뒤에 띄우는 codex 도 같은 Job 에 들어간다."""
    import ctypes
    from ctypes import wintypes
    k = ctypes.windll.kernel32
    k.CreateJobObjectW.restype = wintypes.HANDLE
    job = k.CreateJobObjectW(None, None)

    class LIMIT(ctypes.Structure):
        _fields_ = [("a", ctypes.c_int64), ("b", ctypes.c_int64), ("flags", wintypes.DWORD), ("c", ctypes.c_size_t),
                    ("d", ctypes.c_size_t), ("e", wintypes.DWORD), ("f", ctypes.c_size_t), ("g", wintypes.DWORD),
                    ("h", wintypes.DWORD)]

    class EXT(ctypes.Structure):
        _fields_ = [("basic", LIMIT), ("io", ctypes.c_uint64 * 6), ("pm", ctypes.c_size_t), ("jm", ctypes.c_size_t),
                    ("ppm", ctypes.c_size_t), ("pjm", ctypes.c_size_t)]

    info = EXT()
    info.basic.flags = 0x2000   # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if job and k.SetInformationJobObject(wintypes.HANDLE(job), 9, ctypes.byref(info), ctypes.sizeof(info)):
        k.AssignProcessToJobObject(wintypes.HANDLE(job), wintypes.HANDLE(k.GetCurrentProcess()))
    globals()["_JOB"] = job   # 핸들을 닫지 않고 쥐고 있는다(프로세스가 끝날 때 닫힌다)


def cmd_serve(a) -> int:
    from .planner import CodexPlanner
    from .server import Brain, Limits

    transcribe = None
    if not a.no_voice:
        from . import voice
        transcribe = voice.transcribe
        # 머딕 엔진 소켓을 쓸 수 있으면 모델을 올리지 않는다. 없으면 처음 받아쓸 때 올린다(voice-share).
        # 옛 voice 폴더(probe 없음)는 전처럼 켜자마자 올린다(첫 로드 약 4.5초, 한 프로세스만).
        def _warm():
            try:
                if voice.probe:
                    print(json.dumps({"voice": voice.probe()}), file=sys.stderr, flush=True)
                else:
                    voice.warmup()
                    print(json.dumps({"voice": "ready"}), file=sys.stderr, flush=True)
            except Exception as e:
                print(json.dumps({"voice": "warmup failed", "error": str(e)}), file=sys.stderr, flush=True)
        threading.Thread(target=_warm, daemon=True).start()

    if os.name == "nt":
        _kill_children_on_exit()
    def make_planner(os_name="mac", caps=()):
        # 로컬 모드 Holo4: 고유 형식(함수 호출) 플래너. LOCAL_MODEL.md 참고
        model = os.environ.get("HEJO_MODEL", "")
        if a.backend == "openai" and (os.environ.get("HEJO_PLANNER") == "holo" or "holo" in model.lower()):
            from .holo import HoloPlanner
            return HoloPlanner(model or "Holo4-35B-A3B")
        if a.backend == "openai" and (os.environ.get("HEJO_PLANNER") == "kormo" or "kormo" in model.lower()):
            from .kormo import KormoPlanner   # 로컬 모드 KORMo-Web-9B: 브라우저 일 전용(TASK_kormolive)
            return KormoPlanner(model or "KORMo-Web-9B", os_name=os_name)
        return CodexPlanner(backend=a.backend, os_name=os_name, caps=caps)

    # 브라우저 정보(웹 내용 자리·주소·탭)를 쓰는 플래너(KORMo)일 때만 앱에 caps browser_info 를 알린다(TASK_namecheck).
    _m = os.environ.get("HEJO_MODEL", "").lower()
    make_planner.wants_browser = a.backend == "openai" and (os.environ.get("HEJO_PLANNER") == "kormo" or "kormo" in _m)

    brain = Brain(make_planner, Limits.from_env(), transcribe)
    if transcribe:
        brain.talk_down = getattr(voice, "talk_down", None)
        brain.voice_ready = getattr(voice, "ready", None)   # 윈도우: 올리는 중이면 「받아쓰기 준비 중」

    def kill_children():
        # serve 가 띄운 자식(음성 서버·codex exec)만 끈다.
        if transcribe:
            try:
                from . import voice
                voice.close()
            except Exception:
                pass
        if os.name == "nt":
            return   # 윈도: 자식은 Job 개체에 묶여 브레인이 끝나면 같이 끝난다(_kill_children_on_exit)
        subprocess.run(["pkill", "-TERM", "-P", str(os.getpid())], stdin=subprocess.DEVNULL,
                       capture_output=True)

    def hard_exit():
        kill_children()
        sys.stdout.flush(); sys.stderr.flush()
        os._exit(0)

    async def main():
        await brain.start()
        print(json.dumps({"serving": str(brain.path), "backend": a.backend or "app-server"}), flush=True)
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        if os.name == "nt":
            for sig in (signal.SIGINT, signal.SIGBREAK):
                signal.signal(sig, lambda *_: loop.call_soon_threadsafe(stop.set))
        else:
            for sig in (signal.SIGINT, signal.SIGTERM):
                loop.add_signal_handler(sig, stop.set)
        await stop.wait()
        # 2초 안에 끝나게: 정리가 막히면 1.8초에 강제로 끝낸다.
        t = threading.Timer(1.8, hard_exit)
        t.daemon = True
        t.start()
        await brain.close(timeout=1.0)

    loop = asyncio.new_event_loop()
    try:
        loop.run_until_complete(main())
    finally:
        # asyncio.run 은 돌고 있는 스레드(받아쓰기·codex)를 기다리므로 쓰지 않는다.
        hard_exit()
    return 0


def cmd_run(a) -> int:
    from .control import ControlError, run
    if not a.text and not a.audio:
        return _out({"ok": False, "error": "give text or --audio"}, False)
    try:
        r = run(text=a.text, audio_path=os.path.abspath(a.audio) if a.audio else None,
                timeout=a.timeout, send_only_to=a.send_only_to)
    except ControlError as e:
        return _out({"ok": False, "error": str(e)}, False)
    r.pop("type", None)
    return _out(r, bool(r.get("ok")))


def cmd_stop(a) -> int:
    from .control import ControlError, stop
    try:
        return _out(stop(), True)
    except ControlError as e:
        return _out({"ok": False, "error": str(e)}, False)


def cmd_steer(a) -> int:
    """도중에 바로잡기: 지금 하는 일에 말을 얹는다. 하던 일이 없으면 ok=false."""
    from .control import ControlError, steer
    try:
        r = steer(a.text)
        return _out(r, r["ok"])
    except ControlError as e:
        return _out({"ok": False, "error": str(e)}, False)


def cmd_doctor(a) -> int:
    from .control import status
    from .protocol import runs_dir
    checks = {}
    checks["python"] = {"ok": sys.version_info >= (3, 12), "version": sys.version.split()[0]}
    codex = shutil.which(os.environ.get("HEJO_CODEX", "codex"))
    checks["codex"] = {"ok": bool(codex), "path": codex}
    if codex:
        try:
            p = subprocess.run([codex, "login", "status"], stdin=subprocess.DEVNULL,
                               capture_output=True, text=True, timeout=20)
            txt = (p.stdout + p.stderr).strip().splitlines()
            checks["codex_login"] = {"ok": p.returncode == 0, "detail": txt[-1] if txt else ""}
        except subprocess.TimeoutExpired:
            checks["codex_login"] = {"ok": False, "detail": "timeout"}
    try:
        from . import voice  # noqa: F401
        checks["voice_module"] = {"ok": True}
    except Exception as e:
        checks["voice_module"] = {"ok": False, "error": str(e)}
    rd = runs_dir()
    try:
        rd.mkdir(parents=True, exist_ok=True)
        checks["runs_dir"] = {"ok": os.access(rd, os.W_OK), "path": str(rd)}
    except OSError as e:
        checks["runs_dir"] = {"ok": False, "error": str(e)}
    st = status()
    checks["brain"] = {"ok": st["running"], "socket": st["socket"]}
    ok = all(c["ok"] for k, c in checks.items() if k != "brain")
    return _out({"ok": ok, "checks": checks}, ok)


def cmd_mcp(a) -> int:
    from .mcp_server import main
    main()
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="hejo")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve")
    s.add_argument("--backend", choices=["exec", "app-server", "openai"], default=os.environ.get("HEJO_BACKEND", "app-server"))
    s.add_argument("--no-voice", action="store_true")
    r = sub.add_parser("run")
    r.add_argument("text", nargs="?")
    r.add_argument("--audio")
    r.add_argument("--timeout", type=float, default=700.0)  # 브레인 기본 한도 600초 + 여유
    # 이 작업에서만: 메신저 창 제목이 이것과 글자까지 같으면 묻지 않고 보낸다. 다른 곳이면 거절하고 끝낸다. 저장하지 않는다.
    r.add_argument("--send-only-to", dest="send_only_to", default=None, metavar="제목")
    sub.add_parser("stop")
    sub.add_parser("steer").add_argument("text")
    sub.add_parser("doctor")
    sub.add_parser("mcp")
    a = ap.parse_args(argv)
    return {"serve": cmd_serve, "run": cmd_run, "stop": cmd_stop, "steer": cmd_steer, "doctor": cmd_doctor,
            "mcp": cmd_mcp}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
