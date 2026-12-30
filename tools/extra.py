"""확장 DB(data/extra) 관리 — 이름 더하기, Danbooru 폐기 태그 받기, 배치 분류(내보내기·반영·확정).

이름은 원본 팩과 같이 소문자·밑줄→공백으로 적는다(이모티콘은 그대로). 원본 이름·원본 별칭·확장 DB 에 이미 있는
이름은 더하지 않는다. 분류 칸 규칙은 overlay 와 같다(docs/classification-guide.md §8).
"""

from __future__ import annotations

import csv
import io
import json
import time
from datetime import date as _date
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Mapping, MutableMapping, Optional, Sequence, Tuple

import bmk_tag_organizer_core as core

from . import batch, evidence
from .builder import E621_TYPES, TYPE_PRIMARY, _kaomoji, category_ids, danbooru_key
from .tagdb import EXTRA_FIELDS, LIST_SEP, Site, SourceTag, split_list

DEPRECATED = "deprecated"   # Danbooru 폐기 태그 DB
PAGE = 1000
# 반영할 때 결과 CSV 에서 더 읽는 칸(폐기 태그의 대체 태그 — 위키가 말하면 분류자가 적음)
EXTRA_RESULT_FIELDS = ("use_instead",)


def tag_name(name: str) -> str:
    """확장 DB 에 적을 이름이자 찾는 키: 소문자·밑줄→공백. 이모티콘처럼 밑줄이 글자인 이름은 소문자만
    (빌드가 확장 DB 의 이모티콘 모양 이름도 팩의 kaomoji 에 넣으므로 빌드 키와 같다)."""
    name = name.strip()
    low = name.lower()
    return low if core.is_kaomoji_name(low) else core.normalize_key(name)


def evidence_name(name: str) -> str:
    """증거 캐시(Danbooru 이름)의 키 — 공백을 밑줄로."""
    return name.strip().replace(" ", "_")


def known(source: Sequence[SourceTag], extra: Sequence[Mapping[str, str]],
          site: Optional[Site] = None) -> Dict[str, str]:
    """정규화 키 → 이미 어디에 있는지(원본 · 원본 별칭 → 대상 · DB:이름 · 두 번째 원본)."""
    kaomoji = _kaomoji(source, extra, site)
    out: Dict[str, str] = {}
    for t in source:
        out.setdefault(danbooru_key(t.name, t.type), "원본")
    for t in source:
        target = danbooru_key(t.name, t.type)
        for alias in t.aliases:
            if not alias.startswith("/"):
                out.setdefault(core.normalize_key(alias, kaomoji), f"원본 별칭 → {target}")
    for r in extra:
        out.setdefault(tag_name(r.get("name", "")), f"{r.get('db')}:{r.get('name')}")
    if site is not None:     # 두 번째 원본에 이미 있는 태그도 더하지 않는다(앞 층 확장 DB 가 이겨 e621 행을 가림)
        tags = [t for t in site.tags if t.type in E621_TYPES]
        for t in tags:
            out.setdefault(danbooru_key(t.name, t.type), site.id)
        for t in tags:
            for alias in t.aliases:
                if not alias.startswith("/"):
                    out.setdefault(core.normalize_key(alias, kaomoji), f"{site.id} 별칭 → {t.name}")
    return out


def add_names(extra: Sequence[Mapping[str, str]], db: str, names: Sequence[str], source: Sequence[SourceTag],
              fields: Optional[Mapping[str, str]] = None,
              per_name: Optional[Mapping[str, Mapping[str, str]]] = None,
              site: Optional[Site] = None) -> Tuple[List[Dict[str, str]], List[str], int]:
    """(그 DB 의 행 전체 — 새 행은 끝에, 건너뛴 이름과 사유, 새로 더한 수).

    fields 는 새 행 모두에, per_name[원래 이름] 은 그 행에만 채울 칸이다. 분류 칸을 비우면 보류 전(미분류)이다.
    """
    seen = known(source, extra, site)
    rows = [dict(r) for r in extra if r.get("db") == db]
    skipped: List[str] = []
    added = 0
    for raw in names:
        name = key = tag_name(raw)
        if not key:
            continue
        if key in seen:
            skipped.append(f"{raw} ({seen[key]})")
            continue
        row = {k: "" for k in EXTRA_FIELDS}
        row.update(fields or {})
        row.update((per_name or {}).get(raw, {}))
        row.update(name=name, db=db)
        rows.append(row)
        seen[key] = f"{db}:{name}"
        added += 1
    return rows, skipped, added


