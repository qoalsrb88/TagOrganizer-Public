# TagOrganizer-Public — 에이전트 기준 문서 (Hot Memory 정본)

> 이 파일은 이 저장소에서 작업하는 모든 AI 에이전트가 따르는 **유일한 루트 지침**이다(`CLAUDE.md`·`GEMINI.md`는 `@AGENTS.md` 포인터). **200줄 이내**로 유지하며 세부 문서는 아래 포인터를 따라 **필요할 때만** 읽는다.

## 1. 세션 진입 & 문서 포인터 (Progressive Disclosure)

새 세션 시작 시 **`STATE.md`를 가장 먼저** 읽어 현재 작업 상태를 복원하고, 실제 Git 상태(`git status`, `git branch -vv`)를 확인한다. 아래 문서는 해당 작업일 때만 온디맨드로 읽는다.

| 언제 읽는가 | 파일 | 내용 |
|---|---|---|
| **매 세션 시작 (필수)** | `STATE.md` | 현재 커밋·단계, 방금 끝난 일, 다음 할 일, 주의사항 |
| 설계·운영 결정 이력 확인 시 | `docs/decisions.md` | 한 줄 결정 기록(규칙·설계 변경 시 함께 갱신) |
| 제품 개요·기본 CLI/GUI 확인 시 | `README.md` | 설치, `fetch`·`build`·`organize`·`gui`·`extension` 사용법과 라이선스 |
| 배열 세팅(청크 배치) 작업 시 | `docs/arrangement.md` | 공용 배열 JSON 형식 및 문법·주석·자연어 규칙 정본 |
| 태그 분류·보류·일관성 작업 시 | `docs/classification-guide.md` | 태그 분류 기준 및 카테고리·등급 판정 지침 |
| 크롬 확장·JS 코어 작업 시 | `docs/extension.md` | 브라우저 확장 구조 및 Python↔JS 코어 동기화 안내 |
| e621·API 배치 선택 기능 작업 시 | `docs/e621.md`, `docs/api-batch.md` | 두 번째 원본(e621) 구조 및 선택적 API 배치 분류 안내 |
| 과거 완료 문서 조회 시 | `docs/archive/` | 비대해져 아카이빙된 과거 문서(평소 읽지 않음) |

## 2. 프로젝트 개요 & 절대 규칙

- **한 줄 목표:** Danbooru·e621 태그 분류 DB를 빌드하고, 프롬프트를 정렬·구조화·필터하는 단일 코어(Python/JS), CLI, PySide6 GUI, 크롬 확장 및 `ComfyUI_BMK_Nodes` 동기화 정본 저장소.
- **기술 스택:** Python 3.12 (코어·CLI는 표준 라이브러리 전용), PySide6 (선택적 GUI), Vanilla ESM JS (크롬 확장·공용 청크 편집기).
- **문서 작성 원칙:** 코드만 봐도 알 수 있는 디렉터리 나열은 지양하고, 코드로 추론할 수 없는 불변 조건·계약·비표준 명령만 기록한다. 반복 실수(2회+)는 지침 문구 추가보다 `아키텍처 → 린트/훅 → 테스트` 구조화를 우선하고, 검사로 대체된 중복 문구는 삭제한다.
- **절대 규칙:**
  - **단일 파일 stdlib 코어:** `bmk_tag_organizer_core.py`는 표준 라이브러리만 사용하며 ComfyUI 등 외부 런타임을 절대 import하지 않는다(다른 저장소에 그대로 복사해 쓸 수 있어야 함).
  - **Python ↔ JS 코어 동등성:** `bmk_tag_organizer_core.py`의 정렬·구도·문법 동작을 변경하면 `extension/engine/core.js`도 함께 수정하고 `tests/test_extension_core.py` 통과를 유지한다.
  - **입력 무손실 원칙:** 입력 원문을 수정하지 않고 새 문자열을 반환한다. DB에 없는 토큰(`unknown`), 미분류 보류 태그(`etc`), `BREAK` 구간은 조용히 버리지 않는다.
  - **팩 스키마 하위 호환:** `tagpack.json.gz` 확장 시 옛 코어와 옛 팩 양방향의 안전한 폴백을 깨뜨리지 않는다.
  - **CSV·데이터 경계:**
    - `data/extra/user.csv`는 헤더 1줄만 커밋한다(공용 확장 태그는 `data/extra/community.csv`에 추가).
    - `data/overlay/*.csv`를 엑셀로 열거나 저장하지 않는다(`=_=`·`9/11` 등 변형 위험). 수정 후 반드시 `python tagorg.py check`로 검증한다.
    - 원본 CSV(`data/source/*.csv`), 빌드 산출물(`build/`), 배열 파일(`data/arrangements/`, `local/`), 작업 파일(`work/`), 로컬 도구 폴더(`.claude/`, `.local/`, `.sync/` 등)는 Git에 포함하지 않는다.
  - **노드 팩 `sync` 안전 경계:** `extension/editor/`에 새 상대 import 모듈을 추가하면 `tools/sync.py`의 `EDITOR_FILES`에 반드시 반영한다. 편집기 모듈은 import만으로 부작용이 없어야 한다.
  - **공개 저장소 위생 & 줄바꿈:** 공개 저장소이므로 코드·주석·문서·커밋 메시지에 로컬 절대 경로, 개인 이메일·계정 정보, API 키, 내부 작업 메모를 남기지 않는다. 작업 트리는 LF(`core.autocrlf=false`)를 유지하며, 모든 설명·주석·커밋 메시지는 한국어를 기본으로 한다.

