from __future__ import annotations

from typing import List, Optional, Dict, Any, Iterable

from pydantic import BaseModel, Field
from google import genai  # google-genai

from app.models import Candidate, RefinedCandidate


# =============================================================================
# Data models for structured output
# =============================================================================

class _RefinedItem(BaseModel):
    """
    Single refined decision for one Candidate.

    Notes:
      - insert_line is 1-based and is expected to correspond to the line numbers
        present in the snippet prefix (e.g., '   123 | ...').
      - confidence is normalized to [0, 1].
      - send_kind is a loose taxonomy used for display/sorting only.
    """
    candidate_id: int
    is_send: bool
    insert_line: int = Field(description="1-based line number where delay should be inserted.")
    confidence: float = Field(ge=0.0, le=1.0)
    reason: str = ""
    send_kind: str = "unknown"


class _RefinedResponse(BaseModel):
    """
    Container model matching the JSON schema we request from Gemini.
    """
    items: List[_RefinedItem]


# =============================================================================
# Prompt-building helpers
# =============================================================================

def _format_one_candidate_block(c: Candidate) -> str:
    """
    Format a single Candidate into a prompt block.

    Keep this function pure and deterministic: no trimming, no extra logic that
    would change prompt semantics.
    """
    # We intentionally preserve the exact prompt structure you already used.
    return (
        f"Candidate #{c.candidate_id}\n"
        f"File: {c.file_path}\n"
        f"Suspect line: {c.line_no}\n"
        f"Context:\n{c.context}\n"
    )


def _build_payload_parts(candidates: List[Candidate]) -> List[str]:
    """
    Build a list of candidate prompt blocks.
    """
    payload_parts: List[str] = []
    for c in candidates:
        payload_parts.append(_format_one_candidate_block(c))
    return payload_parts


def _build_prompt(payload_parts: List[str]) -> str:
    """
    Build the full prompt sent to Gemini.

    We keep the wording stable to avoid unexpected changes in model behavior.
    """
    prompt = (
        "You are a static-analysis assistant.\n"
        "Task: For each candidate snippet, decide whether it contains a MESSAGE SEND operation "
        "(network send / RPC request / MQ publish / HTTP request / message dispatch). "
        "If yes, recommend the best insert_line (1-based file line number) to add a delay "
        "immediately before the send.\n\n"
        "Rules:\n"
        "1) Only judge based on the given snippet. Do NOT invent other locations.\n"
        "2) If unsure, set is_send=false and confidence<0.5.\n"
        "3) insert_line must be a valid line number present in the snippet line-number prefix.\n"
        "4) Return JSON only.\n\n"
        "Candidates:\n\n" + ("\n---\n".join(payload_parts))
    )
    return prompt


def _build_schema() -> Dict[str, Any]:
    """
    Build JSON schema for structured output.

    Using pydantic's generated JSON schema keeps the contract consistent with
    our parsing model.
    """
    schema = _RefinedResponse.model_json_schema()
    return schema


def _build_generate_config(schema: Dict[str, Any]) -> Dict[str, Any]:
    """
    Build the config dict for genai structured output.
    """
    config: Dict[str, Any] = {
        "response_mime_type": "application/json",
        "response_json_schema": schema,
    }
    return config


# =============================================================================
# Response parsing helpers
# =============================================================================

def _parse_refined_response(resp_text: str) -> _RefinedResponse:
    """
    Parse JSON text into _RefinedResponse (pydantic validation).

    Any validation error will propagate to caller, matching existing behavior.
    """
    parsed = _RefinedResponse.model_validate_json(resp_text)
    return parsed


def _to_refined_candidates(parsed: _RefinedResponse) -> List[RefinedCandidate]:
    """
    Convert internal parsed model into app.models.RefinedCandidate objects.
    """
    refined: List[RefinedCandidate] = []
    for it in parsed.items:
        refined.append(
            RefinedCandidate(
                candidate_id=it.candidate_id,
                is_send=it.is_send,
                insert_line=it.insert_line,
                confidence=float(it.confidence),
                reason=it.reason or "",
                send_kind=it.send_kind or "unknown",
            )
        )
    return refined


# =============================================================================
# Public API
# =============================================================================

def refine_with_gemini(
    candidates: List[Candidate],
    model_name: str,
    enabled: bool,
) -> Optional[List[RefinedCandidate]]:
    """
    返回 None 表示未启用或调用失败（GUI 会回退到“本地候选=全部可选”模式）。

    Behavior contract (unchanged):
      - enabled == False => return None
      - candidates empty => return []
      - otherwise:
          - build a prompt from candidate snippets (NOT full file)
          - request structured JSON output using schema
          - parse and return List[RefinedCandidate]
    """
    # Preserve gating behavior
    if not enabled:
        return None

    # Preserve empty-input behavior
    if not candidates:
        return []

    # Client 从环境变量 GEMINI_API_KEY 读取 key。
    # NOTE: We keep the instantiation exactly the same.
    client = genai.Client()

    # 构造输入：只发候选片段，不发整文件，降低成本与隐私风险
    payload_parts = _build_payload_parts(candidates)

    # Prompt: stable wording + candidate blocks
    prompt = _build_prompt(payload_parts)

    # JSON schema for structured output
    schema = _build_schema()

    # Generation config (mime type + schema)
    config = _build_generate_config(schema)

    # Structured output：response_mime_type + response_json_schema。
    resp = client.models.generate_content(
        model=model_name,
        contents=prompt,
        config=config,
    )

    # resp.text 是 JSON 字符串
    parsed = _parse_refined_response(resp.text)

    # Convert to app-level models
    refined = _to_refined_candidates(parsed)
    return refined
