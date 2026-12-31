"""Pack the seven Windows app icon PNGs without resampling or re-encoding."""

import argparse
from pathlib import Path
import struct
import zlib


SIZES = (16, 24, 32, 48, 64, 128, 256)


def read_png(path, size):
    data = path.read_bytes()
    if not data.startswith(b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR"):
        raise ValueError(f"{path}: missing PNG header")
    if data[16:24] != struct.pack(">II", size, size):
        raise ValueError(f"{path}: expected {size}x{size}")
    pos = 8
    has_image = False
    while pos + 12 <= len(data):
        length, kind = struct.unpack_from(">I4s", data, pos)
        end = pos + 8 + length
        if end + 4 > len(data) or zlib.crc32(data[pos + 4:end]) != struct.unpack_from(">I", data, end)[0]:
            raise ValueError(f"{path}: damaged PNG chunk {kind!r}")
        pos = end + 4
        if kind == b"IDAT" and length:
            has_image = True
        if kind == b"IEND":
            if has_image and not length and pos == len(data):
                return data
            break
    raise ValueError(f"{path}: incomplete PNG")


def make_ico(folder, output):
    images = [read_png(folder / f"{size}.png", size) for size in SIZES]
    directory = bytearray(struct.pack("<HHH", 0, 1, len(images)))
    offset = 6 + 16 * len(images)
    for size, image in zip(SIZES, images):
        side = 0 if size == 256 else size
        directory.extend(struct.pack("<BBBBHHII", side, side, 0, 0, 1, 32, len(image), offset))
        offset += len(image)
    output.write_bytes(directory + b"".join(images))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="folder containing 16.png through 256.png")
    parser.add_argument("output", type=Path, help="output .ico file")
    args = parser.parse_args()
    try:
        make_ico(args.folder, args.output)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
