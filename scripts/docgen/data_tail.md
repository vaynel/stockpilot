## 데이터베이스 밖의 자료

| 자료 | 위치 | 내용 |
| --- | --- | --- |
| 분봉 | Elasticsearch `myfin-ohlcv-min-YYYYMM` | 종목의 1분봉이다. 필드는 `ticker`, `trade_date`, `bar_time`, `open`, `high`, `low`, `close`, `volume`, `source`다. 문서의 ID는 종목과 시각이라 같은 봉을 다시 넣으면 고쳐 쓴다. 2025년 7월부터 있다. |
| 분봉 캐시 | `/var/cache/stockpilot/bars/<YYYYMM>/<종목>` | Elasticsearch에서 읽은 분봉을 종목과 달로 나눠 둔 파일이다. 백테스트가 같은 달을 다시 읽지 않게 한다. 지워도 다시 만들어진다. |
| 검증용 종목 | `/srv/stockpilot-infra/holdout-symbols.json` | 정식 검증에만 쓰는 266종목이다. 연구 실행과 팩터 측정은 이 종목을 읽지 않는다. |
| 설정 | `/srv/stockpilot-infra/api.env` | 데이터베이스 주소, 암호화 키, 그 밖의 설정이다. git에 올리지 않는다. |
| 백업 | `stockpilot-backup.timer` | 데이터베이스를 정해진 시각에 덤프한다. 절차는 [운영 및 장애 복구 문서](<운영%C2%B7장애 복구서.md>)에 있다. |

분봉은 2026-11-26까지 MyFin이 약 1,000종목을 넣었다. 그 뒤로는 StockPilot이 넣는다. 관심종목은 감시 프로세스가 장중에 넣고, 나머지 종목은 넓은 종목 수집 타이머가 장 마감 뒤에 넣는다. 연결된 한국투자와 키움 계좌를 번갈아 불러 읽고, 두 증권사의 분봉은 같다.

## 자료가 들어오는 길

| 표 | 넣는 곳 | 때 |
| --- | --- | --- |
| `account_snapshots`, `position_snapshots`, `account_daily`, `position_daily` | 수집 타이머 (`app.collect`) | 평일 07:50부터 20:10까지 5분마다 |
| `orders`, `fills`, `realized_matches` | 수집 타이머, 감시 프로세스 | 5분마다, 그리고 자동 주문의 체결을 확인할 때 |
| `cash_flows` | 수집 타이머, 화면 | 18:00 뒤에 하루 한 번 (키움). 한국투자는 사용자가 적는다 |
| `trade_plans`, `order_intents`, `trade_plan_events` | 감시 프로세스 (`app.trading`) | 평일 08:55부터 15:40까지 1분마다 |
| `daily_bars` | 수집 타이머, 넓은 종목 수집 타이머 | 16:00 뒤에 하루 한 번. 넓은 종목의 분봉을 다 읽은 뒤에 한 번 더 |
| `trade_candidates` | 감시 프로세스 | 넓은 대상 배정이 있는 날의 첫 바퀴 |
| `supply_snapshots` | 감시 프로세스 | 하루 6번 |
| `investor_daily` | 수집 타이머 | 18:00 뒤에 하루 한 번 |
| `theme_days`, `theme_stock_days` | 수집 타이머 | 09:30, 11:00, 15:45 뒤 |
| `factor_stats` | 명령 (`python -m app.factors`) | 사람이 실행할 때 |
| `backtest_runs`, `backtest_trades` | API 서버, 연구 스크립트 | 백테스트를 요청할 때 |
| `combo_trials` | API 서버 | 규칙 조합 시험을 요청할 때. 조합 하나가 끝날 때마다 진행률을 고쳐 쓴다 |
| `research_candidates`, `candidate_validations`, `user_factors` | API 서버 | 사용자가 화면에서 적거나 등록할 때 |
| `account_ratio_limits`, `assignment_ratio_limits` | API 서버 | 사용자가 계좌 설정이나 배정에 비율을 적어 저장할 때 |
| `report_checks` | API 서버, 수집 타이머 | 종목 리포트를 쓸 때 조건을 넣는다. 판정은 수집 타이머가 돌 때와 리포트나 조건을 읽을 때 한다 |
| `ai_notes` | API 서버 | 사용자가 설명이나 복기 질문을 만들 때 |
| `notifications` | 주문 실행부, 수집 타이머 | 알릴 일이 생긴 그 트랜잭션에서 |

수집 타이머는 `trade_plan_skips`에서 거래일이 90일보다 오래된 행을 지운다.

## 주문과 체결을 저장하는 규칙

