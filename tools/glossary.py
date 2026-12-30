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
_CAT_PREFIX_RE = re.compile(r"^\[([^\]]+)\]\s*", re.DOTALL)
_KW_SPLIT_RE = re.compile(r"\s*/\s*키워드\s*[:：]\s*", re.IGNORECASE)
_INFERENCE_RE = re.compile(r"(?:^|[\s\[(])(?:추측|inference)\b", re.IGNORECASE)
_WS_RE = re.compile(r"\s+")
_WORD_SEP_RE = re.compile(r"[\s()\[\]{},./·•:：\-–—]+")
_HANGUL_RE = re.compile(r"[\u3131-\u3163\uac00-\ud7a3]")

_CHOSEONG = (
    "ㄱ", "ㄲ", "ㄴ", "ㄷ", "ㄸ", "ㄹ", "ㅁ", "ㅂ", "ㅃ",
    "ㅅ", "ㅆ", "ㅇ", "ㅈ", "ㅉ", "ㅊ", "ㅋ", "ㅌ", "ㅍ", "ㅎ",
)
_JUNGSEONG = (
    "ㅏ", "ㅐ", "ㅑ", "ㅒ", "ㅓ", "ㅔ", "ㅕ", "ㅖ", "ㅗ", "ㅘ", "ㅙ",
    "ㅚ", "ㅛ", "ㅜ", "ㅝ", "ㅞ", "ㅟ", "ㅠ", "ㅡ", "ㅢ", "ㅣ",
)
_JONGSEONG = (
    "", "ㄱ", "ㄲ", "ㄱㅅ", "ㄴ", "ㄴㅈ", "ㄴㅎ", "ㄷ", "ㄹ", "ㄹㄱ", "ㄹㅁ",
    "ㄹㅂ", "ㄹㅅ", "ㄹㅌ", "ㄹㅍ", "ㄹㅎ", "ㅁ", "ㅂ", "ㅂㅅ", "ㅅ", "ㅆ",
    "ㅇ", "ㅈ", "ㅊ", "ㅋ", "ㅌ", "ㅍ", "ㅎ",
)
# 외래어 한글 표기 완화용 인덱스:
# 초성: ㅅ(9), ㅆ(10), ㅈ(12), ㅉ(13), ㅊ(14), ㅌ(16), ㅍ(17)
_YU_TO_U_CHO = frozenset((9, 10, 12, 13, 14, 16, 17))
_PALATAL_CHO = frozenset((12, 13, 14))
_OPEN_BRACKETS = frozenset(("(", "（", "[", "【", "{"))
_CLOSE_BRACKETS = frozenset((")", "）", "]", "】", "}"))

_CACHE: Dict[str, Tuple[Tuple[int, int], Dict[str, Any]]] = {}


def _norm_query(text: str) -> str:
    return _WS_RE.sub(" ", text.replace("_", " ").strip().lower())


def _compact(norm_text: str) -> str:
    return norm_text.replace(" ", "")


def has_hangul(text: str) -> bool:
    """문자열에 한글 음절 또는 자모가 하나라도 포함되어 있는지 반환한다."""
    return bool(_HANGUL_RE.search(text or ""))


def is_lone_jamo(text: str) -> bool:
    """공백을 제외한 문자열이 단독 한글 자모 1글자('ㄹ', 'ㅂ' 등)인지 판별한다."""
    s = (text or "").strip()
    if len(s) != 1:
        return False
    code = ord(s)
    return 0x3131 <= code <= 0x3163


