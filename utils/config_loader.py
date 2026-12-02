"""Application paths and external JSON settings."""
import json
import sys
from pathlib import Path


def application_dir() -> Path:
    if getattr(sys, 'frozen', False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[1]


def read_object(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding='utf-8-sig'))
        if isinstance(value, dict):
            return value
        print(f"错误：配置应为对象，{path}")
    except (OSError, UnicodeError, ValueError) as exc:
        print(f"错误：无法读取 {path}，{exc}")
    return {}
