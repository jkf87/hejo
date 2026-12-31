"""계산기 표시값 읽기 시험. 정답은 눈으로 확인한 프레임(고정 자료는 계산기 창만 잘라 둔 것). 실제 화면 조작 없음."""
import pathlib, sys
B = pathlib.Path(__file__).resolve().parents[1]; sys.path.insert(0, str(B))
if not (B / "tests/fixtures/calc/n225_e339.png").is_file():
    reason = "공개본에서 제외한 측정 도구나 화면 자료가 없습니다."
    if __name__ == "__main__":
        print("SKIP", reason)
        sys.exit(0)
    import pytest
    pytest.skip(reason, allow_module_level=True)
import numpy as np
from PIL import Image
import calcread as C
F = B / "tests/fixtures/calc"; sys.path.insert(0, str(B / "tests"))
def expect(c, m):
    print(("ok   " if c else "FAIL ") + m)
    if not c: sys.exit(1)
def val(p): r = C.read_calc(p); return r["value"], r["status"], r

# 1) 눈으로 확인한 정답
for name, want in [("zero_4699", "0"), ("zero_0613", "0"), ("n5535_b75f", "5,535"), ("n225_e339", "225")]:
    v, st, r = val(F / f"{name}.png"); expect(v == want and st == "ok", f"{name} → {want} (읽음 {v!r}: {r['reason']})")
# 2) 계산기가 없는 프레임 → None
for name in ("none_wallpaper_46f1", "none_settings_86f6"):
    v, st, r = val(F / f"{name}.png"); expect(v is None and st == "no_calc", f"{name} → None ({r['reason']})")
# 3) 식 줄(123×45)은 결과로 읽지 않는다: b75f 창에는 식 줄이 있고 결과는 5,535
v, _, r = val(F / "n5535_b75f.png"); expect(v == "5,535" and "×" not in r["detail"].get("ocr_text", ""), "식 줄을 건너뛰고 표시 줄만 읽음")
# 4) 창 위치·프레임 크기가 달라도 된다: 큰 바탕(1056x687, 1056x594)에 다른 자리로 붙이고 크기도 바꿈
rng = np.random.default_rng(1)
def canvas(w, h, name, pos, scale=1.0):
    bg = Image.fromarray((rng.integers(60, 200, (h, w, 3))).astype(np.uint8)).convert("RGB")   # 잡음 바탕(주황 섞임 가능)
    win = Image.open(F / f"{name}.png").convert("RGB")
    if scale != 1.0: win = win.resize((round(win.width * scale), round(win.height * scale)), Image.LANCZOS)
    bg.paste(win, pos); return bg
import tempfile
tmp = pathlib.Path(tempfile.mkdtemp())
for (w, h, pos, sc, name, want) in [(1056, 687, (700, 40), 1.0, "zero_4699", "0"), (1056, 594, (30, 200), 1.0, "zero_0613", "0"),
                                    (1056, 594, (500, 10), 1.0, "n225_e339", "225"), (1056, 687, (300, 300), 1.0, "n5535_b75f", "5,535"),
                                    (1056, 594, (100, 50), 0.9, "zero_4699", "0")]:
    p = tmp / "c.png"; canvas(w, h, name, pos, sc).save(p); v, st, r = val(p)
    expect(v == want, f"{w}x{h} 위치{pos} 크기x{sc} {name} → {want} (읽음 {v!r}: {r['reason'][:50]})")
