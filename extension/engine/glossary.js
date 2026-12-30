// 한영 태그 사전(glossary) 검색·랭킹 JS 동등 모듈(크롬 확장용, Zero-dep).
// Python 정본(`tools/glossary.py`)과 동일한 정규화·외래어 완화·자모 매칭·점수 규칙을 유지한다.

const RATINGS = ["g", "s", "q", "e"];
const WORD_SEP_RE = /[\s()\[\]{},./·•:：\-–—]+/;
const HANGUL_RE = /[\u3131-\u3163\uac00-\ud7a3]/;

const CHOSEONG = [
  "ㄱ", "ㄲ", "ㄴ", "ㄷ", "ㄸ", "ㄹ", "ㅁ", "ㅂ", "ㅃ",
  "ㅅ", "ㅆ", "ㅇ", "ㅈ", "ㅉ", "ㅊ", "ㅋ", "ㅌ", "ㅍ", "ㅎ",
];
const JUNGSEONG = [
  "ㅏ", "ㅐ", "ㅑ", "ㅒ", "ㅓ", "ㅔ", "ㅕ", "ㅖ", "ㅗ", "ㅘ", "ㅙ",
  "ㅚ", "ㅛ", "ㅜ", "ㅝ", "ㅞ", "ㅟ", "ㅠ", "ㅡ", "ㅢ", "ㅣ",
];
const JONGSEONG = [
  "", "ㄱ", "ㄲ", "ㄱㅅ", "ㄴ", "ㄴㅈ", "ㄴㅎ", "ㄷ", "ㄹ", "ㄹㄱ", "ㄹㅁ",
  "ㄹㅂ", "ㄹㅅ", "ㄹㅌ", "ㄹㅍ", "ㄹㅎ", "ㅁ", "ㅂ", "ㅂㅅ", "ㅅ", "ㅆ",
  "ㅇ", "ㅈ", "ㅊ", "ㅋ", "ㅌ", "ㅍ", "ㅎ",
];
const YU_TO_U_CHO = new Set([9, 10, 12, 13, 14, 16, 17]);
const PALATAL_CHO = new Set([12, 13, 14]);

function normQuery(text) {
  return String(text || "").replaceAll("_", " ").trim().toLowerCase().replace(/\s+/g, " ");
}

function compact(normText) {
  return normText.replaceAll(" ", "");
}

export function hasHangul(text) {
  return HANGUL_RE.test(String(text || ""));
}

export function isLoneJamo(text) {
  const s = String(text || "").trim();
  if (s.length !== 1) return false;
  const code = s.charCodeAt(0);
  return code >= 0x3131 && code <= 0x3163;
}

export function hangulJamo(text) {
  let out = "";
  for (let i = 0; i < text.length; i += 1) {
    const ch = text[i];
    if (ch === " ") continue;
    const code = ch.charCodeAt(0);
    if (code >= 0xac00 && code <= 0xd7a3) {
      const idx = code - 0xac00;
      const cho = Math.floor(idx / 588);
      const jung = Math.floor((idx % 588) / 28);
      const jong = idx % 28;
      out += CHOSEONG[cho] + JUNGSEONG[jung] + (jong ? JONGSEONG[jong] : "");
    } else {
      out += ch;
    }
  }
  return out;
}

export function loanwordFold(text) {
  let out = "";
  for (let i = 0; i < text.length; i += 1) {
    const ch = text[i];
    if (ch === " ") continue;
    const code = ch.charCodeAt(0);
    if (code >= 0xac00 && code <= 0xd7a3) {
      const idx = code - 0xac00;
      const cho = Math.floor(idx / 588);
      let jung = Math.floor((idx % 588) / 28);
      const jong = idx % 28;
      if (jung === 1 || jung === 3 || jung === 7) {
        jung = 5;
      } else if (jung === 17 && YU_TO_U_CHO.has(cho)) {
        jung = 13;
      } else if (PALATAL_CHO.has(cho) && (jung === 2 || jung === 6 || jung === 12)) {
        jung = jung === 2 ? 0 : (jung === 6 ? 4 : 8);
      } else if (cho === 9 && jung === 15) {
        jung = 5;
      }
      out += String.fromCharCode(0xac00 + cho * 588 + jung * 28 + jong);
    } else {
      out += ch;
    }
  }
  return out;
}

