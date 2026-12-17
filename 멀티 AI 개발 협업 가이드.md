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

2026-12-17에 사용자가 정했다. 사용자는 Claude Code에게만 지시한다. 사용자와 대화하는 Claude Code 세션이 5번 역할(통합 관리)이고, 나머지 역할에게는 [팀 도구](scripts/ai/team.py)로 일을 맡긴다. 결과를 읽고 검증해 사용자에게 정리해 보고하는 것도 통합 관리가 한다.

```bash
python3 scripts/ai/team.py run <역할> "<작업>" [--chat <이름>] [--new] [--branch feat/x] [--base main]
python3 scripts/ai/team.py chats [--all]       # 대화마다 제목, 상태, 맥락 사용, 그 AI에서 여는 방법
python3 scripts/ai/team.py status              # 역할별 열린 대화 수, 작업 중인 대화 수, Codex 한도 소진율
python3 scripts/ai/team.py board -n 20         # 작업 보드의 최근 기록
python3 scripts/ai/team.py notes <대화>        # 그 대화의 마지막 인계 메모. integrator는 통합 관리의 인계 메모
python3 scripts/ai/team.py close <대화>        # 대화를 목록에서 닫는다. 그 AI에서는 계속 열 수 있다.
python3 scripts/ai/team.py handoff "<메모>"    # 통합 관리의 인계 메모를 남긴다
```

- 파일을 고치는 역할은 `--branch`를 줘야 한다. 그 브랜치의 워크트리(`/root/stockpilot-wt/<이름>`)에서만 일한다. 퀀트 실험은 저장소 밖 `/root/stockpilot-research`에서 일한다.
- 모든 지시 앞에 역할 소개와 저장소 규칙을 붙인다. 규칙은 AGENTS.md와 스킬 읽기, 가운뎃점 금지, 커밋과 push와 배포 금지, 비밀 값 출력 금지, 담당 경로 밖 수정 금지, 보고 형식, 인계 메모다.
- 결과를 커밋하는 것은 통합 관리다. 다른 역할은 커밋하지 않는다.
- Antigravity는 이 경로에서 읽기만 한다. 파일 수정과 명령 실행은 Antigravity 앱의 승인을 기다리기 때문이다. Antigravity 대화는 앱 목록에도 역할 이름으로 남는다.

## 역할

역할과 담당 경로, 먼저 읽을 스킬은 [역할 정의](scripts/ai/roles.json)에 있다. 팀 도구가 이 파일을 읽어 지시를 만든다.

| 번호 | 역할(`team.py`의 이름) | AI | 맡는 일 | 담당 경로 | 검토 |
| --- | --- | --- | --- | --- | --- |
| 1 | 주문 엔진(`order-engine`) | Claude 작업자 | 주문, 체결, 실시간 단타, 증권사 연동 | `backend/app/trading/`, `realtime/`, `brokers/` | 10 |
| 2 | 프런트엔드 UI(`frontend`) | Claude 작업자 | 화면, 실제 데이터 화면 전환, 반응형 | `frontend/src/` | 12 |
| 3 | 인프라와 CI/CD(`infra`) | Claude 작업자 | CI, 배포, systemd, nginx, 백업 | `.github/`, `deploy/`, `scripts/` | 10 |
| 4 | 보안(`security`) | Claude 작업자 | 로그인, 권한, 비밀 값 관리, 공개 저장소 유출 검사 | `backend/app/auth.py`, `security.py`, `routers/users.py` | 10 |
| 5 | 통합 관리(`integrator`) | Claude Code(사용자와 대화하는 세션) | 작업 분배, 공유 파일 반영, 머지, 보고 | `models.py`, 마이그레이션, `main.tsx`, `apidoc.py`, `TODO.md` | 사용자 |
| 6 | 백엔드 API(`backend-api`) | Codex | 새 화면 API와 집계 | `backend/app/routers/`, `reports/` | 5 |
| 7 | 데이터와 DB(`data`) | Codex | 테이블 설계 초안, 마이그레이션 초안, 쿼리 개선, 수집 작업 | `backend/app/market/`, `collect.py` | 5 |
| 8 | 테스트 엔지니어(`test`) | Codex | 회귀 테스트, 경계값과 예외 경로, 간헐적 실패 제거 | `backend/tests/`, `frontend/e2e/` | 5 |
| 9 | 퀀트 실험(`quant`) | Codex | 연구 가이드에 따른 실험과 `summary.json` | `/root/stockpilot-research/` | 12 |
| 10 | 적대적 리뷰어(`adversarial-review`) | Codex | 다른 AI가 만든 변경의 비판적 리뷰. 읽기만 한다. | 없음 | 없음 |
| 11 | 제품 설계와 문서(`design`) | Antigravity | 기능과 화면 설계안, API 응답 형식, 작업 분해, 완료 기준, 문서 초안 | 없음(글로 낸다) | 5 |
| 12 | 연구와 검수(`research`) | Antigravity | 외부 조사, 가설 사전 등록, 편향 감사, 사용성 검토 | 없음(글로 낸다) | 5 |

