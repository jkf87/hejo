"""실행 기록: runs/<task_id>/events.jsonl(모든 메시지, 그림은 파일로) + summary.json."""
from __future__ import annotations

import base64
import json
import secrets
import time
from pathlib import Path

from .protocol import runs_dir


def new_task_id() -> str:
    return time.strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(2)


class RunLog:
    def __init__(self, task_id: str, root: Path | None = None):
        self.task_id = task_id
        self.dir = (root or runs_dir()) / task_id
        (self.dir / "frames").mkdir(parents=True, exist_ok=True)
        self._f = open(self.dir / "events.jsonl", "a", encoding="utf-8")

    def save_frame(self, msg: dict) -> str | None:
        b = msg.get("jpeg_b64")
        if not b:
            return None
        p = self.dir / "frames" / f"{int(msg.get('seq', 0)):05d}.jpg"
        if not p.exists():
            p.write_bytes(base64.b64decode(b))
        return str(p)

    def event(self, direction: str, msg: dict):
        rec = dict(msg)
        if "jpeg_b64" in rec:
            rec["jpeg_path"] = self.save_frame(msg)
            rec.pop("jpeg_b64")
        if isinstance(rec.get("browser"), dict):
            # 주소와 탭 제목은 남기지 않는다(TASK_namecheck). 앞인지·자리·탭 수만.
            b = rec["browser"]
            rec["browser"] = {"front": b.get("front"), "rect": b.get("rect"), "tabs": len(b.get("tabs") or [])}
        rec["dir"] = direction
        rec["t_log"] = time.time()
        self._f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        self._f.flush()

    def summary(self, data: dict):
        (self.dir / "summary.json").write_text(json.dumps(data, ensure_ascii=False, indent=1),
                                               encoding="utf-8")

    def close(self):
        self._f.close()
