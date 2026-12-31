"""Time the local helper on saved screenshots. Prints only aggregate timings."""
from contextlib import closing
from math import ceil
from pathlib import Path
from statistics import median
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from hejo.screen_text import ScreenText, format_lines


def main(paths):
    if not paths:
        raise SystemExit("usage: python3 brain/tools/bench_screen_text.py IMAGE [IMAGE ...]")
    times = []
    nonempty = 0
    with closing(ScreenText()) as reader:
        for path in paths:
            start = time.perf_counter()
            try:
                body = format_lines(reader._recognize(str(Path(path).resolve())))
            except Exception as exc:
                raise SystemExit(f"OCR unavailable ({type(exc).__name__})") from None
            times.append(1000 * (time.perf_counter() - start))
            nonempty += bool(body)
    print(f"images={len(times)} nonempty={nonempty} cold_ms={times[0]:.2f}")
    warm = sorted(times[1:])
    if warm:
        print(f"warm_ms p50={median(warm):.2f} p95={warm[ceil(.95 * len(warm)) - 1]:.2f} max={max(warm):.2f}")


if __name__ == "__main__":
    main(sys.argv[1:])
