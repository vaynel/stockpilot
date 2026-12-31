import { expect, test } from '@playwright/test'
import type { Locator, Page } from '@playwright/test'

// A small stand-in for the API: one user, and accounts that connect only with the key "good-key".
async function serve(page: Page, state: { viewer?: boolean; auditAdmin?: boolean; user: string | null; signupOpen: boolean; accounts: Record<string, unknown>[]; journal?: Record<string, unknown>; failSave?: boolean; groups?: { group_id: string; name: string; items: Record<string, unknown>[] }[]; backtests?: Record<string, unknown>[]; trading?: any; versions?: { version_id: string; version_no: number; status: string; note: string; params: Record<string, unknown> }[] }) {
  const detail = (alias: string, id: string) => ({
    account_id: id, account_alias: alias, broker: 'kiwoom', environment: 'real', account_number_masked: '••••5678', masked_key: '••••-key',
    connection_status: 'connected', verified_at: '2026-11-30T00:00:00Z', sync_status: 'succeeded', sync_error: null,
    last_successful_sync_at: new Date().toISOString(), as_of: new Date().toISOString(), cash_krw: '2400000', equity_krw: '4428000', buying_power_krw: '2350000',
    positions: [{ symbol: '005930', name: '삼성전자', position_qty: 24, sellable_qty: 24, avg_price_krw: '81500', price_krw: '84500', value_krw: '2028000', valuation_pnl_krw: '72000' },
      { symbol: '023440', name: '제이스코홀딩스', position_qty: 100, sellable_qty: 100, avg_price_krw: '1200', price_krw: '521', value_krw: '52100', valuation_pnl_krw: '-67900', trading_status: 'halted', is_managed: true, caution: null }],
  })
  // The browser's clock is fixed, so "today" is the same day wherever and whenever the tests run. The dates below belong to it.
  await page.clock.setFixedTime(new Date(process.env.LIVE_TEST_NOW ?? '2026-11-30T03:00:00Z'))
  await page.route('**/api/**', async (route) => {
    const request = route.request()
    const path = new URL(request.url()).pathname.replace('/api', '')
    const method = request.method()
    const json = (status: number, body: unknown) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) })
    const expired = () => json(401, { code: 'session_expired', field: null, retryable: false })
    if (path === '/setup') return json(200, { signup_open: state.signupOpen })
    if (path === '/users' && method === 'POST') {
      state.user = request.postDataJSON().username
      state.signupOpen = false
      return json(201, { user_id: '1', username: state.user, can_read_audit: !state.viewer && state.auditAdmin !== false })
    }
    if (path === '/sessions' && method === 'POST') {
      if (request.postDataJSON().password !== 'long-enough-password') return json(401, { code: 'authentication_failed', field: null, retryable: false })
      state.user = 'investor'
      return json(201, { user_id: '1', username: 'investor', can_read_audit: !state.viewer && state.auditAdmin !== false })
    }
    if (path === '/sessions/current') {
      if (!state.user) return expired()
      if (method === 'DELETE') {
        state.user = null
        return route.fulfill({ status: 204 })
      }
      return json(200, { user_id: '1', username: state.user, role: state.viewer ? 'viewer' : 'owner', can_read_audit: !state.viewer && state.auditAdmin !== false, viewing: state.viewer ? 'investor' : null })
    }
    // A viewer's session: every write is refused, as the server does it.
    if (state.viewer && method !== 'GET') return json(403, { code: 'read_only', field: null, retryable: false })
    if (!state.user) return expired()
    if (path === '/accounts' && method === 'GET') return json(200, { accounts: state.accounts })
    if (path === '/accounts' && method === 'POST') {
      const body = request.postDataJSON()
      if (body.app_key !== 'good-key') return json(422, { code: 'broker_auth_failed', field: 'app_key', retryable: false, detail: '키가 유효하지 않습니다' })
      state.accounts.push(detail(body.account_alias, String(state.accounts.length + 1)))
      return json(201, state.accounts.at(-1))
    }
    if (path.startsWith('/trading/close-stops/') && method === 'GET') return json(200, { enabled: false, loss_pct: null, sell_pct: null,
      auto_sell_enabled: true, connected: true, orders_supported: true, halted: false, signal_date: null, target_qty: null, filled_qty: 0, order_status: null })
    if (path === '/portfolio') {
      const accounts = state.accounts as ReturnType<typeof detail>[]
      return json(200, {
        as_of: accounts[0]?.as_of ?? null, cash_krw: accounts.length ? '2400000' : null, equity_krw: accounts.length ? '4428000' : null, buying_power_krw: accounts.length ? '2350000' : null,
        positions: accounts.flatMap((a) => a.positions), accounts,
      })
    }
    const fill = (id: string, at: string, side: string, qty: number, amount: number, realized: number | null) => ({
      fill_id: id, order_id: id, account_id: '1', account_alias: '키움 주계좌', executed_at: at, symbol: '005930', name: '삼성전자', side, source: 'personal', qty,
      price_krw: amount / qty, amount_krw: amount, granularity: 'order_total', realized_pnl_krw: realized,
    })
    // 01:10 UTC is 10:10 in Korea.
    const fills = [fill('12', '2026-11-03T05:00:00Z', 'sell', 4, 328000, 7200), fill('11', '2026-11-03T01:10:00Z', 'buy', 10, 800000, null)]
    // The return of a period. Balances are recorded on weekdays from 2026-08-03 to today (11-30), with 1,000,000 put in on 11-03.
    // state.performanceFails answers that many asks with a server error first.
    if (path === '/performance') {
      const params = new URL(request.url()).searchParams
      const start = params.get('start') ?? ''
      const today = state.today ?? '2026-11-30'
      const end = params.get('end') ?? today
      ;(state.performanceAsks ??= []).push(start + '/' + end + (params.get('account_id') ? '/' + params.get('account_id') : ''))
      if (state.performanceFails) {
        state.performanceFails -= 1
        return json(503, { code: 'server_error', field: null, retryable: true })
      }
      if (start > end || end > today) return json(400, { code: 'invalid_period', field: 'end', retryable: false })
      if ((Date.parse(end) - Date.parse(start)) / 86400000 + 1 > 400) return json(400, { code: 'period_too_long', field: 'start', retryable: false })
      const recorded: string[] = []
      for (let at = Date.parse('2026-08-03'); at <= Date.parse('2026-11-30'); at += 86400000) {
        const day = new Date(at)
        if (day.getUTCDay() % 6) recorded.push(day.toISOString().slice(0, 10))
      }
      const base = recorded.filter((d) => d < start).at(-1) ?? null
      const days = base ? recorded.filter((d) => d >= start && d <= end).map((date, n) => {
        const moved = date >= '2026-11-03' ? 1000000 : 0
        const profit = (n + 1) * 4000
        return { date, equity_krw: String(4000000 + moved + profit), net_transfer_krw: String(moved), profit_krw: String(profit), return_pct: Math.round((profit / (4000000 + moved)) * 10000) / 100 }
      }) : []
      return json(200, { start, end, base_date: base, base_equity_krw: base ? '4000000' : null, days })
    }
    if (path === '/dashboard') {
      const month = new URL(request.url()).searchParams.get('month') ?? '2026-11'
      return json(200, {
        today: state.today ?? '2026-11-30', has_accounts: state.accounts.length > 0, has_connected: state.accounts.length > 0, as_of: '2026-11-30T00:00:00Z', equity_krw: 4428000, cash_krw: 2400000, stock_value_krw: 2028000,
        positions: (state.accounts as ReturnType<typeof detail>[]).flatMap((a) => a.positions ?? []), today_realized_pnl_krw: state.todayRealized ?? 0, today_sell_count: state.todaySells ?? 0,
        week: { start: '2026-11-30', base_equity_krw: 4400000, days: state.weekDays ?? [{ date: '2026-11-30', equity_krw: 4428000, return_pct: 0.64, net_transfer_krw: state.moved ?? 0, profit_krw: 28000 }], goal_pct: state.goal ?? null },
        month, first_month: '2026-10', recent_fills: fills, recommendations: { ready: true, date: '2026-11-30', read_at: '2026-11-30T00:32:00Z',
          stocks: [{ theme_code: '552', theme_name: '반도체_후공정', symbol: '123456', name: '예시 대장주', turnover_krw: '82700000000', change_pct: '-1.25' }] },
        themes: month === '2026-11' ? [{ date: '2026-11-03', themes: [{ theme_code: '552', name: '반도체_후공정', change_pct: '7.72', turnover_krw: '614866000000', times: 5.12, stock_count: 5, rising_count: 5, main_stocks: 'SFA반도체, 하나마이크론' },
          { theme_code: '430', name: '증권', change_pct: '2.10', turnover_krw: '124058000000', times: 2.4, stock_count: 19, rising_count: 15, main_stocks: '키움증권, 신영증권' }] }] : [],
        days: month === '2026-11' ? [{ date: '2026-11-03', realized_pnl_krw: 7200, sell_count: 1, fill_count: 2, journal: (state.journal?.status as string) ?? 'saved' }, { date: '2026-11-04', realized_pnl_krw: null, sell_count: 0, fill_count: 1, journal: null }] : [],
      })
    }
    if (path === '/fills') {
      const query = new URL(request.url()).searchParams
      const shown = fills.filter((f) => f.executed_at.slice(0, 10) >= query.get('start')! && f.executed_at.slice(0, 10) <= query.get('end')! && (!query.get('source') || query.get('source') === f.source))
      return json(200, { total: shown.length, buy_amount_krw: shown.filter((f) => f.side === 'buy').reduce((s, f) => s + f.amount_krw, 0), sell_amount_krw: shown.filter((f) => f.side === 'sell').reduce((s, f) => s + f.amount_krw, 0), fills: shown, accounts: [{ account_id: '1', account_alias: '키움 주계좌' }] })
    }
    if (path === '/orders/12')
      return json(200, {
        order_id: '12', account_alias: '키움 주계좌', symbol: '005930', name: '삼성전자', side: 'sell', source: 'personal', origin: 'myfin', channel: '영웅문S#', status: 'filled', ordered_at: '2026-11-03T05:00:00Z',
        order_price_krw: 82000, order_qty: 4, filled_qty: 4, avg_fill_price_krw: 82000, open_qty: 0, broker_order_no: '0000002',
        fills: [{ fill_id: '12', executed_at: '2026-11-03T05:00:00Z', qty: 4, price_krw: 82000, amount_krw: 328000, granularity: 'order_total' }],
        realized: [{ qty: 4, entry_price_krw: 80000, exit_price_krw: 82000, net_pnl_krw: 7200, fee_krw: 100, tax_krw: 700 }], realized_pnl_krw: 7200, realized_by_day: false,
      })
    // The chart of one stock on one day: a short climb, with the investor's buy and sell on it. 000660 has no bars.
    if (path === '/journal/days/2026-11-03/chart') {
      const symbol = new URL(request.url()).searchParams.get('symbol')
      const bars = symbol === '005930' ? Array.from({ length: 60 }, (_, i) => ({ time: '09:' + String(i).padStart(2, '0'), open: 82000 + i * 10, high: 82020 + i * 10, low: 81990 + i * 10, close: 82010 + i * 10, volume: 100 })) : []
      return json(200, { date: '2026-11-03', symbol, name: symbol === '005930' ? '삼성전자' : 'SK하이닉스', source: bars.length ? 'stored' : null, bars,
        fills: symbol === '005930' ? [{ time: '09:10', side: 'buy', qty: 4, price_krw: 82100, account_alias: '키움 주계좌' }, { time: '09:50', side: 'sell', qty: 4, price_krw: 82500, account_alias: '키움 주계좌' }] : [] })
    }
    // Written notes: the explanation of a round or a day and the questions of a day. Made on POST, kept, and read back on GET.
    const noteKind = path.endsWith('/explanations') ? (path.startsWith('/trading/days/') ? 'trade_day' : path.startsWith('/trading/plans/') ? 'plan' : null) : /^\/journal\/days\/[\d-]+\/questions$/.test(path) ? 'journal_questions' : null
    if (noteKind) {
      state.notes ??= {}
      if (method === 'POST') {
        if (noteKind === 'trade_day' && !path.includes('2026-11-30')) return json(409, { code: 'nothing_to_explain', field: 'day', retryable: false })
        const lines = noteKind === 'plan' ? ['예시 추세 v10 전략이 2026-11-30에 삼성전자 종목의 계획을 만들었다.', '09:21에 가격이 넘어야 할 선 10,200원을 넘어 진입 신호가 났다.']
          : noteKind === 'trade_day' ? ['2026-11-30에 계획 2건이 만들어졌다. 1건에서 진입 신호가 났고 1건을 샀다.', '1건은 진입 신호 없이 마감했다.']
            : ['삼성전자 종목은 +0.49%로 끝났다. 처음 생각한 근거대로 된 것인가, 다른 까닭으로 오른 것인가?', '다음 거래일 계획으로 적은 것을 실제로 지켰는가?', '같은 상황이 다시 오면 무엇을 다르게 하겠는가?']
        state.notes[path] = { kind: noteKind, date: '2026-11-30', plan_id: null, lines, writer: state.noteWriter ?? 'rule', ai_provider: null, ai_model: state.noteWriter === 'ai' ? 'claude-sonnet' : null, warnings: state.noteWarnings ?? [], created_at: '2026-11-30T02:30:00Z' }
        return json(201, state.notes[path])
      }
      return json(200, state.notes[path] ?? { kind: noteKind, date: '2026-11-30', plan_id: null, lines: [], writer: null, ai_provider: null, ai_model: null, warnings: [], created_at: null })
    }
    // Later reviews of the day are kept beside the journal. A journal that has one refuses to be rewritten.
    state.reviews ??= []
    if (path === '/journal/days/2026-11-03/reviews' && method === 'POST') {
      state.reviews.push({ review_id: String(state.reviews.length + 1), created_at: '2026-11-10T01:30:00Z', text: request.postDataJSON().text.trim() })
      return json(201, state.reviews.at(-1))
    }
    if (path.startsWith('/journal/days/2026-11-03/reviews/') && method === 'DELETE') {
      state.reviews = state.reviews.filter((r: { review_id: string }) => r.review_id !== path.split('/').pop())
      return route.fulfill({ status: 204 })
    }
    if (path === '/journal/days/2026-11-03') {
      state.journal ??= { status: 'saved', memo: '룰 보강이 필요하다', next_action: '', stock_notes: {}, updated_at: '2026-11-03T09:00:00Z' }
      if (method === 'PUT') {
        if (state.failSave) return json(503, { code: 'server_error', field: null, retryable: true })
        if (state.reviews.length) return json(409, { code: 'journal_reviewed', field: 'memo', retryable: false })
        state.journal = { ...request.postDataJSON(), updated_at: new Date().toISOString() }
      }
      return json(200, { date: '2026-11-03', legacy_notes: [{ symbol: '005930', text: 'sell_point: 너무 일찍 팖' }], fills, realized_pnl_krw: 7200, sell_count: 1, ...state.journal, reviews: state.reviews })
    }
    if (path.startsWith('/journal/days/')) return json(200, { date: path.slice(14), status: 'none', memo: '', next_action: '', stock_notes: {}, updated_at: null, legacy_notes: [], fills: [], realized_pnl_krw: null, sell_count: 0, reviews: [] })
    if (path === '/trading/guards') return json(200, { guards: [] })
    if (path === '/positions/005930/history')
      return json(200, { symbol: '005930', name: '삼성전자', market: 'KOSPI', first_date: '2026-11-02', last_date: '2026-11-04',
        prices: [{ date: '2026-11-02', close: 80000, source: 'daily' }, { date: '2026-11-03', close: 82000, source: 'daily' }],
        buys: [{ id: '1', at: '2026-11-03T01:00:00Z', date: '2026-11-03', account: '예시 계좌', qty: 2, price: 81000, amount: 162000, granularity: 'single' }],
        sells: [{ id: '2', at: '2026-11-03T05:00:00Z', date: '2026-11-03', account: '예시 계좌', qty: 1, price: 81900, amount: 81900, granularity: 'single' }],
        sell_lines: new URL(request.url()).searchParams.has('end') ? [] : [{ id: '1', account: '예시 계좌', strategy: '테스트 전략', qty: 2, price: 79000, reason: 'stop' }],
        days: [['2026-11-02', 0], ['2026-11-03', 48000], ['2026-11-04', 72000]].map(([date, pnl]) => ({ date, position_qty: 24, value_krw: 2028000, valuation_pnl_krw: pnl, close_price_krw: 84500 })) })
    const stocks = [{ symbol: '000660', name: 'SK하이닉스', market: 'KOSPI' }, { symbol: '005930', name: '삼성전자', market: 'KOSPI' }]
    if (path === '/stocks') return json(200, { stocks: stocks.filter((s) => s.name.includes(new URL(request.url()).searchParams.get('q')!)) })
    state.groups ??= [{ group_id: '1', name: '반도체 대형', items: [{ symbol: '005930', name: '삼성전자', memo: null, registered_price_krw: 80000, held: true, price_krw: 84500 }] }]
    if (path === '/watch-groups' && method === 'GET') return json(200, { groups: state.groups, limit: 100 })
    if (path === '/watch-groups' && method === 'POST') {
      state.groups.push({ group_id: String(state.groups.length + 1), name: request.postDataJSON().name, items: [] })
      return json(201, state.groups.at(-1))
    }
    const group = state.groups.find((g) => path.startsWith('/watch-groups/' + g.group_id))
    if (group && path.endsWith('/items') && method === 'POST') {
      for (const symbol of request.postDataJSON().symbols) group.items.push({ symbol, name: stocks.find((s) => s.symbol === symbol)!.name, memo: null, registered_price_krw: null, held: false, price_krw: null })
      return json(200, group)
    }
    if (group && path.includes('/items/') && method === 'DELETE') {
      group.items = group.items.filter((i) => i.symbol !== path.split('/').at(-1))
      return json(200, group)
    }
    if (group && method === 'DELETE') {
      state.groups = state.groups.filter((g) => g !== group)
      return route.fulfill({ status: 204 })
    }
    // Backtests: a request is stored as running, and the next read of it has finished.
    state.backtests ??= []
    const finished = (run: Record<string, unknown>) => ({
      ...run, status: 'succeeded', progress_pct: 100, verdict: 'failed',
      metrics: { trades: 2, trading_days: 2, return_pct: -1.25, net_pnl_krw: -12500, win_rate_pct: 50, profit_factor: 0.4, avg_win_krw: 8000, avg_loss_krw: -20500, max_drawdown_pct: 2.1, skipped: { chase: 3, size: 1 } },
      verdict_detail: [{ name: 'min_trades', required: 30, measured: 2, passed: false }, { name: 'min_return_pct', required: 0, measured: -1.25, passed: false },
        { name: 'min_profit_factor', required: 1.1, measured: 0.4, passed: false }, { name: 'max_drawdown_pct', required: 10, measured: 2.1, passed: true }],
    })
    const defaults = { hold_days: 0, or_minutes: 5, volume_basis: 'day', ratio: 5, chase_pct: 3.5, entry_until: '14:30', atr_days: 14, stop_atr_mult: 1, stop_min: 2, stop_max: 6,
      trail_atr_mult: 0.75, trail_min: 1.5, trail_max: 6, exit_time: '15:20', risk_pct: 0.75 }
    state.versions ??= [{ version_id: '1', version_no: 1, status: 'untested', note: '', params: defaults }]
    if (path === '/strategies' && method === 'GET') {
      // `builtFirst` makes the first strategy one the investor put together, which can be deleted.
      return json(200, { strategies: [{ strategy_id: '1', key: state.builtFirst ? 'composed:1' : 'example_range', built: !!state.builtFirst, screen: state.builtFirst ? null : { entry: '시초 구간의 고가를 넘을 때', fields: [{ key: 'or_minutes', label: '시초 구간 (분)' }, { key: 'volume_basis', label: '거래량 기준', kind: 'basis' }, { key: 'ratio', label: '예시 배수' }, { key: 'chase_pct', label: '추격 상한 (%)' }, { key: 'entry_until', label: '진입 마감 시각', kind: 'time' }] }, name: state.builtFirst ? '신고가 근처 상승 추세' : '예시 시초 돌파', description: '', versions: state.versions, ...(state.performance ?? { backtest: null, real: { trades: 0, net_pnl_krw: 0, return_pct: null } }) },
        { strategy_id: '2', key: 'example_high', screen: { entry: '최근 고가를 넘을 때', fields: [{ key: 'entry_from', label: '진입 시작 시각', kind: 'time' }, { key: 'entry_until', label: '진입 마감 시각', kind: 'time' }, { key: 'chase_pct', label: '추격 상한 (%)' }] }, name: '예시 고가 돌파', description: '', backtest: null, real: { trades: 0, net_pnl_krw: 0, return_pct: null }, versions: [{ version_id: '9', version_no: 1, status: 'untested', note: '',
          params: { entry_from: '09:05', entry_until: '14:30', chase_pct: 2, atr_days: 14, stop_atr_mult: 1, stop_min: 2, stop_max: 6, trail_atr_mult: 0.75, trail_min: 1.5, trail_max: 6, exit_time: '15:20', risk_pct: 0.75 } }] }]
          .map((s) => ({ ...s, archive: state.archives?.[s.strategy_id] ?? null })).filter((s) => s.strategy_id !== state.deletedStrategy),
        criteria: {}, account: { budget_krw: 1000000, max_order_krw: 300000, max_positions: 3 }, supply_filter_from: '2026-07-27', supply_filter_to: '2026-11-27', bar_symbol_count: 1040 })
    }
    // `archives` holds the archive of each strategy by id. Archiving is refused while `archiveRefused` names a code.
    const archived = /^\/strategies\/(\d+)\/archive$/.exec(path)
    if (archived && method === 'PUT') {
      if (state.archiveRefused) return json(409, { code: state.archiveRefused, field: 'strategy_id', retryable: false })
      const body = request.postDataJSON()
      state.archives = { ...state.archives, [archived[1]]: { archived_at: '2026-12-10T12:00:00Z', category: body.category, reason: body.reason } }
      return json(200, { strategy_id: archived[1], ...state.archives[archived[1]] })
    }
    if (archived && method === 'DELETE') {
      state.archives = { ...state.archives, [archived[1]]: null }
      return route.fulfill({ status: 204 })
    }
    if (path === '/strategies/1' && method === 'DELETE') {
      if (state.deleteRefused) return json(409, { code: state.deleteRefused, field: 'strategy_id', retryable: false })
      state.deletedStrategy = '1'
      return route.fulfill({ status: 204 })
    }
    if (path === '/strategies/builder') return json(200, { max_rules: 5, defaults: {}, factors: [
      { key: 'cond.trend_up', name: '상승 추세', group: '추세', kind: 'condition', formula: '5일 평균이 20일 평균 위에 있고 종가가 20일 평균 위에 있다', unit: '' },
      { key: 'high.near120', name: '120일 고가 근접도', group: '가격', kind: 'value', formula: '종가 ÷ 120일 최고가', unit: '' }] })
    if (path === '/strategies' && method === 'POST') {
      const sent = request.postDataJSON()
      if (sent.name === '예시 고가 돌파') return json(409, { code: 'strategy_name_taken', field: 'name', retryable: false })
      state.built = sent
      return json(201, { strategy_id: '1', key: 'composed:1', name: sent.name, description: '', version_id: '1' })
    }
    if (path === '/strategies/1/versions' && method === 'POST') {
      const params = request.postDataJSON().params
      const same = state.versions.find((v) => JSON.stringify(Object.entries(v.params).sort()) === JSON.stringify(Object.entries(params).sort()))
      if (same) return json(409, { code: 'version_exists', field: 'params', retryable: false, detail: String(same.version_no) })
      state.versions.push({ version_id: String(state.versions.length + 1), version_no: state.versions.length + 1, status: 'untested', note: request.postDataJSON().note, params })
      return json(201, state.versions.at(-1))
    }
    if (path === '/backtests' && method === 'POST') {
      const body = request.postDataJSON()
      state.backtests.push({ run_id: String(state.backtests.length + 1), strategy_key: 'example_range', strategy_name: '예시 시초 돌파', version_no: Number(body.version_id), params: state.versions.find((v) => v.version_id === body.version_id)!.params, purpose: body.purpose, status: 'running', progress_pct: 40, error: null,
        start_date: body.start_date, end_date: body.end_date, universe: { kind: 'watch_group', name: '반도체 대형', symbol_count: 1 }, supply_filter: body.supply_filter, account: body.account, metrics: null, verdict: null, verdict_detail: null })
      return json(202, state.backtests.at(-1))
    }
    if (path === '/backtests') {
      // The first read after a request still finds it running. The one after finds it finished.
      const listed = state.backtests.map((run) => ({ ...run }))
      state.backtests = state.backtests.map((run) => (run.fixed ? run : run.seen ? finished(run) : { ...run, seen: true }))
      return json(200, { backtests: listed.reverse() })
    }
    const run = state.backtests.find((r) => path === '/backtests/' + r.run_id)
    if (run) {
      return json(200, run.status !== 'succeeded' ? run : { ...run, trades: [
        { seq: 1, trade_date: '2026-11-03', symbol: '005930', name: '삼성전자', entry_at: '09:11', exit_at: '15:20', entry_price_krw: 84500, exit_price_krw: 85200, qty: 3, exit_reason: 'time', net_pnl_krw: 1500, return_pct: 0.59 },
        { seq: 2, trade_date: '2026-11-04', symbol: '005930', name: '삼성전자', entry_at: '09:20', exit_at: '09:48', entry_price_krw: 86000, exit_price_krw: 81400, qty: 3, exit_reason: 'stop', net_pnl_krw: -14000, return_pct: -5.43 }] })
    }
    // Automatic trading: the halt, the switch of one KIS account, assignments, and the plans of the day.
    state.trading ??= { halted: true, watcher_seen_at: '2026-11-30T02:59:30Z', account: { account_id: '7', account_alias: '한투 계좌', broker: 'kis', connection_status: 'connected', orders_supported: true,
      auto_enabled: false, max_order_krw: null, daily_loss_limit_krw: null, stop: null }, assignments: [], plans: [] }
    const t = state.trading
    const other = { account_id: '8', account_alias: '키움 주계좌', broker: 'kiwoom', connection_status: 'connected', orders_supported: false, auto_enabled: false, max_order_krw: null, daily_loss_limit_krw: null, stop: null }
    if (path === '/trading/reconciliation' && state.reconciliation) return json(200, state.reconciliation)
    if (path === '/trading') return json(200, { halted: t.halted, watcher_seen_at: t.watcher_seen_at, accounts: [{ auto_sell_enabled: true, ...t.account }, other], plans: t.plans, closed_today_count: t.closed_today_count })
    if (path === '/trading/control') return (t.halted = request.postDataJSON().halted), json(200, { halted: t.halted })
    if (path === '/accounts/7/trading/auto-sell') {
      Object.assign(t.account, request.postDataJSON())
      return json(200, { auto_sell_enabled: request.postDataJSON().auto_sell_enabled })
    }
    if (path === '/accounts/7/trading') {
      const body = request.postDataJSON()
      Object.assign(t.account, { auto_enabled: body.auto_enabled, max_order_krw: String(body.max_order_krw), daily_loss_limit_krw: body.daily_loss_limit_krw === null ? null : String(body.daily_loss_limit_krw) })
      return json(200, t.account)
    }
    if (path === '/accounts/7/trading/stops/1/resolution') return (t.account.stop = null), json(200, t.account)
    // `wideKeys` are the strategies that can run on every stock with bars.
    if (path === '/assignments' && method === 'GET') return json(200, { assignments: t.assignments, group_limit: 30, wide_symbol_count: 1020, wide_strategy_keys: state.wideKeys ?? [] })
    if (path === '/assignments' && method === 'POST') {
      const body = request.postDataJSON()
      t.assignments.push({ assignment_id: String(t.assignments.length + 1), account_id: body.account_id, account_alias: '한투 계좌', version_id: body.version_id, strategy_name: '예시 시초 돌파',
        version_no: (state.versions as { version_id: string; version_no: number }[]).find((v) => v.version_id === body.version_id)?.version_no ?? 0, version_status: 'passed',
        ...(body.universe === 'bars_all'
          ? { universe: 'bars_all', watch_group_id: null, watch_group_name: null, symbol_count: 1020, candidates_today: 37, candidates_ready: true }
          : { universe: 'watch_group', watch_group_id: body.watch_group_id, watch_group_name: '반도체 대형', symbol_count: 1 }),
        budget_krw: String(body.budget_krw), budget_pct: body.budget_pct ? String(body.budget_pct) : null,
        budget_applied_krw: String(body.budget_pct ? Math.floor((Number(t.account.equity_krw ?? 0) * body.budget_pct) / 100) : body.budget_krw),
        max_positions: body.max_positions, enabled: true, plans_today: 0, plans_open: 0 })
      return json(201, t.assignments.at(-1))
    }
    const assignment = t.assignments.find((a: { assignment_id: string }) => path === '/assignments/' + a.assignment_id)
    if (assignment && method === 'PUT') return Object.assign(assignment, { enabled: request.postDataJSON().enabled, budget_krw: String(request.postDataJSON().budget_krw) }), json(200, assignment)
    if (assignment && method === 'DELETE') return (t.assignments = t.assignments.filter((a: unknown) => a !== assignment)), route.fulfill({ status: 204 })
    // The record of plans: one traded round and one that never got a signal, and the replay of the first.
    const planRows: Record<string, any>[] = (state as Record<string, any>).planRows ?? [
      { plan_id: '31', trade_date: '2026-11-30', account_id: '7', account_alias: '한투 계좌', symbol: '005930', name: '삼성전자', strategy_name: '예시 추세', version_no: 10, state: 'closed', close_reason: 'trail', signal_at: '09:21', entry_qty: 9, bought_krw: 91980, sold_krw: 92610, pnl_krw: 630, closed_at: '2026-11-30T01:10:00Z' },
      { plan_id: '32', trade_date: '2026-11-30', account_id: '7', account_alias: '한투 계좌', symbol: '000660', name: 'SK하이닉스', strategy_name: '예시 추세', version_no: 10, state: 'closed', close_reason: 'expired', signal_at: null, entry_qty: 0, bought_krw: 0, sold_krw: 0, pnl_krw: null, closed_at: '2026-11-30T05:30:00Z' },
    ]
    if (path === '/trading/plans') return json(200, { start: new URL(request.url()).searchParams.get('start'), end: '2026-11-30', plans: new URL(request.url()).searchParams.get('start') === new URL(request.url()).searchParams.get('end') ? [] : state.planRows ?? planRows })
    // Fills of automatic orders beside the price their decision saw. `prices` sets the rows; a day alone has none.
    if (path === '/trading/execution-prices') {
      const asked = new URL(request.url()).searchParams
      const rows: Record<string, any>[] = asked.get('start') === asked.get('end') ? [] : (state.prices ?? [])
      const sum = (list: Record<string, any>[]) => {
        const compared = list.filter((r) => r.diff_krw !== null)
        const cost = compared.reduce((n, r) => n + r.cost_krw, 0)
        const base = compared.reduce((n, r) => n + r.expected_price_krw * r.fill_qty, 0)
        return { fills: list.length, compared: compared.length, qty: compared.reduce((n, r) => n + r.fill_qty, 0), cost_krw: compared.length ? cost : null, diff_pct: base ? Math.round((cost / base) * 100_000) / 1000 : null }
      }
      const keys = [...new Set(rows.map((r) => r.version_no))]
      return json(200, { start: asked.get('start'), end: asked.get('end'), total: sum(rows), comparisons: rows,
        versions: keys.map((k) => ({ version_id: k === null ? null : String(k), strategy_name: rows.find((r) => r.version_no === k)!.strategy_name, version_no: k, ...sum(rows.filter((r) => r.version_no === k)) })) })
    }
    // Candidates that never became a plan. `skips` sets the rows; the server's limit is the one the screen asks for.
    if (path === '/trading/skipped-candidates') {
      const asked = new URL(request.url()).searchParams
      const all: { reason: string }[] = asked.get('start') === asked.get('end') ? [] : (state.skips ?? [])
      const counts: Record<string, number> = {}
      for (const s of all) counts[s.reason] = (counts[s.reason] ?? 0) + 1
      state.skipAsked = asked.toString()
      return json(200, { start: asked.get('start'), end: asked.get('end'), total: all.length, counts, skips: all.slice(0, state.skipCap ?? Number(asked.get('limit'))) })
    }
    const onePlan = path.match(/^\/trading\/plans\/(\d+)(\/replays)?$/)
    if (onePlan) {
      const found = planRows.find((p) => p.plan_id === onePlan[1])
      if (!found) return json(404, { code: 'plan_not_found', field: 'plan_id', retryable: false })
      if (onePlan[2])
        return json(200, { plan_id: found.plan_id, ready: true, missing: null, traded: true, skipped: {}, first_difference: state.replayDiffers ? '수량' : null, rows: [
          { label: '진입 신호', actual: '09:21', replayed: '09:21', verdict: 'same' }, { label: '수량', actual: '9주', replayed: state.replayDiffers ? '12주' : '9주', verdict: state.replayDiffers ? 'different' : 'same' },
          { label: '진입가', actual: '10,220원', replayed: '10,220원', verdict: 'same' }, { label: '청산 사유', actual: 'trail', replayed: 'trail', verdict: 'same' },
          { label: '청산가', actual: '10,290원', replayed: '10,282원', verdict: 'same' }, { label: '손익', actual: '630원', replayed: '310원', verdict: 'info' }] })
      return json(200, { ...found, budget_krw: 500000, line_price_krw: 10200, candidate_line_krw: 10200, chase_limit_krw: 10400, atr_pct: 4, stop_pct: 4, trail_pct: 3, exit_time: '15:20', hold_days: 5, avg_entry_krw: found.entry_qty ? 10220 : null,
        avg_exit_krw: found.entry_qty ? 10290 : null, signal_price_krw: found.entry_qty ? 10210 : null, skip_reason: null, created_at: '2026-11-30T00:00:00Z',
        events: found.entry_qty ? [{ at: '2026-11-30T00:00:05Z', kind: 'created', detail: { by: 'assignment', atr_pct: 4 } }, { at: '2026-11-30T00:22:05Z', kind: 'signal', detail: { minute: '09:21', line: 10200, price: 10210, qty: 9 } }] : [{ at: '2026-11-30T00:00:05Z', kind: 'created', detail: { by: 'assignment', atr_pct: 4 } }],
        orders: found.entry_qty ? [{ intent_id: '1', purpose: 'entry', side: 'buy', qty: 9, limit_price_krw: 10260, status: 'done', hold_reason: null, reason: null, filled_qty: 9, order_id: null }] : [] })
    }
    // Keys of outside services. Each service accepts the key of forty a's. `state.keys` holds what is stored, `state.ai` the chosen model.
    const serviceKey = path.match(/^\/settings\/service-keys(?:\/([a-z_]+)(\/checks|\/models)?)?$/)
    if (serviceKey || path === '/settings/ai') {
      const keys = (state.keys ??= {}) as Record<string, string>
      const list: [string, string, string, string][] = [['dart', 'DART 전자공시', 'data', '국내 종목의 공시와 재무 자료'], ['tavily', 'Tavily', 'data', '뉴스와 웹 검색'], ['finnhub', 'Finnhub', 'data', '미국 종목의 재무 지표'],
        ['anthropic', 'Anthropic Claude', 'ai', '리포트와 판단에 쓰는 AI'], ['openai', 'OpenAI', 'ai', '리포트와 판단에 쓰는 AI'], ['google', 'Google Gemini', 'ai', '리포트와 판단에 쓰는 AI'],
        // Coding agents signed in on the server: no key. Claude Code is installed here, Codex is not.
        ['claude_code', 'Claude Code', 'ai', '키 없이 쓰는 AI'], ['codex', 'Codex', 'ai', '키 없이 쓰는 AI']]
      const agent = (p: string) => p === 'claude_code' || p === 'codex'
      const row = (p: string) => {
        const [provider, name, category, purpose] = list.find((x) => x[0] === p)!
        return { provider, access: agent(p) ? 'agent' : 'key', installed: agent(p) ? p === 'claude_code' : null, name, category, purpose, configured: !!keys[p], key_hint: keys[p] && !agent(p) ? '••••' + keys[p].slice(-4) : null, verified_at: keys[p] ? '2026-12-01T01:00:00Z' : null }
      }
      const chosen = () => (state.ai && keys[state.ai.provider] ? state.ai : { provider: null, model: null })
      if (path === '/settings/ai') return (state.ai = request.postDataJSON().provider ? request.postDataJSON() : null), json(200, chosen())
      const [, provider, sub] = serviceKey!
      if (!provider) return json(200, { services: list.map((x) => row(x[0])), ai: chosen() })
      if (sub === '/checks' && agent(provider)) return provider === 'codex' ? json(422, { code: 'agent_not_installed', field: 'provider', retryable: false }) : ((keys[provider] = 'agent'), json(200, row(provider)))
      if (sub === '/models' && agent(provider)) return json(200, { models: [{ id: 'sonnet', name: 'Claude Sonnet' }, { id: 'haiku', name: 'Claude Haiku' }] })
      if (sub === '/models') return json(200, { models: provider === 'anthropic' ? [{ id: 'claude-opus-5-5', name: 'Claude Opus 5.5' }, { id: 'claude-haiku-5-5', name: 'Claude Haiku 5.5' }] : [{ id: 'gpt-5', name: 'gpt-5' }] })
      if (method === 'DELETE') return delete keys[provider], route.fulfill({ status: 204 })
      if (method === 'PUT') {
        const key = request.postDataJSON().api_key
        if (provider === 'dart' && key.length !== 40) return json(422, { code: 'key_format', field: 'api_key', retryable: false })
        if (key !== 'a'.repeat(40)) return json(422, { code: 'key_refused', field: 'api_key', retryable: false, detail: provider === 'dart' ? 'DART 010 등록되지 않은 인증키입니다.' : 'HTTP 401' })
        keys[provider] = key
      }
      return json(200, row(provider))
    }
    // What keeps a stock out of the trade plans. Off until the investor turns it on, and it needs a stored DART key to turn on.
    if (path === '/settings/entry-filters') {
      const hasKey = !!((state.keys ?? {}) as Record<string, string>).dart
      if (method === 'PUT') {
        const wanted = request.postDataJSON().exclude_risk_disclosures
        if (wanted && !hasKey) return json(409, { code: 'dart_key_required', field: 'exclude_risk_disclosures', retryable: false })
        state.excludeRisk = wanted
      }
      return json(200, { exclude_risk_disclosures: !!state.excludeRisk, risk_words: ['유상증자', '감자', '거래정지', '관리종목', '상장폐지', '횡령', '배임', '불성실공시'], risk_days: 30, dart_key: hasKey })
    }
    // The weekly goal and the pass criteria the investor saved.
    if (path === '/settings/goal') {
      if (method === 'PUT') state.goal = request.postDataJSON().weekly_goal_pct
      return json(200, { weekly_goal_pct: state.goal ?? null })
    }
    if (path === '/settings/criteria') {
      const defaults = { min_trades: 30, min_return_pct: 0, min_profit_factor: 1.1, max_drawdown_pct: 10 }
      if (method === 'PUT') state.criteria = request.postDataJSON()
      if (method === 'DELETE') state.criteria = null
      return json(200, { criteria: state.criteria ?? defaults, defaults, custom: !!state.criteria })
    }
    if (path === '/myfin-rules') return json(200, { rules: state.myfinRules ?? [] })
    // Factors: the catalog with its measurements, as the state holds it.
    // Research candidates and the rows of their validation tables.
    if (path.startsWith('/research-candidates')) {
      const list: any[] = (state.candidates ??= [])
      const found = list.find((c) => path.startsWith('/research-candidates/' + c.candidate_id))
      const summary = (id: string | null) => (id ? { run_id: id, strategy_name: id === '2' ? '예시 고가 돌파' : '예시 추세', version_no: 1, start_date: '2026-01-05', end_date: '2026-06-30', trades: 41, return_pct: id === '2' ? 1.1 : 6.2, max_drawdown_pct: 2.4, profit_factor: 1.5, verdict: 'passed' } : null)
      if (path === '/research-candidates' && method === 'GET') return json(200, { candidates: list })
      if (path === '/research-candidates' && method === 'POST') {
        const made = { candidate_id: String(list.length + 1), ...request.postDataJSON(), revision: request.postDataJSON().revision || null, status: 'open', decided_at: null, created_at: '2026-12-02T01:00:00Z', validations: [] }
        return list.unshift(made), json(201, made)
      }
      if (found && path.endsWith('/validations') && method === 'POST') {
        const body = request.postDataJSON()
        found.validations.push({ validation_id: String(found.validations.length + 1), run: summary(body.run_id), compare: summary(body.compare_run_id), counter_example: body.counter_example || null, note: null, created_at: '2026-12-02T01:10:00Z' })
        return json(201, found)
      }
      if (found && method === 'PUT') {
        if (request.postDataJSON().status === 'adopted' && !found.validations.length) return json(409, { code: 'candidate_not_validated', field: 'status', retryable: false })
        return Object.assign(found, { status: request.postDataJSON().status }), json(200, found)
      }
      return json(404, { code: 'candidate_not_found', field: 'candidate_id', retryable: false })
    }
    // Trials of rule combinations: a request is answered with the finished trial the test prepared.
    if (path === '/combination-trials' && method === 'GET') return json(200, { trials: state.trials ?? [] })
    if (path === '/combination-trials' && method === 'POST') return (state.trialAsked = request.postDataJSON()), (state.trials = [state.trialDone]), json(202, state.trialDone)
    if (path === '/combination-trials/9/strategies') {
      const body = request.postDataJSON()
      if (body.name === '예시 고가 돌파') return json(409, { code: 'strategy_name_taken', field: 'name', retryable: false })
      return (state.registered = body), json(201, { strategy_id: '1', key: 'composed:1', name: body.name, description: '', version_id: '1' })
    }
    if (path === '/factors' && method === 'POST') {
      const body = request.postDataJSON()
      if (state.factors.some((f: { name: string }) => f.name === body.name)) return json(409, { code: 'factor_name_taken', field: 'name', retryable: false })
      const made = { key: 'u.' + body.formula + '.' + body.period, name: body.name, group: '모멘텀', source: '직접 등록', formula: '종가를 ' + body.period + '일 전 종가로 나눈 값에서 1을 뺀다', unit: '%', kind: 'value', period: '일봉',
        available: '그날 장 마감 뒤. 다음 거래일의 시가부터 쓴다.', strategies: [], custom: true, stat: null }
      return state.factors.push(made), json(201, made)
    }
    if (path.startsWith('/factors/') && method === 'DELETE') return (state.factors = state.factors.filter((f: { key: string }) => '/factors/' + f.key !== path)), route.fulfill({ status: 204 })
    if (path === '/factors') return json(200, { factors: state.factors ?? [], templates: state.templates ?? [], period_min: 2, period_max: 120 })
    // Deposits and withdrawals of an account. `flowsCollected` says whether the broker lists them.
    const flows = path.match(/^\/accounts\/(\d+)\/cash-flows(?:\/(\d+))?$/)
    if (flows) {
      state.flows ??= []
      if (method === 'GET') return json(200, { collected: !!state.flowsCollected, cash_flows: state.flows })
      if (method === 'POST') {
        const sent = request.postDataJSON()
        state.flows.unshift({ flow_id: String(state.flows.length + 10), flow_date: sent.flow_date, direction: sent.direction, category: 'transfer', amount_krw: String(sent.amount_krw), remark: sent.remark || null, source: 'manual' })
        return json(201, state.flows[0])
      }
      state.flows = state.flows.filter((f: { flow_id: string }) => f.flow_id !== flows[2])
      return route.fulfill({ status: 204 })
    }
    // Notifications: channels are kept in the state. An address outside Discord and Slack is refused, and a test send fails while `hookDown` is set.
    state.channels ??= []
    state.sent ??= []
    const shown = (c: Record<string, unknown>) => ({ ...c, url: undefined })
    if (path === '/notifications') return json(200, { channels: state.channels.map(shown), kinds: ['order_sent', 'order_accepted', 'order_rejected', 'filled', 'order_cancelled', 'account_stopped', 'daily_briefing', 'public_offer', 'paper_signal', 'watcher_stalled', 'risk_disclosure', 'job_failed'], channel_limit: 5, recent: state.sent })
    if (path === '/notifications/daily-briefing' && method === 'POST') {
      const enabled = state.channels.filter((c: { enabled: boolean }) => c.enabled)
      if (!enabled.length) return json(409, { code: 'no_active_channel', field: 'channel_id', retryable: false })
      if (state.hookDown) return json(502, { code: 'notification_failed', field: 'channel_id', retryable: true, detail: 'HTTP 404' })
      const subscribed = enabled.filter((c: { events: string[] }) => c.events.includes('daily_briefing'))
      const targets = subscribed.length ? subscribed : enabled
      const text = '[오늘의 전략 브리핑] 2026.11.30 현황\n전체 상태: 주문 가능\n실행 중인 전략 (2개)'
      const note = { notification_id: String(state.sent.length + 10), created_at: '2026-11-30T03:05:00Z', kind: 'daily_briefing', text, status: 'sent', error: null }
      state.sent.unshift(note)
      for (const c of targets) Object.assign(c, { last_sent_at: '2026-11-30T03:05:00Z', last_error: null })
      return json(200, { notification_id: note.notification_id, sent_channels: targets.length, text })
    }
    // Sending a failed notification again: it reaches the channel unless `hookDown` is set.
    const resent = state.sent.find((n: { notification_id: string }) => path === '/notifications/' + n.notification_id + '/deliveries')
    if (resent && method === 'POST') {
      state.resends = (state.resends ?? 0) + 1
      if (state.hookDown) return json(502, { code: 'notification_failed', field: 'notification_id', retryable: true, detail: 'HTTP 404' })
      return Object.assign(resent, { status: 'sent', error: null }), json(200, { ...resent, attempts: 6, sent_at: '2026-11-30T03:00:00Z' })
    }
    if (path === '/notifications/channels' && method === 'POST') {
      const body = request.postDataJSON()
      if (!/^https:\/\/(discord\.com\/api\/webhooks|hooks\.slack\.com\/services)\/./.test(body.url)) return json(422, { code: 'invalid_webhook', field: 'url', retryable: false })
      state.channels.push({ channel_id: String(state.channels.length + 1), kind: body.url.includes('slack') ? 'slack' : 'discord', url_hint: '••••' + body.url.slice(-4), events: body.events, enabled: true, last_sent_at: null, last_error: null })
      return json(201, shown(state.channels.at(-1)))
    }
    const channel = state.channels.find((c: { channel_id: string }) => path.startsWith('/notifications/channels/' + c.channel_id))
    if (channel && path.endsWith('/test')) {
      if (state.hookDown) return (channel.last_error = 'HTTP 404'), json(502, { code: 'notification_failed', field: 'channel_id', retryable: true, detail: 'HTTP 404' })
      return Object.assign(channel, { last_sent_at: '2026-11-30T03:00:00Z', last_error: null }), json(200, channel)
    }
    if (channel && method === 'PUT') return Object.assign(channel, { events: request.postDataJSON().events, enabled: request.postDataJSON().enabled }), json(200, channel)
    if (channel && method === 'DELETE') return (state.channels = state.channels.filter((c: unknown) => c !== channel)), route.fulfill({ status: 204 })
    // The audit log: newest first, two to a page, so the test can ask for the page before.
    state.audit ??= []
    if (path === '/audit') {
      const query = new URL(request.url()).searchParams
      const found = state.audit.filter((e: { action: string; audit_id: string }) => (!query.get('group') || e.action.startsWith(query.get('group') + '.')) && (!query.get('before') || Number(e.audit_id) < Number(query.get('before'))))
      return json(200, { events: found.slice(0, 2), next_before: found.length > 2 ? found[1].audit_id : null, groups: ['trading', 'assignment', 'account', 'notification', 'session', 'user'] })
    }
    const record = state.audit.find((e: { audit_id: string }) => path === '/audit/' + e.audit_id)
    if (record) return json(200, record)
    if (path.startsWith('/audit/')) return json(404, { code: 'audit_not_found', field: 'audit_id', retryable: false })
    if (path === '/daytrade' && method === 'GET') {
      state.daytrade ??= {
        today: '2026-12-09',
        config: { config_id: '1', enabled: true, mode: 'shadow', account_id: '3', version_id: '19', watch_group_id: '38', budget_krw: '1000000', max_positions: 3, updated_at: '2026-12-09T00:00:00Z' },
        session: {
          status: 'connected', ws_connected: true, subscribed_count: 10, tick_count: 1420,
          last_tick_at: '2026-12-09T00:35:00Z', heartbeat_at: '2026-12-09T00:35:02Z', active_mode: 'shadow', last_error: null,
          watchlist_state: [
            { assignment_id: '15', strategy_name: '비과세 ETF 실시간 ORB 단타', version_no: 3, symbol: '091160', name: 'KODEX 반도체', prev_close_krw: 91920, price_krw: 92450, ask1_krw: 92455, bid1_krw: 92450, line_label: 'OR 30분 고점', line_krw: 92300, or_high_krw: 92300, or_low_krw: 91800, gap_pct: 0.2, distance_pct: 0.16, state: 'holding', actionable: true, skip_reason: null, entry_price_krw: 92305, qty: 10, stop_krw: 90920, trail_krw: null, pnl_pct: 0.16, updated_at: '09:35:00' },
            { assignment_id: '15', strategy_name: '비과세 ETF 실시간 ORB 단타', version_no: 3, symbol: '466920', name: 'SOL 조선TOP3플러스', prev_close_krw: 18580, price_krw: 19200, ask1_krw: 19205, bid1_krw: 19200, line_label: 'OR 30분 고점', line_krw: 19100, or_high_krw: 19100, or_low_krw: 18900, gap_pct: 3.1, distance_pct: 0.52, state: 'skipped', actionable: false, skip_reason: 'gap_out_of_range', entry_price_krw: null, qty: 0, stop_krw: null, trail_krw: null, pnl_pct: null, updated_at: '09:35:00' },
          ],
        },
        summary: { trade_date: '2026-12-09', entries: 1, exits: 0, skips: 1, avg_slippage_bps: 0.54, avg_latency_ms: 12, net_pnl_krw: '0' },
        events: [
          { event_id: '10', trade_date: '2026-12-09', symbol: '091160', name: 'KODEX 반도체', mode: 'shadow', event_type: 'entry', reason: 'or_breakout', trigger_price_krw: '92300', quoted_price_krw: '92305', fill_price_krw: '92305', slippage_bps: '0.54', qty: 10, pnl_krw: null, return_pct: null, latency_ms: 12, created_at: '2026-12-09T00:31:02Z' },
        ],
        assignments: [
          { assignment_id: '15', account_id: '3', account_alias: '한국투자 실전', version_id: '19', strategy_key: 'etf_ws_orb', strategy_name: '비과세 ETF 실시간 ORB 단타', version_no: 3, version_status: 'passed', watch_group_id: '38', watch_group_name: 'ETF 단타 1X 고변동 10종', symbol_count: 10, budget_krw: '1000000', max_positions: 3, enabled: true, params: { or_minutes: 30 }, backtest_run_id: '89', backtest_return_pct: 29.69, backtest_profit_factor: 1.4, backtest_mdd_pct: 8.6 },
        ],
        accounts: [{ account_id: '3', account_alias: '한국투자 실전', broker: 'kis', environment: 'real', connection_status: 'connected' }],
        versions: [{ version_id: '19', strategy_id: '11', strategy_key: 'etf_ws_orb', strategy_name: '비과세 ETF 실시간 ORB 단타', version_no: 3, status: 'passed', note: '1X', params: { or_minutes: 30 }, backtest_run_id: '89', backtest_return_pct: 29.69, backtest_profit_factor: 1.4, backtest_mdd_pct: 8.6 }],
        groups: [{ group_id: '38', name: 'ETF 단타 1X 고변동 10종', symbol_count: 10 }],
      }
      const m = new URL(request.url()).searchParams.get('mode')
      const filtered = m ? state.daytrade.events.filter((e: { mode: string }) => e.mode === m) : state.daytrade.events
      // The server answers for the day it was asked, as its summary says.
      const asked = new URL(request.url()).searchParams.get('trade_date')
      return json(200, { ...state.daytrade, events: filtered, summary: { ...state.daytrade.summary, trade_date: asked ?? state.daytrade.summary.trade_date } })
    }
    if (path === '/daytrade/config' && method === 'PUT') {
      const b = request.postDataJSON()
      state.daytrade.config = { ...state.daytrade.config, enabled: b.enabled, mode: b.mode, budget_krw: String(b.budget_krw), max_positions: b.max_positions }
      return json(200, state.daytrade.config)
    }
    return json(404, { code: 'not_found', field: null, retryable: false })
  })
}

test('a new server: make the first account, connect a broker account, and see its holdings', async ({ page }) => {
  await serve(page, { user: null, signupOpen: true, accounts: [] })
  await page.goto('/#/dashboard')
  // Without a session every address leads to the login, and the menu is not offered.
  await expect(page).toHaveURL(/#\/login$/)
  await expect(page.getByRole('heading', { name: '계정 만들기' })).toBeVisible()
  await expect(page.getByRole('navigation', { name: '주 메뉴' })).toHaveCount(0)
  await page.getByLabel('아이디').fill('investor')
  await page.getByLabel('비밀번호', { exact: true }).fill('long-enough-password')
  await page.getByLabel('비밀번호 확인').fill('another-password')
  await page.getByRole('button', { name: '계정 만들기' }).click()
  await expect(page.getByRole('alert')).toHaveText('두 비밀번호가 다릅니다. 같은 비밀번호를 한 번 더 입력하세요.')
  await expect(page.getByLabel('비밀번호 확인')).toBeFocused()
  await page.getByLabel('비밀번호 확인').fill('long-enough-password')
  await page.getByRole('button', { name: '계정 만들기' }).click()

  // A new account starts at the account connection, with nothing connected.
  await expect(page).toHaveURL(/#\/settings$/)
  const main = page.locator('main[data-screen="settings"]')
  await expect(main.getByRole('heading', { level: 1 })).toHaveText('계좌 연결 설정')
  await expect(main.getByText('연결한 계좌가 없습니다.')).toBeVisible()
  await main.getByRole('button', { name: '계좌 추가' }).click()
  const dialog = page.getByRole('dialog', { name: '계좌 추가' })
  await dialog.getByLabel('계좌 이름').fill('키움 주계좌')
  await dialog.getByLabel('앱 키').fill('wrong-key')
  await dialog.getByLabel('시크릿').fill('secret')
  await dialog.getByRole('button', { name: '확인하고 연결' }).click()
  // A refused key keeps the dialog open, says why next to the key, and puts the cursor there.
  await expect(dialog.getByRole('alert')).toContainText('증권사가 이 앱 키와 시크릿을 받아들이지 않았습니다.')
  await expect(dialog.getByLabel('앱 키')).toBeFocused()
  await dialog.getByLabel('앱 키').fill('good-key')
  await dialog.getByRole('button', { name: '확인하고 연결' }).click()
  await expect(dialog).toBeHidden()
  await expect(main.getByRole('status')).toHaveText('계좌를 연결하고 잔고를 확인했습니다. 키움 주계좌')
  const row = main.getByRole('listitem', { name: '키움 주계좌' })
  await expect(row).toContainText('연결됨')
  // What is done to an account is a labeled action button on its own row, aligned on one line at equal height.
  for (const name of ['연결 확인 키움 주계좌', '키 교체 키움 주계좌', '연결 해제 키움 주계좌']) await expect(row.getByRole('button', { name })).toBeVisible()
  const tools = await row.locator('.tool-button').evaluateAll((list) => list.map((el) => el.getBoundingClientRect()).map((r) => [Math.round(r.y), Math.round(r.height)]))
  expect(new Set(tools.map((t) => t.join())).size).toBe(1)
  await expect(row).toContainText('••••5678')

  await row.getByRole('link', { name: '보유 종목 키움 주계좌' }).click()
  await expect(page).toHaveURL(/#\/portfolio\?account=1$/)
  const portfolio = page.locator('main.portfolio')
  await expect(portfolio.locator('.asset-total')).toHaveText('4,428,000원')
  await expect(portfolio.locator('.portfolio-overview dl')).toContainText('매수 가능액2,350,000원')
  const summary = portfolio.getByRole('region', { name: '계좌 자산 요약' })
  const controls = (await summary.locator('.scope-title').boundingBox())!
  const bounds = (await summary.boundingBox())!
  for (const value of await summary.locator('dd').all()) {
    const box = (await value.boundingBox())!
    expect(box.x + box.width).toBeLessThanOrEqual(bounds.x + bounds.width)
    if (page.viewportSize()!.width >= 1200) {
      expect(box.x + box.width).toBeLessThan(controls.x)
      expect(box.y + box.height / 2).toBeGreaterThan(controls.y)
      expect(box.y + box.height / 2).toBeLessThan(controls.y + controls.height)
    }
  }
  const labels = await summary.locator('dt').evaluateAll(items => items.map(item => item.getBoundingClientRect().y))
  if (page.viewportSize()!.width >= 1200) expect(new Set(labels).size).toBe(1)
  // The refresh and the link to the connection are icons beside the account picker, in the same row and of the same height.
  const picker = await summary.getByRole('combobox').boundingBox()
  for (const name of ['잔고 새로 확인', '계좌 연결 설정']) {
    const box = await portfolio.getByRole(name === '잔고 새로 확인' ? 'button' : 'link', { name }).boundingBox()
    expect(Math.abs(box!.y - picker!.y)).toBeLessThanOrEqual(1)
    expect(Math.abs(box!.height - picker!.height)).toBeLessThanOrEqual(1)
  }
  await expect(portfolio.getByText('마지막 잔고 확인')).toHaveCount(0)
  const table = portfolio.getByRole('table', { name: '보유 종목' })
  await expect(table.getByRole('row').filter({ hasText: '삼성전자' })).toContainText('24주')
  await expect(table.getByRole('row').filter({ hasText: '삼성전자' })).toContainText('2,028,000원')
  // A stock that cannot be traded says so in its row. The row shows the most serious state only, to stay on one line.
  const halted = table.getByRole('row').filter({ hasText: '제이스코홀딩스' })
  await expect(halted.locator('.badge')).toHaveText(['거래정지'])
  await expect(table.getByRole('row').filter({ hasText: '삼성전자' }).locator('.badge')).toHaveCount(0)
  // A row of the holdings grid is one line.
  const heights = await table.locator('tbody tr').evaluateAll((rows) => rows.map((r) => r.getBoundingClientRect().height))
  expect(Math.max(...heights)).toBeLessThanOrEqual(56)
})

test('portfolio tabs show the combined balance, an individual account and the watchlist on every screen size', async ({ page }) => {
  const accounts = ['키움 주계좌', '한국투자 연금계좌'].map((account_alias, i) => ({
    account_alias, account_id: String(i + 1), account_number_masked: '••••000' + i,
    connection_status: 'connected', last_successful_sync_at: '2026-11-30T03:00:00Z',
    equity_krw: i ? '200000' : '79300000', cash_krw: i ? '50000' : '37200000', buying_power_krw: i ? '50000' : '36000000',
    positions: i ? [] : [{ symbol: '005930', name: '삼성전자', position_qty: 100, value_krw: '42100000', price_krw: '421000', valuation_pnl_krw: '-7654321' }],
  }))
  await serve(page, { user: 'investor', signupOpen: false, accounts })
  for (const width of [390, 768, 1024, 1200, 1440]) {
    await page.setViewportSize({ width, height: 844 })
    await page.goto('/#/portfolio?account=2')
    const summary = page.getByRole('region', { name: '계좌 자산 요약' })
    const tabs = page.getByRole('navigation', { name: '포트폴리오', exact: true })
    await expect(tabs.getByRole('link')).toHaveText(['전체', '계좌별', '관심종목'])
    await expect(tabs.getByRole('link', { name: '계좌별' })).toHaveAttribute('aria-current', 'page')
    await expect(summary.locator('.asset-total')).toHaveText('200,000원')
    await expect(summary.getByRole('combobox')).toHaveValue('2')
    const layout = () => summary.locator('select, .tool-button, dt').evaluateAll(items => items.map(el => {
      const { x, y } = el.getBoundingClientRect()
      return [Math.round(x), Math.round(y)]
    }))
    const secondAccountLayout = await layout()
    await tabs.getByRole('link', { name: '전체' }).click()
    await expect(summary.locator('.asset-total')).toHaveText('79,500,000원')
    await expect(summary.getByRole('combobox')).toHaveCount(0)
    await expect(page.getByRole('table', { name: '보유 종목' })).toContainText('삼성전자')
    await tabs.getByRole('link', { name: '계좌별' }).click()
    await expect(summary.locator('.asset-total')).toHaveText('79,300,000원')
    expect(await layout()).toEqual(secondAccountLayout)
    await summary.getByRole('combobox').selectOption('2')
    await page.reload()
    await expect(summary.locator('.asset-total')).toHaveText('200,000원')
    await tabs.getByRole('link', { name: '관심종목' }).click()
    await expect(tabs.getByRole('link', { name: '관심종목' })).toHaveAttribute('aria-current', 'page')
    await expect(tabs.getByRole('link')).toHaveText(['전체', '계좌별', '관심종목'])
  }
})

test('log out, a wrong password, a login that lands on the dashboard, and a login that returns to the address it interrupted', async ({ page }) => {
  await serve(page, { user: 'investor', signupOpen: false, accounts: [] })
  await page.goto('/#/portfolio')
  await expect(page.locator('main.portfolio').getByText('연결한 계좌가 없습니다.')).toBeVisible()
  // A screen that still shows example data says so.
  await page.goto('/#/market')
  await expect(page.getByRole('note')).toContainText('이 화면은 아직 예시 데이터입니다.')
  await page.getByRole('link', { name: '로그아웃' }).click()
  await expect(page).toHaveURL(/#\/login$/)
  await expect(page.getByRole('heading', { name: '로그인', exact: true })).toBeVisible()
  // Sign-up is closed once the server has its user.
  await expect(page.getByRole('button', { name: '계정 만들기' })).toHaveCount(0)
  await page.getByLabel('아이디').fill('investor')
  await page.getByLabel('비밀번호').fill('wrong-password')
  await page.getByRole('button', { name: '로그인' }).click()
  await expect(page.getByRole('alert')).toHaveText('아이디 또는 비밀번호가 맞지 않습니다.')
  await page.getByLabel('비밀번호').fill('long-enough-password')
  await page.getByRole('button', { name: '로그인' }).click()
  // After a logout the login starts at the dashboard, not at the screen the logout was pressed on.
  await expect(page).toHaveURL(/#\/dashboard$/)
  // An address opened without a session is where the login returns to.
  await page.getByRole('link', { name: '로그아웃' }).click()
  await expect(page).toHaveURL(/#\/login$/)
  await page.goto('/#/watch?group=1')
  await expect(page).toHaveURL(/#\/login$/)
  await page.getByLabel('아이디').fill('investor')
  await page.getByLabel('비밀번호').fill('long-enough-password')
  await page.getByRole('button', { name: '로그인' }).click()
  await expect(page).toHaveURL(/#\/watch\?group=1$/)
})

test('주간 수익률은 마지막 점의 가장자리와 값이 없는 날도 구분한다', async ({ page }) => {
  const state = { user: 'investor', signupOpen: false, accounts: [{ account_id: '1' }], weekDays: [
    { date: '2026-11-30', return_pct: 0 }, { date: '2026-12-01', return_pct: null },
    { date: '2026-12-02', return_pct: -1.25 }, { date: '2026-12-03', return_pct: 12.6 },
    { date: '2026-12-04', return_pct: 12.6 },
  ] }
  await serve(page, state)
  await page.goto('/#/dashboard')
  const chart = page.locator('.weekly-return')
  const bands = chart.locator('.chart-bands rect')
  const tip = chart.getByRole('tooltip')
  await bands.nth(2).focus()
  await expect(tip).toContainText('12.01 수익률 미확인')
  await page.keyboard.press('ArrowRight')
  await expect(tip).toContainText('12.02 수익률 -1.25%')
  const last = bands.last()
  const bounds = (await last.boundingBox())!
  const position = { x: bounds.width - 2, y: 12 }
  if (test.info().project.use.hasTouch) await last.tap({ position })
  else await last.click({ position })
  await page.mouse.move(0, 0)
  await expect(tip).toContainText('12.04 수익률 12.60%')
})

test('계좌별 포트폴리오: 고른 계좌의 수익률 차트를 보여 주고, 기간은 주소에 남으며, 전체와 대시보드에는 계좌별 차트가 없다', async ({ page }) => {
  const accounts = ['키움 주계좌', '한투 계좌'].map((account_alias, i) => ({
    account_alias, account_id: String(i + 1), account_number_masked: '••••000' + i, connection_status: 'connected', last_successful_sync_at: '2026-11-30T03:00:00Z',
    equity_krw: '4400000', cash_krw: '400000', buying_power_krw: '400000', positions: [],
  }))
  await page.clock.setFixedTime(new Date('2026-11-30T06:00:00Z'))
  const state: Record<string, any> = { user: 'investor', signupOpen: false, accounts }
  await serve(page, state as never)
  await page.route('**/api/accounts/2/cash-flows', (route) => route.fulfill({ json: { collected: false, cash_flows: [] } }))
  await page.goto('/#/portfolio?view=accounts')
  const card = page.locator('section.period-return')
  await expect(card.getByRole('heading', { level: 2 })).toHaveText('이번 주 수익률 평가손익 포함')
  await expect(card).toContainText('+4,000원 +0.08%')
  // The weekly goal is one goal for all accounts, so one account does not show it.
  await expect(card.getByRole('link', { name: /목표/ })).toHaveCount(0)
  expect(state.performanceAsks.at(-1)).toBe('2026-11-30/2026-11-30/1')
  // Another account asks for itself.
  await page.getByRole('region', { name: '계좌 자산 요약' }).getByRole('combobox').selectOption('2')
  await expect.poll(() => state.performanceAsks.at(-1)).toBe('2026-11-30/2026-11-30/2')
  // A queried period stays in the address with the account, and a reload shows it again.
  await askPeriod(card, '2026-11-02', '2026-11-30')
  await expect(page).toHaveURL(/#\/portfolio\?account=2&start=2026-11-02&end=2026-11-30$/)
  await page.reload()
  await expect(card.getByRole('heading', { level: 2 })).toHaveText('기간 수익률 평가손익 포함')
  expect(state.performanceAsks.at(-1)).toBe('2026-11-02/2026-11-30/2')
  // Deposits are entered from the card, and closing the dialog asks for the return again.
  const before = state.performanceAsks.length
  await card.getByRole('button', { name: '입출금 기록' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog).toContainText('한투 계좌')
  await page.keyboard.press('Escape')
  await expect(dialog).toBeHidden()
  await expect.poll(() => state.performanceAsks.length).toBeGreaterThan(before)
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  // The combined tab has no return card.
  await page.getByRole('navigation', { name: '포트폴리오', exact: true }).getByRole('link', { name: '전체' }).click()
  await expect(card).toHaveCount(0)
})

// Types two dates into the return card and presses 조회.
async function askPeriod(card: Locator, start: string, end: string) {
  await card.getByLabel('시작일').fill(start)
  await card.getByLabel('종료일').fill(end)
  await card.getByRole('button', { name: '조회', exact: true }).click()
}

test('기간 수익률: 처음에는 이번 주이고, 날짜를 바꾸고 조회해야 반영되며 주소에 남아 새로고침과 뒤로 가기에서 유지된다', async ({ page }) => {
  const state: Record<string, any> = { user: 'investor', signupOpen: false, accounts: [{ account_id: '1' }], goal: 1 }
  await serve(page, state as never)
  await page.goto('/#/dashboard')
  const card = page.locator('section.period-return')
  const start = card.getByLabel('시작일')
  const end = card.getByLabel('종료일')
  const hint = card.locator('.query-hint')
  // The first visit shows this week from /dashboard, Monday to today, with the weekly goal, and does not ask /performance.
  await expect(card.getByRole('heading', { level: 2 })).toHaveText('이번 주 수익률 평가손익 포함')
  await expect(start).toHaveValue('2026-11-30')
  await expect(end).toHaveValue('2026-11-30')
  await expect(card.getByRole('combobox')).toHaveCount(0)
  await expect(card).toContainText('+0.64%')
  await expect(card.getByRole('link', { name: /목표 1\.00%/ })).toBeVisible()
  await expect(card.getByRole('img')).toHaveAccessibleName(/^이번 주 수익률 11\.30: 11\.30 0\.64%, 목표 1\.00%$/)
  await expect(hint).toBeHidden()
  expect(state.performanceAsks ?? []).toEqual([])

  // The fields and 조회 share one line, with 조회 at its right end.
  const line = page.locator('.period-return .period-dates')
  const [startBox, endBox, buttonBox, lineBox] = await Promise.all([start.boundingBox(), end.boundingBox(), card.getByRole('button', { name: '조회', exact: true }).boundingBox(), line.boundingBox()])
  expect(Math.abs(startBox!.y - endBox!.y)).toBeLessThan(1)
  expect(Math.abs(startBox!.y + startBox!.height - (buttonBox!.y + buttonBox!.height))).toBeLessThan(1)
  expect(Math.abs(buttonBox!.x + buttonBox!.width - (lineBox!.x + lineBox!.width))).toBeLessThan(1)
  if (process.env.SHOTS) await card.screenshot({ path: process.env.SHOTS + '/period-week-' + test.info().project.name + '.png' })

  // A changed field alone asks nothing: the chart keeps the queried week, and the card says the field is not applied yet.
  await start.fill('2026-08-31')
  await expect(hint).toHaveText('조회 전 변경 사항 / 그래프는 11.30 기간입니다. 조회를 누르면 반영됩니다.')
  await expect(card.getByRole('heading', { level: 2 })).toHaveText('이번 주 수익률 평가손익 포함')
  await expect(card.getByRole('img')).toHaveAccessibleName(/^이번 주 수익률 11\.30:/)
  await expect(page).toHaveURL(/#\/dashboard$/)
  expect(state.performanceAsks ?? []).toEqual([])
  if (process.env.SHOTS) await card.screenshot({ path: process.env.SHOTS + '/period-unapplied-' + test.info().project.name + '.png' })

  // 조회 asks the server for the dates and draws them without the goal.
  await card.getByRole('button', { name: '조회', exact: true }).click()
  await expect(page).toHaveURL(/#\/dashboard\?start=2026-08-31&end=2026-11-30$/)
  await expect(card.getByRole('heading', { level: 2 })).toHaveText('기간 수익률 평가손익 포함')
  await expect(hint).toBeHidden()
  expect(state.performanceAsks).toEqual(['2026-08-31/2026-11-30'])
  const chart = card.getByRole('img')
  await expect(chart).toHaveAccessibleName(/^기간 수익률 8\.31 ~ 11\.30: 8\.31부터 11\.30까지 66일, 마지막 5\.28%/)
  await expect(card.getByRole('link', { name: /목표|주간 목표/ })).toHaveCount(0)
  await expect(card).toContainText('8.28 대비, 입금 1,000,000원 제외')
  // A long period labels only the days that fit: every label stays apart from the next.
  const labels = await chart.locator('text[y="103"]').evaluateAll((nodes) => nodes.map((n) => (n as SVGTextElement).getBBox()).map((b) => [b.x, b.x + b.width]))
  expect(labels.length).toBeGreaterThan(2)
  for (let i = 1; i < labels.length; i++) expect(labels[i][0]).toBeGreaterThan(labels[i - 1][1])
  const box = (await card.boundingBox())!
  const plot = (await chart.boundingBox())!
  expect(plot.x).toBeGreaterThanOrEqual(box.x)
  expect(plot.x + plot.width).toBeLessThanOrEqual(box.x + box.width)
  if (process.env.SHOTS) await card.screenshot({ path: process.env.SHOTS + '/period-quarter-' + test.info().project.name + '.png' })

  // A reload keeps the period and the fields, and the back button returns through the queried periods to this week.
  await page.reload()
  await expect(start).toHaveValue('2026-08-31')
  await expect(end).toHaveValue('2026-11-30')
  await expect(card.getByRole('img')).toHaveAccessibleName(/^기간 수익률 8\.31 ~ 11\.30:/)
  await askPeriod(card, '2026-11-01', '2026-11-30')
  await expect(page).toHaveURL(/#\/dashboard\?start=2026-11-01&end=2026-11-30$/)
  await expect(card.getByRole('img')).toHaveAccessibleName(/^기간 수익률 11\.01 ~ 11\.30:/)
  await page.goBack()
  await expect(start).toHaveValue('2026-08-31')
  await expect(card.getByRole('img')).toHaveAccessibleName(/^기간 수익률 8\.31 ~ 11\.30:/)
  await page.goBack()
  await expect(page).toHaveURL(/#\/dashboard$/)
  await expect(start).toHaveValue('2026-11-30')
  await expect(card.getByRole('heading', { level: 2 })).toHaveText('이번 주 수익률 평가손익 포함')
})

test('기간 수익률: 예전 주소는 날짜로 풀리고, 잘못된 날짜는 묻기 전에 안내하며, 기록 없는 기간과 실패한 응답은 그렇다고 보인다', async ({ page }) => {
  const state: Record<string, any> = { user: 'investor', signupOpen: false, accounts: [{ account_id: '1' }] }
  await serve(page, state as never)
  // An old ?period= address fills the fields with the dates it stands for and is written as those dates.
  await page.goto('/#/dashboard?period=month')
  const card = page.locator('section.period-return')
  const start = card.getByLabel('시작일')
  const end = card.getByLabel('종료일')
  await expect(start).toHaveValue('2026-11-01')
  await expect(end).toHaveValue('2026-11-30')
  await expect(page).toHaveURL(/#\/dashboard\?start=2026-11-01&end=2026-11-30$/)
  await expect(card.getByRole('img')).toHaveAccessibleName(/^기간 수익률 11\.01 ~ 11\.30:/)
  // React's strict mode in development runs the first ask twice, so the asks are counted as distinct periods.
  expect([...new Set(state.performanceAsks)]).toEqual(['2026-11-01/2026-11-30'])
  const asked = state.performanceAsks.length

  // Wrong dates are stopped before they are asked, with the reason beside the fields. Changing a field takes the note away.
  const alert = card.getByRole('alert')
  await askPeriod(card, '2026-11-20', '2026-11-16')
  await expect(alert).toHaveText('종료일을 시작일과 같거나 이후로 선택하세요.')
  await expect(end).toHaveAttribute('aria-invalid', 'true')
  if (process.env.SHOTS) await card.screenshot({ path: process.env.SHOTS + '/period-invalid-' + test.info().project.name + '.png' })
  await start.fill('2026-11-16')
  await expect(alert).toHaveCount(0)
  await askPeriod(card, '2026-11-16', '2026-12-01')
  await expect(alert).toHaveText('종료일은 오늘(11.30)을 넘을 수 없습니다.')
  await askPeriod(card, '2025-01-01', '2026-11-30')
  await expect(alert).toHaveText('기간은 400일까지 고를 수 있습니다. 시작일을 늦추세요.')
  await start.fill('')
  await card.getByRole('button', { name: '조회', exact: true }).click()
  await expect(alert).toHaveText('시작일과 종료일을 모두 고르세요.')
  expect(state.performanceAsks.length).toBe(asked)
  // The chart still shows the period that was queried.
  await expect(card.getByRole('img')).toHaveAccessibleName(/^기간 수익률 11\.01 ~ 11\.30:/)
  await expect(page).toHaveURL(/#\/dashboard\?start=2026-11-01&end=2026-11-30$/)

  // Chosen dates are asked as they are.
  await askPeriod(card, '2026-11-16', '2026-11-20')
  await expect(page).toHaveURL(/#\/dashboard\?start=2026-11-16&end=2026-11-20$/)
  await expect(card.getByRole('img')).toHaveAccessibleName('기간 수익률 11.16 ~ 11.20: 11.16 0.08%, 11.17 0.16%, 11.18 0.24%, 11.19 0.32%, 11.20 0.40%')

  // A period before the first balance has no record and says so.
  await askPeriod(card, '2026-01-05', '2026-01-09')
  await expect(card).toContainText('이 기간에는 수익률을 계산할 잔고 기록이 없습니다. 다른 기간을 고르세요.')
  await expect(card.getByRole('img')).toHaveCount(0)
  await expect(card.locator('.section-head strong')).toHaveCount(0)
  await expect(card).not.toContainText('대비')

  // A failed answer shows the reason and a retry that asks again.
  state.performanceFails = 1
  await askPeriod(card, '2026-08-31', '2026-11-30')
  await expect(alert).toHaveText('서버에서 오류가 났습니다. 잠시 뒤 다시 시도하세요.')
  await expect(card.getByRole('img')).toHaveCount(0)
  await card.getByRole('button', { name: '다시 시도' }).click()
  await expect(card.getByRole('img')).toBeVisible()
  expect(state.performanceAsks.slice(-2)).toEqual(['2026-08-31/2026-11-30', '2026-08-31/2026-11-30'])
  // The old 올해 starts before the first balance, so it has no base day and nothing to draw.
  await page.goto('/#/dashboard?period=year')
  await expect(start).toHaveValue('2026-01-01')
  await expect(card).toContainText('이 기간에는 수익률을 계산할 잔고 기록이 없습니다.')
})

test('기간 수익률 리뷰: 예전 주소의 최근 3개월은 월말에도 석 달 전 같은 날의 다음 날부터다', async ({ page }) => {
  const state: Record<string, any> = { user: 'investor', signupOpen: false, accounts: [{ account_id: '1' }] }
  await serve(page, state as never)
  const card = page.locator('section.period-return')
  // The server's today, and the first day of the three months to it. A month without the day holds to its last day.
  const cases: [string, string][] = [
    ['2026-05-31', '2026-03-01'], ['2026-06-01', '2026-03-02'], ['2026-05-28', '2026-03-01'], ['2028-05-28', '2028-02-29'],
    ['2028-05-31', '2028-03-01'], ['2026-12-31', '2026-10-01'], ['2026-03-31', '2026-01-01'], ['2026-11-30', '2026-08-31'],
  ]
  for (const [today, first] of cases) {
    state.today = today
    state.performanceAsks = []
    await page.goto('/#/dashboard?period=quarter')
    await page.reload()
    await expect(card.getByLabel('시작일')).toHaveValue(first)
    await expect.poll(() => state.performanceAsks.at(-1)).toBe(first + '/' + today)
  }
})

test('기간 수익률 리뷰: 늦게 도착한 이전 응답은 같은 기간을 다시 조회한 뒤의 수익률을 덮어쓰지 않는다', async ({ page }) => {
  const state: Record<string, any> = { user: 'investor', signupOpen: false, accounts: [{ account_id: '1' }] }
  await serve(page, state as never)
  const answer = (pct: number) => JSON.stringify({ start: '2026-11-01', end: '2026-11-30', base_date: '2026-10-30', base_equity_krw: '4000000',
    days: [{ date: '2026-11-30', equity_krw: String(4000000 * (1 + pct / 100)), net_transfer_krw: '0', profit_krw: String(40000 * pct), return_pct: pct }] })
  // The first ask for this month is held and answered last, with an older -5.00%.
  let release = () => {}
  const held = new Promise<void>((resolve) => (release = resolve))
  let asks = 0
  await page.route('**/api/performance**', async (route) => {
    asks += 1
    if (asks === 1) {
      await held
      return route.fulfill({ status: 200, contentType: 'application/json', body: answer(-5) })
    }
    return route.fulfill({ status: 200, contentType: 'application/json', body: answer(asks === 3 ? 6 : 1) })
  })
  await page.goto('/#/dashboard')
  const card = page.locator('section.period-return')
  await askPeriod(card, '2026-11-01', '2026-11-30')
  await expect(card).toContainText('불러오는 중')
  await askPeriod(card, '2026-01-01', '2026-11-30')
  await expect(card.locator('.section-head strong')).toHaveText('+1.00%')
  await askPeriod(card, '2026-11-01', '2026-11-30')
  await expect(card.locator('.section-head strong')).toHaveText('+6.00%')
  const late = page.waitForResponse((response) => response.url().includes('/api/performance') && response.status() === 200)
  release()
  await late
  // Give the page two frames to take the late answer, then the newest answer still stands.
  await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))))
  await expect(card.locator('.section-head strong')).toHaveText('+6.00%')
  await expect(card.getByRole('img')).toHaveAccessibleName(/11\.30 6\.00%/)
})

test('기간 수익률 리뷰: 주소의 잘못된 날짜는 서버에 묻지 않고 칸에 남아 안내되며, 그래프는 이번 주다', async ({ page }) => {
  const state: Record<string, any> = { user: 'investor', signupOpen: false, accounts: [{ account_id: '1' }] }
  await serve(page, state as never)
  const card = page.locator('section.period-return')
  const start = card.getByLabel('시작일')
  const end = card.getByLabel('종료일')
  const alert = card.getByRole('alert')
  // The address, the fields it fills, the note, and the chart's period. A field of another year makes the period name its year.
  const cases: [string, string, string, string, string][] = [
    ['start=2026-11-20&end=2026-11-16', '2026-11-20', '2026-11-16', '종료일을 시작일과 같거나 이후로 선택하세요.', '11.30'],
    ['start=2026-11-01&end=2026-12-01', '2026-11-01', '2026-12-01', '종료일은 오늘(11.30)을 넘을 수 없습니다.', '11.30'],
    ['start=2025-01-01&end=2026-11-30', '2025-01-01', '2026-11-30', '기간은 400일까지 고를 수 있습니다. 시작일을 늦추세요.', '26.11.30'],
    ['start=&end=2026-11-30', '', '2026-11-30', '시작일과 종료일을 모두 고르세요.', '11.30'],
  ]
  // Each address is opened fresh and then reached from another address of the dashboard, so both the first read and the change are checked.
  for (const [query, first, last, note, shown] of cases) {
    for (const open of ['fresh', 'change']) {
      if (open === 'fresh') {
        await page.goto('/#/dashboard?' + query)
        await page.reload()
      } else {
        await page.goto('/#/dashboard')
        await expect(start).toHaveValue('2026-11-30')
        await page.goto('/#/dashboard?' + query)
      }
      await expect(start).toHaveValue(first)
      await expect(end).toHaveValue(last)
      await expect(alert).toHaveText(note)
      await expect(card.getByRole('heading', { level: 2 })).toHaveText('이번 주 수익률 평가손익 포함')
      await expect(card.getByRole('img')).toHaveAccessibleName(/^이번 주 수익률 11\.30:/)
      await expect(card.locator('.query-hint')).toContainText('그래프는 ' + shown + ' 기간입니다.')
    }
  }
  if (process.env.SHOTS) await card.screenshot({ path: process.env.SHOTS + '/period-bad-address-' + test.info().project.name + '.png' })
  expect(state.performanceAsks ?? []).toEqual([])
})

test('기간 수익률 리뷰: 이번 주를 직접 조회해도 주소에 날짜가 남아, 다음 날 새로고침해도 칸과 그래프가 그 날짜다', async ({ page }) => {
  const state: Record<string, any> = { user: 'investor', signupOpen: false, accounts: [{ account_id: '1' }], goal: 1 }
  await serve(page, state as never)
  await page.goto('/#/dashboard')
  const card = page.locator('section.period-return')
  await askPeriod(card, '2026-11-01', '2026-11-30')
  await expect(card.getByRole('img')).toHaveAccessibleName(/^기간 수익률 11\.01 ~ 11\.30:/)
  // This week (Monday 11.30 to today) asked by hand keeps its dates in the address, and still uses the week of /dashboard with the goal.
  const asks = state.performanceAsks.length
  await askPeriod(card, '2026-11-30', '2026-11-30')
  await expect(page).toHaveURL(/#\/dashboard\?start=2026-11-30&end=2026-11-30$/)
  await expect(card.getByRole('heading', { level: 2 })).toHaveText('이번 주 수익률 평가손익 포함')
  await expect(card.getByRole('link', { name: /목표 1\.00%/ })).toBeVisible()
  expect(state.performanceAsks.length).toBe(asks)
  // The next day the same address shows the same dates, now as a period of its own.
  state.today = '2026-12-01'
  await page.reload()
  await expect(card.getByLabel('시작일')).toHaveValue('2026-11-30')
  await expect(card.getByLabel('종료일')).toHaveValue('2026-11-30')
  await expect(card.getByRole('heading', { level: 2 })).toHaveText('기간 수익률 평가손익 포함')
  await expect(card.getByRole('img')).toHaveAccessibleName(/^기간 수익률 11\.30:/)
  expect(state.performanceAsks.at(-1)).toBe('2026-11-30/2026-11-30')
})

test('기간 수익률 리뷰: 칸이 다른 해를 가리키거나 잘못된 날짜로 조회해도 그래프의 기간이 연도와 함께 보인다', async ({ page }) => {
  const state: Record<string, any> = { user: 'investor', signupOpen: false, accounts: [{ account_id: '1' }] }
  await serve(page, state as never)
  await page.goto('/#/dashboard')
  const card = page.locator('section.period-return')
  const hint = card.locator('.query-hint')
  await askPeriod(card, '2025-11-01', '2025-11-30')
  await expect(page).toHaveURL(/#\/dashboard\?start=2025-11-01&end=2025-11-30$/)
  await expect(card).toContainText('이 기간에는 수익률을 계산할 잔고 기록이 없습니다.')
  // The same months of the next year in the fields: the chart's period names its year.
  await card.getByLabel('시작일').fill('2026-11-01')
  await card.getByLabel('종료일').fill('2026-11-30')
  await expect(hint).toHaveText('조회 전 변경 사항 / 그래프는 25.11.01 ~ 25.11.30 기간입니다. 조회를 누르면 반영됩니다.')
  // A wrong date is stopped, and the chart's period stays beside the note.
  await card.getByLabel('종료일').fill('2026-10-01')
  await card.getByRole('button', { name: '조회', exact: true }).click()
  await expect(card.getByRole('alert')).toHaveText('종료일을 시작일과 같거나 이후로 선택하세요.')
  await expect(hint).toHaveText('조회 전 변경 사항 / 그래프는 25.11.01 ~ 25.11.30 기간입니다. 조회를 누르면 반영됩니다.')
  if (process.env.SHOTS) await card.screenshot({ path: process.env.SHOTS + '/period-error-applied-' + test.info().project.name + '.png' })
  // Fields of the same year as the chart need no year.
  await card.getByLabel('시작일').fill('2025-11-02')
  await card.getByLabel('종료일').fill('2025-11-30')
  await expect(hint).toHaveText('조회 전 변경 사항 / 그래프는 11.01 ~ 11.30 기간입니다. 조회를 누르면 반영됩니다.')
})

test('기간 수익률 리뷰: 기준일과 마지막 날의 월일이 같아도 마지막 점은 그날의 수익률을 보인다', async ({ page }) => {
  const state: Record<string, any> = { user: 'investor', signupOpen: false, accounts: [{ account_id: '1' }] }
  await serve(page, state as never)
  await page.route('**/api/performance**', (route) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({
    start: '2025-01-01', end: '2025-12-30', base_date: '2024-12-30', base_equity_krw: '4000000',
    days: [{ date: '2025-01-02', equity_krw: '4040000', net_transfer_krw: '0', profit_krw: '40000', return_pct: 1 },
      { date: '2025-12-30', equity_krw: '4120000', net_transfer_krw: '0', profit_krw: '120000', return_pct: 3 }] }) }))
  await page.goto('/#/dashboard?start=2025-01-01&end=2025-12-30')
  const card = page.locator('section.period-return')
  const chart = card.locator('.weekly-return')
  // The base day is in the year before, so every date names its year.
  await expect(chart.locator('text[y="103"]').first()).toHaveText('24.12.30')
  await expect(chart.locator('text[y="103"]').last()).toHaveText('25.12.30')
  const bands = chart.locator('.chart-bands rect')
  if (test.info().project.use.hasTouch) await bands.last().tap()
  else await bands.last().click()
  await expect(chart.getByRole('tooltip')).toHaveText('25.12.30 수익률 3.00%, 손익 +120,000원, 평가자산 4,120,000원')
  await bands.first().focus()
  await expect(chart.getByRole('tooltip')).toHaveText('24.12.30 수익률 0.00%, 평가자산 4,000,000원')
})

test('기간 수익률 리뷰: 빈 주소에서 조회한 기간은 뒤로 가면 이번 주로 돌아가고, 400일 초과 안내도 지워진다', async ({ page }) => {
  const state: Record<string, any> = { user: 'investor', signupOpen: false, accounts: [{ account_id: '1' }] }
  await serve(page, state as never)
  // The app opens the dashboard at its root address.
  await page.goto('/')
  const card = page.locator('section.period-return')
  const start = card.getByLabel('시작일')
  await expect(start).toHaveValue('2026-11-30')
  await askPeriod(card, '2026-11-01', '2026-11-30')
  await expect(card.getByRole('img')).toHaveAccessibleName(/^기간 수익률 11\.01 ~ 11\.30:/)
  await page.goBack()
  await expect(page).not.toHaveURL(/start=/)
  await expect(start).toHaveValue('2026-11-30')
  await expect(card.getByRole('heading', { level: 2 })).toHaveText('이번 주 수익률 평가손익 포함')

  // A period past 400 days is stopped with a note. Going back to the week takes the note away and puts the week's dates back.
  await askPeriod(card, '2026-11-01', '2026-11-30')
  await askPeriod(card, '2025-01-01', '2026-11-30')
  await expect(card.getByRole('alert')).toHaveText('기간은 400일까지 고를 수 있습니다. 시작일을 늦추세요.')
  await page.goBack()
  await expect(start).toHaveValue('2026-11-30')
  await expect(card.getByRole('alert')).toHaveCount(0)
  await expect(card.locator('.query-hint')).toBeHidden()
})

test('the dashboard shows assets, the month of realized profit and recent fills, and a day opens its fills', async ({ page }) => {
  const state = { user: 'investor', signupOpen: false, accounts: [] as Record<string, unknown>[] }
  await serve(page, state)
  await page.goto('/#/dashboard')
  const board = page.locator('main.dashboard')
  await expect(board.getByText('연결한 계좌가 없습니다.')).toBeVisible()
  // Connect an account through the stand-in, then the dashboard has figures.
  await page.evaluate(() => fetch('/api/accounts', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ account_alias: '키움 주계좌', app_key: 'good-key', app_secret: 's', broker: 'kiwoom' }) }))
  await page.reload()
  await expect(board.getByRole('heading', { level: 1 })).toHaveText('대시보드')
  // No example-data note on a screen that shows real data.
  await expect(page.getByRole('note')).toHaveCount(0)
  await expect(board.locator('.account-kpis')).toContainText('₩4,428,000')
  await expect(board.locator('.account-kpis')).toContainText('현금 2,400,000원')
  // The week's return leaves out money the investor moved, and says so.
  const weekCard = board.locator('.card.kpi').filter({ has: page.getByRole('heading', { name: '이번 주 수익률' }) })
  await expect(weekCard).toContainText('+0.64%')
  await expect(weekCard).toContainText('지난주 말 대비, 이체한 돈 제외')
  const samples = weekCard.locator('.chart-bands rect')
  const tip = weekCard.getByRole('tooltip')
  if (test.info().project.use.hasTouch) await samples.last().tap()
  else {
    await samples.last().hover()
    await expect(tip).toHaveText(/11.30 수익률 0.64%/)
    await samples.last().click()
    await page.mouse.move(0, 0)
  }
  await expect(tip).toContainText('11.30 수익률 0.64%')
  await weekCard.getByRole('heading').click()
  await expect(tip).toHaveCount(0)
  await samples.first().focus()
  await expect(tip).toContainText('지난주 말 수익률 0.00%')
  await page.keyboard.press('ArrowRight')
  await expect(tip).toContainText('11.30 수익률 0.64%')
  await page.keyboard.press('Escape')
  await expect(tip).toHaveCount(0)
  // The dashboard no longer lists the holdings. The recommendation uses the stock-level turnover and price change from its dated snapshot.
  await expect(board.getByRole('table', { name: '보유 종목 리스트' })).toHaveCount(0)
  const recommend = board.getByRole('region', { name: '돈이 몰린 종목' })
  await expect(recommend).toContainText('11.30 09:32 기준')
  const leader = recommend.getByRole('row').filter({ hasText: '예시 대장주' })
  await expect(leader).toContainText('반도체 후공정')
  await expect(leader).toContainText('827억원')
  await expect(leader).toContainText('-1.25%')
  // A theme leads by how far its first half hour is above its usual one, not by the amount alone.
  const led = board.getByRole('region', { name: '주도 테마' })
  await expect(led.locator('.section-head small')).toHaveText('11.03, 09:30까지 테마 거래대금이 평소보다 많이 몰린 순')
  await expect(led.locator('li').first()).toContainText('테마 평소의 5.1배, 6,149억')
  await expect(led.locator('li').first()).toContainText('등락 중간값 +7.72%, 몰린 종목 SFA반도체, 하나마이크론')
  // The calendar names the leading themes of a day in its label, and shows the first one where the cell has room.
  await expect(board.getByRole('link', { name: /11월 3일.*주도 테마 반도체_후공정, 증권/ })).toBeVisible()
  if (!test.info().project.name.includes('mobile')) {
    await expect(board.getByRole('link', { name: /11월 3일/ }).locator('.calendar-theme')).toHaveText('반도체 후공정')
    // Every day of the calendar is as tall as the others, and its number sits on the same line, whatever the day holds.
    const days = await board.locator('.calendar-day').evaluateAll((found) => found.map((d) => [Math.round(d.getBoundingClientRect().height), Math.round(d.querySelector('.day-number')!.getBoundingClientRect().top - d.getBoundingClientRect().top)].join(':')))
    expect([...new Set(days)]).toHaveLength(1)
  }
  await expect(board.locator('#calendar-help')).toContainText('11월 실현손익 +7,200원')
  // A day with a sale shows its profit. A day with buys only shows the count, not a profit of zero.
  const third = board.getByRole('link', { name: '11월 3일, 실현손익 +7,200원, 일지 있음' })
  await expect(third).toBeVisible()
  await expect(board.getByRole('link', { name: '11월 4일, 체결 1건, 매도 없음, 일지 없음' })).toBeVisible()
  // A month that cannot be opened has no arrow, so nothing looks pressable that is not.
  await expect(board.getByRole('button', { name: '다음 달', includeHidden: true })).toBeHidden()
  await board.getByRole('button', { name: '이전 달' }).click()
  await expect(board.locator('.month-nav')).toContainText('2026년 10월')
  await expect(board.getByRole('button', { name: '이전 달', includeHidden: true })).toBeHidden()
  await board.getByRole('button', { name: '다음 달' }).click()
  await expect(board.getByRole('table', { name: '최근 체결 내역' }).getByRole('row')).toHaveCount(3)

  // A day of the calendar opens that day's journal.
  await third.click()
  await expect(page).toHaveURL(/#\/journal\/2026-11-03$/)
  await page.goto('/#/orders?start=2026-11-03&end=2026-11-03')
  const orders = page.locator('main.orders')
  const summary = orders.getByRole('status', { name: '적용된 조회 결과' })
  await expect(summary).toContainText('체결 2건')
  // The applied period is in the date fields, so the summary does not repeat it.
  await expect(orders.getByLabel('시작일')).toHaveValue('2026-11-03')
  await expect(orders.getByLabel('종료일')).toHaveValue('2026-11-03')
  await expect(summary).toContainText('매수 800,000원, 매도 328,000원')
  const table = orders.getByRole('table', { name: '체결 내역' })
  await expect(table.locator('thead th').filter({ hasText: '매매 구분' })).toHaveCount(1)
  // The side carries its colour. A profit takes the same red, so the side is picked by its word.
  await expect(table.locator('.buy').filter({ hasText: /^매수$/ })).toHaveCount(1)
  await expect(table.locator('.sell').filter({ hasText: /^매도$/ })).toHaveCount(1)
  // Times are Korean time: 05:00 UTC is 14:00.
  await expect(table.getByRole('row').nth(1)).toContainText('14:00')
  const heights = await table.locator('tbody tr').evaluateAll((rows) => rows.map((r) => r.getBoundingClientRect().height))
  expect(Math.max(...heights)).toBeLessThanOrEqual(56)

  await table.getByRole('row').nth(1).getByRole('link', { name: '삼성전자 체결 상세' }).click()
  await expect(page).toHaveURL(/#\/orders\/12$/)
  await expect(orders.getByRole('heading', { level: 1 })).toHaveText('주문 상세')
  await expect(orders.locator('#detail-title')).toContainText('삼성전자')
  await expect(orders.locator('#detail-title')).toContainText('4주 전량 체결')
  await expect(orders.locator('dl.detail')).toContainText('+7,200원')
  await expect(orders.getByText('MyFin에서 옮긴 기록')).toBeVisible()
  // The return goes to the same list, with the same day.
  await orders.getByRole('link', { name: '주문 이력으로' }).click()
  await expect(page).toHaveURL(/#\/orders\?start=2026-11-03&end=2026-11-03$/)
  await expect(summary).toContainText('체결 2건')
})

test('a later review is added under the journal with its own time, and the journal stays as it was first written', async ({ page }) => {
  const state: Record<string, any> = { user: 'investor', signupOpen: false, accounts: [{}], journal: { status: 'saved', memo: '돌파를 보고 샀다', next_action: '손절 먼저', stock_notes: {}, updated_at: '2026-11-03T09:00:00Z' } }
  await serve(page, state)
  await page.goto('/#/journal/2026-11-03')
  const journal = page.locator('main.live-journal')
  const reviews = journal.getByRole('region', { name: '사후 복기' })
  const box = reviews.getByLabel('나중에 배운 점')
  // Before the first review the journal can still be edited, and the form says what a review does to it.
  await expect(journal.getByLabel('오늘의 매매를 돌아보며')).toHaveValue('돌파를 보고 샀다')
  await expect(reviews).toContainText('복기를 더하면 하루 일지는 처음 쓴 그대로 남고 고칠 수 없습니다.')
  await reviews.getByRole('button', { name: '복기 추가' }).click()
  await expect(reviews.getByRole('alert')).toHaveText('나중에 배운 점을 입력하세요.')
  await expect(box).toBeFocused()
  // What was typed survives a reload. Unsaved edits of the journal must be settled before the first review.
  await box.fill('다음 날 갭 하락. 거래량이 줄던 것을 놓쳤다')
  await page.reload()
  await expect(box).toHaveValue('다음 날 갭 하락. 거래량이 줄던 것을 놓쳤다')
  await journal.getByLabel('오늘의 매매를 돌아보며').fill('사실은 알고 있었다')
  await reviews.getByRole('button', { name: '복기 추가' }).click()
  await expect(reviews.getByRole('alert')).toContainText('먼저 저장하거나 되돌리세요.')
  expect(state.reviews).toHaveLength(0)
  await journal.getByRole('button', { name: '되돌리기' }).click()
  await reviews.getByRole('button', { name: '복기 추가' }).click()
  await expect(reviews.getByRole('status')).toHaveText('복기를 더했습니다. 하루 일지는 처음 쓴 그대로입니다.')
  await expect(box).toHaveValue('')
  // The first writing is read with its time, the review with its own, and the journal has no field to change.
  const original = journal.getByRole('group', { name: '처음 쓴 일지' })
  await expect(original).toContainText('돌파를 보고 샀다')
  await expect(original).toContainText('다음 거래일에 지킬 한 가지 손절 먼저')
  await expect(original).toContainText('작성 2026.11.03 18:00')
  const list = reviews.getByRole('list', { name: '사후 복기 목록' })
  await expect(list.getByRole('listitem')).toHaveText(/복기 2026\.11\.10 10:30.*다음 날 갭 하락\. 거래량이 줄던 것을 놓쳤다/)
  await expect(journal.getByLabel('오늘의 매매를 돌아보며')).toHaveCount(0)
  await expect(journal.getByRole('button', { name: '저장', exact: true })).toBeHidden()
  await page.reload()
  await expect(original).toContainText('돌파를 보고 샀다')
  await expect(list.getByRole('listitem')).toHaveCount(1)
  if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + '/journal-review-' + test.info().project.name + '.png', fullPage: true })
  // Removing the only review asks first, and gives the journal back to editing.
  await list.getByRole('button', { name: '복기 삭제 2026.11.10 10:30' }).click()
  const dialog = page.getByRole('dialog', { name: '복기 삭제' })
  await expect(dialog).toContainText('하루 일지는 그대로 남습니다.')
  await dialog.getByRole('button', { name: '복기 삭제' }).click()
  await expect(reviews.getByRole('status')).toHaveText('복기를 삭제했습니다. 하루 일지를 다시 고칠 수 있습니다.')
  await expect(journal.getByLabel('오늘의 매매를 돌아보며')).toHaveValue('돌파를 보고 샀다')
  // A draft has no first judgement yet, so it takes no review.
  state.journal.status = 'draft'
  await page.reload()
  await expect(journal.getByLabel('오늘의 매매를 돌아보며')).toBeVisible()
  await expect(journal.getByRole('region', { name: '사후 복기' })).toHaveCount(0)
})

test('the journal keeps unsaved input, tells a failed save apart, and the calendar shows draft and saved', async ({ page }) => {
  const state = { user: 'investor', signupOpen: false, accounts: [{}] as Record<string, unknown>[], journal: { status: 'draft', memo: '룰 보강이 필요하다', next_action: '', stock_notes: {}, updated_at: '2026-11-03T09:00:00Z' } as Record<string, unknown>, failSave: false }
  await serve(page, state)
  await page.goto('/#/journal/2026-11-03')
  const journal = page.locator('main.live-journal')
  await expect(journal.getByRole('heading', { level: 1 })).toHaveText('매매일지')
  await expect(journal.getByRole('heading', { name: '11월 3일 (화)' })).toBeVisible()
  await expect(journal.locator('.journal-stats')).toHaveText('체결 2건 +7,200원')
  await expect(journal.getByRole('table', { name: '그날의 체결' }).getByRole('row')).toHaveCount(3)
  const memo = journal.getByLabel('오늘의 매매를 돌아보며')
  await expect(memo).toHaveValue('룰 보강이 필요하다')
  await expect(journal.getByRole('list', { name: 'MyFin에서 옮긴 종목 메모' })).toContainText('너무 일찍 팖')
  // Nothing changed yet, so there is nothing to save as a draft.
  await expect(journal.getByRole('button', { name: '임시 저장' })).toHaveAttribute('aria-disabled', 'true')
  // The journal is one entry for the day: there is no field per stock.
  await expect(journal.locator('textarea')).toHaveCount(1)
  await memo.fill('추격 매수를 줄인다')
  // A reload before saving brings the input back and says so.
  await page.reload()
  await expect(memo).toHaveValue('추격 매수를 줄인다')
  await expect(journal.getByRole('status')).toHaveText('저장하지 않은 입력을 복구했습니다.')
  // While something is typed and not stored, the badge says so.
  await expect(journal.locator('.list-head .badge')).toHaveText('저장 안 됨')
  // A failed save keeps the input and can be tried again.
  state.failSave = true
  await journal.getByRole('button', { name: '임시 저장' }).click()
  await expect(journal.getByRole('alert')).toContainText('입력한 내용은 그대로 있습니다.')
  await expect(memo).toHaveValue('추격 매수를 줄인다')
  state.failSave = false
  await journal.getByRole('button', { name: '임시 저장' }).click()
  await expect(journal.getByRole('status')).toHaveText('임시 저장했습니다. 달력에는 작성 중으로 표시됩니다.')
  await expect(journal.locator('.badge')).toHaveText('작성 중')
  await journal.getByRole('link', { name: '대시보드로' }).click()
  await expect(page.getByRole('link', { name: '11월 3일, 실현손익 +7,200원, 일지 작성 중' })).toBeVisible()
  await page.getByRole('link', { name: '11월 3일, 실현손익 +7,200원, 일지 작성 중' }).click()
  await expect(memo).toHaveValue('추격 매수를 줄인다')
  await journal.getByLabel('다음 거래일에 지킬 한 가지').fill('손절 먼저')
  await journal.getByRole('button', { name: '저장', exact: true }).click()
  await expect(journal.getByRole('status')).toHaveText('일지를 저장했습니다.')
  await expect(journal.locator('.badge')).toHaveText('저장됨')
  // The result line has the focus, and a saved journal cannot be turned back into a draft.
  await expect(journal.getByRole('status')).toBeFocused()
  await expect(journal.getByRole('button', { name: '임시 저장' })).toHaveCount(0)
  expect(state.journal).toMatchObject({ status: 'saved', memo: '추격 매수를 줄인다', next_action: '손절 먼저', stock_notes: {} })
  // A day with no trades can still be written, and the arrows move a day at a time.
  await journal.getByRole('link', { name: '다음 날' }).click()
  await expect(page).toHaveURL(/#\/journal\/2026-11-04$/)
  await expect(journal.getByText('체결이 없는 날입니다.')).toBeVisible()
  await expect(journal.getByLabel('오늘의 매매를 돌아보며')).toHaveValue('')
})

test('a holding says which fills lie before the three months and opens the chart from the first one', async ({ page }) => {
  await serve(page, { user: 'investor', signupOpen: false, accounts: [] })
  await page.goto('/#/portfolio')
  await page.evaluate(() => fetch('/api/accounts', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ account_alias: '키움 주계좌', app_key: 'good-key', app_secret: 's', broker: 'kiwoom' }) }))
  const old = '2026-03-02', recent = '2026-11-03'
  const fill = (id: string, date: string, price: number) => ({ id, at: date + 'T01:00:00Z', date, account: '예시 계좌', qty: 2, price, amount: price * 2, granularity: 'single' })
  await page.route('**/api/positions/005930/history*', route => {
    return route.fulfill({ json: { symbol: '005930', name: '삼성전자', market: 'KOSPI', first_date: old, last_date: recent, sell_lines: [], days: [],
      prices: [old, recent].map((date, i) => ({ date, close: 80000 + i * 1000, source: 'daily' })), buys: [fill('1', old, 80000), fill('3', recent, 81000)], sells: [fill('2', '2026-03-20', 82000)] } })
  })
  await page.goto('/#/portfolio?stock=005930')
  const prices = page.getByRole('region', { name: '주가 차트' })
  await expect(prices).toContainText('이 기간 전에 매수 1건, 매도 1건이 더 있습니다.')
  await expect(prices.getByRole('button', { name: /매도 82,000원/ })).toHaveCount(0)
  await prices.getByRole('button', { name: '첫 체결부터 보기' }).click()
  await expect(prices.getByRole('button', { name: /매도 82,000원/ })).toBeVisible()
  await expect(prices).not.toContainText('더 있습니다')
})

test('the chart of a holding opens on the days it was held and says how far the price went', async ({ page }) => {
  await serve(page, { user: 'investor', signupOpen: false, accounts: [] })
  await page.goto('/#/portfolio')
  await page.evaluate(() => fetch('/api/accounts', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ account_alias: '키움 주계좌', app_key: 'good-key', app_secret: 's', broker: 'kiwoom' }) }))
  const closes = ['09-01', '10-20', '11-02', '11-10', '11-20', '11-25', '11-27'].map((day, i) => ({ date: '2026-' + day, close: 70000 + i * 2000, source: 'daily' }))
  const buy = { id: '1', at: '2026-11-20T01:00:00Z', date: '2026-11-20', account: '예시 계좌', qty: 2, price: 80000, amount: 160000, granularity: 'single' }
  const sell = { ...buy, id: '2', at: '2026-11-20T05:00:00Z', price: 78400, amount: 156800 }
  const money = (total: number, realized: number | null, valuation: number | null, trades = 0) => ({ total_krw: total, return_pct: total / 1600, realized_krw: realized, valuation_krw: valuation, after_costs: true, left_out_qty: 0, trades })
  let symbol = '005930'
  await page.route('**/api/positions/*/history*', route => route.fulfill({ json: { symbol, name: '예시', market: 'KOSPI', first_date: '2026-11-20', last_date: '2026-11-27', sell_lines: [], days: [], prices: closes, buys: [buy],
    ...(symbol === '005930' ? { sells: [], profit: money(-51000, -60000, 9000, 3), held: { since: '2026-11-20', until: null, first_price: 80000, last_price: null, high: { date: '2026-11-25', close: 88000 }, low: { date: '2026-11-20', close: 78000 }, profit: money(9000, 1000, 8000) } }
      : { sells: [sell], profit: money(-3400, -3400, null, 1), held: { since: '2026-11-20', until: '2026-11-20', first_price: 80000, last_price: 78400, high: { date: '2026-11-20', close: 78000 }, low: { date: '2026-11-20', close: 78000 }, profit: money(-3400, -3400, null) } }) } }))
  await page.goto('/#/portfolio?stock=005930')
  // The first load may have read the balance before the account was there, and a change of the hash alone does not read it again.
  await page.reload()
  const prices = page.getByRole('region', { name: '주가 차트' })
  const summary = prices.locator('.hp-held')
  // Did the stock make money: every sale so far and the shares held now, above everything about its price.
  const detail = page.locator('.holding-detail')
  const lead = detail.locator('.hd-lead'), facts = detail.locator('.hd-facts')
  await expect(lead.locator('dd').first()).toHaveText(/^-51,000원/)
  // The price of now is read beside the total, at the same size and on the same line.
  const price = lead.locator('div').filter({ has: page.locator('dt', { hasText: /^현재가$/ }) }).locator('dd')
  await expect(price).toHaveText(/^[\d,]+원$/)
  const size = (el: Element) => getComputedStyle(el).fontSize
  expect(await price.evaluate(size)).toBe(await lead.locator('dd').first().evaluate(size))
  if (page.viewportSize()!.width >= 768) expect(Math.abs((await price.boundingBox())!.y - (await lead.locator('dd').first().boundingBox())!.y)).toBeLessThanOrEqual(1)
  await expect(facts).toContainText('실현손익-60,000원')
  await expect(facts).toContainText('평균 매입가')
  await lead.getByRole('button', { name: '이 종목 총손익 설명' }).click()
  await expect(page.getByRole('note', { name: '이 종목 총손익 설명' })).toContainText('사고판 매매는 3번입니다')
  await page.keyboard.press('Escape')
  await expect(summary).toContainText('이번 보유 손익+9,000원')
  await expect(summary).toContainText('11.20 첫 매수')
  await expect(summary.locator('div').filter({ hasText: '첫 매수가 대비 지금' })).toContainText('+5.62%')
  await expect(summary.locator('div').filter({ hasText: '가장 높았던 날' })).toContainText('+10.00%11.25 88,000원')
  await expect(summary.locator('div').filter({ hasText: '가장 낮았던 날' })).toContainText('-2.50%')
  // Two weeks before the buy, not the price of September.
  await expect(prices.locator('.hd-chart-meta')).toContainText('2026.11.06 ~')
  await expect(prices.locator('.hp-held-band')).toHaveCount(1)
  expect(await prices.evaluate(el => el.scrollWidth <= el.clientWidth + 1)).toBe(true)
  if (process.env.SHOTS) await detail.screenshot({ path: process.env.SHOTS + '/held-' + test.info().project.name + '.png' })
  // Bought and sold on one day: one day, and no highest or lowest day.
  symbol = '000660'
  await page.goto('/#/portfolio?stock=000660')
  await expect(lead.locator('dd').first()).toHaveText(/^-3,400원/)
  // The only trade is the total already, so it is not said twice.
  await expect(summary).not.toContainText('마지막 매매 손익')
  await expect(summary).toContainText('1일')
  await expect(summary).toContainText('11.20 하루')
  await expect(summary.locator('div').filter({ hasText: '첫 매수가 대비 매도가' })).toContainText('-2.00%')
  await expect(summary).not.toContainText('가장 높았던 날')
  await expect(prices.locator('.hd-chart-meta')).toContainText('2026.11.06 ~')
})

test('a day that only sold shows the buy of days before on the chart of the whole trade', async ({ page }) => {
  await serve(page, { user: 'investor', signupOpen: false, accounts: [{}] })
  const fill = (date: string, time: string, side: string, price_krw: number) => ({ date, time, side, qty: 4, price_krw, account_alias: '키움 주계좌' })
  const closes = ['10-26', '10-27', '10-28', '10-29', '10-30', '11-02', '11-03', '11-04'].map((day, i) => ({ date: '2026-' + day, close: 78000 + i * 700 }))
  await page.route('**/api/journal/days/2026-11-03/chart*', route => route.fulfill({ json: {
    date: '2026-11-03', symbol: '005930', name: '삼성전자', source: 'stored',
    bars: Array.from({ length: 60 }, (_, i) => ({ time: '09:' + String(i).padStart(2, '0'), open: 82000, high: 82100, low: 81900, close: 82000 + i, volume: 1 })),
    fills: [fill('2026-11-03', '09:50', 'sell', 82500)],
    trade: { fills: [fill('2026-10-29', '10:05', 'buy', 80100), fill('2026-11-03', '09:50', 'sell', 82500)], closes, open: false, unbought: false },
    profit: { total_krw: 8900, return_pct: 2.78, realized_krw: 8900, valuation_krw: null, after_costs: true, left_out_qty: 0 },
  } }))
  await page.goto('/#/journal/2026-11-03')
  const card = page.getByRole('region', { name: /차트$/ })
  const whole = card.getByRole('img', { name: /매매 전체/ })
  await expect(whole).toHaveAccessibleName(/10\.29 10:05 매수 4주 80,100원, 11\.03 09:50 매도 4주 82,500원/)
  await expect(whole.locator('.mark.buy')).toHaveCount(1)
  await expect(whole.locator('.mark.sell')).toHaveCount(1)
  // The money first, then one chart: the day's own is behind the other tab.
  await expect(card.locator('.trade-money')).toContainText('+8,900원 +2.78%')
  await expect(card.locator('.trade-money')).toContainText('수수료와 세금 뺀 값')
  await expect(card).toContainText('6일 보유, 평균 80,100원에 사서 82,500원에 매도')
  await expect(card.getByRole('img')).toHaveCount(1)
  const spans = card.getByRole('group', { name: '차트 기간' })
  await spans.getByRole('button', { name: '11.03 하루' }).click()
  await expect(whole).toHaveCount(0)
  await expect(card.getByRole('img')).toHaveCount(1)
  if (process.env.SHOTS) await card.screenshot({ path: process.env.SHOTS + '/journal-day-' + test.info().project.name + '.png' })
  await spans.getByRole('button', { name: '매매 전체' }).click()
  if (process.env.SHOTS) await card.screenshot({ path: process.env.SHOTS + '/journal-whole-' + test.info().project.name + '.png' })
  await expect(card.getByRole('list', { name: '삼성전자 체결 요약' }).getByRole('listitem')).toHaveText(['10.29 10:05 매수 4주, 80,100원', '11.03 09:50 매도 4주, 82,500원'])
  // The keyboard starts on the journal's day and reaches the buy.
  await whole.focus()
  await expect(card.getByRole('status')).toContainText('09:50 매도 4주')
  for (let i = 0; i < 3; i++) await whole.press('ArrowLeft')
  await expect(card.getByRole('status')).toContainText('10:05 매수 4주 80,100원')
  expect(await card.evaluate(el => el.scrollWidth <= el.clientWidth + 1)).toBe(true)
})

test('the journal shows the date once, a stock opens its chart with the buys and sells on it, and notes per stock written earlier stay readable', async ({ page }) => {
  const state = { user: 'investor', signupOpen: false, accounts: [{}] as Record<string, unknown>[], journal: { status: 'saved', memo: '', next_action: '', stock_notes: { '005930': '고점에서 샀다' }, updated_at: '2026-11-03T08:00:00Z' } }
  await serve(page, state)
  await page.goto('/#/journal/2026-11-03')
  const journal = page.locator('main.live-journal')
  // One date on the screen. The heading is the picker.
  await expect(journal.getByText('11월 3일 (화)', { exact: true })).toHaveCount(1)
  await expect(journal.locator('input[type=date]')).toHaveCount(1)
  await expect(journal.locator('input[type=date]')).toHaveCSS('opacity', '0')
  const head = await journal.getByRole('heading', { name: '11월 3일 (화)' }).boundingBox()
  const input = await journal.getByLabel('날짜 선택').boundingBox()
  expect(input!.x).toBeLessThanOrEqual(head!.x)
  expect(input!.x + input!.width).toBeGreaterThanOrEqual(head!.x + head!.width)
  // The chart of the day's first trade is there without a click.
  const chart = journal.getByRole('region', { name: /차트$/ })
  const table = journal.getByRole('table', { name: '그날의 체결' })
  await expect(chart.getByRole('img')).toHaveAccessibleName(/09:10 매수 4주 82,100원, 09:50 매도 4주 82,500원/)
  await expect(chart.locator('circle.mark.buy')).toHaveCount(1)
  await expect(chart.locator('rect.mark.sell')).toHaveCount(1)
  await expect(chart.getByRole('list', { name: '삼성전자 체결 요약' }).getByRole('listitem')).toHaveText(['09:10 매수 4주, 82,100원', '09:50 매도 4주, 82,500원'])
  const plot = chart.getByRole('img')
  await plot.focus()
  await plot.press('Home')
  await expect(chart.getByRole('status')).toContainText('종가 82,010원')
  await plot.press('ArrowRight')
  await expect(chart.getByRole('status')).toContainText('09:01')
  await plot.press('Escape')
  await expect(chart.locator('.trade-tip')).toHaveCount(0)
  // A stock in the table shows its chart. It does not leave the journal.
  const stock = table.getByRole('button', { name: /삼성전자 .* 차트/ }).first()
  await expect(stock).toHaveAttribute('aria-pressed', 'true')
  await stock.click()
  await expect(page).toHaveURL(/#\/journal\/2026-11-03$/)
  await expect(table.getByRole('link')).toHaveCount(0)
  // The pointer reads a minute off the line.
  const box = await chart.getByRole('img').boundingBox()
  await page.mouse.move(box!.x + box!.width * 0.05, box!.y + box!.height / 2)
  await expect(chart.locator('.trade-tip')).toContainText(/09:\d\d/)
  if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + '/journal-chart-' + test.info().project.name + '.png', fullPage: true })
  // Notes per stock from before are shown, not edited.
  await expect(journal.getByRole('list', { name: '예전에 적은 종목 메모' })).toContainText('삼성전자 고점에서 샀다')
  // The picker goes to another day.
  await journal.getByLabel('날짜 선택').fill('2026-11-04')
  await expect(page).toHaveURL(/#\/journal\/2026-11-04$/)
  await expect(journal.getByRole('region', { name: /차트$/ })).toHaveCount(0)
})

test('watch groups: make a group, add a stock by search, remove it and undo, delete the group', async ({ page }) => {
  await serve(page, { user: 'investor', signupOpen: false, accounts: [] })
  await page.goto('/#/watch')
  const main = page.locator('main[data-screen="watch"]')
  await expect(page.getByRole('note')).toHaveCount(0)
  const table = main.getByRole('table', { name: '반도체 대형 종목' })
  await main.getByRole('combobox', { name: '관심 그룹' }).selectOption('1')
  // A held stock shows its price and how it moved since it was added.
  await expect(table.getByRole('row').filter({ hasText: '삼성전자' })).toContainText('84,500원')
  await expect(table.getByRole('row').filter({ hasText: '삼성전자' })).toContainText('+5.62%')
  await main.getByRole('button', { name: '편집', exact: true }).click()
  const addGroup = (await main.getByRole('button', { name: '그룹 추가' }).boundingBox())!
  const removeGroup = (await main.getByRole('button', { name: '반도체 대형 그룹 삭제' }).boundingBox())!
  expect(removeGroup.y).toBe(addGroup.y)
  expect(removeGroup.x - (addGroup.x + addGroup.width)).toBe(8)
  await main.getByRole('button', { name: '그룹 추가' }).click()
  await page.getByRole('dialog', { name: '관심 그룹 추가' }).getByLabel('그룹 이름').fill('2차전지')
  await page.getByRole('dialog', { name: '관심 그룹 추가' }).getByRole('button', { name: '그룹 만들기' }).click()
  await expect(page).toHaveURL(/#\/watch\?group=2$/)
  await expect(main.getByText('이 그룹에 종목이 없습니다.')).toBeVisible()
  await main.getByRole('button', { name: '종목 추가' }).click()
  const adder = page.getByRole('dialog', { name: '2차전지에 종목 추가' })
  await adder.getByLabel('추가할 종목 검색').fill('하이닉스')
  await adder.getByRole('checkbox', { name: /SK하이닉스/ }).check()
  await adder.getByRole('button', { name: '1종목 추가' }).click()
  const added = main.getByRole('table', { name: '2차전지 종목' })
  await expect(added.getByRole('row').filter({ hasText: 'SK하이닉스' })).toBeVisible()
  const heights = await added.locator('tbody tr').evaluateAll((rows) => rows.map((r) => r.getBoundingClientRect().height))
  expect(Math.max(...heights)).toBeLessThanOrEqual(56)
  await main.getByRole('button', { name: '편집', exact: true }).click()
  await added.getByRole('button', { name: '삭제 SK하이닉스' }).click()
  await expect(main.locator('.work-status')).toHaveText('2차전지에서 삭제했습니다. SK하이닉스')
  await main.getByRole('button', { name: '되돌리기' }).click()
  await expect(added.getByRole('row').filter({ hasText: 'SK하이닉스' })).toBeVisible()
  await main.getByRole('button', { name: '2차전지 그룹 삭제' }).click()
  await page.getByRole('dialog', { name: '2차전지 그룹 삭제' }).getByRole('button', { name: '그룹 삭제' }).click()
  await expect(main.getByRole('option', { name: /2차전지/ })).toHaveCount(0)
  await expect(main.getByRole('table', { name: '전체 종목' })).toBeVisible()
  await expect(main.locator('.work-status')).toHaveText('2차전지 그룹을 삭제했습니다.')
})

test('paper stop shows the selected account and the remaining simulated sale', async ({ page }, testInfo) => {
  const state = { user: 'investor', viewer: false, signupOpen: false, accounts: [] as Record<string, unknown>[] }
  await serve(page, state)
  let ratio = 100
  let failOnce = true
  await page.route('**/api/positions/005930/paper-stop/ratio', async route => {
    expect(route.request().method()).toBe('PUT')
    expect(route.request().postDataJSON()).toEqual({ account_id: '1', sell_pct: 40 })
    if (failOnce) {
      failOnce = false
      return route.abort()
    }
    ratio = 40
    await route.fulfill({ json: { account_id: '1', sell_pct: ratio } })
  })
  await page.route('**/api/positions/005930/paper-stop*', async route => {
    expect(new URL(route.request().url()).searchParams.get('account_ids')).toBe('1')
    expect(route.request().method()).toBe('GET')
    await route.fulfill({ json: { start: '2026-11-20', loss_pct: '10', accounts: [{
      account_id: '1', alias: '예시 계좌', as_of: '2026-11-27', basis: '10000', threshold: '9000', mark: '8900', shadow_qty: 10, sell_pct: ratio,
      events: [{ signal_date: '2026-11-27', base_qty: 10, sell_pct: ratio, signal_qty: ratio / 10,
        remaining: ratio / 10, threshold: '9000', mark: '8900', status: 'pending', qty: 0, price: null, filled_at: null },
        { base_qty: 8, sell_pct: 100, signal_date: '2026-11-26', signal_qty: 8, remaining: 0, threshold: '9000', mark: '8900',
        status: 'filled', qty: 6, price: '8700', filled_at: '2026-11-27T09:00:00+09:00' }],
    }] } })
  })
  await page.goto('/#/portfolio')
  await page.evaluate(() => fetch('/api/accounts', { method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ account_alias: '예시 계좌', app_key: 'good-key', app_secret: 's', broker: 'kiwoom' }) }))
  await page.goto('/#/portfolio?account=1&stock=005930')
  await page.reload()
  await page.getByRole('button', { name: '손절 모의운용' }).click()
  const panel = page.getByRole('region', { name: '손절 모의운용 현황' })
  const input = panel.getByRole('textbox', { name: '모의 매도 비율 (%)' })
  const save = panel.getByRole('button', { name: '저장', exact: true })
  await expect(input).toHaveValue('100')
  await input.fill('101')
  await expect(input).toHaveAttribute('aria-invalid', 'true')
  await expect(save).toBeDisabled()
  await input.fill('40')
  await expect(panel).toContainText('신호 당시 10주 기준 대상 4주')
  await input.press('Enter')
  await expect(panel.getByRole('status')).not.toBeEmpty()
  await expect(input).toHaveValue('40')
  await input.press('Enter')
  await expect(panel).toContainText('40%로 저장했습니다.')
  await expect(panel).toContainText('모의 매도할 수량 4주')
  await page.reload()
  await page.getByRole('button', { name: '손절 모의운용' }).click()
  await expect(input).toHaveValue('40')
  await panel.getByText('이전 신호 1건').click()
  await expect(panel).toContainText('모의 매도 완료')
  await expect(panel).toContainText('6주 / 주당 8,700원')
  const widths = testInfo.project.name === 'live-mobile' ? [390] : [768, 1440]
  for (const width of widths) {
    await page.setViewportSize({ width, height: 960 })
    await panel.scrollIntoViewIfNeeded()
    expect(await panel.evaluate(el => el.scrollWidth <= el.clientWidth)).toBeTruthy()
    const [bounds, field] = await Promise.all([panel.boundingBox(), input.boundingBox()])
    expect(field!.x).toBeGreaterThanOrEqual(bounds!.x)
    expect(field!.x + field!.width).toBeLessThanOrEqual(bounds!.x + bounds!.width)
    await panel.screenshot({ path: testInfo.outputPath('paper-' + width + '.png') })
  }
  await page.getByRole('button', { name: '계좌별 보유' }).click()
  await expect(panel).toHaveCount(0)
  state.viewer = true
  await page.reload()
  await page.getByRole('button', { name: '손절 모의운용' }).click()
  await expect(panel.getByText('모의 매도 비율 40%')).toBeVisible()
  await expect(input).toHaveCount(0)
})

test('a holding opens its detail with the profit trend and returns to the same account', async ({ page }) => {
  const state = { user: 'investor', signupOpen: false, accounts: [] as Record<string, unknown>[] }
  await serve(page, state)
  await page.goto('/#/portfolio')
  await page.evaluate(() => fetch('/api/accounts', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ account_alias: '키움 주계좌', app_key: 'good-key', app_secret: 's', broker: 'kiwoom' }) }))
  await page.goto('/#/portfolio?account=1')
  // The screen read the accounts before one was connected, so it is loaded again.
  await page.reload()
  const portfolio = page.locator('main.portfolio')
  await portfolio.getByRole('link', { name: '삼성전자 보유 종목 상세' }).click()
  await expect(page).toHaveURL(/#\/portfolio\?account=1&stock=005930$/)
  await expect(portfolio.getByRole('heading', { level: 1 })).toHaveText('보유 종목 상세')
  const detail = portfolio.getByRole('region', { name: '삼성전자 보유 상세' })
  await expect(detail.locator('.hd-lead')).toContainText('+72,000원')
  await expect(detail.locator('.hd-facts')).toContainText('24주')
  const prices = detail.getByRole('region', { name: '주가 차트' })
  await expect(prices.locator('.hp-axis-titles span')).toHaveText(['주당 가격 (원)', '평가손익 (원)'])
  const records = detail.getByRole('region', { name: '내역', exact: true })
  const fills = records.getByRole('table', { name: '종목 체결 내역' })
  await expect(fills).toContainText('▲ 매수')
  await expect(fills).toContainText('▼ 매도')
  await expect(records.getByRole('link', { name: '이 종목의 체결 전체 보기' })).toHaveAttribute('href', /#\/orders\?q=005930&start=2026-11-02/)
  const guard = detail.getByRole('region', { name: '자동매도', exact: true })
  await expect(guard).toContainText('미설정')
  const guardBox = (await guard.boundingBox())!
  const chartBox = (await prices.boundingBox())!
  if (page.viewportSize()!.width >= 1024) {
    expect(Math.abs(guardBox.y - chartBox.y)).toBeLessThan(2)
    expect(guardBox.x).toBeGreaterThan(chartBox.x + chartBox.width)
  } else {
    expect(guardBox.y).toBeGreaterThanOrEqual(chartBox.y + chartBox.height)
    expect(Math.abs(guardBox.x - chartBox.x)).toBeLessThan(2)
  }
  expect(await detail.evaluate(el => el.scrollWidth <= el.clientWidth + 1)).toBe(true)
  await expect(prices.locator('.hp-readout')).toContainText('종가 기록 없음')
  await expect(prices.locator('.hp-readout')).toContainText('평가손익 +72,000원')
  const marker = prices.getByRole('button', { name: /매수 81,000원/ })
  await marker.press('Enter')
  const selected = prices.getByRole('region', { name: '선택한 매수 체결' })
  await expect(selected).toContainText('매수금액 162,000원')
  await expect(selected).toContainText('예시 계좌')
  await selected.getByRole('button', { name: '닫기' }).click()
  await expect(marker).toBeFocused()
  // The sale of the same day stands beside the buy and opens on its own.
  await expect(prices.locator('.hd-legend')).toContainText('매도 체결')
  await prices.getByRole('button', { name: /매도 81,900원/ }).click()
  const sold = prices.getByRole('region', { name: '선택한 매도 체결' })
  await expect(sold).toContainText('매도금액 81,900원')
  await expect(sold.getByLabel('체결 선택').locator('option')).toHaveCount(2)
  await sold.getByRole('button', { name: '닫기' }).click()
  const controls = prices.getByRole('button', { name: '기간 및 표시' })
  const settings = page.getByRole('dialog', { name: '기간 및 표시' })
  await controls.press('Enter')
  await settings.getByLabel('평가손익', { exact: true }).uncheck()
  await settings.getByRole('button', { name: '취소' }).click()
  await expect(controls).toBeFocused()
  await controls.click()
  await expect(settings.getByLabel('평가손익', { exact: true })).toBeChecked()
  await settings.getByLabel('전략 매도선').check()
  await settings.getByRole('button', { name: '조회' }).click()
  await expect(prices).toContainText('현재 손절선 79,000원')
  await controls.click()
  for (const item of ['주가', '매수 체결', '매도 체결', '전략 매도선']) await settings.getByLabel(item, { exact: true }).uncheck()
  await settings.getByRole('button', { name: '조회' }).click()
  await expect(prices.locator('.hp-axis-titles span')).toHaveText(['평가손익 (원)'])
  await controls.click()
  await settings.getByLabel('평가손익', { exact: true }).uncheck()
  await settings.getByRole('button', { name: '조회' }).click()
  await expect(prices).toContainText('표시할 항목을 선택하세요.')
  await controls.click()
  await settings.getByLabel('평가손익', { exact: true }).check()
  await settings.getByLabel('주가', { exact: true }).check()
  await settings.getByLabel('시작일').fill('2026-11-02')
  await settings.getByLabel('종료일').fill('2026-11-04')
  await settings.getByRole('button', { name: '조회' }).click()
  await expect(prices).toContainText('2026.11.02 ~ 2026.11.04')
  await prices.getByRole('img').press('ArrowLeft')
  await expect(prices.locator('time')).toHaveText('2026.11.03')
  await expect(prices.locator('.hp-readout')).toContainText('종가 82,000원')
  await expect(prices.locator('.hp-readout')).toContainText('평가손익 +48,000원')
  await records.getByRole('button', { name: '일별 손익' }).click()
  await expect(records.getByRole('table', { name: '삼성전자 일별 손익 내역' })).toContainText('+72,000원')
  await records.getByRole('button', { name: '계좌별 보유' }).click()
  await expect(records.getByRole('table', { name: '계좌별 보유 내역' }).getByRole('row')).toHaveCount(2)
  await portfolio.getByRole('link', { name: '포트폴리오로' }).click()
  await expect(page).toHaveURL(/#\/portfolio\?account=1$/)
  await expect(portfolio.locator('.asset-total')).toBeVisible()
})

test('a saved profit guard charts its next target before a gain and its trailing sell price after activation', async ({ page }) => {
  await serve(page, { user: 'investor', signupOpen: false, accounts: [] })
  let enabled = false
  let reached = false
  await page.route('**/api/trading/guards**', async route => {
    const guard = { plan_id: '42', account_id: '1', account_alias: '예시 계좌', symbol: '005930',
      state: 'holding', held_qty: 24, avg_entry_krw: 100000, highest_krw: reached ? 120000 : 100000,
      auto_sell_enabled: true, orders_supported: true, active_floor_krw: reached ? 115200 : null,
      next_trigger_krw: reached ? null : 101500, stop_pct: 0, profit_guard: {
        steps: [{ trigger_pct: 1.5, floor_pct: 0.5, sell_pct: 100, done: reached }],
        trail_activate_pct: 10, trail_pct: 4, trail_sell_pct: 100, trail_done: false,
      } }
    if (route.request().method() === 'DELETE') {
      enabled = false
      return route.fulfill({ status: 204 })
    }
    if (route.request().method() === 'PUT') {
      enabled = true
      return route.fulfill({ json: guard })
    }
    return route.fulfill({ json: { guards: enabled ? [guard] : [] } })
  })
  await page.goto('/#/portfolio')
  await page.evaluate(() => fetch('/api/accounts', { method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ account_alias: '예시 계좌', app_key: 'good-key', broker: 'kiwoom' }) }))
  await page.goto('/#/portfolio?account=1&stock=005930')
  await page.reload()
  const chart = page.getByRole('region', { name: '주가 차트' })
  const guard = page.getByRole('region', { name: '자동매도', exact: true })
  const guardSettings = guard.getByRole('button', { name: '설정', exact: true })
  const editor = page.getByRole('dialog', { name: '자동매도 설정' })
  const controls = chart.getByRole('button', { name: '기간 및 표시' })
  const settings = page.getByRole('dialog', { name: '기간 및 표시' })
  await guardSettings.press('Enter')
  const stages = page.locator('.guard-steps-wrap')
  await expect(stages.getByLabel('1단계 도달 수익률')).toBeVisible()
  expect(await stages.evaluate(el => el.scrollWidth <= el.clientWidth + 1)).toBe(true)
  await page.getByRole('button', { name: '계단식 수익 보전 켜기' }).click()
  await expect(editor.getByRole('button', { name: '수익 보전 끄기' })).toBeVisible()
  await editor.press('Escape')
  await expect(guardSettings).toBeFocused()
  await expect(guard).toContainText('도달 대기')
  await expect(guard).toContainText('101,500원')
  await controls.click()
  await settings.getByLabel('보호 매도선').check()
  await settings.getByLabel('도달가', { exact: true }).check()
  await settings.getByLabel('평가손익', { exact: true }).uncheck()
  await settings.getByRole('button', { name: '조회' }).click()
  await expect(chart.getByLabel('예시 계좌 1단계 도달가 101,500원')).toBeVisible()
  await expect(chart.getByLabel('예시 계좌 1단계 도달 후 매도선 100,500원')).toBeVisible()
  await controls.click()
  await settings.getByLabel('도달가', { exact: true }).uncheck()
  await settings.getByRole('button', { name: '조회' }).click()
  await expect(chart.getByLabel('예시 계좌 1단계 도달가 101,500원')).toHaveCount(0)
  await expect(chart.getByLabel('예시 계좌 1단계 도달 후 매도선 100,500원')).toBeVisible()
  await controls.click()
  await settings.getByLabel('도달가', { exact: true }).check()
  await settings.getByRole('button', { name: '조회' }).click()
  await expect(chart.locator('svg text').filter({ hasText: /매도|도달가/ })).toHaveCount(0)
  const band = chart.locator('g[data-chart-value]').filter({ has: page.locator('.hp-guard-band') })
  await band.focus()
  await expect(page.getByRole('tooltip')).toContainText('도달가 101,500원')
  await expect(page.getByRole('tooltip')).toContainText('도달 후 매도선 100,500원')
  await band.press('Escape')
  await controls.click()
  await settings.getByLabel('모든 단계 선 표시').check()
  await settings.getByRole('button', { name: '조회' }).click()
  await expect(chart.getByLabel('예시 계좌 고점 추적 도달가 110,000원')).toBeVisible()
  reached = true
  await page.reload()
  await expect(guard.getByRole('definition').filter({ hasText: '115,200원' })).toBeVisible()
  await controls.click()
  await settings.getByLabel('보호 매도선').check()
  await settings.getByRole('button', { name: '조회' }).click()
  await expect(chart.getByLabel('예시 계좌 고점 추적 매도선 115,200원')).toBeVisible()
  await expect(guard.getByRole('definition').filter({ hasText: '장중' })).toContainText('115,200원')
  await guard.getByText('단계별 기준가', { exact: true }).click()
  await expect(guard.getByRole('rowheader', { name: '1단계' })).toHaveCount(0)
  expect(await chart.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true)
  await guardSettings.click()
  await page.getByRole('button', { name: '수익 보전 끄기' }).click()
  await expect(editor.getByRole('button', { name: '계단식 수익 보전 켜기' })).toBeVisible()
  await editor.getByRole('button', { name: '닫기' }).click()
  await expect(guard).toContainText('미설정')
})

test('review regressions: today opens its journal, an order opened from the dashboard returns to the list, the order search takes typing, and reset clears every condition', async ({ page }) => {
  const state = { user: 'investor', signupOpen: false, accounts: [] as Record<string, unknown>[] }
  await serve(page, state)
  await page.goto('/#/dashboard')
  await page.evaluate(() => fetch('/api/accounts', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ account_alias: '키움 주계좌', app_key: 'good-key', app_secret: 's', broker: 'kiwoom' }) }))
  // Today's journal is an address of the real screens. It used to be refused as later than the example day.
  const today = await page.evaluate(() => new Date(Date.now() + 9 * 3_600_000).toISOString().slice(0, 10))
  await page.goto('/#/journal/' + today)
  const journal = page.locator('main.live-journal')
  await expect(journal.getByRole('heading', { level: 1 })).toHaveText('매매일지')
  await expect(journal.getByRole('link', { name: '다음 날' })).toHaveCount(0)
  const tomorrow = await page.evaluate(() => new Date(Date.now() + 33 * 3_600_000).toISOString().slice(0, 10))
  await page.goto('/#/journal/' + tomorrow)
  await expect(page.getByRole('heading', { level: 1, name: '찾을 수 없는 주소입니다' })).toBeVisible()

  await page.goto('/#/dashboard')
  await page.getByRole('table', { name: '최근 체결 내역' }).getByRole('link', { name: '삼성전자 체결 상세' }).first().click()
  const orders = page.locator('main.orders')
  await expect(orders.getByRole('heading', { level: 1 })).toHaveText('주문 상세')
  await orders.getByRole('link', { name: '주문 이력으로' }).click()
  await expect(orders.getByRole('heading', { level: 1 })).toHaveText('주문 이력')
  await expect(page).toHaveURL(/#\/orders$/)

  // Typed with the keyboard, letter by letter: the field keeps the focus and every letter.
  const search = orders.getByLabel('종목 검색')
  await search.click()
  await page.keyboard.type('00593', { delay: 30 })
  await expect(search).toHaveValue('00593')
  await expect(search).toBeFocused()
  await expect(page).toHaveURL(/q=00593/)
  const steps = await page.evaluate(() => history.length)
  await page.keyboard.type('0')
  expect(await page.evaluate(() => history.length)).toBe(steps)
  await orders.getByLabel('주문 출처').selectOption('직접')
  await orders.getByRole('button', { name: '조회' }).click()
  await expect(page).toHaveURL(/source=/)
  await orders.getByRole('button', { name: '조건 초기화' }).first().click()
  await expect(search).toHaveValue('')
  await expect(orders.getByLabel('주문 출처')).toHaveValue('')
  await expect(page).not.toHaveURL(/source=|q=/)
})

test('backtest: a wrong period is refused beside the button, a run shows its progress, then its verdict, criteria and trades', async ({ page }) => {
  await serve(page, { user: 'investor', signupOpen: false, accounts: [] })
  await page.goto('/#/backtests')
  const main = page.locator('main[data-screen="backtests"]')
  await expect(page.getByRole('note')).toHaveCount(0)
  await expect(main.getByText('아직 실행한 백테스트가 없습니다.')).toBeVisible()
  const newRun = main.getByRole('button', { name: '새 백테스트' })
  await newRun.click()
  const sheet = main.getByRole('dialog', { name: '새 백테스트' })
  await sheet.press('Escape')
  await expect(newRun).toBeFocused()
  await newRun.click()
  const initialViewport = page.viewportSize()!
  for (const width of test.info().project.name === 'live-mobile' ? [390] : [768, 1440]) {
    await page.setViewportSize({ width, height: width === 390 ? 844 : 900 })
    const body = sheet.locator('.sheet-body')
    await expect(sheet.getByRole('button', { name: '백테스트 실행' })).toBeInViewport({ ratio: 1 })
    expect(await body.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1)
    if (process.env.SHOTS) await sheet.screenshot({ path: process.env.SHOTS + '/설정-' + width + '.png' })
  }
  await page.setViewportSize(initialViewport)
  await sheet.locator('summary').filter({ hasText: '자금과 보유 한도' }).click()
  await expect(main.locator('select[name="version"]')).toHaveValue('1')
  await expect(main.getByLabel('대상 종목')).toHaveValue('1')
  // Beside the watch groups stand two wide lists: every watched stock, and every stock that has minute bars.
  await expect(main.getByLabel('대상 종목').getByRole('option', { name: /분봉이 있는 전체 종목 \(1,040종목\)/ })).toBeEnabled()
  await expect(main.getByLabel('대상 종목').getByRole('option', { name: /관심종목 전체 \(\d+종목\)/ })).toBeEnabled()
  await expect(main.getByLabel('예산 (원)')).toHaveValue('1,000,000')
  // The fields of one row share one height.
  const heights = await main.locator('.backtest-form').locator('select, input[type="text"], input[type="date"]').evaluateAll((list) => list.map((el) => el.getBoundingClientRect().height))
  expect(new Set(heights).size).toBe(1)
  const budget = sheet.getByLabel('예산 (원)')
  await budget.fill('0')
  await sheet.locator('summary').filter({ hasText: '자금과 보유 한도' }).click()
  await sheet.getByRole('button', { name: '백테스트 실행' }).click()
  await expect(budget).toBeFocused()
  await budget.fill('1000000')
  await main.getByLabel('시작일').fill('2026-11-20')
  await main.getByLabel('종료일').fill('2026-11-10')
  await main.getByRole('button', { name: '백테스트 실행' }).click()
  await expect(main.getByRole('alert')).toHaveText('시작일이 종료일보다 늦을 수 없습니다.')
  await expect(main.getByLabel('시작일')).toBeFocused()
  await main.getByLabel('시작일').fill('2026-11-01')
  await expect(main.getByRole('alert')).toHaveCount(0)
  await main.getByLabel('용도').selectOption('formal')
  await main.getByRole('button', { name: '백테스트 실행' }).click()
  await expect(page).toHaveURL(/#\/backtests\?run=1$/)
  const result = main.getByRole('region', { name: /예시 시초 돌파 v1/ })
  await expect(result).toContainText('정식 검증')
  // While it runs the screen says so. It reads the run again by itself until the verdict is there.
  await expect(result.getByRole('status')).toContainText('40%')
  await expect(result.locator('.badge')).toHaveText('미달', { timeout: 10_000 })
  await expect(result.locator('.backtest-metrics')).toContainText('수익률-1.25%')
  await expect(result.locator('.backtest-metrics')).toContainText('평균 손실-20,500원')
  // The profit factor and the average payoff are shown beside the return.
  await expect(result.locator('.backtest-metrics')).toContainText('손익비0.40')
  await expect(result.locator('.backtest-metrics')).toContainText('평균 손익비0.39')
  if (process.env.SHOTS) await result.screenshot({ path: process.env.SHOTS + '/결과-' + test.info().project.name + '.png' })
  await expect(result).toContainText('추격 상한 초과 3건')
  const criteria = main.getByRole('table', { name: '자동매매 기준과 측정값' })
  await expect(criteria.getByRole('row').filter({ hasText: '거래 건수' })).toContainText('30건 이상')
  await expect(criteria.getByRole('row').filter({ hasText: '최대 낙폭' })).toContainText('충족')
  const trades = main.getByRole('table', { name: '백테스트 거래' })
  await expect(trades.getByRole('row').filter({ hasText: '손절' })).toContainText('-14,000원')
  const rows = await trades.locator('tbody tr').evaluateAll((list) => list.map((r) => r.getBoundingClientRect().height))
  expect(Math.max(...rows)).toBeLessThanOrEqual(56)
  // The list is one link away and shows the run with its verdict.
  await result.getByRole('link', { name: '실행 기록' }).click()
  await expect(page).toHaveURL(/#\/backtests$/)
  const runs = main.getByRole('table', { name: '백테스트 실행 기록' })
  await expect(runs.getByRole('row').filter({ hasText: '예시 시초 돌파 v1' })).toContainText('미달')
  await expect(runs.getByRole('row').filter({ hasText: '예시 시초 돌파 v1' })).toContainText('-1.25%')
})

test('a new version: it starts from the chosen one, refuses unchanged and wrong numbers, and is chosen for the next backtest', async ({ page }) => {
  await serve(page, { user: 'investor', signupOpen: false, accounts: [] })
  await page.goto('/#/backtests?version=9')
  const main = page.locator('main[data-screen="backtests"]')
  await expect(main.getByRole('dialog', { name: '새 백테스트' })).toBeVisible()
  await expect(main.locator('select[name="version"]')).toHaveValue('9')
  await main.getByRole('button', { name: '닫기', exact: true }).click()
  await expect(page).toHaveURL(/#\/backtests$/)
  await main.getByRole('button', { name: '새 백테스트' }).click()
  await main.locator('select[name="version"]').selectOption('1')
  // The button acts on the chosen version, so it sits in its row at its height.
  await expect(main.locator('select[name="version"]')).toHaveValue('1')
  const picker = await main.locator('select[name="version"]').boundingBox()
  const button = await main.getByRole('button', { name: '새 버전' }).boundingBox()
  expect(Math.abs(button!.y - picker!.y)).toBeLessThanOrEqual(1)
  expect(Math.abs(button!.height - picker!.height)).toBeLessThanOrEqual(1)
  const dialog = page.getByRole('dialog', { name: '새 전략 버전' })
  // Each strategy has its own entry numbers. The stops and the size are shared.
  await main.locator('select[name="version"]').selectOption('9')
  await main.getByRole('button', { name: '새 버전' }).click()
  await expect(dialog.getByLabel('진입 시작 시각')).toHaveValue('09:05')
  await expect(dialog.getByLabel('시초 구간 (분)')).toHaveCount(0)
  await expect(dialog.getByLabel('추적 폭의 ATR 배수')).toHaveValue('0.75')
  await dialog.getByRole('button', { name: '취소' }).click()
  await main.locator('select[name="version"]').selectOption('1')
  await main.getByRole('button', { name: '새 버전' }).click()
  await expect(dialog.getByLabel('추적 폭의 ATR 배수')).toHaveValue('0.75')
  await expect(dialog.getByLabel('진입 마감 시각')).toHaveValue('14:30')
  if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + '/version-dialog-' + test.info().project.name + '.png' })
  await dialog.getByRole('button', { name: '새 버전 만들기' }).click()
  await expect(dialog.getByRole('alert')).toHaveText('같은 값의 버전이 이미 있습니다. v1을 고르세요.')
  await dialog.getByLabel('추적 폭의 ATR 배수').fill('0')
  await dialog.getByRole('button', { name: '새 버전 만들기' }).click()
  await expect(dialog.getByRole('alert')).toHaveText('추적 폭의 ATR 배수에 0보다 큰 숫자를 입력하세요.')
  await expect(dialog.getByLabel('추적 폭의 ATR 배수')).toBeFocused()
  await dialog.getByLabel('추적 폭의 ATR 배수').fill('1.5')
  await dialog.locator('select[name="volume_basis"]').selectOption('bar')
  await dialog.getByLabel('메모').fill('추적 폭을 넓힘')
  await dialog.getByRole('button', { name: '새 버전 만들기' }).click()
  await expect(dialog).toBeHidden()
  await expect(main.getByRole('status')).toHaveText('예시 시초 돌파 v2을 만들었습니다. 이 버전으로 백테스트를 실행할 수 있습니다.')
  await expect(main.locator('select[name="version"]')).toHaveValue('2')
  await expect(main.locator('select[name="version"]').locator('option:checked')).toHaveText('예시 시초 돌파 v2 (미검증)')
  // The result of a run shows the numbers of the version it used.
  await main.getByRole('button', { name: '백테스트 실행' }).click()
  const result = main.getByRole('region', { name: /예시 시초 돌파 v2/ })
  await result.getByText('실행 조건과 버전의 값').click()
  await expect(result.locator('.version-values')).toContainText('추적 폭의 ATR 배수1.5')
  await expect(result.locator('.version-values')).toContainText('거래량 기준돌파한 분봉예시 배수')
  if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + '/version-result-' + test.info().project.name + '.png', fullPage: true })
})

test('automatic trading starts off: the account is switched on with its limits, the halt is lifted after a question, and an assignment is added, switched and deleted', async ({ page }) => {
  const state = { user: 'investor', signupOpen: false, accounts: [], versions: [{ version_id: '1', version_no: 1, status: 'passed', note: '', params: {} }] }
  await serve(page, state)
  await page.goto('/#/assign')
  const main = page.locator('main[data-screen="assign"]')
  await expect(page.getByRole('note')).toHaveCount(0)
  const halt = main.getByRole('region', { name: '자동 주문 상태' })
  await expect(halt.locator('.badge')).toHaveText('전체 정지 중')
  const accounts = main.getByRole('table', { name: '계좌별 자동매매' })
  const toggle = accounts.getByRole('switch', { name: '한투 계좌 자동매수' })
  const sell = accounts.getByRole('switch', { name: '한투 계좌 자동매도' })
  await expect(sell).toBeChecked()
  await sell.click()
  await expect(sell).not.toBeChecked()
  await page.reload()
  await expect(sell).not.toBeChecked()
  await sell.click()
  await expect(sell).toBeChecked()
  await expect(toggle).toHaveAttribute('aria-checked', 'false')
  // An account whose broker has no order calls yet can not be switched on.
  await expect(accounts.getByRole('row').filter({ hasText: '키움 주계좌' })).toContainText('키움 주문 꺼 둠')
  // A limit that is not set says so in words, so it does not read as 0원.
  if (test.info().project.name === 'live-desktop') await expect(accounts.getByRole('row').filter({ hasText: '한투 계좌' })).toContainText('제한 없음')
  await toggle.click()
  const setting = page.getByRole('dialog', { name: '한투 계좌 자동매매' })
  await setting.getByLabel('이 계좌에서 자동매수를 켭니다').check()
  await expect(setting.getByText('켜면 이 계좌의 배정이 실제 매수 주문을 냅니다.')).toBeVisible()
  await setting.getByRole('button', { name: '저장' }).click()
  await expect(setting.getByRole('alert')).toHaveText('주문 한 건의 최대 금액은 0보다 큰 숫자로 입력하세요.')
  await expect(setting.getByLabel('주문 한 건의 최대 금액 (원)')).toBeFocused()
  await setting.getByLabel('주문 한 건의 최대 금액 (원)').fill('150000')
  await setting.getByLabel(/하루 손실 한도/).fill('20000')
  await setting.getByRole('button', { name: '저장' }).click()
  await expect(setting).toBeHidden()
  await expect(toggle).toHaveAttribute('aria-checked', 'true')
  await expect(accounts.getByRole('row').filter({ hasText: '한투 계좌' })).toContainText('150,000원')
  // Lifting the halt is what lets real orders out, so it asks first and says how many accounts are on.
  await halt.getByRole('button', { name: '전체 정지 풀기' }).click()
  const ask = page.getByRole('dialog', { name: '전체 정지 풀기' })
  await expect(ask).toContainText('자동매수가 켜진 계좌는 1개, 자동매도가 켜진 계좌는 1개입니다.')
  await ask.getByRole('button', { name: '전체 정지 풀기' }).click()
  await expect(halt.locator('.badge')).toHaveText('주문 허용')
  // Halting again takes one press.
  await halt.getByRole('button', { name: '모든 자동 주문 멈추기' }).click()
  await expect(halt.locator('.badge')).toHaveText('전체 정지 중')
  const assign = main.getByRole('region', { name: '배정' })
  await assign.getByRole('button', { name: '배정 추가' }).click()
  const form = page.getByRole('dialog', { name: '배정 추가' })
  await form.getByRole('button', { name: '배정 추가' }).click()
  await expect(form.getByRole('alert')).toHaveText('예산은 0보다 큰 숫자로 입력하세요.')
  await form.getByLabel('예산 (원)').fill('300000')
  await form.getByRole('button', { name: '배정 추가' }).click()
  const row = assign.getByRole('row').filter({ hasText: '예시 시초 돌파 v1' })
  await expect(row).toContainText('300,000원')
  await expect(row).toContainText('반도체 대형 1종목')
  const heights = await assign.locator('tbody tr').evaluateAll((rows) => rows.map((r) => r.getBoundingClientRect().height))
  expect(Math.max(...heights)).toBeLessThanOrEqual(56)
  if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + '/assign-' + test.info().project.name + '.png', fullPage: true })
  await row.getByRole('switch').click()
  await expect(row.getByRole('switch')).toHaveAttribute('aria-checked', 'false')
  await row.getByRole('button', { name: /배정 삭제/ }).click()
  await page.getByRole('dialog', { name: '배정 삭제' }).getByRole('button', { name: '삭제' }).click()
  await expect(assign.getByText('배정이 없습니다.')).toBeVisible()
})

test('today: the holdings of the plans are shown next to the broker balance, with the stock that differs first', async ({ page }) => {
  const held = { plan_id: '6', account_id: '7', symbol: '000660', name: 'SK하이닉스', state: 'holding', close_reason: null, held_qty: 5, avg_entry_krw: '100000', bought_krw: '500000', sold_krw: '0', stop_pct: '4', trail_pct: '3',
    exit_time: '15:20', hold_days: 0, trade_date: '2026-11-30', created_at: '2026-11-30T00:00:10Z', closed_at: null, orders: [], events: [] }
  const state = { user: 'investor', signupOpen: false, accounts: [], trading: { halted: false, watcher_seen_at: new Date().toISOString(), plans: [held], assignments: [],
    account: { account_id: '7', account_alias: '한투 계좌', broker: 'kis', connection_status: 'connected', orders_supported: true, auto_enabled: true, max_order_krw: '150000', daily_loss_limit_krw: null, stop: null } },
    reconciliation: { checked_at: '2026-11-30T01:00:00Z', mismatched: 1, accounts: [{ account_id: '7', account_alias: '한투 계좌', broker: 'kis', as_of: '2026-11-30T00:55:00Z', sync_status: 'succeeded', sync_error: null, mismatched: 1, outside: 2,
      holdings: [{ symbol: '000660', name: 'SK하이닉스', plan_qty: 5, broker_qty: 3, sellable_qty: 3, diff_qty: -2, status: 'broker_less', plan_ids: ['6'] },
        { symbol: '005930', name: '삼성전자', plan_qty: 10, broker_qty: 10, sellable_qty: 10, diff_qty: 0, status: 'match', plan_ids: ['7'] },
        { symbol: '005380', name: '현대차', plan_qty: 0, broker_qty: 4, sellable_qty: 4, diff_qty: 4, status: 'outside', plan_ids: [] }] }] } }
  await serve(page, { ...state, planRows: [] })
  await page.goto('/#/monitor')
  const summary = page.getByLabel('매매 계획 현황')
  await expect(summary.locator('dt')).toHaveText(['계좌', '보유 중', '오늘 새 계획', '오늘 종료', '오늘 실현손익', '보유 평가손익'])
  // The held plan has no last price, so what it is worth now is not known.
  await expect(summary.locator('dd')).toHaveText(['한투 계좌', '1건', '1건', '0건', '0원 모든 매매, 수수료와 세금 뺀 값', '미확인'])
  const check = page.locator('main[data-screen="monitor"]').getByRole('region', { name: '증권사 잔고 대조' })
  await expect(check.getByText('차이 1종목')).toBeVisible()
  const rows = check.getByRole('table').locator('tbody tr')
  await expect(rows).toHaveCount(2)
  await expect(rows.first()).toContainText('SK하이닉스')
  await expect(rows.first()).toContainText('-2주')
  await expect(rows.first()).toContainText('증권사가 적음')
  await expect(check).toContainText('한투 계좌 09:55 기준')
  await oneLine(check.getByRole('table'))
  // The row of a stock with one plan opens that plan.
  await rows.first().click()
  await expect(page).toHaveURL(/#\/monitor\?plan=6$/)
})

test('today: the strategy menu names 백테스트 on a phone too, and every name fits whole on one line', async ({ page }) => {
  await serve(page, { user: 'investor', signupOpen: false, accounts: [], trading: { halted: false, watcher_seen_at: new Date().toISOString(), plans: [], assignments: [], account: null } })
  await page.goto('/#/monitor')
  const menu = page.getByRole('navigation', { name: '전략', exact: true })
  const phone = page.viewportSize()!.width < 768
  await expect(menu.getByRole('link')).toHaveText(phone ? ['운용', '단타', '배정', '전략', '팩터', '백테스트'] : ['오늘의 운용', '실시간 단타', '전략 배정', '전략 목록', '팩터', '백테스트'], { useInnerText: true })
  for (const width of phone ? [320, 360, 390, 412] : [page.viewportSize()!.width]) {
    await page.setViewportSize({ width, height: 800 })
    // No name is cut, none wraps to a second line, and the menu does not run past the page.
    const names = await menu.getByRole('link').evaluateAll((links) => links.map((a) => ({ text: (a as HTMLElement).innerText, cut: a.scrollWidth > a.clientWidth + 1, tall: a.getBoundingClientRect().height })))
    expect(names.filter((n) => n.cut).map((n) => n.text), 'cut at ' + width).toEqual([])
    expect(new Set(names.map((n) => Math.round(n.tall))).size, 'one height at ' + width).toBe(1)
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0)
  }
})

test('today: a plan shows where it stands and why its order waits, a stopped watcher is a warning, and no passed version means no assignment', async ({ page }) => {
  // Today is 2026-11-30. NAVER was bought on an earlier day and is being sold now; SK하이닉스 was bought and sold today.
  const plan = { plan_id: '5', trade_date: '2026-11-30', strategy_name: '예시 돌파', version_no: 2, account_id: '7', symbol: '005930', name: '삼성전자', state: 'waiting', close_reason: null, held_qty: 0, avg_entry_krw: null, bought_krw: '0', sold_krw: '0', stop_pct: '4.000', trail_pct: '3.000', exit_time: '15:20',
    orders: [{ intent_id: '1', purpose: 'entry', qty: 3, limit_price_krw: '84500', status: 'held', hold_reason: 'halted', reason: null, broker_order_no: null, filled_qty: 0, order_id: null }],
    events: [{ at: '2026-11-30T00:00:10Z', kind: 'created', detail: { by: 'assignment' } }, { at: '2026-11-30T00:22:05Z', kind: 'signal', detail: { minute: '09:21', qty: 3 } }, { at: '2026-11-30T00:22:06Z', kind: 'order_held', detail: { purpose: 'entry', reason: 'halted' } }] }
  const exitOrder = (status: string, qty: number, filled: number) => ({ intent_id: 'x' + qty + status, purpose: 'exit', qty, limit_price_krw: '199000', status, hold_reason: null, reason: null, broker_order_no: '7001', filled_qty: filled, order_id: '70' })
  const selling = { ...plan, plan_id: '6', trade_date: '2026-11-27', strategy_name: null, version_no: null, profit_guard: { steps: [] }, close_stop_sell_pct: 30, symbol: '035420', name: 'NAVER', state: 'exiting', held_qty: 2, avg_entry_krw: '200000', bought_krw: '400000', orders: [exitOrder('accepted', 2, 0)], events: [] }
  const done = { ...plan, plan_id: '4', strategy_name: null, version_no: null, symbol: '000660', name: 'SK하이닉스', state: 'closed', close_reason: 'trail', closed_at: '2026-11-30T02:00:00Z', avg_entry_krw: '49000', bought_krw: '490000', sold_krw: '503000',
    orders: [{ ...exitOrder('done', 10, 10), intent_id: 'e10', purpose: 'entry' }, exitOrder('done', 10, 10)], events: [] }
  // The schedule of the waiting plan: the line it buys above, the window and the last price.
  Object.assign(plan, { schedule: { line_krw: '85000', entry_from: '09:05', entry_until: '14:30', price_krw: 84500, price_at: '2026-11-30T02:59:00Z', entry_price_krw: 85000, estimated: true, stop_price_krw: '80750', trail_price_krw: null,
    breakeven_from_krw: '87550', step2_from_krw: '93500', step2_trail_pct: '4', exit_day: '2026-12-14', exit_time: '15:20' } })
  // A second waiting plan whose order is not held, so its row says when it buys.
  const later = { ...plan, plan_id: '8', symbol: '066570', name: 'LG전자', orders: [], events: [] }
  // The plan record has a plan of an earlier day that closed this morning; /trading no longer lists it.
  const state = { user: 'investor', signupOpen: false, accounts: [], todayRealized: 13000, planRows: [{ plan_id: '3', trade_date: '2026-11-27', closed_at: '2026-11-30T01:00:00Z' }],
    trading: { halted: true, watcher_seen_at: '2026-11-30T02:50:00Z', plans: [plan, later, selling, done], assignments: [],
    account: { account_id: '7', account_alias: '한투 계좌', broker: 'kis', connection_status: 'connected', orders_supported: true, auto_enabled: true, max_order_krw: '150000', daily_loss_limit_krw: null, stop: null } } }
  await serve(page, state)
  await page.goto('/#/monitor')
  const main = page.locator('main[data-screen="monitor"]')
  // The clock of the test is Monday noon. The watcher last ran ten minutes ago.
  await expect(main.getByRole('alert')).toContainText('감시 프로세스가 3분 넘게 돌지 않았습니다.')
  await expect(main.getByRole('status')).toContainText('전체 정지 중입니다.')
  const table = main.getByRole('table', { name: '오늘의 매매 계획' })
  const strategyCell = table.getByRole('row').filter({ hasText: '삼성전자' }).getByRole('cell', { name: /예시 돌파 v2/ })
  await expect(table.getByRole('columnheader', { name: '전략', exact: true })).toBeVisible()
  await expect(table.getByRole('row').filter({ hasText: 'NAVER' })).toContainText('직접 매수, 수익 보전과 마감 손절')
  await expect(table.getByRole('row').filter({ hasText: 'SK하이닉스' })).toContainText('직접 만든 계획')
  await expect(table.getByRole('row').filter({ hasText: '삼성전자' })).toContainText('진입 대기')
  await expect(table.getByRole('row').filter({ hasText: '삼성전자' })).toContainText('전체 정지 중')
  await expect(table.getByRole('row').filter({ hasText: 'SK하이닉스' })).toContainText('추적 청산')
  await expect(table.getByRole('row').filter({ hasText: 'SK하이닉스' })).toContainText('13,000원')
  const summary = main.getByLabel('매매 계획 현황')
  // Held: NAVER. New today: 삼성전자, LG전자 and SK하이닉스. Closed today: SK하이닉스 and the earlier plan from the record.
  // NAVER is held without a last price, so its value now is unknown. The realized profit is the dashboard's.
  await expect(summary.locator('dd')).toHaveText(['한투 계좌', '1건', '3건', '2건', '+13,000원 모든 매매, 수수료와 세금 뺀 값', '미확인'])
  // The summary holds only the count; the period it covers is said in words under the table.
  await expect(main.getByText('오늘 종료는 최근 92일 안에 만든 계획 가운데 오늘 끝난 계획만 셉니다.')).toBeVisible()
  // A sell order already with the broker is the next thing, and a plan sold today by its own orders has a known profit.
  await expect(table.getByRole('row').filter({ hasText: 'NAVER' })).toContainText('지금, 매도 체결 대기')
  await expect(table.getByRole('row').filter({ hasText: 'NAVER' })).toContainText('미확인')
  const viewport = page.viewportSize()!
  for (const width of test.info().project.name === 'live-mobile' ? [320, 390] : [768, 1440]) {
    await page.setViewportSize({ width, height: viewport.height })
    await expect(strategyCell).toBeInViewport({ ratio: 1 })
    expect(await summary.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1)
    const [summaryBox, tableBox] = await Promise.all([summary.boundingBox(), table.locator('..').boundingBox()])
    expect(Math.abs(summaryBox!.x - tableBox!.x)).toBeLessThan(2)
    expect(Math.abs(summaryBox!.width - tableBox!.width)).toBeLessThan(2)
    if (process.env.SHOTS) await main.getByRole('region', { name: /오늘의 매매 계획/ }).screenshot({ path: process.env.SHOTS + '/현황-' + width + '.png' })
  }
  await page.setViewportSize(viewport)
  // The price now, the price it buys at and the price it stops at are in the row, on a phone too.
  const samsung = table.getByRole('row').filter({ hasText: '삼성전자' })
  for (const shown of ['84,500', '85,000', '80,750', '93,500']) await expect(samsung).toContainText(shown)
  // When it buys and when it ends can be read without opening it, on a desktop.
  if (test.info().project.name.endsWith('desktop')) {
    await expect(table.getByRole('row').filter({ hasText: '삼성전자' })).toContainText('매수 보류, 전체 정지 중')
    await expect(table.getByRole('row').filter({ hasText: 'LG전자' })).toContainText('14:30까지, 돌파하면 매수')
  }
  const rows = await table.locator('tbody tr').evaluateAll((list) => list.map((r) => r.getBoundingClientRect().height))
  expect(Math.max(...rows)).toBeLessThanOrEqual(56)
  // On a desktop the last column, the sum of the profit, is in view without scrolling the table sideways.
  if (test.info().project.name.endsWith('desktop')) {
    await expect(table.getByRole('columnheader', { name: '손익 합계' })).toBeInViewport({ ratio: 1 })
    expect(await table.locator('..').evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1)
  }
  if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + '/monitor-' + test.info().project.name + '.png', fullPage: true })
  await table.getByRole('link', { name: '삼성전자 계획 상세' }).click()
  await expect(main.getByRole('region', { name: /삼성전자/ }).getByText('예시 돌파 v2')).toBeVisible()
  const timeline = main.getByRole('region', { name: '이 계획의 일정' })
  await expect(timeline).toContainText('09:05부터 14:30까지 1분봉 종가가 85,000원을 처음 넘는 분에 삽니다')
  await expect(timeline).toContainText('돌파선보다 0.6% 아래')
  await expect(timeline).toContainText('14:30까지 신호가 없으면 다음 바퀴에 끝납니다')
  await expect(timeline).toContainText('12.14 15:20까지 보유')
  await expect(timeline).toContainText('93,500원에 닿으면 이익을 잠그는 추적 청산이 시작됩니다')
  await expect(page).toHaveURL(/#\/monitor\?plan=5$/)
  await expect(main.getByRole('table', { name: '계획의 주문' }).getByRole('row').filter({ hasText: '진입 매수' })).toContainText('보류')
  const log = main.getByRole('table', { name: '계획의 진행 기록' })
  await expect(log.getByRole('row').filter({ hasText: '진입 신호' })).toContainText('09:21 신호, 3주')
  await expect(log.getByRole('row').filter({ hasText: '주문 보류' })).toContainText('전체 정지 중')
  await main.getByRole('link', { name: '오늘의 매매 계획' }).click()
  await expect(page).toHaveURL(/#\/monitor$/)
  // Without a version that passed its formal backtest nothing can be assigned, and the screen says why.
  await page.goto('/#/assign')
  const assign = page.locator('main[data-screen="assign"]').getByRole('region', { name: '배정' })
  await expect(assign.getByRole('button', { name: '배정 추가' })).toBeDisabled()
  await expect(assign).toContainText('정식 검증을 통과한 전략 버전이 없어 배정할 수 없습니다.')
})

test('risk disclosure exclusion is off, can not be turned on without a DART key, and says what it does when it is switched', async ({ page }) => {
  const state: { [key: string]: unknown } = { user: 'investor', signupOpen: false, accounts: [] }
  await serve(page, state)
  await page.goto('/#/assign')
  const card = page.locator('main[data-screen="assign"]').getByRole('region', { name: '위험 공시 종목 제외' })
  const toggle = card.getByRole('switch', { name: '위험 공시 종목 제외' })
  // It starts off. Without a DART key the switch is disabled, and the card says where to put the key.
  await expect(toggle).toHaveAttribute('aria-checked', 'false')
  await expect(toggle).toBeDisabled()
  await expect(card).toContainText('최근 30일 안에 위험 공시가 난 종목에는 새 매매 계획을 만들지 않습니다. 이미 보유한 종목과 열려 있는 계획은 그대로 둡니다.')
  await expect(card).toContainText('유상증자, 감자, 거래정지, 관리종목, 상장폐지, 횡령, 배임, 불성실공시 가운데 하나가 든 공시입니다.')
  await expect(card).toContainText('공시를 아직 읽지 못한 종목은 막지 않습니다.')
  await expect(card.getByRole('link', { name: '외부 서비스 연동에서 DART 키 등록' })).toHaveAttribute('href', '#/services')
  await expect(card.getByRole('link', { name: '회차 실행 이력의 계획이 되지 않은 후보' })).toHaveAttribute('href', '#/log')
  // With a key it can be switched on. The card says when it applies, and a reload shows the saved state.
  state.keys = { dart: 'a'.repeat(40) }
  await page.reload()
  await expect(toggle).toBeEnabled()
  const saved = page.waitForRequest((r) => r.url().endsWith('/api/settings/entry-filters') && r.method() === 'PUT')
  await toggle.click()
  expect((await saved).postDataJSON()).toEqual({ exclude_risk_disclosures: true })
  await expect(toggle).toHaveAttribute('aria-checked', 'true')
  await expect(card.getByRole('status')).toHaveText('위험 공시 종목 제외를 켰습니다. 다음 매매 계획부터 적용합니다.')
  await page.reload()
  await expect(toggle).toHaveAttribute('aria-checked', 'true')
  // The key goes away while it is on: it can still be switched off, and then not on again.
  state.keys = {}
  await page.reload()
  await expect(toggle).toBeEnabled()
  await toggle.click()
  await expect(card.getByRole('status')).toHaveText('위험 공시 종목 제외를 껐습니다.')
  await expect(toggle).toBeDisabled()
  // The card fits the phone without the page scrolling sideways.
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth)).toBe(true)
})

const oneLine = async (table: import('@playwright/test').Locator) => expect(Math.max(...(await table.locator('tbody tr').evaluateAll((list) => list.map((r) => r.getBoundingClientRect().height))))).toBeLessThanOrEqual(56)

test('a budget can be a share of what the account is worth, and switching the assignment off keeps the share', async ({ page }) => {
  const state: { [key: string]: unknown } = { user: 'investor', signupOpen: false, accounts: [], versions: [{ version_id: '1', version_no: 1, status: 'passed', note: '', params: {} }],
    trading: { halted: true, watcher_seen_at: null, plans: [], assignments: [], account: { account_id: '7', account_alias: '한투 계좌', broker: 'kis', connection_status: 'connected', orders_supported: true, auto_enabled: false,
      max_order_krw: '300000', max_order_pct: null, equity_krw: '10000000', max_order_applied_krw: '300000', daily_loss_limit_krw: null, stop: null } } }
  await serve(page, state)
  await page.goto('/#/assign')
  const main = page.locator('main[data-screen="assign"]')
  const assign = main.getByRole('region', { name: '배정' })
  await assign.getByRole('button', { name: '배정 추가' }).click()
  const form = page.getByRole('dialog', { name: '배정 추가' })
  await form.getByLabel('예산 (원)').fill('500000')
  const share = form.getByLabel('계좌 평가액 대비 비율 (%)')
  // Out of range is refused in the form and nothing is sent.
  await share.fill('120')
  await form.getByRole('button', { name: '배정 추가' }).click()
  await expect(form.getByRole('alert')).toHaveText('비율은 0보다 크고 100 이하인 숫자로 입력하거나 비워 두세요.')
  await share.fill('30')
  await expect(form).toContainText('지금 평가액 10,000,000원의 30%는 3,000,000원입니다.')
  const sent = page.waitForRequest((r) => r.url().endsWith('/api/assignments') && r.method() === 'POST')
  await form.getByRole('button', { name: '배정 추가' }).click()
  expect((await sent).postDataJSON()).toMatchObject({ budget_krw: 500000, budget_pct: 30 })
  const row = assign.getByRole('row').filter({ hasText: '예시 시초 돌파 v1' })
  if (test.info().project.name === 'desktop') await expect(row).toContainText('3,000,000원 (평가액의 30%)')
  await oneLine(assign.getByRole('table'))
  const changed = page.waitForRequest((r) => /\/api\/assignments\/\d+$/.test(r.url()) && r.method() === 'PUT')
  await row.getByRole('switch').click()
  expect((await changed).postDataJSON()).toMatchObject({ budget_pct: 30, enabled: false })
})

test('an assignment can take every stock with bars when its strategy knows its line, and the list says how many candidates today has', async ({ page }) => {
  const state: { [key: string]: unknown } = { user: 'investor', signupOpen: false, accounts: [], versions: [{ version_id: '1', version_no: 1, status: 'passed', note: '', params: {} }] }
  await serve(page, state)
  await page.goto('/#/assign')
  const main = page.locator('main[data-screen="assign"]')
  const assign = main.getByRole('region', { name: '배정' })
  await assign.getByRole('button', { name: '배정 추가' }).click()
  const form = page.getByRole('dialog', { name: '배정 추가' })
  // A strategy that can not run wide shows the choice, switched off, with the reason.
  const wide = form.getByLabel('대상 종목').locator('option', { hasText: '넓은 대상' })
  await expect(wide).toHaveAttribute('disabled', '')
  await expect(wide).toHaveText('넓은 대상 (분봉이 있는 1,020종목, 이 전략은 쓸 수 없음)')
  await expect(form).toContainText('관심 그룹은 30종목까지이고, 모든 종목을 매분 감시합니다.')
  await form.getByRole('button', { name: '취소' }).click()
  state.wideKeys = ['example_range']
  await page.reload()
  await assign.getByRole('button', { name: '배정 추가' }).click()
  await expect(wide).not.toHaveAttribute('disabled')
  await form.getByLabel('대상 종목').selectOption('bars_all')
  await expect(form).toContainText('장중에 돌파선에 3% 안으로 다가온 종목만 감시합니다.')
  await form.getByLabel('예산 (원)').fill('500000')
  if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + '/assign-wide-form-' + test.info().project.name + '.png' })
  const sent = page.waitForRequest((r) => r.url().endsWith('/api/assignments') && r.method() === 'POST')
  await form.getByRole('button', { name: '배정 추가' }).click()
  expect((await sent).postDataJSON()).toMatchObject({ universe: 'bars_all', budget_krw: 500000 })
  expect((await sent).postDataJSON().watch_group_id).toBeUndefined()
  const row = assign.getByRole('row').filter({ hasText: '예시 시초 돌파 v1' })
  if (test.info().project.name === 'desktop') await expect(row).toContainText('넓은 대상 1,020종목, 오늘 후보 37종목')
  await oneLine(assign.getByRole('table'))
  // Every column title of the list is read whole, 오늘 새 계획 too, where it is shown.
  for (const head of await assign.getByRole('columnheader').all()) {
    if (await head.isVisible()) expect(await head.evaluate((el) => el.scrollWidth - el.clientWidth), await head.textContent() ?? '').toBeLessThanOrEqual(0)
  }
  if (test.info().project.name.endsWith('desktop')) await expect(assign.getByRole('columnheader', { name: '오늘 새 계획' })).toBeVisible()
  // Switching it off keeps it wide.
  const changed = page.waitForRequest((r) => /\/api\/assignments\/\d+$/.test(r.url()) && r.method() === 'PUT')
  await row.getByRole('switch').click()
  expect((await changed).postDataJSON()).toMatchObject({ universe: 'bars_all', enabled: false })
  if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + '/assign-wide-' + test.info().project.name + '.png', fullPage: true })
})

const shot = async (page: Page, name: string) => {
  if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + '/' + name + '-' + test.info().project.name + '.png', fullPage: true })
}

test('alerts: sending and confirmed cancels can be chosen, and a failed notification is sent again from its row', async ({ page }) => {
  const sent = [{ notification_id: '3', created_at: '2026-11-30T00:25:10Z', kind: 'order_cancelled', text: '[한투 계좌] 삼성전자 진입 매수 주문 취소 확정: 취소 6주, 체결 4주', status: 'failed', error: 'HTTP 500' },
    { notification_id: '2', created_at: '2026-11-30T00:22:10Z', kind: 'filled', text: '[한투 계좌] 삼성전자 매수 부분 체결: 4주, 19,900원, 누적 4주, 잔량 6주, 보유 4주', status: 'sent', error: null },
    { notification_id: '1', created_at: '2026-11-30T00:22:06Z', kind: 'order_sent', text: '[한투 계좌] 삼성전자 진입 매수 주문 전송: 10주, 지정가 20,000원, 전송 09:22:06', status: 'skipped', error: null }]
  const state: Record<string, any> = { user: 'investor', signupOpen: false, accounts: [], sent }
  await serve(page, state)
  await page.goto('/#/alerts')
  const main = page.locator('main[data-screen="alerts"]')
  // A new channel starts with every kind, the two new ones among them, each with its own switch.
  await main.getByRole('button', { name: '채널 추가' }).click()
  const dialog = page.getByRole('dialog', { name: '채널 추가' })
  for (const kind of ['주문 전송', '주문 취소', '오늘의 전략 브리핑', '공모주 청약과 상장', '모의 전략 신호', '서버 작업 실패']) await expect(dialog.getByRole('checkbox', { name: kind, exact: true })).toBeChecked()
  await expect(dialog).toContainText('증권사에서 잔량 취소가 확정됐을 때')
  await dialog.getByLabel('웹훅 주소').fill('https://discord.com/api/webhooks/123/abcWXYZ')
  await dialog.getByRole('checkbox', { name: '주문 전송', exact: true }).uncheck()
  const made = page.waitForRequest((r) => r.url().endsWith('/api/notifications/channels') && r.method() === 'POST')
  await dialog.getByRole('button', { name: '채널 추가' }).click()
  expect((await made).postDataJSON().events).toEqual(['order_accepted', 'order_rejected', 'filled', 'order_cancelled', 'account_stopped', 'daily_briefing', 'public_offer', 'paper_signal', 'watcher_stalled', 'risk_disclosure', 'job_failed'])
  // Selected kinds are shown as a count, so the tools of the row stay inside the card.
  const channels = main.getByRole('table', { name: '알림 채널' })
  if (test.info().project.name.endsWith('desktop')) await expect(channels.getByRole('row').filter({ hasText: 'Discord' })).toContainText('12종 가운데 11종')
  await expect(channels.getByRole('button', { name: /채널 삭제/ })).toBeInViewport({ ratio: 1 })
  // Manual strategy briefing sends to the enabled channel and adds a row to recent notifications.
  await main.getByRole('button', { name: '지금 브리핑 보내기' }).click()
  await expect(main.getByRole('status').filter({ hasText: '오늘의 전략 브리핑을 1개 채널로 보냈습니다.' })).toBeVisible()
  await expect(main.getByRole('table', { name: '최근 알림' }).getByRole('row').filter({ hasText: '[오늘의 전략 브리핑]' })).toContainText('전송')
  // Only the failed row can be sent again. A failure says why, and the row stays failed.
  const table = main.getByRole('table', { name: '최근 알림' })
  const failed = table.getByRole('row').filter({ hasText: '취소 확정' })
  await expect(table.getByRole('button', { name: /다시 보내기/ })).toHaveCount(1)
  await expect(failed).toContainText('전송 실패')
  await oneLine(table)
  state.hookDown = true
  await failed.getByRole('button', { name: /다시 보내기 주문 취소/ }).click()
  await expect(main.getByRole('alert')).toContainText('알림을 보내지 못했습니다.')
  await expect(failed).toContainText('전송 실패')
  state.hookDown = false
  await failed.getByRole('button', { name: /다시 보내기 주문 취소/ }).click()
  await expect(main.getByRole('status').filter({ hasText: '다시 보냈습니다' })).toContainText('주문은 다시 나가지 않습니다.')
  await expect(failed).not.toContainText('전송 실패')
  await expect(table.getByRole('button', { name: /다시 보내기/ })).toHaveCount(0)
  expect(state.resends).toBe(2)
  await shot(page, 'alerts-resend')
})

test('alerts: a wrong address is refused in the form, a channel is added, tested, told when the test fails, switched off, changed and deleted', async ({ page }) => {
  const sent = [{ notification_id: '2', created_at: '2026-11-30T00:22:10Z', kind: 'filled', text: '[한투 계좌] 삼성전자 매수 체결: 3주, 84,400원, 보유 3주', status: 'sent', error: null },
    { notification_id: '1', created_at: '2026-11-30T00:22:06Z', kind: 'order_accepted', text: '[한투 계좌] 삼성전자 진입 매수 주문 접수: 3주, 지정가 84,500원', status: 'skipped', error: null }]
  const state: Record<string, any> = { user: 'investor', signupOpen: false, accounts: [], sent }
  await serve(page, state)
  await page.goto('/#/alerts')
  const main = page.locator('main[data-screen="alerts"]')
  await expect(page.getByRole('note')).toHaveCount(0)
  await expect(main).toContainText('등록한 채널이 없습니다.')
  await expect(main.getByRole('button', { name: '지금 브리핑 보내기' })).toBeDisabled()
  await main.getByRole('button', { name: '채널 추가' }).click()
  const dialog = page.getByRole('dialog', { name: '채널 추가' })
  await dialog.getByRole('button', { name: '채널 추가' }).click()
  await expect(dialog.getByRole('alert')).toHaveText('웹훅 주소를 입력하세요.')
  await expect(dialog.getByLabel('웹훅 주소')).toBeFocused()
  await dialog.getByLabel('웹훅 주소').fill('https://example.com/hook')
  await dialog.getByRole('button', { name: '채널 추가' }).click()
  await expect(dialog.getByRole('alert')).toContainText('Discord나 Slack의 웹훅 주소를 입력하세요.')
  // Every kind starts checked. With none left the form says so and nothing is sent.
  await dialog.getByLabel('웹훅 주소').fill('https://discord.com/api/webhooks/123/abcWXYZ')
  for (const kind of ['주문 전송', '주문 접수', '주문 거절', '체결', '주문 취소', '계좌 자동 중지', '오늘의 전략 브리핑', '공모주 청약과 상장', '모의 전략 신호', '감시 프로세스 멈춤', '보유 종목 위험 공시', '서버 작업 실패']) await dialog.getByRole('checkbox', { name: kind, exact: true }).uncheck()
  await dialog.getByRole('button', { name: '채널 추가' }).click()
  await expect(dialog.getByRole('alert')).toHaveText('받을 알림을 하나 이상 고르세요.')
  await dialog.getByRole('checkbox', { name: '계좌 자동 중지', exact: true }).check()
  await dialog.getByRole('checkbox', { name: '감시 프로세스 멈춤', exact: true }).check()
  await dialog.getByRole('button', { name: '채널 추가' }).click()
  await expect(dialog).toBeHidden()
  const table = main.getByRole('table', { name: '알림 채널' })
  const row = table.getByRole('row').filter({ hasText: 'Discord ••••WXYZ' })
  await expect(row).toContainText('전송 전')
  await expect(main).not.toContainText('abcWXYZ')
  await row.getByRole('button', { name: '시험 전송 Discord ••••WXYZ' }).click()
  await expect(main.getByRole('status')).toContainText('Discord ••••WXYZ 채널로 시험 알림을 보냈습니다.')
  await expect(row).toContainText('정상')
  state.hookDown = true
  await row.getByRole('button', { name: '시험 전송 Discord ••••WXYZ' }).click()
  await expect(main.getByRole('alert')).toContainText('알림을 보내지 못했습니다.')
  await expect(main.getByRole('alert')).toContainText('응답: HTTP 404')
  await expect(row).toContainText('전송 실패')
  await oneLine(table)
  await oneLine(main.getByRole('table', { name: '최근 알림' }))
  await expect(main.getByRole('table', { name: '최근 알림' }).getByRole('row').filter({ hasText: '주문 접수: 3주' })).toContainText('보내지 않음')
  await shot(page, 'alerts')
  // A phone has no room for the switch in the row: the channel is switched in its dialog, and the status says it is off.
  if (test.info().project.name.includes('mobile')) {
    await row.getByRole('button', { name: '채널 수정 Discord ••••WXYZ' }).click()
    await page.getByRole('dialog', { name: '채널 수정' }).getByRole('checkbox', { name: '이 채널로 알림을 보냅니다' }).uncheck()
    await page.getByRole('dialog', { name: '채널 수정' }).getByRole('button', { name: '저장' }).click()
    const box = await row.getByRole('button', { name: '채널 삭제 Discord ••••WXYZ' }).boundingBox()
    expect(box!.x + box!.width).toBeLessThanOrEqual(390 - 16)
  } else {
    await row.getByRole('switch', { name: 'Discord ••••WXYZ 사용' }).click()
    await expect(row.getByRole('switch')).toHaveAttribute('aria-checked', 'false')
  }
  await expect(row).toContainText('꺼짐')
  // Changing a channel keeps its address unless a new one is typed.
  await row.getByRole('button', { name: '채널 수정 Discord ••••WXYZ' }).click()
  const edit = page.getByRole('dialog', { name: '채널 수정' })
  await expect(edit.getByLabel('웹훅 주소')).toHaveValue('')
  await expect(edit.getByRole('checkbox', { name: '체결', exact: true })).not.toBeChecked()
  await edit.getByRole('checkbox', { name: '체결', exact: true }).check()
  await shot(page, 'alerts-dialog')
  await edit.getByRole('button', { name: '저장' }).click()
  await expect(row).toContainText('체결, 계좌 자동 중지, 감시 프로세스 멈춤')
  await row.getByRole('button', { name: '채널 삭제 Discord ••••WXYZ' }).click()
  await page.getByRole('dialog', { name: '채널 삭제' }).getByRole('button', { name: '삭제' }).click()
  await expect(main).toContainText('등록한 채널이 없습니다.')
})

test('audit log: the switch and its limits are found, a kind narrows the list, a record shows before and after, and the return keeps the kind', async ({ page }) => {
  const event = (id: string, at: string, action: string, changes: Record<string, unknown[]>, more: Record<string, unknown> = {}) => ({ actor: 'investor', audit_id: id, occurred_at: at, action, outcome: 'succeeded', target_type: 'x', target_id: null, account_id: null, account_alias: null, reason_code: null, changes, ...more })
  const audit = [
    event('5', '2026-11-30T02:10:00Z', 'trading.resume', { halted: [true, false] }),
    event('4', '2026-11-30T02:05:00Z', 'trading.account_on', { auto_enabled: [false, true], max_order_krw: ['300000', '500000'], daily_loss_limit_krw: [null, '50000'] }, { account_id: '7', account_alias: '한투 계좌' }),
    event('3', '2026-11-30T01:00:00Z', 'session.log_in', {}, { outcome: 'failed', reason_code: 'authentication_failed' }),
    event('2', '2026-11-29T23:00:00Z', 'account.connect', { broker: [null, 'kis'] }, { account_id: '9' }),
    event('1', '2026-11-29T22:00:00Z', 'trading.halt', { halted: [false, true] }),
  ]
  await serve(page, { user: 'investor', signupOpen: false, accounts: [], audit } as any)
  await page.goto('/#/audit')
  const main = page.locator('main[data-screen="audit"]')
  const table = main.getByRole('table', { name: '감사 로그' })
  await expect(page.getByRole('note')).toHaveCount(0)
  await expect(table.locator('tbody tr')).toHaveCount(2)
  await expect(table.getByRole('columnheader', { name: '수행자' })).toBeVisible()
  await expect(table.getByText('investor', { exact: true }).first()).toBeVisible()
  await expect(table.getByRole('row').filter({ hasText: '계좌 자동매수 켜기' })).toContainText('2026.11.30 11:05')
  await main.getByRole('button', { name: '이전 기록 더 보기' }).click()
  await expect(table.locator('tbody tr')).toHaveCount(4)
  await expect(table.getByRole('row').filter({ hasText: '로그인' })).toContainText('실패')
  await main.getByRole('button', { name: '이전 기록 더 보기' }).click()
  await expect(table.locator('tbody tr')).toHaveCount(5)
  await expect(main.getByRole('button', { name: '이전 기록 더 보기' })).toHaveCount(0)
  await oneLine(table)
  expect(await main.locator('.data-table-wrap').evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1)
  if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + '/audit-' + test.info().project.name + '.png', fullPage: true })
  await shot(page, 'audit')
  // Header, instant search, and reset match 주문 이력 and 회차 실행 이력.
  await expect(main.getByRole('heading', { name: '기록 조회' })).toBeVisible()
  await expect(main.getByRole('button', { name: '조건 초기화' })).toBeVisible()
  const words = main.getByRole('searchbox', { name: '기록 검색' })
  await words.fill('한투 계좌')
  await expect(table.locator('tbody tr')).toHaveCount(1)
  await expect(table).toContainText('계좌 자동매수 켜기')
  await words.fill('없는검색어XYZ')
  await expect(main).toContainText('검색어에 맞는 기록이 없습니다.')
  await main.getByRole('button', { name: '검색어 지우기' }).last().click()
  await expect(table.locator('tbody tr')).toHaveCount(5)
  // The kind applies when the search button is pressed, and that button sits beside the select control.
  const search = main.getByRole('form', { name: '기록 조회' })
  const kind = main.getByLabel('기록 종류')
  await kind.selectOption({ label: '자동매매 스위치와 한도' })
  await expect(search.getByRole('status')).toHaveText('조회를 누르면 반영됩니다.')
  const field = (await kind.boundingBox())!
  const go = (await search.getByRole('button', { name: '조회' }).boundingBox())!
  expect(go.x - (field.x + field.width)).toBeGreaterThanOrEqual(8)
  expect(go.x - (field.x + field.width)).toBeLessThan(40)
  await search.getByRole('button', { name: '조회' }).click()
  await expect(page).toHaveURL(/#\/audit\?kind=trading$/)
  await expect(table.locator('tbody tr')).toHaveCount(2)
  await table.getByRole('link', { name: /계좌 자동매수 켜기/ }).click()
  const detail = page.locator('main[data-screen="auditDetails"]')
  const values = detail.getByRole('table', { name: '변경 전후 값' })
  await expect(values.getByRole('row').filter({ hasText: '주문 한 건의 최대 금액' })).toContainText(/300,000원.*500,000원/)
  await expect(values.getByRole('row').filter({ hasText: '하루 손실 한도' })).toContainText(/없음.*50,000원/)
  await expect(values.getByRole('row').filter({ hasText: '자동매수' }).first()).toContainText(/꺼짐.*켜짐/)
  await expect(detail).toContainText('한투 계좌')
  await expect(detail.locator('dt').filter({ hasText: '수행자' }).locator('..')).toContainText('investor')
  await shot(page, 'audit-detail')
  await detail.getByRole('link', { name: '감사 로그로' }).click()
  await expect(page).toHaveURL(/#\/audit\?kind=trading$/)
  await expect(main.getByLabel('기록 종류')).toHaveValue('trading')
  // A record of an account deleted since then still opens, and says so.
  await page.goto('/#/auditDetails?event=2')
  await expect(detail).toContainText('삭제한 계좌')
  await expect(detail.getByRole('table', { name: '변경 전후 값' })).toContainText('한국투자증권')
  await page.goto('/#/auditDetails?event=99')
  await expect(detail.getByRole('alert')).toHaveText('기록을 찾을 수 없습니다.')
})

test('strategies: a version shows its status and the backtest behind it, the detail compares it with the version before, and its backtest starts from it', async ({ page }) => {
  const base = { or_minutes: 30, volume_basis: 'day', ratio: 1.5, chase_pct: 1, entry_until: '11:00', atr_days: 14, stop_atr_mult: 1, stop_min: 1.5, stop_max: 6, trail_atr_mult: 0.75, trail_min: 1, trail_max: 6, exit_time: '15:20', risk_pct: 1 }
  const versions = [{ version_id: '1', version_no: 1, status: 'failed', note: '처음 값', params: base, created_at: '2026-11-20T00:00:00Z' },
    { version_id: '2', version_no: 2, status: 'passed', note: '예시 배수를 올림', params: { ...base, ratio: 2 }, created_at: '2026-11-25T00:00:00Z' }]
  const run = (id: string, version: string, purpose: string, verdict: string, pct: number) => ({ run_id: id, version_id: version, strategy_key: 'example_range', strategy_name: '예시 시초 돌파', version_no: Number(version), purpose, status: 'succeeded', progress_pct: 100, error: null,
    start_date: '2025-11-30', end_date: '2026-11-27', universe: { kind: 'watch_group', name: '반도체 대형', symbol_count: 1 }, supply_filter: false, account: { budget_krw: 1000000, max_order_krw: 300000, max_positions: 2 }, criteria: {},
    metrics: { trades: 41, return_pct: pct, profit_factor: 1.3, max_drawdown_pct: 4 }, verdict, verdict_detail: [], created_at: '2026-11-26T01:00:00Z', fixed: true, trades: [], daily: [], params: base })
  const assignments = [{ assignment_id: '1', account_id: '7', account_alias: '한투 계좌', version_id: '2', strategy_name: '예시 시초 돌파', version_no: 2, version_status: 'passed', watch_group_id: '1', watch_group_name: '반도체 대형', symbol_count: 1, budget_krw: '500000', max_positions: 2, enabled: true, plans_today: 0, plans_open: 0 }]
  const performance = { backtest: { run_id: '3', version_no: 2, purpose: 'formal', verdict: 'passed', trades: 41, return_pct: 5.2, profit_factor: 1.3, max_drawdown_pct: 4 }, real: { trades: 2, net_pnl_krw: 2000, return_pct: 1.0 } }
  const myfinRules = [{ rule_key: 'EXAMPLE_RULE', name: '예시 예전 룰', timeframe: 'DAILY', validation_status: 'PASSED', description: '예시로 적은 설명이에요.', screen: { entry: '눌렸다가 다시 오를 때', art: { price: '0,86 272,26', buy: [176, 56], sell: [250, 22] } }, definition: { exit: null, slots: [] },
    sample_size: 1000, profit_factor: '1.5', mdd_pct: '-10', avg_return_pct: '2', real_trades: 0, real_avg_return_pct: null }, { rule_key: 'X', name: '미달 룰', timeframe: 'DAILY', validation_status: 'FAILED', description: '', definition: {}, sample_size: 1, profit_factor: '0.5', mdd_pct: '-1', avg_return_pct: '-1', real_trades: 0, real_avg_return_pct: null }]
  const state: Record<string, any> = { user: 'investor', signupOpen: false, accounts: [], versions, performance, myfinRules, backtests: [run('1', '1', 'formal', 'failed', -2.4), run('2', '2', 'research', 'passed', 3.1), run('3', '2', 'formal', 'passed', 5.2)],
    trading: { halted: true, watcher_seen_at: null, plans: [], assignments, account: { account_id: '7', account_alias: '한투 계좌', broker: 'kis', connection_status: 'connected', orders_supported: true, auto_enabled: false, max_order_krw: null, daily_loss_limit_krw: null, stop: null } } }
  await serve(page, state)
  await page.goto('/#/strategies')
  const main = page.locator('main[data-screen="strategies"]')
  await expect(page.getByRole('note')).toHaveCount(0)
  // A rule is a card and the card is one link to its detail: the name, a badge of its style and one of its verification, a picture, and both returns.
  await expect(main.getByRole('heading', { level: 2, name: '전략 후보', exact: true })).toBeVisible()
  const card = main.getByRole('link', { name: '예시 시초 돌파', exact: true })
  await expect(card.locator('.strategy-badges')).toHaveText('단타통과')
  await expect(card).not.toContainText('v2')
  await expect(card.getByRole('button')).toHaveCount(0)
  await expect(card.getByRole('img')).toHaveAccessibleName(/시초 구간의 고가를 넘을 때 사고/)
  const returns = card.getByRole('group', { name: '예시 시초 돌파 수익률' })
  await expect(returns).toContainText('백테스트 수익률+5.20%')
  await expect(returns).toContainText('실현 수익률(전 버전)+1.00%')
  await expect(returns).toContainText('기간 전체, 정식 검증, 거래 41건, 손익비 1.30, 최대 낙폭 4%. 종료된 매매 계획 2건, 모든 버전 합계')
  // A rule without a backtest or a real trade says so instead of showing a zero.
  const other = main.getByRole('link', { name: '예시 고가 돌파', exact: true })
  await expect(other.locator('.strategy-badges')).toHaveText('단타미검증')
  await expect(other).toContainText('아직 백테스트를 돌리지 않았습니다. 종료된 매매 계획이 없습니다')
  // A rule that was validated before it was moved here is a card of the same shape. Its earlier pass is a record, not a verification.
  const old = main.getByRole('link', { name: '예시 예전 룰', exact: true })
  await expect(old.locator('.strategy-badges')).toHaveText('스윙미검증')
  await expect(main).not.toContainText('MyFin')
  await expect(old.getByRole('img')).toHaveAccessibleName(/눌렸다가 다시 오를 때 사고/)
  await expect(old).toContainText('백테스트 수익률없음')
  await expect(old).toContainText('예전 일봉 검증 통과, 거래당 평균 +2.00%, 거래 1,000건, 손익비 1.50. 실제 거래는 아직 없습니다')
  // Every card has a picture, and verified rules come before the others.
  const cards = main.locator('.strategy-card')
  await expect(cards).toHaveCount(4)
  await expect(cards.getByRole('img')).toHaveCount(4)
  await expect(cards.locator('.strategy-badges > :last-child')).toHaveText(['통과', '미검증', '미검증', '미검증'])
  // The slots of the cards in a row start at the same height, whatever the length of their text.
  if (!test.info().project.name.includes('mobile')) {
    const tops = (part: string) => cards.evaluateAll((found, selector) => found.map((c) => [Math.round(c.getBoundingClientRect().top), Math.round(c.querySelector(selector)!.getBoundingClientRect().top), Math.round(c.getBoundingClientRect().height)]), part)
    for (const part of ['.strategy-art', '.strategy-check']) {
      const rows = new Map<number, Set<string>>()
      for (const [card, top, height] of await tops(part)) rows.set(card, (rows.get(card) ?? new Set()).add(top + ':' + height))
      for (const [, same] of rows) expect([...same], part).toHaveLength(1)
    }
  }
  const filter = main.getByRole('search', { name: '전략 조회' })
  const choose = filter.getByLabel('구분')
  await expect(choose.locator('option')).toHaveText(['전체 4개', '대표 버전 통과 1개', '대표 버전 미검증과 미달 3개', '보관함 0개'])
  await choose.selectOption('passed')
  await expect(page).toHaveURL(/show=passed/)
  await expect(cards).toHaveCount(1)
  await page.reload()
  await expect(choose).toHaveValue('passed')
  await choose.selectOption('open')
  await expect(cards).toHaveCount(3)
  await expect(main.locator('.strategy-list-head').getByRole('status')).toHaveText('3개')
  await expect(main.getByRole('link', { name: '예시 시초 돌파', exact: true })).toHaveCount(0)
  await choose.selectOption('all')
  const searching = filter.getByRole('searchbox', { name: '전략 검색' })
  // Typing in the middle of the words keeps the caret there, and a quick Enter keeps the last letter.
  await searching.fill('abef')
  await expect(page).toHaveURL(/q=abef/)
  await searching.evaluate((el: HTMLInputElement) => el.setSelectionRange(2, 2))
  await page.keyboard.type('cd', { delay: 60 })
  await expect(searching).toHaveValue('abcdef')
  expect(await searching.evaluate((el: HTMLInputElement) => el.selectionStart)).toBe(4)
  await page.keyboard.press('x')
  await page.keyboard.press('Enter')
  await expect(page).toHaveURL(/q=abcdxef/)
  await searching.fill('고가')
  await expect(cards).toHaveCount(1)
  await expect(page).toHaveURL(/q=/)
  await page.reload()
  await expect(searching).toHaveValue('고가')
  await choose.selectOption('passed')
  await expect(main.getByText('조회 조건에 맞는 전략이 없습니다.')).toBeVisible()
  await main.locator('.empty-state').getByRole('button', { name: '검색어 지우기' }).click()
  await expect(searching).toBeFocused()
  // Clearing the words keeps the filter, and so does the way back from a detail.
  await expect(cards).toHaveCount(1)
  await expect(choose).toHaveValue('passed')
  await searching.fill('시초')
  await card.click()
  await page.locator('main[data-screen="strategy"] .back-button').click()
  await expect(searching).toHaveValue('시초')
  await expect(choose).toHaveValue('passed')
  await filter.getByRole('button', { name: '검색어 지우기' }).click()
  await choose.selectOption('all')
  await shot(page, 'strategies')
  // A rule that the server does not run yet opens a detail with its picture and the record of its earlier validation.
  await old.click()
  const ruleDetail = page.locator('main[data-screen="strategy"]')
  await expect(ruleDetail.getByRole('heading', { level: 2, name: '예시 예전 룰' })).toBeVisible()
  await expect(ruleDetail.getByRole('img')).toHaveAccessibleName(/눌렸다가 다시/)
  await expect(ruleDetail).toContainText('예전 일봉 검증통과')
  await expect(ruleDetail).toContainText('아직 서버의 전략으로 옮기지 않았습니다')
  await page.goBack()
  // The card opens the detail of its strategy.
  await card.click()
  const detail = page.locator('main[data-screen="strategy"]')
  await expect(detail.getByLabel('버전', { exact: true })).toHaveValue('2')
  // The detail opens with what the rule is: its picture, its conditions, the badges of the chosen version and its returns.
  const hero = detail.getByRole('region', { name: '예시 시초 돌파', exact: true })
  await expect(hero.getByRole('img')).toHaveAccessibleName(/시초 구간의 고가/)
  await expect(hero.locator('.strategy-badges')).toHaveText('단타통과')
  await expect(hero).toContainText('백테스트 수익률+5.20%')
  await expect(hero.getByRole('link', { name: '예시 시초 돌파 백테스트 결과' })).toHaveAttribute('href', '#/backtests?run=3')
  const values = detail.getByRole('table', { name: '버전의 값' })
  await expect(values.getByRole('row').filter({ hasText: '예시 배수' }).locator('strong')).toHaveText('2')
  await expect(values.getByRole('row').filter({ hasText: '추격 상한' }).locator('strong')).toHaveCount(0)
  await expect(detail.getByRole('table', { name: '버전의 백테스트 이력' }).locator('tbody tr')).toHaveCount(2)
  await expect(detail.getByRole('table', { name: '버전의 배정' }).getByRole('row').filter({ hasText: '한투 계좌' })).toContainText('500,000원')
  await oneLine(detail.getByRole('table', { name: '버전의 백테스트 이력' }))
  await shot(page, 'strategy')
  await detail.getByLabel('버전', { exact: true }).selectOption('1')
  await expect(page).toHaveURL(/version=1/)
  await expect(detail).toContainText('정식 검증을 통과해야 계좌에 배정할 수 있습니다.')
  await expect(detail.getByRole('table', { name: '버전의 값' }).locator('strong')).toHaveCount(0)
  await detail.getByRole('link', { name: '전략 목록으로' }).click()
  await expect(page).toHaveURL(/#\/strategies(\?|$)/)
  await expect(main.getByRole('link', { name: '예시 시초 돌파', exact: true })).toBeVisible()
  await page.goto('/#/strategy?strategy=1&version=1')
  await detail.getByRole('link', { name: '이 버전으로 백테스트' }).click()
  await expect(page).toHaveURL(/#\/backtests\?version=1$/)
  await expect(page.locator('main[data-screen="backtests"]').locator('select[name="version"]')).toHaveValue('1')
  await page.goto('/#/strategy?strategy=77')
  await expect(detail).toContainText('전략을 찾을 수 없습니다.')
})

test('strategies: the detail of the assigned version shows the budget in force, not the fixed amount, when the budget is a share of the account', async ({ page }) => {
  // v1 and v2 passed and only v2 is given to an account. Its budget is 30% of a 10,000,000 won valuation over a fixed 500,000 won.
  const base = { or_minutes: 30, volume_basis: 'day', ratio: 1.5, chase_pct: 1, entry_until: '11:00', exit_time: '15:20' }
  const versions = [{ version_id: '1', version_no: 1, status: 'passed', note: '', params: base }, { version_id: '2', version_no: 11, status: 'passed', note: '', params: { ...base, ratio: 2, hold_days: 5 } }]
  const assignment = { assignment_id: '1', account_id: '7', account_alias: '한투 계좌', version_id: '2', strategy_name: '예시 시초 돌파', version_no: 11, version_status: 'passed', watch_group_id: '1', watch_group_name: '반도체 대형', symbol_count: 1,
    budget_krw: '500000', budget_pct: '30', budget_applied_krw: '3000000', max_positions: 2, enabled: true, plans_today: 0, plans_open: 0 }
  const trading = { halted: false, watcher_seen_at: null, plans: [], assignments: [assignment], account: { account_id: '7', account_alias: '한투 계좌', broker: 'kis', connection_status: 'connected', orders_supported: true, auto_enabled: true, max_order_krw: null, daily_loss_limit_krw: null, stop: null } }
  const state: Record<string, any> = { user: 'investor', signupOpen: false, accounts: [], versions, backtests: [], trading }
  await serve(page, state)
  await page.goto('/#/strategies')
  await page.locator('main[data-screen="strategies"]').getByRole('link', { name: '예시 시초 돌파', exact: true }).click()
  const detail = page.locator('main[data-screen="strategy"]')
  await expect(detail.getByLabel('버전', { exact: true })).toHaveValue('2')
  // The chosen version is read whole in its field: a two-digit number, a swing style, its verdict and its switched-on assignment.
  const picker = detail.getByLabel('버전', { exact: true })
  await expect(picker.locator('option:checked')).toHaveText('v11 스윙 5일 통과, 배정 켜짐')
  expect(await picker.evaluate((el: HTMLSelectElement) => {
    const probe = document.createElement('span')
    const style = getComputedStyle(el)
    // The shorthand reads empty in Chromium for a select, so the font is copied part by part.
    Object.assign(probe.style, { fontFamily: style.fontFamily, fontSize: style.fontSize, fontWeight: style.fontWeight, letterSpacing: style.letterSpacing })
    probe.style.whiteSpace = 'pre'
    probe.textContent = el.selectedOptions[0].textContent
    document.body.append(probe)
    const text = probe.getBoundingClientRect().width
    probe.remove()
    return el.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight) - text
  })).toBeGreaterThanOrEqual(0)
  const assigned = detail.getByRole('table', { name: '버전의 배정' })
  const row = assigned.getByRole('row').filter({ hasText: '한투 계좌' })
  await expect(row).toContainText('3,000,000원 (평가액의 30%)')
  await expect(row).not.toContainText('500,000원')
  await oneLine(assigned)
  // An answer without the amount in force does not fall back to the fixed amount, which would understate a share.
  trading.assignments = [{ ...assignment, budget_applied_krw: undefined }]
  await page.reload()
  await expect(row).toContainText('미확인 (평가액의 30%)')
  await expect(row).not.toContainText('500,000원')
  // A fixed budget without a share is the fixed amount.
  trading.assignments = [{ ...assignment, budget_pct: null, budget_applied_krw: '500000' }]
  await page.reload()
  await expect(row).toContainText('500,000원')
  await expect(row).not.toContainText('평가액')
})

test('a viewer: the header says read only, the portfolio does not ask the broker again, and a change is refused with its reason', async ({ page }) => {
  const old = '2026-11-29T00:00:00Z'
  const account = { account_id: '1', account_alias: '키움 주계좌', broker: 'kiwoom', environment: 'real', account_number_masked: '••••5678', masked_key: '••••-key', connection_status: 'connected', verified_at: old, sync_status: 'succeeded', sync_error: null,
    last_successful_sync_at: old, as_of: old, cash_krw: '2400000', equity_krw: '4428000', buying_power_krw: '2350000', positions: [{ symbol: '005930', name: '삼성전자', position_qty: 24, sellable_qty: 24, avg_price_krw: '81500', price_krw: '84500', value_krw: '2028000', valuation_pnl_krw: '72000' }] }
  const state: Record<string, any> = { user: 'claude', viewer: true, signupOpen: false, accounts: [account] }
  await serve(page, state)
  const writes: string[] = []
  page.on('request', (request) => request.method() !== 'GET' && writes.push(request.method() + ' ' + new URL(request.url()).pathname))
  await page.goto('/#/portfolio')
  await expect(page.locator('.viewer-mark')).toHaveText('조회 전용')
  await expect(page.locator('main.portfolio')).toContainText('삼성전자')
  // The balance is a day old. An owner's screen would read it again from the broker. A viewer's does not.
  expect(writes).toEqual([])
  await page.goto('/#/assign')
  const main = page.locator('main[data-screen="assign"]')
  await main.getByRole('button', { name: '전체 정지 풀기' }).click()
  await page.getByRole('dialog', { name: '전체 정지 풀기' }).getByRole('button', { name: '전체 정지 풀기' }).click()
  await expect(main.getByRole('region', { name: '자동 주문 상태' })).toContainText('조회 전용 계정은 값을 바꾸거나 증권사에 요청을 보낼 수 없습니다.')
  await expect(main.getByRole('region', { name: '자동 주문 상태' })).toContainText('정지 중')
})

test('a session that runs out says so on the login and returns to the screen, and a stock that is not held shows the close of its newest bar', async ({ page }) => {
  const groups = [{ group_id: '1', name: '반도체 대형', items: [{ symbol: '005930', name: '삼성전자', memo: null, registered_price_krw: 80000, held: true, price_krw: 84500, price_at: null },
    { symbol: '000660', name: 'SK하이닉스', memo: null, registered_price_krw: 1200000, held: false, price_krw: 1238000, price_at: '2026-11-30T06:30:00Z' }] }]
  const state: Record<string, any> = { user: 'investor', signupOpen: false, accounts: [], groups }
  await serve(page, state)
  await page.goto('/#/watch')
  const main = page.locator('main[data-screen="watch"]')
  const row = main.getByRole('row').filter({ hasText: 'SK하이닉스' })
  await expect(row).toContainText('1,238,000원')
  await expect(row).toContainText('+3.17%')
  // What a number means opens from the question mark, inside the screen, and closes with Escape.
  const note = main.getByRole('note', { name: '가격과 추이 설명' })
  await expect(note).toBeHidden()
  const mark = (await main.getByRole('button', { name: '가격과 추이 설명' }).boundingBox())!
  expect([mark.width, mark.height]).toEqual([24, 24])
  await main.getByRole('button', { name: '가격과 추이 설명' }).click()
  const box = (await note.boundingBox())!
  expect(box.x).toBeGreaterThanOrEqual(8)
  expect(box.x + box.width).toBeLessThanOrEqual(page.viewportSize()!.width - 8)
  await expect(note).toContainText('보유하지 않은 종목의 현재가는 마지막으로 수집한 1분봉의 종가입니다. 가장 최근 분봉은 2026.11.30 15:30입니다.')
  await page.keyboard.press('Escape')
  await expect(note).toBeHidden()
  // A plain logout gives no such notice.
  await page.getByRole('link', { name: '로그아웃' }).click()
  await expect(page).toHaveURL(/#\/login$/)
  await expect(page.getByText('로그인이 만료됐습니다.')).toHaveCount(0)
  await page.getByLabel('아이디').fill('investor')
  await page.getByLabel('비밀번호').fill('long-enough-password')
  await page.getByLabel('비밀번호').press('Enter')
  await expect(page).toHaveURL(/#\/dashboard$/)
  // The server forgets the session. The next screen that asks for data lands on the login, which says why.
  await page.goto('/#/watch')
  await expect(row).toBeVisible()
  state.user = null
  await page.goto('/#/audit')
  await expect(page).toHaveURL(/#\/login$/)
  await expect(page.getByRole('status').filter({ hasText: '로그인이 만료됐습니다. 다시 로그인하면 보던 화면으로 돌아갑니다.' })).toBeVisible()
  await page.getByLabel('아이디').fill('investor')
  await page.getByLabel('비밀번호').fill('long-enough-password')
  await page.getByLabel('비밀번호').press('Enter')
  await expect(page).toHaveURL(/#\/audit$/)
  await expect(page.getByText('로그인이 만료됐습니다.')).toHaveCount(0)
})


test('factors: a factor of my own is registered with a formula and a period, a taken name is refused at the name, and it can be removed', async ({ page }) => {
  const base = { group: '모멘텀', source: 'TA-Lib ROC', formula: '종가를 20일 전 종가로 나눈 값에서 1을 뺀다', unit: '%', kind: 'value', period: '일봉', available: '그날 장 마감 뒤. 다음 거래일의 시가부터 쓴다.', strategies: [], stat: null }
  const state = { user: 'investor', signupOpen: false, accounts: [], factors: [{ key: 'mom.roc20', name: '20일 수익률', ...base }],
    templates: [{ formula: 'roc', name: 'N일 수익률', group: '모멘텀', unit: '%', description: '종가를 N일 전 종가로 나눈 값에서 1을 뺀다' }] }
  await serve(page, state)
  await page.goto('/#/factors')
  const main = page.locator('main[data-screen="factors"]')
  await main.getByRole('button', { name: '팩터 등록' }).click()
  const form = page.getByRole('dialog', { name: '팩터 등록' })
  await form.getByLabel('이름').fill('20일 수익률')
  await form.getByLabel('기간 N (거래일)').fill('300')
  await form.getByRole('button', { name: '등록' }).click()
  await expect(form.getByRole('alert')).toHaveText('기간은 2부터 120 사이의 정수로 입력하세요.')
  await form.getByLabel('기간 N (거래일)').fill('7')
  await expect(form).toContainText('종가를 7일 전 종가로 나눈 값에서 1을 뺀다')
  await form.getByRole('button', { name: '등록' }).click()
  await expect(form.getByRole('alert')).toHaveText('같은 이름의 팩터가 있습니다. 다른 이름을 입력하세요.')
  await expect(form.getByLabel('이름')).toHaveAttribute('aria-invalid', 'true')
  await form.getByLabel('이름').fill('7일 수익률')
  const sent = page.waitForRequest((r) => r.url().endsWith('/api/factors') && r.method() === 'POST')
  await form.getByRole('button', { name: '등록' }).click()
  expect((await sent).postDataJSON()).toEqual({ name: '7일 수익률', formula: 'roc', period: 7 })
  await expect(main.getByRole('status')).toContainText('7일 수익률 팩터를 등록했습니다.')
  const table = main.getByRole('table', { name: '팩터 목록' })
  const row = table.getByRole('row').filter({ hasText: '7일 수익률' })
  await expect(row).toContainText('값 (내 팩터)')
  await oneLine(table)
  await row.getByRole('link', { name: '7일 수익률 팩터 상세' }).click()
  const detail = page.locator('main[data-screen="factor"]')
  await detail.getByRole('button', { name: '팩터 삭제' }).click()
  await page.getByRole('dialog', { name: '팩터 삭제' }).getByRole('button', { name: '삭제' }).click()
  await expect(page).toHaveURL(/#\/factors$/)
  await expect(main.getByRole('table', { name: '팩터 목록' }).getByRole('row').filter({ hasText: '7일 수익률' })).toHaveCount(0)
})

test('factors: the list ranks what was measured, a factor shows its groups and months, and a factor that was not measured says so', async ({ page }) => {
  const stat = { computed_at: '2026-12-01T01:00:00Z', start_date: '2025-09-01', end_date: '2026-11-30', symbol_count: 770, day_count: 223, horizon_days: 5, ic: 0.0606, ic_ir: 0.245,
    fifths: [-0.165, -0.087, -0.017, -0.095, 0.391], monthly: [{ month: '2026-09', ic: 0.08 }, { month: '2026-10', ic: -0.02 }, { month: '2026-11', ic: 0.05 }], turnover_pct: 12.5, spread_pct: 0.556, condition: null }
  const held = { ...stat, ic: null, ic_ir: null, fifths: null, turnover_pct: null, spread_pct: null, monthly: [{ month: '2026-10', ic: 0.3 }, { month: '2026-11', ic: 0.1 }], condition: { met: 90773, share_pct: 41.78, on_pct: 0.259, off_pct: 0.036, gap_pct: 0.223, steady: 0.081 } }
  const base = { group: '가격', source: 'TA-Lib MAX', formula: '종가를 최근 120일의 최고가로 나눈다. 1에 가까우면 고가 근처다', unit: '배', kind: 'value', period: '일봉', available: '그날 장 마감 뒤. 다음 거래일의 시가부터 쓴다.' }
  const factors = [{ key: 'cond.trend_up', name: '상승 추세', ...base, kind: 'condition', group: '추세', strategies: [{ strategy_id: '3', key: 'example_high', name: '예시 추세' }], stat: held },
    { key: 'high.near120', name: '120일 고가와의 거리', ...base, strategies: [{ strategy_id: '3', key: 'example_high', name: '예시 추세' }], stat },
    { key: 'ta.rsi2', name: '상대강도지수 2일', ...base, group: '모멘텀', strategies: [], stat: null }]
  await serve(page, { user: 'investor', signupOpen: false, accounts: [], factors })
  await page.goto('/#/factors')
  const main = page.locator('main[data-screen="factors"]')
  await expect(page.getByRole('note')).toHaveCount(0)
  const table = main.getByRole('table', { name: '팩터 목록' })
  const row = table.getByRole('row').filter({ hasText: '120일 고가와의 거리' })
  await expect(row).toContainText('+0.061')
  await expect(row).toContainText('+0.56%p')
  // A factor that was not measured shows no number, not a zero.
  await expect(table.getByRole('row').filter({ hasText: '상대강도지수 2일' })).toContainText('없음')
  await expect(main).toContainText('연구용 770종목에서 쟀습니다')
  await oneLine(table)
  await shot(page, 'factors')
  await row.getByRole('link', { name: '120일 고가와의 거리 팩터 상세' }).click()
  const detail = page.locator('main[data-screen="factor"]')
  await expect(detail.getByRole('heading', { level: 1, name: '120일 고가와의 거리' })).toBeVisible()
  await expect(detail.getByRole('img', { name: /다섯 묶음의 이후 수익률: -0.17%, -0.09%, -0.02%, -0.10%, \+0.39%/ })).toBeVisible()
  await expect(detail.getByRole('img', { name: /월별 정보계수: 2026-09 \+0.080, 2026-10 -0.020, 2026-11 \+0.050/ })).toBeVisible()
  await expect(detail).toContainText('정식 검증에 쓰는 종목은 읽지 않았습니다')
  await expect(detail.getByRole('link', { name: '예시 추세' })).toHaveAttribute('href', /#\/strategy\?.*strategy=3/)
  await shot(page, 'factor')
  // A condition of a strategy shows the days it held against the days it did not.
  await page.goto('/#/factors')
  const rule = table.getByRole('row').filter({ hasText: '상승 추세' })
  await expect(rule).toContainText('조건')
  await expect(rule).toContainText('+0.22%p')
  await page.goto('/#/factor?factor=cond.trend_up')
  await expect(detail.getByRole('img', { name: '조건이 맞은 날 +0.26%, 맞지 않은 날 +0.04%' })).toBeVisible()
  await expect(detail).toContainText('맞은 횟수는 90,773번입니다')
  await expect(detail.getByRole('heading', { name: '묶음별 이후 수익률' })).toHaveCount(0)
  await page.goto('/#/factor?factor=ta.rsi2')
  await expect(detail).toContainText('아직 재지 않은 팩터입니다')
})

test('deposits and withdrawals: a broker without a list takes rows by hand, refuses a wrong amount, and a listed broker shows its rows without a form', async ({ page }) => {
  const state: Record<string, any> = { user: 'investor', signupOpen: false, accounts: [] }
  await serve(page, state)
  state.accounts.push({ account_id: '1', account_alias: '한투 계좌', broker: 'kis', environment: 'real', account_number_masked: '••••4321', masked_key: '••••-key', connection_status: 'connected', verified_at: '2026-11-30T00:00:00Z',
    sync_status: 'succeeded', sync_error: null, last_successful_sync_at: new Date().toISOString(), as_of: new Date().toISOString(), cash_krw: '1', equity_krw: '1', buying_power_krw: '1', positions: [] })
  await page.goto('/#/settings')
  const main = page.locator('main[data-screen="settings"]')
  await main.getByRole('button', { name: '입출금 기록 한투 계좌' }).click()
  const dialog = page.getByRole('dialog', { name: '한투 계좌 입출금 기록' })
  await expect(dialog).toContainText('이 증권사는 입출금 내역을 제공하지 않습니다')
  await dialog.getByLabel('금액 (원)').fill('0')
  await dialog.getByRole('button', { name: '기록 추가' }).click()
  await expect(dialog.getByRole('alert')).toHaveText('금액을 0보다 큰 숫자로 적으세요.')
  await dialog.getByLabel('금액 (원)').fill('2,000,000')
  await dialog.getByLabel('메모').fill('월급')
  await dialog.getByRole('button', { name: '기록 추가' }).click()
  const table = dialog.getByRole('table', { name: '입출금 기록' })
  await expect(table.locator('tbody tr')).toHaveCount(1)
  await expect(table).toContainText('2,000,000원')
  await oneLine(table)
  // The button that adds sits at the right end of the form.
  const form = (await dialog.locator('.cash-flow-form').boundingBox())!
  const add = (await dialog.getByRole('button', { name: '기록 추가' }).boundingBox())!
  expect(Math.abs(add.x + add.width - (form.x + form.width))).toBeLessThanOrEqual(1)
  await table.getByRole('button', { name: /기록 삭제/ }).click()
  await expect(dialog).toContainText('아직 적은 기록이 없습니다')
  await dialog.getByRole('button', { name: '닫기' }).click()
  // A broker that lists its transfers: the rows are shown and there is nothing to type.
  state.flowsCollected = true
  state.flows = [{ flow_id: '1', flow_date: '2026-11-27', direction: 'out', category: 'transfer', amount_krw: '300000', remark: '이체출금', source: 'kiwoom' }, { flow_id: '2', flow_date: '2026-11-20', direction: 'in', category: 'income', amount_krw: '12000', remark: '배당금입금', source: 'kiwoom' }]
  await page.reload()
  await main.getByRole('button', { name: '입출금 기록 한투 계좌' }).click()
  await expect(dialog).toContainText('매일 저녁에 읽어 옵니다')
  await expect(dialog.getByRole('button', { name: '기록 추가' })).toHaveCount(0)
  await expect(dialog.getByRole('table', { name: '입출금 기록' }).getByRole('row').filter({ hasText: '배당금입금' })).toContainText('수익')
  await shot(page, 'cash-flows')
})

test('the weekly goal is saved in settings and the dashboard holds the week against it', async ({ page }) => {
  const state: { [key: string]: unknown } = { user: 'investor', signupOpen: false, accounts: [{}] }
  await serve(page, state)
  await page.goto('/#/dashboard')
  const weekCard = page.locator('.card.kpi').filter({ has: page.getByRole('heading', { name: '이번 주 수익률' }) })
  await weekCard.getByRole('link', { name: '주간 목표 정하기' }).click()
  await expect(page).toHaveURL(/#\/goal$/)
  const main = page.locator('main[data-screen="goal"]')
  await expect(page.getByRole('note')).toHaveCount(0)
  await expect(main.locator('.badge')).toHaveText('목표 없음')
  const field = main.getByLabel('목표 수익률 (%)')
  await field.fill('많이')
  await main.getByRole('button', { name: '목표 저장' }).click()
  await expect(main.getByRole('alert')).toContainText('0.01 이상 100 이하인 숫자')
  await expect(field).toBeFocused()
  await field.fill('3')
  // The help turns the percentage into money of last week's total.
  await expect(main.locator('#goal-help')).toContainText('4,400,000원 기준으로 132,000원입니다.')
  await main.getByRole('button', { name: '목표 저장' }).click()
  await expect(main.getByRole('status')).toHaveText('주간 목표 3.00%를 저장했습니다.')
  await expect(main.locator('.badge')).toHaveText('적용 중 3.00%')
  if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + '/goal-' + test.info().project.name + '.png', fullPage: true })
  await main.getByRole('link', { name: '대시보드의 이번 주 수익률' }).click()
  await expect(weekCard.getByRole('link')).toHaveText('목표 3.00%, 2.36%p 남음')
  await expect(weekCard.getByRole('img')).toHaveAccessibleName(/목표 3\.00%$/)
  if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + '/goal-dashboard-' + test.info().project.name + '.png' })
  // An empty field takes the goal away.
  await page.goto('/#/goal')
  await expect(main.locator('.badge')).toHaveText('적용 중 3.00%')
  await expect(field).toHaveValue('3')
  await field.fill('')
  await main.getByRole('button', { name: '목표 저장' }).click()
  await expect(main.getByRole('status')).toHaveText('주간 목표를 없앴습니다.')
})

test('the pass criteria are saved, refuse a wrong number at its field, and go back to the defaults', async ({ page }) => {
  const state: { [key: string]: unknown } = { user: 'investor', signupOpen: false, accounts: [], versions: [] }
  await serve(page, state)
  await page.goto('/#/bar')
  const main = page.locator('main[data-screen="bar"]')
  await expect(page.getByRole('note')).toHaveCount(0)
  await expect(main.locator('h2 .badge')).toHaveText('기본값')
  await expect(main.getByLabel('최소 손익비')).toHaveValue('1.1')
  await expect(main.getByRole('button', { name: '기본값으로 되돌리기' })).toBeDisabled()
  await main.getByLabel('최대 낙폭 한도 (%)').fill('0')
  await main.getByRole('button', { name: '기준 저장' }).click()
  await expect(main.getByRole('alert')).toHaveText('최대 낙폭 한도는 0보다 크고 100 이하로 입력하세요.')
  await expect(main.getByLabel('최대 낙폭 한도 (%)')).toBeFocused()
  await main.getByLabel('최대 낙폭 한도 (%)').fill('8')
  await main.getByLabel('최소 손익비').fill('1.3')
  const sent = page.waitForRequest((r) => r.url().endsWith('/api/settings/criteria') && r.method() === 'PUT')
  await main.getByRole('button', { name: '기준 저장' }).click()
  expect((await sent).postDataJSON()).toEqual({ min_trades: 30, min_return_pct: 0, min_profit_factor: 1.3, max_drawdown_pct: 8 })
  await expect(main.getByRole('status')).toHaveText('검증 기준을 저장했습니다. 다음에 시작하는 백테스트부터 적용합니다.')
  await expect(main.locator('h2 .badge')).toHaveText('저장한 기준')
  if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + '/criteria-' + test.info().project.name + '.png', fullPage: true })
  await main.getByRole('button', { name: '기본값으로 되돌리기' }).click()
  await expect(main.getByLabel('최소 손익비')).toHaveValue('1.1')
  await expect(main.locator('h2 .badge')).toHaveText('기본값')
})

test('outside services: one table holds every key, a refused key says what the service answered, and the AI is chosen from the models of a stored key', async ({ page }) => {
  const state: { [key: string]: unknown } = { user: 'investor', signupOpen: false, accounts: [] }
  await serve(page, state)
  await page.goto('/#/settings')
  await page.getByRole('link', { name: '외부 서비스 연동' }).click()
  const main = page.locator('main[data-screen="services"]')
  await expect(page.getByRole('note')).toHaveCount(0)
  // The AI model screen of the example is part of this one now.
  await expect(page.getByRole('link', { name: 'AI 모델' })).toHaveCount(0)
  const table = main.getByRole('table', { name: '외부 서비스' })
  await expect(table.locator('tbody tr')).toHaveCount(8)
  await oneLine(table)
  const dart = table.getByRole('row').filter({ hasText: 'DART 전자공시' })
  await expect(dart).toContainText('키 없음')
  await expect(dart.getByRole('button', { name: 'DART 전자공시 연결 확인' })).toBeDisabled()
  await dart.getByRole('button', { name: 'DART 전자공시 키 입력' }).click()
  const form = page.getByRole('dialog', { name: 'DART 전자공시 키 입력' })
  await form.getByRole('button', { name: '확인하고 저장' }).click()
  await expect(form.getByRole('alert')).toHaveText('키를 입력하세요.')
  await form.getByLabel('인증키').fill('b'.repeat(40))
  await form.getByRole('button', { name: '확인하고 저장' }).click()
  await expect(form.getByRole('alert')).toHaveText('서비스가 이 키를 받아 주지 않았습니다. 키를 다시 확인하세요. (DART 010 등록되지 않은 인증키입니다.)')
  await expect(form.getByLabel('인증키')).toBeFocused()
  await form.getByLabel('인증키').fill('a'.repeat(40))
  await form.getByRole('button', { name: '확인하고 저장' }).click()
  await expect(form).toBeHidden()
  await expect(main.getByRole('status').filter({ hasText: 'DART' })).toHaveText('DART 전자공시 키를 확인하고 저장했습니다.')
  await expect(dart).toContainText('연결됨')
  if (test.info().project.name === 'live-desktop') await expect(dart).toContainText('••••aaaa')
  // No AI can be chosen until an AI service has a key.
  const ai = main.getByRole('region', { name: /사용할 AI/ })
  await expect(ai).toContainText('키를 저장한 AI 서비스가 없습니다.')
  await table.getByRole('button', { name: 'Anthropic Claude 키 입력' }).click()
  const aiForm = page.getByRole('dialog', { name: 'Anthropic Claude 키 입력' })
  await aiForm.getByLabel('API 키').fill('a'.repeat(40))
  await aiForm.getByRole('button', { name: '확인하고 저장' }).click()
  await ai.getByLabel('AI 서비스').selectOption('anthropic')
  await expect(ai.getByLabel('모델').locator('option')).toHaveText(['모델을 고르세요', 'Claude Opus 5.5 (claude-opus-5-5)', 'Claude Haiku 5.5 (claude-haiku-5-5)'])
  await ai.getByLabel('모델').selectOption('claude-opus-5-5')
  await ai.getByRole('button', { name: 'AI 저장' }).click()
  await expect(ai.locator('h2 .badge')).toHaveText('Anthropic Claude, claude-opus-5-5')
  if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + '/services-' + test.info().project.name + '.png', fullPage: true })
  // Deleting the key of the chosen service says that the choice goes with it.
  await table.getByRole('button', { name: 'Anthropic Claude 키 삭제' }).click()
  const ask = page.getByRole('dialog', { name: '키 삭제' })
  await expect(ask).toContainText('그 선택도 없어집니다.')
  await ask.getByRole('button', { name: '삭제' }).click()
  await expect(ai.locator('h2 .badge')).toHaveText('고르지 않음')
  // The old address of the AI model screen leads here.
  await page.goto('/#/model')
  await expect(page).toHaveURL(/#\/services$/)
})

test('rounds: the log lists plans, one opens its decision record, and its replay is laid beside the record', async ({ page }) => {
  const state: { [key: string]: unknown } = { user: 'investor', signupOpen: false, accounts: [] }
  await serve(page, state)
  await page.goto('/#/log')
  const main = page.locator('main[data-screen="log"]')
  await expect(page.getByRole('note')).toHaveCount(0)
  const table = main.getByRole('table', { name: '회차 실행 이력' })
  await expect(main.getByRole('status').filter({ hasText: '건' })).toHaveText('회차 2건 매매한 회차 1건')
  await expect(table.getByRole('row').filter({ hasText: '삼성전자' })).toContainText('추적 청산')
  await expect(table.getByRole('row').filter({ hasText: '삼성전자' })).toContainText('+630원')
  await expect(table.getByRole('row').filter({ hasText: 'SK하이닉스' })).toContainText('진입 없이 마감')
  await oneLine(table)
  if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + '/plan-log-' + test.info().project.name + '.png', fullPage: true })
  // The period is a fetch condition: it applies on 조회 and stays in the address.
  await main.getByLabel('시작일').fill('2026-11-30')
  await expect(main.getByText('조회를 누르면 반영됩니다.')).toBeVisible()
  await main.getByRole('button', { name: '조회' }).click()
  await expect(page).toHaveURL(/#\/log\?start=2026-11-30&end=2026-11-30$/)
  await expect(main).toContainText('이 기간에 만든 회차가 없습니다.')
  await page.goto('/#/log')
  await table.getByRole('link', { name: /삼성전자/ }).click()
  await expect(page).toHaveURL(/#\/decision\?run=31/)
  const decision = page.locator('main[data-screen="decision"]')
  await expect(decision.getByRole('heading', { name: /삼성전자, 11.30 회차/ })).toBeVisible()
  await expect(decision).not.toContainText('예시 데이터')
  await expect(decision.getByRole('region', { name: '판단 근거' })).toContainText('넘어야 한 선10,200원')
  await expect(decision.getByRole('table', { name: '회차에 일어난 일' })).toContainText('09:21 신호, 9주')
  if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + '/plan-decision-' + test.info().project.name + '.png', fullPage: true })
  await decision.getByRole('link', { name: '전략 연구에서 회차 재생' }).click()
  const replay = page.locator('main[data-screen="replay"]')
  await expect(replay.getByRole('region', { name: /재생 자료/ })).toContainText('재생 가능')
  await replay.getByRole('link', { name: '재생하고 실전과 비교' }).click()
  const compare = page.locator('main[data-screen="compare"]')
  await expect(compare.locator('h2 .badge')).toHaveText('모든 항목 일치')
  const rows = compare.getByRole('table', { name: '실전과 재생 비교' })
  await expect(rows.getByRole('row').filter({ hasText: '청산 사유' })).toContainText('추적 청산')
  await expect(rows.getByRole('row').filter({ hasText: '손익' })).toContainText('견주지 않음')
  // A replay that differs names the first line that does.
  state.replayDiffers = true
  await page.reload()
  await expect(compare.locator('h2 .badge')).toHaveText('첫 불일치: 수량')
  await expect(rows.getByRole('row').filter({ hasText: '수량' })).toContainText('첫 불일치')
  if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + '/plan-compare-' + test.info().project.name + '.png', fullPage: true })
  // The body leads back: comparison, decision record, log.
  await compare.getByRole('link', { name: '회차 판단 기록' }).click()
  await expect(page).toHaveURL(/#\/decision\?run=31/)
  // An address of a round that does not exist says so and leads to the log.
  await page.goto('/#/decision?run=999')
  await expect(page.locator('main[data-screen="decision"]').getByRole('alert')).toContainText('회차를 찾을 수 없습니다.')
})

test('a strategy is put together from factors: a value factor needs its bound, a taken name is refused at the name, and the new strategy opens', async ({ page }) => {
  const state: { [key: string]: unknown } = { user: 'investor', signupOpen: false, accounts: [], versions: [{ version_id: '1', version_no: 1, status: 'untested', note: '', params: {} }] }
  await serve(page, state)
  await page.goto('/#/strategies')
  await page.getByRole('link', { name: '전략 만들기' }).click()
  const sheet = page.getByRole('dialog', { name: '전략 만들기' })
  await expect(page.getByRole('note')).toHaveCount(0)
  // The first rule is a condition factor: it stands alone.
  await expect(sheet.getByLabel('조건 1 팩터')).toHaveValue('cond.trend_up')
  await expect(sheet.locator('.cond-row').first()).toContainText('성립하는 날')
  await sheet.getByRole('button', { name: '조건 추가' }).click()
  await expect(sheet.getByLabel('조건 2 팩터')).toHaveValue('high.near120')
  await sheet.getByLabel('전략 이름').fill('예시 고가 돌파')
  await sheet.getByRole('button', { name: '전략 만들기' }).click()
  await expect(sheet.getByRole('alert')).toHaveText('120일 고가 근접도의 기준값을 숫자로 입력하세요.')
  await expect(sheet.getByLabel('조건 2 기준값')).toBeFocused()
  await sheet.getByLabel('조건 2 기준값').fill('0.95')
  await expect(sheet.getByRole('status')).toHaveText('전날까지 상승 추세, 그리고 120일 고가 근접도 0.95 이상인 종목이 20일 최고가를 넘으면 매수')
  if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + '/builder-' + test.info().project.name + '.png' })
  await sheet.getByRole('button', { name: '전략 만들기' }).click()
  await expect(sheet.getByRole('alert')).toHaveText('같은 이름의 전략이 이미 있습니다.')
  await expect(sheet.getByLabel('전략 이름')).toBeFocused()
  await sheet.getByLabel('전략 이름').fill('신고가 근처 상승 추세')
  await sheet.getByLabel('보유 거래일 (0은 단타)').fill('5')
  await sheet.getByRole('button', { name: '전략 만들기' }).click()
  await expect(page).toHaveURL(/#\/strategy\?.*strategy=1/)
  expect(state.built).toEqual({ name: '신고가 근처 상승 추세', rules: [{ factor: 'cond.trend_up' }, { factor: 'high.near120', op: '>=', value: 0.95 }], high_days: 20, hold_days: 5 })
})

test('rule combinations: every pairing is tried over two periods, the first reason is shown, and only a pairing that held up is registered', async ({ page }) => {
  const period = (return_pct: number, trades = 14) => ({ trades, net_pnl_krw: return_pct * 10000, return_pct, max_drawdown_pct: 1.4, profit_factor: 1.6, win_rate_pct: 55 })
  const trialDone = { trial_id: '9', status: 'succeeded', progress_pct: 100, error: null, high_days: 20, select_start: '2026-01-05', select_end: '2026-06-30', check_start: '2026-07-01', check_end: '2026-10-30',
    universe: { kind: 'watch_all', name: '관심종목 전체', symbol_count: 42 }, combination_count: 2, passed_count: 1, limits: { max_drawdown_pct: 3, min_trades: 10 }, created_at: '2026-12-02T01:00:00Z', finished_at: '2026-12-02T01:03:00Z',
    combinations: [{ index: 0, rules: 'cond.trend_up', description: '전날까지 상승 추세을(를) 모두 만족한 종목이 20일 최고가를 넘으면 산다.', hold_days: 0, select: period(4.2), check: period(1.1), reason: null, strategy_id: null },
      { index: 1, rules: 'cond.trend_up', description: '전날까지 상승 추세을(를) 모두 만족한 종목이 20일 최고가를 넘으면 산다.', hold_days: 5, select: period(6.5), check: period(-2.3), reason: 'check_loss', strategy_id: null }] }
  const state = { user: 'investor', signupOpen: false, accounts: [], groups: [], trialDone }
  await serve(page, state)
  await page.goto('/#/strategies')
  await page.locator('main[data-screen="strategies"]').getByRole('link', { name: '규칙 조합 시험' }).click()
  const main = page.locator('main[data-screen="combos"]')
  await expect(main.getByRole('heading', { level: 1, name: '규칙 조합 시험' })).toBeVisible()
  await expect(page.getByRole('note')).toHaveCount(0)
  await main.getByLabel('5거래일 보유').check()
  await expect(main.getByRole('status').first()).toContainText('조합 2개를 두 기간에서 돌립니다')
  // The checking period has to come after the chosen one.
  await main.getByLabel('고른 기간 시작일').fill('2026-01-05')
  await main.getByLabel('고른 기간 종료일').fill('2026-06-30')
  await main.getByLabel('확인 기간 시작일').fill('2026-06-30')
  await main.getByLabel('확인 기간 종료일').fill('2026-10-30')
  await main.getByRole('button', { name: '시험 실행' }).click()
  await expect(main.getByRole('alert')).toHaveText('확인 기간은 고른 기간이 끝난 다음 날부터여야 합니다.')
  await main.getByLabel('확인 기간 시작일').fill('2026-07-01')
  await main.getByRole('button', { name: '시험 실행' }).click()
  const result = main.getByRole('region', { name: '가장 최근 시험' })
  await expect(result.getByText('통과 1개')).toBeVisible()
  expect((state as { trialAsked?: unknown }).trialAsked).toEqual({ entries: [[{ factor: 'cond.trend_up' }]], exits: [{ hold_days: 0 }, { hold_days: 5 }], select_start: '2026-01-05', select_end: '2026-06-30',
    check_start: '2026-07-01', check_end: '2026-10-30', universe: { kind: 'watch_all' } })
  const rows = result.getByRole('table').locator('tbody tr')
  await expect(rows.nth(1)).toContainText('확인 기간 손실')
  await expect(rows.nth(1).getByRole('button', { name: '전략으로 등록' })).toHaveCount(0)
  await oneLine(result.getByRole('table'))
  await rows.first().getByRole('button', { name: '전략으로 등록' }).click()
  const naming = page.getByRole('dialog', { name: '전략으로 등록' })
  await naming.getByLabel('전략 이름').fill('예시 고가 돌파')
  await naming.getByRole('button', { name: '등록' }).click()
  await expect(naming.getByRole('alert')).toHaveText('같은 이름의 전략이 있습니다. 다른 이름을 입력하세요.')
  await naming.getByLabel('전략 이름').fill('시험을 통과한 조합')
  await naming.getByRole('button', { name: '등록' }).click()
  await expect(page).toHaveURL(/#\/strategy\?.*strategy=1/)
  expect((state as { registered?: unknown }).registered).toEqual({ index: 0, name: '시험을 통과한 조합' })
})

test('research candidates: a candidate is written down with its source, gets a row of backtests over the same period, and is adopted only then', async ({ page }) => {
  const done = (run_id: string, strategy_name: string) => ({ run_id, strategy_key: 'example_high', strategy_name, version_id: '1', version_no: 1, purpose: 'research', status: 'succeeded', progress_pct: 100, error: null, start_date: '2026-01-05', end_date: '2026-06-30',
    universe: { kind: 'watch_all', name: '관심종목 전체', symbol_count: 42 }, supply_filter: false, account: {}, criteria: {}, metrics: { trades: 41, return_pct: 6.2 }, verdict: 'passed', verdict_detail: [], created_at: '2026-12-01T01:00:00Z', finished_at: '2026-12-01T01:03:00Z', fixed: true })
  await serve(page, { user: 'investor', signupOpen: false, accounts: [], groups: [], backtests: [done('1', '예시 추세'), done('2', '예시 고가 돌파')] })
  await page.goto('/#/strategies')
  await page.locator('main[data-screen="strategies"]').getByRole('link', { name: '연구 후보' }).click()
  const main = page.locator('main[data-screen="candidates"]')
  await expect(main).toContainText('연구 후보가 없습니다.')
  await expect(page.getByRole('note')).toHaveCount(0)
  await main.getByRole('button', { name: '후보 추가' }).click()
  const form = page.getByRole('dialog', { name: '후보 추가' })
  await form.getByLabel('이름').fill('터틀 20일 돌파')
  await form.getByRole('button', { name: '후보 추가' }).click()
  await expect(form.getByRole('alert')).toHaveText('출처를 입력하세요. 공개 구현의 주소나 논문, 책의 이름입니다.')
  await expect(form.getByLabel('출처')).toBeFocused()
  await form.getByLabel('출처').fill('github.com/example/turtle')
  await form.getByLabel('리비전').fill('a1b2c3d')
  await form.getByLabel('원본 규칙').fill('20일 고가를 넘으면 사고 10일 저가를 깨면 판다')
  await form.getByLabel('국내 적용 변경점').fill('진입을 09:05 뒤로 미뤘다')
  await form.getByRole('button', { name: '후보 추가' }).click()
  // The new candidate opens. It can not be adopted before its table has a row.
  await expect(page).toHaveURL(/#\/candidates\?candidate=1$/)
  await expect(main.getByRole('heading', { level: 1, name: '터틀 20일 돌파' })).toBeVisible()
  await expect(main.getByRole('button', { name: '채택' })).toBeDisabled()
  await main.getByLabel('후보의 백테스트 실행').selectOption('1')
  await main.getByLabel('비교 전략의 실행').selectOption('2')
  await main.getByLabel('가설이 성립하지 않은 사례').fill('3월의 급락 주간에는 돌파가 모두 손절로 끝났다')
  await main.getByRole('button', { name: '검증표에 더하기' }).click()
  const table = main.getByRole('table', { name: '검증표' })
  await expect(table.locator('tbody tr')).toHaveCount(1)
  await expect(table.locator('tbody tr').first()).toContainText('+6.20%')
  await expect(table.locator('tbody tr').first()).toContainText('+1.10%')
  await oneLine(table)
  await main.getByRole('button', { name: '채택' }).click()
  await expect(main.getByRole('status')).toHaveText('후보를 채택으로 기록했습니다.')
  await expect(main.getByRole('region', { name: '후보' }).getByText('채택', { exact: true })).toBeVisible()
  // The list is one link away and shows the decision.
  await main.getByRole('link', { name: '후보 목록' }).click()
  await expect(page).toHaveURL(/#\/candidates$/)
  await expect(main.getByRole('table', { name: '연구 후보' }).getByRole('row').filter({ hasText: '터틀 20일 돌파' })).toContainText('채택')
})

test('addresses of example screens that a real screen replaced lead to the real one', async ({ page }) => {
  await serve(page, { user: 'investor', signupOpen: false, accounts: [], versions: [] })
  for (const [from, to] of [['research', 'backtests'], ['result', 'backtests'], ['assignment', 'assign']]) {
    await page.goto('/#/' + from)
    await expect(page).toHaveURL(new RegExp('#/' + to + '$'))
    await expect(page.getByRole('note')).toHaveCount(0)
  }
})

test('reports: a weekly report is asked for from the list, and opens in the frame of the device with every part and its conclusion', async ({ page }) => {
  await serve(page, { user: 'investor', signupOpen: false, accounts: [{}] })
  const chipArticle = { title: '메모리 수주 증가', url: 'https://example.com/chips', date: '2026-11-30', source: '예시 경제' }
  const eventArticle = { ...chipArticle, title: '다음 주 지표 발표 일정', url: 'https://example.com/calendar' }
  const sources = [{ ...chipArticle, about: '반도체 생산', used: true }, { ...eventArticle, about: '다음 주 일정', used: true },
    { ...chipArticle, title: '시장 동향', url: 'javascript:void(0)', about: '반도체 생산', used: false }]
  const sampled = { symbol: 'EX1', name: '예시소재', start_date: '2026-11-20', end_date: '2026-11-27', change_pct: 8.1, buy_days: ['2026-11-24'], plan_days: ['2026-11-23'], exit_count: 2, realized_pnl_krw: 1900 }
  const planned = { ...sampled, symbol: 'EX2', name: '예시전기', change_pct: 6.5, buy_days: [], exit_count: 1, realized_pnl_krw: -300 }
  const outside = { ...sampled, symbol: 'EX3', name: '예시광학', change_pct: 18, buy_days: [], plan_days: [], exit_count: 0, realized_pnl_krw: null, themes: [] }
  const facts = {
    auto_review: {
      themes: [{ name: '반도체', morning_days: ['2026-11-23'], close_rank: 1, change_sum_pct: 4.2, stocks: [sampled, planned] }],
      market_leaders: { start_date: '2026-11-20', end_date: '2026-11-27', measured_count: 50, stocks: [outside, { ...sampled, themes: ['반도체'] }, { ...planned, themes: ['반도체'] }] },
      sample: { named_count: 3, matched_count: 2, measured_count: 2, rising_count: 2, bought_rising_count: 1, planned_only_rising_count: 1, closed_count: 1, realized_pnl_krw: -300 },
      auto: { buy_symbols: 4, plan_symbols: 5, exit_count: 4, realized_pnl_krw: 1500 },
    },
    why: { explained: 2, note: '이번 주 기사에서 설명한 움직임입니다.' },
    week: { start: '2026-11-23', end: '2026-11-27', until: '2026-11-27', label: '11월 4주', complete: true },
    goal: { base_date: '2026-11-20', as_of: '2026-11-27', kospi_pct: 1.1, excess_pct: 1.3, return_pct: 2.4, goal_pct: 3, reached: false, gap_pct: -0.6, profit_krw: 48200, base_equity_krw: 2008000, net_transfer_krw: 0,
      days: [['2026-11-23', 9000], ['2026-11-24', 31000], ['2026-11-25', -17000], ['2026-11-26', 12000], ['2026-11-27', 13200]].map(([date, profit_krw]) => ({ date, profit_krw })) },
    weeks: { rows: [1.1, -0.7, 2.0, 0.6, -1.0, 3.2, 0.8, 2.4].map((return_pct, n) => ({ start: '2026-10-' + String(5 + n).padStart(2, '0'), label: n + '주', return_pct })), measured: 8, positive: 6, reached: 1 },
    market: { themes: ['반도체', '반도체', '2차전지', null, '반도체'].map((name, n) => ({ date: '2026-11-' + (23 + n), name })),
      indices: [{ key: 'kospi', name: '코스피', close: 5055, change: 1.1, unit: '%', as_of: '2026-11-27', spark: [5000, 5055] }, { key: 'kosdaq', name: '코스닥', close: 793.6, change: -0.8, unit: '%', as_of: '2026-11-27', spark: [800, 793.6] }],
      investors: { foreign_100m: 4200, institution_100m: -1900 },
      investor_days: [{ date: '2026-11-23', foreign_100m: 3000, institution_100m: -1000 }, { date: '2026-11-27', foreign_100m: 1200, institution_100m: -900 }],
      theme_ranks: { up: [{ name: '반도체 생산', change_pct: 4.2, stocks: '삼성전자, SK하이닉스', why: '기사에서는 메모리 수주 증가를 이유로 들었다.', why_sources: [chipArticle] }, { name: '조선', change_pct: 1.9, stocks: '' }], down: [{ name: '2차전지', change_pct: -3, stocks: '' }] },
      tiles: [{ key: 'usdkrw', name: '원/달러', show: 'close', close: 1387.4, change: -0.9, unit: '%', as_of: '2026-11-27', spark: [1400, 1395, 1387.4] },
        { key: 'us10y', name: '미 10년 금리', show: 'close', close: 4.12, change: -0.08, unit: '%p', as_of: '2026-11-27', spark: [4.2, 4.12] },
        { key: 'sox', name: '필라델피아 반도체', show: 'change', close: 9306, change: 3.4, unit: '%', as_of: '2026-11-27', spark: [9000, 9306] },
        { key: 'night_futures', name: '야간선물', show: 'change', close: 823.4, change: 0.6, unit: '%', as_of: '2026-11-27', spark: [] }] },
    movers: [{ kind: 'theme', name: '반도체', change_pct: 4.2, date: '2026-11-24', mine: null, why: null }, { kind: 'stock', name: '삼성전자', symbol: '005930', change_pct: -2.8, date: '2026-11-25', mine: 'traded', why: null }],
    trades: { count: 9, wins: 5, losses: 4, results: [true, true, true, true, true, false, false, false, false], win_rate_pct: 55.6, payoff: 1.8, pnl_krw: 48200, auto_pnl_krw: 39500, personal_pnl_krw: 8700,
      best: { name: '삼성전자', return_pct: 4.1 }, worst: { name: 'SK하이닉스', return_pct: -2.8 }, days: [],
      rows: [{ symbol: 'EX1', name: '예시소재', method: 'auto', date: '2026-11-23', return_pct: 3, pnl_krw: 2200 }, { symbol: 'EX1', name: '예시소재', method: 'auto', date: '2026-11-25', return_pct: -1, pnl_krw: -300 }] },
    holdings: [{ symbol: '005930', name: '삼성전자', value_krw: 900000, pnl_krw: -53000, change_pct: -1.2, new: false, why: '기사는 이익 실현 매도를 언급했다.', why_sources: [chipArticle] }, { symbol: '035420', name: 'NAVER', value_krw: 300000, pnl_krw: 3600, change_pct: 2.3, new: true }],
    plans: { total: 14, bought: 6, open: 0, missed_line: 5, chased: 3, other: 0, exits: { trail: 3, stop: 2, time: 1 }, account_stops: 0, watcher_stalls: 0 },
    journal: [{ date: '2026-11-23', next_action: '10시 전에는 직접 사지 않는다' }],
    next: { news_schedule: { label: '뉴스에서 찾은 다음 주 일정', note: '기사에 적힌 날짜입니다.', items: [{ date: '2026-12-02', label: '산업 지표 발표', source: eventArticle }] }, start: '2026-11-30', schedule: [{ date: '2026-12-10', label: '선물옵션 동시 만기일' }], night_futures_pct: 0.6, carry: { date: '2026-11-27', equity_krw: 2056200, cash_pct: 41.6 } },
  }
  const titles = { goal: '목표에 0.6%p 모자란 한 주', weeks: '8주 가운데 6주가 플러스', market: '주도 테마는 3일 동안 반도체', movers: '반도체 오르고 삼성전자 내렸다', trades: '5승 4패, 번 돈의 82%는 자동매매', next: '목요일 선물옵션 동시 만기일' }
  const row = { report_id: '7', kind: 'weekly', symbol: null, period_start: '2026-11-23', period_end: '2026-11-27', title: '26.11.23~26.11.27 주간 운용 리포트', status: 'writing', created_at: '2026-11-30T02:59:00Z', finished_at: null }
  const state = { made: false, reads: 0 }
  await page.route('**/api/reports**', (route) => {
    const request = route.request()
    const json = (status: number, body: unknown) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) })
    // The first read after the request still finds the report being written.
    const now = () => (state.reads++ < 1 ? row : { ...row, status: 'done', finished_at: '2026-11-30T03:00:00Z' })
    if (request.method() === 'POST') return (state.made = true), json(202, { ...row, facts: null, body: null, sources: null, checks: null, warnings: null, writer: null, ai_model: null, error: null })
    if (new URL(request.url()).pathname.endsWith('/reports')) return json(200, { reports: state.made ? [now()] : [] })
    return json(200, { ...row, status: 'done', finished_at: '2026-11-30T03:00:00Z', facts, body: { titles }, sources, checks: null, warnings: ['indices'], writer: 'rule', ai_model: null, error: null })
  })
  await page.goto('/#/reports')
  const list = page.locator('main[data-screen="reports"]')
  await expect(page.getByRole('note')).toHaveCount(0)
  await expect(list.getByText('아직 리포트가 없습니다')).toBeVisible()
  // The kind is chosen beside the button. The weekly report is the first choice.
  await expect(list.getByRole('combobox', { name: '만들 리포트의 유형' }).locator('option')).toHaveText(['주간 운용', '포트폴리오 종합', '종목 분석'])
  await expect(list).not.toContainText('숫자는 서버가 계산합니다')
  await list.getByRole('button', { name: '리포트 만들기' }).click()
  await expect(list.locator('.badge')).toHaveText('작성 중')
  await expect(list.locator('.badge')).toHaveText('완료')
  await list.getByRole('link', { name: row.title }).click()
  await expect(page).toHaveURL(/#\/weekly\?report=7/)
  const report = page.locator('main[data-screen="weekly"]')
  await expect(report.getByRole('heading', { level: 1 })).toHaveText(row.title)
  // All three report types open on 상세 지표 first and keep the same card width when switching to 분석 본문.
  await expect(report.getByRole('button', { name: '상세 지표', exact: true })).toHaveAttribute('aria-pressed', 'true')
  await expect(report.getByRole('heading', { name: /내 매매와 전략 복기/ })).toBeVisible()
  const indCard = (await report.locator('.pr-doc').boundingBox())!
  if (process.env.SHOTS) {
    await page.evaluate(async () => { window.scrollTo({ top: 0, behavior: 'instant' }); await document.fonts.ready })
    await page.screenshot({ path: process.env.SHOTS + '/weekly-indicators-' + test.info().project.name + '.png', fullPage: true })
  }
  await report.getByRole('button', { name: '분석 본문', exact: true }).click()
  const briefCard = (await report.locator('.weekly-brief').boundingBox())!
  expect(Math.abs(briefCard.x - indCard.x)).toBeLessThanOrEqual(1)
  expect(Math.abs(briefCard.width - indCard.width)).toBeLessThanOrEqual(1)
  await expect(report.locator('#weekly-result .wb-verdict')).toHaveText('계좌 수익률은 +2.40%로 목표보다 0.6%p 낮았습니다. 코스피보다 1.3%p 높은 수익률을 기록했습니다.')
  await expect(report.locator('.wb-chapter > h2')).toHaveText(['시장을 이끈 테마와 종목', '자동매매는 어디에 참여했나', '계좌에 남은 성과', '보유 종목과 하락 테마', '다음 주 확인할 일'])
  await expect(report.getByRole('img', { name: '내 계좌 +2.40%, 코스피 +1.10%' })).toBeVisible()
  await expect(report.locator('#weekly-trades > p').first()).toHaveText('이번 주에 청산한 매매는 9건입니다. 실현손익은 +48,200원입니다.')
  await expect(report.locator('.wb-source')).toContainText('마감 후 보도')
  await expect(report.locator('.wb-source').getByRole('link')).toHaveAttribute('href', chipArticle.url)
  await expect(report.locator('.wr-schedule').getByRole('link', { name: eventArticle.title })).toHaveAttribute('href', eventArticle.url)
  await expect(report.locator('.wb-intro')).toContainText('거래대금 1위에 가장 자주 오른 테마는 반도체')
  await expect(report.locator('.wb-intro')).toContainText('50개 종목 중 예시광학')
  await expect(report.locator('.wb-intro')).toContainText('상승 상위 3개 중 예시소재에서 자동매수가 체결됐습니다.')
  await expect(report.locator('.wb-featured')).toContainText('상승 2위 종목인 예시소재의 자동매수 체결일은 11/24(화)')
  await expect(report.locator('.wb-featured')).toContainText('자동 청산 2건의 거래별 수익률은 −1.00% ~ +3.00%')
  await expect(report.locator('.wb-activity')).toContainText('가장 큰 이익은 예시소재(+1,900원)')
  await expect(report.locator('.wb-chart-pair figcaption')).toHaveText(['종가 기준 상승 테마', '수집 종목 주간 상승 상위'])
  await expect(report.locator('.wb-cases li').filter({hasText: '예시전기'})).toContainText('매수가 체결되지 않았습니다')
  await expect(report.locator('.wb-cases li').filter({hasText: '예시전기'})).toContainText('실현손익은 −300원')
  await expect(report.locator('.wb-cases li').filter({hasText: '예시광학'})).toContainText('자동매매 계획과 매수 체결 기록은 없습니다')
  const unfold = async (name: string) => {
    const summary = report.getByText(name, { exact: true })
    await summary.focus()
    await summary.press('Enter')
  }
  await unfold('손익 계산과 주별 기록')
  await expect(report.locator('.wr-rows').filter({ hasText: '주초 자산' }).locator('div')).toHaveText(['이번 주 손익+48,200원', '주초 자산2,008,000원', '넣고 뺀 돈0원'])
  await expect(report.getByRole('img', { name: /월 11.23 .9,000원/ })).toBeVisible()
  await unfold('날짜별 거래대금 1위, 수급과 시장 지표')
  await expect(report.locator('.wr-grid-3').filter({ hasText: '외국인' })).toContainText('11/27 금')
  await expect(report.locator('.wr-grid-quotes')).toContainText('미 10년 금리11/27 기준4.12%−0.08%p')
  await expect(report.locator('.wr-grid-3').filter({ hasText: '주간 등락' })).toContainText('NAVER신규+2.3%+3,600원')
  await unfold('매매 성적과 개별 청산 내역')
  await expect(report.locator('.wr-grid-4 li')).toHaveText(['월예시소재+3.0%+2,200원', '수예시소재−1.0%−300원'])
  await expect(report.getByRole('img', { name: '매수 6건, 선을 못 넘음 5건, 너무 오름 3건' })).toBeVisible()
  await expect(report.locator('.wr-rows').filter({ hasText: '보유 종목' })).toContainText('11/27 평가자산2,056,200원')
  await report.getByText('근거 보기 (3건)').click()
  await expect(report.locator('.wr-articles').getByRole('link')).toHaveCount(2)
  await expect(report.locator('.wr-articles')).toContainText('참고 기사')
  await expect(report.locator('.wr-articles').getByText('시장 동향')).not.toHaveAttribute('href', /./)
  // What is read is not small: nothing in the report is under 13px.
  const smallest = await report.locator('.weekly-brief').evaluate((root) => Math.min(...[...root.querySelectorAll('*')].filter((el) => [...el.childNodes].some((n) => n.nodeType === 3 && n.textContent!.trim())).map((el) => parseFloat(getComputedStyle(el).fontSize))))
  expect(smallest).toBeGreaterThanOrEqual(13)
  if (process.env.SHOTS) {
    await report.locator('details[open]').evaluateAll(nodes => nodes.forEach(node => node.removeAttribute('open')))
    await page.evaluate(async () => {
      window.scrollTo({ top: 0, behavior: 'instant' })
      await document.fonts.ready
    })
    await page.screenshot({ path: process.env.SHOTS + '/weekly-' + test.info().project.name + '.png', fullPage: true })
  }
  await report.locator('.back-button').click()
  await expect(page).toHaveURL(/#\/reports/)
})

test('reports: a portfolio report is asked for by its kind, and opens with its risks, its figures and what to trim', async ({ page }) => {
  await serve(page, { user: 'investor', signupOpen: false, accounts: [{}] })
  const risk = { top_stock_pct: 40, top3_pct: 70, effective_count: 2.3, correlated_pct: 60, swing_krw: 31400, swing_pct: 3.1, var_krw: 38000, beta: 1.21, market_drop_krw: 60500, top_stock_drop_krw: 120000 }
  const days = Array.from({ length: 21 }, (_, n) => ({ date: '2026-11-' + String(n + 3).padStart(2, '0'), equity_krw: 1000000 - (n === 10 ? 8000 : 0), drawdown_pct: n === 10 ? -0.8 : 0 }))
  const filing = { rcept_no: '20300101000111', date: '2026-11-30', symbol: 'CCC', name: '마바제약', report_nm: '유상증자 결정', url: 'https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20300101000111', risk_words: ['유상증자'] }
  const otherFiling = { ...filing, rcept_no: '20300101000112', url: filing.url + '2', report_nm: '주주총회 소집' }
  const olderRisk = { ...filing, rcept_no: '20300101000110', url: filing.url + '0', date: '2026-11-16', report_nm: '감자 결정', risk_words: ['감자'] }
  const facts = {
    as_of: '2026-12-01T06:40:00Z', accounts: 2,
    thresholds: { top_stock_pct: 30, top_theme_pct: 40, correlation: 0.8, correlated_pct: 40, swing_pct: 2, drawdown_pct: 10, beta: 1.3, scenario_limit_multiple: 3, liquidation_days: 1, limit_use_pct: 80, min_adjust_pct: 1 },
    totals: { equity_krw: 1000000, stock_krw: 700000, cash_krw: 300000, pnl_krw: 22000, stock_pct: 70, cash_pct: 30 },
    holdings: [['AAA', '가나전자', 5, 400000, 30000, 40], ['BBB', '다라반도체', 20, 200000, -8000, 20], ['CCC', '마바제약', 10, 100000, 0, 10]].map(([symbol, name, qty, value_krw, pnl_krw, weight_pct]) => ({ symbol, name, qty, value_krw, pnl_krw, weight_pct, price_krw: 1 })),
    unpriced: [],
    versus: { points: [102, 101, 104, 103, 106, 105, 107, 106.8].map((mine, n) => ({ label: n + 1 + '주', mine, kospi: 100 + n * 0.6 })), mine_pct: 6.8, kospi_pct: 4.2, excess_pct: 2.6 },
    risk: { ...risk, top_theme_pct: 60, top_theme_drop_krw: 60000 }, risks: [],
    themes: { count: 1, rows: [{ name: '반도체', theme_code: 'ONE', stocks: [{ name: '가나전자' }, { name: '다라반도체' }], weight_pct: 60 }], unmapped: ['마바제약'] },
    disclosures: { recent_days: 7, risk_days: 30, checked: [{ name: '마바제약' }], unchecked: [{ name: '가나전자' }, { name: '다라반도체' }], recent_count: 2, recent: [filing, otherFiling], risk: [olderRisk, filing],
      digest: { groups: [{ label: '자본 조달', count: 1 }], highlights: [{ ...filing, note: '신주 발행 결정을 공시했습니다.' }, otherFiling] } },
    correlation: { symbols: ['AAA', 'BBB', 'CCC'], pairs: [{ a: 'AAA', b: 'BBB', value: 0.86 }, { a: 'AAA', b: 'CCC', value: 0.31 }, { a: 'BBB', b: 'CCC', value: 0.28 }], high: [{ a: 'AAA', b: 'BBB', value: 0.86 }] },
    liquidity: [{ symbol: 'AAA', name: '가나전자', qty: 5, avg_volume: 800, days: 0.06 }, { symbol: 'BBB', name: '다라반도체', qty: 20, avg_volume: 600, days: 0.33 }, { symbol: 'CCC', name: '마바제약', qty: 10, avg_volume: null, days: null }],
    specific: [{ symbol: 'CCC', name: '마바제약', reasons: ['관리종목'], weight_pct: 10, pnl_krw: 0 }],
    equity_days: days, max_drawdown_pct: -0.8,
    limits: { daily_loss_limit_krw: 50000, limited_accounts: 1, days: days.slice(1).map((d) => ({ date: d.date, loss_krw: 0, used_pct: d.drawdown_pct ? 16 : 0 })), worst_used_pct: 16, assigned_budget_krw: 600000, buying_power_krw: 300000 },
    rebalance: { needed: true, trades: [{ symbol: 'AAA', name: '가나전자', sell_qty: 3, amount_krw: 240000, weight_pct: 40, after_weight_pct: 16 }], freed_krw: 240000, cash_pct_after: 54,
      after: { ...risk, top_stock_pct: 20, correlated_pct: 36, swing_krw: 20100, var_krw: 24000, market_drop_krw: 38000 }, after_risks: [], planned: {}, unresolved: ['specific'] },
  }
  const names = ['집중', '동조', '변동', '시장', '유동성', '종목 고유']
  const body = {
    priority: '마바제약의 거래 제약을 먼저 확인하세요', conclusion: '여섯 위험 가운데 4가지가 기준을 넘었다: 집중, 동조, 변동, 종목 고유', summary: '가나전자가 평가자산의 40.0%이고 현금은 30.0%다.', verdict: '리밸런싱이 필요합니다. 매도 1주문, 240,000원.',
    risks: names.map((name, n) => ({ key: ['concentration', 'correlation', 'volatility', 'market', 'liquidity', 'specific'][n], name, now: name + '의 지금 값', line: '기준 ' + n, status: n === 3 || n === 4 ? 'ok' : 'caution' })),
    chapters: { versus: '8주 동안 입출금을 제외한 계좌 수익률이 코스피를 2.6%p 앞섰습니다.' },
    checks: ['마바제약: 관리종목. 제안에 넣지 않았다. 직접 판단한다.'],
  }
  const row = { report_id: '9', kind: 'portfolio', symbol: null, period_start: '2026-10-06', period_end: '2026-12-01', title: '26.12.01 포트폴리오 종합 리포트', status: 'done', created_at: '2026-12-01T06:41:00Z', finished_at: '2026-12-01T06:41:02Z' }
  let legacy = false
  const asked: unknown[] = []
  await page.route('**/api/reports**', (route) => {
    const request = route.request()
    const json = (status: number, payload: unknown) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(payload) })
    const detail = { ...row, facts, body, sources: [{ title: '마바제약 유상증자 결정', url: filing.url, date: filing.date, source: 'DART' }], checks: null, warnings: [], writer: 'rule', ai_model: null, error: null }
    if (request.method() === 'POST') return asked.push(request.postDataJSON()), json(202, detail)
    if (new URL(request.url()).pathname.endsWith('/reports')) return json(200, { reports: asked.length ? [row] : [] })
    if (legacy) return json(200, { ...detail, facts: { ...facts, correlation: null, disclosures: null, themes: null,
      risk: { ...risk, market_drop_krw: 0, var_krw: null, top_theme_pct: null },
      rebalance: { ...facts.rebalance, after: null, trades: [] } }, body: { ...body, priority: undefined }, sources: null })
    return json(200, detail)
  })
  await page.goto('/#/reports')
  const list = page.locator('main[data-screen="reports"]')
  await list.getByRole('combobox', { name: '만들 리포트의 유형' }).selectOption('portfolio')
  await list.getByRole('button', { name: '리포트 만들기' }).click()
  await expect(list.locator('tbody tr')).toContainText('포트폴리오 종합')
  expect(asked).toEqual([{ kind: 'portfolio' }])
  // The choice and the button share one height and sit together at the right end.
  const [choice, make] = await Promise.all([list.getByRole('combobox').boundingBox(), list.getByRole('button', { name: '리포트 만들기' }).boundingBox()])
  expect(Math.abs(choice!.height - make!.height)).toBeLessThanOrEqual(1)
  expect(Math.abs(choice!.y - make!.y)).toBeLessThanOrEqual(1)
  await list.getByRole('link', { name: row.title }).click()
  await expect(page).toHaveURL(/#\/holdingsReport\?report=9/)
  const report = page.locator('main[data-screen="holdingsReport"]')
  await expect(report.getByRole('heading', { level: 1 })).toHaveText(row.title)
  await expect(report.getByRole('button', { name: '상세 지표', exact: true })).toHaveAttribute('aria-pressed', 'true')
  await expect(report.getByRole('heading', { name: /보유 구성과 성과/ })).toBeVisible()
  const indCard = (await report.locator('.pr-doc').boundingBox())!
  if (process.env.SHOTS) {
    await page.evaluate(async () => { window.scrollTo({ top: 0, behavior: 'instant' }); await document.fonts.ready })
    await page.screenshot({ path: process.env.SHOTS + '/portfolio-indicators-' + test.info().project.name + '.png', fullPage: true })
  }
  await report.getByRole('button', { name: '분석 본문', exact: true }).click()
  const briefCard = (await report.locator('.pf-report').boundingBox())!
  expect(Math.abs(briefCard.x - indCard.x)).toBeLessThanOrEqual(1)
  expect(Math.abs(briefCard.width - indCard.width)).toBeLessThanOrEqual(1)
  await expect(report.getByRole('heading', { name: body.priority })).toBeVisible()
  await expect(report.locator('.pf-totals')).toContainText('+22,000원')
  await expect(report.getByRole('figure', { name: '상황별 가정 손실' })).toContainText('최대 테마 10% 하락60,000원')
  await expect(report.getByText('공시 미조회 종목은 가나전자, 다라반도체입니다.')).toBeVisible()
  await expect(report.getByRole('region', { name: '비중을 조정한다면' })).toContainText('가나전자 3주')
  const holdings = report.getByRole('figure', { name: '종목과 현금의 비중' })
  await expect(holdings).toBeVisible()
  if (page.viewportSize()!.width <= 390) {
    const chart = (await holdings.boundingBox())!
    const explanation = (await report.locator('.pf-weight-section .pf-copy').boundingBox())!
    expect(chart.y + 80).toBeLessThan(page.viewportSize()!.height)
    expect(chart.y + chart.height).toBeLessThanOrEqual(explanation.y)
  }
  await expect(holdings).toContainText('가나전자40.0%')
  await expect(holdings).toContainText('현금30.0%')
  await expect(report.getByRole('figure', { name: '주별 계좌와 코스피 추이' })).toContainText('계좌 106.8')
  await expect(report.getByRole('region', { name: '어디에 위험이 모였나' })).toContainText('반도체 테마')
  await expect(report.getByRole('region', { name: '거래 상태와 공시' })).toContainText('자본 조달 1건')
  await expect(report.getByText('신주 발행 결정을 공시했습니다.')).toBeVisible()
  const source = report.getByRole('link', { name: '마바제약 유상증자 결정' })
  await expect(source).toBeVisible()
  const riskBar = report.getByRole('figure', { name: '상황별 가정 손실' }).locator('.pf-bar').filter({ hasText: '최대 테마 10% 하락' })
  await riskBar.hover()
  await expect(page.getByRole('tooltip')).toHaveText('최대 테마 10% 하락 60,000원')
  await page.keyboard.press('Escape')
  const originals = report.getByRole('region', { name: '거래 상태와 공시' }).getByRole('link')
  await expect(originals).toHaveCount(2)
  await expect(originals.first()).toHaveAttribute('href', olderRisk.url)
  await expect(source).toHaveAttribute('href', filing.url)
  await source.focus()
  await expect(source).toBeFocused()
  expect(await report.locator('.pf-report details').count()).toBe(0)
  expect(await report.evaluate(el => el.scrollWidth <= el.clientWidth + 1)).toBe(true)
  for (const bar of await report.locator('.pf-bar svg').all()) {
    expect(await bar.evaluate(el => Math.abs(el.getBoundingClientRect().width - el.parentElement!.clientWidth) < 1)).toBe(true)
  }
  await page.evaluate(() => window.scrollTo(0, 0))
  if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + '/portfolio-report-' + test.info().project.name + '.png', fullPage: true })
  await report.locator('.back-button').click()
  await expect(page).toHaveURL(/#\/reports/)
  await expect(list).toBeVisible()
  legacy = true
  await page.goto('/#/holdingsReport?report=10')
  await report.getByRole('button', { name: '분석 본문', exact: true }).click()
  await expect(report.getByRole('heading', { name: body.conclusion })).toBeVisible()
  const scenarios = report.getByRole('figure', { name: '상황별 가정 손실' })
  await expect(scenarios).toContainText('코스피 5% 하락0원')
  await expect(scenarios).toContainText('최대 테마 10% 하락미측정')
  await expect(report.getByText('보유 종목의 DART 공시를 조회하지 못했습니다.')).toBeVisible()
  await expect(report.getByText('테마 편입 자료를 조회하지 못했습니다.')).toBeVisible()
})

// A stock report as the server sends it. The numbers are made up.
function stockReport() {
  const days = Array.from({ length: 60 }, (_, n) => new Date(Date.UTC(2026, 8, 8 + Math.floor((n * 7) / 5))).toISOString().slice(0, 10))
  const price = days.map((date, n) => ({ date, close_krw: 66000 + n * 120 + Math.round(Math.sin(n / 4) * 1500), volume: 900 + (n % 7) * 120, ma20: n < 5 ? null : 65500 + n * 110 }))
  const last = price.at(-1)!
  last.close_krw = 74100
  const facts = {
    as_of: '2026-12-02', held: true, holding: null, checks: [],
    stock: { symbol: '000001', name: '가나전자', market: 'KOSPI', trading_status: 'normal', is_managed: false, caution: '투자주의' },
    price: { as_of: last.date, close_krw: 74100, returns_pct: { d1: 3.3, d5: -5.6, d20: 11.1, d60: null, d120: null }, series: price },
    market: { name: '코스피', excess_pct: { d5: -5.4, d20: 10.8, d60: null } },
    technical: {
      order: 'rising', levels: { above: null, below: null },
      cloud: { series: [...days, ...Array(26).fill(null)].map((date, n) => ({ date, lead1_krw: 64000 + n * 90, lead2_krw: 64500 + n * 75 })) },
      rsi: { value: 85.5, high: 70, low: 30, series: days.map((date, n) => ({ date, value: n < 2 ? null : 40 + (n * 45) / 60 })) },
      macd: { value_krw: 1036, signal_krw: 524, series: days.map((date, n) => ({ date, macd: n * 30 - 700, signal: n * 22 - 600, hist: n * 8 - 100 })) },
    },
    intraday: { date: last.date, before_krw: 71700, series: Array.from({ length: 78 }, (_, n) => ({ time: String(9 + Math.floor((n * 5) / 60)).padStart(2, '0') + ':' + String((n * 5) % 60).padStart(2, '0'), close_krw: 72000 + n * 27 })) },
    finance: { basis: '연결', years: [{ year: 2023, revenue_krw: 3.42e12, operating_krw: -2600e8 }, { year: 2024, revenue_krw: 3.68e12, operating_krw: 3100e8 }, { year: 2025, revenue_krw: 3.99e12, operating_krw: 3630e8 }] },
    peers: { days: 20, rows: [{ symbol: 'B', name: '마바반도체', return_pct: 14, mine: false }, { symbol: '000001', name: '가나전자', return_pct: 11.1, mine: true }, { symbol: 'C', name: '파하전자', return_pct: -1.3, mine: false }] },
    supply: { rows: days.slice(-20).map((date, n) => ({ date, foreign_qty: n * 500 - 3000, institution_qty: 2000 - n * 300 })) },
    themes: { rows: [{ theme_code: 'T', name: '반도체 장비', change_pct: 3.1 }] },
    disclosures: { rows: [] }, strategy: [{ name: '예시 고가 돌파', version_no: 1, passed: true, line_krw: 75200, gap_pct: 1.5 }],
    trades: { days: 90, rows: [{ date: '2026-10-02', return_pct: 2.9 }, { date: '2026-10-21', return_pct: -2.1 }] },
    past: { report_id: '3', date: '2026-11-03', met: 2, missed: 1 },
  }
  const body = {
    conclusion: '가나전자는 상승 추세지만 단기 과열이라 신호가 엇갈린다.',
    signals: { for: ['이동평균 정배열', '외국인 6일 연속 순매수'], against: ['RSI 85.5 과열'] },
    lines: {
      trend: ['5일, 20일, 60일, 120일선이 차례로 놓인 정배열이다.', '종가는 구름대 위에 있다.', '가까운 자리는 위로 52주 고가다.'], rsi: ['RSI는 85.5이고 70을 넘어 과열로 보는 구간이다.'], macd: ['MACD는 1,036원으로 시그널 524원보다 높다.'],
      intraday: ['시가 72,000원이다.'], finance: ['2025년 매출은 8.4% 늘었다.'], peers: ['반도체 장비 테마에서 일봉이 있는 3종목 가운데 20일 수익률이 2위다.'], supply: ['외국인은 20일 동안 47,800주를 순매수했다.'],
      disclosures: ['최근 30일에 위험 공시는 없다.'], news: [], strategy: ['배정한 예시 고가 돌파의 조건을 모두 통과했다.'], holding: ['12주를 보유 중이다.'],
    },
    limits: ['Tavily 키가 없어 뉴스를 읽지 않았다.'],
  }
  const row = { report_id: '11', kind: 'stock', symbol: '000001', period_start: '2026-10-03', period_end: '2026-12-02', title: '가나전자 26.12.02 종목분석', status: 'done', created_at: '2026-12-02T06:41:00Z', finished_at: '2026-12-02T06:41:20Z' }
  const checks = [{ check_id: '1', kind: 'above_ma', ma_days: 20, threshold_krw: null, label: '5거래일 뒤의 종가가 20일 이동평균선 위에 있다', note: null, due_on: '2026-12-09', status: 'pending' }, { check_id: '2', kind: 'close_above', ma_days: null, threshold_krw: 74100, label: '20거래일 뒤의 종가가 기준일 종가 74,100원보다 높다', note: '추세가 이어지는지 본다.', due_on: '2026-12-30', status: 'met' }]
  const sources = [{ kind: 'disclosure', title: '가나전자 단일판매, 공급계약 체결 공시의 아주 긴 제목이 한 줄로 잘리는지 본다', url: 'https://dart.fss.or.kr/x', date: '2026-11-27', source: 'DART' }, { kind: 'news', title: '주소가 이상한 글', url: 'javascript:alert(1)', date: null, source: 'x' }]
  return { row, body, detail: { ...row, facts, body, sources, checks, warnings: ['news'], writer: 'rule', ai_model: null, error: null } }
}

test('reports: a stock report is asked for by searching its stock, and reads as a document with one figure beside each part', async ({ page }) => {
  await serve(page, { user: 'investor', signupOpen: false, accounts: [{}] })
  const { row, body, detail } = stockReport()
  const asked: unknown[] = []
  await page.route('**/api/stocks?**', (route) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ stocks: [{ symbol: '000001', name: '가나전자', market: 'KOSPI' }] }) }))
  await page.route('**/api/reports**', (route) => {
    const request = route.request()
    const json = (status: number, payload: unknown) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(payload) })
    if (request.method() === 'POST') return asked.push(request.postDataJSON()), json(202, detail)
    if (new URL(request.url()).pathname.endsWith('/reports')) return json(200, { reports: asked.length ? [row] : [] })
    return json(200, detail)
  })
  await page.goto('/#/reports')
  const list = page.locator('main[data-screen="reports"]')
  await list.getByRole('combobox', { name: '만들 리포트의 유형' }).selectOption('stock')
  await list.getByRole('button', { name: '리포트 만들기' }).click()
  const dialog = page.getByRole('dialog', { name: '종목 리포트 만들기' })
  await expect(dialog.getByRole('button', { name: '종목을 고르세요' })).toBeDisabled()
  await dialog.getByRole('searchbox', { name: '종목 검색' }).fill('가나')
  await dialog.getByRole('radio', { name: /가나전자/ }).check()
  await dialog.getByRole('button', { name: '리포트 만들기' }).click()
  expect(asked).toEqual([{ kind: 'stock', symbol: '000001' }])
  await list.getByRole('link', { name: row.title }).click()
  await expect(page).toHaveURL(/#\/stockReport\?report=11/)
  const report = page.locator('main[data-screen="stockReport"]')
  await expect(report.getByRole('heading', { level: 1 })).toHaveText(row.title)
  await expect(report.getByRole('button', { name: '상세 지표', exact: true })).toHaveAttribute('aria-pressed', 'true')
  await expect(report.getByRole('heading', { name: /실적과 가치/ })).toBeVisible()
  await expect(report.locator('.stock-verdict')).toHaveText(body.conclusion)
  // The indicators read in one table, each on one line. A cloud without its band is left out, not written as a blank.
  const tech = report.getByRole('table', { name: '기술 지표 요약' })
  await expect(tech.locator('tbody tr')).toHaveText(['지표이동평균 배열현재정배열판정오르는 추세', '지표RSI 14일현재85.5판정과열', '지표MACD 차이현재+512원판정시그널 위'])
  await expect(report.locator('.tech-table')).not.toContainText('undefined')
  for (const cell of await tech.locator('td span[title]').all()) expect(await cell.evaluate((e) => e.parentElement!.scrollWidth <= e.parentElement!.clientWidth + 1)).toBe(true)
  await expect(report.locator('.tech-table .grid-pagination')).toHaveCount(0)
  const stockIndCard = (await report.locator('.pr-doc').boundingBox())!
  if (process.env.SHOTS) {
    await page.evaluate(async () => { window.scrollTo({ top: 0, behavior: 'instant' }); await document.fonts.ready })
    await page.screenshot({ path: process.env.SHOTS + '/stock-indicators-' + test.info().project.name + '.png', fullPage: true })
  }
  await report.getByRole('button', { name: '분석 본문', exact: true }).click()
  const stockBriefCard = (await report.locator('.report-brief').boundingBox())!
  expect(Math.abs(stockBriefCard.x - stockIndCard.x)).toBeLessThanOrEqual(1)
  expect(Math.abs(stockBriefCard.width - stockIndCard.width)).toBeLessThanOrEqual(1)
  await expect(report.locator('.sr-head dd')).toHaveText(['이동평균 정배열, 외국인 6일 연속 순매수', 'RSI 85.5 과열'])
  await expect(report.locator('.sr-states .badge')).toHaveText(['투자주의'])
  await expect(report.getByRole('table', { name: '기간별 수익률' }).locator('tbody tr')).toHaveText(['수익률+3.3%−5.6%+11.1%없음', '코스피 대비−5.4%p+10.8%p'])
  await expect(report.locator('.sr-words :is(h2, h3)')).toHaveText(['추세와 구름대', 'RSI 14일', 'MACD 12, 26, 9', /의 흐름$/, '실적과 가치', '같은 테마와 비교', '수급', '공시와 뉴스', '전략의 관점', '내 보유와 매매'])
  // Each part has three sentences at most and each figure says in words what it draws.
  for (const words of await report.locator('.sr-words').all()) expect(await words.locator('p').count()).toBeLessThanOrEqual(3)
  for (const name of [/^가나전자 60거래일의 종가와 20일선, 구름대, 거래량/, /^RSI 60거래일, 마지막 값 85\.5/, /^MACD 60거래일/, /분봉의 종가/, /^매출 2023년 3\.42조 원.*영업이익 2023년 -2,600억 원/, /^마바반도체 \+14\.0%, 가나전자 \+11\.1%, 파하전자 −1\.3%$/, /^외국인과 기관의 20거래일 순매수/, /^10월 2일 \+2\.9%, 10월 21일 −2\.1%$/])
    await expect(report.getByRole('img', { name })).toBeVisible()
  const revenue = report.locator('[data-chart-value^="2023년 매출"]').first()
  await revenue.hover()
  await expect(page.getByRole('tooltip')).toContainText('2023년 매출')
  await expect(page.getByRole('tooltip')).toContainText('원')
  // The values of a point come up for the keyboard too.
  await report.getByRole('img', { name: /^RSI/ }).focus()
  await page.keyboard.press('ArrowLeft')
  await expect(report.getByRole('status')).toContainText('RSI 84')
  await page.keyboard.press('Escape')
  await expect(report.getByRole('status')).toHaveCount(0)
  // Only an address a page can open is a link.
  await expect(report.locator('.sr-part .sr-list a').filter({ hasText: '주소가 이상한 글' })).not.toHaveAttribute('href', /./)
  const conditions = report.getByRole('table', { name: '확인할 조건' }).locator('tbody tr')
  await expect(conditions.locator('.cell')).toHaveText(['종가가 20일선 위', '12/9', '판정 전', '종가가 74,100원 위', '12/30', '맞음'])
  for (const line of await conditions.all()) expect((await line.boundingBox())!.height).toBeLessThanOrEqual(56)
  await expect(report.locator('.sr-note')).toHaveText(['추세가 이어지는지 본다.'])
  await expect(report.getByText('지난 리포트(11월 3일)의 조건 3개 가운데 2개가 맞았다.')).toBeVisible()
  async function captureReport(prefix: string) {
    if (!process.env.SHOTS) return
    await page.evaluate(async () => {
      if (document.activeElement instanceof HTMLElement || document.activeElement instanceof SVGElement) document.activeElement.blur()
      window.scrollTo({ top: 0, behavior: 'instant' })
      await document.fonts.ready
    })
    await page.screenshot({ path: process.env.SHOTS + '/' + prefix + test.info().project.name + '.png', fullPage: true })
  }
  await captureReport('stock-report-')
  // The chart's values are a table, one line a day.
  await report.getByText('차트의 값').click()
  for (const line of (await report.getByRole('table', { name: '날짜별 종가와 지표' }).locator('tbody tr').all()).slice(0, 3)) expect((await line.boundingBox())!.height).toBeLessThanOrEqual(56)
  // Nothing runs past the page or its card, also on a narrow phone and a tablet.
  for (const width of [320, 360, page.viewportSize()!.width, 768]) {
    await page.setViewportSize({ width, height: 900 })
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0)
    const figures = report.locator('figure:has(.sr-plot)')
    const first = await figures.first().locator('svg').boundingBox()
    for (const figure of await figures.all()) {
      const box = await figure.locator('svg').boundingBox()
      expect(box!.x).toBeCloseTo(first!.x, 0)
      expect(box!.width).toBeCloseTo(first!.width, 0)
    }
    const axes = report.locator('.sr-part').filter({ has: page.getByRole('heading', { name: /^(RSI 14일|MACD 12, 26, 9)$/ }) }).locator('line.sr-axis')
    await expect(axes).toHaveCount(3)
    await expect.poll(() => axes.evaluateAll(lines => lines.every(line =>
      Math.abs(line.getBoundingClientRect().right - line.closest('svg')!.getBoundingClientRect().right) <= 1
    ))).toBe(true)
    for (const part of await report.locator('.sr-part, .sr-returns, .data-table-wrap').all()) expect(await part.evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1)
  }
  await report.getByText('차트의 값').click()
  await captureReport('stock-report-tablet-')
  await report.getByRole('button', { name: '상세 지표', exact: true }).click()
  await expect(report.getByRole('heading', { name: /실적과 가치/ })).toBeVisible()
  await report.getByRole('button', { name: '분석 본문', exact: true }).click()
  await report.locator('.back-button').click()
  await expect(page).toHaveURL(/#\/reports/)
})

test('reports: the day of a stock reads beside its market and theme, with who bought it during the day', async ({ page }) => {
  await serve(page, { user: 'investor', signupOpen: false, accounts: [{}] })
  const { detail } = stockReport()
  const times = detail.facts.intraday.series.map((p) => p.time)
  const facts = {
    ...detail.facts,
    intraday: {
      ...detail.facts.intraday,
      compare: {
        market: { symbol: '069500', name: 'KODEX 200' },
        theme: { code: 'T', count: 5 },
        series: times.map((time, n) => ({ time, stock: Number((0.4 + n * 0.04).toFixed(2)), market: Number((n * 0.02).toFixed(2)), theme: n < 2 ? null : Number((n * 0.03).toFixed(2)) })),
      },
    },
    peers: { ...detail.facts.peers, theme: '반도체 장비' },
    day_supply: {
      day: '2026-12-02', source: 'kis_estimate', complete: true,
      points: [{ at: '0930', foreign_qty: 1000, institution_qty: -200 }, { at: '1000', foreign_qty: 1800, institution_qty: -100 }, { at: '1120', foreign_qty: 2600, institution_qty: 300 }, { at: '1320', foreign_qty: 3100, institution_qty: 400 }, { at: '1430', foreign_qty: 3000, institution_qty: 500 }],
      day_total: { foreign_qty: 2700, institution_qty: 650, foreign_mkrw: 200, institution_mkrw: 48 },
      parts: { at: '1414', institution_mkrw: 48, trust_mkrw: 30, insurance_mkrw: -2, bank_mkrw: 0, pension_mkrw: 20, corporate_mkrw: -5, state_mkrw: 0 },
    },
  }
  const lines = { ...detail.body.lines, intraday: ['시가 72,000원이다.', '전날 종가보다 +3.5%로 마쳐 KODEX 200(+1.5%)보다 높고 테마 중간값(+2.3%)보다 높다.'], day_supply: ['12월 2일 장중 마지막 추정(14:30)에서 외국인은 3,000주를 순매수, 기관은 500주를 순매수했다.'] }
  await page.route('**/api/reports/**', (route) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ...detail, facts, body: { ...detail.body, lines } }) }))
  await page.goto('/#/stockReport?report=11')
  const report = page.locator('main[data-screen="stockReport"]')
  const day = report.locator('figure').filter({ has: page.getByRole('heading', { name: /장중 흐름$/ }) })
  await expect(day.locator('.vc-key')).toHaveText('가나전자KODEX 200테마 중간값')
  await expect(day.locator('figcaption')).toHaveText('각자의 전날 종가 대비 등락, 5분 간격, 테마 중간값은 반도체 장비 5종목')
  await expect(day.locator('path.vc-line-stock, path.vc-line-muted, path.vc-line-ma60')).toHaveCount(3)
  await expect(day).toContainText('KODEX 200(+1.5%)보다 높고')
  // The last minute shows each line's change, and the stock's price beside its own.
  await day.getByRole('img').focus()
  await page.keyboard.press('ArrowLeft')
  await page.keyboard.press('ArrowRight')
  await expect(day.getByRole('status')).toHaveText(['15:25가나전자 +3.48% (74,079원)KODEX 200 +1.54%테마 중간값 +2.31%'])
  const supply = report.locator('figure').filter({ has: page.getByRole('heading', { name: '12월 2일 장중 외국인과 기관 순매수' }) })
  await expect(supply.locator('svg text.vc-tick').filter({ hasText: /^(\d\d:\d\d|확정)$/ })).toHaveText(['09:30', '10:00', '11:20', '13:20', '14:30', '확정'])
  await expect(supply.locator('rect[fill-opacity="0.45"]')).toHaveCount(10)
  await expect(supply.locator('figcaption')).toHaveText('거래소 추정, 장 시작부터 누적한 주식 수. 진한 막대는 마감 뒤 확정치')
  await expect(supply).toContainText('기관 세부(14:14 추정, 백만 원): 투신 +30, 연기금 등 +20, 보험 −2, 은행 0, 국가 0. 기타법인 −5.')
  for (const width of [390, 1440]) {
    await page.setViewportSize({ width, height: 900 })
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0)
    if (process.env.SHOTS) {
      await page.keyboard.press('Escape')
      await day.screenshot({ path: process.env.SHOTS + '/stock-day-' + width + '.png' })
      await supply.screenshot({ path: process.env.SHOTS + '/stock-day-supply-' + width + '.png' })
    }
  }
})

test('reports: a stock report without bars, statement or theme leaves those parts out and says what it could not read', async ({ page }) => {
  await serve(page, { user: 'investor', signupOpen: false, accounts: [{}] })
  const { detail } = stockReport()
  const empty = Object.fromEntries(Object.keys(detail.body.lines).map((key) => [key, []]))
  const bare = { ...detail, sources: [], checks: [], facts: { ...detail.facts, price: null, market: null, technical: null, intraday: null, finance: null, peers: null, supply: null, themes: null, disclosures: null, strategy: null, trades: null, past: null }, body: { ...detail.body, conclusion: '가나전자의 저장된 일봉이 모자라 가격을 확인하지 못했다.', signals: { for: [], against: [] }, lines: empty, limits: ['저장된 일봉이 모자라 가격과 추세를 계산하지 못했다.'] } }
  await page.route('**/api/reports**', (route) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(bare) }))
  await page.goto('/#/stockReport?report=11')
  const report = page.locator('main[data-screen="stockReport"]')
  await expect(report.getByRole('heading', { level: 1 })).toHaveText(detail.title)
  await expect(report.locator('.stock-verdict')).toContainText('가격을 확인하지 못했다')
  await report.getByRole('button', { name: '분석 본문', exact: true }).click()
  await expect(report.locator('.sr-part')).toHaveCount(0)
  await expect(report.locator('.sr-foot')).toContainText('저장된 일봉이 모자라')
})

test('watch: list omits the report column and opens or makes the stock report from the stock detail', async ({ page }) => {
  const item = { memo: null, registered_price_krw: 70000, held: false, price_krw: 74100 }
  await serve(page, { user: 'investor', signupOpen: false, accounts: [{}], groups: [{ group_id: '1', name: '반도체', items: [{ symbol: '000001', name: '가나전자', ...item }, { symbol: '000002', name: '다라테크', ...item }] }] })
  await page.route('**/api/stocks/*/daily-prices*', (route) => route.fulfill({ json: { symbol: '000001', name: '가나전자', market: 'KOSPI', trading_status: 'normal', days: [] } }))
  const { row, detail } = stockReport()
  const asked: unknown[] = []
  await page.route('**/api/reports**', (route) => {
    const request = route.request()
    const json = (status: number, payload: unknown) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(payload) })
    if (request.method() === 'POST') return asked.push(request.postDataJSON()), json(202, { ...detail, report_id: '12' })
    if (new URL(request.url()).pathname.endsWith('/reports')) return json(200, { reports: [row] })
    return json(200, detail)
  })
  await page.goto('/#/watch?group=1')
  const main = page.locator('main[data-screen="watch"]')
  // The watchlist table compares stock metrics only; AI reports live inside the stock detail header.
  await expect(main.getByRole('columnheader', { name: 'AI 리포트' })).toHaveCount(0)
  await expect(main.getByRole('button', { name: '다라테크 리포트 만들기' })).toHaveCount(0)
  await main.getByRole('link', { name: '가나전자 관심종목 상세' }).click()
  await main.getByRole('link', { name: /분석 리포트 열기/ }).click()
  await expect(page).toHaveURL(/#\/stockReport\?.*report=11/)
  await page.locator('.back-button').click()
  await expect(page).toHaveURL(/#\/watch\?group=1/)
  await page.goto('/#/watch?group=1&stock=000002')
  await main.getByRole('button', { name: 'AI 종목 분석' }).click()
  await expect(page).toHaveURL(/#\/stockReport\?.*report=12/)
  expect(asked).toEqual([{ kind: 'stock', symbol: '000002' }])
})

test('strategies: the head of the list sits in a card, where the first thing of every other list starts', async ({ page }) => {
  await serve(page, { user: 'investor', signupOpen: false, accounts: [{}] })
  await page.goto('/#/strategies')
  const main = page.locator('main[data-screen="strategies"]')
  const head = main.locator('section.card', { has: page.getByRole('heading', { level: 2, name: '전략 후보', exact: true }) })
  const bar = head.getByRole('search', { name: '전략 조회' })
  const size = page.viewportSize()!
  for (const width of [360, 390, 768, 1241]) {
    await page.setViewportSize({ width, height: size.height })
    await expect(head.getByRole('navigation', { name: '관련 연구' }).getByRole('link')).toHaveCount(2)
    await expect(head.getByRole('button', { name: '조회', exact: true })).toHaveCount(0)
    const heading = (await head.getByRole('heading').boundingBox())!
    const search = (await bar.getByRole('searchbox').boundingBox())!
    const select = (await bar.getByLabel('구분').boundingBox())!
    const create = (await bar.getByRole('link', { name: '전략 만들기' }).boundingBox())!
    expect(heading.y + heading.height).toBeLessThan(search.y)
    expect(Math.abs(search.y - select.y)).toBeLessThanOrEqual(1)
    if (width >= 768) expect(Math.abs(search.y + search.height - create.y - create.height)).toBeLessThanOrEqual(1)
    expect(await head.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true)
  }
  await page.setViewportSize(size)
  await page.goto('/#/factors')
  await expect(page.locator('main[data-screen="factors"]')).not.toContainText('전략의 조건에 쓰는 값입니다')
})

test('reports: a report is laid out for a phone, a tablet and a desktop', async ({ page }, info) => {
  test.skip(info.project.name !== 'live-desktop', 'the test sets the three widths itself')
  await serve(page, { user: 'investor', signupOpen: false, accounts: [{}] })
  const facts = {
    week: { start: '2026-11-23', end: '2026-11-27', until: '2026-11-27', label: '11월 4주', complete: true },
    goal: { return_pct: 2.4, goal_pct: 3, reached: false, gap_pct: -0.6, profit_krw: 48200, base_equity_krw: 2008000, net_transfer_krw: 0, days: [{ date: '2026-11-23', profit_krw: 9000 }, { date: '2026-11-24', profit_krw: -4000 }] },
    weeks: { rows: [1.1, 2.4].map((return_pct, n) => ({ start: '2026-11-' + (16 + n * 7), label: n + '주', return_pct })), measured: 2, positive: 2, reached: 0 },
    market: { themes: [{ date: '2026-11-23', name: '반도체' }], indices: [{ key: 'kospi', name: '코스피', change: 2, as_of: '2026-11-27' }], investors: null, tiles: null, theme_ranks: { up: [{ name: '반도체', change_pct: 4.2, stocks: '' }], down: [] } },
    holdings: [{ symbol: '005930', name: '삼성전자', value_krw: 900000, pnl_krw: -53000, change_pct: -1.2, new: false }],
    movers: [], trades: { count: 1, wins: 1, losses: 0, results: [true], win_rate_pct: 100, payoff: null, pnl_krw: 20000, auto_pnl_krw: 20000, personal_pnl_krw: 0, best: null, worst: null, days: [],
      rows: [{ name: '삼성전자', date: '2026-11-23', return_pct: 4.1, pnl_krw: 20000 }] },
    plans: { total: 0, bought: 0, open: 0, missed_line: 0, chased: 0, other: 0, exits: {}, account_stops: 0, watcher_stalls: 0 },
    journal: [], next: { start: '2026-11-30', schedule: [], night_futures_pct: null, carry: null },
  }
  const titles = { goal: '목표에 0.6%p 모자란 한 주', weeks: '2주 가운데 2주가 플러스', market: '주도 테마는 반도체', movers: '반도체 상승', trades: '1승 0패', next: '다음 주에 정해진 만기일이 없습니다' }
  await page.route('**/api/reports**', (route) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ report_id: '7', kind: 'weekly', symbol: null, period_start: '2026-11-23', period_end: '2026-11-27',
    title: titles.goal, status: 'done', created_at: '2026-11-30T02:59:00Z', finished_at: '2026-11-30T03:00:00Z', facts, body: { titles }, sources: null, checks: null, warnings: [], writer: 'rule', ai_model: null, error: null }) }))
  await page.goto('/#/weekly?report=7')
  const report = page.locator('main[data-screen="weekly"]')
  await report.getByRole('button', { name: '분석 본문', exact: true }).click()
  await expect(report.locator('#weekly-result')).toContainText('같은 기간의 계좌와 코스피 기록을 확인할 수 없어')
  await expect(report.locator('.wb-intro')).toContainText('이전 리포트에는 대표 종목별 자동매수 대조 기록이 없습니다')
  await expect(report.locator('.wb-intro')).not.toContainText('코스피보다')
  await expect(report.locator('#weekly-market figure')).toHaveCount(0)
  for (const width of [360, 390, 820, 1440]) {
    await page.setViewportSize({ width, height: 900 })
    await expect(report.locator('.wb-chapter > h2')).toHaveCount(5)
    const chart = report.locator('.wb-spread figure').first()
    const rect = await chart.boundingBox()
    expect(rect!.width).toBeLessThanOrEqual(520)
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth)).toBe(true)
  }
  await page.goto('/#/weekly?report=7&tab=next')
  await expect(report.getByRole('heading', { name: '다음 주 확인할 일' })).toBeInViewport()
})

test('outside services: Claude Code on the server is connected by one check, without a key, and is then chosen as the AI', async ({ page }) => {
  const state: { [key: string]: unknown } = { user: 'investor', signupOpen: false, accounts: [] }
  await serve(page, state)
  await page.goto('/#/services')
  const main = page.locator('main[data-screen="services"]')
  const table = main.getByRole('table', { name: '외부 서비스' })
  const claude = table.getByRole('row').filter({ hasText: 'Claude Code' })
  const codex = table.getByRole('row').filter({ hasText: 'Codex' })
  await expect(claude.locator('.badge')).toHaveText('확인 전')
  await expect(codex.locator('.badge')).toHaveText('설치 안 됨')
  // An agent has no key to enter, and one that is not installed can not be checked.
  await expect(claude.getByRole('button', { name: /키 입력/ })).toHaveCount(0)
  await expect(codex.getByRole('button', { name: 'Codex 연결 확인' })).toBeDisabled()
  await expect(main.locator('select').first().locator('option')).not.toContainText(['Claude Code'])
  await claude.getByRole('button', { name: 'Claude Code 연결 확인' }).click()
  await expect(main.getByRole('status').filter({ hasText: 'Claude Code가 답했습니다' })).toBeVisible()
  await expect(claude.locator('.badge')).toHaveText('연결됨')
  await main.locator('select').first().selectOption('claude_code')
  await main.locator('select').nth(1).selectOption('sonnet')
  await main.getByRole('button', { name: '저장' }).click()
  await expect(main.locator('#ai-title .badge, h2 .badge').filter({ hasText: 'Claude Code, sonnet' })).toBeVisible()
  expect(state.ai).toEqual({ provider: 'claude_code', model: 'sonnet' })
  // Disconnecting says the login on the server stays.
  await claude.getByRole('button', { name: 'Claude Code 연결 해제' }).click()
  await expect(page.getByRole('dialog')).toContainText('서버의 로그인은 그대로 남습니다')
  await page.getByRole('dialog').getByRole('button', { name: '해제' }).click()
  await expect(claude.locator('.badge')).toHaveText('확인 전')
  await oneLine(table)
})

test('number inputs: a number is shown with commas while it is typed, and sent without them', async ({ page }) => {
  const state: { [key: string]: unknown } = { user: 'investor', signupOpen: false, accounts: [{}] }
  await serve(page, state)
  const sent: Record<string, unknown>[] = []
  page.on('request', (r) => r.method() !== 'GET' && r.postData() && sent.push(r.postDataJSON()))
  await page.goto('/#/backtests')
  await page.getByRole('button', { name: '새 백테스트' }).click()
  await page.locator('summary').filter({ hasText: '자금과 보유 한도' }).click()
  const budget = page.locator('main').getByLabel('예산 (원)')
  await budget.fill('')
  await budget.pressSequentially('25000000')
  await expect(budget).toHaveValue('25,000,000')
  // Deleting a digit regroups what is left.
  await budget.press('Backspace')
  await expect(budget).toHaveValue('2,500,000')
  // A pasted number with commas is the same number.
  await budget.fill('1,234,567')
  await expect(budget).toHaveValue('1,234,567')
  // The weekly goal is a small number with decimals: its digits after the dot are kept as typed.
  await page.goto('/#/goal')
  const goal = page.locator('main').getByLabel('목표 수익률 (%)')
  await goal.fill('')
  await goal.pressSequentially('3.50')
  await expect(goal).toHaveValue('3.50')
  await page.locator('main').getByRole('button', { name: '저장' }).click()
  await expect.poll(() => sent.some((body) => body.weekly_goal_pct === 3.5)).toBe(true)
})

test('a strategy the investor built is deleted from its detail after a question that names what goes with it, and a refusal is said in the dialog', async ({ page }) => {
  const run = { run_id: '1', version_id: '1', strategy_key: 'composed:1', strategy_name: '신고가 근처 상승 추세', version_no: 1, purpose: 'research', status: 'succeeded', progress_pct: 100, error: null, start_date: '2025-11-30', end_date: '2026-11-27',
    universe: { kind: 'watch_group', name: '반도체 대형', symbol_count: 1 }, supply_filter: false, account: { budget_krw: 1000000, max_order_krw: 300000, max_positions: 2 }, criteria: {},
    metrics: { trades: 12, return_pct: 1.4, profit_factor: 1.2, max_drawdown_pct: 3 }, verdict: 'failed', verdict_detail: [], created_at: '2026-11-26T01:00:00Z', fixed: true }
  const state: Record<string, any> = { user: 'investor', signupOpen: false, accounts: [], builtFirst: true, backtests: [run], deleteRefused: 'strategy_assigned',
    versions: [{ version_id: '1', version_no: 1, status: 'untested', note: '처음 만든 조합', params: { rules: 'cond.trend_up', high_days: 20, hold_days: 0, exit_time: '15:20' }, created_at: '2026-11-20T00:00:00Z' }] }
  await serve(page, state)
  // A strategy of the server's code has no delete button.
  await page.goto('/#/strategy?strategy=2')
  const detail = page.locator('main[data-screen="strategy"]')
  await expect(detail.getByRole('heading', { level: 2, name: '예시 고가 돌파' })).toBeVisible()
  await expect(detail.getByRole('button', { name: /전략 삭제/ })).toHaveCount(0)
  await page.goto('/#/strategy?strategy=1')
  const open = detail.getByRole('button', { name: '신고가 근처 상승 추세 전략 삭제' })
  // The delete button sits by the name, not in the row of the positive button, and that row keeps one height.
  const hero = detail.getByRole('region', { name: '신고가 근처 상승 추세', exact: true })
  const positive = hero.getByRole('link', { name: '이 버전으로 백테스트' })
  expect((await open.boundingBox())!.y + (await open.boundingBox())!.height).toBeLessThanOrEqual((await positive.boundingBox())!.y)
  expect(Math.round((await positive.boundingBox())!.height)).toBe(Math.round((await hero.getByLabel('버전', { exact: true }).boundingBox())!.height))
  await open.click()
  const dialog = page.getByRole('dialog', { name: '신고가 근처 상승 추세 전략 삭제' })
  await expect(dialog).toContainText('이 전략의 버전 1개와 백테스트 실행 1건, 그 거래 기록을 함께 삭제합니다. 되돌릴 수 없습니다.')
  await expect(dialog.getByRole('button', { name: '취소' })).toBeFocused()
  // The destructive button is the last of its row, and both buttons have one height.
  const [cancel, confirm] = [await dialog.getByRole('button', { name: '취소' }).boundingBox(), await dialog.getByRole('button', { name: '전략 삭제' }).boundingBox()]
  expect(confirm!.x).toBeGreaterThan(cancel!.x)
  expect(Math.round(confirm!.height)).toBe(Math.round(cancel!.height))
  if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + '/strategy-delete-' + test.info().project.name + '.png' })
  // Cancel changes nothing and the focus returns to the button.
  await dialog.getByRole('button', { name: '취소' }).click()
  await expect(dialog).toBeHidden()
  await expect(open).toBeFocused()
  expect(state.deletedStrategy).toBeUndefined()
  // A strategy with an assignment is refused, and the dialog says what to do.
  await open.click()
  await dialog.getByRole('button', { name: '전략 삭제' }).click()
  await expect(dialog.getByRole('alert')).toHaveText('배정이 있는 전략은 지울 수 없습니다. 전략 배정에서 이 전략의 배정을 먼저 삭제하세요.')
  await expect(dialog).toBeVisible()
  state.deleteRefused = null
  await dialog.getByRole('button', { name: '전략 삭제' }).click()
  // The list opens without the strategy.
  await expect(page).toHaveURL(/#\/strategies$/)
  const list = page.locator('main[data-screen="strategies"]')
  await expect(list.getByRole('link', { name: '예시 고가 돌파', exact: true })).toBeVisible()
  await expect(list.getByRole('link', { name: '신고가 근처 상승 추세', exact: true })).toHaveCount(0)
  expect(state.deletedStrategy).toBe('1')
})

test('backtest comparison: two finished runs are ticked in the list, laid side by side with their differences marked, and narrowed to what differs', async ({ page }) => {
  const base = { or_minutes: 30, volume_basis: 'day', ratio: 1.5, chase_pct: 1, entry_until: '11:00', atr_days: 14, stop_atr_mult: 1, stop_min: 1.5, stop_max: 6, trail_atr_mult: 0.75, trail_min: 1, trail_max: 6, hold_days: 0, exit_time: '15:20', risk_pct: 1 }
  const run = (id: string, version: number, status: string, budget: number, params: Record<string, unknown>, metrics: Record<string, unknown> | null) => ({ run_id: id, version_id: String(version), strategy_key: 'example_range', strategy_name: '예시 시초 돌파', version_no: version,
    purpose: 'research', status, progress_pct: status === 'succeeded' ? 100 : 40, error: null, start_date: '2025-11-30', end_date: '2026-11-27', universe: { kind: 'watch_group', name: '반도체 대형', symbol_count: 1 }, supply_filter: false,
    account: { budget_krw: budget, max_order_krw: 300000, max_positions: 2 }, criteria: { min_trades: 30, min_return_pct: 0, min_profit_factor: 1.1, max_drawdown_pct: 10 }, metrics, verdict: metrics ? (id === '2' ? 'passed' : 'failed') : null, verdict_detail: [],
    created_at: '2026-11-2' + id + 'T01:00:00Z', fixed: true, params })
  const state: Record<string, any> = { user: 'investor', signupOpen: false, accounts: [], backtests: [
    run('1', 1, 'succeeded', 1000000, base, { trades: 41, trading_days: 200, return_pct: -2.4, net_pnl_krw: -24000, win_rate_pct: 39.02, profit_factor: 0.8, max_drawdown_pct: 6.5 }),
    run('2', 2, 'succeeded', 2000000, { ...base, ratio: 2, entry_until: '13:00' }, { trades: 35, trading_days: 200, return_pct: 3.1, net_pnl_krw: 62000, win_rate_pct: 48.57, profit_factor: 1.3, max_drawdown_pct: 4 }),
    run('3', 2, 'running', 1000000, base, null),
    run('4', 1, 'succeeded', 1000000, base, { trades: 41, trading_days: 200, return_pct: -2.4, net_pnl_krw: -24000, win_rate_pct: 39.02, profit_factor: 0.8, max_drawdown_pct: 6.5 })] }
  await serve(page, state)
  await page.goto('/#/backtests')
  const main = page.locator('main[data-screen="backtests"]')
  const list = main.getByRole('table', { name: '백테스트 실행 기록' })
  const initialSize = page.viewportSize()!
  for (const width of test.info().project.name === 'live-mobile' ? [390] : [768, 1440]) {
    await page.setViewportSize({ width, height: width === 390 ? 844 : 900 })
    await expect(list).toBeVisible()
    const firstRow = await list.locator('tbody tr').first().boundingBox()
    const wrap = list.locator('..')
    expect(await wrap.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1)
    if (process.env.SHOTS) {
      console.info('실행 기록 첫 행', width, Math.round(firstRow!.y))
      await page.screenshot({ path: process.env.SHOTS + '/기록-' + width + '.png' })
    }
    expect.soft(firstRow!.y + firstRow!.height).toBeLessThan(page.viewportSize()!.height)
  }
  await page.setViewportSize(initialSize)
  const compareButton = main.getByRole('button', { name: '두 실행 비교' })
  await expect(list.locator('tbody tr')).toHaveCount(4)
  // Nothing is compared until two runs are ticked. A run that has not ended has no tick.
  await expect(compareButton).toBeDisabled()
  await expect(main).toContainText('끝난 실행 2건을 골라 비교합니다.')
  await expect(list.getByRole('checkbox')).toHaveCount(3)
  await list.getByRole('checkbox', { name: '예시 시초 돌파 v2 2번 실행을 비교에 넣기' }).check()
  await expect(main).toContainText('비교할 실행을 1건 더 고르세요.')
  await expect(page).toHaveURL(/#\/backtests$/)
  await list.getByRole('checkbox', { name: '예시 시초 돌파 v1 1번 실행을 비교에 넣기' }).check()
  // A third can not be ticked, and the rows stay one line with the tick column.
  await expect(list.getByRole('checkbox', { name: /4번 실행을 비교에 넣기/ })).toBeDisabled()
  await oneLine(list)
  // Compare and New Backtest sit together in one right-aligned header row on desktop.
  const [title, button, newButton] = [
    await main.getByRole('heading', { name: '실행 기록' }).boundingBox(),
    await compareButton.boundingBox(),
    await main.getByRole('button', { name: '새 백테스트' }).boundingBox(),
  ]
  if (test.info().project.name !== 'live-mobile') expect(button!.x).toBeGreaterThan(title!.x + title!.width)
  expect(Math.abs(button!.y - newButton!.y)).toBeLessThanOrEqual(2)
  expect(button!.x + button!.width).toBeLessThan(newButton!.x)
  if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + '/compare-pick-' + test.info().project.name + '.png', fullPage: true })
  await compareButton.click()
  // The earlier run is A whatever the order of the ticks, and the address holds both.
  await expect(page).toHaveURL(/#\/backtests\?compare=1,2$/)
  const head = main.getByRole('region', { name: '백테스트 비교' })
  await expect(head.getByRole('link', { name: 'A 실행 결과: 예시 시초 돌파 v1' })).toHaveAttribute('href', '#/backtests?run=1')
  await expect(head.getByRole('link', { name: 'B 실행 결과: 예시 시초 돌파 v2' })).toHaveAttribute('href', '#/backtests?run=2')
  await expect(head).toContainText('차이는 B의 값에서 A의 값을 뺀 것입니다.')
  const metrics = main.getByRole('table', { name: '두 실행의 지표' })
  const cellsOf = (table: import('@playwright/test').Locator, label: string) => table.getByRole('row').filter({ has: page.getByRole('cell', { name: label, exact: true }) }).locator('td > .cell')
  await expect(cellsOf(metrics, '수익률')).toHaveText(['수익률', '-2.40%', '+3.10%', '+5.50%p'])
  await expect(cellsOf(metrics, '순손익')).toHaveText(['순손익', '-24,000원', '62,000원', '+86,000원'])
  await expect(cellsOf(metrics, '거래')).toHaveText(['거래', '41건', '35건', '-6건'])
  await expect(cellsOf(metrics, '최대 낙폭')).toHaveText(['최대 낙폭', '6.5%', '4%', '-2.50%p'])
  await expect(cellsOf(metrics, '판정')).toHaveText(['판정', '미달', '통과', '다름'])
  await oneLine(metrics)
  // A line that differs is marked three ways: the row, the bold value of B, and the difference in words or numbers.
  const settings = main.getByRole('table', { name: '두 실행의 조건과 버전의 값' })
  const budget = settings.getByRole('row').filter({ hasText: '예산' })
  await expect(budget).toContainText('+1,000,000원')
  await expect(budget).toHaveClass(/row-diff/)
  await expect(budget.locator('strong')).toHaveText('2,000,000원')
  const comparisonPage = main.getByRole('navigation', { name: '두 실행의 조건과 버전의 값 페이지 이동' })
  await comparisonPage.getByRole('button', { name: '2페이지', exact: true }).click()
  await expect(settings.getByRole('row').filter({ hasText: '예시 배수' })).toContainText('+0.50')
  await expect(settings.getByRole('row').filter({ hasText: '진입 마감 시각' })).toContainText('다름')
  const same = settings.getByRole('row').filter({ hasText: '추격 상한' })
  await expect(same).toContainText('같음')
  await expect(same).not.toHaveClass(/row-diff/)
  await oneLine(settings)
  await comparisonPage.getByRole('button', { name: '1페이지', exact: true }).click()
  // The difference stays on the screen: no table is wider than its card, on a phone either.
  for (const table of [metrics, settings]) expect(await table.evaluate((el) => el.parentElement!.scrollWidth - el.parentElement!.clientWidth)).toBeLessThanOrEqual(1)
  // No number is cut. A phone leaves the difference column of the long list out and keeps the row's mark and the bold value.
  for (const cell of await budget.locator('td:visible').all()) expect(await cell.evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1)
  expect(await budget.locator('td:visible').count()).toBe(test.info().project.name.includes('mobile') ? 3 : 5)
  for (const cell of await cellsOf(metrics, '순손익').all()) expect(await cell.evaluate((el) => el.parentElement!.scrollWidth - el.parentElement!.clientWidth)).toBeLessThanOrEqual(1)
  if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + '/compare-' + test.info().project.name + '.png', fullPage: true })
  // The filter narrows the lines to what differs: the version, the budget and the two numbers of the version.
  const filter = main.getByRole('form', { name: '항목 조회' })
  const narrow = async () => {
    await filter.getByLabel('보이는 항목').selectOption('diff')
    await filter.getByRole('button', { name: '조회' }).click()
  }
  await expect(filter.locator('option').last()).toHaveText('다른 항목 4개')
  await narrow()
  await expect(settings.locator('tbody tr')).toHaveCount(4)
  await expect(settings.locator('tbody tr.row-diff')).toHaveCount(4)
  // A reload keeps the comparison, and the list is one link away.
  await page.reload()
  await expect(cellsOf(metrics, '수익률')).toHaveText(['수익률', '-2.40%', '+3.10%', '+5.50%p'])
  // Two runs with the same conditions say so when narrowed.
  await page.goto('/#/backtests?compare=4,1')
  await expect(head.getByRole('link', { name: /^A 실행 결과/ })).toHaveAttribute('href', '#/backtests?run=1')
  await expect(metrics.locator('tbody tr.row-diff')).toHaveCount(0)
  await narrow()
  await expect(main).toContainText('두 실행의 조건과 버전의 값이 모두 같습니다.')
  // A run that has not ended, one that does not exist and a single run are refused with the way back.
  await page.goto('/#/backtests?compare=1,3')
  await expect(main.getByRole('alert')).toHaveText('끝난 실행만 비교할 수 있습니다. 실행이 끝난 뒤 다시 고르세요.')
  await page.goto('/#/backtests?compare=1')
  await expect(main.getByRole('alert')).toHaveText('비교할 실행 2건을 실행 기록에서 고르세요.')
  await main.getByRole('link', { name: '실행 기록' }).click()
  await expect(page).toHaveURL(/#\/backtests$/)
  // A result leads to the comparison with itself ticked.
  await page.goto('/#/backtests?run=2')
  await main.getByRole('link', { name: '다른 실행과 비교' }).click()
  await expect(page).toHaveURL(/#\/backtests\?pick=2$/)
  await expect(list.getByRole('checkbox', { name: /2번 실행을 비교에 넣기/ })).toBeChecked()
  await expect(compareButton).toBeDisabled()
})

test('written notes: a round and a day are explained on request, the journal gets its questions, and each is kept and read back', async ({ page }) => {
  const state: Record<string, any> = { user: 'investor', signupOpen: false, accounts: [{}], journal: { status: 'saved', memo: '돌파를 보고 샀다', next_action: '손절 먼저', stock_notes: {}, updated_at: '2026-11-03T09:00:00Z' } }
  await serve(page, state)
  // The round: nothing is written until it is asked for. The button is at the right end of the card's head.
  await page.goto('/#/decision?run=31')
  const round = page.locator('main[data-screen="decision"]').getByRole('region', { name: '회차 설명' })
  await expect(round).toContainText('설명은 글일 뿐이고 주문과 계획을 바꾸지 않습니다.')
  const make = round.getByRole('button', { name: '설명 만들기' })
  const head = (await round.locator('.list-head').boundingBox())!
  const button = (await make.boundingBox())!
  expect(Math.abs(head.x + head.width - (button.x + button.width))).toBeLessThanOrEqual(1)
  await make.click()
  await expect(round.getByRole('list', { name: '회차 설명' }).getByRole('listitem')).toHaveText(['예시 추세 v10 전략이 2026-11-30에 삼성전자 종목의 계획을 만들었다.', '09:21에 가격이 넘어야 할 선 10,200원을 넘어 진입 신호가 났다.'])
  await expect(round).toContainText('규칙이 씀, 2026.11.30 11:30')
  await expect(round.getByRole('button', { name: '다시 만들기' })).toBeVisible()
  await page.reload()
  await expect(round.getByRole('listitem')).toHaveCount(2)
  // The day: chosen beside the button, both the same height. A day with nothing says so and keeps the button.
  await page.goto('/#/log')
  const dayNote = page.locator('main[data-screen="log"]').getByRole('region', { name: '하루 설명' })
  const picker = dayNote.getByLabel('설명할 날')
  await expect(picker).toHaveValue('2026-11-30')
  expect((await picker.boundingBox())!.height).toBe((await dayNote.getByRole('button', { name: '설명 만들기' }).boundingBox())!.height)
  await picker.selectOption('2026-11-29')
  await dayNote.getByRole('button', { name: '설명 만들기' }).click()
  await expect(dayNote.getByRole('alert')).toHaveText('이 날에는 만든 회차도 계획이 되지 않은 후보도 없어 설명할 것이 없습니다.')
  await picker.selectOption('2026-11-30')
  await expect(dayNote.getByRole('alert')).toHaveCount(0)
  state.noteWriter = 'ai'
  state.noteWarnings = ['ai_number:3']
  await dayNote.getByRole('button', { name: '설명 만들기' }).click()
  await expect(dayNote.getByRole('listitem')).toHaveText(['2026-11-30에 계획 2건이 만들어졌다. 1건에서 진입 신호가 났고 1건을 샀다.', '1건은 진입 신호 없이 마감했다.'])
  await expect(dayNote).toContainText('AI가 씀 (claude-sonnet)')
  await expect(dayNote.getByRole('status')).toHaveText('AI가 쓴 글 가운데 받지 않은 숫자가 든 1줄을 버렸습니다.')
  // The journal: three questions under the day's journal, and the place to answer them is named.
  state.noteWriter = 'rule'
  state.noteWarnings = []
  await page.goto('/#/journal/2026-11-03')
  const questions = page.locator('main.live-journal').getByRole('region', { name: '복기 질문' })
  await questions.getByRole('button', { name: '복기 질문 만들기' }).click()
  await expect(questions.getByRole('listitem')).toHaveCount(3)
  await expect(questions.getByRole('listitem').first()).toContainText('삼성전자 종목은 +0.49%로 끝났다.')
  await expect(questions).toContainText('답은 아래 사후 복기에 남깁니다.')
  if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + '/journal-questions-' + test.info().project.name + '.png', fullPage: true })
  // A viewer can read a note and is told why one can not be made.
  state.viewer = true
  await page.reload()
  await expect(questions.getByRole('listitem')).toHaveCount(3)
  await questions.getByRole('button', { name: '다시 만들기' }).click()
  await expect(questions.getByRole('alert')).toHaveText('조회 전용 계정은 값을 바꾸거나 증권사에 요청을 보낼 수 없습니다.')
})

test('rounds: candidates that got no plan are listed under the rounds with their reason, narrowed by reason, and read a page at a time', async ({ page }) => {
  const skip = (id: number, symbol: string, name: string, reason: string, extra: Record<string, unknown> = {}) => ({ skip_id: String(id), trade_date: '2026-11-30', account_id: '7', account_alias: '한투 계좌', assignment_id: '1', symbol, name,
    strategy_name: '예시 추세', version_no: 10, reason, line_krw: null, limit: null, noted_at: '2026-11-30T00:05:00Z', ...extra })
  const far = Array.from({ length: 100 }, (_, n) => skip(100 + n, String(100000 + n), '후보' + (n + 1), 'not_near', { line_krw: 12300 + n }))
  const state: { [key: string]: unknown } = { user: 'investor', signupOpen: false, accounts: [], skips: [
    skip(1, '023440', '제이스코홀딩스', 'restricted'), skip(2, '035420', 'NAVER', 'no_history'), skip(3, '000660', 'SK하이닉스', 'held'), skip(4, '005380', '현대차', 'over_limit', { limit: 30 }), ...far] }
  await serve(page, state)
  await page.goto('/#/log')
  const main = page.locator('main[data-screen="log"]')
  // The rounds stay as they were, and the stocks that got no round are a list of their own under them.
  await expect(main.getByRole('table', { name: '회차 실행 이력' }).locator('tbody tr')).toHaveCount(2)
  const card = main.getByRole('region', { name: '계획이 되지 않은 후보' })
  await expect(card.locator('.list-head > small')).toHaveText('104종목')
  const table = card.getByRole('table', { name: '계획이 되지 않은 후보' })
  await expect(table.locator('tbody tr')).toHaveCount(10)
  // The list asks for the same days as the rounds.
  expect(state.skipAsked).toBe('start=2026-11-24&end=2026-11-30&limit=2000')
  await expect(table.getByRole('row').filter({ hasText: '제이스코홀딩스' })).toContainText('거래 제한 종목')
  await expect(table.getByRole('row').filter({ hasText: 'NAVER' })).toContainText('일봉 부족')
  await expect(table.getByRole('row').filter({ hasText: 'SK하이닉스' })).toContainText('이미 보유 중')
  await expect(table.getByRole('row').filter({ hasText: '현대차' })).toContainText('감시 한도 초과 (30종목)')
  await expect(table.getByRole('row').filter({ hasText: '후보1' }).first()).toContainText('선 근처에 오지 않음')
  await expect(table.getByRole('row').filter({ has: page.getByText('후보1', { exact: true }) })).toContainText('12,300원')
  await oneLine(table)
  expect(await table.evaluate((el) => el.parentElement!.scrollWidth - el.parentElement!.clientWidth)).toBeLessThanOrEqual(1)
  if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + '/plan-skips-' + test.info().project.name + '.png', fullPage: true })
  const pager = card.getByRole('navigation', { name: '계획이 되지 않은 후보 페이지 이동' })
  await expect(pager.getByRole('button', { name: '이전 페이지' })).toBeDisabled()
  await expect(pager.getByRole('combobox')).toHaveCount(0)
  await pager.getByRole('button', { name: '2페이지', exact: true }).click()
  await expect(pager.locator('button[aria-current="page"]')).toHaveText('2')
  await pager.getByRole('button', { name: '다음 페이지' }).click()
  await expect(pager.locator('button[aria-current="page"]')).toHaveText('3')
  await pager.getByRole('button', { name: '11페이지', exact: true }).press('Enter')
  await expect(pager.locator('button[aria-current="page"]')).toHaveText('11')
  await expect(table.locator('tbody tr')).toHaveCount(4)
  await expect(pager.getByRole('button', { name: '다음 페이지' })).toBeDisabled()
  await pager.getByRole('button', { name: '이전 페이지' }).click()
  await expect(pager).toContainText('91–100 / 104건')
  // A reason narrows the rows when it is applied and says what it means.
  const filter = card.getByRole('form', { name: '후보 조회' })
  const narrow = async (reason: string) => {
    await filter.getByLabel('사유').selectOption({ label: reason })
    await filter.getByRole('button', { name: '조회' }).click()
  }
  await expect(filter.locator('option')).toHaveText(['전체 104종목', '거래 제한 종목 1종목', '일봉 부족 1종목', '이미 보유 중 1종목', '감시 한도 초과 1종목', '선 근처에 오지 않음 100종목'])
  await narrow('이미 보유 중 1종목')
  await expect(table.locator('tbody tr')).toHaveCount(1)
  await expect(card.locator('.list-head > small')).toHaveText('1종목')
  await expect(card).toContainText('계좌의 열린 회차가 이미 그 종목을 갖고 있어 두 번째 회차를 만들지 않았습니다.')
  await narrow('선 근처에 오지 않음 100종목')
  await expect(table.locator('tbody tr')).toHaveCount(10)
  await expect(pager).toContainText('1–10 / 100건')
  await narrow('전체 104종목')
  await expect(table.locator('tbody tr')).toHaveCount(10)
  // The period of the search bar applies to both lists. A day without candidates says so.
  await main.getByLabel('시작일').fill('2026-11-30')
  await main.getByRole('form', { name: '회차 조회' }).getByRole('button', { name: '조회' }).click()
  await expect(card).toContainText('이 기간에 계획이 되지 않은 후보가 없습니다.')
  await expect(card.locator('.list-head > small')).toHaveText('0종목')
  await expect(table).toHaveCount(0)
  expect(state.skipAsked).toBe('start=2026-11-30&end=2026-11-30&limit=2000')
  // A list that was cut at the server's limit says so.
  state.skipCap = 10
  await page.goto('/#/log?days=30')
  await expect(card).toContainText('최근 10종목만 불러왔습니다. 기간을 줄이면 나머지를 볼 수 있습니다.')
  await expect(table.locator('tbody tr')).toHaveCount(10)
  await expect(pager.locator('button[aria-current="page"]')).toHaveText('1')
  await expect(pager.getByRole('button', { name: '다음 페이지' })).toBeDisabled()
})

test('the plan log lays the fills of automatic orders beside the price the decision saw, by strategy version, and says why one can not be compared', async ({ page }) => {
  const fillOf = (id: number, extra: Record<string, unknown>) => ({ fill_id: String(id), order_id: String(100 + id), plan_id: '31', executed_at: '2026-11-30T00:22:10Z', account_alias: '한투 계좌', symbol: '005930', name: '삼성전자',
    purpose: 'entry', reason: null, strategy_name: '예시 추세', version_no: 10, limit_price_krw: 10260, granularity: 'order_total', missing: null, ...extra })
  const prices = [
    fillOf(3, { symbol: '000660', name: 'SK하이닉스', strategy_name: null, version_no: null, executed_at: '2026-11-30T02:00:00Z', expected_price_krw: null, fill_price_krw: 49900, fill_qty: 1, diff_krw: null, diff_pct: null, cost_krw: null, missing: 'no_expected_price' }),
    fillOf(2, { purpose: 'exit', reason: 'trail', executed_at: '2026-11-30T01:11:05Z', expected_price_krw: 10300, fill_price_krw: 10290, fill_qty: 9, diff_krw: 10, diff_pct: 0.097, cost_krw: 90 }),
    fillOf(1, { expected_price_krw: 10210, fill_price_krw: 10200, fill_qty: 9, diff_krw: -10, diff_pct: -0.098, cost_krw: -90 }),
  ]
  const state: Record<string, any> = { user: 'investor', signupOpen: false, accounts: [], prices }
  await serve(page, state)
  await page.goto('/#/log')
  const main = page.locator('main[data-screen="log"]')
  const card = main.getByRole('region', { name: '체결 가격 차이' })
  await expect(card.locator('.list-head small')).toHaveText('체결 3건, 가격을 비교한 체결 2건')
  await expect(card).toContainText('불리는 매수에서 더 비싸게 산 만큼, 매도에서 더 싸게 판 만큼이고 유리는 그 반대입니다.')
  const desktop = test.info().project.name.endsWith('desktop')
  // Each strategy version has its sum. A plan made by hand has no price to compare with.
  const versions = card.getByRole('table', { name: '전략 버전별 체결 가격 차이' })
  const version = versions.getByRole('row').filter({ hasText: '예시 추세 v10' })
  await expect(version).toContainText('0원')
  await expect(version).toContainText('0.00%')
  if (desktop) await expect(version).toContainText('18주')
  await expect(versions.getByRole('row').filter({ hasText: '직접 만든 계획' })).toContainText('비교 불가')
  // Each fill says its difference in words: bought cheaper than expected is 유리, sold cheaper is 불리.
  const fills = card.getByRole('table', { name: '체결별 가격 차이' })
  await expect(fills.getByRole('row')).toHaveCount(4)
  const bought = fills.getByRole('row').filter({ hasText: '09:22' })
  await expect(bought).toContainText('10,200원')
  await expect(bought).toContainText('유리 10원')
  if (desktop) await expect(bought).toContainText('진입 매수')
  if (desktop) await expect(bought).toContainText('10,210원')
  await expect(fills.getByRole('row').filter({ hasText: '10:11' })).toContainText('불리 10원')
  await expect(fills.getByRole('row').filter({ hasText: 'SK하이닉스' })).toContainText('비교 불가')
  await expect(card).toContainText('비교 불가 1건: 주문에 판단할 때의 가격이 남아 있지 않습니다.')
  await oneLine(versions)
  await oneLine(fills)
  if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + '/plan-prices-' + test.info().project.name + '.png', fullPage: true })
  // A fill opens the round that made the order, and the round leads back to the log.
  await fills.getByRole('link', { name: /삼성전자/ }).first().click()
  await expect(page).toHaveURL(/#\/decision\?.*run=31/)
  await page.goBack()
  // The section follows the period of the rounds. A day without fills says so.
  await main.getByLabel('시작일').fill('2026-11-30')
  await main.getByRole('button', { name: '조회' }).click()
  await expect(main.getByRole('region', { name: '체결 가격 차이' })).toContainText('이 기간에 자동 주문의 체결이 없습니다.')
})

test('one look across the screens: a record that is not there says so, the save button is last, links are underlined, a disabled button looks disabled, and fills stay on one line', async ({ page }) => {
  const state: Record<string, any> = { user: 'investor', signupOpen: false, accounts: [], versions: [], backtests: [] }
  await serve(page, state)
  // A round that is not there is not a server error.
  await page.goto('/#/decision?run=999')
  await expect(page.locator('main[data-screen="decision"]').getByRole('alert')).toHaveText('회차를 찾을 수 없습니다.')
  // A run that is not there: the list that loads after it does not wipe the message, and a link leads back.
  await page.route('**/api/backtests/999', (route) => route.fulfill({ status: 404, json: { code: 'backtest_not_found', field: null, retryable: false } }))
  await page.goto('/#/backtests?run=999')
  const missing = page.locator('main[data-screen="backtests"]')
  await page.waitForLoadState('networkidle')
  await expect(missing.getByRole('alert')).toHaveText('백테스트를 찾을 수 없습니다.')
  await missing.getByRole('link', { name: '실행 기록' }).click()
  await expect(missing.getByRole('alert')).toHaveCount(0)
  // The journal saves at the right end, like every other form.
  await page.goto('/#/journal/2026-11-04')
  const save = page.getByRole('button', { name: '저장', exact: true })
  const draft = page.getByRole('button', { name: '임시 저장' })
  expect((await save.boundingBox())!.x).toBeGreaterThan((await draft.boundingBox())!.x)
  // A link beside a title carries the underline of its text. A button that can not be used is faint.
  await page.goto('/#/monitor')
  const link = page.locator('main[data-screen="monitor"] .head-link').first()
  expect(await link.evaluate((e) => getComputedStyle(e).textDecorationColor === getComputedStyle(e).color)).toBe(true)
  await page.goto('/#/bar')
  await expect(page.getByRole('button', { name: '기본값으로 되돌리기' })).toHaveCSS('opacity', '0.45')
  // The fills of the order list: one line each, the date included, also with a long name and a large amount.
  const long = { fill_id: '21', order_id: '21', account_id: '1', account_alias: '키움 주계좌', executed_at: '2026-11-03T05:00:00Z', symbol: '100790', name: '미래에셋벤처투자', side: 'sell', source: 'personal', qty: 61, price_krw: 91200, amount_krw: 5565000, granularity: 'order_total', realized_pnl_krw: 0 }
  await page.route('**/api/fills?*', (route) => route.fulfill({ json: { total: 1, buy_amount_krw: 0, sell_amount_krw: 5565000, fills: [long], accounts: [] } }))
  await page.goto('/#/orders')
  const fills = page.getByRole('table', { name: '체결 내역' })
  const cell = fills.locator('tbody tr').first().locator('td').first()
  await expect(cell).toBeVisible()
  expect(await cell.evaluate((e) => { const range = document.createRange(); range.selectNodeContents(e); return new Set([...range.getClientRects()].map((r) => Math.round(r.bottom))).size })).toBe(1)
})

test('the order history says why StockPilot sold and what the sale earned, in the list and on the order', async ({ page }) => {
  await serve(page, { user: 'investor', signupOpen: false, accounts: [] })
  const why = '수익 보전 2단계, 평단 대비 +3%에 닿은 뒤 +1.5% 선 989,000원 아래로 내려옴, 보유의 50% 매도 (직접 산 주식)'
  const row = (id: string, side: string, source: string, realized: number | null, reason: string | null) => ({ fill_id: id, order_id: id, account_id: '1', account_alias: '키움 주계좌', executed_at: '2026-12-10T00:01:11Z',
    symbol: '009150', name: '삼성전기', side, source, qty: 4, price_krw: 991000, amount_krw: 3964000, granularity: 'order_total', realized_pnl_krw: realized, reason })
  await page.route('**/api/fills?*', (route) => route.fulfill({ json: { total: 2, buy_amount_krw: 3964000, sell_amount_krw: 3964000, fills: [row('31', 'sell', 'auto', 44000, why), row('30', 'buy', 'personal', null, null), { ...row('29', 'sell', 'auto', -1244000, why), name: '미래에셋벤처투자', amount_krw: 13964000 }], accounts: [] } }))
  await page.route('**/api/orders/31', (route) => route.fulfill({ json: {
    order_id: '31', account_alias: '키움 주계좌', symbol: '009150', name: '삼성전기', side: 'sell', source: 'auto', origin: 'stockpilot', channel: null, status: 'filled', ordered_at: '2026-12-10T00:01:11Z',
    order_price_krw: 972000, order_qty: 4, filled_qty: 4, avg_fill_price_krw: 991000, open_qty: 0, broker_order_no: '0000031',
    fills: [{ fill_id: '31', executed_at: '2026-12-10T00:01:11Z', qty: 4, price_krw: 991000, amount_krw: 3964000, granularity: 'order_total' }],
    realized: [], realized_pnl_krw: 44000, realized_by_day: false, reason: why, plan_id: '13' } }))
  await page.goto('/#/orders')
  const table = page.getByRole('table', { name: '체결 내역' })
  const [sale, buy] = [table.locator('tbody tr').nth(0), table.locator('tbody tr').nth(1)]
  await expect(sale).toContainText('+44,000원')
  // The new columns stay inside the card at every width.
  expect(await table.evaluate((t) => t.getBoundingClientRect().right <= t.parentElement!.getBoundingClientRect().right + 1)).toBe(true)
  if (page.viewportSize()!.width >= 1200) {
    // The reason is cut to keep the row on one line. The whole sentence is on hover.
    await expect(sale.getByTitle(why)).toBeVisible()
    await expect(buy).toContainText('직접 주문')
    expect(await sale.locator('td.reason .cell').evaluate((e) => e.getBoundingClientRect().height / parseFloat(getComputedStyle(e).lineHeight))).toBeLessThan(1.5)
  } else {
    await expect(table.getByRole('columnheader', { name: '이유' })).toBeHidden()
    // The profit is the last column a phone shows, and it is not cut at the edge.
    const fits = await table.evaluate((t) => [...t.querySelectorAll('td:nth-child(8)')].every((c) => c.getBoundingClientRect().right <= t.parentElement!.getBoundingClientRect().right + 1))
    expect(fits).toBe(true)
    await expect(table.locator('tbody tr').nth(2)).toContainText('-1,244,000원')
  }
  await sale.getByRole('link', { name: '삼성전기 체결 상세' }).click()
  const order = page.locator('main.orders')
  await expect(order.getByRole('heading', { level: 1 })).toHaveText('주문 상세')
  await expect(order.locator('.order-why')).toContainText('주문 이유' + why)
  await expect(order.getByRole('link', { name: '이 주문을 낸 매매 계획 보기' })).toHaveAttribute('href', '#/monitor?plan=13')
})

test('nothing is cut on a phone: the state of a halted stock, the delete of an assignment, the delete of a rule, and the example note', async ({ page }) => {
  const assignment = { assignment_id: '3', strategy_version_id: '1', strategy_key: 'example_range', strategy_name: '예시 시초 돌파', version_no: 10, version_status: 'passed', account_id: '7', account_alias: '한투 계좌', group_id: null, group_name: null, universe: 'bars_all',
    symbol_count: 1020, budget_krw: 2000000, budget_pct: null, budget_applied_krw: 2000000, max_positions: 3, plans_today: 0, enabled: true, candidates_today: 0 }
  const now = new Date().toISOString()
  const holder = { account_id: '1', account_alias: '키움 주계좌', broker: 'kiwoom', environment: 'real', account_number_masked: '••••5678', masked_key: '••••-key', connection_status: 'connected', verified_at: now, sync_status: 'succeeded', sync_error: null,
    last_successful_sync_at: now, as_of: now, cash_krw: '2400000', equity_krw: '17952100', buying_power_krw: '2350000',
    positions: [{ symbol: '005930', name: '삼성전자', position_qty: 81, sellable_qty: 81, avg_price_krw: '244327', price_krw: '192000', value_krw: '15552000', valuation_pnl_krw: '-4274894' },
      { symbol: '023440', name: '제이스코홀딩스', position_qty: 100, sellable_qty: 100, avg_price_krw: '1200', price_krw: '521', value_krw: '52100', valuation_pnl_krw: '-67900', trading_status: 'halted', is_managed: true, caution: null }] }
  await serve(page, { user: 'investor', signupOpen: false, accounts: [holder], versions: [{ version_id: '1', version_no: 10, status: 'passed', note: '', params: {} }],
    trading: { halted: true, watcher_seen_at: null, plans: [], assignments: [assignment], account: { account_id: '7', account_alias: '한투 계좌', broker: 'kis', connection_status: 'connected', orders_supported: true, auto_enabled: false,
      max_order_krw: '300000', max_order_pct: null, equity_krw: '10000000', max_order_applied_krw: '300000', daily_loss_limit_krw: null, stop: null } } })
  const inside = async (inner: import('@playwright/test').Locator, outer: import('@playwright/test').Locator) => {
    await expect(inner).toBeVisible()
    const [a, b] = [(await inner.boundingBox())!, (await outer.boundingBox())!]
    expect(a.x).toBeGreaterThanOrEqual(b.x - 1)
    expect(a.x + a.width).toBeLessThanOrEqual(b.x + b.width + 1)
  }
  await page.goto('/#/portfolio')
  const halted = page.getByRole('table', { name: '보유 종목' }).getByRole('row').filter({ hasText: '제이스코홀딩스' })
  await inside(halted.locator('.badge'), halted.locator('td').first())
  await page.goto('/#/assign')
  const main = page.locator('main[data-screen="assign"]')
  await inside(main.getByRole('button', { name: '배정 삭제 예시 시초 돌파' }), main.locator('.data-table-wrap', { has: page.getByRole('table', { name: '전략 배정' }) }))
  await page.goto('/#/combos')
  const rule = page.locator('.cond-row').first()
  const remove = rule.getByRole('button', { name: '진입 규칙 1 삭제' })
  await inside(remove, rule)
  const [end, row] = [(await remove.boundingBox())!, (await rule.boundingBox())!]
  if (test.info().project.name === 'live-mobile') expect(Math.abs(end.x + end.width - (row.x + row.width))).toBeLessThanOrEqual(1)
  // The example note lines up with the content below it.
  await page.goto('/#/market')
  const [note, body] = [(await page.locator('.demo-note').boundingBox())!, (await page.locator('main[data-screen="market"]').boundingBox())!]
  expect(Math.abs(note.x - body.x)).toBeLessThanOrEqual(1)
})

test('weekly reports with an incomplete account history show the measurement gap', async ({ page }) => {
  await serve(page, { user: 'investor', signupOpen: false, accounts: [{}] })
  await page.route('**/api/reports**', (route) => route.fulfill({ json: { report_id: '7', kind: 'weekly', symbol: null, period_start: '2026-11-23', period_end: '2026-11-27', title: '한 주', status: 'done', created_at: '2026-11-30T02:59:00Z', finished_at: '2026-11-30T03:00:00Z',
    facts: { week: { start: '2026-11-23', end: '2026-11-27', until: '2026-11-27', label: '11월 4주', complete: false }, goal: { return_pct: null, goal_pct: 3, reached: null, gap_pct: null, profit_krw: null, base_equity_krw: null, net_transfer_krw: null, days: [] },
      weeks: { rows: [{ return_pct: 2.4, start: '2026-11-23', label: '1주' }], measured: 1, positive: 1, reached: 0 }, market: { themes: [], indices: null, investors: null, tiles: null, theme_ranks: { up: [], down: [] } }, holdings: [], movers: [],
      trades: { count: 0, wins: 0, losses: 0, results: [], win_rate_pct: null, payoff: null, pnl_krw: 0, auto_pnl_krw: 0, personal_pnl_krw: 0, best: null, worst: null, days: [], rows: [] },
      plans: { total: 0, bought: 0, open: 0, missed_line: 0, chased: 0, other: 0, exits: {}, account_stops: 0, watcher_stalls: 0 }, journal: [], next: { start: '2026-11-30', schedule: [], night_futures_pct: null, carry: null } },
    body: { titles: { goal: 'a', weeks: 'b', market: 'c', movers: 'd', trades: 'e', next: 'f' } }, sources: null, checks: null, warnings: [], writer: 'rule', ai_model: null, error: null } }))
  await page.goto('/#/weekly?report=7')
  await page.locator('main[data-screen="weekly"]').getByRole('button', { name: '분석 본문', exact: true }).click()
  const intro = page.locator('main[data-screen="weekly"] .wb-intro')
  await expect(intro).toContainText('주중 집계')
  await expect(page.locator('#weekly-result')).toContainText('계좌 기록이 부족해 이번 주 수익률을 계산할 수 없습니다.')
  await expect(intro).not.toContainText('목표보다')
})

test('watch groups: on one column the groups are one picker, and the stocks of the open group are on the first screen', async ({ page }) => {
  const item = (n: number) => ({ symbol: String(100000 + n), name: '종목' + n, memo: null, registered_price_krw: 10000, held: false, price_krw: 10100 + n })
  const groups = Array.from({ length: 16 }, (_, n) => ({ group_id: String(n + 1), name: n === 1 ? '이름이 아주 길어서 휴대폰에서 잘리는 그룹' : '그룹' + (n + 1), items: Array.from({ length: n + 3 }, (_, i) => item(n * 100 + i)) }))
  groups[2].items.push(groups[0].items[0])
  await serve(page, { user: 'investor', signupOpen: false, accounts: [], groups })
  await page.goto('/#/watch')
  const main = page.locator('main[data-screen="watch"]')
  const picker = main.getByRole('combobox', { name: '관심 그룹' })
  const combined = main.getByRole('table', { name: '전체 종목' })
  await expect(combined.locator('tbody tr')).toHaveCount(10)
  await expect(picker.getByRole('option', { name: '전체 (168)' })).toBeAttached()
  const first = combined.locator('tbody tr').first()
  for (const width of [390, 768, 1024, 1440]) {
    await page.setViewportSize({ width, height: 844 })
    const head = main.getByRole('heading', { name: '관심종목 조회' })
    const add = main.getByRole('button', { name: '종목 추가' })
    await expect(first).toBeInViewport()
    const headBox = (await head.boundingBox())!
    const addBox = (await add.boundingBox())!
    expect(Math.abs(headBox.y + headBox.height / 2 - addBox.y - addBox.height / 2)).toBeLessThan(2)
    await expect(main.getByRole('button', { name: /삭제/ })).toHaveCount(0)
    expect(await main.locator('.data-table-wrap').evaluate(el => el.scrollWidth - el.clientWidth)).toBe(0)
  }
  await main.getByRole('button', { name: '17페이지', exact: true }).click()
  await expect(combined.locator('tbody tr')).toHaveCount(8)
  await picker.selectOption('2')
  await expect(page).toHaveURL(/#\/watch\?group=2$/)
  await expect(main.getByRole('table', { name: '이름이 아주 길어서 휴대폰에서 잘리는 그룹 종목' }).locator('tbody tr')).toHaveCount(4)
  await expect(main.locator('.grid-pagination')).toHaveCount(0)
  await page.goBack()
  await expect(picker).toHaveValue('')
  await main.getByRole('button', { name: '종목 추가' }).click()
  const dialog = page.getByRole('dialog', { name: '종목 추가', exact: true })
  await dialog.getByLabel('추가할 그룹').selectOption('1')
  await dialog.getByLabel('추가할 종목 검색').fill('하이닉스')
  await dialog.getByRole('checkbox', { name: /SK하이닉스/ }).check()
  await dialog.getByRole('button', { name: '1종목 추가' }).click()
  await expect(combined.locator('tbody tr')).toHaveCount(10)
  await expect(picker.getByRole('option', { name: '전체 (169)' })).toBeAttached()
  await picker.selectOption('1')
  await expect(main.getByRole('table', { name: '그룹1 종목' })).toContainText('SK하이닉스')
})

test('관심종목 목록에서 종목명과 코드로 즉시 검색하고 지울 수 있다', async ({ page }) => {
  const extra = Array.from({ length: 14 }, (_, i) => ({ symbol: String(200000 + i), name: '추가종목' + (i + 1), memo: null, registered_price_krw: 10000, held: false, price_krw: 10200 + i * 10 }))
  await serve(page, {
    user: 'investor', signupOpen: false, accounts: [], groups: [
      {
        group_id: '1', name: '핵심 종목', items: [
          { symbol: '078890', name: '가온그룹', memo: null, registered_price_krw: null, held: false, price_krw: 3675 },
          { symbol: '000500', name: '가온전선', memo: null, registered_price_krw: null, held: false, price_krw: 265500 },
          { symbol: '399720', name: '가온칩스', memo: null, registered_price_krw: 55600, held: false, price_krw: 35900 },
          { symbol: '037710', name: '광주신세계', memo: null, registered_price_krw: 49800, held: false, price_krw: 36300 },
          ...extra,
        ],
      },
    ],
  })
  await page.goto('/#/watch')
  const main = page.locator('main[data-screen="watch"]')
  const search = main.getByRole('searchbox', { name: '종목 검색' })
  const table = main.getByRole('table', { name: '전체 종목' })
  await expect(main.getByRole('heading', { name: '관심종목 조회' })).toBeVisible()
  await expect(search).toBeVisible()
  await expect(table.locator('tbody tr')).toHaveCount(10)
  if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + '/watch-unified-' + test.info().project.name + '.png', fullPage: true })
  // Name search narrows across pages immediately and shows match count.
  await search.fill('가온')
  await expect(table.locator('tbody tr')).toHaveCount(3)
  await expect(main.locator('.watch-search-summary')).toHaveText('검색 결과 3종목 전체 18종목 중')
  if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + '/watch-search-match-' + test.info().project.name + '.png', fullPage: true })
  // Code search finds exact symbol.
  await search.fill('037710')
  await expect(table.locator('tbody tr')).toHaveCount(1)
  await expect(table).toContainText('광주신세계')
  // Empty result offers a clear reset button.
  await search.fill('없는종목XYZ')
  await expect(main).toContainText('검색어에 맞는 관심종목이 없습니다.')
  await main.getByRole('button', { name: '검색어 지우기' }).last().click()
  await expect(search).toHaveValue('')
  await expect(table.locator('tbody tr')).toHaveCount(10)
})

test('관심종목 상세에서 AI 종목 분석을 만들고, 이미 있는 분석은 날짜로 연다', async ({ page }) => {
  await serve(page, { user: 'investor', signupOpen: false, accounts: [], groups: [
    { group_id: '7', name: 'ETF', items: [{ symbol: '091160', name: 'KODEX 반도체', held: false, registered_price_krw: null, memo: null }, { symbol: '000660', name: 'SK하이닉스', held: false, registered_price_krw: null, memo: null }] },
  ] })
  await page.route('**/api/stocks/*/daily-prices*', (route) => route.fulfill({ json: { symbol: '091160', name: 'KODEX 반도체', market: 'KOSPI', trading_status: 'normal', days: [{ date: '2026-11-30', open_krw: 50000, high_krw: 51000, low_krw: 49500, close_krw: 50500, volume: 1000, ma20: null }] } }))
  const asked: unknown[] = []
  let refuse = true
  await page.route('**/api/reports**', async (route) => {
    const request = route.request()
    if (request.method() === 'POST') {
      asked.push(request.postDataJSON())
      if (refuse) return route.fulfill({ status: 403, json: { code: 'read_only', field: null, retryable: false } })
      return route.fulfill({ json: { report_id: '21', kind: 'stock', symbol: '091160', title: 'KODEX 반도체', status: 'writing', created_at: '2026-12-10T11:00:00Z', finished_at: null, period_start: '2026-12-10', period_end: '2026-12-10' } })
    }
    if (new URL(request.url()).pathname.endsWith('/reports'))
      return route.fulfill({ json: { reports: [{ report_id: '9', kind: 'stock', symbol: '000660', title: 'SK하이닉스', status: 'done', created_at: '2026-12-08T01:00:00Z', finished_at: '2026-12-08T01:00:15Z', period_start: '2026-12-08', period_end: '2026-12-08' }] } })
    return route.fallback()
  })
  // AI analysis sits inside the main stock quote card header (no separate floating card above the price).
  await page.goto('/#/watch?group=7')
  if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + '/watch-list-' + test.info().project.name + '.png', fullPage: true })
  await page.getByRole('link', { name: 'KODEX 반도체 관심종목 상세' }).click()
  const card = page.locator('section.ws-price')
  const makeButton = card.getByRole('button', { name: 'AI 종목 분석' })
  await expect(makeButton).toBeVisible()
  if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + '/watch-stock-new-' + test.info().project.name + '.png', fullPage: true })
  expect((await makeButton.boundingBox())!.y + 44).toBeLessThan(page.viewportSize()!.height)
  if (test.info().project.name !== 'live-mobile') {
    const [meta, make] = [(await card.locator('.ws-meta').boundingBox())!, (await makeButton.boundingBox())!]
    expect(make.x).toBeGreaterThan(meta.x + meta.width)
  }
  // A refusal says why and leaves the button to try again.
  await makeButton.click()
  await expect(card.getByRole('alert')).toBeVisible()
  await expect(makeButton).toBeEnabled()
  refuse = false
  await makeButton.click()
  await expect(page).toHaveURL(/#\/stockReport\?.*report=21/)
  expect(asked).toEqual([{ kind: 'stock', symbol: '091160' }, { kind: 'stock', symbol: '091160' }])
  // A stock that has an analysis opens it by its date and can be analysed again in the same header action bar.
  await page.goto('/#/watch?group=7&stock=000660')
  await expect(card.getByRole('button', { name: '다시 분석하기' })).toBeVisible()
  if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + '/watch-stock-done-' + test.info().project.name + '.png', fullPage: true })
  await card.getByRole('link', { name: '2026.12.08 분석 리포트 열기' }).click()
  await expect(page).toHaveURL(/#\/stockReport\?.*report=9/)
})

test('전략 배정 전체 정지 버튼과 회차 실행 이력 조회바가 기준 레이아웃과 정렬을 유지한다', async ({ page }) => {
  await serve(page, { user: 'investor', signupOpen: false, accounts: [{}], trading: { halted: false, watcher_seen_at: '2026-11-30T02:59:30Z', account: { account_id: '7', account_alias: '한투 계좌', broker: 'kis', connection_status: 'connected', orders_supported: true, auto_enabled: true, max_order_krw: '500000', daily_loss_limit_krw: '200000', stop: null }, assignments: [], plans: [] } })
  // 1) 전략 배정: 전체 정지 빨간 버튼이 카드 헤더 오른쪽 끝에 정렬된다.
  await page.goto('/#/assign')
  const assignMain = page.locator('main[data-screen="assign"]')
  const haltCard = assignMain.getByRole('region', { name: '자동 주문 상태' })
  const haltBtn = haltCard.getByRole('button', { name: '모든 자동 주문 멈추기' })
  const addBtn = assignMain.getByRole('button', { name: '배정 추가' })
  await expect(haltBtn).toBeVisible()
  if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + '/assign-' + test.info().project.name + '.png', fullPage: true })
  if (test.info().project.name !== 'live-mobile') {
    const [haltBox, addBox] = [(await haltBtn.boundingBox())!, (await addBtn.boundingBox())!]
    expect(Math.abs((haltBox.x + haltBox.width) - (addBox.x + addBox.width))).toBeLessThanOrEqual(4)
  }
  // 2) 회차 실행 이력: 주문 이력과 같이 카드 제목, 조건 초기화, 시작일/종료일과 바로 붙은 조회 버튼을 유지한다.
  await page.goto('/#/log')
  const logMain = page.locator('main[data-screen="log"]')
  await expect(logMain.getByRole('heading', { name: '회차 조회' })).toBeVisible()
  await expect(logMain.getByRole('button', { name: '조건 초기화' })).toBeVisible()
  if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + '/plan-log-' + test.info().project.name + '.png', fullPage: true })
  if (test.info().project.name !== 'live-mobile') {
    const [endBox, submitBox] = [
      (await logMain.getByLabel('종료일').boundingBox())!,
      (await logMain.getByRole('form', { name: '회차 조회' }).getByRole('button', { name: '조회' }).boundingBox())!,
    ]
    expect(submitBox.x - (endBox.x + endBox.width)).toBeLessThan(40)
    expect(Math.abs((endBox.y + endBox.height) - (submitBox.y + submitBox.height))).toBeLessThanOrEqual(2)
  }
})

test('백테스트 실행 기록은 긴 한글 전략명과 대상명에서도 PC와 모바일에서 가로로 잘리지 않는다', async ({ page }) => {
  const base = { or_minutes: 30, volume_basis: 'day', ratio: 1.5, chase_pct: 1, entry_until: '11:00', atr_days: 14, stop_atr_mult: 1, stop_min: 1.5, stop_max: 6, trail_atr_mult: 0.75, trail_min: 1, trail_max: 6, hold_days: 0, exit_time: '15:20', risk_pct: 1 }
  const item = (id: string, name: string, ver: number, universe: string, count: number, trades: number, ret: number, dd: number, pf: number, status: 'succeeded' | 'running' = 'succeeded', verdict: 'passed' | 'failed' | null = 'passed') => ({
    run_id: id, version_id: String(ver), strategy_key: 'example_range', strategy_name: name, version_no: ver,
    purpose: 'formal', status, progress_pct: status === 'succeeded' ? 100 : 40, error: null,
    start_date: '2025-09-01', end_date: '2026-12-08',
    universe: { kind: 'watch_group', name: universe, symbol_count: count }, supply_filter: false,
    account: { budget_krw: 1000000, max_order_krw: 300000, max_positions: 2 },
    criteria: { min_trades: 30, min_return_pct: 0, min_profit_factor: 1.1, max_drawdown_pct: 10 },
    metrics: status === 'succeeded' ? { trades, trading_days: 260, return_pct: ret, net_pnl_krw: 100000, win_rate_pct: 52.3, profit_factor: pf, max_drawdown_pct: dd } : null,
    verdict: status === 'succeeded' ? verdict : null, verdict_detail: [],
    created_at: '2026-12-10T01:00:00Z', fixed: true, params: base,
  })
  await serve(page, {
    user: 'investor', signupOpen: false, accounts: [], backtests: [
      item('95', '비과세 ETF 동시호가 오버나잇', 1, 'ETF 오버나잇 핵심지수 2종', 2, 106, 13.18, 2.19, 2.01),
      item('94', '비과세 ETF 동시호가 오버나잇', 1, 'ETF 오버나잇 비과세 9종', 9, 312, 13.94, 3.11, 1.55),
      item('92', '법인 자사주 매집 스윙', 2, '직접 고른 종목', 266, 94, -0.96, 12.59, 0.98, 'succeeded', 'failed'),
      item('91', '비과세 ETF 실시간 VWAP 추세 단타', 2, 'ETF 단타 1X 고변동 10종', 10, 256, 30.74, 4.94, 1.88),
      item('88', '비과세 ETF 실시간 ORB 단타', 2, 'ETF 단타 2X 레버리지 3종', 3, 334, 45.21, 6.21, 1.65),
      item('85', '비과세 ETF 실시간 ORB 단타', 3, 'ETF 단타 1X 고변동 10종', 10, 0, 0, 0, 0, 'running', null),
    ],
  })
  await page.goto('/#/backtests')
  const main = page.locator('main[data-screen="backtests"]')
  const list = main.getByRole('table', { name: '백테스트 실행 기록' })
  const wrap = list.locator('..')
  const widths = test.info().project.name === 'live-mobile' ? [390] : [1440, 1280, 1024, 768]
  for (const width of widths) {
    await page.setViewportSize({ width, height: width === 390 ? 844 : 900 })
    await expect(list.locator('tbody tr')).toHaveCount(6)
    await oneLine(list)
    expect(await wrap.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1)
    // Every visible cell stays inside the card, and dates, metrics, and verdicts never truncate.
    const clipped = await list.evaluate(table => {
      const box = table.parentElement!.getBoundingClientRect()
      return [...table.querySelectorAll('th, td')].filter(cell => {
        const style = getComputedStyle(cell)
        if (style.display === 'none') return false
        const r = cell.getBoundingClientRect()
        if (r.right > box.right + 1) return true
        const col = (cell as HTMLTableCellElement).cellIndex
        if (col !== 1 && col !== 3 && cell.scrollWidth > cell.clientWidth + 1) return true
        return false
      }).length
    })
    expect(clipped).toBe(0)
    if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + '/bt-long-' + width + '.png', fullPage: true })
  }
})

test('전략 배정 표는 긴 한글 전략명과 넓은 대상에서도 관리 버튼까지 가로로 잘리지 않는다', async ({ page }) => {
  const row = (id: string, key: string, name: string, ver: number, status: 'passed' | 'failed', kind: 'watch_group' | 'bars_all', group: string | null, symbols: number, enabled: boolean) => ({
    assignment_id: id, account_id: '7', account_alias: '한국투자증권', version_id: id,
    strategy_key: key, strategy_name: name, version_no: ver, version_status: status,
    universe_kind: kind, watch_group_id: group ? '1' : null, watch_group_name: group,
    symbol_count: symbols, eligible_today_count: kind === 'bars_all' ? 0 : null,
    budget_krw: '1000000', budget_pct: null, budget_applied_krw: '1000000',
    max_positions: 3, enabled, plans_today: 0, plans_open: 0,
  })
  await serve(page, {
    user: 'investor', signupOpen: false, accounts: [{}],
    trading: {
      halted: false, watcher_seen_at: '2026-11-30T02:59:30Z',
      account: { account_id: '7', account_alias: '한국투자증권', broker: 'kis', connection_status: 'connected', orders_supported: true, auto_enabled: true, auto_sell_enabled: true, max_order_krw: '500000', daily_loss_limit_krw: '200000', stop: null },
      assignments: [
        row('1', 'trend_breakout', '추세추종 돌파', 11, 'passed', 'bars_all', null, 1021, true),
        row('2', 'low_vol', '글로벌 자산배분 ETF 로테이션', 1, 'passed', 'watch_group', '글로벌 자산배분 ETF', 5, true),
        row('3', 'corp_buyback', '법인 자사주 매집 스윙', 2, 'failed', 'bars_all', null, 1021, false),
        row('4', 'etf_ws_orb', '비과세 ETF 실시간 ORB 단타', 3, 'passed', 'watch_group', 'ETF 단타 1X 고변동 10종', 10, true),
        row('5', 'etf_ws_vwap', '비과세 ETF 실시간 VWAP 추세 단타', 1, 'passed', 'watch_group', 'ETF 단타 1X 고변동 10종', 10, true),
        row('6', 'etf_overnight', '비과세 ETF 동시호가 오버나잇', 1, 'passed', 'watch_group', 'ETF 오버나잇 핵심지수 2종', 2, true),
      ],
      plans: [],
    },
  })
  await page.goto('/#/assign')
  const main = page.locator('main[data-screen="assign"]')
  const table = main.getByRole('table', { name: '전략 배정' })
  const wrap = table.locator('..')
  const widths = test.info().project.name === 'live-mobile' ? [390] : [1440, 1280, 1024, 768]
  for (const width of widths) {
    await page.setViewportSize({ width, height: width === 390 ? 844 : 900 })
    await expect(table.locator('tbody tr')).toHaveCount(6)
    await oneLine(table)
    expect(await wrap.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1)
    // Both gear and trash buttons and every numeric/switch cell stay completely inside the card.
    const clipped = await table.evaluate(el => {
      const box = el.parentElement!.getBoundingClientRect()
      return [...el.querySelectorAll('th, td, td button')].filter(node => {
        const style = getComputedStyle(node)
        if (style.display === 'none') return false
        return node.getBoundingClientRect().right > box.right + 1
      }).length
    })
    expect(clipped).toBe(0)
    if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + '/assign-table-' + width + '.png', fullPage: true })
  }
})

test('미보유 관심종목의 최근 일봉과 원래 그룹으로 복귀', async ({ page }) => {
  await serve(page, { user: 'investor', signupOpen: false, accounts: [], groups: [
    { group_id: '7', name: '지켜볼 종목', items: [{ symbol: '000660', name: 'SK하이닉스', held: false, registered_price_krw: 10000, memo: null }] },
  ] })
  const days = Array.from({ length: 25 }, (_, i) => ({
    date: '2026-11-' + String(i + 1).padStart(2, '0'), open_krw: 10000 + i * 10, high_krw: 10200 + i * 10,
    low_krw: 9850 + i * 10, close_krw: 10100 + i * 10, volume: 25000 + i, ma20: null,
  }))
  await page.route('**/api/stocks/000660/daily-prices*', route => {
    const params = new URL(route.request().url()).searchParams
    const filtered = days.filter(d => d.date >= (params.get('start') ?? '') && d.date <= (params.get('end') ?? '9999'))
    return route.fulfill({ json: { symbol: '000660', name: 'SK하이닉스', market: 'KOSPI', trading_status: 'normal', days: filtered } })
  })
  await page.goto('/#/watch?group=7')
  await page.getByRole('link', { name: 'SK하이닉스 관심종목 상세' }).press('Enter')
  await expect(page).toHaveURL(/group=7&stock=000660/)
  await expect(page.getByText('미보유', { exact: true })).toBeVisible()
  const chart = page.getByRole('img', { name: /20거래일 종가와 거래량/ })
  await expect.poll(() => chart.evaluate(el => el.querySelector('.value-ticks')!.getBoundingClientRect().right < el.querySelector('.sr-line')!.getBoundingClientRect().left)).toBe(true)
  await expect(chart).toBeVisible()
  await chart.press('ArrowLeft')
  await expect(page.getByRole('status').filter({ hasText: '종가' })).toBeVisible()
  const form = page.getByRole('form', { name: '주가 조회 기간' })
  await form.getByLabel('시작일').fill('2026-11-11')
  await form.getByLabel('종료일').fill('2026-11-05')
  await form.getByRole('button', { name: '조회', exact: true }).click()
  await expect(form.getByRole('alert')).toContainText('종료일을 시작일과 같거나 이후로')
  await form.getByLabel('시작일').fill('2026-11-01')
  await form.getByRole('button', { name: '조회', exact: true }).click()
  await expect(page.getByRole('img', { name: /5거래일 종가와 거래량/ })).toBeVisible()
  const widths = await page.locator('.ws-detail figure').evaluate(el => [el.clientWidth, el.querySelector('svg')!.getBoundingClientRect().width, document.documentElement.scrollWidth, innerWidth])
  expect(Math.abs(widths[0] - widths[1])).toBeLessThan(2)
  expect(widths[2]).toBeLessThanOrEqual(widths[3])
  if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + '/watch-' + widths[3] + '.png' })
  await page.reload()
  await expect(page.getByText('2026-11-25 종가 기준')).toBeVisible()
  await page.getByRole('link', { name: /관심종목으로/ }).click()
  await expect(page).toHaveURL(/#\/watch\?group=7$/)
})

test('관심종목 상세는 기간별 수익률, 기술 지표, 수급, 소속 테마, 최근 공시, 등록가 대비 변동을 함께 보여 준다', async ({ page }) => {
  await serve(page, { user: 'investor', signupOpen: false, accounts: [], groups: [
    { group_id: '7', name: '지켜볼 종목', items: [{ symbol: '023590', name: '다우기술', held: false, registered_price_krw: 35350, memo: '배당과 자회사 가치 확인' }] },
  ] })
  const days = Array.from({ length: 20 }, (_, i) => ({
    date: '2026-11-' + String(i + 1).padStart(2, '0'), open_krw: 31000 + i * 200, high_krw: 31500 + i * 200,
    low_krw: 30500 + i * 200, close_krw: 31250 + i * 200, volume: 65000 + i * 500, ma20: 32000 + i * 50,
  }))
  await page.route('**/api/stocks/023590/daily-prices*', (route) => route.fulfill({
    json: { symbol: '023590', name: '다우기술', market: 'KOSPI', trading_status: 'normal', is_managed: false, caution: null, days, previous_close_krw: 35100 },
  }))
  await page.route('**/api/stocks/023590/summary', (route) => route.fulfill({
    json: {
      symbol: '023590', name: '다우기술', market: 'KOSPI', as_of: '2026-11-20',
      price: {
        as_of: '2026-11-20', bars: 250, close_krw: 35050,
        returns_pct: { d1: -0.14, d5: 4.94, d20: 12.16, d60: 18.4, d120: 24.5 },
        averages: {
          ma5: { value_krw: 34800, above: true, gap_pct: 0.72 },
          ma20: { value_krw: 32950, above: true, gap_pct: 6.37 },
          ma60: { value_krw: 30800, above: true, gap_pct: 13.8 },
          ma120: { value_krw: 28900, above: true, gap_pct: 21.28 },
        },
        volatility: { daily_pct: 2.1, atr_pct: 3.2 },
        range_52w: { high_krw: 36200, high_date: '2026-11-18', low_krw: 24100, low_date: '2026-01-12', position_pct: 90.5, from_high_pct: -3.18, bars: 250, complete: true },
        turnover: { last_krw: 2540000000, avg20_krw: 1820000000, ratio: 1.4 },
      },
      market_versus: {
        index: 'kospi', name: '코스피', as_of: '2026-11-20',
        index_returns_pct: { d1: 0.25, d5: 1.2, d20: 3.1, d60: 5.4, d120: 8.2 },
        excess_pct: { d1: -0.39, d5: 3.74, d20: 9.06, d60: 13.0, d120: 16.3 },
      },
      technical: {
        order: 'rising',
        cloud: { top_krw: 31500, bottom_krw: 29800, position: 'above', gap_pct: 11.3, ahead_days: 26, ahead: 'rising' },
        rsi: {
          days: 14, value: 64.2, before5: 58.1, high: 70, low: 30, zone: 'middle',
          series: days.map((d, i) => ({ date: d.date, value: Number((42 + Math.sin(i / 3) * 14 + i * 0.9).toFixed(1)) })),
        },
        macd: {
          value_krw: 620, signal_krw: 410, hist_krw: 210, above: true, cross: { kind: 'golden', days_ago: 4 },
          series: days.map((d, i) => {
            const m = -180 + i * 42
            const s = -120 + i * 28
            return { date: d.date, macd: m, signal: s, hist: m - s }
          }),
        },
        levels: { above: { name: '52주 최고가', price_krw: 36200, gap_pct: 3.28 }, below: { name: '20일선', price_krw: 32950, gap_pct: -5.99 } },
      },
      supply: {
        as_of: '2026-11-20', days: 20,
        foreign: { d5_qty: 12000, d20_qty: 34000, d5_mkrw: 420, d20_mkrw: 1180, streak_days: 3 },
        institution: { d5_qty: -4000, d20_qty: 8000, d5_mkrw: -140, d20_mkrw: 260, streak_days: -2 },
        rows: days.map((d, i) => ({
          date: d.date,
          foreign_qty: (i % 4 === 0 ? -1 : 1) * (1500 + i * 220),
          institution_qty: (i % 3 === 0 ? -1 : 1) * (1100 + i * 140),
          foreign_mkrw: (i % 4 === 0 ? -1 : 1) * (50 + i * 8),
          institution_mkrw: (i % 3 === 0 ? -1 : 1) * (35 + i * 5),
        })),
      },
      themes: {
        as_of: '2026-11-20', day: '2026-11-20', count: 4,
        rows: [
          { theme_code: 'T1', name: '금융 IT', change_pct: 2.35, stock_count: 14 },
          { theme_code: 'T2', name: '클라우드', change_pct: -0.45, stock_count: 21 },
          { theme_code: 'T3', name: '전자결제', change_pct: 1.42, stock_count: 11 },
          { theme_code: 'T4', name: '증권 지주', change_pct: -1.12, stock_count: 9 },
        ],
      },
      disclosures: {
        as_of: '2026-11-20T06:00:00Z', days: 30, count: 1, risk_count: 0,
        rows: [
          { rcept_no: '20261115000123', date: '2026-11-15', report_nm: '분기보고서 (2026.09)', filer_name: '다우기술', is_risk: false, risk_words: [], url: 'https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261115000123' },
        ],
      },
      trades: { days: 90, count: 2, wins: 2, losses: 0, win_rate_pct: 100, avg_return_pct: 4.5, pnl_krw: 95000 },
      watch_groups: [{ group_id: '7', name: '지켜볼 종목', registered_price_krw: 35350, memo: '배당과 자회사 가치 확인' }],
    },
  }))
  await page.goto('/#/watch?group=7&stock=023590')
  const main = page.locator('main[data-screen="watch"]')
  await expect(main.getByRole('heading', { name: '기간별 수익률' })).toBeVisible()
  await expect(main.getByRole('heading', { name: '기술 지표' })).toBeVisible()
  await expect(main.getByRole('heading', { name: '외국인과 기관 수급' })).toBeVisible()
  await expect(main.getByRole('heading', { name: '소속 테마' })).toBeVisible()
  await expect(main.getByRole('heading', { name: '최근 30일 공시' })).toBeVisible()
  // Numeric series and comparisons render as SVG charts rather than tables; only disclosures stay a table.
  await expect(main.getByRole('img', { name: /기간별 수익률 비교/ })).toBeVisible()
  await expect(main.getByRole('img', { name: /RSI 14일/ })).toBeVisible()
  await expect(main.getByRole('img', { name: /MACD/ })).toBeVisible()
  await expect(main.getByRole('img', { name: /외국인과 기관 일별 순매수 추이/ })).toBeVisible()
  await expect(main.getByRole('img', { name: /금융 IT/ })).toBeVisible()
  await expect(main.getByRole('table')).toHaveCount(1)
  await expect(main).toContainText('정배열')
  await expect(main).toContainText('3일 연속 순매수')
  await expect(main).toContainText('분기보고서 (2026.09)')
  await expect(main).toContainText('등록 후 −0.8%')
  await expect(main).toContainText('+95,000원')
  // Keyboard interaction opens interactive chart tooltip on return comparison chart.
  const compareChart = main.getByRole('img', { name: /기간별 수익률 비교/ })
  await compareChart.focus()
  await compareChart.press('ArrowDown')
  await expect(main.getByRole('status').filter({ hasText: '시장 대비' })).toBeVisible()
  await compareChart.press('Escape')
  await compareChart.blur()
  // Cards stay within viewport width and disclosure table keeps one-line rows.
  expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(1)
  await oneLine(main.getByRole('table', { name: '최근 공시' }))
  if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + '/watch-stock-rich-' + test.info().project.name + '.png', fullPage: true })
})

for (const viewer of [true, false]) {
  test(`audit permission: ${viewer ? 'viewer' : 'ordinary owner'} cannot open audit pages`, async ({ page }) => {
    await serve(page, { user: 'restricted', viewer, auditAdmin: false, signupOpen: false, accounts: [] })
    const requests: string[] = []
    page.on('request', request => {
      if (new URL(request.url()).pathname.startsWith('/api/audit')) requests.push(request.url())
    })
    await page.goto('/#/orders')
    await expect(page.getByRole('heading', { name: '주문 이력', level: 1 })).toBeVisible()
    await expect(page.getByRole('link', { name: '감사 로그', exact: true })).toHaveCount(0)
    for (const route of ['audit', 'auditDetails?event=1']) {
      await page.goto('/#/' + route)
      await expect(page.getByRole('alert')).toHaveText('관리자만 감사 로그를 열 수 있습니다.')
    }
    expect(requests).toEqual([])
  })
}

test('관심종목의 최근 추이와 오늘 및 1주 등락률을 같은 행에서 읽는다', async ({ page }) => {
  const stock = { name: '삼성전자', symbol: '005930', held: true, price_krw: 11000, registered_price_krw: 9500,
    trend: { points: [{ date: '2026-11-27', price: 12500 }, { date: '2026-12-03', price: 10000 }, { date: '2026-12-04', price: 11000 }],
      today_pct: 10, week_pct: -12, week_base: '2026-11-27' } }
  await serve(page, { user: 'investor', signupOpen: false, accounts: [], groups: [{ group_id: '1', name: '반도체', items: [stock] }] })
  await page.goto('/#/watch')
  const table = page.getByRole('table', { name: '전체 종목' })
  const plot = table.getByRole('group', { name: '삼성전자 최근 가격 추이' })
  for (const width of [320, 390, 768, 1440]) {
    await page.setViewportSize({ width, height: 900 })
    await expect(table.getByText('+10.00%', { exact: true })).toBeVisible()
    await expect(table.getByText('-12.00%', { exact: true })).toBeVisible()
    await expect(plot).toBeVisible()
    expect(await table.locator('..').evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1)
  }
  await plot.locator('rect').first().focus()
  await page.keyboard.press('ArrowRight')
  await expect(page.getByRole('tooltip')).toHaveText('2026-12-03 10,000원')
  await plot.locator('rect').last().click()
  await expect(page.getByRole('tooltip')).toHaveText('2026-12-04 11,000원')
  await expect(page).toHaveURL(/#\/watch$/)
  await page.getByRole('combobox', { name: '관심 그룹' }).selectOption('1')
  await expect(page.getByRole('table', { name: '반도체 종목' }).getByText('-12.00%', { exact: true })).toBeVisible()
})

test('live close stop is opt-in per holding and shows the actual sale fraction', async ({ page }, testInfo) => {
  const state = { user: 'investor', viewer: false, signupOpen: false, accounts: [] as Record<string, unknown>[] }
  await serve(page, state)
  let enabled = false
  const writes: boolean[] = []
  await page.route('**/api/trading/close-stops/1/005930', async route => {
    if (route.request().method() === 'PUT') {
      const body = route.request().postDataJSON()
      enabled = body.enabled
      writes.push(enabled)
      expect(body).toEqual(enabled ? { enabled: true, loss_pct: '8', sell_pct: 40 } : { enabled: false })
    }
    await route.fulfill({ json: { enabled, loss_pct: enabled ? '8' : null, sell_pct: enabled ? 40 : null,
      auto_sell_enabled: true, connected: true, orders_supported: true, halted: false, signal_date: null, target_qty: null, filled_qty: 0, order_status: null } })
  })
  await page.goto('/#/portfolio')
  await page.evaluate(() => fetch('/api/accounts', { method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ account_alias: '예시 계좌', app_key: 'good-key', app_secret: 's', broker: 'kiwoom' }) }))
  await page.goto('/#/portfolio?account=1&stock=005930')
  await page.reload()
  const summary = page.getByRole('region', { name: '자동매도', exact: true })
  const settings = summary.getByRole('button', { name: '설정', exact: true })
  const dialog = page.getByRole('dialog', { name: '자동매도 설정' })
  const openStop = async () => {
    await settings.click()
    await dialog.getByRole('button', { name: '마감 손절', exact: true }).click()
  }
  await openStop()
  const panel = page.getByRole('region', { name: '예시 계좌 마감 손절 실주문' })
  const start = panel.getByRole('button', { name: '마감 손절 실주문 켜기' })
  await panel.getByLabel('마감 손절 하락률 (%)').fill('8')
  const share = panel.getByLabel('보유 수량 중 매도 비율 (%)')
  await share.fill('101')
  await expect(start).toBeDisabled()
  await share.fill('40')
  await expect(start).toBeEnabled()
  expect(writes).toEqual([])
  await start.press('Enter')
  await expect(panel.getByRole('status')).toHaveText('실주문 설정을 저장했습니다.')
  await page.reload()
  await openStop()
  await expect(share).toHaveValue('40')
  await expect(panel).toContainText('실주문 켜짐')
  for (const width of testInfo.project.name === 'live-mobile' ? [390] : [768, 1440]) {
    await page.setViewportSize({ width, height: 900 })
    await panel.scrollIntoViewIfNeeded()
    const bounds = await panel.boundingBox()
    expect(bounds!.x).toBeGreaterThanOrEqual(0)
    expect(bounds!.x + bounds!.width).toBeLessThanOrEqual(width)
    expect(await panel.evaluate(el => el.scrollWidth <= el.clientWidth)).toBeTruthy()
    await panel.screenshot({ path: testInfo.outputPath('실주문-' + width + '.png') })
  }
  await panel.getByRole('button', { name: '실주문 끄기' }).click()
  await expect(panel).toContainText('실주문 꺼짐')
  state.viewer = true
  await page.reload()
  await openStop()
  await expect(panel).toContainText('실주문 꺼짐')
  await expect(share).toHaveCount(0)
  expect(writes).toEqual([true, false])
})

test('automatic sell summary scopes both rules to one account and saves each rule independently', async ({ page }, testInfo) => {
  await serve(page, { user: 'investor', signupOpen: false, accounts: [] })
  const writes: string[] = []
  const guard = {
    plan_id: '7', symbol: '005930', account_id: '1', account_alias: '첫 계좌', state: 'holding', held_qty: 24,
    avg_entry_krw: 80000, highest_krw: 86000, stop_pct: 3, auto_sell_enabled: true, orders_supported: true,
    active_floor_krw: 83000, active_sell_pct: 30, next_trigger_krw: 88000,
    profit_guard: { steps: [{ trigger_pct: 10, floor_pct: 5, sell_pct: 30, done: false }],
      trail_activate_pct: 0, trail_pct: 0, trail_sell_pct: 100, trail_done: false },
  }
  let fraction = 40
  await page.route('**/api/trading/guards**', async route => {
    if (route.request().method() === 'GET') return route.fulfill({ json: { guards: [guard] } })
    writes.push(route.request().url())
    await route.fulfill({ json: guard })
  })
  await page.route('**/api/trading/close-stops/*/005930', async route => {
    const first = route.request().url().endsWith('/1/005930')
    if (route.request().method() === 'PUT') {
      writes.push(new URL(route.request().url()).pathname)
      fraction = route.request().postDataJSON().sell_pct
    }
    await route.fulfill({ json: { enabled: first, loss_pct: first ? '8' : null, sell_pct: first ? fraction : null,
      auto_sell_enabled: true, connected: true, orders_supported: true, halted: false, signal_date: null, filled_qty: 0, order_status: null } })
  })
  await page.goto('/#/portfolio')
  await page.evaluate(async () => {
    for (const alias of ['첫 계좌', '둘째 계좌']) await fetch('/api/accounts', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ account_alias: alias, app_key: 'good-key', broker: 'kiwoom' }) })
  })
  await page.goto('/#/portfolio?stock=005930')
  await page.reload()
  const summary = page.getByRole('region', { name: '자동매도', exact: true })
  const chooser = summary.getByRole('combobox', { name: '자동매도 계좌' })
  const button = summary.getByRole('button', { name: '설정' })
  const editor = page.getByRole('dialog', { name: '자동매도 설정' })
  const ruleTabs = editor.getByRole('group', { name: '자동매도 규칙' })
  await expect(summary).toContainText('83,000원 이하에서 30% 매도')
  await expect(summary).toContainText('8% 이상 하락한 채 마감하면 다음 정규장에 40% 매도')
  await expect(summary).toContainText('감시 수량 전량 매도')
  for (const width of testInfo.project.name === 'live-mobile' ? [390] : [768, 1440]) {
    await page.setViewportSize({ width, height: 960 })
    const chart = page.getByRole('region', { name: '주가 차트' })
    const [side, plot, records] = await Promise.all([summary.boundingBox(), chart.boundingBox(), page.locator('.hd-records').boundingBox()])
    expect(Math.abs(plot!.x - records!.x)).toBeLessThan(2)
    expect(Math.abs(side!.x + side!.width - records!.x - records!.width)).toBeLessThan(2)
    if (width >= 1024) {
      expect(side!.x).toBeGreaterThanOrEqual(plot!.x + plot!.width)
      expect(Math.abs(side!.y - plot!.y)).toBeLessThan(2)
    } else {
      expect(side!.y).toBeGreaterThanOrEqual(plot!.y + plot!.height)
      expect(Math.abs(side!.x - plot!.x)).toBeLessThan(2)
      expect(Math.abs(side!.width - plot!.width)).toBeLessThan(2)
    }
    await page.locator('.hd-overview').screenshot({ path: testInfo.outputPath('자동매도-' + width + '.png') })
  }
  await chooser.selectOption('2')
  await expect(summary).toContainText('미설정')
  await expect(summary).not.toContainText('전량 매도')
  await expect(summary).toContainText('꺼짐')
  await chooser.selectOption('1')
  await button.press('Enter')
  await expect(editor).toContainText('첫 계좌 / 삼성전자')
  await editor.getByLabel('1단계 도달 수익률').fill('12')
  await ruleTabs.getByRole('button', { name: '마감 손절' }).click()
  await editor.getByLabel('보유 수량 중 매도 비율 (%)').fill('25')
  await expect(editor).toContainText('현재 24주 기준 6주')
  await editor.getByRole('button', { name: '실주문 설정 저장' }).click()
  await expect(editor.getByRole('status')).toHaveText('실주문 설정을 저장했습니다.')
  await ruleTabs.getByRole('button', { name: '수익 보전' }).click()
  await expect(editor.getByLabel('1단계 도달 수익률')).toHaveValue('12')
  await editor.press('Escape')
  await expect(button).toBeFocused()
  await expect(summary).toContainText('다음 정규장에 25% 매도')
  await button.click()
  await expect(editor.getByLabel('1단계 도달 수익률')).toHaveValue('10')
  expect(writes).toEqual(['/api/trading/close-stops/1/005930'])
})

test('자동매도 기본 설정은 스크롤 없이 매도 비율과 저장 버튼을 함께 보여준다', async ({ page }, info) => {
  await serve(page, { user: 'investor', signupOpen: false, accounts: [] })
  await page.goto('/#/portfolio')
  await page.evaluate(() => fetch('/api/accounts', { method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ account_alias: '예시 계좌', app_key: 'good-key', broker: 'kiwoom' }) }))
  await page.goto('/#/portfolio?account=1&stock=005930')
  await page.reload()
  const dialog = page.getByRole('dialog', { name: '자동매도 설정' })
  const open = page.getByRole('region', { name: '자동매도', exact: true }).getByRole('button', { name: '설정' })
  for (const width of info.project.name === 'live-mobile' ? [390] : [768, 1440]) {
    await page.setViewportSize({ width, height: width === 390 ? 844 : 900 })
    await open.click()
    for (const name of ['수익 보전', '마감 손절']) {
      await dialog.getByRole('button', { name, exact: true }).click()
      const save = dialog.getByRole('button', { name: name === '수익 보전' ? '계단식 수익 보전 켜기' : '마감 손절 실주문 켜기' })
      await expect(save).toBeVisible()
      const body = dialog.locator('.sheet-body')
      const [overflow, buttonBox, bodyBox] = await Promise.all([
        body.evaluate(el => ({ y: el.scrollHeight - el.clientHeight, x: el.scrollWidth - el.clientWidth })),
        save.boundingBox(), body.boundingBox(),
      ])
      await dialog.screenshot({ path: info.outputPath(name + '-' + width + '.png') })
      expect.soft(overflow.x).toBeLessThanOrEqual(1)
      expect.soft(overflow.y).toBeLessThanOrEqual(1)
      expect.soft(buttonBox!.y + buttonBox!.height).toBeLessThanOrEqual(bodyBox!.y + bodyBox!.height + 1)
      if (name === '수익 보전') {
        const stages = dialog.locator('.guard-steps-wrap')
        expect(await stages.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1)
        await dialog.getByLabel('수익 보전 프리셋 적용').selectOption('tight')
        await expect(dialog.getByLabel('1단계 도달 수익률')).toHaveValue('1')
        const extras = dialog.locator('summary').filter({ hasText: '고점 추적 및 장중 고정 손절' })
        await extras.press('Enter')
        await dialog.getByLabel('매입가 아래 손절').fill('3')
        await extras.press('Enter')
        await expect(extras).toContainText('감시 수량 전량 매도')
      } else {
        await dialog.getByLabel('마감 손절 하락률 (%)').fill('8')
        await dialog.getByLabel('보유 수량 중 매도 비율 (%)').fill('25')
        await expect(dialog.getByText('현재 24주 기준 6주', { exact: false })).toBeVisible()
        const details = dialog.locator('summary').filter({ hasText: '주문 수량과 다음 신호 기준' })
        await details.press('Enter')
        await expect(dialog.getByText('신호 후 매도한 수량', { exact: false })).toBeVisible()
      }
    }
    await dialog.press('Escape')
    await expect(open).toBeFocused()
  }
})

test('실시간 단타 화면은 단타 전략 두 개와 감시 종목 20개에서도 휴대폰 폭을 넘지 않는다', async ({ page }) => {
  const state: Record<string, any> = { user: 'investor', signupOpen: false, accounts: [] }
  await serve(page, state)
  await page.goto('/#/daytrade')
  await expect(page.getByRole('heading', { name: '실시간 단타', exact: true })).toBeVisible()
  // Two strategies over ten stocks: the strategy picker and four filters with two-digit counts share one row.
  const base = state.daytrade
  const second = { ...base.assignments[0], assignment_id: '16', strategy_key: 'etf_ws_vwap', strategy_name: '비과세 ETF 실시간 VWAP 추세 단타', version_no: 1 }
  const row = base.session.watchlist_state[0]
  const rows = ['15', '16'].flatMap((assignment) => Array.from({ length: 10 }, (_, n) => ({ ...row, assignment_id: assignment, symbol: String(100000 + n), name: 'KODEX 반도체레버리지 ' + n, state: 'watching', actionable: true, qty: 0 })))
  state.daytrade = { ...base, assignments: [base.assignments[0], second], session: { ...base.session, watchlist_state: rows } }
  await page.reload()
  const filters = page.getByRole('group', { name: '감시 상태 필터' })
  await expect(filters.getByRole('button', { name: /유효 감시 \(20\)/ })).toBeVisible()
  await expect(page.getByRole('combobox', { name: '단타 전략 필터' })).toBeVisible()
  // Active daytrade assignments sit in their own card below the monitoring and log cards, not inside the engine KPI card.
  const overview = page.getByRole('region', { name: '실시간 단타 운용' })
  const watchCard = page.getByRole('region', { name: /실시간 감시 종목/ })
  const assignCard = page.getByRole('region', { name: /실행 중인 단타 배정/ })
  await expect(overview.getByText('실행 중인 단타 배정')).toHaveCount(0)
  await expect(assignCard.getByRole('link', { name: '단타 배정 관리' })).toBeVisible()
  expect((await assignCard.boundingBox())!.y).toBeGreaterThan((await watchCard.boundingBox())!.y)
  await oneLine(assignCard.getByRole('table', { name: '실행 중인 단타 배정 목록' }))
  if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + '/daytrade-' + test.info().project.name + '.png', fullPage: true })
  for (const width of [320, 360, 390, page.viewportSize()!.width]) {
    await page.setViewportSize({ width, height: 900 })
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth), 'page wider than ' + width).toBeLessThanOrEqual(0)
    // Every filter shows its whole name and count.
    expect(await filters.getByRole('button').evaluateAll((tabs) => tabs.filter((t) => t.scrollWidth > t.clientWidth + 1).map((t) => (t as HTMLElement).innerText)), 'cut at ' + width).toEqual([])
  }
})

test('실시간 단타 화면은 유효 감시 종목을 우선 보여주고 제외 종목과 모드를 전환한다', async ({ page }) => {
  const state: Record<string, any> = { user: 'investor', signupOpen: false, accounts: [] }
  await serve(page, state)
  await page.goto('/#/daytrade')
  await expect(page.getByRole('heading', { name: '실시간 단타', exact: true })).toBeVisible()
  await expect(page.getByText('실시간 시세 연결됨')).toBeVisible()
  // Default filter is 유효 감시: actionable KODEX 반도체 visible, skipped SOL 조선TOP3플러스 hidden.
  await expect(page.getByText('KODEX 반도체').first()).toBeVisible()
  await expect(page.getByText('SOL 조선TOP3플러스')).toHaveCount(0)
  // Switching to 제외 shows the dynamically skipped item with its reason.
  await page.getByRole('group', { name: '감시 상태 필터' }).getByRole('button', { name: /제외/ }).click()
  await expect(page.getByText('SOL 조선TOP3플러스')).toBeVisible()
  await expect(page.getByText('시가 갭 이탈')).toBeVisible()
  // Switching execution mode via dialog.
  await page.getByRole('button', { name: '실행 모드' }).click()
  const dialog = page.getByRole('dialog', { name: '실시간 단타 실행 모드' })
  await expect(dialog).toBeVisible()
  await dialog.getByLabel('실행 모드').selectOption('live')
  await dialog.getByRole('button', { name: '저장' }).click()
  // Saving changes the setting only. The pill keeps the mode the engine runs until the engine reports the new one.
  await expect(page.getByRole('status')).toContainText('실전 주문으로 저장했습니다')
  const pills = page.locator('.dt-pills')
  await expect(pills).toContainText('모의 실행')
  await expect(pills).toContainText('실전 주문으로 바꾸는 중')
  state.daytrade.session.active_mode = 'live'
  await expect(page.getByRole('status')).toContainText('실시간 단타가 실전 주문으로 적용됐습니다', { timeout: 10_000 })
  await expect(pills).not.toContainText('바꾸는 중')
  await page.getByRole('group', { name: '기록 모드 필터' }).getByRole('button', { name: '실전' }).click()
  await expect(page.getByText('선택한 날짜에 기록된 단타 신호나 체결이 없습니다.')).toBeVisible()
})

test('strategies: a strategy is archived with its evidence, waits in the archive view, and is taken out again', async ({ page }) => {
  const reason = '2025-09-01~2026-11-30, 995종목. 거래 99,265건, 거래당 -0.36%. 같은 날 무작위 진입보다 -0.15%p (t -5.5).'
  const state: Record<string, any> = { user: 'investor', signupOpen: false, accounts: [], myfinRules: [], backtests: [],
    archives: { 2: { archived_at: '2026-12-10T03:00:00Z', category: 'no_alpha', reason } },
    trading: { halted: true, watcher_seen_at: null, plans: [], assignments: [], account: null } }
  await serve(page, state)
  await page.goto('/#/strategies')
  const main = page.locator('main[data-screen="strategies"]')
  const choose = main.getByRole('search', { name: '전략 조회' }).getByLabel('구분')
  // The archived strategy leaves the other views and waits in the archive with its day and category.
  await expect(choose.locator('option')).toHaveText(['전체 1개', '대표 버전 통과 0개', '대표 버전 미검증과 미달 1개', '보관함 1개'])
  await expect(main.getByRole('link', { name: '예시 고가 돌파', exact: true })).toHaveCount(0)
  await choose.selectOption('archive')
  await expect(page).toHaveURL(/show=archive/)
  const card = main.getByRole('link', { name: '예시 고가 돌파', exact: true })
  await expect(main.locator('.strategy-card')).toHaveCount(1)
  await expect(card.locator('.strategy-badges')).toHaveText('단타보관')
  await expect(card.locator('.strategy-archived-line')).toHaveText('2026.12.10 보관, 알파 없음')
  // The detail says first that it is archived, with the evidence, and takes it out on request.
  await card.click()
  const archive = page.getByRole('region', { name: '보관함에 있는 전략' })
  await expect(archive).toContainText('알파 없음')
  await expect(archive).toContainText(reason)
  await expect(page.getByRole('button', { name: '예시 고가 돌파 보관' })).toHaveCount(0)
  const taken = page.waitForRequest((r) => r.url().endsWith('/api/strategies/2/archive') && r.method() === 'DELETE')
  await archive.getByRole('button', { name: '다시 꺼내기' }).click()
  await taken
  await expect(archive).toHaveCount(0)
  await expect(page.locator('.strategy-hero .strategy-badges')).toHaveText('단타미검증')
  // The pressed button is gone, so the focus moves to the name of the strategy and the result is said.
  await expect(page.locator('#strategy-title')).toBeFocused()
  await expect(page.locator('.strategy-hero-body [role="status"]')).toHaveText('보관함에서 꺼냈습니다.')
  // Archiving asks for a category and the evidence, refuses empty evidence beside the button, and sends both.
  await page.getByRole('button', { name: '예시 고가 돌파 보관' }).click()
  const dialog = page.getByRole('dialog', { name: '예시 고가 돌파 보관' })
  await expect(dialog.getByLabel('분류')).toHaveValue('no_alpha')
  await dialog.getByRole('button', { name: '보관', exact: true }).click()
  await expect(dialog.getByRole('alert')).toHaveText('보관하는 근거를 적어 주세요.')
  // The missing reason is tied to its field, and the focus goes there.
  await expect(dialog.getByLabel('근거')).toBeFocused()
  await expect(dialog.getByLabel('근거')).toHaveAttribute('aria-invalid', 'true')
  await expect(dialog.getByLabel('근거')).toHaveAccessibleDescription('보관하는 근거를 적어 주세요.')
  await dialog.getByLabel('분류').selectOption('superseded')
  await dialog.getByLabel('근거').fill('글로벌 ETF 로테이션이 같은 자리를 맡는다.')
  const sent = page.waitForRequest((r) => r.url().endsWith('/api/strategies/2/archive') && r.method() === 'PUT')
  await dialog.getByRole('button', { name: '보관', exact: true }).click()
  expect((await sent).postDataJSON()).toEqual({ category: 'superseded', reason: '글로벌 ETF 로테이션이 같은 자리를 맡는다.' })
  await expect(dialog).toBeHidden()
  await expect(page.getByRole('region', { name: '보관함에 있는 전략' })).toContainText('다른 전략으로 대체')
  await expect(page.locator('#strategy-archive-title')).toBeFocused()
  await expect(page.locator('.strategy-hero-body [role="status"]')).toHaveText('보관함에 넣었습니다.')
  // A refusal from the server is said in the dialog, and Cancel leaves the strategy as it was.
  await page.goto('/#/strategy?strategy=1')
  state.archiveRefused = 'strategy_in_use'
  await page.getByRole('button', { name: '예시 시초 돌파 보관' }).click()
  const other = page.getByRole('dialog', { name: '예시 시초 돌파 보관' })
  await other.getByLabel('근거').fill('근거')
  await other.getByRole('button', { name: '보관', exact: true }).click()
  await expect(other.getByRole('alert')).toHaveText('켜진 배정이 있어 보관할 수 없습니다. 자동매매 배정에서 먼저 끄세요.')
  // A refusal of the server is about the strategy, not the words typed: the field stays valid.
  await expect(other.getByLabel('근거')).not.toHaveAttribute('aria-invalid', 'true')
  await other.getByRole('button', { name: '취소' }).click()
  await expect(other).toBeHidden()
  await expect(page.getByRole('region', { name: '보관함에 있는 전략' })).toHaveCount(0)
})

test('strategies: a read-only viewer reads the archive and its evidence but gets no button to change it', async ({ page }) => {
  const state: Record<string, any> = { user: 'investor', viewer: true, signupOpen: false, accounts: [], myfinRules: [], backtests: [],
    archives: { 2: { archived_at: '2026-12-10T03:00:00Z', category: 'no_alpha', reason: '거래 120건, 거래당 -0.3%.' } },
    trading: { halted: true, watcher_seen_at: null, plans: [], assignments: [], account: null } }
  await serve(page, state)
  await page.goto('/#/strategy?strategy=2')
  const archive = page.getByRole('region', { name: '보관함에 있는 전략' })
  await expect(archive).toContainText('거래 120건, 거래당 -0.3%.')
  await expect(archive.getByRole('button')).toHaveCount(0)
  await page.goto('/#/strategy?strategy=1')
  await expect(page.locator('#strategy-title')).toHaveText('예시 시초 돌파')
  await expect(page.getByRole('button', { name: '예시 시초 돌파 보관' })).toHaveCount(0)
})

test('today: with two accounts and long names the profit column stays in view, a guard says whether it sells all, and a plan sold by hand has no made-up profit', async ({ page }) => {
  const base = { strategy_name: null, version_no: null, close_reason: null, closed_at: null, stop_pct: '0', trail_pct: '0', exit_time: '15:20', trade_date: '2026-11-27', events: [] }
  const guard = (steps: { sell_pct: number }[]) => ({ steps: steps.map((s) => ({ trigger_pct: 5, floor_pct: 2, ...s })) })
  const schedule = { line_krw: null, entry_from: null, entry_until: null, price_krw: 104000, price_at: '2026-11-30T02:59:00Z', entry_price_krw: 100000, estimated: false, stop_price_krw: null, trail_price_krw: null,
    breakeven_from_krw: null, step2_from_krw: null, step2_trail_pct: null, guard_floor_krw: 102000, guard_next_krw: null, exit_day: null, exit_time: null }
  const all = { ...base, plan_id: '21', account_id: '7', symbol: '005930', name: '삼성전자', state: 'holding', held_qty: 4, avg_entry_krw: '100000', bought_krw: '400000', sold_krw: '0', profit_guard: guard([{ sell_pct: 100 }]), schedule, orders: [] }
  const part = { ...all, plan_id: '22', account_id: '8', symbol: '000660', name: 'SK하이닉스', profit_guard: guard([{ sell_pct: 50 }]),
    orders: [{ intent_id: '9', purpose: 'entry', qty: 1, limit_price_krw: '1', status: 'held', hold_reason: 'awaiting_reconcile', reason: null, broker_order_no: null, filled_qty: 0, order_id: null }] }
  // NAVER's last minute bar is from Friday: its value is said with that day.
  const partFree = { ...part, plan_id: '23', symbol: '035420', name: 'NAVER', orders: [], schedule: { ...schedule, price_at: '2026-11-27T06:29:00Z' } }
  // The investor sold this guarded stock in the broker's app. The server closed the plan and kept no sale on it.
  const byHand = { ...all, plan_id: '24', trade_date: '2026-11-30', symbol: '066570', name: 'LG전자', state: 'closed', close_reason: 'manual', closed_at: '2026-11-30T01:00:00Z', held_qty: 0, avg_entry_krw: '100000', bought_krw: '100000', sold_krw: '0', schedule: undefined }
  await serve(page, { user: 'investor', signupOpen: false, accounts: [], planRows: [], trading: { halted: false, watcher_seen_at: new Date().toISOString(), plans: [all, part, partFree, byHand], assignments: [],
    account: { account_id: '7', account_alias: '한국투자증권 연금저축 장기 계좌', broker: 'kis', connection_status: 'connected', orders_supported: true, auto_enabled: true, max_order_krw: '150000', daily_loss_limit_krw: null, stop: null } } })
  await page.goto('/#/monitor')
  const table = page.locator('main[data-screen="monitor"]').getByRole('table', { name: '오늘의 매매 계획' })
  const row = (name: string) => table.getByRole('row').filter({ hasText: name })
  await expect(row('삼성전자')).toContainText('102,000원 이하면, 모두 매도')
  await expect(row('NAVER')).toContainText('102,000원 이하면, 설정한 비중 매도')
  await expect(row('SK하이닉스')).toContainText('매수 보류, 접수를 확인 중인 주문이 있음')
  await expect(row('LG전자')).not.toContainText('-100,000원')
  await expect(row('LG전자')).toContainText('미확인')
  // 4 shares bought at 100,000 and worth 104,000 now: +16,000 before fees and taxes.
  await expect(row('삼성전자')).toContainText('+16,000원')
  await expect(row('NAVER').getByTitle('11.27 시세', { exact: true })).toHaveText('104,000')
  // Two prices are of today and one of 11.27: the sum includes that day, it is not that day's.
  await expect(page.getByLabel('매매 계획 현황')).toContainText('+48,000원 11.27 시세 포함')
  if (test.info().project.name.endsWith('desktop')) {
    await expect(table.getByRole('columnheader', { name: '계좌' })).toBeVisible()
    await expect(row('삼성전자').getByTitle('한국투자증권 연금저축 장기 계좌')).toBeVisible()
    await expect(table.getByRole('columnheader', { name: '손익 합계' })).toBeInViewport({ ratio: 1 })
    const heights = await table.locator('tbody tr').evaluateAll((list) => list.map((r) => r.getBoundingClientRect().height))
    expect(Math.max(...heights)).toBeLessThanOrEqual(56)
  }
  if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + '/monitor-accounts-' + test.info().project.name + '.png', fullPage: true })
})

test('today: a long strategy name and a long next step are cut in their cells, and the stop and take-profit prices stay inside the card', async ({ page }) => {
  const schedule = { line_krw: null, entry_from: null, entry_until: null, price_krw: 1004000, price_at: '2026-11-30T02:59:00Z', entry_price_krw: 1000000, estimated: false, stop_price_krw: '960000', trail_price_krw: null,
    breakeven_from_krw: null, step2_from_krw: '1038007', step2_trail_pct: '3', guard_floor_krw: null, guard_next_krw: '1038007', exit_day: null, exit_time: null }
  // A stock bought by hand under both guards: the longest strategy name a row has, and a next step with a seven-digit price.
  const guarded = { plan_id: '31', trade_date: '2026-11-27', strategy_name: null, version_no: null, account_id: '7', symbol: '000660', name: 'SK하이닉스', state: 'holding', close_reason: null, closed_at: null, held_qty: 12, avg_entry_krw: '1000000', bought_krw: '12000000', sold_krw: '0',
    stop_pct: '4.000', trail_pct: '3.000', exit_time: '15:20', profit_guard: { steps: [{ trigger_pct: 5, floor_pct: 2, sell_pct: 40 }] }, close_stop_sell_pct: 30, schedule, orders: [], events: [] }
  const other = { ...guarded, plan_id: '32', account_id: '8', symbol: '207940', name: '삼성바이오로직스', strategy_name: '시초 돌파 추세 추종과 거래량 확인', version_no: 12, profit_guard: null, close_stop_sell_pct: null }
  await serve(page, { user: 'investor', signupOpen: false, accounts: [], planRows: [], trading: { halted: false, watcher_seen_at: new Date().toISOString(), plans: [guarded, other], assignments: [],
    account: { account_id: '7', account_alias: '한국투자증권 연금저축 장기 계좌', broker: 'kis', connection_status: 'connected', orders_supported: true, auto_enabled: true, max_order_krw: '150000', daily_loss_limit_krw: null, stop: null } } })
  await page.goto('/#/monitor')
  const card = page.locator('main[data-screen="monitor"]').getByRole('region', { name: /오늘의 매매 계획/ })
  const table = card.getByRole('table', { name: '오늘의 매매 계획' })
  const row = table.getByRole('row').filter({ hasText: 'SK하이닉스' })
  await expect(row.getByTitle('직접 매수, 수익 보전과 마감 손절')).toBeVisible()
  await expect(row.getByTitle('1,038,007원 닿으면, 수익 보전 시작')).toBeAttached()
  await expect(row).toContainText('960,000')
  await oneLine(table)
  if (test.info().project.name.endsWith('desktop')) {
    // Every column, the last two prices too, sits inside the card without scrolling the table sideways.
    const cardBox = (await card.boundingBox())!
    for (const name of ['손절가', '익절가']) {
      const head = (await table.getByRole('columnheader', { name }).boundingBox())!
      expect(head.x + head.width).toBeLessThanOrEqual(cardBox.x + cardBox.width)
    }
    expect(await table.locator('..').evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1)
    const cell = row.getByRole('cell').filter({ hasText: '960,000' }).last()
    await expect(cell).toBeInViewport({ ratio: 1 })
  }
  if (process.env.SHOTS) await card.screenshot({ path: process.env.SHOTS + '/monitor-long-' + test.info().project.name + '.png' })
})

test('assign: an archived strategy is not offered for a new assignment, and the chosen version is the one sent and shown', async ({ page }) => {
  const versions = [{ version_id: '1', version_no: 1, status: 'passed', note: '', params: {} }, { version_id: '5', version_no: 3, status: 'passed', note: '', params: {} }]
  const sent: string[] = []
  page.on('request', (request) => { if (request.url().endsWith('/api/assignments') && request.method() === 'POST') sent.push(request.postDataJSON().version_id) })
  // Archived, the strategy cannot trade: the server refuses it, so the screen does not offer it.
  await serve(page, { user: 'investor', signupOpen: false, accounts: [], versions, archives: { '1': { archived_at: '2026-11-20T00:00:00Z', category: 'weak', reason: '예시' } } })
  await page.goto('/#/assign')
  const assign = page.locator('main[data-screen="assign"]').getByRole('region', { name: '배정' })
  await expect(assign.getByRole('button', { name: '배정 추가' })).toBeDisabled()
  await expect(assign).toContainText('배정할 수 있는 통과 버전이 없습니다.')
  await expect(assign.getByRole('link', { name: '전략 목록' })).toHaveAttribute('href', '#/strategies')
  await serve(page, { user: 'investor', signupOpen: false, accounts: [], versions })
  await page.reload()
  await assign.getByRole('button', { name: '배정 추가' }).click()
  const form = page.getByRole('dialog', { name: '배정 추가' })
  await form.getByLabel('전략 버전').selectOption({ label: '예시 시초 돌파 v3' })
  await form.getByLabel('예산 (원)').fill('300000')
  await form.getByRole('button', { name: '배정 추가' }).click()
  await expect(assign.getByRole('row').filter({ hasText: '예시 시초 돌파' })).toContainText('v3')
  expect(sent).toEqual(['5'])
})

test('today: a day whose only plan was an earlier one that closed still shows its close and the realized profit', async ({ page }) => {
  // /trading lists nothing: no plan was made today and the earlier plan closed this morning. The plan record has it.
  await serve(page, { user: 'investor', signupOpen: false, accounts: [], todayRealized: 5000, planRows: [{ plan_id: '3', trade_date: '2026-11-27', closed_at: '2026-11-30T01:00:00Z' }],
    trading: { halted: false, watcher_seen_at: new Date().toISOString(), plans: [], assignments: [], account: null } })
  await page.goto('/#/monitor')
  const summary = page.getByLabel('매매 계획 현황')
  await expect(summary.locator('dt')).toHaveText(['보유 중', '오늘 새 계획', '오늘 종료', '오늘 실현손익', '보유 평가손익'])
  await expect(summary.locator('dd')).toHaveText(['0건', '0건', '1건', '+5,000원 모든 매매, 수수료와 세금 뺀 값', '0원'])
  await expect(page.getByText('오늘 만든 매매 계획이 없습니다.')).toBeVisible()
})

test('today: a guard over shares bought by hand keeps its profit unknown once the cost was rewritten, and its orders and closes are named as they are', async ({ page }) => {
  const base = { strategy_name: null, version_no: null, close_reason: null, closed_at: null, stop_pct: '0', trail_pct: '0', exit_time: '15:20', trade_date: '2026-11-30', profit_guard: { steps: [{ trigger_pct: 5, floor_pct: 2, sell_pct: 40 }] } }
  const fresh = { line_krw: null, entry_from: null, entry_until: null, price_krw: 10000, price_at: '2026-11-30T02:59:00Z', entry_price_krw: 10000, estimated: false, stop_price_krw: null, trail_price_krw: null,
    breakeven_from_krw: null, step2_from_krw: null, step2_trail_pct: null, guard_floor_krw: null, guard_next_krw: null, exit_day: null, exit_time: null }
  const sale = { intent_id: 's1', purpose: 'exit', qty: 4, limit_price_krw: '11000', status: 'done', hold_reason: null, reason: null, broker_order_no: '1', filled_qty: 4, order_id: '1' }
  const soldAt = { at: '2026-11-30T00:30:00Z', kind: 'filled', detail: { qty: 4, price: '11000', held: 6 } }
  // 10 shares at 10,000, 4 sold at 11,000: +4,000. Nothing changed the cost after the sale.
  const kept = { ...base, plan_id: '41', account_id: '7', symbol: '005930', name: '삼성전자', state: 'holding', held_qty: 6, avg_entry_krw: '10000', bought_krw: '100000', sold_krw: '44000', schedule: fresh, orders: [sale], events: [soldAt] }
  // Then 6 more bought at 14,000 in the broker's app: the server rewrote the average to 12,000 and the cost to 192,000.
  const rebought = { ...kept, plan_id: '42', symbol: '000660', name: 'SK하이닉스', held_qty: 12, avg_entry_krw: '12000', bought_krw: '192000', schedule: { ...fresh, price_krw: 12000 },
    events: [soldAt, { at: '2026-11-30T01:30:00Z', kind: 'own_shares_followed', detail: { held_before: 6, held: 12, avg_entry_krw: '12000' } }] }
  // The plan says it holds more than it bought and sold: its record misses a trade.
  const more = { ...kept, plan_id: '43', symbol: '035420', name: 'NAVER', held_qty: 12, sold_krw: '0', orders: [], events: [] }
  // Its sell order is being sent; the broker does not have it yet.
  const sending = { ...kept, plan_id: '44', symbol: '066570', name: 'LG전자', state: 'exiting', orders: [{ ...sale, intent_id: 's2', status: 'sending', filled_qty: 0 }], sold_krw: '0', held_qty: 10, events: [] }
  // A closing stop only, no guard: checked after the close, sold at the next session.
  const closing = { ...kept, plan_id: '45', symbol: '051910', name: 'LG화학', profit_guard: null, close_stop_sell_pct: 30, held_qty: 10, sold_krw: '0', orders: [], events: [], schedule: { ...fresh, price_at: '2026-11-27T06:29:00Z' } }
  // The guard was removed: the server closes the plan and keeps the count it had.
  const removed = { ...kept, plan_id: '46', symbol: '035720', name: '카카오', state: 'closed', close_reason: 'manual', closed_at: '2026-11-30T02:00:00Z', held_qty: 6, schedule: undefined }
  await serve(page, { user: 'investor', signupOpen: false, accounts: [], planRows: [], trading: { halted: false, watcher_seen_at: new Date().toISOString(), plans: [kept, rebought, more, sending, closing, removed], assignments: [],
    account: { account_id: '7', account_alias: '한투 계좌', broker: 'kis', connection_status: 'connected', orders_supported: true, auto_enabled: true, max_order_krw: '150000', daily_loss_limit_krw: null, stop: null } } })
  await page.goto('/#/monitor')
  const table = page.locator('main[data-screen="monitor"]').getByRole('table', { name: '오늘의 매매 계획' })
  const row = (name: string) => table.getByRole('row').filter({ hasText: name })
  await expect(row('삼성전자')).toContainText('+4,000원')
  await expect(row('SK하이닉스')).toContainText('미확인')
  await expect(row('SK하이닉스')).not.toContainText('-4,000원')
  await expect(row('NAVER')).toContainText('미확인')
  await expect(row('LG전자')).toContainText('지금, 매도 전송 중')
  await expect(row('LG화학')).toContainText('마감 기준가 이탈 시, 다음 정규장에 매도 검토')
  await expect(row('카카오')).toContainText('종료 때 6주')
  await row('카카오').getByRole('link', { name: '카카오 계획 상세' }).click()
  const detail = page.locator('main[data-screen="monitor"]').getByRole('region', { name: /카카오/ })
  await expect(detail.locator('div').filter({ has: page.locator('dt', { hasText: /^보유$/ }) }).locator('dd')).toHaveText('종료 때 6주')
  await expect(detail.locator('div').filter({ has: page.locator('dt', { hasText: '평가손익' }) }).locator('dd')).toHaveText('평가 대상 아님')
  // A price of an earlier day is not called 지금 in the plan's schedule.
  await page.goto('/#/monitor?plan=45')
  const timeline = page.getByRole('region', { name: '이 계획의 일정' })
  await expect(timeline).toContainText('마지막 시세')
  await expect(timeline).toContainText('11.27 15:29 기준')
  await expect(timeline).not.toContainText('지금')
})

test('today: with automatic selling off, a pending buy whose answer is not known, and a closing stop after a sale, the screen says only what the server will do', async ({ page }) => {
  const sched = { line_krw: '85000', entry_from: '09:05', entry_until: '14:30', price_krw: 101000, price_at: '2026-11-30T02:59:00Z', entry_price_krw: 100000, estimated: false, stop_price_krw: null, trail_price_krw: null,
    breakeven_from_krw: null, step2_from_krw: null, step2_trail_pct: null, guard_floor_krw: 102000, guard_next_krw: null, exit_day: null, exit_time: null }
  const base = { strategy_name: null, version_no: null, close_reason: null, closed_at: null, stop_pct: '0', trail_pct: '0', exit_time: '15:20', trade_date: '2026-11-30', account_id: '7', events: [] }
  const entry = (status: string) => ({ intent_id: 'b' + status, purpose: 'entry', qty: 3, limit_price_krw: '85000', status, hold_reason: null, reason: null, broker_order_no: null, filled_qty: 0, order_id: null })
  // 1. 4 shares under a guard whose floor is passed, in an account whose automatic selling is off.
  const guarded = { ...base, plan_id: '71', symbol: '005930', name: '삼성전자', state: 'holding', held_qty: 4, avg_entry_krw: '100000', bought_krw: '400000', sold_krw: '0', profit_guard: { steps: [{ trigger_pct: 5, floor_pct: 2, sell_pct: 100 }] }, schedule: sched, orders: [] }
  // 2. A buy sent whose answer was lost, and one still being sent: the plan still says waiting.
  const lost = { ...base, plan_id: '72', strategy_name: '예시 돌파', version_no: 2, symbol: '000660', name: 'SK하이닉스', state: 'waiting', held_qty: 0, avg_entry_krw: null, bought_krw: '0', sold_krw: '0', schedule: { ...sched, guard_floor_krw: null }, orders: [entry('unknown')] }
  const sending = { ...lost, plan_id: '73', symbol: '035420', name: 'NAVER', orders: [entry('sending')] }
  // 3. A closing stop of 50% on what was held at the close.
  const closing = { ...guarded, plan_id: '74', symbol: '051910', name: 'LG화학', profit_guard: null, close_stop_sell_pct: 50, held_qty: 5, schedule: { ...sched, guard_floor_krw: null } }
  await serve(page, { user: 'investor', signupOpen: false, accounts: [], planRows: [], trading: { halted: false, watcher_seen_at: new Date().toISOString(), plans: [guarded, lost, sending, closing], assignments: [],
    account: { account_id: '7', account_alias: '한투 계좌', broker: 'kis', connection_status: 'connected', orders_supported: true, auto_enabled: true, auto_sell_enabled: false, max_order_krw: '150000', daily_loss_limit_krw: null, stop: null } } })
  await page.goto('/#/monitor')
  const table = page.locator('main[data-screen="monitor"]').getByRole('table', { name: '오늘의 매매 계획' })
  const row = (name: string) => table.getByRole('row').filter({ hasText: name })
  await expect(row('삼성전자')).toContainText('자동매도 꺼짐, 매도 주문 안 냄')
  await expect(row('삼성전자')).not.toContainText('모두 매도')
  await expect(row('SK하이닉스')).toContainText('지금, 매수 접수 확인 중')
  await expect(row('NAVER')).toContainText('지금, 매수 전송 중')
  for (const name of ['SK하이닉스', 'NAVER']) await expect(row(name)).not.toContainText('돌파하면 매수')
  await page.goto('/#/monitor?plan=74')
  const timeline = page.getByRole('region', { name: '이 계획의 일정' })
  await expect(timeline).toContainText('목표는 마감 때 보유 수량의 50%(소수점 아래 버림)이고, 마감 뒤에 이미 판 수량은 목표에서 뺍니다.')
  await expect(timeline).toContainText('실제 주문 수량은 서버가 그때 정하며 0주일 수 있습니다')
  await expect(timeline).not.toContainText('보유 수량의 50%를 팝니다')
})

test('rounds: a stop is a grey result whatever its profit, an all-empty signal column is hidden, and result names are explained without a mouse', async ({ page }) => {
  const row = (id: string, extra: Record<string, unknown>) => ({ plan_id: id, trade_date: '2026-11-30', account_id: '7', account_alias: '한투 계좌', symbol: '005930', name: '삼성전자', strategy_name: '예시 추세', version_no: 10,
    state: 'closed', close_reason: 'stop', signal_at: null, entry_qty: 9, bought_krw: 91980, sold_krw: 92100, pnl_krw: 120, closed_at: '2026-11-30T01:10:00Z', ...extra })
  const state: Record<string, any> = { user: 'investor', signupOpen: false, accounts: [],
    planRows: [row('41', {}), row('42', { symbol: '000660', name: 'SK하이닉스', close_reason: 'expired', entry_qty: 0, bought_krw: 0, sold_krw: 0, pnl_krw: null })] }
  await serve(page, state)
  await page.goto('/#/log')
  const main = page.locator('main[data-screen="log"]')
  const table = main.getByRole('table', { name: '회차 실행 이력' })
  // A stop that ended in profit: no green check, and the profit column carries the gain.
  const stopped = table.getByRole('row').filter({ hasText: '삼성전자' })
  await expect(stopped.locator('.badge')).toHaveText('손절')
  await expect(stopped.locator('.badge')).toHaveClass(/\bnone\b/)
  await expect(stopped).toContainText('+120원')
  // No round had a signal time, so the column is not drawn.
  await expect(table.getByRole('columnheader', { name: '신호 시각' })).toHaveCount(0)
  // The names on screen open their meaning by keyboard.
  await main.getByRole('button', { name: '회차와 결과 이름 설명' }).focus()
  await page.keyboard.press('Enter')
  const meaning = main.getByRole('note', { name: '회차와 결과 이름 설명' })
  await expect(meaning).toBeVisible()
  await expect(meaning).toContainText('가격이 손절선에 닿아 낸 매도 주문으로 끝났습니다.')
  await expect(meaning).toContainText('진입 없이 마감')
  await oneLine(table)
})

test('the plan log keeps the direction of a price difference smaller than the unit shown, and sums that are not zero', async ({ page }) => {
  const fillOf = (id: number, extra: Record<string, unknown>) => ({ fill_id: String(id), order_id: String(100 + id), plan_id: '31', executed_at: '2026-11-30T00:22:10Z', account_alias: '한투 계좌', symbol: '005930', name: '삼성전자',
    purpose: 'entry', reason: null, strategy_name: '예시 추세', version_no: 10, limit_price_krw: 10260, granularity: 'order_total', missing: null, ...extra })
  const prices = [
    fillOf(2, { purpose: 'exit', reason: 'trail', executed_at: '2026-11-30T01:11:05Z', expected_price_krw: 10300, fill_price_krw: 10299.6, fill_qty: 9, diff_krw: 0.4, diff_pct: 0.004, cost_krw: 3.6 }),
    fillOf(1, { expected_price_krw: 10210, fill_price_krw: 10200, fill_qty: 9, diff_krw: -10, diff_pct: -0.098, cost_krw: -90 }),
  ]
  await serve(page, { user: 'investor', signupOpen: false, accounts: [], prices } as any)
  await page.goto('/#/log')
  const card = page.locator('main[data-screen="log"]').getByRole('region', { name: '체결 가격 차이' })
  await expect(card).toContainText('주문을 정할 때 기록한 예상가와 실제 체결가를 비교합니다.')
  const fills = card.getByRole('table', { name: '체결별 가격 차이' })
  // 0.4원 worse per share is still worse: it is not rounded to 0원.
  await expect(fills.getByRole('row').filter({ hasText: '10:11' })).toContainText('불리 1원 미만')
  await expect(fills.getByRole('row').filter({ hasText: '09:22' })).toContainText('유리 10원')
  const version = card.getByRole('table', { name: '전략 버전별 체결 가격 차이' }).getByRole('row').filter({ hasText: '예시 추세 v10' })
  await expect(version).toContainText('유리 86원')
})

test('실시간 단타는 실전 주문의 호가를 체결가로 보이지 않고, 꺼짐과 연결과 장 시간을 구분해 빈 감시 목록을 설명한다', async ({ page }) => {
  const state: Record<string, any> = { user: 'investor', signupOpen: false, accounts: [] }
  await serve(page, state)
  // A Wednesday at 10:00 KST: market hours on a weekday.
  await page.clock.setFixedTime(new Date('2026-12-09T01:00:00Z'))
  await page.goto('/#/daytrade')
  await expect(page.getByRole('heading', { name: '실시간 단타', exact: true })).toBeVisible()
  const base = state.daytrade
  // A live buy has a quote and no fill: the record says 미확인, not the quote.
  base.events = [{ event_id: '11', trade_date: '2026-12-09', symbol: '091160', name: 'KODEX 반도체', mode: 'live', event_type: 'entry', reason: 'or_breakout', trigger_price_krw: '92300', quoted_price_krw: '92400',
    fill_price_krw: null, slippage_bps: null, qty: 10, pnl_krw: null, return_pct: null, latency_ms: 9, created_at: '2026-12-09T00:40:00Z' }]
  await page.reload()
  const log = page.getByRole('table', { name: '단타 신호와 체결 기록' })
  const live = log.getByRole('row').filter({ hasText: 'KODEX 반도체' })
  await expect(live).toContainText('미확인')
  await expect(live).not.toContainText('92,400')
  await expect(page.getByRole('region', { name: '신호와 체결 기록' })).toContainText('실전 주문의 체결가와 손익은 이 기록에 남지 않아')
  // The engine switched off: the empty list says so, whatever the hour.
  const watch = page.getByRole('region', { name: /실시간 감시 종목/ })
  base.session = { ...base.session, status: 'stopped', ws_connected: false, watchlist_state: [] }
  base.config = { ...base.config, enabled: false }
  await page.reload()
  await expect(watch).toContainText('실시간 단타가 꺼져 있어 감시하지 않습니다.')
  // Switched on but idle in market hours: a holiday or a setting not read yet, not a cause the screen can not know.
  base.config = { ...base.config, enabled: true }
  base.session = { ...base.session, status: 'idle' }
  await page.reload()
  await expect(watch).toContainText('휴장일이거나 감시 프로그램이 아직 새 설정을 읽지 않은 경우입니다.')
  // A connection error is named as the cause.
  base.session = { ...base.session, status: 'error' }
  await page.reload()
  await expect(watch).toContainText('실시간 시세에 연결하지 못해')
  // Saturday: no market.
  base.session = { ...base.session, status: 'idle' }
  await page.clock.setFixedTime(new Date('2026-12-12T01:00:00Z'))
  await page.reload()
  await expect(watch).toContainText('주말이라 장이 열리지 않습니다. 다음 거래일 08:55에 시세 연결을 시작하고 09:00 정규장부터 감시합니다.')
  // Saved on while the engine still reports stopped: the pill says it is waiting.
  base.session = { ...base.session, status: 'stopped' }
  await page.reload()
  await expect(page.locator('.dt-pills')).toContainText('켜는 중')
})

test('the sample market report does not link to a round and an order that the real records do not have', async ({ page }) => {
  await serve(page, { user: 'investor', signupOpen: false, accounts: [] })
  await page.goto('/#/market')
  const main = page.locator('main[data-screen="market"]')
  await expect(main).toContainText('이후 예시 계좌에서 2주가 체결됐습니다.')
  await expect(main.getByRole('link', { name: '09:30 회차 판단 기록' })).toHaveCount(0)
  await expect(main.getByRole('link', { name: '09:32:05 체결의 주문 상세' })).toHaveCount(0)
  await expect(main.getByRole('link', { name: '회차 실행 이력' })).toHaveAttribute('href', '#/log')
})

test('실시간 단타는 저장 전의 응답으로 실행 모드 적용을 알리지 않고, 엔진 상태와 다른 적용 안내를 지운다', async ({ page }) => {
  const state: Record<string, any> = { user: 'investor', signupOpen: false, accounts: [] }
  await serve(page, state)
  // The screen polls only when the test moves the clock, so it can hold an answer older than the engine.
  await page.clock.install()
  await page.goto('/#/daytrade')
  await expect(page.getByText('실시간 시세 연결됨')).toBeVisible()
  const pills = page.locator('.dt-pills')
  const status = page.getByRole('status').filter({ hasText: '실시간 단타' })
  const save = async (mode: 'shadow' | 'live') => {
    await page.getByRole('button', { name: '실행 모드' }).click()
    const dialog = page.getByRole('dialog', { name: '실시간 단타 실행 모드' })
    await dialog.getByLabel('실행 모드').selectOption(mode)
    await dialog.getByRole('button', { name: '저장' }).click()
    await expect(dialog).toBeHidden()
  }
  await save('live')
  await expect(status).toContainText('실전 주문으로 저장했습니다')
  // The engine switches to live while the screen still holds the answer where it ran 모의 실행. The user saves 모의 실행 again.
  state.daytrade.session.active_mode = 'live'
  await save('shadow')
  await expect(status).toContainText('모의 실행으로 저장했습니다')
  await expect(status).not.toContainText('적용됐습니다')
  await expect(pills).toContainText('실전 주문')
  await expect(pills).toContainText('모의 실행으로 바꾸는 중')
  // The engine applies it, and the next answer says so.
  state.daytrade.session.active_mode = 'shadow'
  await page.clock.runFor(3100)
  await expect(status).toContainText('실시간 단타가 모의 실행으로 적용됐습니다')
  // The engine runs live again: an applied notice that no longer holds is taken down.
  state.daytrade.session.active_mode = 'live'
  await page.clock.runFor(3100)
  await expect(pills).toContainText('실전 주문')
  await expect(page.getByText('모의 실행으로 적용됐습니다')).toHaveCount(0)
})

test('실시간 단타의 모의 손익은 조회한 기록의 범위를 이름에 밝히고 실전 기록 필터에서는 보이지 않는다', async ({ page }) => {
  const state: Record<string, any> = { user: 'investor', signupOpen: false, accounts: [] }
  await serve(page, state)
  await page.goto('/#/daytrade')
  await expect(page.getByRole('heading', { name: '실시간 단타', exact: true })).toBeVisible()
  const exitOf = (id: number, pnl: number) => ({ event_id: String(id), trade_date: '2026-12-09', symbol: '091160', name: 'KODEX 반도체', mode: 'shadow', event_type: 'exit', reason: 'stop',
    trigger_price_krw: '92300', quoted_price_krw: '92000', fill_price_krw: '92000', slippage_bps: '1.2', qty: 10, pnl_krw: String(pnl), return_pct: null, latency_ms: 10, created_at: '2026-12-09T01:00:00Z' })
  // A simulated loss of 50,000원 on the day.
  state.daytrade.events = [exitOf(20, -50000)]
  state.daytrade.summary = { ...state.daytrade.summary, exits: 1, net_pnl_krw: '-50000' }
  await page.reload()
  const metrics = page.getByRole('region', { name: '실시간 단타 운용' })
  await expect(metrics).toContainText('조회 기록 내 모의 손익')
  await expect(metrics).toContainText('-50,000원')
  // The filter names the simulated records 모의, the word the rows and the figures use.
  await expect(page.getByRole('group', { name: '기록 모드 필터' }).getByRole('button')).toHaveText(['전체', '모의', '실전'])
  await page.getByRole('group', { name: '기록 모드 필터' }).getByRole('button', { name: '모의' }).click()
  await expect(metrics).toContainText('-50,000원')
  // The live filter leaves no simulated record to sum: the figure is not shown as nothing.
  await page.getByRole('group', { name: '기록 모드 필터' }).getByRole('button', { name: '실전' }).click()
  await expect(metrics).not.toContainText('모의 손익')
  await expect(metrics).not.toContainText('-50,000원')
  // A day past the server's 200 records: the figure names the newest 200, not the day.
  await page.getByRole('group', { name: '기록 모드 필터' }).getByRole('button', { name: '전체' }).click()
  state.daytrade.events = Array.from({ length: 200 }, (_, n) => exitOf(100 + n, 50))
  state.daytrade.summary = { ...state.daytrade.summary, exits: 200, net_pnl_krw: '10000' }
  await page.reload()
  await expect(metrics).toContainText('최근 200건 기록 내 모의 손익')
  await expect(metrics).not.toContainText('조회 기록 내 모의 손익')
})

test('today: the server matches each plan its realized profit, counts every close of today, and says how many shares the guard and the closing stop sell', async ({ page }) => {
  const sched = { line_krw: null, entry_from: null, entry_until: null, price_krw: 10500, price_at: '2026-11-30T02:59:00Z', entry_price_krw: 10000, estimated: false, stop_price_krw: null, trail_price_krw: null,
    breakeven_from_krw: null, step2_from_krw: null, step2_trail_pct: null, guard_floor_krw: null, guard_next_krw: null, exit_day: null, exit_time: null }
  const base = { strategy_name: '예시 돌파', version_no: 2, close_reason: null, closed_at: null, stop_pct: '2', trail_pct: '3', exit_time: '15:20', trade_date: '2026-11-30', account_id: '7', state: 'holding',
    avg_entry_krw: '10000', events: [], orders: [] }
  // 10 bought, 4 sold. The server matched the sale at its cost and took off fees and taxes: +3,000. 6 held at +500 each: +3,000.
  const matched = { ...base, plan_id: '81', symbol: '005930', name: '삼성전자', held_qty: 6, bought_krw: '100000', sold_krw: '44000', realized_pnl_krw: 3000, realized_known: true, schedule: sched }
  // A sale by hand the server could not split between plans: unknown, whatever the plan's own record would add up to.
  const unknown = { ...matched, plan_id: '82', symbol: '000660', name: 'SK하이닉스', realized_pnl_krw: null, realized_known: false }
  // A guard whose floor sells 2 of 4 shares, and one held back by the halt.
  const guard = { ...base, plan_id: '83', symbol: '035420', name: 'NAVER', held_qty: 4, bought_krw: '40000', sold_krw: '0', realized_pnl_krw: 0, realized_known: true,
    profit_guard: { steps: [{ trigger_pct: 5, floor_pct: 2, sell_pct: 50 }] }, schedule: { ...sched, guard_floor_krw: 10200, guard_sell_pct: 50, guard_sell_qty: 2, guard_sell_reason: null } }
  const held = { ...guard, plan_id: '84', symbol: '066570', name: 'LG전자', schedule: { ...guard.schedule, guard_sell_qty: 0, guard_sell_reason: '전체 정지 중이라 매도 주문을 내지 않습니다.' } }
  // A closing stop with 3 shares left to sell now, and one whose sale is done.
  const closing = { ...base, plan_id: '85', symbol: '051910', name: 'LG화학', held_qty: 10, bought_krw: '100000', sold_krw: '0', realized_pnl_krw: 0, realized_known: true, close_stop_sell_pct: 30,
    schedule: { ...sched, close_stop_target_qty: 3 } }
  const done = { ...closing, plan_id: '86', symbol: '035720', name: '카카오', schedule: { ...sched, close_stop_target_qty: 0 } }
  const asked: string[] = []
  page.on('request', (r) => { if (r.url().includes('/api/trading/plans')) asked.push(r.url()) })
  await serve(page, { user: 'investor', signupOpen: false, accounts: [], planRows: [], trading: { halted: false, watcher_seen_at: new Date().toISOString(), closed_today_count: 4, plans: [matched, unknown, guard, held, closing, done], assignments: [],
    account: { account_id: '7', account_alias: '한투 계좌', broker: 'kis', connection_status: 'connected', orders_supported: true, auto_enabled: true, max_order_krw: '150000', daily_loss_limit_krw: null, stop: null } } })
  await page.goto('/#/monitor')
  const main = page.locator('main[data-screen="monitor"]')
  const summary = main.getByLabel('매매 계획 현황')
  await expect(summary.locator('div').filter({ has: page.locator('dt', { hasText: '오늘 종료' }) }).locator('dd')).toHaveText('4건')
  await expect(main).not.toContainText('최근 92일')
  expect(asked).toEqual([])
  const table = main.getByRole('table', { name: '오늘의 매매 계획' })
  const row = (name: string) => table.getByRole('row').filter({ hasText: name })
  await expect(row('삼성전자')).toContainText('+6,000원')
  await expect(row('삼성전자').getByText('+6,000원')).toHaveAttribute('title', '실현손익 +3,000원 수수료와 세금 뺀 값, 평가손익 +3,000원 수수료와 세금 전')
  await expect(row('SK하이닉스')).toContainText('미확인')
  await expect(row('NAVER')).toContainText('10,200원 이하면, 2주 매도')
  await expect(row('NAVER')).not.toContainText('설정한 비중')
  await expect(row('LG전자')).toContainText('10,200원 이하면, 매도 안 함, 전체 정지 중이라 매도 주문을 내지 않습니다')
  // The closing stop's count is what the next order would carry. The server sends it only after its checks, so it is not called a sale now.
  await expect(row('LG화학')).toContainText('마감 손절 추가 주문 대상 3주')
  await expect(row('LG화학')).not.toContainText('지금, 마감 손절')
  await expect(row('카카오')).toContainText('마감 손절, 지금 추가 주문 대상 없음')
  await oneLine(table)
  await page.goto('/#/monitor?plan=81')
  const facts = main.getByRole('region', { name: /삼성전자/ })
  await expect(facts.locator('div').filter({ has: page.locator('dt', { hasText: '실현손익' }) }).locator('dd')).toHaveText('+3,000원 수수료와 세금 뺀 값')
  await page.goto('/#/monitor?plan=82')
  await expect(main.getByRole('region', { name: /SK하이닉스/ }).locator('div').filter({ has: page.locator('dt', { hasText: '실현손익' }) }).locator('dd')).toHaveText('미확인 수수료와 세금 뺀 값')
  await page.goto('/#/monitor?plan=84')
  const timeline = main.getByRole('region', { name: '이 계획의 일정' })
  await expect(timeline).toContainText('10,200원 이하로 내리면 팔지 않습니다. 설정한 비중은 50%입니다. 전체 정지 중이라 매도 주문을 내지 않습니다')
  await page.goto('/#/monitor?plan=85')
  await expect(timeline).toContainText('지금 추가 주문 대상은 3주입니다. 서버가 최근 체결과 가격을 확인한 뒤 주문하며, 보낸 주문은 아래 주문 표에 나옵니다')
  await expect(timeline).not.toContainText('0주일 수 있습니다')
})

test('today: without the new figures of the server, the close count reads the plan record and its period is named', async ({ page }) => {
  await serve(page, { user: 'investor', signupOpen: false, accounts: [], planRows: [{ plan_id: '3', trade_date: '2026-11-27', closed_at: '2026-11-30T01:00:00Z' }],
    trading: { halted: false, watcher_seen_at: new Date().toISOString(), plans: [], assignments: [], account: null } })
  await page.goto('/#/monitor')
  const summary = page.getByLabel('매매 계획 현황')
  const closed = summary.locator('div').filter({ has: page.locator('dt', { hasText: '오늘 종료' }) }).locator('dd')
  await expect(closed).toHaveText('1건')
  await expect(closed).toHaveAttribute('title', '오늘 종료는 최근 92일 안에 만든 계획 가운데 오늘 끝난 계획만 셉니다.')
})

test('assign and strategy detail: each switched-on assignment says whether it can order now and why not, and the table still fits', async ({ page }) => {
  const row = (id: string, name: string, enabled: boolean, ordering?: { state: string; reason: string }) => ({
    assignment_id: id, account_id: '7', account_alias: id === '2' ? '키움 보조' : '한투 계좌', version_id: '2', strategy_key: 'example_range', strategy_name: name, version_no: 2, version_status: 'passed',
    universe: 'watch_group', watch_group_id: '1', watch_group_name: '반도체 대형', symbol_count: 1, budget_krw: '500000', max_positions: 2, enabled, plans_today: 0, plans_open: 0, ...(ordering ? { ordering } : {}),
  })
  const assignments = [
    row('1', '예시 시초 돌파', true, { state: 'on', reason: '새 계획을 만들 수 있습니다.' }),
    row('2', '예시 시초 돌파', true, { state: 'account_stopped', reason: '이 계좌의 자동 중지를 해제해야 새 계획을 만들 수 있습니다.' }),
    row('3', '법인 자사주 매집 스윙 장기 보유 버전', false, { state: 'account_off', reason: '배정이 꺼져 있습니다.' }),
  ]
  const versions = [{ version_id: '2', version_no: 2, status: 'passed', note: '', params: { hold_days: 0, exit_time: '15:20' } }]
  await serve(page, { user: 'investor', signupOpen: false, accounts: [{}], versions,
    trading: { halted: false, watcher_seen_at: '2026-11-30T02:59:30Z', plans: [], assignments,
      account: { account_id: '7', account_alias: '한투 계좌', broker: 'kis', connection_status: 'connected', orders_supported: true, auto_enabled: true, auto_sell_enabled: true, max_order_krw: '500000', daily_loss_limit_krw: null, stop: null } } })
  await page.goto('/#/assign')
  const table = page.locator('main[data-screen="assign"]').getByRole('table', { name: '전략 배정' })
  // The state is only whether the settings let the assignment make new plans, and the column says that much.
  await expect(table.getByRole('columnheader', { name: '새 계획', exact: true })).toBeVisible()
  await expect(table.getByRole('columnheader', { name: '주문', exact: true })).toHaveCount(0)
  const cell = (n: number) => table.locator('tbody tr').nth(n).locator('.assign-ordering')
  await expect(cell(0).locator('.badge')).toHaveText(test.info().project.name === 'live-mobile' ? '가능' : '설정상 가능', { useInnerText: true })
  await expect(cell(1)).toContainText(test.info().project.name === 'live-mobile' ? '불가' : '계좌 자동 중지', { useInnerText: true })
  await expect(cell(1)).toHaveAttribute('title', '이 계좌의 자동 중지를 해제해야 새 계획을 만들 수 있습니다.')
  await expect(cell(2)).toContainText(test.info().project.name === 'live-mobile' ? '꺼짐' : '배정 꺼짐', { useInnerText: true })
  const wrap = table.locator('..')
  for (const width of test.info().project.name === 'live-mobile' ? [390] : [1440, 1280, 1024, 768]) {
    await page.setViewportSize({ width, height: width === 390 ? 844 : 900 })
    await oneLine(table)
    expect(await wrap.evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1)
    const clipped = await table.evaluate((el) => {
      const box = el.parentElement!.getBoundingClientRect()
      return [...el.querySelectorAll('th, td, td button')].filter((node) => getComputedStyle(node).display !== 'none' && node.getBoundingClientRect().right > box.right + 1).length
    })
    expect(clipped, width + 'px').toBe(0)
    // The state's badge is whole inside its cell, which hides what runs over.
    const cut = await table.locator('.assign-ordering .badge').evaluateAll((list) => list.filter((b) => b.getBoundingClientRect().right > b.closest('td')!.getBoundingClientRect().right - 1).length)
    expect(cut, width + 'px').toBe(0)
    if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + '/assign-ordering-' + width + '.png', fullPage: true })
  }
  await page.goto('/#/strategy?strategy=1&version=2')
  const line = page.locator('.strategy-work-line')
  await expect(line).toContainText('이 버전의 배정이 한투 계좌에서 켜져 있습니다. 오늘 만든 계획과 주문은')
  await expect(line).toContainText('키움 보조의 배정은 켜져 있지만 계좌 자동 중지 상태라 새 매매 계획을 만들 수 없습니다. 이 계좌의 자동 중지를 해제해야 새 계획을 만들 수 있습니다.')
  await expect(line).not.toContainText('주문 가능')
  await expect(line).not.toContainText('실제로 주문하는지는')
})

test('strategies: a version brings its own formal run and real record, so the list asks for no run list and the real return is the version\'s', async ({ page }) => {
  const base = { or_minutes: 30, volume_basis: 'day', ratio: 1.5, chase_pct: 1, entry_until: '11:00', atr_days: 14, stop_atr_mult: 1, stop_min: 1.5, stop_max: 6, trail_atr_mult: 0.75, trail_min: 1, trail_max: 6, exit_time: '15:20', risk_pct: 1 }
  const formal = { run_id: '31', created_at: '2026-11-26T01:00:00Z', start_date: '2025-11-30', end_date: '2026-11-27', trades: null, return_pct: 7.5, profit_factor: 1.4, max_drawdown_pct: 3, verdict: 'passed' }
  const versions = [{ version_id: '1', version_no: 1, status: 'failed', note: '', params: base, latest_formal: null, real: { trades: 5, bought_krw: 500000, net_pnl_krw: -10000, return_pct: -2 } },
    { version_id: '2', version_no: 2, status: 'passed', note: '', params: { ...base, ratio: 2 }, latest_formal: formal, real: { trades: 3, bought_krw: 300000, net_pnl_krw: 6000, return_pct: 2 } }]
  const assignments = [{ assignment_id: '1', account_id: '7', account_alias: '한투 계좌', version_id: '2', strategy_name: '예시 시초 돌파', version_no: 2, version_status: 'passed', watch_group_id: '1', watch_group_name: '반도체 대형', symbol_count: 1, budget_krw: '500000', max_positions: 2, enabled: true, plans_today: 0, plans_open: 0 }]
  // The strategy's sum of every version is another figure, so the card shows the version's own.
  const performance = { backtest: null, real: { trades: 8, net_pnl_krw: -4000, return_pct: -0.5 } }
  const rule = (key: string, name: string, bought: number | null) => ({ rule_key: key, name, timeframe: 'DAILY', validation_status: 'PASSED', description: '', definition: { exit: null, slots: [] },
    sample_size: 100, profit_factor: '1.5', mdd_pct: '-10', avg_return_pct: '2', real_trades: 2, real_avg_return_pct: '1.5', real_net_pnl_krw: 9, real_bought_krw: bought })
  const asked: string[] = []
  page.on('request', (r) => { if (r.url().includes('/api/backtests?version_id=')) asked.push(r.url()) })
  await serve(page, { user: 'investor', signupOpen: false, accounts: [], versions, performance, backtests: [], myfinRules: [rule('BOUGHT', '매수금액 있는 룰', 225), rule('UNKNOWN', '매수금액 모르는 룰', null)],
    trading: { halted: true, watcher_seen_at: null, plans: [], assignments, account: { account_id: '7', account_alias: '한투 계좌', broker: 'kis', connection_status: 'connected', orders_supported: true, auto_enabled: false, max_order_krw: null, daily_loss_limit_krw: null, stop: null } } })
  await page.goto('/#/strategies')
  const main = page.locator('main[data-screen="strategies"]')
  const returns = main.getByRole('link', { name: '예시 시초 돌파', exact: true }).getByRole('group', { name: '예시 시초 돌파 수익률' })
  await expect(returns).toContainText('백테스트 수익률+7.50%')
  await expect(returns).toContainText('실현 수익률+2.00%')
  await expect(returns).not.toContainText('전 버전')
  await expect(returns).toContainText('기간 전체, 정식 검증, 거래 기록 없음, 손익비 1.40, 최대 낙폭 3%. 이 버전에서 매수한 뒤 종료된 매매 계획 3건, 수수료와 세금 전')
  expect(asked.filter((u) => u.endsWith('version_id=2'))).toEqual([])
  // An earlier rule with what its real trades bought: 9원 over 225원 is +4.00%. Without it the figure stays unknown.
  const bought = main.getByRole('link', { name: '매수금액 있는 룰', exact: true })
  // The earlier record sums every account that traded the rule, so it is not named like the investor's own return.
  await expect(bought).toContainText('전체 계좌 실현 수익률+4.00%')
  await expect(bought).toContainText('실제 거래 2건, 모든 계좌 합계, 매수금액 225원 대비, 거래당 평균 +1.50%')
  const unknown = main.getByRole('link', { name: '매수금액 모르는 룰', exact: true })
  await expect(unknown).toContainText('실현 수익률(전 버전)미확인')
  await expect(unknown).toContainText('실제 거래 2건, 거래당 평균 +1.50%')
  // The detail reads the basis of the status from the same run, though the run list has none of it.
  await page.goto('/#/strategy?strategy=1&version=2')
  const detail = page.locator('main[data-screen="strategy"]')
  await expect(detail.getByRole('link', { name: /2026\.11\.26 정식 검증, 2025\.11\.30부터 2026\.11\.27까지/ })).toHaveAttribute('href', '#/backtests?run=31')
  await expect(detail.getByRole('group', { name: '예시 시초 돌파 수익률' })).toContainText('실현 수익률+2.00%')
  // The version before has no formal run of the investor's and its own real record.
  await page.goto('/#/strategy?strategy=1&version=1')
  await expect(detail.getByRole('group', { name: '예시 시초 돌파 수익률' })).toContainText('실현 수익률-2.00%')
  await expect(detail.getByRole('group', { name: '예시 시초 돌파 수익률' })).toContainText('이 버전에서 매수한 뒤 종료된 매매 계획 5건')
})

test('실시간 단타의 당일 모의 손익은 서버가 준 하루 전체 값이고 필터와 200건 제한과 무관하다', async ({ page }) => {
  const state: Record<string, any> = { user: 'investor', signupOpen: false, accounts: [] }
  await serve(page, state)
  await page.clock.setFixedTime(new Date('2026-12-09T01:00:00Z'))
  await page.goto('/#/daytrade')
  await expect(page.getByRole('heading', { name: '실시간 단타', exact: true })).toBeVisible()
  // The newest records hold no simulated sell, but the day had three: -8,000원 in all.
  state.daytrade.summary = { ...state.daytrade.summary, exits: 0, net_pnl_krw: '0', shadow_day_pnl_krw: '-8000', shadow_day_exits: 3 }
  await page.reload()
  const metrics = page.getByRole('region', { name: '실시간 단타 운용' })
  await expect(metrics).toContainText('당일 모의 손익')
  await expect(metrics).toContainText('-8,000원 모의 청산 3건')
  await expect(metrics).not.toContainText('조회 기록 내')
  await page.getByRole('group', { name: '기록 모드 필터' }).getByRole('button', { name: '실전' }).click()
  await expect(metrics).toContainText('-8,000원 모의 청산 3건')
  // A sell whose profit is not recorded leaves the sum unknown, not a made-up number.
  state.daytrade.summary = { ...state.daytrade.summary, shadow_day_pnl_krw: null, shadow_day_exits: 3 }
  await page.reload()
  await expect(metrics).toContainText('당일 모의 손익미확인')
})

test('review: lifting and setting the halt reads the assignments again, and a failed read leaves their state of new plans unknown', async ({ page }) => {
  const assignments = [{ assignment_id: '1', account_id: '7', account_alias: '한투 계좌', version_id: '2', strategy_key: 'example_range', strategy_name: '예시 시초 돌파', version_no: 2, version_status: 'passed',
    universe: 'watch_group', watch_group_id: '1', watch_group_name: '반도체 대형', symbol_count: 1, budget_krw: '500000', max_positions: 2, enabled: true, plans_today: 0, plans_open: 0 }]
  const state: Record<string, any> = { user: 'investor', signupOpen: false, accounts: [{}],
    trading: { halted: true, watcher_seen_at: '2026-11-30T02:59:30Z', plans: [], assignments,
      account: { account_id: '7', account_alias: '한투 계좌', broker: 'kis', connection_status: 'connected', orders_supported: true, auto_enabled: true, auto_sell_enabled: true, max_order_krw: '500000', daily_loss_limit_krw: '100000', stop: null } } }
  await serve(page, state)
  // The server works the state out from the halt each time it is asked; `failRead` makes the next reads fail.
  let failRead = false
  await page.route('**/api/assignments', (route) => {
    if (route.request().method() !== 'GET') return route.fallback()
    if (failRead) return route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify({ error: { code: 'unavailable', message: '잠시 뒤 다시 시도하세요.' } }) })
    const t = state.trading
    const ordering = t.halted ? { state: 'halted', reason: '전체 정지를 풀어야 새 계획을 만들 수 있습니다.' } : { state: 'on', reason: '새 계획을 만들 수 있습니다.' }
    return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ assignments: t.assignments.map((a: object) => ({ ...a, ordering })), group_limit: 30, wide_symbol_count: 0, wide_strategy_keys: [] }) })
  })
  await page.goto('/#/assign')
  const main = page.locator('main[data-screen="assign"]')
  const halt = main.getByRole('region', { name: '자동 주문 상태' })
  const cell = main.getByRole('table', { name: '전략 배정' }).locator('tbody tr').first().locator('.assign-ordering')
  const mobile = test.info().project.name === 'live-mobile'
  await expect(cell).toContainText(mobile ? '불가' : '전체 정지', { useInnerText: true })
  // Lifting the halt: the row follows without a reload.
  await halt.getByRole('button', { name: '전체 정지 풀기' }).click()
  await page.getByRole('dialog', { name: '전체 정지 풀기' }).getByRole('button', { name: '전체 정지 풀기' }).click()
  await expect(halt.locator('.badge')).toHaveText('주문 허용')
  await expect(cell).toContainText(mobile ? '가능' : '설정상 가능', { useInnerText: true })
  // Setting it again: the same.
  await halt.getByRole('button', { name: '모든 자동 주문 멈추기' }).click()
  await expect(halt.locator('.badge')).toHaveText('전체 정지 중')
  await expect(cell).toContainText(mobile ? '불가' : '전체 정지', { useInnerText: true })
  // The read after a change fails: the state before the change is not shown as the state now.
  failRead = true
  await halt.getByRole('button', { name: '전체 정지 풀기' }).click()
  await page.getByRole('dialog', { name: '전체 정지 풀기' }).getByRole('button', { name: '전체 정지 풀기' }).click()
  await expect(halt.locator('.badge')).toHaveText('주문 허용')
  await expect(cell).toHaveText('미확인')
  await expect(cell).toHaveAttribute('title', '배정의 새 계획 상태를 다시 읽는 중이거나 읽지 못했습니다.')
})

test('review: on an older server a guard over shares bought by hand whose holding the server followed down keeps its realized profit unknown, not 0원', async ({ page }) => {
  const sched = { line_krw: null, entry_from: null, entry_until: null, price_krw: 10000, price_at: '2026-11-30T02:59:00Z', entry_price_krw: 10000, estimated: false, stop_price_krw: null, trail_price_krw: null,
    breakeven_from_krw: null, step2_from_krw: null, step2_trail_pct: null, guard_floor_krw: null, guard_next_krw: null, exit_day: null, exit_time: null }
  // 10 shares bought by hand at 10,000; 4 sold in the broker's app. The server followed the holding down to 6 and rewrote the cost to 60,000.
  // No realized_pnl_krw: the server is one that does not send it.
  const plan = { strategy_name: null, version_no: null, close_reason: null, closed_at: null, stop_pct: '0', trail_pct: '0', exit_time: '15:20', trade_date: '2026-11-30', plan_id: '91', account_id: '7',
    symbol: '005930', name: '삼성전자', state: 'holding', held_qty: 6, avg_entry_krw: '10000', bought_krw: '60000', sold_krw: '0', profit_guard: { steps: [{ trigger_pct: 5, floor_pct: 2, sell_pct: 100 }] },
    schedule: sched, orders: [], events: [{ at: '2026-11-30T01:30:00Z', kind: 'own_shares_followed', detail: { held_before: 10, held: 6, avg_entry_krw: '10000' } }] }
  await serve(page, { user: 'investor', signupOpen: false, accounts: [], planRows: [], trading: { halted: false, watcher_seen_at: new Date().toISOString(), plans: [plan], assignments: [],
    account: { account_id: '7', account_alias: '한투 계좌', broker: 'kis', connection_status: 'connected', orders_supported: true, auto_enabled: true, max_order_krw: '150000', daily_loss_limit_krw: null, stop: null } } })
  await page.goto('/#/monitor')
  const row = page.locator('main[data-screen="monitor"]').getByRole('table', { name: '오늘의 매매 계획' }).getByRole('row').filter({ hasText: '삼성전자' })
  await expect(row).toContainText('미확인')
  await expect(row).not.toContainText('0원')
  await page.goto('/#/monitor?plan=91')
  const facts = page.locator('main[data-screen="monitor"]').getByRole('region', { name: /삼성전자/ })
  await expect(facts.locator('div').filter({ has: page.locator('dt', { hasText: '실현손익' }) }).locator('dd')).toHaveText('미확인 수수료와 세금 전')
})

test('review: on an older server a simulated sell without a recorded profit leaves the sum unknown, and a live sell is not summed as simulated', async ({ page }) => {
  const state: Record<string, any> = { user: 'investor', signupOpen: false, accounts: [] }
  await serve(page, state)
  await page.goto('/#/daytrade')
  await expect(page.getByRole('heading', { name: '실시간 단타', exact: true })).toBeVisible()
  const exitOf = (id: number, mode: string, pnl: string | null) => ({ event_id: String(id), trade_date: '2026-12-09', symbol: '091160', name: 'KODEX 반도체', mode, event_type: 'exit', reason: 'stop',
    trigger_price_krw: '92300', quoted_price_krw: '92000', fill_price_krw: '92000', slippage_bps: '1.2', qty: 10, pnl_krw: pnl, return_pct: null, latency_ms: 10, created_at: '2026-12-09T01:00:00Z' })
  // The older server counts the missing profit as 0 and sends 5원; nothing says the day's own sum.
  state.daytrade.events = [exitOf(20, 'shadow', '5'), exitOf(21, 'shadow', null)]
  state.daytrade.summary = { trade_date: '2026-12-09', entries: 0, exits: 2, skips: 0, avg_slippage_bps: null, avg_latency_ms: null, net_pnl_krw: '5' }
  await page.reload()
  const metrics = page.getByRole('region', { name: '실시간 단타 운용' })
  await expect(metrics).toContainText('조회 기록 내 모의 손익미확인')
  await expect(metrics).not.toContainText('+5원')
  // A live sell's profit, even in a sum the server sends, is not a simulated one: only the simulated records are added.
  state.daytrade.events = [exitOf(20, 'shadow', '5'), exitOf(22, 'live', '1000')]
  state.daytrade.summary = { ...state.daytrade.summary, net_pnl_krw: '1005' }
  await page.reload()
  await expect(metrics).toContainText('조회 기록 내 모의 손익+5원')
  await expect(metrics).not.toContainText('1,005원')
})

test('review: the simulated profit names the day asked for, and while that day is read or when the read fails it shows no other day\'s figure', async ({ page }) => {
  const state: Record<string, any> = { user: 'investor', signupOpen: false, accounts: [] }
  await serve(page, state)
  await page.clock.setFixedTime(new Date('2026-12-09T01:00:00Z'))
  await page.goto('/#/daytrade')
  await expect(page.getByRole('heading', { name: '실시간 단타', exact: true })).toBeVisible()
  state.daytrade.summary = { ...state.daytrade.summary, shadow_day_pnl_krw: '-8000', shadow_day_exits: 3 }
  await page.reload()
  const metrics = page.getByRole('region', { name: '실시간 단타 운용' })
  await expect(metrics).toContainText('당일 모의 손익-8,000원 모의 청산 3건')
  // An earlier day: its own figure under its date.
  let fail = false
  await page.route('**/api/daytrade?*', async (route) => {
    const asked = new URL(route.request().url()).searchParams.get('trade_date')
    if (asked === '2026-12-09') return route.fallback()
    if (fail) return route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify({ error: { code: 'unavailable', message: '잠시 뒤 다시 시도하세요.' } }) })
    return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ...state.daytrade, events: [], summary: { ...state.daytrade.summary, trade_date: asked, shadow_day_pnl_krw: '1200', shadow_day_exits: 1 } }) })
  })
  const date = page.getByLabel('조회 날짜')
  await date.fill('2026-12-08')
  await expect(metrics).toContainText('12.08 모의 손익+1,200원 모의 청산 1건')
  await expect(metrics).not.toContainText('당일 모의 손익')
  // A day whose read fails: the 12.08 figure is not left under the 12.05 name.
  fail = true
  await date.fill('2026-12-05')
  await expect(metrics).toContainText('12.05 모의 손익미확인')
  await expect(metrics).not.toContainText('+1,200원')
})

test('review: a version whose closed plans bought nothing says no plan closed after a buy, not that none closed', async ({ page }) => {
  const versions = [{ version_id: '2', version_no: 2, status: 'passed', note: '', params: { hold_days: 0, exit_time: '15:20' }, latest_formal: null, real: null }]
  // The strategy did close plans, none of which bought anything: the server's version record is null.
  const performance = { backtest: null, real: { trades: 0, net_pnl_krw: 0, return_pct: null } }
  await serve(page, { user: 'investor', signupOpen: false, accounts: [], versions, performance, backtests: [], planRows: [{ plan_id: '5', trade_date: '2026-11-27', closed_at: '2026-11-27T05:00:00Z' }] })
  await page.goto('/#/strategies')
  const returns = page.locator('main[data-screen="strategies"]').getByRole('group', { name: '예시 시초 돌파 수익률' })
  await expect(returns).toContainText('이 버전에서 매수한 뒤 종료된 매매 계획이 없습니다')
  await expect(returns).not.toContainText('이 버전의 종료된 매매 계획이 없습니다')
})
