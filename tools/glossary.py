"""한영 태그 사전(glossary) 임포트·3계층 병합·빌드·한영 검색 엔진.

외부 공유 CSV(예: autocomplete.csv)는 라이선스 경계를 지키기 위해 공개 저장소에 커밋하지 않고
`local/`(Git 미추적)로만 다룬다.

3계층 병합 우선순위 (뒤가 앞을 덮어씀):
  1) data/glossary/*.json          — 추후 자체 공용 사전(Track B 확장 슬롯)
  2) local/glossary/imported.json  — 외부 CSV 임포트 결과
  3) local/glossary/user.json      — 사용자 로컬 편집·추가 항목
최종 런타임 팩: local/glossary.json.gz (tagpack.json.gz 와 분리)
"""

from __future__ import annotations

import csv
import gzip
import json
import os
import re
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import bmk_tag_organizer_core as core

from . import tagdb

FORMAT = "tagorg-glossary"
SCHEMA = 1

PUBLIC_DIR = tagdb.ROOT / "data" / "glossary"
LOCAL_DIR = tagdb.ROOT / "local" / "glossary"
IMPORTED_PATH = LOCAL_DIR / "imported.json"
USER_PATH = LOCAL_DIR / "user.json"
GLOSSARY_PACK_PATH = tagdb.ROOT / "local" / "glossary.json.gz"

# "[대분류 → 소분류] 한글명: 설명문 / 키워드: a, b, c" 형식 파서
_DESC_RE = re.compile(r"^(?:\[([^\]]+)\]\s*)?([^:：]+)[:：]\s*(.*)$", re.DOTALL)
_KW_SPLIT_RE = re.compile(r"\s*/\s*키워드\s*[:：]\s*", re.IGNORECASE)
_INFERENCE_RE = re.compile(r"(?:^|[\s\[(])(?:추측|inference)\b", re.IGNORECASE)
_WS_RE = re.compile(r"\s+")

_CACHE: Dict[str, Tuple[Tuple[int, int], Dict[str, Any]]] = {}


def _norm_query(text: str) -> str:
    return _WS_RE.sub(" ", text.replace("_", " ").strip().lower())


def _split_keywords(raw: str) -> List[str]:
    if not raw:
        return []
    parts = [p.strip() for p in re.split(r"[,;/]", raw)] if re.search(r"[,;/]", raw) else raw.split()
    seen = set()
    out: List[str] = []
    for p in parts:
        clean = _WS_RE.sub(" ", p).strip()
        low = clean.lower()
        if clean and low not in seen:
            seen.add(low)
            out.append(clean)
    return out


def parse_autocomplete_row(tag: str, cat_id: str, count_str: str, raw_desc: str,
                           kaomoji: Iterable[str] = ()) -> Optional[Tuple[str, Dict[str, Any]]]:
    """단보루 태그툴 계열 autocomplete.csv 한 행을 사전 엔트리로 파싱한다."""
    raw_tag = (tag or "").strip()
    if not raw_tag:
        return None
    key = core.normalize_key(raw_tag, kaomoji)
    if not key:
        return None

    desc_full = (raw_desc or "").strip()
    kw_raw = ""
    parts = _KW_SPLIT_RE.split(desc_full, maxsplit=1)
    head_desc = parts[0].strip()
    if len(parts) > 1:
        kw_raw = parts[1].strip()

    ext_cat = ""
    ko = ""
    desc = head_desc
    m = _DESC_RE.match(head_desc)
    if m:
        ext_cat = (m.group(1) or "").strip()
        ko = (m.group(2) or "").strip()
        desc = (m.group(3) or "").strip()

    inference = bool(_INFERENCE_RE.search(ko) or _INFERENCE_RE.search(desc))
    try:
        count = int(count_str)
    except (TypeError, ValueError):
        count = 0

    entry: Dict[str, Any] = {
        "ko": ko,
        "desc": desc,
        "kw": _split_keywords(kw_raw),
        "inference": inference,
    }
    if ext_cat:
        entry["ext_cat"] = ext_cat
    if count > 0:
        entry["count"] = count
    if cat_id in ("0", "1", "3", "4", "5"):
        entry["csv_cat"] = int(cat_id)
    return key, entry


