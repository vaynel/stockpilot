import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { won } from '../orders'
import { Badge, DataTable, none } from '../strategy/Table'
import { Frame } from '../workspace/Frame'
import { FilterBar } from './FilterBar'
import { Icon } from './icons'
import { ApiError, api, explain, stamp, todayKst } from './api'
import { grouped, ungrouped } from './number'
import './backtest-layout.css'

export interface Version {
  version_id: string
  created_at?: string
  version_no: number
  status: 'untested' | 'passed' | 'failed'
  note: string
  params: Record<string, number | string>
}
export interface Strategy {
  strategy_id: string
  key: string
  // True for a strategy the investor put together in the builder. Only such a strategy can be deleted.
  built?: boolean
  name: string
  description: string
  // How the screens describe the strategy, from the server. None for one the server has no description of.
  screen?: { entry?: string; art?: Art; fields?: ParamField[] } | null
  // Set for a strategy put in the archive: when, why in one word, and the evidence in words.
  archive?: { archived_at: string; category: ArchiveCategory; reason: string } | null
  versions: Version[]
}
export type ArchiveCategory = 'no_alpha' | 'superseded' | 'other'
export const archiveNames: Record<ArchiveCategory, string> = { no_alpha: '알파 없음', superseded: '다른 전략으로 대체', other: '기타' }
// A small picture of a rule: a price path, the line it has to cross, and where it buys and sells.
export interface Art {
  price: string
  line?: number
  lineLabel?: string
  buy: [number, number]
  sell: [number, number]
}
export interface Catalog {
  strategies: Strategy[]
  criteria: Record<string, number>
  account: { budget_krw: number; max_order_krw: number; max_positions: number }
  supply_filter_from: string | null
  supply_filter_to: string | null
  // How many stocks have minute bars: the widest list a backtest can run on.
  bar_symbol_count?: number
}
interface Group {
  group_id: string
  name: string
  items: { symbol: string }[]
}
interface Trade {
  seq: number
  trade_date: string
  symbol: string
  name: string
  entry_at: string
  exit_at: string
  // The day of the sale. Later than trade_date for a swing trade.
  exit_date?: string
  entry_price_krw: number
  exit_price_krw: number
  qty: number
  exit_reason: 'stop' | 'trail' | 'time'
  net_pnl_krw: number
  return_pct: number
}
export interface Run {
  run_id: string
  version_id: string
  created_at: string
  strategy_key?: string
  strategy_name: string
  version_no: number
  purpose: 'research' | 'formal'
  status: 'queued' | 'running' | 'succeeded' | 'failed'
  progress_pct: number
  error: string | null
  start_date: string
  end_date: string
  universe: { kind: string; name: string | null; symbol_count: number }
  supply_filter: boolean
  account: { budget_krw: number; max_order_krw: number; max_positions: number }
  // The pass criteria the run was judged by.
  criteria?: Record<string, number>
  metrics: {
    trades: number
    trading_days?: number
    return_pct?: number
    net_pnl_krw?: number
    win_rate_pct?: number
    profit_factor?: number | null
    // The average gain of a winning trade and the average loss of a losing one, in won. The loss is negative.
    avg_win_krw?: number | null
    avg_loss_krw?: number | null
    max_drawdown_pct?: number
    skipped?: Record<string, number>
  } | null
  verdict: 'passed' | 'failed' | null
  verdict_detail:
    | {
        name: string
        required: number
        measured: number | null
        passed: boolean
      }[]
    | null
  params?: Record<string, number | string>
  trades?: Trade[]
}

// The numbers of a version, in the order the dialog shows them. A changed number makes a new version.
type ParamField = { key: string; label: string; help?: string; kind?: 'time' | 'basis'; zero?: boolean }
// How each strategy decides its entry. The rules are not in this code: the server describes the numbers of its own strategies.
const entryFields: Record<string, ParamField[]> = {
  composed: [
    { key: 'high_days', label: '돌파할 고가의 기간 (일)', help: '오늘 전 이 기간의 최고가가 돌파선입니다. 조건은 전략을 만들 때 정한 그대로입니다.' },
    { key: 'chase_pct', label: '추격 상한 (%)', help: '돌파선보다 이만큼 넘게 오르면 사지 않습니다.' },
    { key: 'entry_until', label: '진입 마감 시각', kind: 'time' },
  ],
}
export function learnFields(strategies: { key: string; screen?: { fields?: ParamField[] } | null }[]) {
  for (const s of strategies) if (s.screen?.fields) entryFields[s.key] = s.screen.fields
}
// The stops, the closing time and the size are the same for every strategy.
const sharedGroups: { title: string; fields: ParamField[] }[] = [
  {
    title: '청산',
    fields: [
      { key: 'atr_days', label: 'ATR 기간 (일)' },
      { key: 'stop_atr_mult', label: '손절 폭의 ATR 배수' },
      { key: 'stop_min', label: '손절 폭 하한 (%)' },
      { key: 'stop_max', label: '손절 폭 상한 (%)' },
      { key: 'trail_atr_mult', label: '추적 폭의 ATR 배수', help: '진입 뒤 최고가에서 이 폭만큼 내리면 팝니다.' },
      { key: 'trail_min', label: '추적 폭 하한 (%)' },
      { key: 'trail_max', label: '추적 폭 상한 (%)' },
      { key: 'hold_days', label: '보유 일수', zero: true, help: '0이면 산 날에 모두 파는 단타입니다. 1 이상이면 그만큼의 거래일을 더 보유하는 스윙이고, 마지막 날의 시간 청산 시각에 팝니다.' },
      { key: 'exit_time', label: '시간 청산 시각', kind: 'time' },
    ],
  },
  { title: '수량', fields: [{ key: 'risk_pct', label: '거래당 위험 (%)', help: '손절에 걸렸을 때 예산에서 잃는 비율입니다.' }] },
]
// A strategy the investor put together has a key of its own, composed:<number>, and the fields of every such strategy.
export const groupsOf = (strategyKey: string | undefined) => [{ title: '진입', fields: entryFields[(strategyKey ?? '').split(':')[0]] ?? [] }, ...sharedGroups]
const basisNames: Record<string, string> = { day: '하루 누적', bar: '돌파한 분봉' }
export const paramText = (key: string, value: number | string) => (key === 'volume_basis' ? (basisNames[String(value)] ?? String(value)) : String(value))

