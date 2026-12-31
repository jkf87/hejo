"""작은 화면 시험용 합성: 이미 찍힌 계산기 창 그림(고정 자료)만 쓴다. 화면·앱을 건드리지 않는다.
- shrink(): 창 그림을 크기·반 픽셀 밀림으로 바꿔 프레임(1056x594) 위에 붙이고 JPEG로 다시 저장한다.
- compose(): 같은 프레임의 글자 조각(5,3,쉼표 / 다른 프레임의 2·0 / 같은 프레임 버튼의 6·8)으로 표시 줄을 바꾼 창 그림을 만든다."""
import pathlib, sys, io
B = pathlib.Path(__file__).resolve().parents[1]; sys.path.insert(0, str(B))
import numpy as np
from PIL import Image
import calcread as C
F = B / "tests/fixtures/calc"
FRAME = (1056, 594)


def shrink(win: Image.Image, scale: float, dx: float = 0.0, dy: float = 0.0, pos=(400, 300), quality=85) -> Image.Image:
    """창 그림 → scale배 → (dx,dy)픽셀(소수 가능)만큼 밀기 → 어두운 바탕 프레임에 붙임 → JPEG 왕복."""
    w2, h2 = round(win.width * scale), round(win.height * scale)
    s = win.resize((w2, h2), Image.LANCZOS) if scale != 1.0 else win.copy()
    if dx or dy:   # 소수 픽셀 밀림: 한 칸 넓힌 바탕에서 쌍선형 이동
        pad = Image.new("RGB", (w2 + 2, h2 + 2), tuple(int(v) for v in np.asarray(s)[0, 0]))
        pad.paste(s, (1, 1)); s = pad.transform(pad.size, Image.AFFINE, (1, 0, -dx, 0, 1, -dy), Image.BILINEAR).crop((1, 1, 1 + w2, 1 + h2))
    bg = Image.new("RGB", FRAME, (58, 74, 96))
    for i in range(0, FRAME[0], 64): bg.paste((90, 110, 140), (i, 0, i + 32, FRAME[1]))   # 줄무늬 바탕(주황 아님)
    bg.paste(s, pos)
    buf = io.BytesIO(); bg.save(buf, "JPEG", quality=quality); buf.seek(0)
    return Image.open(buf).convert("RGB")


def _glyph_patches(name, want_scale=1.0):
    """이름의 창 그림에서 표시 줄 글자 조각을 가져온다. {글자: 회색 조각(Image, 배경 포함)}. 크기는 s=29.75 기준으로 맞춤."""
    im = Image.open(F / f"{name}.png").convert("RGB"); a = np.asarray(im)
    g = C.find_calc(a); lum = C._lum(a); box = C.window_box(g, a.shape)
    (x0, y0, x1, y1), m = C.display_band(lum, box, g)
    tall, small = C._blobs(m)
    return im, (x0, y0, x1, y1), tall, small, g


def _crop(im, band, b, pad=1):
    x0, y0, x1, y1 = band
    return im.crop((x0 + b["x"] - pad, y0 + b["y"] - pad, x0 + b["x"] + b["w"] + pad, y0 + b["y"] + b["h"] + pad))


def pieces():
    """{글자: RGB 조각}. '5','3',',' = b75f 표시 줄. '2' = e339 표시 줄. '0' = 주 모니터 zero 그림(배율 맞춤). '6','8' = b75f 키패드 버튼 글자(표시 크기로 키움)."""
    im, band, tall, small, g = _glyph_patches("n5535_b75f")
    P = {"5": _crop(im, band, tall[0]), "3": _crop(im, band, tall[2]), ",": _crop(im, band, small[0])}
    e, eb, et, es, eg = _glyph_patches("n225_e339"); P["2"] = _crop(e, eb, et[0])
    z, zb, zt, zs, zg = _glyph_patches("zero_4699"); zc = _crop(z, zb, zt[-1]); k = g[2] / zg[2]
    P["0"] = zc.resize((max(1, round(zc.width * k)), max(1, round(zc.height * k))), Image.LANCZOS)
    a = np.asarray(im); lum = C._lum(a); cx, ys, s, d = g
    cells = {"6": (3, 2), "8": (2, 1)}
    h_disp = tall[0]["h"]
    for ch, (k_, row) in cells.items():
        x, y, hh = cx - (4 - k_) * s, ys[row], 0.34 * s
        patch = lum[int(y - hh):int(y + hh), int(x - hh):int(x + hh)]
        m = patch > max(np.median(patch) + 60, 150); yy, xx = np.where(m)
        box = (int(x - hh) + xx.min() - 1, int(y - hh) + yy.min() - 1, int(x - hh) + xx.max() + 2, int(y - hh) + yy.max() + 2)
        c = im.crop(box); r = h_disp / (yy.max() - yy.min() + 1)
        c = c.resize((round(c.width * r), round(c.height * r)), Image.LANCZOS)
        # 버튼의 회색 바탕을 표시 줄 바탕색으로 바꾼다(글자 밝기 비율로 섞음)
        cl = C._lum(np.asarray(c)); lo, hi = np.percentile(cl, 5), np.percentile(cl, 99)
        al = np.clip((cl - lo) / max(hi - lo, 1), 0, 1)[..., None]
        fg = np.asarray(Image.open(F / "n5535_b75f.png").convert("RGB"))[band[1] + tall[0]["y"]:band[1] + tall[0]["y"] + tall[0]["h"], band[0] + tall[0]["x"]:band[0] + tall[0]["x"] + tall[0]["w"]].reshape(-1, 3)
        fgc = fg[np.argsort(fg.sum(1))[-5:]].mean(0); bgc = np.asarray(im)[band[1] - 5, band[0] + 5].astype(float)
        P[ch] = Image.fromarray((bgc * (1 - al) + fgc * al).astype(np.uint8))
    return im, band, tall, P


def compose(text: str) -> Image.Image:
    """b75f 창의 표시 줄을 text로 바꾼 창 그림. 오른쪽 끝(x=118)에 맞춰 글자를 놓는다. 숫자 간격 10px, 쉼표 5px(원본과 같게)."""
    im, band, tall, P = pieces()
    out = im.copy(); x0, y0, x1, y1 = band
    bgc = tuple(int(v) for v in np.median(np.asarray(im)[y0:y1, x0:x1].reshape(-1, 3), axis=0))
    out.paste(bgc, (x0, y0 - 1, x1, y1 + 2))
    x = 118
    for ch in reversed(text):
        p = P[ch]; adv = 5 if ch == "," else 10
        if ch == ",":
            out.paste(p, (x - adv + 1, y0 + 11 - 1))      # 원본 쉼표 y=11
        else:
            out.paste(p, (x - 9 - (p.width - 9) // 2 - 1 + 0, y0 - 1))
        x -= adv
    return out
