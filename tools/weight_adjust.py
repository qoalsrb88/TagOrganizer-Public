"""프롬프트 가중치 파싱·조절(Ctrl+↑/↓) Python 동등 모듈.

JS 정본(`extension/editor/weight.js`)과 동일한 규격·오프셋 계산을 유지한다(표준 라이브러리 전용).
`tests/test_weight_adjust.py` 가 Python 과 Node.js 결과를 교차 검증한다.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

DEFAULT_WEIGHT_STEP = 0.1
FINE_WEIGHT_STEP = 0.05

_WEBUI_WEIGHT_MIN = 0.1
_WEBUI_WEIGHT_MAX = 3.0
_NOVELAI_WEIGHT_MIN = -5.0
_NOVELAI_WEIGHT_MAX = 5.0
_NOVELAI_V3_MAX_DEPTH = 10

_NATURAL_FALLBACK_MAX_WORDS = 6
_NATURAL_FALLBACK_MAX_CHARS = 48

_STRICT_NUMBER_RE = re.compile(r"^-?(?:\d+(?:\.\d+)?|\.\d+)$")
_NOVELAI_OPEN_RE = re.compile(r"^(-?(?:\d+(?:\.\d+)?|\.\d+))::")
_NOVELAI_ALPHA_PREV_RE = re.compile(r"^-?\d+\.\d+::")
_WORD_PUNCT_LEAD_RE = re.compile(r"""^[.,!?"'()\[\]{}]+""")
_WORD_PUNCT_TRAIL_RE = re.compile(r"""[.,!?"'()\[\]{}]+$""")
_WORD_PUNCT_TRIM_RE = re.compile(r"""^[.,!?"'()\[\]{}]+|[.,!?"'()\[\]{}]+$""")
_SENTENCE_DOT_RE = re.compile(r"(?<!\d)\.(?:\s|$)")
_PAINTED_GAP_RE = re.compile(r"[^\S\n]*\n\s*|[^\S\n]{2,}")

_DETECT_NAI_NUM_RE = re.compile(r"(?<![A-Za-z0-9_.])-?(?:\d+(?:\.\d+)?|\.\d+)::")
_DETECT_WEBUI_RE = re.compile(r"\([^()\n]*:\s*-?(?:\d+(?:\.\d+)?|\.\d+)\s*\)")
_DETECT_NAI_V3_RE = re.compile(r"\{[^{}|\n]*[A-Za-z가-힣][^{}|\n]*\}|\[[^\[\]|:\n]*[A-Za-z가-힣][^\[\]|:\n]*\]")


@dataclass(frozen=True)
class WeightSpan:
    start: int
    end: int
    core: str
    weight: float
    style: str  # "webui" | "novelai" | "brace" | "bracket"


@dataclass(frozen=True)
class AdjustResult:
    value: str
    selection_start: int
    selection_end: int
    replace_start: int
    replace_end: int
    replacement: str


def _clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


def _round_weight(value: float) -> float:
    # JS Math.round(x * 100) / 100 (half towards +infinity) 와 일치시킨다
    rounded = math.floor(value * 100.0 + 0.5) / 100.0
    return 0.0 if rounded == 0.0 else rounded


def format_weight_number(value: float) -> str:
    rounded = _round_weight(value)
    fixed1 = f"{rounded:.1f}"
    if abs(rounded - float(fixed1)) < 1e-6:
        return fixed1
    s = f"{rounded:.2f}"
    return s[:-1] if s.endswith("0") else s


def is_escaped_at(text: str, index: int) -> bool:
    backslashes = 0
    i = index - 1
    while i >= 0 and text[i] == "\\":
        backslashes += 1
        i -= 1
    return backslashes % 2 == 1


def validate_parentheses(text: str) -> Dict[str, object]:
    if not text:
        return {"isValid": True}
    cleaned = re.sub(r"\\[()]", "", text)
    depth = 0
    for ch in cleaned:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if depth < 0:
            return {"isValid": False, "error": "여는 괄호 없이 닫는 괄호가 있습니다"}
    if depth > 0:
        return {"isValid": False, "error": f"닫는 괄호가 {depth}개 부족합니다"}
    return {"isValid": True}