def parse_autocomplete_csv(
    csv_path: Path,
    pack: Optional[core.TagPack] = None,
    *,
    min_count: int = 0,
    general_only: bool = False,
) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, int]]:
    """외부 autocomplete.csv 를 읽어 필터 조건에 맞는 엔트리 딕셔너리와 통계를 돌려준다."""
    kaomoji = pack.kaomoji if pack is not None else frozenset()
    entries: Dict[str, Dict[str, Any]] = {}
    stats = {"total_rows": 0, "kept": 0, "skipped_count": 0, "skipped_category": 0, "inference": 0}

    with open(csv_path, "r", encoding="utf-8-sig", newline="") as f:
        for row in csv.reader(f):
            if len(row) < 4:
                continue
            stats["total_rows"] += 1
            parsed = parse_autocomplete_row(row[0], row[1], row[2], row[3], kaomoji)
            if parsed is None:
                continue
            key, entry = parsed

            info = pack.get(key) if pack is not None else None
            effective_count = info.count if (info is not None and info.count > 0) else int(entry.get("count", 0))
            if min_count > 0 and effective_count < min_count:
                stats["skipped_count"] += 1
                continue
            if general_only:
                if info is not None:
                    if info.type not in (0, 5, core.TYPE_CUSTOM):
                        stats["skipped_category"] += 1
                        continue
                elif entry.get("csv_cat", 0) not in (0, 5):
                    stats["skipped_category"] += 1
                    continue

            # 런타임 팩에는 필수 필드만 깔끔하게 유지한다
            compact: Dict[str, Any] = {
                "ko": entry["ko"],
                "desc": entry["desc"],
                "kw": entry["kw"],
                "inference": entry["inference"],
            }
            if entry.get("ext_cat") and info is None:
                compact["ext_cat"] = entry["ext_cat"]
            if entry.get("count") and info is None:
                compact["count"] = entry["count"]
            entries[key] = compact
            stats["kept"] += 1
            if entry["inference"]:
                stats["inference"] += 1
    return entries, stats


def _read_layer(path: Path) -> Dict[str, Dict[str, Any]]:
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, dict) and isinstance(data.get("entries"), dict):
        return data["entries"]
    return data if isinstance(data, dict) else {}


def merge_layers(
    public_dir: Path = PUBLIC_DIR,
    imported_path: Path = IMPORTED_PATH,
    user_path: Path = USER_PATH,
) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, int]]:
    """3계층(공용 < 외부 임포트 < 사용자 로컬)을 병합한다."""
    merged: Dict[str, Dict[str, Any]] = {}
    layer_counts = {"public": 0, "imported": 0, "user": 0}

    if public_dir.is_dir():
        for p in sorted(public_dir.glob("*.json")):
            layer = _read_layer(p)
            for k, v in layer.items():
                if isinstance(v, dict):
                    merged[k] = {**merged.get(k, {}), **v}
                    layer_counts["public"] += 1

    for name, path in (("imported", imported_path), ("user", user_path)):
        layer = _read_layer(path)
        for k, v in layer.items():
            if isinstance(v, dict):
                merged[k] = {**merged.get(k, {}), **v}
                layer_counts[name] += 1

    return merged, layer_counts