// A version is a day trade or a swing trade by how many days it may keep a position.
export const styleOf = (params: Record<string, number | string>) => (Number(params.hold_days ?? 0) > 0 ? '스윙 ' + Number(params.hold_days) + '일' : '단타')
export const purposeNames = { research: '연구', formal: '정식 검증' } as const
export const statusNames = {
  untested: '검증 전',
  passed: '통과',
  failed: '미달',
} as const
const reasonNames = {
  stop: '손절',
  trail: '추적 청산',
  time: '시간 청산',
} as const
const criterionNames: Record<string, [string, string]> = {
  min_trades: ['거래 건수', '건 이상'],
  min_return_pct: ['수익률', '% 초과'],
  min_profit_factor: ['손익비 (이익 합계 ÷ 손실 합계)', ' 이상'],
  max_drawdown_pct: ['최대 낙폭', '% 이하'],
}
const skipNames: Record<string, string> = {
  chase: '추격 상한 초과',
  positions: '동시 보유 한도',
  cash: '예산 부족',
  size: '한 주도 못 삼',
}
export const percent = (value: number | null | undefined) => (value == null ? '없음' : (value > 0 ? '+' : '') + value.toFixed(2) + '%')
export const tone = (value: number | null | undefined) => ((value ?? 0) > 0 ? 'buy' : (value ?? 0) < 0 ? 'sell' : undefined)
export const verdictBadge = (run: Run) =>
  run.status === 'failed' ? (
    <Badge tone="bad">실행 실패</Badge>
  ) : run.status !== 'succeeded' ? (
    <Badge tone="none">실행 중 {run.progress_pct}%</Badge>
  ) : (
    <Badge tone={run.verdict === 'passed' ? 'ok' : 'bad'}>{run.verdict === 'passed' ? '통과' : '미달'}</Badge>
  )
// The sum of the gains over the sum of the losses. A run without a losing trade has no ratio: it is said in words.
export const factorText = (factor: number | null | undefined, net?: number | null) =>
  factor != null ? factor.toFixed(2) : (net ?? 0) > 0 ? '손실 거래 없음' : '없음'
// The average gain of a winning trade over the average loss of a losing one.
export const payoffText = (win: number | null | undefined, loss: number | null | undefined) => (win && loss ? (win / Math.abs(loss)).toFixed(2) : '없음')
export const universeName = (run: Run) => (run.universe.name ?? '직접 고른 종목') + ' ' + run.universe.symbol_count + '종목'

