import { chartValue } from '../ChartTooltip'
import { LinePath } from '@visx/shape'
import { useEffect, useRef, useState } from 'react'
import { won } from '../orders'
import { Badge, DataTable, none } from '../strategy/Table'
import { Frame } from '../workspace/Frame'
import { onward } from '../workspace/nav'
import { api, explain, stamp } from './api'
import { readOnly } from './session'
import { SearchField } from '../SearchField'
import { Icon } from './icons'
import { orderingName, targetOf } from './Trading'
import type { Ordering } from './Trading'
import { archiveNames, groupsOf, learnFields, paramText, percent, purposeNames, styleOf, tone, universeName, verdictBadge } from './Backtests'
import type { ArchiveCategory, Art, Catalog, Run, Strategy, Version } from './Backtests'

interface Assignment {
  assignment_id: string
  version_id: string
  account_alias: string
  universe?: string
  candidates_today?: number | null
  candidates_ready?: boolean | null
  watch_group_name: string | null
  symbol_count: number
  budget_krw: string
  // A budget may be a share of the account's valuation. The server works out the amount in force now.
  budget_pct?: string | null
  budget_applied_krw?: string | null
  enabled: boolean
  // Whether the assignment can make new plans now, and why not. Missing from a server that does not send it yet.
  ordering?: Ordering
}
// The budget in force, as the screen of assignments shows it. With a share and no amount from the server the amount is not known here:
// the fixed amount would understate it.
const budgetText = (a: Assignment) =>
  a.budget_applied_krw != null ? won(Number(a.budget_applied_krw)) + (a.budget_pct ? ' (평가액의 ' + Number(a.budget_pct) + '%)' : '') : a.budget_pct ? '미확인 (평가액의 ' + Number(a.budget_pct) + '%)' : won(Number(a.budget_krw))
interface Loaded {
  strategies: Strategy[]
  runs: Run[]
  assignments: Assignment[]
}

function useStrategies() {
  const [data, setData] = useState<Loaded | null>(null)
  const [error, setError] = useState('')
  const load = () =>
    Promise.all([api<Catalog>('GET', '/strategies'), api<{ backtests: Run[] }>('GET', '/backtests'), api<{ assignments: Assignment[] }>('GET', '/assignments')]).then(
      ([catalog, runs, assigned]) => (learnFields(catalog.strategies), setData({ strategies: catalog.strategies, runs: runs.backtests, assignments: assigned.assignments }), setError('')),
      (reason) => setError(explain(reason)),
    )
  useEffect(() => {
    load()
  }, [])
  return { data, error, load }
}
const day = (iso: string) => stamp(iso).slice(0, 10)
const Failed = ({ error, load }: { error: string; load: () => void }) => (
  <section className="card">
    <div className="empty-state">
      <p role="alert">{error}</p>
      <button type="button" onClick={load}>
        다시 시도
      </button>
    </div>
  </section>
)

interface Performance {
  backtest: { run_id: string; version_no: number; purpose: 'research' | 'formal'; verdict: 'passed' | 'failed' | null; trades: number; return_pct: number | null; profit_factor: number | null; max_drawdown_pct: number | null; start_date?: string; end_date?: string } | null
  real: { trades: number; net_pnl_krw: number | string; return_pct: number | null }
}
// What the server adds to each version: its newest finished formal run of the investor's, and the closed plans it made.
// null when there is none; missing from a server that does not send them yet.
interface VersionFormal {
  run_id: string
  created_at: string
  start_date: string
  end_date: string
  trades: number | null
  return_pct: number | null
  profit_factor: number | null
  max_drawdown_pct: number | null
  verdict: 'passed' | 'failed' | null
}
interface VersionFacts {
  latest_formal?: VersionFormal | null
  real?: { trades: number; bought_krw: number; net_pnl_krw: number; return_pct: number | null } | null
}
const factsOf = (v: Version) => v as Version & VersionFacts
// The versions sent with their formal run: then a card or a detail needs no run list of its own for its figure.
const formalKnown = (v: Version) => factsOf(v).latest_formal !== undefined
interface MyfinRule {
  rule_key: string
  name: string
  timeframe: 'DAILY' | 'INTRADAY' | null
  validation_status: 'PASSED' | 'FAILED' | 'PENDING'
  description: string
  definition: { exit?: { hold_max_days?: number } | null; slots?: { role: string; rule_type?: string }[] }
  sample_size: number
  profit_factor: string | null
  mdd_pct: string | null
  avg_return_pct: string | null
  real_trades: number
  real_avg_return_pct: string | null
  // The net profit of the real trades and what they bought, so a return on what was bought can be said. Null when the purchase is not known.
  real_net_pnl_krw?: number | string | null
  real_bought_krw?: number | string | null
  // What the server says about the rule, and the strategy that runs it here under another name: shown once, as the strategy.
  screen?: { entry?: string; art?: Art } | null
  moved_to?: string | null
}
// What each rule buys on and its picture come from the server. A rule without a description still gets a picture: a plain breakout without a named line.
const plainArt: Art = { price: '0,80 30,74 60,78 90,70 120,46 160,34 200,22 240,30 272,28', line: 62, buy: [124, 46], sell: [240, 30] }
function RuleArt({ name, entry, art: a }: { name: string; entry: string; art: Art }) {
  const mark = (side: '매수' | '매도', [x, y]: [number, number]) => (
    <g key={side} {...chartValue(side === '매수' ? '매수 조건: ' + entry : name + ' 매도 예시')}>
      <circle cx={x} cy={y} r="5" className={side === '매수' ? 'art-mark buy' : 'art-mark sell'} />
      <text x={x} y={side === '매수' ? y + 22 : y - 12} textAnchor="middle" className={'art-side ' + (side === '매수' ? 'buy' : 'sell')}>
        {side === '매수' ? '▲ 매수' : '▼ 매도'}
      </text>
    </g>
  )
  return (
    // The picture is the same for every version of a rule. It says so, so that its line is not read as the values of the chosen version.
    <svg
      {...chartValue(name + ' 매매 설명용 예시\n' + entry + '\n실제 값은 버전마다 다릅니다.')}
      className="strategy-art"
      viewBox="0 0 272 112"
      role="img"
      aria-label={name + ' 설명용 예시: ' + entry + ' 사고, 청산 조건에 닿으면 판다. 실제 값은 버전마다 다르다.'}
    >
      <text x="4" y="106" className="art-label">
        설명용 예시
      </text>
      {a.line !== undefined && <line x1="0" x2="272" y1={a.line} y2={a.line} className="art-line" />}
      {a.line !== undefined && a.lineLabel && (
        <text x="4" y={a.line - 6} className="art-label">
          {a.lineLabel}
        </text>
      )}
      <LinePath data={a.price.trim().split(/\s+/).map(pair => pair.split(',').map(Number))} x={p => p[0]} y={p => p[1]} className="art-price" />
      {mark('매수', a.buy)}
      {mark('매도', a.sell)}
    </svg>
  )
}

