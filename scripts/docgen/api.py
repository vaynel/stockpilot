"""Writes API 정의서.md from the routes of the running code, with the Korean text kept here. Fails when a route has no text."""
import inspect, re, sys
from datetime import date
from app.main import app

GROUPS = [
    ("접속", ["/setup", "/users", "/sessions"]), ("계좌", ["/accounts", "/portfolio", "/positions"]), ("주문과 체결 기록", ["/fills", "/orders", "/dashboard", "/journal"]),
    ("종목과 관심종목", ["/stocks", "/watch-groups"]), ("전략과 백테스트", ["/strategies", "/backtests", "/myfin-rules", "/factors"]),
    ("자동매매", ["/trading", "/assignments"]), ("알림과 기록", ["/notifications", "/audit"]), ("상태", ["/health"]),
]
# (what it does, what it answers with, notes)
R = {
    "GET /setup": ("로그인 화면이 가입을 받아도 되는지 묻는다. 로그인 없이 부른다.", "`signup_open`", []),
    "POST /users": ("사용자를 만들고 바로 로그인시킨다. 로그인 없이 부른다.", "`user_id`, `username`, `role`", ["설정의 가입 방식이 `first_user`이면 사용자가 한 명도 없을 때만 된다."]),
    "POST /sessions": ("로그인한다. 세션 쿠키를 준다. 로그인 없이 부른다.", "`user_id`, `username`, `role`, `viewing`", ["틀린 시도가 이어지면 잠시 막는다 (`too_many_attempts`).", "이름이 틀렸는지 비밀번호가 틀렸는지 구분해 주지 않는다."]),
    "GET /sessions/current": ("지금 로그인한 사람이 누구인지 묻는다.", "`user_id`, `username`, `role`(`owner` 또는 `viewer`), `viewing`(조회 전용 계정이 보는 사용자의 이름)", []),
    "DELETE /sessions/current": ("로그아웃한다. 세션을 끝내고 쿠키를 지운다.", "본문 없음", ["조회 전용 계정도 부를 수 있다."]),
    "GET /accounts": ("연결한 계좌의 목록이다.", "`accounts[]`: `account_id`, `account_alias`, `broker`, `environment`, `account_number_masked`, `masked_key`, `connection_status`, `verified_at`, `sync_status`, `sync_error`, `last_successful_sync_at`, `auto_enabled`", []),
    "POST /accounts": ("증권사 계좌를 연결한다. 키로 조회만 하는 호출을 먼저 해 보고, 실패하면 아무것도 저장하지 않는다.", "계좌 상세와 같다", ["키와 비밀 값은 응답에 다시 나오지 않는다. 가려진 키만 나온다.", "증권사가 거절하면 `broker_auth_failed`, 닿지 않으면 `broker_unavailable`이다."]),
    "GET /accounts/{account_id}": ("계좌 한 개와 가장 최근 잔고다.", "목록의 항목에 `as_of`, `cash_krw`, `equity_krw`, `buying_power_krw`, `positions[]`(`symbol`, `name`, `position_qty`, `sellable_qty`, `avg_price_krw`, `price_krw`, `value_krw`, `valuation_pnl_krw`)를 더한 것", []),
    "DELETE /accounts/{account_id}": ("계좌와 그 기록을 지운다. 연결을 해제한 계좌만 지울 수 있다.", "본문 없음", []),
    "PUT /accounts/{account_id}/credentials/current": ("계좌의 키를 바꾼다. 새 키가 같은 계좌에 닿아야 하고, 아니면 예전 연결이 그대로 남는다.", "계좌 상세와 같다", []),
    "DELETE /accounts/{account_id}/credentials/current": ("연결을 해제한다. 키와 토큰을 지우고 기록은 남긴다.", "계좌 상세와 같다", []),
    "POST /accounts/{account_id}/connection-checks": ("저장한 키로 잔고를 한 번 읽어 연결을 확인한다. 주문은 내지 않는다.", "계좌 상세와 같다", []),
    "POST /accounts/{account_id}/sync-runs": ("잔고를 다시 읽는다. 요청 안에서 끝나므로 응답이 곧 결과다.", "계좌 상세와 같다", []),
    "GET /accounts/{account_id}/cash-flows": ("계좌의 입출금 기록이다. 최근 200건이다.", "`collected`(증권사가 내역을 주는지), `cash_flows[]`: `flow_id`, `flow_date`, `direction`, `category`, `amount_krw`, `remark`, `source`", []),
    "POST /accounts/{account_id}/cash-flows": ("이체를 직접 적는다. 증권사가 입출금 내역을 주지 않는 계좌에 쓴다.", "만든 행", ["만든 행의 `category`는 항상 `transfer`이고 `source`는 `manual`이다.", "감사 로그에 남는다."]),
    "DELETE /accounts/{account_id}/cash-flows/{flow_id}": ("직접 적은 행을 지운다.", "본문 없음", ["증권사에서 읽은 행은 지울 수 없다 (`cash_flow_from_broker`). 다음에 읽으면 다시 생기기 때문이다."]),
    "PUT /accounts/{account_id}/trading": ("계좌의 자동매매 스위치와 한도를 정한다.", "`GET /trading`의 `accounts[]` 항목과 같다", ["주문을 지원하지 않는 증권사의 계좌는 켤 수 없다.", "감사 로그에 전후 값이 남는다."]),
    "POST /accounts/{account_id}/trading/stops/{stop_id}/resolution": ("사용자가 자동 중지를 확인하고 계좌가 다시 매매하게 한다.", "`GET /trading`의 `accounts[]` 항목과 같다", []),
    "GET /portfolio": ("고른 계좌들의 보유 종목을 종목별로 합친다. `account_ids`가 없으면 모든 계좌다.", "`as_of`, `cash_krw`, `equity_krw`, `buying_power_krw`, `positions[]`(`symbol`, `name`, `position_qty`, `sellable_qty`, `cost_krw`, `avg_price_krw`, `price_krw`, `value_krw`, `valuation_pnl_krw`, `lots`, `trading_status`, `is_managed`, `caution`), `accounts[]`", []),
    "GET /positions/{symbol}/history": ("종목 한 개의 날마다의 보유와 평가손익이다.", "`symbol`, `name`, `market`, `trading_status`, `is_managed`, `caution`, `first_date`, `last_date`, `days[]`(`date`, `position_qty`, `value_krw`, `valuation_pnl_krw`, `close_price_krw`)", []),
    "GET /fills": ("기간의 체결이다. 최근 것부터 나온다. 기간은 한국 날짜로 양 끝을 포함한다.", "`total`, `buy_amount_krw`, `sell_amount_krw`, `fills[]`(`fill_id`, `order_id`, `account_id`, `account_alias`, `executed_at`, `symbol`, `name`, `side`, `source`, `qty`, `price_krw`, `amount_krw`, `granularity`, `realized_pnl_krw`), `accounts[]`", []),
    "GET /orders/{order_id}": ("주문 한 건과 그 체결, 실현손익이다.", "`order_id`, `account_id`, `account_alias`, `symbol`, `name`, `side`, `source`, `origin`, `channel`, `status`, `ordered_at`, `order_price_krw`, `order_qty`, `filled_qty`, `avg_fill_price_krw`, `open_qty`, `broker_order_no`, `broker_order_date`, `fills[]`, `realized[]`, `realized_pnl_krw`, `realized_by_day`", []),
    "GET /dashboard": ("대시보드를 한 번에 준다. 자산은 연결한 계좌에서, 체결과 손익은 사용자의 모든 계좌에서 온다.", "`today`, `has_accounts`, `has_connected`, `as_of`, `equity_krw`, `cash_krw`, `stock_value_krw`, `positions[]`, `today_realized_pnl_krw`, `today_sell_count`, `week`(`start`, `base_equity_krw`, `days[]`), `month`, `days[]`, `themes[]`, `recommendations`, `first_month`, `recent_fills[]`", ["`week.days[]`의 `return_pct`는 이체한 돈을 뺀 수익률이다. `net_transfer_krw`와 `profit_krw`가 함께 온다.", "`themes[]`는 그 달의 날마다의 주도 테마다. 09:30까지의 거래대금 순으로 3개까지이고, 최소 거래대금에 못 미치면 빠진다.", "`recommendations`는 아직 `{ready: false, stocks: []}`다."]),
    "GET /journal/days/{day}": ("하루의 매매일지와 그날의 체결이다.", "`date`, `status`, `updated_at`, `memo`, `next_action`, `stock_notes`, `legacy_notes[]`, `fills[]`, `realized_pnl_krw`, `sell_count`", []),
    "PUT /journal/days/{day}": ("하루의 매매일지를 쓴다. 있으면 고쳐 쓴다.", "읽기와 같다", ["`status`가 `draft`이면 임시 저장, `saved`이면 저장이다.", "내용이 하나도 없으면 거절한다 (`journal_empty`)."]),
    "DELETE /journal/days/{day}": ("하루의 매매일지를 지운다. 체결 기록은 남는다.", "본문 없음", []),
    "GET /stocks": ("이름이나 코드로 종목을 찾는다.", "`stocks[]`: `symbol`, `name`, `market`, 거래 상태", []),
    "GET /watch-groups": ("관심 그룹과 그 종목이다.", "`groups[]`(`group_id`, `name`, `items[]`), `limit`(그룹 하나에 넣을 수 있는 종목 수)", ["`items[]`의 `price_krw`는 보유 종목이면 잔고의 현재가, 아니면 수집한 분봉의 마지막 종가다."]),
    "POST /watch-groups": ("관심 그룹을 만든다.", "만든 그룹", []),
    "DELETE /watch-groups/{group_id}": ("관심 그룹을 지운다.", "본문 없음", ["배정이 쓰고 있는 그룹은 지울 수 없다."]),
    "POST /watch-groups/{group_id}/items": ("그룹에 종목을 넣는다. 여러 개를 한 번에 넣는다.", "바뀐 그룹", ["이미 있는 종목은 건너뛴다.", "종목 목록에 없는 코드가 하나라도 있으면 아무것도 넣지 않는다 (`unknown_symbol`)."]),
    "DELETE /watch-groups/{group_id}/items/{symbol}": ("그룹에서 종목을 뺀다.", "바뀐 그룹", []),
    "GET /strategies": ("전략과 그 버전, 전략마다의 백테스트 수익률과 실제 수익률이다.", "`strategies[]`(`strategy_id`, `key`, `name`, `description`, `backtest`, `real`, `versions[]`), `criteria`, `account`, `supply_filter_from`, `supply_filter_to`, `bar_symbol_count`", ["`backtest`는 버전마다 가장 최근에 끝난 실행 가운데 수익률이 가장 높은 것이다. 정식 검증이 연구 실행보다 먼저다.", "`real`은 그 전략의 버전이 만든 닫힌 계획의 합이다. 수수료와 세금을 빼기 전이다."]),
    "POST /strategies/{strategy_id}/versions": ("숫자를 바꾼 새 버전을 만든다. 새 버전은 `untested`로 시작한다.", "만든 버전", ["숫자가 같은 버전이 이미 있으면 거절한다 (`version_exists`)."]),
    "POST /backtests": ("백테스트를 요청한다. 바로 `202`로 답하고 서버가 뒤에서 돌린다.", "실행 한 건. `status`가 `queued`다", ["`universe.kind`는 `watch_group`, `watch_all`(모든 관심종목), `bars_all`(분봉이 있는 전체 종목), `symbols` 가운데 하나다.", "`purpose`가 `formal`이면 끝났을 때의 판정이 버전의 상태가 된다.", "돌고 있는 실행이 있으면 거절한다 (`backtest_running`).", "직접 보낸 종목은 300개까지, 서버가 만드는 넓은 대상은 3,000개까지다. 넘으면 `universe_too_large`다."]),
    "GET /backtests": ("백테스트 실행의 목록이다. 최근 100건이다. `version_id`로 좁힌다.", "`backtests[]`: `run_id`, `strategy_key`, `strategy_name`, `version_id`, `version_no`, `purpose`, `status`, `progress_pct`, `error`, `start_date`, `end_date`, `universe`, `supply_filter`, `account`, `criteria`, `metrics`, `verdict`, `verdict_detail`, `created_at`, `finished_at`", []),
    "GET /backtests/{run_id}": ("백테스트 실행 한 건과 그 거래다.", "목록의 항목에 `params`, `trades[]`, `daily[]`를 더한 것", ["진행 중이면 `progress_pct`를 보고 다시 묻는다."]),
    "GET /myfin-rules": ("참고용으로 옮긴 예전 룰이다. 통과한 것부터 나온다.", "`rules[]`: `rule_key`, `name`, `timeframe`, `validation_status`, `description`, `definition`, 검증 숫자, 실제 거래 숫자", []),
    "GET /factors": ("팩터 목록과 팩터마다의 가장 최근 측정이다.", "`factors[]`: `key`, `name`, `group`, `source`, `formula`, `unit`, `kind`(`value` 또는 `condition`), `period`, `available`, `strategies[]`, `stat`", ["`stat`은 재지 않은 팩터에서 `null`이다.", "측정은 연구용 종목에서만 한다."]),
    "GET /factors/{key}": ("팩터 한 개다.", "목록의 항목과 같다. `stat`에 `ic`, `ic_ir`, `fifths`, `monthly`, `turnover_pct`, `spread_pct`, `condition`이 있다", []),
    "GET /trading": ("자동매매의 상태다. 전체 정지, 계좌마다의 스위치와 한도, 오늘의 계획이다.", "`halted`, `reason`, `changed_at`, `watcher_seen_at`, `accounts[]`(`account_id`, `account_alias`, `broker`, `connection_status`, `orders_supported`, `auto_enabled`, `max_order_krw`, `daily_loss_limit_krw`, `stop`), `plans[]`", ["`plans[]`에는 오늘 만든 계획과, 지난 날에 만들어 아직 열려 있는 스윙 계획이 함께 있다."]),
    "PUT /trading/control": ("모든 자동 주문을 멈추거나, 멈춤을 푼다.", "`GET /trading`과 같다", ["멈춤을 풀어도 그것만으로는 주문이 나가지 않는다. 계좌마다 스위치가 따로 있다.", "감사 로그에 남는다."]),
    "GET /assignments": ("전략 배정의 목록이다.", "`assignments[]`(`universe`, `watch_group_id`, `symbol_count`, `candidates_today`, `candidates_ready`, `plans_today`, `plans_open` 등), `group_limit`(관심 그룹을 건 배정이 보는 종목 수의 상한), `wide_symbol_count`(넓은 대상의 종목 수), `wide_strategy_keys`(넓은 대상으로 돌릴 수 있는 전략)", ["`candidates_today`와 `candidates_ready`는 넓은 대상 배정에만 값이 있다. `candidates_ready`가 거짓이면 전 거래일의 일봉이 없어 오늘 후보를 고르지 못한 것이다."]),
    "POST /assignments": ("전략 버전을 계좌에 배정한다.", "만든 배정", ["정식 검증을 통과한 버전만 배정할 수 있다 (`version_not_passed`).", "`universe`가 `watch_group`이면 `watch_group_id`가 필요하다. `bars_all`이면 분봉이 있는 모든 종목이 대상이고 `watch_group_id`는 보내지 않는다.", "같은 계좌, 같은 버전, 같은 대상의 배정을 두 번 만들 수 없다 (`assignment_exists`).", "관심 그룹의 종목이 상한보다 많으면 거절한다 (`group_too_large`).", "넓은 대상은 장 시작 전에 넘어야 할 가격을 아는 전략만 쓸 수 있다 (`wide_not_supported`)."]),
    "PUT /assignments/{assignment_id}": ("배정의 예산, 동시 보유 수, 대상, 스위치를 바꾼다.", "바뀐 배정", ["계좌와 버전은 바꿀 수 없다. 다른 버전은 다른 배정이다 (`assignment_fixed`)."]),
    "DELETE /assignments/{assignment_id}": ("배정을 지운다.", "본문 없음", ["열려 있는 계획이 있으면 지울 수 없다 (`assignment_busy`)."]),
    "GET /notifications": ("알림 채널과 최근에 보낸 알림이다.", "`channels[]`(`channel_id`, `kind`, `url_hint`, `events`, `enabled`, `created_at`, `last_sent_at`, `last_error`), `kinds[]`, `channel_limit`, `recent[]`", ["웹훅 주소는 다시 나오지 않는다. 끝부분(`url_hint`)만 나온다."]),
    "POST /notifications/channels": ("알림 채널을 더한다. Discord와 Slack의 웹훅 주소만 받는다.", "만든 채널", []),
    "PUT /notifications/channels/{channel_id}": ("채널의 알림 종류와 스위치, 주소를 바꾼다.", "바뀐 채널", []),
    "DELETE /notifications/channels/{channel_id}": ("채널을 지운다. 보낸 알림의 기록은 남는다.", "본문 없음", []),
    "POST /notifications/channels/{channel_id}/test": ("지금 시험 글을 한 번 보낸다.", "`sent`", ["전송이 실패하면 `502 notification_failed`이고 `detail`에 사유가 있다."]),
    "GET /audit": ("사용자의 기록이다. 최근 것부터 50건씩 나온다.", "`events[]`(`audit_id`, `occurred_at`, `action`, `outcome`, `target_type`, `target_id`, `account_id`, `account_alias`, `reason_code`, `changes`, `viewer`), `next_before`, `groups[]`", ["다음 쪽은 `before`에 앞 쪽의 `next_before`를 넣어 묻는다.", "`group`으로 종류를 좁힌다."]),
    "GET /audit/{audit_id}": ("기록 한 건이다.", "목록의 항목과 같다", []),
    "GET /health": ("서버가 살아 있는지 묻는다. 로그인 없이 부른다.", "`status`", []),
}
STATUS = {"201": "만듦", "200": "성공", "204": "성공, 본문 없음", "202": "받음, 뒤에서 실행"}
HELPERS = {"owned(": "account_not_found", "own_group(": "group_not_found"}
WRITE_CODES = "`read_only`(조회 전용 계정), `cross_site_request`(다른 사이트에서 온 요청)"


