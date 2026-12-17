# 멀티 AI 개발 협업 가이드

StockPilot 저장소에서 Claude Code, Codex, Antigravity를 함께 사용해 역할을 나누고 병렬로 개발하는 절차와 도구 구성을 정리한다.

| 항목 | 값 |
| --- | --- |
| 작성일 | 2026-12-17 |
| 대상 저장소 | `/root/stockpilot` |
| 대상 도구 | Claude Code, Codex, Antigravity |
| 기준 문서 | [AGENTS.md](AGENTS.md), [스킬 정의서](<스킬 정의서.md>), [아키텍처](<아키텍처.md>), [TODO](TODO.md) |

## 왜 조합을 다시 설계하는가

단일 AI로 개발할 때는 한 작업 디렉터리에서 브랜치 하나만 써도 충돌이 없다. Claude Code, Codex, Antigravity 세 계정을 동시에 투입하면 다음 네 가지 문제가 생긴다.

1. **작업 트리 충돌.** 두 AI가 `/root/stockpilot`에서 동시에 파일을 고치면 변경이 서로 덮어쓰이고 `.git/index.lock` 오류가 난다.
2. **스킬 강제 수준의 차이.** Claude Code는 [프로젝트 설정](.claude/settings.json)의 훅으로 [스킬 정의서](<스킬 정의서.md>)의 필수 스킬 읽기를 강제한다. Codex와 Antigravity는 이 훅이 돌지 않으므로 머지 전 공통 검증 절차가 필요하다.
3. **공유 인프라 충돌.** API 서버(8000), PostgreSQL(5434), Elasticsearch(9200), nginx는 서버 한 대에서 하나씩만 돈다([아키텍처](<아키텍처.md>)). 여러 AI가 동시에 마이그레이션을 실행하거나 웹을 배포하면 실행 중인 서비스가 깨진다.
4. **대화 맥락 단절.** 세 도구는 대화 기록을 공유하지 않는다. 구두 지시 대신 Git 브랜치, PR 설명, 저장소 문서로 작업을 넘겨야 한다.

## 도구별 역할 분담

세 계정의 강점과 훅 지원 여부에 따라 주 담당 영역을 나눈다. 한 작업의 구현과 검증은 서로 다른 AI에 배정해 모델 편향을 줄이고 계정별 사용량을 분산한다.

| 도구 | 주 역할 | 잘 맞는 작업 | 주의할 점 |
| --- | --- | --- | --- |
| Claude Code | 주 구현자 | 핵심 기능 구현, API 라우터와 리포트 작성, 자동매매 로직 수정, React 화면 구현 | `.claude/settings.json` 훅이 스킬 규칙을 강제하므로 주 코드 작성에 가장 안전하다. |
| Codex | 병렬 구현자, 교차 리뷰어 | Claude Code와 파일이 겹치지 않는 독립 구현, `pytest` 테스트 보강, 백테스트와 수치 계산, Claude Code 작업에 대한 비판적 코드 리뷰 | 훅이 없으므로 작업 시작 전 [AGENTS.md](AGENTS.md)와 [스킬 정의서](<스킬 정의서.md>)를 직접 읽게 지시한다. |
| Antigravity | 설계와 조사, 브라우저 검수, 문서, 병렬 조율 | 작업 전 설계와 계획 수립(`/plan`, `/grill-me`), 외부 기술 조사, Figma 연동, 실제 브라우저 기반 화면 검수, 설계 문서 작성과 `TODO.md` 갱신, `/teamwork` 병렬 조사 | 훅이 없으므로 문서 작성 시 `technical-writing`, `unslop`, 가운뎃점 금지 규칙을 명시적으로 확인한다. |

### 계정 사용량 분산 기준

- **구현 비중이 큰 기능.** Antigravity에서 설계와 작업 목록을 정리한 뒤, 백엔드와 프런트엔드 구현을 Claude Code와 Codex의 별도 워크트리로 나눠 동시에 진행한다.
- **위험도가 높은 변경.** `backend/app/trading/`, `backend/app/realtime/`, `backend/alembic/` 수정은 Claude Code가 구현하고 Codex가 리뷰한다. 반대로 Codex가 구현한 테스트나 스크립트는 Claude Code나 Antigravity가 검토한다.
- **화면 변경과 회귀 확인.** Claude Code가 React 코드를 작성하면 Antigravity가 브라우저 서브에이전트로 1440px 데스크톱과 390px 모바일 화면을 확인하고, 필요하면 [실제 화면 테스트](frontend/e2e/live.spec.ts) 보완 항목을 정리한다.

