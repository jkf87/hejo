"""FIX 1: 저장된 궤적을 그대로 다시 보내 걸음마다 새로 읽는 토큰(prompt_n)만 잰다. 출력 1토큰, 브라우저 없음.
python replay_prefill.py <궤적 폴더> <tag> [--keep-images N]"""
import base64, json, pathlib, statistics, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
import webcommon as wc
import kormo_run as kr
d = pathlib.Path(sys.argv[1]); tag = sys.argv[2]
steps = json.load(open(d / "steps.json"))
task = wc.TASKS[d.name.split("_")[0]][1]
def obs(k, with_img):
    t = f"<observation>\nscreen size: 1280 x 720\nCurrent tab: 0\nAvailable tabs:\n- Tab 0 (active): https://x/{k}\n\nurl: https://x/{k}"
    if not with_img: return [{"type": "text", "text": t + "\n</observation>"}]
    png = base64.b64encode((d / f"s{k:02d}.png").read_bytes()).decode()
    return [{"type": "text", "text": t + "\nscreenshot:\n"}, {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{png}"}}, {"type": "text", "text": "\n</observation>"}]
first = obs(0, True); first[0]["text"] = f"<user_request>\n{task}\n</user_request>\n" + first[0]["text"]
msgs = [{"role": "system", "content": kr.SYSTEM}, {"role": "user", "content": first}]
rows = []
for i, s in enumerate(steps):
    if not (d / f"s{i:02d}.png").exists(): break
    msg, tm = kr.call(msgs, "KORMo-Web-9B", "auto", 1)
    rows.append(tm); print(i, tm["prompt_n"], tm["prompt_ms"], flush=True)
    txt = s.get("text") or s.get("think") or s.get("raw") or ""
    msgs.append({"role": "assistant", "content": txt})
    for m in msgs:
        if m["role"] in ("user", "tool") and isinstance(m["content"], list):
            m["content"] = [{"type": "text", "text": "".join(c["text"] for c in m["content"] if c["type"] == "text").replace("screenshot:\n\n</observation>", "screenshot:\n</observation>")}] if "--keep-line" in sys.argv else kr.drop_images(m["content"])
    if not (d / f"s{i+1:02d}.png").exists(): break
    o = obs(i + 1, True); o[0]["text"] = (s.get("feedback") or "Succeed.") + "\n" + o[0]["text"]
    msgs.append({"role": "tool", "content": o})
pn = [r["prompt_n"] for r in rows[1:]]
print(tag, "steps", len(rows), "prompt_n median", statistics.median(pn), "max", max(pn), "prompt_ms median", statistics.median([r["prompt_ms"] for r in rows[1:]]))
(wc.RES / f"prefill_{tag}.json").write_text(json.dumps(rows))
