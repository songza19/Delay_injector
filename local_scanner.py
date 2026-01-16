from __future__ import annotations

import re
from pathlib import Path
from typing import List, Sequence, Optional, Iterable, Tuple, Dict, Any, Set

import yaml

from app.models import Candidate


# -----------------------------------------------------------------------------
# Config loading utilities
# -----------------------------------------------------------------------------

def _load_config(config_path: str) -> dict:
    """
    Load YAML configuration from disk with tolerant UTF-8 decoding.

    Behavior notes:
      - This function preserves the original behavior of returning the YAML dict.
      - If the YAML is empty (None), downstream code would likely fail; we keep it
        as-is to avoid behavior drift, but we leave a clear place for debugging.
    """
    text = Path(config_path).read_text(encoding="utf-8", errors="replace")
    cfg = yaml.safe_load(text)
    return cfg


def _safe_int(value: Any, default: int) -> int:
    """
    Best-effort conversion to int. If conversion fails, return default.

    This does not change behavior for valid configs, but prevents hard crashes
    in case of unexpected config types.
    """
    try:
        return int(value)
    except Exception:
        return default


# -----------------------------------------------------------------------------
# Keyword pattern construction
# -----------------------------------------------------------------------------

def _is_cpp_family(ext: str) -> bool:
    """
    Determine whether file extension looks like C/C++ family.
    """
    return ext in [".c", ".cc", ".cpp", ".cxx", ".h", ".hpp", ".hh"]


def _is_python(ext: str) -> bool:
    """
    Determine whether file extension indicates Python source.
    """
    return ext in [".py"]


def _collect_keywords_for_ext(ext: str, cfg: dict) -> List[str]:
    """
    Collect keyword list from config based on extension.

    Matches the original behavior:
      - always start with cfg["keywords"]["common"]
      - add cpp_extra for C/C++ extensions
      - add python_extra for .py
    """
    kw = list(cfg["keywords"]["common"])

    if _is_cpp_family(ext):
        kw += cfg["keywords"].get("cpp_extra", [])
    elif _is_python(ext):
        kw += cfg["keywords"].get("python_extra", [])

    return kw


def _compile_keyword_pattern(keyword: str) -> re.Pattern:
    """
    Compile a relaxed boundary-like regex for a given keyword.

    Must preserve original behavior:
      - escape keyword via re.escape
      - use the same regex form:
          (^|[^A-Za-z0-9_])({escaped})([^A-Za-z0-9_]|$)
    """
    escaped = re.escape(keyword)
    pat = re.compile(rf"(^|[^A-Za-z0-9_])({escaped})([^A-Za-z0-9_]|$)")
    return pat


def _build_keyword_patterns(ext: str, cfg: dict) -> List[re.Pattern]:
    """
    Build keyword patterns for candidate recall.

    The implementation is intentionally simple (MVP):
      - we do not attempt perfect tokenization
      - we try to avoid matching as part of another identifier by requiring
        non-identifier boundary chars (approx.)
    """
    # Original behavior: take common + per-language extras
    kw = list(cfg["keywords"]["common"])
    if ext in [".c", ".cc", ".cpp", ".cxx", ".h", ".hpp", ".hh"]:
        kw += cfg["keywords"].get("cpp_extra", [])
    elif ext in [".py"]:
        kw += cfg["keywords"].get("python_extra", [])

    # Original behavior: compile a pattern per keyword
    patterns: List[re.Pattern] = []
    for k in kw:
        # Keep the exact same boundary logic as original
        escaped = re.escape(k)
        pat = re.compile(rf"(^|[^A-Za-z0-9_])({escaped})([^A-Za-z0-9_]|$)")
        patterns.append(pat)

    return patterns


# -----------------------------------------------------------------------------
# Scanning helpers (kept verbose; behavior preserved)
# -----------------------------------------------------------------------------