def lookup(extra: Sequence[Mapping[str, str]], raw: str, aliases: bool = False) -> Optional[Mapping[str, str]]:
    """프롬프트 표기(공백·밑줄·대문자·\\( \\))로 확장 DB 행을 찾는다. aliases 면 이름 대신 aliases 칸으로
    (빌드처럼 원본 별칭보다 뒤에 찾을 때)."""
    key = tag_name(raw.replace("\\(", "(").replace("\\)", ")"))
    if aliases:
        return next((r for r in extra if key in {tag_name(a) for a in split_list(r.get("aliases"))}), None)
    return next((r for r in extra if tag_name(r.get("name", "")) == key), None)


def db_rows(extra: Sequence[Mapping[str, str]], db: str,
            replaced: Sequence[Tuple[Mapping[str, str], Mapping[str, str]]] = ()) -> List[Mapping[str, str]]:
    """DB 하나의 행을 파일 순서대로(저장할 내용). replaced 는 (원래 행, 새 행) — 원래 행 바로 그 객체만 바꿔
    넣는다(같은 이름의 다른 행·다른 DB 의 동명 행은 그대로)."""
    by_id = {id(old): new for old, new in replaced}
    return [by_id.get(id(r), r) for r in extra if r.get("db") == db]


def read_name_file(path: Path) -> List[str]:
    """이름 목록 파일 — 한 줄에 하나, 또는 tagcomplete 형식 CSV(첫 칸이 이름, 따옴표 가능). 빈 줄·# 줄은 건너뛴다.
    UTF-8(BOM 가능)이 아니면 cp949 로 읽는다(한국어 윈도우 엑셀로 저장한 tagcomplete 파일)."""
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp949")
    names = []
    for fields in csv.reader(io.StringIO(text)):
        first = fields[0].strip() if fields else ""
        if first and not first.startswith("#"):
            names.append(first)
    return names


# ---- Danbooru 폐기 태그 ----

def fetch_deprecated(get: evidence.Getter = evidence.http_get, delay: float = 0.8) -> List[Dict[str, Any]]:
    """Danbooru 폐기(is_deprecated) 태그 전부 — [{name, post_count, category}], 사용량 순.

    사용량 순 페이지는 0회 태그끼리 순서가 정해지지 않아 페이지 경계에서 빠지거나 겹칠 수 있으므로, id 커서
    (page=b<id>)로 넘긴다.
    """
    rows: List[Dict[str, Any]] = []
    cursor = None
    while True:
        params: Dict[str, Any] = {"search[is_deprecated]": "true", "limit": PAGE,
                                  "only": "id,name,post_count,category"}
        if cursor is not None:
            params["page"] = f"b{cursor}"
        data = get("/tags.json", params)
        if not isinstance(data, list):
            raise evidence.FetchError(f"/tags.json: 예상과 다른 응답 {type(data).__name__}")
        rows += data
        if len(data) < PAGE:
            break
        cursor = min(int(r["id"]) for r in data)
        time.sleep(delay)
    unique = {r["name"]: r for r in rows}
    return sorted(({"name": r["name"], "post_count": int(r.get("post_count") or 0), "category": int(r["category"])}
                   for r in unique.values()), key=lambda r: (-r["post_count"], r["name"]))


def add_deprecated(tags: Sequence[Mapping[str, Any]], extra: Sequence[Mapping[str, str]],
                   source: Sequence[SourceTag], site: Optional[Site] = None) -> Tuple[List[Dict[str, str]], List[str], int]:
    """폐기 태그를 deprecated DB 에 더한다. general 이 아닌 태그(작가·작품·캐릭터·메타)는 원본과 같이 종류로
    자동 분류(status auto)하고, general 은 분류 칸을 비운다(배치로 분류). 두 번째 원본(e621)에 있는 이름은 더하지
    않는다(빌드가 e621 뒤에 합쳐 어차피 가려진다)."""
    per_name = {}
    for t in tags:
        primary = TYPE_PRIMARY.get(t["category"])
        if primary:
            per_name[t["name"]] = {"primary": primary, "status": "auto"}
    return add_names(extra, DEPRECATED, [t["name"] for t in tags], source, per_name=per_name, site=site)