def _find_webui_span(text: str, open_index: int) -> Optional[WeightSpan]:
    depth = 0
    last_top_colon = -1
    for i in range(open_index, len(text)):
        ch = text[i]
        if ch in "():" and is_escaped_at(text, i):
            continue
        if ch == "(":
            depth += 1
            continue
        if ch == ")":
            depth -= 1
            if depth == 0:
                if last_top_colon <= open_index + 1:
                    return None
                weight_str = text[last_top_colon + 1:i].strip()
                if not _STRICT_NUMBER_RE.match(weight_str):
                    return None
                core = text[open_index + 1:last_top_colon]
                if not core.strip():
                    return None
                weight = float(weight_str)
                if not math.isfinite(weight):
                    return None
                return WeightSpan(open_index, i + 1, core, weight, "webui")
            continue
        if ch == ":" and depth == 1:
            last_top_colon = i
    return None


def _can_start_novelai_span(text: str, index: int) -> bool:
    if index == 0:
        return True
    prev = text[index - 1]
    if ("A" <= prev <= "Z") or ("a" <= prev <= "z") or prev == "_":
        return bool(_NOVELAI_ALPHA_PREV_RE.match(text[index:]))
    return not ("0" <= prev <= "9")


def _nai_number_closes_at(text: str, end: int) -> bool:
    i = end
    n = len(text)
    while i < n and text[i] in " \t":
        i += 1
    if i >= n:
        return True
    return text[i] in ",\n}]"


def _find_novelai_span(text: str, start_index: int) -> Optional[WeightSpan]:
    if not _can_start_novelai_span(text, start_index):
        return None
    open_match = _NOVELAI_OPEN_RE.match(text[start_index:])
    if not open_match:
        return None
    weight = float(open_match.group(1))
    if not math.isfinite(weight):
        return None

    content_start = start_index + len(open_match.group(0))
    if _nai_number_closes_at(text, content_start):
        return None

    depth = 1
    i = content_start
    n = len(text)
    while i < n:
        if text.startswith("::", i):
            depth -= 1
            if depth == 0:
                core = text[content_start:i].strip()
                if not core:
                    return None
                return WeightSpan(start_index, i + 2, core, weight, "novelai")
            i += 2
            continue
        ch = text[i]
        if ("0" <= ch <= "9") or ch in "-.":
            if _can_start_novelai_span(text, i):
                nested = _NOVELAI_OPEN_RE.match(text[i:])
                if nested:
                    nested_end = i + len(nested.group(0))
                    if _nai_number_closes_at(text, nested_end):
                        depth -= 1
                        if depth == 0:
                            core = text[content_start:nested_end - 2].strip()
                            if not core:
                                return None
                            return WeightSpan(start_index, nested_end, core, weight, "novelai")
                    else:
                        depth += 1
                    i = nested_end
                    continue
        i += 1
    return None


def _find_bracket_span(text: str, open_index: int, open_ch: str, close_ch: str, style: str) -> Optional[WeightSpan]:
    open_count = 0
    i = open_index
    n = len(text)
    while i < n and text[i] == open_ch and not is_escaped_at(text, i):
        open_count += 1
        i += 1
    if open_count == 0:
        return None

    content_start = i
    while i < n:
        ch = text[i]
        if (ch == open_ch or ch == close_ch) and is_escaped_at(text, i):
            i += 1
            continue
        if ch == open_ch:
            return None
        if ch == close_ch:
            close_count = 0
            close_start = i
            while i < n and text[i] == close_ch and not is_escaped_at(text, i):
                close_count += 1
                i += 1
            if close_count != open_count:
                return None
            core = text[content_start:close_start]
            if not core.strip():
                return None
            weight = _round_weight(1.0 + open_count * 0.1) if style == "brace" else _round_weight(1.0 - open_count * 0.1)
            return WeightSpan(open_index, close_start + close_count, core, weight, style)
        i += 1
    return None


def tokenize_weights(text: str) -> List[WeightSpan]:
    if not text:
        return []
    out: List[WeightSpan] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "(" and not is_escaped_at(text, i):
            span = _find_webui_span(text, i)
            if span is not None:
                out.append(span)
                i = span.end
                continue
        elif ch == "{" and not is_escaped_at(text, i):
            span = _find_bracket_span(text, i, "{", "}", "brace")
            if span is not None:
                out.append(span)
                i = span.end
                continue
        elif ch == "[" and not is_escaped_at(text, i):
            span = _find_bracket_span(text, i, "[", "]", "bracket")
            if span is not None:
                out.append(span)
                i = span.end
                continue
        elif ("0" <= ch <= "9") or ch in "-.":
            span = _find_novelai_span(text, i)
            if span is not None:
                out.append(span)
                i = span.end
                continue
        i += 1
    return out


