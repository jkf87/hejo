"""브레인 소켓 서버와 되풀이(묶음 실행 → 결과 확인 → 다음 묶음)."""
from __future__ import annotations

import asyncio
import math
import base64
import hmac
import inspect
import io
import json
import itertools
import secrets
import sys
import re
import os
import time
from dataclasses import dataclass, field, replace
from pathlib import Path

from . import safety
from .planner import Step
from .protocol import decode, encode, now, sock_path, tcp_port, conn_path, split_path, code_url
from .runlog import RunLog, new_task_id
from .scan import Overlap, cover, overlap, read_band


@dataclass
class Limits:
    max_actions: int = 120
    max_calls: int = 60
    max_seconds: float = 600.0
    wrap_frac: float = 0.85       # 한도의 이 비율에 닿으면 「지금까지 본 것으로 끝내라」를 넣는다
    wrap_calls_left: int = 2      # 호출이 이만큼 남아도 같다
    memo_chars: int = 8000        # 작업 하나의 메모 합계 상한
    prev_window: float = 600.0    # 이 시간 안에 끝난 앞 작업을 다음 작업에 자료로 넣는다
    scan_frac: float = 0.8        # scan 목표 이동량(그림에서 변한 영역의 높이 대비)
    repeat_stop: int = 3          # 같은 화면 + 같은 묶음이 이 횟수면 멈춘다
    frame_wait: float = 5.0       # capture 뒤 프레임을 기다리는 시간
    result_wait: float = 20.0     # 묶음 결과를 기다리는 시간(긴 글은 글자 수만큼 더 기다린다)
    text_char_wait: float = 0.06  # 글 한 글자에 더 기다리는 시간(앱은 약 0.03~0.04초/글자. 697글자가 20초에 끊긴 일, 12-28)
    confirm_wait: float = 30.0    # 확인 답을 기다리는 시간. 없으면 실행하지 않는다
    expire_frac: float = 0.75     # 맥 앱은 묶음을 받은 뒤 result_wait × 이 비율이 지난 동작을 스스로 버린다(expired)
    ping_wait: float = 2.0        # ping 에 맥 앱 답을 기다리는 시간
    max_sends: int = 1            # 한 작업에서 메신저 보내기 상한. 넘으면 끝낸다
    front_wait: float = 0.5       # front_title 물음에 답을 기다리는 시간
    settle_delay: float = 0.3     # 마지막 동작이 끝난 뒤 capture 전까지 기다림
    settle_max: float = 1.5       # 화면이 계속 바뀌면 이 시간까지 다시 찍는다
    settle_gap: float = 0.12      # 다시 찍는 간격
    precheck_box: tuple = (120, 80)  # 누르기 직전 비교할 둘레(가로, 세로)

    @classmethod
    def from_env(cls, env=None) -> "Limits":
        """HEJO_MAX_SECONDS · HEJO_MAX_CALLS · HEJO_MAX_ACTIONS · HEJO_MEMO_CHARS."""
        env = os.environ if env is None else env
        kw = {}
        for name, key, typ in (("max_seconds", "HEJO_MAX_SECONDS", float),
                               ("max_calls", "HEJO_MAX_CALLS", int),
                               ("max_actions", "HEJO_MAX_ACTIONS", int),
                               ("memo_chars", "HEJO_MEMO_CHARS", int),
                               ("max_sends", "HEJO_MAX_SENDS", int)):
            v = env.get(key)
            if v:
                try:
                    if typ(v) > 0:
                        kw[name] = typ(v)
                except ValueError:
                    pass
        return cls(**kw)


