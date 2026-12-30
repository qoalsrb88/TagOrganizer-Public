// Python ↔ JS 가중치 조절 모듈(weight.js) 교차 검증 러너.
import { readFileSync } from "node:fs";
import { adjustPromptWeight, detectWeightMode, splitPaintedRuns, tokenizeWeights, validateParentheses } from "../../extension/editor/weight.js";

const payload = JSON.parse(readFileSync(0, "utf8"));
const results = payload.cases.map((c) => {
  if (c.op === "tokenize") {
    return tokenizeWeights(c.text);
  }
  if (c.op === "detect") {
    return detectWeightMode(c.text, c.fallback);
  }
  if (c.op === "runs") {
    return splitPaintedRuns(c.text);
  }
  if (c.op === "validate") {
    return validateParentheses(c.text);
  }
  return adjustPromptWeight(c.text, c.start, c.end, {
    mode: c.mode,
    direction: c.direction,
    step: c.step,
    keepDefaultWeight: Boolean(c.keepDefaultWeight),
  });
});

process.stdout.write(JSON.stringify(results));