def _build_hangul_tables() -> Tuple[Dict[int, str], Dict[int, str]]:
    """모듈 로드 시 1회만 C 레벨 str.translate 용 자모 분해·외래어 완화 테이블을 만든다."""
    jamo_tbl: Dict[int, str] = {32: ""}
    fold_tbl: Dict[int, str] = {32: ""}
    for code in range(0xAC00, 0xD7A4):
        idx = code - 0xAC00
        cho = idx // 588
        jung = (idx % 588) // 28
        jong = idx % 28
        jamo_tbl[code] = _CHOSEONG[cho] + _JUNGSEONG[jung] + _JONGSEONG[jong]

        new_jung = jung
        if jung in (1, 3, 7):
            new_jung = 5
        elif jung == 17 and cho in _YU_TO_U_CHO:
            new_jung = 13
        elif cho in _PALATAL_CHO and jung in (2, 6, 12):
            new_jung = 0 if jung == 2 else (4 if jung == 6 else 8)
        elif cho == 9 and jung == 15:
            new_jung = 5
        if new_jung != jung:
            fold_tbl[code] = chr(0xAC00 + cho * 588 + new_jung * 28 + jong)
    return jamo_tbl, fold_tbl


_JAMO_TABLE, _LOANWORD_TABLE = _build_hangul_tables()


def hangul_jamo(text: str) -> str:
    """한글 완성 음절을 자모열로 분해한다(겹받침은 두 단자음으로 분리, 공백 제외)."""
    return text.translate(_JAMO_TABLE)


def loanword_fold(text: str) -> str:
    """한국어 외래어 관용 표기 편차(츄↔추, 쥬↔주, ㅐ↔ㅔ 등)를 보수적으로 정규화한다(공백 제외)."""
    return text.translate(_LOANWORD_TABLE)


def _split_words(norm_text: str) -> List[str]:
    if not norm_text:
        return []
    return [w for w in _WORD_SEP_RE.split(norm_text) if w]


def _split_title_desc(head_desc: str) -> Tuple[str, str, str]:
    """'[대분류 → 소분류] 한글명: 설명문'에서 괄호 안 콜론을 건너뛰어 (ext_cat, ko, desc)를 분리한다."""
    ext_cat = ""
    rest = head_desc
    m = _CAT_PREFIX_RE.match(head_desc)
    if m:
        ext_cat = (m.group(1) or "").strip()
        rest = head_desc[m.end():]

    depth = 0
    colon_idx = -1
    fallback_idx = -1
    for i, ch in enumerate(rest):
        if ch in _OPEN_BRACKETS:
            depth += 1
        elif ch in _CLOSE_BRACKETS:
            if depth > 0:
                depth -= 1
        elif ch in (":", "："):
            if fallback_idx < 0:
                fallback_idx = i
            if depth == 0:
                colon_idx = i
                break

    split_at = colon_idx if colon_idx >= 0 else fallback_idx
    if split_at < 0:
        return ext_cat, "", rest.strip()
    ko = rest[:split_at].strip()
    desc = rest[split_at + 1:].strip()
    return ext_cat, ko, desc


def repair_colon_entries(entries: Mapping[str, Mapping[str, Any]]) -> Tuple[Dict[str, Dict[str, Any]], int]:
    """괄호 안 콜론으로 한글명이 잘린 기존 사전 엔트리(예: ko='은랑 (붕괴', desc='스타레일): ...')를 복구한다."""
    fixed_entries: Dict[str, Dict[str, Any]] = {}
    repaired = 0
    for key, raw in entries.items():
        item = dict(raw)
        ko = str(item.get("ko") or "")
        desc = str(item.get("desc") or "")
        open_delta = (ko.count("(") + ko.count("（")) - (ko.count(")") + ko.count("）"))
        if open_delta > 0 and desc:
            depth = open_delta
            split_at = -1
            for i, ch in enumerate(desc):
                if ch in ("(", "（"):
                    depth += 1
                elif ch in (")", "）"):
                    if depth > 0:
                        depth -= 1
                elif ch in (":", "：") and depth == 0:
                    split_at = i
                    break
            if split_at > 0:
                tail = desc[:split_at].strip()
                item["ko"] = f"{ko}: {tail}"
                item["desc"] = desc[split_at + 1:].strip()
                repaired += 1
        fixed_entries[key] = item
    return fixed_entries, repaired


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

    ext_cat, ko, desc = _split_title_desc(head_desc)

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