## 저장소 영역별 소유 경계

역할을 나눌 때는 기능 이름이 아니라 파일 경로로 경계를 정한다. 두 AI가 같은 파일을 동시에 고치지 않게 한다.

| 영역 | 담당 파일 경로 | 병렬 작업 기준 |
| --- | --- | --- |
| 프런트엔드 화면 | `frontend/src/**`, `frontend/e2e/**` | API 응답 형식을 먼저 합의하면 `VITE_DEMO=1`과 `/api` 모킹으로 백엔드와 동시에 개발한다. |
| 백엔드 API와 리포트 | `backend/app/routers/**`, `backend/app/apidoc.py`, `backend/app/reports/**`, `backend/tests/**` | 경로 변경 시 `apidoc.py`와 [API 정의서](<API 정의서.md>)를 같은 브랜치에서 갱신한다. |
| 자동매매와 수집 | `backend/app/trading/**`, `backend/app/realtime/**`, `backend/app/market/**`, `backend/app/collect.py` | 주문 실행부(`executor.py`)를 다루므로 한 번에 한 브랜치만 수정한다. |
| 데이터 스키마 | `backend/app/models.py`, `backend/alembic/versions/**` | Alembic 리비전 분기를 막기 위해 한 번에 한 작업만 `main`에 먼저 반영한다. |
| 설계 문서와 검수 | 루트 `*.md`, `TODO.md`, `wireframes/**` | 코드 변경과 함께 갱신하거나 별도 문서 브랜치에서 정리한다. |

### 충돌이 잦은 공유 파일

아래 다섯 파일은 여러 작업에서 함께 건드리기 쉽다. 변경을 작게 쪼개 먼저 `main`에 합친 뒤 나머지 병렬 브랜치를 리베이스한다.

- `backend/app/models.py`와 `backend/alembic/versions/`
- `backend/app/apidoc.py`
- `frontend/src/main.tsx` (`liveScreens` 등록)
- `TODO.md`
- `scripts/skills/rules.json`

## 추천 오픈소스 조합

StockPilot은 이미 101개 스킬(`python3 scripts/skills/guard.py doc`의 스킬 목록 기준)과 설계 문서 체계를 갖추고 있다. 자체 문서 구조를 강제하는 무거운 프레임워크 대신, 기존 규칙 위에 얇게 얹을 수 있는 네 가지 계층으로 구성한다.

### 1. 워크플로 스킬 보강 (Claude Code와 Codex 공통)

[Claude 설치 스크립트](scripts/install-claude-skills.sh)는 `obra/superpowers`의 같은 커밋에서 마무리 스킬 두 개(`finishing-a-development-branch`, `verification-before-completion`)와 아래 세 스킬을 설치한다. Claude Code와 Codex가 같은 워크트리 절차와 계획 절차를 따르게 하려는 것이다. 세 스킬은 `scripts/skills/rules.json`의 "Git과 완료 검증" 묶음에 있고, 지시에 워크트리, 구현 계획, 서브에이전트 같은 낱말이 있으면 훅이 알려 준다.

| 스킬 | 출처 | 역할 |
| --- | --- | --- |
| `using-git-worktrees` | `obra/superpowers` | 작업 시작 전 `main`에서 격리된 워크트리와 브랜치를 만들고 초기 테스트 통과를 확인한다. |
| `writing-plans` | `obra/superpowers` | 구현 전에 작업을 작은 단계와 파일 단위, 검증 명령으로 나눈다. |
| `subagent-driven-development` | `obra/superpowers` | 계획의 각 단계를 독립 서브에이전트에 맡기고 단계마다 리뷰와 검증을 거친다. |

Codex 설치 스크립트([설계 스킬 복원 스크립트](scripts/install-design-skills.sh))도 같은 커밋에서 `using-git-worktrees`, `writing-plans`, `subagent-driven-development`, `finishing-a-development-branch`, `verification-before-completion`을 설치한다.

### 2. 모델 간 교차 리뷰 (`openai/codex-plugin-cc`)

