"""测试临时目录与共享 fixture 的约束。

1. 所有测试临时文件固定落在项目内 `.tmp/tmp`，不再散落到系统 `%TEMP%`
   （沙箱内的删除会把 `%TEMP%` 里的东西成批转进回收站）。
2. 大文件 fixture 只在 `.tmp/fixtures` 生成一次，后续直接复用。

pytest 会自动导入本模块；`python -m unittest discover` 不会，因此测试模块需显式
`import conftest` 让配置生效。本模块不依赖 pytest，缺少 pytest 时仍可跑 unittest。
"""

import json
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
TMP_DIR = REPO_ROOT / ".tmp" / "tmp"
FIXTURES_DIR = REPO_ROOT / ".tmp" / "fixtures"
LARGE_JSON_COUNT = 100_000


def configure_tempdir() -> Path:
    """把 tempfile 的默认目录指到项目内 .tmp/tmp。"""
    TMP_DIR.mkdir(parents=True, exist_ok=True)
    tempfile.tempdir = str(TMP_DIR)
    return TMP_DIR


def ensure_fixture(name: str, producer) -> Path:
    """在 .tmp/fixtures 下按需生成一次大体积 fixture，之后直接复用。

    ``producer`` 返回 bytes，只在目标不存在时调用。用于 20MB 级图片/扫描数据这类
    生成成本高、内容固定的测试素材，避免每个用例都现场造一份再删掉。
    """
    target = FIXTURES_DIR / name
    if target.exists() and target.stat().st_size > 0:
        return target
    FIXTURES_DIR.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    part.write_bytes(producer())
    part.replace(target)
    return target


def ensure_large_json(count: int = LARGE_JSON_COUNT) -> Path:
    """生成一次大 JSON fixture 并复用；已存在则直接返回。"""
    target = FIXTURES_DIR / f"large-{count}.json"
    if target.exists():
        return target
    FIXTURES_DIR.mkdir(parents=True, exist_ok=True)
    part = target.with_suffix(".part")
    with part.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(f'{{"meta": {{"generated": "local-test", "count": {count}}}, "items": [')
        for index in range(count):
            item = {
                "id": index,
                "name": f"item-{index}",
                "desc": "结构解析测试结构解析测试结构解析测试",
                "tags": ["a", "b", "c"],
                "value": index * 1.5,
                "ok": index % 2 == 0,
            }
            fh.write((", " if index else "") + json.dumps(item, ensure_ascii=False))
        fh.write("]}")
    part.replace(target)
    return target


configure_tempdir()

try:
    import pytest
except ModuleNotFoundError:  # 只装了 unittest 的环境
    pytest = None

if pytest is not None:

    @pytest.fixture(scope="session")
    def large_json_file() -> Path:
        return ensure_large_json()
