import { useEffect, useRef, useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import { won } from '../orders'
import { Badge, DataTable, none } from '../strategy/Table'
import { Frame } from '../workspace/Frame'
import { onward } from '../workspace/nav'
import { api, explain, noComposingEnter, stamp } from './api'

type Kind = 'weekly' | 'stock' | 'portfolio'
export interface ReportRow {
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
interface Article {
  title: string
  url: string
  date: string | null
  source: string
}
interface Reason {
  why?: string | null
  why_sources?: Article[]
}
interface Mover extends Reason {
  kind: 'theme' | 'stock'
  name: string
  change_pct: number
  date: string | null
  mine: 'holding' | 'traded' | null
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
  why?: { note: string; explained: number }
  market: {
    themes: { date: string; name: string | null }[]
    indices: Tile[] | null
    investors: { foreign_100m: number; institution_100m: number } | null
    investor_days?: { date: string; foreign_100m: number; institution_100m: number }[] | null
    tiles: Tile[] | null
    theme_ranks?: Record<'up' | 'down', (Reason & { name: string; change_pct: number; stocks: string })[]>
  }
  // A report written before these were added does not have them.
  holdings?: (Reason & { symbol: string; name: string; value_krw: number | null; pnl_krw: number | null; change_pct: number | null; new: boolean })[]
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
    rows?: { name: string; date: string; return_pct: number | null; pnl_krw: number | null }[]
  }
  plans: { total: number; bought: number; open: number; missed_line: number; chased: number; other: number; exits: Record<string, number>; account_stops: number; watcher_stalls: number }
  journal: { date: string; next_action: string }[]
  next: { news_schedule?: { label: string; note: string; items: { date: string; label: string; source: Article }[] }; start: string; schedule: { date: string; label: string }[]; night_futures_pct: number | null; carry?: { date: string; equity_krw: number | null; cash_pct: number | null } | null }
}
export interface ReportDetail extends ReportRow {
  facts: WeeklyFacts | null
  body: ({ titles?: Record<string, string> } & Record<string, unknown>) | null
  sources: unknown[] | null
  checks: unknown[] | null
  warnings: string[] | null
  writer: string | null
  ai_model: string | null
  error: string | null
}

const kindNames: Record<Kind, string> = { weekly: '주간 운용', stock: '종목 분석', portfolio: '포트폴리오 종합' }
export const writerNames: Record<string, string> = { claude_code: 'Claude Code', codex: 'Codex', gemini_cli: 'Gemini CLI', anthropic: 'Claude', openai: 'OpenAI', google: 'Gemini' }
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
  const picker = useRef<HTMLDialogElement>(null)
  const [find, setFind] = useState('')
  const [found, setFound] = useState<{ symbol: string; name: string; market: string | null }[]>([])
  const [picked, setPicked] = useState<string | null>(null)
  // Search runs a moment after typing stops, so each key does not ask the server.
  useEffect(() => {
    const term = find.trim()
    setPicked(null)
    if (!term) return setFound([])
    let current = true
    const timer = window.setTimeout(() => api<{ stocks: typeof found }>('GET', '/stocks?' + new URLSearchParams({ q: term })).then((r) => current && setFound(r.stocks), () => current && setFound([])), 250)
    return () => {
      current = false
      window.clearTimeout(timer)
    }
  }, [find])
  const send = (body: { kind: Kind; symbol?: string }) => {
    setAsking(true)
    return api<ReportRow>('POST', '/reports', body)
      .then(read, (reason) => setError(explain(reason)))
      .finally(() => setAsking(false))
  }
  const ask = () => {
    if (kind !== 'stock') return send({ kind })
    setFind('')
    picker.current?.showModal()
  }
  const askStock = (event: FormEvent) => {
    event.preventDefault()
    if (!picked) return
    picker.current?.close()
    send({ kind: 'stock', symbol: picked })
  }
  const screens: Record<Kind, string> = { weekly: 'weekly', portfolio: 'holdingsReport', stock: 'stockReport' }
  const link = (r: ReportRow) => onward('reports', screens[r.kind], params, { report: r.report_id })
  return (
    <Frame screen="reports" title="리포트" params={params} caption="">
      <section className="card" aria-labelledby="report-list-title">
        <div className="list-head">
          <h2 id="report-list-title">리포트</h2>
          <small role="status">{reports === null ? '불러오는 중' : reports.length + '편'}</small>
          {/* The kind is chosen beside the button that makes it. A stock report asks which stock before it is made. */}
          <div className="report-make">
            <select aria-label="만들 리포트의 유형" value={kind} onChange={(event) => setKind(event.target.value as Kind)}>
              <option value="weekly">{kindNames.weekly}</option>
              <option value="portfolio">{kindNames.portfolio}</option>
              <option value="stock">{kindNames.stock}</option>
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
                <a href={link(r)}>
                  <strong>{r.title}</strong>
                </a>,
                short(r.period_start) + ' ~ ' + short(r.period_end),
                <Badge tone={r.status === 'done' ? 'ok' : r.status === 'failed' ? 'bad' : 'none'}>{statusNames[r.status]}</Badge>,
              ],
            }))}
          />
        )}
      </section>
      <dialog ref={picker} aria-labelledby="stock-report-title" className="stock-add">
        <h2 id="stock-report-title">종목 리포트 만들기</h2>
        <form onSubmit={askStock}>
          <label>
            종목 검색
            <input type="search" autoFocus value={find} placeholder="종목명 또는 코드" onKeyDown={noComposingEnter} onChange={(event) => setFind(event.target.value)} />
          </label>
          <fieldset className="stock-options">
            <legend className="visually-hidden">리포트를 만들 종목</legend>
            {found.map((stock) => (
              <label key={stock.symbol}>
                <input type="radio" name="report-stock" checked={picked === stock.symbol} onChange={() => setPicked(stock.symbol)} />
                <span>{stock.name}</span>
                <small>{stock.symbol}</small>
                <small className="numeric">{stock.market}</small>
              </label>
            ))}
            {!found.length && <p className="muted">{find.trim() ? '검색어에 맞는 종목이 없습니다.' : '종목명이나 코드를 입력하세요.'}</p>}
          </fieldset>
          <div className="work-actions">
            <button type="button" onClick={() => picker.current?.close()}>
              취소
            </button>
            <button className="primary" disabled={!picked || asking}>
              {picked ? '리포트 만들기' : '종목을 고르세요'}
            </button>
          </div>
        </form>
      </dialog>
    </Frame>
  )
}