Claude Code와 Codex 계정을 모두 보유하고 있으므로 `openai/codex-plugin-cc`를 연결한다. Claude Code에서 구현을 마친 뒤 같은 세션 안에서 `/codex:review` 또는 `/codex:adversarial-review`를 실행해 Codex가 diff를 비판적으로 검토하게 한다.

- **적용 우선순위.** `backend/app/trading/` 주문 로직, `backend/alembic/` 스키마 변경, 인증과 권한 코드 변경에 우선 사용한다.
- **실행 방식.** 사람이 두 터미널 사이에서 diff를 복사해 옮기지 않아도 같은 세션에서 교차 검증이 끝난다.

### 3. 멀티 AI 병렬 실행 관리 (`vibe-kanban`)

Claude Code와 Codex 세션을 여러 개 동시에 띄울 때는 `BloopAI/vibe-kanban`을 쓴다. 2026-12-17에 웹 칸반 보드로 정했다.

| 도구 | 형태 | 하는 일 | 상태 |
| --- | --- | --- | --- |
| `BloopAI/vibe-kanban` | 로컬 웹 칸반 보드 | 할 일 카드마다 Claude Code, Codex, Gemini CLI 세션을 붙이고 diff와 머지 상태를 보드로 본다. | 채택. 사용자가 전역으로 설치한다. |
| `smtg-ai/claude-squad` | 터미널(TUI) | SSH 접속만으로 여러 워크트리 세션을 관리한다. | 채택하지 않았다. |

vibe-kanban은 카드마다 워크트리를 직접 만든다. 이 워크트리에는 `.claude/skills`가 없다. 카드의 세션을 시작하기 전에 워크트리 안에서 아래 명령으로 링크를 만든다. vibe-kanban 프로젝트 설정에 설정 스크립트(setup script) 항목이 있으면 이 명령을 넣어 둔다. 이 항목은 설치한 버전의 설정 화면에서 확인한다.

```bash
ln -sfn /root/stockpilot/.claude/skills .claude/skills
```

Antigravity 안에서 여러 조사나 문서 작업을 병렬로 처리할 때는 별도 도구 없이 `/teamwork` 명령을 사용한다.

### 4. 선택 도입 및 제외 항목

- **`garrytan/gstack` 보류.** 2026-12-17에 넣지 않기로 했다. `openai/codex-plugin-cc` 교차 리뷰를 1주 운영한 뒤 리뷰와 QA 스킬만 골라 들일지 다시 정한다.
- **`bmad-code-org/BMAD-METHOD`와 `github/spec-kit` 도입 제외.** 두 도구는 자체 명세 디렉터리와 문서 양식을 만든다. StockPilot은 이미 [기능 정의서](<기능 정의서.md>), [화면 정의서](<화면 정의서.md>), [API 정의서](<API 정의서.md>), [데이터 설계서](<데이터 설계서.md>)와 Docmost 자동 동기화 구조를 운영하므로 중복 관리 비용이 커진다.

## Git 워크트리와 브랜치 운영 절차

원칙은 **AI 세션 하나당 워크트리 하나, 브랜치 하나**다. `/root/stockpilot` 메인 작업 디렉터리는 `main` 브랜치에 두고 통합과 배포에만 사용한다.

### 브랜치 이름 규칙

접두사로 작업 성격을, 두 번째 구간으로 영역을 적는다.

- `feat/ui-market-report`
- `feat/api-weekly-report`
- `feat/trading-exit-factor`
- `fix/ui-partial-fill`
- `docs/multi-ai-workflow`

### 워크트리 생성과 정리

[워크트리 스크립트](scripts/worktree.sh)로 만들고 지운다. 저장소 안 어느 워크트리에서 실행해도 메인 저장소를 기준으로 동작한다.

```bash
# 브랜치 이름의 마지막 구간으로 ../stockpilot-wt/api-weekly-report를 만든다. 기준 브랜치를 생략하면 main이다.
bash scripts/worktree.sh new feat/api-weekly-report
bash scripts/worktree.sh new feat/ui-market-report main

# 열린 워크트리 확인
bash scripts/worktree.sh list

# 머지 완료 후 정리. --delete-branch는 머지된 브랜치만 지운다.
bash scripts/worktree.sh remove feat/api-weekly-report --delete-branch
bash scripts/worktree.sh prune
```

