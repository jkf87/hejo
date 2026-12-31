"""그림 좌표와 정답 목록만으로 원본과 모델에 전달하는 그림에서 보이는 줄을 센다."""
import asyncio
import base64
import io
import json
import random
from pathlib import Path

import pytest
from PIL import Image, ImageChops, ImageDraw, ImageFont

from hejo import server
from hejo.planner import Step, build_prompt
from hejo.runlog import RunLog
from hejo.scan import cover, overlap, read_band
from hejo.server import Brain, Limits, Task

FIXTURES = Path(__file__).parent / "fixtures" / "count"
FINDER = json.loads((FIXTURES / "finder.json").read_text(encoding="utf-8"))


def picture(im, seq, path=None):
    buf = io.BytesIO()
    im.save(buf, "PNG")
    frame = dict(seq=seq, w=im.width, h=im.height, jpeg_b64=base64.b64encode(buf.getvalue()).decode())
    if path:
        path.write_bytes(buf.getvalue())
        frame["path"] = str(path)
    return frame


def replay(frames, direction, log=None, *, moved=False, budget=20):
    """저장된 그림만 읽는다. 마지막 장을 되풀이해 끝 판정도 확인한다."""
    brain = Brain(None, Limits(max_actions=budget))
    task = Task("test", "read", "", log)
    snapshots = iter((frames if moved else frames[1:]) + [frames[-1]])

    async def settled(after):
        return next(snapshots)

    async def send(task, items):
        task.actions += 1
        return [{"ok": True}]

    brain.settled_frame = settled
    brain.send_actions = send
    item = dict(op="scan", dir=direction, count=8, x=200, y=150)
    asyncio.run(brain.scan(task, item, frames[0], moved, Step([])))
    return task


