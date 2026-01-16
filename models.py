from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Literal, List

DelayType = Literal["fixed", "uniform", "lognormal"]

@dataclass(frozen=True)
class Candidate:
    candidate_id: int
    file_path: str
    line_no: int  # 1-based
    col: int      # 0-based, best-effort
    line_text: str
    context: str  # snippet with line numbers (for UI / Gemini)

@dataclass(frozen=True)
class RefinedCandidate:
    candidate_id: int
    is_send: bool
    insert_line: int         # 1-based line where to insert delay (usually same as candidate line)
    confidence: float
    reason: str = ""
    send_kind: str = "unknown"

@dataclass(frozen=True)
class DelaySpec:
    delay_type: DelayType
    fixed_us: int = 0
    min_us: int = 0
    max_us: int = 0
    mu: float = 0.0
    sigma: float = 1.0
    clamp_min_us: int = 0
    clamp_max_us: int = 0

@dataclass(frozen=True)
class PatchResult:
    new_text: str
    applied_count: int
    helper_injected: bool
    warnings: List[str]