class PreparedQuery:
    """질의 문자열을 1회만 정규화·자모 분해해 여러 엔트리에 재사용한다."""

    __slots__ = (
        "q", "q_cmp", "hangul", "use_fold", "q_fold",
        "q_jamo", "q_fold_jamo", "use_jamo", "tokens", "token_specs",
    )

    def __init__(self, query: str) -> None:
        self.q = _norm_query(query)
        self.q_cmp = _compact(self.q)
        self.hangul = has_hangul(self.q)
        self.use_fold = self.hangul and len(self.q_cmp) >= 2
        self.q_fold = loanword_fold(self.q_cmp) if self.use_fold else ""
        self.q_jamo = hangul_jamo(self.q_cmp) if self.hangul else ""
        self.q_fold_jamo = hangul_jamo(self.q_fold) if self.use_fold else ""
        self.use_jamo = self.hangul and len(self.q_jamo) >= 3
        self.tokens = tuple(t for t in self.q.split(" ") if t)
        specs = []
        for tok in self.tokens:
            t_cmp = _compact(tok)
            t_hangul = has_hangul(tok)
            t_fold = loanword_fold(t_cmp) if (t_hangul and len(t_cmp) >= 2) else ""
            t_jamo = hangul_jamo(t_cmp) if t_hangul else ""
            if len(t_jamo) < 3:
                t_jamo = ""
            t_fold_jamo = hangul_jamo(t_fold) if (t_fold and len(t_jamo) >= 3) else ""
            specs.append((tok, t_cmp, t_fold, t_jamo, t_fold_jamo))
        self.token_specs = tuple(specs)


class PreparedEntry:
    """사전 한 항목의 정규화·외래어 완화·자모 색인을 캐싱한다."""

    __slots__ = (
        "key", "key_cmp",
        "ko_low", "ko_cmp", "ko_words", "ko_fold", "ko_fold_words", "ko_jamo", "ko_fold_jamo",
        "kw_items",
        "desc_low", "_desc_cmp", "_desc_fold", "_hay_raw", "_hay_fold", "_hay_jamo",
    )

    def __init__(self, key: str, ko: str, kw: Sequence[str], desc: str) -> None:
        self.key = key
        self.key_cmp = key.replace(" ", "")
        self.ko_low = _norm_query(ko)
        self.ko_cmp = _compact(self.ko_low)
        self.ko_words = tuple(_split_words(self.ko_low))
        self.ko_fold = loanword_fold(self.ko_cmp) if self.ko_cmp else ""
        self.ko_fold_words = tuple(loanword_fold(w) for w in self.ko_words) if self.ko_words else ()
        self.ko_jamo = hangul_jamo(self.ko_cmp) if self.ko_cmp else ""
        self.ko_fold_jamo = hangul_jamo(self.ko_fold) if self.ko_fold else ""

        kw_items = []
        for item in kw:
            k_low = _norm_query(item)
            if not k_low:
                continue
            k_cmp = _compact(k_low)
            k_fold = loanword_fold(k_cmp)
            k_jamo = hangul_jamo(k_cmp)
            k_fold_jamo = hangul_jamo(k_fold)
            kw_items.append((k_low, k_cmp, k_fold, k_jamo, k_fold_jamo))
        self.kw_items = tuple(kw_items)

        self.desc_low = _norm_query(desc)
        self._desc_cmp: Optional[str] = None
        self._desc_fold: Optional[str] = None
        self._hay_raw: Optional[str] = None
        self._hay_fold: Optional[str] = None
        self._hay_jamo: Optional[str] = None

    def desc_cmp(self) -> str:
        if self._desc_cmp is None:
            self._desc_cmp = _compact(self.desc_low) if self.desc_low else ""
        return self._desc_cmp

    def desc_fold(self) -> str:
        if self._desc_fold is None:
            dc = self.desc_cmp()
            self._desc_fold = loanword_fold(dc) if dc else ""
        return self._desc_fold

    def hay_raw(self) -> str:
        if self._hay_raw is None:
            parts = [self.key, self.ko_low]
            parts.extend(k[0] for k in self.kw_items)
            if self.desc_low:
                parts.append(self.desc_low)
            self._hay_raw = " ".join(p for p in parts if p)
        return self._hay_raw

    def hay_fold(self) -> str:
        if self._hay_fold is None:
            parts = [self.key_cmp, self.ko_fold]
            parts.extend(k[2] for k in self.kw_items)
            df = self.desc_fold()
            if df:
                parts.append(df)
            self._hay_fold = " ".join(p for p in parts if p)
        return self._hay_fold

    def hay_jamo(self) -> str:
        if self._hay_jamo is None:
            parts = [self.ko_jamo, self.ko_fold_jamo]
            for k in self.kw_items:
                parts.append(k[3])
                parts.append(k[4])
            self._hay_jamo = " ".join(p for p in parts if p)
        return self._hay_jamo