증권사의 주문 한 건은 `orders`의 한 행이다. 사람이 낸 주문과 자동 주문이 같은 표에 있다. 아래 규칙은 `backend/app/sync.py`의 `store_order`와 `backend/app/trading/executor.py`를 따른다. 자동 주문을 보내는 순서와 전송 직전 검증은 [백엔드 설명서의 주문 실행부](<backend/README.md#주문-실행부>)에 있다.

1. **주문은 증권사의 주문번호로 찾는다.** 수집 타이머와 주문 실행부는 모두 `(account_id, broker_order_date, broker_order_no)`로 행을 찾는다. 수집 타이머가 자동 주문을 먼저 읽어도 행은 하나다. 주문 실행부는 접수를 확인하면 그 행과 그 행의 체결에 `source`를 `auto`로 적고, 주문 의도의 `order_id`에 그 행을 적는다.
2. **처음 보는 주문의 출처는 주문 매체로 정한다.** 수집 타이머가 증권사 목록에서 처음 찾은 주문은 `origin`이 `broker`다. 주문 매체(`channel`)가 `REST API`이면 `source`는 `auto`이고, 그 밖에는 `personal`이다.
3. **주문의 상태는 증권사가 준 수량으로 다시 정한다.** 수집 타이머는 주문을 읽을 때마다 아래 순서로 `status`를 정한다.
    - 취소됐고 체결이 없으면 `cancelled`다.
    - 체결 수량이 주문 수량 이상이면 `filled`다.
    - 체결이 있으면 `partially_filled`다. 남은 수량을 취소한 주문도 여기에 든다.
    - 체결이 없고 주문일이 오늘이면 `accepted`, 지난 날이면 `expired`다.
4. **증권사 목록에서 읽은 체결은 주문마다 한 행이다.** 그 행은 `granularity`가 `order_total`이고 `fill_key`가 `증권사:주문일:주문번호:total`이다. 다시 읽으면 같은 행의 수량, 가격, 금액을 고쳐 쓴다. 체결이 없는 주문에는 체결 행이 없다.
5. **같은 주문에 개별 체결이 있으면 합계 행을 세지 않는다.** 체결을 더하는 코드(`app/holding_prices.py`, `app/paper_stop.py`, `app/trading/close_stop.py`, `app/routers/plans.py`)는 같은 주문에 `single` 행이 있으면 그 주문의 `order_total` 행을 건너뛴다.
6. **계획에는 늘어난 체결 수량만 더한다.** `apply_fills`는 접수된 주문 의도와 그 계획의 행을 잠근다. 그리고 주문의 `filled_qty`에서 의도의 `applied_qty`를 뺀 만큼만 계획에 더한다. 같은 체결을 두 번 읽어도 계획의 수량은 한 번만 는다.
7. **감사 로그는 바꾼 행과 같은 트랜잭션에 들어간다.** `app/audit.py`의 `record`는 호출한 쪽의 세션에 행을 더하고 커밋하지 않는다. 계좌 키 교체처럼 실패를 남기는 경로는 실패 행을 커밋한 뒤 오류를 낸다.
8. **계좌 키는 같은 계좌에 닿는 것을 확인한 뒤 바꾼다.** 새 키로 읽은 계좌가 `broker_account_key`와 다르면 `account_mismatch`로 거절하고 이전 키를 둔다. 연결을 끊으면 `account_credentials`와 `broker_tokens`의 행을 지우고, 계좌와 그 기록은 남긴다. 연결을 끊은 계좌만 지울 수 있다.

### 검산 예시

10주 매수 주문이 4주와 1주로 나뉘어 체결되고 남은 5주를 취소했다. 위 규칙으로 저장하면 결과는 아래와 같다.

| 표 | 저장한 행 |
| --- | --- |
| `orders` | 1행. `order_qty`는 10, `filled_qty`는 5, `status`는 `partially_filled`다. |
| `fills` | 1행. `granularity`는 `order_total`, `qty`는 5다. 수집 타이머가 이 주문을 다시 읽어도 행은 늘지 않는다. |

체결 하나하나의 수량(4주와 1주)은 저장하지 않는다. `orders`에는 취소한 수량의 열이 없다.

주문 상세(`GET /orders/{order_id}`)는 아래 조건과 순서로 체결을 읽는다. 주문의 계좌가 로그인한 사용자의 것인지 먼저 확인한다.

```sql
SELECT f.fill_id, f.executed_at, f.qty, f.price_krw, f.granularity
FROM orders AS o
JOIN fills AS f ON f.order_id = o.order_id
WHERE o.account_id = :account_id AND o.order_id = :order_id
ORDER BY f.executed_at;
```

## 조회 경로와 인덱스

자주 읽는 조회와 그 조회가 쓰는 제약이나 인덱스다. 표마다의 인덱스 전체는 위의 표 절에 있다.

| 조회 | 쓰는 제약이나 인덱스 | 설명 |
| --- | --- | --- |
| 같은 자동 주문을 두 번 내지 않기 | `order_intents`의 부분 유일 인덱스 `uq_order_intents_plan_seat`, `uq_order_intents_entry_seat` | 끝나지 않은 주문 의도는 계획과 용도마다 한 건, 계좌의 종목마다 매수 한 건이다. 주문을 보내기 전에 의도를 저장하므로 두 번째 의도가 저장 단계에서 거절된다. |
| 증권사 주문과 대조 | `orders`의 유일 제약 `(account_id, broker_order_date, broker_order_no)` | 주문번호가 한 계좌의 주문일 안에서 유일하다고 본다. 첫 실주문에서 확인할 항목은 [주문 실행부](<backend/README.md#주문-실행부>)에 있다. |
| 같은 체결을 두 번 저장하지 않기 | `fills`의 유일 제약 `(account_id, fill_key)` | 증권사 목록에서 읽은 체결의 키는 주문번호로 만든다. |
| 기간의 체결 목록 (`GET /fills`) | `fills`의 `account_id` 인덱스와 `executed_at` 인덱스 | `executed_at`의 역순, 같으면 `fill_id`의 역순으로 읽는다. 두 열을 묶은 인덱스는 없다. |
| 주문 상세의 체결 | `fills`의 `order_id` 인덱스 | |
| 감사 로그 목록 | 기본 키 `audit_id` | `owner_user_id`로 거르고 `audit_id`의 역순으로 읽는다. `owner_user_id`에는 인덱스가 없다. |

## MyFin에서 옮긴 값

MyFin의 기록을 옮길 때 값을 아래처럼 바꿨다(`backend/app/import_myfin.py`). 옮긴 행은 `import_key`에 출처를 남긴다. 예를 들어 `myfin:orders:123`이다. 직접 만든 행의 `import_key`는 비어 있다.

| 열 | MyFin 값 | StockPilot 값 |
| --- | --- | --- |
| `orders.source`, `fills.source`, `realized_matches.entry_source`, `realized_matches.exit_source` | `MYFIN` | `auto` |
| 같은 열 | `EXTERNAL` | `personal` |
| 같은 열 | 그 밖의 값 | `unknown` |
| `realized_matches.method` | `EXACT_MYFIN`, `EXTERNAL`, `MIXED` | `auto`, `personal`, `mixed`. 그 밖의 값은 `unknown` |
| `orders.status` | `FILLED`, `SUCCESS` | `filled`. 주문 수량보다 적게 체결됐으면 `partially_filled` |
| `orders.status` | `SUBMITTED` | `expired`. MyFin은 그날 끝까지 체결되지 않은 주문을 `SUBMITTED`로 남겼다 |
| `orders.status` | `CANCELED`, `REJECTED`, `ERROR_API` | `cancelled`, `rejected`, `send_failed` |
| `fills.granularity` | `data_quality`가 `BROKER_AGGREGATE` | `order_total`. 그 밖에는 `single` |

## 설계했지만 만들지 않은 표

2026-12-02까지 쓰던 테이블 정의서(v0.4)는 표 37개를 설계했다. 그 가운데 15개는 같은 이름으로 있다. 나머지 22개는 만들지 않았다. 다른 문서에 아래 이름이 나오면 오른쪽 열에서 지금 저장하는 곳을 찾는다.

| 설계한 표 | 지금 |
| --- | --- |
| `account_settings` | `account_trading_settings`. 버전 없이 계좌마다 한 행이고, 바꾼 기록은 `audit_events`에 있다. |
| `market_data_versions` | 없다. 자료의 버전을 남기지 않는다. 분봉은 Elasticsearch에, 일봉은 `daily_bars`에 마지막 값만 있다. |
| `market_outlooks` | 없다. 시장 전망을 저장하지 않는다. |
| `model_settings` | `user_settings`의 `ai_provider`, `ai_model`. 버전이 없다. |
| `decision_sessions` | `trade_plans`. 회차는 계좌와 종목의 매매 계획 한 건이다. |
| `candidates` | `trade_candidates`와 `trade_plan_skips`. 후보의 순위는 저장하지 않는다. |
| `decisions` | 없다. AI 판단이 없다. 계획의 사건은 `trade_plan_events`에, 계획의 설명은 `ai_notes`에 있다. |
| `decision_inputs` | 없다. 판단에 쓴 자료 버전을 남기지 않는다. |
| `replay_runs` | 없다. 재생은 요청마다 다시 계산한다. |
| `strategy_conditions` | `trade_plans`의 `line_price_krw`, `chase_limit_krw`, `stop_pct`, `trail_pct`. |
| `cancel_requests` | `order_intents.cancel_requested_at`. |
| `order_events` | 자동 주문의 사건만 `trade_plan_events`에 있다. 직접 낸 주문의 상태 이력은 없다. |
| `order_timings` | 없다. `order_intents.sent_at`이 보낸 시각이다. |
| `fill_postings` | 없다. 내부 원장을 두지 않고 증권사의 잔고를 읽는다. |
| `fill_events` | 없다. |
| `cash_movements` | `cash_flows`. 이체와 수익(배당, 이자)을 나눈다. |
| `sync_runs` | 없다. `accounts`의 `sync_status`, `sync_error`, `last_sync_attempt_at`이 마지막 결과다. |
| `weekly_targets` | `user_settings.weekly_goal_pct`. 주마다의 행이 아니라 값 하나다. |
| `weekly_results` | 없다. 읽을 때 `account_daily`와 `cash_flows`로 계산한다. |
| `notification_deliveries` | `notifications`. 채널마다가 아니라 알림 한 건이 한 행이다. |
| `watchlist` | `watch_groups`와 `watch_items`. |
| `journal_entries` | `journal_days`. 사용자의 하루에 한 행이다. 사후 복기는 `journal_reviews`에 있다. |

## 다시 만드는 방법

```bash
cd backend
PYTHONPATH=. ./run.sh python ../scripts/docgen/data.py "$(git rev-parse --short HEAD)" "$(./run.sh alembic current | tail -1 | cut -d' ' -f1)" "../데이터 설계서.md"
```

표나 열에 설명이 없으면 이 명령이 실패한다. 설명은 같은 스크립트 안에 있다.

## 변경 이력

| 버전 | 날짜 | 내용 |
| --- | --- | --- |
| 1.0 | 2026-12-01 | 처음 작성. 표 39개. |
| 1.1 | 2026-12-01 | 넓은 대상 배정. `strategy_assignments.universe`와 `trade_candidates`를 더했다. 표 40개. |
| 1.2 | 2026-12-01 | 사용자 설정(`user_settings`), 외부 서비스 키(`service_keys`), 조립한 전략의 주인(`strategies.owner_user_id`)을 더했다. 표 42개. |
| 1.3 | 2026-12-01 | 사용할 AI(`user_settings.ai_provider`, `ai_model`)를 더했다. 외부 서비스 키의 서비스가 여섯 개가 됐다. |
| 1.4 | 2026-12-01 | 리포트(`reports`)를 더했다. 표 43개. |
| 1.5 | 2026-12-01 | 시장 지표(`market_quotes`)와 시장 전체의 투자자별 매매(`market_investor_days`)를 더했다. 표 45개. |
| 1.6 | 2026-12-01 | 계획이 되지 않은 후보와 그 사유(`trade_plan_skips`)를 더했다. 표 46개. |
| 1.7 | 2026-12-01 | 사후 복기(`journal_reviews`)와 주문 의도의 예상가(`order_intents.expected_price_krw`)를 더했다. 알림의 종류에 `order_sent`와 `order_cancelled`가 생겼다. 표 47개. |
| 1.8 | 2026-12-02 | 공시(`disclosures`), DART 회사 코드(`dart_corps`), 테마의 구성 종목(`theme_stocks`)을 더했다. 위험 공시 종목 제외(`user_settings.exclude_risk_disclosures`)와 건너뛴 사유 `risk_disclosure`, 알림의 종류 `risk_disclosure`가 생겼다. 표 50개. |
| 1.9 | 2026-12-02 | 종목 리포트의 확인할 조건(`report_checks`), 설명과 복기 질문(`ai_notes`), 비율 한도(`account_ratio_limits`, `assignment_ratio_limits`), 내 팩터(`user_factors`), 규칙 조합 시험(`combo_trials`), 연구 후보와 검증표(`research_candidates`, `candidate_validations`)를 더했다. 계획이 되지 않은 후보는 90일 동안 보관한다. 표 58개. |
| 1.10 | 2026-12-10 | 테이블 정의서를 이 문서에 합쳤다. 주문과 체결을 저장하는 규칙, 조회 경로와 인덱스, MyFin에서 옮긴 값, 설계했지만 만들지 않은 표를 더했다. 테이블 정의서는 지웠다. 설명이 없어 이 문서를 만들지 못하던 실시간 단타의 표(`daytrade_configs`, `daytrade_sessions`, `daytrade_events`), 손절 모의 매도 비율(`paper_stop_ratios`), 열 세 개(`trade_plans.close_stop`, `order_intents.why`, `investor_daily.etc_corp_mkrw`)의 설명을 더했다. 표 65개. |
