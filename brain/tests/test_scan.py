"""실제 앱·모델 없이 그림, 전송한 scroll, 플래너가 받을 장을 함께 확인한다."""
import asyncio
import base64
import io
from pathlib import Path

import pytest
from PIL import Image, ImageDraw, ImageFont

from hejo.planner import Step
from hejo.scan import overlap
from hejo.server import Brain, Limits, Task, frames_same, scan_overlap, scan_same

FIXTURES = Path(__file__).parent / "fixtures" / "scan"


@pytest.mark.parametrize("first,second,shift", [
    ("finder_start", "finder_end", None),
    ("finder_middle", "finder_end", 175),
    ("methods_2", "methods_3", None),  # '호출 사례' 소제목만 반복된다
    ("digest_1", "digest_2", None),
    ("digest_2", "digest_3", 70),
])
def test_recorded_overlap(first, second, shift):
    a, b = (Image.open(FIXTURES / (name + ".jpg")).convert("L") for name in (first, second))
    match = overlap(a, b, "down")
    assert match == overlap(b, a, "up")
    assert (match.shift if match else None) == shift


def frame(img, seq):
    data = io.BytesIO()
    img.save(data, "JPEG", quality=80)
    return {"seq": seq, "w": img.width, "h": img.height,
            "jpeg_b64": base64.b64encode(data.getvalue()).decode()}


class Document(Brain):
    """가짜 앱은 긴 원본에서 보이는 부분만 오려 보낸다. 위치는 시험 쪽에서만 안다."""
    def __init__(self, height=240, *, rows=36, kind="text", gains=(1,), budget=120):
        super().__init__(None, Limits(max_actions=budget))
        self.height = height
        self.gains = gains
        self.offset = 0
        self.line = 30 if kind == "list" else 24
        width = 640 if height == 640 else 350
        self.doc = Image.new("L", (width, rows * self.line), "white")
        draw = ImageDraw.Draw(self.doc)
        font = ImageFont.load_default(size=16)
        for n in range(rows):
            y = n * self.line
            if kind == "list":
                draw.line((10, y, width - 10, y), fill=210)
                draw.text((270, y + 4), ["App", "Folder", "File"][n % 3], font=font, fill=0)
                text = f"Item {n:03d}"
            else:
                text = f"{n:03d}  " + "paragraph " * (1 + n % 3)
            draw.text((12, y + 3), text, font=font, fill=0)
        self.bottom = self.doc.height - height
        self.sent = []
        self.positions = {}
        self.task_result = Task("scan", "read", "", None)

    def picture(self):
        x, y = (640 - self.doc.width) // 2, (640 - self.height) // 2
        img = Image.new("L", (640, 640), 145)
        ImageDraw.Draw(img).text((12, 8), "Unread messages", fill=0)
        img.paste(self.doc.crop((0, self.offset, self.doc.width, self.offset + self.height)), (x, y))
        seq = len(self.positions)
        self.positions[seq] = self.offset
        return frame(img, seq)

    async def to_mac(self, msg):
        assert msg["type"] == "actions"
        it, = msg["items"]
        assert it["op"] == "scroll" and (it["x"], it["y"]) == (320, 320)
        assert 20 <= it["px"] <= 2000
        scale = self.gains[len(self.sent) % len(self.gains)]
        delta = round(it["px"] * scale) * (1 if it["dir"] == "down" else -1)
        self.offset = min(max(self.offset + delta, 0), self.bottom)
        self.sent.append((it["dir"], it["px"]))
        self.results[it["id"]] = {"ok": True}

    async def settled_frame(self, after_t):
        return self.picture()

    def read(self, count=10, direction="down", **kw):
        item = {"op": "scan", "x": 320, "y": 320, "dir": direction, "count": count, **kw}
        task, step = self.task_result, Step([])
        base = self.picture()
        asyncio.run(self.scan(task, item, base, False, step))
        assert step.items == [item]
        assert len(task.pending) <= count
        assert task.actions == len(self.sent) <= self.limits.max_actions
        assert len(self.positions) == 1 + len(self.sent)
        return [self.positions[f["seq"]] for f in task.pending]

    def missing(self, offsets):
        return [y for y in range(0, self.doc.height, self.line)
                if not any(top <= y and y + self.line <= top + self.height for top in offsets)]


@pytest.mark.parametrize("height,kind,rows,gain", [
    (240, "text", 36, 1), (300, "list", 34, 1), (640, "text", 92, 1), (640, "text", 92, 1.5),
])
@pytest.mark.parametrize("direction", ["up", "down"])
def test_complete_lines_until_end(height, kind, rows, gain, direction):
    doc = Document(height, kind=kind, rows=rows, gains=(gain,))
    old_step = round(int(640 * .8) * gain)
    old = list(range(0, doc.bottom, old_step)) + [doc.bottom]
    if direction == "up":
        old = [doc.bottom - y for y in old]
    assert bool(doc.missing(old)) == (height < old_step)
    doc.offset = start = doc.bottom if direction == "up" else 0
    shots = [start] + doc.read(direction=direction)
    assert not doc.missing(shots), (shots, doc.sent)
    sign = 1 if direction == "down" else -1
    assert all(0 < sign * (b - a) < height for a, b in zip(shots, shots[1:]))
    assert shots[-1] == doc.offset == doc.bottom - start
    assert "Reached the end" in doc.task_result.scan_info
    assert "gap" not in doc.task_result.scan_info


