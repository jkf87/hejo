"""FIX 4: 그림 토큰 비교. build = 다섯 사이트에서 누를 자리 20개(화면 + 상자) 저장. run = 첫 걸음 형식으로 누르게 해 상자 안인지 센다.
build: 브라우저 하나. run: 서버만(브라우저 없음)."""
import asyncio, base64, json, pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
import webcommon as wc
D = wc.RES / "ground"
TARGETS = [
 ("https://ko.wikipedia.org/wiki/대전광역시", ["역사", "지리", "행정 구역", "교통", "교육"]),
 ("https://www.weather.go.kr/w/index.do", ["현재날씨", "특보·예보", "위험기상", "기후·기상"]),
 ("https://www.enuri.com/", ["가전/TV", "컴퓨터", "로그인"]),
 ("https://www.law.go.kr/", ["법령", "행정규칙", "자치법규", "판례"]),
 ("https://www.kaist.ac.kr/kr/", ["설립이념", "학교현황", "조직안내", "역사"]),
 ("https://ko.wikipedia.org/wiki/한국과학기술원", ["연혁", "사건 사고", "역대 총장", "특징", "위상"]),
 ("https://www.weather.go.kr/w/index.do", ["수치일기도", "기후", "설정"]),
 ("https://price.enuri.com/search?keyword=%EA%B0%A4%EB%9F%AD%EC%8B%9C%20%EB%B2%84%EC%A6%883%20%ED%94%84%EB%A1%9C", ["최저가순", "최고가순", "신상품순", "리뷰 많은순"]),
]
async def build():
    D.mkdir(parents=True, exist_ok=True); out = []
    for url, names in TARGETS:
        b = wc.Browser(); await b.start(url)
        for n in names:
            loc = b.page.get_by_text(n, exact=True)
            box = None
            for i in range(await loc.count()):
                bb = await loc.nth(i).bounding_box()
                if bb and bb["width"] > 3 and 0 <= bb["y"] and bb["y"] + bb["height"] <= wc.H and await loc.nth(i).is_visible():
                    box = bb; break
            if box: out.append({"url": url, "name": n, "box": box, "img": f"g{len(out):02d}.png"})
            if box: (D / out[-1]["img"]).write_bytes(await b.shot())
        await b.close()
    (D / "targets.json").write_text(json.dumps(out[:20], ensure_ascii=False, indent=1)); print(len(out), "targets")
def run(tag):
    import kormo_run as kr
    T = json.loads((D / "targets.json").read_text()); res = []
    for t in T:
        png = base64.b64encode((D / t["img"]).read_bytes()).decode()
        o = [{"type": "text", "text": f"<user_request>\n화면에 보이는 '{t['name']}' 메뉴(링크)를 눌러 줘.\n</user_request>\n<observation>\nscreen size: {wc.W} x {wc.H}\nCurrent tab: 0\nAvailable tabs:\n- Tab 0 (active): {t['url']}\n\nurl: {t['url']}\nscreenshot:\n"},
             {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{png}"}}, {"type": "text", "text": "\n</observation>"}]
        msg, tm = kr.call([{"role": "system", "content": kr.SYSTEM}, {"role": "user", "content": o}], "KORMo-Web-9B", "auto", 4096, {"cache_prompt": False})
        try: name, a = kr.parse_call(kr.restore(msg))
        except ValueError as e: name, a = "PARSE", {}
        bx = t["box"]; ok = False
        if name in ("click", "double_click") :
            x, y = a["x"] / 1000 * wc.W, a["y"] / 1000 * wc.H
            ok = bx["x"] - 4 <= x <= bx["x"] + bx["width"] + 4 and bx["y"] - 4 <= y <= bx["y"] + bx["height"] + 4
        res.append({"name": t["name"], "act": name, "args": a, "ok": ok, **tm}); print(t["name"], name, a, ok, tm["wall_s"], tm["prompt_n"], flush=True)
    (D / f"run_{tag}.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))
    print(tag, "hits", sum(r["ok"] for r in res), "/", len(res))
if __name__ == "__main__":
    asyncio.run(build()) if sys.argv[1] == "build" else run(sys.argv[2])
