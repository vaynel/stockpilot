import { useEffect, useId, useRef, useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import { won } from '../orders'
import { Badge, DataTable, none } from '../strategy/Table'
import { Frame } from '../workspace/Frame'
import { backLink, onward } from '../workspace/nav'
import { api, explain, kst } from './api'
import { FilterBar } from './FilterBar'
import { NoteCard } from './Notes'
import { closeNames, detailText, eventNames, stateNames } from './Trading'

// One plan is one attempt of a strategy at one stock on one day. The screens call it a round.
interface PlanRow {
  plan_id: string
  trade_date: string
  account_alias: string
  symbol: string
  name: string
  strategy_name: string | null
  version_no: number | null
  state: keyof typeof stateNames
  close_reason: string | null
  signal_at: string | null
  entry_qty: number
  bought_krw: number
  sold_krw: number
  pnl_krw: number | null
}
interface PlanRecord extends PlanRow {
  budget_krw: number
  line_price_krw: number | null
  candidate_line_krw: number | null
  chase_limit_krw: number | null
  atr_pct: number | null
  stop_pct: number
  trail_pct: number
  exit_time: string
  close_stop_sell_pct?: number | null
  hold_days: number
  avg_entry_krw: number | null
  avg_exit_krw: number | null
  signal_price_krw: number | null
  skip_reason: string | null
  created_at: string
  events: { at: string; kind: string; detail: Record<string, unknown> | null }[]
  orders: { intent_id: string; purpose: string; qty: number; filled_qty: number; status: string; order_id: string | null }[]
}
interface Replay {
  ready: boolean
  missing: string | null
  traded: boolean
  skipped: Record<string, number>
  rows: { label: string; actual: string; replayed: string; verdict: 'same' | 'different' | 'info' }[]
  first_difference: string | null
}

const day = (date: string) => date.slice(5).replace('-', '.')
const money = (value: number | null) => (value === null ? none : won(Math.round(Number(value))))
const signed = (value: number) => (value > 0 ? '+' : value < 0 ? '-' : '') + won(Math.abs(Math.round(value)))
const strategyOf = (p: PlanRow) => (p.strategy_name ? p.strategy_name + ' v' + p.version_no : '직접 만든 계획')
const titleOf = (p: PlanRow) => p.name + ', ' + day(p.trade_date) + ' 회차'
// Names this screen needs beyond the shared ones. `expired` also covers an entry withdrawn or never found at the broker,
// so it does not say that no signal came. `time_1520` is the daytrade engine's own time exit.
const ownCloseNames: Record<string, string> = { expired: '진입 없이 마감', time_1520: '시간 청산' }
const closeName = (reason: string | null) => ownCloseNames[reason ?? ''] ?? closeNames[reason ?? ''] ?? '종료'
// What a result name means. Each sentence says only what the close code guarantees:
// the reason the order was sent, not the price it filled at. The profit column says whether it gained or lost.
const closeHelp: Record<string, string> = {
  expired: '산 수량 없이 진입 기회가 끝났습니다. 신호가 나지 않았거나, 진입 주문을 거두었거나, 증권사에서 주문을 찾지 못한 경우입니다.',
  unfilled: '진입 주문이 끝났지만 한 주도 체결되지 않았습니다. 취소와 주문 만료가 여기에 들어갑니다.',
  stop: '가격이 손절선에 닿아 낸 매도 주문으로 끝났습니다. 체결가에 따라 손익은 달라집니다.',
  trail: '산 뒤의 고점을 따라 올린 청산선에 닿아 낸 매도 주문으로 끝났습니다. 본전 보호와 수익 보전 단계도 여기에 들어갑니다.',
  time: '정한 청산 시각에 낸 매도 주문으로 끝났습니다.',
  time_1520: '실시간 단타의 15:20 일괄 청산 주문으로 끝났습니다.',
  close_stop: '종가 기준 마감 손절 규칙이 낸 매도 주문으로 끝났습니다.',
  manual: '전략의 청산 규칙이 아닌 일로 끝났습니다. 배정 삭제, 보호 규칙 해제, 계좌의 수량이 0이 된 경우 등입니다.',
  refused: '주문이 계좌 설정이나 한도에 막혀 회차가 끝났습니다.',
  chase: '신호 뒤 가격이 추격 상한보다 높아 사지 않았습니다.',
  size: '예산과 손절 폭, 주문 한도로 계산한 수량이 0주라 사지 않았습니다.',
}
// What became of a plan, in one word for the list. A closed round is grey whatever its end:
// a stop is not a success and not a fault either, and the profit column beside it carries the direction in colour.
function outcome(p: PlanRow) {
  if (p.state !== 'closed') return <Badge tone={p.state === 'waiting' ? 'none' : 'ok'}>{stateNames[p.state]}</Badge>
  return <Badge tone="none">{closeName(p.close_reason)}</Badge>
}
const reasonName = (text: string) => ownCloseNames[text] ?? closeNames[text] ?? text
const missingNames: Record<string, string> = { no_version: '직접 만든 계획이라 다시 돌릴 전략 버전이 없습니다.', no_bars: '그날의 분봉이 저장돼 있지 않습니다.' }
const maxPeriodDays = 92
const isoDate = (value: string | null) => (value && /^\d{4}-\d{2}-\d{2}$/.test(value) ? value : '')
const shiftDate = (base: string, deltaDays: number) => new Date(Date.parse(base + 'T00:00:00Z') + deltaDays * 86_400_000).toISOString().slice(0, 10)
const spanDays = (start: string, end: string) => Math.round((Date.parse(end + 'T00:00:00Z') - Date.parse(start + 'T00:00:00Z')) / 86_400_000)

function Facts({ items }: { items: [string, ReactNode][] }) {
  return (
    <dl className="work-facts">
      {items.map(([label, value]) => (
        <div key={label}>
          <dt>{label}</dt>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  )
}
function usePlan(params: URLSearchParams) {
  const id = params.get('run') ?? ''
  const [plan, setPlan] = useState<PlanRecord | null>(null)
  const [error, setError] = useState('')
  useEffect(() => {
    setPlan(null)
    setError('')
    // An answer for a round the screen has left must not replace the round it shows now.
    let current = true
    api<PlanRecord>('GET', '/trading/plans/' + encodeURIComponent(id)).then(
      (next) => current && setPlan(next),
      (reason) => current && setError(explain(reason)),
    )
    return () => {
      current = false
    }
  }, [id])
  return { id, plan, error }
}
function Missing({ screen, title, params, error }: { screen: string; title: string; params: URLSearchParams; error: string }) {
  return (
    <Frame screen={screen} title={title} params={params} caption="">
      <section className="card">
        {error ? (
          <>
            <p role="alert">{error}</p>
            <div className="work-actions">
              <a href="#/log">회차 실행 이력</a>
            </div>
          </>
        ) : (
          <p role="status">불러오는 중입니다.</p>
        )}
      </section>
    </Frame>
  )
}

// Every plan of the chosen days: what the strategy tried and what came of it.
export function PlanLog({ params }: { params: URLSearchParams }) {
  const today = kst(new Date().toISOString()).date
  const defaultStart = shiftDate(today, -6)
  // Support direct start/end date params, while keeping legacy ?days= links working.
  const rawStart = isoDate(params.get('start'))
  const rawEnd = isoDate(params.get('end'))
  const legacyDays = Number(params.get('days'))
  let end = rawEnd && rawEnd <= today ? rawEnd : today
  let start = rawStart || (Number.isInteger(legacyDays) && legacyDays >= 1 && legacyDays <= maxPeriodDays ? shiftDate(end, -(legacyDays - 1)) : defaultStart)
  if (start > end) start = end
  if (spanDays(start, end) > maxPeriodDays) start = shiftDate(end, -maxPeriodDays)
  const range = { start, end }
  const [draft, setDraft] = useState(range)
  const [rangeError, setRangeError] = useState('')
  const startInput = useRef<HTMLInputElement>(null)
  const endInput = useRef<HTMLInputElement>(null)
  const errorId = useId()
  useEffect(() => {
    setDraft({ start, end })
    setRangeError('')
  }, [start, end])
  const [plans, setPlans] = useState<PlanRow[] | null>(null)
  const [error, setError] = useState('')
  useEffect(() => {
    setPlans(null)
    let current = true
    api<{ plans: PlanRow[] }>('GET', '/trading/plans?start=' + start + '&end=' + end).then(
      (r) => current && (setPlans(r.plans), setError('')),
      (reason) => current && (setPlans([]), setError(explain(reason))),
    )
    return () => {
      current = false
    }
  }, [start, end])
  const dirty = draft.start !== start || draft.end !== end
  const isDefaultRange = start === defaultStart && end === today
  function resetRange() {
    setDraft({ start: defaultStart, end: today })
    setRangeError('')
    const query = new URLSearchParams(params)
    query.delete('days')
    query.delete('start')
    query.delete('end')
    location.replace('#/log' + (query.size ? '?' + query : ''))
  }
  function applyRange(event: FormEvent) {
    event.preventDefault()
    if (!draft.start || !draft.end) {
      setRangeError('시작일과 종료일을 모두 선택하세요.')
      ;(draft.start ? endInput : startInput).current?.focus()
      return
    }
    if (draft.start > draft.end) {
      setRangeError('종료일을 시작일과 같거나 이후로 선택하세요.')
      endInput.current?.focus()
      return
    }
    if (spanDays(draft.start, draft.end) > maxPeriodDays) {
      setRangeError('기간은 최대 ' + maxPeriodDays + '일까지 조회할 수 있습니다.')
      startInput.current?.focus()
      return
    }
    setRangeError('')
    const query = new URLSearchParams(params)
    query.delete('days')
    if (draft.start === defaultStart && draft.end === today) {
      query.delete('start')
      query.delete('end')
    } else {
      query.set('start', draft.start)
      query.set('end', draft.end)
    }
    location.replace('#/log' + (query.size ? '?' + query : ''))
  }
  const traded = (plans ?? []).filter((p) => p.entry_qty > 0).length
  // A column whose every value is empty says nothing, and "없음" down a signal column reads as trades without a signal.
  const anySignal = (plans ?? []).some((p) => p.signal_at)
  const results = [...new Set((plans ?? []).filter((p) => p.state === 'closed' && closeHelp[p.close_reason ?? '']).map((p) => p.close_reason!))]
  return (
    <Frame screen="log" title="회차 실행 이력" params={params} caption="">
      <section className="card" aria-labelledby="plan-log-title">
        <div className="section-head">
          <h2 id="plan-log-title">회차 조회</h2>
          <div className="query-actions">
            {dirty && (
              <button
                type="button"
                className="quiet"
                onClick={() => {
                  setDraft({ start, end })
                  setRangeError('')
                  endInput.current?.focus({ preventScroll: true })
                }}
              >
                변경 취소
              </button>
            )}
            <button type="button" className="quiet" onClick={resetRange}>
              조건 초기화
            </button>
          </div>
        </div>
        <form
          className="filter-form"
          aria-label="회차 조회"
          noValidate
          onSubmit={applyRange}
          onKeyDown={(event) => {
            if (event.key === 'Escape' && !event.nativeEvent.isComposing) {
              setDraft({ start, end })
              setRangeError('')
            }
          }}
        >
          <div className="filterbar date-range-filter">
            <label>
              시작일
              <input
                ref={startInput}
                type="date"
                max={today}
                value={draft.start}
                aria-invalid={!!rangeError}
                aria-describedby={rangeError ? errorId : undefined}
                onChange={(event) => (setDraft((prev) => ({ ...prev, start: event.target.value })), setRangeError(''))}
              />
            </label>
            <label>
              종료일
              <input
                ref={endInput}
                type="date"
                max={today}
                value={draft.end}
                aria-invalid={!!rangeError}
                aria-describedby={rangeError ? errorId : undefined}
                onChange={(event) => (setDraft((prev) => ({ ...prev, end: event.target.value })), setRangeError(''))}
              />
            </label>
            <button type="submit" className="primary">
              조회
            </button>
          </div>
          <p className="query-hint" role="status">
            {dirty ? (
              <>
                <strong>조회 전 변경 사항</strong> / 조회를 누르면 반영됩니다.
              </>
            ) : !isDefaultRange ? (
              '조회 조건 적용됨: ' + start.replaceAll('-', '.') + ' ~ ' + end.replaceAll('-', '.')
            ) : (
              ''
            )}
          </p>
          {rangeError && (
            <p id={errorId} className="date-error" role="alert">
              {rangeError}
            </p>
          )}
        </form>
        <div className="summary" role="status" aria-live="polite" aria-atomic="true">
          <strong>회차 {plans === null ? '불러오는 중' : plans.length + '건'}</strong>
          {plans !== null && <> <span>매매한 회차 {traded}건</span></>}
        </div>
        {/* A phone cuts the caption line short, so the meaning of a round sits in the card it explains. */}
        <p className="muted skip-meaning">회차는 전략 하나가 하루에 종목 하나를 두고 세운 매매 계획입니다.</p>
        {error && (
          <p className="field-error" role="alert">
            {error}
          </p>
        )}
        {plans !== null && !plans.length && !error && <p className="muted">이 기간에 만든 회차가 없습니다. 배정이 켜져 있고 시장 조건이 맞는 날에 회차가 생깁니다.</p>}
        {!!plans?.length && (
          <DataTable
            grid
            label="회차 실행 이력"
            columns={[{ label: '날짜' }, { label: '종목' }, { label: '전략', detail: true }, { label: '계좌', detail: true }, { label: '결과' }, ...(anySignal ? [{ label: '신호 시각', detail: true }] : []), { label: '산 수량', numeric: true, detail: true }, { label: '손익', numeric: true }]}
            rows={plans.map((p) => ({
              key: p.plan_id,
              href: onward('log', 'decision', params, { run: p.plan_id }),
              cells: [
                day(p.trade_date),
                <a href={onward('log', 'decision', params, { run: p.plan_id })}>
                  <strong>{p.name}</strong> <small className="muted">{p.symbol}</small>
                </a>,
                strategyOf(p),
                p.account_alias,
                outcome(p),
                ...(anySignal ? [p.signal_at ?? none] : []),
                p.entry_qty ? p.entry_qty.toLocaleString('ko-KR') + '주' : none,
                p.pnl_krw === null ? none : <span className={p.pnl_krw > 0 ? 'buy' : p.pnl_krw < 0 ? 'sell' : undefined}>{signed(p.pnl_krw)}</span>,
              ],
            }))}
          />
        )}
        {/* The meaning of each result name in the list, readable without a mouse. Only the names on screen are listed. */}
        {results.length > 0 && (
          <details className="help">
            <summary>결과 이름의 뜻</summary>
            <ul>
              {results.map((reason) => (
                <li key={reason}>
                  <strong>{closeName(reason)}</strong> {closeHelp[reason]}
                </li>
              ))}
            </ul>
          </details>
        )}
      </section>
      <DayNote key={range.start + range.end} start={range.start} end={range.end} />
      <ExecutionPrices start={range.start} end={range.end} params={params} />
      <SkippedCandidates start={range.start} end={range.end} />
    </Frame>
  )
}

// One day of the period put into a few sentences: the rounds that were made and the candidates that got none.
// The day is chosen beside the button, newest first, and both sit at the right end of the card's head.
function DayNote({ start, end }: { start: string; end: string }) {
  const days: string[] = []
  for (let at = Date.parse(end + 'T00:00:00Z'); at >= Date.parse(start + 'T00:00:00Z') && days.length < 92; at -= 86_400_000) days.push(new Date(at).toISOString().slice(0, 10))
  const [chosen, setChosen] = useState(end)
  return (
    <NoteCard
      id="day-note-title"
      title="하루 설명"
      path={'/trading/days/' + chosen + '/explanations'}
      make="설명 만들기"
      empty="고른 날에 만든 회차와 그 결과, 계획이 되지 않은 후보와 사유를 몇 문장으로 풉니다. 설명은 글일 뿐이고 주문과 계획을 바꾸지 않습니다."
      control={
        days.length > 1 ? (
          <select aria-label="설명할 날" value={chosen} onChange={(e) => setChosen(e.target.value)}>
            {days.map((d) => (
              <option key={d} value={d}>
                {day(d)}
              </option>
            ))}
          </select>
        ) : undefined
      }
    />
  )
}

// A fill of an automatic order beside the price its decision saw. `diff_krw` is positive when the fill was worse.
interface PriceRow {
  fill_id: string
  plan_id: string
  executed_at: string
  symbol: string
  name: string
  purpose: 'entry' | 'exit'
  strategy_name: string | null
  version_no: number | null
  expected_price_krw: number | null
  fill_price_krw: number
  fill_qty: number
  diff_krw: number | null
  diff_pct: number | null
  cost_krw: number | null
  missing: string | null
}
interface PriceTotal {
  fills: number
  compared: number
  qty: number
  cost_krw: number | null
  diff_pct: number | null
}
interface PriceList {
  total: PriceTotal
  versions: (PriceTotal & { version_id: string | null; strategy_name: string | null; version_no: number | null })[]
  comparisons: PriceRow[]
}
// A difference is said as a word: 불리 when the fill was worse than the decided price, 유리 when better.
// A plus sign would read as a gain, which is the opposite of what a positive difference means here.
// The raw value sets the word and only its size is rounded, so a difference smaller than the unit keeps its direction.
export function sideOf(value: number, unit: number, format: (size: number) => string) {
  if (!value) return format(0)
  const size = Math.round(Math.abs(value) / unit) * unit
  return (value > 0 ? '불리 ' : '유리 ') + (size ? format(size) : format(unit) + ' 미만')
}
const percent = (value: number | null) => (value === null ? none : sideOf(Number(value), 0.01, (size) => size.toFixed(2) + '%'))
const cost = (value: number | null) => (value === null ? none : sideOf(Number(value), 1, won))
const missingPrice = '주문에 판단할 때의 가격이 남아 있지 않습니다. 직접 만든 계획의 주문이 그렇습니다.'

// How far the fills landed from the price the strategy decided on, by strategy version. It follows the period of the rounds above.
function ExecutionPrices({ start, end, params }: { start: string; end: string; params: URLSearchParams }) {
  const [list, setList] = useState<PriceList | null>(null)
  const [error, setError] = useState('')
  useEffect(() => {
    setList(null)
    let current = true
    api<PriceList>('GET', '/trading/execution-prices?start=' + start + '&end=' + end + '&limit=1000').then(
      (next) => current && (setList(next), setError('')),
      (failed) => current && (setList({ total: { fills: 0, compared: 0, qty: 0, cost_krw: null, diff_pct: null }, versions: [], comparisons: [] }), setError(explain(failed))),
    )
    return () => {
      current = false
    }
  }, [start, end])
  const total = list?.total
  const unmatched = total ? total.fills - total.compared : 0
  return (
    <section className="card" aria-labelledby="price-title">
      <div className="list-head">
        <h2 id="price-title">체결 가격 차이</h2>
        <small>{!total ? '불러오는 중' : '체결 ' + total.fills.toLocaleString('ko-KR') + '건, 가격을 비교한 체결 ' + total.compared.toLocaleString('ko-KR') + '건'}</small>
      </div>
      {error && (
        <p className="field-error" role="alert">
          {error}
        </p>
      )}
      {total && !total.fills && !error && <p className="muted">이 기간에 자동 주문의 체결이 없습니다. 회차가 주문을 내고 체결되면 주문을 정할 때 기록한 예상가와 체결가의 차이가 여기에 남습니다.</p>}
      {!!total?.fills && (
        <>
          <p className="muted skip-meaning">주문을 정할 때 기록한 예상가와 실제 체결가를 비교합니다. 불리는 매수에서 더 비싸게 산 만큼, 매도에서 더 싸게 판 만큼이고 유리는 그 반대입니다.</p>
          <DataTable
            grid
            label="전략 버전별 체결 가격 차이"
            columns={[{ label: '전략' }, { label: '체결', numeric: true, detail: true }, { label: '비교한 수량', numeric: true, detail: true }, { label: '차이 금액', numeric: true }, { label: '차이 비율', numeric: true }]}
            rows={list!.versions.map((v) => ({
              key: v.version_id ?? 'manual',
              cells: [
                <strong>{v.strategy_name ? v.strategy_name + ' v' + v.version_no : '직접 만든 계획'}</strong>,
                v.fills.toLocaleString('ko-KR') + '건',
                v.compared ? v.qty.toLocaleString('ko-KR') + '주' : none,
                v.compared ? cost(v.cost_krw) : <span title={missingPrice}>비교 불가</span>,
                percent(v.diff_pct),
              ],
            }))}
          />
          <DataTable
            grid
            label="체결별 가격 차이"
            columns={[{ label: '체결 일시' }, { label: '종목' }, { label: '구분', detail: true }, { label: '전략', detail: true }, { label: '예상가', numeric: true, detail: true }, { label: '체결가', numeric: true }, { label: '수량', numeric: true, detail: true }, { label: '한 주의 차이', numeric: true }, { label: '차이 금액', numeric: true, detail: true }]}
            rows={list!.comparisons.map((r) => ({
              key: r.fill_id,
              href: onward('log', 'decision', params, { run: r.plan_id }),
              cells: [
                day(kst(r.executed_at).date) + ' ' + kst(r.executed_at).time.slice(0, 5),
                <a href={onward('log', 'decision', params, { run: r.plan_id })}>
                  <strong>{r.name}</strong> <small className="muted">{r.symbol}</small>
                </a>,
                r.purpose === 'entry' ? '진입 매수' : '청산 매도',
                r.strategy_name ? r.strategy_name + ' v' + r.version_no : '직접 만든 계획',
                money(r.expected_price_krw),
                money(r.fill_price_krw),
                r.fill_qty.toLocaleString('ko-KR') + '주',
                r.diff_krw === null ? <span title={missingPrice}>비교 불가</span> : cost(r.diff_krw),
                cost(r.cost_krw),
              ],
            }))}
          />
          {unmatched > 0 && (
            <p className="muted skip-meaning">
              비교 불가 {unmatched.toLocaleString('ko-KR')}건: {missingPrice} 합계에는 넣지 않았습니다.
            </p>
          )}
        </>
      )}
    </section>
  )
}

// A stock an assignment could have planned on a day and did not, with the reason the planner recorded.
interface Skip {
  skip_id: string
  trade_date: string
  account_alias: string
  symbol: string
  name: string
  strategy_name: string
  version_no: number
  reason: string
  line_krw: number | null
  limit: number | null
}
interface SkipList {
  total: number
  counts: Record<string, number>
  skips: Skip[]
}
// The name of each reason for a row, and the sentence that says what it means.
const skipNames: Record<string, [string, string]> = {
  restricted: ['거래 제한 종목', '거래정지, 관리종목, 정리매매 종목에는 계획을 만들지 않습니다.'],
  risk_disclosure: ['위험 공시 종목', '최근 30일 안에 위험 공시가 난 종목입니다. 전략 배정에서 위험 공시 종목 제외를 켜 두어 회차를 만들지 않았습니다.'],
  not_eligible: ['전략 조건 미충족', '전략이 종목의 지난 날에 거는 조건에 맞지 않았습니다. 외국인 연속 순매수가 그런 조건입니다.'],
  price_break: ['가격 기준 변경', '전략이 읽는 기간에 액면분할처럼 가격 기준이 바뀐 날이 있어 지난 가격과 견줄 수 없었습니다.'],
  no_history: ['일봉 부족', '일봉이 모자라 손절 폭을 정하지 못했습니다.'],
  held: ['이미 보유 중', '계좌의 열린 회차가 이미 그 종목을 갖고 있어 두 번째 회차를 만들지 않았습니다.'],
  over_limit: ['감시 한도 초과', '배정이 한 번에 볼 수 있는 종목이나 회차의 수를 넘었습니다. 선에 더 가까운 종목이 먼저 회차가 됩니다.'],
  not_near: ['선 근처에 오지 않음', '넓은 대상 배정의 후보입니다. 그날 고가가 넘어야 할 선의 3% 안에 오지 않아 회차를 만들지 않았습니다.'],
  no_quote: ['시세 없음', '그날 시세를 읽지 못해 선까지의 거리를 알 수 없었습니다.'],
  rate_product: ['금리형 ETF', '머니마켓, CD금리, KOFR, 초단기채권처럼 이자만큼 오르는 상품은 날마다 신고가라 신호가 되지 않아 회차를 만들지 않았습니다.'],
}
const skipName = (reason: string) => skipNames[reason]?.[0] ?? reason
// The server lists up to this many rows of a period. The screen shows them a page at a time.
const skipLimit = 2000

// The other half of the log: candidates that never became a round. It follows the period of the rounds above.
function SkippedCandidates({ start, end }: { start: string; end: string }) {
  const [list, setList] = useState<SkipList | null>(null)
  const [error, setError] = useState('')
  const [reason, setReason] = useState('')
  useEffect(() => {
    setList(null)
    setReason('')
    let current = true
    api<SkipList>('GET', '/trading/skipped-candidates?start=' + start + '&end=' + end + '&limit=' + skipLimit).then(
      (next) => current && (setList(next), setError('')),
      (failed) => current && (setList({ total: 0, counts: {}, skips: [] }), setError(explain(failed))),
    )
    return () => {
      current = false
    }
  }, [start, end])
  const rows = (list?.skips ?? []).filter((s) => !reason || s.reason === reason)
  const reasons = Object.entries(list?.counts ?? {})
  return (
    <section className="card" aria-labelledby="skip-title">
      {reasons.length > 1 && (
        <FilterBar
          title="후보 조회"
          label="사유"
          value={reason}
          options={[['', '전체 ' + list!.total.toLocaleString('ko-KR') + '종목'], ...reasons.map(([key, count]): [string, string] => [key, skipName(key) + ' ' + count.toLocaleString('ko-KR') + '종목'])]}
          onApply={setReason}
        />
      )}
      <div className="list-head">
        <h2 id="skip-title">계획이 되지 않은 후보</h2>
        <small role="status">{list === null ? '불러오는 중' : (reason ? list.counts[reason] : list.total).toLocaleString('ko-KR') + '종목'}</small>
      </div>
      {error && (
        <p className="field-error" role="alert">
          {error}
        </p>
      )}
      {!!list?.total && <p className="muted skip-meaning">배정이 살펴봤지만 회차를 만들지 않은 종목과 그 사유입니다. 넘어야 한 선은 가격이 그 위로 올라가면 사도록 전략이 정한 가격입니다.</p>}
      {list !== null && !list.total && !error && <p className="muted">이 기간에 계획이 되지 않은 후보가 없습니다. 배정이 돈 날에 넘긴 종목과 그 사유가 여기에 남습니다.</p>}
      {reason && <p className="muted skip-meaning">{skipNames[reason]?.[1]}</p>}
      {reason && !rows.length && <p className="muted skip-meaning">불러온 종목에는 이 사유가 없습니다.</p>}
      {list !== null && list.total > list.skips.length && (
        <p className="muted skip-meaning">최근 {list.skips.length.toLocaleString('ko-KR')}종목만 불러왔습니다. 기간을 줄이면 나머지를 볼 수 있습니다.</p>
      )}
      {!!rows.length && (
        <>
          <DataTable
            grid
            label="계획이 되지 않은 후보"
            columns={[{ label: '날짜' }, { label: '종목' }, { label: '사유' }, { label: '넘어야 한 선', numeric: true, detail: true }, { label: '전략', detail: true }, { label: '계좌', detail: true }]}
            rows={rows.map((s) => ({
              key: s.skip_id,
              cells: [
                day(s.trade_date),
                <>
                  <strong>{s.name}</strong> <small className="muted">{s.symbol}</small>
                </>,
                <span title={skipNames[s.reason]?.[1]}>{skipName(s.reason) + (s.reason === 'over_limit' && s.limit && s.line_krw === null ? ' (' + s.limit + '종목)' : '')}</span>,
                money(s.line_krw),
                s.strategy_name + ' v' + s.version_no,
                s.account_alias,
              ],
            }))}
          />
        </>
      )}
    </section>
  )
}

// What one plan decided: the line it waited for, how it sized its stops, and what it did.
export function PlanDecision({ params }: { params: URLSearchParams }) {
  const { id, plan, error } = usePlan(params)
  if (!plan) return <Missing screen="decision" title="회차 판단 기록" params={params} error={error} />
  const order = plan.orders.find((o) => o.order_id)
  return (
    <Frame screen="decision" title="회차 판단 기록" params={params} caption="">
      <div className="card-row work-panels">
        <section className="card" aria-labelledby="decision-title">
          <h2 id="decision-title">
            {titleOf(plan)} {outcome(plan)}
          </h2>
          {plan.state === 'closed' && closeHelp[plan.close_reason ?? ''] && <p className="help">{closeHelp[plan.close_reason ?? '']}</p>}
          <div className="work-metric">
            <small>산 수량</small>
            <strong>{plan.entry_qty ? plan.entry_qty.toLocaleString('ko-KR') + '주' : '사지 않음'}</strong>
          </div>
          <Facts
            items={[
              ['계좌', plan.account_alias],
              ['전략과 버전', strategyOf(plan)],
              ['신호 시각', plan.signal_at ?? (plan.skip_reason ? '신호는 났지만 건너뜀' : none)],
              ['평균 매수가', money(plan.avg_entry_krw)],
              ['평균 매도가', money(plan.avg_exit_krw)],
              ['손익 (수수료와 세금 전)', plan.pnl_krw === null ? none : <span className={plan.pnl_krw > 0 ? 'buy' : plan.pnl_krw < 0 ? 'sell' : undefined}>{signed(plan.pnl_krw)}</span>],
            ]}
          />
        </section>
        <section className="card" aria-labelledby="evidence-title">
          <h2 id="evidence-title">판단 근거</h2>
          <Facts
            items={[
              ['넘어야 한 선', money(plan.line_price_krw ?? plan.candidate_line_krw)],
              ['신호가 난 분의 종가', money(plan.signal_price_krw)],
              ['추격 상한', money(plan.chase_limit_krw)],
              ['건너뛴 까닭', plan.skip_reason ? reasonName(plan.skip_reason) : none],
              ['ATR 비율', plan.atr_pct === null ? none : Number(plan.atr_pct).toFixed(2) + '%'],
              ['손절 폭과 추적 폭', Number(plan.stop_pct).toFixed(2) + '%, ' + Number(plan.trail_pct).toFixed(2) + '%'],
              ['청산 시각', plan.close_stop_sell_pct ? '마감 손절 신호 후 다음 정규장' : plan.hold_days ? plan.hold_days + '거래일 뒤 ' + plan.exit_time : '당일 ' + plan.exit_time],
              ['배정 예산', money(plan.budget_krw)],
            ]}
          />
          <p className="help">넘어야 한 선은 가격이 그 위로 올라가면 사도록 전략이 정한 가격입니다. 추격 상한은 신호 뒤 이 가격보다 비싸면 사지 않는 선입니다.</p>
          <div className="work-actions">
            {order && <a href={'#/orders/' + order.order_id}>주문 상세</a>}
            <a href={onward('decision', 'replay', params, { run: id })}>전략 연구에서 회차 재생</a>
          </div>
        </section>
      </div>
      <NoteCard
        id="plan-note-title"
        title="회차 설명"
        path={'/trading/plans/' + encodeURIComponent(id) + '/explanations'}
        make="설명 만들기"
        empty="이 회차를 무엇 때문에 계획했고 왜 사거나 사지 않았는지를 몇 문장으로 풉니다. 설명은 글일 뿐이고 주문과 계획을 바꾸지 않습니다."
      />
      <section className="card" aria-labelledby="plan-events-title">
        <h2 id="plan-events-title">일어난 일</h2>
        <DataTable
          grid
          label="회차에 일어난 일"
          columns={[{ label: '시각' }, { label: '사건' }, { label: '내용', wide: true }]}
          rows={plan.events.map((e, i) => ({ key: String(i), cells: [kst(e.at).time.slice(0, 5), eventNames[e.kind] ?? e.kind, detailText(e.kind, e.detail) || none] }))}
        />
      </section>
    </Frame>
  )
}

// The plan beside what is needed to play its day again.
export function PlanReplay({ params }: { params: URLSearchParams }) {
  const { id, plan, error } = usePlan(params)
  if (!plan) return <Missing screen="replay" title="회차 재생" params={params} error={error} />
  const fromDecision = backLink('replay', params)?.[0].startsWith('#/decision')
  const playable = plan.strategy_name !== null
  return (
    <Frame screen="replay" title="회차 재생" params={params} caption="">
      <div className="card-row work-panels">
        <section className="card" aria-labelledby="replay-origin">
          <h2 id="replay-origin">
            {titleOf(plan)} <Badge tone="none">실계좌 기록</Badge>
          </h2>
          <div className="work-metric">
            <small>실제 체결</small>
            <strong>{plan.entry_qty ? plan.entry_qty.toLocaleString('ko-KR') + '주' : '사지 않음'}</strong>
          </div>
          <Facts
            items={[
              ['계좌', plan.account_alias],
              ['적용 버전', strategyOf(plan)],
              ['신호 시각', plan.signal_at ?? none],
              ['평균 매수가', money(plan.avg_entry_krw)],
            ]}
          />
          {!fromDecision && (
            <div className="work-actions">
              <a href={onward('replay', 'decision', params, { run: id })}>회차 판단 기록</a>
            </div>
          )}
        </section>
        <section className="card" aria-labelledby="replay-input">
          <h2 id="replay-input">
            재생 자료 <Badge tone={playable ? 'ok' : 'bad'}>{playable ? '재생 가능' : '재생 불가'}</Badge>
          </h2>
          <p>저장된 분봉으로 그날의 신호와 수량, 청산을 백테스트와 같은 방법으로 다시 계산합니다. 주문은 보내지 않고 결과도 저장하지 않습니다.</p>
          <Facts
            items={[
              ['전략 버전', playable ? '확보' : '없음'],
              ['예산과 주문 한도', '계획의 예산 ' + won(Math.round(Number(plan.budget_krw)))],
              ['분봉', '재생할 때 확인'],
            ]}
          />
          {playable ? (
            <div className="work-actions">
              <a className="primary" href={onward('replay', 'compare', params, { run: id })}>
                재생하고 실전과 비교
              </a>
            </div>
          ) : (
            <p className="notice">{missingNames.no_version}</p>
          )}
        </section>
      </div>
    </Frame>
  )
}

// The replay laid beside the record, line by line. The first line that differs is named.
export function PlanCompare({ params }: { params: URLSearchParams }) {
  const { id, plan, error } = usePlan(params)
  const [replay, setReplay] = useState<Replay | null>(null)
  const [failed, setFailed] = useState('')
  useEffect(() => {
    setReplay(null)
    setFailed('')
    if (!plan) return
    let current = true
    api<Replay>('POST', '/trading/plans/' + id + '/replays').then(
      (next) => current && setReplay(next),
      (reason) => current && setFailed(explain(reason)),
    )
    return () => {
      current = false
    }
  }, [plan?.plan_id])
  if (!plan) return <Missing screen="compare" title="실전과 재생 비교" params={params} error={error} />
  const first = replay?.first_difference ?? null
  const text = (label: string, value: string) => (label === '청산 사유' ? reasonName(value) : value)
  const skipped = Object.entries(replay?.skipped ?? {})
  return (
    <Frame screen="compare" title="실전과 재생 비교" params={params} caption="">
      <section className="card" aria-labelledby="compare-title">
        <h2 id="compare-title">
          {titleOf(plan)} {replay?.ready && <Badge tone={first ? 'bad' : 'ok'}>{first ? '첫 불일치: ' + first : '모든 항목 일치'}</Badge>}
        </h2>
        {failed && (
          <p className="field-error" role="alert">
            {failed}
          </p>
        )}
        {!replay && !failed && <p role="status">재생하는 중입니다.</p>}
        {replay && !replay.ready && <p className="notice">재생하지 못했습니다. {missingNames[replay.missing ?? ''] ?? replay.missing}</p>}
        {replay?.ready && (
          <>
            <p>{first ? first + '부터 달라졌습니다. 그 앞의 항목은 실전과 같습니다.' : '재생 결과가 실전 기록과 같습니다.'} 가격은 0.5% 안이면 같다고 봅니다.</p>
            <DataTable
              compact
              grid
              label="실전과 재생 비교"
              columns={[{ label: '비교 항목' }, { label: '실전 기록', numeric: true }, { label: '재생 결과', numeric: true }, { label: '판정' }]}
              rows={replay.rows.map((r) => ({
                key: r.label,
                tone: r.verdict === 'different' ? ('diff' as const) : undefined,
                cells: [
                  r.label,
                  text(r.label, r.actual),
                  text(r.label, r.replayed),
                  r.verdict === 'info' ? <Badge tone="none">견주지 않음</Badge> : <Badge tone={r.verdict === 'same' ? 'ok' : 'bad'}>{r.verdict === 'same' ? '일치' : r.label === first ? '첫 불일치' : '불일치'}</Badge>,
                ],
              }))}
            />
            <p className="help">손익은 견주지 않습니다. 실전 값은 수수료와 세금을 빼기 전이고, 재생 값은 뺀 뒤입니다.</p>
            {!!skipped.length && <p className="help">재생이 버린 신호: {skipped.map(([reason, count]) => reasonName(reason) + ' ' + count + '건').join(', ')}</p>}
          </>
        )}
        <div className="work-actions">
          <a href={onward('compare', 'decision', params, { run: id })}>회차 판단 기록</a>
        </div>
      </section>
    </Frame>
  )
}