// Runs a strategy version over past minute bars and shows whether it meets the criteria for automatic trading.
export function Backtests({ params }: { params: URLSearchParams }) {
  const [catalog, setCatalog] = useState<Catalog | null>(null)
  const [groups, setGroups] = useState<Group[]>([])
  // The stocks of every watch group, each counted once.
  const watched = new Set(groups.flatMap((g) => g.items.map((i) => i.symbol))).size
  const [runs, setRuns] = useState<Run[] | null>(null)
  const [detail, setDetail] = useState<Run | null>(null)
  const [loadError, setLoadError] = useState('')
  // Apart from the list's error: the list that loads after it must not clear it.
  const [runError, setRunError] = useState('')
  const [form, setForm] = useState({
    version: '',
    group: '',
    start: '',
    end: '',
    supply: false,
    purpose: 'research',
    budget: '',
    order: '',
    positions: '',
  })
  const [error, setError] = useState<{ field: string; text: string } | null>(null)
  const [sending, setSending] = useState(false)
  const firstInvalid = useRef<HTMLFormElement>(null)
  const runDialog = useRef<HTMLDialogElement>(null)
  const accountLimits = useRef<HTMLDetailsElement>(null)
  const newRunButton = useRef<HTMLButtonElement>(null)
  const versionDialog = useRef<HTMLDialogElement>(null)
  const [draft, setDraft] = useState<Record<string, string>>({})
  const [note, setNote] = useState('')
  const [draftError, setDraftError] = useState<{
    field: string
    text: string
  } | null>(null)
  const [made, setMade] = useState('')
  const runId = params.get('run')
  // Two finished runs are compared side by side. The address holds their numbers, so the comparison can be opened again.
  const compare = params.get('compare')
  const requestedVersion = params.get('version')
  const versionAvailable = !!catalog?.strategies.some(strategy => strategy.versions.some(version => version.version_id === requestedVersion))
  function openRunDialog() {
    runDialog.current?.showModal()
    firstInvalid.current?.querySelector<HTMLSelectElement>('[name="version"]')?.focus()
  }
  useEffect(() => {
    if (versionAvailable && requestedVersion && !compare && !runId) {
      setForm(current => ({ ...current, version: requestedVersion }))
      openRunDialog()
    }
  }, [versionAvailable, requestedVersion, compare, runId])
  function closeRunDialog() {
    if (sending) return
    runDialog.current?.close()
    if (requestedVersion) location.replace('#/backtests')
    newRunButton.current?.focus()
  }
  // The runs ticked for a comparison. A result screen sends its own run here as the first of the two.
  const [picked, setPicked] = useState<string[]>([])
  const sentPick = params.get('pick')
  useEffect(() => {
    if (sentPick) setPicked([sentPick])
  }, [sentPick])
  const pick = (id: string, on: boolean) => setPicked((now) => (on ? [...now.filter((x) => x !== id), id].slice(0, 2) : now.filter((x) => x !== id)))

  const loadRuns = () => api<{ backtests: Run[] }>('GET', '/backtests').then((next) => setRuns(next.backtests))
  const load = () =>
    Promise.all([api<Catalog>('GET', '/strategies'), api<{ groups: Group[] }>('GET', '/watch-groups'), loadRuns()]).then(
      ([nextCatalog, nextGroups]) => {
        learnFields(nextCatalog.strategies)
        setCatalog(nextCatalog)
        setGroups(nextGroups.groups)
        setLoadError('')
        const today = todayKst()
        const yearAgo = new Date(Date.parse(today) - 365 * 86_400_000).toISOString().slice(0, 10)
        setForm((f) => ({
          ...f,
          // A strategy screen sends its version in the address, so the form starts from the version the investor was looking at.
          version: f.version || (nextCatalog.strategies.flatMap((x) => x.versions).find((v) => v.version_id === params.get('version'))?.version_id ?? nextCatalog.strategies[0]?.versions.at(-1)?.version_id ?? ''),
          group: f.group || (nextGroups.groups.find((g) => g.items.length)?.group_id ?? ''),
          start: f.start || yearAgo,
          end: f.end || today,
          budget: f.budget || String(nextCatalog.account.budget_krw),
          order: f.order || String(nextCatalog.account.max_order_krw),
          positions: f.positions || String(nextCatalog.account.max_positions),
        }))
      },
      (reason) => setLoadError(explain(reason)),
    )
  useEffect(() => {
    load()
  }, [])
  useEffect(() => {
    setDetail(null)
    setRunError('')
    if (runId) api<Run>('GET', '/backtests/' + runId).then(setDetail, (reason) => setRunError(explain(reason)))
  }, [runId])
  // A run takes about a minute. The list and the open run are read again every two seconds until it ends.
  const active = runs?.some((r) => r.status === 'queued' || r.status === 'running')
  useEffect(() => {
    if (!active) return
    const timer = setInterval(async () => {
      await loadRuns().catch(() => undefined)
      if (runId) api<Run>('GET', '/backtests/' + runId).then(setDetail, () => undefined)
    }, 2000)
    return () => clearInterval(timer)
  }, [active, runId])

  const set = (name: keyof typeof form) => (event: { target: { value: string } }) => (setForm({ ...form, [name]: event.target.value }), setError(null))
  // A number is shown with commas and kept without them.
  const setNumber = (name: keyof typeof form) => (event: { target: { value: string } }) => (setForm({ ...form, [name]: ungrouped(event.target.value) }), setError(null))
  async function submit(event: FormEvent) {
    event.preventDefault()
    if (sending || active) return
    const fail = (field: string, text: string) => {
      const input = firstInvalid.current?.elements.namedItem(field) as HTMLElement | null
      if (input && accountLimits.current?.contains(input)) accountLimits.current.open = true
      setError({ field, text })
      input?.focus()
    }
    if (!form.group) return fail('group', '대상 종목을 고르세요. 종목이 있는 그룹이어야 합니다.')
    if (!form.start || !form.end || form.start > form.end) return fail('start', '시작일이 종료일보다 늦을 수 없습니다.')
    if (form.end > todayKst()) return fail('end', '종료일은 오늘까지 고를 수 있습니다.')
    for (const [field, label] of [
      ['budget', '예산'],
      ['order', '주문 한 건의 최대 금액'],
      ['positions', '동시 보유 종목 수'],
    ] as const)
      if (!(Number(form[field]) > 0)) return fail(field, label + '은 0보다 큰 숫자로 입력하세요.')
    setSending(true)
    try {
      const run = await api<Run>('POST', '/backtests', {
        version_id: form.version,
        start_date: form.start,
        end_date: form.end,
        universe: form.group === 'watch_all' || form.group === 'bars_all' ? { kind: form.group } : { kind: 'watch_group', group_id: form.group },
        supply_filter: form.supply,
        purpose: form.purpose,
        account: {
          budget_krw: Number(form.budget),
          max_order_krw: Number(form.order),
          max_positions: Number(form.positions),
        },
      })
      await loadRuns()
      location.hash = '#/backtests?run=' + run.run_id
    } catch (reason) {
      setError({
        field: reason instanceof ApiError && reason.field ? reason.field : 'form',
        text: explain(reason),
      })
    }
    setSending(false)
  }
  const strategyOf = (versionId: string) => catalog?.strategies.find((s) => s.versions.some((v) => v.version_id === versionId))
  function openVersion() {
    const from = strategyOf(form.version)?.versions.find((v) => v.version_id === form.version)
    if (!from) return
    // A version made before a number existed has no value for it. Such a number starts at 0, which is what the rules assume.
    const fields = groupsOf(strategyOf(form.version)?.key).flatMap((g) => g.fields)
    setDraft({ ...Object.fromEntries(fields.filter((f) => f.zero).map((f) => [f.key, '0'])), ...Object.fromEntries(Object.entries(from.params).map(([key, value]) => [key, String(value)])) })
    setNote('')
    setDraftError(null)
    versionDialog.current?.showModal()
  }
  async function saveVersion(event: FormEvent) {
    event.preventDefault()
    const fail = (field: string, text: string) => (setDraftError({ field, text }), (versionDialog.current?.querySelector('[name="' + field + '"]') as HTMLElement | null)?.focus())
    for (const field of groupsOf(strategyOf(form.version)?.key).flatMap((g) => g.fields)) {
      const value = (draft[field.key] ?? '').trim()
      if (field.kind === 'time' ? !/^(09|1[0-5]):[0-5]\d$/.test(value) : field.kind !== 'basis' && !(value !== '' && (field.zero ? Number(value) >= 0 : Number(value) > 0)))
        return fail(field.key, field.kind === 'time' ? field.label + '은 09:00부터 15:30 사이의 시:분으로 입력하세요.' : field.label + (field.zero ? '에 0 이상의 숫자를 입력하세요.' : '에 0보다 큰 숫자를 입력하세요.'))
    }
    const strategy = strategyOf(form.version)!
    try {
      const params = Object.fromEntries(groupsOf(strategyOf(form.version)?.key).flatMap((g) => g.fields).map((f) => [f.key, f.kind ? draft[f.key].trim() : Number(draft[f.key])]))
      const version = await api<Version>('POST', '/strategies/' + strategy.strategy_id + '/versions', { params, note })
      setCatalog(await api<Catalog>('GET', '/strategies'))
      setForm((f) => ({ ...f, version: version.version_id }))
      setMade(strategy.name + ' v' + version.version_no + '을 만들었습니다. 이 버전으로 백테스트를 실행할 수 있습니다.')
      versionDialog.current?.close()
    } catch (reason) {
      const code = reason instanceof ApiError ? reason.code : ''
      setDraftError({
        field: 'form',
        text: code === 'version_exists' ? '같은 값의 버전이 이미 있습니다. v' + (reason as ApiError).detail + '을 고르세요.' : code === 'invalid_params' ? '값의 범위를 다시 확인하세요. 하한은 상한보다 클 수 없습니다.' : explain(reason),
      })
    }
  }
  const problem = (...fields: string[]) =>
    error && fields.includes(error.field) ? (
      <p id={error.field + '-error'} className="field-error" role="alert">
        {error.text}
      </p>
    ) : null
  const invalid = (field: string) => ({
    'aria-invalid': error?.field === field || undefined,
    'aria-describedby': error?.field === field ? field + '-error' : undefined,
  })
  const versions =
    catalog?.strategies.flatMap((s) =>
      s.versions.map((v) => ({
        ...v,
        // A day trade is the usual case and goes unmarked here. The strategy list shows the style of every version.
        label: s.name + ' v' + v.version_no + (Number(v.params.hold_days ?? 0) > 0 ? ' ' + styleOf(v.params) : '') + ' (' + statusNames[v.status] + ')',
      })),
    ) ?? []

  return (
    <Frame screen="backtests" title="백테스트" params={params} caption="">
      {loadError && (
        <section className="card">
          <div className="empty-state">
            <p role="alert">{loadError}</p>
            <button type="button" onClick={load}>
              다시 시도
            </button>
          </div>
        </section>
      )}
      {!catalog && !loadError && (
        <section className="card">
          <p className="muted">백테스트를 불러오는 중입니다.</p>
        </section>
      )}
      {runId && runError && (
        <section className="card">
          <div className="empty-state">
            <p role="alert">{runError}</p>
            <a className="text-link" href="#/backtests">
              실행 기록
            </a>
          </div>
        </section>
      )}
      {catalog && detail && runId && <RunDetail run={detail} />}
      {catalog && !runId && compare && <RunCompare ids={compare.split(',')} />}
      {catalog && !runId && !compare && (
        <>
          <dialog ref={runDialog} className="sheet bt-run-sheet" aria-labelledby="backtest-new"
            onCancel={event => { event.preventDefault(); closeRunDialog() }}>
            <div className="sheet-head"><h2 id="backtest-new">새 백테스트</h2>
              <button type="button" disabled={sending} onClick={closeRunDialog}>닫기</button>
            </div>
            <div className="sheet-body">
              <form ref={firstInvalid} className="backtest-form" onSubmit={submit} noValidate>
                {/* A new version starts from the chosen one, so its button sits beside the choice. */}
                <div className="with-action">
                  <label>
                    전략 버전
                    <select name="version" value={form.version} onChange={(event) => (set('version')(event), setMade(''))}>
                      {versions.map((v) => (
                        <option key={v.version_id} value={v.version_id}>
                          {v.label}
                        </option>
                      ))}
                    </select>
                  </label>
                  <button type="button" className="icon-button" aria-label="새 버전" title="새 버전" onClick={openVersion}>
                    <Icon name="plus" />
                  </button>
                </div>
                <label>
                  대상 종목
                  <select name="group" value={form.group} onChange={set('group')} {...invalid('group')}>
                    {!form.group && <option value="">그룹 없음</option>}
                    {/* Two wide lists the server makes: every stock of the watch groups, and every stock that has minute bars. */}
                    <optgroup label="넓은 대상">
                      <option value="bars_all" disabled={!catalog?.bar_symbol_count}>
                        분봉이 있는 전체 종목 ({(catalog?.bar_symbol_count ?? 0).toLocaleString('ko-KR')}종목)
                      </option>
                      <option value="watch_all" disabled={!watched}>
                        관심종목 전체 ({watched}종목)
                      </option>
                    </optgroup>
                    <optgroup label="관심 그룹">
                      {groups.map((g) => (
                        <option key={g.group_id} value={g.group_id} disabled={!g.items.length}>
                          {g.name} ({g.items.length}종목)
                        </option>
                      ))}
                    </optgroup>
                  </select>
                </label>
                <label>
                  시작일
                  <input name="start" type="date" value={form.start} max={form.end || undefined} onChange={set('start')} {...invalid('start')} />
                </label>
                <label>
                  종료일
                  <input name="end" type="date" value={form.end} max={todayKst()} onChange={set('end')} {...invalid('end')} />
                </label>
                <label>
                  용도
                  <select name="purpose" value={form.purpose} onChange={set('purpose')}>
                    <option value="research">연구 (판정만 확인)</option>
                    <option value="formal">정식 검증 (판정을 버전에 기록)</option>
                  </select>
                </label>
                <label className="check">
                  <input type="checkbox" checked={form.supply} onChange={(event) => setForm({ ...form, supply: event.target.checked })} />
                  <span>외국인과 기관이 모두 산 날의 종목만</span>
                  {catalog.supply_filter_from && (
                    <small>
                      수급 기록 {catalog.supply_filter_from.replaceAll('-', '.')}부터 {catalog.supply_filter_to?.replaceAll('-', '.')}까지
                    </small>
                  )}
                </label>
                <details ref={accountLimits} className="bt-account-limits">
                  <summary>자금과 보유 한도 <small>예산 {won(Number(form.budget))}</small></summary>
                  <div className="bt-limits-fields">
                    <label>
                      예산 (원)
                      <input name="budget" type="text" inputMode="numeric" value={grouped(form.budget)} onChange={setNumber('budget')} {...invalid('budget')} />
                    </label>
                    <label>
                      주문 한 건의 최대 금액 (원)
                      <input name="order" type="text" inputMode="numeric" value={grouped(form.order)} onChange={setNumber('order')} {...invalid('order')} />
                    </label>
                    <label>
                      동시 보유 종목 수
                      <input name="positions" type="text" inputMode="numeric" value={grouped(form.positions)} onChange={setNumber('positions')} {...invalid('positions')} />
                    </label>
                  </div>
                </details>
                {made && (
                  <p className="backtest-made" role="status">
                    {made}
                  </p>
                )}
                <div className="backtest-submit">
                  {problem('group', 'start', 'end', 'budget', 'order', 'positions', 'form', 'universe', 'account', 'end_date', 'version_id')}
                  <button type="submit" className="primary" disabled={sending || !!active}>
                    {sending ? '실행 요청 중' : active ? '실행 중인 백테스트가 있습니다' : '백테스트 실행'}
                  </button>
                </div>
              </form>
            </div>
          </dialog>
          <section className="card bt-history" aria-labelledby="backtest-runs">
            {/* Keep compare and new-run actions in one right-aligned header cluster so the toolbar stays single-row. */}
            <div className="bt-history-heading">
              <div className="bt-history-title">
                <h2 id="backtest-runs">실행 기록 <small>{runs?.length ?? 0}건</small></h2>
                {!!runs?.length && (
                  <span className="bt-compare-hint muted" aria-live="polite">
                    {picked.length === 2 ? '비교할 실행 2건을 골랐습니다.' : picked.length === 1 ? '비교할 실행을 1건 더 고르세요.' : '끝난 실행 2건을 골라 비교합니다.'}
                  </span>
                )}
              </div>
              <div className="bt-history-actions">
                {!!runs?.length && (
                  <button type="button" disabled={picked.length !== 2} onClick={() => (location.hash = '#/backtests?compare=' + [...picked].sort((a, b) => Number(a) - Number(b)).join(','))}>
                    두 실행 비교
                  </button>
                )}
                <button type="button" className="primary" ref={newRunButton} aria-haspopup="dialog" onClick={openRunDialog}>새 백테스트</button>
              </div>
            </div>
            {runs?.length ? (
              <DataTable
                grid
                title={1}
                label="백테스트 실행 기록"
                columns={[{ label: '비교' }, { label: '실행' }, { label: '실행일', detail: true }, { label: '대상', detail: true }, { label: '기간', detail: true }, { label: '거래', numeric: true, detail: true }, { label: '수익률', numeric: true }, { label: '최대 낙폭', numeric: true }, { label: '손익비', numeric: true, detail: true }, { label: '판정', end: true }]}
                rows={runs.map((run) => {
                  const href = '#/backtests?run=' + run.run_id
                  const on = picked.includes(run.run_id)
                  const target = universeName(run)
                  return {
                    key: run.run_id,
                    href,
                    tone: on ? ('saved' as const) : undefined,
                    cells: [
                      // Only a finished run has numbers to compare. A third run can not be ticked until one of the two is given up.
                      run.status === 'succeeded' ? (
                        <label className="pick-run" title={!on && picked.length === 2 ? '두 건까지 고를 수 있습니다. 고른 실행을 먼저 해제하세요.' : undefined}>
                          <input type="checkbox" checked={on} disabled={!on && picked.length === 2} aria-label={run.strategy_name + ' v' + run.version_no + ' ' + run.run_id + '번 실행을 비교에 넣기'} onChange={(event) => pick(run.run_id, event.target.checked)} />
                        </label>
                      ) : (
                        ''
                      ),
                      <span className="bt-run-cell">
                        <a className="text-link" href={href} aria-label={'백테스트 ' + run.run_id + '번 결과'} title={run.run_id + '번 ' + run.strategy_name + ' v' + run.version_no}>
                          <span className="bt-run-number">{run.run_id}번</span>{' '}
                          <span className="bt-run-name">{run.strategy_name}</span>{' '}
                          <span className="bt-run-ver">v{run.version_no}</span>
                        </a>
                        <small className="bt-run-purpose">{purposeNames[run.purpose]}</small>
                      </span>,
                      stamp(run.created_at).slice(0, 10),
                      <span className="bt-universe" title={target}>{target}</span>,
                      run.start_date.replaceAll('-', '.') + ' ~ ' + run.end_date.replaceAll('-', '.'),
                      run.metrics ? run.metrics.trades.toLocaleString('ko-KR') + '건' : none,
                      run.metrics?.return_pct == null ? none : <span className={tone(run.metrics.return_pct)}>{percent(run.metrics.return_pct)}</span>,
                      run.metrics?.trades && run.metrics.max_drawdown_pct != null ? run.metrics.max_drawdown_pct + '%' : none,
                      run.metrics?.trades ? factorText(run.metrics.profit_factor, run.metrics.net_pnl_krw) : none,
                      verdictBadge(run),
                    ],
                  }
                })}
              />
            ) : (
              <div className="empty-state">
                <p>아직 실행한 백테스트가 없습니다.</p>
              </div>
            )}
          </section>
        </>
      )}
      <dialog ref={versionDialog} className="version-dialog" aria-labelledby="version-title">
        <h2 id="version-title">새 전략 버전</h2>
        <p className="muted">고른 버전의 값에서 시작합니다. 값을 바꿔 저장하면 새 버전이 생기고, 기존 버전과 그 백테스트는 그대로 남습니다.</p>
        <form noValidate onSubmit={saveVersion}>
          {groupsOf(strategyOf(form.version)?.key).map((group) => (
            <fieldset key={group.title}>
              <legend>{group.title}</legend>
              {group.fields.map((field) => (
                // The help is beside the label, not inside it, so it is not read as part of the field's name.
                <div className="version-field" key={field.key}>
                  <label>
                    {field.label}
                    {field.kind === 'basis' ? (
                      <select
                        name={field.key} aria-describedby={field.help ? 'help-' + field.key : undefined}
                        value={draft[field.key] ?? 'day'}
                        onChange={(event) => (
                          setDraft({
                            ...draft,
                            [field.key]: field.kind === 'time' ? event.target.value : ungrouped(event.target.value),
                          }),
                          setDraftError(null)
                        )}
                      >
                        {Object.entries(basisNames).map(([value, text]) => (
                          <option key={value} value={value}>
                            {text}
                          </option>
                        ))}
                      </select>
                    ) : (
                      <input
                        name={field.key}
                        type="text"
                        inputMode={field.kind === 'time' ? 'text' : 'decimal'}
                        placeholder={field.kind === 'time' ? '14:30' : undefined}
                        value={field.kind === 'time' ? (draft[field.key] ?? '') : grouped(draft[field.key])}
                        aria-invalid={draftError?.field === field.key || undefined}
                        aria-describedby={[draftError?.field === field.key ? 'version-error' : '', field.help ? 'help-' + field.key : ''].join(' ').trim() || undefined}
                        onChange={(event) => (
                          setDraft({
                            ...draft,
                            [field.key]: field.kind === 'time' ? event.target.value : ungrouped(event.target.value),
                          }),
                          setDraftError(null)
                        )}
                      />
                    )}
                  </label>
                  {field.help && <small id={'help-' + field.key}>{field.help}</small>}
                </div>
              ))}
            </fieldset>
          ))}
          <label className="version-note">
            메모 <span className="optional">(선택)</span>
            <input type="text" maxLength={200} value={note} placeholder="예: 추적 폭을 넓힘" onChange={(event) => setNote(event.target.value)} />
          </label>
          {draftError && (
            <p id="version-error" className="field-error" role="alert">
              {draftError.text}
            </p>
          )}
          <div className="work-actions">
            <button type="button" onClick={() => versionDialog.current?.close()}>
              취소
            </button>
            <button className="primary">새 버전 만들기</button>
          </div>
        </form>
      </dialog>
    </Frame>
  )
}