def test_no_movement_stops_after_one_scroll():
    doc = Document(gains=(0,))
    assert doc.read() == [0]
    assert len(doc.sent) == 1
    assert "already at the end" in doc.task_result.scan_info


def test_retry_uses_actions_but_no_screenshot_slot():
    doc = Document()
    shots = doc.read(count=2, px=360)
    assert doc.sent[:3] == [("down", 360), ("up", 360), ("down", 180)]
    assert len(shots) == 2 and shots[0] == 180
    assert doc.task_result.scroll_net == shots[-1]
    assert "2 new screenshot" in doc.task_result.scan_info
    assert "gap" not in doc.task_result.scan_info


def test_varying_gain_recovers_and_covers_every_line():
    doc = Document(gains=(1, 1.6, 1.6, .9, 1, 1))
    shots = [0] + doc.read()
    assert any(d == "up" for d, px in doc.sent)
    assert not doc.missing(shots), (shots, doc.sent)
    assert "gap" not in doc.task_result.scan_info
    assert "Reached the end" in doc.task_result.scan_info


@pytest.mark.parametrize("budget", [1, 2, 3])
def test_never_starts_partial_retry(budget):
    doc = Document(budget=budget)
    shots = doc.read(1, px=360)
    if budget < 3:
        assert shots == [360] and len(doc.sent) == 1
        assert "gap between screenshots 0 and 1" in doc.task_result.scan_info
    else:
        assert shots == [180] and len(doc.sent) == 3
        assert "gap" not in doc.task_result.scan_info


def test_unrecoverable_jump_names_the_pair_and_stops():
    doc = Document(rows=140, gains=(1, 10, 10, 10, 10, 10))
    shots = doc.read()
    assert len(shots) == 2 and len(doc.sent) == 6
    assert "gap between screenshots 1 and 2" in doc.task_result.scan_info
    assert "end" not in doc.task_result.scan_info


@pytest.mark.parametrize("gain", [(1, 2, 1, 1, 1), (1, 2, 3, 1, 1)])
def test_partial_or_excessive_rollback_still_joins_last_accepted_frame(gain):
    doc = Document(height=300, rows=42, kind="list", gains=gain)
    a, b = doc.read(count=2)
    assert doc.sent[2][0] == "up"
    assert 0 < b - a < doc.height and "gap" not in doc.task_result.scan_info
    assert b == doc.offset


def test_sparse_number_changes_are_not_the_end():
    doc = Document()
    before = doc.picture()
    doc.offset = 144
    after = doc.picture()
    assert frames_same(before, after)  # 1/4 축소 비교에서는 0.3% 미만
    assert not scan_same(before, after)


def test_repeated_rows_with_different_numbers_are_not_overlap():
    doc = Document()
    a = doc.picture()
    doc.offset = 300
    b = doc.picture()
    assert scan_overlap(a, b, "down") is None


def test_lock_during_rollback_suppresses_every_frame():
    doc = Document()
    picture = doc.picture

    def lock():
        doc.locked = len(doc.sent) == 2
        return picture()

    doc.picture = lock
    assert doc.read(px=360) == []
    assert doc.sent == [("down", 360), ("up", 360)]


def test_cursor_change_does_not_hide_end():
    img = Image.new("L", (640, 640), "white")
    before = frame(img, 1)
    ImageDraw.Draw(img).rectangle((20, 20, 32, 38), fill="black")
    assert scan_same(before, frame(img, 2))


def test_a_moving_scrollbar_alone_is_not_text_overlap():
    a, b = (Image.new("L", (240, 300), "white") for _ in range(2))
    for im, y in ((a, 0), (b, 90)):
        ImageDraw.Draw(im).rectangle((228, y, 238, y + 80), fill=80)
    assert overlap(a, b, "down") is None


def test_capture_failure_does_not_report_end():
    doc = Document()

    async def missing(after_t):
        return None

    doc.settled_frame = missing
    step = Step([])
    item = {"op": "scan", "x": 320, "y": 320, "dir": "down", "count": 3}
    asyncio.run(doc.scan(doc.task_result, item, doc.picture(), False, step))
    assert not step.results[0]["ok"] and len(doc.sent) == 1
    assert "gap between screenshots 0 and 1" in doc.task_result.scan_info
    assert "end" not in doc.task_result.scan_info
