# API 정의서

웹 화면이 StockPilot 서버에 묻는 API다. 경로마다 요청과 응답, 오류를 적는다. 경로를 찾아볼 때 쓰는 문서다.

| 항목 | 값 |
| --- | --- |
| 문서 버전 | 2.4 |
| 작성일 | {DATE} |
| 기준 커밋 | `{COMMIT}` |
| API 버전 | 버전 표시 없음 (`/api`) |
| 경로의 수 | {COUNT}개 |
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
