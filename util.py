from __future__ import annotations

import hashlib
from pathlib import Path

def file_sha256_text(text: str) -> str:
    h = hashlib.sha256()
    h.update(text.encode("utf-8", errors="replace"))
    return h.hexdigest()

def read_text_file(path: str) -> str:
    return Path(path).read_text(encoding="utf-8", errors="replace")

def write_text_file(path: str, text: str) -> None:
    Path(path).write_text(text, encoding="utf-8", errors="replace")
