# 현재 작업 상태 (Working Memory — 덮어쓰기 전용, ≤ 100줄)

- **갱신:** 2026-12-30 · **브랜치/커밋:** `main` (한영 검색 알고리즘 고도화 · GUI IME 실시간 검색 · 전체 종류 기본값 · 한글명 컬럼)
- **현재 단계:** 한영 태그 사전 검색 엔진(Python↔JS·GUI) 고도화 및 IME 실시간 검색·로컬 사전 복구 완료

## 방금 끝난 일
- **한영 검색 엔진 고도화 & 콜론 파서 수정:** `tools/glossary.py` · `extension/engine/glossary.js`에 균형형 다단계 스코어링(원형 최우선 → 공백 무시 → 2글자+ 외래어 표기 완화 `버추얼↔버츄얼` 등 → 한글명 단어 경계 우선 → 겹받침 포함 IME 자모 접두/부분 매칭 → 다중 단어 AND·설명문 폴백)과 괄호 인식 콜론 파서(`repair_colon_entries`로 기존 로컬 사전 135건 복구·`extension/data` 재빌드) 반영.
- **GUI 태그 목록 UX·IME·성능 개선:** `gui/pages.py`·`gui/models.py`·`gui/store.py`에서 기본 종류 필터를 최상단 `전체 종류`로 변경, `SearchLineEdit` IME `preedit` 실시간 반영(단독 자모 1글자 깜빡임 방지, 디바운스 `80ms`), 사전 경량 색인화(`str.translate` 포함, 실측 275ms → 45~109ms), `한글명` 컬럼 추가(사전 미로드 시 숨김) 및 검색 중 자동 관련도 정렬·헤더 클릭 정렬 연동 구현.
- **기본 가중치 `1.0` 원형 보존 (`keep_default_weight`):** Python↔JS 코어(`bmk_tag_organizer_core.py`, `extension/engine/core.js`)에 `Token.explicit_weight`·`Options.keep_default_weight`(기본 `False`)를 추가해 `1.0::tag ::`·`(tag:1.0)` 원형 보존 및 `nai ↔ comfyui` 변환 시 대응 `1.0` 유지 구현(CLI·GUI 미리보기·크롬 확장 설정 토글 연동).
- **`Ctrl+↑/↓` 가중치 조절 정본 모듈화:** 제로 의존성 Vanilla ESM 정본(`extension/editor/weight.js`, `weight.d.ts`, `weight_input.js`)과 Python 동등 모듈(`tools/weight_adjust.py`) 구축. `Ctrl+↑/↓`(0.1) · `Ctrl+Shift+↑/↓`(0.05) · `keepDefaultWeight` 연동 지원. `tools/sync.py`의 `EDITOR_FILES`에 등록해 `ComfyUI_BMK_Nodes` 자동 동기화 및 외부 프로젝트 이식 발판 마련(크롬 확장 패널·GUI 미리보기 입력창 적용).
- **한영 태그 사전(glossary) & 검색 통합:** `tools/glossary.py` · `extension/engine/glossary.js` 3계층 병합(`data/glossary/` < `local/glossary/imported.json` < `local/glossary/user.json`) → `local/glossary.json.gz` 분리 빌드(외부 CSV Git 미추적, 정본 `taxonomy` 우선, `추측/Inference` 플래그 분리). CLI(`glossary import/stats`, `search`, `lookup`, `export tagcomplete --with-glossary`), 크롬 확장 NAI 미리보기 `사전 검색` 탭(`--no-local` 시 제외), GUI `Store`·`TagListPage` 한영 통합 검색 및 `EvidencePanel` 한글 사전 요약 카드 반영.
- **검증:** 전체 테스트(Python↔JS 코어·가중치·사전 동등성·GUI·`sync.py` 포함)·`check`·`lint`·`git diff --check` 및 GUI·크롬 확장 UI 시각 확인 통과.

## 바로 할 다음 작업 (우선순위 순)
1. 필요 시 `python tagorg.py sync`로 `ComfyUI_BMK_Nodes`에 최신 코어·팩·가중치 모듈(`weight.js`, `weight_input.js`) 반영 및 외부 프로젝트(Forge 등)로 `weight.js`/`weight.d.ts` 정본 이식.
2. 필요 시 `python tagorg.py glossary import <autocomplete.csv>`로 로컬 사전 갱신 및 `python tagorg.py extension` 재빌드(추후 공개용 자체 공용 사전은 `data/glossary/` Track B 슬롯으로 확장).
3. 새 Danbooru/e621 원본 태그 스냅샷 공개 시 `python tagorg.py import`로 델타 반영 및 `check`·`lint`·`build` 검증.

## 열린 결정 / 주의사항
- 공개 배포용 팩·확장 zip·노드 팩 동기화 시 개인 규칙(`local/guess.json`) 및 외부 임포트 사전(`local/glossary.json.gz`)을 제외하려면 `--no-local`을 사용한다(`--no-build`·`--pack`과 병행 불가).
- `data/source/*.csv`, `data/arrangements/`, `local/`, `work/`는 Git 제외 대상이며 `data/extra/user.csv`는 헤더 1줄만 커밋한다.
- 공개 저장소이므로 작업 브랜치를 원격에 올리지 않고 검증 완료된 `main`만 push한다(`.git/hooks/pre-push` 통과 필수).

## 이번 작업에서 읽을 파일 (Progressive Disclosure)
- `AGENTS.md` — 프로젝트 불변 규칙, 검증 명령, 문서 포인터
- `docs/arrangement.md` — 공용 배열 JSON 형식 및 문법 규칙
- `docs/extension.md` — 크롬 확장 및 Python↔JS 코어 동기화 안내