function RunDetail({ run }: { run: Run }) {
  const m = run.metrics
  const skipped = Object.entries(m?.skipped ?? {})
  return (
    <>
      <section className="card backtest-result" aria-labelledby="backtest-result">
        <div className="list-head">
          <a className="head-link" href="#/backtests">
            실행 기록
          </a>
          <h2 id="backtest-result">
            {run.strategy_name} v{run.version_no} <small>{purposeNames[run.purpose]}</small>
          </h2>
          {verdictBadge(run)}
          {run.status === 'succeeded' && (
            <a className="button-link" href={'#/backtests?pick=' + run.run_id}>
              다른 실행과 비교
            </a>
          )}
        </div>
        <p className="bt-period">{universeName(run)} / {dotted(run.start_date)} ~ {dotted(run.end_date)}</p>
        {run.status === 'failed' && <p role="alert">백테스트를 끝내지 못했습니다. {run.error}</p>}
        {(run.status === 'queued' || run.status === 'running') && <p role="status">분봉을 읽어 계산하는 중입니다. {run.progress_pct}%</p>}
        {m && m.trades > 0 && (
          <dl className="backtest-metrics">
            <div>
              <dt>수익률</dt>
              <dd className={tone(m.return_pct)}>{percent(m.return_pct)}</dd>
            </div>
            <div><dt>최대 낙폭</dt><dd>{m.max_drawdown_pct == null ? none : m.max_drawdown_pct + '%'}</dd></div>
            <div><dt>평균 손실</dt><dd title="손실 거래 한 건당 평균 손실">{m.avg_loss_krw == null ? none : won(Math.round(m.avg_loss_krw))}</dd></div>
            <div>
              <dt>순손익</dt>
              <dd className={tone(m.net_pnl_krw)}>{m.net_pnl_krw == null ? none : (m.net_pnl_krw > 0 ? '+' : '') + won(m.net_pnl_krw)}</dd>
            </div>
            <div>
              <dt>거래</dt>
              <dd>{m.trades.toLocaleString('ko-KR')}건</dd>
            </div>
            <div>
              <dt>승률</dt>
              <dd>{m.win_rate_pct == null ? none : m.win_rate_pct + '%'}</dd>
            </div>
            <div>
              <dt>손익비</dt>
              <dd title="이익 합계 ÷ 손실 합계">{factorText(m.profit_factor, m.net_pnl_krw)}</dd>
            </div>
            <div>
              <dt>평균 손익비</dt>
              <dd title="평균 이익 ÷ 평균 손실">{payoffText(m.avg_win_krw, m.avg_loss_krw)}</dd>
            </div>
          </dl>
        )}
        {m && m.trades === 0 && <p>이 기간에 조건을 충족한 거래가 없습니다.</p>}
        <details className="version-values bt-method">
          <summary>실행 조건과 버전의 값</summary>
          {run.created_at && <p>실행일 {stamp(run.created_at)}</p>}
          <p>예산 {won(run.account.budget_krw)} / 주문 한 건 최대 {won(run.account.max_order_krw)} / 동시 보유 {run.account.max_positions}종목</p>
          <p>수급 조건 {run.supply_filter ? '외국인과 기관이 모두 산 날만' : '쓰지 않음'}</p>
          <dl>
            {groupsOf(run.strategy_key).flatMap((g) => g.fields).filter(f => run.params?.[f.key] != null).map((f) => (
                <div key={f.key}>
                  <dt>{f.label}</dt>
                  <dd>{paramText(f.key, run.params![f.key])}</dd>
                </div>
              ))}
          </dl>
        </details>
        {skipped.length > 0 && <p className="muted">신호가 났지만 거래하지 않은 경우: {skipped.map(([reason, count]) => (skipNames[reason] ?? reason) + ' ' + count + '건').join(', ')}</p>}
      </section>
      {run.verdict_detail && (
        <section className="card" aria-labelledby="backtest-verdict">
          <h2 id="backtest-verdict">자동매매 기준</h2>
          <DataTable
            grid
            label="자동매매 기준과 측정값"
            columns={[{ label: '기준' }, { label: '요구', numeric: true }, { label: '측정', numeric: true }, { label: '결과', end: true }]}
            rows={run.verdict_detail.map((row) => ({
              key: row.name,
              cells: [criterionNames[row.name]?.[0] ?? row.name, row.required + (criterionNames[row.name]?.[1] ?? ''), row.measured ?? '없음', <Badge tone={row.passed ? 'ok' : 'bad'}>{row.passed ? '충족' : '미달'}</Badge>],
            }))}
          />
        </section>
      )}
      {run.trades && run.trades.length > 0 && (
        <section className="card" aria-labelledby="backtest-trades">
          <h2 id="backtest-trades">
            거래 <small>{run.trades.length}건</small>
          </h2>
          <DataTable
            grid
            label="백테스트 거래"
            columns={[
              { label: '종목' },
              { label: '날짜', detail: true },
              { label: '진입', detail: true },
              { label: '청산', detail: true },
              { label: '수량', numeric: true, detail: true },
              { label: '손익', numeric: true },
              { label: '수익률', numeric: true },
              { label: '청산 사유', end: true },
            ]}
            rows={run.trades.map((t) => ({
              key: String(t.seq),
              cells: [
                <>
                  <strong>{t.name}</strong> <small>{t.symbol}</small>
                </>,
                t.trade_date.replaceAll('-', '.'),
                t.entry_at + ' ' + won(Math.round(t.entry_price_krw)),
                (t.exit_date && t.exit_date !== t.trade_date ? t.exit_date.slice(5).replace('-', '.') + ' ' : '') + t.exit_at + ' ' + won(Math.round(t.exit_price_krw)),
                t.qty + '주',
                <span className={tone(t.net_pnl_krw)}>{(t.net_pnl_krw > 0 ? '+' : '') + won(Math.round(t.net_pnl_krw))}</span>,
                <span className={tone(t.return_pct)}>{percent(Number(t.return_pct))}</span>,
                reasonNames[t.exit_reason],
              ],
            }))}
          />
        </section>
      )}
    </>
  )
}