def frame_hash(jpeg_b64: str) -> str:
    """작은 흑백으로 줄여 비교한다(JPEG 잡음에 덜 흔들리게)."""
    try:
        from PIL import Image
        im = Image.open(io.BytesIO(base64.b64decode(jpeg_b64))).convert("L").resize((32, 20))
        return bytes(v // 16 for v in im.tobytes()).hex()
    except Exception:
        return str(hash(jpeg_b64))


def _gray(jpeg_b64: str):
    from PIL import Image
    return Image.open(io.BytesIO(base64.b64decode(jpeg_b64))).convert("L")


def changed_fraction(a_b64: str, b_b64: str, box=None, thresh: int = 40) -> float:
    """두 프레임에서 밝기 차가 thresh 넘는 픽셀의 비율. box=(x0,y0,x1,y1)이면 그 안만 본다."""
    from PIL import ImageChops
    try:
        a, b = _gray(a_b64), _gray(b_b64)
    except Exception:
        return 1.0
    if a.size != b.size:
        return 1.0
    if box:
        a, b = a.crop(box), b.crop(box)
    elif a.width > 264:  # 전체 비교는 1/4로 줄여서
        sz = (a.width // 4, a.height // 4)
        a, b = a.resize(sz), b.resize(sz)
    d = ImageChops.difference(a, b).point(lambda v: 255 if v > thresh else 0)
    hist = d.histogram()
    n = a.width * a.height
    return hist[255] / n if n else 0.0


def frames_same(a: dict, b: dict) -> bool:
    # 커서·깜박임 정도(전체의 0.3% 미만)는 같은 화면으로 본다.
    return changed_fraction(a.get("jpeg_b64", ""), b.get("jpeg_b64", "")) < 0.003


def scan_same(a: dict, b: dict) -> bool:
    """작은 목록에서 여러 줄의 번호만 바뀌면 축소한 전체 화면은 같아 보일 수 있다."""
    if a.get("jpeg_b64") and a["jpeg_b64"] == b.get("jpeg_b64"):
        return True
    if not frames_same(a, b):
        return False
    from PIL import ImageChops
    delta = ImageChops.difference(_gray(a["jpeg_b64"]), _gray(b["jpeg_b64"]))
    return sum(delta.point(lambda v: 255 if v > 60 else 0).getprojection()[1]) < 48


def scan_overlap(a: dict, b: dict, direction: str) -> Overlap | None:
    return _scan_pair(a, b, direction, None)[0]


def _scan_pair(a: dict, b: dict, direction: str, source: str | None) -> tuple[Overlap | None, str | None]:
    """원본으로 맞춘 뒤 두 번째 그림을 다시 디코딩하지 않고 모델용 사본을 만든다."""
    from PIL import Image
    try:
        prev = _gray(a["jpeg_b64"])
        image = Image.open(io.BytesIO(base64.b64decode(b["jpeg_b64"])))
        curr = image.convert("L")
        match = overlap(prev, curr, direction)
    except (KeyError, TypeError, ValueError, OSError):
        return None, None
    if not match or not source:
        return match, None
    band = read_band(prev, curr, match, direction)
    if not band:
        return match, None
    path = Path(source)
    view = path.with_name(path.stem + "_read.png")
    try:
        cover(image, band, direction)
        image.save(view, compress_level=1)
    except (OSError, ValueError):
        return match, None  # 사본을 만들지 못해도 원본을 보여 주고 이동 판정은 유지한다.
    return match, str(view)


def region_changed(a: dict, b: dict, x: int, y: int, bw: int = 120, bh: int = 80) -> bool:
    w, h = int(a.get("w") or 0), int(a.get("h") or 0)
    box = (max(0, x - bw // 2), max(0, y - bh // 2), min(w, x + bw // 2), min(h, y + bh // 2))
    if box[2] <= box[0] or box[3] <= box[1]:
        return False
    # 커서(약 20x20)는 둘레의 5% 남짓이다. 12%를 넘게 바뀌어야 다른 화면으로 본다.
    return changed_fraction(a.get("jpeg_b64", ""), b.get("jpeg_b64", ""), box) > 0.12


class Conn:
    def __init__(self, reader, writer, role):
        self.reader, self.writer, self.role = reader, writer, role

    async def send(self, msg: dict):
        try:
            self.writer.write(encode(msg))
            await self.writer.drain()
        except (ConnectionError, RuntimeError):
            pass


@dataclass
class Task:
    task_id: str
    text: str
    source: str
    log: RunLog
    stt_ms: int = 0
    hear: tuple | None = None   # (Speech, partial_seq, tail_silent): 키를 뗀 audio 의 미리 받아쓰기
    t_start: float = field(default_factory=now)
    actions: int = 0
    calls: int = 0
    tokens: dict = field(default_factory=lambda: {"input": 0, "cached": 0, "output": 0})
    history: list = field(default_factory=list)
    inked: bool = False           # 이번 작업에서 ink 가 성공한 적이 있는가
    discarded: int = 0            # 누르기 직전 화면이 달라 버린 묶음 수
    conn: object = None           # 작업을 시작한 control 연결
    last_t_end: float = 0.0       # 마지막 동작이 끝난 시각(맥 앱 시계)
    plan_seq: int | None = None   # 지금 묶음을 계획할 때 모델이 본 프레임의 seq
    plan_frame_wh: tuple | None = None  # 그 프레임의 크기(이름표 자리 비교용)
    replans: int = 0              # 앱이 모니터 바뀜·모르는 frame_seq 로 돌려보내 다시 계획한 횟수
    stopped: bool = False
    memos: list = field(default_factory=list)  # 모델이 화면에서 읽어 적은 사실(오래된 것 먼저)
    memo_trimmed: int = 0         # 상한 때문에 잘라 버린 메모 글자 수
    pending: list = field(default_factory=list)  # scan 으로 받은 프레임. 다음 호출에 한꺼번에 넣는다
    scan_info: str = ""           # scan 결과 설명(다음 프롬프트용)
    prev: dict | None = None      # 10분 안에 끝난 앞 작업(자료)
    app_missing: list = field(default_factory=list)  # open_app 이 못 찾은 이름(차례대로)
    scroll_net: int = 0           # 읽기만 하는 동안 굴린 양(아래로 +, 프레임 px). 누르거나 쓰면 0
    scroll_xy: tuple | None = None  # 마지막으로 굴린 자리
    verify_scroll: bool = False   # KORMo는 다음 판단에서 확인한 이동만 더한다.
    scroll_view: tuple | None = None
    send_only_to: str | None = None  # run --send-only-to: 이 제목(글자까지 같음)으로만 묻지 않고 보낸다. 다른 곳은 거절하고 끝
    sends: int = 0                # 보내기(send_ok 를 붙여 다시 보낸 동작) 수
    last_text: str = ""           # 이 작업에서 마지막으로 친 글(보내기 확인 창에 앞 300자)
    front_title: str | None = None  # 마지막으로 기록한 메신저 창 제목
    read_room: str | None = None  # 측정이 준 읽을 방 이름(일치 판정·열린 창 찾기에만)
    send_tries: int = 0           # 허락된 보내기를 넣었는데 앱이 「안 나감(sent:false)」이라고 한 횟수
    messenger_seen: bool = False  # 이 작업에서 맨 앞이 메신저였던 적이 있다
    open_windows: list = field(default_factory=list)  # 찾는 제목(허락된 곳·읽을 방) 가운데 열린 창
    bounced: bool = False         # 보낸 횟수 0으로 끝내려 해 한 번 되돌렸다
    sent_to: str | None = None    # 앱이 sent:true(글 칸이 빔)로 확인한 보내기의 받는 곳
    steers: list = field(default_factory=list)  # 작업 도중에 사용자가 한 말(오래된 것 먼저). text 는 처음 지시 그대로 둔다
    refused: int = 0              # 브레인이 보내지 않고 돌려보낸 묶음 수(코드 주소·개발자 도구)
    ink_bounced: bool = False     # 멀리 놓인 이름표로 끝내려 해 한 번 되돌렸다
    boxed: bool = False           # 이번 작업에서 box 를 보냈다(첫 box 에 fresh 를 붙여 앞 작업 상자를 지울지 정한다)
    name_unread: int = 0          # 이름 관문(guard_names)을 붙였는데 앱이 그 자리 이름을 못 읽은 누르기 수

    def memo_text(self) -> str:
        return "\n".join(self.memos)

    def add_scroll(self, item):
        xy = (item["x"], item["y"])
        if self.verify_scroll and xy != self.scroll_xy:
            self.scroll_net = 0  # 서로 다른 목록에서 굴린 양을 한 자리에 되돌리지 않는다.
        self.scroll_net += int(item.get("px") or 0) * (1 if item.get("dir") == "down" else -1)
        self.scroll_xy = xy

    def said(self) -> str:
        """처음 지시와 도중에 한 말을 한 글로."""
        return self.text + "".join(f"\n(도중에 한 말) {s}" for s in self.steers)

    def carry_from(self, old: "Task"):
        """도중에 한 말로 이어 받을 때: 한 일·메모·보내기 횟수를 그대로 넘긴다(보내기 상한이 새로 시작되지 않는다)."""
        for k in ("prev", "memos", "sends", "send_tries", "sent_to", "send_only_to", "read_room", "last_text",
                  "front_title", "messenger_seen", "open_windows", "scroll_net", "scroll_xy", "scroll_view"):
            setattr(self, k, getattr(old, k))
        self.history = [replace(s, old=True) for s in old.history[-STEER_KEEP:]]


class Speech:
    """말하기 키 한 번 누름의 미리 받아쓰기(audio_partial). 앞 것이 돌면 줄 세우지 않고 가장 새것만 받아쓴다."""
    MAX_PARTIALS = 12

    def __init__(self, steering: bool, typed: bool = False):
        self.steering = steering
        self.typed = typed         # 타이핑 칸(type_open)으로 연 것
        self.handed = None         # 말하기로 바꿔 플래너를 넘긴 새 누름   # 누를 때 하던 일이 있었다: 받아쓰기만 미리 한다(prefetch·prepare 없음)
        self.max_seq = 0
        self.futs: dict[int, asyncio.Future] = {}
        self.pending = None        # (seq, path, fut) 아직 시작하지 않은 가장 새것
        self.running = None
        self.worker = None
        self.shown = 0
        self.text = ""
        self.prepared = False
        self.planner = None
        self.planner_kw = None
        self.planner_job = None
        self.closed = False
        self.warn_warming = False  # 「받아쓰기 준비 중」을 이미 알렸다


WARMING_TEXT = "받아쓰기 준비 중"


def _confirm_delete_default() -> bool:
    return os.getenv("HEJO_CONFIRM_DELETE") != "0"


class Brain:
    def __init__(self, planner_factory, limits: Limits | None = None, transcribe=None):
        self.planner_factory = planner_factory
        self.limits = limits or Limits()
        self.transcribe = transcribe
        self.mac: Conn | None = None
        self.controls: set[Conn] = set()
        self.screen: dict = {}
        self.frame: dict | None = None
        self.frame_event = asyncio.Event()
        self.results: dict[str, dict] = {}
        self.result_event = asyncio.Event()
        self.confirms: dict[str, asyncio.Future] = {}
        self.pings: dict[str, asyncio.Future] = {}
        self.task: Task | None = None
        self.job: asyncio.Task | None = None
        self.state = "idle"
        self._ids = itertools.count(1)
        self.server = None
        self.conns: set[Conn] = set()
        self.locked = False                  # 앱의 lock 메시지. 옛 앱은 보내지 않으므로 기본은 풀림
        self.screen_gen = 0                  # screen 메시지(모니터·geometry 바뀜)를 받은 횟수
        self.frame_gen: dict[int, int] = {}  # 프레임 seq → 받을 때의 screen_gen
        self.handlers: set[asyncio.Task] = set()
        self.planner = None
        self.last_done: dict | None = None   # 마지막으로 끝난 작업(다음 작업이 이어 받는다)
        self.talk_down = None                # 말하기 키 누름 → 모델 깨우기(voice.talk_down). 없으면 caps 에 넣지 않는다
        self.voice_ready = None              # 받아쓰기 모델을 다 올렸나(voice.ready). 없으면 늘 준비된 것으로 본다
        self.talk_down_jobs: set = set()
        self.mac_caps: set[str] = set()      # 맥 앱 hello 의 caps(front_title·send_guard). 옛 앱은 비어 있다
        self.fronts: dict[str, asyncio.Future] = {}
        self.mac_os = "mac"                  # 앱 hello 의 os("windows" 면 윈도 지시문·관문). 없으면 맥
        self.confirm_delete = _confirm_delete_default()
        self.token: str | None = None        # TCP 모드: 이번 실행의 토큰(hello 에 같은 값이 있어야 받는다)
        self.stops = 0                       # 사용자 멈춤·잠김 등으로 끊은 횟수(듣는 사이에 멈췄는지 본다)
        self.hearing = 0                     # 도중에 한 말을 알아듣는 중인 수. 0 이 될 때까지 새 동작을 보내지 않는다
        self.heard = asyncio.Event()
        self.heard.set()
        self.steer_lock = asyncio.Lock()     # 잇따라 한 말을 차례대로 넣는다
        self.steer_jobs: set[asyncio.Task] = set()
        self.placed: list[dict] = []         # 지금 묶음에서 앱이 알린 이름표 자리(ink_placed)
        self.speech: Speech | None = None    # 지금 누름의 미리 받아쓰기(audio_partial). LIVE_CONTRACT
        self.speech_jobs: set[asyncio.Task] = set()

    # ---------- 연결 ----------
    async def start(self, path=None):
        port = tcp_port() if path is None else None
        if port is not None:
            return await self._start_tcp(port)
        path = path or sock_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            path.unlink()
        self.server = await asyncio.start_unix_server(self.handle, path=str(path), limit=64 * 1024 * 1024)
        os.chmod(path, 0o600)
        self.path = path
        return self.server

    async def _start_tcp(self, port: int):
        """윈도우: 127.0.0.1 에만 연다(바깥 주소·방화벽 규칙 없음). 실행마다 새 토큰을 brain.json 에 쓴다."""
        self.token = secrets.token_hex(16)
        self.server = await asyncio.start_server(self.handle, host="127.0.0.1", port=port, limit=64 * 1024 * 1024)
        real = self.server.sockets[0].getsockname()[1]
        cp = conn_path()
        cp.parent.mkdir(parents=True, exist_ok=True)
        tmp = cp.with_suffix(".tmp")
        tmp.write_text(json.dumps({"host": "127.0.0.1", "port": real, "token": self.token, "pid": os.getpid()}), encoding="utf-8")
        if os.name != "nt":
            os.chmod(tmp, 0o600)
        os.replace(tmp, cp)
        self.path = cp
        return self.server

    async def close(self, timeout: float = 1.5):
        """연결을 먼저 닫는다. Python 3.12 의 wait_closed 는 열린 연결이 모두 끝날 때까지 기다린다."""
        self._drop_speech("closing")
        if self.planner is not None and hasattr(self.planner, "close"):
            try:
                self.planner.close()  # 돌고 있는 codex exec 를 끊어 스레드가 풀리게 한다
            except Exception:
                pass
        if self.job and not self.job.done():
            try:
                await asyncio.wait_for(self.cancel("server closing"), timeout / 2)
            except (asyncio.TimeoutError, Exception):
                pass
        if self.server:
            self.server.close()
        for c in list(self.conns):
            try:
                c.writer.close()
            except Exception:
                pass
        for t in list(self.handlers):
            t.cancel()
        if self.server:
            try:
                await asyncio.wait_for(self.server.wait_closed(), timeout / 2)
            except asyncio.TimeoutError:
                pass
        try:
            self.path.unlink()
        except (OSError, AttributeError):
            pass

    async def handle(self, reader, writer):
        me = asyncio.current_task()
        if me:
            self.handlers.add(me)
        try:
            await self._handle(reader, writer)
        except asyncio.CancelledError:
            pass
        finally:
            if me:
                self.handlers.discard(me)

    async def _handle(self, reader, writer):
        line = await reader.readline()
        hello = decode(line) if line else None
        if not hello or hello.get("type") != "hello" or hello.get("role") not in ("mac", "control"):
            writer.close()
            return
        if self.token is not None and not hmac.compare_digest(str(hello.get("token") or ""), self.token):
            writer.close()   # TCP 모드: 토큰이 다르면 받지 않는다
            return
        conn = Conn(reader, writer, hello["role"])
        self.conns.add(conn)
        if conn.role == "mac":
            self.mac = conn
            self.confirm_delete = _confirm_delete_default()   # settings가 없는 옛 앱에 앞 연결의 설정을 넘기지 않는다
            self.mac_caps = {c for c in (hello.get("caps") or []) if isinstance(c, str)}
            self.mac_os = hello.get("os") if hello.get("os") in ("mac", "windows") else "mac"
            caps = (["talk_down"] if self.talk_down else []) + (["audio_partial"] if self.transcribe else []) \
                + ["type_open"] + (["browser_info"] if self.wants_browser() else [])
            extra = {"guard_words": safety.guard_words(), "guard_short": safety.guard_short()} if "read_name" in self.mac_caps else {}   # TASK_namelessguard
            await conn.send({"type": "status", "state": self.state, "text": "", **({"caps": caps} if caps else {}), **extra})
        else:
            self.controls.add(conn)
        try:
            while True:
                line = await reader.readline()
                if not line:
                    break
                msg = decode(line)
                if msg and conn.role == "mac" and self.mac is not conn and msg["type"] == "settings":
                    continue   # 새 연결 뒤에 도착한 이전 앱의 설정
                if msg:
                    await (self.on_mac(msg) if conn.role == "mac" else self.on_control(conn, msg))
        except (ConnectionError, asyncio.LimitOverrunError, ValueError):
            pass
        finally:
            if conn.role == "mac" and self.mac is conn:
                self.mac = None
            self.controls.discard(conn)
            self.conns.discard(conn)
            writer.close()
            # run 으로 작업을 시작한 control 이 끊기면 그 작업을 멈춘다.
            if conn.role == "control" and self.task and self.task.conn is conn:
                await self.cancel("control disconnected")

    def _log(self, direction, msg):
        if self.task and not self.task.log._f.closed:
            self.task.log.event(direction, msg)

    async def to_mac(self, msg):
        self._log("out", msg)
        if self.mac:
            await self.mac.send(msg)

    async def broadcast(self, msg, mac=True):
        """status·finish: 맥 앱과 모든 control 에 보낸다."""
        self._log("out", msg)
        if self.mac and mac:
            await self.mac.send(msg)
        for c in list(self.controls):
            await c.send(msg)

    def _arm_wait(self, planner, task):
        """ChatGPT(app-server) 첫 응답이 늦을 때: 상태 띠 알림, 아직 아무 동작도 안 했으면 한 번 다시 띄워 묻기."""
        c = getattr(planner, "client", None)
        if c is None or not hasattr(c, "on_slow"):
            return
        loop = asyncio.get_running_loop()

        def slow():
            asyncio.run_coroutine_threadsafe(self.set_status("thinking", SLOW_TEXT), loop)
        c.on_slow = slow
        c.may_restart = lambda: not any(st.items for st in task.history)

    async def set_status(self, state, text=""):
        self.state = state
        await self.broadcast({"type": "status", "state": state, "text": text})

    # ---------- 받은 메시지 ----------
    async def on_mac(self, msg):
        t = msg["type"]
        if t not in ("frame", "front_title", "settings"):   # 모르는 설정 필드는 기록에도 담지 않는다
            self._log("in", msg)
        if t == "screen":
            self.screen = msg
            self.screen_gen += 1
        elif t == "frame":
            self.frame = msg
            if isinstance(msg.get("seq"), int):
                self.frame_gen[msg["seq"]] = self.screen_gen
                if len(self.frame_gen) > 256:
                    self.frame_gen.pop(next(iter(self.frame_gen)))
            self.frame_event.set()
            if self.task and self.state in ("thinking", "acting"):
                self._log("in", msg)
        elif t == "result":
            self.results[str(msg.get("id"))] = msg
            self.result_event.set()
        elif t == "ink_placed":
            self.placed.append(msg)   # 이름표가 놓인 자리(ink 결과보다 먼저 온다). 멀리 놓였으면 결과에 적는다
        elif t == "pong":
            f = self.pings.pop(str(msg.get("id")), None)
            if f and not f.done():
                f.set_result(msg)
        elif t == "front_title":
            f = self.fronts.pop(str(msg.get("id")), None)
            if f and not f.done():
                f.set_result(msg)
        elif t == "confirm_reply":
            f = self.confirms.pop(str(msg.get("id")), None)
            if f and not f.done():
                f.set_result(bool(msg.get("allow")))
        elif t == "stop":
            await self.cancel("stopped by user")
        elif t == "lock":
            self.locked = bool(msg.get("locked"))
            if self.locked:
                self._drop_speech("locked")
                # 도중에 잠기면 바로 멈춘다. 잠금을 풀려고 하지 않는다.
                await self.cancel(LOCKED_ERR, LOCKED_MID)
        elif t == "talk_down":
            # 키를 누른 순간: 모델 깨우기만 옆에서 보낸다. 녹음·화면은 이것을 기다리지 않는다.
            if self.talk_down and len(self.talk_down_jobs) < 2:
                j = asyncio.ensure_future(asyncio.to_thread(self._talk_down))
                self.talk_down_jobs.add(j)
                j.add_done_callback(self.talk_down_jobs.discard)
            self._begin_speech()
        elif t == "audio_partial":   # 말이 잠깐 멈췄을 때까지의 녹음: 뒤에서 미리 받아쓴다
            self._on_partial(msg)
        elif t == "talk_drop":       # 앱이 녹음을 버렸다(너무 짧음·잠김)
            self._drop_speech("talk_drop")
        elif t == "type_open":       # 타이핑 칸을 열었다: 하던 일이 없으면 플래너를 미리 만들고 화면을 미리 읽힌다
            self._begin_speech(typed=True)
        elif t == "type_close":      # 보내지 않고 닫았다
            if self.speech and self.speech.typed:
                self._drop_speech("type_close")
        elif t == "mode":   # 앱이 고른 모드. 앱은 로컬인데 이 브레인이 로컬이 아니면 작업을 받지 않는다
            m = msg.get("mode")
            self.app_mode = m if m in ("chatgpt", "local") else None
        elif t == "settings":
            value = msg.get("confirm_delete")
            if isinstance(value, bool):
                self.confirm_delete = value
        elif t == "text":   # 앱의 「글로 지시하기」. 하던 일이 있으면 도중에 얹는다(steer)
            text = str(msg.get("text") or "").strip()[:2000]
            if not text:
                return
            sp = self.speech if self.speech and self.speech.typed else None
            if sp:
                self.speech = None
            if self.job and not self.job.done():
                self._release_speech(sp, "steer")
                j = asyncio.create_task(self.steer(None, text=text))
                self.steer_jobs.add(j)
                j.add_done_callback(self.steer_jobs.discard)
            else:
                hear = (sp, None, False) if sp else None
                await self.start_task(None, text, source="typed", hear=hear)
                if hear and (self.task is None or self.task.hear is not hear):
                    self._release_speech(sp, "not started")
        elif t == "audio":
            hear = self._take_speech(msg)
            if self.job and not self.job.done():
                j = asyncio.create_task(self.steer(msg.get("path"), hear=hear))   # 받아쓰는 동안에도 멈춤 키를 듣게 따로 돌린다
                self.steer_jobs.add(j)
                j.add_done_callback(self.steer_jobs.discard)
            else:
                await self.start_task(None, None, audio_path=msg.get("path"), source="voice", hear=hear)
                if hear and (self.task is None or self.task.hear is not hear):   # 시작하지 않았다(바쁨·모드 다름)
                    self._release_speech(hear[0], "not started")

    def _talk_down(self):
        try:
            r = self.talk_down()
            print(json.dumps({"voice": "warm", "result": r}), file=sys.stderr, flush=True)
        except Exception as e:   # 깨우기 실패는 받아쓰기를 막지 않는다
            print(json.dumps({"voice": "warm failed", "error": type(e).__name__}), file=sys.stderr, flush=True)

    async def on_control(self, conn, msg):
        t = msg["type"]
        if t == "task":
            only, room = msg.get("send_only_to"), msg.get("read_room")
            await self.start_task(conn, msg.get("text"), audio_path=msg.get("audio_path"),
                                  source="audio" if msg.get("audio_path") else "text",
                                  send_only_to=only if isinstance(only, str) and only else None,
                                  read_room=room if isinstance(room, str) and room else None)
        elif t == "steer":   # 글로 하는 「도중에 바로잡기」. 하던 일이 없으면 아무것도 하지 않는다
            going, text = bool(self.job and not self.job.done()), str(msg.get("text") or "").strip()
            path = msg.get("audio_path") if isinstance(msg.get("audio_path"), str) else None
            await conn.send({"type": "steered", "ok": going and bool(text or path)})
            if going and path and not text:   # 녹음으로 하는 바로잡기: 앱의 작업 중 audio 와 같은 길
                j = asyncio.create_task(self.steer(path))
                self.steer_jobs.add(j)
                j.add_done_callback(self.steer_jobs.discard)
            elif going and text:
                await self.steer(None, text)
        elif t == "stop":
            self._log("in", msg)
            await self.cancel("stopped by control")
        elif t == "ping":
            await conn.send(await self.ping_mac())

    async def ping_mac(self) -> dict:
        """맥 앱이 답하는지 본다(동작 없음). 비교 실행기가 과제 사이에 쓴다."""
        out = {"type": "pong", "ok": False, "task": bool(self.job and not self.job.done())}
        if not self.mac:
            return {**out, "error": "mac app not connected"}
        pid = f"p{next(self._ids)}"
        fut = asyncio.get_running_loop().create_future()
        self.pings[pid] = fut
        await self.mac.send({"type": "ping", "id": pid})
        try:
            r = await asyncio.wait_for(fut, self.limits.ping_wait)
        except asyncio.TimeoutError:
            self.pings.pop(pid, None)
            return {**out, "error": "no pong"}
        return {**out, "ok": True, "busy": bool(r.get("busy")), "confirm": bool(r.get("confirm"))}

    async def abandon(self, task_id, reason):
        """앱에 취소를 보낸다: 그 작업(task_id None 이면 모두)의 실행 줄을 비우고, 돌던 동작을 멈추고, 확인 창을 닫는다.
        버려진 동작이 나중에(확인 창을 누른 뒤 등) 실행되지 않게 한다(FIX_W7_1)."""
        for cid, f in list(self.confirms.items()):
            if not f.done():
                f.cancel()
            self.confirms.pop(cid, None)
        await self.to_mac({"type": "cancel", "task_id": task_id, "reason": reason})

    # ---------- 일 시작·멈춤 ----------
    # ---------- 말하는 도중 미리 받아쓰기 ----------
    def _spawn(self, coro):
        j = asyncio.ensure_future(coro)
        self.speech_jobs.add(j)
        j.add_done_callback(self.speech_jobs.discard)
        return j

    def wants_browser(self) -> bool:
        """플래너가 브라우저 정보(웹 내용 자리·주소·탭)를 쓰는가. 만드는 함수의 wants_browser 로 안다(KORMo).
        ChatGPT 모드 플래너는 없으므로 앱이 browser 를 붙이지 않는다."""
        return bool(getattr(self.planner_factory, "wants_browser", False))

    @staticmethod
    def _give_browser(planner, frame):
        """프레임에 browser 가 있으면 플래너 set_browser 로 넘긴다(prefetch·prepare·plan 전에). 없는 플래너는 건너뛴다."""
        b = frame.get("browser") if isinstance(frame, dict) else None
        f = getattr(planner, "set_browser", None)
        if f and (b is not None or getattr(planner, "verifies_scroll", False)):
            try:
                f(b)
            except Exception:
                pass

    def _planner_kw(self) -> dict:
        kw = {}
        if self.mac_os != "mac" and _accepts(self.planner_factory, "os_name"):
            kw["os_name"] = self.mac_os
        if "box" in self.mac_caps and _accepts(self.planner_factory, "caps"):
            kw["caps"] = tuple(sorted(self.mac_caps))   # 앱이 box 를 알 때만 지시문·출력 틀에 box 를 넣는다
        return kw

    def _begin_speech(self, typed: bool = False):
        """키 누름·타이핑 칸 열기: 새 누름을 연다. 앞 누름이 아직 남아 있으면(녹음을 보내지 않음) 버린다.
        타이핑 칸을 열어 둔 채 말하기로 바꾸면 칸이 미리 만든 플래너를 이어 받는다."""
        old = self.speech
        self.speech = None
        if self.locked:
            self._release_speech(old, "locked")
            return
        sp = Speech(steering=bool(self.job and not self.job.done()), typed=typed)
        if (old and old.typed and not old.closed and not sp.steering and old.planner_job
                and (old.planner_job.done() is False or old.planner is not None)):
            sp.planner_job, sp.planner, sp.planner_kw = old.planner_job, old.planner, old.planner_kw
            old.planner, old.planner_job = None, None
            old.handed = sp   # 아직 만드는 중이면 다 만든 뒤 sp 로 넘긴다
        self._release_speech(old, "new open")
        self.speech = sp
        if sp.planner_job:
            return
        # 하던 일이 있으면(도중에 바로잡기) 받아쓰기만 미리 한다. 말하기는 새 앱(audio_partial)일 때만 플래너를 미리 만든다.
        if not sp.steering and (typed or "audio_partial" in self.mac_caps) and self.planner_factory:
            sp.planner_job = self._spawn(self._early_planner(sp, self.frame))

    async def _early_planner(self, sp: "Speech", frame):
        kw = self._planner_kw()
        try:
            p = await asyncio.to_thread(self.planner_factory, **kw)
        except Exception as e:
            print(json.dumps({"speech": "early planner failed", "error": type(e).__name__}), file=sys.stderr, flush=True)
            return
        while sp.handed is not None:   # 타이핑 칸 → 말하기로 넘어갔다
            sp = sp.handed
        sp.planner, sp.planner_kw = p, kw
        if sp.closed:
            self._release_speech(sp, "closed before planner")
            return
        self._give_browser(p, frame)
        f = getattr(p, "prefetch", None)
        if f and frame:
            try:
                await asyncio.to_thread(f, frame)
            except Exception:
                pass

    def _voice_warming(self) -> bool:
        """받아쓰기 모델을 아직 올리는 중인가(윈도우 CPU 는 10초 넘게 걸린다)."""
        f = self.voice_ready
        if f is None:
            return False
        try:
            return not f()
        except Exception:
            return False

    def _on_partial(self, msg):
        path, seq = msg.get("path"), msg.get("seq")
        if not self.transcribe or not isinstance(path, str) or not isinstance(seq, int) or isinstance(seq, bool) or self.locked:
            return
        sp = self.speech
        if sp is None:   # talk_down 을 못 받았다(옛 브레인 caps 등): 받아쓰기만 미리 한다
            sp = self.speech = Speech(steering=bool(self.job and not self.job.done()))
        if sp.closed or seq <= sp.max_seq or len(sp.futs) >= Speech.MAX_PARTIALS:
            return   # 순서가 뒤바뀐 옛 것·상한 넘음
        if self._voice_warming():
            # 모델을 올리는 중: 도중 받아쓰기는 올리기 뒤에 줄을 서므로 하지 않고, 준비 중이라고만 한 번 알린다.
            if not sp.warn_warming and "audio_partial" in self.mac_caps and self.mac:
                sp.warn_warming = True
                self._spawn(self.mac.send({"type": "hearing", "seq": seq, "text": WARMING_TEXT}))
            return
        sp.max_seq = seq
        fut = asyncio.get_running_loop().create_future()
        sp.futs[seq] = fut
        if sp.pending:   # 돌기를 기다리던 앞 것은 하지 않는다(가장 새것만)
            old = sp.pending[2]
            if not old.done():
                old.cancel()
        sp.pending = (seq, path, fut)
        if sp.worker is None or sp.worker.done():
            sp.worker = self._spawn(self._partial_worker(sp))

    async def _partial_worker(self, sp: "Speech"):
        while sp.pending and not sp.closed:
            seq, path, fut = sp.pending
            sp.pending = None
            if fut.done():
                continue
            sp.running = seq
            try:
                r = await asyncio.to_thread(self.transcribe, path)
                if not fut.done():
                    fut.set_result(r)
            except Exception as e:   # VoiceError 포함. 최종은 전체를 새로 받아쓴다
                if not fut.done():
                    fut.set_exception(e)
                    fut.exception()   # 기다리는 쪽이 없어도 경고를 남기지 않게
                continue
            finally:
                sp.running = None
            text = (r.get("text") or "").strip() if isinstance(r, dict) else ""
            if not text or sp.closed or seq != sp.max_seq:
                continue
            sp.shown, sp.text = seq, text
            if "audio_partial" in self.mac_caps and self.mac:
                await self.mac.send({"type": "hearing", "seq": seq, "text": text})
            if not sp.steering:
                if sp.planner_job:
                    try:
                        await asyncio.shield(sp.planner_job)
                    except Exception:
                        pass
                f = getattr(sp.planner, "prepare", None)
                if f and not sp.closed and seq == sp.max_seq:
                    self._give_browser(sp.planner, self.frame)
                    try:
                        await asyncio.to_thread(f, text, self.frame)
                        sp.prepared = True
                    except Exception:
                        pass

    def _take_speech(self, msg):
        """키를 뗀 audio: 그 누름을 꺼내 (누름, 마지막 partial 번호, 뒤가 조용했나)를 돌려준다."""
        sp, self.speech = self.speech, None
        if sp is None:
            return None
        ps, ts = msg.get("partial_seq"), msg.get("tail_silent")
        ps = ps if isinstance(ps, int) and not isinstance(ps, bool) else None
        # 키를 뗐다: 아직 시작하지 않은 도중 받아쓰기는 그대로 쓸 것(마지막 것 + 뒤가 조용함)이 아니면 하지 않는다.
        # 느린 CPU 에서 옛 도중 글이 최종 받아쓰기 앞에 줄을 서지 않게 한다.
        if sp.pending and not (ts is True and sp.pending[0] == ps == sp.max_seq):
            if not sp.pending[2].done():
                sp.pending[2].cancel()
            sp.pending = None
        return (sp, ps, ts is True)

    async def _hear(self, audio_path, hear) -> dict:
        """최종 받아쓰기. 뒤가 조용했고 마지막 partial 을 받아쓴(또는 받아쓰는) 중이면 그 글을 쓴다. 아니면 전체를 새로."""
        sp, ps, silent = hear if hear else (None, None, False)
        fut = sp.futs.get(ps) if sp and ps is not None else None
        if fut is not None and silent and ps == sp.max_seq and not fut.cancelled():
            t0 = now()
            try:
                r = await asyncio.shield(fut)
                if isinstance(r, dict) and (r.get("text") or "").strip():
                    self._log("internal", {"type": "stt", "reused": True, "seq": ps, "wait_ms": int((now() - t0) * 1000)})
                    return r
            except (asyncio.CancelledError, Exception):
                if asyncio.current_task() and asyncio.current_task().cancelling():
                    raise
        if sp is not None:
            self._log("internal", {"type": "stt", "reused": False, "partial_seq": ps, "tail_silent": silent})
        return await asyncio.to_thread(self.transcribe, audio_path)

    def _release_speech(self, sp: "Speech | None", why: str):
        """누름을 닫는다. 넘겨주지 않은 미리 만든 플래너는 drop_prepared 뒤 닫는다."""
        if sp is None:
            return
        sp.closed = True
        if sp.pending and not sp.pending[2].done():
            sp.pending[2].cancel()
        sp.pending = None
        p, sp.planner = sp.planner, None
        if p is not None:
            def _bye():
                for name in ("drop_prepared", "close"):
                    f = getattr(p, name, None)
                    if f:
                        try:
                            f()
                        except Exception:
                            pass
            self._spawn(asyncio.to_thread(_bye))

    def _drop_speech(self, why: str):
        sp, self.speech = self.speech, None
        self._release_speech(sp, why)

    async def _claim_planner(self, sp: "Speech | None", kw: dict):
        """말하는 동안 만든 플래너를 작업에 넘긴다. 설정(kw)이 그사이 바뀌었으면 버린다."""
        if sp is None or sp.planner_job is None:
            return None
        try:
            await asyncio.shield(sp.planner_job)
        except asyncio.CancelledError:
            raise
        except Exception:
            return None
        p = sp.planner
        if p is None or sp.planner_kw != kw:
            return None
        sp.planner = None
        return p

    async def steer(self, audio_path, text=None, hear=None):
        """작업 도중에 한 말: 듣는 동안 새 동작을 보내지 않고, 알아들으면 하던 일을 끊고 그 말을 얹어 이어 한다.

        빈 녹음이면 하던 일을 그대로 한다. 「멈춰」면 멈춘다. 듣는 사이에 멈춤 키를 눌렀으면 아무것도 새로 하지 않는다.
        """
        self.hearing += 1
        self.heard.clear()
        stops = self.stops
        try:
            async with self.steer_lock:
                await self.set_status("listening", "말씀 듣는 중")
                try:
                    r = {"text": text} if text else await self._hear(audio_path, hear)
                    said, ms = (r.get("text") or "").strip(), int(r.get("ms") or 0)
                except Exception as e:  # VoiceError 포함
                    self._log("internal", {"type": "steer_failed", "error": str(e)[:200]})
                    said, ms = "", 0
                while self.job and not self.job.done() and not self.task.text:  # 첫 지시를 아직 받아쓰는 중
                    await asyncio.sleep(0.05)
                if self.stops != stops:
                    return
                old, going = self.task, bool(self.job and not self.job.done())
                if not said:
                    await self.set_status("thinking" if going else "idle", old.steers[-1] if old.steers else old.text)
                    return
                if STOP_SAID.fullmatch(said):
                    await self.cancel("stopped by user")
                    return
                self._log("internal", {"type": "steer", "text": said, "going": going, "t": now()})
                if going:
                    await self.cancel(STEERED, "말씀을 반영해 이어서 합니다.")
                await self.start_task(None, said, source="voice", base=old if going else None, stt_ms=ms)
        finally:
            if hear:
                self._release_speech(hear[0], "steer")
            self.hearing -= 1
            if not self.hearing:
                self.heard.set()

    async def start_task(self, conn, text, audio_path=None, source="text", send_only_to=None, read_room=None,
                         base=None, stt_ms=0, hear=None):
        if getattr(self, "app_mode", None) == "local" and os.environ.get("HEJO_MODE") != "local":
            # 앱은 로컬 모드인데 이 브레인은 ChatGPT(Codex)로 켜져 있다. 화면을 OpenAI로 보내지 않고 끝낸다.
            print(json.dumps({"refused": "app is in local mode but brain is not"}), file=sys.stderr, flush=True)
            msg = {"type": "finish", "task_id": None, "ok": False,
                   "answer": "로컬 모드인데 브레인이 ChatGPT로 켜져 있어 하지 않았어요. 앱을 다시 켜 주세요.",
                   "error": "local mode mismatch"}
            await self.to_mac(msg)
            if conn:
                await conn.send(msg)
            return
        if self.job and not self.job.done():
            if conn:
                await conn.send({"type": "finish", "task_id": None, "ok": False,
                                 "answer": fail_answer("busy"), "error": "busy"})
            return
        tid = new_task_id()
        task = Task(tid, text or "", source, RunLog(tid))
        task.conn = conn
        task.send_only_to = send_only_to   # 이 작업에서만. 설정 파일에 남기지 않는다
        task.read_room = read_room
        task.stt_ms = stt_ms
        task.hear = hear
        ld = self.last_done
        if ld and now() - ld["t_end"] <= self.limits.prev_window:
            task.prev = {**ld, "ago": now() - ld["t_end"]}
        if base is not None:   # 도중에 한 말: 앞 작업을 이어 받는다
            task.carry_from(base)
            task.text, task.steers = base.text, base.steers + [text]
        self.task = task
        self.job = asyncio.create_task(self.run_task(task, conn, audio_path))

    async def cancel(self, reason, answer=""):
        if reason != STEERED:
            self.stops += 1
        task, job = self.task, self.job
        if not task or not job or job.done():
            return
        task.stopped = True
        job.cancel()
        try:
            await job
        except (asyncio.CancelledError, Exception):
            pass
        if not task.log._f.closed:
            await self.finish(task, False, answer, reason)

    async def finish(self, task, ok, answer, error=""):
        if not ok:
            answer = fail_answer(error, answer, task.memo_text())
        memo = task.memo_text()
        if task.text:  # 받아쓰기가 비어 끝난 작업은 앞 작업으로 남기지 않는다
            carried = memo or (task.prev or {}).get("memo", "")
            self.last_done = {"text": task.said(), "ok": ok, "answer": _tail(answer or "", 1500, head=True),
                              "memo": _tail(carried, 3000), "t_end": now(),
                              "earlier": _earlier(task.prev)}
        await self.abandon(task.task_id, "finish")
        fin = {"type": "finish", "task_id": task.task_id, "ok": ok, "answer": answer or "", "error": error or ""}
        # 도중에 한 말로 바꿔 탄 것은 끝난 일이 아니다: 화면에 실패 창을 띄우지 않는다(줄은 위 abandon 이 비웠다).
        await self.broadcast(fin, mac=error != STEERED)
        task.log.summary({
            "task_id": task.task_id, "text": task.text, "steers": task.steers, "source": task.source,
            "stt_ms": task.stt_ms, "t_start": task.t_start, "t_end": now(), "ok": ok,
            "answer": answer or "", "error": error or "", "actions": task.actions,
            "model_calls": task.calls, "tokens": task.tokens["input"] + task.tokens["output"],
            "tokens_detail": task.tokens, "discarded": task.discarded, "replans": task.replans,
            "memo_chars": len(memo), "memo_trimmed": task.memo_trimmed, "sends": task.sends,
        })
        task.log.close()
        await self.set_status("idle")

    # ---------- 되풀이 ----------
    async def run_task(self, task: Task, conn, audio_path):
        planner = None
        try:
            if audio_path:
                await self.set_status("listening", (task.hear[0].text if task.hear and task.hear[0].text else
                                                    WARMING_TEXT + " · 모델을 올리는 중입니다" if self._voice_warming() else "음성 받아쓰기"))
                try:
                    r = await self._hear(audio_path, task.hear)
                except Exception as e:  # VoiceError 포함
                    await self.finish(task, False, "", f"voice: {e}")
                    return
                task.text, task.stt_ms = (r.get("text") or "").strip(), int(r.get("ms") or 0)
                if not task.text:
                    await self.finish(task, False, "", "voice: empty transcript")
                    return
            acc = {"type": "accepted", "task_id": task.task_id, "text": task.text}
            if task.steers:
                acc["steers"] = task.steers
            self._log("out", acc)
            targets = [conn] if conn else list(self.controls)
            for c in targets:
                await c.send(acc)
            if not self.mac:
                await self.finish(task, False, "", "mac app not connected")
                return
            if self.locked:
                await self.finish(task, False, LOCKED_START, LOCKED_ERR)
                return
            await self.abandon(None, "new task")   # 앞 작업에서 남은 줄·확인 창을 비운다
            kw = self._planner_kw()
            planner = await self._claim_planner(task.hear[0] if task.hear else None, kw)
            if planner is None:
                planner = await asyncio.to_thread(self.planner_factory, **kw)
            self.planner = planner
            ok, answer, err = await self.loop(task, planner)
            await self.finish(task, ok, answer, err)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            if not task.log._f.closed:
                await self.finish(task, False, "", f"brain: {type(e).__name__}: {e}")
        finally:
            if task.hear:
                self._release_speech(task.hear[0], "task end")   # 넘겨받지 않은 플래너가 남았으면 닫는다
            self.planner = None
            if planner is not None and hasattr(planner, "close"):
                planner.close()

    async def capture_after(self, after_t: float, timeout: float | None = None):
        """capture 를 보내고, 지금 가진 것보다 새롭고 after_t 뒤에 찍힌 프레임을 기다린다."""
        base = self.frame.get("seq", 0) if self.frame else -1
        self.frame_event.clear()
        await self.to_mac({"type": "capture"})
        end = time.monotonic() + (timeout if timeout is not None else self.limits.frame_wait)
        while True:
            fr = self.frame
            if fr and fr.get("seq", 0) > base and float(fr.get("t") or 0) >= after_t:
                return fr
            left = end - time.monotonic()
            if left <= 0:
                return None
            try:
                await asyncio.wait_for(self.frame_event.wait(), left)
            except asyncio.TimeoutError:
                return None
            self.frame_event.clear()

    async def settled_frame(self, after_t: float):
        """마지막 동작이 끝난 뒤 0.3초 기다려 찍고, 잇따른 두 장이 같아질 때까지(최대 1.5초) 다시 찍는다."""
        L = self.limits
        wait = after_t + L.settle_delay - time.time()
        await asyncio.sleep(max(0.0, min(wait, L.settle_delay)))
        after_t = max(after_t, time.time() - 0.05)  # 그 전에 와 있던 프레임은 쓰지 않는다
        prev = await self.capture_after(after_t)
        if prev is None:
            return None
        end = time.monotonic() + L.settle_max
        while time.monotonic() < end:
            await asyncio.sleep(L.settle_gap)
            fr = await self.capture_after(prev.get("t") or after_t, max(0.2, end - time.monotonic()))
            if fr is None:
                return prev
            if frames_same(prev, fr):
                return fr
            prev = fr
        return prev

    def _over_limit(self, task: Task) -> str:
        L = self.limits
        if time.time() - task.t_start >= L.max_seconds:
            return "limit: time"
        if task.calls >= L.max_calls:
            return "limit: model calls"
        if task.actions >= L.max_actions:
            return "limit: actions"
        return ""

    def _near_limit(self, task: Task) -> bool:
        L, f = self.limits, self.limits.wrap_frac
        return (time.time() - task.t_start >= f * L.max_seconds or task.calls >= f * L.max_calls
                or L.max_calls - task.calls <= L.wrap_calls_left or task.actions >= f * L.max_actions)

    def _add_memo(self, task: Task, memo: str):
        """메모를 쌓는다. 상한을 넘으면 오래된 것부터 버리고 기록에 남긴다."""
        if not memo:
            return
        cap = self.limits.memo_chars
        if not memo.startswith("REPLACE:") and any(memo == m or memo in m for m in task.memos):
            self._log("internal", {"type": "memo_repeat", "chars": len(memo)})   # 이미 있는 메모를 되풀이했다: 쌓지 않는다
            return
        if memo.startswith("REPLACE:"):
            task.memos = [memo[len("REPLACE:"):].strip()]
            self._log("internal", {"type": "memo_replace", "chars": len(task.memos[0])})
        else:
            task.memos.append(memo)
        dropped = 0
        while len(task.memo_text()) > cap and len(task.memos) > 1:
            dropped += len(task.memos.pop(0)) + 1
        if len(task.memo_text()) > cap:
            dropped += len(task.memos[0]) - cap
            task.memos[0] = task.memos[0][-cap:]
        if dropped:
            task.memo_trimmed += dropped
            self._log("internal", {"type": "memo_trim", "dropped_chars": dropped,
                                    "kept_chars": len(task.memo_text()), "cap": cap})

    async def loop(self, task: Task, planner):
        L = self.limits
        task.verify_scroll = getattr(planner, "verifies_scroll", False)
        task.last_t_end = time.time()
        seen: list[tuple[str, str]] = []
        use_ctx = _accepts_ctx(planner)
        while True:
            lim = self._over_limit(task)
            if lim:
                return False, limit_answer(lim, task.memo_text()), lim
            await self.set_status("thinking", task.steers[-1] if task.steers else task.text)
            if self.locked:
                return False, LOCKED_MID, LOCKED_ERR
            scanned = bool(task.pending)
            if scanned:  # scan 이 받아 둔 프레임들
                frames, scan_info = task.pending, task.scan_info
                task.pending, task.scan_info = [], ""
            else:
                fr = await self.settled_frame(task.last_t_end)
                if not fr:
                    return False, "", "no frame from mac app"
                frames, scan_info = [fr], ""
            if self.locked:  # 잠긴 동안의 프레임은 모델에 보내지 않는다
                return False, LOCKED_MID, LOCKED_ERR
            fr = frames[-1]
            paths = [f["path"] for f in frames] if scanned else [task.log.save_frame(fr)]
            w, h = int(fr.get("w") or 1056), int(fr.get("h") or 660)
            mt = task.memo_text()
            ctx = {"memo": mt, "memo_full": len(mt) >= 0.75 * L.memo_chars, "scan": scan_info,
                   "wrap_up": self._near_limit(task), "prev": task.prev, "frames": len(paths),
                   "steers": task.steers}
            if task.messenger_seen:
                # 화면으로 짐작하지 않게 앱이 아는 사실을 준다(FIX_W8_1)
                ctx["messenger"] = {"front": task.front_title, "sends": task.sends, "allowed": task.send_only_to,
                                    "open": list(task.open_windows)}
            if isinstance(fr.get("browser"), dict):
                ctx["browser"] = fr["browser"]   # 앱이 caps browser_info 를 받았을 때만 붙인다(KORMo)
            if "browser" in ctx or task.verify_scroll:
                self._give_browser(planner, fr)
            if (self.wants_browser() or task.verify_scroll) and isinstance(fr.get("front_rect"), list):
                ctx["front_rect"] = fr["front_rect"]  # 지난 프레임의 창 자리는 물려주지 않는다.
            if task.verify_scroll:
                ctx["screen_gen"] = self.frame_gen.get(fr.get("seq"), self.screen_gen)
                ctx["display_id"] = fr.get("display_id")
                ctx["front_id"] = fr.get("front_id")
            task.calls += 1
            self._arm_wait(planner, task)
            if use_ctx:
                r = await asyncio.to_thread(planner.plan, task.text, paths if len(paths) > 1 else paths[0],
                                            w, h, task.history, ctx=ctx)
            else:
                r = await asyncio.to_thread(planner.plan, task.text, paths[-1], w, h, task.history)
            if task.verify_scroll:
                if task.scroll_view != planner.scroll_view:
                    task.scroll_net, task.scroll_xy = 0, None
                task.scroll_view = planner.scroll_view
                if planner.confirmed_scroll is not None:
                    task.add_scroll(planner.confirmed_scroll)
            items, labels, note, tokens, _ms = r[:5]
            memo = r[5] if len(r) > 5 and isinstance(r[5], str) else ""
            for k in task.tokens:
                task.tokens[k] += int(tokens.get(k, 0) or 0)
            self._add_memo(task, memo.strip())
            self._log("internal", {"type": "plan", "call": task.calls, "note": note, "memo": memo,
                                    "items": items, "labels": labels, "tokens": tokens,
                                    "wrap_up": ctx["wrap_up"], "frames": [f.get("seq") for f in frames],
                                    "frame_seq": fr.get("seq"), "frame_t": fr.get("t")})
            if not items:
                task.history.append(Step([], [{"ok": False, "error": "no valid actions"}], note))
                continue
            refuse = refuse_items(items, labels, task.said(), self.mac_caps)
            if refuse:
                # 보내지 않고 까닭과 대신 쓸 동작을 알려 다시 계획하게 한다(코드로 페이지 바꾸기·개발자 도구, 앱이 모르는 box).
                task.refused += 1
                self._log("internal", {"type": "refused", "call": task.calls, "why": refuse, "note": note})
                task.history.append(Step(items, [{"ok": False, "error": refuse}], note))
                if task.refused >= REFUSE_MAX:
                    return False, REFUSED_ANSWER, f"refused: {refuse}"
                continue
            # 잠금 해제·암호 제출을 뜻하는 계획은 확인도 묻지 않고 막는다.
            why = safety.blocked(items, labels, note)
            if why:
                self._log("internal", {"type": "blocked", "call": task.calls, "why": why, "note": note})
                return False, BLOCKED_ANSWER, f"blocked: {why}"
            # 화면이 그대로인데 같은 묶음이 되풀이되면 멈춘다.
            sig = (frame_hash(fr.get("jpeg_b64", "")), repr(items))
            seen.append(sig)
            if len(seen) >= L.repeat_stop and len(set(seen[-L.repeat_stop:])) == 1:
                return False, "", "repeat: same actions on unchanged screen"
            # stop·scan 은 묶음의 끝이다. 그 뒤 동작은 버린다.
            cut = next((i for i, it in enumerate(items) if it["op"] in ("stop", "scan")), len(items))
            items, labels = items[:cut + 1], labels[:cut + 1]
            items = cut_after_new_window(items)
            labels = labels[:len(items)]
            stop_item = next((it for it in items if it["op"] == "stop"), None)
            scan_item = next((it for it in items if it["op"] == "scan"), None)
            run = [it for it in items if it["op"] not in ("stop", "scan")]
            run = run[: max(0, L.max_actions - task.actions)]
            task.plan_seq = fr.get("seq")
            task.plan_frame_wh = (w, h)
            # 읽기만 하다 끝내면 굴린 만큼 되돌린 뒤 답을 붙인다.
            restore = (stop_item and stop_item["ok"] and task.scroll_net and task.scroll_xy
                       and all(it["op"] in READ_OPS for it in run))
            if task.verify_scroll and (restore or any(it["op"] == "scroll" for it in run)):
                # 기다리는 동안 다른 창으로 넘어갔으면 새로 계획한다. 종료 답은 그대로 두고 복귀만 취소한다.
                fresh = await self.capture_after(time.time() - 0.05) if self.mac else (self.frame or fr)
                if fresh is None or not await asyncio.to_thread(planner.precheck_scroll, fresh, self.screen_gen):
                    task.scroll_net, task.scroll_xy = 0, None
                    why = "scroll target changed" if fresh else "scroll target unavailable"
                    self._log("internal", {"type": "discard", "call": task.calls, "why": why, "restore": bool(restore)})
                    if not restore:
                        task.discarded += 1
                        task.history.append(Step(run, [{"ok": False, "error": f"not run: {why}"}], note))
                        task.last_t_end = time.time()
                        continue
            if restore and task.scroll_net:
                # scan의 재시도로 동작 한도에 가까워져도 되돌림이 남은 수를 넘지 않게 한다.
                remaining = max(0, L.max_actions - task.actions - len(run))
                back = scroll_back(task.scroll_net, task.scroll_xy)[:remaining]
                run, labels = back + run, [""] * len(back) + labels
            # 누르기 직전 확인: 좌표 동작(click·move·ink)이 있으면 새로 찍는다.
            #  - 프레임 크기나 모니터(screen 메시지)가 바뀌었으면 묶음을 버린다.
            #  - 첫 동작이 click·move 면 누를 자리 둘레도 비교한다.
            if any(it["op"] in COORD_OPS for it in run):
                fresh = await self.capture_after(time.time() - 0.05)
                why = None
                if fresh is not None:
                    if (fresh.get("w"), fresh.get("h")) != (fr.get("w"), fr.get("h")):
                        why = "frame size changed"
                    elif self.frame_gen.get(fresh.get("seq")) != self.frame_gen.get(fr.get("seq")):
                        why = "display changed"
                    elif run[0]["op"] in ("click", "move", "drag") and region_changed(
                            fr, fresh, run[0]["x"], run[0]["y"], *L.precheck_box):
                        why = "screen changed before click"
                if why:
                    task.discarded += 1
                    self._log("internal", {"type": "discard", "call": task.calls, "why": why,
                                            "frame_seq": fr.get("seq"), "fresh_seq": fresh.get("seq"),
                                            "frame_wh": [fr.get("w"), fr.get("h")],
                                            "fresh_wh": [fresh.get("w"), fresh.get("h")]})
                    task.history.append(Step(run, [{"ok": False, "error": f"not run: {why}"}], note))
                    task.last_t_end = time.time()
                    continue
            # 안전 관문: 걸린 동작 앞까지만 묶어 보내고, 확인을 받은 뒤 이어 간다.
            step = Step([], [], note)
            for chunk, gate in _gate_chunks(run, labels, self.menubar_px(fr), self.mac_os, task.said(),
                                            "read_name" in self.mac_caps, lambda: self.confirm_delete, self._skip_delete):
                if gate:
                    cat, it, label = gate
                    if cat == "send" and it.get("op") in SEND_OPS and await self.front_is_messenger():
                        # 메신저 보내기는 앱의 관문(SendGuard)이 실제 창 제목으로 묻게 한다(두 번 묻지 않는다).
                        # 맨 앞이 그새 메신저가 아니게 되면 앱이 넣지 않는다(messenger_only).
                        chunk = [{**chunk[0], "messenger_only": True, "_guard_ok": True}] + chunk[1:]
                    else:
                        allowed = await self.ask_confirm(safety.describe(it, cat, label))
                        if not allowed:
                            task.history.append(step)
                            # 「하지 않기」: 그 일을 멈추고 무엇을 누르려 했는지 답한다(다른 길로 다시 하지 않게 작업을 끝낸다)
                            ans = safety.stopped_answer(safety.target_of(it, label)) if allowed is False and cat == "account" else ""
                            self._log("internal", {"type": "confirm_end", "cat": cat, "allowed": allowed, "t": time.time()})
                            return False, ans, f"confirm {'timeout' if allowed is None else 'denied'}: {cat}"
                        chunk = [{**chunk[0], "_guard_ok": True}] + chunk[1:]   # 허락받은 이름: 앱 이름 관문은 다시 묻지 않는다
                if chunk:
                    res = await self.send_actions(task, chunk)
                    end, chunk, res = await self.name_confirm(task, chunk, res)
                    if end:
                        step.items += chunk
                        step.results += res
                        task.history.append(step)
                        return end
                    k = next((i for i, r in enumerate(res) if r.get("error") == SEND_ERR), None)
                    if k is not None:
                        end, r2 = await self.confirm_send(task, chunk[k], res[k])
                        if end:
                            step.items += chunk[:k + 1]
                            step.results += res[:k + 1]
                            task.history.append(step)
                            return end
                        res = res[:k] + [r2] + res[k + 1:]
                    step.items += chunk
                    step.results += res
                    if any(not r.get("ok") for r in res):
                        break
            if scan_item and all(r.get("ok") for r in step.results):
                await self.scan(task, scan_item, fr, bool(run), step)
            task.history.append(step)
            done = sent_finish(task, step, stop_item)
            if done:
                self._log("internal", {"type": "sent_finish", "t": time.time()})
                return done
            errs = [str(r.get("error") or "") for r in step.results]
            if LOCKED_ERR in errs or (scan_item and self.locked):
                return False, LOCKED_MID, LOCKED_ERR
            if SECURE_ERR in errs:
                return False, SECURE_ANSWER, SECURE_ERR
            # 없는 앱: 다른 언어 이름으로 한 번 더 찾아본 뒤에도 없으면 끝낸다(설치·웹 검색은 하지 않는다).
            for it, r in zip(step.items, step.results):
                if it.get("op") == "open_app" and r.get("error") == APP_MISSING_ERR:
                    task.app_missing.append(it.get("name", ""))
            if len(task.app_missing) >= 2:
                return False, app_missing_answer(task.app_missing), APP_MISSING_ERR
            # 앱이 모니터 바뀜·모르는 frame_seq 로 돌려보냈으면 새 프레임으로 다시 계획한다(한도는 그대로).
            if any(_needs_replan(r.get("error")) for r in step.results):
                task.replans += 1
                task.pending, task.scan_info = [], ""
                self._log("internal", {"type": "replan", "call": task.calls,
                                        "error": next(r.get("error") for r in step.results
                                                      if _needs_replan(r.get("error")))})
                continue
            if (stop_item and stop_item["ok"] and all(r.get("ok") for r in step.results) and not task.bounced
                    and task.sends == 0 and _wants_send(task)):
                # 보내라는 지시인데 보낸 횟수 0으로 「이미 했다」고 끝내려 한다: 한 번만 되돌린다(옛 메시지를 이번 결과로 오인).
                task.bounced = True
                task.history.append(Step([stop_item], [{"ok": False, "error": BOUNCE_MSG}], note))
                self._log("internal", {"type": "bounce", "why": "stop with 0 sends"})
                continue
            if (stop_item and stop_item["ok"] and not task.ink_bounced
                    and any(r.get("placed_far") for r in step.results)):
                # 대상을 가리키려던 이름표가 멀리 놓였는데 「표시했다」고 끝내려 한다: 한 번 되돌린다(12-28 거짓 성공).
                task.ink_bounced = True
                task.history.append(Step([stop_item], [{"ok": False, "error": INK_FAR_BOUNCE}], note))
                self._log("internal", {"type": "bounce", "why": "ink placed far"})
                continue
            if stop_item and all(r.get("ok") for r in step.results):
                ans = stop_item.get("answer", "")
                if stop_item["ok"] and ans and not task.inked and task.actions < L.max_actions and ink_fits(ans):
                    await self.ensure_ink(task, ans, w, h, stop_item.get("x"), stop_item.get("y"))
                return stop_item["ok"], ans, "" if stop_item["ok"] else (ans or "planner gave up")

    async def _scan_scroll(self, task: Task, item: dict, direction: str, px: int):
        """재시도·복귀도 똑같이 한 동작이다. 성공하면 매번 화면이 가라앉기를 기다린다."""
        scroll = {"op": "scroll", "x": item["x"], "y": item["y"], "dir": direction, "px": px}
        res = await self.send_actions(task, [scroll])
        if not res or not res[0].get("ok"):
            return None, res[0] if res else {"ok": False, "error": "no result"}
        if self.locked:
            return None, None
        fr = await self.settled_frame(task.last_t_end)
        return fr, None if fr else {"ok": False, "error": "no frame after scroll"}

    async def scan(self, task: Task, item: dict, base: dict, moved: bool, step: Step):
        """모델에 줄 장수와 실제 scroll 횟수를 따로 센다. 복귀가 빗나가도 마지막 채택 장과 비교한다."""
        def original(frame):
            # 앱이 보내는 경로는 사용하지 않는다. 기록기가 없는 오프라인 시험만 파일 경로를 준다.
            return task.log.save_frame(frame) if task.log else frame.get("raw_path", frame.get("path"))

        L = self.limits
        direction = item["dir"]
        reverse = "up" if direction == "down" else "down"
        n = int(item.get("count") or 1)
        px = first_px = item.get("px") or 144  # 작은 첫 걸음으로 이동 배율과 영역의 높이를 잰다
        prev = base
        if moved:
            prev = await self.settled_frame(task.last_t_end) or base
        frames, end, fail = [], False, None
        gap = ""
        shifts = []
        masked = []
        retries = 0
        # prev는 마지막으로 채택한 장, current는 지금 화면이다. 복귀 중에는 둘이 다를 수 있다.
        current = prev
        travel = direction
        while len(frames) < n and task.actions < L.max_actions and not self.locked:
            fr, fail = await self._scan_scroll(task, item, travel, px)
            if fail or self.locked:
                break
            if travel == reverse:
                px = max(20, px // 2)
            if scan_same(prev, fr):
                if current is prev:
                    end = True
                    break
                # 되돌아와 원래 장이 보인 것과 끝에 닿은 것을 구분한다.
                current, travel = prev, direction
                continue

            # 앞 동작 직후 따로 찍은 기준 장은 모델이 보지 못했으므로 첫 장을 가리지 않는다.
            path = original(fr)
            source = None if moved and not frames else path
            match, view = await asyncio.to_thread(_scan_pair, prev, fr, direction, source)
            if self.locked:
                break
            if match:
                # path만 모델용으로 바꾼다. 다음 scan, 끝 판정, 누르기 전 비교는 원본 jpeg_b64를 쓴다.
                frames.append(dict(fr, raw_path=path, path=view or path))
                if view:
                    masked.append(len(frames))
                shifts.append(match.shift)
                if current is prev:
                    # 실제 이동 배율로 다음 요청을 환산한다. 끝에서 조금만 움직여도 급히 키우지 않는다.
                    target = int(px * L.scan_frac * match.height / match.shift)
                    px = max(20, min(target, px * 2, item.get("px") or 2000))
                # 복귀가 덜 되어도 마지막 채택 장과 이어지면 그 장을 살리고 다음 걸음은 줄인다.
                prev = current = fr
                travel, retries = direction, 0
                continue

            if travel == reverse:
                if not scan_same(current, fr):
                    current, travel = fr, direction
                    continue
            elif retries < 2 and task.actions < L.max_actions:
                if current is not prev and await asyncio.to_thread(scan_overlap, prev, fr, reverse):
                    # 복귀가 지나쳐 아직 앞 장보다 뒤에 있다. 같은 작은 걸음으로 한 번 더 간다.
                    retries += 1
                    current = fr
                    continue
                if px > 20 and task.actions + 2 <= L.max_actions:
                    # 복귀와 재시도 두 동작을 모두 남겨 둔다.
                    retries += 1
                    current, travel = fr, reverse
                    continue
            current = fr
            break

        missing = fail and fail.get("error") == "no frame after scroll"
        if (current is not prev or missing) and not self.locked:
            k = len(frames)
            gap = f" Possible gap between screenshots {k} and {k + 1}."
            if not k:
                gap += " Screenshot 0 is the view before the scan."
            if current is not prev:
                frames.append(dict(current, path=original(current)))

        got = len(frames)
        task.pending = [] if self.locked else (frames or [dict(prev, path=original(prev))])
        step.items.append(item)
        step.results.append(fail if fail else {"ok": True, "info": f"{got} shots" + (", end" if end else "")})
        if end and not got:
            task.scan_info = f"Scan {direction}: already at the end, scrolling changed nothing."
        else:
            task.scan_info = (f"Scan {direction}: {got} new screenshot(s)."
                              + (" Reached the end: scrolling changed nothing." if end else "") + gap)
        if masked:
            task.scan_info += " Dark bands cover earlier content, so do not count or read it again."
        self._log("internal", {"type": "scan", "dir": direction, "px": first_px, "count": n,
                                "frames": [f.get("seq") for f in task.pending], "end": end,
                                "shifts": shifts, "masked": masked, "gap": gap.strip(),
                                "error": (fail or {}).get("error")})

    async def ensure_ink(self, task: Task, answer: str, w: int, h: int, x=None, y=None):
        """답 손글씨: 플래너는 stop 에 답과 자리(x,y)만 준다(같은 글을 ink 로 또 쓰면 출력이 두 배). 자리가 없으면 위 가운데.
        실패해도 성공은 그대로."""
        if not isinstance(x, int) or not isinstance(y, int):
            x, y = w // 2, max(20, h // 10)
        res = await self.send_actions(task, [{"op": "ink", "text": answer, "x": x, "y": y}])
        self._log("internal", {"type": "auto_ink", "ok": bool(res and res[0].get("ok")),
                                "error": (res[0].get("error") if res else "no result") or ""})

    async def front_title(self, want: list | None = None) -> dict | None:
        """맥 앱에 맨 앞 창을 묻는다(메신저일 때만 제목). 옛 앱(caps 없음)·답 없음이면 None.
        want: 열려 있는지 알고 싶은 창 제목(허락된 곳·읽을 방만). 앱은 이 제목과 같은 창만 돌려준다."""
        if "front_title" not in self.mac_caps or not self.mac:
            return None
        fid = f"f{next(self._ids)}"
        fut = asyncio.get_running_loop().create_future()
        self.fronts[fid] = fut
        q = {"type": "front_title", "id": fid}
        if want:
            q["want"] = want
        await self.mac.send(q)
        try:
            return await asyncio.wait_for(fut, self.limits.front_wait)
        except asyncio.TimeoutError:
            self.fronts.pop(fid, None)
            return None

    async def front_is_messenger(self) -> bool:
        r = await self.front_title()
        return bool(r and r.get("messenger"))

    async def note_front(self, task: Task):
        """메신저 창 제목이 바뀌면 기록에 남긴다(runs/ 는 이 맥에만 있다). 측정이 「읽을 방을 실제로 열었나」를 본다."""
        r = await self.front_title([w for w in (task.send_only_to, task.read_room) if w])
        t = r.get("title") if r and r.get("messenger") else None
        if t is not None and t != task.front_title:
            self._log("internal", {"type": "front_title", "title": t, "t": time.time()})
        task.front_title = t
        if r and r.get("messenger"):
            task.messenger_seen = True
            task.open_windows = [w.get("title") for w in (r.get("windows") or []) if isinstance(w, dict)
                                 and w.get("title") in (task.send_only_to, task.read_room)]

    async def confirm_send(self, task: Task, item: dict, r: dict):
        """앱이 막은 보내기(send needs confirm). (끝낼 (ok, answer, error) 또는 None, 다시 보낸 결과).

        - 받는 곳 = 앱이 읽은 창 제목(send_to). 못 읽었으면 보내지 않는다.
        - --send-only-to: 같은 제목이면 묻지 않고, 다르면 묻지도 않고 거절하고 끝낸다.
        - 그 밖: 사람에게 받는 곳과 보낼 글을 묻는다. 거부·답 없음이면 끝낸다.
        - 허락되면 그 동작 하나만 send_ok 를 붙여 다시 보낸다. 결과를 못 받으면 다시 보내지 않고 「불확실」로 끝낸다.
        """
        target = r.get("send_to") if isinstance(r.get("send_to"), str) else None
        L = self.limits
        first = next((l.strip() for l in task.last_text.splitlines() if l.strip()), "")
        base = {"t": time.time(), "send_to": target, "chars": len(task.last_text),
                "lines": _lines(task.last_text),
                # 첫 줄이 [꼬리표] 하나뿐인가(측정 꼬리표를 따로 한 줄로 쓴 경우 줄 수에서 뺀다)
                "tag_line": bool(re.fullmatch(r"\[[^\]]*\]", first)), "tagged": first.startswith("[")}
        if _forbids_send(task):
            self._log("internal", {"type": "send_refused", "why": "told not to send", **base})
            return (False, "말씀하신 대로 보내지 않았습니다.", SEND_FORBIDDEN), None
        if task.sends >= L.max_sends:
            self._log("internal", {"type": "send_refused", "why": "limit", **base})
            return (False, "", SEND_LIMIT), None
        if task.send_tries >= MAX_SEND_TRIES:
            self._log("internal", {"type": "send_refused", "why": "not delivered twice", **base})
            return (False, "", SEND_NOT_DELIVERED), None
        if task.send_only_to is not None:
            if target is None or target != task.send_only_to:
                self._log("internal", {"type": "send_refused", "why": "not the allowed target",
                                        "match": False, "via": "option", **base})
                return (False, "", SEND_REFUSED), None
            via = "option"
        else:
            if target is None:
                self._log("internal", {"type": "send_refused", "why": "target unreadable", **base})
                return (False, "", SEND_UNREADABLE), None
            body = task.last_text[:300] or "(이 작업에서 친 글 없음)"
            allowed = await self.ask_confirm(f"[보내기] 받는 곳: {target}\n보낼 글: {body}\n보낼까요?")
            if not allowed:
                return (False, "", f"confirm {'timeout' if allowed is None else 'denied'}: send"), None
            via = "person"
        task.sends += 1   # 보내려고 한 것부터 센다. 다시 보내지 않는다
        out = {k: v for k, v in item.items() if k != "id"}
        res = await self.send_actions(task, [{**out, "send_ok": target}])
        r2 = res[0] if res else {"ok": False, "error": "no result"}
        err = str(r2.get("error") or "")
        if r2.get("ok"):
            sent = r2.get("sent", "old app")
            if sent is False:
                # 글 칸에 친 글이 그대로 남았다: 안 나간 것이 확실하다. 세지 않고 한 번 더 허용(모두 MAX_SEND_TRIES 번).
                task.sends -= 1
                task.send_tries += 1
                self._log("internal", {"type": "send_not_sent", "via": via, "try": task.send_tries, **base})
                if task.send_tries >= MAX_SEND_TRIES:
                    return (False, "", SEND_NOT_DELIVERED), None
                return None, {**r2, "ok": False, "error": NOT_SENT_MSG}
            if sent is None:
                self._log("internal", {"type": "send_uncertain", "error": "sent unknown", "via": via, **base})
                return (False, "", SEND_UNCERTAIN), None
            # sent True(앱이 글 칸이 빈 것을 봄). 옛 앱은 sent 를 안 주므로 지금처럼 보낸 것으로 센다.
            self._log("internal", {"type": "send", "match": True, "via": via, "app_send": bool(r2.get("send")),
                                    "sent": True if sent is True else None, **base})
            if sent is True:
                task.sent_to = target
            return None, r2
        if err in RETRY_ERRS:
            # 넣기 전에 앱이 막았다(초점이 글 칸이 아님 등). 보내지 않았다. 세지 않고 다시 계획한다.
            task.sends -= 1
            self._log("internal", {"type": "send_blocked", "error": err, "via": via, **base})
            return None, r2
        if err in NOT_SENT_ERRS:
            # 앱이 넣기 전에 막았다(그새 창이 바뀜 등). 보내지 않았다. 다시 묻거나 보내지 않고 끝낸다.
            self._log("internal", {"type": "send_blocked", "error": err, "via": via,
                                    "send_to_now": r2.get("send_to"), **base})
            return (False, "", SEND_CHANGED), None
        self._log("internal", {"type": "send_uncertain", "error": err, "via": via, **base})
        return (False, "", SEND_UNCERTAIN), None

    def menubar_px(self, fr) -> float:
        """맨 위 메뉴 막대 높이를 프레임 픽셀로. 앱이 screen.menubar 를 안 주면 0(빼 주지 않는다)."""
        sc = self.screen or {}
        try:
            return float(sc.get("menubar") or 0) * float(fr.get("h")) / float(sc.get("h"))
        except (TypeError, ValueError, ZeroDivisionError):
            return 0.0

    def _skip_delete(self):
        self._log("internal", {"type": "confirm_skip", "cat": "delete", "t": time.time()})

    async def name_confirm(self, task: Task, chunk: list[dict], res: list[dict]):
        """앱 이름 관문(needs_confirm): 앱이 누를 자리에서 읽은 실제 이름(found_name)으로 판정한다(TASK_namelessguard).
        삭제 확인 설정은 실제 이름을 받았을 때 다시 본다. 묻지 않거나 「하기」면 그 누르기에만
        허락 표시를 붙여 그 자리부터 다시 보낸다. 「하지 않기」·시간 초과는 계정 관문과 똑같이 끝낸다.
        돌려주는 것: (끝 튜플|None, 기록할 동작들, 결과들)."""
        for _ in range(NAME_CONFIRM_MAX):
            k = next((i for i, r in enumerate(res) if r.get("error") == NAME_GUARD_ERR), None)
            if k is None:
                return None, chunk, res
            found = str(res[k].get("found_name") or "")[:80]
            role = res[k].get("found_role")
            strict = chunk[k].get("_guard_strict")

            def judge(enabled):
                if strict:
                    old_cat, expect = strict
                    if enabled and old_cat == "delete" and safety.short_button_like(expect):
                        return old_cat   # 켬이면 실제 이름을 읽기 전에 이미 묻던 짧은 삭제 단추
                    return safety.strict_guard(found, role, expect, task.said(), old_cat, confirm_delete=enabled,
                                               context=chunk[k].get("_guard_context", ""), os_name=self.mac_os)
                return safety.name_guard(found, task.said(), role, confirm_delete=enabled, os_name=self.mac_os)

            cat = judge(self.confirm_delete)
            if not self.confirm_delete and cat is None and judge(True) == "delete":
                self._skip_delete()
            if strict and (role == "unread" or not found.strip()):
                found = strict[1]   # 못 읽음: 확인 창에는 모델이 말한 이름을 쓴다
            self._log("internal", {"type": "name_guard", "cat": cat, "t": time.time()})   # 이름은 남기지 않는다
            if cat:
                allowed = await self.ask_confirm(safety.describe({"op": "click"}, cat, found))
                if not allowed:
                    ans = safety.stopped_answer(found) if allowed is False and cat == "account" else ""
                    self._log("internal", {"type": "confirm_end", "cat": cat, "allowed": allowed, "t": time.time()})
                    return (False, ans, f"confirm {'timeout' if allowed is None else 'denied'}: {cat}"), chunk[:k + 1], res[:k + 1]
            # 허락: 실제 이름을 본 그 누르기 하나에만 표시를 붙인다. 모델이 말한 이름(expect_name)은 이제 견주지 않는다.
            again = {k2: v for k2, v in chunk[k].items() if k2 not in ("expect_name", "_guard_strict", "_guard_context")}
            rest = [again | {"_guard_ok": True}] + chunk[k + 1:]
            res2 = await self.send_actions(task, rest)
            chunk, res = chunk[:k] + rest, res[:k] + res2
        return None, chunk, res

    async def ask_confirm(self, text) -> bool | None:
        """True 허용, False 거부, None 답 없음. 답 없이 그만 기다리면 앱에 창을 닫으라고 보낸다."""
        cid = f"c{next(self._ids)}"
        fut = asyncio.get_running_loop().create_future()
        self.confirms[cid] = fut
        await self.to_mac({"type": "confirm", "id": cid, "text": text, "wait_s": self.limits.confirm_wait})
        try:
            return await asyncio.wait_for(fut, self.limits.confirm_wait)
        except asyncio.TimeoutError:
            self.confirms.pop(cid, None)
            await self.to_mac({"type": "confirm_close", "id": cid})
            return None

    def _wire(self, items: list[dict]) -> tuple[list[dict], dict[str, int]]:
        """앱이 path 를 모르면(hello caps 에 path 없음: 윈도 앱·옛 맥 앱) path 끌기를 직선 끌기 여러 개로 푼다.
        돌려주는 groups 는 {동작 id: 푼 개수}(2개 이상만)."""
        if "path" in self.mac_caps or not any(it.get("path") for it in items):
            return items, {}
        wire, groups = [], {}
        for it in items:
            if it.get("op") == "drag" and it.get("path"):
                segs = split_path(it)
                groups[it["id"]] = len(segs)
                wire += [{**sg, "id": f"{it['id']}.{j}"} for j, sg in enumerate(segs)] if len(segs) > 1 else segs
            else:
                wire.append(it)
        return wire, {k: v for k, v in groups.items() if v > 1}

    async def send_actions(self, task: Task, chunk: list[dict]) -> list[dict]:
        await self.heard.wait()   # 도중에 한 말을 알아듣는 동안 새 동작을 보내지 않는다
        await self.set_status("acting", task.steers[-1] if task.steers else task.text)
        items = []
        for it in chunk:
            extra = {}
            if task.send_only_to and it["op"] == "text":
                extra["text_to"] = task.send_only_to   # 받는 곳이 아닌 대화 창에는 글을 치지 않는다(앱이 본다)
            if task.read_room and it["op"] == "scroll":
                extra["title_is"] = task.read_room     # 그 자리 창이 읽을 방인지(앱은 같음/다름만 준다)
            if it["op"] == "box" and not task.boxed:
                # 이 작업의 첫 상자: 「하나 더」처럼 앞 표시에 잇는 말이 아니면 앞 작업이 남긴 상자를 지우고 그린다.
                extra["fresh"] = not continues_marks(task.said())
                task.boxed = True
            if (it["op"] == "click" and "read_name" in self.mac_caps
                    and (it.get("button") or "left") == "left"):
                extra["guard_names"] = True            # 앱이 누르기 직전 그 자리 이름을 읽어 본다(TASK_namelessguard)
                if not self.confirm_delete:
                    # 이름 없는 「탈퇴」 등은 기존 guard_words에 없다. 끈 동안에만 추가로 거른다.
                    extra["guard_account"] = safety.ACCOUNT_REMOVAL.pattern
                if it.get("_guard_strict") and not it.get("_guard_ok"):
                    extra["guard_strict"] = True       # 앱은 누르지 않고 읽은 이름·종류를 돌려준다(FIX_namelessguard_2)
                if it.get("_guard_ok"):
                    extra["guard_ok"] = True           # 이 이름은 허락받았다(앱은 다시 고른 자리 repeat 이면 그래도 본다)
            items.append({"id": f"a{next(self._ids)}", **{k: v for k, v in it.items() if not k.startswith("_guard_")}, **extra})
        task.actions += len(items)
        ink_ids = {i["id"] for i in items if i["op"] == "ink"}
        wire, groups = self._wire(items)
        self.result_event.clear()
        msg = {"type": "actions", "task_id": task.task_id, "batch": task.calls, "items": wire,
               "expire_s": round(self.limits.result_wait * self.limits.expire_frac, 2)}
        if task.plan_seq is not None:
            msg["frame_seq"] = task.plan_seq  # 앱이 이 프레임의 geometry 로 좌표를 바꾼다
        wait = result_wait(self.limits, wire)
        if wait > self.limits.result_wait:
            msg["expire_s"] = round(wait * self.limits.expire_frac, 2)   # 긴 글 뒤 동작도 만료로 버려지지 않게
        self.placed = []
        await self.to_mac(msg)
        want = [i["id"] for i in wire]
        end = time.monotonic() + wait
        failed = False
        while not all(i in self.results for i in want):
            if not failed and any(i in self.results and not self.results[i].get("ok") for i in want):
                # 실패 뒤 남은 동작은 앱이 skipped 로 바로 돌려보낸다. 잠깐만 더 기다린다.
                failed, end = True, min(end, time.monotonic() + 0.5)
            left = end - time.monotonic()
            if left <= 0:
                break
            try:
                await asyncio.wait_for(self.result_event.wait(), left)
            except asyncio.TimeoutError:
                break
            self.result_event.clear()
        res = [self.results.pop(i, {"id": i, "ok": False, "error": "skipped" if failed else "no result"})
               for i in want]
        res = _fold_results(items, res, groups)
        if any(r.get("error") == "no result" for r in res):
            # 결과를 포기한 묶음: 앱 줄에 남은 동작이 나중에 실행되지 않게 취소한다.
            await self.abandon(task.task_id, "result timeout")
        for it, r in zip(items, res):
            if not r.get("ok"):
                continue
            if it["op"] == "scroll":
                if not task.verify_scroll:
                    task.add_scroll(it)
            elif it["op"] not in READ_OPS:
                task.scroll_net, task.scroll_xy = 0, None
        task.last_t_end = max([float(r.get("t_end") or 0) for r in res] + [time.time() if any(
            "t_end" not in r for r in res) else 0, task.last_t_end])
        if any(r.get("ok") and str(r.get("id")) in ink_ids for r in res):
            task.inked = True
        note_far_ink(items, res, self.placed, task.plan_frame_wh)
        unread = sum(1 for r in res if r.get("name_unread"))
        if unread:
            task.name_unread += unread   # 몇 번인지만 남긴다(이름·글은 남기지 않는다)
            self._log("internal", {"type": "name_unread", "n": unread, "total": task.name_unread, "t": time.time()})
        for it, r in zip(items, res):
            if r.get("ok") and it["op"] == "text":
                task.last_text = it.get("text", "")
            if it["op"] == "scroll" and "title_match" in r:
                self._log("internal", {"type": "read_at", "match": r.get("title_match"), "t": time.time()})
        await self.note_front(task)
        return res


COORD_OPS = ("click", "move", "drag", "ink", "box")


def _fold_results(items: list[dict], res: list[dict], groups: dict[str, int]) -> list[dict]:
    """직선 여러 개로 푼 path 끌기의 결과를 동작 하나의 결과로 되묶는다(모두 ok 여야 ok, 처음 실패의 error)."""
    if not groups:
        return res
    out, k = [], 0
    for it in items:
        n = groups.get(it["id"], 1)
        part, k = res[k:k + n], k + n
        if n == 1:
            out.append(part[0] if part else {"id": it["id"], "ok": False, "error": "no result"})
            continue
        bad = next((r for r in part if not r.get("ok")), None)
        r = dict(bad or part[-1])
        r["id"] = it["id"]
        if part and part[0].get("t_start") is not None:
            r["t_start"] = part[0]["t_start"]
        out.append(r)
    return out
SEND_OPS = ("press", "hotkey", "click")  # 메신저에서 보내기가 될 수 있는 동작(맥 앱 SendGuard 와 같다)
SEND_ERR = "send needs confirm"
NAME_GUARD_ERR = "needs_confirm"   # 앱 이름 관문: 누를 자리의 실제 이름이 계정 바꾸기·결제·삭제·보내기 낱말에 걸림(TASK_namelessguard)
NAME_CONFIRM_MAX = 4
SEND_REFUSED = "send refused: not the allowed target"
SEND_UNREADABLE = "send refused: target unreadable"
SEND_LIMIT = "send limit"
SEND_CHANGED = "send blocked: target changed"
SEND_UNCERTAIN = "send uncertain"
SEND_NOT_DELIVERED = "send not delivered"
MAX_SEND_TRIES = 2   # 앱이 「안 나감」이라고 확실히 말한 보내기를 다시 해 보는 것까지 모두 2번
NOT_SENT_MSG = "not sent: the message is still in the input box. Click the input box, then press Enter"
RETRY_ERRS = ("input not focused", "text needs target")
# 앱이 이벤트를 넣기 전에 돌려보내는 오류: 보내지 않았다고 확실히 말할 수 있다
NOT_SENT_ERRS = (SEND_ERR, "front app is not a messenger", "expired", "cancelled", "skipped")


BOUNCE_MSG = ("not done: messages sent in this task = 0. Old messages on screen are not this task's result. "
              "Do the sending now, or stop ok=false with the reason")
# 「보내지 마」·「전송하지 마」는 보내라는 말이 아니다(창 닫기 지시를 되돌린 일이 있었다).
_SEND_WORD = re.compile(r"보내(?!지\s*(?:마|말|않))|전송(?!하지\s*(?:마|말|않))|(?<!not )(?<!n't )(?<![a-z])send(?![a-z])", re.I)


# 「보내고 …」「보낸 뒤 …」: 보낸 다음에 할 일이 남은 지시. 이때는 보낸 뒤에도 모델을 부른다.
_AFTER_SEND = re.compile(r"보내고|보낸\s*(?:뒤|후|다음)|전송하고|전송한\s*(?:뒤|후|다음)|send\S*\s+(?:and|then)\b", re.I)


def sent_finish(task, step, stop_item) -> tuple | None:
    """앱이 sent:true 로 확인한 보내기가 이 묶음의 마지막 동작이면 모델을 다시 부르지 않고 끝낸다(TASK_speed 3).

    한 작업에 보내기는 1번이므로 더 할 일이 없다. 다만 지시가 보낸 뒤 할 일을 말하면(「보내고 창 닫아」) 끝내지 않는다.
    sent:null·false·거절은 confirm_send 가 따로 끝내거나 다시 계획하므로 여기 오지 않는다."""
    if task.sent_to is None or stop_item is not None or not step.items:
        return None
    if task.sends < 1 or not all(r.get("ok") for r in step.results):
        return None
    last, res = step.items[-1], step.results[-1]
    if last.get("op") not in SEND_OPS or res.get("sent") is not True:
        return None
    if _AFTER_SEND.search(task.said()):
        return None
    return True, f"보냈습니다 → «{task.sent_to}»", ""


def _earlier(prev: dict | None, keep: int = 4) -> list[dict]:
    """이어진 말의 앞부분: 바로 앞 작업보다 더 앞의 지시와 답(짧게). 「256기가」→「맞아」처럼 끊어 말해도 처음 부탁을 잃지 않는다."""
    if not prev:
        return []
    last = {"text": prev.get("text", ""), "ok": prev.get("ok"), "answer": _tail(prev.get("answer") or "", 200, head=True)}
    return ((prev.get("earlier") or []) + [last])[-keep:]


NEW_WINDOW = ({"cmd", "n"}, {"cmd", "shift", "n"},
              {"ctrl", "n"}, {"ctrl", "shift", "n"}, {"control", "n"}, {"control", "shift", "n"})   # 아래 둘: 윈도


def cut_after_new_window(items: list[dict]) -> list[dict]:
    """새 창 단축키 뒤의 동작은 버리고 화면을 다시 본다. 창이 뜨기 전에 친 주소가 쓰던 탭을 덮은 일이 있었다(12-27)."""
    for i, it in enumerate(items):
        if it.get("op") == "hotkey" and {str(k).lower() for k in it.get("keys") or []} in NEW_WINDOW:
            return items[: i + 1]
    return items


def _wants_send(task) -> bool:
    if _forbids_send(task):
        return False
    return bool(task.send_only_to) or (task.messenger_seen and bool(_SEND_WORD.search(task.said())))


STEERED = "steered"
STEER_KEEP = 4   # 이어 받을 때 넘기는 앞 묶음 수
SEND_FORBIDDEN = "send: told not to"
STOP_SAID = re.compile(r"(?:아니\s*)?(?:야\s*)?(?:이제\s*)?(?:그만(?:해|\s*해)?|멈춰|멈추어|중지(?:해)?|정지|스톱|취소(?:해)?|stop|cancel)"
                       r"(?:\s*(?:줘|봐|요|주세요))?\s*[.!~]*", re.I)
_NO_SEND = re.compile(r"(?:보내|전송하)지\s*(?:마|말|않)|(?:do not|don't)\s+send", re.I)


def _forbids_send(task) -> bool:
    """도중에 「보내지 마」라고 했으면 그 뒤에 다시 보내라고 하기 전까지 보내지 않는다."""
    for s in reversed(task.steers):
        if _SEND_WORD.search(s):
            return False
        if _NO_SEND.search(s):
            return True
    return False


def _lines(s: str) -> int:
    return len([l for l in (s or "").replace("\r\n", "\n").replace("\r", "\n").split("\n") if l.strip()])
READ_OPS = ("ink", "move", "inspect")  # 화면 내용을 바꾸지 않는 동작(굴린 양을 지우지 않는다)
INK_LINES, INK_LINE_CHARS = 12, 60  # 이보다 많거나 긴 답은 이름표 대신 맥 앱 결과 창에 표시한다.
SCROLL_BACK = 1.25  # 되돌릴 때는 굴린 양보다 조금 더(맨 위·맨 아래에서 멈춘다)
APP_MISSING_ERR = "app not found"


def ink_fits(a: str) -> bool:
    lines = (a or "").strip().split("\n")
    return bool(a and a.strip()) and len(lines) <= INK_LINES and all(len(l) <= INK_LINE_CHARS for l in lines)


short_answer = ink_fits  # 옛 이름


def scroll_back(net: int, xy: tuple) -> list[dict]:
    """굴린 양(net, 아래로 +)을 되돌리는 scroll 동작들. 한 번에 2000px 까지."""
    total, out = int(abs(net) * SCROLL_BACK), []
    while total > 0:
        px = min(total, 2000)
        out.append({"op": "scroll", "x": xy[0], "y": xy[1], "dir": "up" if net > 0 else "down", "px": max(px, 20)})
        total -= px
    return out


def app_missing_answer(names: list[str]) -> str:
    tried = ", ".join(f"「{n}」" for n in dict.fromkeys(n for n in names if n))
    return f"{tried} 앱을 이 맥에서 찾지 못했습니다. 설치하지 않았습니다."


def _tail(s: str, n: int, head: bool = False) -> str:
    if len(s) <= n:
        return s
    return s[:n] + "…" if head else "…" + s[-n:]


def _accepts_ctx(planner) -> bool:
    try:
        ps = inspect.signature(planner.plan).parameters
    except (TypeError, ValueError, AttributeError):
        return False
    return "ctx" in ps or any(p.kind == p.VAR_KEYWORD for p in ps.values())


LIMIT_KO = {"limit: time": "시간 제한", "limit: model calls": "모델 호출 한도", "limit: actions": "동작 한도"}


def limit_answer(err: str, memo: str) -> str:
    name = LIMIT_KO.get(err, "한도")
    if memo:
        return f"{name}에 걸려 여기까지 본 내용입니다.\n{memo}"
    return f"{name}에 걸려 멈췄습니다. 답에 쓸 내용은 아직 모으지 못했습니다."


_CAT_KO = {"send": "보내기", "delete": "삭제", "pay": "결제", "password": "비밀번호", "terminal": "터미널 명령"}


SLOW_TEXT = "ChatGPT 응답이 늦습니다"
MIC_SILENT_ANSWER = "마이크에서 소리가 들어오지 않았습니다. 마이크를 확인해 주세요."
NO_REPLY_ANSWER = "ChatGPT가 답하지 않아 멈췄습니다. 잠시 뒤 다시 시켜 주세요."


def fail_answer(error: str, answer: str = "", memo: str = "") -> str:
    """실패 finish 의 answer: 사람이 읽을 한국어 문장. 이미 있으면 그대로 둔다."""
    e = error or ""
    if answer:
        return answer
    if e in LIMIT_KO:
        return limit_answer(e, memo)
    if e == "busy":
        out = "앞 작업을 하는 중이라 새 지시를 받지 않았습니다. 끝난 뒤 다시 말하거나 멈춤 키를 눌러 주세요."
    elif e == "mac app not connected":
        out = "맥 앱이 브레인에 연결되어 있지 않아 시작하지 못했습니다."
    elif e == "no frame from mac app":
        out = "맥 앱에서 화면을 받지 못해 멈췄습니다."
    elif e.startswith("repeat"):
        out = "같은 화면에서 같은 동작이 되풀이되어 멈췄습니다."
    elif e.startswith("confirm timeout"):
        out = "확인 창에 답이 없어 하지 않았습니다."
    elif e.startswith("confirm denied"):
        cat = e.split(":", 1)[-1].strip()
        out = f"{_CAT_KO.get(cat, cat)} 동작을 확인받지 못해 하지 않고 멈췄습니다."
    elif e == "voice: empty transcript":
        out = "말소리를 알아듣지 못했습니다. 다시 말해 주세요."
    elif e.startswith("voice") and "무음" in e:   # check_wav·윈도우 엔진: 최댓값·음량이 문턱 아래
        out = MIC_SILENT_ANSWER
    elif e.startswith("voice"):
        out = "음성 받아쓰기에 실패했습니다. 다시 말해 주세요."
    elif e == "stopped by user":
        out = "멈춤 키를 눌러 멈췄습니다."
    elif e == "stopped by control":
        out = "멈춤 요청을 받아 멈췄습니다."
    elif e == "control disconnected":
        out = "지시를 보낸 쪽 연결이 끊겨 멈췄습니다."
    elif e == "server closing":
        out = "브레인이 꺼져 멈췄습니다."
    elif "app-server no reply" in e or "app-server turn timeout" in e:
        out = NO_REPLY_ANSWER
    elif e.startswith("brain"):
        out = "브레인 안에서 오류가 나 멈췄습니다."
    elif e == SEND_REFUSED:
        out = "허락한 곳이 아닌 곳으로 보내려 해서 보내지 않고 멈췄습니다."
    elif e == SEND_UNREADABLE:
        out = "받는 곳 창 제목을 읽지 못해 보내지 않고 멈췄습니다."
    elif e == SEND_LIMIT:
        out = "이 작업에서 보내기는 한 번까지라 더 보내지 않고 멈췄습니다."
    elif e == SEND_CHANGED:
        out = "허락한 뒤 받는 곳 창이 바뀌어 보내지 않고 멈췄습니다."
    elif e == SEND_NOT_DELIVERED:
        out = "Enter 를 두 번 넣었지만 글이 글 칸에 그대로 남아 나가지 않았습니다. 멈췄습니다."
    elif e == SEND_UNCERTAIN:
        out = "보냈는지 확실하지 않습니다. 다시 보내지 않았습니다. 받는 곳을 직접 확인해 주세요."
    elif e == "planner gave up":
        out = "모델이 이 일을 끝내지 못했다고 답했습니다."
    else:
        out = "작업을 끝내지 못했습니다."
    if memo:
        out += "\n여기까지 본 내용:\n" + memo
    return out
LOCKED_ERR = "screen locked"
LOCKED_START = "화면이 잠겨 있어 시작하지 않았습니다"
LOCKED_MID = "화면이 잠겨 멈췄습니다"
SECURE_ERR = "secure field"
SECURE_ANSWER = "암호 칸이라 넣지 않았습니다"
BLOCKED_ANSWER = "잠금 해제나 암호 제출은 하지 않습니다"
_REPLAN_RE = re.compile(r"display switched|frame_seq\s*\S*.*(geometry|unknown|모르)|unknown frame", re.I)


def _needs_replan(err) -> bool:
    return bool(err) and bool(_REPLAN_RE.search(str(err)))


def _accepts(f, name: str) -> bool:
    try:
        ps = inspect.signature(f).parameters
    except (TypeError, ValueError):
        return False
    return name in ps or any(p.kind == p.VAR_KEYWORD for p in ps.values())


def _split_by_gate(items, labels, menubar=0.0, os_name="mac", said="", read_name=False, confirm_delete=True):
    """설정이 고정된 경우의 (묶음, 관문) 목록."""
    return list(_gate_chunks(items, labels, menubar, os_name, said, read_name, lambda: confirm_delete, None))


def _gate_chunks(items, labels, menubar, os_name, said, read_name, delete_enabled, on_skip):
    """앞 묶음 실행·확인을 마친 뒤에 다음 관문의 설정을 읽는다. 실행하지 않은 뒷동작은 기록하지 않는다."""
    cur, gate = [], None
    for i, it in enumerate(items):
        label = labels[i] if i < len(labels) else ""
        ctx = safety.gate_context(it, label)
        target = safety.target_of(it, label) or ctx
        original = safety.check(it, ctx, menubar, os_name)

        def decide(enabled):
            cat = original if enabled else safety.check(it, ctx, menubar, os_name, confirm_delete=False)
            allowed = cat == "account" and safety.said_allows(ctx, said, confirm_delete=enabled)
            # 긴 제목은 실제 이름을 기다린다. 삭제만 빠진 왼쪽 누르기도 실제 결제·계정 단추인지 먼저 확인한다.
            skipped = not enabled and original == "delete" and (not cat or allowed)
            left = (it.get("button") or "left") == "left"
            deferred = cat in ("account", "pay", "delete", "send") and not safety.short_button_like(target)
            if read_name and it.get("op") == "click" and (enabled or left) and (skipped or deferred):
                if allowed and not skipped:
                    return it, None, False
                return {**it, "_guard_strict": [original or cat, target], "_guard_context": ctx}, None, False
            if allowed:
                return {**it, "_guard_ok": True}, None, skipped
            return it, cat, skipped

        enabled = delete_enabled()
        action, cat, skipped = decide(enabled)
        if cur and (cat or (original == "delete" and not enabled)):
            yield cur, gate
            cur, gate = [], None
            if enabled != delete_enabled():
                action, cat, skipped = decide(delete_enabled())
        if skipped and on_skip:
            on_skip()
        if cat:
            gate = (cat, action, label)
        cur.append(action)
    if cur:
        yield cur, gate


# ---------- 코드로 페이지 바꾸기 막기 · box · 긴 글 · 이름표 자리 (TASK_box) ----------
REFUSE_MAX = 3
REFUSED_ANSWER = "페이지를 코드로 바꾸거나 개발자 도구를 여는 일은 하지 않습니다. 표시가 필요하면 화면에 테두리를 두르겠습니다."
CODE_REFUSED = ("not run: typing javascript: or data: URLs (code in a page) is not allowed. "
                "To mark things use \"box\"; to read use scroll; to change a page use its own buttons")
CODE_REFUSED_NO_BOX = ("not run: typing javascript: or data: URLs (code in a page) is not allowed. "
                       "Use the page's own buttons, or tell the user with stop")
DEVTOOLS_REFUSED = "not run: developer tools only when the user asks for them. Use the page as a user would"
BOX_UNSUPPORTED = "not run: this app cannot draw box. Answer with stop instead"
# 개발자 도구를 여는 단축키(맥 크롬·사파리·파이어폭스, 윈도 크롬·엣지)
# 다른 앱에서 흔히 다른 뜻인 키(⌥⌘C 서식 복사, ⇧⌘C, Ctrl+U 밑줄)는 넣지 않는다.
DEVTOOLS_KEYS = ({"cmd", "option", "i"}, {"cmd", "option", "j"}, {"cmd", "option", "u"},
                 {"cmd", "alt", "i"}, {"cmd", "alt", "j"}, {"cmd", "alt", "u"},
                 {"ctrl", "shift", "i"}, {"ctrl", "shift", "j"}, {"control", "shift", "i"}, {"control", "shift", "j"}, {"f12"})
DEVTOOLS_SAID = re.compile(r"개발자\s*도구|개발\s*도구|데브\s*툴|검사\s*(도구|창)|요소\s*검사|콘솔|소스\s*보기|"
                           r"dev\s*tools?|developer\s*tools?|inspector|inspect\s+element|console|view\s*source|f12", re.I)
DEVTOOLS_LABEL = re.compile(r"개발자\s*도구|developer\s*tools?|devtools|javascript\s*console|자바스크립트\s*콘솔|web\s*inspector|웹\s*속성", re.I)
# 「하나 더」「~도 표시해」: 앞 작업의 상자를 남기고 더한다
_MORE_MARK = re.compile(r"하나\s*더|한\s*개\s*더|더\s*(표시|둘러|그려|쳐|칠|해)|추가|또\s|도\s*(표시|둘러|쳐|그려|강조|마크)|"
                        r"one\s+more|another|also|as\s+well|too\b|add\b", re.I)


def continues_marks(said: str) -> bool:
    return bool(_MORE_MARK.search(said or ""))


def refuse_items(items: list[dict], labels: list[str], said: str, caps) -> str | None:
    """보내지 않을 묶음이면 플래너에게 줄 까닭을, 아니면 None."""
    caps = set(caps or ())
    for i, it in enumerate(items):
        op = it.get("op")
        lab = labels[i] if i < len(labels) else ""
        if op == "text" and code_url(it.get("text", "")):
            return CODE_REFUSED if "box" in caps else CODE_REFUSED_NO_BOX
        if not DEVTOOLS_SAID.search(said or ""):
            if op in ("hotkey", "press"):
                keys = {str(k).lower() for k in (it.get("keys") or [it.get("key")]) if k}
                if keys in DEVTOOLS_KEYS:
                    return DEVTOOLS_REFUSED
            if op in ("click", "open_app") and DEVTOOLS_LABEL.search(lab or it.get("name", "") or ""):
                return DEVTOOLS_REFUSED
        if op == "box" and "box" not in caps:
            return BOX_UNSUPPORTED
    return None


def result_wait(limits, wire: list[dict]) -> float:
    """묶음 결과를 기다릴 시간: 기본 + 글자 수에 맞춘 몫. 정당한 긴 글이 시간 초과로 끊기지 않게 한다."""
    chars = sum(len(it.get("text") or "") for it in wire if it.get("op") == "text")
    return limits.result_wait + chars * limits.text_char_wait


INK_FAR_BOUNCE = ("not done: your ink labels were shown away from the targets, so nothing on screen points at them. "
                  "Mark the targets with box, or say in the answer that you could not mark them")
INK_FAR_PT = 160   # 이름표가 가리킨 점에서 이만큼(포인트) 넘게 떨어져 놓이면 「멀리 놓임」


def note_far_ink(items: list[dict], res: list[dict], placed: list[dict], frame_wh) -> None:
    """ink 이름표가 가리킨 자리에서 멀리 놓였으면 결과 info 에 적는다(플래너가 「표시했다」고 하지 않게).
    placed 는 앱이 ink 마다 보낸 ink_placed(같은 차례). 프레임 px → 전역 포인트는 그 모니터 둘레로 바꾼다."""
    if not frame_wh:
        return
    ink_res = [(it, r) for it, r in zip(items, res) if it.get("op") == "ink" and r.get("ok")]
    fw, fh = frame_wh
    for (it, r), pm in zip(ink_res, placed):
        try:
            dx, dy, dw, dh = [float(v) for v in pm["display_rect"]]
            rx, ry, rw, rh = [float(v) for v in pm["rect"]]
            ax, ay = dx + float(it["x"]) * dw / fw, dy + float(it["y"]) * dh / fh
        except (KeyError, TypeError, ValueError, ZeroDivisionError):
            continue
        gap = math.hypot(max(rx - ax, 0, ax - (rx + rw)), max(ry - ay, 0, ay - (ry + rh)))
        if gap > INK_FAR_PT:
            fx, fy = int((rx - dx) * fw / dw), int((ry - dy) * fh / dh)
            r["info"] = (f"ink shown away from {it['x']},{it['y']} (at {fx},{fy}, {int(gap)}pt off): "
                         f"it does not point at the target; use box to mark it")
            r["placed_far"] = True
