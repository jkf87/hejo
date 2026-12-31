"""훑기에서 같은 내용이 이어지는지 그림으로 확인한다. 좌표와 이동량은 프레임 px."""
from __future__ import annotations

from dataclasses import dataclass

from PIL import Image, ImageChops

Box = tuple[int, int, int, int]


@dataclass(frozen=True)
class Overlap:
    shift: int   # 두 장에서 같은 내용이 이동한 거리
    height: int  # 실제로 변한 줄의 세로 범위(보이는 영역의 보수적인 추정치)
    box: Box     # 축소 전 화면에서 변한 범위


def _bits(im: Image.Image, threshold: int) -> int:
    # 가로 한 줄씩 바이트 경계에서 시작한다. 세로 이동과 일치 픽셀 수를 한꺼번에 계산한다.
    return int.from_bytes(im.point(lambda v: 255 if v > threshold else 0, "1").tobytes(), "little")


def overlap(a: Image.Image, b: Image.Image, direction: str) -> Overlap | None:
    """앞 장의 아래와 뒤 장의 위를 맞춘다. 위로 읽을 때는 두 장을 맞바꾼다."""
    if a.size != b.size:
        return None
    if direction == "up":
        a, b = b, a
    delta = ImageChops.difference(a, b)
    box = delta.point(lambda v: 255 if v > 48 else 0).getbbox()
    if not box:
        return None
    a, b, delta = (im.crop(box) for im in (a, b, delta))
    w, h = a.size
    if w > 640:  # 큰 화면에서도 세로 한 줄 단위로 찾을 수 있도록 가로만 표본을 줄인다.
        a, b, delta = (im.resize((640, h), Image.Resampling.NEAREST) for im in (a, b, delta))
        w = 640
    stride = ((w + 7) // 8) * 8
    changed = _bits(delta, 48)
    # 한 열에서 16px 이상 연속으로 변한 부분(스크롤 막대 등)은 줄 맞추기에서 뺀다.
    solid = changed
    for rows in (1, 2, 4, 8):
        solid &= solid >> (stride * rows)
    for rows in (1, 2, 4, 8):
        solid |= solid << (stride * rows)
    changed &= ~solid
    left, right = _bits(a, 144), _bits(b, 144)
    changed &= left ^ right
    if changed.bit_count() < 40:
        return None
    # 고정 메뉴와 흰 여백은 근거가 아니다. 어느 한쪽에서라도 실제로 바뀐 자리만 센다.
    full = (1 << (h * stride)) - 1
    candidates = []
    # 짧은 공통 제목만으로는 부족하다. 최소 32px와 영역의 1/6을 모두 남긴다.
    for dy in range(1, h - max(32, h // 6) + 1):
        offset = stride * dy
        mask = (changed >> offset) | (changed & (full >> offset))
        n = mask.bit_count()
        if n < 40:
            continue
        error = (((left >> offset) ^ right) & mask).bit_count() / n
        if error <= .20:
            candidates.append((error, dy))

    # 되풀이되는 제목이나 번호만 다른 줄은 이진 그림으로 맞을 수 있다.
    # 밝기 차가 큰 글자가 남거나 여러 이동량이 똑같이 맞으면 확신할 수 없다.
    shift = None
    for _, dy in sorted(candidates)[:3]:
        residual = ImageChops.difference(a.crop((0, dy, w, h)), b.crop((0, 0, w, h - dy)))
        offset = stride * dy
        mask = (changed >> offset) | (changed & (full >> offset))
        if (_bits(residual, 90) & mask).bit_count() <= max(12, mask.bit_count() * .003):
            if shift is not None:
                return None
            shift = dy
    return Overlap(shift, h, box) if shift is not None else None


def _edges(im: Image.Image) -> Image.Image:
    """가로로 두 픽셀 떨어진 곳의 대비. 밝은 글씨와 어두운 글씨를 똑같이 본다."""
    w, h = im.size
    diff = ImageChops.difference(im.crop((0, 0, w - 2, h)), im.crop((2, 0, w, h)))
    return diff.point(lambda v: 255 if v > 48 else 0)


def _moving_text(old: Image.Image, new: Image.Image, change: Image.Image) -> Box | None:
    """이동한 글자의 범위를 찾는다. 고정된 옆 목록은 넘지 않는다."""
    a, b = _edges(old), _edges(new)
    shared = ImageChops.darker(a, b)
    # 세로 75% 이상 이어지는 선과 정렬 후에도 8% 넘게 다른 열(스크롤 막대 등)은 뺀다.
    # BOX로 1행에 압축하면 0~255 값이 열마다 해당하는 픽셀의 비율이다.
    size = shared.width, 1
    solid = shared.resize(size, Image.Resampling.BOX)
    error = ImageChops.difference(old, new).point(lambda v: 255 if v > 60 else 0)
    err = error.resize((old.width, 1), Image.Resampling.BOX)
    bad = ImageChops.lighter(err.crop((0, 0, shared.width, 1)), err.crop((2, 0, old.width, 1)))
    ok = ImageChops.darker(solid.point(lambda v: 0 if v > 192 else 255),
                           bad.point(lambda v: 0 if v > 20 else 255))
    shared = ImageChops.darker(shared, ok.resize(shared.size, Image.Resampling.NEAREST))
    # 줄 간격의 정수 배만큼 굴리면 번호만 변할 수 있다. 변한 글자에서 시작해
    # 이동 후 모양이 맞는 열까지 늘리되 고정 글자나 세로선에서 멈춘다.
    moved = ImageChops.lighter(change.crop((0, 0, a.width, a.height)),
                               change.crop((2, 0, a.width + 2, a.height)))
    core = ImageChops.darker(shared, moved.point(lambda v: 255 if v > 48 else 0)).getbbox()
    if not core:
        return None
    left, _, right, _ = core
    ink = shared.getprojection()[0]
    fixed = ImageChops.difference(a, b).getprojection()[0]
    for x in range(left - 1, -1, -1):
        if not ok.getpixel((x, 0)) or (fixed[x] and not ink[x]):
            break
        if ink[x]:
            left = x
    for x in range(right, len(ink)):
        if not ok.getpixel((x, 0)) or (fixed[x] and not ink[x]):
            break
        if ink[x]:
            right = x + 1
    # 창 밖에서 깜박인 작은 표시가 처음의 차이 영역을 늘릴 수 있다.
    # 두 장에서 실제로 맞은 글자까지만 세로 범위를 잡는다.
    _, first, _, last = shared.crop((left, 0, right, shared.height)).getbbox()
    return left, first, right + 2, last


def read_band(prev: Image.Image, curr: Image.Image, match: Overlap, direction: str) -> Box | None:
    """둘째 장에서만 가릴 영역. 위로 굴릴 때는 세로 좌표를 뒤집어 같은 경계를 찾는다."""
    w, h = curr.size
    if w < 3:
        return None
    _, top, _, bottom = match.box
    dy = match.shift
    if direction == "up":
        prev, curr = (im.transpose(Image.Transpose.FLIP_TOP_BOTTOM) for im in (prev, curr))
        top, bottom = h - bottom, h - top
    end = bottom - dy
    old = prev.crop((0, top + dy, w, bottom))
    new = curr.crop((0, top, w, end))
    delta = ImageChops.difference(prev.crop((0, top, w, bottom)), curr.crop((0, top, w, bottom)))
    change = ImageChops.lighter(delta.crop((0, 0, w, end - top)), delta.crop((0, dy, w, bottom - top)))
    text = _moving_text(old, new, change)
    if not text:
        return None
    left, first, right, last = text
    top, end = top + first, top + last
    # 번호만 다른 목록은 변한 범위가 글자보다 짧다. 경계에 걸친 획이
    # 앞 장에서도 그대로 이어질 때만 그 획의 끝까지 포함한다.
    strip = curr.crop((left, 0, right, h))
    ink = _edges(strip).getprojection()[1]
    prev_strip = prev.crop((left, dy, right, h))
    residual = ImageChops.difference(prev_strip, strip.crop((0, 0, right - left, h - dy)))
    differs = residual.point(lambda v: 255 if v > 60 else 0).getprojection()[1]
    while top > 0 and ink[top] and ink[top - 1] and not differs[top - 1]:
        top -= 1
    while end < h - dy and ink[end - 1] and ink[end] and not differs[end]:
        end += 1
    # 뒷장에만 남은 획이 있으면 앞 장에서 잘린 줄이다. 그 줄 앞의 빈 띠까지 물러난다.
    if ink[end] and ink[end - 1]:
        while end >= top + 2 and (ink[end - 1] or ink[end - 2]):
            end -= 1
        if end < top + 2:
            return None  # 빈 띠가 없는 사진·큰 글씨는 가리지 않는다.
    if direction == "up":
        return left, h - end, right, h - top
    return left, top, right, end


def cover(im: Image.Image, band: Box, direction: str) -> None:
    """모델 전용 그림에 불투명한 띠를 덮고 띠 안쪽에 경계선을 긋는다."""
    left, top, right, bottom = band
    y = bottom - 1 if direction == "down" else top
    im.paste("#202632", band)
    im.paste("#619dc4", (left, y, right, y + 1))
