"""Codex 호출. ChatGPT 로그인된 ~/.codex 를 그대로 쓴다(auth.json 은 읽지도 고치지도 않는다).

두 길:
- AppServerClient: `codex app-server`(stdio JSON-RPC)를 켜 둔 채 turn 마다 부른다.
- ExecClient: 호출마다 `codex exec --output-schema` 를 새로 띄운다.

둘 다 Codex 안의 셸·웹·MCP·스킬·하위 에이전트를 끈다(입력 30,219 → 약 4,600 토큰).
"""
from __future__ import annotations

import json
import math
import os
import pathlib
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field

from . import __version__

DEFAULT_MODEL = os.environ.get("HEJO_MODEL", "gpt-6.2-sol")
DEFAULT_EFFORT = os.environ.get("HEJO_EFFORT", "low")
CODEX_BIN = os.environ.get("HEJO_CODEX", "codex")

# 입력 토큰을 줄이려고 끄는 기능(2026-12-26 codex-cli 0.180 기준으로 잼).
DISABLED_FEATURES = [
    "shell_tool", "unified_exec", "apps", "plugins", "memories", "browser_use",
    "browser_use_external", "computer_use", "image_generation", "goals", "multi_agent",
    "view_image", "sleep_tool", "tool_suggest", "hooks", "in_app_browser",
    "model_catalog_in_context", "chronicle", "pets", "code_mode_host", "remote_plugin",
    "workspace_dependencies", "defer_goal_tools",
    "incremental_tools", "incremental_exec_tools", "incremental_tools_legacy",
]
CONFIG_OVERRIDES = {
    "project_doc_max_bytes": 0,
    "skills.include_instructions": False,
    "web_search": "disabled",
    # 사용자 config.toml 의 "persistent" 모드·개발자 지시가 붙지 않게 덮는다(app-server 용).
    "model_reasoning_effort": "low",
    "developer_instructions": "",
}


class CodexError(RuntimeError):
    pass


@dataclass
class CodexReply:
    text: str
    data: dict | None
    ms: int
    tokens: dict = field(default_factory=dict)
    backend: str = ""


def _feature_args() -> list[str]:
    out: list[str] = []
    for f in DISABLED_FEATURES:
        out += ["--disable", f]
    return out


def _config_args(instructions_file: str) -> list[str]:
    out: list[str] = []
    for k, v in CONFIG_OVERRIDES.items():
        out += ["-c", f"{k}={json.dumps(v)}"]
    out += ["-c", f"model_instructions_file={json.dumps(instructions_file)}"]
    return out


def _workdir() -> str:
    """클라이언트마다 따로 쓰는 폴더. 한 폴더를 같이 쓰면 다른 브레인·시험이 지시문·스키마를 덮어쓴다."""
    base = pathlib.Path(tempfile.gettempdir()) / "hejo-codex"
    base.mkdir(parents=True, exist_ok=True)
    return tempfile.mkdtemp(prefix=f"c{os.getpid()}-", dir=base)


def _write(path: pathlib.Path, text: str) -> str:
    path.write_text(text, encoding="utf-8")
    return str(path)


def local_mode() -> bool:
    """HEJO_MODE=local: OpenAI(Codex)로 아무것도 보내지 않는다. codex 프로세스를 띄우지 않는다."""
    return os.environ.get("HEJO_MODE") == "local"


def _refuse_in_local_mode(what: str) -> None:
    if local_mode():
        raise CodexError(f"local mode: refuse to start {what} (no OpenAI/Codex in local mode)")


