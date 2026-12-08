import { useCallback, useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { won } from '../orders'
import { Badge, DataTable, none, signClass } from '../strategy/Table'
import { Frame } from '../workspace/Frame'
import { Tabs } from '../workspace/Tabs'
import { ApiError, api, explain, kst, todayKst } from './api'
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

const statusLabel: Record<DaytradeSession['status'], [string, 'ok' | 'bad' | 'none']> = {
  connected: ['WebSocket 연결됨', 'ok'],
  connecting: ['연결 중', 'none'],
  reconnecting: ['재연결 중', 'bad'],
  idle: ['장외 대기', 'none'],
  stopped: ['중지됨', 'none'],
  error: ['연결 오류', 'bad'],
}

const watchStateLabel: Record<string, [string, 'ok' | 'bad' | 'none']> = {
  warming: ['OR 형성 중', 'none'],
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
  const [data, setData] = useState<DaytradeData | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const [day, setDay] = useState(() => params.get('date') || todayKst())
  const [modeFilter, setModeFilter] = useState<'all' | 'shadow' | 'live'>('all')

  // Editable form state synced from server config
  const [enabled, setEnabled] = useState(false)
  const [mode, setMode] = useState<'shadow' | 'live'>('shadow')
  const [accountId, setAccountId] = useState('')
  const [versionId, setVersionId] = useState('')
  const [groupId, setGroupId] = useState('')
  const [budget, setBudget] = useState('1,000,000')
  const [maxPositions, setMaxPositions] = useState('3')
  const [dirty, setDirty] = useState(false)

  const load = useCallback(async (syncForm = false) => {
    try {
      const q = new URLSearchParams({ trade_date: day })
      if (modeFilter !== 'all') q.set('mode', modeFilter)
      const res = await api<DaytradeData>('GET', '/daytrade?' + q)
      setData(res)
      setError(null)
      if (syncForm) {
        setEnabled(res.config.enabled)
        setMode(res.config.mode)
        setAccountId(res.config.account_id ?? '')
        setVersionId(res.config.version_id ?? '')
        setGroupId(res.config.watch_group_id ?? '')
        setBudget(grouped(res.config.budget_krw))
        setMaxPositions(String(res.config.max_positions))
        setDirty(false)
      }
    } catch (e) {
      setError(explain(e))
    }
  }, [day, modeFilter])

  useEffect(() => {
    void load(true)
  }, [load])

  useEffect(() => {
    const id = window.setInterval(() => {
      if (document.visibilityState === 'visible') void load(false)
    }, 3000)
    return () => window.clearInterval(id)
  }, [load])

  async function save(e: FormEvent) {
    e.preventDefault()
    if (viewer || saving) return
    setSaving(true)
    setNotice(null)
    setError(null)
    try {
      const budgetVal = Number(ungrouped(budget))
      const posVal = Number(ungrouped(maxPositions))
      if (!Number.isFinite(budgetVal) || budgetVal <= 0) {
        setError('예산은 0보다 큰 금액을 입력하세요.')
        setSaving(false)
        return
      }
      if (!Number.isInteger(posVal) || posVal < 1 || posVal > 10) {
        setError('동시 보유 종목 수는 1부터 10 사이 정수로 입력하세요.')
        setSaving(false)
        return
      }
      await api<DaytradeConfig>('PUT', '/daytrade/config', {
        enabled,
        mode,
        account_id: accountId ? Number(accountId) : null,
        version_id: versionId ? Number(versionId) : null,
        watch_group_id: groupId ? Number(groupId) : null,
        budget_krw: budgetVal,
        max_positions: posVal,
      })
      setDirty(false)
      setNotice(enabled ? '실시간 단타 설정을 저장했습니다. 데몬이 5초 안에 새 설정을 반영합니다.' : '단타 엔진을 중지 상태로 저장했습니다.')
      await load(true)
    } catch (err) {
      setError(err instanceof ApiError ? explain(err) : '설정을 저장하지 못했습니다.')
    } finally {
      setSaving(false)
    }
  }

  const chosenVersion = data?.versions.find((v) => v.version_id === versionId)
  const [stText, stTone] = data ? statusLabel[data.session.status] : ['불러오는 중', 'none' as const]
  const pnlNum = data ? Number(data.summary.net_pnl_krw) : 0
  const pnlText = (pnlNum > 0 ? '+' : '') + won(pnlNum)

  return (
    <Frame
      screen="daytrade"
      title="실시간 단타"
      params={params}
      caption={
        data?.session.heartbeat_at
          ? (() => {
              const hb = kst(data.session.heartbeat_at)
              return `데몬 하트비트 ${hb.date} ${hb.time}`
            })()
          : 'WebSocket ETF ORB 데이트레이딩'
      }
    >
      {error && (
        <div className="banner bad" role="alert">
          {error}
        </div>
      )}
      {notice && (
        <div className="banner ok" role="status">
          {notice}
        </div>
      )}
      {data?.session.last_error && (
        <div className="banner bad" role="alert">
          WebSocket 데몬 알림: {data.session.last_error}
        </div>
      )}

      <section className="dt-status-bar" aria-label="실시간 연결 상태와 요약">
        <div className="dt-status-head">
          <div className="dt-badges">
            <Badge tone={stTone}>{stText}</Badge>
            <Badge tone={data?.config.mode === 'live' ? 'bad' : 'none'}>
              {data?.config.mode === 'live' ? '실전 주문 모드' : '섀도우 검증 모드'}
            </Badge>
            {data?.config.enabled ? <Badge tone="ok">엔진 켜짐</Badge> : <Badge tone="none">엔진 꺼짐</Badge>}
          </div>
          <div className="dt-head-actions">
            {chosenVersion?.backtest_run_id && (
              <a className="button quiet" href={'#/backtests?run=' + chosenVersion.backtest_run_id}>
                선택 버전 백테스트 보기
              </a>
            )}
            <button type="button" className="quiet" onClick={() => void load(false)}>
              새로고침
            </button>
          </div>
        </div>

        <div className="dt-kpi-grid">
          <div className="dt-kpi">
            <span className="dt-kpi-label">구독 종목</span>
            <strong className="dt-kpi-value">{data ? `${data.session.subscribed_count} / 40` : none}</strong>
          </div>
          <div className="dt-kpi">
            <span className="dt-kpi-label">수신 틱</span>
            <strong className="dt-kpi-value">{data ? data.session.tick_count.toLocaleString('ko-KR') : none}</strong>
          </div>
          <div className="dt-kpi">
            <span className="dt-kpi-label">오늘 진입과 청산</span>
            <strong className="dt-kpi-value">
              {data ? `진입 ${data.summary.entries} / 청산 ${data.summary.exits}` : none}
            </strong>
          </div>
          <div className="dt-kpi">
            <span className="dt-kpi-label">실측 슬리피지</span>
            <strong className="dt-kpi-value">
              {data?.summary.avg_slippage_bps != null ? `${data.summary.avg_slippage_bps.toFixed(1)} bp` : none}
            </strong>
          </div>
          <div className="dt-kpi">
            <span className="dt-kpi-label">당일 손익</span>
            <strong className={'dt-kpi-value ' + (pnlNum !== 0 ? signClass(pnlText) : '')}>
              {data ? pnlText : none}
            </strong>
          </div>
        </div>
      </section>

      <section className="dt-panel" aria-label="실시간 WebSocket 단타 설정">
        <div className="dt-panel-head">
          <h2>실행 설정</h2>
          <span className="muted">당일 15:20 전량 청산, 오버나잇 금지, 1만 원 이상 비과세 ETF 전용</span>
        </div>

        <form className="dt-form" onSubmit={save}>
          <div className="dt-form-grid">
            <label className="dt-field">
              <span>실행 스위치</span>
              <select
                value={enabled ? 'on' : 'off'}
                disabled={viewer}
                onChange={(e) => {
                  setEnabled(e.target.value === 'on')
                  setDirty(true)
                }}
              >
                <option value="off">꺼짐 (중지)</option>
                <option value="on">켜짐 (장중 자동 실행)</option>
              </select>
            </label>

            <label className="dt-field">
              <span>실행 모드</span>
              <select
                value={mode}
                disabled={viewer}
                onChange={(e) => {
                  setMode(e.target.value as 'shadow' | 'live')
                  setDirty(true)
                }}
              >
                <option value="shadow">섀도우 (주문 미전송, 실틱과 슬리피지 기록)</option>
                <option value="live">실전 주문 (KIS 계좌 실체결)</option>
              </select>
            </label>

            <label className="dt-field">
              <span>한국투자증권 계좌</span>
              <select
                value={accountId}
                disabled={viewer}
                onChange={(e) => {
                  setAccountId(e.target.value)
                  setDirty(true)
                }}
              >
                <option value="">계좌 선택</option>
                {(data?.accounts ?? []).map((a) => (
                  <option key={a.account_id} value={a.account_id}>
                    {a.account_alias} ({a.environment === 'real' ? '실전' : '모의'}, {a.connection_status === 'connected' ? '연결됨' : '미연결'})
                  </option>
                ))}
              </select>
            </label>

            <label className="dt-field">
              <span>단타 전략 버전</span>
              <select
                value={versionId}
                disabled={viewer}
                onChange={(e) => {
                  setVersionId(e.target.value)
                  setDirty(true)
                }}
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

            <label className="dt-field">
              <span>감시 ETF 그룹 (최대 40종목)</span>
              <select
                value={groupId}
                disabled={viewer}
                onChange={(e) => {
                  setGroupId(e.target.value)
                  setDirty(true)
                }}
              >
                <option value="">관심 그룹 선택</option>
                {(data?.groups ?? []).map((g) => (
                  <option key={g.group_id} value={g.group_id}>
                    {g.name} ({g.symbol_count}종목)
                  </option>
                ))}
              </select>
            </label>

            <label className="dt-field">
              <span>단타 예산 (원)</span>
              <input
                type="text"
                inputMode="numeric"
                value={budget}
                disabled={viewer}
                onChange={(e) => {
                  setBudget(grouped(e.target.value))
                  setDirty(true)
                }}
              />
            </label>

            <label className="dt-field">
              <span>동시 보유 슬롯 (1~10)</span>
              <input
                type="text"
                inputMode="numeric"
                value={maxPositions}
                disabled={viewer}
                onChange={(e) => {
                  setMaxPositions(e.target.value.replace(/\D/g, ''))
                  setDirty(true)
                }}
              />
            </label>
          </div>

          {chosenVersion && (
            <div className="dt-version-summary">
              <span>
                <strong>규칙 요약:</strong> OR {String(chosenVersion.params.or_minutes ?? 30)}분, 갭{' '}
                {String(chosenVersion.params.gap_min_pct ?? -1)}% ~ {String(chosenVersion.params.gap_max_pct ?? 2)}%, 마감{' '}
                {String(chosenVersion.params.entry_until ?? '11:00')}, 손절 {String(chosenVersion.params.stop_min ?? 1.5)}%, 추적{' '}
                {Number(chosenVersion.params.trail_atr_mult ?? 0) > 0 ? `${String(chosenVersion.params.trail_min)}%` : '미사용'}, 청산{' '}
                {String(chosenVersion.params.exit_time ?? '15:20')}
              </span>
              {chosenVersion.backtest_return_pct != null && (
                <span className="muted">
                  정식 백테스트: 수익률 {chosenVersion.backtest_return_pct > 0 ? '+' : ''}
                  {chosenVersion.backtest_return_pct}%, 손익비 {chosenVersion.backtest_profit_factor ?? '-'}, 최대 낙폭{' '}
                  {chosenVersion.backtest_mdd_pct ?? '-'}%
                </span>
              )}
            </div>
          )}

          {!viewer && (
            <div className="dt-form-actions">
              <button type="submit" className="primary" disabled={saving}>
                {saving ? '저장 중...' : dirty ? '설정 저장' : '설정 저장'}
              </button>
              {mode === 'live' && (
                <span className="dt-warn">실전 주문 모드는 실제 계좌로 주문을 보냅니다. 최소 3거래일 섀도우 검증 후 전환하세요.</span>
              )}
            </div>
          )}
        </form>
      </section>

      <section className="dt-panel" aria-label="실시간 종목별 오프닝 레인지 감시">
        <div className="dt-panel-head">
          <h2>종목별 실시간 ORB 감시 (단위 원)</h2>
          <span className="muted">장중 3초마다 자동 갱신</span>
        </div>
        {data && data.session.watchlist_state.length > 0 ? (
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
                  <span className="dt-cell-clip" key="name" title={`${r.name} (${r.symbol})`}>
                    {r.name}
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
          <p className="muted dt-empty">
            아직 감시 중인 종목 상태가 없습니다. 위에서 계좌, 전략 버전, ETF 그룹을 선택하고 저장하면 데몬이 기준선과 실시간 상태를 채웁니다.
          </p>
        )}
      </section>

      <section className="dt-panel" aria-label="당일 신호와 실측 슬리피지 기록">
        <div className="dt-panel-head dt-log-head">
          <h2>신호와 실측 슬리피지 기록</h2>
          <div className="dt-log-controls">
            <Tabs
              label="기록 모드 필터"
              views={[
                { label: '전체', selected: modeFilter === 'all', select: () => setModeFilter('all') },
                { label: '섀도우', selected: modeFilter === 'shadow', select: () => setModeFilter('shadow') },
                { label: '실전', selected: modeFilter === 'live', select: () => setModeFilter('live') },
              ]}
            />
            <input
              type="date"
              aria-label="조회 날짜"
              value={day}
              onChange={(e) => setDay(e.target.value)}
            />
          </div>
        </div>

        {data && data.events.length > 0 ? (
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
                  <span className="dt-cell-clip" key="nm" title={`${ev.name} (${ev.symbol})`}>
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
          <p className="muted dt-empty">선택한 날짜에 기록된 단타 신호나 체결이 없습니다.</p>
        )}
      </section>
    </Frame>
  )
}