def record_post_counts(tags: Sequence[Mapping[str, Any]], cache: MutableMapping[str, Dict[str, Any]]) -> None:
    """받은 사용량을 증거 캐시에 적는다(배치의 count 칸). 게시물이 0 이면 연관 태그도 없으므로 빈 목록으로 둔다
    — 태그마다 한 번씩 묻는 연관 태그 요청을 아낀다."""
    today = _date.today().isoformat()
    for t in tags:
        entry = cache.setdefault(t["name"], {})
        entry["post_count"] = t["post_count"]
        if t["post_count"] == 0 and "related" not in entry:
            entry["related"] = []
            entry.setdefault("fetched", today)


# ---- 배치 분류 ----

def pending(extra: Sequence[Mapping[str, str]], db: str, held: bool = False) -> List[Mapping[str, str]]:
    """db 의 미분류 행(primary 빈칸, same_as 아님). held 면 보류(etc) 행 중 사람이 고치지 않은 것(reviewed 제외)."""
    out = []
    for r in extra:
        if r.get("db") != db or r.get("same_as"):
            continue
        if held:
            if r.get("primary") == "etc" and r.get("status") != "reviewed":
                out.append(r)
        elif not r.get("primary"):
            out.append(r)
    return out


def export_batches(rows: Sequence[Mapping[str, str]], out_dir: Path, name: str, size: int, group: bool = False,
                   cache: Optional[Mapping[str, Mapping[str, Any]]] = None) -> List[Path]:
    """batch.export_batches 와 같은 형식. 이름은 Danbooru 표기(밑줄), count 는 증거 캐시의 사용량(없으면 빈 칸)."""
    tags = []
    for r in rows:
        ev = evidence_name(r["name"])
        count = (cache or {}).get(ev, {}).get("post_count", "")
        tags.append(SourceTag(ev, 0, count, tuple(split_list(r.get("aliases")))))   # type: ignore[arg-type]
    if group:
        tags = batch.group_by_head(tags)
    return batch.export_batches(tags, out_dir, name, size, cache)


def apply_results(results: Sequence[Mapping[str, str]], extra: Sequence[Mapping[str, str]], db: str,
                  config: Mapping[str, Any], by: str, status: str = "llm",
                  reclassify_etc: bool = False) -> Tuple[List[Dict[str, str]], int, List[str], List[str]]:
    """(그 DB 의 행 전체, 반영 수, 건너뜀 사유, 오류). 오류가 하나라도 있으면 아무것도 반영하지 않는다.

    batch.apply_results 와 같은 규칙: 확정(reviewed·accepted) 행은 건너뛰고, reclassify_etc 면 accepted 보류(etc)
    행은 다시 분류한다. same_as 행은 대상의 분류를 쓰므로 받지 않는다.
    """
    cats = category_ids(config["taxonomy"])
    regions = set(config["rules"].get("regions", ()))
    rows = [dict(r) for r in extra if r.get("db") == db]
    index = {tag_name(r["name"]): i for i, r in enumerate(rows)}
    errors: List[str] = []
    skipped: List[str] = []
    staged: Dict[int, Mapping[str, str]] = {}
    for res in results:
        where = res.get("_where", res["name"])
        i = index.get(tag_name(res["name"]))
        if i is None:
            errors.append(f"{where} {db} 에 없는 태그: {res['name']}")
            continue
        errs = batch.validate_row(res, cats, regions)
        if errs:
            errors.append(f"{where} {res['name']}: " + ", ".join(errs))
            continue
        if i in staged:
            errors.append(f"{where} 같은 태그가 두 번 나옵니다: {res['name']}")
            continue
        current = rows[i]
        if current.get("same_as"):
            errors.append(f"{where} same_as 행은 대상의 분류를 씁니다: {current['name']}")
            continue
        reopen = reclassify_etc and current.get("status") == "accepted" and current.get("primary") == "etc"
        if current.get("status") in batch.LOCKED and not reopen:
            skipped.append(f"{current['name']} (이미 {current['status']})")
            continue
        staged[i] = res
    if errors:
        return rows, 0, skipped, errors
    for i, res in staged.items():
        rows[i].update(
            primary=res["primary"], secondary=LIST_SEP.join(split_list(res.get("secondary"))),
            rating=res.get("rating", ""), regions=LIST_SEP.join(split_list(res.get("regions"))),
            identity=res.get("identity", ""), status=status, by=by, confidence=res.get("confidence", ""),
            note=res.get("note", ""),
        )
        if "use_instead" in res:          # 결과 CSV 에 칸이 있으면(빈 값이면 지움) — 칸이 없으면 그대로
            rows[i]["use_instead"] = LIST_SEP.join(split_list(res["use_instead"]))
    return rows, len(staged), skipped, []