// One line of a comparison: what it is, the value of each run as it is shown, and for two numbers how far apart they are.
interface CompareRow {
  group: string
  label: string
  a?: string
  b?: string
  // B minus A, already written with its sign and unit. Only for two numbers that differ.
  delta?: string
}
const signedText = (value: number, digits: number, unit: string) => (value > 0 ? '+' : '') + (digits ? value.toFixed(digits) : Math.round(value).toLocaleString('ko-KR')) + unit
// A line of two numbers. `digits` is how many decimals the difference keeps, `unit` what follows it.
function numberRow(group: string, label: string, a: number | null | undefined, b: number | null | undefined, show: (value: number) => string, digits: number, unit: string): CompareRow {
  const both = a != null && b != null
  return { group, label, a: a == null ? undefined : show(a), b: b == null ? undefined : show(b), delta: both && a !== b ? signedText(b - a, digits, unit) : undefined }
}
const textRow = (group: string, label: string, a: string | undefined, b: string | undefined): CompareRow => ({ group, label, a, b })
const differs = (row: CompareRow) => row.a !== row.b
const dotted = (day: string) => day.replaceAll('-', '.')

// The lines of two runs: what each made, what each was run with, and the numbers of each version.
function compareRows(a: Run, b: Run): { metrics: CompareRow[]; settings: CompareRow[] } {
  const [ma, mb] = [a.metrics, b.metrics]
  const verdict = (run: Run) => (run.verdict === 'passed' ? '통과' : run.verdict === 'failed' ? '미달' : undefined)
  const metrics = [
    textRow('', '판정', verdict(a), verdict(b)),
    numberRow('', '수익률', ma?.return_pct, mb?.return_pct, percent, 2, '%p'),
    numberRow('', '최대 낙폭', ma?.max_drawdown_pct, mb?.max_drawdown_pct, (v) => v + '%', 2, '%p'),
    numberRow('', '평균 손실', ma?.avg_loss_krw, mb?.avg_loss_krw, v => won(Math.round(v)), 0, '원'),
    numberRow('', '순손익', ma?.net_pnl_krw, mb?.net_pnl_krw, (v) => won(Math.round(v)), 0, '원'),
    numberRow('', '거래', ma?.trades, mb?.trades, (v) => v + '건', 0, '건'),
    numberRow('', '승률', ma?.win_rate_pct, mb?.win_rate_pct, (v) => v + '%', 2, '%p'),
    numberRow('', '손익비', ma?.profit_factor, mb?.profit_factor, (v) => v.toFixed(2), 2, ''),
  ]
  const settings = [
    textRow('실행 조건', '전략', a.strategy_name, b.strategy_name),
    textRow('실행 조건', '버전', 'v' + a.version_no, 'v' + b.version_no),
    textRow('실행 조건', '용도', purposeNames[a.purpose], purposeNames[b.purpose]),
    textRow('실행 조건', '시작일', dotted(a.start_date), dotted(b.start_date)),
    textRow('실행 조건', '종료일', dotted(a.end_date), dotted(b.end_date)),
    textRow('실행 조건', '대상', universeName(a), universeName(b)),
    textRow('실행 조건', '수급 조건', a.supply_filter ? '외국인과 기관이 산 날만' : '쓰지 않음', b.supply_filter ? '외국인과 기관이 산 날만' : '쓰지 않음'),
    numberRow('실행 조건', '예산', a.account.budget_krw, b.account.budget_krw, won, 0, '원'),
    numberRow('실행 조건', '주문 한 건의 최대 금액', a.account.max_order_krw, b.account.max_order_krw, won, 0, '원'),
    numberRow('실행 조건', '동시 보유 종목 수', a.account.max_positions, b.account.max_positions, (v) => v + '종목', 0, '종목'),
    ...Object.keys(criterionNames)
      .filter((key) => a.criteria?.[key] != null || b.criteria?.[key] != null)
      .map((key) => numberRow('통과 기준', criterionNames[key][0], a.criteria?.[key], b.criteria?.[key], (v) => v + criterionNames[key][1], 2, '')),
  ]
  // The numbers of the versions. Two strategies have different entry numbers, so a number one of them lacks is shown as missing.
  const seen = new Set<string>()
  for (const group of [...groupsOf(a.strategy_key), ...groupsOf(b.strategy_key)])
    for (const field of group.fields) {
      const [va, vb] = [a.params?.[field.key], b.params?.[field.key]]
      if (seen.has(field.key) || (va === undefined && vb === undefined)) continue
      seen.add(field.key)
      settings.push(
        typeof va === 'number' && typeof vb === 'number'
          ? numberRow(group.title, field.label, va, vb, String, Number.isInteger(va) && Number.isInteger(vb) ? 0 : 2, '')
          : textRow(group.title, field.label, va === undefined ? undefined : paramText(field.key, va), vb === undefined ? undefined : paramText(field.key, vb)),
      )
    }
  return { metrics, settings }
}

