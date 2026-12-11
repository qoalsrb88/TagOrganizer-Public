# 현재 작업 상태 (Working Memory — 덮어쓰기 전용, ≤ 100줄)

- **갱신:** 2026-12-12 · **브랜치/커밋:** `main` (`cee4067` 기반)
- **현재 단계:** 코어 v1.11 · 공용 청크 편집기 동기화 완료 · 3-Tier 장기 컨텍스트 체계 도입

## 방금 끝난 일
- 코어 v1.11(`framing_frame`, `view_dial`) 및 퀵 세팅 그림 모듈(`extension/editor/stage.js`, `figure.js`, `glyphs.js`, `glyphs.json`)을 구현하고 `tools/sync.py` 동기화 대상에 반영(`cee4067`).
- 장기 유지보수용 3-Tier 컨텍스트 구조(`AGENTS.md`, `STATE.md`, `CLAUDE.md`, `GEMINI.md`, `docs/decisions.md`, `docs/archive/`) 세팅 및 `TagOrganizer-Public` 단일 정본 일원화.

## 바로 할 다음 작업 (우선순위 순)
1. 새 Danbooru/e621 원본 태그 스냅샷 공개 시 `python tagorg.py import`로 델타 반영 및 `check`·`lint`·`build` 검증.
2. 코어·GUI·크롬 확장·공용 청크 편집기 개선 시 `docs/arrangement.md` 계약과 `ComfyUI_BMK_Nodes` 동기화 호환성 유지.

## 열린 결정 / 주의사항
- 공개 저장소이므로 작업 브랜치를 원격에 올리지 않고 검증 완료된 `main`만 push한다(`.git/hooks/pre-push` 통과 필수).
- `data/source/*.csv`, `data/arrangements/`, `local/`, `work/`는 Git 제외 대상이므로 새 환경에서는 `python tagorg.py fetch`로 원본 CSV를 내려받아 사용한다.
- `data/extra/user.csv`는 헤더 1줄만 유지하며, 공용 태그는 `data/extra/community.csv`에 추가한다.

## 이번 작업에서 읽을 파일 (Progressive Disclosure)
- `AGENTS.md` — 프로젝트 불변 규칙, 검증 명령, 문서 포인터
- `docs/arrangement.md` — 공용 배열 JSON 형식 및 문법 규칙
- `docs/extension.md` — 크롬 확장 및 Python↔JS 코어 동기화 안내
