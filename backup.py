from __future__ import annotations

import shutil
from datetime import datetime
from pathlib import Path

def make_backup(file_path: str) -> str:
    src = Path(file_path)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_path = src.with_suffix(src.suffix + f".bak_{ts}")
    shutil.copy2(src, backup_path)
    return str(backup_path)