// One candidate rule, wherever it came from: a strategy of the server's code, or a rule that was validated before it was moved here.
interface Candidate {
  id: string
  name: string
  status: Version['status']
  style: '단타' | '스윙'
  hold: string
  entry: string
  exit: string
  art: Art
  // `empty` is said in place of a missing figure: why there is none, or that it is not known.
  backtest: { label: string; value: number | null; empty: string; href?: string }
  real: { label: string; value: number | null; empty: string }
  basis: string
  detail: string
  // The numbers of an earlier validation, for a rule that this server does not run yet.
  facts?: [string, string][]
  // True when some version of the strategy passed, whatever the version the card stands for.
  anyPassed?: boolean
  // Set when the strategy is in the archive. An archived strategy leaves the other views of the list.
  archive?: Strategy['archive']
}
// The stored names put a dot (U+00B7) between words. The screen writes a comma.
const dot = String.fromCharCode(0xb7)
const exitNames: Record<string, string> = { STOP_LOSS: '손절', TRAILING_STOP: '추적 청산', TAKE_PROFIT: '익절', TIME_SELL: '시간 청산', PRICE_SELL: '목표가 매도' }
const rank = { passed: 0, untested: 1, failed: 2 } as const
// The verdict of a version, in the three words of the glossary. The badge, the filter and the version list all use them.
const verdictNames: Record<Version['status'], string> = { passed: '통과', failed: '미달', untested: '미검증' }
const shows = ['all', 'passed', 'open', 'archive'] as const

// The versions of a strategy that accounts are given, the newest first. Those whose assignment is switched on come first.
const assignedVersions = (s: Strategy, assignments: Assignment[]) => {
  const on = (v: Version) => Number(assignments.some((a) => a.enabled && a.version_id === v.version_id))
  return [...s.versions]
    .reverse()
    .filter((v) => assignments.some((a) => a.version_id === v.version_id))
    .sort((a, b) => on(b) - on(a))
}
// The version a strategy stands for, in the list and when its detail opens: the one given to an account, else the newest that passed, else the newest.
const standingVersion = (s: Strategy, assignments: Assignment[]) => assignedVersions(s, assignments)[0] ?? s.versions.filter((v) => v.status === 'passed').at(-1) ?? s.versions.at(-1)!
// The runs of one version, read for that version alone: the list of every run holds only the newest hundred of all strategies.
// 'failed' when the read failed, undefined while it is under way.
type VersionRuns = Record<string, Run[] | 'failed'>
const RUN_PAGE = 100
function useVersionRuns(ids: string[]) {
  const [found, setFound] = useState<VersionRuns>({})
  const asked = useRef(new Set<string>())
  const key = [...new Set(ids)].sort().join(',')
  const read = (id: string) => {
    asked.current.add(id)
    setFound((now) => {
      const next = { ...now }
      delete next[id]
      return next
    })
    api<{ backtests: Run[] }>('GET', '/backtests?version_id=' + encodeURIComponent(id)).then(
      (got) => setFound((now) => ({ ...now, [id]: got.backtests.filter((r) => r.version_id === id) })),
      // A failed read is forgotten, so that asking again reads it again.
      () => (asked.current.delete(id), setFound((now) => ({ ...now, [id]: 'failed' }))),
    )
  }
  useEffect(() => {
    for (const id of key ? key.split(',') : []) if (!asked.current.has(id)) read(id)
  }, [key])
  return { found, retry: read }
}
// A missing number stays missing. Writing it as 0 would say the run measured nothing lost.
const noRecord = '기록 없음'
const ratioText = (value: number | string | null | undefined) => (value == null || value === '' ? noRecord : Number(value).toFixed(2))
// The backtest behind a version's figure, or why there is none.
// The newest finished formal run comes first, then the strategy's own summary when it is a formal run of the same version
// (it may be older than the hundred runs read), then the newest finished research run.
type Backtest = { run_id: string; purpose: 'research' | 'formal'; trades: number | null; return_pct: number | null; profit_factor: number | null; max_drawdown_pct: number | null }
type BacktestState = { found: Backtest } | { found: null; why: 'loading' | 'unread' | 'running' | 'failed' | 'none' | 'beyond' }
function backtestOf(s: Strategy & Performance, version: Version, runs: Run[] | 'failed' | undefined): BacktestState {
  const summary = s.backtest && s.backtest.version_no === version.version_no ? s.backtest : null
  const list = Array.isArray(runs) ? runs : []
  const done = list.filter((r) => r.status === 'succeeded')
  const asRun = (r: Run): Backtest => ({ run_id: r.run_id, purpose: r.purpose, trades: r.metrics?.trades ?? 0, return_pct: r.metrics?.return_pct ?? null, profit_factor: r.metrics?.profit_factor ?? null, max_drawdown_pct: r.metrics?.max_drawdown_pct ?? null })
  const formal = done.find((r) => r.purpose === 'formal')
  // The server's newest formal run of the version is the same run the list would find first, and it is not cut at a hundred.
  const latest = factsOf(version).latest_formal
  if (latest) return { found: { ...latest, purpose: 'formal' } }
  if (formal) return { found: asRun(formal) }
  if (summary?.purpose === 'formal') return { found: summary }
  if (done[0]) return { found: asRun(done[0]) }
  if (summary) return { found: summary }
  if (runs === undefined) return { found: null, why: 'loading' }
  if (runs === 'failed') return { found: null, why: 'unread' }
  if (list.some((r) => r.status === 'queued' || r.status === 'running')) return { found: null, why: 'running' }
  if (list.length >= RUN_PAGE) return { found: null, why: 'beyond' }
  if (list.length) return { found: null, why: 'failed' }
  return { found: null, why: 'none' }
}
const backtestWhy = {
  loading: ['확인 중', '이 버전의 백테스트 기록을 읽고 있습니다'],
  unread: ['미확인', '이 버전의 백테스트 기록을 읽지 못했습니다'],
  running: ['실행 중', '이 버전의 백테스트가 아직 실행 중입니다'],
  failed: ['없음', '이 버전의 백테스트 실행이 모두 실패했습니다'],
  beyond: ['미확인', '최근 실행 ' + RUN_PAGE + '건에 끝난 백테스트가 없어 결과를 확인하지 못했습니다'],
  none: ['없음', '이 버전은 아직 백테스트를 돌리지 않았습니다'],
} as const
// One version of a strategy as the card and the detail show it. Both read the same run, so their figures agree.
function versionCandidate(s: Strategy & Performance, version: Version, runs: Run[] | 'failed' | undefined, params: URLSearchParams): Candidate {
  const swing = Number(version.params.hold_days ?? 0)
  const state = backtestOf(s, version, runs)
  const run = state.found
  const own = 'real' in factsOf(version) ? factsOf(version) : null
  return {
    id: 'strategy-' + s.strategy_id,
    name: s.name,
    status: version.status,
    style: swing ? '스윙' : '단타',
    hold: swing ? '최대 ' + swing + '거래일 보유' : '당일 청산',
    entry: s.screen?.entry ?? s.description,
    exit: '손절, 추적 청산, ' + (swing ? swing + '거래일 뒤 ' : '당일 ') + String(version.params.exit_time ?? '15:20') + ' 시간 청산',
    art: s.screen?.art ?? plainArt,
    // The large figure of every card is the return over the whole period of a backtest on this server, so the cards compare on one basis.
    backtest: { label: '백테스트 수익률', value: run?.return_pct ?? null, empty: run ? noRecord : backtestWhy[state.why][0], href: run ? '#/backtests?run=' + run.run_id : undefined },
    // The server sums the closed plans that bought something. A holding not sold yet is not in it. A server that sends the version's own sum
    // gives the figure of this version; an older one sends only the sum of every version, and the name says so.
    real: own
      ? { label: '실현 수익률', value: own.real ? own.real.return_pct : null, empty: own.real ? noRecord : '없음' }
      : { label: '실현 수익률(전 버전)', value: s.real.trades ? s.real.return_pct : null, empty: s.real.trades ? noRecord : '없음' },
    basis:
      (run
        ? '기간 전체, ' + purposeNames[run.purpose] + ', 거래 ' + (run.trades == null ? noRecord : run.trades.toLocaleString('ko-KR') + '건') + ', 손익비 ' + ratioText(run.profit_factor) + ', 최대 낙폭 ' + (run.max_drawdown_pct == null ? noRecord : run.max_drawdown_pct + '%')
        : backtestWhy[state.why][1]) +
      '. ' +
      (own
        ? own.real
          ? '이 버전에서 매수한 뒤 종료된 매매 계획 ' + own.real.trades + '건, 수수료와 세금 전'
          : '이 버전에서 매수한 뒤 종료된 매매 계획이 없습니다'
        : s.real.trades
          ? '종료된 매매 계획 ' + s.real.trades + '건, 모든 버전 합계'
          : '종료된 매매 계획이 없습니다'),
    detail: onward('strategies', 'strategy', params, { strategy: s.strategy_id, version: version.version_id }),
    anyPassed: s.versions.some((v) => v.status === 'passed'),
    archive: s.archive,
  }
}

