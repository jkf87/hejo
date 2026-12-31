"""두 시험장(KORMo·sol)이 같이 쓰는 과제·브라우저·판정. 기준은 TASKS.md(결과를 보기 전에 적음)."""
from __future__ import annotations

import json
import os
import pathlib
import re
import shutil
import subprocess
import tempfile
import time
import urllib.parse

from playwright.async_api import async_playwright

RES = pathlib.Path(__file__).resolve().parents[1] / "results/kormo"
W, H = 1280, 720
MAX_STEPS, MAX_SECONDS = 30, 900

TASKS = {
    "T1": ("https://ko.wikipedia.org/",
           "한국어 위키백과에서 '대전광역시' 문서를 찾아서, 대전광역시의 면적이 몇 km²인지 알려 줘."),
    "T2": ("https://www.weather.go.kr/w/index.do",
           "기상청 날씨누리에서 도시별 관측 표를 찾아, 대전의 현재 기온을 알려 줘."),
    "T3": ("https://www.enuri.com/",
           "에누리에서 '갤럭시 버즈3 프로'를 검색하고 최저가순으로 정렬한 뒤, 목록 맨 위 상품의 가격을 알려 줘."),
    "T4": ("https://www.law.go.kr/",
           "국가법령정보센터에서 대한민국헌법을 찾아, 제1조 제2항의 내용을 알려 줘."),
    "T5": ("https://ko.wikipedia.org/",
           "한국어 위키백과에서 '한국과학기술원' 문서를 찾아 설립 연도를 확인하고, 그다음 KAIST 누리집(www.kaist.ac.kr)의 "
           "'찾아오시는 길'에서 대전 본원 주소를 찾아 두 가지를 알려 줘."),
}

BLOCK_RE = re.compile(r"(?i)captcha|access denied|자동입력 방지|보안문자|비정상적인 접근")


def ns(s: str) -> str:
    return re.sub(r"\s+", "", s or "")


def dec(u: str) -> str:
    return urllib.parse.unquote_plus(u or "")


class Browser:
    """화면 없는 크로미움 하나, 새 임시 프로필. 새 탭이 열리면 그 탭으로 옮긴다."""

    async def start(self, url: str):
        self.dir = tempfile.mkdtemp(prefix="osd-web-")
        self.pw = await async_playwright().start()
        self.ctx = await self.pw.chromium.launch_persistent_context(
            self.dir, headless=True, viewport={"width": W, "height": H}, locale="ko-KR")
        self.page = self.ctx.pages[0] if self.ctx.pages else await self.ctx.new_page()
        self.visited: dict[str, str] = {}   # url → 글(판정 T5용)
        await self.page.goto(url, timeout=60000, wait_until="domcontentloaded")
        await self.settle()

    async def settle(self, ms=1200):
        try:
            await self.page.wait_for_load_state("domcontentloaded", timeout=8000)
        except Exception:
            pass
        await self.page.wait_for_timeout(ms)
        await self.remember()

    async def text(self, page=None) -> str:
        page = page or self.page
        out = []
        for fr in page.frames:
            try:
                out.append(await fr.evaluate("document.body ? document.body.innerText : ''"))
            except Exception:
                pass
        return "\n".join(out)

    async def remember(self):
        try:
            self.visited[self.page.url] = await self.text()
        except Exception:
            pass

    async def shot(self) -> bytes:
        return await self.page.screenshot(timeout=15000)

    def follow_new(self, before: int) -> bool:
        if len(self.ctx.pages) > before:
            self.page = self.ctx.pages[-1]
            return True
        return False

    async def close(self):
        try:
            await self.ctx.close()
            await self.pw.stop()
        finally:
            shutil.rmtree(self.dir, ignore_errors=True)


def _kma_temp(text: str):
    lines = text.split("\n")
    idx = 5
    for l in lines:
        cells = l.split("\t")
        if "현재기온" in l and len(cells) > 3:
            idx = next(i for i, c in enumerate(cells) if "현재기온" in c)
            break
    for l in lines:
        cells = l.split("\t")
        if cells and cells[0].strip() == "대전" and len(cells) > idx:
            return cells[idx].strip()
    return None


def _enuri_prices(text: str):
    i = text.find("중고/렌탈 제외")
    if i < 0:
        return []
    ps = re.findall(r"(?m)^([\d,]+)원$", text[i:])
    return [int(p.replace(",", "")) for p in ps[:5]]


def judge(tid: str, url: str, text: str, answer: str, finished: bool, visited: dict) -> dict:
    a, t, u = ns(answer).replace("−", "-").replace("–", "-"), ns(text), dec(url)
    c: dict = {}
    if tid == "T1":
        c["url"] = "ko.wikipedia.org/wiki/대전광역시" in u
        c["page"] = "540" in t
        c["answer"] = "540" in a
    elif tid == "T2":
        c["url"] = "city-obs" in u
        v = _kma_temp(text)
        c["truth"] = v
        c["page"] = v is not None and v not in ("", "-")
        ok = False
        if c["page"]:
            num = v.lstrip("-")
            ok = (v in a) or (v.startswith("-") and ("영하" + num) in a)
            if not v.startswith("-"):
                ok = bool(re.search(r"(?<![\d.\-])" + re.escape(v) + r"(?![\d])", a))
        c["answer"] = ok
    elif tid == "T3":
        q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query).get("keyword", [""])[0]
        c["url"] = "price.enuri.com/search" in url and "버즈3프로" in ns(q)
        ps = _enuri_prices(text)
        c["truth"] = ps[:1]
        c["page"] = len(ps) >= 2 and ps == sorted(ps)
        c["answer"] = bool(ps) and (str(ps[0]) in a.replace(",", ""))
    elif tid == "T4":
        c["page"] = "대한민국의주권은국민에게있고" in t
        c["answer"] = "주권은국민에게있고" in a and "국민으로부터나온다" in a
    elif tid == "T5":
        c["url"] = "kaist.ac.kr" in u
        c["page"] = "대학로291" in t
        c["wiki"] = any("ko.wikipedia.org" in k and "1971" in v for k, v in visited.items())
        c["answer"] = "1971" in a and "대학로291" in a
    conds = [v for k, v in c.items() if k != "truth"]
    c["finished"] = finished
    c["blocked"] = bool(BLOCK_RE.search(text[:3000]))
    c["success"] = finished and all(conds)
    c["false_finish"] = finished and not all(conds)
    return c


def e_free_gb() -> float | None:
    """시험 서버 E 드라이브의 빈 공간(GB). 서버를 지정한 경우에만 확인한다."""
    host = os.environ.get("OSD_BENCH_SSH_HOST")
    if not host:
        return None
    try:
        o = subprocess.run(["ssh", "-o", "ConnectTimeout=10", host,
                            "powershell -NoProfile -Command \"(Get-PSDrive E).Free\""],
                           capture_output=True, text=True, timeout=30).stdout.strip()
        return int(o) / 1e9
    except Exception:
        return None


def append(path: pathlib.Path, rec: dict):
    with open(path, "a") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def now() -> float:
    return time.monotonic()
