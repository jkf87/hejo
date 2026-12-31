"""가짜 맥 앱: 소켓에 mac 으로 붙어 그린 계산기 화면을 보내고 동작을 흉내 낸다."""
from __future__ import annotations

import asyncio
import base64
import io
import re
import time

from make_fixtures import KEYS, calc  # noqa: F401

from hejo.protocol import decode, encode


class FakeMac:
    def __init__(self, path, confirm="allow", static=False, fail_ops=(), action_delay=0.0, display="0",
                 change_delay=0.0, size=None, fail_coord_once=None, locked=None, secure_ops=(),
                 pages=None, no_frames=False, missing_apps=(), mute_actions=False, pong=True, menubar=None, report_ink=False,
                 caps=None, front=None, mute_send_ok=False, title_on_confirm=None,
                 sent_seq=None, focus_seq=None, scroll_title=None, windows=(), names_at=None):
        self.path, self.confirm_policy, self.static = path, confirm, static
        self.fail_ops, self.action_delay = set(fail_ops), action_delay
        self.display, self.acc, self.op, self.new_entry = display, None, None, display != "0"
        self.seq = 0
        self.change_delay = change_delay  # 동작 뒤 화면이 늦게 바뀌는 시간(실제 앱 흉내)
        self.seq_display: dict[int, str] = {}
        self.size = size                    # (w,h) 로 줄여 보낸다. 바뀌면 screen 을 먼저 보낸다(실제 앱처럼)
        self._sent_size = None
        self.fail_coord_once = fail_coord_once  # 첫 좌표 동작 묶음을 이 오류로 돌려보낸다
        self.action_msgs: list[dict] = []
        self.locked = locked          # None = lock 메시지를 안 보내는 옛 앱
        self.secure_ops = set(secure_ops)  # 이 op 는 암호 칸이라 막았다고 돌려보낸다
        self.pages = pages            # 스크롤 화면(대화방 흉내): 쪽 수. 처음엔 맨 아래 쪽
        self.page = (pages - 1) if pages else 0
        self.no_frames = no_frames    # capture 에 답하지 않는다
        self.missing_apps = set(missing_apps)  # open_app 이 못 찾는 이름
        self.mute_actions = mute_actions   # 동작 묶음에 결과를 보내지 않는다(멈춘 앱 흉내)
        self.pong = pong                   # ping 에 답한다
        self.menubar = menubar             # screen.menubar(포인트)
        self.report_ink = report_ink       # 실제 앱처럼 ink 결과 앞에 ink_placed 를 보낸다
        self.caps = caps                   # hello 의 caps(새 앱: ["front_title","send_guard"])
        self.front = front                 # 맨 앞 창 흉내 {"messenger": bool, "title": str|None}. 메신저면 SendGuard 처럼 막는다
        self.mute_send_ok = mute_send_ok   # 허락(send_ok) 붙은 보내기에 결과를 보내지 않는다(보냈는지 모르는 경우)
        self.title_on_confirm = title_on_confirm  # 확인 창이 뜨면 창 제목을 이것으로 바꾼다(허락 뒤 창 바뀜)
        self.sent: list[dict] = []         # 실제로 Enter 를 넣은 허락된 보내기
        self.sent_seq = list(sent_seq or [])    # 허락된 보내기마다 돌려줄 sent(True/False/None/"absent"). 비면 True
        self.focus_seq = list(focus_seq or [])  # 보내기 Enter 마다 초점이 글 칸인가. 비면 True
        self.scroll_title = scroll_title   # scroll 자리의 메신저 창 제목(title_is 일치 판정)
        self.windows = list(windows)       # 열린 메신저 창 제목들
        self.texts: list[dict] = []        # 넣은 text
        self.names_at = names_at           # 누를 자리에서 읽힐 이름들(list). 앱 이름 관문(read_name) 흉내
        self.guard_words: list = []        # 브레인이 첫 status 로 보낸 낱말(정규식)
        self.guard_short: list = []        # 링크·그 밖 종류에 견줄 짧은 단추 꼴(정규식)
        self.front_asks = 0
        self.cancels: list[dict] = []
        self.confirm_closes: list[dict] = []
        self.executed: list[dict] = []
        self.confirms: list[dict] = []
        self.statuses: list[str] = []
        self.status_texts: list[str] = []
        self.finishes: list[dict] = []
        self._, self.centers = calc("0")

    # --- 계산기 흉내 ---
    def key_at(self, x, y):
        for k, (cx, cy) in self.centers.items():
            if (x - cx) ** 2 + (y - cy) ** 2 <= 30 ** 2:
                return k
        return None

    def press(self, k):
        if k.isdigit():
            self.display = k if (self.display == "0" or self.new_entry) else self.display + k
            self.new_entry = False
        elif k in "+−×÷":
            self.acc, self.op, self.new_entry = float(self.display), k, True
        elif k == "=" and self.acc is not None:
            b = float(self.display)
            r = {"+": self.acc + b, "−": self.acc - b, "×": self.acc * b, "÷": self.acc / b if b else 0}[self.op]
            self.display = str(int(r)) if r == int(r) else str(r)
            self.acc, self.new_entry = None, True
        elif k == "C":
            self.display, self.acc, self.new_entry = "0", None, False

    def page_img(self):
        from PIL import Image, ImageDraw
        from make_fixtures import font
        # 한 번에 세 줄씩 넘어가는 대화방. 이웃한 두 화면에 같은 두 줄이 보인다.
        img = Image.new("RGB", (1056, 660), (250, 250, 245))
        d = ImageDraw.Draw(img)
        for i in range(5):
            line = self.page * 3 + i
            x = 60 + (line * 37) % 110
            d.text((x, 40 + i * 130), f"message {line}", fill="black", font=font(64))
        return img

    def frame(self):
        img = self.page_img() if self.pages else calc("0" if self.static else self.display)[0]
        if self.size:
            img = img.resize(self.size)
        b = io.BytesIO()
        img.save(b, "JPEG", quality=70)
        self.seq += 1
        self.seq_display[self.seq] = self.display
        return {"type": "frame", "seq": self.seq, "t": time.time(), "w": img.width, "h": img.height,
                "jpeg_b64": base64.b64encode(b.getvalue()).decode()}

    # --- 소켓 ---
    async def connect(self):
        self.r, self.w = await asyncio.open_unix_connection(str(self.path), limit=64 * 1024 * 1024)
        hello = {"type": "hello", "role": "mac", "v": 1}
        if self.caps is not None:
            hello["caps"] = list(self.caps)
        await self.send(hello)
        sc = {"type": "screen", "w": 1512, "h": 945, "scale": 2}
        if self.menubar is not None:
            sc["menubar"] = self.menubar
        await self.send(sc)
        if self.locked is not None:
            await self.send({"type": "lock", "locked": bool(self.locked)})
        self.loop_task = asyncio.create_task(self._loop())

    async def send(self, m):
        self.w.write(encode(m))
        await self.w.drain()

    async def set_lock(self, v: bool):
        self.locked = v
        await self.send({"type": "lock", "locked": v})

    async def stop_key(self):
        await self.send({"type": "stop", "t": time.time()})

    async def _loop(self):
        while True:
            line = await self.r.readline()
            if not line:
                return
            m = decode(line)
            if not m:
                continue
            t = m["type"]
            if t == "capture":
                if self.no_frames:
                    continue
                fr = self.frame()
                if self._sent_size is not None and (fr["w"], fr["h"]) != self._sent_size:
                    await self.send({"type": "screen", "w": fr["w"], "h": fr["h"], "scale": 2})
                self._sent_size = (fr["w"], fr["h"])
                await self.send(fr)
            elif t == "cancel":
                self.cancels.append(m)
            elif t == "confirm_close":
                self.confirm_closes.append(m)
            elif t == "front_title":
                self.front_asks += 1
                f = self.front or {"messenger": False, "title": None}
                want = m.get("want") or []
                await self.send({"type": "front_title", "id": m["id"], "messenger": bool(f.get("messenger")),
                                 "title": f.get("title") if f.get("messenger") else None,
                                 "windows": [{"title": t, "rect": [0, 0, 1, 1]} for t in self.windows if t in want]
                                 if f.get("messenger") else []})
            elif t == "ping":
                if self.pong:
                    await self.send({"type": "pong", "id": m["id"], "busy": False, "confirm": False})
            elif t == "actions":
                self.action_msgs.append(m)
                if self.mute_actions:
                    continue
                if self.fail_coord_once and any(i["op"] in ("click", "move", "ink") for i in m["items"]):
                    err, self.fail_coord_once = self.fail_coord_once, None
                    for it in m["items"]:
                        await self.send({"type": "result", "task_id": m["task_id"], "id": it["id"], "ok": False,
                                         "t_start": time.time(), "t_end": time.time(), "error": err})
                    continue
                skip = False
                for it in m["items"]:
                    t0 = time.time()
                    if skip:  # 실제 앱처럼: 실패 뒤 남은 동작은 실행하지 않고 skipped 로 돌려보낸다
                        await self.send({"type": "result", "task_id": m["task_id"], "id": it["id"], "ok": False,
                                         "t_start": t0, "t_end": t0, "error": "skipped"})
                        continue
                    if self.action_delay:
                        await asyncio.sleep(self.action_delay)
                    ok = it["op"] not in self.fail_ops
                    err = None if ok else "failed"
                    extra = {}
                    messenger = bool(self.front and self.front.get("messenger"))
                    if ok and messenger and _send_like(it) and not (self.focus_seq.pop(0) if self.focus_seq else True):
                        ok, err = False, "input not focused"
                    elif ok and messenger and _send_like(it):
                        title = self.front.get("title")
                        if title is not None and it.get("send_ok") == title:
                            if self.mute_send_ok:
                                self.sent.append(it)   # 넣었지만 결과가 가지 않는다
                                continue
                            sv = self.sent_seq.pop(0) if self.sent_seq else True
                            extra = {"send": True} if sv == "absent" else {"send": True, "sent": sv}
                            self.sent.append(it)
                        else:
                            ok, err, extra = False, "send needs confirm", {"send_to": title}
                    elif ok and it.get("messenger_only") and not messenger:
                        ok, err = False, "front app is not a messenger"
                    elif ok and it["op"] == "text" and messenger and "text_to" in it:
                        t = self.front.get("title")
                        if t != "카카오톡" and t != it["text_to"]:
                            ok, err = False, "text needs target"
                    if ok and it["op"] == "click" and it.get("guard_strict") and not it.get("guard_ok"):
                        # 의심 표시: 판정 없이 읽은 이름·종류를 돌려준다(못 읽음은 빈 글·unread)
                        tg = (self.names_at or [None])[0]
                        name, role = (tg, "button") if isinstance(tg, str) else (tg or (None, None))
                        ok, err, extra = False, "needs_confirm", {"found_name": (name or "")[:80],
                                                                   "found_role": (role or "other") if name else "unread"}
                    elif ok and it["op"] == "click" and it.get("guard_names") and self.guard_words and not it.get("guard_ok"):
                        # 앱처럼 누를 요소 하나의 (이름, 종류)만 본다. 글만 주면 단추로 본다
                        tg = (self.names_at or [None])[0]
                        name, role = (tg, "button") if isinstance(tg, str) else (tg or (None, None))
                        if not name:
                            extra = {"name_unread": True}
                        else:
                            ws = self.guard_words if role == "button" else self.guard_short
                            if it.get("guard_account"):
                                ws = [*ws, it["guard_account"]]
                            if any(re.search(w, " " + " ".join(name.lower().split()) + " ") for w in ws):
                                ok, err, extra = False, "needs_confirm", {"found_name": name[:80], "found_role": role}
                    if ok and it["op"] == "text":
                        self.texts.append(it)
                    if ok and it["op"] == "scroll" and "title_is" in it and self.scroll_title is not None:
                        extra = {"title_match": self.scroll_title == it["title_is"]}
                    if self.locked:
                        ok, err = False, "screen locked"
                    elif it["op"] in self.secure_ops:
                        ok, err = False, "secure field"
                    elif it["op"] == "open_app" and it.get("name") in self.missing_apps:
                        ok, err = False, "app not found"
                    if ok and it["op"] == "ink" and self.report_ink:
                        await self.send({"type": "ink_placed", "task_id": m["task_id"], "text": it.get("text", ""),
                                         "style": "label", "rect": [1010.0, 60.0, 200.0, 70.0], "display": 1,
                                         "display_rect": [0.0, 0.0, 1512.0, 945.0], "window": [100.0, 60.0, 900.0, 600.0]})
                    if ok:
                        self.executed.append(it)
                        if it["op"] == "scroll" and self.pages:
                            step = -1 if it["dir"] == "up" else 1
                            self.page = min(max(self.page + step, 0), self.pages - 1)
                        if it["op"] == "click":
                            k = self.key_at(it["x"], it["y"])
                            if k and self.change_delay:
                                asyncio.get_running_loop().call_later(self.change_delay, self._late, k)
                            elif k:
                                self.press(k)
                    await self.send({"type": "result", "task_id": m["task_id"], "id": it["id"], "ok": ok,
                                     "t_start": t0, "t_end": time.time(), "error": err, **extra})
                    if not ok:
                        if err in ("screen locked", "secure field"):
                            break
                        skip = True
            elif t == "confirm":
                self.confirms.append(m)
                if self.title_on_confirm is not None and self.front:
                    self.front["title"] = self.title_on_confirm
                if self.confirm_policy in ("allow", "deny"):
                    await self.send({"type": "confirm_reply", "id": m["id"],
                                     "allow": self.confirm_policy == "allow"})
            elif t == "status":
                if "guard_words" in m:
                    self.guard_words = [re.compile(w) for w in m["guard_words"]]
                    self.guard_short = [re.compile(w) for w in m.get("guard_short", [])]
                self.statuses.append(m["state"])
                self.status_texts.append(m.get("text", ""))
            elif t == "finish":
                self.finishes.append(m)

    def _late(self, k):
        # 늦게 바뀐 화면을 맥 앱처럼 스스로 보낸다.
        self.press(k)
        asyncio.ensure_future(self.send(self.frame()))

    async def close(self):
        self.loop_task.cancel()
        self.w.close()


def _send_like(it) -> bool:
    """맥 앱 SendGuard.isSendKey 와 같은 판정(클릭 단추 이름은 흉내 내지 않는다)."""
    if it["op"] == "press":
        keys = [it.get("key", "")]
    elif it["op"] == "hotkey":
        keys = it.get("keys") or []
    else:
        return False
    if not keys or keys[-1] not in ("return", "enter", "kp_enter"):
        return False
    mods = set(keys[:-1])
    return not mods or bool(mods & {"cmd", "ctrl"}) or not mods <= {"shift", "option"}
