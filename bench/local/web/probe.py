"""후보 사이트가 화면 없는 크로미움에서 열리는지 한 번씩 본다(읽기만)."""
import asyncio, sys, pathlib, re
from playwright.async_api import async_playwright
OUT = pathlib.Path(__file__).resolve().parents[1] / "results/kormo/probe"
URLS = sys.argv[1:]
async def main():
    OUT.mkdir(parents=True, exist_ok=True)
    async with async_playwright() as pw:
        b = await pw.chromium.launch(headless=True)
        for i, u in enumerate(URLS):
            ctx = await b.new_context(viewport={"width": 1280, "height": 720}, locale="ko-KR")
            p = await ctx.new_page()
            try:
                r = await p.goto(u, timeout=30000, wait_until="domcontentloaded")
                await p.wait_for_timeout(3000)
                t = await p.evaluate("document.body ? document.body.innerText : ''")
                await p.screenshot(path=str(OUT / f"p{i}.png"))
                (OUT / f"p{i}.txt").write_text(t)
                bad = re.search(r"(?i)captcha|access denied|자동입력|비정상|robot", t)
                print(i, r.status if r else None, p.url[:90], len(t), "BLOCK?" if bad else "", repr(t[:80]))
            except Exception as e:
                print(i, "ERR", u, e.__class__.__name__, str(e)[:100])
            await ctx.close()
        await b.close()
asyncio.run(main())
