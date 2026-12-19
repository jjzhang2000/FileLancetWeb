"""Application configuration."""

import os
from pathlib import Path

# 临时文件存储目录（上传会话级别）：默认项目内 .tmp/tmp，可用 FLL_TEMP_DIR 覆盖。
# 放在项目内是为了让临时文件全程可见、可一次性清理，而不是散落到系统 %TEMP%。
TEMP_DIR = Path(
    os.getenv(
        "FLL_TEMP_DIR",
        str(Path(__file__).resolve().parent.parent.parent / ".tmp" / "tmp"),
    )
)

# 持久化数据目录（统计计数等，重启不丢）
# 默认放在源码目录之外（仓库根 .data），避免打包部署时把运行时数据带进产物；
# 生产环境通过 FLL_DATA_DIR 指向 /var/lib/filelancet
DATA_DIR = Path(
    os.getenv(
        "FLL_DATA_DIR",
        str(Path(__file__).resolve().parent.parent.parent / ".data"),
    )
)

# Hex 分页默认值
HEX_PAGE_SIZE = 256

# 哈希计算缓冲区大小
HASH_BUFFER_SIZE = 64 * 1024  # 64KB

# 上传流式写盘的分块大小
UPLOAD_CHUNK_SIZE = 1024 * 1024  # 1MB


def _env_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


# 单文件上传上限，默认 100MB
MAX_UPLOAD_BYTES = int(os.getenv("FLL_MAX_UPLOAD_BYTES", str(100 * 1024 * 1024)))

# 是否允许「URL 导入」；公网部署默认关闭，关闭时接口直接拒绝且不产生任何出站请求
ENABLE_URL_IMPORT = _env_bool("FLL_ENABLE_URL_IMPORT", False)
