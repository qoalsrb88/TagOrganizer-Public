# 현재 작업 상태 (Working Memory — 덮어쓰기 전용, ≤ 100줄)

- **갱신:** 2026-12-30 · **브랜치/커밋:** `main` (자연어 추정 엔진·커스텀 태그 관리 UX 고도화 반영)
- **현재 단계:** 자연어 문장형 프롬프트 대응(추정 엔진 v2 · 3계층 규칙 · GUI/확장/CLI 커스텀·추정 관리 UX) 완료 및 확장·노드 팩 동기화 완료

## 방금 끝난 일
- **데이터 보강:** `data/extra/community.csv`에 자연어 화풍·디자인 태그 10종(`loose lineart`, `subtle color variation`, `delicate highlights` 등) 추가, `data/guess.json`에 고신뢰 패턴(`* lineart`, `* trim`, `* color balance` 등)과 `no_head` 제외 목록 추가, `data/overlay/e621.csv` 미분류 3종(`white_sleeveless_shirt`, `bare_hands`, `side_skirt`) 분류.
- **코어 추정 엔진 고도화 (Python ↔ JS 동등):** 끝말 추정 별칭 함정 차단 + 양방향 단복수 폴백 + `no_head`, 5단어+ 전치사/관계절 핵심 명사구(NP Head) 추출(`phrase:`), 추정 차단(`primary: "!"`, 팩 `rules`/`patterns` 구버전 하위 호환 분리), 지연 색인·캐시 기반 오타 유사 힌트(`suggest_similar`), 패턴 정밀도 평가(`evaluate_guess_pattern`), 런타임 오버레이(`TagPack.with_overlay`).
- **3계층 규칙 & CLI:** `배열별 guess > 개인 전역(local/guess.json) > 공용 기본(data/guess.json)` 병합, `extra add`(1-Step 분류 옵션), `extra import`(선검증·롤백 원자성), `guess show/test/import`, `build`/`sync`/`extension --no-local` 경계 보호.
- **GUI · 공용 편집기 · 크롬 확장:** PySide6 1-Step `AddExtraDialog`(부위·고유 외형 프리필), 3계층 `GuessRulesDialog` + 실시간 영향도 시험, 미리보기 우클릭 규칙 생성·차단·UTF-16 안전 오타 교체; 공용 청크 편집기(`editor.js`/`model.js`) 우클릭 메뉴·영향도 시험; 크롬 확장 NAI 패널 `chrome.storage` 로컬 사전 및 CSV/JSON 내보내기·정본 편입 정리.
- **검증 & 동기화:** 전체 단위 테스트(605/605)·`check`·`lint` 통과, `extension` 재빌드 및 `ComfyUI_BMK_Nodes` 동기화 완료.

## 바로 할 다음 작업 (우선순위 순)
1. NovelAI v5 실전 작업에서 크롬 확장 `내 사전`으로 누적한 로컬 커스텀 태그·규칙을 `tagorg.py extra import --with-guess` 또는 GUI `파일 → 확장 로컬 사전 가져오기…`로 정본에 주기적 편입.
2. 새 Danbooru/e621 원본 태그 스냅샷 공개 시 `python tagorg.py import`로 델타 반영 및 `check`·`lint`·`build` 검증.

## 열린 결정 / 주의사항
- 공개 배포용 팩·확장 zip·노드 팩 동기화 시 개인 전역 규칙(`local/guess.json`)을 제외하려면 `--no-local`을 사용한다(`--no-build`·`--pack`과 병행 불가).
- `data/source/*.csv`, `data/arrangements/`, `local/`, `work/`는 Git 제외 대상이며 `data/extra/user.csv`는 헤더 1줄만 커밋한다.
- 공개 저장소이므로 작업 브랜치를 원격에 올리지 않고 검증 완료된 `main`만 push한다(`.git/hooks/pre-push` 통과 필수).

## 이번 작업에서 읽을 파일 (Progressive Disclosure)
- `AGENTS.md` — 프로젝트 불변 규칙, 검증 명령, 문서 포인터
- `docs/arrangement.md` — 공용 배열 JSON 형식 및 문법 규칙
- `docs/extension.md` — 크롬 확장 및 Python↔JS 코어 동기화 안내
