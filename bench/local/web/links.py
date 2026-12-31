"""페이지의 링크 중 낱말이 든 것만 뽑는다(읽기만)."""
import asyncio, sys, re
from playwright.async_api import async_playwright
async def main():
    u, pat = sys.argv[1], sys.argv[2]
    async with async_playwright() as pw:
        b = await pw.chromium.launch(headless=True)
        p = await (await b.new_context(viewport={"width":1280,"height":720}, locale="ko-KR")).new_page()
        await p.goto(u, timeout=30000); await p.wait_for_timeout(2500)
        ls = await p.evaluate("[...document.querySelectorAll('a')].map(a=>[a.innerText.trim().replace(/\\s+/g,' '),a.href])")
        seen=set()
        for t,h in ls:
            if re.search(pat, t+" "+h) and (t,h) not in seen:
                seen.add((t,h)); print(t[:40], h[:120])
        await b.close()
asyncio.run(main())
