# StockPilot 문서 작성 규칙

## 가운뎃점 사용 금지

StockPilot 작업에서 작성하거나 수정하는 모든 텍스트에는 가운뎃점(U+00B7)을 쓰지 않는다. 문서, 화면 문구, Figma 레이어 이름, 코드 주석, 사용자에게 보내는 답변에도 같은 규칙을 적용한다.

문장에서는 단어 사이의 관계에 맞는 조사나 접속어를 쓴다. 화면에서 의미가 다른 값은 각각 이름을 붙여 표시한다. 예를 들어 주문 이력의 조회일, 주문 출처, 체결 건수는 별도 항목으로 표시한다.

## 탭 구현과 배포 검사

주 메뉴, 섹션 메뉴, 본문 보기 전환은 [Tabs](frontend/src/workspace/Tabs.tsx)를 사용한다. 리포트는 같은 파일의 `ReportTabs`를 사용한다. 화면별 코드는 이름, 이동 주소나 전환 동작, 현재 선택만 전달한다. 탭의 크기와 상태는 [공통 스타일](frontend/src/workspace/section-tabs.css)에서 수정한다.

새로운 종류의 탭을 추가하면 [탭 검사](frontend/scripts/check-tabs.mjs)에 해당 화면을 등록한다. `frontend`에서 `npm run build`를 실행하면 Chromium이 모바일, 태블릿, PC 폭에서 공통 부품과 선택 표시를 확인한다. 이 검사가 실패하면 빌드와 웹 배포가 중단된다. 새 개발 환경에서는 `npm ci` 다음에 `npx playwright install chromium`을 실행한다.

## 스킬 사용 규칙

모든 작업은 [스킬 정의서](<스킬 정의서.md>)에서 스킬을 골라 읽고 시작한다. 사용자는 설치된 스킬을 모른다. 스킬을 고르는 일은 작업하는 쪽이 한다.

1. 지시를 받으면 스킬 정의서의 두 표에서 해당하는 스킬을 찾는다. 첫 표는 고치는 파일로, 둘째 표는 지시의 낱말로 찾는다.
2. 파일을 고치기 전에 그 스킬을 Skill 도구로 읽는다. 목록에 없는 스킬(`technical-writing`, `unslop`)은 `SKILL.md`를 직접 읽는다.
3. 보고에 읽은 스킬과 그 스킬로 정한 것을 적는다. 읽지 않은 스킬은 적지 않는다.

Codex와 Antigravity에서는 작업을 시작할 때 [스킬 정의서](<스킬 정의서.md>)를 직접 연다. 고칠 파일과 사용자 요청을 두 규칙 표에서 찾아 해당 스킬의 `SKILL.md`를 읽는다. 두 도구는 저장소의 `.agents/skills`에서 스킬을 찾는다. 이 폴더는 `.claude/skills`를 가리키는 링크라서 세 AI가 같은 스킬을 읽는다. 링크가 없으면 저장소 루트에서 `bash scripts/install-claude-skills.sh`를 실행한다. 두 도구에는 훅이 없으므로, 보고에 읽은 스킬과 가운뎃점 검사 결과를 직접 적는다. 화면 폭을 고칠 때는 브라우저에서 대상 기기별 화면을 캡처해 눈으로 확인하고 본문과 차트의 양쪽 경계를 잰다.

