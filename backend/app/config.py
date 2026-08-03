"""Application configuration."""

import tempfile
from pathlib import Path

# 临时文件存储目录（会话级别，进程退出后由系统清理）
TEMP_DIR = Path(tempfile.gettempdir()) / "filelancetweb"

# Hex 分页默认值
HEX_PAGE_SIZE = 256

# 哈希计算缓冲区大小
HASH_BUFFER_SIZE = 64 * 1024  # 64KB
