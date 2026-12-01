import { useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { won } from '../orders'
import { Badge, DataTable, none } from '../strategy/Table'
import { Frame } from '../workspace/Frame'
import { onward } from '../workspace/nav'
import { api, explain, stamp } from './api'

type Kind = 'weekly' | 'stock' | 'portfolio'
interface ReportRow {
  report_id: string
  kind: Kind
  symbol: string | null
  period_start: string
  period_end: string
  title: string
  status: 'writing' | 'done' | 'failed'
  created_at: string
  finished_at: string | null
}
interface Mover {
  kind: 'theme' | 'stock'
  name: string
  change_pct: number
  date: string | null
  mine: 'holding' | 'traded' | null
  why: string | null
}
// One market series over the week: its last close, and the change from the close before the week.
interface Tile {
  key: string
  name: string
  show?: 'close' | 'change'
  close: number
  change: number
  unit: '%' | '%p'
  as_of: string
  spark: number[]
}
interface Trade {
  name: string
  return_pct: number | null
}
// Every number of the weekly report, as the server computed it. A null is data the server could not read.
interface WeeklyFacts {
  week: { start: string; end: string; until: string; label: string; complete: boolean }
  goal: {
    return_pct: number | null
    goal_pct: number | null
    reached: boolean | null
    gap_pct: number | null
    profit_krw: number | null
    base_equity_krw: number | null
    net_transfer_krw: number | null
    days: { date: string; profit_krw: number | null }[]
  }
  weeks: { rows: { start: string; label: string; return_pct: number | null }[]; measured: number; positive: number; reached: number | null }
  market: {
    themes: { date: string; name: string | null }[]
    indices: Tile[] | null
    investors: { foreign_100m: number; institution_100m: number } | null
    tiles: Tile[] | null
  }
  movers: Mover[]
  trades: {
    count: number
    wins: number
    losses: number
    results: boolean[]
    win_rate_pct: number | null
    payoff: number | null
    auto_pnl_krw: number | null
    personal_pnl_krw: number | null
    best: Trade | null
    worst: Trade | null
  }
  plans: { total: number; bought: number; open: number; missed_line: number; chased: number; other: number; exits: Record<string, number>; account_stops: number; watcher_stalls: number }
  journal: { date: string; next_action: string }[]
  next: { start: string; schedule: { date: string; label: string }[]; night_futures_pct: number | null }
}
export interface ReportDetail extends ReportRow {
  facts: WeeklyFacts | null
  body: ({ titles?: Record<string, string> } & Record<string, unknown>) | null
  warnings: string[] | null
  writer: string | null
  ai_model: string | null
  error: string | null
}

const kindNames: Record<Kind, string> = { weekly: '주간 운용', stock: '종목 분석', portfolio: '포트폴리오 종합' }
const statusNames = { writing: '작성 중', done: '완료', failed: '실패' } as const
const weekdays = '일월화수목금토'
const weekday = (date: string) => weekdays[new Date(date + 'T00:00:00Z').getUTCDay()]
const short = (date: string) => Number(date.slice(5, 7)) + '/' + Number(date.slice(8))
const pct = (value: number, digits = 1) => (value > 0 ? '+' : value < 0 ? '−' : '') + Math.abs(value).toFixed(digits) + '%'
const signedWon = (value: number) => (value > 0 ? '+' : value < 0 ? '−' : '') + won(Math.abs(Math.round(value)))
const tone = (value: number | null | undefined) => (value ? (value > 0 ? 'buy' : 'sell') : undefined)
const exitNames: Record<string, string> = { trail: '추적 청산', stop: '손절', time: '시간 청산', manual: '직접 청산', unfilled: '미체결' }

// Reads again every two seconds while the server is still writing.
export function useReport(id: string | null) {
  const [report, setReport] = useState<ReportDetail | null>(null)
  const [error, setError] = useState('')
  useEffect(() => {
    if (!id) return
    let current = true
    let timer = 0
    const read = () =>
      api<ReportDetail>('GET', '/reports/' + id).then(
        (r) => {
          if (!current) return
          setReport(r)
          setError('')
          if (r.status === 'writing') timer = window.setTimeout(read, 2000)
        },
        (reason) => current && setError(explain(reason)),
      )
    setReport(null)
    read()
    return () => {
      current = false
      window.clearTimeout(timer)
    }
  }, [id])
  return { report, error }
}

export function ReportList({ params }: { params: URLSearchParams }) {
  const [reports, setReports] = useState<ReportRow[] | null>(null)
  const [error, setError] = useState('')
  const [asking, setAsking] = useState(false)
  const read = () =>
    api<{ reports: ReportRow[] }>('GET', '/reports').then(
      (r) => (setReports(r.reports), setError('')),
      (reason) => (setReports([]), setError(explain(reason))),
    )
  useEffect(() => {
    read()
  }, [])
  const writing = !!reports?.some((r) => r.status === 'writing')
  useEffect(() => {
    if (!writing) return
    const timer = window.setTimeout(read, 2000)
    return () => window.clearTimeout(timer)
  }, [writing, reports])
  const [kind, setKind] = useState<Kind>('weekly')
  const ask = () => {
    setAsking(true)
    api<ReportRow>('POST', '/reports', { kind })
      .then(read, (reason) => setError(explain(reason)))
      .finally(() => setAsking(false))
  }
  const screens: Partial<Record<Kind, string>> = { weekly: 'weekly', portfolio: 'holdingsReport' }
  const link = (r: ReportRow) => (screens[r.kind] ? onward('reports', screens[r.kind]!, params, { report: r.report_id }) : undefined)
  return (
    <Frame screen="reports" title="리포트" params={params} caption="">
      <section className="card" aria-labelledby="report-list-title">
        <div className="list-head">
          <h2 id="report-list-title">리포트</h2>
          <small role="status">{reports === null ? '불러오는 중' : reports.length + '편'}</small>
          {/* The kind is chosen beside the button that makes it. A stock report is asked for from a stock, so it is not here. */}
          <div className="report-make">
            <select aria-label="만들 리포트의 유형" value={kind} onChange={(event) => setKind(event.target.value as Kind)}>
              <option value="weekly">{kindNames.weekly}</option>
              <option value="portfolio">{kindNames.portfolio}</option>
            </select>
            <button type="button" className="primary" onClick={ask} disabled={asking || writing}>
              리포트 만들기
            </button>
          </div>
        </div>
        {error && (
          <p className="field-error" role="alert">
            {error}
          </p>
        )}
        {reports !== null && !reports.length && !error && <p className="muted">아직 리포트가 없습니다. 주간 리포트는 토요일 아침에 자동으로 만들어지고, 지금 만들 수도 있습니다.</p>}
        {writing && (
          <p className="muted" role="status">
            리포트를 쓰는 중입니다. 끝나면 상태가 완료로 바뀝니다.
          </p>
        )}
        {!!reports?.length && (
          <DataTable
            grid
            label="리포트 목록"
            columns={[{ label: '작성' }, { label: '유형' }, { label: '제목' }, { label: '기간', detail: true }, { label: '상태' }]}
            rows={reports.map((r) => ({
              key: r.report_id,
              href: link(r),
              cells: [
                // The day is enough to tell reports apart. The report itself says the time it was written.
                short(new Date(new Date(r.created_at).getTime() + 9 * 3600_000).toISOString().slice(0, 10)),
                kindNames[r.kind],
                link(r) ? (
                  <a href={link(r)}>
                    <strong>{r.title}</strong>
                  </a>
                ) : (
                  r.title
                ),
                short(r.period_start) + ' ~ ' + short(r.period_end),
                <Badge tone={r.status === 'done' ? 'ok' : r.status === 'failed' ? 'bad' : 'none'}>{statusNames[r.status]}</Badge>,
              ],
            }))}
          />
        )}
      </section>
    </Frame>
  )
}

function Card({ id, no, name, side, title, children }: { id: string; no: number; name: string; side?: ReactNode; title: string | undefined; children: ReactNode }) {
  return (
    <section className="card wr-card" aria-labelledby={id}>
      <div className="wr-kicker">
        <span>
          {no} {name}
        </span>
        {side && <small>{side}</small>}
      </div>
      <h2 id={id} className="wr-title">
        {title ?? name}
      </h2>
      {children}
    </section>
  )
}

const Unread = ({ children }: { children: ReactNode }) => <p className="wr-unread">{children}</p>

function Stat({ label, value, cls }: { label: string; value: ReactNode; cls?: string }) {
  return (
    <div>
      <dt>{label}</dt>
      <dd className={cls}>{value}</dd>
    </div>
  )
}

// One bar from zero to the week's return, with the goal marked on it.
function GoalBar({ value, goal }: { value: number; goal: number | null }) {
  const top = Math.max(goal ?? 0, Math.abs(value), 1) * 1.3
  const x = (v: number) => (Math.max(0, v) / top) * 330
  return (
    <svg className="wr-chart" viewBox="0 0 330 34" role="img" aria-label={'주간 수익률 ' + pct(value, 2) + (goal === null ? '' : ', 목표 ' + goal + '%')}>
      <rect x="0" y="8" width="330" height="10" rx="5" className="wr-track" />
      <rect x="0" y="8" width={x(value)} height="10" rx="5" className={value >= 0 ? 'wr-up' : 'wr-down'} />
      {goal !== null && (
        <>
          <line x1={x(goal)} x2={x(goal)} y1="2" y2="24" className="wr-goal" />
          <text x={x(goal)} y="33" textAnchor="middle">
            목표 {goal}%
          </text>
        </>
      )}
    </svg>
  )
}

// The last weeks as bars around zero, the goal as a dashed line.
function WeeksChart({ rows, goal }: { rows: WeeklyFacts['weeks']['rows']; goal: number | null }) {
  const top = Math.max(goal ?? 0, ...rows.map((r) => Math.abs(r.return_pct ?? 0)), 1) * 1.15
  const zero = 52
  const y = (v: number) => zero - (v / top) * 44
  const step = 330 / rows.length
  return (
    <svg className="wr-chart" viewBox="0 0 330 112" role="img" aria-label={'최근 ' + rows.length + '주의 주간 수익률'}>
      <line x1="0" x2="330" y1={zero} y2={zero} className="wr-axis" />
      {goal !== null && (
        <>
          <line x1="0" x2="330" y1={y(goal)} y2={y(goal)} className="wr-goal wr-dash" />
          <text x="0" y={y(goal) - 3}>
            목표 {goal}%
          </text>
        </>
      )}
      {rows.map((r, i) => {
        const v = r.return_pct
        const last = i === rows.length - 1
        return (
          <g key={r.start}>
            {v !== null && <rect x={i * step + step * 0.18} width={step * 0.64} y={Math.min(y(v), zero)} height={Math.max(Math.abs(y(v) - zero), 1)} rx="3" className={(v >= 0 ? 'wr-up' : 'wr-down') + (last ? '' : ' wr-past')} />}
            {v !== null && last && (
              <text x={i * step + step / 2} y={(goal !== null && Math.abs(y(v) - y(goal)) < 12 ? Math.min(y(v), y(goal)) : Math.min(y(v), zero)) - 4} textAnchor="middle" className="wr-strong">
                {pct(v)}
              </text>
            )}
            <text x={i * step + step / 2} y="108" textAnchor="middle" className={last ? 'wr-strong' : undefined}>
              {last ? '이번 주' : v === null ? '없음' : short(r.start)}
            </text>
          </g>
        )
      })}
    </svg>
  )
}

// The sign follows the figure as it is shown: a change that rounds to zero carries none.
const changeText = (tile: Tile) => {
  const shown = Number(tile.change.toFixed(tile.unit === '%p' ? 2 : 1))
  return (shown > 0 ? '+' : shown < 0 ? '−' : '') + Math.abs(shown).toFixed(tile.unit === '%p' ? 2 : 1) + tile.unit
}
const closeText = (tile: Tile) => (tile.unit === '%p' ? tile.close.toFixed(2) + '%' : tile.close.toLocaleString('ko-KR', { maximumFractionDigits: 1 }))
const hundredMillion = (value: number) => (value > 0 ? '+' : value < 0 ? '−' : '') + Math.abs(value).toLocaleString('ko-KR') + '억'

// My week beside the indices: bars from a shared zero.
function CompareBars({ mine, indices }: { mine: number | null; indices: Tile[] }) {
  const rows = [...(mine === null ? [] : [{ name: '나', value: mine, own: true }]), ...indices.map((i) => ({ name: i.name, value: i.change, own: false }))]
  // One scale for both sides. The left keeps room for the row's name and a falling figure, the right for a rising figure.
  const rise = Math.max(...rows.map((r) => r.value), 0.1)
  const fall = Math.max(...rows.map((r) => -r.value), 0)
  const zero = fall ? 150 : 64
  const scale = Math.min((330 - zero - 50) / rise, fall ? (zero - 86) / fall : Infinity)
  return (
    <svg className="wr-chart" viewBox={'0 0 330 ' + rows.length * 22} role="img" aria-label={rows.map((r) => r.name + ' ' + pct(r.value)).join(', ')}>
      <line x1={zero} x2={zero} y1="0" y2={rows.length * 22} className="wr-axis" />
      {rows.map((r, i) => {
        const width = Math.max(Math.abs(r.value) * scale, 1)
        const x = r.value >= 0 ? zero : zero - width
        return (
          <g key={r.name}>
            <text x="0" y={i * 22 + 14} className="wr-rowname">
              {r.name}
            </text>
            <rect x={x} y={i * 22 + 3} width={width} height="14" rx="3" className={(r.value >= 0 ? 'wr-up' : 'wr-down') + (r.own ? '' : ' wr-past')} />
            <text x={r.value >= 0 ? x + width + 5 : x - 5} y={i * 22 + 14} textAnchor={r.value >= 0 ? 'start' : 'end'} className={'wr-value ' + (r.value >= 0 ? 'wr-uptext' : 'wr-downtext')}>
              {pct(r.value)}
            </text>
          </g>
        )
      })}
    </svg>
  )
}

function Spark({ values, up }: { values: number[]; up: boolean }) {
  if (values.length < 2) return <svg className="wr-spark" viewBox="0 0 80 16" aria-hidden="true" />
  const low = Math.min(...values)
  const span = Math.max(...values) - low || 1
  const points = values.map((v, i) => ((i / (values.length - 1)) * 80).toFixed(1) + ',' + (14 - ((v - low) / span) * 12).toFixed(1)).join(' ')
  return (
    <svg className="wr-spark" viewBox="0 0 80 16" preserveAspectRatio="none" aria-hidden="true">
      <polyline points={points} className={up ? 'wr-upline' : 'wr-downline'} />
    </svg>
  )
}

function Tiles({ tiles }: { tiles: Tile[] }) {
  return (
    <ul className="wr-tiles">
      {tiles.map((tile) => (
        <li key={tile.key}>
          <small>{tile.name}</small>
          <strong className={tile.show === 'change' ? tone(tile.change) : undefined}>{tile.show === 'change' ? changeText(tile) : closeText(tile)}</strong>
          <b className={tone(tile.change)}>{tile.show === 'change' ? (tile.key === 'night_futures' ? short(tile.as_of) + ' 밤' : '주간') : changeText(tile)}</b>
          <Spark values={tile.spark} up={tile.change >= 0} />
        </li>
      ))}
    </ul>
  )
}

function PlanBar({ plans }: { plans: WeeklyFacts['plans'] }) {
  const parts = [
    ['매수', plans.bought, 'wr-part-a'],
    ['선을 못 넘음', plans.missed_line, 'wr-part-b'],
    ['너무 오름', plans.chased, 'wr-part-c'],
    ['그 밖', plans.other + plans.open, 'wr-part-c'],
  ].filter((p) => p[1]) as [string, number, string][]
  return (
    <div className="wr-planbar" role="img" aria-label={parts.map(([label, n]) => label + ' ' + n + '건').join(', ')}>
      {parts.map(([label, n, cls]) => (
        <div key={label} style={{ flexGrow: n }}>
          <i className={cls} />
          <small>
            {label} {n}
          </small>
        </div>
      ))}
    </div>
  )
}

function Weekly({ report }: { report: ReportDetail }) {
  const f = report.facts!
  const t = report.body?.titles ?? {}
  const { goal, weeks, trades, plans } = f
  const exits = Object.entries(plans.exits)
  return (
    <div className="weekly-report">
      <Card id="wr-goal" no={1} name="목표 달성" side={goal.goal_pct === null ? '목표 없음' : '목표 ' + goal.goal_pct + '%'} title={t.goal}>
        {goal.return_pct === null ? (
          <Unread>이 주의 자산 기록이 없어 수익률을 계산하지 못했습니다. 계좌를 연결하면 날마다 기록됩니다.</Unread>
        ) : (
          <>
            <div className="wr-hero">
              <strong className={tone(goal.return_pct)}>{pct(goal.return_pct, 2)}</strong>
              {goal.gap_pct !== null && <Badge tone={goal.reached ? 'ok' : 'none'}>{goal.reached ? '달성' : Math.abs(goal.gap_pct) + '%p 부족'}</Badge>}
            </div>
            <GoalBar value={goal.return_pct} goal={goal.goal_pct} />
            <dl className="wr-stats">
              <Stat label="손익" value={goal.profit_krw === null ? none : signedWon(goal.profit_krw)} cls={tone(goal.profit_krw)} />
              <Stat label="주초 자산" value={goal.base_equity_krw === null ? none : won(Math.round(goal.base_equity_krw))} />
              <Stat label="넣고 뺀 돈" value={goal.net_transfer_krw === null ? none : signedWon(goal.net_transfer_krw).replace(/^\+0/, '0')} />
            </dl>
          </>
        )}
        {goal.goal_pct === null && (
          <p className="muted">
            주간 목표를 정하면 달성했는지를 함께 봅니다. <a href={onward('weekly', 'goal', new URLSearchParams())}>주간 목표 정하기</a>
          </p>
        )}
      </Card>

      <Card id="wr-weeks" no={2} name={'이번 주와 최근 ' + weeks.rows.length + '주'} side="막대는 주간 수익률" title={t.weeks}>
        <WeeksChart rows={weeks.rows} goal={goal.goal_pct} />
        {!!goal.days.length && (
          <p className="wr-days">
            <span>요일별 손익</span>
            {goal.days.map((d) => (
              <span key={d.date}>
                {weekday(d.date)} <b className={tone(d.profit_krw)}>{d.profit_krw === null ? none : signedWon(d.profit_krw)}</b>
              </span>
            ))}
          </p>
        )}
      </Card>

      <Card id="wr-market" no={3} name="이번 주 증시" side={f.market.indices ? '내 수익률과 견줌' : undefined} title={t.market}>
        {f.market.indices && <CompareBars mine={goal.return_pct} indices={f.market.indices} />}
        <h3 className="wr-sub">요일별 주도 테마</h3>
        <ol className="wr-chips">
          {f.market.themes.map((d) => (
            <li key={d.date}>
              <small>{weekday(d.date)}</small>
              {d.name ?? none}
            </li>
          ))}
        </ol>
        {f.market.investors && (
          <dl className="wr-stats">
            <Stat label="외국인 (주간)" value={hundredMillion(f.market.investors.foreign_100m)} cls={tone(f.market.investors.foreign_100m)} />
            <Stat label="기관 (주간)" value={hundredMillion(f.market.investors.institution_100m)} cls={tone(f.market.investors.institution_100m)} />
          </dl>
        )}
        {f.market.tiles && (
          <>
            <h3 className="wr-sub">환율, 금리, 미국 증시, 야간선물 (주간 변화)</h3>
            <Tiles tiles={f.market.tiles} />
          </>
        )}
        {(!f.market.indices || !f.market.investors || !f.market.tiles) && (
          <Unread>
            {[!f.market.indices && '지수', !f.market.investors && '외국인과 기관의 순매수', !f.market.tiles && '환율, 금리, 미국 증시, 야간선물'].filter(Boolean).join(', ')}
            은 읽지 못했습니다. 한국투자 계좌가 연결돼 있어야 읽습니다.
          </Unread>
        )}
      </Card>

      <Card id="wr-movers" no={4} name="이번 주에 움직인 것" title={t.movers}>
        {f.movers.length ? (
          <ul className="wr-movers">
            {f.movers.map((m) => (
              <li key={m.kind + m.name}>
                <p>
                  <strong>{m.name + (m.kind === 'theme' ? ' 테마' : '')}</strong> <b className={tone(m.change_pct)}>{pct(m.change_pct)}</b>
                  {m.mine && <em>{m.mine === 'holding' ? '내 보유' : '내 매매'}</em>}
                </p>
                <small>{m.why ?? (m.kind === 'theme' ? '이번 주 날마다의 등락을 더한 값입니다.' : '이번 주에 청산한 매매의 수익률입니다.')}</small>
              </li>
            ))}
          </ul>
        ) : (
          <p className="muted">이번 주의 테마 기록과 청산한 매매가 없습니다.</p>
        )}
        <Unread>움직인 까닭은 뉴스를 읽어야 붙습니다. 뉴스는 아직 읽지 못합니다.</Unread>
      </Card>

      <Card id="wr-trades" no={5} name="내 매매" side={'청산 ' + trades.count + '건, 자동 계획 ' + plans.total + '건'} title={t.trades}>
        {!!trades.count && (
          <>
            <p className="wr-dots" role="img" aria-label={trades.wins + '승 ' + trades.losses + '패'}>
              {trades.results.slice(0, 40).map((win, i) => (
                <i key={i} className={win ? 'wr-up' : 'wr-down'} />
              ))}
            </p>
            <dl className="wr-stats">
              <Stat label="승률" value={trades.win_rate_pct === null ? none : trades.win_rate_pct + '%'} />
              <Stat label="손익비" value={trades.payoff ?? none} />
              <Stat label="자동" value={trades.auto_pnl_krw === null ? none : signedWon(trades.auto_pnl_krw)} cls={tone(trades.auto_pnl_krw)} />
              <Stat label="직접" value={trades.personal_pnl_krw === null ? none : signedWon(trades.personal_pnl_krw)} cls={tone(trades.personal_pnl_krw)} />
            </dl>
          </>
        )}
        {!!plans.total && (
          <>
            <h3 className="wr-sub">자동매매 계획 {plans.total}건은 어떻게 됐나</h3>
            <PlanBar plans={plans} />
          </>
        )}
        <ul className="wr-points">
          {trades.best && trades.best.return_pct !== null && (
            <li>
              최고 {trades.best.name} <b className={tone(trades.best.return_pct)}>{pct(trades.best.return_pct)}</b>
              {trades.worst && trades.worst.name + trades.worst.return_pct !== trades.best.name + trades.best.return_pct && trades.worst.return_pct !== null && (
                <>
                  , 최악 {trades.worst.name} <b className={tone(trades.worst.return_pct)}>{pct(trades.worst.return_pct)}</b>
                </>
              )}
            </li>
          )}
          {!!exits.length && <li>산 계획의 청산은 {exits.map(([reason, n]) => (exitNames[reason] ?? reason) + ' ' + n).join(', ')}</li>}
          {(plans.account_stops > 0 || plans.watcher_stalls > 0) && (
            <li>
              자동 중지 {plans.account_stops}번, 감시 멈춤 {plans.watcher_stalls}번
            </li>
          )}
          {f.journal.map((j) => (
            <li key={j.date}>
              {weekday(j.date)}요일 일지의 다짐: {j.next_action}
            </li>
          ))}
        </ul>
      </Card>

      <Card id="wr-next" no={6} name="다음 주" side={short(f.next.start) + ' 시작'} title={t.next}>
        {f.next.schedule.length ? (
          <ul className="wr-schedule">
            {f.next.schedule.map((s) => (
              <li key={s.date}>
                <b>
                  {short(s.date)} {weekday(s.date)}
                </b>
                {s.label}
              </li>
            ))}
          </ul>
        ) : (
          <p className="muted">다음 주에는 선물이나 옵션의 만기일이 없습니다.</p>
        )}
        {f.next.night_futures_pct !== null && (
          <p className="wr-night">
            금요일 밤 야간선물 <b className={tone(f.next.night_futures_pct)}>{pct(f.next.night_futures_pct, 2)}</b>
            <small>코스피200 선물의 야간 종가를 그날 주간 종가와 견준 값입니다.</small>
          </p>
        )}
        <Unread>{f.next.night_futures_pct === null ? '야간선물과 ' : ''}경제 지표 발표 일정은 아직 읽지 못합니다.</Unread>
      </Card>
      <p className="wr-foot muted">
        {f.week.complete ? '' : '이 주는 아직 끝나지 않았습니다. '}숫자는 서버가 계산했고 제목은 {report.writer === 'rule' || !report.writer ? '서버의 규칙이' : report.writer + '가'} 썼습니다. 작성 {stamp(report.finished_at)}.
      </p>
    </div>
  )
}

// The report named in the address, or the newest of its kind without one.
export function useOpened(kind: Kind, params: URLSearchParams) {
  const chosen = params.get('report')
  const [latest, setLatest] = useState<string | null | undefined>(chosen ?? undefined)
  const [listError, setListError] = useState('')
  useEffect(() => {
    if (chosen) return setLatest(chosen)
    api<{ reports: ReportRow[] }>('GET', '/reports?kind=' + kind + '&limit=1').then(
      (r) => setLatest(r.reports[0]?.report_id ?? null),
      (reason) => (setLatest(null), setListError(explain(reason))),
    )
  }, [chosen, kind])
  const { report, error } = useReport(latest ?? null)
  return { report, failed: error || listError, none: latest === null }
}

// What a report screen shows instead of the report: an error, nothing made yet, still writing, or failed.
export function ReportState({ report, failed, none, name }: { report: ReportDetail | null; failed: string; none: boolean; name: string }) {
  return (
    <>
      {failed && (
        <p className="field-error" role="alert">
          {failed}
        </p>
      )}
      {none && !failed && (
        <section className="card">
          <p className="muted">아직 {name}가 없습니다. 리포트 목록에서 만들 수 있습니다.</p>
          <div className="work-actions">
            <a href="#/reports">리포트 목록</a>
          </div>
        </section>
      )}
      {report?.status === 'writing' && (
        <p className="muted" role="status">
          리포트를 쓰는 중입니다.
        </p>
      )}
      {report?.status === 'failed' && (
        <section className="card">
          <p className="field-error" role="alert">
            리포트를 만들지 못했습니다. {report.error}
          </p>
          <div className="work-actions">
            <a href="#/reports">리포트 목록</a>
          </div>
        </section>
      )}
    </>
  )
}

export function WeeklyReport({ params }: { params: URLSearchParams }) {
  const { report, failed, none } = useOpened('weekly', params)
  const facts = report?.kind === 'weekly' ? report.facts : null
  return (
    <Frame screen="weekly" title={facts ? facts.week.label + ' 주간 운용 리포트' : '주간 운용 리포트'} params={params} caption={facts ? short(facts.week.start) + ' ~ ' + short(facts.week.end) : ''}>
      <ReportState report={report} failed={failed} none={none} name="주간 리포트" />
      {report?.status === 'done' && facts && <Weekly report={report} />}
    </Frame>
  )
}