// The candidates of the list and of the detail: the strategies of the server's code, then the rules validated before they were moved here.
function candidatesOf(data: Loaded | null, rules: MyfinRule[], params: URLSearchParams, versionRuns: VersionRuns = {}): Candidate[] {
  const coded: Candidate[] = data
    ? (data.strategies as (Strategy & Performance)[]).map((s) => {
        const version = standingVersion(s, data.assignments)
        return versionCandidate(s, version, versionRuns[version.version_id], params)
      })
    : []
  const keys = new Set((data?.strategies ?? []).map((s) => s.key))
  const earlier: Candidate[] = rules
    .filter((r) => r.sample_size > 0 && !(r.moved_to && keys.has(r.moved_to)))
    .map((r) => {
      const hold = r.definition.exit?.hold_max_days
      const exits = [...new Set((r.definition.slots ?? []).map((slot) => exitNames[slot.rule_type ?? '']).filter(Boolean))]
      const name = r.name.replaceAll(dot, ', ').replaceAll('_', ' ')
      const verdict = verdictNames[r.validation_status === 'PASSED' ? 'passed' : r.validation_status === 'FAILED' ? 'failed' : 'untested']
      const perTrade = r.avg_return_pct == null ? noRecord : percent(Number(r.avg_return_pct))
      const realPerTrade = r.real_avg_return_pct == null ? noRecord : percent(Number(r.real_avg_return_pct))
      // With what the real trades bought, their profit is said as a return on it, the basis of the other cards' figure.
      const bought = r.real_bought_krw == null ? 0 : Number(r.real_bought_krw)
      const realNet = r.real_net_pnl_krw == null ? null : Number(r.real_net_pnl_krw)
      const realReturn = r.real_trades && bought > 0 && realNet !== null ? Math.round((realNet / bought) * 10_000) / 100 : null
      const drop = r.mdd_pct == null ? noRecord : Math.abs(Number(r.mdd_pct)).toFixed(2) + '%'
      return {
        id: 'rule-' + r.rule_key,
        name,
        // Only a formal backtest of this server verifies a rule. The earlier daily validation is shown as a record.
        status: 'untested',
        style: r.timeframe === 'INTRADAY' ? '단타' : '스윙',
        hold: r.timeframe === 'INTRADAY' ? '당일 청산' : hold ? '최대 ' + hold + '일 보유' : '보유 기간의 기록 없음',
        entry: r.screen?.entry ?? (r.description.replaceAll(dot, ', ') || '진입 조건의 기록이 없습니다'),
        exit: (exits.length ? exits.join(', ') : '청산 조건의 기록이 없습니다') + (hold ? ', 최대 ' + hold + '일 보유' : ''),
        art: r.screen?.art ?? plainArt,
        // The earlier validation gave an average per trade, not a return over a period. It is told in the line below and kept out of
        // the large figure, where it would be compared with the period returns of the other cards.
        backtest: { label: '백테스트 수익률', value: null, empty: '없음' },
        // The real trades of an earlier rule are kept as an average per trade too. It goes to the line below, like the backtest's,
        // and the large figure, which on the other cards is a return on what was bought, is not known.
        // The earlier record sums every account that traded the rule, not the investor's own, and the label says so.
        real: realReturn !== null ? { label: '전체 계좌 실현 수익률', value: realReturn, empty: noRecord } : { label: '실현 수익률(전 버전)', value: null, empty: r.real_trades ? '미확인' : '없음' },
        basis:
          '예전 일봉 검증 ' + verdict + ', 거래당 평균 ' + perTrade + ', 거래 ' + r.sample_size.toLocaleString('ko-KR') + '건, 손익비 ' + ratioText(r.profit_factor) + '. ' +
          (r.real_trades ? '실제 거래 ' + r.real_trades + '건' + (realReturn !== null ? ', 모든 계좌 합계, 매수금액 ' + won(bought) + ' 대비' : '') + ', 거래당 평균 ' + realPerTrade : '실제 거래는 아직 없습니다'),
        detail: onward('strategies', 'strategy', params, { rule: r.rule_key }),
        facts: [
          ['예전 일봉 검증', verdict],
          ['거래당 평균 수익률', perTrade],
          ['거래 수', r.sample_size.toLocaleString('ko-KR') + '건'],
          ['손익비', ratioText(r.profit_factor)],
          ['최대 낙폭', drop],
          ['실제 거래', r.real_trades ? r.real_trades + '건' : '없음'],
          ...(r.real_trades ? [['실제 거래당 평균 수익률', realPerTrade] as [string, string]] : []),
          ...(realReturn !== null && realNet !== null
            ? [['전체 계좌 실제 매수금액', won(bought)] as [string, string], ['전체 계좌 실제 손익', (realNet > 0 ? '+' : '') + won(Math.round(realNet))] as [string, string]]
            : []),
        ],
      }
    })
  // Verified rules come first. Within a status the order of arrival stays.
  return [...coded, ...earlier].sort((a, b) => rank[a.status] - rank[b.status])
}
function useRules() {
  const [rules, setRules] = useState<MyfinRule[]>([])
  useEffect(() => {
    api<{ rules: MyfinRule[] }>('GET', '/myfin-rules').then((found) => setRules(found.rules), () => undefined)
  }, [])
  return rules
}
const StatusBadge = ({ status }: { status: Version['status'] }) => <Badge tone={status === 'passed' ? 'ok' : status === 'failed' ? 'bad' : 'none'}>{verdictNames[status]}</Badge>
// What a rule made: the backtest figure, the real one, and the line that says what they stand on.
function Returns({ c, linked }: { c: Candidate; linked?: boolean }) {
  return (
    <div className="strategy-check" role="group" aria-label={c.name + ' 수익률'}>
      <dl className="state-grid plain">
        <div>
          <dt title={c.backtest.label}>{c.backtest.label}</dt>
          <dd className={c.backtest.value == null ? 'no-figure' : tone(c.backtest.value)}>
            {linked && c.backtest.href ? (
              <a className="text-link" href={c.backtest.href} aria-label={c.name + ' 백테스트 결과'}>
                {c.backtest.value == null ? c.backtest.empty : percent(c.backtest.value)}
              </a>
            ) : c.backtest.value == null ? (
              c.backtest.empty
            ) : (
              percent(c.backtest.value)
            )}
          </dd>
        </div>
        <div>
          <dt title={c.real.label}>{c.real.label}</dt>
          <dd className={c.real.value == null ? 'no-figure' : tone(c.real.value)}>{c.real.value == null ? c.real.empty : percent(c.real.value)}</dd>
        </div>
      </dl>
      <small title={c.basis}>{c.basis}</small>
    </div>
  )
}
const Rules = ({ c }: { c: Candidate }) => (
  <dl className="strategy-rules">
    <div>
      <dt className="buy">진입</dt>
      <dd className="entry" title={c.entry}>
        {c.entry}
      </dd>
    </div>
    <div>
      <dt className="sell">청산</dt>
      <dd className="exit" title={c.exit}>
        {c.exit}
      </dd>
    </div>
  </dl>
)