| 명령 | 하는 일 |
| --- | --- |
| `new <브랜치> [기준]` | 워크트리를 만들고 메인 저장소의 `.claude/skills`를 심볼릭 링크로 연결한다. 브랜치가 이미 있으면 그 브랜치로 만든다. 백엔드 가상환경 링크와 `npm ci` 명령을 안내한다. |
| `remove <브랜치나 경로> [--delete-branch]` | 링크를 지운 뒤 워크트리를 지운다. 커밋하지 않은 변경이 있으면 지우지 않는다. 메인 저장소는 지우지 않는다. |
| `list`, `prune` | `git worktree list`, `git worktree prune -v`와 같다. |

워크트리를 둘 폴더는 `STOCKPILOT_WORKTREES` 환경 변수로 바꿀 수 있다. 기본값은 `/root/stockpilot-wt`다.

### StockPilot 워크트리 생성 시 주의할 점

Git이 추적하지 않는 파일은 새 워크트리에 자동으로 복사되지 않는다. 새 워크트리에서 Claude Code나 테스트를 돌리기 전에 아래 항목을 확인한다.

1. **`.claude/skills`.** 이 폴더는 gitignore 대상이다. 메인 저장소에만 설치하고 워크트리는 심볼릭 링크로 공유한다. `scripts/worktree.sh new`가 링크를 만든다.
2. **`backend/.venv`.** 가상환경도 git에 없다. 워크트리의 `backend`에서 `ln -s /root/stockpilot/backend/.venv .venv`로 메인 저장소의 가상환경을 연결한다. 의존성을 바꾸는 작업이면 연결하지 말고 워크트리에서 새 가상환경을 만든다.
3. **`frontend/node_modules`.** 프런트엔드 워크트리에서는 `npm ci`를 실행해 의존성을 설치한다. Playwright 브라우저 바이너리는 사용자 캐시(`~/.cache/ms-playwright`)를 공유하므로 워크트리마다 다시 설치하지 않아도 된다.
4. **데이터베이스와 배포.** 워크트리 안에서 `./run.sh pytest -q`는 테스트 전용 DB와 가짜 증권사를 쓰므로 병렬 실행해도 안전하다. 실제 DB 마이그레이션과 `bash scripts/deploy-web.sh` 배포는 `main`으로 합친 뒤 메인 저장소(`/root/stockpilot`)에서만 실행한다.
5. **시크릿 파일.** `/srv/stockpilot-infra/api.env`는 어느 워크트리에도 복사하지 않고 커밋하지 않는다.

## 세 AI의 표준 작업 흐름

큰 기능 하나를 세 AI로 나눠 처리할 때는 아래 여섯 단계를 따른다.

1. **설계와 분해 (Antigravity).** [TODO](TODO.md)와 관련 설계 문서를 읽고 변경 범위, API 계약, 공유 파일 순서를 정한다. 스키마나 API 계약 변경이 있으면 먼저 작은 브랜치로 분리한다.
2. **선행 계약 반영 (Claude Code).** DB 모델이나 API 응답 스키마 변경을 먼저 구현하고 테스트 통과 후 `main`에 합친다.
3. **병렬 구현 (Claude Code와 Codex).** 각자 별도 워크트리에서 맡은 영역을 구현한다. 예를 들어 Claude Code는 화면과 라우터를, Codex는 테스트 스위트나 독립 모듈을 작성한다.
4. **교차 리뷰 (Codex 또는 Claude Code).** 구현하지 않은 모델로 diff를 검토한다. Claude Code 작업은 `/codex:adversarial-review`로, Codex 작업은 Claude Code나 Antigravity로 확인한다.
5. **통합 검증과 시각 검수 (Antigravity 및 CI).** 각 브랜치에서 아래 검증 명령을 모두 통과시킨다. 화면 변경은 Antigravity가 1440px와 390px 브라우저에서 동선과 잘림을 확인한다.
6. **머지, 문서 동기화, 정리.** `main`으로 합치고 관련 설계 문서와 `TODO.md`를 갱신한다. 워크트리를 제거하고 메인 저장소에서 필요 시 `bash scripts/deploy-web.sh`로 배포한다.

### 머지 전 필수 검증

어느 AI가 작성했든 머지 전에 아래 조건을 모두 확인한다.

