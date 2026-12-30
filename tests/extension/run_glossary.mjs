// Python ↔ JS 한영 태그 사전 검색 엔진(glossary.js) 교차 검증 러너.
import { readFileSync } from "node:fs";
import { TagPack } from "../../extension/engine/core.js";
import { searchGlossary } from "../../extension/engine/glossary.js";

const payload = JSON.parse(readFileSync(0, "utf8"));
const pack = new TagPack(payload.pack);
const glossary = payload.glossary;
const results = payload.cases.map((c) => searchGlossary(c.query, pack, glossary, {
  category: c.category || "",
  maxRating: c.max_rating || "e",
  excludeInference: Boolean(c.exclude_inference),
  limit: c.limit ?? 30,
}));

process.stdout.write(JSON.stringify(results));
