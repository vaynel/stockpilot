# API 정의서

웹 화면이 StockPilot 서버에 묻는 API다. 경로마다 요청과 응답, 오류를 적는다. 경로를 찾아볼 때 쓰는 문서다.

| 항목 | 값 |
| --- | --- |
| 문서 버전 | 2.4 |
| 작성일 | 2026-12-30 |
| 기준 커밋 | `a4f4396` |
| API 버전 | 버전 표시 없음 (`/api`) |
| 경로의 수 | 123개 |
| 서버 | FastAPI |

이 문서는 실행 중인 코드의 경로 목록에서 만든다. 같은 내용을 서버의 Swagger 화면(`/api/docs`, 로그인 필요)에서 보고 바로 불러 볼 수 있다. 경로를 더하거나 바꾸면 이 문서를 다시 만든다. 이 문서는 지금 실제로 있는 것만 적는다. 증권사에 보내는 호출과 서버 안의 연동은 [아키텍처의 내부와 외부 연동](<아키텍처.md#내부와-외부-연동>)에 있다. 설계 때 정했지만 만들지 않은 화면 API는 [TODO](<TODO.md#만들지-않은-화면-api>)에 있다.

## 공통 규칙

### 주소와 형식

- 모든 경로는 `/api`로 시작한다. 웹과 같은 주소에서 nginx가 서버로 넘긴다.
- 요청과 응답의 본문은 JSON이다.
- 금액과 가격, 수익률, 개수는 JSON 숫자로 온다 (`4428000`). 원 단위의 정수는 정수로, 소수가 있는 값은 실수로 온다.
- 날짜는 `YYYY-MM-DD`, 시각은 시간대가 붙은 ISO 8601이다. 장중 시각은 `HH:MM`이다.
- 번호(`account_id`, `run_id` 등)는 문자열로 온다.
- 주문의 `status`는 `sent`, `acceptance_pending`, `accepted`, `rejected`, `partially_filled`, `filled`, `cancel_pending`, `cancelled`, `expired`(장 마감까지 체결되지 않음), `send_failed`(증권사에 닿지 못함) 가운데 하나다.
- 증권사 키와 외부 서비스 키는 저장한 뒤 원문으로 돌려주지 않는다. 마지막 네 글자만 남긴 값(`masked_key`, `key_hint`)이 온다.
- API에 버전 표시가 없다. 화면과 서버를 함께 배포하므로 호환을 깨는 변경도 같은 배포에 넣는다.

### 로그인

- 로그인하면 서버가 `stockpilot_session` 쿠키를 준다. `HttpOnly`이고 `SameSite=Lax`다. HTTPS에서는 `Secure`가 붙는다.
- 쿠키는 12시간 동안 유효하다.
- `GET /api/setup`, `POST /api/users`, `POST /api/sessions`, `GET /api/health`만 로그인 없이 부를 수 있다. 나머지는 쿠키가 없거나 만료되면 `401`이다.
- 틀린 로그인이 같은 이름과 주소에서 5번 이어지면 5분 동안 막는다 (`429 too_many_attempts`).

### 쓰기 요청의 보호

- 조회 전용 계정은 `GET`과 로그인, 로그아웃만 할 수 있다. 다른 요청은 `403 read_only`다. 이 확인은 모든 경로에 한 번에 걸려 있어, 새 쓰기 경로도 따로 막지 않아도 막힌다.
- 브라우저가 보낸 `Origin`이 서버의 주소와 다르면 쓰기 요청을 거절한다 (`403 cross_site_request`).
- 다른 사용자의 자료는 없는 것처럼 답한다. 남의 계좌를 물으면 `403`이 아니라 `404`다.

### 오류의 모양

오류는 모두 같은 모양이다.

```json
{"code": "version_not_passed", "field": "version_id", "retryable": false, "detail": "선택 사항"}
```

| 항목 | 뜻 |
| --- | --- |
| `code` | 오류의 이름. 화면이 이 값으로 문구를 고른다. |
| `field` | 문제가 된 입력의 이름. 없으면 `null`이다. |
| `retryable` | 같은 요청을 다시 보내 볼 만한지 |
| `detail` | 덧붙이는 글. 증권사의 메시지나 겹친 값이 온다. 없을 수 있다. |

| 상태 | 쓰는 때 |
| --- | --- |
| `401` | 로그인하지 않았거나 세션이 만료됨 (`authentication_failed`, `session_expired`) |
| `403` | 로그인은 했지만 할 수 없음 (`read_only`, `cross_site_request`, `signup_closed`) |
| `404` | 대상이 없거나 내 것이 아님 (`..._not_found`) |
| `409` | 지금 상태와 맞지 않음. 이미 있음, 쓰이는 중, 실행 중 |
| `422` | 입력이 틀림. 형식이 틀리면 `invalid_input`이고 `field`에 항목 이름이 온다. |
| `429` | 로그인 시도가 너무 잦음 |
| `502`, `503` | 증권사나 알림 서비스가 답하지 않음 (`broker_unavailable`, `broker_response_invalid`, `notification_failed`) |

증권사를 부르는 경로(계좌 연결, 연결 확인, 잔고 다시 읽기)는 증권사의 오류를 `broker_auth_failed`(`422`), `account_mismatch`(`422`), `broker_unavailable`(`503`), `broker_response_invalid`(`502`)로 돌려준다.

아래 경로별 오류에는 그 경로가 직접 내는 것만 적는다. `401`, `403 read_only`, `403 cross_site_request`, `422 invalid_input`은 모든 경로에 해당하므로 다시 적지 않는다.

## 목록

| 방법 | 경로 | 하는 일 |
| --- | --- | --- |
| GET | [`/api/setup`](#get-apisetup) | 로그인 화면이 가입을 받아도 되는지 묻는다 |
| POST | [`/api/users`](#post-apiusers) | 사용자를 만들고 바로 로그인시킨다 |
| POST | [`/api/sessions`](#post-apisessions) | 로그인한다 |
| GET | [`/api/sessions/current`](#get-apisessionscurrent) | 지금 로그인한 사람이 누구인지 묻는다 |
| DELETE | [`/api/sessions/current`](#delete-apisessionscurrent) | 로그아웃한다 |
| GET | [`/api/accounts/{account_id}/cash-flows`](#get-apiaccountsaccount_idcash-flows) | 계좌의 입출금 기록이다 |
| POST | [`/api/accounts/{account_id}/cash-flows`](#post-apiaccountsaccount_idcash-flows) | 이체를 직접 적는다 |
| DELETE | [`/api/accounts/{account_id}/cash-flows/{flow_id}`](#delete-apiaccountsaccount_idcash-flowsflow_id) | 직접 적은 행을 지운다 |
| GET | [`/api/accounts`](#get-apiaccounts) | 연결한 계좌의 목록이다 |
| POST | [`/api/accounts`](#post-apiaccounts) | 증권사 계좌를 연결한다 |
| GET | [`/api/accounts/{account_id}`](#get-apiaccountsaccount_id) | 계좌 한 개와 가장 최근 잔고다 |
| DELETE | [`/api/accounts/{account_id}`](#delete-apiaccountsaccount_id) | 계좌와 그 기록을 지운다 |
| PUT | [`/api/accounts/{account_id}/credentials/current`](#put-apiaccountsaccount_idcredentialscurrent) | 계좌의 키를 바꾼다 |
| DELETE | [`/api/accounts/{account_id}/credentials/current`](#delete-apiaccountsaccount_idcredentialscurrent) | 연결을 해제한다 |
| POST | [`/api/accounts/{account_id}/connection-checks`](#post-apiaccountsaccount_idconnection-checks) | 저장한 키로 잔고를 한 번 읽어 연결을 확인한다 |
| POST | [`/api/accounts/{account_id}/sync-runs`](#post-apiaccountsaccount_idsync-runs) | 잔고를 다시 읽는다 |
| GET | [`/api/portfolio`](#get-apiportfolio) | 고른 계좌들의 보유 종목을 종목별로 합친다 |
| GET | [`/api/positions/{symbol}/history`](#get-apipositionssymbolhistory) | 선택한 계좌에서 한 종목의 보유와 평가손익, 주가, 매수와 매도 체결, 현재 전략 매도선을 조회한다 |
| GET | [`/api/positions/{symbol}/paper-stop`](#get-apipositionssymbolpaper-stop) | 계좌별 마감 평가가로 손절 신호와 모의 매도 결과를 조회한다 |
| PUT | [`/api/positions/{symbol}/paper-stop/ratio`](#put-apipositionssymbolpaper-stopratio) | 이 계좌와 종목의 손절 모의 매도 비율을 저장한다 |
| GET | [`/api/fills`](#get-apifills) | 기간의 체결이다 |
| GET | [`/api/orders/{order_id}`](#get-apiordersorder_id) | 주문 한 건과 그 체결, 실현손익이다 |
| GET | [`/api/performance`](#get-apiperformance) | 연결한 계좌의 기간 수익률을 날짜별로 조회한다 |
| GET | [`/api/dashboard`](#get-apidashboard) | 대시보드를 한 번에 준다 |
| GET | [`/api/journal/days/{day}`](#get-apijournaldaysday) | 하루의 매매일지와 그날의 체결이다 |
| PUT | [`/api/journal/days/{day}`](#put-apijournaldaysday) | 하루의 매매일지를 쓴다 |
| DELETE | [`/api/journal/days/{day}`](#delete-apijournaldaysday) | 하루의 매매일지를 지운다 |
| GET | [`/api/journal/days/{day}/chart`](#get-apijournaldaysdaychart) | 그날 한 종목의 분봉과 그 위에 놓을 내 체결이다 |
| POST | [`/api/journal/days/{day}/reviews`](#post-apijournaldaysdayreviews) | 하루의 일지에 사후 복기를 더한다 |
| DELETE | [`/api/journal/days/{day}/reviews/{review_id}`](#delete-apijournaldaysdayreviewsreview_id) | 사후 복기 한 개를 지운다 |
| GET | [`/api/journal/days/{day}/questions`](#get-apijournaldaysdayquestions) | 하루에 남겨 둔 복기 질문이다 |
| POST | [`/api/journal/days/{day}/questions`](#post-apijournaldaysdayquestions) | 하루의 체결과 일지에서 복기 질문 서너 개를 만든다 |
| GET | [`/api/reports`](#get-apireports) | 리포트의 목록이다 |
| POST | [`/api/reports`](#post-apireports) | 리포트를 요청한다 |
| GET | [`/api/report-checks`](#get-apireport-checks) | 종목 리포트가 남긴 확인할 조건과 그 판정이다 |
| GET | [`/api/reports/{report_id}`](#get-apireportsreport_id) | 리포트 한 편이다 |
| DELETE | [`/api/reports/{report_id}`](#delete-apireportsreport_id) | 리포트를 지운다 |
| GET | [`/api/stocks`](#get-apistocks) | 이름이나 코드로 종목을 찾는다 |
| GET | [`/api/watch-groups`](#get-apiwatch-groups) | 관심 그룹과 그 종목이다 |
| POST | [`/api/watch-groups`](#post-apiwatch-groups) | 관심 그룹을 만든다 |
| DELETE | [`/api/watch-groups/{group_id}`](#delete-apiwatch-groupsgroup_id) | 관심 그룹을 지운다 |
| POST | [`/api/watch-groups/{group_id}/items`](#post-apiwatch-groupsgroup_iditems) | 그룹에 종목을 넣는다 |
| DELETE | [`/api/watch-groups/{group_id}/items/{symbol}`](#delete-apiwatch-groupsgroup_iditemssymbol) | 그룹에서 종목을 뺀다 |
| GET | [`/api/stocks/{symbol}/daily-prices`](#get-apistockssymboldaily-prices) | 종목의 기간별 일봉을 조회한다 |
| GET | [`/api/stocks/{symbol}/summary`](#get-apistockssymbolsummary) | 저장된 자료로 종목 상세의 요약 지표와 차트 시계열을 조회한다 |
| GET | [`/api/stocks/{symbol}/intraday-investors`](#get-apistockssymbolintraday-investors) | 종목의 하루 동안 외국인과 기관의 누적 순매수를 조회한다 |
| GET | [`/api/disclosures`](#get-apidisclosures) | 보유 종목과 관심 종목의 공시다 |
| GET | [`/api/factors`](#get-apifactors) | 팩터 목록과 팩터마다의 가장 최근 측정이다 |
| POST | [`/api/factors`](#post-apifactors) | 내 팩터를 등록한다 |
| DELETE | [`/api/factors/{key}`](#delete-apifactorskey) | 내가 등록한 팩터를 지운다 |
| GET | [`/api/factors/{key}`](#get-apifactorskey) | 팩터 한 개다 |
| GET | [`/api/myfin-rules`](#get-apimyfin-rules) | 참고용으로 옮긴 예전 룰이다 |
| GET | [`/api/strategies`](#get-apistrategies) | 전략과 그 버전, 전략마다의 백테스트 수익률과 실제 수익률이다 |
| POST | [`/api/strategies`](#post-apistrategies) | 팩터 조건을 묶어 내 전략을 만든다 |
| GET | [`/api/strategies/builder`](#get-apistrategiesbuilder) | 전략을 조립할 때 고를 수 있는 팩터와 기본 숫자다 |
| DELETE | [`/api/strategies/{strategy_id}`](#delete-apistrategiesstrategy_id) | 내가 만든 전략을 지운다 |
| PUT | [`/api/strategies/{strategy_id}/archive`](#put-apistrategiesstrategy_idarchive) | 전략을 보관함에 넣고 분류와 근거를 남긴다 |
| DELETE | [`/api/strategies/{strategy_id}/archive`](#delete-apistrategiesstrategy_idarchive) | 전략을 보관함에서 꺼낸다 |
| POST | [`/api/strategies/{strategy_id}/versions`](#post-apistrategiesstrategy_idversions) | 숫자를 바꾼 새 버전을 만든다 |
| POST | [`/api/backtests`](#post-apibacktests) | 백테스트를 요청한다 |
| GET | [`/api/backtests`](#get-apibacktests) | 백테스트 실행의 목록이다 |
| GET | [`/api/backtests/{run_id}`](#get-apibacktestsrun_id) | 백테스트 실행 한 건과 그 거래다 |
| GET | [`/api/combination-trials`](#get-apicombination-trials) | 내 규칙 조합 시험의 목록이다 |
| POST | [`/api/combination-trials`](#post-apicombination-trials) | 규칙 조합 시험을 요청한다 |
| GET | [`/api/combination-trials/{trial_id}`](#get-apicombination-trialstrial_id) | 규칙 조합 시험 한 건과 조합마다의 결과다 |
| POST | [`/api/combination-trials/{trial_id}/strategies`](#post-apicombination-trialstrial_idstrategies) | 사유가 없는 조합을 내 전략으로 등록한다 |
| GET | [`/api/research-candidates`](#get-apiresearch-candidates) | 내 연구 후보의 목록이다 |
| POST | [`/api/research-candidates`](#post-apiresearch-candidates) | 연구 후보를 만든다 |
| GET | [`/api/research-candidates/{candidate_id}`](#get-apiresearch-candidatescandidate_id) | 연구 후보 한 건과 그 검증표다 |
| PUT | [`/api/research-candidates/{candidate_id}`](#put-apiresearch-candidatescandidate_id) | 연구 후보에 적은 내용을 고치거나, 채택이나 기각을 기록한다 |
| DELETE | [`/api/research-candidates/{candidate_id}`](#delete-apiresearch-candidatescandidate_id) | 연구 후보와 그 검증표를 지운다 |
| POST | [`/api/research-candidates/{candidate_id}/validations`](#post-apiresearch-candidatescandidate_idvalidations) | 검증표에 줄을 더한다 |
| DELETE | [`/api/research-candidates/{candidate_id}/validations/{validation_id}`](#delete-apiresearch-candidatescandidate_idvalidationsvalidation_id) | 검증표의 줄을 지운다 |
| GET | [`/api/trading/plans`](#get-apitradingplans) | 매매 계획의 기록이다 |
| GET | [`/api/trading/skipped-candidates`](#get-apitradingskipped-candidates) | 후보였지만 매매 계획이 되지 않은 종목과 그 사유다 |
| GET | [`/api/trading/plans/{plan_id}`](#get-apitradingplansplan_id) | 계획 한 건의 판단 기록이다 |
| GET | [`/api/trading/execution-prices`](#get-apitradingexecution-prices) | 자동 주문의 체결가를 판단할 때 본 가격과 견준다 |
| POST | [`/api/trading/plans/{plan_id}/replays`](#post-apitradingplansplan_idreplays) | 계획의 날을 저장된 분봉으로 다시 돌려 실제와 견준다 |
| GET | [`/api/trading/plans/{plan_id}/explanations`](#get-apitradingplansplan_idexplanations) | 계획 한 건에 남겨 둔 설명이다 |
| POST | [`/api/trading/plans/{plan_id}/explanations`](#post-apitradingplansplan_idexplanations) | 계획 한 건을 몇 문장으로 설명한다 |
| GET | [`/api/trading/days/{day}/explanations`](#get-apitradingdaysdayexplanations) | 하루의 계획과 건너뛴 후보에 남겨 둔 설명이다 |
| POST | [`/api/trading/days/{day}/explanations`](#post-apitradingdaysdayexplanations) | 하루의 자동매매를 몇 문장으로 설명한다 |
| GET | [`/api/trading`](#get-apitrading) | 자동매매의 상태다 |
| GET | [`/api/trading/reconciliation`](#get-apitradingreconciliation) | 열려 있는 매매 계획이 보유한다고 적은 수량을 증권사 잔고와 견준다 |
| PUT | [`/api/trading/control`](#put-apitradingcontrol) | 모든 자동 주문을 멈추거나, 멈춤을 푼다 |
| PUT | [`/api/accounts/{account_id}/trading`](#put-apiaccountsaccount_idtrading) | 계좌의 자동매수 스위치와 매수 한도를 정한다 |
| PUT | [`/api/accounts/{account_id}/trading/auto-sell`](#put-apiaccountsaccount_idtradingauto-sell) | 계좌의 자동매도를 켜거나 끈다 |
| POST | [`/api/accounts/{account_id}/trading/stops/{stop_id}/resolution`](#post-apiaccountsaccount_idtradingstopsstop_idresolution) | 사용자가 자동 중지를 확인하고 계좌가 다시 매매하게 한다 |
| GET | [`/api/assignments`](#get-apiassignments) | 전략 배정의 목록이다 |
| POST | [`/api/assignments`](#post-apiassignments) | 전략 버전을 계좌에 배정한다 |
| PUT | [`/api/assignments/{assignment_id}`](#put-apiassignmentsassignment_id) | 배정의 예산, 동시 보유 수, 대상, 스위치를 바꾼다 |
| DELETE | [`/api/assignments/{assignment_id}`](#delete-apiassignmentsassignment_id) | 배정을 지운다 |
| GET | [`/api/trading/guards`](#get-apitradingguards) | 보유 종목에 켜 둔 계단식 수익 보전 목록이다 |
| PUT | [`/api/trading/guards/{account_id}/{symbol}`](#put-apitradingguardsaccount_idsymbol) | 보유 종목에 계단식 수익 보전을 켜거나 단계와 매도 비중을 바꾼다 |
| DELETE | [`/api/trading/guards/{account_id}/{symbol}`](#delete-apitradingguardsaccount_idsymbol) | 보유 종목의 계단식 수익 보전을 끈다 |
| GET | [`/api/trading/close-stops/{account_id}/{symbol}`](#get-apitradingclose-stopsaccount_idsymbol) | 보유 종목의 마감 손절 실주문 설정을 조회한다 |
| PUT | [`/api/trading/close-stops/{account_id}/{symbol}`](#put-apitradingclose-stopsaccount_idsymbol) | 보유 종목의 마감 손절 실주문을 켜거나 끈다 |
| GET | [`/api/daytrade`](#get-apidaytrade) | 실시간 WebSocket 단타 엔진의 마스터 스위치, 연결 상태, 활성 단타 배정 목록, 전략 공통 기준선 감시 현황과 당일 이벤트를 조회한다 |
| PUT | [`/api/daytrade/config`](#put-apidaytradeconfig) | 실시간 WebSocket 단타 엔진의 실행 스위치, 모드(`shadow` 또는 `live`), 계좌, 전략 버전, 관심 그룹, 예산과 최대 슬롯 수를 저장한다 |
| GET | [`/api/daytrade/events`](#get-apidaytradeevents) | 지정한 거래일의 단타 돌파 신호, 섀도우 또는 실전 체결, 실측 슬리피지(bp)와 지연 시간(ms) 기록을 최신순으로 조회한다 |
| GET | [`/api/audit`](#get-apiaudit) | 감사 로그 관리자만 자신의 기록을 조회한다 |
| GET | [`/api/audit/{audit_id}`](#get-apiauditaudit_id) | 감사 로그 관리자가 기록 한 건을 조회한다 |
| GET | [`/api/notifications`](#get-apinotifications) | 알림 채널과 최근 알림을 조회한다 |
| POST | [`/api/notifications/channels`](#post-apinotificationschannels) | 알림 채널을 더한다 |
| PUT | [`/api/notifications/channels/{channel_id}`](#put-apinotificationschannelschannel_id) | 채널의 알림 종류와 스위치, 주소를 바꾼다 |
| DELETE | [`/api/notifications/channels/{channel_id}`](#delete-apinotificationschannelschannel_id) | 채널을 지운다 |
| POST | [`/api/notifications/channels/{channel_id}/test`](#post-apinotificationschannelschannel_idtest) | 지금 시험 글을 한 번 보낸다 |
| POST | [`/api/notifications/{notification_id}/deliveries`](#post-apinotificationsnotification_iddeliveries) | 전송에 실패한 알림 한 건을 지금 다시 보낸다 |
| POST | [`/api/notifications/daily-briefing`](#post-apinotificationsdaily-briefing) | 오늘 실행 중인 전략과 진행 현황 브리핑을 지금 알림 채널로 보낸다 |
| GET | [`/api/settings/goal`](#get-apisettingsgoal) | 주간 목표 수익률이다 |
| PUT | [`/api/settings/goal`](#put-apisettingsgoal) | 주간 목표 수익률을 정한다 |
| GET | [`/api/settings/entry-filters`](#get-apisettingsentry-filters) | 자동매매가 매매 계획을 만들지 않을 조건이다 |
| PUT | [`/api/settings/entry-filters`](#put-apisettingsentry-filters) | 위험 공시 종목 제외를 켜거나 끈다 |
| GET | [`/api/settings/criteria`](#get-apisettingscriteria) | 백테스트의 통과 기준이다 |
| PUT | [`/api/settings/criteria`](#put-apisettingscriteria) | 백테스트의 통과 기준을 저장한다 |
| DELETE | [`/api/settings/criteria`](#delete-apisettingscriteria) | 통과 기준을 코드의 기본값으로 되돌린다 |
| GET | [`/api/settings/service-keys`](#get-apisettingsservice-keys) | 증권사가 아닌 바깥 서비스와 그 키의 상태, 그리고 고른 AI다 |
| PUT | [`/api/settings/service-keys/{provider}`](#put-apisettingsservice-keysprovider) | 서비스의 키를 저장한다 |
| DELETE | [`/api/settings/service-keys/{provider}`](#delete-apisettingsservice-keysprovider) | 저장한 키를 지운다 |
| POST | [`/api/settings/service-keys/{provider}/checks`](#post-apisettingsservice-keysproviderchecks) | 저장한 키로 서비스에 다시 물어 확인한다 |
| GET | [`/api/settings/service-keys/{provider}/models`](#get-apisettingsservice-keysprovidermodels) | 저장한 키로 쓸 수 있는 모델을 그 서비스에 물어 온다 |
| PUT | [`/api/settings/ai`](#put-apisettingsai) | 리포트와 판단에 쓸 AI 서비스와 모델을 고른다 |
| GET | [`/api/health`](#get-apihealth) | 서버와 데이터베이스의 응답을 확인한다 |

## 접속

### GET /api/setup

로그인 화면이 가입을 받아도 되는지 묻는다. 로그인 없이 부른다.

- **응답** `200` (성공): `signup_open`

### POST /api/users

사용자를 만들고 바로 로그인시킨다. 로그인 없이 부른다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `username` | 본문 | string | 필수 | 최대 길이 64 |
| `password` | 본문 | string | 필수 | 최대 길이 256 |

- **응답** `201` (만듦): `user_id`, `username`, `role`, `viewing`, `can_read_audit`
- **오류**: `403 signup_closed`, `422 invalid_username`, `422 password_too_short`, `409 username_taken`
- 설정의 가입 방식이 `first_user`이면 사용자가 한 명도 없을 때만 된다.

### POST /api/sessions

로그인한다. 세션 쿠키를 준다. 로그인 없이 부른다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `username` | 본문 | string | 필수 | 최대 길이 64 |
| `password` | 본문 | string | 필수 | 최대 길이 256 |

- **응답** `201` (만듦): `user_id`, `username`, `role`, `viewing`, `can_read_audit`
- **오류**: `401 authentication_failed`
- 틀린 시도가 이어지면 잠시 막는다 (`too_many_attempts`).
- 이름이 틀렸는지 비밀번호가 틀렸는지 구분해 주지 않는다.

### GET /api/sessions/current

지금 로그인한 사람이 누구인지 묻는다.

- **응답** `200` (성공): `user_id`, `username`, `role`(`owner` 또는 `viewer`), `viewing`(조회 전용 계정이 보는 사용자의 이름), `can_read_audit`(감사 로그 열람 권한)

### DELETE /api/sessions/current

로그아웃한다. 세션을 끝내고 쿠키를 지운다.

- **응답** `204` (성공, 본문 없음): 본문 없음
- 조회 전용 계정도 부를 수 있다.

## 계좌

### GET /api/accounts/{account_id}/cash-flows

계좌의 입출금 기록이다. 최근 200건이다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `account_id` | 경로 | string | 필수 | |

- **응답** `200` (성공): `collected`(증권사가 내역을 주는지), `cash_flows[]`: `flow_id`, `flow_date`, `direction`, `category`, `amount_krw`, `remark`, `source`
- **오류**: `404 account_not_found`

### POST /api/accounts/{account_id}/cash-flows

이체를 직접 적는다. 증권사가 입출금 내역을 주지 않는 계좌에 쓴다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `account_id` | 경로 | string | 필수 | |
| `flow_date` | 본문 | date | 필수 |  |
| `direction` | 본문 | string | 필수 |  |
| `amount_krw` | 본문 | number, string | 필수 |  |
| `remark` | 본문 | string | 선택 | 최대 길이 100 |

- **응답** `201` (만듦): 만든 행
- **오류**: `422 invalid_direction`, `422 invalid_date`, `404 account_not_found`
- 만든 행의 `category`는 항상 `transfer`이고 `source`는 `manual`이다.
- 감사 로그에 남는다.

### DELETE /api/accounts/{account_id}/cash-flows/{flow_id}

직접 적은 행을 지운다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `account_id` | 경로 | string | 필수 | |
| `flow_id` | 경로 | string | 필수 | |

- **응답** `204` (성공, 본문 없음): 본문 없음
- **오류**: `404 cash_flow_not_found`, `409 cash_flow_from_broker`, `404 account_not_found`
- 증권사에서 읽은 행은 지울 수 없다 (`cash_flow_from_broker`). 다음에 읽으면 다시 생기기 때문이다.

### GET /api/accounts

연결한 계좌의 목록이다.

- **응답** `200` (성공): `accounts[]`: `account_id`, `account_alias`, `broker`, `environment`, `account_number_masked`, `masked_key`, `connection_status`, `verified_at`, `sync_status`, `sync_error`, `last_successful_sync_at`, `auto_enabled`

### POST /api/accounts

증권사 계좌를 연결한다. 키로 조회만 하는 호출을 먼저 해 보고, 실패하면 아무것도 저장하지 않는다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `app_key` | 본문 | string | 필수 | 최소 길이 1, 최대 길이 512 |
| `app_secret` | 본문 | string | 필수 | 최소 길이 1, 최대 길이 512 |
| `broker` | 본문 | string | 필수 |  |
| `environment` | 본문 | string | 선택 | 기본값 `real` |
| `account_alias` | 본문 | string | 필수 | 최소 길이 1, 최대 길이 30 |
| `account_number` | 본문 | string | 선택 | 최대 길이 20 |

- **응답** `201` (만듦): 계좌 상세와 같다
- **오류**: `422 invalid_account_number`, `409 account_already_connected`
- 키와 비밀 값은 응답에 다시 나오지 않는다. 가려진 키만 나온다.
- 증권사가 거절하면 `broker_auth_failed`, 닿지 않으면 `broker_unavailable`이다.

### GET /api/accounts/{account_id}

계좌 한 개와 가장 최근 잔고다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `account_id` | 경로 | string | 필수 | |

- **응답** `200` (성공): 목록의 항목에 `as_of`, `cash_krw`, `equity_krw`, `buying_power_krw`, `positions[]`(`symbol`, `name`, `position_qty`, `sellable_qty`, `avg_price_krw`, `price_krw`, `value_krw`, `valuation_pnl_krw`)를 더한 것
- **오류**: `404 account_not_found`

### DELETE /api/accounts/{account_id}

계좌와 그 기록을 지운다. 연결을 해제한 계좌만 지울 수 있다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `account_id` | 경로 | string | 필수 | |

- **응답** `204` (성공, 본문 없음): 본문 없음
- **오류**: `409 account_still_connected`, `404 account_not_found`

### PUT /api/accounts/{account_id}/credentials/current

계좌의 키를 바꾼다. 새 키가 같은 계좌에 닿아야 하고, 아니면 예전 연결이 그대로 남는다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `account_id` | 경로 | string | 필수 | |
| `app_key` | 본문 | string | 필수 | 최소 길이 1, 최대 길이 512 |
| `app_secret` | 본문 | string | 필수 | 최소 길이 1, 최대 길이 512 |

- **응답** `200` (성공): 계좌 상세와 같다
- **오류**: `409 account_number_unknown`, `404 account_not_found`

### DELETE /api/accounts/{account_id}/credentials/current

연결을 해제한다. 키와 토큰을 지우고 기록은 남긴다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `account_id` | 경로 | string | 필수 | |

- **응답** `200` (성공): 계좌 상세와 같다
- **오류**: `404 account_not_found`

### POST /api/accounts/{account_id}/connection-checks

저장한 키로 잔고를 한 번 읽어 연결을 확인한다. 주문은 내지 않는다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `account_id` | 경로 | string | 필수 | |

- **응답** `200` (성공): 계좌 상세와 같다
- **오류**: `404 account_not_found`, `409 account_disconnected`

### POST /api/accounts/{account_id}/sync-runs

잔고를 다시 읽는다. 요청 안에서 끝나므로 응답이 곧 결과다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `account_id` | 경로 | string | 필수 | |

- **응답** `200` (성공): 계좌 상세와 같다
- **오류**: `404 account_not_found`, `409 account_disconnected`

### GET /api/portfolio

고른 계좌들의 보유 종목을 종목별로 합친다. `account_ids`가 없으면 모든 계좌다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `account_ids` | 쿼리 | array | 선택 | |

- **응답** `200` (성공): `as_of`, `cash_krw`, `equity_krw`, `buying_power_krw`, `positions[]`(`symbol`, `name`, `position_qty`, `sellable_qty`, `cost_krw`, `avg_price_krw`, `price_krw`, `value_krw`, `valuation_pnl_krw`, `lots`, `trading_status`, `is_managed`, `caution`), `accounts[]`
- **오류**: `404 account_not_found`

### GET /api/positions/{symbol}/history

선택한 계좌에서 한 종목의 보유와 평가손익, 주가, 매수와 매도 체결, 현재 전략 매도선을 조회한다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `symbol` | 경로 | string | 필수 | |
| `account_ids` | 쿼리 | array | 선택 | |
| `start` | 쿼리 | string | 선택 | |
| `end` | 쿼리 | string | 선택 | |

- **응답** `200` (성공): `symbol`, `name`, `market`, `trading_status`, `is_managed`, `caution`, `first_date`, `last_date`, `days[]`(`date`, `position_qty`, `value_krw`, `valuation_pnl_krw`, `close_price_krw`), `prices[]`(날짜, 주가와 출처), `buys[]`(계좌, 매수 시각, 수량, 체결가, 금액), `sells[]`(`buys[]`와 같은 항목의 매도), `sell_lines[]`(전략, 계좌, 수량, 현재 기준가), `held`(`since` 첫 매수일, `until` 다 판 날, `first_price` 첫 매수가, `last_price` 마지막 매도가, 보유 기간의 최고 종가 `high`와 최저 종가 `low`, 그 매매의 손익 `profit`), `profit`(이 종목의 모든 매매를 더한 손익. 항목은 `GET /journal/days/{day}/chart`의 `profit`과 같고, 다 판 매매의 수 `trades`가 더 있다)
- **오류**: `404 account_not_found`
- `held`는 지금 보유한 매매이고, 보유하지 않으면 마지막 매매다. 보유 중이면 `until`과 `last_price`가 `null`이다. 체결 기록이 없으면 `held`가 `null`이다. 조회 기간을 바꿔도 `held`는 바뀌지 않는다.
- 가격은 원 단위다. 수집된 일봉을 우선하고 없는 날에는 잔고의 기준가를 쓴다. 과거 종료일을 지정하면 현재 매도선은 반환하지 않는다.

### GET /api/positions/{symbol}/paper-stop

계좌별 마감 평가가로 손절 신호와 모의 매도 결과를 조회한다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `symbol` | 경로 | string | 필수 | |
| `account_ids` | 쿼리 | array | 선택 | |

- **응답** `200` (성공): 모의운용 시작일과 손절률, 계좌별 평단과 평가가, 신호 수량과 모의 체결 기록
- **오류**: `404 account_not_found`
- 신호 후 다음 정규장부터 거래 가능한 분봉의 시가를 사용한다. 실제 매도 체결을 먼저 차감한다.

### PUT /api/positions/{symbol}/paper-stop/ratio

이 계좌와 종목의 손절 모의 매도 비율을 저장한다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `symbol` | 경로 | string | 필수 | |
| `account_id` | 본문 | string | 필수 |  |
| `sell_pct` | 본문 | integer | 필수 | 이상 1.0, 이하 100.0 |

- **응답** `200` (성공): 계좌 ID와 저장한 매도 비율
- **오류**: `422 invalid_input`, `404 account_not_found`
- 1~100 사이의 정수를 받는다. 미설정 시 100%다. 모의 체결 시점의 비율로 계산하며 1주 미만은 버린다. 실제 주문은 전송하지 않는다.

## 주문과 체결 기록

### GET /api/fills

기간의 체결이다. 최근 것부터 나온다. 기간은 한국 날짜로 양 끝을 포함한다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `start` | 쿼리 | date | 필수 | |
| `end` | 쿼리 | date | 필수 | |
| `account_ids` | 쿼리 | array | 선택 | |
| `source` | 쿼리 | string | 선택 | |
| `q` | 쿼리 | string | 선택 | |
| `limit` | 쿼리 | integer | 선택 | |

- **응답** `200` (성공): `total`, `buy_amount_krw`, `sell_amount_krw`, `fills[]`(`fill_id`, `order_id`, `account_id`, `account_alias`, `executed_at`, `symbol`, `name`, `side`, `source`, `qty`, `price_krw`, `amount_krw`, `granularity`, `realized_pnl_krw`, `reason`), `accounts[]`
- **오류**: `422 invalid_period`, `404 account_not_found`
- `reason`은 StockPilot이 그 주문을 낸 이유다. 매수는 신호와 기준선, 매도는 손절, 추적 청산, 수익 보전 단계처럼 판단한 규칙과 가격선이 전략 이름과 함께 온다. 직접 낸 주문은 `null`이다.

### GET /api/orders/{order_id}

주문 한 건과 그 체결, 실현손익이다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `order_id` | 경로 | string | 필수 | |

- **응답** `200` (성공): `order_id`, `account_id`, `account_alias`, `symbol`, `name`, `side`, `source`, `origin`, `channel`, `status`, `ordered_at`, `order_price_krw`, `order_qty`, `filled_qty`, `avg_fill_price_krw`, `open_qty`, `broker_order_no`, `broker_order_date`, `fills[]`, `realized[]`, `realized_pnl_krw`, `realized_by_day`, `reason`, `plan_id`
- **오류**: `404 order_not_found`
- `reason`과 `plan_id`는 StockPilot이 낸 주문의 이유와 그 주문을 낸 매매 계획이다. 직접 낸 주문은 둘 다 `null`이다.

### GET /api/performance

연결한 계좌의 기간 수익률을 날짜별로 조회한다. 모든 계좌에 자산 기록이 있는 날만 포함한다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `start` | 쿼리 | date | 필수 | |
| `end` | 쿼리 | string | 선택 | |

- **응답** `200` (성공): `start`, `end`, `base_date`, `base_equity_krw`, `days[]`(`date`, `equity_krw`, `net_transfer_krw`, `profit_krw`, `return_pct`), `accounts[]`(`account_id`, `account_alias`, `base_equity_krw`, `days[]`)
- **오류**: `400 invalid_period`, `400 period_too_long`
- `accounts[]`는 연결한 계좌마다의 수익률이다. 날짜와 기준일은 전체와 같아서 계좌별 손익을 더하면 전체 손익이다. 기준일이 없으면 비어 있다.
- `end`를 생략하면 한국 시각으로 오늘이다. 오늘까지 시작일과 종료일을 포함해 최대 400일을 조회할 수 있다.
- 시작일 직전 10일 중 모든 계좌에 기록이 있는 마지막 날이 기준일이다. 기준일이 없으면 기준일과 기준 자산, 손익, 수익률은 `null`이다.
- 손익과 수익률에서 기준일 다음 날부터 각 날짜까지의 누적 순입금액(`net_transfer_krw`)을 제외한다.

### GET /api/dashboard

대시보드를 한 번에 준다. 자산은 연결한 계좌에서, 체결과 손익은 사용자의 모든 계좌에서 온다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `month` | 쿼리 | string | 선택 | |

- **응답** `200` (성공): `today`, `has_accounts`, `has_connected`, `as_of`, `equity_krw`, `cash_krw`, `stock_value_krw`, `positions[]`, `today_realized_pnl_krw`, `today_sell_count`, `week`(`start`, `base_equity_krw`, `days[]`, `goal_pct`, `accounts[]`), `month`, `days[]`, `themes[]`, `recommendations`, `first_month`, `recent_fills[]`
- **오류**: `404 account_not_found`
- `week.accounts[]`는 연결한 계좌마다의 같은 기간 수익률이다. `account_id`, `account_alias`, `base_equity_krw`, `days[]`가 오고, 날짜와 기준일은 전체와 같다. 계좌별 손익을 더하면 전체 손익이다.
- `week.days[]`의 `return_pct`는 이체한 돈을 뺀 수익률이다. `net_transfer_krw`와 `profit_krw`가 함께 온다.
- `themes[]`는 그 달의 날마다의 주도 테마다. 09:00~09:29 거래대금이 그 테마의 직전 20거래일 같은 시간대 평균보다 많이 몰린 순으로 3개까지다. 각 테마에 평소 대비 배수(`times`), 평소 값(`usual_krw`), 등락률 중간값(`change_pct`), 평소의 2배 넘게 몰린 종목(`surged[]`)이 온다. 기준은 backend README의 주도 테마에 있다.
- `recommendations`는 조회 월과 독립적인 가장 최근 날의 date, read_at, ready, stocks를 준다. 주도 테마마다 평소의 2배 넘게 몰린 종목 가운데 09:30까지 거래대금이 가장 큰 종목이다. 장중에는 현재가 × 누적 거래량 추정치이고, 마감 뒤에는 1분봉의 합이다.

### GET /api/journal/days/{day}

하루의 매매일지와 그날의 체결이다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `day` | 경로 | date | 필수 | |

- **응답** `200` (성공): `date`, `status`, `updated_at`, `memo`, `next_action`, `stock_notes`, `legacy_notes[]`, `fills[]`, `realized_pnl_krw`, `sell_count`, `reviews[]`(`review_id`, `created_at`, `text`)
- `updated_at`은 일지를 쓴 시각이고, `reviews[]`의 `created_at`은 사후 복기를 쓴 시각이다. 복기는 쓴 순서로 온다.

### PUT /api/journal/days/{day}

하루의 매매일지를 쓴다. 있으면 고쳐 쓴다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `day` | 경로 | date | 필수 | |
| `memo` | 본문 | string | 선택 | 최대 길이 20000 |
| `next_action` | 본문 | string | 선택 | 최대 길이 500 |
| `stock_notes` | 본문 | object | 선택 |  |
| `status` | 본문 | string | 필수 |  |

- **응답** `200` (성공): 읽기와 같다
- **오류**: `422 future_date`, `422 invalid_input`, `422 journal_empty`, `409 journal_reviewed`
- `status`가 `draft`이면 임시 저장, `saved`이면 저장이다.
- 내용이 하나도 없으면 거절한다 (`journal_empty`).
- 사후 복기가 붙은 일지는 고쳐 쓸 수 없다 (`409 journal_reviewed`). 처음 쓴 글을 그대로 둔다.

### DELETE /api/journal/days/{day}

하루의 매매일지를 지운다. 체결 기록은 남는다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `day` | 경로 | date | 필수 | |

- **응답** `204` (성공, 본문 없음): 본문 없음
- 그날의 사후 복기도 함께 지운다.

### GET /api/journal/days/{day}/chart

그날 한 종목의 분봉과 그 위에 놓을 내 체결이다. 매매일지의 차트가 쓴다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `day` | 경로 | date | 필수 | |
| `symbol` | 쿼리 | string | 필수 | |

- **응답** `200` (성공): `date`, `symbol`, `name`, `source`, `bars[]`(`time`, `open`, `high`, `low`, `close`, `volume`), `fills[]`(`time`, `side`, `qty`, `price_krw`, `account_alias`), `trade`(`fills[]`에 `date`가 더 있음, `closes[]`, `open`, `unbought`), `profit`(`total_krw`, `return_pct`, `realized_krw`, `valuation_krw`, `after_costs`, `left_out_qty`)
- `profit`은 그날 사거나 판 매매가 지금까지 번 돈이다. 판 것은 증권사의 손익 기록에서 읽어 수수료와 세금을 뺀 값이고, 아직 보유한 주식은 마지막 잔고의 평가손익을 더한다. 증권사의 기록이 아직 없으면 체결 금액의 차이를 쓰고 `after_costs`가 `false`다.
- `trade`는 그날 사거나 판 매매를 산 것부터 다 판 것까지 묶은 것이다. 산 날과 판 날이 다르면 두 날의 응답에 같은 매매가 온다. 보유 수량이 0에서 다시 0이 될 때까지를 계좌마다 한 매매로 본다.
- 저장된 분봉이 없으면 증권사에서 그날의 분봉을 읽어 오고 저장해 둔다. 증권사는 분봉을 1년쯤 보관한다.
- 분봉을 어디서도 읽지 못하면 `bars`가 비고 `source`가 `null`이다. 체결은 그래도 온다.

### POST /api/journal/days/{day}/reviews

하루의 일지에 사후 복기를 더한다. 일지는 바뀌지 않는다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `day` | 경로 | date | 필수 | |
| `text` | 본문 | string | 필수 | 최소 길이 1, 최대 길이 5000 |

- **응답** `201` (만듦): 더한 복기
- **오류**: `422 review_empty`, `409 journal_not_saved`, `409 too_many_reviews`, `404 journal_not_found`
- 저장한 일지에만 더한다. 일지가 없으면 `404 journal_not_found`, 임시 저장이면 `409 journal_not_saved`다.
- 하루에 20개까지다 (`409 too_many_reviews`). 복기는 고치지 않는다. 지우고 다시 쓴다.

### DELETE /api/journal/days/{day}/reviews/{review_id}

사후 복기 한 개를 지운다. 일지는 남는다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `day` | 경로 | date | 필수 | |
| `review_id` | 경로 | string | 필수 | |

- **응답** `204` (성공, 본문 없음): 본문 없음
- **오류**: `404 review_not_found`, `404 journal_not_found`
- 복기가 모두 지워지면 일지를 다시 고쳐 쓸 수 있다.

### GET /api/journal/days/{day}/questions

하루에 남겨 둔 복기 질문이다. 아직 만들지 않았으면 `lines`가 비고 `created_at`이 `null`이다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `day` | 경로 | date | 필수 | |

- **응답** `200` (성공): `kind`(`journal_questions`), `date`, `plan_id`(`null`), `lines[]`, `writer`, `ai_provider`, `ai_model`, `warnings[]`, `created_at`

### POST /api/journal/days/{day}/questions

하루의 체결과 일지에서 복기 질문 서너 개를 만든다. 일지는 바뀌지 않는다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `day` | 경로 | date | 필수 | |

- **응답** `201` (만듦): 만든 질문. 읽기와 같다
- **오류**: `409 nothing_to_review`, `422 future_date`
- 규칙이 먼저 쓰고, 설정에서 AI를 골라 두었으면 AI가 고쳐 쓴다. 받지 않은 숫자가 든 질문과 물음표로 끝나지 않는 줄은 버리고, 남은 질문이 세 개보다 적으면 규칙의 질문이 남는다.
- AI에는 종목 이름, 주문 횟수, 수익률, 메모만 보낸다. 금액과 계좌는 보내지 않고, 메모에 적힌 금액은 가린다.
- 그날 체결도 일지도 없으면 `409 nothing_to_review`다. 오늘보다 뒤의 날은 `422 future_date`다. 다시 만들면 앞의 질문을 덮어쓴다.
- 답은 `POST /journal/days/{day}/reviews`의 사후 복기로 남긴다.

## 리포트

### GET /api/reports

리포트의 목록이다. 최근에 요청한 것이 먼저다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `kind` | 쿼리 | string | 선택 | |
| `limit` | 쿼리 | integer | 선택 | |

- **응답** `200` (성공): `reports[]`
- `kind`로 종류를 좁힌다.
- 주간 운용 제목에는 기간, 포트폴리오 종합 제목에는 기준일이 있다. 목록과 상세는 같은 제목을 쓴다.
- 10분이 지나도 작성 중인 리포트는 실패로 바꾼다.
- 종목 리포트의 `checks_summary`에 확인할 조건의 맞은 수와 틀린 수가 있다.

### POST /api/reports

리포트를 요청한다. 바로 `202`로 답하고 서버가 뒤에서 쓴다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `kind` | 본문 | string | 필수 |  |
| `week` | 본문 | date | 선택 |  |
| `symbol` | 본문 | string | 선택 |  |

- **응답** `202` (받음, 뒤에서 실행): 리포트 한 편. `status`가 `writing`이다
- **오류**: `422 symbol_required`, `422 unknown_symbol`, `422 week_not_started`
- `weekly`, `portfolio`, `stock`이 된다.
- 종목 리포트는 `symbol`이 필요하다 (`symbol_required`). 종목 목록에 없는 코드는 `unknown_symbol`이다. 사용자, 종목, 날마다 하나이고 같은 날 다시 요청하면 같은 리포트와 그 조건을 다시 쓴다.
- 종목 리포트의 숫자는 저장된 일봉과 1분봉, 투자자별 수급, 테마의 구성 종목, 공시에서 계산한다. 서버의 규칙이 글과 확인할 조건을 쓴다. AI를 골랐으면 결론, 조건의 설명, 뉴스가 말한 것을 AI가 쓰고, 받지 않은 숫자나 권유가 든 문장은 버린다. AI에는 보유 수량, 금액, 계좌를 보내지 않는다.
- Tavily 키가 있으면 종목 리포트가 그 종목의 최근 14일 뉴스를 한 번 검색한다. 종목의 이름과 코드가 검색어로 나간다. DART 키가 있으면 그 종목의 공시를 다시 읽고, 가장 최근 사업보고서의 재무와 공급계약, 유상증자 공시의 숫자를 읽는다. 시가총액은 연결된 한국투자 계좌로 읽은 상장 주식 수에서 계산한다.
- 주간 리포트는 사용자와 주마다 하나다. 같은 주를 다시 요청하면 같은 리포트를 다시 쓴다.
- 포트폴리오 리포트는 사용자와 날마다 하나다. `week`은 쓰지 않는다. 리밸런싱 제안은 글과 표이고 주문을 내지 않는다.
- 숫자는 서버가 계산한다. AI를 고르지 않았으면 카드의 제목도 서버의 규칙이 쓰고 `writer`가 `rule`이다.
- 지수, 시장 전체의 순매수, 환율, 금리, 미국 지수, 야간선물은 연결된 한국투자 계좌로 읽는다. 읽지 못한 자료는 `facts`에서 `null`이고 그 이름이 `warnings`에 온다.
- Tavily 키가 있으면 주간 리포트가 그 주의 뉴스를 일곱 번까지 검색한다. 많이 움직인 테마와 보유 종목의 이름이 검색어로 나간다. 키가 없으면 검색하지 않고 `warnings`에 `news`가 온다.
- DART 키가 있으면 포트폴리오 리포트가 보유 종목의 공시를 다시 읽는다. 키가 없고 수집해 둔 공시도 없으면 `warnings`에 `disclosures`가 온다.
- 감사 로그에 남는다.

### GET /api/report-checks

종목 리포트가 남긴 확인할 조건과 그 판정이다. 기한이 최근인 것부터 준다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `symbol` | 쿼리 | string | 선택 | |
| `status` | 쿼리 | string | 선택 | |
| `limit` | 쿼리 | integer | 선택 | |

- **응답** `200` (성공): `summary`(`total`, `met`, `missed`, `pending`, `void`, `hit_rate_pct`), `checks[]`
- 조건은 서버의 규칙이 만든다. `ma20_5d`는 5거래일 뒤의 종가가 20일선 위, `close_20d`는 20거래일 뒤의 종가가 기준일 종가보다 높음, `kospi_20d`는 20거래일 수익률이 코스피보다 높음이다.
- 판정은 기준일 뒤 `horizon_days`번째 일봉으로 한다. 자동 수집이 5분마다 기한이 된 조건을 판정하고, 이 경로와 리포트 조회도 부를 때 판정한다.
- `status`는 `pending`, `met`, `missed`, `void`다. `void`는 기한에서 14일이 지나도 일봉이나 지수가 없어 판정하지 못한 것이고 `hit_rate_pct`에 넣지 않는다.
- `symbol`과 `status`로 좁힌다. `summary`는 `status`로 좁히기 전의 합계다.

### GET /api/reports/{report_id}

리포트 한 편이다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `report_id` | 경로 | string | 필수 | |

- **응답** `200` (성공): 목록의 항목에 `facts`, `body`, `sources`, `checks`, `warnings`, `writer`, `ai_model`, `error`를 더한 것
- **오류**: `404 report_not_found`
- 주간 리포트의 `facts`에는 `week`, `goal`, `weeks`, `market`, `holdings`, `movers`, `trades`, `plans`, `journal`, `next`가 있다.
- 주간 운용의 `facts.auto_review`에는 당시의 주도 테마와 대표 종목, 수집한 종목의 상승 상위, 자동매매의 계획과 체결 및 청산 집계가 들어간다. 이전에 저장한 본문에는 없을 수 있다.
- 새 주간 리포트의 `goal`에는 계좌 기준일과 마지막 기록일이 있다. 두 날짜의 지수 종가가 있으면 같은 기간의 코스피 수익률과 초과 수익률을 제공한다.
- `market.theme_ranks`는 주간 등락이 큰 테마, `market.investor_days`는 요일별 순매수, `holdings`는 보유 종목의 주간 등락, `trades.rows`는 청산한 매매 한 건씩, `next.carry`는 주말의 현금 비중이다. 이 항목들이 생기기 전에 쓴 리포트에는 없다.
- `body.titles`에 카드 여섯 장의 제목(`goal`, `weeks`, `market`, `movers`, `trades`, `next`)이 있다.
- 포트폴리오 리포트의 `facts`에는 `totals`, `holdings`, `versus`, `risk`, `risks`, `correlation`, `liquidity`, `specific`, `equity_days`, `limits`, `rebalance`, `thresholds`, `themes`, `disclosures`가 있다.
- `themes`는 보유 종목의 비중을 테마별로 더한 것이다 (`as_of`, `count`, `rows[]`, `top`, `unmapped`). `rows[]`는 큰 테마부터 12개이고 항목은 `theme_code`, `name`, `weight_pct`, `value_krw`, `stocks[]`다. 한 종목이 여러 테마에 든다. 테마의 구성 종목을 한 번도 읽지 않았으면 `null`이다.
- `disclosures`는 보유 종목의 공시다. 새 리포트의 `digest`는 최근 전체 공시의 유형별 건수와 대표 원문을 최대 두 건 담는다. 공시 필드는 다음과 같다 (`as_of`, `recent_days`, `risk_days`, `risk_words`, `checked[]`, `unchecked[]`, `recent_count`, `recent[]`, `risk[]`, `by_stock[]`). `recent[]`는 최근 7일의 공시 60건까지, `risk[]`는 최근 30일의 위험 공시다. 항목은 `rcept_no`, `date`, `symbol`, `name`, `report_nm`, `filer_name`, `is_risk`, `risk_words`, `url`이다. 공시를 읽은 보유 종목이 없으면 `null`이다.
- `risk.top_theme_pct`, `risk.top_theme`, `risk.top_theme_drop_krw`는 가장 큰 테마의 비중, 이름, 그 테마가 10% 내릴 때의 손실이다. `specific[]`에는 위험 공시가 난 종목도 들고, 항목에 `states`(거래 상태)와 `risk_disclosures`가 있다.
- 주간 리포트는 Tavily 키가 있을 때 `why`(`note`, `searched[]`, `explained`)와 `next.news_schedule`(`label`, `note`, `news`, `items[]`)이 생기고, `market.theme_ranks`의 테마와 `holdings`의 종목마다 `why`와 `why_sources[]`가 붙는다. `why`는 두 줄까지의 글이고 줄바꿈으로 나뉜다. 까닭을 쓰지 못한 항목은 `null`이다.
- `next.news_schedule.items[]`는 기사에 날짜가 적힌 다음 주 일정이다 (`date`, `label`, `source`). 서버가 계산한 만기일인 `next.schedule`과 따로 둔다. 공식 일정표가 아니다.
- `sources[]`는 읽은 공시와 뉴스다. 공시는 `kind`가 `disclosure`이고 `title`, `url`, `date`, `source`, `symbol`이 있다. 뉴스는 `kind`가 `news`이고 `title`, `url`, `date`, `source`, `about`(무엇을 찾다가 읽었는지), `used`(글의 근거로 쓰였는지)가 있다. 날짜를 읽지 못한 뉴스는 `date`가 `null`이다.
- `warnings`의 `news:`와 `disclosures:` 뒤에는 서비스가 답하지 못한 까닭(`key_refused`, `service_busy`, `service_unavailable`, `empty`)이 온다. `why:no_ai`는 뉴스는 읽었지만 고른 AI가 없어 까닭을 쓰지 못한 것이다. `ai_number:why:이름`은 AI가 받지 않은 숫자를 써서 버린 줄이다.
- 새 포트폴리오 리포트의 `body.priority`는 먼저 확인할 종목이나 조건이다. 포트폴리오 리포트의 `body`에는 결론(`conclusion`), 요약(`summary`), 리밸런싱의 판정(`verdict`), 위험 여섯 줄(`risks`), 장마다의 글(`chapters`), 점검할 것(`checks`)이 있다.
- 종목 리포트의 `facts`에는 `as_of`, `stock`, `price`, `technical`, `market`, `intraday`, `finance`, `peers`, `supply`, `themes`, `disclosures`, `strategy`, `held`, `holding`, `trades`, `past`, `checks`가 있다. 읽지 못한 부분은 `null`이고 `warnings`에 `bars`, `kospi`, `supply`, `themes`, `disclosures`, `minutes`, `finance`, `value`, `news`가 온다. 보유하지 않은 종목의 `holding`과 매매한 적이 없는 종목의 `trades`는 `null`이고 경고가 없다.
- 종목 리포트의 `body`에는 `conclusion`, `signals`(`for[]`, `against[]`), `lines`(`trend`, `rsi`, `macd`, `intraday`, `finance`, `peers`, `supply`, `disclosures`, `news`, `strategy`, `holding`), `checks[]`(`key`, `label`, `due_on`, `note`), `limits[]`가 있다. 자리마다의 모양은 저장소의 `리포트 명세서.md`에 있다.
- 종목 리포트의 `checks[]`는 확인할 조건과 판정이고 `GET /report-checks`의 항목과 같다. `warnings`의 `ai_number:자리`, `ai_advice:자리`, `ai_unusable:자리`, `ai_news_no_source`는 서버가 버린 AI의 문장이다.

### DELETE /api/reports/{report_id}

리포트를 지운다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `report_id` | 경로 | string | 필수 | |

- **응답** `204` (성공, 본문 없음): 본문 없음
- **오류**: `404 report_not_found`
- 감사 로그에 남는다.
- 종목 리포트의 확인할 조건도 함께 지운다.

## 종목과 관심종목

### GET /api/stocks

이름이나 코드로 종목을 찾는다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `q` | 쿼리 | string | 필수 | |
| `limit` | 쿼리 | integer | 선택 | |

- **응답** `200` (성공): `stocks[]`: `symbol`, `name`, `market`, 거래 상태

### GET /api/watch-groups

관심 그룹과 그 종목이다.

- **응답** `200` (성공): `groups[]`(`group_id`, `name`, `items[]`), `limit`(그룹 하나에 넣을 수 있는 종목 수)
- `items[]`의 `price_krw`는 보유 종목이면 잔고의 현재가, 아니면 수집한 분봉의 마지막 종가다. `trend.points`는 최근 거래일별 가격 최대 20개다. `today_pct`는 오늘 시세의 전 거래일 종가 대비 등락률이다. `week_pct`는 마지막 시세를 7일 전 종가와 비교한다. 휴장일이면 직전 거래일을 기준으로 삼는다. 가격이 부족하면 해당 등락률은 null이다.

### POST /api/watch-groups

관심 그룹을 만든다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `name` | 본문 | string | 필수 | 최소 길이 1, 최대 길이 20 |

- **응답** `201` (만듦): 만든 그룹
- **오류**: `422 invalid_input`, `409 group_name_taken`

### DELETE /api/watch-groups/{group_id}

관심 그룹을 지운다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `group_id` | 경로 | string | 필수 | |

- **응답** `204` (성공, 본문 없음): 본문 없음
- **오류**: `404 group_not_found`
- 배정이 쓰고 있는 그룹은 지울 수 없다.

### POST /api/watch-groups/{group_id}/items

그룹에 종목을 넣는다. 여러 개를 한 번에 넣는다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `group_id` | 경로 | string | 필수 | |
| `symbols` | 본문 | array | 필수 |  |

- **응답** `200` (성공): 바뀐 그룹
- **오류**: `422 group_full`, `422 unknown_symbol`, `404 group_not_found`
- 이미 있는 종목은 건너뛴다.
- 종목 목록에 없는 코드가 하나라도 있으면 아무것도 넣지 않는다 (`unknown_symbol`).

### DELETE /api/watch-groups/{group_id}/items/{symbol}

그룹에서 종목을 뺀다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `group_id` | 경로 | string | 필수 | |
| `symbol` | 경로 | string | 필수 | |

- **응답** `200` (성공): 바뀐 그룹
- **오류**: `404 group_not_found`

### GET /api/stocks/{symbol}/daily-prices

종목의 기간별 일봉을 조회한다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `symbol` | 경로 | string | 필수 | |
| `start` | 쿼리 | string | 선택 | |
| `end` | 쿼리 | string | 선택 | |

- **응답** `200` (성공): 종목명, 시장, 거래 상태, 날짜순 일봉과 마지막 거래일의 직전 종가
- **오류**: `404 unknown_symbol`, `422 invalid_input`
- 시작일과 종료일을 모두 포함한다. 시작일을 생략하면 종료일까지 최근 60거래일을 반환한다. 종료일 기본값은 한국 날짜로 오늘이다. 각 일봉에 시가, 고가, 저가, 종가(원), 거래량(주), 20거래일 평균 종가가 있다. 수집한 일봉이 없으면 `days`는 빈 배열이다.

### GET /api/stocks/{symbol}/summary

저장된 자료로 종목 상세의 요약 지표와 차트 시계열을 조회한다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `symbol` | 경로 | string | 필수 | |

- **응답** `200` (성공): 기간별 수익률과 52주 범위, 코스피 대비 초과 수익률, RSI와 MACD 차트 시계열을 포함한 기술 지표, 최근 20거래일 외국인 및 기관 수급, 소속 테마, 최근 30일 공시, 최근 90일 매매 요약, 속한 관심 그룹
- **오류**: `404 unknown_symbol`
- 외부 증권사나 DART를 호출하지 않고 데이터베이스에 수집된 자료만 읽어 응답한다. 아직 수집되지 않은 항목은 `null`이다.

### GET /api/stocks/{symbol}/intraday-investors

종목의 하루 동안 외국인과 기관의 누적 순매수를 조회한다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `symbol` | 경로 | string | 필수 | |
| `day` | 쿼리 | string | 선택 | |

- **응답** `200` (성공): 추정 시각별 외국인과 기관의 누적 순매수(주), 기관의 세부(투신, 보험, 은행, 연기금 등, 백만 원), 출처, 완결 여부, 그날의 확정 순매수
- **오류**: `404 unknown_symbol`, `422 invalid_input`
- 외국인과 기관은 한국투자의 종목별 외인기관 추정가집계(HHPTJ04160200)다. 수급 순위와 같은 추정이고 하루 다섯 번 나온다. 기관의 세부는 키움 장중투자자별매매차트(ka10064)에서 온다. 키움 차트의 외국인 값은 추정과 방향이 달라 쓰지 않는다.
- 날짜를 생략하면 오늘이다. 오늘이고 저장된 것이 없거나 마지막 추정 뒤에 읽은 적이 없으면 그 자리에서 읽어 저장한다.
- 두 증권사 모두 지난 날의 장중 추정을 주지 않는다. 그날 받아 두지 못한 종목은 그 시각 순위에 들었던 추정(`source`가 `kis_ranking`)으로 대신하고, 그것도 없으면 `points`가 빈 배열이고 `note`에 까닭이 있다.
- 값은 잠정 추정이다. 마감 뒤의 확정치는 `day_total`이다.

### GET /api/disclosures

보유 종목과 관심 종목의 공시다. 수집해 둔 것을 접수일이 최근인 것부터 준다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `symbol` | 쿼리 | string | 선택 | |
| `days` | 쿼리 | integer | 선택 | |
| `risk_only` | 쿼리 | boolean | 선택 | |
| `limit` | 쿼리 | integer | 선택 | |

- **응답** `200` (성공): `start`, `end`, `total`, `risk_words`, `coverage`, `disclosures[]`
- **오류**: `404 symbol_not_found`
- DART에 묻지 않는다. 자동 수집이 종목마다 6시간에 한 번 읽어 둔 것을 준다. 수집은 30일 전의 접수일까지 한다.
- 위험 공시는 보고서 이름에 `risk_words`의 낱말이 든 공시다. `risk_only`로 위험 공시만 본다.
- `symbol`을 주면 그 종목만 본다. DART에 회사 코드가 없고 보유하거나 관심 그룹에 넣지도 않은 종목이면 `404 symbol_not_found`다.
- `coverage.unknown`의 종목은 DART에 회사 코드가 없어 읽지 않는다. ETF가 그렇다. DART 키를 저장한 사용자가 없으면 수집하지 않아 목록이 빈다.

## 전략과 백테스트

### GET /api/factors

팩터 목록과 팩터마다의 가장 최근 측정이다.

- **응답** `200` (성공): `factors[]`: `key`, `name`, `group`, `source`, `formula`, `unit`, `kind`(`value` 또는 `condition`), `period`, `available`, `strategies[]`, `custom`, `definition_version`, `created_at`, `stat`. 그리고 `templates[]`(`formula`, `name`, `group`, `unit`, `description`), `period_min`, `period_max`, `custom_limit`
- `stat`은 재지 않은 팩터에서 `null`이다.
- 측정은 연구용 종목에서만 한다.
- 기본 팩터 뒤에 내가 등록한 팩터가 온다. 등록한 팩터는 `custom`이 `true`이고 `stat`이 없다. `templates[]`는 등록할 때 고르는 계산식이다.

### POST /api/factors

내 팩터를 등록한다. 정해진 계산식 가운데 하나에 기간과 이름을 붙인다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `name` | 본문 | string | 필수 | 최소 길이 1, 최대 길이 30 |
| `formula` | 본문 | string | 필수 |  |
| `period` | 본문 | integer | 필수 | 이상 2.0, 이하 120.0 |

- **응답** `201` (만듦): 등록한 팩터. `GET /factors`의 항목과 같다
- **오류**: `422 invalid_input`, `409 factor_name_taken`, `409 factor_exists`, `409 factor_limit`
- 계산식은 `roc`(수익률), `rsi`(상대강도지수), `ma_gap`(평균과의 거리), `high_near`(고가와의 거리), `vol_ratio`(평균 대비 거래량), `atr`(평균 진폭)이다. 기간은 2일부터 120일까지다.
- 키는 `u.계산식.기간`이다. 등록한 팩터는 `GET /strategies/builder`의 `factors[]`에 나오고 `POST /strategies`의 조건에 쓸 수 있다.
- 이름이 내 팩터나 기본 팩터와 같으면 `factor_name_taken`, 같은 계산식과 기간을 이미 등록했으면 `factor_exists`다. 50개까지 등록한다 (`factor_limit`).
- 정의 버전은 1이다. 모델 점수 팩터와 직접 쓰는 계산식은 받지 않는다. 등록한 팩터는 정보계수를 재지 않는다.
- 감사 로그에 남는다.

### DELETE /api/factors/{key}

내가 등록한 팩터를 지운다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `key` | 경로 | string | 필수 | |

- **응답** `204` (성공, 본문 없음): 본문 없음
- **오류**: `409 factor_built_in`, `404 factor_not_found`, `409 factor_in_use`
- 내 전략의 조건이 쓰는 팩터는 지울 수 없다 (`factor_in_use`). 기본 팩터는 지울 수 없다 (`factor_built_in`).
- 감사 로그에 남는다.

### GET /api/factors/{key}

팩터 한 개다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `key` | 경로 | string | 필수 | |

- **응답** `200` (성공): 목록의 항목과 같다. `stat`에 `ic`, `ic_ir`, `fifths`, `monthly`, `turnover_pct`, `spread_pct`, `condition`이 있다
- **오류**: `404 factor_not_found`

### GET /api/myfin-rules

참고용으로 옮긴 예전 룰이다. 통과한 것부터 나온다.

- **응답** `200` (성공): `rules[]`: `rule_key`, `name`, `screen`, `moved_to`(이 서버에서 같은 룰을 돌리는 전략의 키), `timeframe`, `validation_status`, `description`, `definition`, 검증 숫자, 실제 거래 숫자와 `real_bought_krw`
- `real_bought_krw`는 예전 룰의 실제 손익(`real_net_pnl_krw`)에 해당하는 총매수금액(원)이다. MyFin에서 같은 룰로 집계한 모든 계좌의 매수가와 거래 수량을 거래별로 곱해 합산한다. 모든 사용자가 같은 참고 자료를 본다. 이전에 가져온 룰은 다시 가져오기 전까지 `null`이다. 거래가 없거나 하나라도 매수가나 수량을 확인할 수 없으면 `null`이다.

### GET /api/strategies

전략과 그 버전, 전략마다의 백테스트 수익률과 실제 수익률이다.

- **응답** `200` (성공): `strategies[]`(`strategy_id`, `key`, `name`, `description`, `archive`, `screen`, `backtest`, `real`, `versions[]`(`latest_formal`, `real`)), `criteria`, `account`, `supply_filter_from`, `supply_filter_to`, `bar_symbol_count`
- `archive`는 보관한 전략에만 있다(`archived_at`, `category`, `reason`). 보관하지 않은 전략은 `null`이다.
- `screen`은 화면이 전략을 설명하는 글과 값의 이름이다(`entry`, `art`, `fields[]`). 규칙은 저장소 밖의 폴더에 있고, 그 모듈이 없으면 `null`이다.
- `backtest`는 버전마다 가장 최근에 끝난 실행 가운데 수익률이 가장 높은 것이다. 정식 검증이 연구 실행보다 먼저다.
- `versions[].latest_formal`은 본인이 실행해 완료한 정식 검증 중 `run_id`가 가장 큰 실행이다. 없으면 `null`이다. 실행 번호와 생성 시각(`run_id`, `created_at`), 검증 기간(`start_date`, `end_date`), 거래 수(`trades`), 수익률(`return_pct`), 손익비(`profit_factor`), 최대 낙폭(`max_drawdown_pct`), 판정(`verdict`)을 담는다. 기록이 없는 지표는 `null`이며 거래가 없다고 기록된 경우 `trades`는 `0`이다.
- `versions[].real`은 본인 계좌에서 해당 버전으로 만든 종료 계획 중 매수금액이 0원보다 큰 계획의 실적이다. 해당 계획이 없으면 `null`이다. 종료 건수(`trades`), 총매수금액(`bought_krw`), 총매도금액에서 총매수금액을 뺀 손익(`net_pnl_krw`), 총매수금액 대비 수익률(`return_pct`)을 담는다. 전략의 `real`은 모든 버전을 합산한다. 두 실적 모두 수수료와 세금을 빼기 전이다.

### POST /api/strategies

팩터 조건을 묶어 내 전략을 만든다. 검증 전인 첫 버전이 함께 생긴다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `name` | 본문 | string | 필수 | 최소 길이 1, 최대 길이 40 |
| `rules` | 본문 | array | 필수 |  |
| `high_days` | 본문 | integer | 선택 | 이상 1.0, 이하 120.0, 기본값 `20` |
| `hold_days` | 본문 | integer | 선택 | 이상 0.0, 이하 20.0, 기본값 `0` |

- **응답** `201` (만듦): `strategy_id`, `key`, `name`, `description`, `version_id`
- **오류**: `422 invalid_input`, `409 strategy_name_taken`, `422 invalid_rules`
- 고른 조건을 전날까지 모두 만족한 종목이 최근 고가를 넘으면 사는 전략이 된다. 손절과 청산은 다른 전략과 같다.
- 조건 팩터는 `factor`만 보내고, 값 팩터는 `op`와 `value`를 함께 보낸다. 어긋나면 `invalid_rules`이고 `detail`에 까닭이 온다.
- 만든 전략도 정식 검증을 통과해야 배정할 수 있다.
- 같은 이름의 전략이 있으면 `strategy_name_taken`이다.

### GET /api/strategies/builder

전략을 조립할 때 고를 수 있는 팩터와 기본 숫자다.

- **응답** `200` (성공): `factors[]`(`key`, `name`, `group`, `kind`, `formula`, `unit`), `max_rules`, `defaults`
- 시장 지수가 필요한 팩터는 나오지 않는다. 종목의 일봉만으로 계산되는 팩터만 조건으로 쓸 수 있다.

### DELETE /api/strategies/{strategy_id}

내가 만든 전략을 지운다. 전략의 버전과 그 버전으로 돌린 백테스트 실행, 실행의 거래가 함께 지워진다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `strategy_id` | 경로 | string | 필수 | |

- **응답** `204` (성공, 본문 없음): 본문 없음
- **오류**: `404 strategy_not_found`, `409 strategy_built_in`, `409 strategy_assigned`, `409 strategy_has_plans`, `409 backtest_running`
- 배정이 있는 전략은 지울 수 없다 (`strategy_assigned`). 꺼 둔 배정도 배정이다. 배정을 먼저 삭제한다.
- 매매 계획이 생긴 적이 있는 전략은 지울 수 없다 (`strategy_has_plans`). 회차 이력이 그 버전을 가리킨다.
- 대기 중이거나 돌고 있는 백테스트가 있으면 끝난 뒤에 지운다 (`backtest_running`).
- 코드에 있는 전략은 지울 수 없다 (`strategy_built_in`).
- 감사 로그에 전략의 이름, 지운 버전 수와 백테스트 실행 수가 남는다.

### PUT /api/strategies/{strategy_id}/archive

전략을 보관함에 넣고 분류와 근거를 남긴다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `strategy_id` | 경로 | string | 필수 | |
| `category` | 본문 | string | 필수 |  |
| `reason` | 본문 | string | 필수 | 최소 길이 1, 최대 길이 2000 |

- **응답** `200` (성공): `strategy_id`, `archived_at`, `category`, `reason`
- **오류**: `409 strategy_in_use`, `404 strategy_not_found`
- `category`는 `no_alpha`(검증에서 우위가 없음), `superseded`(다른 전략이 같은 일을 함), `other` 가운데 하나다.
- 켜진 배정이 있으면 거절한다 (`strategy_in_use`). 배정을 먼저 끈다. 꺼 둔 배정은 그대로 남는다.
- 이미 보관한 전략에 다시 보내면 분류와 근거만 바뀌고 `archived_at`은 처음 보관한 시각을 유지한다.
- 보관한 전략의 버전은 새로 배정하거나 배정을 켤 수 없다 (`strategy_archived`).
- 감사 로그에 바뀐 분류와 근거가 남는다.

### DELETE /api/strategies/{strategy_id}/archive

전략을 보관함에서 꺼낸다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `strategy_id` | 경로 | string | 필수 | |

- **응답** `204` (성공, 본문 없음): 본문 없음
- **오류**: `404 strategy_not_found`
- 버전의 검증 상태는 그대로다.
- 보관하지 않은 전략에 보내도 `204`다.
- 감사 로그에 꺼내기 전의 분류와 근거가 남는다.

### POST /api/strategies/{strategy_id}/versions

숫자를 바꾼 새 버전을 만든다. 새 버전은 `untested`로 시작한다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `strategy_id` | 경로 | string | 필수 | |
| `params` | 본문 | object | 필수 |  |
| `note` | 본문 | string | 선택 | 최대 길이 200 |

- **응답** `201` (만듦): 만든 버전
- **오류**: `422 invalid_params`, `409 version_exists`, `404 strategy_not_found`
- 숫자가 같은 버전이 이미 있으면 거절한다 (`version_exists`).

### POST /api/backtests

백테스트를 요청한다. 바로 `202`로 답하고 서버가 뒤에서 돌린다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `version_id` | 본문 | string | 필수 |  |
| `start_date` | 본문 | date | 필수 |  |
| `end_date` | 본문 | date | 필수 |  |
| `universe` | 본문 | 객체(`kind`, `group_id`, `symbols`) | 필수 |  |
| `supply_filter` | 본문 | boolean | 선택 | 기본값 `false` |
| `purpose` | 본문 | string | 선택 | 기본값 `research` |
| `account` | 본문 | object | 선택 |  |
| `criteria` | 본문 | object | 선택 |  |

- **응답** `202` (받음, 뒤에서 실행): 실행 한 건. `status`가 `queued`다
- **오류**: `404 version_not_found`, `422 invalid_purpose`, `422 invalid_period`, `422 invalid_account`, `409 backtest_running`, `404 group_not_found`, `422 invalid_universe`, `422 universe_empty`
- `universe.kind`는 `watch_group`, `watch_all`(모든 관심종목), `bars_all`(분봉이 있는 전체 종목), `symbols` 가운데 하나다.
- `purpose`가 `formal`이면 끝났을 때의 판정이 버전의 상태가 된다.
- 돌고 있는 실행이 있으면 거절한다 (`backtest_running`).
- 직접 보낸 종목은 300개까지, 서버가 만드는 넓은 대상은 3,000개까지다. 넘으면 `universe_too_large`다.

### GET /api/backtests

백테스트 실행의 목록이다. 최근 100건이다. `version_id`로 좁힌다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `version_id` | 쿼리 | string | 선택 | |

- **응답** `200` (성공): `backtests[]`: `run_id`, `strategy_key`, `strategy_name`, `version_id`, `version_no`, `purpose`, `status`, `progress_pct`, `error`, `start_date`, `end_date`, `universe`, `supply_filter`, `account`, `criteria`, `metrics`, `verdict`, `verdict_detail`, `created_at`, `finished_at`

### GET /api/backtests/{run_id}

백테스트 실행 한 건과 그 거래다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `run_id` | 경로 | string | 필수 | |

- **응답** `200` (성공): 목록의 항목에 `params`, `trades[]`, `daily[]`를 더한 것
- **오류**: `404 backtest_not_found`
- 진행 중이면 `progress_pct`를 보고 다시 묻는다.

### GET /api/combination-trials

내 규칙 조합 시험의 목록이다. 최근 20건이다.

- **응답** `200` (성공): `trials[]`: 시험 한 건과 같다

### POST /api/combination-trials

규칙 조합 시험을 요청한다. 진입 규칙의 후보와 청산 규칙의 후보를 모두 짝지어 고른 기간과 확인 기간에서 각각 백테스트한다. 바로 `202`로 답하고 서버가 뒤에서 돌린다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `entries` | 본문 | array | 필수 |  |
| `exits` | 본문 | array | 필수 |  |
| `high_days` | 본문 | integer | 선택 | 이상 1.0, 이하 120.0, 기본값 `20` |
| `select_start` | 본문 | date | 필수 |  |
| `select_end` | 본문 | date | 필수 |  |
| `check_start` | 본문 | date | 필수 |  |
| `check_end` | 본문 | date | 필수 |  |
| `universe` | 본문 | 객체(`kind`, `group_id`, `symbols`) | 필수 |  |
| `account` | 본문 | object | 선택 |  |

- **응답** `202` (받음, 뒤에서 실행): 시험 한 건. `status`가 `queued`다
- **오류**: `422 too_many_combinations`, `422 invalid_period`, `422 periods_overlap`, `422 invalid_rules`, `422 duplicate_rule`, `422 universe_too_large`, `422 invalid_account`, `409 trial_running`, `404 group_not_found`
- 진입 후보 하나는 `POST /strategies`의 `rules`와 같은 조건 묶음이다. 청산 후보는 보유 거래일(`hold_days`)이다. 손절과 추적 청산은 다른 전략과 같다.
- 조합은 12개까지다 (`too_many_combinations`). 같은 후보를 두 번 보내면 `duplicate_rule`이다. 종목은 300개까지다 (`universe_too_large`).
- 확인 기간은 고른 기간이 끝난 뒤여야 한다 (`periods_overlap`). 기간의 순서가 틀렸거나 오늘보다 뒤면 `invalid_period`다.
- 돌고 있는 시험이 있으면 거절한다 (`trial_running`).
- 주문을 보내지 않는다. 백테스트 엔진을 조립 전략으로 돌린다.

### GET /api/combination-trials/{trial_id}

규칙 조합 시험 한 건과 조합마다의 결과다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `trial_id` | 경로 | string | 필수 | |

- **응답** `200` (성공): `trial_id`, `status`, `progress_pct`, `error`, `high_days`, `select_start`, `select_end`, `check_start`, `check_end`, `universe`, `combination_count`, `passed_count`, `limits`, `combinations[]`, `created_at`, `finished_at`
- **오류**: `404 trial_not_found`
- `combinations[]`의 `select`와 `check`는 고른 기간과 확인 기간의 거래 수, 순손익, 수익률, 최대 낙폭, 손익비, 승률이다.
- `reason`은 처음 해당하는 사유 하나다. 순서는 `select_loss`(고른 기간 손실), `check_loss`(확인 기간 손실), `drawdown`(어느 기간이든 낙폭 3% 초과), `few_trades`(고른 기간 거래 10건 미만)다. 없으면 `null`이다.
- 진행 중이면 `progress_pct`를 보고 다시 묻는다.

### POST /api/combination-trials/{trial_id}/strategies

사유가 없는 조합을 내 전략으로 등록한다. 검증 전인 첫 버전이 함께 생긴다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `trial_id` | 경로 | string | 필수 | |
| `index` | 본문 | integer | 필수 | 이상 0.0 |
| `name` | 본문 | string | 필수 | 최소 길이 1, 최대 길이 40 |

- **응답** `201` (만듦): `strategy_id`, `key`, `name`, `description`, `version_id`
- **오류**: `404 combination_not_found`, `409 combination_not_passed`, `409 combination_registered`, `422 invalid_input`, `409 strategy_name_taken`, `404 trial_not_found`
- 사유가 있는 조합은 등록할 수 없다 (`combination_not_passed`). `detail`에 사유가 온다.
- 한 조합은 한 번만 등록한다 (`combination_registered`). 이름이 겹치면 `strategy_name_taken`이다.
- 등록한 전략은 `POST /strategies`로 만든 전략과 같다. 배정하려면 정식 백테스트를 통과해야 한다.
- 감사 로그에 남는다.

### GET /api/research-candidates

내 연구 후보의 목록이다. 후보는 전략이 되기 전에 살펴보는 규칙이고, 출처와 국내 적용 변경점을 적는다.

- **응답** `200` (성공): `candidates[]`: 후보 한 건과 같다
- 최근에 만든 것부터 200건이다. 운용 전략이 없어도 후보를 만들 수 있다.

### POST /api/research-candidates

연구 후보를 만든다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `name` | 본문 | string | 필수 | 최소 길이 1, 최대 길이 60 |
| `source` | 본문 | string | 필수 | 최소 길이 1, 최대 길이 300 |
| `revision` | 본문 | string | 선택 | 최대 길이 100 |
| `original_rule` | 본문 | string | 필수 | 최소 길이 1, 최대 길이 2000 |
| `local_changes` | 본문 | string | 선택 | 최대 길이 2000 |
| `hypothesis` | 본문 | string | 선택 | 최대 길이 1000 |
| `status` | 본문 | string | 선택 | 기본값 `open` |

- **응답** `201` (만듦): 만든 후보
- **오류**: `422 invalid_input`, `409 candidate_name_taken`
- 이름, 출처, 원본 규칙은 꼭 적는다. 이름이 내 후보와 겹치면 `candidate_name_taken`이다.
- 새 후보의 상태는 `open`이다.
- 감사 로그에 남는다.

### GET /api/research-candidates/{candidate_id}

연구 후보 한 건과 그 검증표다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `candidate_id` | 경로 | string | 필수 | |

- **응답** `200` (성공): `candidate_id`, `name`, `source`, `revision`, `original_rule`, `local_changes`, `hypothesis`, `status`, `decided_at`, `created_at`, `validations[]`(`validation_id`, `run`, `compare`, `counter_example`, `note`, `created_at`)
- **오류**: `404 candidate_not_found`
- `run`과 `compare`는 백테스트 실행의 요약이다. 수익률은 수수료, 세금, 미끄러짐을 뺀 값이고 최대 낙폭이 함께 온다.
- 실행이 지워진 줄은 `run`이 `null`이고 적어 둔 글만 남는다.

### PUT /api/research-candidates/{candidate_id}

연구 후보에 적은 내용을 고치거나, 채택이나 기각을 기록한다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `candidate_id` | 경로 | string | 필수 | |
| `name` | 본문 | string | 필수 | 최소 길이 1, 최대 길이 60 |
| `source` | 본문 | string | 필수 | 최소 길이 1, 최대 길이 300 |
| `revision` | 본문 | string | 선택 | 최대 길이 100 |
| `original_rule` | 본문 | string | 필수 | 최소 길이 1, 최대 길이 2000 |
| `local_changes` | 본문 | string | 선택 | 최대 길이 2000 |
| `hypothesis` | 본문 | string | 선택 | 최대 길이 1000 |
| `status` | 본문 | string | 선택 | 기본값 `open` |

- **응답** `200` (성공): 바뀐 후보
- **오류**: `422 invalid_input`, `409 candidate_name_taken`, `409 candidate_not_validated`, `404 candidate_not_found`
- `status`를 `adopted`나 `rejected`로 보내면 결정한 시각이 남는다. `open`으로 되돌리면 지워진다.
- 검증표에 줄이 없는 후보는 채택할 수 없다 (`candidate_not_validated`).
- 채택해도 전략이 생기거나 배정되지 않는다. 기록일 뿐이다.
- 상태가 바뀌면 감사 로그에 남는다.

### DELETE /api/research-candidates/{candidate_id}

연구 후보와 그 검증표를 지운다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `candidate_id` | 경로 | string | 필수 | |

- **응답** `204` (성공, 본문 없음): 본문 없음
- **오류**: `404 candidate_not_found`
- 백테스트 실행은 지워지지 않는다.
- 감사 로그에 남는다.

### POST /api/research-candidates/{candidate_id}/validations

검증표에 줄을 더한다. 후보를 돌린 백테스트 실행과, 같은 기간의 비교 전략 실행, 가설이 성립하지 않은 사례를 붙인다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `candidate_id` | 경로 | string | 필수 | |
| `run_id` | 본문 | string | 필수 |  |
| `compare_run_id` | 본문 | string | 선택 |  |
| `counter_example` | 본문 | string | 선택 | 최대 길이 1000 |
| `note` | 본문 | string | 선택 | 최대 길이 1000 |

- **응답** `201` (만듦): 줄이 더해진 후보
- **오류**: `422 periods_differ`, `404 candidate_not_found`, `404 backtest_not_found`, `409 backtest_not_finished`
- 두 실행 모두 내 것이고 끝난 실행이어야 한다 (`backtest_not_found`, `backtest_not_finished`).
- 비교 실행은 평가 기간이 후보의 실행과 같아야 한다 (`periods_differ`). 같은 실행을 두 번 붙일 수 없다.
- AI가 반례를 찾거나 표를 쓰지 않는다. 사람이 적는다.

### DELETE /api/research-candidates/{candidate_id}/validations/{validation_id}

검증표의 줄을 지운다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `candidate_id` | 경로 | string | 필수 | |
| `validation_id` | 경로 | string | 필수 | |

- **응답** `204` (성공, 본문 없음): 본문 없음
- **오류**: `404 validation_not_found`, `404 candidate_not_found`

## 자동매매

### GET /api/trading/plans

매매 계획의 기록이다. 계획은 전략이 하루에 한 종목을 사고파는 시도 한 번이고, 화면에서는 회차라고 부른다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `start` | 쿼리 | string | 선택 | |
| `end` | 쿼리 | string | 선택 | |
| `account_id` | 쿼리 | string | 선택 | |

- **응답** `200` (성공): `start`, `end`, `plans[]`
- **오류**: `422 invalid_period`, `404 account_not_found`
- 날짜를 주지 않으면 최근 7일이다. 한 번에 92일까지 묻는다 (`invalid_period`).
- `account_id`로 계좌를 좁힌다.

### GET /api/trading/skipped-candidates

후보였지만 매매 계획이 되지 않은 종목과 그 사유다. 배정이 그날 볼 수 있었던 종목 가운데 계획이 생기지 않은 것이다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `start` | 쿼리 | string | 선택 | |
| `end` | 쿼리 | string | 선택 | |
| `account_id` | 쿼리 | string | 선택 | |
| `reason` | 쿼리 | string | 선택 | |
| `limit` | 쿼리 | integer | 선택 | |

- **응답** `200` (성공): `start`, `end`, `total`, `counts`, `skips[]`
- **오류**: `422 invalid_period`, `404 account_not_found`
- 날짜를 주지 않으면 최근 7일이다. 한 번에 92일까지 묻는다 (`invalid_period`).
- 사유는 아홉 가지다. `restricted`(거래정지, 관리종목, 정리매매), `risk_disclosure`(최근 30일 안에 위험 공시가 났고 사용자가 위험 공시 종목 제외를 켰음),`not_eligible`(전략이 종목의 지난 날에 거는 조건에 맞지 않음), `price_break`(액면분할처럼 가격 기준이 바뀜), `no_history`(일봉이 모자라 손절 폭을 정하지 못함), `held`(계좌의 열린 계획이 이미 그 종목을 가짐), `over_limit`(배정이 볼 수 있는 종목이나 계획의 수를 넘음), `not_near`(넓은 대상의 후보가 선의 3% 안에 오지 않음), `no_quote`(시세를 읽지 못함).
- 한 종목에 그날 마지막으로 본 때의 사유 하나가 남는다. 나중에 계획이 생긴 종목은 목록에서 빠진다.
- 하루 안에서는 드문 사유가 먼저 오고 `not_near`가 마지막이다. `counts`는 `reason`으로 좁히기 전의 수다.
- 배정이 돌지 않은 날은 줄이 없다. 전체 정지, 꺼진 계좌, 휴장일, 진입 마감 뒤, 전략의 시장 조건에 맞지 않은 날이 그렇다.

### GET /api/trading/plans/{plan_id}

계획 한 건의 판단 기록이다. 넘어야 했던 선, 손절과 추적 폭, 주문과 사건을 준다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `plan_id` | 경로 | string | 필수 | |

- **응답** `200` (성공): 계획 한 건
- **오류**: `404 plan_not_found`
- `candidate_line_krw`는 넓은 대상 배정이 아침에 고른 선이다. 관심 그룹의 계획에는 없다.

### GET /api/trading/execution-prices

자동 주문의 체결가를 판단할 때 본 가격과 견준다. 전략 버전마다의 합계와 체결마다의 차이를 준다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `start` | 쿼리 | string | 선택 | |
| `end` | 쿼리 | string | 선택 | |
| `account_id` | 쿼리 | string | 선택 | |
| `version_id` | 쿼리 | string | 선택 | |
| `symbol` | 쿼리 | string | 선택 | |
| `limit` | 쿼리 | integer | 선택 | |

- **응답** `200` (성공): `start`, `end`, `total`, `versions[]`, `comparisons[]`
- **오류**: `422 invalid_period`, `404 account_not_found`
- 날짜는 체결일이다. 주지 않으면 최근 30일이고, 한 번에 92일까지 묻는다 (`invalid_period`).
- 예상가는 주문을 부른 분의 종가다 (`order_intents.expected_price_krw`). 지정가가 아니다.
- 차이는 불리한 쪽이 양수다. 매수는 예상가보다 비싸게 산 만큼, 매도는 예상가보다 싸게 판 만큼이다.
- 예상가가 없는 주문의 체결은 `missing`이 `no_expected_price`이고 합계에서 빠진다. 직접 만든 계획의 주문이 그렇다.
- 계획이 낸 주문의 체결만 나온다. 증권사 앱에서 직접 낸 주문은 판단 가격이 없으므로 나오지 않는다.

### POST /api/trading/plans/{plan_id}/replays

계획의 날을 저장된 분봉으로 다시 돌려 실제와 견준다. 주문을 보내지 않고 아무것도 저장하지 않는다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `plan_id` | 경로 | string | 필수 | |

- **응답** `200` (성공): `ready`, `missing`, `traded`, `skipped`, `rows[]`(`label`, `actual`, `replayed`, `verdict`), `first_difference`
- **오류**: `404 plan_not_found`
- 백테스트 엔진을 그 종목과 그 날에 계획의 버전과 예산으로 돌린다.
- 가격은 0.5% 안이면 같다고 본다. 재생은 분봉의 시가에 체결하고 실제는 호가에 체결하기 때문이다.
- 손익은 견주지 않는다. 실제 값은 수수료와 세금을 빼기 전이고 재생 값은 뺀 뒤다.
- 직접 만든 계획은 버전이 없어 재생하지 못한다 (`missing`이 `no_version`).

### GET /api/trading/plans/{plan_id}/explanations

계획 한 건에 남겨 둔 설명이다. 아직 만들지 않았으면 `lines`가 비고 `created_at`이 `null`이다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `plan_id` | 경로 | string | 필수 | |

- **응답** `200` (성공): `kind`(`plan`), `date`, `plan_id`, `lines[]`, `writer`, `ai_provider`, `ai_model`, `warnings[]`, `created_at`
- **오류**: `404 plan_not_found`

### POST /api/trading/plans/{plan_id}/explanations

계획 한 건을 몇 문장으로 설명한다. 무엇을 왜 계획했고, 신호가 났는지, 왜 사지 않았거나 어떻게 끝났는지를 쓴다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `plan_id` | 경로 | string | 필수 | |

- **응답** `201` (만듦): 만든 설명. 읽기와 같다
- **오류**: `404 plan_not_found`
- 서버가 계획의 기록에서 사실을 모으고 규칙이 먼저 쓴다. 설정에서 AI를 골라 두었으면 AI가 같은 사실로 고쳐 쓴다 (`writer`가 `ai`).
- AI가 쓴 문장 가운데 받지 않은 숫자가 든 문장은 버린다 (`warnings`의 `ai_number:2`). 남은 문장이 두 개보다 적거나 AI가 실패하면 규칙의 문장이 남는다.
- AI에는 한 주의 가격, 비율, 시각, 이름만 보낸다. 예산, 수량, 금액, 계좌는 보내지 않는다.
- 설명은 글이다. 주문을 보내지 않고 계획, 배정, 스위치를 바꾸지 않는다. 다시 만들면 앞의 설명을 덮어쓴다.

### GET /api/trading/days/{day}/explanations

하루의 계획과 건너뛴 후보에 남겨 둔 설명이다. 아직 만들지 않았으면 `lines`가 비고 `created_at`이 `null`이다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `day` | 경로 | date | 필수 | |

- **응답** `200` (성공): `kind`(`trade_day`), `date`, `plan_id`(`null`), `lines[]`, `writer`, `ai_provider`, `ai_model`, `warnings[]`, `created_at`

### POST /api/trading/days/{day}/explanations

하루의 자동매매를 몇 문장으로 설명한다. 만든 계획과 그 결과, 계획이 되지 않은 후보와 그 사유를 쓴다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `day` | 경로 | date | 필수 | |

- **응답** `201` (만듦): 만든 설명. 읽기와 같다
- **오류**: `409 nothing_to_explain`, `422 future_date`
- 사용자의 모든 계좌에서 그날의 계획과 `GET /trading/skipped-candidates`의 후보를 모은다. 둘 다 없으면 `409 nothing_to_explain`이다.
- 쓰는 방식과 숫자 검사는 계획 한 건의 설명과 같다. AI에는 이름, 건수, 수익률만 보낸다.
- 오늘보다 뒤의 날은 `422 future_date`다. 다시 만들면 앞의 설명을 덮어쓴다.

### GET /api/trading

자동매매의 상태다. 전체 정지, 계좌마다의 스위치와 한도, 오늘의 계획이다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `day` | 쿼리 | string | 선택 | |

- **응답** `200` (성공): `halted`, `reason`, `changed_at`, `watcher_seen_at`, `closed_today_count`, `accounts[]`(`account_id`, `account_alias`, `broker`, `connection_status`, `orders_supported`, `auto_enabled`(자동매수), `auto_sell_enabled`(자동매도), `max_order_krw`, `daily_loss_limit_krw`, `max_order_pct`, `equity_krw`, `max_order_applied_krw`, `stop`), `plans[]`
- `closed_today_count`는 한국 시각으로 오늘 종료한 사용자의 모든 계획 수다. 만든 날짜와 조회일(`day`)에 관계없이 센다.
- `plans[].realized_pnl_krw`는 매도 체결 당시 원가로 계산하고 수수료와 세금을 뺀 누적 실현손익(원)이다. 매도가 없으면 0이다. 매도 수량이나 손익을 계획과 대조할 수 없으면 null이고 `realized_known`은 false다. 그 외에는 true다.
- `plans[].schedule.guard_sell_pct`는 현재 켜진 수익 보전 단계의 매도 비중(%)이다. 켜진 단계가 없으면 null이다. `guard_sell_qty`는 안전선에 닿을 때 매도할 주식 수다. 켜진 단계가 없거나 자동매도가 꺼져 있으면 0이다. 켜진 단계에서 주문할 수 없으면 `guard_sell_reason`에 이유를 적고 그 외에는 null이다.
- `plans[].schedule.close_stop_target_qty`는 오늘 마감 손절 신호로 추가 주문할 주식 수다. 마감 뒤 매도분과 미체결 매도 잔량을 빼고 매도 가능 수량과 재주문 한도를 적용한다. 주문을 마쳤거나 주문이 꺼져 있으면 0이다. 오늘 주문할 신호가 없거나 잔고로 수량을 확인할 수 없으면 null이다.
- `max_order_applied_krw`는 지금 적용되는 주문 한 건의 최대 금액이다. `max_order_pct`가 있으면 `equity_krw`(마지막으로 읽은 평가액)에 그 비율을 곱한 값이고, 없으면 `max_order_krw`와 같다.
- `plans[]`에는 오늘 만든 계획과, 지난 날에 만들어 아직 열려 있는 스윙 계획이 함께 있다.
- `plans[].strategy_name`과 `version_no`는 계획에 저장된 전략의 이름과 버전 번호다. 전략 버전 없이 만든 계획은 둘 다 null이다.
- `plans[].schedule`은 계획의 일정이다. 진입 대기면 넘어야 할 가격(`line_krw`)과 진입 시간대(`entry_from`, `entry_until`), 마지막 시세(`price_krw`, `price_at`)다. `entry_price_krw`는 매수가이고, 사기 전에는 돌파선이다. 그때 손절가와 본절, 2단계 가격은 돌파선에 샀다고 보고 계산하며 `estimated`가 참이다. 보유 중이면 손절가, 추적 가격, 본절 보호와 2단계 추적이 시작되는 가격, 늦어도 파는 날과 시각(`exit_day`, `exit_time`)이다. 값이 없으면 null이다.

### GET /api/trading/reconciliation

열려 있는 매매 계획이 보유한다고 적은 수량을 증권사 잔고와 견준다. 읽기만 하고 아무것도 고치지 않는다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `account_id` | 쿼리 | string | 선택 | |

- **응답** `200` (성공): `checked_at`, `mismatched`, `accounts[]`(`account_id`, `account_alias`, `broker`, `as_of`, `sync_status`, `sync_error`, `mismatched`, `outside`, `holdings[]`)
- **오류**: `404 account_not_found`
- 증권사에 묻지 않는다. 마지막으로 저장한 잔고와 견준다. 잔고는 수집 타이머가 5분마다 읽고 `as_of`가 그 시각이다.
- `holdings[]`의 `status`는 `match`(같음), `broker_less`(증권사가 계획보다 적음), `broker_more`(증권사가 계획보다 많음), `outside`(계획 없이 증권사에만 있음)다. `mismatched`는 `broker_less`와 `broker_more`의 수다.
- `outside`는 직접 산 종목이라 차이로 세지 않는다. `broker_more`는 같은 종목을 직접 더 샀을 때도 나온다. `broker_less`는 계획이 가진 줄 아는 주식이 계좌에 없다는 뜻이라 먼저 확인한다.
- 마지막 읽기가 실패했으면 `sync_error`에 오류가 있고, 차이는 마지막으로 성공한 잔고를 기준으로 그대로 보인다.
- `account_id`로 계좌 하나만 본다. 현금은 견주지 않는다. 계획은 현금을 따로 적지 않는다.

### PUT /api/trading/control

모든 자동 주문을 멈추거나, 멈춤을 푼다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `halted` | 본문 | boolean | 필수 |  |
| `reason` | 본문 | string | 선택 | 최대 길이 200 |

- **응답** `200` (성공): `GET /trading`과 같다
- 멈춤을 풀어도 그것만으로는 주문이 나가지 않는다. 계좌마다 스위치가 따로 있다.
- 감사 로그에 남는다.

### PUT /api/accounts/{account_id}/trading

계좌의 자동매수 스위치와 매수 한도를 정한다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `account_id` | 경로 | string | 필수 | |
| `auto_enabled` | 본문 | boolean | 필수 |  |
| `max_order_krw` | 본문 | number, string | 필수 |  |
| `daily_loss_limit_krw` | 본문 | number, string | 선택 |  |
| `max_order_pct` | 본문 | number, string | 선택 |  |

- **응답** `200` (성공): `GET /trading`의 `accounts[]` 항목과 같다
- **오류**: `422 broker_orders_unsupported`, `422 kiwoom_orders_disabled`, `409 account_disconnected`, `404 account_not_found`
- 주문을 지원하지 않는 증권사의 계좌는 켤 수 없다.
- 키움 계좌는 서버의 키움 주문 스위치(`KIWOOM_ORDERS_ENABLED`)가 꺼져 있으면 `kiwoom_orders_disabled`로 거절한다. 기본은 꺼짐이다.
- 감사 로그에 전후 값이 남는다.
- `max_order_pct`를 보내면 주문 한 건의 최대 금액이 계좌 평가액의 그 비율이 된다. 평가액 1,000만 원에 30이면 300만 원이다. 보내지 않으면 비율을 지우고 `max_order_krw`를 쓴다.
- 비율은 0보다 크고 100 이하다. 벗어나면 `422`이고 저장된 설정은 그대로다. 계좌의 잔고를 아직 읽지 못했으면 `max_order_krw`가 적용된다.

### PUT /api/accounts/{account_id}/trading/auto-sell

계좌의 자동매도를 켜거나 끈다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `account_id` | 경로 | string | 필수 | |
| `auto_sell_enabled` | 본문 | boolean | 필수 |  |

- **응답** `200` (성공): `auto_sell_enabled`
- **오류**: `422 broker_orders_unsupported`, `422 kiwoom_orders_disabled`, `409 account_disconnected`, `404 account_not_found`
- 매수 한도 없이 설정할 수 있다. 수익 보전과 전략 청산에 적용한다. 이미 접수된 주문은 유지한다.

### POST /api/accounts/{account_id}/trading/stops/{stop_id}/resolution

사용자가 자동 중지를 확인하고 계좌가 다시 매매하게 한다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `account_id` | 경로 | string | 필수 | |
| `stop_id` | 경로 | string | 필수 | |

- **응답** `200` (성공): `GET /trading`의 `accounts[]` 항목과 같다
- **오류**: `404 stop_not_found`, `404 account_not_found`

### GET /api/assignments

전략 배정의 목록이다.

- **응답** `200` (성공): `assignments[]`(`ordering`, `universe`, `watch_group_id`, `symbol_count`, `candidates_today`, `candidates_ready`, `plans_today`, `plans_open` 등), `group_limit`(관심 그룹을 건 배정이 보는 종목 수의 상한), `wide_symbol_count`(넓은 대상의 종목 수), `wide_strategy_keys`(넓은 대상으로 돌릴 수 있는 전략)
- `assignments[].ordering.state`는 새 계획을 만들 수 있는 설정인지 나타낸다. `on`은 켜짐, `halted`는 전체 정지, `account_off`는 배정 또는 계좌 자동매수 꺼짐, `version_not_passed`는 정식 검증 미통과, `account_stopped`는 계좌 자동 중지, `no_rules`는 서버에 전략 규칙이 없는 상태다.
- `ordering.reason`은 상태의 이유를 한국어 한 문장으로 설명한다. `on`이어도 거래일과 진입 시간, 시장 조건에 따라 계획을 만들지 않을 수 있다.
- `candidates_today`와 `candidates_ready`는 넓은 대상 배정에만 값이 있다. `candidates_ready`가 거짓이면 전 거래일의 일봉이 없어 오늘 후보를 고르지 못한 것이다.
- `budget_pct`가 있는 배정의 예산은 계좌 평가액의 그 비율이고 `budget_applied_krw`가 지금의 금액이다. 비율이 없으면 `budget_applied_krw`는 `budget_krw`와 같다.
- `used_krw`는 배정의 열린 계획이 들고 있는 원가와 아직 체결되지 않은 진입 주문의 금액이다. `available_krw`는 새 진입에 쓸 수 있는 금액으로, 예산에서 `used_krw`를 뺀 값과 증권사의 매수 가능액 가운데 작은 값이다. 예산을 다 썼으면 0이다.

### POST /api/assignments

전략 버전을 계좌에 배정한다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `account_id` | 본문 | string | 필수 |  |
| `version_id` | 본문 | string | 필수 |  |
| `universe` | 본문 | string | 선택 | 기본값 `watch_group` |
| `watch_group_id` | 본문 | string | 선택 |  |
| `budget_krw` | 본문 | number, string | 필수 |  |
| `budget_pct` | 본문 | number, string | 선택 |  |
| `max_positions` | 본문 | integer | 필수 | 이상 1.0, 이하 10.0 |
| `enabled` | 본문 | boolean | 선택 | 기본값 `true` |

- **응답** `201` (만듦): 만든 배정
- **오류**: `409 assignment_exists`, `404 version_not_found`, `422 version_not_passed`, `409 strategy_archived`, `422 wide_not_supported`, `404 group_not_found`, `422 group_empty`, `422 group_too_large`, `404 account_not_found`
- 정식 검증을 통과한 버전만 배정할 수 있다 (`version_not_passed`).
- `universe`가 `watch_group`이면 `watch_group_id`가 필요하다. `bars_all`이면 분봉이 있는 모든 종목이 대상이고 `watch_group_id`는 보내지 않는다.
- 같은 계좌, 같은 버전, 같은 대상의 배정을 두 번 만들 수 없다 (`assignment_exists`).
- 관심 그룹의 종목이 상한보다 많으면 거절한다 (`group_too_large`).
- 넓은 대상은 장 시작 전에 넘어야 할 가격을 아는 전략만 쓸 수 있다 (`wide_not_supported`).

### PUT /api/assignments/{assignment_id}

배정의 예산, 동시 보유 수, 대상, 스위치를 바꾼다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `assignment_id` | 경로 | string | 필수 | |
| `account_id` | 본문 | string | 필수 |  |
| `version_id` | 본문 | string | 필수 |  |
| `universe` | 본문 | string | 선택 | 기본값 `watch_group` |
| `watch_group_id` | 본문 | string | 선택 |  |
| `budget_krw` | 본문 | number, string | 필수 |  |
| `budget_pct` | 본문 | number, string | 선택 |  |
| `max_positions` | 본문 | integer | 필수 | 이상 1.0, 이하 10.0 |
| `enabled` | 본문 | boolean | 선택 | 기본값 `true` |

- **응답** `200` (성공): 바뀐 배정
- **오류**: `422 assignment_fixed`, `404 assignment_not_found`, `404 version_not_found`, `422 version_not_passed`, `409 strategy_archived`, `422 wide_not_supported`, `404 group_not_found`, `422 group_empty`, `422 group_too_large`, `404 account_not_found`
- 계좌와 버전은 바꿀 수 없다. 다른 버전은 다른 배정이다 (`assignment_fixed`).
- `budget_pct`를 보내면 예산이 계좌 평가액의 그 비율이 되고, 보내지 않으면 비율을 지우고 `budget_krw`를 쓴다. 바꾼 예산은 그 뒤에 만드는 계획부터 적용한다. 이미 만든 계획의 예산은 그대로다.

### DELETE /api/assignments/{assignment_id}

배정을 지운다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `assignment_id` | 경로 | string | 필수 | |

- **응답** `204` (성공, 본문 없음): 본문 없음
- **오류**: `409 assignment_busy`, `404 assignment_not_found`
- 열려 있는 계획이 있으면 지울 수 없다 (`assignment_busy`).

### GET /api/trading/guards

보유 종목에 켜 둔 계단식 수익 보전 목록이다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `symbol` | 쿼리 | string | 선택 | |
| `account_id` | 쿼리 | string | 선택 | |

- **응답** `200` (성공): `guards[]`: `plan_id`, `account_id`, `account_alias`, `orders_supported`, `auto_sell_enabled`, `symbol`, `name`, `state`, `held_qty`, `avg_entry_krw`, `highest_krw`, `stop_pct`, `profit_guard`, `active_floor_krw`, `active_sell_pct`, `next_trigger_krw`, `updated_at`
- **오류**: `404 account_not_found`
- `symbol`이나 `account_id`로 좁힐 수 있다.
- 계좌에 없는 `account_id`는 `404 account_not_found`다.

### PUT /api/trading/guards/{account_id}/{symbol}

보유 종목에 계단식 수익 보전을 켜거나 단계와 매도 비중을 바꾼다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `account_id` | 경로 | string | 필수 | |
| `symbol` | 경로 | string | 필수 | |
| `steps` | 본문 | array | 필수 |  |
| `trail_activate_pct` | 본문 | number | 선택 | 이상 0.0, 이하 200.0, 기본값 `10.0` |
| `trail_pct` | 본문 | number | 선택 | 이상 0.0, 이하 50.0, 기본값 `4.0` |
| `trail_sell_pct` | 본문 | number | 선택 | 이상 1.0, 이하 100.0, 기본값 `100` |
| `stop_pct` | 본문 | number | 선택 | 이상 0.0, 이하 30.0, 기본값 `0.0` |

- **응답** `200` (성공): 설정한 수익 보전 한 건
- **오류**: `422 invalid_guard_steps`, `404 position_not_found`, `409 guard_exiting`, `404 account_not_found`
- 최근 계좌 잔고에 보유 수량이 있는 종목에만 설정할 수 있다 (`404 position_not_found`).
- 각 단계는 `trigger_pct > floor_pct >= 0`, `sell_pct`는 1~100(%)이며 도달 수익률이 중복되면 `422 invalid_guard_steps`다.
- 단계별 `sell_pct`가 100 미만이면 해당 비중만큼 부분 매도하고 남은 수량은 다음 단계로 계속 감시한다.
- 전략 배정의 계획이 이미 그 종목을 보유하면 새 계획을 만들지 않고 그 계획에 붙는다. 수량과 평균 매입가는 계획의 값을 쓰고, 전략의 손절과 기간청산도 그대로 남는다. `stop_pct`가 0보다 크면 계획의 손절 폭을 그 값으로 바꾼다.
- 이미 매도 주문이 진행 중이면 바꿀 수 없다 (`409 guard_exiting`). 감사 로그에 남는다.

### DELETE /api/trading/guards/{account_id}/{symbol}

보유 종목의 계단식 수익 보전을 끈다. 주식은 팔지 않고 감시만 멈춘다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `account_id` | 경로 | string | 필수 | |
| `symbol` | 경로 | string | 필수 | |

- **응답** `204` (성공, 본문 없음): 본문 없음
- **오류**: `404 guard_not_found`, `409 guard_exiting`, `404 account_not_found`
- 켜 둔 수익 보전이 없으면 `404 guard_not_found`, 매도 주문이 진행 중이면 `409 guard_exiting`이다.
- 전략 계획에 붙은 수익 보전을 끄면 계획은 열린 채로 남고 원래 손절 폭으로 돌아간다.
- 감사 로그에 남는다.

### GET /api/trading/close-stops/{account_id}/{symbol}

보유 종목의 마감 손절 실주문 설정을 조회한다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `account_id` | 경로 | string | 필수 | |
| `symbol` | 경로 | string | 필수 | |

- **응답** `200` (성공): 사용 여부, 손절 하락률, 매도 비율, 주문 가능 상태와 최근 신호
- **오류**: `404 account_not_found`

### PUT /api/trading/close-stops/{account_id}/{symbol}

보유 종목의 마감 손절 실주문을 켜거나 끈다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `account_id` | 경로 | string | 필수 | |
| `symbol` | 경로 | string | 필수 | |
| `enabled` | 본문 | boolean | 필수 |  |
| `loss_pct` | 본문 | number, string | 선택 |  |
| `sell_pct` | 본문 | integer | 선택 |  |

- **응답** `200` (성공): 저장한 설정과 최근 주문 상태
- **오류**: `422 invalid_input`, `404 position_not_found`, `409 close_stop_conflict`, `409 close_stop_exiting`, `404 account_not_found`
- 활성화 후의 마감 잔고를 사용한다. 다음 정규장에서 매도 비율을 적용하며 1주 미만은 버린다.

### GET /api/daytrade

실시간 WebSocket 단타 엔진의 마스터 스위치, 연결 상태, 활성 단타 배정 목록, 전략 공통 기준선 감시 현황과 당일 이벤트를 조회한다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `trade_date` | 쿼리 | string | 선택 | |
| `mode` | 쿼리 | string | 선택 | |

- **응답** `200` (성공): `today`, `config`, `session`(`status`, `ws_connected`, `subscribed_count`, `tick_count`, `last_tick_at`, `heartbeat_at`, `active_mode`, `last_error`, `watchlist_state[]`), `summary`, `events[]`, `assignments[]`, `accounts[]`, `versions[]`, `groups[]`
- 단타 전략 배정은 `전략 배정`에서 여러 개를 동시에 켜거나 끌 수 있으며, 데몬이 켜진 모든 단타 배정을 WebSocket으로 동시 감시한다.
- `session.watchlist_state[]`에는 전략별 기준선(`line_label`, `line_krw`), 유효 감시 여부(`actionable`), 이격률과 상태가 들어간다.
- `summary.shadow_day_pnl_krw`는 조회일의 전체 모의 청산 손익을 합한 뒤 원 단위로 반올림한 문자열이다. `summary.shadow_day_exits`는 같은 날의 모의 청산 건수다. 손익이 누락된 청산도 건수에 포함한다. 한 건이라도 손익이 누락되면 합계는 `null`이다. 청산이 없으면 각각 `"0"`과 `0`이다.
- 조회일을 생략하면 요청 시점의 한국 날짜를 쓴다. 당일 모의 집계와 목록은 같은 시점의 기록을 읽는다. 모드 필터와 최근 200건 제한은 목록에만 적용한다. `summary.net_pnl_krw`와 `summary.exits`는 화면에 반환한 기록만 집계한다.

### PUT /api/daytrade/config

실시간 WebSocket 단타 엔진의 실행 스위치, 모드(`shadow` 또는 `live`), 계좌, 전략 버전, 관심 그룹, 예산과 최대 슬롯 수를 저장한다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `enabled` | 본문 | boolean | 필수 |  |
| `mode` | 본문 | string | 필수 |  |
| `account_id` | 본문 | integer | 선택 |  |
| `version_id` | 본문 | integer | 선택 |  |
| `watch_group_id` | 본문 | integer | 선택 |  |
| `budget_krw` | 본문 | number, string | 필수 |  |
| `max_positions` | 본문 | integer | 필수 | 이상 1.0, 이하 10.0 |

- **응답** `200` (성공): 저장한 설정(`DaytradeConfigView`)
- **오류**: `404 account_not_found`, `422 broker_orders_unsupported`, `409 account_disconnected`, `422 invalid_input`, `404 version_not_found`, `409 version_not_passed`, `404 group_not_found`, `422 group_empty`, `422 group_too_large`
- `live` 모드는 정식 백테스트를 통과한(`passed`) 단타 전략 버전만 허용한다.
- 구독 종목 수는 한국투자증권 WebSocket 세션 한도인 40개까지 허용한다.
- 변경 전후 값을 감사 로그에 남긴다.

### GET /api/daytrade/events

지정한 거래일의 단타 돌파 신호, 섀도우 또는 실전 체결, 실측 슬리피지(bp)와 지연 시간(ms) 기록을 최신순으로 조회한다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `trade_date` | 쿼리 | string | 선택 | |
| `mode` | 쿼리 | string | 선택 | |

- **응답** `200` (성공): `trade_date`, `events[]`

## 알림과 기록

### GET /api/audit

감사 로그 관리자만 자신의 기록을 조회한다. 최근 것부터 50건씩 나온다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `group` | 쿼리 | string | 선택 | |
| `before` | 쿼리 | string | 선택 | |

- **응답** `200` (성공): `events[]`(`audit_id`, `occurred_at`, `action`, `outcome`, `target_type`, `target_id`, `account_id`, `account_alias`, `reason_code`, `changes`, `actor`(수행자), `viewer`), `next_before`, `groups[]`
- **오류**: `422 invalid_input`, `403 audit_admin_required`
- 다음 쪽은 `before`에 앞 쪽의 `next_before`를 넣어 묻는다.
- `group`으로 종류를 좁힌다.

### GET /api/audit/{audit_id}

감사 로그 관리자가 기록 한 건을 조회한다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `audit_id` | 경로 | string | 필수 | |

- **응답** `200` (성공): 목록의 항목과 같다
- **오류**: `404 audit_not_found`, `403 audit_admin_required`

### GET /api/notifications

알림 채널과 최근 알림을 조회한다. 서버 작업 실패는 `job_failed`를 구독한 채널에 보낸다.

- **응답** `200` (성공): `channels[]`(`channel_id`, `kind`, `url_hint`, `events`, `enabled`, `created_at`, `last_sent_at`, `last_error`), `kinds[]`, `channel_limit`, `recent[]`
- 웹훅 주소는 다시 나오지 않는다. 끝부분(`url_hint`)만 나온다.

### POST /api/notifications/channels

알림 채널을 더한다. Discord와 Slack의 웹훅 주소만 받는다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `url` | 본문 | string | 필수 | 최대 길이 500 |
| `events` | 본문 | array | 필수 |  |
| `enabled` | 본문 | boolean | 선택 | 기본값 `true` |

- **응답** `201` (만듦): 만든 채널
- **오류**: `422 invalid_webhook`, `409 too_many_channels`, `422 invalid_input`

### PUT /api/notifications/channels/{channel_id}

채널의 알림 종류와 스위치, 주소를 바꾼다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `channel_id` | 경로 | string | 필수 | |
| `url` | 본문 | string | 선택 |  |
| `events` | 본문 | array | 필수 |  |
| `enabled` | 본문 | boolean | 필수 |  |

- **응답** `200` (성공): 바뀐 채널
- **오류**: `422 invalid_webhook`, `404 channel_not_found`, `422 invalid_input`

### DELETE /api/notifications/channels/{channel_id}

채널을 지운다. 보낸 알림의 기록은 남는다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `channel_id` | 경로 | string | 필수 | |

- **응답** `204` (성공, 본문 없음): 본문 없음
- **오류**: `404 channel_not_found`

### POST /api/notifications/channels/{channel_id}/test

지금 시험 글을 한 번 보낸다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `channel_id` | 경로 | string | 필수 | |

- **응답** `200` (성공): `sent`
- **오류**: `502 notification_failed`, `404 channel_not_found`
- 전송이 실패하면 `502 notification_failed`이고 `detail`에 사유가 있다.

### POST /api/notifications/{notification_id}/deliveries

전송에 실패한 알림 한 건을 지금 다시 보낸다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `notification_id` | 경로 | string | 필수 | |

- **응답** `200` (성공): 다시 보낸 알림
- **오류**: `404 notification_not_found`, `409 notification_not_failed`, `409 no_channel_for_kind`, `502 notification_failed`
- `failed` 상태의 알림만 다시 보낸다. 그 종류를 받는 켜진 채널이 없으면 `409 no_channel_for_kind`다.
- 메시지만 다시 간다. 주문, 체결, 원장은 바뀌지 않는다.
- 한 채널에라도 닿으면 `sent`가 된다. 모두 실패하면 `502 notification_failed`이고 알림은 `failed`로 남는다.

### POST /api/notifications/daily-briefing

오늘 실행 중인 전략과 진행 현황 브리핑을 지금 알림 채널로 보낸다.

- **응답** `200` (성공): `notification_id`, `sent_channels`, `text`
- **오류**: `409 no_active_channel`, `502 notification_failed`
- `daily_briefing`을 구독한 켜진 채널로 보낸다. 구독한 채널이 아직 없으면 켜진 모든 채널로 보낸다.
- 켜진 채널이 하나도 없으면 `409 no_active_channel`이다. 모든 채널 전송이 실패하면 `502 notification_failed`다.
- 정기 브리핑은 거래일 장 시작(09:10)과 장 마감(15:35)에 `daily_briefing`을 구독한 채널로 자동 전송된다. 알림은 주문을 내지 않는다.

## 설정

### GET /api/settings/goal

주간 목표 수익률이다.

- **응답** `200` (성공): `weekly_goal_pct`. 목표가 없으면 `null`이다.

### PUT /api/settings/goal

주간 목표 수익률을 정한다. 비워 보내면 목표를 없앤다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `weekly_goal_pct` | 본문 | number | 선택 |  |

- **응답** `200` (성공): 저장한 값
- 대시보드의 이번 주 수익률이 이 값과 비교해 보여 준다.
- 감사 로그에 전후 값이 남는다.

### GET /api/settings/entry-filters

자동매매가 매매 계획을 만들지 않을 조건이다. 지금은 위험 공시 종목 제외 하나다.

- **응답** `200` (성공): `exclude_risk_disclosures`, `risk_words`, `risk_days`, `dart_key`
- 저장한 적이 없으면 `exclude_risk_disclosures`는 `false`다.

### PUT /api/settings/entry-filters

위험 공시 종목 제외를 켜거나 끈다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `exclude_risk_disclosures` | 본문 | boolean | 필수 |  |

- **응답** `200` (성공): `GET /settings/entry-filters`와 같다
- **오류**: `409 dart_key_required`
- 켜면 이 사용자의 배정은 최근 30일 안에 위험 공시가 난 종목에 매매 계획을 만들지 않는다. 그 종목은 `GET /trading/skipped-candidates`에 `risk_disclosure`로 남는다.
- 새 계획에만 걸린다. 이미 있는 계획과 보유 종목은 그대로이고, 주문을 내거나 취소하지 않는다.
- 수집해 둔 공시만 본다. 공시를 아직 읽지 못한 종목은 막지 않는다. 넓은 대상 배정의 후보는 그날 아침에 고른 뒤부터 5분마다 150종목씩 읽는다.
- DART 키를 저장하지 않았으면 켤 수 없다 (`409 dart_key_required`). 끄는 것은 언제나 된다.
- 감사 로그에 전후 값이 남는다.

### GET /api/settings/criteria

백테스트의 통과 기준이다.

- **응답** `200` (성공): `criteria`(지금 적용되는 기준), `defaults`(저장한 기준이 없을 때의 값), `custom`(저장한 기준이 있는지)

### PUT /api/settings/criteria

백테스트의 통과 기준을 저장한다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `min_trades` | 본문 | integer | 필수 | 이상 1.0, 이하 10000.0 |
| `min_return_pct` | 본문 | number | 필수 | 이상 -100.0, 이하 1000.0 |
| `min_profit_factor` | 본문 | number | 필수 | 이상 0.0, 이하 100.0 |
| `max_drawdown_pct` | 본문 | number | 필수 | 초과 0.0, 이하 100.0 |

- **응답** `200` (성공): `GET /settings/criteria`와 같다
- 저장한 뒤에 시작하는 백테스트부터 적용한다. 이미 난 판정은 바뀌지 않는다.
- 실행마다 보낸 기준이 있으면 그 항목은 실행의 값이 이긴다.
- 감사 로그에 바뀐 항목이 남는다.

### DELETE /api/settings/criteria

통과 기준을 코드의 기본값으로 되돌린다.

- **응답** `200` (성공): `GET /settings/criteria`와 같다

### GET /api/settings/service-keys

증권사가 아닌 바깥 서비스와 그 키의 상태, 그리고 고른 AI다. 자료 서비스는 DART, Tavily, Finnhub이고 AI는 Anthropic, OpenAI, Google, 그리고 서버에 로그인된 코딩 에이전트인 Claude Code와 Codex다.

- **응답** `200` (성공): `services[]`(`provider`, `access`, `installed`, `name`, `category`, `purpose`, `configured`, `key_hint`, `verified_at`), `ai`(`provider`, `model`)
- 키는 응답에 나오지 않는다. 가려진 키만 나온다.
- 에이전트(`access`가 `agent`)는 키가 없다. `installed`는 서버에 프로그램이 있는지이고, `configured`는 연결 확인에 한 번 답했는지다. 에이전트의 로그인은 서버의 계정에 있어서 이 서버의 모든 사용자가 같은 로그인을 쓴다.

### PUT /api/settings/service-keys/{provider}

서비스의 키를 저장한다. 그 서비스에 한 번 물어 키가 맞을 때만 저장한다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `provider` | 경로 | string | 필수 | |
| `api_key` | 본문 | string | 필수 | 최소 길이 1, 최대 길이 200 |

- **응답** `200` (성공): 서비스 한 개
- **오류**: `422 no_key_needed`, `404 service_not_found`
- 키의 모양이 틀리면 `key_format`, 서비스가 키를 거절하면 `key_refused`다. `detail`에 서비스의 답이 온다.
- 서비스가 답하지 않거나 하루 호출 수를 넘겼으면 `503`이고 저장하지 않는다. 저장해 둔 키는 그대로 남는다.
- 감사 로그에 남는다. 키는 기록하지 않는다.

### DELETE /api/settings/service-keys/{provider}

저장한 키를 지운다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `provider` | 경로 | string | 필수 | |

- **응답** `204` (성공, 본문 없음): 본문 없음
- **오류**: `404 service_not_found`

### POST /api/settings/service-keys/{provider}/checks

저장한 키로 서비스에 다시 물어 확인한다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `provider` | 경로 | string | 필수 | |

- **응답** `200` (성공): 서비스 한 개
- **오류**: `404 service_not_found`, `404 service_key_not_found`
- 에이전트는 한 낱말을 답하게 해 본다. 답하면 그때부터 연결된 것으로 본다.
- 에이전트가 서버에 없으면 `agent_not_installed`, 로그인이 안 됐거나 답하지 못하면 `agent_failed`, 2분 안에 답이 없으면 `agent_timeout`이다.

### GET /api/settings/service-keys/{provider}/models

저장한 키로 쓸 수 있는 모델을 그 서비스에 물어 온다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `provider` | 경로 | string | 필수 | |

- **응답** `200` (성공): `models[]`: `id`, `name`
- **오류**: `422 not_a_language_model`, `404 service_not_found`, `404 service_key_not_found`
- AI 서비스에만 쓴다. 자료 서비스에 물으면 `not_a_language_model`이다.

### PUT /api/settings/ai

리포트와 판단에 쓸 AI 서비스와 모델을 고른다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `provider` | 본문 | string | 선택 |  |
| `model` | 본문 | string | 선택 |  |

- **응답** `200` (성공): `provider`, `model`
- **오류**: `422 invalid_input`, `422 not_a_language_model`, `404 service_key_not_found`, `404 service_not_found`
- 키를 저장한 서비스와 연결 확인에 답한 에이전트만 고를 수 있다 (`service_key_not_found`).
- 고르면 주간 리포트의 제목과 움직인 까닭을 그 AI가 쓴다. AI에는 수익률, 건수, 이름, 뉴스의 제목과 요약만 보내고 금액은 보내지 않는다.OpenAI와 Gemini는 고를 수 있지만 아직 부르지 않아 서버의 규칙이 쓴다.
- 둘 다 비워 보내면 고른 것을 없앤다.
- 고른 서비스의 키를 지우면 고른 것도 없어진다.

## 상태

### GET /api/health

서버와 데이터베이스의 응답을 확인한다. 로그인 없이 부른다.

- **응답** `200` (성공): `status`
- **오류**: `503 service_unavailable`

## 다시 만드는 방법

```bash
cd backend
PYTHONPATH=. ./run.sh python ../scripts/docgen/api.py "$(git rev-parse --short HEAD)" "../API 정의서.md"
```

경로에 설명이 없거나, 설명에 있는 경로가 코드에 없으면 이 명령이 실패한다. 요청 항목과 오류 코드는 코드에서 읽고, 하는 일과 응답 항목의 글은 `backend/app/apidoc.py`에 있다.

서버를 띄우면 `/api/docs`에서 같은 경로를 바로 불러 볼 수 있다. 그 화면은 응답 항목을 보여 주지 않는다.

## 변경 이력

| 버전 | 날짜 | 내용 |
| --- | --- | --- |
| 1.0 | 2026-12-01 | 처음 작성. 경로 54개. |
| 1.1 | 2026-12-01 | 배정의 대상에 넓은 대상을 더했다. `universe`, `candidates_today`, `candidates_ready`, `wide_symbol_count`, `wide_strategy_keys`, 오류 `wide_not_supported`. |
| 1.2 | 2026-12-01 | Swagger 화면을 열었다. 경로의 글을 `backend/app/apidoc.py`로 옮겨 OpenAPI 문서와 함께 쓴다. 같은 파일의 도우미가 내는 오류도 경로의 오류에 적는다. |
| 1.3 | 2026-12-01 | 설정(주간 목표, 통과 기준, 외부 서비스 키), 회차 기록과 재생, 전략 만들기의 경로 15개를 더했다. 금액이 문자열로 온다는 설명을 숫자로 고쳤다. |
| 1.4 | 2026-12-01 | 외부 서비스에 Tavily, Finnhub, Anthropic, OpenAI, Google을 더했다. 모델 목록(`GET /settings/service-keys/{provider}/models`)과 사용할 AI(`PUT /settings/ai`)를 더했다. |
| 1.5 | 2026-12-01 | 매매일지의 차트(`GET /journal/days/{day}/chart`)를 더했다. |
| 1.6 | 2026-12-01 | 리포트의 경로 4개(`GET`, `POST /reports`, `GET`, `DELETE /reports/{report_id}`)를 더했다. |
| 1.7 | 2026-12-01 | `POST /reports`가 포트폴리오 리포트(`portfolio`)를 받는다. 그 `facts`와 `body`의 항목을 적었다. |
| 1.8 | 2026-12-01 | 키 없이 쓰는 AI(`claude_code`, `codex`)를 더했다. 서비스에 `access`와 `installed`가 생겼고, 주간 리포트의 `facts`에 테마 순위와 보유 종목의 주간 등락이 생겼다. |
| 1.9 | 2026-12-01 | 계획이 되지 않은 후보와 사유(`GET /trading/skipped-candidates`)를 더했다. `DELETE /strategies/{strategy_id}`가 백테스트 실행을 함께 지우고, 오류가 `strategy_assigned`, `strategy_has_plans`, `strategy_built_in`, `backtest_running`으로 나뉘었다. |
| 2.0 | 2026-12-01 | 실패한 알림 다시 보내기(`POST /notifications/{notification_id}/deliveries`), 사후 복기(`POST /journal/days/{day}/reviews`, `DELETE /journal/days/{day}/reviews/{review_id}`), 체결 가격 차이(`GET /trading/execution-prices`)를 더했다. 알림의 종류에 `order_sent`와 `order_cancelled`가 생겼다. 일지의 응답에 `reviews`가 생겼고, 복기가 붙은 일지의 `PUT`은 `journal_reviewed`로 거절한다. |
| 2.1 | 2026-12-02 | 공시 목록(`GET /disclosures`)과 위험 공시 종목 제외(`GET`, `PUT /settings/entry-filters`)를 더했다. 계획이 되지 않은 후보의 사유에 `risk_disclosure`, 알림의 종류에 `risk_disclosure`가 생겼다. 리포트의 `facts`에 테마별 비중, 공시, 움직인 까닭, 뉴스에서 찾은 다음 주 일정이 생겼고 `sources`에 읽은 공시와 뉴스가 온다. |
| 2.2 | 2026-12-02 | 경로 21개를 더해 105개가 됐다. `POST /reports`가 종목 리포트(`stock`, `symbol`)를 받고 `GET /report-checks`가 확인할 조건과 판정을 준다. 설명과 복기 질문의 경로 6개(`/trading/plans/{plan_id}/explanations`, `/trading/days/{day}/explanations`, `/journal/days/{day}/questions`의 `GET`과 `POST`), 증권사 잔고 대조(`GET /trading/reconciliation`), 내 팩터(`POST /factors`, `DELETE /factors/{key}`), 규칙 조합 시험(`/combination-trials`의 경로 4개), 연구 후보와 검증표(`/research-candidates`의 경로 7개)를 더했다. 계좌 설정에 `max_order_pct`, 배정에 `budget_pct`, `budget_applied_krw`, `used_krw`, `available_krw`가 생겼다. 키움 주문 스위치가 꺼져 있으면 키움 계좌의 자동매매를 켤 때 `kiwoom_orders_disabled`로 거절한다. |
| 2.3 | 2026-12-02 | 종목 리포트의 `facts`에 `technical`, `intraday`, `finance`, `peers`, `strategy`, `past`를 더했다. `body`의 `summary`와 `chapters`를 `signals`와 `lines`로 바꿨다. 경로는 그대로다. |
| 2.4 | 2026-12-10 | 설계 때의 인터페이스 정의서를 지웠다. 공통 규칙에 주문의 `status` 값과 키를 가려서 준다는 규칙을 옮겼다. 서버 안의 연동은 아키텍처를, 만들지 않은 화면 API는 TODO를 가리킨다. |
| 2.5 | 2026-12-30 | `GET /dashboard`의 `week`와 `GET /performance`에 계좌별 수익률(`accounts[]`)을 더했다. |
