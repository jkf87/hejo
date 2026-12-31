"""계산기 창 안에서만 표시값을 읽는다(그림은 이 맥에서만 처리, 새 권한 없음).

1) 오른쪽 주황 버튼 열(원 5개, 같은 크기·같은 간격)로 계산기 창 자리를 찾는다. 모니터·프레임 크기가 달라도 된다.
2) 창 안의 표시 줄(가장 아래 큰 글줄)을 글자 덩어리로 나눈다. 위의 작은 식 줄은 읽지 않는다.
3) 덩어리 1개면 같은 프레임의 숫자 버튼 0~9와 모양을 견줘 고른다. 1·2등 차이가 작으면 모르겠음(None).
   덩어리 2개 이상이면 표시 줄을 키운 그림을 OCR하고 덩어리별 비교와 맞춰 본다. 다르면 둘 다 적고 None.
read_calc(image) -> {"value": str|None, "status": "ok"|"unknown"|"no_calc", "reason": str, "detail": {...}}
"""
from __future__ import annotations
import json, subprocess
from pathlib import Path
import numpy as np
from PIL import Image
from scipy import ndimage as ndi

OCR_BIN = Path(__file__).resolve().parent / "tools" / "ocr"
MARGIN_MIN = 0.10     # 덩어리 1개일 때 1등-2등 점수 차이가 이보다 작으면 모르겠음
COMPAT = 0.07         # 덩어리 2개 이상일 때 OCR 숫자가 1등보다 이만큼 이내로 낮으면 같다고 본다
CELL = (24, 32)       # 글자 비교용 정규화 크기(가로, 세로)


def _lum(a): return a[..., :3].astype(np.float32) @ np.array([0.299, 0.587, 0.114], np.float32)


def find_calc(rgb: np.ndarray):
    """주황 버튼 열을 찾아 (cx, cys[5], s, d) 반환. 없으면 None. 좌표는 프레임 픽셀."""
    r, g, b = [rgb[..., i].astype(np.int16) for i in range(3)]
    mask = (r > 215) & (g > 110) & (g < 185) & (b < 70)
    lab, n = ndi.label(mask)
    if n == 0: return None
    objs = ndi.find_objects(lab)
    blobs = []
    for i, sl in enumerate(objs):
        h, w = sl[0].stop - sl[0].start, sl[1].stop - sl[1].start
        area = (lab[sl] == i + 1).sum()
        if h < 12 or w < 12 or abs(h - w) > 0.25 * max(h, w): continue
        if area < 0.55 * h * w: continue          # 원이면 넓이가 상자의 약 0.785
        blobs.append(((sl[1].start + sl[1].stop) / 2, (sl[0].start + sl[0].stop) / 2, (h + w) / 2))
    best = None
    for cx, cy, d in blobs:
        col = sorted([(y, dd) for x, y, dd in blobs if abs(x - cx) < 0.25 * d and abs(dd - d) < 0.2 * d], key=lambda t: t[0])
        ys = [y for y, _ in col]
        for i in range(len(ys) - 4):
            seq = ys[i:i + 5]; gaps = np.diff(seq)
            if gaps.min() > 1.05 * d and gaps.max() < 1.6 * d and gaps.max() - gaps.min() < 0.12 * d:
                cand = (cx, seq, float(gaps.mean()), d)
                if best is None or cand[3] > best[3]: best = cand
    return best


def window_box(geo, shape):
    cx, ys, s, d = geo
    right = cx + 0.62 * s; bottom = ys[-1] + 0.6 * s
    left = right - 4.23 * s; top = bottom - 7.49 * s
    H, W = shape[:2]
    return [int(max(0, round(v))) for v in (left, top)] + [int(min(W, round(right))), int(min(H, round(bottom)))]


def _glyph(mask):
    """이진 마스크의 외곽 상자를 정규화한 회색 그림과 가로세로비."""
    ys, xs = np.where(mask)
    if len(ys) < 6: return None
    m = mask[ys.min():ys.max() + 1, xs.min():xs.max() + 1].astype(np.float32)
    h, w = m.shape
    img = Image.fromarray((m * 255).astype(np.uint8)).resize(CELL, Image.LANCZOS)
    return np.asarray(img, np.float32) / 255.0, w / h


