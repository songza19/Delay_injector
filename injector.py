from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import List, Tuple, Set, Optional, Iterable, Dict, Any

import yaml

from app.models import DelaySpec, PatchResult, RefinedCandidate


def _load_config(config_path: str) -> dict:
    """
    Load YAML config with UTF-8 tolerant decoding.

    The config is assumed to be small; we read it synchronously.
    """
    text = Path(config_path).read_text(encoding="utf-8", errors="replace")
    cfg = yaml.safe_load(text)
    if cfg is None:
        # Maintain behavior: previously would likely crash downstream.
        # We make it explicit and easier to diagnose.
        raise ValueError(f"Empty config loaded from: {config_path}")
    return cfg


def _detect_language(file_path: str) -> str:
    """
    Detect the language family from file extension.
    Current injection implementation supports C/C++ only.
    """
    ext = Path(file_path).suffix.lower()
    if ext in [".c", ".cc", ".cpp", ".cxx", ".h", ".hpp", ".hh"]:
        return "cpp"
    if ext in [".py"]:
        return "python"
    return "unknown"


def _cpp_helper_block(begin_mark: str, end_mark: str) -> str:
    # 注意：这是“注入一次”的 helper；插入点只插一行 usleep(...)
    # 该 helper 提供 uniform_us / lognormal_us 两个采样函数；
    # 固定延迟不依赖 helper，但为了统一可读性仍使用相同的注入标记策略。
    return (
        f"// {begin_mark}\n"
        "#include <unistd.h>\n"
        "#include <algorithm>\n"
        "#include <cstdint>\n"
        "#include <random>\n\n"
        "namespace delay_injector {\n\n"
        "inline useconds_t uniform_us(useconds_t min_us, useconds_t max_us) {\n"
        "    static thread_local std::mt19937 rng{std::random_device{}()};\n"
        "    if (min_us > max_us) std::swap(min_us, max_us);\n"
        "    std::uniform_int_distribution<uint32_t> dist(min_us, max_us);\n"
        "    return static_cast<useconds_t>(dist(rng));\n"
        "}\n\n"
        "inline useconds_t lognormal_us(double mu, double sigma,\n"
        "                               useconds_t min_us, useconds_t max_us) {\n"
        "    static thread_local std::mt19937 rng{std::random_device{}()};\n"
        "    if (min_us > max_us) std::swap(min_us, max_us);\n"
        "    std::lognormal_distribution<double> dist(mu, sigma);\n"
        "    double v = dist(rng);\n"
        "    double clamped = std::clamp(v, static_cast<double>(min_us), static_cast<double>(max_us));\n"
        "    return static_cast<useconds_t>(clamped);\n"
        "}\n\n"
        "} // namespace delay_injector\n"
        f"// {end_mark}\n\n"
    )


def _find_insertion_point_for_helper_cpp(lines: List[str]) -> int:
    """
    简化策略：把 helper 插入到“文件开头注释/空行/pragma once/include”之后。
    返回插入位置的行索引（0-based，insert before this index）。

    Notes:
      - This is intentionally conservative.
      - For headers with include guards or complex prologues, this still lands early.
    """
    i = 0
    in_block_comment = False
    while i < len(lines):
        s = lines[i].strip()

        # Handle multi-line /* ... */ comments
        if in_block_comment:
            if "*/" in s:
                in_block_comment = False
            i += 1
            continue

        # Start of a multi-line block comment
        if s.startswith("/*") and "*/" not in s:
            in_block_comment = True
            i += 1
            continue

        # Single-line ignorable prologue: empty lines, // comments, /* ... */ one-liners
        if s == "" or s.startswith("//") or (s.startswith("/*") and "*/" in s):
            i += 1
            continue

        # Common early directives
        if s.startswith("#pragma once") or s.startswith("#include"):
            i += 1
            continue

        # Stop at the first non-prologue line
        break

    return i


def _indent_of(line: str) -> str:
    """
    Extract indentation prefix of a line (spaces and tabs).
    """
    prefix = ""
    for ch in line:
        if ch in (" ", "\t"):
            prefix += ch
        else:
            break
    return prefix


def _build_delay_line_cpp(spec: DelaySpec, injected_prefix: str) -> str:
    """
    Build the delay snippet (without indentation) for C/C++.

    The snippet includes a marker comment line starting with injected_prefix
    and the subsequent usleep(...) call line.
    """
    if spec.delay_type == "fixed":
        return f'{injected_prefix} fixed {spec.fixed_us}us\nusleep({spec.fixed_us});\n'

    if spec.delay_type == "uniform":
        return (
            f'{injected_prefix} uniform [{spec.min_us},{spec.max_us}]us\n'
            f'usleep(delay_injector::uniform_us({spec.min_us}, {spec.max_us}));\n'
        )

    if spec.delay_type == "lognormal":
        return (
            f'{injected_prefix} lognormal mu={spec.mu} sigma={spec.sigma} clamp=[{spec.clamp_min_us},{spec.clamp_max_us}]us\n'
            f'usleep(delay_injector::lognormal_us({spec.mu}, {spec.sigma}, {spec.clamp_min_us}, {spec.clamp_max_us}));\n'
        )

    raise ValueError(f"Unsupported delay_type: {spec.delay_type}")


def _is_valid_insert_line(insert_line: int, line_count: int) -> bool:
    """
    Validate that insert_line is within (1..line_count+1).
    We allow line_count+1 to mean "append before EOF" (handled by idx logic).
    """
    return (insert_line > 0) and (insert_line <= line_count + 1)