class ExecClient:
    """호출마다 `codex exec` 하나. stdin 은 /dev/null, 시간 제한을 둔다."""

    backend = "exec"

    def __init__(self, system: str, schema: dict, model: str = DEFAULT_MODEL,
                 effort: str = DEFAULT_EFFORT, timeout: float = 90.0):
        _refuse_in_local_mode("codex exec")
        self.model, self.effort, self.timeout = model, effort, timeout
        self.dir = pathlib.Path(_workdir())
        self.instr = _write(self.dir / "instructions.md", system)
        self.schema = _write(self.dir / "schema.json", json.dumps(schema))

    def ask(self, prompt: str, images: list[str] | None = None) -> CodexReply:
        out = self.dir / f"last-{os.getpid()}-{time.time_ns()}.txt"
        cmd = [CODEX_BIN, "exec", "--json", "--ephemeral", "--skip-git-repo-check",
               "--ignore-user-config", "--ignore-rules", "--no-read-memories", "--no-subagents",
               "--web-search", "disabled", "-s", "read-only", "-m", self.model,
               "--effort", self.effort, *_feature_args(), *_config_args(self.instr),
               "--output-schema", self.schema, "-o", str(out), prompt]
        for im in images or []:
            cmd += ["-i", im]
        t0 = time.monotonic()
        p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True, cwd=str(self.dir))
        self.proc = p
        try:
            stdout, stderr = p.communicate(timeout=self.timeout)
        except subprocess.TimeoutExpired as e:
            p.kill()
            p.communicate()
            raise CodexError(f"codex exec timeout {self.timeout}s") from e
        finally:
            self.proc = None
        ms = int((time.monotonic() - t0) * 1000)
        tokens: dict = {}
        for line in stdout.splitlines():
            if '"usage"' in line:
                try:
                    tokens = json.loads(line).get("usage", {}) or tokens
                except json.JSONDecodeError:
                    pass
        text = out.read_text(encoding="utf-8") if out.exists() else ""
        out.unlink(missing_ok=True)
        if p.returncode != 0 and not text:
            raise CodexError(f"codex exec rc={p.returncode}: {stderr[-400:]}")
        return CodexReply(text, _loads(text), ms, _norm_tokens(tokens), self.backend)

    def close(self):
        p = getattr(self, "proc", None)
        if p is not None and p.poll() is None:
            p.kill()
        shutil.rmtree(self.dir, ignore_errors=True)


# 첫 응답 기다리기(FIX_accountguard_1 3): SLOW_S 동안 끝이 없으면 on_slow(상태 띠 알림),
# RESTART_S 동안 아무 진행 알림도 없으면 app-server 를 새로 띄워 한 번만 다시 묻는다(may_restart() 가 True 일 때만).
SLOW_S, RESTART_S = 20.0, 30.0
NO_REPLY = "app-server no reply"


def _trace(ev: dict):
    """brain.log(표준 오류)에 기다린 기록 한 줄. 지시 글·화면·답은 넣지 않는다."""
    try:
        print(json.dumps({"codex_wait": ev, "t": round(time.time(), 3)}, ensure_ascii=False), file=sys.stderr, flush=True)
    except Exception:  # noqa: BLE001
        pass