def detect_weight_mode(text: str, fallback: str = "webui") -> str:
    if text:
        if _DETECT_NAI_NUM_RE.search(text):
            return "novelai"
        if _DETECT_WEBUI_RE.search(text):
            return "webui"
        if _DETECT_NAI_V3_RE.search(text):
            return "novelai-v3"
    return fallback


def _count_leading(text: str, ch: str) -> int:
    c = 0
    while c < len(text) and text[c] == ch:
        c += 1
    return c


def _unwrap_nested_core(core: str) -> str:
    current = core.strip()
    for _ in range(12):
        inner = tokenize_weights(current)
        if len(inner) == 1 and inner[0].start == 0 and inner[0].end == len(current):
            current = inner[0].core.strip()
            continue
        break
    return current


def _signed_bracket_depth(text: str, span: WeightSpan) -> int:
    raw = text[span.start:span.end]
    if span.style == "brace":
        return _count_leading(raw, "{")
    if span.style == "bracket":
        return -_count_leading(raw, "[")
    return int(math.floor((span.weight - 1.0) / DEFAULT_WEIGHT_STEP + 0.5))


def _format_weighted_text(core: str, next_weight: float, mode: str, keep_default_weight: bool) -> str:
    if abs(next_weight - 1.0) < 1e-6:
        if not keep_default_weight:
            return core
        return f"({core}:1.0)" if mode == "webui" else f"1.0::{core} ::"
    formatted = format_weight_number(next_weight)
    if mode == "webui":
        return f"({core}:{formatted})"
    return f"{formatted}::{core} ::"


def _format_novelai_v3(core: str, depth: int) -> str:
    clamped = int(_clamp(depth, -_NOVELAI_V3_MAX_DEPTH, _NOVELAI_V3_MAX_DEPTH))
    if clamped == 0:
        return core
    if clamped > 0:
        return "{" * clamped + core + "}" * clamped
    return "[" * (-clamped) + core + "]" * (-clamped)


def _adjusted_weight(text: str, start: int, end: int, mode: str, direction: int, step: float,
                     keep_default_weight: bool, span: Optional[WeightSpan] = None) -> str:
    core = _unwrap_nested_core(span.core) if span is not None else text[start:end]
    if mode == "novelai-v3":
        depth = _signed_bracket_depth(text, span) if span is not None else 0
        return _format_novelai_v3(core, depth + direction)
    lo = _NOVELAI_WEIGHT_MIN if mode == "novelai" else _WEBUI_WEIGHT_MIN
    hi = _NOVELAI_WEIGHT_MAX if mode == "novelai" else _WEBUI_WEIGHT_MAX
    base = span.weight if span is not None else 1.0
    weight = _round_weight(_clamp(base + direction * step, lo, hi))
    return _format_weighted_text(core, weight, mode, keep_default_weight)


def _is_delim(ch: str) -> bool:
    return ch in ",;\n\r"


def _trim_selection_range(text: str, raw_start: int, raw_end: int) -> Optional[Tuple[int, int]]:
    start, end = raw_start, raw_end
    while start < end and text[start].isspace():
        start += 1
    while start < end and text[start] in ",;":
        start += 1
        while start < end and text[start].isspace():
            start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    while end > start and text[end - 1] in ",;":
        end -= 1
        while end > start and text[end - 1].isspace():
            end -= 1
    if start >= end:
        return None
    return start, end


def _is_sentence_like_chunk(chunk: str) -> bool:
    words = [w for w in chunk.split() if w]
    if len(words) > _NATURAL_FALLBACK_MAX_WORDS:
        return True
    if len(chunk) > _NATURAL_FALLBACK_MAX_CHARS:
        return True
    return bool(_SENTENCE_DOT_RE.search(chunk))