# 5) 뒤쪽 창의 숫자를 고르지 않는다: 계산기 창 밖에 크고 흰 숫자 "5535"를 그려도 표시값 0
from PIL import ImageDraw, ImageFont
img = canvas(1056, 687, "zero_4699", (700, 40)); dr = ImageDraw.Draw(img)
try: font = ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", 60)
except OSError: font = None
dr.text((100, 100), "5535", fill=(255, 255, 255), font=font); p = tmp / "d.png"; img.save(p); v, st, _ = val(p)
expect(v == "0", f"창 밖의 큰 숫자 5535를 무시하고 0 (읽음 {v!r})")
# 6) 모르겠음 → None: (가) 창이 잘림, (나) 표시 줄이 뭉개짐, (다) 덩어리 비교와 OCR이 다름
w = Image.open(F / "zero_4699.png").convert("RGB")
cut = w.crop((0, 0, w.width, int(w.height * 0.7))); p = tmp / "cut.png"; cut.save(p)
v, st, r = val(p); expect(v is None, f"창 아래가 잘림 → None ({r['reason'][:40]})")
a = np.asarray(w).copy(); y0, y1 = int(.2 * w.height), int(.33 * w.height); a[y0:y1, :] = np.asarray(Image.fromarray(a[y0:y1, :]).resize((8, 6)).resize((w.width, y1 - y0)))  # 표시 줄만 뭉갬
p = tmp / "blur.png"; Image.fromarray(a).save(p); v, st, r = val(p); expect(v is None, f"표시 줄이 뭉개지면 → None ({r['reason'][:40]})")
real_ocr = C.ocr_crop
C.ocr_crop = lambda im: [{"text": "236", "x": 0.1, "y": 0, "w": .5, "h": .5, "conf": 1}]
v, st, r = val(F / "n225_e339.png")
expect(v is None and st == "unknown" and r["detail"].get("ocr_digits") == "236" and r["detail"].get("blob_best") and "둘 다 기록" in r["reason"], f"덩어리 비교≠OCR(236) → None, 둘 다 기록 ({r['reason'][:50]})")
C.ocr_crop = lambda im: []
v, st, r = val(F / "n225_e339.png"); expect(v is None, "OCR이 비면 → None")
C.ocr_crop = real_ocr
# 7) 외톨이 글자: 1·2등 차이를 키울 수 없으면 None (템플릿 모양을 일부러 같게 만든다)
orig = C.classify
C.classify = lambda g, t: ("0", 0.01, [(0.5, "0"), (0.49, "8")])
v, st, r = val(F / "zero_4699.png"); expect(v is None and "차이가 작음" in r["reason"], "1등-2등 차이가 작으면 억지로 고르지 않고 None")
C.classify = orig

# 8) 2026-12-27 10:34 실측 프레임(위 모니터, 프레임 1056x594, 창 폭 126px): 0이 또렷한데 예전에는 1·2등 차이 0.062로 모르겠음이었다.
RUNS = B.parent / "runs"
for rel in ("20261227-103456-376c/frames/00011.jpg", "20261227-103552-48c0/frames/00039.jpg"):
    f = RUNS / rel
    if not f.exists(): print(f"SKIP {rel}: 그림이 없어 건너뜀"); continue
    v, st, r = val(f); expect(v == "0" and st == "ok", f"오늘 프레임 {rel.split('/')[0]} → 0 (읽음 {v!r}, 차이 {r['detail'].get('blob_digits')})")
    rc = C.reset_check(f); expect(rc["cleared"] and rc["margin"] is not None, f"오늘 프레임 초기화 확인 통과(차이 {rc['margin']} 기록)")
# 9) 초기화 확인: 덩어리 정확히 1·작은 덩어리 0·1등 0일 때만 통과
for name, want in [("zero_4699", True), ("zero_0613", True), ("n5535_b75f", False), ("n225_e339", False)]:
    rc = C.reset_check(F / f"{name}.png"); expect(rc["cleared"] is want, f"초기화 확인 {name} → {want} ({rc['reason'][:50]})")
rc = C.reset_check(F / "none_wallpaper_46f1.png"); expect(rc["cleared"] is False, "초기화 확인: 계산기 없음 → 거절")
import synth_calc as SC
for t, want in [("5", False), ("2", False), ("55", False), ("5,535", False), ("0", True)]:
    p = tmp / "rc.png"; SC.shrink(SC.compose(t), 1.0).save(p); rc = C.reset_check(p)
    expect(rc["cleared"] is want, f"초기화 확인 합성 {t!r} → {want} ({rc['reason'][:56]})")
# 10) 작은 화면: 5,535 읽기와 틀린 값 오독 0 (표3·표4는 `python3 tests/small_matrix.py`로 찍는다)
import small_matrix as M
right, wrong, bad = M.run()
n_ok = sum(v == "5,535" for v in right.values())
expect(not bad, f"틀린 값을 5,535로 읽은 것 0, 5,535 창을 틀리게 읽은 것 0 ({bad[:2]})")
expect(n_ok >= 0.9 * len(right), f"5,535 창 정독 {n_ok}/{len(right)} (90% 이상)")
print("PASS")
