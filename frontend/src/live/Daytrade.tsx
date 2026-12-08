import { useCallback, useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { won } from '../orders'
import { Badge, DataTable, none, signClass } from '../strategy/Table'
import { Frame } from '../workspace/Frame'
import { Tabs } from '../workspace/Tabs'
import { ApiError, api, explain, kst, todayKst } from './api'
import { Icon } from './icons'
import { grouped, ungrouped } from './number'
import { readOnly } from './session'
import './daytrade.css'

interface DaytradeConfig {
  config_id: string
  enabled: boolean
  mode: 'shadow' | 'live'
  account_id: string | null
  version_id: string | null
  watch_group_id: string | null
  budget_krw: string
  max_positions: number
  updated_at: string
}

interface WatchRow {
  symbol: string
  name: string
  prev_close_krw: number | null
  price_krw: number | null
  ask1_krw: number | null
  bid1_krw: number | null
  or_high_krw: number | null
  or_low_krw: number | null
  gap_pct: number | null
  distance_pct: number | null
  state: string
  skip_reason: string | null
  entry_price_krw: number | null
  qty: number
  stop_krw: number | null
  trail_krw: number | null
  pnl_pct: number | null
  updated_at: string | null
}

interface DaytradeSession {
  status: 'idle' | 'connecting' | 'connected' | 'reconnecting' | 'error' | 'stopped'
  ws_connected: boolean
  subscribed_count: number
  tick_count: number
  last_tick_at: string | null
  heartbeat_at: string | null
  active_mode: 'shadow' | 'live'
  last_error: string | null
  watchlist_state: WatchRow[]
}

interface DaytradeEvent {
  event_id: string
  trade_date: string
  symbol: string
  name: string
  mode: 'shadow' | 'live'
  event_type: 'signal' | 'entry' | 'exit' | 'skip' | 'error'
  reason: string
  trigger_price_krw: string | null
  quoted_price_krw: string | null
  fill_price_krw: string | null
  slippage_bps: string | null
  qty: number
  pnl_krw: string | null
  return_pct: string | null
  latency_ms: number | null
  created_at: string
}

interface DaytradeSummary {
  trade_date: string
  entries: number
  exits: number
  skips: number
  avg_slippage_bps: number | null
  avg_latency_ms: number | null
  net_pnl_krw: string
}

interface AccountOption {
  account_id: string
  account_alias: string
  broker: string
  environment: string
  connection_status: string
}

interface VersionOption {
  version_id: string
  strategy_id: string
  strategy_key: string
  strategy_name: string
  version_no: number
  status: string
  note: string
  params: Record<string, number | string>
  backtest_run_id: string | null
  backtest_return_pct: number | null
  backtest_profit_factor: number | null
  backtest_mdd_pct: number | null
}

interface GroupOption {
  group_id: string
  name: string
  symbol_count: number
}

interface DaytradeData {
  today: string
  config: DaytradeConfig
  session: DaytradeSession
  summary: DaytradeSummary
  events: DaytradeEvent[]
  accounts: AccountOption[]
  versions: VersionOption[]
  groups: GroupOption[]
}

const statusMeta: Record<DaytradeSession['status'], { label: string; cls: string }> = {
  connected: { label: 'WebSocket 연결됨', cls: 'dt-pill ok' },
  connecting: { label: '연결 중', cls: 'dt-pill warn' },
  reconnecting: { label: '재연결 중', cls: 'dt-pill warn' },
  idle: { label: '장외 대기', cls: 'dt-pill idle' },
  stopped: { label: '중지됨', cls: 'dt-pill idle' },
  error: { label: '연결 오류', cls: 'dt-pill danger' },
}

const watchStateLabel: Record<string, [string, 'ok' | 'bad' | 'none']> = {
  warming: ['OR 형성 대기', 'none'],
  watching: ['돌파 감시', 'ok'],
  holding: ['보유 중', 'ok'],
  done: ['당일 완료', 'none'],
  skipped: ['진입 제외', 'none'],
  ineligible: ['조건 미달', 'bad'],
}

const reasonLabel: Record<string, string> = {
  or_breakout: 'OR 고점 돌파',
  stop: '손절 청산',
  trail: '추적 청산',
  time_1520: '15:20 일괄 청산',
  chase_exceeded: '추격 상한 초과',
  max_positions: '최대 슬롯 도달',
  gap_out_of_range: '시가 갭 범위 이탈',
  entry_cutoff: '오전 진입 마감',
  narrow_or: 'OR 변동폭 협소',
  price_below_min: '최소 주가 미달',
  turnover_low: '거래대금 미달',
  below_trend_ma: '추세선 아래',
  history_short: '이력 부족',
}

const eventTypeLabel: Record<DaytradeEvent['event_type'], [string, 'ok' | 'bad' | 'none']> = {
  entry: ['매수 진입', 'ok'],
  exit: ['매도 청산', 'none'],
  signal: ['신호 감지', 'ok'],
  skip: ['진입 포기', 'none'],
  error: ['오류', 'bad'],
}

const num = (v: number | string | null | undefined) => (v == null ? none : Math.round(Number(v)).toLocaleString('ko-KR'))
const pct = (v: number | string | null | undefined) => {
  if (v == null) return none
  const n = Number(v)
  const text = (n > 0 ? '+' : '') + n.toFixed(2) + '%'
  return <span className={signClass(text)}>{text}</span>
}

export function Daytrade({ params }: { params: URLSearchParams }) {
  const viewer = readOnly()
  const dialogRef = useRef<HTMLDialogElement>(null)
  const [data, setData] = useState<DaytradeData | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [formError, setFormError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const [refreshing, setRefreshing] = useState(false)
  const [day, setDay] = useState(() => params.get('date') || todayKst())
  const [modeFilter, setModeFilter] = useState<'all' | 'shadow' | 'live'>('all')

  // Dialog draft state
  const [draft, setDraft] = useState({
    enabled: false,
    mode: 'shadow' as 'shadow' | 'live',
    accountId: '',
    versionId: '',
    groupId: '',
    budget: '1,000,000',
    maxPositions: '3',
  })

  const load = useCallback(async (spin = false) => {
    if (spin) setRefreshing(true)
    try {
      const q = new URLSearchParams({ trade_date: day })
      if (modeFilter !== 'all') q.set('mode', modeFilter)
      const res = await api<DaytradeData>('GET', '/daytrade?' + q)
      setData(res)
      setError(null)
    } catch (e) {
      setError(explain(e))
    } finally {
      if (spin) setRefreshing(false)
    }
  }, [day, modeFilter])

  useEffect(() => {
    void load(false)
  }, [load])

  useEffect(() => {
    const id = window.setInterval(() => {
      if (document.visibilityState === 'visible') void load(false)
    }, 3000)
    return () => window.clearInterval(id)
  }, [load])

  function openSettings() {
    if (!data) return
    setDraft({
      enabled: data.config.enabled,
      mode: data.config.mode,
      accountId: data.config.account_id ?? '',
      versionId: data.config.version_id ?? '',
      groupId: data.config.watch_group_id ?? '',
      budget: grouped(data.config.budget_krw),
      maxPositions: String(data.config.max_positions),
    })
    setFormError(null)
    dialogRef.current?.showModal()
  }

  async function toggleEnabled() {
    if (!data || viewer || saving) return
    const next = !data.config.enabled
    if (next && (!data.config.account_id || !data.config.version_id || !data.config.watch_group_id)) {
      openSettings()
      setFormError('엔진을 켜기 전에 계좌, 전략 버전, 감시 그룹을 선택하세요.')
      return
    }
    setSaving(true)
    setNotice(null)
    setError(null)
    try {
      await api<DaytradeConfig>('PUT', '/daytrade/config', {
        enabled: next,
        mode: data.config.mode,
        account_id: data.config.account_id ? Number(data.config.account_id) : null,
        version_id: data.config.version_id ? Number(data.config.version_id) : null,
        watch_group_id: data.config.watch_group_id ? Number(data.config.watch_group_id) : null,
        budget_krw: Number(data.config.budget_krw),
        max_positions: data.config.max_positions,
      })
      setNotice(next ? '실시간 단타 엔진을 켰습니다. 데몬이 5초 안에 반영합니다.' : '실시간 단타 엔진을 중지했습니다.')
      await load(false)
    } catch (err) {
      setError(err instanceof ApiError ? explain(err) : '엔진 상태를 바꾸지 못했습니다.')
    } finally {
      setSaving(false)
    }
  }

  async function saveDialog(e: FormEvent) {
    e.preventDefault()
    if (viewer || saving) return
    const budgetVal = Number(ungrouped(draft.budget))
    const posVal = Number(ungrouped(draft.maxPositions))
    if (!Number.isFinite(budgetVal) || budgetVal <= 0) {
      setFormError('예산은 0보다 큰 금액을 입력하세요.')
      return
    }
    if (!Number.isInteger(posVal) || posVal < 1 || posVal > 10) {
      setFormError('동시 보유 슬롯은 1부터 10 사이 정수로 입력하세요.')
      return
    }
    setSaving(true)
    setFormError(null)
    setNotice(null)
    try {
      await api<DaytradeConfig>('PUT', '/daytrade/config', {
        enabled: draft.enabled,
        mode: draft.mode,
        account_id: draft.accountId ? Number(draft.accountId) : null,
        version_id: draft.versionId ? Number(draft.versionId) : null,
        watch_group_id: draft.groupId ? Number(draft.groupId) : null,
        budget_krw: budgetVal,
        max_positions: posVal,
      })
      dialogRef.current?.close()
      setNotice('실시간 단타 설정을 저장했습니다. 데몬이 5초 안에 새 설정을 반영합니다.')
      await load(false)
    } catch (err) {
      setFormError(err instanceof ApiError ? explain(err) : '설정을 저장하지 못했습니다.')
    } finally {
      setSaving(false)
    }
  }

  const activeAccount = data?.accounts.find((a) => a.account_id === data.config.account_id)
  const activeVersion = data?.versions.find((v) => v.version_id === data.config.version_id)
  const activeGroup = data?.groups.find((g) => g.group_id === data.config.watch_group_id)
  const draftVersion = data?.versions.find((v) => v.version_id === draft.versionId)
  const st = data ? statusMeta[data.session.status] : { label: '연결 확인 중', cls: 'dt-pill idle' }
  const pnlNum = data ? Number(data.summary.net_pnl_krw) : 0
  const pnlText = (pnlNum > 0 ? '+' : '') + won(pnlNum)
  const hb = data?.session.heartbeat_at ? kst(data.session.heartbeat_at) : null

  return (
    <Frame
      screen="daytrade"
      title="실시간 단타"
      params={params}
      caption={hb ? `데몬 하트비트 ${hb.date} ${hb.time}` : ''}
    >
      {error && (
        <p className="notice warn" role="alert">
          {error}
        </p>
      )}
      {notice && (
        <p className="notice" role="status">
          {notice}
        </p>
      )}
      {data?.session.last_error && (
        <p className="notice warn" role="alert">
          WebSocket 데몬 알림: {data.session.last_error}
        </p>
      )}

      {!data && error && (
        <section className="card">
          <div className="empty-state">
            <p role="alert">{error}</p>
            <button type="button" onClick={() => void load(true)}>
              다시 시도
            </button>
          </div>
        </section>
      )}

      {data && (
        <>
          <section className="card dt-overview" aria-labelledby="dt-overview-title">
            <div className="list-head dt-overview-head">
              <div className="dt-title-group">
                <h2 id="dt-overview-title">
                  {activeVersion ? `${activeVersion.strategy_name} v${activeVersion.version_no}` : '실시간 WebSocket 단타 엔진'}
                </h2>
                <div className="dt-pills">
                  <span className={st.cls}>
                    <span className="dt-dot" aria-hidden="true" />
                    {st.label}
                  </span>
                  <span className={data.config.mode === 'live' ? 'dt-pill danger' : 'dt-pill warn'}>
                    {data.config.mode === 'live' ? '실전 주문' : '섀도우 검증'}
                  </span>
                </div>
              </div>

              <div className="dt-actions">
                {activeVersion?.backtest_run_id && (
                  <a className="head-link" href={'#/backtests?run=' + activeVersion.backtest_run_id}>
                    백테스트 결과
                  </a>
                )}
                {!viewer && (
                  <button type="button" onClick={openSettings}>
                    설정 변경
                  </button>
                )}
                {!viewer && (
                  <button
                    type="button"
                    className={data.config.enabled ? 'dt-stop-btn' : 'primary'}
                    disabled={saving}
                    onClick={() => void toggleEnabled()}
                  >
                    {data.config.enabled ? '엔진 중지' : '엔진 켜기'}
                  </button>
                )}
                <button
                  type="button"
                  className={'icon-button' + (refreshing ? ' spinning' : '')}
                  aria-label="새로고침"
                  data-tip="새로고침"
                  onClick={() => void load(true)}
                >
                  <Icon name="refresh" />
                </button>
              </div>
            </div>

            <dl className="backtest-metrics dt-metrics" aria-label="실시간 단타 주요 지표">
              <div>
                <dt>구독 ETF</dt>
                <dd>{data.session.subscribed_count} / 40</dd>
              </div>
              <div>
                <dt>수신 틱</dt>
                <dd>{data.session.tick_count.toLocaleString('ko-KR')}</dd>
              </div>
              <div>
                <dt>오늘 진입과 청산</dt>
                <dd>
                  {data.summary.entries} / {data.summary.exits}
                </dd>
              </div>
              <div>
                <dt>실측 슬리피지</dt>
                <dd>{data.summary.avg_slippage_bps != null ? `${data.summary.avg_slippage_bps.toFixed(1)} bp` : none}</dd>
              </div>
              <div>
                <dt>당일 손익</dt>
                <dd className={pnlNum !== 0 ? signClass(pnlText) : undefined}>{pnlText}</dd>
              </div>
            </dl>

            <dl className="dt-config-strip" aria-label="현재 적용 설정">
              <div>
                <dt>계좌</dt>
                <dd>{activeAccount ? `${activeAccount.account_alias} (${activeAccount.environment === 'real' ? '실전' : '모의'})` : '미선택'}</dd>
              </div>
              <div>
                <dt>감시 그룹</dt>
                <dd>{activeGroup ? `${activeGroup.name} (${activeGroup.symbol_count}종목)` : '미선택'}</dd>
              </div>
              <div>
                <dt>예산과 슬롯</dt>
                <dd>
                  {won(Number(data.config.budget_krw))} (최대 {data.config.max_positions}슬롯)
                </dd>
              </div>
              <div>
                <dt>매매 규칙</dt>
                <dd>
                  {activeVersion
                    ? `OR ${String(activeVersion.params.or_minutes ?? 30)}분, 마감 ${String(activeVersion.params.entry_until ?? '11:00')}, 손절 ${String(activeVersion.params.stop_min ?? 1.5)}%, 청산 ${String(activeVersion.params.exit_time ?? '15:20')}`
                    : '전략 미선택'}
                </dd>
              </div>
            </dl>
          </section>

          <section className="card" aria-labelledby="dt-watch-title">
            <div className="list-head">
              <h2 id="dt-watch-title">
                종목별 실시간 ORB 감시 <small>가격 단위 원</small>
              </h2>
              <span className="dt-live-note">
                {data.session.ws_connected ? '장중 3초 자동 갱신' : '개장 시 08:55 자동 연결'}
              </span>
            </div>

            {data.session.watchlist_state.length > 0 ? (
              <DataTable
                label="실시간 ORB 감시 목록"
                grid
                compact
                columns={[
                  { label: '종목' },
                  { label: '현재가', numeric: true },
                  { label: '매도1호가', numeric: true, detail: true },
                  { label: 'OR 고점', numeric: true, detail: true },
                  { label: '이격', numeric: true },
                  { label: '상태' },
                  { label: '손절선', numeric: true, detail: true },
                  { label: '평가손익', numeric: true, detail: true },
                ]}
                rows={data.session.watchlist_state.map((r) => {
                  const [label, tone] = watchStateLabel[r.state] ?? [r.state, 'none' as const]
                  const stopShown = r.trail_krw && r.stop_krw ? Math.max(r.trail_krw, r.stop_krw) : r.stop_krw
                  return {
                    key: r.symbol,
                    cells: [
                      <span className="dt-stock-cell" key="name" title={`${r.name} (${r.symbol})`}>
                        <strong className="dt-stock-name">{r.name}</strong>
                        <small>{r.symbol}</small>
                      </span>,
                      num(r.price_krw),
                      num(r.ask1_krw),
                      num(r.or_high_krw),
                      pct(r.distance_pct),
                      <Badge key="st" tone={tone}>
                        {r.skip_reason && reasonLabel[r.skip_reason] ? reasonLabel[r.skip_reason] : label}
                      </Badge>,
                      num(stopShown),
                      pct(r.pnl_pct),
                    ],
                  }
                })}
              />
            ) : (
              <div className="empty-state">
                <p>감시 종목 기준선이 아직 없습니다. 설정 변경에서 계좌, 전략 버전, ETF 그룹을 선택하세요.</p>
                {!viewer && (
                  <button type="button" onClick={openSettings}>
                    설정 변경
                  </button>
                )}
              </div>
            )}
          </section>

          <section className="card" aria-labelledby="dt-log-title">
            <div className="list-head dt-log-head">
              <h2 id="dt-log-title">신호와 실측 슬리피지 기록</h2>
              <div className="dt-log-controls">
                <Tabs
                  label="기록 모드 필터"
                  views={[
                    { label: '전체', selected: modeFilter === 'all', select: () => setModeFilter('all') },
                    { label: '섀도우', selected: modeFilter === 'shadow', select: () => setModeFilter('shadow') },
                    { label: '실전', selected: modeFilter === 'live', select: () => setModeFilter('live') },
                  ]}
                />
                <input type="date" aria-label="조회 날짜" value={day} onChange={(e) => setDay(e.target.value)} />
              </div>
            </div>

            {data.events.length > 0 ? (
              <DataTable
                label="단타 신호와 체결 기록"
                grid
                compact
                columns={[
                  { label: '시각' },
                  { label: '모드', detail: true },
                  { label: '종목' },
                  { label: '구분' },
                  { label: '사유', detail: true },
                  { label: '기준가', numeric: true, detail: true },
                  { label: '체결가', numeric: true, detail: true },
                  { label: '슬리피지', numeric: true },
                  { label: '지연', numeric: true, detail: true },
                  { label: '손익', numeric: true, detail: true },
                ]}
                rows={data.events.map((ev) => {
                  const [tLabel, tTone] = eventTypeLabel[ev.event_type] ?? [ev.event_type, 'none' as const]
                  const evPnl = ev.pnl_krw != null ? Number(ev.pnl_krw) : null
                  const evPnlText = evPnl != null ? (evPnl > 0 ? '+' : '') + Math.round(evPnl).toLocaleString('ko-KR') : null
                  return {
                    key: ev.event_id,
                    cells: [
                      kst(ev.created_at).time,
                      ev.mode === 'live' ? '실전' : '섀도우',
                      <span className="dt-stock-name" key="nm" title={`${ev.name} (${ev.symbol})`}>
                        {ev.name || ev.symbol}
                      </span>,
                      <Badge key="tp" tone={tTone}>
                        {tLabel}
                      </Badge>,
                      reasonLabel[ev.reason] ?? (ev.reason || '-'),
                      num(ev.trigger_price_krw),
                      num(ev.fill_price_krw ?? ev.quoted_price_krw),
                      ev.slippage_bps != null ? `${Number(ev.slippage_bps).toFixed(1)}bp` : none,
                      ev.latency_ms != null ? `${ev.latency_ms}ms` : none,
                      evPnlText ? <span className={signClass(evPnlText)}>{evPnlText}</span> : none,
                    ],
                  }
                })}
              />
            ) : (
              <div className="empty-state">
                <p>선택한 날짜에 기록된 단타 신호나 체결이 없습니다.</p>
              </div>
            )}
          </section>
        </>
      )}

      <dialog ref={dialogRef} className="account-dialog dt-dialog" aria-labelledby="dt-dialog-title">
        <h2 id="dt-dialog-title">실시간 단타 설정</h2>
        <form className="work-form" onSubmit={saveDialog}>
          <label>
            실행 스위치
            <select
              value={draft.enabled ? 'on' : 'off'}
              onChange={(e) => setDraft({ ...draft, enabled: e.target.value === 'on' })}
            >
              <option value="on">켜짐 (장중 자동 연결)</option>
              <option value="off">꺼짐 (중지)</option>
            </select>
          </label>

          <label>
            실행 모드
            <select
              value={draft.mode}
              onChange={(e) => setDraft({ ...draft, mode: e.target.value as 'shadow' | 'live' })}
            >
              <option value="shadow">섀도우 (주문 미전송, 실틱과 슬리피지 기록)</option>
              <option value="live">실전 주문 (KIS 계좌 실체결)</option>
            </select>
          </label>

          {draft.mode === 'live' && (
            <p className="notice warn">
              실전 주문 모드는 실제 계좌로 주문을 보냅니다. 최소 3거래일 섀도우 검증 후 전환하세요.
            </p>
          )}

          <label>
            한국투자증권 계좌
            <select
              value={draft.accountId}
              onChange={(e) => setDraft({ ...draft, accountId: e.target.value })}
            >
              <option value="">계좌 선택</option>
              {(data?.accounts ?? []).map((a) => (
                <option key={a.account_id} value={a.account_id}>
                  {a.account_alias} ({a.environment === 'real' ? '실전' : '모의'}, {a.connection_status === 'connected' ? '연결됨' : '미연결'})
                </option>
              ))}
            </select>
          </label>

          <label>
            단타 전략 버전
            <select
              value={draft.versionId}
              onChange={(e) => setDraft({ ...draft, versionId: e.target.value })}
            >
              <option value="">전략 버전 선택</option>
              {(data?.versions ?? []).map((v) => (
                <option key={v.version_id} value={v.version_id}>
                  {v.strategy_name} v{v.version_no} ({v.status === 'passed' ? '검증 통과' : v.status === 'failed' ? '실패' : '미검증'}
                  {v.backtest_return_pct != null ? `, ${v.backtest_return_pct > 0 ? '+' : ''}${v.backtest_return_pct}%` : ''})
                </option>
              ))}
            </select>
          </label>

          {draftVersion && draftVersion.backtest_return_pct != null && (
            <p className="help">
              정식 백테스트: 수익률 {draftVersion.backtest_return_pct > 0 ? '+' : ''}
              {draftVersion.backtest_return_pct}%, 손익비 {draftVersion.backtest_profit_factor ?? '-'}, 최대 낙폭{' '}
              {draftVersion.backtest_mdd_pct ?? '-'}%
            </p>
          )}

          <label>
            감시 ETF 그룹 (최대 40종목)
            <select
              value={draft.groupId}
              onChange={(e) => setDraft({ ...draft, groupId: e.target.value })}
            >
              <option value="">관심 그룹 선택</option>
              {(data?.groups ?? []).map((g) => (
                <option key={g.group_id} value={g.group_id}>
                  {g.name} ({g.symbol_count}종목)
                </option>
              ))}
            </select>
          </label>

          <div className="dt-dialog-row">
            <label>
              단타 예산 (원)
              <input
                type="text"
                inputMode="numeric"
                value={draft.budget}
                onChange={(e) => setDraft({ ...draft, budget: grouped(e.target.value) })}
              />
            </label>
            <label>
              동시 보유 슬롯 (1~10)
              <input
                type="text"
                inputMode="numeric"
                value={draft.maxPositions}
                onChange={(e) => setDraft({ ...draft, maxPositions: e.target.value.replace(/\D/g, '') })}
              />
            </label>
          </div>

          {formError && (
            <p className="field-error" role="alert">
              {formError}
            </p>
          )}

          <div className="dialog-actions">
            <button type="button" onClick={() => dialogRef.current?.close()}>
              취소
            </button>
            <button type="submit" className="primary" disabled={saving}>
              {saving ? '저장 중...' : '저장'}
            </button>
          </div>
        </form>
      </dialog>
    </Frame>
  )
}