def codes_of(function) -> list[str]:
    source = inspect.getsource(function)
    found = re.findall(r'ApiError\((\d{3}), "([a-z_]+)"', source)
    for call, code in HELPERS.items():
        if call in source:
            found.append(("404", code))
    seen, out = set(), []
    for status, code in found:
        if code not in seen:
            seen.add(code)
            out.append(f"`{status} {code}`")
    return out


def field_rows(schema: dict, spec: dict) -> list[str]:
    if "$ref" in schema:
        schema = spec["components"]["schemas"][schema["$ref"].split("/")[-1]]
    rows = []
    for name, prop in schema.get("properties", {}).items():
        if "$ref" in prop:
            inner = spec["components"]["schemas"][prop["$ref"].split("/")[-1]]
            kind = "객체(" + ", ".join(f"`{k}`" for k in inner.get("properties", {})) + ")"
        else:
            options = prop.get("anyOf", [prop])
            kind = ", ".join(sorted({(o.get("format") or o.get("type") or "객체") for o in options if o.get("type") != "null"})) or "값"
        limits = [f"{label} {prop[key]}" for key, label in (("minLength", "최소 길이"), ("maxLength", "최대 길이"), ("exclusiveMinimum", "초과"), ("minimum", "이상"), ("maximum", "이하")) if key in prop]
        need = "필수" if name in schema.get("required", []) else "선택"
        if "default" in prop and prop["default"] not in (None, "", [], {}):
            limits.append(f"기본값 `{str(prop['default']).lower() if isinstance(prop['default'], bool) else prop['default']}`")
        rows.append(f"| `{name}` | 본문 | {kind} | {need} | {', '.join(limits)} |")
    return rows


