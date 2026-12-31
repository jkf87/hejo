import asyncio
from playwright.async_api import async_playwright
async def main():
    async with async_playwright() as pw:
        b = await pw.chromium.launch(headless=True)
        p = await (await b.new_context(viewport={"width":1280,"height":720}, locale="ko-KR")).new_page()
        await p.goto("https://price.enuri.com/search?keyword=%EA%B0%A4%EB%9F%AD%EC%8B%9C%20%EB%B2%84%EC%A6%883%20%ED%94%84%EB%A1%9C", timeout=30000)
        await p.wait_for_timeout(2500)
        await p.get_by_text("최저가순", exact=True).first.click()
        await p.wait_for_timeout(3000)
        print(p.url)
        t = await p.evaluate("document.body.innerText")
        i = t.find("30일 내 최저가")
        print(t[i:i+700])
        await b.close()
asyncio.run(main())
