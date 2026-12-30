export type PromptWeightMode = "webui" | "novelai" | "novelai-v3";

export type WeightSpanStyle = "webui" | "novelai" | "brace" | "bracket";

export interface WeightSpan {
  start: number;
  end: number;
  core: string;
  weight: number;
  style: WeightSpanStyle;
}

export interface AdjustPromptWeightOptions {
  mode: PromptWeightMode;
  direction: 1 | -1;
  step?: number;
  keepDefaultWeight?: boolean;
}

export interface AdjustPromptWeightResult {
  value: string;
  selectionStart: number;
  selectionEnd: number;
  replaceStart: number;
  replaceEnd: number;
  replacement: string;
}

export interface PaintedRun {
  text: string;
  painted: boolean;
}

export interface ParenthesisValidation {
  isValid: boolean;
  error?: string;
}

export declare const DEFAULT_WEIGHT_STEP: number;
export declare const FINE_WEIGHT_STEP: number;

export declare function formatWeightNumber(value: number): string;
export declare function isEscapedAt(text: string, index: number): boolean;
export declare function validateParentheses(text: string): ParenthesisValidation;
export declare function tokenizeWeights(text: string): WeightSpan[];
export declare function detectWeightMode(text: string, fallback?: PromptWeightMode): PromptWeightMode;
export declare function adjustPromptWeight(
  text: string,
  selectionStart: number,
  selectionEnd: number,
  options: AdjustPromptWeightOptions,
): AdjustPromptWeightResult | null;
export declare function splitPaintedRuns(text: string): PaintedRun[];