function splitWords(normText) {
  if (!normText) return [];
  return normText.split(WORD_SEP_RE).filter(Boolean);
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

function prepareQuery(query) {
  const q = normQuery(query);
  const qCmp = compact(q);
  const hangul = hasHangul(q);
  const useFold = hangul && qCmp.length >= 2;
  const qFold = useFold ? loanwordFold(qCmp) : "";
  const qJamo = hangul ? hangulJamo(qCmp) : "";
  const qFoldJamo = useFold ? hangulJamo(qFold) : "";
  const useJamo = hangul && qJamo.length >= 3;
  const tokens = q ? q.split(" ").filter(Boolean) : [];
  const tokenSpecs = tokens.map((tok) => {
    const tCmp = compact(tok);
    const tHangul = hasHangul(tok);
    const tFold = tHangul && tCmp.length >= 2 ? loanwordFold(tCmp) : "";
    let tJamo = tHangul ? hangulJamo(tCmp) : "";
    if (tJamo.length < 3) tJamo = "";
    const tFoldJamo = tFold && tJamo.length >= 3 ? hangulJamo(tFold) : "";
    return [tok, tCmp, tFold, tJamo, tFoldJamo];
  });
  return { q, qCmp, hangul, useFold, qFold, qJamo, qFoldJamo, useJamo, tokens, tokenSpecs };
}

function prepareEntry(key, ko, kw, desc) {
  const keyCmp = key.replaceAll(" ", "");
  const koLow = normQuery(ko);
  const koCmp = compact(koLow);
  const koWords = splitWords(koLow);
  const koFold = koCmp ? loanwordFold(koCmp) : "";
  const koFoldWords = koWords.map((w) => loanwordFold(w));
  const koJamo = koCmp ? hangulJamo(koCmp) : "";
  const koFoldJamo = koFold ? hangulJamo(koFold) : "";

  const kwItems = [];
  for (const item of kw) {
    const kLow = normQuery(item);
    if (!kLow) continue;
    const kCmp = compact(kLow);
    const kFold = loanwordFold(kCmp);
    const kJamo = hangulJamo(kCmp);
    const kFoldJamo = hangulJamo(kFold);
    kwItems.push([kLow, kCmp, kFold, kJamo, kFoldJamo]);
  }

  const descLow = normQuery(desc);
  return {
    key,
    keyCmp,
    koLow,
    koCmp,
    koWords,
    koFold,
    koFoldWords,
    koJamo,
    koFoldJamo,
    kwItems,
    descLow,
    _descCmp: null,
    _descFold: null,
    _hayRaw: null,
    _hayFold: null,
    _hayJamo: null,
  };
}

function getDescCmp(pe) {
  if (pe._descCmp === null) pe._descCmp = pe.descLow ? compact(pe.descLow) : "";
  return pe._descCmp;
}

function getDescFold(pe) {
  if (pe._descFold === null) {
    const dc = getDescCmp(pe);
    pe._descFold = dc ? loanwordFold(dc) : "";
  }
  return pe._descFold;
}

function getHayRaw(pe) {
  if (pe._hayRaw === null) {
    const parts = [pe.key, pe.koLow, ...pe.kwItems.map((k) => k[0]), pe.descLow].filter(Boolean);
    pe._hayRaw = parts.join(" ");
  }
  return pe._hayRaw;
}

function getHayFold(pe) {
  if (pe._hayFold === null) {
    const parts = [pe.keyCmp, pe.koFold, ...pe.kwItems.map((k) => k[2]), getDescFold(pe)].filter(Boolean);
    pe._hayFold = parts.join(" ");
  }
  return pe._hayFold;
}

function getHayJamo(pe) {
  if (pe._hayJamo === null) {
    const parts = [pe.koJamo, pe.koFoldJamo];
    for (const k of pe.kwItems) {
      parts.push(k[3], k[4]);
    }
    pe._hayJamo = parts.filter(Boolean).join(" ");
  }
  return pe._hayJamo;
}

function scorePrepared(pq, pe) {
  const { q, qCmp, useFold, qFold, useJamo, qJamo, qFoldJamo } = pq;
  if (!q) return [1, "browse"];

  let best = 0;
  let reason = "";

  // 1) 영문 태그명
  const { key, keyCmp } = pe;
  if (key === q) {
    best = 1000;
    reason = "en_exact";
  } else if (qCmp !== q && keyCmp === qCmp) {
    best = 870;
    reason = "en_compact_exact";
  } else if (key.startsWith(q)) {
    best = 850;
    reason = "en_prefix";
  } else if (qCmp !== q && keyCmp.startsWith(qCmp)) {
    best = 770;
    reason = "en_compact_prefix";
  } else if (key.includes(q)) {
    best = 650;
    reason = "en_sub";
  } else if (qCmp !== q && keyCmp.includes(qCmp)) {
    best = 645;
    reason = "en_compact_sub";
  }

  // 2) 한글명
  if (pe.koLow) {
    if (pe.koLow === q) {
      if (900 > best) { best = 900; reason = "ko_exact"; }
    } else if (pe.koCmp === qCmp) {
      if (880 > best) { best = 880; reason = "ko_compact_exact"; }
    } else if (useFold && pe.koFold === qFold) {
      if (840 > best) { best = 840; reason = "ko_fold_exact"; }
    } else if (pe.koLow.startsWith(q)) {
      if (780 > best) { best = 780; reason = "ko_prefix"; }
    } else if (pe.koCmp.startsWith(qCmp)) {
      if (765 > best) { best = 765; reason = "ko_compact_prefix"; }
    } else if (pe.koWords.includes(q)) {
      if (760 > best) { best = 760; reason = "ko_word"; }
    } else if (useFold && pe.koFold.startsWith(qFold)) {
      if (720 > best) { best = 720; reason = "ko_fold_prefix"; }
    } else if (useFold && pe.koFoldWords.includes(qFold)) {
      if (710 > best) { best = 710; reason = "ko_fold_word"; }
    } else if (pe.koLow.includes(q)) {
      if (680 > best) { best = 680; reason = "ko_sub"; }
    } else if (pe.koCmp.includes(qCmp)) {
      if (670 > best) { best = 670; reason = "ko_compact_sub"; }
    } else if (useFold && pe.koFold.includes(qFold)) {
      if (640 > best) { best = 640; reason = "ko_fold_sub"; }
    } else if (useJamo && (pe.koJamo.startsWith(qJamo) || (useFold && pe.koFoldJamo.startsWith(qFoldJamo)))) {
      if (635 > best) { best = 635; reason = "ko_jamo_prefix"; }
    } else if (useJamo && (pe.koJamo.includes(qJamo) || (useFold && pe.koFoldJamo.includes(qFoldJamo)))) {
      if (585 > best) { best = 585; reason = "ko_jamo_sub"; }
    }
  }

  // 3) 키워드
  if (best < 750) {
    for (const [kLow, kCmp, kFold, kJamo, kFoldJamo] of pe.kwItems) {
      if (kLow === q) {
        if (750 > best) { best = 750; reason = "kw_exact"; break; }
      } else if (kCmp === qCmp) {
        if (735 > best) { best = 735; reason = "kw_compact_exact"; }
      } else if (useFold && kFold === qFold) {
        if (705 > best) { best = 705; reason = "kw_fold_exact"; }
      } else if (kLow.startsWith(q)) {
        if (660 > best) { best = 660; reason = "kw_prefix"; }
      } else if (kCmp.startsWith(qCmp)) {
        if (655 > best) { best = 655; reason = "kw_compact_prefix"; }
      } else if (kLow.includes(q)) {
        if (620 > best) { best = 620; reason = "kw_sub"; }
      } else if (kCmp.includes(qCmp)) {
        if (615 > best) { best = 615; reason = "kw_compact_sub"; }
      } else if (useFold && kFold.startsWith(qFold)) {
        if (610 > best) { best = 610; reason = "kw_fold_prefix"; }
      } else if (useFold && kFold.includes(qFold)) {
        if (595 > best) { best = 595; reason = "kw_fold_sub"; }
      } else if (useJamo && (kJamo.startsWith(qJamo) || (useFold && kFoldJamo.startsWith(qFoldJamo)))) {
        if (575 > best) { best = 575; reason = "kw_jamo_prefix"; }
      } else if (useJamo && (kJamo.includes(qJamo) || (useFold && kFoldJamo.includes(qFoldJamo)))) {
        if (560 > best) { best = 560; reason = "kw_jamo_sub"; }
      }
    }
  }

  // 4) 다중 단어 AND 폴백
  if (best === 0 && pq.tokens.length > 1) {
    const hayRaw = getHayRaw(pe);
    let hayFold = null;
    let hayJamo = null;
    let matchedAll = true;
    for (const [tok, _tCmp, tFold, tJamo, tFoldJamo] of pq.tokenSpecs) {
      if (hayRaw.includes(tok)) continue;
      if (tFold) {
        if (hayFold === null) hayFold = getHayFold(pe);
        if (hayFold.includes(tFold)) continue;
      }
      if (tJamo) {
        if (hayJamo === null) hayJamo = getHayJamo(pe);
        if (hayJamo.includes(tJamo) || (tFoldJamo && hayJamo.includes(tFoldJamo))) continue;
      }
      matchedAll = false;
      break;
    }
    if (matchedAll) {
      best = 500;
      reason = "multi_all";
    }
  }

  // 5) 설명문 폴백
  if (best === 0 && pe.descLow) {
    if (pe.descLow.includes(q)) {
      best = 450;
      reason = "desc_sub";
    } else if (qCmp !== q && getDescCmp(pe).includes(qCmp)) {
      best = 440;
      reason = "desc_compact_sub";
    } else if (useFold && getDescFold(pe).includes(qFold)) {
      best = 430;
      reason = "desc_fold_sub";
    }
  }

  return [best, reason];
}

// 사전 객체(glossary)당 준비된 엔트리 색인을 WeakMap으로 캐싱해 반복 입력을 고속화한다.
const PREPARED_CACHE = new WeakMap();

function getPreparedMap(glossary) {
  if (!glossary || typeof glossary !== "object") return new Map();
  let map = PREPARED_CACHE.get(glossary);
  if (map) return map;
  map = new Map();
  const entries = glossary.entries || {};
  for (const key of Object.keys(entries)) {
    const entry = entries[key] || {};
    map.set(key, prepareEntry(key, String(entry.ko || ""), Array.isArray(entry.kw) ? entry.kw : [], String(entry.desc || "")));
  }
  PREPARED_CACHE.set(glossary, map);
  return map;
}

export function searchGlossary(query, pack, glossary, options = {}) {
  const { category = "", maxRating = "e", excludeInference = false, limit = 30 } = options;
  const pq = prepareQuery(query);
  const { q } = pq;
  const entries = glossary?.entries || {};
  const preparedMap = getPreparedMap(glossary);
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
    const pe = preparedMap.get(key) || prepareEntry(key, ko, kw, desc);
    let [score, match] = scorePrepared(pq, pe);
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