def _find_word_token_at_caret(text: str, caret: int, bound_start: int, bound_end: int) -> Optional[Tuple[int, int]]:
    pos = int(_clamp(caret, bound_start, bound_end))
    if pos == bound_end and pos > bound_start and text[pos - 1].isspace():
        return None
    if pos < bound_end and text[pos].isspace():
        if pos > bound_start and not text[pos - 1].isspace():
            pos -= 1
        else:
            return None

    start = pos
    while start > bound_start and not text[start - 1].isspace():
        start -= 1
    end = pos
    while end < bound_end and not text[end].isspace():
        end += 1

    raw = text[start:end]
    lead = _WORD_PUNCT_LEAD_RE.match(raw)
    trail = _WORD_PUNCT_TRAIL_RE.search(raw)
    if lead:
        start += len(lead.group(0))
    if trail and end - len(trail.group(0)) > start:
        end -= len(trail.group(0))

    if start >= end or not _WORD_PUNCT_TRIM_RE.sub("", text[start:end]).strip():
        return None
    return start, end


def _find_collapsed_target_range(text: str, caret: int, spans: List[WeightSpan]) -> Optional[Tuple[int, int]]:
    bound_start = 0
    bound_end = len(text)
    for span in spans:
        if span.end <= caret and span.end > bound_start:
            bound_start = span.end
        if span.start >= caret and span.start < bound_end:
            bound_end = span.start

    chunk_start = caret
    while chunk_start > bound_start and not _is_delim(text[chunk_start - 1]):
        chunk_start -= 1
    chunk_end = caret
    while chunk_end < bound_end and not _is_delim(text[chunk_end]):
        chunk_end += 1

    trimmed_start = chunk_start
    while trimmed_start < chunk_end and text[trimmed_start].isspace():
        trimmed_start += 1
    trimmed_end = chunk_end
    while trimmed_end > trimmed_start and text[trimmed_end - 1].isspace():
        trimmed_end -= 1
    if trimmed_start >= trimmed_end:
        return None

    chunk = text[trimmed_start:trimmed_end]
    if _is_sentence_like_chunk(chunk):
        return _find_word_token_at_caret(text, caret, trimmed_start, trimmed_end)
    return trimmed_start, trimmed_end


def adjust_prompt_weight(
    text: str,
    selection_start: int,
    selection_end: int,
    *,
    mode: str,
    direction: int,
    step: float = DEFAULT_WEIGHT_STEP,
    keep_default_weight: bool = False,
) -> Optional[AdjustResult]:
    if not text:
        return None
    raw_start = int(_clamp(min(selection_start, selection_end), 0, len(text)))
    raw_end = int(_clamp(max(selection_start, selection_end), 0, len(text)))
    is_collapsed = raw_start == raw_end
    spans = tokenize_weights(text)

    enclosing = next((s for s in spans if s.start <= raw_start <= s.end), None) if is_collapsed else None
    if is_collapsed:
        target = (enclosing.start, enclosing.end) if enclosing is not None else _find_collapsed_target_range(text, raw_start, spans)
    else:
        target = _trim_selection_range(text, raw_start, raw_end)
    if target is None:
        return None

    t_start, t_end = target
    selected = [s for s in spans if s.start < t_end and s.end > t_start]
    start = min(t_start, selected[0].start if selected else t_start)
    end = max(t_end, selected[-1].end if selected else t_end)

    def adjust_plain(frm: int, to: int) -> str:
        part = _trim_selection_range(text, frm, to)
        if part is None:
            return text[frm:to]
        return (
            text[frm:part[0]]
            + _adjusted_weight(text, part[0], part[1], mode, direction, step, keep_default_weight)
            + text[part[1]:to]
        )

    cursor = start
    parts: List[str] = []
    for span in selected:
        parts.append(adjust_plain(cursor, span.start))
        parts.append(_adjusted_weight(text, span.start, span.end, mode, direction, step, keep_default_weight, span))
        cursor = span.end
    parts.append(adjust_plain(cursor, end))
    replacement = "".join(parts)

    return AdjustResult(
        value=text[:start] + replacement + text[end:],
        selection_start=start,
        selection_end=start + len(replacement),
        replace_start=start,
        replace_end=end,
        replacement=replacement,
    )


def split_painted_runs(text: str) -> List[Dict[str, object]]:
    runs: List[Dict[str, object]] = []
    cursor = 0
    for m in _PAINTED_GAP_RE.finditer(text):
        if m.start() > cursor:
            runs.append({"text": text[cursor:m.start()], "painted": True})
        runs.append({"text": m.group(0), "painted": False})
        cursor = m.end()
    if cursor < len(text):
        runs.append({"text": text[cursor:], "painted": True})
    return runs