| 변경 영역 | 필수 실행 명령 | 확인 항목 |
| --- | --- | --- |
| 백엔드 (`backend/**`) | `backend`에서 `./run.sh pytest -q` | 전체 테스트와 `tests/test_apidoc.py` 통과 |
| 프런트엔드 (`frontend/**`) | `frontend`에서 `npm run build` 및 `npm run test:e2e` | 빌드, 탭 검사(`check-tabs.mjs`), 1440px와 390px E2E 통과 |
| 문서 (`*.md`) | 가운뎃점(U+00B7) 검색 및 `unslop` 검토 | 가운뎃점 0건, 깨진 링크 없음, [용어 정의서](<용어 정의서.md>) 준수 |

### AI 간 인계 기록 양식

한 AI가 작업을 마치고 다른 AI에게 리뷰나 후속 작업을 넘길 때는 PR 본문이나 작업 메모에 아래 다섯 줄을 남긴다.

```text
브랜치: feat/api-weekly-report (워크트리: ../stockpilot-wt/api-weekly-report)
작성 도구: Claude Code
변경 파일: backend/app/routers/reports.py, backend/app/apidoc.py, backend/tests/test_reports.py
실행한 검증: ./run.sh pytest -q (통과), Swagger /api/docs 확인
남은 작업: Codex 적대적 리뷰 후 Antigravity에서 프런트엔드 연동 검수
```

## GitHub 자동화

여러 AI의 브랜치를 안전하게 합치기 위한 네 가지 장치와 각각의 상태다.

| 순서 | 장치 | 상태 |
| --- | --- | --- |
| 1 | 백엔드 CI([backend.yml](.github/workflows/backend.yml)) | 이미 있던 CI를 보강했다. `backend/**`가 바뀐 푸시와 PR에서 PostgreSQL 16 서비스 컨테이너를 띄우고, Alembic 업그레이드와 다운그레이드를 확인한 뒤 `tests/test_apidoc.py`를 먼저, 나머지 `pytest`를 다음에 실행한다. |
| 2 | 가운뎃점(U+00B7) 유입과 시크릿 패턴 검사 | 아직 없다. 지금은 PR 템플릿의 확인 명령으로 사람이 검사한다. |
| 3 | PR 템플릿([pull_request_template.md](.github/pull_request_template.md)) | 추가했다. 작성 AI 도구, 읽은 스킬, 검증 결과, 가운뎃점 미사용, 문서 갱신 체크리스트를 채운다. |
| 4 | `main` 브랜치 보호 규칙 | 사용자가 GitHub 설정에서 건다. 아래 순서를 따른다. |

브랜치 보호 규칙은 GitHub 저장소의 **Settings**, **Branches**(또는 **Rules**, **Rulesets**)에서 `main`을 대상으로 만든다.

1. **Require a pull request before merging**을 켠다.
2. **Require status checks to pass**를 켜고 `tests`(StockPilot backend)와 `browser`(StockPilot frontend)를 고른다. 두 검사는 한 번 이상 실행된 뒤에 목록에 나온다.
3. **Block force pushes**를 켠다.

두 CI는 바뀐 경로에 해당할 때만 돈다. 필수 검사로 걸면 문서만 바꾼 PR은 검사가 돌지 않아 머지가 막힐 수 있다. 이런 PR이 잦으면 필수 검사 대신 규칙 집합(ruleset)의 경로 조건을 쓴다.

## 결정한 사항

2026-12-17에 아래와 같이 정했다.

| 항목 | 결정 |
| --- | --- |
| 병렬 세션 관리 도구 | 웹 칸반 보드인 `BloopAI/vibe-kanban`을 쓴다. `smtg-ai/claude-squad`는 쓰지 않는다. |
| 스킬 설치 범위 | 메인 저장소의 `.claude/skills`에 설치하고 워크트리는 심볼릭 링크로 공유한다. `~/.claude/skills` 전역 설치는 하지 않는다. |
| `gstack` 도입 | 보류한다. `openai/codex-plugin-cc` 교차 리뷰를 1주 운영한 뒤 다시 정한다. |
| 설치 스크립트 반영 | `obra/superpowers`의 세 스킬을 두 설치 스크립트와 `scripts/skills/rules.json`에 넣었다. |
| 전역 도구 설치 | `vibe-kanban`과 `openai/codex-plugin-cc`는 사용자가 직접 설치한다. 저장소 스크립트는 설치하지 않는다. |