def accept(rows: Sequence[MutableMapping[str, str]]) -> List[str]:
    """LLM·시드 분류를 확정(accepted)한다(review.accept 와 같은 위임 규칙)."""
    done = []
    for row in rows:
        if row.get("primary") and row.get("status") in ("llm", "seed"):
            row["status"] = "accepted"
            done.append(row["name"])
    return done


def summary(extra: Sequence[Mapping[str, str]]) -> List[str]:
    """DB 마다 행 수와 분류됨·보류·미분류·same_as 수."""
    lines = []
    for db in dict.fromkeys(r["db"] for r in extra):
        rows = [r for r in extra if r["db"] == db]
        same = sum(1 for r in rows if r.get("same_as"))
        held = sum(1 for r in rows if r.get("primary") == "etc")
        todo = sum(1 for r in rows if not r.get("primary") and not r.get("same_as"))
        lines.append(f"{db}: {len(rows):,}행 — 분류 {len(rows) - same - held - todo:,} · 보류(etc) {held:,}"
                     f" · 미분류 {todo:,}" + (f" · same_as {same:,}" if same else ""))
    return lines


# ---- 크롬 확장 로컬 사전·추정 규칙 가져오기/병합 ----

LOCAL_DICT_FORMAT = "tagorg-local-dict"


def format_guess_rule(rule: Mapping[str, Any]) -> str:
    """추정 규칙 한 줄 형식: `패턴 => 분류 | 부위 부위 | identity | rating=s` (차단은 `패턴 => !`)."""
    text = f"{rule.get('pattern', '')} => {rule.get('primary', '')}"
    if rule.get("primary") == core.GUESS_BLOCK:
        return text
    if rule.get("regions"):
        text += " | " + " ".join(rule["regions"])
    if rule.get("identity"):
        text += " | identity"
    if rule.get("rating"):
        text += f" | rating={rule['rating']}"
    return text


def parse_guess_lines(text: str) -> List[Dict[str, Any]]:
    """`패턴 => 분류 | 부위 | identity | rating=s` 또는 `패턴 => !` 줄 목록을 규칙 dict 목록으로."""
    rules: List[Dict[str, Any]] = []
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "=>" not in line:
            raise ValueError(f"{n}번째 줄: '패턴 => 분류' 형식이 아닙니다: {line}")
        pattern, _, rest = line.partition("=>")
        parts = [p.strip() for p in rest.split("|")]
        primary = parts[0].strip()
        rule: Dict[str, Any] = {"pattern": pattern.strip(), "primary": primary}
        if primary != core.GUESS_BLOCK:
            for item in parts[1:]:
                words = item.replace(",", " ").split()
                if words == ["identity"]:
                    rule["identity"] = True
                elif len(words) == 1 and words[0].startswith("rating="):
                    rule["rating"] = words[0][len("rating="):]
                elif words:
                    rule["regions"] = words
        rules.append(rule)
    return rules


def _join_field(val: Any) -> str:
    if isinstance(val, (list, tuple)):
        return LIST_SEP.join(str(x).strip() for x in val if str(x).strip())
    return str(val or "").strip()