사용자는 Claude Code에게만 지시한다. 사용자와 대화하는 Claude Code 대화가 통합 관리를 맡고, 나머지 11개 역할(Claude 작업자, Codex, Antigravity)에게 `python3 scripts/ai/team.py run <역할> "<작업>" [--chat <이름>]`으로 일을 맡긴다. 역할은 `scripts/ai/roles.json`에 있다. 한 역할이 이름 붙은 대화를 여러 개 가질 수 있고, 대화가 무거워지면 인계 메모로 새 대화를 연다. 모든 대화는 세 AI의 앱에서 `SP <번호>. <역할> | <이름>` 제목으로 보인다. 새 Claude Code 대화는 `team.py notes integrator`, `team.py chats`, `team.py board`부터 읽는다. 쓰는 방법은 [멀티 AI 개발 협업 가이드](<멀티 AI 개발 협업 가이드.md#지시-경로>)에 있다.

Claude Code에서는 [프로젝트 설정](.claude/settings.json)의 훅이 이 규칙을 강제한다. 문서, 화면 코드, API 경로, 테이블 파일은 필요한 스킬을 읽기 전에는 고칠 수 없다. 훅이 수정을 거절하면 알려 준 스킬을 읽고 다시 한다. Bash로 파일을 써서 훅을 피하지 않는다. 규칙을 바꾸려면 `scripts/skills/rules.json`을 고치고 스킬 정의서를 다시 만든다.

## 문서 작성 방법

이 저장소에서 문서를 새로 쓰거나 수정하거나 검토할 때는 매번 `technical-writing`을 적용한다. 작업 전에 설치된 스킬의 `SKILL.md`를 읽고, 문장을 마무리할 때는 스킬이 지정한 `unslop`으로 표현을 검토한다. 로컬 스킬을 찾을 수 있으면 해당 설치본을 사용하고, 다른 환경에서는 아래의 고정된 원문을 읽는다. [technical-writing](https://github.com/cursor/plugins/blob/eb4db2b55b2b7dec3d9282754cddf0a56bf4ff10/pstack/skills/technical-writing/SKILL.md)과 [unslop](https://github.com/cursor/plugins/blob/eb4db2b55b2b7dec3d9282754cddf0a56bf4ff10/pstack/skills/unslop/SKILL.md)

기능 정의서, API 정의서, 데이터 설계서는 개발자가 항목을 찾아볼 수 있게 구성한다. 용어는 [용어 정의서](<용어 정의서.md>)의 표기를 따르고, 확정한 동작과 아직 결정할 사항을 구분한다. 문서별 전문 스킬은 [TODO의 문서와 기준](<TODO.md#문서와-기준>)에 따라 적용한다.

## 연구와 개발의 결과는 문서로 남긴다

연구를 하면 결과를 저장소 루트의 Markdown 문서로 남긴다. 무엇을 검증했는지, 쓴 데이터와 기간, 결과의 수치, 결론과 다음에 할 일을 적는다. 대화의 답변이나 `/root/stockpilot-research`의 스크립트 출력으로 끝내지 않는다. 전략의 규칙과 실제 값이 들어간 연구 문서는 커밋하지 않는다. 커밋하지 않은 문서도 아래의 위키에는 올라간다.

개발 작업이 기능, 화면, API, 표, 운영 방식을 바꾸면 해당 설계 문서를 같은 작업에서 고친다. 새로 정한 구조나 절차는 기존 문서에 들어가지 않으면 새 문서로 쓴다.

저장소 루트의 `.md` 문서와 `backend/README.md`는 Docmost 위키(`https://192.168.35.86:8443`)의 `StockPilot 문서` 공간에 10분마다 올라간다. `stockpilot-docmost-sync.timer`가 `scripts/docmost_sync.py`를 실행한다.

- 새 문서는 먼저 `분류 전 문서` 아래에 올라간다. `/srv/docmost/tree.json`에 문서의 자리를 넣으면 다음 동기화 때 그 자리로 옮긴다. 이 파일은 커밋하지 않는 연구 문서의 이름을 담고 있어 저장소 밖에 둔다.
- 저장소에서 지운 문서는 Docmost의 휴지통으로 간다.
- 위키에서 고친 내용은 다음 동기화 때 저장소의 내용으로 덮어쓴다. 문서는 저장소에서 고친다.
- 바로 올려야 하면 `backend`에서 `./run.sh python ../scripts/docmost_sync.py`를 실행한다.

## Figma 설계부터 웹 구현까지

한 번에 한 화면이나 한 사용자 동선을 다룬다. [TODO의 화면](<TODO.md#화면>), [화면 정의서](<화면 정의서.md>), [UI 디자인 가이드](<UI 디자인 가이드.md>)와 해당 Figma 프레임을 먼저 확인한다. 이미 승인된 시각 기준과 검토 중인 메뉴 구조의 승인 상태를 [TODO의 승인 상태](<TODO.md#승인-상태>)에 따로 기록한다.

Figma에서 검색바의 배치나 동작을 설계할 때도 1~4단계를 적용한다. 승인한 동작을 React에서 복구하는 작업은 아래 작업별 검수표를 사용한다. 시작할 때 이번에 사용할 UX/UI 스킬과 각 스킬로 판단할 항목을 사용자에게 알린다. 수정한 뒤에는 시각 검토와 사용성 검토의 결과를 각각 기록한다. 확인하지 못한 항목은 미검증으로 남긴다.

| 순서 | 사용할 스킬 | 작업과 확인 기준 |
| --- | --- | --- |
| 1. 사용자 동선 설계 | `ui-ux-pro-max`, `information-architecture`, `interface-design` | 사용자의 과업을 한 문장으로 적는다. Pro Max에서 이번 문제에 맞는 UX 지침을 조회하고 화면에 적용할 기준을 고른다. 새 배치나 메뉴 결정은 그리기 전에 제시하고 결정할 사항을 하나씩 묻는다. |
| 2. Figma 시안 제작 | `figma-designer`, `figma-use`, `figma-generate-design` | 승인된 토큰, 텍스트 스타일, 컴포넌트로 화면을 조립한다. 공통 부품을 새로 만들거나 바꿀 때는 `figma-generate-library`를 적용한다. 기본 화면과 해당 작업에 필요한 선택, 적용, 빈 결과 상태를 연결한다. |
| 3. 시각 디자인 검토 | `impeccable`의 `critique` 시각 검토 기준, `visual-emphasis-and-hierarchy` | 대상 기기 크기의 Figma 캡처에서 무엇이 먼저 읽히는지 확인한다. 금액 정렬, 실제 성과와 목표의 구분, 선택 행의 매수와 매도 표시를 해당 화면에서 검토한다. 찾은 문제에 프레임과 위치를 붙인다. |
| 4. UX와 접근성 검토 | `nielsen-usability-heuristics`, `accessibility-review` | 1단계에서 정한 동선을 프로토타입에서 따라가며 기대 결과와 실제 결과를 대조한다. 적용, 취소, 상세 복귀와 포커스 표시를 확인한다. 막히거나 데이터를 잘못 읽게 하는 문제는 Figma에서 고친 뒤 같은 조건으로 다시 확인한다. |
| 5. 화면 승인과 인계 | `figma-spec` | 수정한 프레임 링크와 검토 결과를 제시한다. 승인된 버전에 화면 상태, 입력 규칙, 계산 기준, 복귀 동작을 명시한다. Figma에서 흉내 낸 입력과 웹에서 구현할 실제 동작을 구분한다. |
| 6. 웹 구현과 대조 | `figma-design-to-code`, `design-code-parity`, `playwright` | 웹 구현을 진행할 때 승인 프레임을 기준으로 작업한다. 같은 데이터와 화면 너비로 브라우저와 Figma를 비교하고 4단계의 동선을 다시 실행한다. 한글 입력, 키보드 조작, 포커스 복귀는 실제 브라우저에서 확인한다. |

**하위 화면 이동 검수.** 화면을 설계할 때 진입 위치와 작업 후 돌아갈 화면을 함께 적는다. 예를 들어 전략 목록에서 퀀트 연구를 열고, 매도 회차를 재생한 뒤, 비교 결과에서 같은 매도 회차로 돌아간다. 데스크톱과 모바일에서 본문 링크만으로 이 경로를 왕복한다. 상세 주소를 새 탭에 직접 열었을 때도 복귀 링크의 이름과 도착 화면이 일치하는지 확인한다.

### 작업별 UX/UI 스킬과 검수 기준

작업을 시작할 때 재현 경로와 사용자가 기대하는 결과를 적고, 아래 표에서 그 동작을 다루는 스킬을 고른다. 배치와 조작을 함께 바꾸면 `dembrandt`로 검토 범위를 정하고 아래에서 해당 전문 스킬을 고른다. 선택한 스킬의 지침을 읽고, 어떤 화면 결정을 내렸는지 기록한다.

| 작업 | 적용할 스킬 | StockPilot에서 확인할 것 |
| --- | --- | --- |
| 같은 행의 카드와 다음 섹션 | `repeated-component-alignment`, `playwright` | 카드 행은 그리드가 가장 긴 카드에 맞춰 늘어나게 한다. 같은 행의 위끝과 아래끝을 맞추고 다음 섹션까지 24px을 둔다. 1열에서는 좌우 경계를 맞추고 카드 높이는 내용에 맡긴다. 매매일지에서 전체 체결, 계좌 필터, 빈 날짜, 날짜 선택기를 펼친 상태의 실제 경계를 측정한다. |
| 전략 영역 구분 | `information-architecture`, `ui-context-and-scope` | 전략 버전과 백테스트 결과는 전략 연구에, 계좌와 종목 배정 및 실제 회차 판단은 자동매매 운용에 둔다. 연구 결과에서 배정으로 이동할 때 계좌와 한도를 검토한 뒤 배정을 확정한다. 직접 연 상세 화면에서도 영역 표시와 본문 복귀 경로를 확인한다. |
| 일지 입력과 복구 | `notifications-and-recovery`, `form-design` | 체결이 있는 날에는 종목 메모를, 체결이 없는 날에는 총평과 다음 거래일 계획을 입력한다. 달력 복귀, 상단 메뉴 이동, 뒤로 가기, 새로고침 뒤에 같은 날짜의 입력을 확인한다. 임시 저장과 최종 저장의 달력 표시, 저장 실패 후 재시도도 확인한다. |
| 메뉴와 복귀 경로 | `information-architecture`, `ui-context-and-scope` | 메뉴 이름, 도착 화면 제목, 본문의 작업이 일치하는지 확인한다. 전략 목록에서는 전략별 버전을 비교할 수 있어야 한다. 퀀트 연구를 직접 열거나 새로고침한 뒤 본문의 복귀 링크로 목록을 연다. |
| 조회 조건의 적용 시점 | `form-design`, `nielsen-usability-heuristics` | 검색어 입력, 필터 변경, 조회, 취소 순서로 조작한다. 단계마다 필드값과 적용된 계좌, 출처, 체결 건수를 대조한다. 모바일에서도 미적용 상태를 읽을 수 있어야 한다. Enter 조회와 한글 조합 중 Enter를 따로 확인한다. |
| 검색바와 필터 배치 | `gestalt-ui-organisation`, `data-display-and-selection` | 주문 이력에서 검색, 계좌, 기간, 주문 출처가 같은 조회 작업으로 읽히는지 확인한다. 1440px 캡처에서 입력칸의 정렬을 보고, 검색어만 지웠을 때 출처 필터가 유지되는지 재생한다. |
| 날짜 입력과 선택 목록 | `form-design`, `component-family-consistency` | 라이브러리의 날짜 범위 필드와 셀렉트 원본을 찾는다. 달력에서 시작일과 종료일을 고르고 적용 전후와 취소 후의 값을 비교한다. |
| 열린 달력과 메뉴 | `modal-and-overlay-patterns` | 선택기가 어느 필드에서 열렸는지, 닫은 뒤 어디에서 조작을 이어가는지 확인한다. |
| 태블릿 및 데스크톱 | `responsive-paradigms`, `ui-density` | 기기별로 레이블, 날짜, 금액이 잘리는 위치를 확인한다. 좁은 폭에서 UI-013 검색바를 가로로 이동해 마지막 필터까지 닿는지 본다. |

**데이터 그리드의 행은 한 줄이다.** 표의 한 행이 두 줄이 되지 않게 한다. 데스크톱과 모바일 모두에 적용한다. 한 칸에 보조 문구를 줄바꿈해 넣지 않는다. 값이 길면 말줄임으로 자르고 전체 값은 상세 화면에 둔다. 열이 다 들어가지 않으면 행끼리 비교하는 열만 남기고 나머지 열은 상세 화면으로 옮긴다. [브라우저 테스트](frontend/e2e/workflows.spec.ts)가 표가 있는 화면마다 행 높이를 확인한다.

**숫자를 받는 입력칸은 천 단위 쉼표를 보인다.** 금액, 수량, 일수, 비율처럼 숫자를 넣는 입력칸은 치는 동안 `1,000,000`처럼 보인다. 값은 `frontend/src/live/number.ts`의 `grouped`로 보이고 `ungrouped`로 받아서, 폼이 가진 값과 서버에 보내는 값에는 쉼표가 없다. 계좌번호, 종목 코드, 시각처럼 숫자로 된 식별자에는 넣지 않는다.

**React 회귀 테스트.** 사용자에게서 보고된 문제를 고칠 때는 실패한 동선을 [브라우저 테스트](frontend/e2e/workflows.spec.ts)에 남긴다. `playwright`로 화면의 이름, 표시된 값과 도착 위치를 확인한다. 상태 변수를 직접 읽는 검사는 사용자 동선을 대신할 수 없다. 검수 결과에는 실행한 테스트와 화면 너비를 적는다.

새 환경에서는 `frontend`에서 다음 명령을 실행한다. 이후에는 `npm run test:e2e`로 데스크톱 1440px와 모바일 390px 검수를 반복한다. 프런트엔드 변경을 푸시하거나 풀 리퀘스트를 열면 [GitHub Actions](.github/workflows/frontend.yml)가 빌드와 같은 테스트를 실행한다.

```bash
npm ci
npx playwright install chromium
npm run test:e2e
```

스킬 적용 기록에는 대상 프레임, 스킬 이름, 관찰한 문제, 내린 결정, 확인 결과를 담는다. 예를 들어 “직접 주문 1건”은 조회 동작의 검증 결과다. 검색바의 한 줄 배치는 같은 프레임의 캡처에서 검색칸과 펼친 조건들의 위치를 따로 확인한다.

**검토 기록.** 화면별 보고에는 실제 사용한 스킬, 대상 프레임, 관찰한 문제, 수정 내용, 재검증 결과를 남긴다. 도구로 저장된 연결을 읽었으면 연결 검사로, 프로토타입을 직접 조작했으면 재생 검증으로 기록한다. Figma 캡처에 적용한 시각 검토와 실행 가능한 웹에서 수행한 전체 `impeccable critique`를 구분한다. 자동 접근성 검사나 `grade-generation` 독립 평가도 실제로 수행했을 때만 결과에 포함한다.

**주문 이력 검토 예시.** 11월 27일 예시 데이터에서 검색칸에 삼성전자 코드 `005930`을 입력하고 주문 출처로 직접 주문을 적용하면 1건이 보인다. 자동 주문으로 바꾸면 0건이 보인다. 이 상태에서 검색어만 지우면 자동 주문 3건이 다시 보여야 한다. 직접 주문을 선택해 둔 상태에서 출처 변경을 취소하면 적용했던 직접 주문 조건이 유지돼야 한다.

## 서버와 실제 데이터 화면

`backend`는 FastAPI 서버다. 실행과 설정은 [백엔드 README](backend/README.md)를 따른다. 서버 코드를 바꾸면 `backend`에서 `./run.sh pytest -q`를 실행한다. 테스트는 테스트 전용 데이터베이스와 가짜 증권사 응답을 쓰고 실제 증권사에 접속하지 않는다.

웹은 두 가지로 뜬다. `VITE_DEMO=1`이면 서버 없이 예시 데이터 화면이 뜨고, [브라우저 테스트](frontend/e2e/workflows.spec.ts)가 이 화면을 검사한다. 이 값이 없으면 `main.tsx`의 `liveScreens`에 있는 화면이 서버의 실제 데이터를 쓴다. 이 화면들의 코드는 `frontend/src/live`에 있고 [실제 화면 테스트](frontend/e2e/live.spec.ts)가 `/api` 응답을 흉내 내 검사한다. 예시 화면을 실제 데이터로 바꿀 때는 화면을 `live`로 옮기고 `main.tsx`의 `liveScreens`에 더한다.

### API를 더하거나 바꿀 때

서버의 모든 경로는 OpenAPI 문서에 나오고, Swagger 화면(`/api/docs`)에서 검수한다. 경로를 더하거나 바꾸는 작업은 아래를 함께 한다. 빠지면 `tests/test_apidoc.py`가 실패한다.

| 할 일 | 위치 | 기준 |
| --- | --- | --- |
| 경로의 글을 쓴다 | `backend/app/apidoc.py`의 `R` | 하는 일, 응답, 주의할 점을 적는다. 첫 문장이 Swagger의 요약이 된다. |
| 묶음을 정한다 | 같은 파일의 `GROUPS` | 새 주소가 기존 묶음에 들지 않으면 묶음에 주소를 더한다. |
| 요청을 모델로 받는다 | 라우터의 Pydantic 모델 | 항목의 형식과 제한을 `Field`로 적는다. Swagger의 입력 예시가 여기서 나온다. |
| 응답을 모델로 선언한다 | 라우터의 `response_model` | 새 경로는 응답 모델을 선언한다. `apidoc.UNTYPED`에는 경로를 더하지 않는다. 이 목록은 응답을 글로만 적은 기존 경로이고 줄어들기만 한다. |
| 오류를 `ApiError`로 낸다 | 경로 함수나 같은 파일의 도우미 | 문서가 소스에서 오류 코드를 읽는다. 다른 파일의 함수가 내는 오류는 `apidoc.HELPERS`에 더한다. |
| Swagger에서 불러 본다 | `/api/docs` | 요청 예시와 응답, 오류가 실제와 같은지 확인하고 결과를 보고에 적는다. |
| 글 문서를 다시 만든다 | [API 정의서](<API 정의서.md>) | 문서 끝의 명령으로 만든다. |

개발 서버의 웹은 nginx가 HTTPS로 제공하는 빌드 결과다. `frontend`나 `deploy`를 바꾼 뒤에는 `bash scripts/deploy-web.sh`를 실행해야 서버의 화면에 반영된다. Vite 개발 서버를 외부 주소로 띄우지 않는다.

증권사 키, 토큰, 비밀번호는 응답, 로그, 테스트 출력, 문서에 넣지 않는다. 설정 파일 `/srv/stockpilot-infra/api.env`는 git에 올리지 않는다.

## 새 환경에서 설계 스킬 복원

세 AI가 쓰는 스킬은 한 번의 설치로 복원한다. 저장소 루트에서 `bash scripts/install-claude-skills.sh`를 실행하면 `.claude/skills`에 설치하고 `.agents/skills` 링크를 만든다. Claude Code는 `.claude/skills`를, Codex와 Antigravity는 `.agents/skills`를 읽는다. 2026-12-17에 Codex가 이 링크로 스킬을 읽는 것을 확인했다.

아래의 Codex 전용 설치는 이 저장소 밖에서 Codex를 쓸 때만 필요하다. Python 3, GitHub 접속, Codex 기본 스킬인 `skill-installer`가 필요하다. 설치기는 각 스킬의 지침과 함께 예제, 참조 파일, 스크립트도 복원한다.

```bash
bash scripts/install-design-skills.sh
```

기본 설치 위치는 `$CODEX_HOME/skills`이며, `CODEX_HOME`을 설정하지 않았으면 `~/.codex/skills`를 쓴다. 같은 이름의 스킬이 이미 있으면 기존 설치본을 사용한다. 버전을 비교하려면 스크립트의 첫 번째 인수로 빈 디렉터리를 지정해 고정 버전을 따로 설치한다. 설치 후 새 Codex 세션에서 아래 스킬 이름을 사용할 수 있다. GitHub 저장소, 커밋, 스킬 경로는 [복원 스크립트](scripts/install-design-skills.sh)에 있다.

### Claude Code에서 설치

Claude Code는 `.claude/skills`의 스킬을 읽는다. 저장소 루트에서 아래 명령을 실행한다. `curl`과 `tar`, GitHub 접속이 필요하다. Codex의 `skill-installer`는 쓰지 않는다.

```bash
bash scripts/install-claude-skills.sh
```

기본 설치 위치는 이 저장소의 `.claude/skills`이고 git에는 올리지 않는다. 모든 프로젝트에서 쓰려면 첫 번째 인수로 `~/.claude/skills`를 지정한다. 같은 이름의 스킬이 이미 있으면 기존 설치본을 유지한다. 설치한 스킬은 새 Claude 세션부터 스킬 목록에 나온다. 저장소와 커밋은 [Claude 설치 스크립트](scripts/install-claude-skills.sh)에 있다.

Claude에서는 아래 네 가지가 Codex와 다르다.

| 항목 | Claude에서 쓰는 방법 |
| --- | --- |
| `technical-writing`, `unslop`, `architect`, `how`, `arena` | Claude의 `pstack` 플러그인이 제공한다. 스크립트는 이 다섯 개를 설치하지 않는다. 플러그인이 없으면 `cursor/plugins` 마켓플레이스에서 `pstack`을 설치한다. |
| `playwright` | Microsoft가 관리하는 `playwright-cli` 스킬을 쓴다. 이 문서의 표에 적힌 `playwright`는 Claude에서 `playwright-cli`를 뜻한다. 회귀 테스트는 그대로 `npm run test:e2e`로 실행한다. |
| `figma-use`, `figma-generate-design`, `figma-generate-library`, `figma-spec`, `figma-design-to-code`, `figma-designer` | 지침만 설치된다. 실행하려면 세션에 Figma MCP 서버(`https://mcp.figma.com/mcp`)를 연결한다. Figma 공식 플러그인을 설치하면 같은 스킬이 함께 들어오므로 `.claude/skills`의 사본을 지운다. |
| `accessibility-review`, `design-code-parity`, `grade-generation` | Figma를 읽는 단계는 `figma-console-mcp` 서버의 도구를 요구한다. 서버가 없으면 코드를 읽는 단계만 수행하고 Figma 대조는 미검증으로 남긴다. 접근성 기준만 검토할 때는 `wcag-accessibility`를 쓴다. |

### 스킬 출처

2026-11-28에 GitHub에서 원본 저장소와 대안을 조사했다. 별 수와 최근 갱신일은 조사 시점의 값이다.

| 스킬 | 저장소 | 판단 |
| --- | --- | --- |
| `information-architecture`, `ui-context-and-scope`, `form-design`, `nielsen-usability-heuristics`, `dembrandt` 등 45개 | `dembrandt/dembrandt-skills` | 원본이다. 11월 27일에 갱신됐다. 다른 저장소의 같은 이름 스킬은 이 저장소의 사본이다. |
| `ui-ux-pro-max` | `nextlevelbuilder/ui-ux-pro-max-skill` | 원본이다. |
| `impeccable` | `pbakaus/impeccable` | 원본이다. Codex 설치본은 4.8.0이고 Claude에는 4.11.1을 설치한다. |
| `interface-design` | `Dammyjay93/interface-design` | 출처를 바꿨다. Codex용 `BenjaminWaye/codex-interface-design`은 이 저장소를 옮긴 것이고 3월 이후 갱신이 없다. |
| `playwright-cli` | `microsoft/playwright-cli` | 출처를 바꿨다. Codex용 `openai/skills`의 `playwright`는 같은 CLI를 감싼 스킬이다. |
| Figma 스킬 5개 | `figma/mcp-server-guide` | Figma 공식 저장소다. |
| `figma-designer` | `elayadesign/ai-design-skills` | 원본이다. |
| `accessibility-review`, `design-code-parity`, `grade-generation` | `southleft/figma-console-mcp` | 원본이다. |
| `api-design-principles`, `postgresql-table-design`, `incident-runbook-templates` | `wshobson/agents` | 원본이다. Codex와 같은 커밋을 쓴다. |
| `using-git-worktrees`, `writing-plans`, `subagent-driven-development`, `finishing-a-development-branch`, `verification-before-completion` | `obra/superpowers` | 원본이다. Codex와 같은 커밋을 쓴다. 2026-12-17에 앞의 세 개를 더했다. 쓰는 방법은 [멀티 AI 개발 협업 가이드](<멀티 AI 개발 협업 가이드.md>)에 있다. |
| `wicked-garden-product-acceptance-criteria`, `wireframe`, `web-design-guidelines`, `design-system-starter` | 각각 `mikeparcewski/wicked-garden`, `paperclipai/paperclip`, `vercel-labs/agent-skills`, `softaworks/agent-toolkit` | 원본이다. Codex와 같은 커밋을 쓴다. `design-system-starter`의 저장소는 3월 이후 갱신이 없다. |

## 작업별 스킬과 산출물

| 이어갈 작업 | 사용할 스킬 | 프로젝트에 적용한 방식 |
| --- | --- | --- |
| 설계 문서 작성과 수정 | `technical-writing`, `unslop` | 기존 용어와 ID를 유지해 초안을 쓰고, 마지막에 모호한 문장과 중복 표현을 다듬는다. |
| 아키텍처 | `architect`, `how`, `arena` | `how`로 기존 주문과 원장의 흐름을 추적하고, `arena`로 회차 중심안과 주문과 원장 중심안을 비교했다. 지금 서버의 구조와 책임은 [아키텍처](<아키텍처.md>)에서 이어간다. |
| 기능과 인수 기준 | `wicked-garden-product-acceptance-criteria` | 문서에서 줄여 쓴 `acceptance-criteria`의 설치 이름이다. 기능 ID마다 시작 조건, 동작, 기대 결과를 쓰고, 중복 체결 같은 예외를 인수 사례와 연결한다. |
| API 계약 | `api-design-principles` | 화면 API는 코드에서 만드는 [API 정의서](<API 정의서.md>)에 경로마다 요청, 응답, 오류를 적는다. 서버 안의 연동과 증권사 호출은 [아키텍처](<아키텍처.md#내부와-외부-연동>)에 적는다. |
| 데이터 모델 | `postgresql-table-design` | `backend/app/models.py`와 마이그레이션에서 주문과 개별 체결의 관계, 중복 방지 키, 계좌와 기간을 기준으로 조회할 때 쓰는 인덱스를 검토한다. 결과는 [데이터 설계서](<데이터 설계서.md>)를 다시 만들어 확인한다. |
| 장애 대응 | `incident-runbook-templates` | [운영 및 장애 복구 문서](<운영%C2%B7장애 복구서.md>)에 접수 응답 유실 시 감지, 증권사 대조, 복구 확인 순서를 적는다. |
| 개별 UI 컴포넌트 규격 | `design-system-starter` | [UI 디자인 가이드](<UI 디자인 가이드.md>)에서 기본 척도와 각 부품의 용도, 크기, 상태를 먼저 검토한다. |
| 화면 구성과 시안 | `interface-design`, `wireframe` | `interface-design`으로 정보의 우선순위와 상태 표시를 검토한다. `wireframe`으로 768×1024 태블릿 SVG를 그리고 [화면 정의서](<화면 정의서.md>)의 메뉴 경로, API, 기능표와 맞춘다. |
| 거래 표 가독성 검토 | [web-design-guidelines](https://github.com/vercel-labs/agent-skills/blob/ba46938889d4e58635362fb8f618e1178ac3ec46/skills/web-design-guidelines/SKILL.md) | 실행 이력에서 금액을 한 열에 오른쪽 정렬한다. 매수와 매도를 색과 글자로 구분하고 키보드로 행 상세를 열어 확인한다. |
| 브라우저 검수와 이미지 공유 | `playwright` | 문서 뷰어에서 화면 목차, IF 링크, SVG 표시를 확인한다. 그림을 보여줄 때는 해당 SVG를 태블릿 크기로 열어 PNG로 캡처한다. 실행 환경에는 Node.js의 `npx`와 Chromium이 필요하다. |

`pstack-`으로 시작하는 다섯 설치 폴더는 스킬 이름에서 접두사를 뺀다. 예를 들어 `pstack-technical-writing/SKILL.md`에 선언된 이름은 `technical-writing`이다. 프로젝트가 매매와 복기에 사용할 AI 기능은 [AI 스킬 목록](<AI 스킬 목록.md>)에 정리돼 있다.