@pytest.mark.parametrize("num,run", [
    pytest.param(num, run, id=f"{num}-r{run['rep']}-{run['step']}-{run['direction']}")
    for num, case in FINDER.items() for run in case["scans"]
])
def test_terra_finder(tmp_path, num, run):
    # scan1의 task_0021~23_r{rep}에서 창 좌상단 (-3,-1)부터 744×568을 잘라 1/2로 축소.
    # step에서 본 마지막 그림과 다음 호출에 간 세 장이다. 동일한 그림은 한 번만 보관한다.
    case = FINDER[num]
    raw = [Image.open(FIXTURES / name).convert("RGB") for name in run["frames"]]
    frames = [picture(im, i, tmp_path / f"{i}.png") for i, im in enumerate(raw)]
    task = replay(frames, run["direction"])
    assert "Reached the end" in task.scan_info and "gap" not in task.scan_info
    assert "Dark bands" in build_prompt("read", 372, 284, [], ctx={"scan": task.scan_info})
    views = [raw[0]] + [Image.open(f["path"]).convert("RGB") for f in task.pending]
    assert len(views) == 4
    # 작업 기록의 이동 px와 실제 그림에서 읽은 이름·종류 글자 범위. 제품의 경계 추정과 독립적이다.
    offsets = [0, 144, 432, 726] if run["direction"] == "down" else [726, 582, 294, 0]
    counts = [0] * len(case["items"])
    bright_apps = 0
    for frame, im, view, offset in zip(frames, raw, views, offsets):
        assert Path(frame["path"]).read_bytes() == base64.b64decode(frame["jpeg_b64"])
        box = ImageChops.difference(im, view).getbbox()
        if box:
            assert 106 <= box[0] < box[2] <= 360 and 45 <= box[1] < box[3] <= 256
        for i, item in enumerate(case["items"]):
            y = 24 + 35 * i - offset
            if not (0 <= y and y + 13 <= 422):
                continue  # 이름이나 종류가 잘렸다
            row = (122, 45 + y // 2, 344, 45 + (y + 14) // 2)
            if view.crop(row).tobytes() == im.crop(row).tobytes():
                counts[i] += 1
                bright_apps += item.endswith("/앱")
            else:
                # 이름과 종류가 모두 가려져야 한다. 경계선 한 픽셀은 피한다.
                mid = 45 + (y + 6) // 2
                assert all(max(view.getpixel((x, mid))) < 80 for x in (130, 335))
    assert counts == [1] * 32
    assert bright_apps == case["app_count"]


def document(kind, height, n):
    """서로 다른 이름·종류·문단 폭. 행의 실제 글자 범위는 그릴 때 따로 기록한다."""
    dark = kind == "chat"
    bg, fg = ("#16212c", "white") if dark else ("white", "#191922")
    page = Image.new("RGB", (320, n * 50), bg)
    draw = ImageDraw.Draw(page)
    font = ImageFont.load_default(size=15)
    rows, y = [], 0
    for i in range(n):
        pitch = [23, 39, 26, 46, 34][i % 5] if kind in ("variable", "chat") else 28
        if kind == "list":
            draw.line((0, y, 319, y), fill="#dddddd")
            label = ("App", "File", "Folder")[i % 3]
            draw.text((255, y + 4), label, fill=fg, font=font)
        text = f"{i:03d} " + ("Message " if dark else "Report ") * (1 + i % 4)
        x = 12 if not dark or i % 2 else 65
        draw.text((x, y + 4), text, fill=fg, font=font)
        _, top, _, bottom = draw.textbbox((x, y + 4), text, font=font)
        if kind == "list":
            _, start, _, end = draw.textbbox((255, y + 4), label, font=font)
            top, bottom = min(top, start), max(bottom, end)
        rows.append((top, bottom))
        y += pitch
    page = page.crop((0, 0, 320, y))
    shell = Image.new("RGB", (560, height + 90), "#bec7cd")
    draw = ImageDraw.Draw(shell)
    for i in range(20):
        draw.text((4, i * 24), f"Sidebar {i}", font=font, fill="black")
    draw.text((160, 10), "Static title", font=font, fill="black")
    draw.text((462, 60), "Other app", font=font, fill="black")

    def frame(pos):
        im = shell.copy()
        im.paste(page.crop((0, pos, 320, pos + height)), (125, 40))
        return im

    return rows, frame, page.height - height


@pytest.mark.parametrize("kind,height,n,step", [
    ("list", 271, 36, 143), ("text", 452, 90, 301), ("small", 122, 28, 67),
    ("variable", 253, 36, 124), ("chat", 234, 40, 128),
])
@pytest.mark.parametrize("direction", ["down", "up"])
def test_each_line_once(kind, height, n, step, direction):
    rows, frame, last = document(kind, height, n)
    offsets = list(range(0, last, step)) + [last]
    if direction == "up":
        offsets.reverse()
    before, after = [0] * n, [0] * n
    prev = None
    for pos in offsets:
        raw = frame(pos)
        curr = raw.convert("L")
        view = raw.copy()
        if prev:
            match = overlap(prev, curr, direction)
            assert match and match.shift == abs(pos - prev_pos)
            band = read_band(prev, curr, match, direction)
            assert band and 125 <= band[0] < band[2] <= 445 and 40 <= band[1] < band[3] <= 40 + height
            cover(view, band, direction)
        prev, prev_pos = curr, pos
        for i, (top, bottom) in enumerate(rows):
            if pos <= top and bottom <= pos + height:
                before[i] += 1
                box = (125, 40 + top - pos, 445, 40 + bottom - pos)
                after[i] += raw.crop(box).tobytes() == view.crop(box).tobytes()
    assert max(before) >= 2
    assert after == [1] * n, [(i, c) for i, c in enumerate(after) if c != 1]


def test_only_numbers_changed_at_boundary():
    # 4줄 간격으로 이동하면 번호만 바뀐다. 번호보다 위로 2px 더 올라온 획까지 이미 읽었다.
    rows, frame, _ = document("text", 211, 40)
    a, b = (frame(y).convert("L") for y in (171, 59))
    match = overlap(a, b, "up")
    assert match.shift == 112
    left, top, right, _ = read_band(a, b, match, "up")
    assert top <= 40 + rows[6][0] - 59
    assert left < match.box[0] and right > match.box[2] + 100


def test_no_blank_line_does_not_cover_continuous_picture():
    page = Image.frombytes("L", (160, 340), random.Random(91).randbytes(160 * 340))
    a, b = (page.crop((0, pos, 160, pos + 230)) for pos in (0, 110))
    match = overlap(a, b, "down")
    assert match.shift == 110
    assert read_band(a, b, match, "down") is None


@pytest.mark.parametrize("direction", ["down", "up"])
def test_blink_below_window_does_not_extend_band(direction):
    _, frame, _ = document("list", 271, 36)
    positions = (0, 143) if direction == "down" else (143, 0)
    a, b = (frame(pos).convert("L") for pos in positions)
    ImageDraw.Draw(b).rectangle((222, 325, 223, 327), fill="black")
    match = overlap(a, b, direction)
    assert match.box[3] > 311
    assert read_band(a, b, match, direction)[3] <= 311


def test_gap_keeps_only_unverified_shot_raw(tmp_path):
    _, frame, _ = document("chat", 234, 40)
    frames = [picture(frame(pos), i, tmp_path / f"{i}.png") for i, pos in enumerate([0, 128, 700])]
    task = replay(frames, "down", budget=2)
    assert "Possible gap between screenshots 1 and 2." in task.scan_info
    first, last = task.pending
    assert first["path"] != frames[1]["path"]
    assert last["path"] == frames[2]["path"]
    assert not (tmp_path / "2_read.png").exists()


def test_unseen_baseline_does_not_hide_first_new_picture(tmp_path):
    _, frame, _ = document("chat", 234, 40)
    frames = [picture(frame(pos), i, tmp_path / f"{i}.png") for i, pos in enumerate([0, 128, 256])]
    task = replay(frames, "down", moved=True)
    first, last = task.pending
    assert first["path"] == frames[1]["path"]
    assert last["path"] != frames[2]["path"]


def test_inline_borrowed_scan_and_next_scan_at_end(monkeypatch, tmp_path):
    """시험 틀이 빌리는 메서드와 동기 to_thread만으로 경로를 돌려받는다."""
    _, frame, _ = document("chat", 234, 40)
    first, last = [picture(frame(pos), i, tmp_path / f"{i}.png") for i, pos in enumerate([128, 0])]

    class Inline:
        @staticmethod
        async def to_thread(fn, *args):
            return fn(*args)

    class Trial:
        limits = Limits()
        locked = False
        _scan_scroll = Brain._scan_scroll

        async def settled_frame(self, after):
            return last

        async def send_actions(self, task, items):
            return [{"ok": True}]

        def _log(self, direction, msg):
            pass

    monkeypatch.setattr(server, "asyncio", Inline)
    task = Task("test", "read", "", None)
    item = dict(op="scan", dir="up", count=3, x=200, y=150)
    trial = Trial()

    def run_scan(base):
        scan = Brain.scan(trial, task, item, base, False, Step([]))
        with pytest.raises(StopIteration):
            scan.send(None)

    run_scan(first)
    assert task.pending[-1]["path"] != last["path"]
    assert task.pending[-1]["jpeg_b64"] == last["jpeg_b64"]
    run_scan(task.pending[-1])
    assert "already at the end" in task.scan_info and "Dark bands" not in task.scan_info
    assert task.pending[-1]["path"] == last["path"]


def test_logged_capture_stays_raw_and_planner_gets_separate_view(tmp_path):
    log = RunLog("count", tmp_path)
    _, frame, _ = document("list", 271, 36)
    frames = [picture(frame(pos), i) for i, pos in enumerate([0, 143, 280])]
    paths = []

    class Planner:
        def plan(self, text, pictures, w, h, history, ctx=None):
            assert "Dark bands" in ctx["scan"]
            paths.extend(pictures)
            return [{"op": "stop", "ok": True, "answer": ""}], [""], "", {}, 0

    try:
        for fr in frames:
            fr["path"] = str(tmp_path / "untrusted.png")
            log.event("in", fr)
        task = replay(frames, "down", log)
        assert "Reached the end" in task.scan_info
        assert [f["jpeg_b64"] for f in task.pending] == [f["jpeg_b64"] for f in frames[1:]]
        assert asyncio.run(Brain(None).loop(task, Planner()))[0]
        assert len(paths) == 2
        for fr, path in zip(frames[1:], paths):
            raw = Path(log.save_frame(fr))
            assert raw.read_bytes() == base64.b64decode(fr["jpeg_b64"])
            assert Path(path).parent == raw.parent
            assert Path(path).read_bytes() != raw.read_bytes()
            assert ImageChops.difference(Image.open(path), Image.open(raw)).getbbox()
        assert not (tmp_path / "untrusted_read.png").exists()
    finally:
        log.close()