def read_import_file(path: Path) -> Tuple[List[Dict[str, str]], List[Dict[str, Any]], List[str]]:
    """확장 로컬 사전 JSON(`tagorg-local-dict`)·규칙 JSON·CSV·텍스트 파일에서 (커스텀 태그, 추정 규칙, no_head)를 읽는다."""
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp949")
    stripped = text.lstrip()
    if path.suffix.lower() == ".json" or stripped.startswith("{") or stripped.startswith("["):
        data = json.loads(text)
        if isinstance(data, list):
            # 규칙 목록 또는 태그 목록 자동 판별
            if data and isinstance(data[0], Mapping) and "pattern" in data[0]:
                return [], [dict(r) for r in data], []
            tags = [_normalize_import_tag(r) for r in data if isinstance(r, Mapping) and str(r.get("name", "")).strip()]
            return tags, [], []
        if not isinstance(data, Mapping):
            raise ValueError("JSON 파일은 객체 또는 목록이어야 합니다.")
        tags = [_normalize_import_tag(r) for r in (data.get("custom_tags") or data.get("tags") or ())
                if isinstance(r, Mapping) and str(r.get("name", "")).strip()]
        guess = [dict(r) for r in (data.get("guess") or data.get("patterns") or ()) if isinstance(r, Mapping)]
        no_head = [str(x).strip() for x in (data.get("no_head") or ()) if str(x).strip()]
        return tags, guess, no_head
    # `=>` 가 든 텍스트면 추정 규칙 목록으로 읽는다
    lines = [ln.strip() for ln in text.splitlines() if ln.strip() and not ln.strip().startswith("#")]
    if lines and all("=>" in ln for ln in lines):
        return [], parse_guess_lines(text), []
    # CSV (헤더에 name 이 있으면 DictReader, 없으면 이름 목록)
    rows = list(csv.reader(io.StringIO(text)))
    if rows and any(c.strip().lower() == "name" for c in rows[0]):
        reader = csv.DictReader(io.StringIO(text))
        tags = [_normalize_import_tag(r) for r in reader if str(r.get("name", "")).strip()]
        return tags, [], []
    tags = [{"name": n} for n in read_name_file(path)]
    return tags, [], []


def _normalize_import_tag(raw: Mapping[str, Any]) -> Dict[str, str]:
    ident = raw.get("identity", "")
    if isinstance(ident, bool):
        ident_str = "1" if ident else ""
    else:
        ident_str = str(ident or "").strip()
        if ident_str == "0":
            ident_str = "0"
    return {
        "name": str(raw.get("name", "")).strip(),
        "primary": str(raw.get("primary", "")).strip().lower(),
        "secondary": _join_field(raw.get("secondary")),
        "rating": str(raw.get("rating", "")).strip().lower(),
        "regions": _join_field(raw.get("regions")),
        "identity": ident_str,
        "aliases": _join_field(raw.get("aliases")),
        "models": _join_field(raw.get("models")),
        "note": str(raw.get("note", "")).strip(),
        "ref": str(raw.get("ref", "")).strip(),
    }


def import_tags(items: Sequence[Mapping[str, str]], extra_rows: Sequence[Mapping[str, str]], db: str,
                source: Sequence[SourceTag], config: Mapping[str, Any], by: str = "", status: str = "reviewed",
                site: Optional[Site] = None, update_existing: bool = False
                ) -> Tuple[List[Dict[str, str]], List[str], List[str], List[str], List[str]]:
    """분류값이 포함된 커스텀 태그 목록을 검증해 db 에 병합한다.

    반환: (그 DB 의 전체 행, 새로 추가한 이름, 분류 갱신한 이름, 건너뛴 항목, 오류 목록).
    오류가 하나라도 있으면 아무것도 바꾸지 않는다.
    """
    cats = category_ids(config["taxonomy"])
    regions = set(config["rules"].get("regions", ()))
    seen = known(source, extra_rows, site)
    rows = [dict(r) for r in extra_rows if r.get("db") == db]
    by_key = {tag_name(r.get("name", "")): i for i, r in enumerate(rows)}
    who = by or f"user:{_date.today().isoformat()}"
    errors: List[str] = []
    staged: List[Tuple[str, Dict[str, str], Optional[int]]] = []
    skipped: List[str] = []
    batch_keys: set = set()

    for idx, raw in enumerate(items, 1):
        norm = _normalize_import_tag(raw)
        name = key = tag_name(norm["name"])
        if not key:
            continue
        if key in batch_keys:
            skipped.append(f"{norm['name']} (파일 안 중복)")
            continue
        batch_keys.add(key)
        if norm["primary"]:
            errs = batch.validate_row(norm, cats, regions)
            if errs:
                errors.append(f"{idx}번째 '{norm['name']}': " + ", ".join(errs))
                continue
        existing_idx = by_key.get(key)
        if existing_idx is not None:
            cur = rows[existing_idx]
            if cur.get("same_as"):
                skipped.append(f"{norm['name']} ({db}:{cur['name']} same_as → {cur['same_as']} 행은 분류를 덮지 않음)")
                continue
            if norm["primary"] and (update_existing or not cur.get("primary") or cur.get("primary") == "etc"):
                staged.append((name, norm, existing_idx))
            else:
                skipped.append(f"{norm['name']} ({db}:{cur['name']} 이미 있음)")
            continue
        if key in seen:
            skipped.append(f"{norm['name']} ({seen[key]})")
            continue
        staged.append((name, norm, None))

    if errors:
        return rows, [], [], skipped, errors

    added: List[str] = []
    updated: List[str] = []
    for name, norm, existing_idx in staged:
        if existing_idx is not None:
            row = rows[existing_idx]
            row["primary"] = norm["primary"]
            row["secondary"] = norm["secondary"]
            row["rating"] = norm["rating"]
            row["regions"] = norm["regions"]
            row["identity"] = norm["identity"]
            row["status"] = status
            row["by"] = who
            if norm["note"]:
                row["note"] = norm["note"]
            if norm["aliases"]:
                merged_aliases = list(dict.fromkeys([*split_list(row.get("aliases")), *split_list(norm["aliases"])]))
                row["aliases"] = LIST_SEP.join(merged_aliases)
            updated.append(name)
        else:
            row = {k: "" for k in EXTRA_FIELDS}
            row.update(
                name=name, db=db, primary=norm["primary"], secondary=norm["secondary"],
                rating=norm["rating"], regions=norm["regions"], identity=norm["identity"],
                aliases=norm["aliases"], models=norm["models"], note=norm["note"], ref=norm["ref"],
                status=status if norm["primary"] else "", by=who if norm["primary"] else "",
            )
            rows.append(row)
            added.append(name)
    return rows, added, updated, skipped, []