class AppServerClient:
    """`codex app-server` 를 켜 둔 채 쓴다. 지시마다 새 thread, 단계마다 turn 하나."""

    backend = "app-server"
    slow_s, restart_s = SLOW_S, RESTART_S
    on_slow = None                             # 첫 응답이 늦을 때 한 번 부른다(브레인이 상태 띠를 바꾼다)
    may_restart = staticmethod(lambda: False)  # 다시 띄워 물어도 되는가(작업이 아직 아무 동작도 하지 않았을 때만)
    trace = staticmethod(_trace)

    def __init__(self, system: str, schema: dict, model: str = DEFAULT_MODEL,
                 effort: str = DEFAULT_EFFORT, timeout: float = 90.0):
        _refuse_in_local_mode("codex app-server")
        self.model, self.effort, self.timeout, self.schema = model, effort, timeout, schema
        self.dir = pathlib.Path(_workdir())
        self.instr = _write(self.dir / "instructions.md", system)
        self.system = system
        self._start()

    def _start(self):
        cmd = [CODEX_BIN, "app-server", *_feature_args(), *_config_args(self.instr)]
        # 인코딩을 정해 둔다: 깨진 바이트 하나로 읽는 스레드가 죽으면 끝 알림 없이 시간 초과까지 기다렸다
        self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, text=True, bufsize=1,
                                     encoding="utf-8", errors="replace", cwd=str(self.dir))
        self._id = 0
        self._lock = threading.Lock()
        self._pending: dict[int, queue.Queue] = {}
        self._notes: queue.Queue = queue.Queue()
        self._reader = threading.Thread(target=self._read, daemon=True)
        self._reader.start()
        self.thread_id: str | None = None
        self.fresh_thread = True
        self.request("initialize", {"clientInfo": {"name": "hejo", "version": __version__}})
        self.notify("initialized", {})

    # --- JSON-RPC ---
    def _read(self):
        proc, notes = self.proc, self._notes   # 다시 띄운 뒤 옛 스레드가 새 줄에 끼어들지 않게 묶어 둔다
        try:
            for line in proc.stdout:  # type: ignore[union-attr]
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(msg, dict):
                    continue
                if "id" in msg and ("result" in msg or "error" in msg):
                    q = self._pending.pop(msg["id"], None)
                    if q:
                        q.put(msg)
                elif "id" in msg and "method" in msg:
                    # 서버가 승인 등을 묻는다. 도구를 껐으니 모두 거절한다.
                    if proc is self.proc:
                        self._send({"id": msg["id"], "result": {"decision": "decline"}})
                else:
                    notes.put(msg)
        except Exception as e:  # noqa: BLE001  읽다가 죽어도 기다리는 쪽이 알게 한다
            self.trace({"reader_error": type(e).__name__})
        finally:
            notes.put({"method": "__eof__"})

    def _send(self, obj: dict):
        if self.proc.poll() is not None:
            raise CodexError("app-server exited")
        with self._lock:
            self.proc.stdin.write(json.dumps(obj) + "\n")  # type: ignore[union-attr]
            self.proc.stdin.flush()  # type: ignore[union-attr]

    def notify(self, method: str, params: dict):
        self._send({"method": method, "params": params})

    def request(self, method: str, params: dict, timeout: float = 30.0) -> dict:
        self._id += 1
        rid = self._id
        q: queue.Queue = queue.Queue()
        self._pending[rid] = q
        self._send({"id": rid, "method": method, "params": params})
        try:
            msg = q.get(timeout=timeout)
        except queue.Empty as e:
            raise CodexError(f"{method} timeout") from e
        if "error" in msg:
            raise CodexError(f"{method}: {msg['error']}")
        return msg["result"]

    def new_thread(self):
        r = self.request("thread/start", {
            "model": self.model, "cwd": str(self.dir), "approvalPolicy": "never",
            "sandbox": "read-only", "ephemeral": True, "baseInstructions": self.system,
            "developerInstructions": "",
            "config": {**{f"features.{f}": False for f in DISABLED_FEATURES},
                       **CONFIG_OVERRIDES, "mcp_servers": {}},
        })
        self.thread_id = r["thread"]["id"]

    def ask(self, prompt: str, images: list[str] | None = None) -> CodexReply:
        if self.proc.poll() is not None:  # 꺼졌으면 한 번 다시 켠다(이 호출은 아직 아무것도 보내지 않았다)
            self._start()
        return self._ask(prompt, images)

    def _turn(self, items):
        # 단계마다 새 thread: 지난 프레임이 쌓이지 않게 한다(지난 동작·결과는 글로 준다).
        if not self.thread_id or self.fresh_thread:
            self.new_thread()
        while not self._notes.empty():
            self._notes.get_nowait()
        self.request("turn/start", {"threadId": self.thread_id, "input": items,
                                    "effort": self.effort, "outputSchema": self.schema})

    def _restart(self):
        try:
            self.proc.kill()
        except Exception:  # noqa: BLE001
            pass
        self._start()

    def _ask(self, prompt: str, images: list[str] | None = None) -> CodexReply:
        items = [{"type": "text", "text": prompt}]
        items += [{"type": "localImage", "path": p} for p in images or []]
        t0 = time.monotonic()
        self._turn(items)
        text, tokens = "", {}
        t_turn = time.monotonic()
        deadline = t_turn + self.timeout
        first, slow, restarted, retries = None, False, False, 0
        while True:
            now = time.monotonic()
            left = deadline - now
            if left <= 0:
                self.trace({"end": "timeout", "waited_s": round(now - t_turn, 1), "first_note_s": first,
                            "retries": retries, "restarted": restarted})
                raise CodexError(NO_REPLY if first is None else "app-server turn timeout")
            # 다음으로 볼 때: 늦음 알림(20초) · 다시 띄우기(30초) · 끝
            marks = [deadline]
            if not slow:
                marks.append(t_turn + self.slow_s)
            if first is None:
                marks.append(t_turn + self.restart_s)
            try:
                n = self._notes.get(timeout=max(0.01, min(marks) - now))
            except queue.Empty:
                now = time.monotonic()
                if not slow and now - t_turn >= self.slow_s:
                    slow = True
                    self.trace({"slow": round(now - t_turn, 1), "first_note_s": first, "retries": retries})
                    if self.on_slow:
                        try:
                            self.on_slow()
                        except Exception:  # noqa: BLE001
                            pass
                if first is None and now - t_turn >= self.restart_s:
                    ok = False
                    try:
                        ok = bool(self.may_restart())
                    except Exception:  # noqa: BLE001
                        ok = False
                    if restarted or not ok:
                        self.trace({"end": "no reply", "waited_s": round(now - t_turn, 1), "retries": retries,
                                    "restarted": restarted, "restart_allowed": ok})
                        raise CodexError(NO_REPLY) from None
                    self.trace({"restart": round(now - t_turn, 1), "retries": retries})
                    self._restart()
                    self._turn(items)
                    restarted, retries = True, 0
                    t_turn = time.monotonic()
                    deadline = t_turn + self.timeout
                    slow = True   # 알림은 이미 보였다
                continue
            m, p = n.get("method"), n.get("params", {})
            if m == "__eof__":
                self.trace({"end": "exited", "waited_s": round(time.monotonic() - t_turn, 1)})
                raise CodexError("app-server exited")
            if m == "error" and p.get("willRetry"):
                retries += 1   # 스스로 다시 잇는 중: 진행으로 치지 않는다
                continue
            if first is None:
                first = round(time.monotonic() - t_turn, 1)
            if m == "item/completed" and p.get("item", {}).get("type") == "agentMessage":
                text = p["item"].get("text", "")
            elif m == "thread/tokenUsage/updated":
                tokens = (p.get("tokenUsage") or {}).get("last") or tokens
            elif m == "turn/completed":
                st = (p.get("turn") or {}).get("status")
                if st not in (None, "completed"):
                    raise CodexError(f"turn {st}: {(p.get('turn') or {}).get('error')}")
                break
            elif m == "error":
                raise CodexError(str(p)[:300])
        ms = int((time.monotonic() - t0) * 1000)
        if slow or restarted or retries:
            self.trace({"end": "ok", "ms": ms, "first_note_s": first, "retries": retries, "restarted": restarted})
        return CodexReply(text, _loads(text), ms, _norm_tokens(tokens), self.backend)

    def close(self):
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        shutil.rmtree(self.dir, ignore_errors=True)


