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
| `theme_days` | 수집 타이머 | 09:30과 15:45 뒤 |
| `factor_stats` | 명령 (`python -m app.factors`) | 사람이 실행할 때 |
| `backtest_runs`, `backtest_trades` | API 서버, 연구 스크립트 | 백테스트를 요청할 때 |
| `combo_trials` | API 서버 | 규칙 조합 시험을 요청할 때. 조합 하나가 끝날 때마다 진행률을 고쳐 쓴다 |
| `research_candidates`, `candidate_validations`, `user_factors` | API 서버 | 사용자가 화면에서 적거나 등록할 때 |
| `account_ratio_limits`, `assignment_ratio_limits` | API 서버 | 사용자가 계좌 설정이나 배정에 비율을 적어 저장할 때 |
| `report_checks` | API 서버, 수집 타이머 | 종목 리포트를 쓸 때 조건을 넣는다. 판정은 수집 타이머가 돌 때와 리포트나 조건을 읽을 때 한다 |
| `ai_notes` | API 서버 | 사용자가 설명이나 복기 질문을 만들 때 |
| `notifications` | 주문 실행부, 수집 타이머 | 알릴 일이 생긴 그 트랜잭션에서 |

수집 타이머는 `trade_plan_skips`에서 거래일이 90일보다 오래된 행을 지운다.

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