def prepare_query(query: str) -> PreparedQuery:
    return PreparedQuery(query)


def prepare_entry(key: str, ko: str, kw: Sequence[str], desc: str) -> PreparedEntry:
    return PreparedEntry(key, ko, kw, desc)


def score_prepared(pq: PreparedQuery, pe: PreparedEntry) -> Tuple[int, str]:
    """JS `extension/engine/glossary.js` 와 동일한 다단계 랭킹 점수를 계산한다."""
    q = pq.q
    if not q:
        return 1, "browse"

    q_cmp = pq.q_cmp
    use_fold = pq.use_fold
    q_fold = pq.q_fold
    use_jamo = pq.use_jamo
    q_jamo = pq.q_jamo
    q_fold_jamo = pq.q_fold_jamo

    best = 0
    reason = ""

    # 1) 영문 태그명
    key = pe.key
    if key == q:
        best, reason = 1000, "en_exact"
    elif q_cmp != q and pe.key_cmp == q_cmp:
        best, reason = 870, "en_compact_exact"
    elif key.startswith(q):
        best, reason = 850, "en_prefix"
    elif q_cmp != q and pe.key_cmp.startswith(q_cmp):
        best, reason = 770, "en_compact_prefix"
    elif q in key:
        best, reason = 650, "en_sub"
    elif q_cmp != q and q_cmp in pe.key_cmp:
        best, reason = 645, "en_compact_sub"

    # 2) 한글명
    ko_low = pe.ko_low
    if ko_low:
        if ko_low == q:
            if 900 > best:
                best, reason = 900, "ko_exact"
        elif pe.ko_cmp == q_cmp:
            if 880 > best:
                best, reason = 880, "ko_compact_exact"
        elif use_fold and pe.ko_fold == q_fold:
            if 840 > best:
                best, reason = 840, "ko_fold_exact"
        elif ko_low.startswith(q):
            if 780 > best:
                best, reason = 780, "ko_prefix"
        elif pe.ko_cmp.startswith(q_cmp):
            if 765 > best:
                best, reason = 765, "ko_compact_prefix"
        elif q in pe.ko_words:
            if 760 > best:
                best, reason = 760, "ko_word"
        elif use_fold and pe.ko_fold.startswith(q_fold):
            if 720 > best:
                best, reason = 720, "ko_fold_prefix"
        elif use_fold and q_fold in pe.ko_fold_words:
            if 710 > best:
                best, reason = 710, "ko_fold_word"
        elif q in ko_low:
            if 680 > best:
                best, reason = 680, "ko_sub"
        elif q_cmp in pe.ko_cmp:
            if 670 > best:
                best, reason = 670, "ko_compact_sub"
        elif use_fold and q_fold in pe.ko_fold:
            if 640 > best:
                best, reason = 640, "ko_fold_sub"
        elif use_jamo and (pe.ko_jamo.startswith(q_jamo) or (use_fold and pe.ko_fold_jamo.startswith(q_fold_jamo))):
            if 635 > best:
                best, reason = 635, "ko_jamo_prefix"
        elif use_jamo and (q_jamo in pe.ko_jamo or (use_fold and q_fold_jamo in pe.ko_fold_jamo)):
            if 585 > best:
                best, reason = 585, "ko_jamo_sub"

    # 3) 키워드 (이미 750점 이상이면 키워드로 갱신 불가하므로 스킵)
    if best < 750:
        for k_low, k_cmp, k_fold, k_jamo, k_fold_jamo in pe.kw_items:
            if k_low == q:
                if 750 > best:
                    best, reason = 750, "kw_exact"
                    break
            elif k_cmp == q_cmp:
                if 735 > best:
                    best, reason = 735, "kw_compact_exact"
            elif use_fold and k_fold == q_fold:
                if 705 > best:
                    best, reason = 705, "kw_fold_exact"
            elif k_low.startswith(q):
                if 660 > best:
                    best, reason = 660, "kw_prefix"
            elif k_cmp.startswith(q_cmp):
                if 655 > best:
                    best, reason = 655, "kw_compact_prefix"
            elif q in k_low:
                if 620 > best:
                    best, reason = 620, "kw_sub"
            elif q_cmp in k_cmp:
                if 615 > best:
                    best, reason = 615, "kw_compact_sub"
            elif use_fold and k_fold.startswith(q_fold):
                if 610 > best:
                    best, reason = 610, "kw_fold_prefix"
            elif use_fold and q_fold in k_fold:
                if 595 > best:
                    best, reason = 595, "kw_fold_sub"
            elif use_jamo and (k_jamo.startswith(q_jamo) or (use_fold and k_fold_jamo.startswith(q_fold_jamo))):
                if 575 > best:
                    best, reason = 575, "kw_jamo_prefix"
            elif use_jamo and (q_jamo in k_jamo or (use_fold and q_fold_jamo in k_fold_jamo)):
                if 560 > best:
                    best, reason = 560, "kw_jamo_sub"

    # 4) 다중 단어 AND 폴백 (공백으로 나눈 모든 단어가 합친 필드에 존재)
    if best == 0 and len(pq.tokens) > 1:
        hay_raw = pe.hay_raw()
        hay_fold: Optional[str] = None
        hay_jamo: Optional[str] = None
        matched_all = True
        for tok, t_cmp, t_fold, t_jamo, t_fold_jamo in pq.token_specs:
            if tok in hay_raw:
                continue
            if t_fold:
                if hay_fold is None:
                    hay_fold = pe.hay_fold()
                if t_fold in hay_fold:
                    continue
            if t_jamo:
                if hay_jamo is None:
                    hay_jamo = pe.hay_jamo()
                if t_jamo in hay_jamo or (t_fold_jamo and t_fold_jamo in hay_jamo):
                    continue
            matched_all = False
            break
        if matched_all:
            best, reason = 500, "multi_all"

    # 5) 설명문 폴백
    if best == 0 and pe.desc_low:
        if q in pe.desc_low:
            best, reason = 450, "desc_sub"
        elif q_cmp != q and q_cmp in pe.desc_cmp():
            best, reason = 440, "desc_compact_sub"
        elif use_fold and q_fold in pe.desc_fold():
            best, reason = 430, "desc_fold_sub"

    return best, reason


def _score_entry(
    q: str,
    tokens: Sequence[str],
    key: str,
    ko: str,
    kw: Sequence[str],
    desc: str,
) -> Tuple[int, str]:
    """호환용 단건 스코어 헬퍼."""
    del tokens
    return score_prepared(prepare_query(q), prepare_entry(key, ko, kw, desc))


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
    pq = prepare_query(query)
    q = pq.q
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
        score, match = score_prepared(pq, prepare_entry(key, ko, kw, desc))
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
