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
