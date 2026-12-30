# 결정 기록

한 줄에 결정 하나. 날짜 · 결정 · 이유(근거).
100줄을 넘거나 마일스톤이 완료되면 이전 기록을 `docs/archive/decisions-<단계>.md`로 `git mv`하고 현재 유효한 핵심 결정만 남긴다.

- 2026-11-03 · `TagOrganizer-Public` 공개 저장소를 유일한 활성 개발 정본으로 운영 · 중복 이식 제거 및 일관된 공개 이력 관리
- 2026-11-06 · 공용 청크 편집기(`extension/editor/`) 모듈 6종을 `tools/sync.py`의 `EDITOR_FILES` 단일 목록으로 `ComfyUI_BMK_Nodes`에 동기화 · 상대 import 누락 및 어댑터 코드 중복 방지
- 2026-12-12 · 3-Tier 컨텍스트 관리 구조(`AGENTS.md` + `STATE.md` + `docs/decisions.md` + `docs/archive/`) 도입 · 장기 유지보수 시 문서 비대화 및 세션 간 컨텍스트 손실 방지(공개 저장소 위생 기준 준수)
- 2026-12-30 · 영문 자연어 문장형 프롬프트 대응을 3계층(확장 DB · 추정 엔진 NP Head/별칭 차단/3계층 규칙 · 크롬 확장 로컬 사전)으로 분리하고 차단 규칙(`!`)은 `guess.rules`로 분리 저장 · 구버전 코어 하위 호환 유지 및 영구 DB 비대화 방지
- 2026-12-30 · `Ctrl+↑/↓` 가중치 조절을 제로 의존성 정본(`extension/editor/weight.js`·`weight.d.ts`·`weight_input.js` ↔ `tools/weight_adjust.py`)으로 분리해 `EDITOR_FILES`에 포함하고, 한영 태그 사전은 `tagpack`과 분리된 `local/glossary.json.gz`(3계층 병합·`--no-local` 제외)로 운영 · 다중 프로젝트 이식성 확보 및 공개 저장소 라이선스·로딩 성능 경계 준수
