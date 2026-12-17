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

## 지시 경로

2026-12-17에 사용자가 정했다. 사용자는 Claude Code에게만 지시한다. Codex와 Antigravity에게는 Claude Code가 아래 두 스크립트로 일을 맡기고, 결과를 읽어 사용자에게 정리해 보고한다.

| 스크립트 | 하는 일 | 쓰기 권한 |
| --- | --- | --- |
| `bash scripts/ai/codex.sh ask "<질문>"` | 메인 저장소에서 Codex에게 묻는다. | 읽기만 |
| `bash scripts/ai/codex.sh review <브랜치> ["<중점>"]` | 그 브랜치를 `main`과 비교해 리뷰하게 한다. 워크트리가 없으면 만든다. | 읽기만 |
| `bash scripts/ai/codex.sh implement <브랜치> "<작업>" [기준]` | 그 브랜치의 워크트리에서 구현하고 검증하게 한다. 커밋은 하지 않는다. | 워크트리 안에서만 쓴다. 테스트 DB 접속을 위해 네트워크를 연다. |
| `bash scripts/ai/antigravity.sh [--model pro] "<작업>"` | 서버의 Antigravity에게 설계, 조사, 검토를 맡긴다. 대화는 `stockpilot` 프로젝트에 묶여 AGENTS.md와 스킬을 읽는다. | 읽기만. 결과는 답변 글로 받는다. |

두 스크립트는 지시 앞에 저장소 규칙을 붙인다. 규칙은 AGENTS.md와 스킬 읽기, 가운뎃점 금지, 커밋과 push와 배포 금지, 비밀 값 출력 금지, 보고 형식이다. 결과는 `/root/stockpilot-wt/.ai-runs/`에 남는다. Antigravity 대화는 Antigravity 앱 목록에도 "Claude 요청 <날짜-시각>"으로 남는다.

Codex가 구현한 변경은 Claude Code가 diff를 읽고 검증한 뒤 커밋한다. Antigravity는 이 경로에서 파일을 고치지 않는다. 파일 수정과 명령 실행은 Antigravity 앱의 승인을 기다리기 때문이다.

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

### 2. 모델 간 교차 리뷰 (`scripts/ai/codex.sh review`)

Claude Code가 구현을 마치면 `bash scripts/ai/codex.sh review <브랜치>`로 Codex가 diff를 비판적으로 검토하게 한다. Claude Code가 결과를 읽고 고칠 것을 고친다. `openai/codex-plugin-cc`는 같은 일을 Claude Code 화면 안에서 하는 플러그인인데, 사용자가 Claude Code하고만 대화하기로 해서 설치하지 않았다.

- **적용 우선순위.** `backend/app/trading/` 주문 로직, `backend/alembic/` 스키마 변경, 인증과 권한 코드 변경에 우선 사용한다.
- **실행 방식.** 사람이 두 도구 사이에서 diff를 옮기지 않는다. Claude Code가 리뷰를 맡기고 결과를 받아 정리한다.

### 3. 병렬 세션 관리 (`scripts/worktree.sh`와 tmux)

Claude Code와 Codex 세션을 여러 개 동시에 띄울 때는 별도 도구를 설치하지 않는다. [워크트리 스크립트](scripts/worktree.sh)의 `start`가 워크트리를 만들고, 그 폴더에서 에이전트를 tmux 세션으로 띄운다. SSH 접속을 끊어도 세션은 계속 돈다.

```bash
bash scripts/worktree.sh start feat/api-weekly-report claude   # tmux 세션 wt-api-weekly-report
bash scripts/worktree.sh start test/report-cases codex         # tmux 세션 wt-report-cases
bash scripts/worktree.sh list                                  # 워크트리, 브랜치, 돌고 있는 세션
bash scripts/worktree.sh attach feat/api-weekly-report         # 그 세션으로 다시 들어간다
```

tmux 세션에서 나올 때는 `Ctrl+B`를 누른 뒤 `D`를 누른다. 에이전트는 계속 돈다. tmux 안에서 다른 세션으로 옮길 때는 `Ctrl+B`를 누른 뒤 `S`를 누르고 고른다.

