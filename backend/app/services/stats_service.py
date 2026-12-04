"""站点统计数据的持久化存储。"""

import json
import threading

from app.config import DATA_DIR

_STATS_FILE = DATA_DIR / "stats.json"
_lock = threading.Lock()


def _read() -> dict:
    try:
        data = json.loads(_STATS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write(data: dict) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp = _STATS_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(_STATS_FILE)


def _get_count(data: dict) -> int:
    value = data.get("analyzed_files", 0)
    return value if isinstance(value, int) and value >= 0 else 0


def get_analyzed_files() -> int:
    """站点上线以来累计分析的文件数。"""
    with _lock:
        return _get_count(_read())


def increment_analyzed_files() -> int:
    """成功分析一个文件后累计 +1，返回最新总数。"""
    with _lock:
        data = _read()
        data["analyzed_files"] = _get_count(data) + 1
        _write(data)
        return data["analyzed_files"]