def _loads(text: str) -> dict | None:
    try:
        v = json.loads(text)
        return v if isinstance(v, dict) else None
    except (json.JSONDecodeError, TypeError):
        return None


def _norm_tokens(t: dict) -> dict:
    g = lambda *ks: next((t[k] for k in ks if k in t and t[k] is not None), 0)  # noqa: E731
    return {"input": g("input_tokens", "inputTokens"),
            "cached": g("cached_input_tokens", "cachedInputTokens"),
            "output": g("output_tokens", "outputTokens")}


# ---------------------------------------------------------------------------
# 로컬 모델: OpenAI 호환 /v1/chat/completions (llama.cpp llama-server 기준)
# ---------------------------------------------------------------------------
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}

# 모델 이름(소문자)에 든 글자 → 설정. 앞에서부터 처음 맞는 것을 쓴다.
# coord: pixel = 프레임 픽셀, norm1000 = 0~1000 비율, norm999 = 0~999 비율.
# think: Qwen3.5 계열의 생각 단계를 켤지(chat_template_kwargs.enable_thinking).
MODEL_PROFILES: list[tuple[str, dict]] = [
    ("ui-mate", {"coord": "norm999", "think": False}),
    ("uimate", {"coord": "norm999", "think": False}),
    ("fara", {"coord": "norm1000", "think": False}),
    ("qwen3", {"coord": "norm1000", "think": False}),
    ("holo", {"coord": "norm1000", "think": True}),   # JSON 틀로 물을 때만. 기본 길은 holo.HoloPlanner
]
DEFAULT_PROFILE = {"coord": "pixel", "think": False}
COORD_SCALE = {"norm1000": 1000.0, "norm999": 999.0}


def model_profile(model: str) -> dict:
    """모델 설정. 환경변수 HEJO_COORD(pixel|norm1000|norm999), HEJO_THINK(0|1)가 앞선다."""
    prof = dict(DEFAULT_PROFILE)
    m = (model or "").lower()
    for key, p in MODEL_PROFILES:
        if key in m:
            prof.update(p)
            break
    c = os.environ.get("HEJO_COORD")
    if c in ("pixel", "norm1000", "norm999"):
        prof["coord"] = c
    t = os.environ.get("HEJO_THINK")
    if t in ("0", "1"):
        prof["think"] = t == "1"
    return prof