const Unread = ({ children }: { children: ReactNode }) => <p className="wr-unread">{children}</p>

// A name on the left and its value on the right, one line each: what a phone reads fastest.
function Rows({ rows }: { rows: ([string, ReactNode] | [string, ReactNode, string | undefined])[] }) {
  return (
    <dl className="wr-rows">
      {rows.map(([label, value, cls]) => (
        <div key={label}>
          <dt>{label}</dt>
          <dd className={cls}>{value}</dd>
        </div>
      ))}
    </dl>
  )
}

// Bars from a shared zero, one row each: gains to the right, losses to the left. The value is written at the end of its bar.
function SignedBars({ rows }: { rows: { name: string; value: number; text: string; strong?: boolean }[] }) {
  const rise = Math.max(...rows.map((r) => r.value), 0)
  const fall = Math.max(...rows.map((r) => -r.value), 0)
  const label = 62
  const room = 92 // the widest value text
  const span = 330 - label - room
  // The zero sits where both sides fit: all gains start right after the names.
  const zero = label + (fall ? Math.max((span * fall) / (rise + fall), Math.min(room, span / 2)) : 0)
  const scale = Math.min(rise ? (330 - zero - room) / rise : Infinity, fall ? (zero - label) / fall : Infinity)
  const step = 30
  return (
    <svg className="wr-chart wr-bars" viewBox={'0 0 330 ' + rows.length * step} role="img" aria-label={rows.map((r) => r.name + ' ' + r.text).join(', ')}>
      <line x1={zero} x2={zero} y1="0" y2={rows.length * step} className="wr-axis" />
      {rows.map((r, i) => {
        const width = Math.max(Math.abs(r.value) * (Number.isFinite(scale) ? scale : 0), 1.5)
        const x = r.value >= 0 ? zero : zero - width
        return (
          <g key={r.name}>
            <text x="0" y={i * step + 20} className={r.strong ? 'wr-strong' : undefined}>
              {r.name}
            </text>
            <rect x={x} y={i * step + 7} width={width} height="16" rx="3" className={(r.value >= 0 ? 'wr-up' : 'wr-down') + (r.strong === false ? ' wr-past' : '')} />
            <text x={zero + (r.value >= 0 ? width : 0) + 6} y={i * step + 20} className={'wr-value ' + (r.value > 0 ? 'wr-uptext' : r.value < 0 ? 'wr-downtext' : '')}>
              {r.text}
            </text>
          </g>
        )
      })}
    </svg>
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
    <ol className="wr-grid wr-grid-quotes">
      <li className="wr-grid-head">
        <span />
        <span />
        <span>금요일</span>
        <span>주간 변화</span>
      </li>
      {tiles.map((tile) => (
        <li key={tile.key}>
          {/* The full name of the index does not fit a phone's row beside two figures. */}
          <span>{tile.key === 'sox' ? '미 반도체 지수' : tile.name}</span>
          <Spark values={tile.spark} up={tile.change >= 0} />
          <b>{tile.key === 'night_futures' ? short(tile.as_of) + ' 밤' : closeText(tile)}</b>
          <b className={tone(tile.change)}>{changeText(tile)}</b>
        </li>
      ))}
    </ol>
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

function ArticleLink({ article }: { article: Article }) {
  return /^https?:\/\//i.test(article.url)
    ? <a href={article.url} target="_blank" rel="noreferrer">{article.title}</a>
    : <span>{article.title}</span>
}

function WeeklyReason({ item }: { item: Reason }) {
  if (!item.why) return null
  return (
    <div className="wr-reason">
      <p>{item.why}</p>
      {item.why_sources?.map(article => <div key={article.url}><ArticleLink article={article} /></div>)}
    </div>
  )
}

function Weekly({ report, params }: { report: ReportDetail; params: URLSearchParams }) {
  const mode = useMode()
  const f = report.facts!
  const t = report.body?.titles ?? {}
  const { goal, weeks, trades, plans } = f
  const exits = Object.entries(plans.exits)
  const measured = weeks.rows.filter((w) => w.return_pct !== null)
  const compound = (measured.reduce((level, w) => level * (1 + w.return_pct! / 100), 1) - 1) * 100
  const bestWeek = measured.reduce((a, w) => (w.return_pct! > a.return_pct! ? w : a), measured[0])
  const worstWeek = measured.reduce((a, w) => (w.return_pct! < a.return_pct! ? w : a), measured[0])
  const led = f.market.themes.map((d) => d.name).filter((name): name is string => !!name)
  // One theme led every day: say it once instead of five times.
  const sameTheme = led.length > 1 && led.every((name) => name === led[0]) ? led[0] : null
  const newsSchedule = f.next.news_schedule
  const articles = (report.sources ?? []) as (Article & { about: string; used: boolean })[]
  const ranks = f.market.theme_ranks
  // The pieces of the report. Each is the same on every device: what differs is where the frame puts them.
  const known = goal.return_pct !== null
  const hero = !known ? (
    <Unread>이 주의 자산 기록이 없어 수익률을 계산하지 못했습니다. 계좌를 연결하면 날마다 기록됩니다.</Unread>
  ) : (
    <>
      <div className="wr-hero">
        <strong className={tone(goal.return_pct)}>{pct(goal.return_pct!, 2)}</strong>
        {goal.gap_pct !== null && <Badge tone={goal.reached ? 'ok' : 'none'}>{goal.reached ? '달성' : Math.abs(goal.gap_pct) + '%p 부족'}</Badge>}
      </div>
      <GoalBar value={goal.return_pct!} goal={goal.goal_pct} />
    </>
  )
  const goalRows = known && (
            <Rows
              rows={[
                ['이번 주 손익', goal.profit_krw === null ? none : signedWon(goal.profit_krw), tone(goal.profit_krw)],
                ['주초 자산', goal.base_equity_krw === null ? none : won(Math.round(goal.base_equity_krw))],
                ['넣고 뺀 돈', goal.net_transfer_krw === null ? none : signedWon(goal.net_transfer_krw).replace(/^\+0/, '0')],
              ]}
            />
  )
  const dayBars = known && !!goal.days.length && (
              <>
                <h3 className="wr-sub">요일별 손익</h3>
                <SignedBars rows={goal.days.map((d) => ({ name: weekday(d.date) + ' ' + short(d.date), value: d.profit_krw ?? 0, text: d.profit_krw === null ? '없음' : signedWon(d.profit_krw) }))} />
              </>
  )
  const goalHint = goal.goal_pct === null && (
          <p className="muted">
            주간 목표를 정하면 달성했는지를 함께 봅니다. <a href={onward('weekly', 'goal', new URLSearchParams())}>주간 목표 정하기</a>
          </p>
  )
  const weeksPart = (
    <>
        <WeeksChart rows={weeks.rows} goal={goal.goal_pct} />
        {!!measured.length && (
          <Rows
            rows={[
              [measured.length + '주 누적', pct(compound, 2), tone(compound)],
              ['주 평균', pct(measured.reduce((sum, w) => sum + w.return_pct!, 0) / measured.length, 2)],
              ['가장 좋은 주', bestWeek.label + ' ' + pct(bestWeek.return_pct!, 2), tone(bestWeek.return_pct)],
              ['가장 나쁜 주', worstWeek.label + ' ' + pct(worstWeek.return_pct!, 2), tone(worstWeek.return_pct)],
              ...(weeks.reached === null ? [] : [['목표를 이룬 주', weeks.reached + '주'] as [string, string]]),
            ]}
          />
        )}
    </>
  )
  const versus = (
    <>
        {f.market.indices && (
          <SignedBars
            rows={[
              ...(goal.return_pct === null ? [] : [{ name: '내 계좌', value: goal.return_pct, text: pct(goal.return_pct), strong: true }]),
              ...f.market.indices.map((i) => ({ name: i.name, value: i.change, text: pct(i.change) })),
            ]}
          />
        )}
        <h3 className="wr-sub">주도 테마</h3>
        {sameTheme ? (
          <p className="wr-line">
            {led.length}일 내내 <strong>{sameTheme}</strong>
          </p>
        ) : (
          <ol className="wr-grid wr-grid-2">
            {f.market.themes.map((d) => (
              <li key={d.date}>
                <span>{weekday(d.date)}요일</span>
                <b>{d.name ?? '없음'}</b>
              </li>
            ))}
          </ol>
        )}
    </>
  )
  const investors = f.market.investors && (
          <>
            <h3 className="wr-sub">누가 샀나 (코스피와 코스닥)</h3>
            <ol className="wr-grid wr-grid-3">
              <li className="wr-grid-head">
                <span />
                <span>외국인</span>
                <span>기관</span>
              </li>
              {(f.market.investor_days ?? []).map((d) => (
                <li key={d.date}>
                  <span>{weekday(d.date)}요일</span>
                  <b className={tone(d.foreign_100m)}>{hundredMillion(d.foreign_100m)}</b>
                  <b className={tone(d.institution_100m)}>{hundredMillion(d.institution_100m)}</b>
                </li>
              ))}
              <li className="wr-grid-total">
                <span>주간</span>
                <b className={tone(f.market.investors.foreign_100m)}>{hundredMillion(f.market.investors.foreign_100m)}</b>
                <b className={tone(f.market.investors.institution_100m)}>{hundredMillion(f.market.investors.institution_100m)}</b>
              </li>
            </ol>
          </>
  )
  const quotes = f.market.tiles && (
          <>
            <h3 className="wr-sub">환율, 금리, 미국 증시</h3>
            <Tiles tiles={f.market.tiles} />
          </>
  )
  const marketUnread = (!f.market.indices || !f.market.investors || !f.market.tiles) && (
          <Unread>
            {[!f.market.indices && '지수', !f.market.investors && '외국인과 기관의 순매수', !f.market.tiles && '환율, 금리, 미국 증시, 야간선물'].filter(Boolean).join(', ')}
            은 읽지 못했습니다. 한국투자 계좌가 연결돼 있어야 읽습니다.
          </Unread>
  )
  const themes =
        ranks && (ranks.up.length > 0 || ranks.down.length > 0) ? (
          <>
            <div className="wk-pair">
            {(
              [
                ['많이 오른 테마', ranks.up],
                ['많이 내린 테마', ranks.down],
              ] as const
            ).map(
              ([name, list]) =>
                !!list.length && (
                  <div key={name}>
                    <h3 className="wr-sub">{name}</h3>
                    <ol className="wr-grid wr-grid-2 wr-ranks">
                      {list.map((theme) => (
                        <li key={theme.name}>
                          <span>
                            {theme.name}
                            {theme.stocks && <small>{theme.stocks}</small>}
                          </span>
                          <b className={tone(theme.change_pct)}>{pct(theme.change_pct)}</b>
                          <WeeklyReason item={theme} />
                        </li>
                      ))}
                    </ol>
                  </div>
                ),
            )}
            </div>
            <p className="wr-note">테마의 등락은 그 주 날마다의 종가 등락을 더한 값입니다.</p>
          </>
        ) : f.movers.length ? (
          <ul className="wr-movers">
            {f.movers.map((m) => (
              <li key={m.kind + m.name}>
                <p>
                  <strong>{m.name + (m.kind === 'theme' ? ' 테마' : '')}</strong> <b className={tone(m.change_pct)}>{pct(m.change_pct)}</b>
                  {m.mine && <em>{m.mine === 'holding' ? '내 보유' : '내 매매'}</em>}
                </p>
                <WeeklyReason item={m} />
              </li>
            ))}
          </ul>
        ) : (
          <p className="muted">이번 주의 테마 기록과 청산한 매매가 없습니다.</p>
        )
  const holdings = !!f.holdings?.length && (
          <>
            <ol className="wr-grid wr-grid-3">
              <li className="wr-grid-head">
                <span />
                <span>주간 등락</span>
                <span>평가손익</span>
              </li>
              {f.holdings.map((h) => (
                <li key={h.symbol}>
                  <span className="wr-named">
                    <span>{h.name}</span>
                    {h.new && <em title="이번 주에 새로 산 종목">신규</em>}
                  </span>
                  <b className={tone(h.change_pct)}>{h.change_pct === null ? '없음' : pct(h.change_pct)}</b>
                  <b className={tone(h.pnl_krw)}>{h.pnl_krw === null ? '없음' : signedWon(h.pnl_krw)}</b>
                  <WeeklyReason item={h} />
                </li>
              ))}
            </ol>
          </>
  )
  const reasonNote = f.why?.explained
    ? <p className="wr-note">{f.why.note}</p>
    : <Unread>이 리포트에는 뉴스에서 확인한 등락 이유가 없습니다.</Unread>
  const tradeStats = !!trades.count && (
          <>
            <p className="wr-dots" role="img" aria-label={trades.wins + '승 ' + trades.losses + '패'}>
              {trades.results.slice(0, 40).map((win, i) => (
                <i key={i} className={win ? 'wr-up' : 'wr-down'} />
              ))}
            </p>
            <Rows
              rows={[
                ['승률', trades.win_rate_pct === null ? none : trades.win_rate_pct + '%'],
                ['손익비 (평균 이익 ÷ 평균 손실)', trades.payoff ?? none],
                ['자동매매의 실현손익', trades.auto_pnl_krw === null ? none : signedWon(trades.auto_pnl_krw), tone(trades.auto_pnl_krw)],
                ['직접 매매의 실현손익', trades.personal_pnl_krw === null ? none : signedWon(trades.personal_pnl_krw), tone(trades.personal_pnl_krw)],
              ]}
            />
          </>
  )
  const tradeList = !!trades.rows?.length && (
              <>
                <h3 className="wr-sub">청산한 매매 {trades.rows.length}건</h3>
                <ol className="wr-grid wr-grid-4">
                  {trades.rows.slice(0, 30).map((r, i) => (
                    <li key={i}>
                      <span>{weekday(r.date)}</span>
                      <span>{r.name}</span>
                      <b className={tone(r.return_pct)}>{r.return_pct === null ? '없음' : pct(r.return_pct)}</b>
                      <b className={tone(r.pnl_krw)}>{r.pnl_krw === null ? '없음' : signedWon(r.pnl_krw)}</b>
                    </li>
                  ))}
                </ol>
              </>
  )
  const tradeNotes = (
    <>
        {!!plans.total && (
          <>
            <h3 className="wr-sub">자동매매 계획 {plans.total}건은 어떻게 됐나</h3>
            <PlanBar plans={plans} />
          </>
        )}
        <ul className="wr-points">
          {!trades.rows?.length && trades.best && trades.best.return_pct !== null && (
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
        </ul>
    </>
  )
  const nextPart = (
    <>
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
          <p className="wr-line">다음 주에는 선물이나 옵션의 만기일이 없습니다.</p>
        )}
        <h3 className="wr-sub">{newsSchedule?.label ?? '뉴스에서 찾은 다음 주 일정'}</h3>
        {newsSchedule?.items.length ? (
          <>
            <ul className="wr-schedule">
              {newsSchedule.items.map((item, i) => (
                <li key={item.date + item.label + i}>
                  <b>{short(item.date)} {weekday(item.date)}</b>
                  <div>{item.label}<div className="wr-article"><ArticleLink article={item.source} /></div></div>
                </li>
              ))}
            </ul>
            <p className="wr-note">{newsSchedule.note}</p>
          </>
        ) : <Unread>이 리포트에는 기사에서 날짜를 확인한 일정이 없습니다.</Unread>}
        {(f.next.carry || !!f.holdings?.length) && (
          <>
            <h3 className="wr-sub">다음 주로 넘어가는 것</h3>
            <Rows
              rows={[
                ...(f.holdings ? [['보유 종목', f.holdings.length + '종목'] as [string, string]] : []),
                ...(f.next.carry?.cash_pct != null ? [['현금의 비중', f.next.carry.cash_pct + '%'] as [string, string]] : []),
                ...(f.next.carry?.equity_krw != null ? [['주말 평가자산', won(Math.round(f.next.carry.equity_krw))] as [string, string]] : []),
                ...(plans.open ? [['끝나지 않은 매매 계획', plans.open + '건'] as [string, string]] : []),
              ]}
            />
          </>
        )}
        {!!f.journal.length && (
          <>
            <h3 className="wr-sub">일지에 적은 다짐</h3>
            <ul className="wr-points">
              {f.journal.map((j) => (
                <li key={j.date}>{j.next_action}</li>
              ))}
            </ul>
          </>
        )}
        {f.next.night_futures_pct !== null && (
          <p className="wr-night">
            금요일 밤 야간선물 <b className={tone(f.next.night_futures_pct)}>{pct(f.next.night_futures_pct, 2)}</b>
            <small>코스피200 선물의 야간 종가를 그날 주간 종가와 견준 값입니다.</small>
          </p>
        )}
        {f.next.night_futures_pct === null && <Unread>야간선물 종가를 읽지 못했습니다.</Unread>}

    </>
  )
  const foot = (
      <footer className="wr-foot muted">
        {!!articles.length && (
          <details className="wr-articles">
            <summary>근거 보기 ({articles.length}건)</summary>
            <ul>{articles.map((article, i) => (
              <li key={article.url + i}>
                <ArticleLink article={article} />
                <small>{[article.about, article.source, article.date, article.used ? '본문 근거' : '참고 기사'].filter(Boolean).join(', ')}</small>
              </li>
            ))}</ul>
          </details>
        )}
        <p>
          {f.week.complete ? '' : '이 주는 아직 끝나지 않았습니다. '}숫자는 서버가 계산했고 제목은 {report.writer === 'rule' || !report.writer ? '서버의 규칙이' : (writerNames[report.writer] ?? report.writer) + '가'} 썼습니다.
          {report.warnings?.some(w => w.startsWith('ai:') || w.startsWith('ai_title_missing:') || (w.startsWith('ai_number:') && !w.startsWith('ai_number:why:'))) ? ' AI가 쓰지 못했거나 확인되지 않은 숫자를 쓴 제목은 서버의 규칙이 쓴 것으로 두었습니다.' : ''} 작성 {stamp(report.finished_at)}.
        </p>
      </footer>
  )

  // The five figures the week is judged by. A desktop shows all five across its top, a phone and a tablet three under the headline.
  const kospi = f.market.indices?.find((i) => i.key === 'kospi')
  const ahead = known && kospi ? goal.return_pct! - kospi.change : null
  const cash = f.next.carry?.cash_pct
  const kpis: [string, ReactNode, string | undefined, string][] = [
    ['주간 수익률', known ? pct(goal.return_pct!, 2) : '없음', tone(goal.return_pct),
      goal.goal_pct === null ? '목표 없음' : goal.reached ? '목표 ' + goal.goal_pct + '% 달성' : '목표 ' + goal.goal_pct + '%에 ' + Math.abs(goal.gap_pct ?? 0) + '%p 부족'],
    ['이번 주 손익', goal.profit_krw === null ? '없음' : signedWon(goal.profit_krw), tone(goal.profit_krw), goal.base_equity_krw === null ? '주초 자산 없음' : '주초 ' + Math.round(goal.base_equity_krw / 10000).toLocaleString('ko-KR') + '만원'],
    ['코스피 대비', ahead === null ? '없음' : (ahead > 0 ? '+' : ahead < 0 ? '−' : '') + Math.abs(ahead).toFixed(1) + '%p', tone(ahead), kospi ? '코스피 ' + pct(kospi.change) : '지수를 읽지 못함'],
    ['청산한 매매', trades.count ? trades.wins + '승 ' + trades.losses + '패' : '없음', undefined, trades.win_rate_pct === null ? '이번 주에 청산 없음' : '승률 ' + trades.win_rate_pct + '%'],
    ['현금의 비중', cash == null ? '없음' : cash + '%', undefined, f.holdings ? '보유 ' + f.holdings.length + '종목' : '보유 기록 없음'],
  ]
  const figures = (list: typeof kpis) => (
    <dl className="wk-kpis">
      {list.map(([label, value, cls, note]) => (
        <div key={label}>
          <dt>{label}</dt>
          <dd className={cls}>{value}</dd>
          <small>{note}</small>
        </div>
      ))}
    </dl>
  )
  const sections = [
    { key: 'result', name: '성과', title: t.weeks, body: <>{goalRows}{dayBars}<h3 className="wr-sub">최근 {weeks.rows.length}주의 주간 수익률</h3>{weeksPart}{goalHint}</> },
    { key: 'market', name: '증시', title: t.market, body: <>{versus}<div className="wk-pair"><div>{investors}</div><div>{quotes}</div></div>{marketUnread}</> },
    { key: 'stocks', name: '종목', title: t.movers, body: <>{themes}{holdings && <h3 className="wr-sub">내 보유 종목의 한 주</h3>}{holdings}{reasonNote}</> },
    { key: 'trades', name: '매매', title: t.trades, body: <><div className="wk-pair"><div>{tradeStats}</div><div>{tradeList}</div></div>{tradeNotes}</> },
    { key: 'next', name: '다음 주', title: t.next, body: nextPart },
  ]
  const headline = (
    <section className="card wk-hero" aria-labelledby="wk-headline">
      <p className="wr-kicker">
        <span>{f.week.label} 주간 운용</span>
        <small>{goal.goal_pct === null ? '목표 없음' : '목표 ' + goal.goal_pct + '%'}</small>
      </p>
      <h2 id="wk-headline" className="wr-title">
        {t.goal}
      </h2>
      {hero}
      {figures(kpis.slice(1, 4))}
    </section>
  )

  // A desktop is a board: every part is on the screen at once, sized by how much it holds.
  if (mode === 'desktop')
    return (
      <div className="weekly-report wk wk-desktop">
        {figures(kpis)}
        <div className="wk-board">
          <Panel span={7} name="목표와 요일별 손익" title={t.goal}>
            <div className="wk-pair">
              <div>
                {/* The return is already the first figure of the strip above: here only its bar against the goal. */}
                {known ? <GoalBar value={goal.return_pct!} goal={goal.goal_pct} /> : hero}
                {goalRows}
              </div>
              <div>{dayBars}</div>
            </div>
            {goalHint}
          </Panel>
          <Panel span={5} name={'최근 ' + weeks.rows.length + '주'} title={t.weeks}>
            {weeksPart}
          </Panel>
          <Panel span={12} name="이번 주 증시" title={t.market}>
            <div className="wk-trio">
              <div>{versus}</div>
              <div>{investors}</div>
              <div>{quotes}</div>
            </div>
            {marketUnread}
          </Panel>
          <Panel span={7} name="이번 주에 움직인 테마" title={t.movers}>
            {themes}
            {reasonNote}
          </Panel>
          <Panel span={5} name="내 보유 종목의 한 주" title={f.holdings?.length ? '보유 ' + f.holdings.length + '종목의 주간 등락' : '보유 기록이 없습니다'}>
            {holdings}
          </Panel>
          <Panel span={8} name="내 매매" title={t.trades}>
            <div className="wk-pair">
              <div>{tradeStats}</div>
              <div>{tradeList}</div>
            </div>
            {tradeNotes}
          </Panel>
          <Panel span={4} name="다음 주" title={t.next}>
            {nextPart}
          </Panel>
        </div>
        {foot}
      </div>
    )
  // A tablet keeps the result in a rail on the left and turns the rest over in tabs beside it.
  // A phone shows the headline, then one part at a time under tabs that stay at the top.
  const tabbed = mode === 'tablet' ? sections.slice(1) : sections
  const active = tabbed.find((s) => s.key === params.get('tab')) ?? tabbed[0]
  const pick = (key: string) => {
    const query = new URLSearchParams(params)
    query.set('tab', key)
    location.replace('#/weekly?' + query)
  }
  const tabs = (
    <>
      <div className="wk-tabs" role="tablist" aria-label="리포트의 부분">
        {tabbed.map((s, i) => (
          <button
            type="button"
            role="tab"
            key={s.key}
            id={'wk-tab-' + s.key}
            aria-selected={s === active}
            aria-controls="wk-panel"
            tabIndex={s === active ? 0 : -1}
            onClick={() => pick(s.key)}
            onKeyDown={(event) => {
              const step = event.key === 'ArrowRight' ? 1 : event.key === 'ArrowLeft' ? -1 : 0
              if (!step) return
              const next = tabbed[(i + step + tabbed.length) % tabbed.length]
              pick(next.key)
              requestAnimationFrame(() => document.getElementById('wk-tab-' + next.key)?.focus())
            }}
          >
            {s.name}
          </button>
        ))}
      </div>
      <section className="card wk-panel" role="tabpanel" id="wk-panel" aria-labelledby={'wk-tab-' + active.key}>
        <h2 className="wr-title">{active.title ?? active.name}</h2>
        {active.body}
      </section>
    </>
  )
  if (mode === 'tablet')
    return (
      <div className="weekly-report wk wk-tablet">
        <aside>
          {headline}
          <section className="card wk-panel" aria-labelledby="wk-result">
            <h2 id="wk-result" className="wr-title">
              {sections[0].title ?? sections[0].name}
            </h2>
            {sections[0].body}
          </section>
        </aside>
        <div>{tabs}</div>
        {foot}
      </div>
    )
  return (
    <div className="weekly-report wk wk-phone">
      {headline}
      {tabs}
      {foot}
    </div>
  )
}

function Panel({ span, name, title, children }: { span: number; name: string; title: string | undefined; children: ReactNode }) {
  return (
    <section className={'card wk-panel wk-span-' + span} aria-label={name}>
      <p className="wr-kicker">
        <span>{name}</span>
      </p>
      <h2 className="wr-title">{title ?? name}</h2>
      {children}
    </section>
  )
}

type Mode = 'phone' | 'tablet' | 'desktop'
const modeNow = (): Mode => (matchMedia('(min-width: 1200px)').matches ? 'desktop' : matchMedia('(min-width: 768px)').matches ? 'tablet' : 'phone')
// Which of the three frames fits the window. The frame is chosen in code, not hidden by CSS: each device gets its own structure, not one structure bent three ways.
function useMode() {
  const [mode, setMode] = useState<Mode>(modeNow)
  useEffect(() => {
    const queries = [matchMedia('(min-width: 1200px)'), matchMedia('(min-width: 768px)')]
    const update = () => setMode(modeNow())
    queries.forEach((q) => q.addEventListener('change', update))
    // The window may have changed between the first render and the listeners above.
    update()
    return () => queries.forEach((q) => q.removeEventListener('change', update))
  }, [])
  return mode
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
      {report?.status === 'done' && facts && <Weekly report={report} params={params} />}
    </Frame>
  )
}
