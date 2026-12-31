"""TASK_box 정확도 시험 페이지 5장: 직접 만든 HTML(지어낸 내용) → 화면 없는 브라우저로 1470x956(배율 2) 캡처 →
앱과 같은 크기(1056x687)·JPEG 70 으로 줄임. 목표 글상자는 DOM 에서 잰다(글이면 글줄 둘레, 덩어리면 그 둘레).

uv run --project brain python bench/box/make_pages.py   → bench/box/out/page{N}.jpg, truth.json
"""
import json
import pathlib
import subprocess
import sys

from PIL import Image

HERE = pathlib.Path(__file__).parent
OUT = HERE / "out"
SHELL = next(pathlib.Path.home().glob("Library/Caches/ms-playwright/chromium_headless_shell-*/chrome-headless-shell-mac-arm64/chrome-headless-shell"))
VW, VH, FW, FH = 1470, 956, 1056, 687

CSS = """
body{font-family:-apple-system,'Apple SD Gothic Neo',sans-serif;margin:0;background:#fafafa;color:#222}
main{max-width:920px;margin:24px auto;padding:0 28px;background:#fff;box-shadow:0 1px 4px #0002;min-height:900px}
h1{font-size:30px;margin:18px 0 8px} h2{font-size:22px;margin:22px 0 8px} p{font-size:16px;line-height:1.65;margin:8px 0}
table{border-collapse:collapse;font-size:15px;margin:10px 0} td,th{border:1px solid #ccc;padding:6px 12px;text-align:left}
th{background:#f0f0f0} .note{border-left:4px solid #4a8;background:#eef8f2;padding:10px 14px;font-size:15px}
.cards{display:flex;gap:14px;flex-wrap:wrap} .card{border:1px solid #ddd;border-radius:10px;padding:12px;width:190px;font-size:14px}
.price{font-size:20px;font-weight:700} .badge{display:inline-block;background:#e33;color:#fff;border-radius:6px;padding:1px 7px;font-size:12px}
figure{margin:12px 0} figcaption{font-size:14px;color:#555;margin-top:6px} nav{font-size:14px;color:#06c}
ol li{font-size:16px;line-height:1.7}
"""

LOREM = ("작은 모델을 여러 개 묶어 쓰는 방식은 계산량을 줄이면서도 품질을 지킨다는 장점이 있다. 다만 묶는 방법에 따라 지연 시간이 "
         "크게 달라지고, 메모리를 얼마나 쓰는지도 함께 봐야 한다. 이 글은 지어낸 예시로, 실제 제품과 관계가 없다.")

PAGES = [
    # 1. 글 페이지: 문장 하나, 소제목
    ("글", f"""<nav>홈 › 연구 노트 › 2026</nav><h1>긴 문맥을 싸게 읽는 세 가지 방법</h1>
<p>{LOREM}</p><p>{LOREM}</p>
<p>첫째 방법은 일부 층만 전체를 보게 하는 것이다. <span data-t="s1">슬라이딩 윈도를 쓰는 층과 전체 어텐션 층을 4대 1로 섞으면 메모리가 절반 아래로 줄었다.</span> 나머지 층은 가까운 글자만 본다.</p>
<h2 data-t="h2">둘째 방법: 상태를 들고 다니는 층</h2><p>{LOREM}</p><p>{LOREM}</p>""",
     [("s1", "‘슬라이딩 윈도’가 나오는 문장에 빨간 테두리 둘러 줘"), ("h2", "‘둘째 방법’ 소제목 표시해 줘")]),
    # 2. 표
    ("표", """<h1>모델 비교표(지어낸 숫자)</h1><p>같은 문제집 120문항으로 잰 값이다. 높을수록 좋다.</p>
<table><tr><th>모델</th><th>정답률</th><th>지연(초)</th><th>메모리(GB)</th></tr>
<tr><td>모델 A</td><td>61.2</td><td>3.1</td><td>14</td></tr><tr><td>모델 B</td><td>66.8</td><td>4.0</td><td>22</td></tr>
<tr data-t="row"><td>모델 C</td><td>71.5</td><td>5.2</td><td>31</td></tr><tr><td>모델 D</td><td data-t="cell">78.9</td><td>9.8</td><td>48</td></tr>
<tr><td>모델 E</td><td>58.4</td><td>2.2</td><td>9</td></tr></table>
<p>표 아래 설명: 지연은 한 문항에 걸린 시간의 가운데 값이다. 메모리는 가장 많이 쓴 순간의 값이다.</p>""",
     [("row", "표에서 ‘모델 C’ 줄에 테두리 둘러 줘"), ("cell", "정답률이 가장 높은 칸 어디 있어?")]),
    # 3. 그림 + 캡션
    ("그림", """<h1>층 수에 따른 정확도</h1><p>아래 그림은 층을 늘리며 잰 정답률이다(지어낸 값).</p>
<figure><svg data-t="fig" width="520" height="260" style="background:#f6f8fb;border:1px solid #dde">
<rect x="40" y="170" width="60" height="70" fill="#7aa7e8"/><rect x="130" y="130" width="60" height="110" fill="#7aa7e8"/>
<rect x="220" y="90" width="60" height="150" fill="#7aa7e8"/><rect x="310" y="60" width="60" height="180" fill="#3b78d8"/>
<rect x="400" y="75" width="60" height="165" fill="#7aa7e8"/><line x1="30" y1="240" x2="500" y2="240" stroke="#555"/></svg>
<figcaption data-t="cap">그림 1. 층을 32개로 늘렸을 때 정답률이 가장 높았고, 40개에서는 조금 떨어졌다.</figcaption></figure>
<p>그림 오른쪽 끝 막대는 40층이다. 층이 많을수록 늘 좋은 것은 아니다.</p>""",
     [("fig", "막대그래프에 동그라미 쳐 줘"), ("cap", "그림 설명 글 강조해 줘")]),
    # 4. 상품 카드
    ("카드", """<h1>무선 키보드 가격(지어낸 가게)</h1><p>낮은 가격순으로 보기 전 화면이다.</p><div class="cards">
<div class="card"><b>바람문구</b><div class="price">42,000원</div>배송비 3,000원</div>
<div class="card" data-t="card"><b>소나무상회</b><div class="price">36,500원</div><span class="badge" data-t="badge">무료배송</span></div>
<div class="card"><b>달빛마켓</b><div class="price">39,900원</div>배송비 2,500원</div>
<div class="card"><b>푸른가게</b><div class="price">44,000원</div>배송비 무료 조건 5만 원</div></div>
<p style="margin-top:24px">가격은 오늘 오전 열 시 기준이다. 카드 색이 같아도 판매처가 다르다.</p>""",
     [("card", "제일 싼 상품 표시해 줘"), ("badge", "‘무료배송’ 딱지 어디 있어?")]),
    # 5. 목록 + 알림 상자
    ("목록", f"""<h1>모임 준비 순서</h1><p>{LOREM}</p><ol>
<li>장소를 정하고 예약 번호를 받는다.</li><li>참석자에게 시간과 장소를 알린다.</li>
<li data-t="li">간식은 사람 수보다 두 개 더 준비하고, 남으면 다음 모임에 쓴다.</li><li>끝나면 쓴 돈을 정리해 나눈다.</li></ol>
<div class="note" data-t="note">알림: 예약은 모임 사흘 전까지 바꿀 수 있다. 그 뒤에는 위약금이 붙는다.</div><p>{LOREM}</p>""",
     [("li", "간식 이야기 있는 줄에 빨간 테두리"), ("note", "알림 상자 마크업 해 줘")]),
]