def merge_local_guess(existing: Mapping[str, Any], incoming_patterns: Sequence[Mapping[str, Any]],
                      incoming_no_head: Sequence[str], config: Mapping[str, Any]
                      ) -> Tuple[Dict[str, Any], int, int, List[str]]:
    """개인 전역 추정 규칙(local/guess.json)에 새 패턴·no_head 를 검증 후 병합한다.

    새로 가져온 규칙은 입력 상대 순서를 보존한 채 기존 규칙보다 앞(최우선)에 놓아 차단 규칙 등의 우선순위가
    역전되지 않게 한다. 문자열형 regions 도 정규화하고 최종 병합 목록 전체를 다시 검증한다.
    """
    cats = category_ids(config["taxonomy"])
    vpack = SimpleNamespace(rules=config["rules"], categories=cats)
    try:
        core.compile_guess_rules(incoming_patterns, vpack, "guess")
    except ValueError as e:
        return dict(existing), 0, 0, [str(e)]

    def clean_rule(r: Mapping[str, Any]) -> Dict[str, Any]:
        clean: Dict[str, Any] = {"pattern": str(r.get("pattern", "")).strip(),
                                 "primary": str(r.get("primary", "")).strip().lower()}
        if clean["primary"] != core.GUESS_BLOCK:
            regs = core._str_list(r.get("regions"))
            if regs:
                clean["regions"] = regs
            if r.get("identity"):
                clean["identity"] = True
            if r.get("rating"):
                clean["rating"] = str(r["rating"]).strip().lower()
        return clean

    cur_patterns = [clean_rule(r) for r in (existing.get("patterns") or ()) if isinstance(r, Mapping)]
    existing_keys = {core.normalize_key(r["pattern"]) for r in cur_patterns}
    new_list: List[Dict[str, Any]] = []
    incoming_keys: set = set()
    added_p = 0
    for r in incoming_patterns:
        c = clean_rule(r)
        pk = core.normalize_key(c["pattern"])
        if pk in incoming_keys:
            continue
        incoming_keys.add(pk)
        new_list.append(c)
        if pk not in existing_keys:
            added_p += 1
    merged_patterns = new_list + [r for r in cur_patterns if core.normalize_key(r["pattern"]) not in incoming_keys]
    try:
        core.compile_guess_rules(merged_patterns, vpack, "local.guess")
    except ValueError as e:
        return dict(existing), 0, 0, [str(e)]

    cur_nh = [str(x).strip() for x in (existing.get("no_head") or ()) if str(x).strip()]
    nh_set = {core.normalize_key(x) for x in cur_nh}
    added_nh = 0
    for x in incoming_no_head:
        s = str(x).strip()
        if not s:
            continue
        k = core.normalize_key(s)
        if k not in nh_set:
            nh_set.add(k)
            cur_nh.append(s)
            added_nh += 1
    return {"patterns": merged_patterns, "no_head": cur_nh}, added_p, added_nh, []