Antigravity는 tmux가 아니라 자기 앱에서 워크트리 폴더(`/root/stockpilot-wt/<이름>`)를 연다. Antigravity 안에서 여러 조사나 문서 작업을 병렬로 처리할 때는 `/teamwork` 명령을 사용한다.

검토했다가 쓰지 않은 도구는 다음과 같다.

| 도구 | 쓰지 않는 이유 |
| --- | --- |
| `BloopAI/vibe-kanban` | 2026-12-17에 설치해 시험했다. 개발사가 2026년 4월에 문을 닫아 칸반 보드와 이슈 기능은 별도 클라우드 서버 없이 동작하지 않는다. 자체 로그인이 없어 사내망에 열려면 nginx 인증을 따로 둬야 한다. 같은 날 nginx 설정과 함께 지웠다. |
| `smtg-ai/claude-squad` | 같은 일을 `scripts/worktree.sh start`와 tmux로 할 수 있어 도구를 늘리지 않았다. |

### 4. 선택 도입 및 제외 항목

- **`garrytan/gstack` 보류.** 2026-12-17에 넣지 않기로 했다. `scripts/ai/codex.sh review` 교차 리뷰를 1주 운영한 뒤 리뷰와 QA 스킬만 골라 들일지 다시 정한다.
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
| `start <브랜치> claude\|codex [기준]` | 워크트리가 없으면 만들고, 그 폴더에서 Claude Code나 Codex를 tmux 세션 `wt-<이름>`으로 띄운다. 세션이 이미 있으면 그 세션으로 들어간다. |
| `new <브랜치> [기준]` | 워크트리만 만든다. 브랜치가 이미 있으면 그 브랜치로 만든다. 메인 저장소의 `.claude/skills`, `.agents/skills`, `backend/.venv`를 심볼릭 링크로 연결한다. |
| `attach <브랜치>` | 그 워크트리의 tmux 세션으로 들어간다. |
| `remove <브랜치나 경로> [--delete-branch]` | tmux 세션을 끝내고 링크를 지운 뒤 워크트리를 지운다. 커밋하지 않은 변경이 있으면 지우지 않는다. 메인 저장소는 지우지 않는다. |
| `list` | 워크트리마다 경로, 브랜치, 돌고 있는 tmux 세션을 보인다. |
| `prune` | `git worktree prune -v`와 같다. |

워크트리를 둘 폴더는 `STOCKPILOT_WORKTREES` 환경 변수로 바꿀 수 있다. 기본값은 `/root/stockpilot-wt`다.

### StockPilot 워크트리 생성 시 주의할 점

Git이 추적하지 않는 파일은 새 워크트리에 자동으로 복사되지 않는다. 새 워크트리에서 Claude Code나 테스트를 돌리기 전에 아래 항목을 확인한다.

1. **`.claude/skills`와 `.agents/skills`.** 두 폴더는 gitignore 대상이다. 스킬은 메인 저장소의 `.claude/skills`에만 설치하고, `.agents/skills`는 그 폴더를 가리킨다. 워크트리는 두 폴더를 심볼릭 링크로 공유한다. `scripts/worktree.sh`의 `new`와 `start`가 링크를 만든다.
2. **`backend/.venv`.** 가상환경도 git에 없다. `scripts/worktree.sh`가 메인 저장소의 가상환경을 링크로 연결한다. 의존성을 바꾸는 작업이면 링크를 지우고 워크트리에서 새 가상환경을 만든다.
3. **`frontend/node_modules`.** 프런트엔드 워크트리에서는 `npm ci`를 실행해 의존성을 설치한다. Playwright 브라우저 바이너리는 사용자 캐시(`~/.cache/ms-playwright`)를 공유하므로 워크트리마다 다시 설치하지 않아도 된다.
4. **데이터베이스와 배포.** 워크트리 안에서 `./run.sh pytest -q`는 테스트 전용 DB와 가짜 증권사를 쓰므로 병렬 실행해도 안전하다. 실제 DB 마이그레이션과 `bash scripts/deploy-web.sh` 배포는 `main`으로 합친 뒤 메인 저장소(`/root/stockpilot`)에서만 실행한다.
5. **시크릿 파일.** `/srv/stockpilot-infra/api.env`는 어느 워크트리에도 복사하지 않고 커밋하지 않는다.

## 세 AI의 표준 작업 흐름

