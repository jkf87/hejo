"""hejo: murdic 의 paths.py 를 대신한다. murdic 이 받아 둔 파일(%LOCALAPPDATA%\\murdic)과
설정(%APPDATA%\\murdic: settings.json·hints.txt·terms.txt)을 읽기만 한다. 쓰지 않는다."""
import os
from pathlib import Path

MODEL_FILES = {"config.json": 2370, "tokenizer.json": 2203239, "vocabulary.txt": 459861, "model.bin": 483546902}
CUBLAS_DLLS = ("cublas64_12.dll", "cublasLt64_12.dll")


def data_dir() -> Path:
    base = os.environ.get("OSD_MURDIC_DATA") or os.path.join(
        os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local"), "murdic")
    return Path(base)


def config_dir() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(base) / "murdic"


def model_dir() -> Path:
    return data_dir() / "models" / "faster-whisper-small"


def bundled_model():
    d = model_dir()
    if all((d / n).is_file() and (d / n).stat().st_size == size for n, size in MODEL_FILES.items()):
        return d
    return None


def cuda_dirs():
    d = data_dir() / "cuda"
    return [d] if all((d / n).is_file() for n in CUBLAS_DLLS) else []