def build_glossary_pack(
    entries: Mapping[str, Mapping[str, Any]],
    meta: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    return {
        "format": FORMAT,
        "schema": SCHEMA,
        "count": len(entries),
        "meta": dict(meta or {}),
        "entries": dict(entries),
    }


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def write_glossary_pack(pack_data: Mapping[str, Any], out: Path = GLOSSARY_PACK_PATH) -> int:
    raw = json.dumps(pack_data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    gz = gzip.compress(raw, compresslevel=9, mtime=0)
    _atomic_write(out, gz)
    return len(gz)


def import_autocomplete_csv(
    csv_path: Path,
    pack: Optional[core.TagPack] = None,
    *,
    min_count: int = 0,
    general_only: bool = False,
    public_dir: Path = PUBLIC_DIR,
    imported_path: Path = IMPORTED_PATH,
    user_path: Path = USER_PATH,
    out_path: Path = GLOSSARY_PACK_PATH,
) -> Dict[str, Any]:
    """외부 CSV를 파싱해 local/glossary/imported.json 에 저장하고 3계층 병합 팩을 빌드한다."""
    entries, stats = parse_autocomplete_csv(csv_path, pack, min_count=min_count, general_only=general_only)
    layer_payload = {
        "format": FORMAT,
        "schema": SCHEMA,
        "meta": {"source": csv_path.name, "min_count": min_count, "general_only": general_only},
        "entries": entries,
    }
    _atomic_write(imported_path, json.dumps(layer_payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))

    merged, layers = merge_layers(public_dir, imported_path, user_path)
    pack_data = build_glossary_pack(merged, meta={"layers": layers, "min_count": min_count, "general_only": general_only})
    size = write_glossary_pack(pack_data, out_path)
    return {"stats": stats, "layers": layers, "total": len(merged), "size": size, "out": str(out_path)}


def load_glossary_pack(path: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    """사전 팩(.json.gz 또는 .json)을 읽는다. 파일이 없으면 None."""
    target = Path(path) if path is not None else GLOSSARY_PACK_PATH
    if not target.is_file():
        return None
    st = target.stat()
    sig = (st.st_mtime_ns, st.st_size)
    cache_key = str(target.resolve())
    cached = _CACHE.get(cache_key)
    if cached is not None and cached[0] == sig:
        return cached[1]
    raw = target.read_bytes()
    text = gzip.decompress(raw).decode("utf-8") if raw[:2] == b"\x1f\x8b" else raw.decode("utf-8")
    data = json.loads(text)
    if not isinstance(data, dict) or data.get("format") != FORMAT or not isinstance(data.get("entries"), dict):
        raise ValueError(f"사전 팩 형식이 올바르지 않습니다: {target}")
    _CACHE[cache_key] = (sig, data)
    return data


def taxonomy_labels(pack: Optional[core.TagPack]) -> Dict[str, str]:
    if pack is None:
        return {}
    labels: Dict[str, str] = {}
    for c in pack.taxonomy.get("categories", ()):
        clabel = c.get("label", c["id"])
        labels[c["id"]] = clabel
        for s in c.get("subs", ()):
            labels[f"{c['id']}/{s['id']}"] = f"{clabel} → {s.get('label', s['id'])}"
    for s in pack.taxonomy.get("system", ()):
        labels.setdefault(s["id"], s.get("label", s["id"]))
    return labels


def _rating_rank(rating: str) -> int:
    try:
        return core.RATINGS.index(rating)
    except ValueError:
        return -1


def _matches_category(primary: str, category: str) -> bool:
    if not category:
        return True
    cat = category.strip().lower()
    if "/" in cat:
        return primary == cat
    return primary == cat or primary.startswith(cat + "/")


def _score_entry(
    q: str,
    tokens: Sequence[str],
    key: str,
    ko: str,
    kw: Sequence[str],
    desc: str,
) -> Tuple[int, str]:
    """JS `extension/engine/glossary.js` 와 동일한 랭킹 점수를 계산한다."""
    if not q:
        return 1, "browse"

    best = 0
    reason = ""

    # 1) 영문 태그명
    if key == q:
        best, reason = 1000, "en_exact"
    elif key.startswith(q):
        best, reason = max(best, 850), "en_prefix" if 850 > best else reason
    elif q in key:
        if 650 > best:
            best, reason = 650, "en_sub"

    # 2) 한글명
    ko_low = _norm_query(ko)
    if ko_low:
        if ko_low == q and 900 > best:
            best, reason = 900, "ko_exact"
        elif ko_low.startswith(q) and 780 > best:
            best, reason = 780, "ko_prefix"
        elif q in ko_low and 680 > best:
            best, reason = 680, "ko_sub"

    # 3) 키워드
    for item in kw:
        k_low = _norm_query(item)
        if not k_low:
            continue
        if k_low == q and 750 > best:
            best, reason = 750, "kw_exact"
        elif k_low.startswith(q) and 660 > best:
            best, reason = 660, "kw_prefix"
        elif q in k_low and 620 > best:
            best, reason = 620, "kw_sub"

    # 4) 설명문
    desc_low = _norm_query(desc)
    if desc_low and q in desc_low and 450 > best:
        best, reason = 450, "desc_sub"

    # 5) 다중 단어 질의 폴백 (공백으로 나눈 모든 단어가 합친 필드에 존재)
    if best == 0 and len(tokens) > 1:
        haystack = " ".join(x for x in (key, ko_low, " ".join(_norm_query(x) for x in kw), desc_low) if x)
        if all(tok in haystack for tok in tokens):
            best, reason = 500, "multi_all"

    return best, reason


def search_glossary(
    query: str,
    pack: Optional[core.TagPack] = None,
    glossary: Optional[Mapping[str, Any]] = None,
    *,
    category: str = "",
    max_rating: str = "e",
    exclude_inference: bool = False,
    limit: int = 30,
) -> List[Dict[str, Any]]:
    """한/영 태그 사전 검색. 정본 taxonomy 필터와 등급 필터를 적용해 관련도→사용량 순으로 반환한다."""
    q = _norm_query(query)
    tokens = [t for t in q.split(" ") if t]
    entries: Mapping[str, Mapping[str, Any]] = (glossary or {}).get("entries") or {}
    max_rank = _rating_rank(max_rating) if max_rating else len(core.RATINGS) - 1
    labels = taxonomy_labels(pack)

    # 별칭 정확 일치 후보(영문 질의일 때만)
    alias_hit_key = ""
    if q and pack is not None:
        info, via_alias = pack.resolve(q)
        if info is not None and via_alias:
            alias_hit_key = info.key

    # 검색 대상 키 집합: 사전 엔트리 + (영문 질의/별칭이 팩에 있으면 팩 키 포함)
    candidate_keys: List[str] = list(entries.keys())
    seen = set(entries.keys())
    if alias_hit_key and alias_hit_key not in seen:
        candidate_keys.append(alias_hit_key)
        seen.add(alias_hit_key)
    if q and pack is not None and q not in seen and pack.get(q) is not None:
        candidate_keys.append(q)
        seen.add(q)

    hits: List[Tuple[int, int, str, Dict[str, Any]]] = []
    for key in candidate_keys:
        entry = entries.get(key) or {}
        if exclude_inference and entry.get("inference"):
            continue

        info = pack.get(key) if pack is not None else None
        primary = info.primary if info is not None else ""
        if category and not _matches_category(primary, category):
            continue
        rating = info.rating if info is not None else ""
        if rating and max_rank >= 0 and _rating_rank(rating) > max_rank:
            continue

        ko = str(entry.get("ko") or "")
        desc = str(entry.get("desc") or "")
        kw = list(entry.get("kw") or ())
        score, match = _score_entry(q, tokens, key, ko, kw, desc)
        if key == alias_hit_key and 820 > score:
            score, match = 820, "alias_exact"
        if score <= 0:
            continue

        count = info.count if info is not None else int(entry.get("count") or 0)
        cat_label = labels.get(primary, primary or str(entry.get("ext_cat") or ""))
        row = {
            "key": key,
            "display": info.display if info is not None else key,
            "primary": primary,
            "category_label": cat_label,
            "rating": rating,
            "count": count,
            "ko": ko,
            "desc": desc,
            "kw": kw,
            "inference": bool(entry.get("inference")),
            "match": match,
            "score": score,
        }
        hits.append((score, count, key, row))

    hits.sort(key=lambda item: (-item[0], -item[1], item[2]))
    if limit > 0:
        hits = hits[:limit]
    return [item[3] for item in hits]
