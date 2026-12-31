"""FIX_W2_2: 동작 0.4초 뒤에 화면이 바뀌는 가짜 맥 앱으로 1~4를 확인한다."""
import asyncio
import json
import os
import time
from pathlib import Path

from PIL import Image, ImageDraw

from fakemac import FakeMac
from hejo.protocol import encode, decode, sock_path
from hejo.server import Brain, Limits, region_changed, frames_same
from test_loop import ScriptPlanner, click, control_task, finish_of, setup


def _events(tid):
    d = Path(os.environ["HEJO_RUNS"]) / tid
    return [json.loads(l) for l in (d / "events.jsonl").read_text().splitlines()]


def _summary(tid):
    return json.loads((Path(os.environ["HEJO_RUNS"]) / tid / "summary.json").read_text())


def test_1_2_planner_sees_frame_after_late_change_and_plan_logs_seq_t():
    async def go():
        p = ScriptPlanner([[click("5")], [click("+")], [{"op": "stop", "ok": True, "answer": "5"}]])
        brain, mac = await setup(p, change_delay=0.4)
        got = await control_task({"type": "task", "text": "5"})
        await mac.close(); await brain.close()
        return finish_of(got), mac
    f, mac = asyncio.run(go())
    plans = [e for e in _events(f["task_id"]) if e["type"] == "plan"]
    res = [e for e in _events(f["task_id"]) if e["type"] == "result"]
    assert all("frame_seq" in pl and "frame_t" in pl for pl in plans)
    # 두 번째 호출은 '5'가 화면에 뜬 뒤의 프레임을 받는다(바로 찍었다면 '0').
    assert mac.seq_display[plans[1]["frame_seq"]] == "5"
    # 그 프레임은 첫 동작이 끝나고 0.3초 넘게 지난 뒤 찍혔다.
    assert plans[1]["frame_t"] >= res[0]["t_end"] + 0.3


def test_1_without_change_planner_frame_is_after_t_end():
    async def go():
        p = ScriptPlanner([[click("7")], [{"op": "stop", "ok": True, "answer": "7"}]])
        brain, mac = await setup(p)
        got = await control_task({"type": "task", "text": "7"})
        await mac.close(); await brain.close()
        return finish_of(got), mac
    f, mac = asyncio.run(go())
    plans = [e for e in _events(f["task_id"]) if e["type"] == "plan"]
    res = [e for e in _events(f["task_id"]) if e["type"] == "result"]
    assert mac.seq_display[plans[1]["frame_seq"]] == "7"
    assert plans[1]["frame_t"] > res[0]["t_end"]


def test_3_batch_discarded_when_target_area_changed():
    holder = {}

    def first(n):
        # 플래너가 생각하는 동안 화면이 바뀐다(표시창 숫자). 누를 자리는 표시창 위.
        holder["mac"].display = "88888888"
        return [{"op": "click", "x": 600, "y": 110, "button": "left", "count": 1}]

    async def go():
        p = ScriptPlanner([first, [{"op": "stop", "ok": False, "answer": "x"}]])
        brain, mac = await setup(p)
        holder["mac"] = mac
        got = await control_task({"type": "task", "text": "x"})
        await mac.close(); await brain.close()
        return finish_of(got), mac, p
    f, mac, p = asyncio.run(go())
    assert mac.executed == [] and p.calls == 2
    assert _summary(f["task_id"])["discarded"] == 1
    assert [e for e in _events(f["task_id"]) if e["type"] == "discard"]
    assert p.seen[1][2] == 1  # 버린 묶음이 지난 기록으로 플래너에 간다


def test_3_change_elsewhere_does_not_discard():
    holder = {}

    def first(n):
        holder["mac"].display = "88888888"   # 바뀐 곳은 표시창, 누를 곳은 '1' 단추
        return [click("1")]

    async def go():
        p = ScriptPlanner([first, [{"op": "stop", "ok": True, "answer": "ok"}]])
        brain, mac = await setup(p)
        holder["mac"] = mac
        got = await control_task({"type": "task", "text": "x"})
        await mac.close(); await brain.close()
        return finish_of(got), mac
    f, mac = asyncio.run(go())
    assert [i["op"] for i in mac.executed][:1] == ["click"]
    assert _summary(f["task_id"])["discarded"] == 0


def _b64(img):
    import base64, io
    b = io.BytesIO(); img.save(b, "JPEG", quality=80)
    return {"jpeg_b64": base64.b64encode(b.getvalue()).decode(), "w": img.width, "h": img.height}


def test_3_cursor_and_blink_are_ignored():
    base = Image.new("RGB", (1056, 660), (230, 230, 235))
    ImageDraw.Draw(base).rectangle([400, 300, 700, 360], fill=(60, 60, 60))
    cur = base.copy()
    d = ImageDraw.Draw(cur)
    d.polygon([(500, 320), (500, 340), (512, 334)], fill=(0, 0, 0))   # 커서
    d.line([(450, 305), (450, 325)], fill=(255, 255, 255), width=2)    # 글자 커서 깜박임
    a, b = _b64(base), _b64(cur)
    assert not region_changed(a, b, 500, 330)
    assert frames_same(a, b)
    big = base.copy()
    ImageDraw.Draw(big).rectangle([440, 290, 620, 370], fill=(30, 120, 220))  # 메뉴가 열림
    assert region_changed(a, _b64(big), 500, 330)
    assert not frames_same(a, _b64(big))


def test_4_control_disconnect_stops_task():
    async def go():
        p = ScriptPlanner([lambda n: [click("1")]], delay=0.05)
        brain, mac = await setup(p, change_delay=0.4)
        r, w = await asyncio.open_unix_connection(str(sock_path()))
        w.write(encode({"type": "hello", "role": "control", "v": 1}))
        w.write(encode({"type": "task", "text": "계속"}))
        await w.drain()
        while True:
            m = decode(await r.readline())
            if m and m["type"] == "accepted":
                break
        await asyncio.sleep(0.8)
        w.close()                     # 명령줄이 죽었다
        t0 = time.monotonic()
        while not mac.finishes and time.monotonic() - t0 < 3:
            await asyncio.sleep(0.05)
        n = len(mac.executed)
        await asyncio.sleep(1.0)
        after = len(mac.executed)
        await mac.close(); await brain.close()
        return mac, n, after, time.monotonic() - t0
    mac, n, after, dt = asyncio.run(go())
    assert mac.finishes and mac.finishes[0]["error"] == "control disconnected"
    assert n == after   # 멈춘 뒤로는 동작이 더 오지 않는다