"Claude 작업자"는 통합 관리가 `claude -p`로 띄우는 별도 Claude Code 세션이다. 프로젝트 훅이 그대로 돌아 스킬 읽기를 강제한다. 작업 세부 내용이 통합 관리의 맥락을 채우지 않게 하려고 분리했다.

한 기능은 이렇게 흐른다. 11번이 응답 형식과 완료 기준을 정한다. 6번(API)과 2번(화면)이 각자의 브랜치에서 동시에 만들고, 8번이 테스트를 보강한다. 10번이 Claude가 만든 변경을, 12번이 화면의 사용성을, 5번이 Codex가 만든 변경을 검토한다. 5번이 공유 파일을 반영하고 합친 뒤 사용자에게 보고한다.

## 대화와 맥락 관리

AI마다 한 대화에 담을 수 있는 분량(컨텍스트 윈도우)이 정해져 있다. 한 대화가 무거워지면 새 대화를 열어 나눠 진행한다. 팀 도구는 대화를 아래 규칙으로 만들고 관리한다.

| 항목 | 방법 |
| --- | --- |
| 대화 | 한 역할의 대화 하나를 "역할/이름"으로 부른다. 이름은 `--chat`으로 주고, 없으면 브랜치 이름의 마지막 구간, 그것도 없으면 `main`이다. 한 역할이 대화를 여러 개 가질 수 있다. |
| 동시 실행 | 서로 다른 대화는 동시에 돈다. 같은 역할의 일도 대화 이름을 다르게 주면 나란히 돌릴 수 있다. 한 대화는 한 번에 한 작업만 받는다. |
| 이어 쓰기 | 같은 대화의 다음 작업은 같은 대화에 보낸다. 앞에서 읽은 코드와 결정을 기억한다. Claude는 `--resume`, Codex는 `codex exec resume`, Antigravity는 `agentapi send-message`를 쓴다. |
| 제목 | 모든 대화의 제목은 `SP <번호>. <역할> \| <이름>`이다. Claude는 `claude --resume` 목록에, Codex는 스레드 목록에, Antigravity는 대화 목록에 같은 제목으로 보인다. 사용자는 그 AI의 앱에서 대화를 직접 열어 이어 쓸 수 있고, 그때도 역할과 규칙이 대화 안에 남아 있다. `team.py chats`가 AI마다 여는 방법을 보인다. |
| 맥락 측정 | 마지막 모델 호출의 크기를 잰다. Claude는 JSON 결과의 마지막 `iterations`, Codex는 세션 기록(`~/.codex/sessions`)의 `last_token_usage`와 `model_context_window`, Antigravity는 대화 기록의 `input_tokens`와 `cache_read_tokens`다. |
| 인계 메모 | 모든 답변 끝에 "## 인계 메모"(15줄 이내)를 쓰게 하고 대화별로 저장한다. |
| 새 대화 | 맥락이 윈도우의 50%(`roles.json`의 `rotate_ratio`)를 넘으면 다음 작업은 새 대화에서 역할 소개와 인계 메모로 시작한다. `--new`를 주면 바로 새 대화를 연다. 새 대화의 제목에는 `(2)`, `(3)` 순번이 붙는다. Claude 작업자는 작업 폴더가 바뀔 때도 새 대화를 연다. Claude 대화는 폴더별로 저장되기 때문이다. |
| 작업 보드 | 시작, 끝, 실패, 새 대화, 닫기를 모두 `board.md`에 적는다. 각 AI의 역할 소개에도 이 파일의 위치를 넣어, 그 AI의 대화 안에서도 팀의 진행 상황을 읽게 한다. |
| 통합 관리의 새 대화 | 사용자와 대화하는 Claude Code 대화가 길어지면 통합 관리가 `team.py handoff`로 인계 메모를 남기고, 사용자는 새 Claude Code 대화를 연다. 새 대화는 `team.py notes integrator`, `team.py chats`, `team.py board`로 이어서 할 일을 찾는다. |