def main(commit, out):
    spec = app.openapi()
    import pkgutil, importlib
    import app.routers as routers
    functions = {("GET", "/api/health"): next(r.endpoint for r in app.routes if getattr(r, "path", "") == "/api/health")} if any(getattr(r, "path", "") == "/api/health" for r in app.routes) else {}
    for module in pkgutil.iter_modules(routers.__path__):
        router = getattr(importlib.import_module("app.routers." + module.name), "router", None)
        for r in getattr(router, "routes", []):
            for m in r.methods:
                functions[(m, "/api" + r.path)] = r.endpoint
    routes = [(m.upper(), p) for p, ops in spec["paths"].items() for m in ops]
    assert sorted(f"{m} {p[4:]}" for m, p in routes) == sorted(R), set(f"{m} {p[4:]}" for m, p in routes) ^ set(R)
    lines = open(sys.path[0] + "/api_head.md").read().replace("{COMMIT}", commit).replace("{DATE}", date.today().isoformat()).replace("{COUNT}", str(len(routes))).rstrip().split("\n") + [""]
    lines += ["## 목록", "", "| 방법 | 경로 | 하는 일 |", "| --- | --- | --- |"]
    grouped = {title: [] for title, _ in GROUPS}
    for method, path in routes:
        short = path[4:]
        title = next(t for t, prefixes in GROUPS if any(short == p or short.startswith(p + "/") for p in prefixes))
        if "/trading" in short and short.startswith("/accounts"):
            title = "자동매매"
        grouped[title].append((method, path))
    for title, _ in GROUPS:
        for method, path in grouped[title]:
            lines.append(f"| {method} | [`{path}`](#{(method + ' ' + path).lower().replace(' ', '-').replace('/', '').replace('{', '').replace('}', '')}) | {R[method + ' ' + path[4:]][0].split('. ')[0].rstrip('.')} |")
    lines.append("")
    for title, _ in GROUPS:
        lines += [f"## {title}", ""]
        for method, path in grouped[title]:
            what, answer, notes = R[method + " " + path[4:]]
            op = spec["paths"][path][method.lower()]
            ok = next(code for code in op["responses"] if code.startswith("2"))
            lines += [f"### {method} {path}", "", what, ""]
            rows = [f"| `{p['name']}` | {'경로' if p['in'] == 'path' else '쿼리'} | {p['schema'].get('format') or p['schema'].get('type') or ', '.join(sorted({o.get('type', '') for o in p['schema'].get('anyOf', []) if o.get('type') != 'null'}))} | {'필수' if p.get('required') else '선택'} | |" for p in op.get("parameters", [])]
            body = op.get("requestBody", {}).get("content", {}).get("application/json", {}).get("schema")
            if body:
                rows += field_rows(body, spec)
            if rows:
                lines += ["| 이름 | 위치 | 형식 | 필수 | 제한 |", "| --- | --- | --- | --- | --- |", *rows, ""]
            lines += [f"- **응답** `{ok}` ({STATUS[ok]}): {answer}"]
            codes = codes_of(functions[(method, path)]) if (method, path) in functions else []
            if codes:
                lines.append("- **오류**: " + ", ".join(codes))
            for note in notes:
                lines.append(f"- {note}")
            lines.append("")
    lines += open(sys.path[0] + "/api_tail.md").read().rstrip().split("\n") + [""]
    open(out, "w").write("\n".join(lines))
    print("routes", len(routes), "lines", len(lines))


if __name__ == "__main__":
    main(*sys.argv[1:3])