JS = """<script>window.addEventListener('load',()=>{const out={};document.querySelectorAll('[data-t]').forEach(e=>{
let rs=[];const tag=e.tagName.toLowerCase();
if(['span','h2','figcaption','li','td'].includes(tag)){const r=document.createRange();r.selectNodeContents(e);rs=[...r.getClientRects()].filter(x=>x.width>1&&x.height>1);}
if(!rs.length)rs=[e.getBoundingClientRect()];
const b={x:Math.min(...rs.map(r=>r.left)),y:Math.min(...rs.map(r=>r.top)),x2:Math.max(...rs.map(r=>r.right)),y2:Math.max(...rs.map(r=>r.bottom))};
out[e.dataset.t]=b;});const p=document.createElement('pre');p.id='rects';p.textContent=JSON.stringify(out);p.style.display='none';document.body.appendChild(p);});</script>"""


def shell(args):
    return subprocess.run([str(SHELL), "--headless", "--hide-scrollbars", "--disable-gpu", f"--window-size={VW},{VH}",
                           "--user-data-dir=" + str(OUT / "profile"), *args], capture_output=True, text=True, timeout=60)


def main():
    OUT.mkdir(exist_ok=True)
    truth = {}
    k = FW / VW
    for i, (name, body, targets) in enumerate(PAGES, 1):
        html = OUT / f"page{i}.html"
        html.write_text(f"<!doctype html><meta charset=utf-8><style>{CSS}</style><main>{body}</main>{JS}", encoding="utf-8")
        png = OUT / f"page{i}_2x.png"
        shell(["--force-device-scale-factor=2", f"--screenshot={png}", html.as_uri()])
        dom = shell(["--virtual-time-budget=2000", "--dump-dom", html.as_uri()]).stdout
        rects = json.loads(dom.split('<pre id="rects" style="display: none;">')[1].split("</pre>")[0])
        img = Image.open(png).convert("RGB").resize((FW, FH), Image.LANCZOS)
        img.save(OUT / f"page{i}.jpg", "JPEG", quality=70)
        truth[f"page{i}"] = {"name": name, "targets": [
            {"id": t, "say": say, "box": [round(rects[t]["x"] * k, 1), round(rects[t]["y"] * k, 1),
                                          round(rects[t]["x2"] * k, 1), round(rects[t]["y2"] * k, 1)]} for t, say in targets]}
        print(name, img.size, {t: truth[f'page{i}']['targets'][j]['box'] for j, (t, _) in enumerate(targets)})
    (OUT / "truth.json").write_text(json.dumps(truth, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    sys.exit(main())
