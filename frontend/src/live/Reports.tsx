import { ReportView } from './ReportView'
import { WeeklyIndicators } from './WeeklyIndicators'
import { usePagination } from '../Pagination'
import { ChartBands, chartValue } from '../ChartTooltip'
import { useEffect, useRef, useState } from 'react'
import { scaleLinear } from '@visx/scale'
import { Bar, LinePath } from '@visx/shape'
import type { FormEvent, ReactNode } from 'react'
import { won } from '../orders'
import { Badge, DataTable, none } from '../strategy/Table'
import { Frame } from '../workspace/Frame'
import { onward } from '../workspace/nav'
import { api, explain, noComposingEnter, stamp } from './api'
import './weekly.css'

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
export interface Tile {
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
interface ReviewStock {
  symbol: string
  name: string
  start_date: string | null
  end_date: string | null
  change_pct: number | null
  buy_days: string[]
  plan_days: string[]
  exit_count: number
  realized_pnl_krw: number | null
}

interface AutoReview {
  themes: { name: string; morning_days: string[]; close_rank: number | null; change_sum_pct: number | null; stocks: ReviewStock[] }[]
  market_leaders?: { start_date: string | null; end_date: string | null; measured_count: number; stocks: (ReviewStock & { themes: string[] })[] }
  sample: { named_count: number; matched_count: number; measured_count?: number; rising_count: number; bought_rising_count: number; planned_only_rising_count: number; closed_count: number; realized_pnl_krw: number | null }
  auto: { bought_stocks?: { symbol: string; name: string; buy_days: string[] }[]; buy_symbols: number; plan_symbols: number; exit_count: number; realized_pnl_krw: number | null }
}

interface StrategyPerf {
  version_id: string
  strategy_name: string
  version_no: number
  plans: number
  bought: number
  closed: number
  wins: number
  losses: number
  pnl_krw: number | null
  return_pct: number | null
  backtest_return_pct: number | null
  backtest_win_rate_pct: number | null
}
export interface JournalNote {
  date: string
  memo: string
  next_action: string
  reviews?: string[]
}
export interface WeeklyFacts {
  auto_review?: AutoReview
  week: { start: string; end: string; until: string; label: string; complete: boolean }
  goal: {
    base_date?: string | null
    as_of?: string | null
    kospi_pct?: number | null
    excess_pct?: number | null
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
    pnl_krw?: number | null
    payoff: number | null
    auto_pnl_krw: number | null
    personal_pnl_krw: number | null
    best: Trade | null
    worst: Trade | null
    rows?: { symbol?: string; method?: string; name: string; date: string; return_pct: number | null; pnl_krw: number | null }[]
  }
  plans: { total: number; bought: number; open: number; missed_line: number; chased: number; other: number; exits: Record<string, number>; account_stops: number; watcher_stalls: number }
  strategies?: StrategyPerf[]
  journal_notes?: JournalNote[]
  journal: { date: string; next_action: string }[]
  next: { news_schedule?: { label: string; note: string; items: { date: string; label: string; source: Article }[] }; start: string; schedule: { date: string; label: string }[]; night_futures_pct: number | null; carry?: { date: string; equity_krw: number | null; cash_pct: number | null } | null }
}
export interface ReportSource {
  kind: string
  title: string
  url: string
  date: string | null
  source: string | null
  symbol?: string | null
  about?: string | null
  used?: boolean | null
}
export interface ReportDetail extends ReportRow {
  facts: WeeklyFacts | null
  body: ({ titles?: Record<string, string>; summary?: string; chapters?: Record<string, string> } & Record<string, unknown>) | null
  sources: ReportSource[] | null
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
          <g key={r.name} {...chartValue(r.name + ' ' + r.text)}>
            <rect width={330} height={step} y={i * step} fill="transparent" />
            <text x="0" y={i * step + 20} className={r.strong ? 'wr-strong' : undefined}>
              {r.name}
            </text>
            <rect x={x} y={i * step + 7} width={width} height="16" rx="3" className={(r.strong ? 'wb-own' : r.value >= 0 ? 'wr-up' : 'wr-down') + (r.strong === false ? ' wr-past' : '')} />
            <text x={zero + (r.value >= 0 ? width : 0) + 6} y={i * step + 20} className={'wr-value ' + (r.value > 0 ? 'wr-uptext' : r.value < 0 ? 'wr-downtext' : '')}>
              {r.text}
            </text>
          </g>
        )
      })}
    </svg>
  )
}