def _has_helper_markers(joined: str, begin_mark: str, end_mark: str) -> bool:
    """
    MVP marker check: if either begin or end marker appears, treat as already injected.
    """
    if begin_mark in joined:
        return True
    if end_mark in joined:
        return True
    return False


def _compute_helper_line_count(helper: str) -> int:
    """
    Count how many line breaks the helper string contains.
    Used to shift targets after insertion.
    """
    # We intentionally use .count("\n") to match previous behavior.
    return helper.count("\n")


def _adjust_targets_for_helper(targets: List[int], helper_line_count: int) -> List[int]:
    """
    Shift each 1-based insert_line by helper_line_count after helper insertion.
    """
    shifted: List[int] = []
    for t in targets:
        shifted.append(t + helper_line_count)
    return shifted


def _should_skip_due_to_neighborhood_marker(lines: List[str], idx: int, injected_prefix: str) -> bool:
    """
    Dedup logic: if injected_prefix appears near the insertion location, skip.
    Neighborhood window: [idx-2, idx+2].
    """
    left = max(0, idx - 2)
    right = min(len(lines), idx + 3)
    neighborhood = "".join(lines[left:right])
    return injected_prefix in neighborhood


def _indent_block(delay_block: str, indent: str) -> str:
    """
    Apply indentation to a multi-line block.
    Empty/whitespace-only lines preserve original line break without extra indentation.
    """
    out_lines: List[str] = []
    for ln in delay_block.splitlines(keepends=True):
        if ln.strip() == "":
            out_lines.append(ln)
        else:
            out_lines.append(indent + ln)
    return "".join(out_lines)


def apply_delay_injection(
    file_path: str,
    file_text: str,
    refined: List[RefinedCandidate],
    delay_spec: DelaySpec,
    config_path: str,
    only_send_true: bool = True,
) -> PatchResult:
    """
    Apply delay injections to the file text.

    - For C/C++: insert helper block once (if needed and not present), then insert delay blocks.
    - For other languages: keep MVP behavior (warn and do not inject).
    """
    # Load config and required marks/prefix
    cfg = _load_config(config_path)
    begin_mark = cfg["injector"]["helper_mark_begin"]
    end_mark = cfg["injector"]["helper_mark_end"]
    injected_prefix = cfg["injector"]["injected_line_prefix"]

    # Detect language and split into line-preserving list
    lang = _detect_language(file_path)
    lines = file_text.splitlines(keepends=True)

    # Collect warnings for invalid candidates, unsupported languages, etc.
    warnings: List[str] = []

    # 选择要插入的行（去重）
    targets: List[int] = []
    seen: Set[int] = set()

    # Defensive: refined can be empty; still keep logic explicit
    line_count = len(lines)

    # Build targets from refined list with validation and dedup
    for r in refined:
        # Respect only_send_true flag
        if only_send_true and not r.is_send:
            continue

        # Validate insert_line is within accepted bounds
        if not _is_valid_insert_line(r.insert_line, line_count):
            warnings.append(f"Invalid insert_line for candidate {r.candidate_id}: {r.insert_line}")
            continue

        # Deduplicate insert_line targets
        if r.insert_line in seen:
            continue

        # Record
        seen.add(r.insert_line)
        targets.append(r.insert_line)

    # If nothing to insert, return as-is (preserve original behavior)
    if not targets:
        return PatchResult(new_text=file_text, applied_count=0, helper_injected=False, warnings=warnings)

    helper_injected = False

    # Only C/C++ injection is supported in MVP
    if lang == "cpp":
        # 注入 helper：检测标记即可（MVP）
        joined = "".join(lines)

        # Determine whether we need to inject helper block
        helper_already = _has_helper_markers(joined, begin_mark, end_mark)

        if not helper_already:
            # Insert helper block early in the file (after includes / pragma once / comments)
            insert_at = _find_insertion_point_for_helper_cpp(lines)
            helper = _cpp_helper_block(begin_mark, end_mark)

            # Insert helper and record it
            lines.insert(insert_at, helper)
            helper_injected = True

            helper_line_count = _compute_helper_line_count(helper)
            targets = _adjust_targets_for_helper(targets, helper_line_count)
        else:
            helper_injected = False

        # 按行号从后往前插入，避免行号偏移
        targets_sorted = sorted(targets, reverse=True)
        applied = 0

        # Insert delay blocks
        for insert_line in targets_sorted:
            # Convert 1-based "insert before line" to 0-based index
            idx = max(0, insert_line - 1)

            # Determine indentation at the target location
            if idx < len(lines):
                indent = _indent_of(lines[idx])
            else:
                # If inserting beyond current end, no indentation
                indent = ""

            # 去重：如果附近已有标记，跳过
            neighborhood = "".join(lines[max(0, idx - 2): min(len(lines), idx + 3)])
            if injected_prefix in neighborhood:
                continue

            # Build delay block, then indent it consistently
            delay_block = _build_delay_line_cpp(delay_spec, injected_prefix)
            delay_block_indented = _indent_block(delay_block, indent)

            # Apply insertion
            lines.insert(idx, delay_block_indented)
            applied += 1

        # Final patched result
        return PatchResult(
            new_text="".join(lines),
            applied_count=applied,
            helper_injected=helper_injected,
            warnings=warnings,
        )

    # 其他语言：MVP 仅提示，不强行注入（后续可以扩展 Python time.sleep 等）
    warnings.append(f"Language '{lang}' not supported for injection in MVP. (Supported: C/C++)")
    return PatchResult(new_text=file_text, applied_count=0, helper_injected=False, warnings=warnings)