// Every candidate rule as a card of one shape. The card is one link to the detail of its rule.
export function StrategyList({ params }: { params: URLSearchParams }) {
  const { data, error, load } = useStrategies()
  const rules = useRules()
  const show = shows.find((s) => s === params.get('show')) ?? 'all'
  // The address is read when it is changed: what is on the screen can be one letter behind it.
  const address = () => new URLSearchParams(location.hash.split('?')[1])
  const pick = (next: string) => {
    const query = address()
    if (next === 'all') query.delete('show')
    else query.set('show', next)
    location.replace('#/strategies' + (query.size ? '?' + query : ''))
  }
  // The field shows a letter at once. Waiting for the address would put the old words back under the caret.
  const asked = params.get('q') ?? ''
  const [words, setWords] = useState(asked)
  useEffect(() => setWords(asked), [asked])
  const search = (next: string) => {
    setWords(next)
    const query = address()
    if (next) query.set('q', next)
    else query.delete('q')
    location.replace('#/strategies' + (query.size ? '?' + query : ''))
  }
  // Each card reads the runs of its own version, so a formal run older than the newest hundred of all strategies is still found.
  // A version the server sends with its newest formal run needs no read of its own.
  const { found: versionRuns } = useVersionRuns(data ? data.strategies.map((s) => standingVersion(s, data.assignments)).filter((v) => !factsOf(v).latest_formal).map((v) => v.version_id) : [])
  const all = candidatesOf(data, rules, params, versionRuns).filter((c) => c.name.toLowerCase().includes(words.trim().toLowerCase()))
  // The archive is a view of its own. The other views leave archived strategies out.
  const kept = all.filter((c) => !c.archive)
  const archived = all.filter((c) => c.archive)
  // The filter reads the version each card stands for, the one an account is given or else the newest that passed. Its names say so,
  // since another version of the same strategy may have passed.
  const counts = { all: kept.length, passed: kept.filter((c) => c.status === 'passed').length, open: kept.filter((c) => c.status !== 'passed').length, archive: archived.length }
  const otherPassed = kept.some((c) => c.status !== 'passed' && c.anyPassed)
  const listed = show === 'archive' ? archived : kept.filter((c) => show === 'all' || (show === 'passed') === (c.status === 'passed'))
  return (
    <Frame screen="strategies" title="전략 목록" params={params} caption="">
      {error && !data && <Failed error={error} load={load} />}
      {data && (
        <>
          <section className="card strategy-list-head" aria-labelledby="strategy-list-title">
            <div className="strategy-list-heading">
              <h2 id="strategy-list-title">전략 후보</h2>
              <small role="status">{listed.length}개</small>
              <nav aria-label="관련 연구">
                <a href={onward('strategies', 'combos', params)}>규칙 조합 시험</a>
                <a href={onward('strategies', 'candidates', params)}>연구 후보</a>
              </nav>
            </div>
            <div className="strategy-list-tools" role="search" aria-label="전략 조회">
              <SearchField value={words} onSearch={search} label="전략 검색" placeholder="전략명" />
              <label>
                구분
                <select value={show} onChange={(event) => pick(event.target.value)}>
                  <option value="all">전체 {counts.all}개</option>
                  <option value="passed">대표 버전 통과 {counts.passed}개</option>
                  <option value="open">대표 버전 미검증과 미달 {counts.open}개</option>
                  <option value="archive">보관함 {counts.archive}개</option>
                </select>
              </label>
              <a className="button-link primary" href={onward('strategies', 'builder', params)}>전략 만들기</a>
            </div>
          </section>
          {listed.length === 0 && (
            <section className="card">
              <div className="empty-state">
                <p>{words.trim() ? '조회 조건에 맞는 전략이 없습니다.' : show === 'passed'
                    ? '대표 버전이 통과한 전략이 없습니다. 대표 버전은 계좌에 배정된 버전이고, 배정이 없으면 마지막으로 통과한 버전입니다.' + (otherPassed ? ' 다른 버전이 통과한 전략은 "대표 버전 미검증과 미달"에 있습니다.' : ' 전략 상세에서 백테스트를 정식 검증으로 돌리면 여기에 나옵니다.')
                    : show === 'archive'
                      ? '보관한 전략이 없습니다.'
                      : '대표 버전이 미검증이거나 미달인 전략이 없습니다.'}</p>
                {words.trim() && (
                  <button type="button" onClick={() => (search(''), document.querySelector<HTMLInputElement>('.strategy-list-head input')?.focus())}>
                    검색어 지우기
                  </button>
                )}
              </div>
            </section>
          )}
          <div className="card-row strategy-cards">
            {listed.map((c) => (
              <a className="card strategy-card" key={c.id} href={c.detail} aria-labelledby={c.id}>
                <div className="strategy-head">
                  <div className="strategy-name">
                    <h2 id={c.id} title={c.name}>
                      {c.name}
                    </h2>
                    <span className="strategy-badges">
                      <Badge tone="none">{c.style}</Badge>
                      {c.archive ? <Badge tone="none">보관</Badge> : <StatusBadge status={c.status} />}
                    </span>
                  </div>
                  {c.archive && (
                    <p className="strategy-archived-line">
                      {day(c.archive.archived_at)} 보관, {archiveNames[c.archive.category]}
                    </p>
                  )}
                  <Rules c={c} />
                </div>
                <RuleArt name={c.name} entry={c.entry} art={c.art} />
                <Returns c={c} />
              </a>
            ))}
          </div>
        </>
      )}
    </Frame>
  )
}

