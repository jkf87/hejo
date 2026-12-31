"""FIX_W7_2: 이름표가 놓인 자리를 실행 기록에 남긴다(화면 캡처에 안 찍히므로). 가짜 맥 + 임시 소켓."""
import asyncio
import json
import os
from pathlib import Path

from fakemac import FakeMac
from hejo.protocol import sock_path
from hejo.server import Brain, Limits

from test_loop import ScriptPlanner, control_task, finish_of, run


def test_ink_placed_logged_before_finish():
    async def go():
        p = ScriptPlanner([[{"op": "ink", "text": "가\n나", "x": 100, "y": 100},
                            {"op": "stop", "ok": True, "answer": "가\n나"}]])
        brain = Brain(lambda: p, Limits(frame_wait=2, result_wait=2, confirm_wait=0.4))
        await brain.start()
        mac = FakeMac(sock_path(), report_ink=True)
        await mac.connect(); await asyncio.sleep(0.05)
        got = await control_task({"type": "task", "text": "답"})
        await mac.close(); await brain.close()
        return got
    f = finish_of(run(go()))
    ev = [json.loads(l) for l in (Path(os.environ["HEJO_RUNS"]) / f["task_id"] / "events.jsonl").read_text().splitlines()]
    kinds = [e["type"] for e in ev]
    placed = [e for e in ev if e["type"] == "ink_placed"]
    assert placed and placed[0]["rect"] == [1010.0, 60.0, 200.0, 70.0] and placed[0]["display_rect"] and placed[0]["window"]
    assert kinds.index("ink_placed") < kinds.index("finish")
