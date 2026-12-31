"""Holo4 플래너(로컬 모드): 좌표 바꾸기, 그림 묶어 빼기, 도구 → 동작."""
import os

from hejo import holo


def _img(n):
    return [{"role": "user", "content": [{"type": "image_url", "image_url": {"url": "x"}}]} for _ in range(n)]


def _kept(m):
    return "".join("I" if x["content"][0]["type"] == "image_url" else "." for x in m)


def test_to_item_scales_0_1000():
    assert holo.to_item("click", {"x": 500, "y": 250}, 1000, 600) == {"op": "click", "x": 500, "y": 150, "button": "left", "count": 1}
    assert holo.to_item("answer", {"content": "5,535"}, 10, 10) == {"op": "stop", "ok": True, "answer": "5,535"}
    assert holo.to_item("hotkey", {"keys": ["command", "n"]}, 10, 10) == {"op": "hotkey", "keys": ["cmd", "n"]}


def test_trim_batch_keeps_at_most_three(monkeypatch):
    monkeypatch.setenv("HEJO_HOLO_EVICT", "batch")
    m = []
    seen = []
    for _ in range(6):
        m += _img(1)
        holo.trim_images(m, 3)
        seen.append(_kept(m))
    assert seen == ["I", "II", "III", "..II", "..III", "....II"]


def test_trim_plain(monkeypatch):
    monkeypatch.setenv("HEJO_HOLO_EVICT", "plain")
    m = _img(5)
    holo.trim_images(m, 3)
    assert _kept(m) == "..III"
