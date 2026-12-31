"""작은 화면 읽기 표: (3) 5,535를 크기·밀림별로 읽기, (4) 틀린 값을 5,535로 읽지 않는지. 합성은 synth_calc."""
import pathlib, sys, tempfile
B = pathlib.Path(__file__).resolve().parents[1]; sys.path.insert(0, str(B)); sys.path.insert(0, str(B / "tests"))
import calcread as C, synth_calc as S
SCALES = [0.70, 0.766, 0.85, 1.0]
SHIFTS = [(0, 0), (0.5, 0), (0, 0.5), (0.5, 0.5), (-0.5, 0.3)]
WRONG = ["5,536", "5,335", "5,585", "5,555", "6,535", "553", "55,350"]
tmp = pathlib.Path(tempfile.mkdtemp())


def read(win, sc, sh):
    p = tmp / "m.jpg"; S.shrink(win, sc, *sh).save(p, quality=90) if False else S.shrink(win, sc, *sh).save(tmp / "m.png")
    r = C.read_calc(tmp / "m.png"); return r["value"] if r["status"] == "ok" else None, r


def run(verbose=True):
    from PIL import Image
    right = {}; wrong = {}; bad = []
    truth = Image.open(S.F / "n5535_b75f.png").convert("RGB")
    for sc in SCALES:
        for sh in SHIFTS:
            v, r = read(truth, sc, sh); right[(sc, sh)] = v
            if v not in ("5,535", None): bad.append(("5,535 창을 틀리게 읽음", sc, sh, v))
    for t in WRONG:
        w = S.compose(t)
        for sc in SCALES:
            for sh in SHIFTS:
                v, r = read(w, sc, sh); wrong[(t, sc, sh)] = v
                if v == "5,535": bad.append(("틀린 값을 5,535로 읽음", t, sc, sh))
    # 표 3: 크기별 읽은 값(밀림 5가지)
    print("표3  5,535 창 → 읽은 값 (밀림 5가지: 0 / x.5 / y.5 / xy.5 / -.5,.3). None=모르겠음")
    for sc in SCALES:
        print(f"  x{sc:<5} s={29.75 * sc:5.1f}  " + "  ".join(str(right[(sc, sh)]) for sh in SHIFTS))
    print("표4  틀린 값 → 읽은 값(크기별, 밀림 5가지 중 5,535로 읽은 횟수 / 모르겠음 횟수 / 다른 값 목록)")
    for t in WRONG:
        row = []
        for sc in SCALES:
            vs = [wrong[(t, sc, sh)] for sh in SHIFTS]
            row.append(f"x{sc}:[{sum(v == '5,535' for v in vs)}/{sum(v is None for v in vs)}/{','.join(sorted({v for v in vs if v not in (None, '5,535')})) or '-'}]")
        print(f"  {t:7} " + "  ".join(row))
    return right, wrong, bad


if __name__ == "__main__":
    right, wrong, bad = run()
    for b in bad: print("FAIL", *b)
    n_ok = sum(v == "5,535" for v in right.values())
    print(f"5,535 정독 {n_ok}/{len(right)}, 오독 {len(bad)}")
    sys.exit(1 if bad else 0)
