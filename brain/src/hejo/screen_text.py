"""Optional, local OCR for a planner's single screenshots. No files or logs."""
from __future__ import annotations

from contextlib import suppress
import json
import os
from pathlib import Path
import re
import select
import subprocess
import sys
import time

HELPER = Path(__file__).resolve().parents[2] / "build" / "screen-text"
TIMEOUT = 1.5
MAX_CHARS = 1600
_MAX_REPLY = 1024 * 1024


def keep(text: str, confidence: float, height: int) -> bool:
    # Tiny labels sometimes get a perfect score. Missing underscores also
    # produce confident but misleading two-word identifiers. Never guess a fix.
    return (confidence == 1.0 and height >= 15 and len(text) >= 2
            and text.isprintable() and any(c.isalnum() for c in text)
            and not re.search(r"\s_|_\s|\w\s+\(\)", text)
            and not re.fullmatch(r"[a-z]+ [a-z]+(?:\(\))?", text))


def format_lines(lines: list[dict]) -> str:
    """Group nearby baselines, order each row left to right, keep whole labels."""
    boxes = []
    for line in lines:
        text = " ".join(line["text"].split())
        h = line["h"]
        if keep(text, line["conf"], h):
            boxes.append((line["y"] + h / 2, line["x"], h, text))
    rows = []
    for cy, x, h, text in sorted(boxes):
        if not rows or cy - top > min(h, first_h) * 0.45:
            rows.append([])
            top, first_h = cy, h
        rows[-1].append((x, text))
    result = []
    used = 0
    for row in rows:
        cells = []
        for _, text in sorted(row):
            cost = len(text) + (3 if cells else int(bool(result)))
            if used + cost <= MAX_CHARS:
                cells.append(text)
                used += cost
        if cells:
            result.append(" | ".join(cells))
    return "\n".join(result)


class ScreenText:
    """One lazy helper per planner. A failed exchange invalidates the pipe."""

    def __init__(self):
        self._proc = None

    def for_frames(self, frames: list[str], scan: str = "") -> str:
        if (os.getenv("HEJO_SCREEN_TEXT") != "1" or scan or len(frames) != 1
                or sys.platform != "darwin"):
            return ""
        try:
            # A one-frame scan can also contain a masked copy.
            if str(frames[0]).endswith("_read.png"):
                return ""
            return format_lines(self._recognize(frames[0]))
        except Exception:
            # Missing helper, bad image, failed Vision request, timeout or
            # malformed output must never turn into a failed planner turn.
            self.close()
            return ""

    def _recognize(self, path: str) -> list[dict]:
        deadline = time.monotonic() + TIMEOUT
        if self._proc is None:
            self._proc = subprocess.Popen([HELPER], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                          stderr=subprocess.DEVNULL, bufsize=0)
            os.set_blocking(self._proc.stdin.fileno(), False)
        proc = self._proc
        request = (json.dumps(os.fspath(path)) + "\n").encode()
        if proc.stdin.write(request) != len(request):
            raise OSError("short OCR request")
        # readline() after select can hang on a partial line. Bound the entire
        # response, including the case of a helper that stops mid-JSON.
        reply = bytearray()
        while len(reply) < _MAX_REPLY:
            left = deadline - time.monotonic()
            if left <= 0 or not select.select([proc.stdout], [], [], left)[0]:
                raise TimeoutError
            chunk = os.read(proc.stdout.fileno(), 65536)
            if not chunk:
                raise EOFError
            reply.extend(chunk)
            if reply.endswith(b"\n"):
                lines = json.loads(reply)
                if not isinstance(lines, list):
                    raise ValueError("OCR failed")
                return lines
        raise ValueError("oversize OCR response")

    def close(self):
        proc, self._proc = self._proc, None
        if proc is not None:
            with suppress(OSError):
                proc.kill()
            with suppress(OSError):
                proc.stdin.close()
                proc.stdout.close()
            with suppress(OSError, subprocess.TimeoutExpired):
                proc.wait(timeout=0.1)