상태 파일은 git 밖 `/root/stockpilot-wt/.ai-sessions/`에 있다. 대화별 상태(`chats/<역할>--<이름>.json`), 인계 메모(`chats/<역할>--<이름>.notes.md`), 통합 관리의 인계 메모(`integrator.notes.md`), `board.md`, 답변과 로그(`runs/`)가 들어 있다.

2026-12-17과 18일에 세 AI 모두 시험했다. 같은 대화로 두세 번 작업을 이어 받았고, 앞 작업의 질문과 답을 기억했다. Codex 맥락을 한도 위로 바꿔 놓자 새 대화가 열려 인계 메모를 이어받았다. Codex 대화 두 개를 동시에 돌렸고, 같은 대화에 일을 겹쳐 보내면 거절했다. 세 AI의 대화 목록에서 `SP` 제목을 확인했다. 시험 당시 측정값은 Codex 35,806/258,400토큰, Antigravity 23,259/500,000토큰, Claude 작업자 56,458/1,000,000토큰이었다.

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

### 2. 모델 간 교차 리뷰 (10번 역할)

Claude가 구현을 마치면 `python3 scripts/ai/team.py run adversarial-review "<브랜치>를 main과 비교해 리뷰해" --branch <브랜치>`로 Codex가 diff를 비판적으로 검토하게 한다. Claude Code가 결과를 읽고 고칠 것을 고친다. `openai/codex-plugin-cc`는 같은 일을 Claude Code 화면 안에서 하는 플러그인인데, 사용자가 Claude Code하고만 대화하기로 해서 설치하지 않았다.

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

- **`garrytan/gstack` 보류.** 2026-12-17에 넣지 않기로 했다. 10번 역할(적대적 리뷰어)의 교차 리뷰를 1주 운영한 뒤 리뷰와 QA 스킬만 골라 들일지 다시 정한다.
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
4. **교차 리뷰.** 구현하지 않은 AI가 검토한다. Claude가 만든 변경은 10번(적대적 리뷰어, Codex)이, Codex가 만든 변경은 5번(통합 관리)이 diff와 테스트로 확인한다. 화면과 설계는 12번(연구와 검수, Antigravity)에게도 묻는다.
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
| `gstack` 도입 | 보류한다. 10번 역할(적대적 리뷰어)의 교차 리뷰를 1주 운영한 뒤 다시 정한다. |
| 지시 경로 | 사용자는 Claude Code에게만 지시한다. Claude Code(5번 통합 관리)가 `scripts/ai/team.py`로 나머지 11개 역할에게 일을 맡긴다. |
| 역할과 대화 | 12개 역할을 `scripts/ai/roles.json`에 둔다. 한 역할이 이름 붙은 대화를 여러 개 가질 수 있고, 대화마다 맥락이 윈도우의 50%를 넘으면 인계 메모로 새 대화를 연다. 모든 대화는 세 AI의 앱에서 같은 `SP` 제목으로 보인다. |
| 설치 스크립트 반영 | `obra/superpowers`의 세 스킬을 두 설치 스크립트와 `scripts/skills/rules.json`에 넣었다. |
| 전역 도구 설치 | `openai/codex-plugin-cc`는 설치하지 않는다. Codex CLI는 2026-12-17에 0.178.0으로 올렸다. |