def coord_system(system: str, coord: str) -> str:
    """SYSTEM 의 좌표 설명을 모델의 좌표 방식에 맞춘다."""
    if coord not in COORD_SCALE:
        return system
    n = int(COORD_SCALE[coord])
    note = (f"x,y are on a 0-{n} scale of the screenshot (0,0 top-left, {n},{n} bottom-right), "
            "not pixels. Use the same scale for every x,y.")
    if "x,y are screenshot pixels." in system:
        return system.replace("x,y are screenshot pixels.", note)
    return system + "\n- " + note


def to_pixels(data: dict | None, w: int, h: int, coord: str) -> dict | None:
    """비율 좌표 답을 프레임 픽셀로 바꾼다(items 의 x,y·x2,y2·path 점). pixel 이면 그대로."""
    if coord not in COORD_SCALE or not isinstance(data, dict) or not isinstance(data.get("items"), list):
        return data
    n = COORD_SCALE[coord]
    out = dict(data)
    items = []
    for it in data["items"]:
        if isinstance(it, dict):
            it = dict(it)
            for k, size in (("x", w), ("y", h), ("x2", w), ("y2", h)):
                v = it.get(k)
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    it[k] = int(round(v * size / n))
            if isinstance(it.get("path"), list):   # 지나가는 점도 모두 바꾼다
                it["path"] = [[int(round(p[0] * w / n)), int(round(p[1] * h / n))]
                              if isinstance(p, (list, tuple)) and len(p) == 2
                              and all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in p)
                              else p for p in it["path"]]
        items.append(it)
    out["items"] = items
    return out


