// 한영 태그 사전(glossary) 검색·랭킹 JS 동등 모듈(크롬 확장용, Zero-dep).
// Python 정본(`tools/glossary.py`)과 동일한 점수 규칙·필터를 유지한다.

const RATINGS = ["g", "s", "q", "e"];

function normQuery(text) {
  return String(text || "").replaceAll("_", " ").trim().toLowerCase().replace(/\s+/g, " ");
}

export function taxonomyLabels(pack) {
  const labels = new Map();
  if (!pack?.taxonomy) return labels;
  for (const c of pack.taxonomy.categories || []) {
    const clabel = c.label ?? c.id;
    labels.set(c.id, clabel);
    for (const s of c.subs || []) {
      labels.set(`${c.id}/${s.id}`, `${clabel} → ${s.label ?? s.id}`);
    }
  }
  for (const s of pack.taxonomy.system || []) {
    if (!labels.has(s.id)) labels.set(s.id, s.label ?? s.id);
  }
  return labels;
}

function matchesCategory(primary, category) {
  if (!category) return true;
  const cat = category.trim().toLowerCase();
  if (cat.includes("/")) return primary === cat;
  return primary === cat || primary.startsWith(`${cat}/`);
}

function scoreEntry(q, tokens, key, ko, kw, desc) {
  if (!q) return [1, "browse"];

  let best = 0;
  let reason = "";

  if (key === q) {
    best = 1000;
    reason = "en_exact";
  } else if (key.startsWith(q)) {
    if (850 > best) { best = 850; reason = "en_prefix"; }
  } else if (key.includes(q)) {
    if (650 > best) { best = 650; reason = "en_sub"; }
  }

  const koLow = normQuery(ko);
  if (koLow) {
    if (koLow === q && 900 > best) { best = 900; reason = "ko_exact"; }
    else if (koLow.startsWith(q) && 780 > best) { best = 780; reason = "ko_prefix"; }
    else if (koLow.includes(q) && 680 > best) { best = 680; reason = "ko_sub"; }
  }

  for (const item of kw) {
    const kLow = normQuery(item);
    if (!kLow) continue;
    if (kLow === q && 750 > best) { best = 750; reason = "kw_exact"; }
    else if (kLow.startsWith(q) && 660 > best) { best = 660; reason = "kw_prefix"; }
    else if (kLow.includes(q) && 620 > best) { best = 620; reason = "kw_sub"; }
  }

  const descLow = normQuery(desc);
  if (descLow && descLow.includes(q) && 450 > best) {
    best = 450;
    reason = "desc_sub";
  }

  if (best === 0 && tokens.length > 1) {
    const haystack = [key, koLow, kw.map(normQuery).join(" "), descLow].filter(Boolean).join(" ");
    if (tokens.every((tok) => haystack.includes(tok))) {
      best = 500;
      reason = "multi_all";
    }
  }

  return [best, reason];
}

export function searchGlossary(query, pack, glossary, options = {}) {
  const { category = "", maxRating = "e", excludeInference = false, limit = 30 } = options;
  const q = normQuery(query);
  const tokens = q ? q.split(" ").filter(Boolean) : [];
  const entries = glossary?.entries || {};
  const maxRank = maxRating ? RATINGS.indexOf(maxRating) : RATINGS.length - 1;
  const labels = taxonomyLabels(pack);

  let aliasHitKey = "";
  if (q && pack) {
    const [info, viaAlias] = pack.resolve(q);
    if (info !== null && viaAlias) aliasHitKey = info.key;
  }

  const candidateKeys = Object.keys(entries);
  const seen = new Set(candidateKeys);
  if (aliasHitKey && !seen.has(aliasHitKey)) {
    candidateKeys.push(aliasHitKey);
    seen.add(aliasHitKey);
  }
  if (q && pack && !seen.has(q) && pack.get(q) !== null) {
    candidateKeys.push(q);
    seen.add(q);
  }

  const hits = [];
  for (const key of candidateKeys) {
    const entry = entries[key] || {};
    if (excludeInference && entry.inference) continue;

    const info = pack ? pack.get(key) : null;
    const primary = info !== null ? info.primary : "";
    if (category && !matchesCategory(primary, category)) continue;
    const rating = info !== null ? info.rating : "";
    if (rating && maxRank >= 0 && RATINGS.indexOf(rating) > maxRank) continue;

    const ko = String(entry.ko || "");
    const desc = String(entry.desc || "");
    const kw = Array.isArray(entry.kw) ? entry.kw : [];
    let [score, match] = scoreEntry(q, tokens, key, ko, kw, desc);
    if (key === aliasHitKey && 820 > score) {
      score = 820;
      match = "alias_exact";
    }
    if (score <= 0) continue;

    const count = info !== null ? info.count : Number(entry.count || 0);
    const categoryLabel = labels.get(primary) ?? (primary || String(entry.ext_cat || ""));
    hits.push({
      key,
      display: info !== null ? info.display : key,
      primary,
      category_label: categoryLabel,
      rating,
      count,
      ko,
      desc,
      kw,
      inference: Boolean(entry.inference),
      match,
      score,
    });
  }

  hits.sort((a, b) => (b.score - a.score) || (b.count - a.count) || (a.key < b.key ? -1 : a.key > b.key ? 1 : 0));
  return limit > 0 ? hits.slice(0, limit) : hits;
}
