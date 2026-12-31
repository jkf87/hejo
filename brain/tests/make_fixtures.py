"""손으로 그린 가짜 화면(계산기)을 만든다. 실제 화면 캡처는 쓰지 않는다."""
from PIL import Image, ImageDraw, ImageFont
import json, pathlib

OUT = pathlib.Path(__file__).parent / "fixtures"
W, H = 1056, 660
KEYS = [["C", "±", "%", "÷"], ["7", "8", "9", "×"], ["4", "5", "6", "−"], ["1", "2", "3", "+"], ["0", ".", "⌫", "="]]


def font(size):
    for p in ["/System/Library/Fonts/Supplemental/Arial.ttf", "/System/Library/Fonts/Helvetica.ttc"]:
        try:
            return ImageFont.truetype(p, size)
        except OSError:
            pass
    return ImageFont.load_default()


def calc(display="0"):
    img = Image.new("RGB", (W, H), (230, 230, 235))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W, 28], fill=(245, 245, 245))
    d.text((12, 6), "Calculator", fill=(0, 0, 0), font=font(16))
    x0, y0 = 378, 60
    d.rounded_rectangle([x0, y0, x0 + 300, y0 + 560], 14, fill=(40, 40, 40))
    d.text((x0 + 280, y0 + 70), display, fill=(255, 255, 255), font=font(48), anchor="rs")
    centers = {}
    for r, row in enumerate(KEYS):
        for c, k in enumerate(row):
            cx, cy = x0 + 40 + c * 73, y0 + 140 + r * 85
            col = (255, 159, 10) if c == 3 else (90, 90, 90)
            d.ellipse([cx - 30, cy - 30, cx + 30, cy + 30], fill=col)
            d.text((cx, cy), k, fill=(255, 255, 255), font=font(28), anchor="mm")
            centers[k] = [cx, cy]
    return img, centers


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    for name, disp in [("calc_0", "0"), ("calc_5", "5"), ("calc_10", "10")]:
        img, centers = calc(disp)
        img.save(OUT / f"{name}.jpg", quality=80)
    (OUT / "calc_keys.json").write_text(json.dumps(centers, ensure_ascii=False))
    print("ok", centers["5"], centers["="])
