import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { won } from '../orders'
import { Badge, DataTable, none, signClass } from '../strategy/Table'
import { Frame } from '../workspace/Frame'
import { Tabs } from '../workspace/Tabs'
import { ApiError, api, explain, kst, todayKst } from './api'
import { Icon } from './icons'
import { sideOf } from './Plans'
import { readOnly } from './session'
import { HelpTip } from './HelpTip'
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

interface DaytradeAssignment {
  assignment_id: string
  account_id: string
  account_alias: string
  version_id: string
  strategy_key: string
  strategy_name: string
  version_no: number
  version_status: string
  watch_group_id: string | null
  watch_group_name: string | null
  symbol_count: number
  budget_krw: string
  max_positions: number
  enabled: boolean
  params: Record<string, number | string>
  backtest_run_id: string | null
  backtest_return_pct: number | null
  backtest_profit_factor: number | null
  backtest_mdd_pct: number | null
}

interface WatchRow {
  assignment_id?: string | null
  strategy_name?: string | null
  version_no?: number | null
  symbol: string
  name: string
  prev_close_krw: number | null
  price_krw: number | null
  ask1_krw: number | null
  bid1_krw: number | null
  line_label?: string | null
  line_krw?: number | null
  or_high_krw: number | null
  or_low_krw: number | null
  gap_pct: number | null
  distance_pct: number | null
  state: string
  actionable?: boolean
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
  // Every simulated sell of the day, counted before the mode filter and the limit of 200. Missing from a server that does not send them yet.
  // The sum is null when the profit of some sell is not recorded.
  shadow_day_pnl_krw?: string | null
  shadow_day_exits?: number
}

interface DaytradeData {
  today: string
  config: DaytradeConfig
  session: DaytradeSession
  summary: DaytradeSummary
  events: DaytradeEvent[]
  assignments: DaytradeAssignment[]
}

const statusMeta: Record<DaytradeSession['status'], { label: string; cls: string }> = {
  connected: { label: '실시간 시세 연결됨', cls: 'dt-pill ok' },
  connecting: { label: '연결 중', cls: 'dt-pill warn' },
  reconnecting: { label: '재연결 중', cls: 'dt-pill warn' },
  idle: { label: '장외 대기', cls: 'dt-pill idle' },
  stopped: { label: '중지됨', cls: 'dt-pill idle' },
  error: { label: '연결 오류', cls: 'dt-pill danger' },
}

const watchStateLabel: Record<string, [string, 'ok' | 'bad' | 'none']> = {
  warming: ['기준선 형성 중', 'none'],
  watching: ['돌파 감시', 'ok'],
  holding: ['보유 중', 'ok'],
  done: ['당일 완료', 'none'],
  skipped: ['진입 제외', 'none'],
  ineligible: ['조건 미달', 'bad'],
}

