// 브라우저 textarea / input 용 Ctrl+↑/↓ 가중치 조절 어댑터.
//
// - Ctrl+↑/↓: 기본 0.1 단위 조절
// - Ctrl+Shift+↑/↓: 0.05 미세 조절
// - execCommand("insertText") 로 교체 구간만 반영해 브라우저 Ctrl+Z 실행취소 스택과 스크롤을 보존한다.
// - import 만으로 어떤 부작용도 일으키지 않는다(ComfyUI js/ 자동 import 호환).

import { DEFAULT_WEIGHT_STEP, FINE_WEIGHT_STEP, adjustPromptWeight, detectWeightMode } from "./weight.js";

function replaceRange(el, start, end, replacement, fullValue) {
  const scrollTop = el.scrollTop;
  el.setSelectionRange(start, end);
  let applied = false;
  if (typeof document !== "undefined" && typeof document.execCommand === "function") {
    try {
      applied = document.execCommand("insertText", false, replacement) && el.value === fullValue;
    } catch {
      applied = false;
    }
  }
  if (!applied) {
    const proto = el instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    const setter = Object.getOwnPropertyDescriptor(proto, "value")?.set;
    if (setter) setter.call(el, fullValue);
    else el.value = fullValue;
    el.dispatchEvent(new InputEvent("input", { bubbles: true, inputType: "insertReplacementText", data: replacement }));
  }
  el.scrollTop = scrollTop;
}

/**
 * textarea / text input 에 Ctrl+↑/↓ (0.1) 및 Ctrl+Shift+↑/↓ (0.05) 가중치 조절을 연결한다.
 * getOptions 는 `{ mode?: "webui"|"novelai"|"novelai-v3"|"auto", fallbackMode?, keepDefaultWeight?, step?, fineStep?, onApplied? }` 를 반환한다.
 * 반환값은 리스너 해제 함수다.
 */
export function attachWeightShortcut(el, getOptions = () => ({})) {
  const onKeyDown = (event) => {
    if (event.defaultPrevented || event.isComposing || event.altKey) return;
    if (!(event.ctrlKey || event.metaKey)) return;
    if (event.key !== "ArrowUp" && event.key !== "ArrowDown") return;
    if (el.readOnly || el.disabled) return;

    const opts = typeof getOptions === "function" ? (getOptions(el) || {}) : (getOptions || {});
    const fallback = opts.fallbackMode || "webui";
    const mode = !opts.mode || opts.mode === "auto" ? detectWeightMode(el.value, fallback) : opts.mode;
    const direction = event.key === "ArrowUp" ? 1 : -1;
    const step = event.shiftKey ? (opts.fineStep ?? FINE_WEIGHT_STEP) : (opts.step ?? DEFAULT_WEIGHT_STEP);
    const result = adjustPromptWeight(el.value, el.selectionStart ?? 0, el.selectionEnd ?? 0, {
      mode,
      direction,
      step,
      keepDefaultWeight: Boolean(opts.keepDefaultWeight),
    });
    if (!result) return;

    event.preventDefault();
    replaceRange(el, result.replaceStart, result.replaceEnd, result.replacement, result.value);
    el.setSelectionRange(result.selectionStart, result.selectionEnd);
    if (typeof opts.onApplied === "function") opts.onApplied(result, el);
  };

  el.addEventListener("keydown", onKeyDown);
  return () => el.removeEventListener("keydown", onKeyDown);
}
