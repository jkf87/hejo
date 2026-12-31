"""윈도우 받아쓰기 시험: 과제 지시 10문장(+바로잡기 1문장)을 윈도우 TTS(Heami)로 WAV 로 만들고,
murdic 윈도우 엔진(hejo_voice_win)으로 받아써 원문과 견준다. 화면은 움직이지 않는다.

    python voice_win.py [--out E:\\openskydive-win\\voice-wav]
결과: <out>\\voice.json, <out>\\voice.md (틀린 글자 그대로, 걸린 시간 중앙값).
"""
import argparse
import json
import os
import re
import statistics
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / "voice" / "win"))
sys.path.insert(0, str(HERE.parents[1] / "voice"))

from parity_win import TASKS, EXTRA, STEER_SAY  # noqa: E402

PS = r'''
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$v = $s.GetInstalledVoices() | Where-Object { $_.VoiceInfo.Name -like '*Heami*' } | Select-Object -First 1
if (-not $v) { Write-Output "NO_HEAMI"; exit 2 }
$s.SelectVoice($v.VoiceInfo.Name)
$fmt = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono)
foreach ($line in [IO.File]::ReadAllLines($args[0], [Text.Encoding]::UTF8)) {
  $p = $line.Split("`t", 2)
  $s.SetOutputToWaveFile($p[0], $fmt); $s.Speak($p[1]); $s.SetOutputToNull()
}
Write-Output $v.VoiceInfo.Name
'''


def norm(t: str) -> str:
    return re.sub(r"[\s\.,!?「」『』\"'“”‘’·:;()\[\]\\]", "", t).lower()


def cer(ref: str, hyp: str) -> tuple[float, list[str]]:
    a, b = norm(ref), norm(hyp)
    d = [[0] * (len(b) + 1) for _ in range(len(a) + 1)]
    for i in range(len(a) + 1):
        d[i][0] = i
    for j in range(len(b) + 1):
        d[0][j] = j
    for i in range(1, len(a) + 1):
        for j in range(1, len(b) + 1):
            d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + (a[i - 1] != b[j - 1]))
    # 틀린 자리(바꿈·빠짐·덧붙음)를 되짚는다
    i, j, diff = len(a), len(b), []
    while i or j:
        if i and j and d[i][j] == d[i - 1][j - 1] + (a[i - 1] != b[j - 1]):
            if a[i - 1] != b[j - 1]:
                diff.append(f"{a[i - 1]}→{b[j - 1]}")
            i, j = i - 1, j - 1
        elif i and d[i][j] == d[i - 1][j] + 1:
            diff.append(f"{a[i - 1]}→(빠짐)"); i -= 1
        else:
            diff.append(f"(덧붙음)→{b[j - 1]}"); j -= 1
    return d[len(a)][len(b)] / max(1, len(a)), diff[::-1]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=r"E:\openskydive-win\voice-wav")
    a = ap.parse_args()
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    items = dict(TASKS)
    items["10_steer"] = EXTRA["10_steer"]
    items["10_steer_fix"] = STEER_SAY
    lst = out / "lines.tsv"
    lst.write_text("\n".join(f"{out / (k + '.wav')}\t{v}" for k, v in items.items()), encoding="utf-8")
    ps1 = out / "tts.ps1"; ps1.write_text(PS, encoding="utf-8-sig")
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps1), str(lst)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    voice = (r.stdout or "").strip().splitlines()[-1:] or [""]
    if r.returncode != 0:
        print("TTS 실패", r.stdout, r.stderr); return 2
    from hejo_voice_win import check_wav, transcribe, warmup
    import hejo_voice_win as V
    rows = []
    for k in items:   # 1) 길이·최댓값 검사를 먼저(빈 WAV 로 재지 않는다)
        rows.append({"name": k, "ref": items[k], "wav": check_wav(out / f"{k}.wav")})
    load = warmup()
    print(json.dumps({"voice": voice[0], "load_ms": load, "device": V.device}, ensure_ascii=False))
    for row in rows:
        t = transcribe(out / f"{row['name']}.wav")
        e, diff = cer(row["ref"], t["text"])
        row.update(hyp=t["text"], ms=t["ms"], cer=round(e, 4), diff=diff, route=t.get("route"))
        print(json.dumps({k: row[k] for k in ("name", "ms", "cer", "hyp", "diff")}, ensure_ascii=False))
    tasks = [r for r in rows if r["name"] in TASKS]
    md = [f"TTS {voice[0]}, 엔진 {V.device}, 올리기 {load} ms", "",
          "| 문장 | 길이(초) | 걸린 ms | CER | 틀린 글자 | 받아쓴 글 |", "|---|---|---|---|---|---|"]
    for r in rows:
        md.append(f"| {r['name']} | {r['wav']['seconds']:.1f} | {r['ms']:.0f} | {r['cer']:.3f} | {' '.join(r['diff']) or '-'} | {r['hyp']} |")
    md += ["", f"과제 10문장: 걸린 시간 중앙값 {statistics.median(r['ms'] for r in tasks):.0f} ms, "
           f"CER 평균 {statistics.mean(r['cer'] for r in tasks):.3f}, 글자까지 같은 문장 {sum(1 for r in tasks if not r['diff'])}/10"]
    (out / "voice.md").write_text("\n".join(md), encoding="utf-8")
    (out / "voice.json").write_text(json.dumps({"voice": voice[0], "device": V.device, "load_ms": load, "rows": rows},
                                               ensure_ascii=False, indent=1), encoding="utf-8")
    print(md[-1])
    return 0


if __name__ == "__main__":
    sys.exit(main())