const reasonLabel: Record<string, string> = {
  or_breakout: '기준선 돌파',
  vwap_mom_breakout: 'VWAP 강세 돌파',
  stop: '손절 청산',
  trail: '추적 청산',
  time_1520: '15:20 일괄 청산',
  chase_exceeded: '추격 상한 초과',
  max_positions: '동시 보유 수 도달',
  gap_out_of_range: '시가 갭 이탈',
  entry_cutoff: '진입 마감 경과',
  narrow_or: '변동폭 미달',
  narrow_range: '오전 변동폭 미달',
  weak_morning: '오전 상승률 미달',
  below_vwap: 'VWAP 아래',
  vwap_hold_low: 'VWAP 유지율 미달',
  duplicate_plan: '타 전략 보유 중',
  no_buying_power: '주문가능금액 부족',
  over_max_order: '1회 주문 상한 초과',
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

const statePriority: Record<string, number> = {
  holding: 0,
  watching: 1,
  warming: 2,
  done: 3,
  skipped: 4,
  ineligible: 5,
}

const isActionable = (r: WatchRow) =>
  r.actionable ?? (r.state === 'holding' || r.state === 'watching' || r.state === 'warming')

const num = (v: number | string | null | undefined) => (v == null ? none : Math.round(Number(v)).toLocaleString('ko-KR'))
const pct = (v: number | string | null | undefined) => {
  if (v == null) return none
  const n = Number(v)
  const text = (n > 0 ? '+' : '') + n.toFixed(2) + '%'
  return <span className={signClass(text)}>{text}</span>
}
// How far a simulated fill landed from the price the signal saw. The server stores it in basis points, positive when worse,
// and only for 모의 실행: a live order has no fill price in this record.
const slip = (bps: number | string | null | undefined) => (bps == null ? none : sideOf(Number(bps) / 100, 0.01, (size) => size.toFixed(2) + '%'))
const unknown = <span className="muted">미확인</span>
const modeName = (mode: 'shadow' | 'live') => (mode === 'live' ? '실전 주문' : '모의 실행')
// The engine reports which mode it runs and whether it stopped. A saved setting is not applied until the engine says so.
const engineOff = (session: DaytradeSession) => session.status === 'stopped'
// The server returns at most this many records of a day (backend/app/routers/daytrade.py, `limit(200)`).
const eventLimit = 200
interface Target {
  enabled: boolean
  mode: 'shadow' | 'live'
}
const reached = (session: DaytradeSession, target: Target) => (target.enabled ? !engineOff(session) && session.active_mode === target.mode : engineOff(session))

// Why the watch list is empty. The switch and the connection come first: the clock only matters to an engine that is on.
// Holidays are the server's to know, so in market hours an idle engine names both possible causes.
function emptyWatchText(session: DaytradeSession, config: DaytradeConfig, enabledCount: number) {
  if (!config.enabled) return '실시간 단타가 꺼져 있어 감시하지 않습니다.'
  if (!enabledCount) return '켜진 단타 배정이 없습니다. 아래 단타 배정 관리에서 배정을 켜면 장중에 감시합니다.'
  if (session.status === 'error') return '실시간 시세에 연결하지 못해 감시하지 못하고 있습니다. 위의 알림을 확인하세요.'
  if (session.status === 'connecting' || session.status === 'reconnecting') return '실시간 시세에 연결하는 중입니다.'
  if (session.status === 'connected') return '지금 감시 조건에 맞는 종목이 없습니다. 제외에서 빠진 종목과 사유를 봅니다.'
  const next = '08:55에 시세 연결을 시작하고 09:00 정규장부터 감시합니다.'
  const now = kst(new Date().toISOString())
  const weekday = new Date(now.date + 'T00:00:00Z').getUTCDay()
  if (weekday === 0 || weekday === 6) return '주말이라 장이 열리지 않습니다. 다음 거래일 ' + next
  if (now.time < '08:55') return '장 시작 전입니다. 거래일이면 ' + next
  if (now.time >= '15:30') return '장이 끝났습니다. 다음 거래일 ' + next
  return '장 시간이지만 감시를 시작하지 않았습니다. 휴장일이거나 감시 프로그램이 아직 새 설정을 읽지 않은 경우입니다.'
}

export function Daytrade({ params }: { params: URLSearchParams }) {
  const viewer = readOnly()
  const modeDialogRef = useRef<HTMLDialogElement>(null)
  const [data, setData] = useState<DaytradeData | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [formError, setFormError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const [refreshing, setRefreshing] = useState(false)
  const [day, setDay] = useState(() => params.get('date') || todayKst())
  const [eventModeFilter, setEventModeFilter] = useState<'all' | 'shadow' | 'live'>('all')
  const [watchFilter, setWatchFilter] = useState<'active' | 'holding' | 'excluded' | 'all'>('active')
  const [assignFilter, setAssignFilter] = useState<string>('all')
  const [draftMode, setDraftMode] = useState<'shadow' | 'live'>('shadow')
  // What the last save asked the engine to do, and the last request sent before the save returned.
  // Only an answer to a later request can say the engine applied it: an earlier one predates the save.
  const [awaiting, setAwaiting] = useState<(Target & { after: number }) | null>(null)
  // The setting the engine was seen to apply. Its notice shows only while the engine still reports it.
  const [applied, setApplied] = useState<Target | null>(null)
  // Requests are numbered so that an answer overtaken by a later one is dropped, and the shown answer keeps its number.
  const sent = useRef(0)
  const shown = useRef(0)
  const [dataSeq, setDataSeq] = useState(0)

  const load = useCallback(async (spin = false) => {
    if (spin) setRefreshing(true)
    try {
      const q = new URLSearchParams({ trade_date: day })
      if (eventModeFilter !== 'all') q.set('mode', eventModeFilter)
      const seq = ++sent.current
      const res = await api<DaytradeData>('GET', '/daytrade?' + q)
      if (seq < shown.current) return
      shown.current = seq
      setData(res)
      setDataSeq(seq)
      setError(null)
    } catch (e) {
      setError(explain(e))
    } finally {
      if (spin) setRefreshing(false)
    }
  }, [day, eventModeFilter])

  useEffect(() => {
    void load(false)
  }, [load])

  useEffect(() => {
    const id = window.setInterval(() => {
      if (document.visibilityState === 'visible') void load(false)
    }, 3000)
    return () => window.clearInterval(id)
  }, [load])

  async function saveMaster(nextEnabled: boolean, nextMode: 'shadow' | 'live') {
    if (!data || viewer || saving) return
    setSaving(true)
    setFormError(null)
    setNotice(null)
    setApplied(null)
    setAwaiting(null)
    setError(null)
    try {
      await api<DaytradeConfig>('PUT', '/daytrade/config', {
        enabled: nextEnabled,
        mode: nextMode,
        account_id: data.config.account_id ? Number(data.config.account_id) : null,
        version_id: data.config.version_id ? Number(data.config.version_id) : null,
        watch_group_id: data.config.watch_group_id ? Number(data.config.watch_group_id) : null,
        budget_krw: Number(data.config.budget_krw),
        max_positions: data.config.max_positions,
      })
      modeDialogRef.current?.close()
      setNotice(
        nextEnabled
          ? `실시간 단타를 ${modeName(nextMode)}으로 저장했습니다. 감시 프로그램이 적용하면 위의 상태 표시가 바뀝니다.`
          : '실시간 단타를 멈추도록 저장했습니다. 감시 프로그램이 멈추면 위의 상태 표시가 바뀝니다.',
      )
      setAwaiting({ enabled: nextEnabled, mode: nextMode, after: sent.current })
      await load(false)
    } catch (err) {
      const msg = err instanceof ApiError ? explain(err) : '설정을 저장하지 못했습니다.'
      if (modeDialogRef.current?.open) setFormError(msg)
      else setError(msg)
    } finally {
      setSaving(false)
    }
  }

  function openModeDialog() {
    if (!data) return
    setDraftMode(data.config.mode)
    setFormError(null)
    modeDialogRef.current?.showModal()
  }

  function submitMode(e: FormEvent) {
    e.preventDefault()
    if (!data) return
    void saveMaster(data.config.enabled, draftMode)
  }

  // The engine has caught up with the last save, in an answer to a request sent after the save.
  useEffect(() => {
    if (!data || !awaiting || dataSeq <= awaiting.after || !reached(data.session, awaiting)) return
    setNotice(null)
    setApplied({ enabled: awaiting.enabled, mode: awaiting.mode })
    setAwaiting(null)
  }, [data, dataSeq, awaiting])

  const assignments = data?.assignments ?? []
  const enabledAssignments = assignments.filter((a) => a.enabled)
  const multiStrategy = enabledAssignments.length > 1

  const allRows = useMemo(() => {
    const raw = data?.session.watchlist_state ?? []
    const scoped = assignFilter === 'all' ? raw : raw.filter((r) => (r.assignment_id ?? '') === assignFilter)
    return [...scoped].sort((a, b) => {
      const pa = statePriority[a.state] ?? 9
      const pb = statePriority[b.state] ?? 9
      if (pa !== pb) return pa - pb
      const da = a.distance_pct ?? -999
      const db = b.distance_pct ?? -999
      if (da !== db) return db - da
      return a.symbol.localeCompare(b.symbol)
    })
  }, [data?.session.watchlist_state, assignFilter])

  const activeRows = useMemo(() => allRows.filter(isActionable), [allRows])
  const holdingRows = useMemo(() => allRows.filter((r) => r.state === 'holding'), [allRows])
  const excludedRows = useMemo(() => allRows.filter((r) => !isActionable(r)), [allRows])
  const shownRows =
    watchFilter === 'active'
      ? activeRows
      : watchFilter === 'holding'
        ? holdingRows
        : watchFilter === 'excluded'
          ? excludedRows
          : allRows

  const st = data ? statusMeta[data.session.status] : { label: '연결 확인 중', cls: 'dt-pill idle' }
  // The pills show what the engine runs. A saved setting it has not picked up yet is named beside them.
  const pending = !data
    ? ''
    : data.config.enabled && engineOff(data.session)
      ? '켜는 중'
      : !data.config.enabled && !engineOff(data.session)
        ? '멈추는 중'
        : data.config.mode !== data.session.active_mode
          ? modeName(data.config.mode) + '으로 바꾸는 중'
          : ''
  // A server that sends the day's own sum makes the figure the whole day's, whatever the filter or the limit.
  // Without it the screen sums the simulated sells it was sent: the mode filter and the newest 200 apply first,
  // so the label names that range, and under the live filter there is nothing to sum. The older server's own sum
  // counts a sell without a profit as 0, so the screen adds the records itself and says unknown when one lacks it.
  const dayExits = data?.summary.shadow_day_exits
  const wholeDay = dayExits !== undefined
  const shownExits = data?.events.filter((e) => e.mode === 'shadow' && e.event_type === 'exit') ?? []
  // The label names the chosen day. Until the answer for that day comes, or when it fails, the figure on hand is another day's and is not shown.
  const answerDay = data?.summary.trade_date ?? day
  const otherDay = !!data && answerDay !== day
  const dayOf = (d: string) => (d === data?.today ? '당일' : d.slice(5).replace('-', '.'))
  const pnlLabel = wholeDay ? dayOf(day) + ' 모의 손익' : (data?.events.length ?? 0) >= eventLimit ? `최근 ${eventLimit}건 기록 내 모의 손익` : '조회 기록 내 모의 손익'
  const simulatedExit = wholeDay ? dayExits > 0 : shownExits.length > 0
  const dayPnlKnown = wholeDay ? data?.summary.shadow_day_pnl_krw != null : shownExits.every((e) => e.pnl_krw != null)
  const pnlNum = !data || !dayPnlKnown ? 0 : wholeDay ? Number(data.summary.shadow_day_pnl_krw) : shownExits.reduce((sum, e) => sum + Number(e.pnl_krw), 0)
  const pnlText = (pnlNum > 0 ? '+' : '') + won(pnlNum)
  const hb = data?.session.heartbeat_at ? kst(data.session.heartbeat_at) : null

  return (
    <Frame
      screen="daytrade"
      title="실시간 단타"
      params={params}
      caption={hb ? `감시 프로그램 마지막 응답 ${hb.date} ${hb.time}` : ''}
    >
      {error && (
        <p className="notice warn" role="alert">
          {error}
        </p>
      )}
      {(notice || (applied && data && reached(data.session, applied))) && (
        <p className="notice" role="status">
          {notice ?? (applied!.enabled ? `실시간 단타가 ${modeName(applied!.mode)}으로 적용됐습니다.` : '실시간 단타가 멈췄습니다.')}
        </p>
      )}
      {data?.session.last_error && (
        <p className="notice warn" role="alert">
          실시간 시세 연결 알림: {data.session.last_error}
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
                <h2 id="dt-overview-title">실시간 단타 운용</h2>
                <div className="dt-pills">
                  <span className={st.cls}>
                    <span className="dt-dot" aria-hidden="true" />
                    {st.label}
                  </span>
                  <span className={data.session.active_mode === 'live' ? 'dt-pill danger' : 'dt-pill warn'}>
                    {modeName(data.session.active_mode)}
                  </span>
                  {pending && <span className="dt-pill idle">{pending}</span>}
                </div>
              </div>

              <div className="dt-actions">
                {!viewer && (
                  <button type="button" onClick={openModeDialog}>
                    실행 모드
                  </button>
                )}
                {!viewer && (
                  <button
                    type="button"
                    className={data.config.enabled ? 'dt-stop-btn' : 'primary'}
                    disabled={saving}
                    onClick={() => void saveMaster(!data.config.enabled, data.config.mode)}
                  >
                    {data.config.enabled ? '실시간 단타 멈추기' : '실시간 단타 켜기'}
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
                <dt>활성 단타 전략</dt>
                <dd>{enabledAssignments.length}개</dd>
              </div>
              <div>
                <dt>시세 받는 종목</dt>
                <dd>{data.session.subscribed_count} / 40</dd>
              </div>
              <div>
                <dt>유효 감시 / 보유</dt>
                <dd>
                  {activeRows.length} / {holdingRows.length}
                </dd>
              </div>
              <div>
                <dt>받은 시세 수</dt>
                <dd>{data.session.tick_count.toLocaleString('ko-KR')}</dd>
              </div>
              <div>
                <dt>모의 평균 가격 차이</dt>
                <dd>{slip(data.summary.avg_slippage_bps)}</dd>
              </div>
              {(wholeDay || eventModeFilter !== 'live') && (
                <div>
                  <dt>{pnlLabel}</dt>
                  {otherDay ? (
                    // The answer on the screen is of another day: the one before the date was changed.
                    <dd className="muted">{error ? '미확인' : '확인 중'}</dd>
                  ) : (
                    <dd className={!dayPnlKnown ? 'muted' : pnlNum !== 0 ? signClass(pnlText) : undefined}>
                      {!simulatedExit ? none : !dayPnlKnown ? '미확인' : pnlText}
                      {wholeDay && simulatedExit && <small> 모의 청산 {dayExits.toLocaleString('ko-KR')}건</small>}
                    </dd>
                  )}
                </div>
              )}
            </dl>
          </section>

          <section className="card" aria-labelledby="dt-watch-title">
            <div className="list-head dt-watch-head">
              <div>
                <h2 id="dt-watch-title">
                  실시간 감시 종목 <small>가격 단위 원, 장중 조건에 따라 자동 갱신</small>
                </h2>
              </div>
              <div className="dt-watch-controls">
                {multiStrategy && (
                  <select
                    aria-label="단타 전략 필터"
                    value={assignFilter}
                    onChange={(e) => setAssignFilter(e.target.value)}
                  >
                    <option value="all">전체 단타 전략 ({enabledAssignments.length}개)</option>
                    {enabledAssignments.map((a) => (
                      <option key={a.assignment_id} value={a.assignment_id}>
                        {a.strategy_name} v{a.version_no}
                      </option>
                    ))}
                  </select>
                )}
                <Tabs
                  label="감시 상태 필터"
                  views={[
                    { label: `유효 감시 (${activeRows.length})`, selected: watchFilter === 'active', select: () => setWatchFilter('active') },
                    { label: `보유 (${holdingRows.length})`, selected: watchFilter === 'holding', select: () => setWatchFilter('holding') },
                    { label: `제외 (${excludedRows.length})`, selected: watchFilter === 'excluded', select: () => setWatchFilter('excluded') },
                    { label: `전체 (${allRows.length})`, selected: watchFilter === 'all', select: () => setWatchFilter('all') },
                  ]}
                />
              </div>
            </div>

            {shownRows.length > 0 ? (
              <DataTable
                label="실시간 감시 종목 목록"
                grid
                compact
                columns={[
                  { label: '종목' },
                  ...(multiStrategy ? [{ label: '전략', detail: true }] : []),
                  { label: '현재가', numeric: true },
                  { label: '매도1호가', numeric: true, detail: true },
                  { label: '기준선', numeric: true, detail: true },
                  { label: '이격', numeric: true },
                  { label: '상태' },
                  { label: '손절선', numeric: true, detail: true },
                  { label: '평가손익', numeric: true, detail: true },
                ]}
                rows={shownRows.map((r) => {
                  const [label, tone] = watchStateLabel[r.state] ?? [r.state, 'none' as const]
                  const stopShown = r.trail_krw && r.stop_krw ? Math.max(r.trail_krw, r.stop_krw) : r.stop_krw
                  const triggerLine = r.line_krw ?? r.or_high_krw
                  return {
                    key: `${r.assignment_id ?? '0'}-${r.symbol}`,
                    cells: [
                      <span className="dt-stock-cell" key="name" title={r.name}>
                        <strong className="dt-stock-name">{r.name}</strong>
                      </span>,
                      ...(multiStrategy
                        ? [
                            <span className="dt-strategy-tag" key="stname" title={`${r.strategy_name ?? ''} v${r.version_no ?? ''}`}>
                              {r.strategy_name ? `${r.strategy_name} v${r.version_no ?? ''}` : '-'}
                            </span>,
                          ]
                        : []),
                      num(r.price_krw),
                      num(r.ask1_krw),
                      <span key="line" title={r.line_label ?? '진입 기준선'}>
                        {num(triggerLine)}
                      </span>,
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
                <p>
                  {watchFilter === 'holding'
                    ? '현재 보유 중인 단타 포지션이 없습니다.'
                    : watchFilter === 'excluded'
                      ? '조건 이탈이나 마감으로 제외된 종목이 없습니다.'
                      : emptyWatchText(data.session, data.config, enabledAssignments.length)}
                </p>
              </div>
            )}
          </section>

          <section className="card" aria-labelledby="dt-log-title">
            <div className="list-head dt-log-head">
              <div className="tip-head">
                <h2 id="dt-log-title">신호와 체결 기록</h2>
                <HelpTip about="신호와 체결 기록">
                  <p>모의 기록의 체결가는 신호 때의 호가로 가정한 값입니다. 실전 주문의 체결가와 손익은 이 기록에 남지 않아 미확인으로 두었고, <a className="text-link" href="#/orders">주문 이력</a>에서 봅니다.</p>
                  <p>신호 판단 시간은 시세를 받고 신호를 낼 때까지의 시간이고 주문 전송 시간은 들어가지 않습니다.</p>
                </HelpTip>
              </div>
              <div className="dt-log-controls">
                <Tabs
                  label="기록 모드 필터"
                  views={[
                    { label: '전체', selected: eventModeFilter === 'all', select: () => setEventModeFilter('all') },
                    { label: '모의', selected: eventModeFilter === 'shadow', select: () => setEventModeFilter('shadow') },
                    { label: '실전', selected: eventModeFilter === 'live', select: () => setEventModeFilter('live') },
                  ]}
                />
                <input type="date" aria-label="조회 날짜" value={day} onChange={(e) => setDay(e.target.value)} />
              </div>
            </div>

            {data.events.length > 0 ? (
              <>
              <DataTable
                label="단타 신호와 체결 기록"
                grid
                compact
                columns={[
                  { label: '시각' },
                  { label: '실행 모드', detail: true },
                  { label: '종목' },
                  { label: '구분' },
                  { label: '사유', detail: true },
                  { label: '기준가', numeric: true, detail: true },
                  { label: '체결가', numeric: true, detail: true },
                  { label: '가격 차이', numeric: true },
                  { label: '신호 판단 시간', numeric: true, detail: true },
                  { label: '손익', numeric: true, detail: true },
                ]}
                rows={data.events.map((ev) => {
                  const [tLabel, tTone] = eventTypeLabel[ev.event_type] ?? [ev.event_type, 'none' as const]
                  const evPnl = ev.pnl_krw != null ? Number(ev.pnl_krw) : null
                  const evPnlText = evPnl != null ? (evPnl > 0 ? '+' : '') + Math.round(evPnl).toLocaleString('ko-KR') : null
                  // A live order's fill is in the order history, not here. Its quote is not a fill price.
                  const live = ev.mode === 'live'
                  return {
                    key: ev.event_id,
                    cells: [
                      // Minutes are enough to place an event in the day, and the phone needs the seconds' width for the price difference.
                      kst(ev.created_at).time.slice(0, 5),
                      ev.mode === 'live' ? '실전' : '모의',
                      <span className="dt-stock-name" key="nm" title={ev.name || ev.symbol}>
                        {ev.name || ev.symbol}
                      </span>,
                      <Badge key="tp" tone={tTone}>
                        {tLabel}
                      </Badge>,
                      reasonLabel[ev.reason] ?? (ev.reason || '-'),
                      num(ev.trigger_price_krw),
                      live && ev.fill_price_krw == null ? unknown : num(ev.fill_price_krw),
                      live && ev.slippage_bps == null ? unknown : slip(ev.slippage_bps),
                      ev.latency_ms != null ? `${ev.latency_ms}ms` : none,
                      evPnlText ? <span className={signClass(evPnlText)}>{evPnlText}</span> : live && ev.event_type === 'exit' ? unknown : none,
                    ],
                  }
                })}
              />
              </>
            ) : (
              <div className="empty-state">
                <p>선택한 날짜에 기록된 단타 신호나 체결이 없습니다.</p>
              </div>
            )}
          </section>

          <section className="card dt-assign-card" aria-labelledby="dt-assign-title">
            <div className="list-head dt-assign-head">
              <div className="tip-head">
                <h2 id="dt-assign-title">
                  실행 중인 단타 배정 <small>{enabledAssignments.length}개 켜짐, 전체 {assignments.length}개</small>
                </h2>
                {assignments.some((a) => a.backtest_return_pct != null) && (
                  <HelpTip about="백테스트 수익률">그 백테스트 기간 전체의 손익을 백테스트 예산으로 나눈 값입니다. 숫자를 누르면 기간과 거래 수를 봅니다.</HelpTip>
                )}
              </div>
              <a className="button-link" href="#/assign?kind=daytrade">
                단타 배정 관리
              </a>
            </div>
            {assignments.length > 0 ? (
              <>
              <DataTable
                label="실행 중인 단타 배정 목록"
                grid
                compact
                title={1}
                columns={[
                  { label: '상태' },
                  { label: '전략' },
                  { label: '대상', detail: true },
                  { label: '예산', numeric: true, detail: true },
                  { label: '동시 보유 수', numeric: true, detail: true },
                  { label: '백테스트', end: true },
                ]}
                rows={assignments.map((a) => {
                  const groupText = a.watch_group_name ? `${a.watch_group_name} (${a.symbol_count}종목)` : '그룹 없음'
                  return {
                    key: a.assignment_id,
                    cells: [
                      <Badge key="st" tone={a.enabled ? 'ok' : 'none'}>
                        {a.enabled ? '켜짐' : '꺼짐'}
                      </Badge>,
                      <strong key="nm" className="dt-assign-name" title={`${a.strategy_name} v${a.version_no}`}>
                        {a.strategy_name} v{a.version_no}
                      </strong>,
                      <span key="grp" className="dt-assign-group" title={groupText}>
                        {groupText}
                      </span>,
                      won(Number(a.budget_krw)),
                      `${a.max_positions}종목`,
                      a.backtest_run_id ? (
                        <a key="bt" className="text-link" href={'#/backtests?run=' + a.backtest_run_id}>
                          {a.backtest_return_pct != null ? `${a.backtest_return_pct > 0 ? '+' : ''}${a.backtest_return_pct}%` : '결과 보기'}
                        </a>
                      ) : (
                        none
                      ),
                    ],
                  }
                })}
              />
              </>
            ) : (
              <div className="empty-state">
                <p>배정된 단타 전략이 없습니다.</p>
                <a className="button-link" href="#/assign?kind=daytrade">
                  전략 배정에서 단타 전략 추가
                </a>
              </div>
            )}
          </section>
        </>
      )}

      <dialog ref={modeDialogRef} className="account-dialog dt-dialog" aria-labelledby="dt-mode-title">
        <h2 id="dt-mode-title">실시간 단타 실행 모드</h2>
        <form className="work-form" onSubmit={submitMode}>
          <label>
            실행 모드
            <select
              value={draftMode}
              onChange={(e) => setDraftMode(e.target.value as 'shadow' | 'live')}
            >
              <option value="shadow">모의 실행 (주문을 보내지 않고 실제 시세로 신호와 체결가 차이를 기록)</option>
              <option value="live">실전 주문 (켜진 모든 단타 배정에서 실제 주문 전송)</option>
            </select>
          </label>
          <p className="help">
            개별 단타 전략의 추가, 예산, 동시 보유 수, 사용 여부는 <a className="text-link" href="#/assign?kind=daytrade">전략 배정</a>에서 관리합니다.
          </p>
          {draftMode === 'live' && (
            <p className="notice warn">
              실전 주문 모드는 실제 계좌로 주문을 보냅니다. 최소 3거래일 모의 실행으로 체결가 차이를 확인한 뒤 전환하세요.
            </p>
          )}
          {formError && (
            <p className="field-error" role="alert">
              {formError}
            </p>
          )}
          <div className="dialog-actions">
            <button type="button" onClick={() => modeDialogRef.current?.close()}>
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
