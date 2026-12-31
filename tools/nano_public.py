#!/usr/bin/env python3
"""python3 tools/nano_public.py <원본 release 폴더> <새 공개 폴더>"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "win/installer/nano.json"
ORIGIN = "https://huggingface.co/CohereLabs/cohere-transcribe-2.0-nano"
REVISION = "bb5db01cc62986c11ea68c7e141ca95a262cc35b"
# 원본의 다른 파일은 열거나 복사하지 않는다. 결과는 Windows의 -Models와 같은 구조다.
INPUTS = {
    "encoder.onnx": "onnx/encoder.onnx",
    "decoder.onnx": "onnx/decoder.onnx",
    "vocab.json": "onnx/vocab.json",
    "LICENSE": "LICENSE",
}
NOTICE = f"""Korean Nano for ONNX Runtime
Base model by Cohere Labs, Cohere Transcribe 2.0 Nano (Apache-2.0).
{ORIGIN}
Revision {REVISION}

This is a modified Korean mobile export, not an official Cohere release.
The encoder and decoder use a mono audio front end, CPU-quantized weights
and Korean decoder adaptations. The ONNX export omits the original alignment
heads. The vocabulary is provided as JSON. See LICENSE for Apache 2.0.

Attributions (CC BY 4.0, https://creativecommons.org/licenses/by/4.0/)
* FLEURS, Google Research, Conneau et al., 2022, Korean ko_kr
  https://huggingface.co/datasets/google/fleurs
  Revision 70bb2e84b976b7e960aa89f1c648e09c59f894dd
* Zeroth Korean, Zeroth Project, packaged by kresnik
  https://huggingface.co/datasets/kresnik/zeroth_korean
  Revision 1fe937899f828af822293d05e086200946088bdf
  https://www.openslr.org/40/
The materials were filtered, normalized and split. No recordings are included.
"""

CARD = f"""---
license: apache-2.0
base_model: CohereLabs/cohere-transcribe-2.0-nano
language: ko
pipeline_tag: automatic-speech-recognition
---

# 한국어 받아쓰기 Nano

[Cohere Labs의 Cohere Transcribe 2.0 Nano]({ORIGIN}/tree/{REVISION})를 한국어 받아쓰기에 맞게 바꿨습니다.
원본 리비전은 `{REVISION}`입니다. [Apache-2.0](LICENSE)을 따릅니다.

## 바꾼 점

한국어 디코더와 모노 입력 처리를 조정했습니다. CPU에서 실행하도록 가중치를 양자화하고 ONNX로 변환했습니다.
원본의 시간 정렬 기능은 뺐습니다. Cohere가 낸 공식판과 구별해 주세요.

## 쓰는 법

`encoder.onnx`, `decoder.onnx`, `vocab.json`을 같은 폴더에 둡니다.
해조 저장소의 `voice/win`에서 NumPy와 ONNX Runtime을 설치한 Python으로 다음처럼 호출합니다.
`audio`는 16 kHz 모노 float32 배열입니다. 소리를 이 컴퓨터에서 글로 바꿉니다.

```python
from nano_win import NanoEngine

engine = NanoEngine(directory="nano_public")  # 모델 폴더 경로로 바꾸세요.
text, route = engine.transcribe(audio)
```

## 한계

긴 녹음은 나눠서 읽습니다. 소음이 크거나 여러 사람이 함께 말하면 단어가 빠지거나 반복될 수 있습니다.
고유명사와 숫자는 원음과 대조하세요. 단어별 시각은 제공하지 않습니다.
"""
GENERATED = {"NOTICE.txt": NOTICE.encode("utf-8"), "README.md": CARD.encode("utf-8")}


def fingerprint(path: Path) -> tuple[int, str]:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(block)
    return path.stat().st_size, digest.hexdigest()


def prepare(source: Path, dest: Path) -> None:
    source = source.resolve(strict=True)
    if dest.exists() or dest.is_symlink() or source in dest.resolve().parents:
        raise SystemExit("원본 폴더 밖에 아직 없는 새 폴더를 지정하세요.")
    rows = json.loads(MANIFEST.read_text(encoding="utf-8"))["files"]
    expected = {row["file"]: (row["size"], row["sha256"]) for row in rows}
    if len(rows) != len(INPUTS) or expected.keys() != INPUTS.keys():
        raise SystemExit("nano.json과 허용 목록이 다릅니다.")
    for name, relative in INPUTS.items():
        file = source / relative
        if not file.is_file() or file.resolve() != file or fingerprint(file) != expected[name]:
            raise SystemExit(f"원본 파일이나 크기·SHA-256을 확인하세요. {name}")

    dest.mkdir(parents=True)
    for name, relative in INPUTS.items():
        shutil.copyfile(source / relative, dest / name)
    for name, data in GENERATED.items():
        (dest / name).write_bytes(data)
        expected[name] = len(data), hashlib.sha256(data).hexdigest()

    if {p.name for p in dest.iterdir()} != expected.keys():
        raise SystemExit("공개 폴더가 허용 목록과 다릅니다.")
    for name in sorted(expected):
        path = dest / name
        if path.is_symlink() or not path.is_file() or fingerprint(path) != expected[name]:
            raise SystemExit(f"공개 폴더 검증 실패. {name}")
        print(name, *expected[name], sep="\t")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("dest", type=Path)
    args = parser.parse_args()
    prepare(args.source, args.dest)