// One strategy: a version's numbers beside the version before it, its backtests, and the accounts it works in.
export function StrategyDetail({ params }: { params: URLSearchParams }) {
  const { data, error, load } = useStrategies()
  const strategy = data?.strategies.find((s) => s.strategy_id === params.get('strategy'))
  // Without a version in the address the detail opens the version the card stands for.
  const version = strategy?.versions.find((v) => v.version_id === params.get('version')) ?? (strategy && data ? standingVersion(strategy, data.assignments) : undefined)
  // The assignments of this strategy that are switched on, and the versions given to an account.
  // A switched-on assignment does not mean orders go out: a halt, an account switched off or a stop of the account also hold them.
  // The server says which in each assignment's ordering; an older server does not, and then the line says only what the assignment says.
  const running = data && strategy ? data.assignments.filter((a) => a.enabled && strategy.versions.some((v) => v.version_id === a.version_id)) : []
  const given = data && strategy ? assignedVersions(strategy, data.assignments) : []
  // The choices of the version field, newest first: number, style, verdict and whether an assignment is on.
  const versionChoices = strategy
    ? [...strategy.versions].reverse().map((v) => [v.version_id, 'v' + v.version_no + ' ' + styleOf(v.params) + ' ' + verdictNames[v.status] + (running.some((a) => a.version_id === v.version_id) ? ', 배정 켜짐' : '')] as const)
    : []
  const earlier = strategy && version ? strategy.versions.filter((v) => v.version_no < version.version_no).at(-1) : undefined
  // The runs of the chosen version, read for it alone. The figure, the basis and the history all read this one list,
  // so they never tell two stories. Until it comes, or when it fails, they say so instead of reading another list.
  const { found: versionRuns, retry } = useVersionRuns(version ? [version.version_id] : [])
  const ownList = version ? versionRuns[version.version_id] : undefined
  const runs = Array.isArray(ownList) ? ownList : []
  const assigned = data && version ? data.assignments.filter((a) => a.version_id === version.version_id) : []
  // The status of a version is the verdict of its newest finished formal backtest. The strategy's summary stands in when it is that run.
  // The status is kept on the shared version and the runs are only the investor's own, so a run is shown as the basis only when
  // its verdict is the status. Otherwise the basis is not known.
  const summary = strategy && version ? (strategy as Strategy & Performance).backtest : null
  const formalRuns = runs.filter((r) => r.purpose === 'formal')
  // The server's newest formal run of the version comes first: it is the run the card reads, and it is not cut at a hundred runs.
  const latestFormal = version ? factsOf(version).latest_formal : undefined
  const newestFormal = latestFormal ?? formalRuns.find((r) => r.status === 'succeeded')
  const summaryFormal = summary && summary.version_no === version?.version_no && summary.purpose === 'formal' ? summary : null
  const basisVerdict = newestFormal ? newestFormal.verdict : summaryFormal?.verdict
  const basisFits = basisVerdict != null && basisVerdict === version?.status
  const basis = basisFits ? newestFormal : undefined
  const basisSummary = basisFits && !newestFormal ? summaryFormal : null
  const retryButton = version && (
    <button type="button" onClick={() => retry(version.version_id)}>
      다시 읽기
    </button>
  )
  const rules = useRules()
  // A rule that the server does not run yet has a detail too: its picture, its conditions and the record of its earlier validation.
  const rule = params.get('rule') ? candidatesOf(null, rules, params).find((c) => c.id === 'rule-' + params.get('rule')) : undefined
  // The detail shows the chosen version the way the card shows its version, from the same run.
  const chosen: Candidate | undefined = data && strategy && version ? versionCandidate(strategy as Strategy & Performance, version, ownList, params) : undefined
  const versionLink = (id: string) => {
    const query = new URLSearchParams(params)
    query.set('version', id)
    return '#/strategy?' + query
  }
  const pick = (id: string) => location.replace(versionLink(id))
  // Which version's assignment is switched on, said beside the chosen one, so that a version that is not given to an account is not read as the strategy.
  const links = (list: Version[]) =>
    list.map((v, i) => (
      <span key={v.version_id}>
        {i ? ', ' : ''}
        <a className="text-link" href={versionLink(v.version_id)} onClick={(event) => (event.preventDefault(), pick(v.version_id))}>
          v{v.version_no}
        </a>
      </span>
    ))
  const runningVersions = given.filter((v) => running.some((a) => a.version_id === v.version_id))
  const accountsOn = (v: Version) => running.filter((a) => a.version_id === v.version_id).map((a) => a.account_alias).join(', ')
  // With the server's state of each switched-on assignment, the line says per account whether it can make new plans, and why not.
  const here = version ? running.filter((a) => a.version_id === version.version_id) : []
  // ordering says only whether the settings let the assignment make new plans. An order still needs a connected account and the price.
  const canOrder = here.filter((a) => a.ordering?.state === 'on')
  const ordersLine =
    here.length && here.every((a) => a.ordering) ? (
      <>
        {canOrder.length > 0 && (
          <>
            이 버전의 배정이 {canOrder.map((a) => a.account_alias).join(', ')}에서 켜져 있고, 설정상 새 매매 계획을 만들 수 있습니다. 주문이 실제로 나가는지는 계좌 연결과 시세에 따라 다르며, 오늘 만든 계획과 주문은{' '}
            <a className="text-link" href={onward('strategy', 'monitor', params)}>
              오늘의 운용
            </a>
            에서 봅니다.
          </>
        )}
        {here
          .filter((a) => a.ordering!.state !== 'on')
          .map((a) => (
            <span key={a.assignment_id}>
              {' '}
              {a.account_alias}의 배정은 켜져 있지만 {orderingName(a)} 상태라 새 매매 계획을 만들 수 없습니다. {a.ordering!.reason}
            </span>
          ))}
      </>
    ) : null
  const workLine = !version ? null : ordersLine ? ordersLine : runningVersions.includes(version) ? (
    version.status === 'passed' ? (
      <>
        이 버전의 배정이 {accountsOn(version)}에서 켜져 있습니다. 실제로 주문하는지는{' '}
        <a className="text-link" href={onward('strategy', 'monitor', params)}>
          오늘의 운용
        </a>
        에서 확인하세요.
      </>
    ) : (
      // The planner makes no new plan for a version that is not passed, whatever its assignment says.
      <>이 버전의 배정이 {accountsOn(version)}에서 켜져 있지만, 통과 상태가 아니어서 새 매매 계획을 만들지 않습니다.</>
    )
  ) : runningVersions.length ? (
    <>배정이 켜진 버전은 {links(runningVersions)}입니다. 이 버전의 배정은 켜져 있지 않습니다.</>
  ) : given.includes(version) ? (
    '이 버전의 배정은 꺼져 있습니다.'
  ) : given.length ? (
    <>배정된 버전은 {links(given)}이고, 배정이 꺼져 있습니다.</>
  ) : (
    '어느 계좌에도 배정하지 않은 전략입니다.'
  )
  // Deleting a strategy the investor built. The dialog names what goes with it, and a refusal is said in the dialog.
  const remover = useRef<HTMLDialogElement>(null)
  const [removing, setRemoving] = useState(false)
  const [removeError, setRemoveError] = useState('')
  const ownRuns = data && strategy ? data.runs.filter((r) => strategy.versions.some((v) => v.version_id === r.version_id)) : []
  // The list of runs holds the newest hundred. A full list may not show every run of this strategy, so no number is given then.
  const runsKnown = (data?.runs.length ?? 0) < 100
  // Putting the strategy in the archive with its evidence, and taking it out again. A refusal is said where the action was asked.
  const archiver = useRef<HTMLDialogElement>(null)
  const [category, setCategory] = useState<ArchiveCategory>('no_alpha')
  const [reason, setReason] = useState('')
  const [archiving, setArchiving] = useState(false)
  // A missing reason belongs to the field. A refusal of the server belongs to the dialog and leaves the field valid.
  const [reasonError, setReasonError] = useState('')
  const [archiveError, setArchiveError] = useState('')
  const [restoreError, setRestoreError] = useState('')
  // What the last archive action did, said once in words for a screen reader too.
  const [archiveNote, setArchiveNote] = useState('')
  const reasonField = useRef<HTMLTextAreaElement>(null)
  const canArchive = !readOnly()
  const enabledHere = data && strategy ? data.assignments.some((a) => a.enabled && strategy.versions.some((v) => v.version_id === a.version_id)) : false
  // The button that was pressed goes away with the result, so the focus is put where the result shows.
  const focusAfterLoad = (selector: string) => requestAnimationFrame(() => document.querySelector<HTMLElement>(selector)?.focus())
  const archive = () => {
    if (!strategy || archiving) return
    if (!reason.trim()) return setReasonError('보관하는 근거를 적어 주세요.'), reasonField.current?.focus()
    setArchiving(true)
    api('PUT', '/strategies/' + strategy.strategy_id + '/archive', { category, reason: reason.trim() }).then(
      () => load().then(() => (archiver.current?.close(), setArchiving(false), setArchiveNote('보관함에 넣었습니다.'), focusAfterLoad('#strategy-archive-title'))),
      (why) => (setArchiving(false), setArchiveError(explain(why))),
    )
  }
  const unarchive = () => {
    if (!strategy || archiving) return
    setArchiving(true)
    api('DELETE', '/strategies/' + strategy.strategy_id + '/archive').then(
      () => load().then(() => (setArchiving(false), setRestoreError(''), setArchiveNote('보관함에서 꺼냈습니다.'), focusAfterLoad('#strategy-title'))),
      (why) => (setArchiving(false), setRestoreError(explain(why))),
    )
  }
  const remove = () => {
    if (!strategy) return
    setRemoving(true)
    api('DELETE', '/strategies/' + strategy.strategy_id).then(
      () => (remover.current?.close(), location.replace('#/strategies')),
      (reason) => (setRemoving(false), setRemoveError(explain(reason))),
    )
  }
  return (
    <Frame screen="strategy" title="전략 상세" params={params} caption="">
      {error && !data && <Failed error={error} load={load} />}
      {rule && (
        <section className="card strategy-hero" aria-labelledby="strategy-title">
          <RuleArt name={rule.name} entry={rule.entry} art={rule.art} />
          <div className="strategy-hero-body">
            <div className="strategy-name">
              <h2 id="strategy-title">{rule.name}</h2>
              <span className="strategy-badges">
                <Badge tone="none">{rule.style}</Badge>
                <StatusBadge status={rule.status} />
              </span>
            </div>
            <Rules c={rule} />
            <Returns c={rule} />
            <dl className="work-facts">
              {rule.facts?.map(([label, value]) => (
                <div key={label}>
                  <dt>{label}</dt>
                  <dd>{value}</dd>
                </div>
              ))}
            </dl>
            <p className="muted">이 룰은 아직 서버의 전략으로 옮기지 않았습니다. 분봉 백테스트와 계좌 배정은 옮긴 뒤에 할 수 있습니다.</p>
          </div>
        </section>
      )}
      {data && !strategy && !rule && (
        <section className="card">
          <div className="empty-state">
            <p>전략을 찾을 수 없습니다. 전략 목록에서 전략을 선택하세요.</p>
            <a className="text-link" href="#/strategies">
              전략 목록
            </a>
          </div>
        </section>
      )}
      {strategy && version && (
        <>
          <section className="card strategy-hero" aria-labelledby="strategy-title">
            {chosen && <RuleArt name={strategy.name} entry={chosen.entry} art={chosen.art} />}
            <div className="strategy-hero-body">
              <div className="strategy-name">
                <h2 id="strategy-title" tabIndex={-1}>
                  {strategy.name}
                </h2>
                <span className="strategy-name-tools">
                  <span className="strategy-badges">
                    <Badge tone="none">{chosen?.style}</Badge>
                    {strategy.archive ? <Badge tone="none">보관</Badge> : <StatusBadge status={version.status} />}
                  </span>
                  {/* A box alone reads as save or download, so the action carries its word too. A viewer can not write and does not see it. */}
                  {!strategy.archive && canArchive && (
                    <button
                      type="button"
                      className="archive-button"
                      aria-label={strategy.name + ' 보관'}
                      onClick={() => (setArchiveError(''), setReasonError(''), setReason(''), setCategory('no_alpha'), archiver.current?.showModal())}
                    >
                      <Icon name="archive" />
                      보관
                    </button>
                  )}
                  {/* Only a strategy the investor built can go. The button sits by the name it removes, away from the positive button of the row below. */}
                  {strategy.built && (
                    <button type="button" className="icon-button danger" aria-label={strategy.name + ' 전략 삭제'} title="전략 삭제" onClick={() => (setRemoveError(''), setRemoving(false), remover.current?.showModal())}>
                      <Icon name="trash" />
                    </button>
                  )}
                </span>
              </div>
              {/* An archived strategy says so first: when, why, and the evidence that put it away. */}
              {strategy.archive && (
                <section className="strategy-archive" aria-labelledby="strategy-archive-title">
                  <div className="strategy-archive-head">
                    <div>
                      <h3 id="strategy-archive-title" tabIndex={-1}>
                        보관함에 있는 전략
                      </h3>
                      <p className="strategy-archived-line">
                        {day(strategy.archive.archived_at)} 보관, {archiveNames[strategy.archive.category]}
                      </p>
                    </div>
                    {/* The pressed button keeps the focus while the request runs: it says busy instead of going disabled. */}
                    {canArchive && (
                      <button type="button" aria-disabled={archiving || undefined} onClick={unarchive}>
                        다시 꺼내기
                      </button>
                    )}
                  </div>
                  {restoreError && (
                    <p className="field-error" role="alert">
                      {restoreError}
                    </p>
                  )}
                  <p className="strategy-archive-reason">{strategy.archive.reason}</p>
                </section>
              )}
              <p className="visually-hidden" role="status">
                {archiveNote}
              </p>
              {chosen && <Rules c={chosen} />}
              {chosen && <Returns c={chosen} linked />}
              {!strategy.archive && <p className="muted strategy-work-line">{workLine}</p>}
              <div className="strategy-hero-actions">
                <label>
                  <span>버전</span>
                  {/* Some browsers size a select by a menu font that is not its own and cut the chosen version.
                      Every label is laid under it, unseen, in the field's own font, so the field is as wide as the longest one. */}
                  <span className="select-fit">
                    <select aria-label="버전" value={version.version_id} onChange={(event) => pick(event.target.value)}>
                      {versionChoices.map(([id, name]) => (
                        <option key={id} value={id}>
                          {name}
                        </option>
                      ))}
                    </select>
                    <span className="select-fit-sizer" aria-hidden="true">
                      {versionChoices.map(([id, name]) => (
                        <span key={id}>{name}</span>
                      ))}
                    </span>
                  </span>
                </label>
                <a className="button-link primary" href={'#/backtests?version=' + version.version_id}>
                  이 버전으로 백테스트
                </a>
              </div>
            </div>
          </section>
          <section className="card" aria-labelledby="record-title">
            <h2 id="record-title">버전의 기록</h2>
            <p className="muted">{strategy.description}</p>
            <dl className="work-facts">
              <div>
                <dt>상태의 근거</dt>
                <dd>
                  {basis ? (
                    <a className="text-link" href={'#/backtests?run=' + basis.run_id}>
                      {day(basis.created_at)} 정식 검증, {basis.start_date.replaceAll('-', '.')}부터 {basis.end_date.replaceAll('-', '.')}까지
                    </a>
                  ) : basisSummary ? (
                    <a className="text-link" href={'#/backtests?run=' + basisSummary.run_id}>
                      정식 검증{basisSummary.start_date && basisSummary.end_date ? ', ' + basisSummary.start_date.replaceAll('-', '.') + '부터 ' + basisSummary.end_date.replaceAll('-', '.') + '까지' : ''}
                    </a>
                  ) : basisVerdict != null ? (
                    // A finished formal run of another verdict is not the basis of this status.
                    '미확인. 읽은 정식 검증의 판정(' + verdictNames[basisVerdict === 'passed' ? 'passed' : 'failed'] + ')이 현재 판정(' + verdictNames[version.status] + ')과 달라 근거를 확인하지 못했습니다'
                  ) : ownList === undefined ? (
                    '확인 중'
                  ) : ownList === 'failed' ? (
                    '미확인. 이 버전의 백테스트 기록을 읽지 못했습니다'
                  ) : version.status !== 'untested' || ownList.length >= RUN_PAGE ? (
                    // The verdict came from a formal run that the runs read for the version do not hold, such as one past the newest hundred.
                    '미확인. 이 버전의 최근 실행 기록에서 근거가 된 정식 검증을 찾지 못했습니다'
                  ) : formalRuns.some((r) => r.status === 'queued' || r.status === 'running') ? (
                    '정식 검증 실행 중입니다'
                  ) : formalRuns.length ? (
                    '정식 검증 실행이 실패해 판정이 없습니다'
                  ) : (
                    '정식 검증을 한 적이 없습니다'
                  )}
                </dd>
              </div>
              <div>
                <dt>만든 날</dt>
                <dd>{version.created_at ? day(version.created_at) : '없음'}</dd>
              </div>
              <div>
                <dt>메모</dt>
                <dd>{version.note || '없음'}</dd>
              </div>
            </dl>
          </section>
          <section className="card" aria-labelledby="params-title">
            <h2 id="params-title">
              버전의 값 <small>{earlier ? 'v' + earlier.version_no + '과 다른 값은 굵게 표시합니다' : '첫 버전입니다'}</small>
            </h2>
            <DataTable
              compact
              grid
              label="버전의 값"
              columns={[{ label: '구분', detail: true }, { label: '항목' }, { label: 'v' + version.version_no, numeric: true }, ...(earlier ? [{ label: 'v' + earlier.version_no, numeric: true }] : [])]}
              rows={groupsOf(strategy.key).flatMap((group) =>
                group.fields
                  .filter((f) => version.params[f.key] !== undefined)
                  .map((f) => {
                    const now = paramText(f.key, version.params[f.key])
                    const before = earlier && earlier.params[f.key] !== undefined ? paramText(f.key, earlier.params[f.key]) : undefined
                    return { key: f.key, cells: [group.title, f.label, earlier && before !== now ? <strong>{now}</strong> : now, ...(earlier ? [before ?? none] : [])] }
                  }),
              )}
            />
          </section>
          <section className="card" aria-labelledby="runs-title">
            <h2 id="runs-title">
              백테스트 이력 <small>v{version.version_no}</small>
            </h2>
            {ownList === undefined ? (
              <div className="empty-state">
                <p>이 버전의 백테스트 기록을 읽고 있습니다.</p>
              </div>
            ) : ownList === 'failed' ? (
              <div className="empty-state">
                <p role="alert">이 버전의 백테스트 기록을 읽지 못했습니다. 실행한 기록이 있어도 여기에 보이지 않습니다.</p>
                {retryButton}
              </div>
            ) : runs.length ? (
              <DataTable
                grid
                label="버전의 백테스트 이력"
                columns={[{ label: '실행일' }, { label: '목적' }, { label: '기간', detail: true }, { label: '대상', detail: true }, { label: '거래', numeric: true, detail: true }, { label: '수익률', numeric: true }, { label: '판정' }]}
                rows={runs.map((r) => {
                  const href = '#/backtests?run=' + r.run_id
                  return {
                    key: r.run_id,
                    href,
                    cells: [
                      <a className="text-link" href={href} aria-label={day(r.created_at) + ' ' + purposeNames[r.purpose] + ' 결과'}>
                        {day(r.created_at)}
                      </a>,
                      purposeNames[r.purpose],
                      r.start_date.replaceAll('-', '.') + ' ~ ' + r.end_date.replaceAll('-', '.'),
                      universeName(r),
                      r.metrics ? r.metrics.trades + '건' : none,
                      r.metrics?.return_pct != null ? <span className={tone(r.metrics.return_pct)}>{percent(r.metrics.return_pct)}</span> : none,
                      verdictBadge(r),
                    ],
                  }
                })}
              />
            ) : (
              <div className="empty-state">
                <p>이 버전으로 실행한 백테스트가 없습니다.</p>
              </div>
            )}
          </section>
          <section className="card" aria-labelledby="assigned-title">
            <div className="list-head">
              <h2 id="assigned-title">
                배정 <small>v{version.version_no}</small>
              </h2>
              <a className="head-link" href="#/assign">
                전략 배정
              </a>
            </div>
            {assigned.length ? (
              <DataTable
                grid
                label="버전의 배정"
                columns={[{ label: '계좌' }, { label: '대상', detail: true }, { label: '예산', numeric: true }, { label: '사용' }]}
                rows={assigned.map((a) => ({
                  key: a.assignment_id,
                  cells: [a.account_alias, targetOf(a), budgetText(a), <Badge tone={a.enabled ? 'ok' : 'none'}>{a.enabled ? '켜짐' : '꺼짐'}</Badge>],
                }))}
              />
            ) : (
              <p className="muted">{version.status === 'passed' ? '이 버전은 아직 어느 계좌에도 배정되지 않았습니다.' : '정식 검증을 통과해야 계좌에 배정할 수 있습니다.'}</p>
            )}
          </section>
          <dialog
            ref={archiver}
            className="strategy-archive-dialog"
            aria-labelledby="strategy-archive-dialog-title"
            aria-describedby={'strategy-archive-dialog-text' + (enabledHere ? ' strategy-archive-blocked' : '')}
          >
            <h2 id="strategy-archive-dialog-title">{strategy.name} 보관</h2>
            <p id="strategy-archive-dialog-text">
              보관한 전략은 전략 목록의 보관함에만 나오고 배정할 수 없습니다. 버전과 백테스트 기록은 그대로 남고, 전략 상세에서 다시 꺼낼 수 있습니다.
            </p>
            {/* Read with the dialog when it opens, as part of its description: an alert written before the dialog opened is not announced. */}
            {enabledHere && (
              <p id="strategy-archive-blocked" className="field-error">
                이 전략을 쓰는 자동매매 배정이 켜져 있습니다. 배정을 끈 뒤 보관하세요.{' '}
                <a className="text-link" href="#/assign">
                  전략 배정
                </a>
              </p>
            )}
            <label>
              분류
              <select value={category} disabled={enabledHere} onChange={(event) => setCategory(event.target.value as ArchiveCategory)}>
                {(Object.keys(archiveNames) as ArchiveCategory[]).map((key) => (
                  <option key={key} value={key}>
                    {archiveNames[key]}
                  </option>
                ))}
              </select>
            </label>
            <label>
              근거
              <textarea
                ref={reasonField}
                rows={5}
                maxLength={2000}
                disabled={enabledHere}
                required
                aria-required="true"
                placeholder="결론을 먼저, 이어서 검증 기간, 종목 수, 거래 수, 거래당 수익률처럼 다시 꺼낼 때 볼 수치"
                value={reason}
                onChange={(event) => (setReason(event.target.value), setReasonError(''), setArchiveError(''))}
                aria-invalid={reasonError ? true : undefined}
                aria-describedby={reasonError ? 'strategy-archive-reason-error' : undefined}
              />
            </label>
            {reasonError && (
              <p id="strategy-archive-reason-error" className="field-error" role="alert">
                {reasonError}
              </p>
            )}
            {archiveError && (
              <p className="field-error" role="alert">
                {archiveError}
              </p>
            )}
            {/* Archiving can be undone, so the dialog opens on its first field like any form, not on 취소. */}
            <div className="work-actions">
              <button type="button" onClick={() => archiver.current?.close()}>
                취소
              </button>
              <button type="button" className="primary" disabled={enabledHere} aria-disabled={archiving || undefined} onClick={archive}>
                보관
              </button>
            </div>
          </dialog>
          <dialog ref={remover} aria-labelledby="strategy-remove-title" aria-describedby="strategy-remove-text">
            <h2 id="strategy-remove-title">{strategy.name} 전략 삭제</h2>
            <p id="strategy-remove-text">
              이 전략의 버전 {strategy.versions.length}개와 {runsKnown ? '백테스트 실행 ' + ownRuns.length + '건, 그 거래 기록' : '백테스트 실행, 그 거래 기록'}을 함께 삭제합니다. 되돌릴 수 없습니다.
            </p>
            {removeError && (
              <p className="field-error" role="alert">
                {removeError}
              </p>
            )}
            <div className="work-actions">
              <button type="button" autoFocus onClick={() => remover.current?.close()}>
                취소
              </button>
              <button type="button" className="danger-fill" disabled={removing} onClick={remove}>
                전략 삭제
              </button>
            </div>
          </dialog>
        </>
      )}
    </Frame>
  )
}