// Two finished runs side by side. A is the one run first, so a difference reads as what changed from the earlier run to the later.
function RunCompare({ ids }: { ids: string[] }) {
  const [runs, setRuns] = useState<Run[] | null>(null)
  const [error, setError] = useState('')
  const [onlyDiff, setOnlyDiff] = useState(false)
  const key = ids.join(',')
  useEffect(() => {
    setRuns(null)
    setError('')
    if (ids.length !== 2 || ids[0] === ids[1] || !ids.every((id) => /^\d+$/.test(id))) return setError('비교할 실행 2건을 실행 기록에서 고르세요.')
    Promise.all(ids.map((id) => api<Run>('GET', '/backtests/' + id))).then(
      (found) => (found.every((r) => r.status === 'succeeded') ? setRuns([...found].sort((x, y) => Number(x.run_id) - Number(y.run_id))) : setError('끝난 실행만 비교할 수 있습니다. 실행이 끝난 뒤 다시 고르세요.')),
      (reason) => setError(explain(reason)),
    )
  }, [key])
  if (error)
    return (
      <section className="card">
        <div className="empty-state">
          <p role="alert">{error}</p>
          <a className="text-link" href="#/backtests">
            실행 기록
          </a>
        </div>
      </section>
    )
  if (!runs)
    return (
      <section className="card">
        <p className="muted">두 실행을 불러오는 중입니다.</p>
      </section>
    )
  const [a, b] = runs
  const { metrics, settings } = compareRows(a, b)
  const changed = settings.filter(differs).length
  const columns = (grouped: boolean) => [...(grouped ? [{ label: '구분', detail: true }] : []), { label: '항목' }, { label: 'A', numeric: true }, { label: 'B', numeric: true },
    // The long list has long names. A phone gives the width to the name and both values there, and marks a difference by the row and the bold value.
    { label: '차이', numeric: true, detail: grouped },
  ]
  const cells = (row: CompareRow, grouped: boolean) => [
    ...(grouped ? [row.group] : []),
    row.label,
    row.a ?? none,
    // The value that changed is bold, so a difference does not rest on the row's colour alone.
    row.b === undefined ? none : differs(row) ? <strong>{row.b}</strong> : row.b,
    differs(row) ? (row.delta ?? <Badge tone="none">다름</Badge>) : <span className="muted">같음</span>,
  ]
  const which = (run: Run, letter: string) => (
    <div>
      <dt>{letter}</dt>
      <dd>
        <a className="text-link" href={'#/backtests?run=' + run.run_id} aria-label={letter + ' 실행 결과: ' + run.strategy_name + ' v' + run.version_no}>
          {run.strategy_name} v{run.version_no}
        </a>
        <small>
          {purposeNames[run.purpose]}, {stamp(run.created_at).slice(0, 10)} 실행
        </small>
        {verdictBadge(run)}
      </dd>
    </div>
  )
  return (
    <>
      <section className="card backtest-compare" aria-labelledby="compare-title">
        <div className="list-head">
          <a className="head-link" href="#/backtests">
            실행 기록
          </a>
          <h2 id="compare-title">백테스트 비교</h2>
        </div>
        <dl className="compare-runs">
          {which(a, 'A')}
          {which(b, 'B')}
        </dl>
        <p className="muted">A가 먼저 실행한 것입니다. 차이는 B의 값에서 A의 값을 뺀 것입니다.</p>
      </section>
      <section className="card compare-table" aria-labelledby="compare-metrics">
        <h2 id="compare-metrics">지표</h2>
        <DataTable grid label="두 실행의 지표" columns={columns(false)} rows={metrics.map((row) => ({ key: row.label, tone: differs(row) ? ('diff' as const) : undefined, cells: cells(row, false) }))} />
      </section>
      <section className="card compare-table compare-settings" aria-labelledby="compare-settings">
        <FilterBar
          title="항목 조회"
          label="보이는 항목"
          value={onlyDiff ? 'diff' : 'all'}
          options={[['all', '전체 ' + settings.length + '개'], ['diff', '다른 항목 ' + changed + '개']]}
          onApply={(next) => setOnlyDiff(next === 'diff')}
        />
        <div className="list-head">
          <h2 id="compare-settings">실행 조건과 버전의 값</h2>
          <small role="status">{(onlyDiff ? changed : settings.length) + '개'}</small>
        </div>
        {onlyDiff && changed === 0 ? (
          <div className="empty-state">
            <p>두 실행의 조건과 버전의 값이 모두 같습니다.</p>
          </div>
        ) : (
          <DataTable
            grid
            title={1}
            label="두 실행의 조건과 버전의 값"
            columns={columns(true)}
            rows={settings.filter((row) => !onlyDiff || differs(row)).map((row) => ({ key: row.group + row.label, tone: differs(row) ? ('diff' as const) : undefined, cells: cells(row, true) }))}
          />
        )}
      </section>
    </>
  )
}