// The last weeks as bars around zero, the goal as a dashed line.
function WeeksChart({ rows, goal }: { rows: WeeklyFacts['weeks']['rows']; goal: number | null }) {
  const top = Math.max(Math.abs(goal ?? 0), ...rows.map((r) => Math.abs(r.return_pct ?? 0)), 1) * 1.15
  const zero = 52
  const y = scaleLinear<number>({ domain: [-top, top], range: [zero + 44, zero - 44] })
  const left = 54
  const step = (330 - left) / rows.length
  return (
    <svg className="wr-chart" viewBox="0 0 330 112" role="img" aria-label={'최근 주간 수익률. ' + rows.map(row => short(row.start) + ' 시작 주 ' + (row.return_pct === null ? '기록 없음' : pct(row.return_pct, 2))).join(', ')}>
      {y.ticks(4).filter(t => t !== 0 && (goal === null || Math.abs(y(t) - y(goal)) > 13)).map(t => (
        <g key={t}><text x={left - 5} textAnchor="end" y={y(t) + 4}>{t}%</text>
          <line x1={left} x2="330" y1={y(t)} y2={y(t)} className="wr-axis" opacity={0.4} /></g>
      ))}
      <line x1={left} x2="330" y1={zero} y2={zero} className="wr-axis" />
      <text x={left - 5} textAnchor="end" y={zero + (goal !== null && Math.abs(y(goal) - zero) < 12 ? 12 : 4)}>0%</text>
      {goal !== null && (
        <>
          <line x1={left} x2="330" y1={y(goal)} y2={y(goal)} className="wr-goal wr-dash" />
          <text x={left - 5} textAnchor="end" y={y(goal) - 3}>
            목표 {goal}%
          </text>
        </>
      )}
      {rows.map((r, i) => {
        const v = r.return_pct
        const last = i === rows.length - 1
        return (
          <g key={r.start} {...chartValue(r.start + ' 시작 주\n수익률 ' + (v === null ? '기록 없음' : pct(v, 2)) + (goal === null ? '' : '\n목표 ' + goal + '%'))}>
            <rect x={left + i * step} width={step} height={112} fill="transparent" />
            {v !== null && <Bar x={left + i * step + step * 0.18} width={step * 0.64} y={Math.min(y(v), zero)} height={Math.max(Math.abs(y(v) - zero), 1)} rx="3" className={(v >= 0 ? 'wr-up' : 'wr-down') + (last ? '' : ' wr-past')} />}
            {v !== null && last && (
              <text x={328} y={(goal !== null && Math.abs(y(v) - y(goal)) < 12 ? Math.min(y(v), y(goal)) : Math.min(y(v), zero)) - 4} textAnchor="end" className="wr-strong">
                {pct(v, 2)}
              </text>
            )}
            <text x={last ? 328 : left + i * step + step / 2} y="108" textAnchor={last ? 'end' : 'middle'} className={last ? 'wr-strong' : undefined}>
              {last ? '이번 주' : rows.length > 5 && (i % 2 === 1 || i === rows.length - 2) ? '' : short(r.start)}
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


function Spark({ tile }: { tile: Tile }) {
  const values = tile.spark
  const up = tile.change >= 0
  if (!values.length) return <svg className="wr-spark" viewBox="0 0 80 16" aria-hidden="true" />
  const low = Math.min(...values)
  const span = Math.max(...values) - low || 1
  return (
    <svg className="wr-spark" viewBox="0 0 80 16" preserveAspectRatio="none" role="img" aria-label={tile.name + ' 최근 종가'}>
      <LinePath data={values} x={(_, i) => values.length === 1 ? 40 : 80 * i / (values.length - 1)} y={v => 14 - (v - low) / span * 12} className={up ? 'wr-upline' : 'wr-downline'} />
      {values.length === 1 && <circle cx={40} cy={14} r={2} fill="currentColor" />}
      <ChartBands labels={values.map((value, i) => tile.name + ' ' + (i + 1) + '번째 종가 ' + closeText({ ...tile, close: value }))} start={0} end={80} height={16} />
    </svg>
  )
}

function Tiles({ tiles }: { tiles: Tile[] }) {
  const { pageRows, pager } = usePagination(tiles, tile => tile.key, '환율, 금리, 미국 증시')
  return (
    <>
    <ol className="wr-grid wr-grid-quotes">
      <li className="wr-grid-head">
        <span />
        <span />
        <span>최근 종가</span>
        <span>주간 변화</span>
      </li>
      {pageRows.map((tile) => (
        <li key={tile.key}>
          {/* The full name of the index does not fit a phone's row beside two figures. */}
          <span>{tile.key === 'sox' ? '미 반도체 지수' : tile.name}<small>{short(tile.as_of)} 기준</small></span>
          <Spark tile={tile} />
          <b>{tile.key === 'night_futures' ? short(tile.as_of) + ' 밤' : closeText(tile)}</b>
          <b className={tone(tile.change)}>{changeText(tile)}</b>
        </li>
      ))}
    </ol>
    {pager}
    </>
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
        <div key={label} style={{ flexGrow: n }} {...chartValue(label + ' ' + n + '건')}>
          <i className={cls} />
          <small>
            {label} {n}
          </small>
        </div>
      ))}
    </div>
  )
}

function ArticleLink({ article, compact = false }: { article: Article; compact?: boolean }) {
  const label = compact ? [article.source || '근거 기사', article.date ? short(article.date) : null].filter(Boolean).join(' ') : article.title
  return /^https?:\/\//i.test(article.url)
    ? <a href={article.url} target="_blank" rel="noreferrer" aria-label={compact ? article.title : undefined}>{label}</a>
    : <span>{label}</span>
}

function WeeklyReason({ item, until, compact = false }: { item: Reason; until: string; compact?: boolean }) {
  if (!item.why) return null
  return (
    <div className="wr-reason">
      <p>{compact ? item.why.split('\n').find(line => line.trim()) : item.why}</p>
      {item.why_sources?.map(article => <div key={article.url}>{article.date && article.date.slice(0, 10) > until && <span className="wb-source-date">마감 후 보도 </span>}<ArticleLink article={article} compact={compact} /></div>)}
    </div>
  )
}

function ReviewBars({ title, rows, note }: { title: string; rows: { name: string; value: number; label: string; tone?: string }[]; note: string }) {
  const maximum = Math.max(...rows.map(row => Math.abs(row.value)), 1)
  return <figure className="wb-bars"><figcaption>{title}</figcaption>
    <ol>{rows.map(row => <li key={row.name} {...chartValue(row.name + ' ' + row.label)}>
      <div><span>{row.name}</span><b>{row.label}</b></div>
      <svg className="wb-track" viewBox="0 0 100 6" preserveAspectRatio="none" aria-hidden="true"><Bar x={0} y={0} width={Math.abs(row.value) / maximum * 100} height={6} className={row.tone ?? 'wb-teal'} /></svg>
    </li>)}</ol><p>{note}</p>
  </figure>
}

function participationLine(stock: ReviewStock) {
  const plan = stock.plan_days.map(short).join(', ')
  const buy = stock.buy_days.map(short).join(', ')
  if (buy) return (plan ? plan + '에 계획을 세웠고 ' : '') + buy + '에 자동매수 체결이 있었습니다.'
  if (plan) return plan + '에 자동매매 계획을 세웠지만 이번 주에는 매수가 체결되지 않았습니다.'
  return '이번 주 자동매매 계획과 매수 체결 기록은 없습니다.'
}

function closedContributions(rows: WeeklyFacts['trades']['rows']) {
  const amounts = new Map<string, { name: string; amount: number }>()
  for (const row of rows ?? []) {
    if (row.method !== 'auto' || row.pnl_krw == null) continue
    const key = row.symbol || row.name
    const total = amounts.get(key) ?? { name: row.name, amount: 0 }
    total.amount += row.pnl_krw
    amounts.set(key, total)
  }
  const sorted = [...amounts.values()].sort((a, b) => b.amount - a.amount)
  const gain = sorted.find(r => r.amount > 0)
  const loss = sorted.at(-1)
  const examples = [
    gain && '가장 큰 이익은 ' + gain.name + '(' + signedWon(gain.amount) + ')',
    loss && loss.amount < 0 && '가장 큰 손실은 ' + loss.name + '(' + signedWon(loss.amount) + ')',
  ].filter(Boolean)
  return examples.length ? ' 종목별로 청산 손익을 합하면 ' + examples.join(', ') + '에서 나왔습니다.' : ''
}

function rankedTrade(stock: ReviewStock, rank: number, trades: WeeklyFacts['trades']) {
  const buys = stock.buy_days.map(date => short(date) + '(' + weekday(date) + ')').join(', ')
  const first = '상승 ' + rank + '위 종목인 ' + stock.name + '의 자동매수 체결일은 ' + buys + '입니다.'
  if (!stock.exit_count) return first + ' 주간 주가는 ' + pct(stock.change_pct!, 2) + '였고 같은 주 자동 청산 기록은 없습니다.'
  const rates = (trades.rows ?? []).filter(row => row.method === 'auto' && row.symbol === stock.symbol && row.return_pct != null).map(row => row.return_pct!)
  let realized = stock.realized_pnl_krw == null ? '' : ' 실현손익은 ' + signedWon(stock.realized_pnl_krw)
  if (rates.length === stock.exit_count) {
    const low = Math.min(...rates), high = Math.max(...rates)
    realized = ' 거래별 수익률은 ' + pct(low, 2) + (low === high ? '' : ' ~ ' + pct(high, 2))
  }
  return first + ' 주가는 한 주 동안 ' + pct(stock.change_pct!, 2) + '였고, 같은 주 자동 청산 ' + stock.exit_count + '건' + (realized ? '의' + realized + '입니다.' : '이 기록됐습니다.')
}

function weeklyStockStories(f: WeeklyFacts) {
  const review = f.auto_review
  const stockMap = new Map<string, { stock: ReviewStock; themes: string[] }>()
  for (const themeRow of review?.themes ?? []) {
    for (const stock of themeRow.stocks) {
      const saved = stockMap.get(stock.symbol)
      if (saved) saved.themes.push(themeRow.name)
      else stockMap.set(stock.symbol, { stock, themes: [themeRow.name] })
    }
  }
  const stocks = [...stockMap.values()].sort((a, b) => (b.stock.change_pct ?? -Infinity) - (a.stock.change_pct ?? -Infinity) || a.stock.name.localeCompare(b.stock.name, 'ko'))
  const rising = stocks.filter(({stock}) => stock.change_pct !== null && stock.change_pct > 0)
  const market = review?.market_leaders
  const marketStocks = market?.stocks ?? []
  const topStock = marketStocks[0] ?? rising[0]?.stock
  const featuredTrade = marketStocks.find(stock => stock.buy_days.length > 0)
  const selected = new Map<string, { stock: ReviewStock; themes: string[] }>()
  const mostActive = marketStocks.filter(stock => stock.buy_days.length || stock.plan_days.length || stock.exit_count)
  for (const stock of [...marketStocks.slice(0, 1), ...mostActive]) selected.set(stock.symbol, { stock, themes: stock.themes })
  const participating = stocks.filter(({stock}) => stock.buy_days.length || stock.plan_days.length || stock.exit_count)
  for (const record of [...participating, ...rising.slice(0, 3)]) selected.set(record.stock.symbol, record)
  if (featuredTrade) selected.delete(featuredTrade.symbol)
  const quoted = [...(f.holdings ?? []), ...f.movers.filter(row => row.kind === 'stock')]
  const seen = new Set<string>()
  const source = [...(f.market.theme_ranks?.up ?? []), ...(f.market.theme_ranks?.down ?? [])].find(row => row.why && row.why_sources?.length)
  for (const article of source?.why_sources ?? []) seen.add(article.url)
  const stories = Array.from(selected.values()).slice(0, 5).map(entry => {
    const reason = quoted.find(row => row.name === entry.stock.name && row.why && row.why_sources?.length)
    const sources = reason?.why_sources?.filter(article => !seen.has(article.url)) ?? []
    for (const article of sources) seen.add(article.url)
    return { ...entry, why: sources.length ? { why: reason?.why, why_sources: sources } : null }
  })
  const unfilled = rising.filter(({stock}) => stock.plan_days.length && !stock.buy_days.length)
  const next = unfilled.length ? unfilled.slice(0, 2).map(({stock}) => stock.name).join(', ') + '의 자동매매 계획에는 이번 주 매수 체결이 없습니다. 다음 주에는 같은 종목에 새 계획이 생기는지, 이후 매수가 체결되는지 확인합니다.'
    : featuredTrade ? featuredTrade.name + '이 다음 주에도 상승 상위에 드는지, 자동매수가 이어지는지 확인합니다.'
    : rising[0] ? rising[0].stock.name + '이 다음 주에도 주도 테마의 대표 종목인지, 자동매매 계획에 들어오는지 확인합니다.' : ''
  return { stocks, rising, market, marketStocks, topStock, featuredTrade, stories, firstWithNews: source, usedUrls: seen, next }
}

function WeeklyLeaders({ f, analysis }: { f: WeeklyFacts; analysis: ReturnType<typeof weeklyStockStories> }) {
  const { stocks, rising, market, marketStocks, topStock, featuredTrade, stories, firstWithNews } = analysis
  const review = f.auto_review
  const counts = new Map<string, number>()
  for (const day of f.market.themes) if (day.name && day.date <= f.week.until) counts.set(day.name, (counts.get(day.name) ?? 0) + 1)
  const mornings = [...counts].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0], 'ko'))
  const leaders = mornings.filter(row => row[1] === mornings[0]?.[1]).map(row => row[0])
  const close = f.market.theme_ranks?.up ?? []
  const theme = close[0]
  const dates = short(f.week.start) + ' ~ ' + short(f.week.until)
  const sample = review?.sample
  const lead = mornings[0]?.[1] === 5 ? mornings[0][0] + ', 닷새 연속 오전 거래대금 1위'
    : leaders.length ? '장 초반 거래대금 1위에 가장 자주 오른 테마는 ' + leaders.join(', ') + '입니다.'
    : theme ? '장 마감 기준으로 가장 많이 오른 테마는 ' + theme.name + '입니다.' : '이번 주 주도 테마를 가릴 거래대금과 종가 기록이 부족합니다.'
  const closeRows = close.slice(0, 5).map((row, index) => ({ name: (index + 1) + '위 ' + row.name, value: row.change_pct, label: pct(row.change_pct) }))
  const morningRows = mornings.slice(0, 5).map(([name, count]) => ({ name, value: count, label: count + '일' }))
  const stockRows = (market ? marketStocks : rising.map(entry => entry.stock)).slice(0, 5).map(stock => ({
    name: stock.name + (stock.buy_days.length ? ' (자동매수)' : ''), value: stock.change_pct!, label: pct(stock.change_pct!, 2), tone: stock.buy_days.length ? 'wb-teal' : 'wb-slate',
  }))
  const marketBuys = marketStocks.filter(stock => stock.buy_days.length > 0)
  const marketBuyCount = marketBuys.length
  let marketLine = ''
  if (marketStocks.length) {
    const group = '수집 종목 상승 상위 ' + marketStocks.length + '개'
    marketLine = marketBuyCount ? group + ' 중 ' + marketBuys.map(stock => stock.name).join(', ') + '에서 자동매수가 체결됐습니다.' : group + '에는 자동매수 기록이 없습니다.'
  }
  let themeLine = ''
  if (sample?.rising_count) {
    const group = '주도 테마의 대표 종목 중 오른 ' + sample.rising_count + '개'
    themeLine = sample.bought_rising_count ? group + ' 가운데 ' + sample.bought_rising_count + '개를 자동매수했습니다.' : group + '에는 자동매수 기록이 없습니다.'
  } else if (review) {
    themeLine = sample?.measured_count ? '확인된 종가 기준으로 오른 대표 종목은 없습니다.' : '주간 등락을 확인할 대표 종목의 종가가 부족합니다.'
  } else {
    themeLine = '이전 리포트에는 대표 종목별 자동매수 대조 기록이 없습니다.'
  }
  const closed = closedContributions(f.trades.rows)
  const unrankedBuys = review?.auto.bought_stocks?.filter(buy => !marketStocks.some(stock => stock.symbol === buy.symbol)) ?? []
  const noChange = stocks.filter(row => row.stock.change_pct === null).length
  return <>
    <header className="wb-intro" id="weekly-leaders">
      <p className="wb-dateline">{f.week.complete ? '주간 결산' : '주중 집계'} <span>{dates}</span></p>
      <h2>{lead}</h2>
      <p className="wb-lede">{topStock ? (marketStocks.length ? '양쪽 종가가 있는 ' + market!.measured_count + '개 종목 중 ' : '테마 대표 종목 중 ') + topStock.name + '의 주가 상승률이 ' + pct(topStock.change_pct!, 2) + '로 가장 높았습니다. ' : ''}
        {[marketLine, themeLine].filter(Boolean).join(' ')}
      </p>
    </header>
    <section className="wb-chapter" aria-labelledby="wb-leaders">
      <h2 id="wb-leaders">시장을 이끈 테마와 종목</h2>
      {(closeRows.length > 0 || morningRows.length > 0 || stockRows.length > 0) && <div className="wb-chart-pair">
        {closeRows.length > 0 ? <ReviewBars title="종가 기준 상승 테마" rows={closeRows} note="그 주 매일 장 마감 때 기록한 테마 등락률의 합입니다." />
          : morningRows.length > 0 && <ReviewBars title="오전 거래대금 1위 일수" rows={morningRows} note="오전 9시 30분에 거래대금 1위를 차지한 거래일 수입니다." />}
        {stockRows.length > 0 ? <ReviewBars title={market ? '수집 종목 주간 상승 상위' : '대표 종목 주가 상승률'} rows={stockRows} note={market && market.start_date && market.end_date ? short(market.start_date) + '과 ' + short(market.end_date) + ' 종가를 모두 확인한 ' + market.measured_count + '종목 기준입니다.' : '양쪽 종가를 확인한 대표 종목 기준입니다.'} />
          : closeRows.length > 0 && morningRows.length > 0 && <ReviewBars title="오전 거래대금 1위 일수" rows={morningRows} note="오전 9시 30분 기준으로 각 거래일에 1위였던 테마를 집계했습니다." />}
      </div>}
      {market && marketStocks.length === 0 && <p className="wb-note">{market.measured_count > 0 ? '두 종가가 있는 수집 종목 중 주간 상승한 종목이 없습니다.' : '수집 종목의 양끝 종가를 대조할 수 없어 주간 상승 순위를 집계하지 못했습니다.'}</p>}

      {firstWithNews && <blockquote className="wb-source"><b>{firstWithNews.name}</b><WeeklyReason item={firstWithNews} until={f.week.until} compact /></blockquote>}
    </section>
    <section className="wb-chapter" aria-labelledby="wb-auto">
      <h2 id="wb-auto">자동매매는 어디에 참여했나</h2>
      {review && sample ? <>
        {featuredTrade && <p className="wb-prose wb-featured">{rankedTrade(featuredTrade, marketStocks.indexOf(featuredTrade) + 1, f.trades)}</p>}
        <p className="wb-prose">{sample.rising_count > 0 ? '오른 테마 대표 종목 중 계획만 있었던 종목은 ' + sample.planned_only_rising_count + '개, 계획과 매수 체결 기록이 모두 없는 종목은 ' + (sample.rising_count - sample.bought_rising_count - sample.planned_only_rising_count) + '개입니다.' : '상승한 테마 대표 종목에 대한 참여율은 계산할 수 없습니다.'}</p>
        <p className="wb-prose wb-activity">이번 주 계좌 전체에서 자동매수한 종목은 {review.auto.buy_symbols}개입니다.
          {!!marketStocks.length && unrankedBuys.length > 0 && ' 상승 상위 밖에서 매수한 종목은 ' + unrankedBuys.slice(0, 3).map(buy => buy.name).join(', ') + (unrankedBuys.length > 3 ? ' 등 ' + unrankedBuys.length + '개' : '') + '입니다.'}
          {review.auto.exit_count ? ' 자동 청산은 ' + review.auto.exit_count + '건' + (review.auto.realized_pnl_krw != null ? '으로 실현손익은 ' + signedWon(review.auto.realized_pnl_krw) : '') + '입니다.' : ' 이번 주 자동으로 청산한 거래는 없습니다.'}{closed}
        </p>
        {review.auto.exit_count > 0 && <p className="wb-note">상승 순위는 주간 종가를, 실현손익은 각 거래의 매입일부터 청산일까지를 기준으로 계산합니다.</p>}
        {stories.length > 0 && <ol className="wb-cases">{stories.map(({stock, themes, why}) => <li key={stock.symbol}>
          <h3>{stock.name} <span>{themes.join(', ')}</span></h3>
          <p>{stock.change_pct !== null && stock.start_date && stock.end_date ? short(stock.start_date) + '에서 ' + short(stock.end_date) + '까지의 종가 등락은 ' + pct(stock.change_pct, 2) + '입니다. ' : '양쪽 종가를 모두 확인하지 못했습니다. '}
            {participationLine(stock)}</p>
          {why && <WeeklyReason item={why} until={f.week.until} compact />}
          {stock.exit_count > 0 && <p>이 종목의 주중 자동 청산은 {stock.exit_count}건{stock.realized_pnl_krw === null ? '입니다.' : '이며, 실현손익은 ' + signedWon(stock.realized_pnl_krw) + '입니다.'}</p>}
        </li>)}</ol>}
        <p className="wb-note">주도 테마의 표본은 주중 오전 거래대금 1위 테마와 마감 등락 상위 테마의 대표 종목입니다. 여러 테마에 속한 종목은 한 번만 셌습니다. 대표 종목 {sample.named_count}개 중 종목코드를 확인한 종목은 {sample.matched_count}개입니다.{noChange > 0 && ' 양쪽 종가가 없는 ' + noChange + '개는 상승 종목 집계에서 제외했습니다.'}</p>
      </> : <p className="wb-prose">이 리포트에서 확인할 수 있는 전체 자동매매 계획은 {f.plans.total}건이고 그중 {f.plans.bought}건이 매수로 이어졌습니다. 개별 대표 종목의 참여 여부는 남아 있지 않습니다.</p>}
    </section>
  </>
}

