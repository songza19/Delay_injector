from __future__ import annotations

import difflib
from typing import List

def unified_diff(old_text: str, new_text: str, file_path: str) -> str:
    old_lines: List[str] = old_text.splitlines(keepends=True)
    new_lines: List[str] = new_text.splitlines(keepends=True)
    diff = difflib.unified_diff(
        old_lines,
        new_lines,
        fromfile=f"{file_path} (before)",
        tofile=f"{file_path} (after)",
        lineterm="",
    )
    return "".join(diff)
