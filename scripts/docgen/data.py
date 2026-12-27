"""Writes 데이터 설계서.md from the models, with the Korean text kept here. Fails when a table or a column has no text."""
import subprocess, sys
from datetime import date
from app.models import Base

GROUPS = [
    ("사용자와 접속", "로그인하는 사람, 그 로그인의 유효 기간, 설정을 바꾼 기록이다.", ["users", "login_sessions", "user_settings", "service_keys", "audit_events"]),
    ("계좌와 잔고", "연결한 증권사 계좌와 그 키, 읽어 온 잔고, 하루 끝의 자산, 입출금이다.", ["accounts", "account_credentials", "broker_tokens", "account_snapshots", "position_snapshots", "account_daily", "position_daily", "cash_flows"]),
    ("주문과 체결 기록", "증권사에 있는 주문과 체결을 그대로 옮긴 기록, 매수와 매도를 짝지은 실현손익, 매매일지다.", ["orders", "fills", "realized_matches", "journal_days", "journal_reviews"]),
    ("종목과 관심종목", "상장 종목의 이름과 상태, 휴장일, 사용자가 묶어 둔 관심 그룹이다.", ["stocks", "market_days", "watch_groups", "watch_items"]),
    ("전략과 백테스트", "전략과 숫자를 고정한 버전, 백테스트 실행과 그 거래, 규칙 조합 시험, 연구 후보와 그 검증표, 사용자가 등록한 팩터, 참고용으로 옮긴 예전 룰이다.",
     ["strategies", "strategy_versions", "backtest_runs", "backtest_trades", "combo_trials", "research_candidates", "candidate_validations", "user_factors", "myfin_rules"]),
    ("자동매매", "스위치와 한도, 전략을 계좌에 건 배정, 비율로 정한 한도, 매매 계획과 그 계획이 내려는 주문, 계획에 일어난 일이다. 실시간 단타 엔진의 설정, 연결 상태, 사건과 손절 모의 매도의 비율도 여기에 있다.",
     ["trading_control", "account_trading_settings", "account_ratio_limits", "account_stops", "strategy_assignments", "assignment_ratio_limits", "trade_candidates", "trade_plans", "trade_plan_skips", "order_intents", "trade_plan_events",
      "daytrade_configs", "daytrade_sessions", "daytrade_events", "daytrade_observations", "paper_stop_ratios"]),
    ("알림", "알림을 보낼 주소와, 보내려고 쌓아 둔 알림이다.", ["notification_channels", "notifications"]),
    ("리포트", "서버가 사용자에게 써 주는 리포트, 종목 리포트가 남긴 확인할 조건, 매매 계획과 하루를 풀어 쓴 설명과 복기 질문이다.", ["reports", "report_checks", "ai_notes"]),
    ("시장 자료와 팩터", "분봉에서 만든 일봉과 증권사에서 받은 연구용 일봉, 팩터의 측정 결과, 수급, 테마와 그 구성 종목, 시장 전체의 지표, 공시다. 사용자와 계좌에 묶이지 않는다.",
     ["daily_bars", "market_daily_bars", "factor_stats", "investor_daily", "supply_snapshots", "intraday_estimates", "intraday_investors", "supply_leaders", "theme_days", "theme_stocks", "theme_stock_days", "open_turnovers", "market_quotes", "market_investor_days", "dart_corps", "disclosures"]),
    ("연구용 DART 재무 자료", "2015년부터 공시한 주요 계정과 주식 수를 접수번호별로 보관한다. 운영 기능은 이 표를 읽지 않는다.",
     ["dart_financials", "dart_shares", "dart_financial_checks", "dart_financial_days"]),
]
TABLES = {
    "users": ("사용자", "로그인하는 사람 한 명이다. 조회 전용 계정도 여기에 있고, `views_user_id`가 보는 대상을 가리킨다.", ["조회 전용 계정(`role`이 `viewer`)은 GET과 로그인, 로그아웃만 할 수 있다."]),
    "login_sessions": ("로그인 세션", "로그인 한 번이다. 쿠키의 값은 저장하지 않고 그 해시만 저장한다.", ["만료 시각이 지났거나 `revoked_at`이 있으면 쓸 수 없다."]),
    "audit_events": ("감사 로그", "로그인, 계좌 연결, 스위치와 한도 변경처럼 되짚어 볼 일을 한 줄씩 남긴다. 고치거나 지우지 않는다.", ["`changes`에 키, 토큰, 비밀번호를 넣지 않는다.", "화면의 종류 필터는 `action`의 점 앞부분으로 거른다."]),
    "accounts": ("계좌", "사용자가 연결한 증권사 계좌 한 개다.", ["같은 사용자가 같은 증권사의 같은 계좌를 두 번 연결할 수 없다.", "계좌번호 전체는 저장하지 않는다. 가려진 번호와, 중복을 막는 `broker_account_key`만 있다."]),
    "account_credentials": ("계좌의 키", "계좌의 증권사 API 키다. 암호화해 저장하고, 연결을 해제하면 행을 지운다.", ["행이 있으면 연결된 계좌다."]),
    "broker_tokens": ("증권사 토큰", "증권사가 발급한 접근 토큰이다. 발급 횟수 제한 때문에 만료될 때까지 다시 쓴다.", []),
    "account_snapshots": ("잔고 스냅숏", "잔고를 한 번 읽은 결과다. 가장 최근 행이 화면의 현재 잔고다.", []),
    "position_snapshots": ("보유 종목 스냅숏", "잔고 스냅숏 한 번에 들어 있던 보유 종목이다.", []),
    "account_daily": ("계좌의 일별 자산", "하루가 끝났을 때의 계좌다. 자산 추이와 이번 주 수익률의 재료다.", ["계좌와 날짜마다 한 행이고, 같은 날 다시 읽으면 고쳐 쓴다."]),
    "position_daily": ("종목의 일별 보유", "하루가 끝났을 때의 보유 종목이다. 종목 한 개의 손익 추이에 쓴다.", []),
    "cash_flows": ("입출금", "매매 없이 계좌에 들어오거나 나간 돈이다. 이체는 수익이 아니므로 수익률에서 빼고, 배당과 이자는 수익으로 남긴다.", ["증권사의 행은 `(account_id, source, broker_ref)`로 한 번만 저장한다.", "직접 적은 행은 `source`가 `manual`이고 `broker_ref`가 없다. 이 행만 지울 수 있다.", "`amount_krw`는 항상 양수이고 방향은 `direction`에 있다."]),
    "orders": ("주문", "증권사에 있는 주문 한 건이다. 사람이 낸 주문과 자동매매가 낸 주문을 함께 담는다.", ["`(account_id, broker_order_date, broker_order_no)`가 유일하다. 같은 주문을 다시 읽으면 고쳐 쓴다.", "`import_key`가 있는 행은 MyFin에서 옮긴 기록이다."]),
    "fills": ("체결", "증권사가 알려 준 체결이다.", ["`granularity`가 `order_total`이면 주문 한 건의 체결 합계이고, `single`이면 개별 체결이다. 지금 있는 행은 모두 `order_total`이다.", "`(account_id, fill_key)`가 유일하다."]),
    "realized_matches": ("실현손익", "판 수량을 그 수량의 매수와 짝지은 한 쌍과 그 손익이다. 달력의 실현손익은 이 표의 합이다.", ["`net_pnl_krw`는 수수료와 세금을 뺀 값이다."]),
    "journal_days": ("매매일지", "사용자가 하루에 쓴 일지다. 총평과 종목별 메모를 화면이 쓴 모양 그대로 `content`에 둔다.", ["사용자와 날짜마다 한 행이다.", "사후 복기가 붙은 일지는 고쳐 쓰지 않는다. 처음 쓴 글을 그대로 둔다."]),
    "journal_reviews": ("사후 복기", "결과를 확인한 뒤에 그날의 일지에 덧붙인 글이다. 일지의 글은 바꾸지 않고, 쓴 시각을 따로 남긴다.", ["일지 하나에 20개까지 붙는다. 복기는 고치지 않고, 지우고 다시 쓴다.", "일지를 지우면 함께 지워진다."]),
    "stocks": ("종목", "상장 종목의 이름과 거래 상태다. 검색과, 주문 직전의 거래정지 확인에 쓴다.", []),
    "market_days": ("개장일", "증권사의 달력이 알려 준 날의 개장 여부다. 달력에 없는 날은 행이 없고, 그런 날은 평일이면 여는 날로 본다.", []),
    "watch_groups": ("관심 그룹", "사용자가 이름을 붙여 묶은 종목 목록이다. 백테스트와 배정의 대상이 된다.", ["한 사용자 안에서 이름이 유일하다."]),
    "watch_items": ("관심 종목", "관심 그룹에 든 종목이다.", []),
    "user_settings": ("사용자 설정", "사용자 한 명이 서비스 전체에 정한 값이다. 주간 목표, 백테스트의 통과 기준, 사용할 AI, 위험 공시 종목 제외가 있다.", ["행은 처음 저장할 때 생긴다. 행이 없으면 목표가 없고 기준은 코드의 기본값이다."]),
    "service_keys": ("외부 서비스 키", "증권사가 아닌 서비스의 키다. 자료 서비스(DART, Tavily, Finnhub)와 AI 서비스(Anthropic, OpenAI, Google)의 키가 있다.", ["키는 암호화해 저장하고 `key_hint`에 마지막 네 글자만 둔다.", "서비스가 키를 받아 준 뒤에만 저장한다."]),
    "strategies": ("전략", "이름이 있는 매매 방식이다. 규칙은 저장소 밖의 모듈에 있고 이 표에는 이름과 설명만 있다.", ["`key`가 코드의 모듈과 이어진다."]),
    "strategy_versions": ("전략 버전", "전략의 숫자를 모두 고정한 것이다. 숫자를 바꾸면 새 버전이고, 새 버전은 자기 검증을 통과해야 한다.", ["`status`는 가장 최근 정식 검증의 판정이다. `passed`인 버전만 배정할 수 있다.", "`params`의 항목은 전략마다 다르다. 코드의 `Params`가 정한다."]),
    "backtest_runs": ("백테스트 실행", "전략 버전을 한 기간에 다시 돌린 한 번이다. 대상 종목, 가상 계좌의 조건, 판정 기준을 함께 남긴다.", ["`purpose`가 `formal`인 실행이 끝나면 그 판정이 버전의 `status`가 된다.", "`universe`에 종목 목록 전체가 들어 있어, 나중에 그룹이 바뀌어도 무엇으로 돌렸는지 남는다."]),
    "backtest_trades": ("백테스트 거래", "백테스트 실행 한 번에서 나온 거래다.", ["`exit_date`가 비어 있으면 산 날에 판 거래다."]),
    "myfin_rules": ("예전 룰", "MyFin의 매매 룰과 그 검증 결과를 참고용으로 옮긴 것이다. 이 표의 행으로는 매매하지 않는다.", []),
    "trading_control": ("전체 정지", "모든 자동 주문 위의 스위치다. 행은 하나다. 정지 중에는 어느 계좌에서도 주문이 나가지 않는다.", ["`watcher_seen_at`은 감시 프로세스가 마지막으로 돈 시각이다. 3분 넘게 멈추면 화면과 알림이 경고한다."]),
    "account_trading_settings": ("계좌의 자동매매 설정", "자동매매가 한 계좌에서 할 수 있는 일이다. 행이 없으면 신규 자동매수를 막는다. 자동매도는 accounts.auto_sell_enabled를 따른다.", []),
    "account_ratio_limits": ("계좌의 비율 한도", "주문 한 건의 최대 금액을 계좌 평가자산의 비율로 정한 값이다. 행이 없으면 `account_trading_settings.max_order_krw`를 쓴다.",
                             ["기준은 가장 최근 잔고 스냅숏의 `equity_krw`다. 주문을 검증할 때마다 다시 계산하고 원 아래는 버린다.", "잔고를 읽은 적이 없거나 평가자산이 0 이하이면 `max_order_krw`를 쓴다.", "비율을 비워 저장하면 행을 지운다."]),
    "assignment_ratio_limits": ("배정의 비율 예산", "배정의 예산을 계좌 평가자산의 비율로 정한 값이다. 행이 없으면 `strategy_assignments.budget_krw`를 쓴다.",
                                ["기준과 계산은 `account_ratio_limits`와 같다.", "매매 계획을 만들 때 계산한 금액을 `trade_plans.budget_krw`에 적는다. 이미 만든 계획의 예산은 바뀌지 않는다.", "비율을 비워 저장하면 행을 지운다. 배정을 지우면 함께 지워진다."]),
    "combo_trials": ("규칙 조합 시험", "진입 규칙의 후보와 청산 규칙의 후보를 모두 짝지어 고른 기간과 확인 기간에서 백테스트한 한 번이다.",
                     ["서버 전체에서 한 번에 한 건만 돈다. API 서버가 다시 뜨면 끝나지 않은 시험은 `failed`가 된다.", "대상 종목은 시험을 요청할 때 `request`에 고정한다.", "조합을 전략으로 등록하면 `results`의 그 조합에 `strategy_id`를 적는다."]),
    "research_candidates": ("연구 후보", "전략이 되기 전에 살펴보는 규칙이다. 출처, 읽은 리비전, 원본 규칙, 국내 시장에 맞게 바꾼 점, 가설을 적는다.",
                            ["한 사용자 안에서 이름이 유일하다.", "새 후보의 `status`는 `open`이다. 검증표에 줄이 하나도 없는 후보는 `adopted`로 바꿀 수 없다.", "전략이나 배정을 가리키지 않는다. 후보를 채택해도 전략이 생기지 않는다."]),
    "candidate_validations": ("연구 후보의 검증표", "검증표의 한 줄이다. 후보를 돌린 백테스트 실행, 같은 기간의 비교 전략 실행, 가설이 성립하지 않은 사례를 잇는다.",
                              ["두 실행은 끝난 실행이고 평가 기간이 같다. API가 줄을 더할 때 확인한다.", "백테스트 실행이 지워지면 `run_id`나 `compare_run_id`가 비워지고 글은 남는다.", "후보를 지우면 함께 지워진다."]),
    "user_factors": ("내 팩터", "사용자가 등록한 팩터다. 정해진 계산식 여섯 개 가운데 하나에 기간과 이름을 붙인다.",
                     ["팩터의 키는 `u.계산식.기간`이다. 예를 들어 `u.roc.7`이다. 키가 계산을 정하므로 전략의 규칙은 이 표를 읽지 않고 계산한다.", "한 사용자 안에서 이름이 유일하고, 계산식과 기간의 짝도 유일하다.", "등록한 팩터는 고치지 않는다. 사용자마다 50개까지 등록한다.", "측정(`factor_stats`)은 하지 않는다."]),
    "ai_notes": ("설명과 복기 질문", "투자자가 읽는 몇 문장이다. 매매 계획 한 건의 설명, 하루의 계획과 건너뛴 후보의 설명, 하루의 복기 질문이 있다. 서버의 규칙이 쓰고, 사용자가 고른 AI가 있으면 AI가 고쳐 쓴다.",
                 ["매매 계획마다 하나, 그 밖의 종류는 사용자와 날짜마다 하나다. 다시 만들면 같은 행을 고쳐 쓴다.", "주문과 계획은 이 표를 읽지 않는다.", "`facts`에는 금액과 계좌가 없다. 한 주의 가격, 수익률, 이름, 시각, 건수만 있다.", "매매 계획을 지우면 그 계획의 설명도 지워진다."]),
    "account_stops": ("계좌의 자동 중지","계좌 하나가 자동으로 멈춘 한 번이다. 사용자가 확인하고 풀 때까지 새 진입을 거절한다.", ["`resolved_at`이 비어 있으면 아직 멈춰 있다."]),
    "strategy_assignments": ("전략 배정", "전략 버전을 계좌에 건 것이다. 예산, 고를 수 있는 종목, 동시에 들 수 있는 종목 수를 정한다.", ["`universe`가 `watch_group`이면 `watch_group_id`의 관심 그룹이 대상이고, `bars_all`이면 분봉이 있는 모든 종목이 대상이다.", "관심 그룹을 지우면 `watch_group_id`가 비고, 그 배정은 계획을 만들지 않는다."]),
    "reports": ("리포트", "리포트 한 편이다. 한 주의 운용, 종목 한 개, 포트폴리오 가운데 하나를 다룬다. 숫자는 서버가 계산해 `facts`에 두고, 제목과 문장은 `body`에 둔다.", ["주간 리포트는 사용자와 주마다 하나다. 같은 주를 다시 요청하면 같은 행을 다시 쓴다.", "종목 리포트는 사용자, 종목, 날짜마다 하나다. 같은 날 다시 요청하면 같은 행을 다시 쓴다.","서버가 읽지 못한 자료는 `facts`에서 비어 있고 그 이름이 `warnings`에 있다.", "10분이 지나도 `writing`인 행은 목록을 읽을 때 `failed`로 바꾼다."]),
    "market_quotes": ("시장 지표", "시장 전체를 읽는 숫자의 하루 종가다. 지수(코스피, 코스닥, 나스닥, S&P500, 필라델피아 반도체), 원/달러 환율, 금리(미국 10년, 국고 3년), 코스피200 야간선물이 있다.", ["한국투자 계좌로 읽는다. 연결된 한국투자 계좌가 없으면 쌓이지 않는다.", "증권사는 야간선물을 가장 최근 밤의 값만 준다. 아침에 읽지 못한 날의 값은 다시 얻을 수 없다."]),
    "market_investor_days": ("시장 전체의 투자자별 매매", "외국인, 기관, 개인이 한 시장에서 하루에 순매수한 금액이다.", ["`investor_daily`는 종목 하나의 값이고, 이 표는 시장 전체의 값이다."]),
    "trade_candidates": ("오늘의 후보", "넓은 대상을 건 배정이 오늘 살 수 있는 종목과, 그 종목이 넘어야 할 가격이다. 아침에 일봉으로 한 번 고른다.", ["후보가 선의 3% 안으로 다가오면 `trade_plans`에 계획이 생긴다. 후보로 남은 종목은 주문을 내지 않는다.", "배정을 지우면 함께 지워진다."]),
    "trade_plans": ("매매 계획", "한 계좌에서 한 종목을 사고파는 시도 한 번이다. 계획은 자기가 산 것만 판다.", ["`(assignment_id, symbol, trade_date)`가 유일하다. 하루에 같은 배정이 같은 종목의 계획을 둘 만들지 않는다.", "`state`는 `waiting`, `entering`, `holding`, `exiting`, `closed` 순으로 간다. 사지 못한 계획은 `waiting`에서 바로 `closed`가 된다.", "계획의 수량과 금액은 증권사가 알려 준 체결로만 바뀐다."]),
    "order_intents": ("주문 의도", "계획이 내려는 주문 한 건이다. 보내기 전에 저장하고, 한 번만 보낸다.", ["`(plan_id, purpose, sequence)`가 유일하다.", "끝나지 않은 주문은 계획과 용도마다 한 건, 계좌의 종목마다 매수 한 건이다. 부분 유일 색인이 두 번째를 거절한다.", "응답 없이 끝난 매수는 다시 보내지 않는다. 매도는 증권사의 주문 목록을 두 번 읽어도 없을 때만 다시 보낸다."]),
    "trade_plan_skips": ("계획이 되지 않은 후보", "배정이 그날 볼 수 있었지만 매매 계획이 생기지 않은 종목과 그 사유다. 계획 생성이 종목을 넘길 때 적는다.",
                         ["`(assignment_id, symbol, trade_date)`가 유일하다. 한 종목에 그날 마지막으로 본 때의 사유 하나가 남는다.", "나중에 계획이 생긴 종목의 행은 지운다. 하루가 끝나면 계획이 되지 않은 후보만 남는다.",
                          "배정을 지워도 행은 남고 `assignment_id`가 비워진다. 전략 버전을 지우면 함께 지워진다.", "이 표는 기록이다. 어떤 종목에 계획을 만들지는 이 표를 읽지 않고 정한다.", "거래일이 90일보다 오래된 행은 수집 타이머가 지운다."]),
    "trade_plan_events": ("계획의 사건", "계획에 일어난 일이다. 상태 변화, 보류된 주문과 그 사유, 체결을 시간순으로 남긴다.", []),
    "daytrade_configs": ("실시간 단타 설정", "사용자 한 명의 실시간 WebSocket 단타 엔진 설정이다. 실행 스위치, 모드, 계좌, 전략 버전, 관심 그룹, 예산, 최대 슬롯 수를 둔다.",
                         ["사용자마다 한 행이다.", "계좌, 전략 버전, 관심 그룹을 지우면 그 열이 비워진다."]),
    "daytrade_sessions": ("실시간 단타 연결 상태", "설정마다 가장 최근의 WebSocket 연결 상태, 받은 틱 수, 종목별 감시 상태다.", ["설정을 지우면 함께 지워진다."]),
    "daytrade_events": ("실시간 단타 사건", "단타 엔진의 돌파 신호, 섀도우 또는 실전 체결, 실측 슬리피지와 지연 시간의 기록이다.", ["설정을 지우면 함께 지워진다."]),
    "daytrade_observations": ("실시간 단타 관찰 기록", "단타 엔진의 관찰 전용 변형(지금은 갭 15분 지킴)이 냈을 가상 진입과 청산이다. 주문을 내지 않고, 섀도우 합계와 실전 주문이 보지 않도록 `daytrade_events`와 따로 둔다.",
                              ["설정 번호를 외래 키 없이 값으로 적는다. 설정이나 배정이 바뀌어도 기록은 남는다.", "재시작 뒤 되살린 보유의 청산은 `restored`가 참이고 손익이 비어 있다."]),
    "paper_stop_ratios": ("손절 모의 매도 비율", "계좌와 종목마다 손절 모의 매도에서 팔 비율이다. 실제 주문은 보내지 않는다.",
                          ["비율을 저장할 때마다 `effective_at`이 다른 행이 쌓인다. 모의 체결 시점에 적용 중인 비율로 계산하고 1주 미만은 버린다.", "행이 없으면 100%다."]),
    "notification_channels": ("알림 채널", "알림을 받을 Discord나 Slack의 웹훅 주소다. 주소를 아는 사람은 누구나 그곳에 글을 쓸 수 있으므로 암호화해 저장한다.", []),
    "notifications": ("알림", "사용자에게 알릴 일이다. 그 일을 일으킨 변경과 같은 트랜잭션에서 저장하고, 전송은 나중에 한다.", ["`dedupe_key`가 같은 알림은 한 번만 저장된다."]),
    "daily_bars": ("일봉", "분봉의 09:00부터 15:30까지를 하루로 묶은 것이다. 팩터 계산의 재료다.", []),
    "market_daily_bars": ("전 종목 연구용 일봉", "키움 `ka10081`에서 받은 수정주가 일봉이다. 검증용 종목은 제외한다.",
                          ["넓은 대상 배정, 리포트와 위험 지표의 일봉은 계속 `daily_bars`에서 읽는다."]),
    "factor_stats": ("팩터 측정", "팩터가 종목을 얼마나 가려냈는지를 연구용 종목에서 잰 결과다. 팩터마다 가장 최근 측정 한 행이다.", ["검증용 종목은 이 측정에 넣지 않는다."]),
    "investor_daily": ("투자자별 매매", "외국인과 기관이 하루에 순매수한 양이다. 장 마감 뒤 증권사가 알려 준 값이다.", []),
    "intraday_estimates": ("종목별 장중 추정", "한국투자 종목별 외인기관 추정가집계(HHPTJ04160200)로 받은 종목 하나의 하루 동안 외국인과 기관의 누적 순매수다. 수급 순위와 같은 추정이다. 증권사가 오늘 것만 주므로 그날 받아 둔다.", ["단위는 주이고 잠정 추정이다."]),
    "intraday_investors": ("기관 세부의 장중 수급", "키움 장중투자자별매매차트(ka10064)로 받은 종목 하나의 하루 동안 투자자별 누적 순매수다. 키움은 오늘 것만 주므로 그날 받아 둔다.", ["값은 증권사의 잠정 추정이고 단위는 백만 원이다.", "기관의 세부만 쓴다. 외국인 값은 한국투자 추정과 방향이 달라 쓰지 않는다."]),
    "supply_snapshots": ("장중 수급", "장중 특정 시각까지 외국인과 기관이 산 양이다. 그 시각에 증권사가 추정한 값이다.", []),
    "supply_leaders": ("수급 주도 종목", "그날 외국인과 기관이 함께 산 종목이다. MyFin이 남긴 기록이다.", []),
    "theme_days": ("테마", "증권사가 매긴 테마 한 개의 하루다. 주도 테마는 저장하지 않는다. 읽을 때 `open_turnovers`로 평소보다 돈이 몰린 테마를 고른다.", []),
    "open_turnovers": ("장 시작 30분 거래대금", "종목 하나의 하루 09:00~09:29 거래대금과 그때의 등락률이다. 주도 테마가 테마의 오늘 30분을 평소 30분과 견줄 때 읽는다.",
                       ["09:30 테마 조회가 현재가 × 누적 거래량으로 먼저 넣고, 16:00 뒤 1분봉의 합으로 바꾼다. 1분봉 값은 09:30 조회 값으로 다시 바뀌지 않는다."]),
    "theme_stocks": ("테마의 구성 종목", "증권사의 테마에 든 종목이다. 09:30과 마감 뒤 테마를 읽을 때마다 그 테마의 구성을 고쳐 쓴다. 11:00 읽기는 고치지 않는다. 포트폴리오 리포트가 보유 종목의 비중을 테마별로 더할 때 읽는다.",
                     ["한 종목이 여러 테마에 든다.", "지금의 구성만 있다. 증권사가 테마에서 뺀 종목의 행은 지운다. 지난 날의 구성은 `theme_stock_days`에 있다."]),
    "theme_stock_days": ("날짜별 테마 구성 종목", "테마를 읽을 때마다 그때 테마에 든 종목을 날짜와 시점별로 남긴다. 연구에서 지난 날의 테마 구성을 그날 알던 대로 쓰려고 둔다.",
                         ["2026-12-21부터 쌓인다. 그 전 날짜의 구성은 없다.", "같은 날의 같은 시점을 다시 읽으면 그 테마의 행을 새 구성으로 바꾼다. 두 번의 읽기가 섞이지 않는다.", "호출이 실패하거나 빈 답이 오면 그 시점에 앞서 저장한 구성을 그대로 둔다. 앞선 저장이 없으면 행이 없다.", "이 표의 저장이 실패해도 `theme_days`와 `theme_stocks`는 저장된다. 실패는 경고 로그에만 남고 다시 읽지 않는다."]),
    "dart_corps": ("DART 회사 코드", "종목 코드와 DART의 회사 코드를 잇는다. DART의 공시 조회가 회사 코드를 요구하기 때문이다. 일주일에 한 번 DART의 회사 목록에서 다시 읽는다.",
                   ["종목 코드가 있는 회사만 둔다. ETF는 없다.", "`checked_at`이 비어 있으면 그 종목의 공시를 읽은 적이 없다."]),
    "dart_financials": ("주요 계정", "다중회사 주요계정 응답에서 연결과 별도를 나눠 계정마다 한 행을 둔다.",
                        ["접수번호가 다른 정정분은 별도 행이다. 접수일 다음 거래일부터 쓴다. 정정 전 원본이 없으면 그 기간의 값은 비워 둔다.",
                         "당기와 누적 금액을 구분한다. 전기와 전전기 비교 수치는 과거 자료로 저장하지 않는다."]),
    "dart_shares": ("주식 수", "사업보고서의 주식 종류마다 발행 주식 수와 자기주식 수, 유통 주식 수를 둔다.",
                    ["합계와 비고는 제외한다. 보통주와 우선주를 합산하지 않는다.", "결산기준일에 소급하지 않고 접수일 다음 거래일부터 쓴다."]),
    "dart_financial_checks": ("회사별 수집 결과", "완료한 조회를 회사별로 기록해 묶음이 바뀌어도 이어 받는다.",
                              ["자료와 조회 결과를 함께 저장한다. 호출 제한과 통신 오류는 완료로 기록하지 않는다.",
                               "재조회하면 마지막 결과와 확인일을 갱신한다. 이미 저장한 접수분은 남는다."]),
    "dart_financial_days": ("연구용 DART 호출 수", "주요 계정과 주식 수의 하루 호출 수를 합산한다.",
                            ["요청 직전에 한 건을 기록한다. 실패한 호출도 포함한다. 공시 수집기의 호출은 포함하지 않는다."]),
    "report_checks": ("리포트의 확인할 조건", "종목 리포트가 나중에 판정하려고 남긴 조건 한 개다. 서버의 규칙이 만들고, 기준일 뒤 `horizon_days`번째 일봉으로 판정한다.",
                      ["리포트와 `key`마다 한 행이다. 같은 날 리포트를 다시 쓰면 조건도 다시 쓴다. 리포트를 지우면 함께 지워진다.", "`void`는 기한에서 14일이 지나도 일봉이나 지수가 없어 판정하지 못한 조건이다. 맞은 비율에 넣지 않는다.",
                       "자동 수집이 `status`가 `pending`이고 `due_on`이 된 행을 찾아 판정한다. 그 조회를 위한 부분 인덱스가 있다."]),
    "disclosures": ("공시", "DART에 접수된 공시 한 건이다. 보유 종목과 관심 종목의 최근 30일을 종목마다 6시간에 한 번 읽어 쌓는다.",
                    ["접수번호가 키다. 같은 공시를 다시 읽어도 한 행이다.", "보고서 이름에 유상증자, 감자, 거래정지, 관리종목, 상장폐지, 횡령, 배임, 불성실공시 가운데 하나가 있으면 위험 공시다.",
                     "`rcept_dt`는 공시가 알려진 날이다. 지난 날을 다시 돌리는 계산은 그날 뒤의 공시를 읽지 않는다.", "원문과 정정 전의 버전은 저장하지 않는다."]),
}
C = {  # column texts shared by tables
    "corp_code": "DART 회사 코드 (8자리)", "bsns_year": "사업연도",
    "reprt_code": "보고서 코드. 사업 `11011`, 반기 `11012`, 1분기 `11013`, 3분기 `11014`",
    "rcept_no": "DART 접수번호 (14자리)", "rcept_dt": "접수번호 앞 8자리에서 읽은 접수일", "collected_at": "처음 저장한 시각",
    "user_id": "소유한 사용자", "account_id": "계좌", "symbol": "종목 코드", "name": "이름", "created_at": "만든 시각", "updated_at": "마지막으로 고친 시각",
    "trade_date": "거래일", "side": "`buy` 또는 `sell`", "qty": "수량", "import_key": "MyFin에서 옮긴 행의 원래 키. 다시 옮겨도 같은 행을 고쳐 쓴다", "broker_raw": "증권사가 준 원래 행",
    "status": "상태", "source": "출처", "as_of": "증권사에서 읽은 시각", "cash_krw": "예수금", "equity_krw": "평가자산", "position_qty": "보유 수량", "avg_price_krw": "평균 매입가",
    "value_krw": "평가금액", "valuation_pnl_krw": "평가손익", "price_krw": "현재가", "version_id": "전략 버전", "stop_pct": "손절 폭 (%)", "trail_pct": "추적 청산 폭 (%)",
    "sort_order": "화면의 순서", "broker_order_no": "증권사의 주문번호", "broker_order_date": "증권사의 주문일", "order_id": "이 행이 가리키는 주문", "foreign_qty": "외국인 순매수 수량",
    "institution_qty": "기관 순매수 수량", "foreign_mkrw": "외국인 순매수 금액 (백만 원)", "institution_mkrw": "기관 순매수 금액 (백만 원)", "slot": "읽은 시각의 이름", "net_pnl_krw": "비용을 뺀 손익",
    "return_pct": "수익률 (%)", "close_krw": "종가", "enabled": "켜져 있는지", "kind": "종류", "reason": "사유", "plan_id": "매매 계획", "hold_days": "산 날 뒤에 더 보유할 수 있는 거래일 수. 0이면 단타",
}
T = {  # texts of one table's column
    "dart_financials.fs_div": "연결 `CFS` 또는 별도 `OFS`",
    "dart_financials.account": "자산총계 `assets`, 부채총계 `liabilities`, 자본총계 `equity`, 매출액 `revenue`, 영업이익 `operating_income`, 당기순이익 `net_income`, 지배주주 귀속 순이익 `owners_income`",
    "dart_financials.account_nm": "DART가 보낸 계정명", "dart_financials.currency": "보고서의 통화 단위",
    "dart_financials.thstrm_dt": "보고서에 적힌 당기일자 또는 기간", "dart_financials.amount": "당기금액. 보고서의 통화 단위로 저장한다",
    "dart_financials.ytd_amount": "당기누적금액. 응답에 없으면 비워 둔다",
    "dart_shares.share_class": "DART가 보낸 주식 종류. 보통주, 우선주 등", "dart_shares.stlm_dt": "결산기준일",
    "dart_shares.issued": "발행 주식 수 (주)", "dart_shares.treasury": "자기주식 수 (주)", "dart_shares.circulating": "유통 주식 수 (주)",
    "dart_financial_checks.kind": "주요 계정 `accounts` 또는 주식 수 `shares`", "dart_financial_checks.checked_on": "마지막 조회일 (한국 시간)",
    "dart_financial_checks.status": "저장 `saved`, 자료 없음 `013`, 묶음 응답에 회사 없음 `missing`, 접수번호 누락 등으로 저장할 행 없음 `skipped`",
    "dart_financial_days.day": "호출일 (한국 시간)", "dart_financial_days.calls": "요청 전에 집계한 호출 수",
    "dart_financial_days.blocked": "DART가 요청 제한 초과(`020`)를 알려 당일 수집을 중단했는지",
    "user_settings.exclude_risk_disclosures": "최근 30일 안에 위험 공시가 난 종목에 매매 계획을 만들지 않을지. 기본은 꺼짐이다",
    "theme_stocks.theme_code": "증권사의 테마 코드", "theme_stocks.symbol": "종목 코드", "theme_stocks.theme_name": "읽을 때의 테마 이름", "theme_stocks.name": "읽을 때의 종목 이름",
    "theme_stocks.seen_on": "이 종목을 테마에서 마지막으로 본 수집의 날짜",
    "theme_stock_days.trade_date": "읽은 거래일", "theme_stock_days.slot": "읽은 시점. `0930`, `1100`, `close`",
    "theme_stock_days.theme_code": "증권사의 테마 코드", "theme_stock_days.symbol": "그 시점에 테마에 든 종목 코드",
    "open_turnovers.trade_date": "거래일", "open_turnovers.symbol": "종목 코드", "open_turnovers.turnover_krw": "09:00~09:29 거래대금 (원)",
    "open_turnovers.change_pct": "09:29의 전 거래일 종가 대비 등락률 (%). 전날 종가를 모르면 비운다", "open_turnovers.source": "`kiwoom_0930` 또는 `minutes`",
    "open_turnovers.read_at": "기록한 시각",
    "dart_corps.symbol": "종목 코드", "dart_corps.corp_code": "DART의 회사 코드 (8자리)", "dart_corps.corp_name": "DART가 적은 회사 이름", "dart_corps.listed_at": "DART의 회사 목록에서 마지막으로 읽은 시각",
    "dart_corps.checked_at": "이 회사의 공시를 마지막으로 읽은 시각. 읽은 적이 없으면 비어 있다",
    "report_checks.check_id": "조건 번호", "report_checks.report_id": "조건을 남긴 리포트", "report_checks.key": "리포트 안에서의 조건 이름. `ma20_5d`, `close_20d`, `kospi_20d`", "report_checks.symbol": "종목 코드",
    "report_checks.kind": "`close_above`(종가가 `threshold_krw`보다 높다), `above_ma`(종가가 `ma_days`일 이동평균보다 높다), `beats_index`(기준일부터의 수익률이 지수보다 높다)",
    "report_checks.threshold_krw": "넘어야 할 가격. `close_above`에만 있다", "report_checks.ma_days": "이동평균의 일수. `above_ma`에만 있다", "report_checks.index_name": "견줄 지수. `beats_index`에만 있다",
    "report_checks.horizon_days": "기준일 뒤 몇 번째 거래일의 일봉으로 판정하는지", "report_checks.made_on": "리포트가 읽은 마지막 일봉의 날", "report_checks.base_close_krw": "기준일의 종가",
    "report_checks.base_index": "기준일의 지수 종가", "report_checks.due_on": "판정할 것으로 보는 날. 평일로 센다. 휴장일이 끼면 판정은 더 늦다", "report_checks.label": "서버의 규칙이 쓴 조건",
    "report_checks.note": "AI가 덧붙인 설명", "report_checks.status": "`pending`, `met`(맞음), `missed`(틀림), `void`(판정하지 못함)", "report_checks.judged_on": "판정에 쓴 일봉의 날",
    "report_checks.judged_at": "판정한 시각", "report_checks.observed_close_krw": "판정한 날의 종가", "report_checks.observed_value": "종가와 견준 값. 넘어야 할 가격, 이동평균, 또는 지수의 수익률(%)이다",
    "report_checks.created_at": "만든 시각",
    "disclosures.rcept_no": "DART의 접수번호 (14자리)", "disclosures.rcept_dt": "DART가 접수한 날", "disclosures.symbol": "종목 코드", "disclosures.corp_name": "DART가 적은 회사 이름",
    "disclosures.report_nm": "보고서 이름. DART가 적은 그대로다", "disclosures.filer_name": "공시를 낸 쪽. 회사이거나 지분을 보고한 주주다", "disclosures.is_risk": "위험 공시인지",
    "disclosures.risk_words": "보고서 이름에서 찾은 위험 낱말. 쉼표로 잇는다. 위험 공시가 아니면 비어 있다", "disclosures.collected_at": "수집한 시각",
    "trade_plan_skips.skip_id": "기록 번호", "trade_plan_skips.account_id": "배정이 걸린 계좌", "trade_plan_skips.assignment_id": "종목을 본 배정. 배정을 지우면 비워진다", "trade_plan_skips.version_id": "배정의 전략 버전",
    "trade_plan_skips.trade_date": "후보였던 날", "trade_plan_skips.symbol": "종목 코드", "trade_plan_skips.name": "종목 이름",
    "trade_plan_skips.reason": "`restricted`(거래정지, 관리종목, 정리매매), `rate_product`(머니마켓, CD금리, KOFR, 초단기채권 같은 금리형 ETF와 ETN), `risk_disclosure`(최근 30일 안에 위험 공시가 났고 사용자가 제외를 켰음),`not_eligible`(전략의 종목 조건에 맞지 않음), `price_break`(가격 기준이 바뀜), `no_history`(일봉이 모자람), `held`(계좌가 이미 보유), `over_limit`(볼 수 있는 수를 넘음), `not_near`(선 근처에 오지 않음), `no_quote`(시세를 읽지 못함)",
    "trade_plan_skips.detail": "사유를 잰 기준. 넘어야 했던 선(`line_krw`)이나 상한(`limit`)", "trade_plan_skips.created_at": "처음 적은 시각", "trade_plan_skips.updated_at": "지금의 사유를 적은 시각",
    "audit_events.audit_id": "기록 번호", "users.user_id": "사용자 번호", "accounts.account_id": "계좌 번호", "accounts.user_id": "소유한 사용자", "trade_plans.plan_id": "계획 번호",
    "account_stops.reason": "멈춘 사유를 적은 글", "trade_plan_events.kind": "`created`, `signal`, `signal_skipped`, `order_accepted`, `order_held`, `order_rejected`, `order_unknown`, `order_found`, `order_not_found`, `filled`, `exit_signal`, `exit_reduced`, `cancel_requested`, `cancel_failed`, `closed`", "theme_days.source": "`kiwoom` 또는 `myfin`",
    "notifications.status": "`pending`, `sent`, `failed`, `skipped`", "accounts.created_at": "연결한 시각", "strategy_assignments.enabled": "이 배정을 쓰는지", "notification_channels.enabled": "이 채널로 보내는지",
    "users.login_name": "로그인 이름", "users.password_hash": "비밀번호의 해시. 비밀번호는 저장하지 않는다", "users.role": "`owner` 또는 `viewer`", "users.views_user_id": "조회 전용 계정이 보는 사용자",
    "login_sessions.session_key_hash": "세션 쿠키 값의 해시", "login_sessions.expires_at": "만료 시각", "login_sessions.revoked_at": "로그아웃한 시각",
    "audit_events.event_key": "행의 고유 키", "audit_events.request_id": "요청을 묶는 키", "audit_events.occurred_at": "일어난 시각", "audit_events.owner_user_id": "이 기록이 속한 사용자",
    "audit_events.actor_type": "`user`, `viewer`, `anonymous`", "audit_events.actor_id": "한 사람의 사용자 번호", "audit_events.account_id": "관련 계좌. 계좌가 지워져도 번호는 남는다",
    "audit_events.action": "한 일. `trading.resume`처럼 종류와 동작을 점으로 잇는다", "audit_events.target_type": "대상의 종류", "audit_events.target_id": "대상의 번호",
    "audit_events.outcome": "`succeeded` 또는 `failed`", "audit_events.reason_code": "실패한 사유의 코드", "audit_events.changes": "바뀐 항목과 전후 값. `{항목: [전, 후]}`",
    "accounts.broker": "`kiwoom` 또는 `kis`", "accounts.environment": "`real` 또는 `paper`", "accounts.broker_account_key": "같은 계좌를 다시 연결하는 것을 막는 키", "accounts.account_number_masked": "가려진 계좌번호",
    "trade_plans.profit_guard": "보유 종목의 수익 보전 단계와 각 단계의 처리 상태",
    "accounts.auto_sell_enabled": "전략 청산과 수익 보전 매도 주문을 허용하는지",
    "accounts.account_alias": "사용자가 붙인 이름", "accounts.connection_status": "`connected`, `disconnected`, `check_failed`", "accounts.sync_status": "`never`, `succeeded`, `failed`",
    "accounts.sync_error": "마지막 잔고 읽기가 실패한 사유", "accounts.last_sync_attempt_at": "마지막으로 잔고를 읽으려 한 시각",
    "account_credentials.secret_ciphertext": "암호화한 키", "account_credentials.key_ref": "암호화에 쓴 키의 이름", "account_credentials.masked_key": "화면에 보이는 가려진 키", "account_credentials.verified_at": "키가 동작하는 것을 확인한 시각",
    "broker_tokens.token_ciphertext": "암호화한 토큰", "broker_tokens.expires_at": "만료 시각",
    "account_snapshots.snapshot_id": "스냅숏 번호", "account_snapshots.buying_power_krw": "매수 가능 금액", "position_snapshots.snapshot_id": "스냅숏", "position_snapshots.sellable_qty": "매도 가능 수량",
    "position_daily.close_price_krw": "그날의 종가",
    "cash_flows.flow_id": "입출금 번호", "cash_flows.flow_date": "돈이 움직인 날", "cash_flows.direction": "`in` 또는 `out`", "cash_flows.category": "`transfer`(이체) 또는 `income`(배당, 이자 등)",
    "cash_flows.amount_krw": "금액. 항상 양수", "cash_flows.remark": "증권사가 적은 내용, 또는 사용자의 메모", "cash_flows.source": "`kiwoom` 또는 `manual`", "cash_flows.broker_ref": "증권사의 거래일과 거래번호",
    "orders.order_id": "주문 번호", "orders.source": "누가 냈는지. `auto`(프로그램), `personal`(사람이 증권사 앱에서), `unknown`", "orders.origin": "어디서 먼저 기록했는지. `myfin`(옮긴 기록), `broker`(증권사 내역에서 찾음), `stockpilot`", "orders.channel": "주문을 낸 매체",
    "orders.status": "`sent`, `acceptance_pending`, `accepted`, `rejected`, `partially_filled`, `filled`, `cancel_pending`, `cancelled`, `expired`(장 마감까지 미체결), `send_failed`(증권사에 닿지 못함)", "orders.ordered_at": "주문 시각", "orders.order_price_krw": "주문 가격", "orders.order_qty": "주문 수량", "orders.filled_qty": "체결된 수량",
    "orders.avg_fill_price_krw": "평균 체결가", "orders.filled_at": "마지막 체결 시각",
    "fills.fill_id": "체결 번호", "fills.fill_key": "같은 체결을 두 번 저장하지 않게 하는 키", "fills.executed_at": "체결 시각", "fills.price_krw": "체결가", "fills.amount_krw": "체결 금액",
    "fills.source": "`auto`, `personal`, `unknown`", "fills.granularity": "`single`(개별 체결) 또는 `order_total`(주문 한 건의 합계)",
    "realized_matches.match_id": "짝 번호", "realized_matches.entry_order_id": "매수 주문", "realized_matches.exit_order_id": "매도 주문", "realized_matches.entry_source": "매수의 출처", "realized_matches.exit_source": "매도의 출처",
    "realized_matches.method": "매매 방식. `auto`, `personal`, `mixed`(매수와 매도의 출처가 다름), `unknown`", "realized_matches.entry_at": "매수 시각", "realized_matches.exit_at": "매도 시각", "realized_matches.entry_price_krw": "매수가",
    "realized_matches.exit_price_krw": "매도가", "realized_matches.gross_pnl_krw": "비용을 빼기 전 손익", "realized_matches.fee_krw": "수수료", "realized_matches.tax_krw": "세금",
    "journal_days.journal_id": "일지 번호", "journal_days.content": "총평, 다음 거래일 계획, 종목별 메모", "journal_days.trades_snapshot": "저장할 때 그날의 체결", "journal_days.status": "`draft` 또는 `saved`",
    "journal_reviews.review_id": "복기 번호", "journal_reviews.journal_id": "복기가 붙은 일지", "journal_reviews.text": "나중에 배운 점. 1자에서 5,000자까지", "journal_reviews.created_at": "복기를 쓴 시각",
    "stocks.market": "`KOSPI` 또는 `KOSDAQ`", "stocks.is_trading": "거래되는 종목인지. 목록에서 사라지면 거짓", "stocks.trading_status": "`normal`, `halted`(거래정지), `delisted`(목록에서 사라짐)", "stocks.is_managed": "관리종목인지",
    "stocks.caution": "증권사가 붙인 주의 표시. 투자주의, 투자경고, 단기과열, 정리매매 등", "stocks.status_checked_at": "거래 상태를 마지막으로 확인한 시각",
    "market_days.day": "날짜", "market_days.is_open": "여는 날인지", "market_days.checked_at": "확인한 시각",
    "watch_groups.group_id": "그룹 번호", "watch_items.group_id": "그룹", "watch_items.memo": "메모", "watch_items.registered_price_krw": "그룹에 넣은 날의 가격", "watch_items.added_at": "넣은 시각",
    "strategies.strategy_id": "전략 번호", "strategies.key": "코드의 모듈을 가리키는 키", "strategies.description": "설명",
    "strategies.archived_at": "보관함에 넣은 시각. 비어 있으면 전략 목록에 있다. 보관 열 셋은 함께 채워지거나 함께 빈다",
    "strategies.archive_category": "보관한 까닭. `no_alpha`(검증에서 우위를 찾지 못함), `superseded`(다른 전략이 같은 일을 함), `other`",
    "strategies.archive_reason": "보관한 근거를 적은 글 (1~2000자). 보관하고 꺼낸 이력은 감사 기록에 있다",
    "strategy_versions.version_id": "버전 번호", "strategy_versions.strategy_id": "전략", "strategy_versions.version_no": "전략 안에서의 순번", "strategy_versions.params": "고정한 숫자들",
    "strategy_versions.note": "메모", "strategy_versions.status": "`untested`, `passed`, `failed`",
    "backtest_runs.run_id": "실행 번호", "backtest_runs.user_id": "실행한 사용자", "backtest_runs.purpose": "`research`(판정만 본다) 또는 `formal`(판정을 버전에 기록한다)",
    "backtest_runs.status": "`queued`, `running`, `succeeded`, `failed`", "backtest_runs.start_date": "기간의 첫날", "backtest_runs.end_date": "기간의 마지막 날",
    "backtest_runs.universe": "대상 종목. `kind`, `name`, `symbols`", "backtest_runs.supply_filter": "수급 주도 종목만 볼지", "backtest_runs.account": "가상 계좌의 예산, 주문 최대 금액, 동시 보유 수, 비용",
    "backtest_runs.criteria": "판정 기준", "backtest_runs.metrics": "거래 수, 수익률, 승률, 손익비, 최대 낙폭, 건너뛴 신호", "backtest_runs.verdict": "`passed` 또는 `failed`",
    "backtest_runs.verdict_detail": "기준마다 잰 값과 통과 여부", "backtest_runs.progress_pct": "진행률", "backtest_runs.error": "실행이 실패한 사유", "backtest_runs.finished_at": "끝난 시각",
    "backtest_trades.run_id": "실행", "backtest_trades.seq": "실행 안에서의 순번", "backtest_trades.trade_date": "산 날", "backtest_trades.signal_at": "신호가 난 시각 (HH:MM)", "backtest_trades.entry_at": "산 시각",
    "backtest_trades.exit_at": "판 시각", "backtest_trades.exit_date": "판 날. 산 날과 같으면 비어 있다", "backtest_trades.entry_price_krw": "매수가", "backtest_trades.exit_price_krw": "매도가",
    "backtest_trades.exit_reason": "`stop`, `trail`, `time`",
    "myfin_rules.rule_key": "룰의 키", "myfin_rules.timeframe": "`DAILY` 또는 `INTRADAY`", "myfin_rules.lifecycle": "MyFin에서의 운용 단계", "myfin_rules.validation_status": "`PASSED`, `FAILED`, `PENDING`",
    "myfin_rules.description": "설명", "myfin_rules.definition": "룰의 조건과 청산", "myfin_rules.sample_size": "검증의 거래 수", "myfin_rules.profit_factor": "손익비", "myfin_rules.mdd_pct": "최대 낙폭 (%)",
    "myfin_rules.avg_return_pct": "거래당 평균 수익률 (%)", "myfin_rules.stress_return_pct": "비용을 높여 잰 수익률 (%)", "myfin_rules.window_start": "검증 기간의 첫날", "myfin_rules.window_end": "검증 기간의 마지막 날",
    "myfin_rules.metrics": "그 밖의 검증 숫자", "myfin_rules.real_trades": "실제 거래 수", "myfin_rules.real_net_pnl_krw": "실제 손익", "myfin_rules.real_avg_return_pct": "실제 거래당 평균 수익률 (%)",
    "trading_control.control_id": "항상 1", "trading_control.halted": "정지 중인지. 처음에는 참", "trading_control.reason": "정지한 사유", "trading_control.changed_at": "마지막으로 바꾼 시각",
    "trading_control.watcher_seen_at": "감시 프로세스가 마지막으로 돈 시각",
    "account_trading_settings.auto_enabled": "이 계좌의 자동매수를 켰는지", "account_trading_settings.max_order_krw": "주문 한 건의 최대 금액", "account_trading_settings.daily_loss_limit_krw": "하루 손실 한도. 비어 있으면 한도가 없다",
    "account_stops.stop_id": "중지 번호", "account_stops.stop_type": "`daily_loss`(하루 손실 한도) 또는 `order_failures`(주문 거절 3회 연속)", "account_stops.occurred_at": "멈춘 시각", "account_stops.resolved_at": "사용자가 푼 시각",
    "reports.report_id": "리포트 번호", "reports.user_id": "리포트의 주인", "reports.kind": "`weekly`(주간 운용), `stock`(종목 분석), `portfolio`(포트폴리오 종합)", "reports.symbol": "종목 리포트의 종목 코드", "reports.period_start": "다룬 기간의 첫날. 주간 리포트는 월요일이다", "reports.period_end": "다룬 기간의 마지막 날", "reports.title": "목록에 보일 제목. 종목 리포트는 종목명, 작성일, 종목분석 순서다", "reports.status": "`writing`(쓰는 중), `done`, `failed`", "reports.facts": "서버가 계산한 숫자. 종류마다 모양이 다르다", "reports.sources": "읽은 공시와 뉴스", "reports.body": "제목과 문장. 주간 리포트는 `titles`에 카드의 제목이 있다", "reports.checks": "나중에 판정할 조건과 그 결과", "reports.warnings": "읽지 못한 자료의 이름", "reports.ai_provider": "문장을 쓴 쪽. `rule`은 서버의 규칙이고, 그 밖에는 AI 서비스의 이름이다", "reports.ai_model": "쓴 AI 모델", "reports.input_tokens": "AI에 보낸 토큰 수", "reports.output_tokens": "AI가 쓴 토큰 수", "reports.error": "실패한 까닭", "reports.created_at": "요청한 시각", "reports.finished_at": "다 쓴 시각", "market_quotes.series": "지표의 이름. `kospi`, `kosdaq`, `nasdaq`, `sox`, `spx`, `usdkrw`, `us10y`, `kr3y`, `night_futures`", "market_quotes.trade_date": "거래일. 야간선물은 그 밤이 따르는 거래일이다", "market_quotes.close": "종가. 금리는 %다", "market_quotes.change_pct": "야간선물에만 있다. 야간 종가를 그날 주간 종가와 견준 값 (%)", "market_quotes.read_at": "읽은 시각", "market_investor_days.market": "`kospi` 또는 `kosdaq`", "market_investor_days.trade_date": "거래일", "market_investor_days.foreign_mkrw": "외국인 순매수 (백만 원)", "market_investor_days.institution_mkrw": "기관 순매수 (백만 원)", "market_investor_days.individual_mkrw": "개인 순매수 (백만 원)", "strategy_assignments.assignment_id": "배정 번호", "user_settings.user_id": "설정의 주인", "user_settings.weekly_goal_pct": "주간 목표 수익률 (%). 비어 있으면 목표가 없다", "user_settings.criteria": "저장한 통과 기준. 비어 있으면 코드의 기본값을 쓴다", "user_settings.updated_at": "마지막으로 바꾼 시각", "user_settings.ai_provider": "리포트와 판단에 쓸 AI 서비스. `anthropic`, `openai`, `google`. 비어 있으면 고르지 않은 것이다", "user_settings.ai_model": "그 서비스의 모델 이름", "service_keys.user_id": "키의 주인", "service_keys.provider": "서비스의 이름표. `dart`, `tavily`, `finnhub`, `anthropic`, `openai`, `google`", "service_keys.secret_ciphertext": "암호화한 키", "service_keys.key_hint": "가려진 키", "service_keys.verified_at": "서비스가 키를 마지막으로 받아 준 시각", "service_keys.created_at": "처음 저장한 시각", "strategies.owner_user_id": "팩터로 조립해 만든 사용자. 코드에 있는 전략은 비어 있다", "strategy_assignments.universe": "`watch_group`, `bars_all`", "trade_candidates.assignment_id": "후보를 고른 배정", "trade_candidates.trade_date": "후보인 날", "trade_candidates.symbol": "종목 코드", "trade_candidates.line_krw": "넘어야 하는 선의 가격", "strategy_assignments.watch_group_id": "대상 관심 그룹", "strategy_assignments.budget_krw": "이 배정이 쓸 수 있는 돈", "strategy_assignments.max_positions": "동시에 들 수 있는 종목 수",
    "trade_plans.assignment_id": "계획을 만든 배정", "trade_plans.state": "`waiting`, `entering`, `holding`, `exiting`, `closed`", "trade_plans.close_reason": "끝난 사유", "trade_plans.budget_krw": "계획을 만들 때의 배정 예산",
    "trade_plans.line_price_krw": "넘어야 하는 선의 가격", "trade_plans.chase_limit_krw": "이 가격을 넘으면 사지 않는다", "trade_plans.exit_time": "마지막 날에 모두 파는 시각", "trade_plans.held_qty": "지금 들고 있는 수량",
    "trade_plans.avg_entry_krw": "평균 매수가", "trade_plans.highest_krw": "산 뒤의 최고가. 추적 청산의 기준", "trade_plans.watched_at": "손절과 추적을 마지막으로 본 분봉의 시작 시각. 다음 판단은 그 뒤의 분봉부터 본다", "trade_plans.bought_krw": "산 금액의 합", "trade_plans.sold_krw": "판 금액의 합", "trade_plans.closed_at": "끝난 시각",
    "order_intents.intent_id": "의도 번호", "order_intents.purpose": "`entry` 또는 `exit`", "order_intents.sequence": "같은 목적 안에서의 순번", "order_intents.limit_price_krw": "지정가", "order_intents.expected_price_krw": "판단할 때 본 가격. 주문을 부른 분의 종가다. 체결가와 견주는 기준이고, 직접 만든 계획의 주문에는 없다",
    "order_intents.status": "`created`(아직 시도 안 함), `held`(확인이 막음, 다시 시도 가능), `sending`(보내는 중), `unknown`(응답 없이 끝남), `accepted`(주문번호 받음), `rejected`, `cancelled`(보내기 전에 거둠), `done`(체결 반영을 마침)", "order_intents.hold_reason": "보류한 사유", "order_intents.absent_count": "접수를 확인 중인 주문이 증권사 목록에 없었던 횟수", "order_intents.broker_ref": "증권사가 준 접수 정보",
    "order_intents.applied_qty": "계획에 반영한 체결 수량", "order_intents.applied_krw": "계획에 반영한 체결 금액", "order_intents.reason": "주문을 낸 까닭. `stop`, `trail`, `time`", "order_intents.cancel_requested_at": "취소를 요청한 시각",
    "order_intents.sent_at": "보낸 시각",
    "daytrade_configs.config_id": "설정 번호", "daytrade_configs.mode": "`shadow` 또는 `live`", "daytrade_configs.watch_group_id": "대상 관심 그룹",
    "daytrade_configs.budget_krw": "엔진이 쓸 수 있는 예산", "daytrade_configs.max_positions": "최대 슬롯 수. 1부터 10까지다",
    "daytrade_sessions.config_id": "설정", "daytrade_sessions.status": "`idle`, `connecting`, `connected`, `reconnecting`, `error`, `stopped`",
    "daytrade_sessions.ws_connected": "WebSocket이 연결돼 있는지", "daytrade_sessions.subscribed_count": "구독한 종목 수", "daytrade_sessions.tick_count": "받은 틱 수",
    "daytrade_sessions.last_tick_at": "마지막 틱을 받은 시각", "daytrade_sessions.heartbeat_at": "엔진이 마지막으로 상태를 적은 시각",
    "daytrade_sessions.active_mode": "지금 도는 모드. `shadow` 또는 `live`", "daytrade_sessions.last_error": "마지막 오류", "daytrade_sessions.watchlist_state": "종목별 감시 상태",
    "daytrade_events.event_id": "사건 번호", "daytrade_events.config_id": "설정", "daytrade_events.mode": "`shadow` 또는 `live`",
    "daytrade_events.event_type": "`signal`, `entry`, `exit`, `skip`, `error`", "daytrade_events.trigger_price_krw": "신호의 기준 가격",
    "daytrade_events.quoted_price_krw": "신호가 났을 때의 시세", "daytrade_events.fill_price_krw": "체결가", "daytrade_events.slippage_bps": "실측 슬리피지 (bp)",
    "daytrade_events.pnl_krw": "손익. `exit`에만 있다", "daytrade_events.return_pct": "수익률 (%). `exit`에만 있다", "daytrade_events.latency_ms": "지연 시간 (ms)",
    "daytrade_observations.observation_id": "관찰 번호", "daytrade_observations.config_id": "단타 설정 번호. 외래 키가 아니다",
    "daytrade_observations.assignment_id": "기록할 때의 배정 번호", "daytrade_observations.version_id": "기록할 때의 전략 버전 번호",
    "daytrade_observations.trade_date": "거래일", "daytrade_observations.variant": "관찰 변형의 이름. 지금은 `gap_hold_15`",
    "daytrade_observations.mode": "기록할 때 엔진의 모드. `shadow` 또는 `live`. 어느 쪽이든 주문은 내지 않는다",
    "daytrade_observations.event_type": "`entry`, `exit`, `skip`", "daytrade_observations.reason": "청산이나 건너뛴 이유",
    "daytrade_observations.signal_at": "돌파 신호의 시각", "daytrade_observations.gap_pct": "시가 갭 (%)", "daytrade_observations.open_krw": "그날 시가",
    "daytrade_observations.hold_low_krw": "첫 15분의 저가", "daytrade_observations.hold_close_krw": "15분째 분봉의 종가",
    "daytrade_observations.trigger_price_krw": "돌파선", "daytrade_observations.quoted_price_krw": "신호가 났을 때의 시세",
    "daytrade_observations.fill_price_krw": "가상 체결가", "daytrade_observations.slippage_bps": "가정한 체결 오차 (bp)",
    "daytrade_observations.qty": "가상 수량", "daytrade_observations.stop_pct": "손절 기준 (%)",
    "daytrade_observations.pnl_krw": "가상 손익. `exit`에만 있다", "daytrade_observations.return_pct": "가상 수익률 (%). `exit`에만 있다",
    "daytrade_observations.restored": "재시작 뒤 되살린 보유의 청산인지",
    "trade_plans.close_stop": "마감 손절의 설정과 처리 상태. 전날 마감에 확정된 계좌 기록으로 다음 장에 판다. 켜지 않은 계획은 비어 있다",
    "order_intents.why": "주문을 낸 이유를 풀어 쓴 글. 주문과 체결 알림에 붙는다",
    "investor_daily.etc_corp_mkrw": "기타법인(자사주 매입과 계열사 등) 순매수 금액 (백만 원). 키움 ka10060으로 채우기 전에는 비어 있다",
    "paper_stop_ratios.effective_at": "이 비율을 적용하기 시작한 시각", "paper_stop_ratios.sell_pct": "손절 신호가 나면 모의로 팔 비율 (%). 1부터 100까지다",
    "trade_plan_events.event_id": "사건 번호", "trade_plan_events.at": "일어난 시각", "trade_plan_events.detail": "사건의 내용",
    "notification_channels.channel_id": "채널 번호", "notification_channels.kind": "`discord` 또는 `slack`", "notification_channels.url_ciphertext": "암호화한 웹훅 주소", "notification_channels.url_hint": "화면에 보이는 주소의 끝부분",
    "notification_channels.events": "이 채널로 보낼 알림의 종류", "notification_channels.last_sent_at": "마지막으로 보낸 시각", "notification_channels.last_error": "마지막 전송이 실패한 사유",
    "notifications.notification_id": "알림 번호", "notifications.account_id": "관련 계좌", "notifications.kind": "`order_sent`, `order_accepted`, `order_rejected`, `filled`, `order_cancelled`, `account_stopped`, `daily_briefing`, `public_offer`, `paper_signal`, `watcher_stalled`, `risk_disclosure`, `job_failed`", "notifications.text": "보낼 글",
    "notifications.dedupe_key": "같은 알림을 한 번만 쌓게 하는 키", "notifications.status": "`pending`, `sent`, `failed`, `skipped`", "notifications.attempts": "보내려 한 횟수", "notifications.sent_at": "보낸 시각", "notifications.error": "실패한 사유",
    "daily_bars.open_krw": "시가", "daily_bars.high_krw": "고가", "daily_bars.low_krw": "저가", "daily_bars.volume": "거래량", "daily_bars.turnover_krw": "거래대금. 분마다 종가에 거래량을 곱해 더한 값",
    "market_daily_bars.open_krw": "시가", "market_daily_bars.high_krw": "고가", "market_daily_bars.low_krw": "저가",
    "market_daily_bars.volume": "거래량 (주)", "market_daily_bars.turnover_krw": "거래대금 (원). 키움이 준 백만 원 단위 값에 1,000,000을 곱한 금액",
    "market_daily_bars.adjusted": "수정주가 적용 여부", "market_daily_bars.read_at": "증권사에서 일봉을 읽어 저장한 시각",
    "factor_stats.factor_key": "팩터의 키", "factor_stats.computed_at": "잰 시각", "factor_stats.start_date": "잰 기간의 첫날", "factor_stats.end_date": "잰 기간의 마지막 날", "factor_stats.symbol_count": "잰 종목 수",
    "factor_stats.day_count": "잰 거래일 수", "factor_stats.horizon_days": "값이 나온 뒤 보유한 거래일 수", "factor_stats.ic": "정보계수의 평균", "factor_stats.ic_ir": "정보계수의 평균을 흔들림으로 나눈 값",
    "factor_stats.fifths": "다섯 묶음의 이후 수익률 (%)", "factor_stats.monthly": "월별 값. `[{month, ic}]`", "factor_stats.turnover_pct": "가장 큰 묶음이 하루 사이에 바뀌는 비율 (%)", "factor_stats.condition": "조건 팩터의 결과. 맞은 횟수와 비율, 맞은 날과 아닌 날의 수익률",
    "intraday_estimates.trade_date": "거래일", "intraday_estimates.symbol": "종목 코드", "intraday_estimates.at": "추정 시각 HHMM. 0930, 1000, 1120, 1320, 1430", "intraday_estimates.foreign_qty": "외국인 누적 순매수(주)", "intraday_estimates.institution_qty": "기관 누적 순매수(주)", "intraday_estimates.read_at": "받은 시각. 15:40 뒤면 그날의 마지막 추정까지 들어 있다",
    "intraday_investors.trade_date": "거래일", "intraday_investors.symbol": "종목 코드", "intraday_investors.at": "추정 시각 HHMM", "intraday_investors.foreign_mkrw": "외국인 누적 순매수(백만 원)", "intraday_investors.institution_mkrw": "기관 누적 순매수(백만 원)", "intraday_investors.trust_mkrw": "투신", "intraday_investors.insurance_mkrw": "보험", "intraday_investors.bank_mkrw": "은행", "intraday_investors.pension_mkrw": "연기금 등", "intraday_investors.corporate_mkrw": "기타법인", "intraday_investors.state_mkrw": "국가", "intraday_investors.read_at": "받은 시각. 15:40 뒤면 그날의 마지막 추정까지 들어 있다",
    "supply_snapshots.slot": "읽은 시각. `0935`, `1005`, `1125`, `1325`, `1435`, `1535`", "supply_snapshots.taken_at": "읽은 시각", "supply_leaders.source": "기록한 곳. 지금은 `myfin:scalp_radar`뿐이다",
    "theme_days.read_at": "증권사에서 수집을 마친 시각. 기존 기록은 비워 둔다",
    "theme_days.slot": "`0930`, `1100`(2026-12-21부터), `close`", "theme_days.theme_code": "증권사의 테마 코드", "theme_days.stock_count": "구성 종목 수", "theme_days.rising_count": "오른 종목 수", "theme_days.falling_count": "내린 종목 수",
    "account_ratio_limits.account_id": "계좌", "account_ratio_limits.max_order_pct": "주문 한 건의 최대 금액이 평가자산에서 차지하는 비율 (%). 0보다 크고 100 이하다",
    "assignment_ratio_limits.assignment_id": "배정", "assignment_ratio_limits.budget_pct": "배정의 예산이 평가자산에서 차지하는 비율 (%). 0보다 크고 100 이하다",
    "combo_trials.trial_id": "시험 번호", "combo_trials.user_id": "요청한 사용자", "combo_trials.status": "`queued`, `running`, `succeeded`, `failed`",
    "combo_trials.request": "요청한 내용. `entries`(진입 규칙의 글), `exits`(`hold_days`), `high_days`, `select`(고른 기간), `check`(확인 기간), `universe`(`kind`, `name`, `symbols`), `account`(가상 계좌)",
    "combo_trials.results": "조합마다 한 항목. `index`, `rules`, `hold_days`, `select`와 `check`(거래 수, 순손익, 수익률, 최대 낙폭, 손익비, 승률), `reason`, `strategy_id`. `reason`은 `select_loss`, `check_loss`, `drawdown`, `few_trades` 가운데 처음 해당하는 것이고 없으면 `null`이다",
    "combo_trials.progress_pct": "진행률 (%)", "combo_trials.error": "실패한 사유", "combo_trials.finished_at": "끝난 시각",
    "research_candidates.candidate_id": "후보 번호", "research_candidates.name": "후보의 이름", "research_candidates.source": "출처. 공개 구현의 주소나 논문, 책의 이름", "research_candidates.revision": "읽은 리비전. 커밋, 판, 날짜",
    "research_candidates.original_rule": "원본의 규칙", "research_candidates.local_changes": "국내 시장에 맞게 바꾼 점", "research_candidates.hypothesis": "검증할 가설",
    "research_candidates.status": "`open`(검토 중), `adopted`(채택), `rejected`(기각)", "research_candidates.decided_at": "채택이나 기각을 기록한 시각. `open`이면 비어 있다",
    "candidate_validations.validation_id": "줄 번호", "candidate_validations.candidate_id": "연구 후보", "candidate_validations.run_id": "후보를 돌린 백테스트 실행. 실행이 지워지면 비워진다",
    "candidate_validations.compare_run_id": "비교 전략의 백테스트 실행. 실행이 지워지면 비워진다", "candidate_validations.counter_example": "가설이 성립하지 않은 사례", "candidate_validations.note": "메모",
    "user_factors.factor_id": "팩터 번호", "user_factors.name": "사용자가 붙인 이름", "user_factors.formula": "계산식. `roc`(수익률), `rsi`(상대강도지수), `ma_gap`(평균과의 거리), `high_near`(고가와의 거리), `vol_ratio`(평균 대비 거래량), `atr`(평균 진폭)",
    "user_factors.period": "계산식의 기간 (거래일). 2부터 120까지다", "user_factors.definition_version": "정의 버전. 지금은 모두 1이다",
    "ai_notes.note_id": "글 번호", "ai_notes.kind": "`plan`(매매 계획의 설명), `trade_day`(하루의 설명), `journal_questions`(복기 질문)", "ai_notes.trade_date": "글이 다루는 날", "ai_notes.plan_id": "설명한 매매 계획. `plan`에만 있다",
    "ai_notes.lines": "문장이나 질문. 읽는 순서다", "ai_notes.facts": "글을 쓸 때 준 사실", "ai_notes.warnings": "AI의 답에서 버린 것. `ai_number:2`는 받지 않은 숫자가 든 둘째 문장을 버렸다는 뜻이다",
    "ai_notes.ai_provider": "글을 쓴 AI 서비스. 규칙이 썼으면 비어 있다", "ai_notes.ai_model": "글을 쓴 모델", "ai_notes.input_tokens": "AI에 보낸 토큰 수", "ai_notes.output_tokens": "AI가 쓴 토큰 수",
    "theme_days.leader_symbol": "수집 당시 테마 내 추정 거래대금 1위 종목 코드",
    "theme_days.leader_name": "같은 회차에 수집한 1위 종목명",
    "theme_days.leader_turnover_krw": "1위 종목의 현재가 × 누적 거래량 (원)",
    "theme_days.leader_change_pct": "1위 종목의 전일 대비 등락률 (%)",
    "theme_days.change_pct": "등락률 (%)","theme_days.period_return_pct": "기간 수익률 (%)", "theme_days.main_stocks": "주요 종목", "theme_days.turnover_krw": "구성 종목의 거래대금 합",
}
TYPES = {"BIGINT": "정수(64비트)", "INTEGER": "정수", "NUMERIC": "수", "TEXT": "문자열", "VARCHAR": "문자열", "DATE": "날짜", "DATETIME": "시각", "BOOLEAN": "참거짓", "JSONB": "JSON", "BLOB": "바이트", "DOUBLE PRECISION": "실수", "DOUBLE_PRECISION": "실수", "FLOAT": "실수"}