function Weekly({ report, params }: { report: ReportDetail; params: URLSearchParams }) {
  const f = report.facts!
  const analysis = weeklyStockStories(f)
  const { goal, weeks, trades, plans } = f
  const holdingsPage = usePagination(f.holdings ?? [], h => h.symbol, '주간 보유 종목')
  const tradesPage = usePagination(trades.rows ?? [], (r, i) => r.date + r.name + i, '청산한 매매')
  const onlyAuto = !!f.auto_review?.auto.exit_count && f.auto_review.auto.exit_count === trades.count
  const exits = Object.entries(plans.exits)
  const measured = weeks.rows.filter((w) => w.return_pct !== null)
  const compound = (measured.reduce((level, w) => level * (1 + w.return_pct! / 100), 1) - 1) * 100
  const bestWeek = measured.reduce((a, w) => (w.return_pct! > a.return_pct! ? w : a), measured[0])
  const worstWeek = measured.reduce((a, w) => (w.return_pct! < a.return_pct! ? w : a), measured[0])
  const led = f.market.themes.map((d) => d.name).filter((name): name is string => !!name)
  const sameTheme = led.length > 1 && led.every((name) => name === led[0]) ? led[0] : null
  const newsSchedule = f.next.news_schedule
  const articles = (report.sources ?? []) as (Article & { about: string; used: boolean })[]
  const ranks = f.market.theme_ranks
  // The pieces of the report. Each is the same on every device: what differs is where the frame puts them.
  const known = goal.return_pct !== null
  const goalRows = known && (
            <Rows
              rows={[
                ['이번 주 손익', goal.profit_krw === null ? none : signedWon(goal.profit_krw), tone(goal.profit_krw)],
                ['주초 자산', goal.base_equity_krw === null ? none : won(Math.round(goal.base_equity_krw))],
                ['넣고 뺀 돈', goal.net_transfer_krw === null ? none : signedWon(goal.net_transfer_krw).replace(/^\+0/, '0')],
              ]}
            />
  )
  const measuredDays = goal.days.filter(day => day.profit_krw !== null)
  const dayBars = !!measuredDays.length && (
              <>
                <h3 className="wr-sub">기록일 사이의 손익</h3>
                <SignedBars rows={measuredDays.map((d) => ({ name: weekday(d.date) + ' ' + short(d.date), value: d.profit_krw!, text: signedWon(d.profit_krw!) }))} />
              </>
  )
  const goalHint = goal.goal_pct === null && (
          <p className="muted">
            주간 목표를 정하면 달성했는지를 함께 봅니다. <a href={onward('weekly', 'goal', new URLSearchParams())}>주간 목표 정하기</a>
          </p>
  )
  const weeksPart = (
    <>
        {!!measured.length && (
          <Rows
            rows={[
              ...(measured.length === weeks.rows.length ? [[measured.length + '주 누적', pct(compound, 2), tone(compound)] as [string, string, string | undefined]] : []),
              ['주 평균', pct(measured.reduce((sum, w) => sum + w.return_pct!, 0) / measured.length, 2)],
              ['가장 좋은 주', bestWeek.label + ' ' + pct(bestWeek.return_pct!, 2), tone(bestWeek.return_pct)],
              ['가장 나쁜 주', worstWeek.label + ' ' + pct(worstWeek.return_pct!, 2), tone(worstWeek.return_pct)],
              ...(weeks.reached === null ? [] : [['목표를 이룬 주', weeks.reached + '주'] as [string, string]]),
            ]}
          />
        )}
    </>
  )
  const leadingThemes = (
    <>
        <h3 className="wr-sub">주도 테마</h3>
        {sameTheme ? (
          <p className="wr-line">
            주도 테마를 기록한 {led.length}일 모두 <strong>{sameTheme}</strong>
          </p>
        ) : (
          <ol className="wr-grid wr-grid-2">
            {f.market.themes.filter(d => d.date <= f.week.until).map((d) => (
              <li key={d.date}>
                <span>{short(d.date)} {weekday(d.date)}</span>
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
                  <span>{short(d.date)} {weekday(d.date)}</span>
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
  const legacyMovers =
        f.movers.length ? (
          <ul className="wr-movers">
            {f.movers.map((m) => (
              <li key={m.kind + m.name}>
                <p>
                  <strong>{m.name + (m.kind === 'theme' ? ' 테마' : '')}</strong> <b className={tone(m.change_pct)}>{pct(m.change_pct)}</b>
                  {m.mine && <em>{m.mine === 'holding' ? '내 보유' : '내 매매'}</em>}
                </p>
                <WeeklyReason item={m} until={f.week.until} />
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
              {holdingsPage.pageRows.map((h) => (
                <li key={h.symbol}>
                  <span className="wr-named">
                    <span>{h.name}</span>
                    {h.new && <em title="이번 주에 새로 산 종목">신규</em>}
                  </span>
                  <b className={tone(h.change_pct)}>{h.change_pct === null ? '없음' : pct(h.change_pct)}</b>
                  <b className={tone(h.pnl_krw)}>{h.pnl_krw === null ? '없음' : signedWon(h.pnl_krw)}</b>
                  {h.why_sources?.some(article => !analysis.usedUrls.has(article.url)) && <WeeklyReason item={{...h, why_sources: h.why_sources.filter(article => !analysis.usedUrls.has(article.url))}} until={f.week.until} compact />}
                </li>
              ))}
            </ol>
            {holdingsPage.pager}
          </>
  )
  const reasonNote = f.why?.explained
    ? <p className="wr-note">{f.why.note}</p>
    : null
  const tradeStats = !!trades.count && (
          <>
            <p className="wr-dots" role="img" aria-label={trades.wins + '건 이익, ' + trades.losses + '건 손실 또는 보합'}>
              {trades.results.slice(0, 40).map((win, i) => (
                <i key={i} className={win ? 'wr-up' : 'wr-down'} {...chartValue((i + 1) + '번째 거래 ' + (win ? '이익' : '손실 또는 보합'))} />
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
                  {tradesPage.pageRows.map((r, i) => (
                    <li key={i}>
                      <span>{weekday(r.date)}</span>
                      <span>{r.name}</span>
                      <b className={tone(r.return_pct)}>{r.return_pct === null ? '없음' : pct(r.return_pct)}</b>
                      <b className={tone(r.pnl_krw)}>{r.pnl_krw === null ? '없음' : signedWon(r.pnl_krw)}</b>
                    </li>
                  ))}
                </ol>
                {tradesPage.pager}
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
  const nightDate = f.market.tiles?.find(tile => tile.key === 'night_futures')?.as_of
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
            <div><h3 className="wr-sub">다음 주로 넘기는 잔고와 계획</h3>
            <Rows
              rows={[
                ...(f.holdings ? [['보유 종목', f.holdings.length + '종목'] as [string, string]] : []),
                ...(f.next.carry?.cash_pct != null ? [['현금의 비중', f.next.carry.cash_pct + '%'] as [string, string]] : []),
                ...(f.next.carry?.equity_krw != null ? [[(short(f.next.carry.date) + ' 평가자산'), won(Math.round(f.next.carry.equity_krw))] as [string, string]] : []),
                ...(plans.open ? [['끝나지 않은 매매 계획', plans.open + '건'] as [string, string]] : []),
              ]}
            />
            </div>
          </>
        )}
        {!!f.journal.length && (
          <>
            <h3 className="wr-sub">일지에 적은 다짐</h3>
            <ul className="wr-points">
              {f.journal.map((j) => (
                <li key={j.date}><time dateTime={j.date}>{short(j.date)}</time> {j.next_action}</li>
              ))}
            </ul>
          </>
        )}
        {f.next.night_futures_pct !== null && (
          <p className="wr-night">
            {nightDate ? short(nightDate) + ' 밤 ' : ''}야간선물 <b className={tone(f.next.night_futures_pct)}>{pct(f.next.night_futures_pct, 2)}</b>
            <small>코스피200 선물의 야간 종가를 그날 주간 종가와 견준 값입니다.</small>
          </p>
        )}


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
          주가와 계좌 성과는 저장된 기록으로 계산했습니다.
 작성 {stamp(report.finished_at)}.
        </p>
      </footer>
  )

  const lastDay = goal.as_of ?? goal.days.at(-1)?.date
  const comparable = known && !!goal.base_date && !!goal.as_of && goal.kospi_pct != null && goal.excess_pct != null
  const relative = comparable ? goal.excess_pct! : null
  const comparison = relative === null ? null : relative === 0 ? '코스피와 같은 수익률' : '코스피보다 ' + Math.abs(relative) + '%p ' + (relative > 0 ? '높은 수익률' : '낮은 수익률')
  const goalResult = goal.gap_pct === null || goal.goal_pct === null ? '' : goal.gap_pct === 0 ? '목표와 같았습니다' : '목표보다 ' + Math.abs(goal.gap_pct) + '%p ' + (goal.gap_pct > 0 ? '높았습니다' : '낮았습니다')
  const headline = !known ? '계좌 기록이 부족해 이번 주 수익률을 계산할 수 없습니다.'
    : '계좌 수익률은 ' + pct(goal.return_pct!, 2) + '로' + (goalResult ? ' ' + goalResult : ' 집계됐습니다') + '.'
      + (comparison ? ' ' + comparison + '을 기록했습니다.' : '')
  const targetDate = short(lastDay || f.week.until)
  const marketRows = (f.market.indices ?? []).map(i => [i.name + ' (' + short(i.as_of) + ')', pct(i.change, 2), tone(i.change)] as [string, string, string | undefined])
  const marketsMissing = !f.market.indices?.length
  const selectedTab = params.get('tab')
  useEffect(() => {
    if (selectedTab) document.getElementById('weekly-' + selectedTab)?.scrollIntoView({ block: 'start' })
  }, [selectedTab, report.report_id])
  return (
    <article className="card report-brief weekly-report weekly-brief" aria-label="주간 운용 본문">
      {report.body?.summary && <p className="wb-prose">{report.body.summary}</p>}
      <WeeklyLeaders f={f} analysis={analysis} />
      <section className="wb-chapter" id="weekly-result" aria-labelledby="wb-result">
        <h2 id="wb-result">계좌에 남은 성과</h2>
        {report.body?.chapters?.performance && <p>{report.body.chapters.performance}</p>}
        <p className="wb-prose wb-verdict">{headline}</p>
        <p>{known ? '입출금을 제외한 계좌 성과입니다.' : '수익률은 이번 주와 그 전의 계좌 평가 기록이 모두 있어야 계산할 수 있습니다.'}
          {known && goal.goal_pct === null && ' 설정한 주간 목표는 없습니다.'}
          {known && !comparable && ' 같은 기간의 계좌와 코스피 기록을 확인할 수 없어 상대성과는 집계하지 않았습니다.'}
          {lastDay && lastDay !== f.week.until && ' 마지막 계좌 기록일은 ' + short(lastDay) + '입니다.'}
        </p>

        <div className="wb-spread">
          <div>
            <p className="wb-prose">{measured.length
              ? '최근 ' + weeks.rows.length + '주 중 수익률을 계산한 주는 ' + measured.length + '주이고, 그중 ' + weeks.positive + '주는 이익을 냈습니다.'
              : '최근 주간 수익률을 계산할 계좌 기록이 없습니다.'}</p>
            {known && goal.profit_krw !== null && <p className="wb-prose">이번 주 손익은 {signedWon(goal.profit_krw)}입니다.{goal.net_transfer_krw ? ' 순' + (goal.net_transfer_krw > 0 ? '입금' : '출금') + ' ' + won(Math.abs(goal.net_transfer_krw)) + '을 제외한 금액입니다.' : ''}</p>}
            {goalHint}
          </div>
          {!!measured.length && <figure><figcaption>주간 수익률{goal.goal_pct !== null && '과 현재 목표'}</figcaption><WeeksChart rows={weeks.rows} goal={goal.goal_pct} /></figure>}
        </div>
        {known && <details className="wb-evidence"><summary>손익 계산과 주별 기록</summary><p className="wb-note">주간 손익은 평가자산 변화에서 순입출금을 뺀 금액입니다. 수익률은 이 손익을 주초 자산에 순입금액을 더한 값으로 나누며, 순출금이면 주초 자산으로 나눕니다.</p>{goalRows}{dayBars}{weeksPart}</details>}
        <div id="weekly-market"><h3 className="wr-sub">같은 기간의 시장</h3>
        <div className="wb-spread">
          <div>
            <p className="wb-prose">{f.market.investors ? '이번 주 외국인의 순매수는 ' + hundredMillion(f.market.investors.foreign_100m) + '원, 기관의 순매수는 ' + hundredMillion(f.market.investors.institution_100m) + '원입니다.' : marketsMissing ? '국내 지수와 투자자 수급을 확인할 기록이 없습니다.' : '주간 지수 등락은 주초 직전 종가와 비교했습니다.'}</p>
          </div>
          {comparable && <figure><figcaption>{short(goal.base_date!)} 종가부터 {targetDate}까지</figcaption><SignedBars rows={[
            { name: '내 계좌', value: goal.return_pct!, text: pct(goal.return_pct!, 2), strong: true },
            { name: '코스피', value: goal.kospi_pct!, text: pct(goal.kospi_pct!, 2), strong: false },
          ]} /></figure>}
        </div>
        <details className="wb-evidence"><summary>날짜별 거래대금 1위, 수급과 시장 지표</summary>{!!marketRows.length && <Rows rows={marketRows} />}<div className="wb-market-grid"><div>{leadingThemes}{investors}</div><div>{quotes}</div></div>{marketUnread}</details></div>
      </section>
      <section className="wb-chapter" id="weekly-stocks" aria-labelledby="wb-stocks">
        <h2 id="wb-stocks">보유 종목과 하락 테마</h2>
        {report.body?.chapters?.market && <p>{report.body.chapters.market}</p>}
        {ranks?.down[0] && <p className="wb-prose">하락 폭이 가장 컸던 테마는 {ranks.down[0].name}입니다. 장 마감 등락률의 주간 합은 {pct(ranks.down[0].change_pct)}였습니다.</p>}
        {!!ranks?.down[0]?.why && ranks.down[0] !== analysis.firstWithNews && <WeeklyReason item={ranks.down[0]} until={f.week.until} compact />}
        {!ranks?.up.length && !ranks?.down.length && !!f.movers.length && legacyMovers}
        {!holdings && <p className="wb-note">이 기간에 보유한 종목의 평가 기록이 없습니다.</p>}
          {holdings && <><h3 className="wr-sub">보유 종목</h3><p className="wb-note">등락은 주초 직전 종가를 기준으로 계산하며, 신규 종목은 매입가를 기준으로 합니다. 평가손익은 취득 이후의 금액입니다.</p>{holdings}</>}
          {reasonNote}
        <div id="weekly-trades"><h3 className="wr-sub">전체 계좌의 청산 매매</h3>
        {!!f.strategies?.length && (
          <div className="pr-block">
            <h3 className="pr-sub">전략별 이번 주 성과</h3>
            <DataTable
              grid
              label="전략별 이번 주 성과"
              columns={[
                { label: '전략' },
                { label: '계획 / 매수', numeric: true, detail: true },
                { label: '청산 승패', numeric: true },
                { label: '이번 주 손익', numeric: true },
                { label: '실전 수익률', numeric: true },
                { label: '백테스트 수익률', numeric: true, detail: true },
              ]}
              rows={f.strategies.map((s) => ({
                key: s.version_id,
                cells: [
                  s.strategy_name + ' v' + s.version_no,
                  s.plans + '건 / ' + s.bought + '건',
                  s.closed ? s.wins + '승 ' + s.losses + '패' : '청산 없음',
                  s.pnl_krw === null ? none : <span className={tone(s.pnl_krw)}>{signedWon(s.pnl_krw)}</span>,
                  s.return_pct === null ? none : <span className={tone(s.return_pct)}>{pct(s.return_pct, 2)}</span>,
                  s.backtest_return_pct === null ? none : pct(s.backtest_return_pct, 1),
                ],
              }))}
            />
          </div>
        )}

        {report.body?.chapters?.trades && <p>{report.body.chapters.trades}</p>}
        {!onlyAuto && <p className="wb-prose">{trades.count ? '이번 주에 청산한 매매는 ' + trades.count + '건입니다.' + (trades.pnl_krw != null ? ' 실현손익은 ' + signedWon(trades.pnl_krw) + '입니다.' : '') : '이번 주에 청산한 매매가 없습니다.'}</p>}
        {!onlyAuto && !!trades.count && <p className="wb-note">청산 손익은 매도가 끝난 거래만 합산합니다. 보유 중인 종목의 평가손익은 위의 보유 종목에서 볼 수 있습니다.</p>}
        {(trades.count > 0 || plans.total > 0 || plans.account_stops > 0 || plans.watcher_stalls > 0) && <>{tradeNotes}<details className="wb-evidence"><summary>매매 성적과 개별 청산 내역</summary><div className="wb-market-grid"><div>{tradeStats}</div><div>{tradeList}</div></div></details></>}</div>
      </section>
      <section className="wb-chapter" id="weekly-next" aria-labelledby="wb-next">
        <h2 id="wb-next">다음 주 확인할 일</h2>
        {report.body?.chapters?.next && <p>{report.body.chapters.next}</p>}
        {analysis.next && <p className="wb-prose">{analysis.next}</p>}
        {f.journal_notes?.map(note => <div key={note.date}><b>{short(note.date)}</b><p>{note.memo}</p>{note.reviews?.map((line, i) => <p key={i}>{line}</p>)}</div>)}
        {nextPart}
      </section>
      {foot}
    </article>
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
  const caption = facts ? [short(facts.week.start) + ' ~ ' + short(facts.week.until), facts.week.complete ? '주간 결산' : '주중 집계'].join(', ') : ''
  return (
    <Frame screen="weekly" title={report?.kind === 'weekly' ? report.title : '주간 운용 리포트'} params={params} caption={caption}>
      <ReportState report={report} failed={failed} none={none} name="주간 리포트" />
      {report?.status === 'done' && facts && (
        <ReportView
          key={report.report_id}
          defaultDetailed={!params.get('tab')}
          article={<Weekly report={report} params={params} />}
          indicators={<WeeklyIndicators report={report} />}
        />
      )}
    </Frame>
  )
}