큰 기능 하나를 세 AI로 나눠 처리할 때는 아래 여섯 단계를 따른다.

1. **설계와 분해 (Antigravity).** [TODO](TODO.md)와 관련 설계 문서를 읽고 변경 범위, API 계약, 공유 파일 순서를 정한다. 스키마나 API 계약 변경이 있으면 먼저 작은 브랜치로 분리한다.
2. **선행 계약 반영 (Claude Code).** DB 모델이나 API 응답 스키마 변경을 먼저 구현하고 테스트 통과 후 `main`에 합친다.
3. **병렬 구현 (Claude Code와 Codex).** 각자 별도 워크트리에서 맡은 영역을 구현한다. 예를 들어 Claude Code는 화면과 라우터를, Codex는 테스트 스위트나 독립 모듈을 작성한다.
4. **교차 리뷰 (Codex 또는 Claude Code).** 구현하지 않은 모델로 diff를 검토한다. Claude Code 작업은 `scripts/ai/codex.sh review`로 Codex가, Codex 작업은 Claude Code가 직접 확인한다. 설계 관점의 검토가 필요하면 `scripts/ai/antigravity.sh`로 Antigravity에게도 묻는다.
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
| 4 | `main` 브랜치 보호 규칙 | 2026-12-17에 규칙 집합 `main-protection`을 만들었다. 필수 검사는 아직 켜지 않았다. |

규칙 집합 `main-protection`은 GitHub 저장소의 **Settings**, **Rules**, **Rulesets**에 있다.

| 규칙 | 상태 |
| --- | --- |
| Restrict deletions | 켰다. |
| Require a pull request before merging | 켰다. 필요한 승인 수는 0이다. |
| Block force pushes | 켰다. |
| Require status checks to pass | 아직 켜지 않았다. 켤 준비는 끝났다. |
| 예외(Bypass) | Repository admin, Always allow. 저장소 관리자는 `main`에 직접 push할 수 있다. |

필수 검사를 막던 두 문제는 2026-12-17에 고쳤다.

1. `tests/test_jobwatch.py`가 `run_jobs`에 나중에 더한 두 작업(`open_money`, `intraday_supply`)을 가짜로 바꾸지 않아 실패했다. 테스트에 두 작업을 더했다.
2. 두 CI는 `backend/**`나 `frontend/**`가 바뀔 때만 돌아서, 문서만 바꾼 PR에서는 검사가 시작되지 않았다. 지금은 모든 push와 PR에서 돌고, 앞의 `changes` 작업이 경로를 보고 해당 없으면 `tests`나 `browser`를 건너뛴다. GitHub는 건너뛴 작업을 통과로 센다.

필수 검사를 켜려면 `main-protection`을 열어 **Require status checks to pass**를 켜고 `tests`와 `browser`를 더한다. 두 이름은 바뀐 CI가 한 번 돈 뒤에 목록에 나온다.

## 결정한 사항

2026-12-17에 아래와 같이 정했다.

| 항목 | 결정 |
| --- | --- |
| 병렬 세션 관리 도구 | `scripts/worktree.sh start`와 tmux를 쓴다. `vibe-kanban`은 시험한 뒤 지웠고 `claude-squad`는 쓰지 않는다. |
| 스킬 설치 범위 | 메인 저장소의 `.claude/skills`에 한 번 설치한다. Codex와 Antigravity는 같은 폴더를 가리키는 `.agents/skills`를 읽는다. 워크트리는 두 폴더를 심볼릭 링크로 공유한다. 전역 설치는 하지 않는다. |
| `gstack` 도입 | 보류한다. `scripts/ai/codex.sh review` 교차 리뷰를 1주 운영한 뒤 다시 정한다. |
| 지시 경로 | 사용자는 Claude Code에게만 지시한다. Claude Code가 `scripts/ai/`의 스크립트로 Codex와 Antigravity에게 일을 맡긴다. |
| 설치 스크립트 반영 | `obra/superpowers`의 세 스킬을 두 설치 스크립트와 `scripts/skills/rules.json`에 넣었다. |
| 전역 도구 설치 | `openai/codex-plugin-cc`는 설치하지 않는다. Codex CLI는 2026-12-17에 0.178.0으로 올렸다. |
