# API 정의서

웹 화면이 StockPilot 서버에 묻는 API다. 경로마다 요청과 응답, 오류를 적는다. 경로를 찾아볼 때 쓰는 문서다.

| 항목 | 값 |
| --- | --- |
| 문서 버전 | 2.1 |
| 작성일 | 2026-12-02 |
| 기준 커밋 | `40333f4` |
| API 버전 | 버전 표시 없음 (`/api`) |
| 경로의 수 | 84개 |
| 서버 | FastAPI |

이 문서는 실행 중인 코드의 경로 목록에서 만든다. 같은 내용을 서버의 Swagger 화면(`/api/docs`, 로그인 필요)에서 보고 바로 불러 볼 수 있다. 경로를 더하거나 바꾸면 이 문서를 다시 만든다. 설계 단계의 계획은 [인터페이스 정의서](<인터페이스 정의서.md>)에 있고, 이 문서는 지금 실제로 있는 것만 적는다. 증권사에 보내는 호출은 이 문서의 범위가 아니다.

## 공통 규칙

### 주소와 형식

- 모든 경로는 `/api`로 시작한다. 웹과 같은 주소에서 nginx가 서버로 넘긴다.
- 요청과 응답의 본문은 JSON이다.
- 금액과 가격, 수익률, 개수는 JSON 숫자로 온다 (`4428000`). 원 단위의 정수는 정수로, 소수가 있는 값은 실수로 온다.
- 날짜는 `YYYY-MM-DD`, 시각은 시간대가 붙은 ISO 8601이다. 장중 시각은 `HH:MM`이다.
- 번호(`account_id`, `run_id` 등)는 문자열로 온다.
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
| GET | [`/api/positions/{symbol}/history`](#get-apipositionssymbolhistory) | 종목 한 개의 날마다의 보유와 평가손익이다 |
| GET | [`/api/fills`](#get-apifills) | 기간의 체결이다 |
| GET | [`/api/orders/{order_id}`](#get-apiordersorder_id) | 주문 한 건과 그 체결, 실현손익이다 |
| GET | [`/api/dashboard`](#get-apidashboard) | 대시보드를 한 번에 준다 |
| GET | [`/api/journal/days/{day}`](#get-apijournaldaysday) | 하루의 매매일지와 그날의 체결이다 |
| PUT | [`/api/journal/days/{day}`](#put-apijournaldaysday) | 하루의 매매일지를 쓴다 |
| DELETE | [`/api/journal/days/{day}`](#delete-apijournaldaysday) | 하루의 매매일지를 지운다 |
| GET | [`/api/journal/days/{day}/chart`](#get-apijournaldaysdaychart) | 그날 한 종목의 분봉과 그 위에 놓을 내 체결이다 |
| POST | [`/api/journal/days/{day}/reviews`](#post-apijournaldaysdayreviews) | 하루의 일지에 사후 복기를 더한다 |
| DELETE | [`/api/journal/days/{day}/reviews/{review_id}`](#delete-apijournaldaysdayreviewsreview_id) | 사후 복기 한 개를 지운다 |
| GET | [`/api/reports`](#get-apireports) | 리포트의 목록이다 |
| POST | [`/api/reports`](#post-apireports) | 리포트를 요청한다 |
| GET | [`/api/reports/{report_id}`](#get-apireportsreport_id) | 리포트 한 편이다 |
| DELETE | [`/api/reports/{report_id}`](#delete-apireportsreport_id) | 리포트를 지운다 |
| GET | [`/api/stocks`](#get-apistocks) | 이름이나 코드로 종목을 찾는다 |
| GET | [`/api/watch-groups`](#get-apiwatch-groups) | 관심 그룹과 그 종목이다 |
| POST | [`/api/watch-groups`](#post-apiwatch-groups) | 관심 그룹을 만든다 |
| DELETE | [`/api/watch-groups/{group_id}`](#delete-apiwatch-groupsgroup_id) | 관심 그룹을 지운다 |
| POST | [`/api/watch-groups/{group_id}/items`](#post-apiwatch-groupsgroup_iditems) | 그룹에 종목을 넣는다 |
| DELETE | [`/api/watch-groups/{group_id}/items/{symbol}`](#delete-apiwatch-groupsgroup_iditemssymbol) | 그룹에서 종목을 뺀다 |
| GET | [`/api/disclosures`](#get-apidisclosures) | 보유 종목과 관심 종목의 공시다 |
| GET | [`/api/factors`](#get-apifactors) | 팩터 목록과 팩터마다의 가장 최근 측정이다 |
| GET | [`/api/factors/{key}`](#get-apifactorskey) | 팩터 한 개다 |
| GET | [`/api/myfin-rules`](#get-apimyfin-rules) | 참고용으로 옮긴 예전 룰이다 |
| GET | [`/api/strategies`](#get-apistrategies) | 전략과 그 버전, 전략마다의 백테스트 수익률과 실제 수익률이다 |
| POST | [`/api/strategies`](#post-apistrategies) | 팩터 조건을 묶어 내 전략을 만든다 |
| GET | [`/api/strategies/builder`](#get-apistrategiesbuilder) | 전략을 조립할 때 고를 수 있는 팩터와 기본 숫자다 |
| DELETE | [`/api/strategies/{strategy_id}`](#delete-apistrategiesstrategy_id) | 내가 만든 전략을 지운다 |
| POST | [`/api/strategies/{strategy_id}/versions`](#post-apistrategiesstrategy_idversions) | 숫자를 바꾼 새 버전을 만든다 |
| POST | [`/api/backtests`](#post-apibacktests) | 백테스트를 요청한다 |
| GET | [`/api/backtests`](#get-apibacktests) | 백테스트 실행의 목록이다 |
| GET | [`/api/backtests/{run_id}`](#get-apibacktestsrun_id) | 백테스트 실행 한 건과 그 거래다 |
| GET | [`/api/trading/plans`](#get-apitradingplans) | 매매 계획의 기록이다 |
| GET | [`/api/trading/skipped-candidates`](#get-apitradingskipped-candidates) | 후보였지만 매매 계획이 되지 않은 종목과 그 사유다 |
| GET | [`/api/trading/plans/{plan_id}`](#get-apitradingplansplan_id) | 계획 한 건의 판단 기록이다 |
| GET | [`/api/trading/execution-prices`](#get-apitradingexecution-prices) | 자동 주문의 체결가를 판단할 때 본 가격과 견준다 |
| POST | [`/api/trading/plans/{plan_id}/replays`](#post-apitradingplansplan_idreplays) | 계획의 날을 저장된 분봉으로 다시 돌려 실제와 견준다 |
| GET | [`/api/trading`](#get-apitrading) | 자동매매의 상태다 |
| PUT | [`/api/trading/control`](#put-apitradingcontrol) | 모든 자동 주문을 멈추거나, 멈춤을 푼다 |
| PUT | [`/api/accounts/{account_id}/trading`](#put-apiaccountsaccount_idtrading) | 계좌의 자동매매 스위치와 한도를 정한다 |
| POST | [`/api/accounts/{account_id}/trading/stops/{stop_id}/resolution`](#post-apiaccountsaccount_idtradingstopsstop_idresolution) | 사용자가 자동 중지를 확인하고 계좌가 다시 매매하게 한다 |
| GET | [`/api/assignments`](#get-apiassignments) | 전략 배정의 목록이다 |
| POST | [`/api/assignments`](#post-apiassignments) | 전략 버전을 계좌에 배정한다 |
| PUT | [`/api/assignments/{assignment_id}`](#put-apiassignmentsassignment_id) | 배정의 예산, 동시 보유 수, 대상, 스위치를 바꾼다 |
| DELETE | [`/api/assignments/{assignment_id}`](#delete-apiassignmentsassignment_id) | 배정을 지운다 |
| GET | [`/api/audit`](#get-apiaudit) | 사용자의 기록이다 |
| GET | [`/api/audit/{audit_id}`](#get-apiauditaudit_id) | 기록 한 건이다 |
| GET | [`/api/notifications`](#get-apinotifications) | 알림 채널과 최근에 보낸 알림이다 |
| POST | [`/api/notifications/channels`](#post-apinotificationschannels) | 알림 채널을 더한다 |
| PUT | [`/api/notifications/channels/{channel_id}`](#put-apinotificationschannelschannel_id) | 채널의 알림 종류와 스위치, 주소를 바꾼다 |
| DELETE | [`/api/notifications/channels/{channel_id}`](#delete-apinotificationschannelschannel_id) | 채널을 지운다 |
| POST | [`/api/notifications/channels/{channel_id}/test`](#post-apinotificationschannelschannel_idtest) | 지금 시험 글을 한 번 보낸다 |
| POST | [`/api/notifications/{notification_id}/deliveries`](#post-apinotificationsnotification_iddeliveries) | 전송에 실패한 알림 한 건을 지금 다시 보낸다 |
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
| GET | [`/api/health`](#get-apihealth) | 서버가 살아 있는지 묻는다 |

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

- **응답** `201` (만듦): `user_id`, `username`, `role`
- **오류**: `403 signup_closed`, `422 invalid_username`, `422 password_too_short`, `409 username_taken`
- 설정의 가입 방식이 `first_user`이면 사용자가 한 명도 없을 때만 된다.

### POST /api/sessions

로그인한다. 세션 쿠키를 준다. 로그인 없이 부른다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `username` | 본문 | string | 필수 | 최대 길이 64 |
| `password` | 본문 | string | 필수 | 최대 길이 256 |

- **응답** `201` (만듦): `user_id`, `username`, `role`, `viewing`
- **오류**: `401 authentication_failed`
- 틀린 시도가 이어지면 잠시 막는다 (`too_many_attempts`).
- 이름이 틀렸는지 비밀번호가 틀렸는지 구분해 주지 않는다.

### GET /api/sessions/current

지금 로그인한 사람이 누구인지 묻는다.

- **응답** `200` (성공): `user_id`, `username`, `role`(`owner` 또는 `viewer`), `viewing`(조회 전용 계정이 보는 사용자의 이름)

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

종목 한 개의 날마다의 보유와 평가손익이다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `symbol` | 경로 | string | 필수 | |
| `account_ids` | 쿼리 | array | 선택 | |
| `start` | 쿼리 | string | 선택 | |
| `end` | 쿼리 | string | 선택 | |

- **응답** `200` (성공): `symbol`, `name`, `market`, `trading_status`, `is_managed`, `caution`, `first_date`, `last_date`, `days[]`(`date`, `position_qty`, `value_krw`, `valuation_pnl_krw`, `close_price_krw`)
- **오류**: `404 account_not_found`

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

- **응답** `200` (성공): `total`, `buy_amount_krw`, `sell_amount_krw`, `fills[]`(`fill_id`, `order_id`, `account_id`, `account_alias`, `executed_at`, `symbol`, `name`, `side`, `source`, `qty`, `price_krw`, `amount_krw`, `granularity`, `realized_pnl_krw`), `accounts[]`
- **오류**: `422 invalid_period`, `404 account_not_found`

### GET /api/orders/{order_id}

주문 한 건과 그 체결, 실현손익이다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `order_id` | 경로 | string | 필수 | |

- **응답** `200` (성공): `order_id`, `account_id`, `account_alias`, `symbol`, `name`, `side`, `source`, `origin`, `channel`, `status`, `ordered_at`, `order_price_krw`, `order_qty`, `filled_qty`, `avg_fill_price_krw`, `open_qty`, `broker_order_no`, `broker_order_date`, `fills[]`, `realized[]`, `realized_pnl_krw`, `realized_by_day`
- **오류**: `404 order_not_found`

### GET /api/dashboard

대시보드를 한 번에 준다. 자산은 연결한 계좌에서, 체결과 손익은 사용자의 모든 계좌에서 온다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `month` | 쿼리 | string | 선택 | |

- **응답** `200` (성공): `today`, `has_accounts`, `has_connected`, `as_of`, `equity_krw`, `cash_krw`, `stock_value_krw`, `positions[]`, `today_realized_pnl_krw`, `today_sell_count`, `week`(`start`, `base_equity_krw`, `days[]`), `month`, `days[]`, `themes[]`, `recommendations`, `first_month`, `recent_fills[]`
- **오류**: `404 account_not_found`
- `week.days[]`의 `return_pct`는 이체한 돈을 뺀 수익률이다. `net_transfer_krw`와 `profit_krw`가 함께 온다.
- `themes[]`는 그 달의 날마다의 주도 테마다. 09:30까지의 거래대금 순으로 3개까지이고, 최소 거래대금에 못 미치면 빠진다.
- `recommendations`는 아직 `{ready: false, stocks: []}`다.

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

- **응답** `200` (성공): `date`, `symbol`, `name`, `source`, `bars[]`(`time`, `open`, `high`, `low`, `close`, `volume`), `fills[]`(`time`, `side`, `qty`, `price_krw`, `account_alias`)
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

## 리포트

### GET /api/reports

리포트의 목록이다. 최근에 요청한 것이 먼저다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `kind` | 쿼리 | string | 선택 | |
| `limit` | 쿼리 | integer | 선택 | |

- **응답** `200` (성공): `reports[]`
- `kind`로 종류를 좁힌다.
- 10분이 지나도 작성 중인 리포트는 실패로 바꾼다.

### POST /api/reports

리포트를 요청한다. 바로 `202`로 답하고 서버가 뒤에서 쓴다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `kind` | 본문 | string | 필수 |  |
| `week` | 본문 | date | 선택 |  |

- **응답** `202` (받음, 뒤에서 실행): 리포트 한 편. `status`가 `writing`이다
- **오류**: `422 report_kind_not_ready`, `422 week_not_started`
- `weekly`와 `portfolio`가 된다. `stock`은 `report_kind_not_ready`다.
- 주간 리포트는 사용자와 주마다 하나다. 같은 주를 다시 요청하면 같은 리포트를 다시 쓴다.
- 포트폴리오 리포트는 사용자와 날마다 하나다. `week`은 쓰지 않는다. 리밸런싱 제안은 글과 표이고 주문을 내지 않는다.
- 숫자는 서버가 계산한다. AI를 고르지 않았으면 카드의 제목도 서버의 규칙이 쓰고 `writer`가 `rule`이다.
- 지수, 시장 전체의 순매수, 환율, 금리, 미국 지수, 야간선물은 연결된 한국투자 계좌로 읽는다. 읽지 못한 자료는 `facts`에서 `null`이고 그 이름이 `warnings`에 온다.
- Tavily 키가 있으면 주간 리포트가 그 주의 뉴스를 일곱 번까지 검색한다. 많이 움직인 테마와 보유 종목의 이름이 검색어로 나간다. 키가 없으면 검색하지 않고 `warnings`에 `news`가 온다.
- DART 키가 있으면 포트폴리오 리포트가 보유 종목의 공시를 다시 읽는다. 키가 없고 수집해 둔 공시도 없으면 `warnings`에 `disclosures`가 온다.
- 감사 로그에 남는다.

### GET /api/reports/{report_id}

리포트 한 편이다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `report_id` | 경로 | string | 필수 | |

- **응답** `200` (성공): 목록의 항목에 `facts`, `body`, `sources`, `checks`, `warnings`, `writer`, `ai_model`, `error`를 더한 것
- **오류**: `404 report_not_found`
- 주간 리포트의 `facts`에는 `week`, `goal`, `weeks`, `market`, `holdings`, `movers`, `trades`, `plans`, `journal`, `next`가 있다.
- `market.theme_ranks`는 주간 등락이 큰 테마, `market.investor_days`는 요일별 순매수, `holdings`는 보유 종목의 주간 등락, `trades.rows`는 청산한 매매 한 건씩, `next.carry`는 주말의 현금 비중이다. 이 항목들이 생기기 전에 쓴 리포트에는 없다.
- `body.titles`에 카드 여섯 장의 제목(`goal`, `weeks`, `market`, `movers`, `trades`, `next`)이 있다.
- 포트폴리오 리포트의 `facts`에는 `totals`, `holdings`, `versus`, `risk`, `risks`, `correlation`, `liquidity`, `specific`, `equity_days`, `limits`, `rebalance`, `thresholds`, `themes`, `disclosures`가 있다.
- `themes`는 보유 종목의 비중을 테마별로 더한 것이다 (`as_of`, `count`, `rows[]`, `top`, `unmapped`). `rows[]`는 큰 테마부터 12개이고 항목은 `theme_code`, `name`, `weight_pct`, `value_krw`, `stocks[]`다. 한 종목이 여러 테마에 든다. 테마의 구성 종목을 한 번도 읽지 않았으면 `null`이다.
- `disclosures`는 보유 종목의 공시다 (`as_of`, `recent_days`, `risk_days`, `risk_words`, `checked[]`, `unchecked[]`, `recent_count`, `recent[]`, `risk[]`, `by_stock[]`). `recent[]`는 최근 7일의 공시 60건까지, `risk[]`는 최근 30일의 위험 공시다. 항목은 `rcept_no`, `date`, `symbol`, `name`, `report_nm`, `filer_name`, `is_risk`, `risk_words`, `url`이다. 공시를 읽은 보유 종목이 없으면 `null`이다.
- `risk.top_theme_pct`, `risk.top_theme`, `risk.top_theme_drop_krw`는 가장 큰 테마의 비중, 이름, 그 테마가 10% 내릴 때의 손실이다. `specific[]`에는 위험 공시가 난 종목도 들고, 항목에 `states`(거래 상태)와 `risk_disclosures`가 있다.
- 주간 리포트는 Tavily 키가 있을 때 `why`(`note`, `searched[]`, `explained`)와 `next.news_schedule`(`label`, `note`, `news`, `items[]`)이 생기고, `market.theme_ranks`의 테마와 `holdings`의 종목마다 `why`와 `why_sources[]`가 붙는다. `why`는 두 줄까지의 글이고 줄바꿈으로 나뉜다. 까닭을 쓰지 못한 항목은 `null`이다.
- `next.news_schedule.items[]`는 기사에 날짜가 적힌 다음 주 일정이다 (`date`, `label`, `source`). 서버가 계산한 만기일인 `next.schedule`과 따로 둔다. 공식 일정표가 아니다.
- `sources[]`는 읽은 공시와 뉴스다. 공시는 `kind`가 `disclosure`이고 `title`, `url`, `date`, `source`, `symbol`이 있다. 뉴스는 `kind`가 `news`이고 `title`, `url`, `date`, `source`, `about`(무엇을 찾다가 읽었는지), `used`(글의 근거로 쓰였는지)가 있다. 날짜를 읽지 못한 뉴스는 `date`가 `null`이다.
- `warnings`의 `news:`와 `disclosures:` 뒤에는 서비스가 답하지 못한 까닭(`key_refused`, `service_busy`, `service_unavailable`, `empty`)이 온다. `why:no_ai`는 뉴스는 읽었지만 고른 AI가 없어 까닭을 쓰지 못한 것이다. `ai_number:why:이름`은 AI가 받지 않은 숫자를 써서 버린 줄이다.
- 포트폴리오 리포트의 `body`에는 결론(`conclusion`), 요약(`summary`), 리밸런싱의 판정(`verdict`), 위험 여섯 줄(`risks`), 장마다의 글(`chapters`), 점검할 것(`checks`)이 있다.

### DELETE /api/reports/{report_id}

리포트를 지운다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `report_id` | 경로 | string | 필수 | |

- **응답** `204` (성공, 본문 없음): 본문 없음
- **오류**: `404 report_not_found`
- 감사 로그에 남는다.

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
- `items[]`의 `price_krw`는 보유 종목이면 잔고의 현재가, 아니면 수집한 분봉의 마지막 종가다.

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

- **응답** `200` (성공): `factors[]`: `key`, `name`, `group`, `source`, `formula`, `unit`, `kind`(`value` 또는 `condition`), `period`, `available`, `strategies[]`, `stat`
- `stat`은 재지 않은 팩터에서 `null`이다.
- 측정은 연구용 종목에서만 한다.

### GET /api/factors/{key}

팩터 한 개다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `key` | 경로 | string | 필수 | |

- **응답** `200` (성공): 목록의 항목과 같다. `stat`에 `ic`, `ic_ir`, `fifths`, `monthly`, `turnover_pct`, `spread_pct`, `condition`이 있다
- **오류**: `404 factor_not_found`

### GET /api/myfin-rules

참고용으로 옮긴 예전 룰이다. 통과한 것부터 나온다.

- **응답** `200` (성공): `rules[]`: `rule_key`, `name`, `timeframe`, `validation_status`, `description`, `definition`, 검증 숫자, 실제 거래 숫자

### GET /api/strategies

전략과 그 버전, 전략마다의 백테스트 수익률과 실제 수익률이다.

- **응답** `200` (성공): `strategies[]`(`strategy_id`, `key`, `name`, `description`, `backtest`, `real`, `versions[]`), `criteria`, `account`, `supply_filter_from`, `supply_filter_to`, `bar_symbol_count`
- `backtest`는 버전마다 가장 최근에 끝난 실행 가운데 수익률이 가장 높은 것이다. 정식 검증이 연구 실행보다 먼저다.
- `real`은 그 전략의 버전이 만든 닫힌 계획의 합이다. 수수료와 세금을 빼기 전이다.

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

### POST /api/strategies/{strategy_id}/versions

숫자를 바꾼 새 버전을 만든다. 새 버전은 `untested`로 시작한다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `strategy_id` | 경로 | string | 필수 | |
| `params` | 본문 | object | 필수 |  |
| `note` | 본문 | string | 선택 | 최대 길이 200 |

- **응답** `201` (만듦): 만든 버전
- **오류**: `404 strategy_not_found`, `422 invalid_params`, `409 version_exists`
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
- **오류**: `404 version_not_found`, `422 invalid_purpose`, `422 invalid_period`, `404 group_not_found`, `422 invalid_universe`, `422 universe_empty`, `422 invalid_account`, `409 backtest_running`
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

### GET /api/trading

자동매매의 상태다. 전체 정지, 계좌마다의 스위치와 한도, 오늘의 계획이다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `day` | 쿼리 | string | 선택 | |

- **응답** `200` (성공): `halted`, `reason`, `changed_at`, `watcher_seen_at`, `accounts[]`(`account_id`, `account_alias`, `broker`, `connection_status`, `orders_supported`, `auto_enabled`, `max_order_krw`, `daily_loss_limit_krw`, `stop`), `plans[]`
- `plans[]`에는 오늘 만든 계획과, 지난 날에 만들어 아직 열려 있는 스윙 계획이 함께 있다.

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

계좌의 자동매매 스위치와 한도를 정한다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `account_id` | 경로 | string | 필수 | |
| `auto_enabled` | 본문 | boolean | 필수 |  |
| `max_order_krw` | 본문 | number, string | 필수 |  |
| `daily_loss_limit_krw` | 본문 | number, string | 선택 |  |

- **응답** `200` (성공): `GET /trading`의 `accounts[]` 항목과 같다
- **오류**: `422 broker_orders_unsupported`, `409 account_disconnected`, `404 account_not_found`
- 주문을 지원하지 않는 증권사의 계좌는 켤 수 없다.
- 감사 로그에 전후 값이 남는다.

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

- **응답** `200` (성공): `assignments[]`(`universe`, `watch_group_id`, `symbol_count`, `candidates_today`, `candidates_ready`, `plans_today`, `plans_open` 등), `group_limit`(관심 그룹을 건 배정이 보는 종목 수의 상한), `wide_symbol_count`(넓은 대상의 종목 수), `wide_strategy_keys`(넓은 대상으로 돌릴 수 있는 전략)
- `candidates_today`와 `candidates_ready`는 넓은 대상 배정에만 값이 있다. `candidates_ready`가 거짓이면 전 거래일의 일봉이 없어 오늘 후보를 고르지 못한 것이다.

### POST /api/assignments

전략 버전을 계좌에 배정한다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `account_id` | 본문 | string | 필수 |  |
| `version_id` | 본문 | string | 필수 |  |
| `universe` | 본문 | string | 선택 | 기본값 `watch_group` |
| `watch_group_id` | 본문 | string | 선택 |  |
| `budget_krw` | 본문 | number, string | 필수 |  |
| `max_positions` | 본문 | integer | 필수 | 이상 1.0, 이하 10.0 |
| `enabled` | 본문 | boolean | 선택 | 기본값 `true` |

- **응답** `201` (만듦): 만든 배정
- **오류**: `409 assignment_exists`, `404 version_not_found`, `422 version_not_passed`, `422 wide_not_supported`, `404 group_not_found`, `422 group_empty`, `422 group_too_large`, `404 account_not_found`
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
| `max_positions` | 본문 | integer | 필수 | 이상 1.0, 이하 10.0 |
| `enabled` | 본문 | boolean | 선택 | 기본값 `true` |

- **응답** `200` (성공): 바뀐 배정
- **오류**: `422 assignment_fixed`, `404 assignment_not_found`, `404 version_not_found`, `422 version_not_passed`, `422 wide_not_supported`, `404 group_not_found`, `422 group_empty`, `422 group_too_large`, `404 account_not_found`
- 계좌와 버전은 바꿀 수 없다. 다른 버전은 다른 배정이다 (`assignment_fixed`).

### DELETE /api/assignments/{assignment_id}

배정을 지운다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `assignment_id` | 경로 | string | 필수 | |

- **응답** `204` (성공, 본문 없음): 본문 없음
- **오류**: `409 assignment_busy`, `404 assignment_not_found`
- 열려 있는 계획이 있으면 지울 수 없다 (`assignment_busy`).

## 알림과 기록

### GET /api/audit

사용자의 기록이다. 최근 것부터 50건씩 나온다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `group` | 쿼리 | string | 선택 | |
| `before` | 쿼리 | string | 선택 | |

- **응답** `200` (성공): `events[]`(`audit_id`, `occurred_at`, `action`, `outcome`, `target_type`, `target_id`, `account_id`, `account_alias`, `reason_code`, `changes`, `viewer`), `next_before`, `groups[]`
- **오류**: `422 invalid_input`
- 다음 쪽은 `before`에 앞 쪽의 `next_before`를 넣어 묻는다.
- `group`으로 종류를 좁힌다.

### GET /api/audit/{audit_id}

기록 한 건이다.

| 이름 | 위치 | 형식 | 필수 | 제한 |
| --- | --- | --- | --- | --- |
| `audit_id` | 경로 | string | 필수 | |

- **응답** `200` (성공): 목록의 항목과 같다
- **오류**: `404 audit_not_found`

### GET /api/notifications

알림 채널과 최근에 보낸 알림이다.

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

서버가 살아 있는지 묻는다. 로그인 없이 부른다.

- **응답** `200` (성공): `status`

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