UP = 4   # 글자 조각을 키워(쌍3차) 반 픽셀 밀림·작은 글자의 경계를 덜 거칠게 만든다


def _glyph_gray(lum, box, bg, weight=None):
    """회색값 그대로 쓰는 글자 모양. box=(x0,y0,x1,y1) 글자 둘레(여유 포함), bg=바탕 밝기,
    weight=box와 같은 크기의 0/1 마스크(이웃 글자가 섞이지 않게 글자 덩어리 둘레 1칸만 허용).
    반환 (정규화 그림, 가로세로비) 또는 None."""
    x0, y0, x1, y1 = box
    if x0 < 0 or y0 < 0 or x1 > lum.shape[1] or y1 > lum.shape[0] or x1 - x0 < 3 or y1 - y0 < 3: return None
    p = lum[y0:y1, x0:x1].astype(np.float32)
    fg = float(np.percentile(p, 99))
    if fg - bg < 25: return None
    n = np.clip((p - bg) / (fg - bg), 0, 1.2)
    if weight is not None: n = n * weight
    up = np.asarray(Image.fromarray(n).resize((n.shape[1] * UP, n.shape[0] * UP), Image.BICUBIC), np.float32)
    ys, xs = np.where(up > 0.5)
    if len(ys) < 12: return None
    c = up[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    h, w = c.shape
    img = np.asarray(Image.fromarray(np.clip(c, 0, 1)).resize(CELL, Image.LANCZOS), np.float32)
    return img, w / h


def _corr(a, b):
    a = a - a.mean(); b = b - b.mean()
    den = np.sqrt((a * a).sum() * (b * b).sum())
    return float((a * b).sum() / den) if den > 0 else 0.0


def button_templates(lum, geo):
    """숫자 버튼 0~9의 글자 모양. 열 중심은 주황 열에서 s 간격씩 왼쪽으로, 행은 주황 원 5개의 높이."""
    cx, ys, s, d = geo
    col = lambda k: cx - (4 - k) * s            # k=1..4 (4가 주황 열)
    cells = {"7": (1, 1), "8": (2, 1), "9": (3, 1), "4": (1, 2), "5": (2, 2), "6": (3, 2),
             "1": (1, 3), "2": (2, 3), "3": (3, 3), "0": (2, 4)}
    out = {}
    for ch, (k, row) in cells.items():
        x, y, h = col(k), ys[row], 0.34 * s
        x0, x1, y0, y1 = int(round(x - h)), int(round(x + h)), int(round(y - h)), int(round(y + h))
        if x0 < 0 or y0 < 0 or x1 > lum.shape[1] or y1 > lum.shape[0]: continue
        patch = lum[y0:y1, x0:x1]
        g = _glyph_gray(lum, (x0, y0, x1, y1), float(np.median(patch)))
        if g: out[ch] = g
    return out


def display_band(lum, box, geo):
    """창 안의 표시 줄: 버튼 첫 줄 위, 제목줄 아래에서 가장 아래 글줄. (x0,y0,x1,y1,마스크) 또는 None."""
    cx, ys, s, d = geo
    L, T, R, B = box
    y_top = T + 0.12 * (B - T) + 0.6 * s * 0     # 제목줄(신호등) 아래
    y_bot = ys[0] - 0.5 * s                      # 첫 버튼 줄 위
    y0, y1 = int(T + 0.115 * (B - T)), int(y_bot)
    x0, x1 = int(L + 2), int(R - 2)
    if y1 - y0 < 8: return None
    reg = lum[y0:y1, x0:x1]
    bg = np.median(reg)
    mask = reg > max(bg + 70, 120)
    rows = np.where(mask.any(axis=1))[0]
    if len(rows) == 0: return ("empty", None)
    # 줄 묶기: 빈 행으로 나뉜 띠 중 가장 아래 것이 표시 줄
    bands, start, prev = [], rows[0], rows[0]
    for y in rows[1:]:
        if y - prev > 2: bands.append((start, prev)); start = y
        prev = y
    bands.append((start, prev))
    a, b = bands[-1]
    if b - a + 1 < 0.22 * s: return ("tiny", None)  # 표시 줄은 버튼 간격의 0.4배 이상 높다
    return ((x0, y0 + a, x1, y0 + b + 1), mask[a:b + 1])


def _blobs(bandmask):
    """표시 줄 마스크 → 글자 덩어리(왼쪽부터). 키 큰 것=숫자 후보, 작은 것=쉼표·점."""
    lab, n = ndi.label(bandmask, structure=np.ones((3, 3)))
    H = bandmask.shape[0]
    items = []
    for i, sl in enumerate(ndi.find_objects(lab)):
        w = sl[1].stop - sl[1].start; h = sl[0].stop - sl[0].start
        comp = lab[sl] == i + 1
        items.append(dict(x=sl[1].start, w=w, h=h, y=sl[0].start, mask=comp))
    items.sort(key=lambda t: t["x"])
    tall = [t for t in items if t["h"] >= 0.6 * H]
    small = [t for t in items if t["h"] < 0.6 * H]
    return tall, small


def _blob_glyph(lum, origin, t, bg):
    """표시 줄 글자 덩어리 t의 회색 글자 모양. 덩어리 둘레 1칸 안쪽만 쓴다."""
    ox, oy = origin; pad = 2
    box = (ox + t["x"] - pad, oy + t["y"] - pad, ox + t["x"] + t["w"] + pad, oy + t["y"] + t["h"] + pad)
    wt = np.zeros((t["h"] + 2 * pad, t["w"] + 2 * pad), np.float32); wt[pad:pad + t["h"], pad:pad + t["w"]] = t["mask"]
    wt = ndi.binary_dilation(wt > 0, iterations=1).astype(np.float32)
    return _glyph_gray(lum, box, bg, wt)


def classify(glyph, templates):
    if glyph is None: return None, 0.0, []
    img, asp = glyph
    sc = []
    for ch, (timg, tasp) in templates.items():
        pen = min(abs(np.log(asp / tasp)), 1.0) * 0.25    # 가로세로비가 다르면 감점(모양·크기)
        sc.append((_corr(img, timg) - pen, ch))
    sc.sort(reverse=True)
    if len(sc) < 2: return None, 0.0, sc
    return sc[0][1], sc[0][0] - sc[1][0], sc


def ocr_crop(path_img: Image.Image):
    tmp = Path("/private/tmp") / f"osd_calc_{id(path_img)}.png"
    path_img.save(tmp)
    try:
        r = subprocess.run([str(OCR_BIN), str(tmp)], capture_output=True, text=True, timeout=60)
        return json.loads(r.stdout or "[]")
    finally:
        tmp.unlink(missing_ok=True)


def read_calc(image) -> dict:
    img = Image.open(image).convert("RGB")
    rgb = np.asarray(img)
    geo = find_calc(rgb)
    if geo is None:
        return dict(value=None, status="no_calc", reason="계산기 창을 못 찾음(주황 버튼 열 없음)", detail={})
    lum = _lum(rgb)
    box = window_box(geo, rgb.shape)
    reg = lum[box[1]:box[3], box[0]:box[2]]
    if reg.size == 0 or (reg < 70).mean() < 0.35:
        return dict(value=None, status="no_calc", reason="주황 버튼 열은 있으나 어두운 창이 아님", detail=dict(box=box))
    band = display_band(lum, box, geo)
    if band is None or band[1] is None:
        return dict(value=None, status="unknown", reason=f"표시 줄을 못 찾음({band[0] if band else '높이 부족'})", detail=dict(box=box))
    (bx0, by0, bx1, by1), bm = band
    tall, small = _blobs(bm)
    tpl = button_templates(lum, geo)
    if len(tpl) < 10:
        return dict(value=None, status="unknown", reason=f"숫자 버튼 모양 {len(tpl)}/10개만 얻음(창이 잘림)", detail=dict(box=box))
    if not tall:
        return dict(value=None, status="unknown", reason="표시 줄에 글자 덩어리가 없음", detail=dict(box=box))
    digits, scores, full = [], [], []
    bg_disp = float(np.median(lum[by0:by1, bx0:bx1]))
    for t in tall:
        ch, margin, sc = classify(_blob_glyph(lum, (bx0, by0), t, bg_disp), tpl)
        digits.append((ch, round(float(margin), 3))); scores.append([(c, round(float(v), 3)) for v, c in sc[:3]]); full.append({c: float(v) for v, c in sc})
    det = dict(box=box, blobs=len(tall), small=len(small), blob_digits=digits, top3=scores)
    blob_str = "".join(ch or "?" for ch, _ in digits)
    if len(tall) == 1:
        ch, m = digits[0]
        if ch is None or m < MARGIN_MIN:
            return dict(value=None, status="unknown", reason=f"글자 모양 비교에서 1·2등 차이가 작음 {digits}", detail=det)
        return dict(value=ch, status="ok", reason="덩어리 1개: 버튼 모양 비교", detail=det)
    # 덩어리 2개 이상: 표시 줄을 키운 그림을 OCR하고 덩어리 비교와 맞춰 본다.
    # 글자가 작으면 덩어리 비교의 1·2등이 비슷할 수 있다(5와 6). 그래서 OCR 숫자가 각 자리에서 1등과 COMPAT 안이면 같다고 본다.
    pad = 4
    crop = img.crop((max(0, bx0 - pad), max(0, by0 - pad), bx1 + pad, by1 + pad))
    crop = crop.resize((crop.width * 4, crop.height * 4), Image.LANCZOS)
    lines = ocr_crop(crop)
    text = "".join(o["text"] for o in sorted(lines, key=lambda o: o["x"])).strip()
    ocr_digits = "".join(c for c in text if c.isdigit())
    det["ocr_text"] = text; det["ocr_digits"] = ocr_digits; det["blob_best"] = blob_str
    if len(ocr_digits) != len(tall):
        return dict(value=None, status="unknown", reason=f"덩어리 {len(tall)}개 {blob_str!r} ↔ OCR {ocr_digits!r} 자릿수가 다름(둘 다 기록)", detail=det)
    for i, (c, sc) in enumerate(zip(ocr_digits, full)):
        best = max(sc.values())
        if sc.get(c, -9) < best - COMPAT:
            return dict(value=None, status="unknown", reason=f"{i + 1}번째 글자: 덩어리 비교 {digits[i][0]!r} ≠ OCR {c!r}(둘 다 기록)", detail=det)
    return dict(value=text, status="ok", reason=f"OCR {text!r}과 덩어리 비교가 맞음(최소 차이 허용 {COMPAT})", detail=det)


def reset_check(image) -> dict:
    """초기화 확인(답 판정과 다르다). 목적은 「지난 답이 화면에 남아 있지 않다」뿐이다.
    표시 줄의 글자 덩어리가 정확히 1개, 작은 덩어리(쉼표·점)가 0개, 1등이 0이면 초기화로 본다. 1·2등 차이는 기록만 한다.
    덩어리가 0개·2개 이상이거나 1등이 0이 아니거나 계산기를 못 읽으면 거절한다. -> dict(cleared, reason, margin, detail)"""
    r = read_calc(image); d = r["detail"]
    if r["status"] == "no_calc" or "blobs" not in d:
        return dict(cleared=False, reason=r["reason"], margin=None, detail=d)
    bd = d.get("blob_digits") or []
    if d["blobs"] != 1 or d["small"] != 0:
        return dict(cleared=False, reason=f"표시 줄 글자 덩어리 {d['blobs']}개·작은 덩어리 {d['small']}개(0 하나여야 함)", margin=None, detail=d)
    ch, m = bd[0]
    if ch != "0":
        return dict(cleared=False, reason=f"표시 줄 글자 1개인데 1등이 {ch!r}(0이 아님, 차이 {m})", margin=m, detail=d)
    return dict(cleared=True, reason=f"글자 덩어리 1개·작은 덩어리 0개·1등 0(1·2등 차이 {m}, 기록만)", margin=m, detail=d)


if __name__ == "__main__":
    import sys
    for p in sys.argv[1:]:
        r = read_calc(p); print(p, "→", r["value"], r["status"], r["reason"]); print("  ", json.dumps(r["detail"], ensure_ascii=False)[:400])
