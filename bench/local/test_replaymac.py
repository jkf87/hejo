"""ReplayMac 상태 기계 시험(모델 없이, 정해 둔 묶음으로)."""
import asyncio, os, pathlib, sys, tempfile
sys.path.insert(0, str(pathlib.Path(__file__).parent))
import e2e
from hejo import planner as P

def C(x, y): return {"op": "click", "x": x, "y": y, "button": "left", "count": 1}
SCRIPTS = {
 "calc": [[C(431, 413), {"op": "press", "key": "1"}, {"op": "press", "key": "2"}, {"op": "press", "key": "3"}, C(490, 443)],
          [{"op": "text", "text": "45"}, C(490, 533)], [{"op": "stop", "ok": True, "answer": "5,535"}]],
 "write": [[{"op": "open_app", "name": "TextEdit"}], [C(418, 329), {"op": "text", "text": "가\n나\n다"}],
           [{"op": "stop", "ok": True, "answer": "썼어요"}]],
}
class Fake:
    def __init__(self, scene): self.s, self.i, self.frames = SCRIPTS[scene], 0, []
    def plan(self, text, frame_path, w, h, history, ctx=None):
        self.frames.append(frame_path); b = self.s[min(self.i, len(self.s) - 1)]; self.i += 1
        return [dict(x) for x in b], [""] * len(b), "", {}, 1, ""
    def close(self): pass
for scene in ("calc", "write"):
    d = pathlib.Path(tempfile.mkdtemp(prefix="osdw6t", dir="/tmp"))
    os.environ["HEJO_SOCK"] = str(d / "a.sock"); os.environ["HEJO_RUNS"] = str(d / "runs")
    f = Fake(scene); P.CodexPlanner = lambda backend=None, f=f: f
    r = asyncio.run(e2e.one(scene, d / "runs"))
    print(scene, r["success"], r["state"], r["answer"], r["error"])
    from PIL import Image
    Image.open(f.frames[-1]).save(f"/private/tmp/claude-501/s/152238990094/scratchpad/rm_{scene}.jpg")