def check_base_url(url: str) -> str:
    """기본은 이 기기(127.0.0.1)만. 다른 주소는 HEJO_ALLOW_REMOTE=1 일 때만 허락한다(화면 그림이 모르는 곳으로 가지 않게)."""
    import urllib.parse
    u = urllib.parse.urlparse(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        raise CodexError(f"bad HEJO_BASE_URL: {url!r}")
    if u.hostname not in LOCAL_HOSTS and os.environ.get("HEJO_ALLOW_REMOTE") != "1":
        raise CodexError(f"refuse non-local model server {u.hostname}: set HEJO_ALLOW_REMOTE=1 to allow")
    return url.rstrip("/")


def _image_part(path: str) -> dict:
    import base64
    data = pathlib.Path(path).read_bytes()
    mime = "image/png" if data[:4] == b"\x89PNG" else "image/jpeg"
    return {"type": "image_url",
            "image_url": {"url": f"data:{mime};base64,{base64.b64encode(data).decode()}"}}


def _valid(data: dict | None, schema: dict) -> bool:
    """스키마의 꼭 있어야 할 칸과 items 꼴만 가볍게 본다(서버가 문법으로 강제하지 못했을 때 대비)."""
    if not isinstance(data, dict):
        return False
    if any(k not in data for k in schema.get("required", [])):
        return False
    if "items" in schema.get("properties", {}):
        return isinstance(data.get("items"), list) and all(isinstance(i, dict) and "op" in i for i in data["items"])
    return True


def _extract_json(text: str) -> dict | None:
    """답에서 JSON 객체를 꺼낸다. 앞뒤 글이나 ``` 울타리, <think> 가 붙어도 첫 { 부터 짝 맞는 } 까지."""
    v = _loads(text)
    if v is not None:
        return v
    if not text:
        return None
    t = text
    if "</think>" in t:
        t = t.split("</think>", 1)[1]
    i = t.find("{")
    while i >= 0:
        depth, instr, esc = 0, False, False
        for j in range(i, len(t)):
            ch = t[j]
            if instr:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    instr = False
            elif ch == '"':
                instr = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    v = _loads(t[i:j + 1])
                    if v is not None:
                        return v
                    break
        i = t.find("{", i + 1)
    return None


class OpenAIClient:
    """OpenAI 호환 /v1/chat/completions. 그림 여러 장, JSON 스키마 강제, 시간 제한, 잘못된 JSON 한 번 다시 묻기."""

    backend = "openai"

    def __init__(self, system: str, schema: dict, model: str | None = None, effort: str = "",
                 timeout: float | None = None, base_url: str | None = None, coord: str | None = None,
                 max_tokens: int | None = None):
        self.model = model or os.environ.get("HEJO_MODEL") or "local"
        self.base_url = check_base_url(base_url or os.environ.get("HEJO_BASE_URL", "http://127.0.0.1:8080/v1"))
        self.profile = model_profile(self.model)
        if coord:
            self.profile["coord"] = coord
        self.coord = self.profile["coord"]
        self.timeout = float(timeout or os.environ.get("HEJO_TIMEOUT", "120"))
        self.max_tokens = int(max_tokens or os.environ.get("HEJO_MAX_TOKENS", "1500"))
        self.schema = schema
        self.system = coord_system(system, self.coord)
        self.api_key = os.environ.get("HEJO_API_KEY", "none")
        self.last_raw = ""

    def _post(self, messages: list[dict]) -> dict:
        import urllib.error
        import urllib.request
        body = {"model": self.model, "messages": messages, "temperature": 0.0,
                "max_tokens": self.max_tokens, "stream": False,
                "response_format": {"type": "json_schema",
                                    "json_schema": {"name": "batch", "strict": True, "schema": self.schema}},
                "chat_template_kwargs": {"enable_thinking": bool(self.profile.get("think"))}}
        req = urllib.request.Request(self.base_url + "/chat/completions", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json",
                                              "Authorization": f"Bearer {self.api_key}"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return json.loads(r.read())
        except TimeoutError as e:
            raise CodexError(f"openai timeout {self.timeout}s") from e
        except urllib.error.HTTPError as e:
            raise CodexError(f"openai http {e.code}: {e.read()[:300]!r}") from e
        except urllib.error.URLError as e:
            if isinstance(e.reason, TimeoutError):
                raise CodexError(f"openai timeout {self.timeout}s") from e
            raise CodexError(f"openai unreachable: {e.reason}") from e

    def ask(self, prompt: str, images: list[str] | None = None) -> CodexReply:
        content = [_image_part(p) for p in images or []] + [{"type": "text", "text": prompt}]
        messages = [{"role": "system", "content": self.system}, {"role": "user", "content": content}]
        t0 = time.monotonic()
        tokens = {"input": 0, "cached": 0, "output": 0}
        text, data = "", None
        for attempt in range(2):
            r = self._post(messages)
            u = r.get("usage") or {}
            tokens["input"] += int(u.get("prompt_tokens") or 0)
            tokens["output"] += int(u.get("completion_tokens") or 0)
            msg = ((r.get("choices") or [{}])[0].get("message") or {})
            text = msg.get("content") or ""
            data = _extract_json(text)
            if _valid(data, self.schema):
                break
            data = None
            if attempt == 0:  # 한 번만 다시 묻는다
                messages += [{"role": "assistant", "content": text[:2000]},
                             {"role": "user", "content": "That reply was not one valid JSON object for the schema. "
                                                         "Reply again with only the JSON object."}]
        self.last_raw = text
        ms = int((time.monotonic() - t0) * 1000)
        return CodexReply(text, data, ms, tokens, self.backend)

    def to_pixels(self, data: dict | None, w: int, h: int) -> dict | None:
        return to_pixels(data, w, h, self.coord)

    def close(self):
        pass


def make_client(system: str, schema: dict, backend: str | None = None, **kw):
    # app-server 가 기본: 호출마다 프로세스를 켜는 exec 보다 고정 시간이 약 2.5초 짧다(TASK_speed 1단계).
    backend = backend or os.environ.get("HEJO_BACKEND", "app-server")
    if local_mode() and backend != "openai":
        # 로컬 모드에서는 ChatGPT 로 몰래 넘기지 않는다. 막히면 실패로 끝낸다.
        raise CodexError(f"local mode: backend {backend!r} is not allowed, use openai (local server)")
    if backend == "openai":
        kw.pop("effort", None)
        return OpenAIClient(system, schema, **kw)
    if backend == "exec":
        return ExecClient(system, schema, **kw)
    try:
        return AppServerClient(system, schema, **kw)
    except Exception:  # 안 되면 exec 로 간다
        return ExecClient(system, schema, **kw)