## 3. 실행 및 검증 명령 (커밋 전 통과)

```powershell
python -m unittest discover -s tests
python tagorg.py check
python tagorg.py lint
git diff --check
```

- 원본 CSV가 없는 환경에서는 먼저 `python tagorg.py fetch` 후 `python tagorg.py build`를 실행한다.
- `ComfyUI_BMK_Nodes` 반영 전에는 `python tagorg.py sync --dry-run`으로 복사 대상과 충돌 여부를 먼저 확인한다.
- **행동 중심 검증:** 내부 구현에 결합된 과잉 Mock이나 기존 테스트 기대값의 임의 완화를 금지한다. `tests/test_sync.py`의 `test_force_rewrites_info` 등 Git 저장소 전제 테스트는 실제 `.git`이 있는 복제본에서 검증한다.
- **시각 검증(GUI·편집기 UI·렌더링 변경 시):** 테스트 통과만으로 끝내지 말고 실제 화면 또는 미리보기 캡처(PNG)를 직접 열어 잘림·정렬·대비를 확인한다.

## 4. Git 및 컨텍스트 운영

- **원격·작성자:** 공개 GitHub(`qoalsrb88/TagOrganizer-Public`), 기본 브랜치 `main`. 커밋 이메일은 `44153849+qoalsrb88@users.noreply.github.com`을 사용한다.
- **브랜치·푸시 규칙:** 작업 중에는 로컬 브랜치에서 커밋하고 검증 완료 후 `main`에 병합해 `main`만 push한다(작업 브랜치 원격 push 금지, `pre-push` 훅 통과 필수).
- **변경 규율:** 기능 추가·버그 수정 커밋에 무관한 리팩토링을 섞지 않는다(리팩토링은 별도 커밋·기존 테스트 무변경 통과 전제). 같은 전제의 수정이 2회 연속 실패하면 전제를 직접 검증한 뒤 실패한 변경을 정리하고 새 세션에서 재시도한다.
- **문서 비대화 방지:** 마일스톤 완료 시 `STATE.md`(≤ 100줄, 덮어쓰기 전용)를 갱신한다. 긴 작업 중간의 페이즈 전환은 `.local/handoff.md`(git 미추적)를 활용한다. `AGENTS.md` > 200줄, `STATE.md` > 100줄, `docs/decisions.md` > 100줄 시 완료·구버전 내용은 `docs/archive/`로 `git mv`해 압축한다.
