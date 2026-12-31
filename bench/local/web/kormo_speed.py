"""1단계: 그림 한 장(위키백과 첫 화면, T1 첫 관찰)으로 판단 한 번을 10번 잰다."""
import asyncio, json, pathlib, statistics, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
import webcommon as wc
import kormo_run as kr

async def main():
    b = wc.Browser(); await b.start(wc.TASKS["T1"][0])
    shot = await b.shot(); await b.close()
    obs = await observation_text(shot)
    rows = []
    for i in range(10):
        msgs = [{"role": "system", "content": kr.SYSTEM}, {"role": "user", "content": obs}]
        msg, tm = kr.call(msgs, "KORMo-Web-9B", "auto", 4096, {"cache_prompt": False})
        text = kr.restore(msg)
        try: name, args = kr.parse_call(text); act = f"{name} {json.dumps(args, ensure_ascii=False)}"
        except ValueError as e: act = f"PARSE ERR {e}"
        rows.append(tm); print(i, tm, act[:120], flush=True)
        if i == 0: (wc.RES / "speed_first_output.txt").write_text(text)
    for k in ("wall_s", "prompt_ms", "predicted_ms", "prompt_n", "predicted_n"):
        v = [r[k] for r in rows if r[k] is not None]
        print(k, "median", statistics.median(v), "min", min(v), "max", max(v))
    (wc.RES / "speed.json").write_text(json.dumps(rows, indent=1))

async def observation_text(shot):
    class P: url = wc.TASKS["T1"][0]
    class C: pages = [P]
    class B: ctx = C; page = P
    o = await kr.observation(B, shot)
    o[0]["text"] = f"<user_request>\n{wc.TASKS['T1'][1]}\n</user_request>\n" + o[0]["text"]
    return o
asyncio.run(main())