def _is_obvious_comment_line(stripped: str, ext: str) -> bool:
    """
    Identify lines that should be skipped as 'obvious' comments in MVP logic.

    IMPORTANT: This function preserves the original condition exactly:
        if stripped.startswith("//") or stripped.startswith("#") and ext != ".py":
            continue

    Note operator precedence: `and` binds tighter than `or`, so this equals:
        stripped.startswith("//") or (stripped.startswith("#") and ext != ".py")
    """
    return stripped.startswith("//") or (stripped.startswith("#") and ext != ".py")


def _first_match_col(patterns: Sequence[re.Pattern], line: str) -> int:
    """
    Return the approximate 'col' of the first match among patterns,
    preserving original semantics:
      - iterate patterns in order
      - take first match m
      - set col = max(0, m.start(2) - 1)
      - if nothing matches, return 0
    """
    col = 0
    for p in patterns:
        m = p.search(line)
        if m:
            col = max(0, m.start(2) - 1)
            break
    return col


def _hit_any_pattern(patterns: Sequence[re.Pattern], line: str) -> bool:
    """
    Return True if any pattern matches the line.
    Kept as explicit loop for readability (and easier instrumentation later).
    """
    for p in patterns:
        if p.search(line):
            return True
    return False


def _build_context_snippet(lines: List[str], lo: int, hi: int) -> str:
    """
    Build a context snippet with original line numbers, matching original output:
      - each snippet line: f"{ln+1:6d} | {lines[ln]}"
      - joined with "\n"
    """
    snippet_lines: List[str] = []
    for ln in range(lo, hi):
        snippet_lines.append(f"{ln+1:6d} | {lines[ln]}")
    context = "\n".join(snippet_lines)
    return context


# -----------------------------------------------------------------------------
# Main entry: scan_candidates (signature and variable names preserved)
# -----------------------------------------------------------------------------

def scan_candidates(file_path: str, file_text: str, config_path: str) -> List[Candidate]:
    """
    Scan file_text for possible message-send candidate lines.

    Output:
      - A list of Candidate objects, in increasing file order.
      - Capped by scanner.max_candidates from config.

    This remains a "recall-first" MVP:
      - it does not parse AST
      - it uses keyword-based regex patterns
      - it skips a small set of obvious comment lines
      - it captures a small window of context lines around the hit
    """
    # Load configuration
    cfg = _load_config(config_path)

    # Extract parameters (preserving original variable names)
    context_lines = int(cfg["scanner"]["context_lines"])
    max_candidates = int(cfg["scanner"]["max_candidates"])

    # Determine extension
    ext = Path(file_path).suffix.lower()

    # Precompile patterns for this file type
    patterns = _build_keyword_patterns(ext, cfg)

    # Split file into lines (no keepends), matching original behavior
    lines = file_text.splitlines(keepends=False)

    # Prepare output
    candidates: List[Candidate] = []
    cid = 1

    # Main scan loop (preserve iteration order and stop condition)
    for i, line in enumerate(lines):
        # Enforce max_candidates exactly as before
        if len(candidates) >= max_candidates:
            break

        # Basic comment filtering (MVP) — preserve exact logic
        stripped = line.strip()
        if stripped.startswith("//") or stripped.startswith("#") and ext != ".py":
            continue

        # Keyword hit test — preserve original: any(p.search(line) for p in patterns)
        # Expanded form for clarity, but equivalent
        hit = False
        for p in patterns:
            if p.search(line):
                hit = True
                break
        if not hit:
            continue

        # Approximate column: first matched keyword group start, minus 1 (same as original)
        col = 0
        for p in patterns:
            m = p.search(line)
            if m:
                col = max(0, m.start(2) - 1)
                break

        # Compute snippet bounds (same as original)
        lo = max(0, i - context_lines)
        hi = min(len(lines), i + context_lines + 1)

        # Build context snippet with original line numbers
        snippet_lines = []
        for ln in range(lo, hi):
            snippet_lines.append(f"{ln+1:6d} | {lines[ln]}")
        context = "\n".join(snippet_lines)

        # Emit candidate (fields match original)
        candidates.append(Candidate(
            candidate_id=cid,
            file_path=file_path,
            line_no=i + 1,
            col=col,
            line_text=line,
            context=context,
        ))
        cid += 1

    return candidates
