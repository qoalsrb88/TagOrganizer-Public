// 프롬프트 가중치 파싱·조절(Ctrl+↑/↓) 제로 의존성 정본 모듈.
//
// - ComfyUI/WebUI `(tag:1.2)`, NovelAI v4 `1.2::tag ::`, NovelAI v3 `{tag}`/`[tag]` 문법을 지원한다.
// - import 만으로 어떤 부작용도 일으키지 않는다(ComfyUI js/ 자동 import 호환).
// - Python 동등 모듈(`tools/weight_adjust.py`)과 동일한 결과를 내도록 유지한다.

export const DEFAULT_WEIGHT_STEP = 0.1;
export const FINE_WEIGHT_STEP = 0.05;

const WEBUI_WEIGHT_MIN = 0.1;
const WEBUI_WEIGHT_MAX = 3.0;
const NOVELAI_WEIGHT_MIN = -5.0;
const NOVELAI_WEIGHT_MAX = 5.0;
const NOVELAI_V3_MAX_DEPTH = 10;

// 쉼표 청크가 자연어 문장인지 판정하는 임계치(단어 수 / 문자 수)
const NATURAL_FALLBACK_MAX_WORDS = 6;
const NATURAL_FALLBACK_MAX_CHARS = 48;

const STRICT_NUMBER_RE = /^-?(?:\d+(?:\.\d+)?|\.\d+)$/;
const NOVELAI_OPEN_RE = /^(-?(?:\d+(?:\.\d+)?|\.\d+))::/;
const WORD_PUNCT_LEAD_RE = /^[.,!?"'()[\]{}]+/;
const WORD_PUNCT_TRAIL_RE = /[.,!?"'()[\]{}]+$/;
const WORD_PUNCT_TRIM_RE = /^[.,!?"'()[\]{}]+|[.,!?"'()[\]{}]+$/g;

const DETECT_NAI_NUM_RE = /(?<![A-Za-z0-9_.])-?(?:\d+(?:\.\d+)?|\.\d+)::/;
const DETECT_WEBUI_RE = /\([^()\n]*:\s*-?(?:\d+(?:\.\d+)?|\.\d+)\s*\)/;
const DETECT_NAI_V3_RE = /\{[^{}|\n]*[A-Za-z가-힣][^{}|\n]*\}|\[[^[\]|:\n]*[A-Za-z가-힣][^[\]|:\n]*\]/;

function clamp(value, min, max) {
  return Math.max(min, Math.min(max, value));
}

function roundWeight(value) {
  const rounded = Math.round(value * 100) / 100;
  return Object.is(rounded, -0) ? 0 : rounded;
}

export function formatWeightNumber(value) {
  const rounded = roundWeight(value);
  const fixed1 = rounded.toFixed(1);
  if (Math.abs(rounded - parseFloat(fixed1)) < 1e-6) return fixed1;
  return rounded.toFixed(2).replace(/0$/, "");
}

export function isEscapedAt(text, index) {
  let backslashes = 0;
  for (let i = index - 1; i >= 0 && text[i] === "\\"; i--) backslashes++;
  return backslashes % 2 === 1;
}

export function validateParentheses(text) {
  if (!text) return { isValid: true };
  const cleaned = text.replace(/\\[()]/g, "");
  let depth = 0;
  for (const ch of cleaned) {
    if (ch === "(") depth++;
    if (ch === ")") depth--;
    if (depth < 0) return { isValid: false, error: "여는 괄호 없이 닫는 괄호가 있습니다" };
  }
  if (depth > 0) return { isValid: false, error: `닫는 괄호가 ${depth}개 부족합니다` };
  return { isValid: true };
}

function findWebuiWeightSpan(text, openIndex) {
  let depth = 0;
  let lastTopColon = -1;

  for (let i = openIndex; i < text.length; i++) {
    const ch = text[i];
    if ((ch === "(" || ch === ")" || ch === ":") && isEscapedAt(text, i)) continue;
    if (ch === "(") {
      depth++;
      continue;
    }
    if (ch === ")") {
      depth--;
      if (depth === 0) {
        if (lastTopColon <= openIndex + 1) return null;
        const weightStr = text.slice(lastTopColon + 1, i).trim();
        if (!STRICT_NUMBER_RE.test(weightStr)) return null;
        const core = text.slice(openIndex + 1, lastTopColon);
        if (!core.trim()) return null;
        const weight = parseFloat(weightStr);
        if (!Number.isFinite(weight)) return null;
        return { start: openIndex, end: i + 1, core, weight, style: "webui" };
      }
      continue;
    }
    if (ch === ":" && depth === 1) lastTopColon = i;
  }
  return null;
}

function canStartNovelAISpan(text, index) {
  if (index === 0) return true;
  const prev = text[index - 1];
  if (/[A-Za-z_]/.test(prev)) return /^-?\d+\.\d+::/.test(text.slice(index));
  return !/\d/.test(prev);
}

function naiNumberClosesAt(text, end) {
  let i = end;
  while (i < text.length && (text[i] === " " || text[i] === "\t")) i++;
  if (i >= text.length) return true;
  return ",\n}]".includes(text[i]);
}

function findNovelAIWeightSpan(text, startIndex) {
  if (!canStartNovelAISpan(text, startIndex)) return null;
  const openMatch = NOVELAI_OPEN_RE.exec(text.slice(startIndex));
  if (!openMatch) return null;

  const weight = parseFloat(openMatch[1]);
  if (!Number.isFinite(weight)) return null;

  const contentStart = startIndex + openMatch[0].length;
  if (naiNumberClosesAt(text, contentStart)) return null;

  // 중첩된 숫자 강조(예: `1.1::1.2::tag ::`)를 추적해 가장 바깥 닫기 `::` 를 찾는다.
  let depth = 1;
  let i = contentStart;
  while (i < text.length) {
    if (text.startsWith("::", i)) {
      depth--;
      if (depth === 0) {
        const core = text.slice(contentStart, i).trim();
        if (!core) return null;
        return { start: startIndex, end: i + 2, core, weight, style: "novelai" };
      }
      i += 2;
      continue;
    }
    const ch = text[i];
    if ((ch >= "0" && ch <= "9") || ch === "-" || ch === ".") {
      if (canStartNovelAISpan(text, i)) {
        const nested = NOVELAI_OPEN_RE.exec(text.slice(i));
        if (nested) {
          const nestedEnd = i + nested[0].length;
          if (naiNumberClosesAt(text, nestedEnd)) {
            // `1.1::year 2024::` 처럼 숫자로 끝나는 태그의 닫기
            depth--;
            if (depth === 0) {
              const core = text.slice(contentStart, nestedEnd - 2).trim();
              if (!core) return null;
              return { start: startIndex, end: nestedEnd, core, weight, style: "novelai" };
            }
          } else {
            depth++;
          }
          i = nestedEnd;
          continue;
        }
      }
    }
    i++;
  }
  return null;
}

function findBracketWeightSpan(text, openIndex, openChar, closeChar, style) {
  let openCount = 0;
  let i = openIndex;
  while (i < text.length && text[i] === openChar && !isEscapedAt(text, i)) {
    openCount++;
    i++;
  }
  if (openCount === 0) return null;

  const contentStart = i;
  while (i < text.length) {
    const ch = text[i];
    if ((ch === openChar || ch === closeChar) && isEscapedAt(text, i)) {
      i++;
      continue;
    }
    if (ch === openChar) return null;
    if (ch === closeChar) {
      let closeCount = 0;
      const closeStart = i;
      while (i < text.length && text[i] === closeChar && !isEscapedAt(text, i)) {
        closeCount++;
        i++;
      }
      if (closeCount !== openCount) return null;
      const core = text.slice(contentStart, closeStart);
      if (!core.trim()) return null;
      const weight = style === "brace" ? roundWeight(1.0 + openCount * 0.1) : roundWeight(1.0 - openCount * 0.1);
      return { start: openIndex, end: closeStart + closeCount, core, weight, style };
    }
    i++;
  }
  return null;
}

/**
 * 프롬프트 본문에서 가중치 표기의 문자 오프셋을 추출한다.
 */
export function tokenizeWeights(text) {
  if (!text) return [];
  const out = [];
  let i = 0;

  while (i < text.length) {
    const ch = text[i];
    if (ch === "(" && !isEscapedAt(text, i)) {
      const span = findWebuiWeightSpan(text, i);
      if (span) {
        out.push(span);
        i = span.end;
        continue;
      }
    } else if (ch === "{" && !isEscapedAt(text, i)) {
      const span = findBracketWeightSpan(text, i, "{", "}", "brace");
      if (span) {
        out.push(span);
        i = span.end;
        continue;
      }
    } else if (ch === "[" && !isEscapedAt(text, i)) {
      const span = findBracketWeightSpan(text, i, "[", "]", "bracket");
      if (span) {
        out.push(span);
        i = span.end;
        continue;
      }
    } else if ((ch >= "0" && ch <= "9") || ch === "-" || ch === ".") {
      const span = findNovelAIWeightSpan(text, i);
      if (span) {
        out.push(span);
        i = span.end;
        continue;
      }
    }
    i++;
  }
  return out;
}

/**
 * 프롬프트 본문의 가중치 표기로 모드를 추론한다. 표기가 없으면 fallback 을 돌려준다.
 */
export function detectWeightMode(text, fallback = "webui") {
  if (text) {
    if (DETECT_NAI_NUM_RE.test(text)) return "novelai";
    if (DETECT_WEBUI_RE.test(text)) return "webui";
    if (DETECT_NAI_V3_RE.test(text)) return "novelai-v3";
  }
  return fallback;
}

function countLeadingChar(text, ch) {
  let count = 0;
  while (count < text.length && text[count] === ch) count++;
  return count;
}

function unwrapNestedCore(core) {
  let current = core.trim();
  for (let depth = 0; depth < 12; depth++) {
    const innerSpans = tokenizeWeights(current);
    if (innerSpans.length === 1 && innerSpans[0].start === 0 && innerSpans[0].end === current.length) {
      current = innerSpans[0].core.trim();
      continue;
    }
    break;
  }
  return current;
}

function signedBracketDepth(text, span) {
  const raw = text.slice(span.start, span.end);
  if (span.style === "brace") return countLeadingChar(raw, "{");
  if (span.style === "bracket") return -countLeadingChar(raw, "[");
  return Math.round((span.weight - 1.0) / DEFAULT_WEIGHT_STEP);
}

function formatWeightedText(core, nextWeight, mode, keepDefaultWeight) {
  if (Math.abs(nextWeight - 1.0) < 1e-6) {
    if (!keepDefaultWeight) return core;
    return mode === "webui" ? `(${core}:1.0)` : `1.0::${core} ::`;
  }
  const formatted = formatWeightNumber(nextWeight);
  if (mode === "webui") return `(${core}:${formatted})`;
  return `${formatted}::${core} ::`;
}

function formatNovelAIV3(core, depth) {
  const clamped = clamp(depth, -NOVELAI_V3_MAX_DEPTH, NOVELAI_V3_MAX_DEPTH);
  if (clamped === 0) return core;
  if (clamped > 0) return `${"{".repeat(clamped)}${core}${"}".repeat(clamped)}`;
  return `${"[".repeat(-clamped)}${core}${"]".repeat(-clamped)}`;
}

function adjustedWeight(text, start, end, options, span) {
  const { mode, direction, step = DEFAULT_WEIGHT_STEP, keepDefaultWeight = false } = options;
  const core = span ? unwrapNestedCore(span.core) : text.slice(start, end);
  if (mode === "novelai-v3") {
    const depth = span ? signedBracketDepth(text, span) : 0;
    return formatNovelAIV3(core, depth + direction);
  }
  const min = mode === "novelai" ? NOVELAI_WEIGHT_MIN : WEBUI_WEIGHT_MIN;
  const max = mode === "novelai" ? NOVELAI_WEIGHT_MAX : WEBUI_WEIGHT_MAX;
  const weight = roundWeight(clamp((span?.weight ?? 1.0) + direction * step, min, max));
  return formatWeightedText(core, weight, mode, keepDefaultWeight);
}

function isDelimiterChar(ch) {
  return ch === "," || ch === ";" || ch === "\n" || ch === "\r";
}

function trimSelectionRange(text, rawStart, rawEnd) {
  let start = rawStart;
  let end = rawEnd;

  while (start < end && /\s/.test(text[start])) start++;
  while (start < end && (text[start] === "," || text[start] === ";")) {
    start++;
    while (start < end && /\s/.test(text[start])) start++;
  }
  while (end > start && /\s/.test(text[end - 1])) end--;
  while (end > start && (text[end - 1] === "," || text[end - 1] === ";")) {
    end--;
    while (end > start && /\s/.test(text[end - 1])) end--;
  }
  if (start >= end) return null;
  return { start, end };
}

function isSentenceLikeChunk(chunk) {
  const words = chunk.split(/\s+/).filter(Boolean);
  if (words.length > NATURAL_FALLBACK_MAX_WORDS) return true;
  if (chunk.length > NATURAL_FALLBACK_MAX_CHARS) return true;
  if (/(?<!\d)\.(?:\s|$)/.test(chunk)) return true;
  return false;
}

function findWordTokenAtCaret(text, caret, boundStart, boundEnd) {
  let pos = clamp(caret, boundStart, boundEnd);
  if (pos === boundEnd && pos > boundStart && /\s/.test(text[pos - 1])) return null;
  if (pos < boundEnd && /\s/.test(text[pos])) {
    if (pos > boundStart && !/\s/.test(text[pos - 1])) pos -= 1;
    else return null;
  }

  let start = pos;
  while (start > boundStart && !/\s/.test(text[start - 1])) start--;
  let end = pos;
  while (end < boundEnd && !/\s/.test(text[end])) end++;

  const raw = text.slice(start, end);
  const leadMatch = WORD_PUNCT_LEAD_RE.exec(raw);
  const trailMatch = WORD_PUNCT_TRAIL_RE.exec(raw);
  if (leadMatch) start += leadMatch[0].length;
  if (trailMatch && end - trailMatch[0].length > start) end -= trailMatch[0].length;

  if (start >= end || !text.slice(start, end).replace(WORD_PUNCT_TRIM_RE, "").trim()) return null;
  return { start, end };
}

function findCollapsedTargetRange(text, caret, spans) {
  let boundStart = 0;
  let boundEnd = text.length;

  for (const span of spans) {
    if (span.end <= caret && span.end > boundStart) boundStart = span.end;
    if (span.start >= caret && span.start < boundEnd) boundEnd = span.start;
  }

  let chunkStart = caret;
  while (chunkStart > boundStart && !isDelimiterChar(text[chunkStart - 1])) chunkStart--;
  let chunkEnd = caret;
  while (chunkEnd < boundEnd && !isDelimiterChar(text[chunkEnd])) chunkEnd++;

  let trimmedStart = chunkStart;
  while (trimmedStart < chunkEnd && /\s/.test(text[trimmedStart])) trimmedStart++;
  let trimmedEnd = chunkEnd;
  while (trimmedEnd > trimmedStart && /\s/.test(text[trimmedEnd - 1])) trimmedEnd--;

  if (trimmedStart >= trimmedEnd) return null;

  const chunk = text.slice(trimmedStart, trimmedEnd);
  if (isSentenceLikeChunk(chunk)) return findWordTokenAtCaret(text, caret, trimmedStart, trimmedEnd);
  return { start: trimmedStart, end: trimmedEnd };
}

/**
 * 선택 영역 또는 커서 위치의 태그 가중치를 조절하고, 교체 정보와 연타용 새 선택 범위를 돌려준다.
 */
export function adjustPromptWeight(text, selectionStart, selectionEnd, options) {
  if (!text) return null;

  const rawStart = clamp(Math.min(selectionStart, selectionEnd), 0, text.length);
  const rawEnd = clamp(Math.max(selectionStart, selectionEnd), 0, text.length);
  const isCollapsed = rawStart === rawEnd;
  const spans = tokenizeWeights(text);

  const enclosing = isCollapsed
    ? spans.find((span) => span.start <= rawStart && rawStart <= span.end)
    : undefined;
  const range = isCollapsed
    ? enclosing ?? findCollapsedTargetRange(text, rawStart, spans)
    : trimSelectionRange(text, rawStart, rawEnd);
  if (!range) return null;

  const selected = spans.filter((span) => span.start < range.end && span.end > range.start);
  const start = Math.min(range.start, selected[0]?.start ?? range.start);
  const end = Math.max(range.end, selected.at(-1)?.end ?? range.end);

  const adjustPlain = (from, to) => {
    const part = trimSelectionRange(text, from, to);
    if (!part) return text.slice(from, to);
    return text.slice(from, part.start)
      + adjustedWeight(text, part.start, part.end, options)
      + text.slice(part.end, to);
  };

  let cursor = start;
  let replacement = "";
  for (const span of selected) {
    replacement += adjustPlain(cursor, span.start);
    replacement += adjustedWeight(text, span.start, span.end, options, span);
    cursor = span.end;
  }
  replacement += adjustPlain(cursor, end);

  return {
    value: text.slice(0, start) + replacement + text.slice(end),
    selectionStart: start,
    selectionEnd: start + replacement.length,
    replaceStart: start,
    replaceEnd: end,
    replacement,
  };
}

/**
 * 하이라이트 칠할 구간을 줄바꿈·연속 공백(2칸 이상)에서 분리한다.
 */
export function splitPaintedRuns(text) {
  const runs = [];
  const gap = /[^\S\n]*\n\s*|[^\S\n]{2,}/g;
  let cursor = 0;
  let match;
  while ((match = gap.exec(text)) !== null) {
    if (match.index > cursor) runs.push({ text: text.slice(cursor, match.index), painted: true });
    runs.push({ text: match[0], painted: false });
    cursor = match.index + match[0].length;
  }
  if (cursor < text.length) runs.push({ text: text.slice(cursor), painted: true });
  return runs;
}