def kind(col):
    name = str(col.type).upper()
    if name.startswith(("DATETIME", "TIMESTAMP")):
        return "시각"
    return next((v for k, v in TYPES.items() if name.startswith(k)), name)


def main(commit, head, out):
    tables = {t.name: t for t in Base.metadata.sorted_tables}
    listed = [n for _, _, names in GROUPS for n in names]
    assert sorted(listed) == sorted(tables), set(tables) ^ set(listed)
    lines = ["# 데이터 설계서", "", "StockPilot 서버가 저장하는 자료의 구조다. 표와 열, 표 사이의 관계, 표 밖에 있는 자료를 적는다. 열을 찾아볼 때 쓰는 문서다.", "",
             "| 항목 | 값 |", "| --- | --- |", "| 문서 버전 | 1.10 |", f"| 작성일 | {date.today().isoformat()} |", f"| 기준 커밋 | `{commit}` |", f"| 스키마 버전 (Alembic) | `{head}` |",
             f"| 표의 수 | {len(tables)}개 |", "| 데이터베이스 | PostgreSQL |", "",
             "이 문서는 코드의 모델(`backend/app/models.py`)에서 만든다. 표나 열을 바꾸면 마이그레이션을 만든 뒤 이 문서를 다시 만든다. 이 문서는 지금 실제로 있는 표만 적는다. 설계했지만 만들지 않은 표는 [설계했지만 만들지 않은 표](#설계했지만-만들지-않은-표)에 있다.", "",
             "## 공통 규칙", "",
             "- **시각**은 모두 시간대가 있는 값(`timestamptz`)이고 UTC로 저장한다. 거래일과 장중 시각은 한국 시간으로 판단한다.",
             "- **금액과 가격**은 `numeric`이다. `_krw`는 원, `_mkrw`는 백만 원 단위다. 연구용 DART 계정은 `currency`에 적힌 통화 단위를 쓴다.",
             "- **번호**는 데이터베이스가 매기는 64비트 정수다. 중간에 빈 번호가 있을 수 있다.",
             "- **상태 값**은 문자열이다. 값의 목록은 각 열의 설명에 있다.",
             "- **비밀 값**(증권사 키, 토큰, 웹훅 주소)은 Fernet으로 암호화한 바이트로 저장한다. 비밀번호와 세션 쿠키는 해시만 저장한다.",
             "- **계좌를 지우면** 그 계좌의 잔고, 주문, 체결, 계획이 함께 지워진다. 감사 로그는 남는다.",
             "- **같은 자료를 다시 읽어도 늘지 않게** 증권사의 번호로 유일 제약을 둔다. 주문, 체결, 입출금이 그렇다.", "",
             "## 표의 묶음", "", "| 묶음 | 표 |", "| --- | --- |"]
    for title, _, names in GROUPS:
        lines.append(f"| [{title}](#{title.replace(' ', '-')}) | " + ", ".join(f"`{n}`" for n in names) + " |")
    lines += ["", "## 관계", "", "화살표는 다른 표를 가리키는 열이다. 시장 자료의 표는 다른 표를 가리키지 않는다.", "", "```mermaid", "erDiagram"]
    seen = set()
    for t in tables.values():
        for c in t.columns:
            for f in c.foreign_keys:
                edge = (f.column.table.name, t.name)
                if edge not in seen and edge[0] != edge[1]:
                    seen.add(edge)
                    lines.append(f"    {edge[0]} ||--o{{ {edge[1]} : \"\"")
    lines += ["```", ""]
    for title, intro, names in GROUPS:
        lines += [f"## {title}", "", intro, ""]
        for name in names:
            t = tables[name]
            label, purpose, rules = TABLES[name]
            lines += [f"### {name}", "", f"{label}. {purpose}", "", "| 열 | 형식 | 필수 | 키 | 설명 |", "| --- | --- | --- | --- | --- |"]
            for c in t.columns:
                text = T.get(f"{name}.{c.name}") or C.get(c.name)
                assert text, f"{name}.{c.name}"
                keys = ["PK"] if c.primary_key else []
                keys += [f"FK `{f.column.table.name}`" for f in c.foreign_keys]
                default = c.server_default.arg if c.server_default is not None and hasattr(c.server_default, "arg") else None
                if default is not None and "now" not in str(default):
                    text += f". 기본값 `{default}`"
                lines.append(f"| `{c.name}` | {kind(c)} | {'선택' if c.nullable else '필수'} | {', '.join(keys)} | {text} |")
            extra = []
            for con in t.constraints:
                n = type(con).__name__
                if n == "UniqueConstraint":
                    extra.append("유일: (" + ", ".join(f"`{c.name}`" for c in con.columns) + ")")
                if n == "CheckConstraint":
                    extra.append(f"검사: `{con.sqltext}`")
            for i in t.indexes:
                extra.append("인덱스: (" + ", ".join(f"`{c.name}`" for c in i.columns) + ")")
            lines.append("")
            for row in sorted(extra) + rules:
                lines.append(f"- {row}")
            if extra or rules:
                lines.append("")
    lines += open(sys.path[0] + "/data_tail.md").read().rstrip().split("\n") + [""]
    open(out, "w").write("\n".join(lines))
    print("tables", len(tables), "lines", len(lines))


if __name__ == "__main__":
    main(*sys.argv[1:4])
