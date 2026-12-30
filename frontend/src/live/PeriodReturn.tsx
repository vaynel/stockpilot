import { useEffect, useId, useRef, useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import { DateRangeFields } from '../QueryBar'
import { WeeklyReturnChart } from '../WeeklyReturnChart'
import { won } from '../orders'
import { profitClass, signedWon } from '../portfolioData'
import { ApiError, api, explain } from './api'

export interface ReturnDay {
  date: string
  equity_krw: string
  return_pct: number | null
  net_transfer_krw?: string
  profit_krw?: string | null
}
// GET /performance: the same days as the week of /dashboard, for any period up to today.
interface Performance {
  start: string
  end: string
  base_date: string | null
  base_equity_krw: string | null
  days: ReturnDay[]
}
interface Week {
  start: string
  base_equity_krw: string | null
  days: ReturnDay[]
  goal_pct?: number | null
}
const short = (date: string) => Number(date.slice(5, 7)) + '.' + date.slice(8)
const mondayOf = (day: string) => {
  const date = new Date(day + 'T00:00:00Z')
  return new Date(date.getTime() - ((date.getUTCDay() + 6) % 7) * 86_400_000).toISOString().slice(0, 10)
}

// The period of the return card: two date fields and 조회. On the dashboard this week (Monday to the server's today) uses the week of /dashboard. Any other period, and every period of one account, asks /performance.
type Range = { start: string; end: string }
const longestDays = 400
const isoDate = /^\d{4}-\d{2}-\d{2}$/
const dayCount = (start: string, end: string) => Math.round((Date.parse(end) - Date.parse(start)) / 86400000) + 1

// The days of an old address, ?period=month|quarter|year, counted from the server's today.
function legacyRange(kind: string, today: string): Range | null {
  if (kind === 'month') return { start: today.slice(0, 8) + '01', end: today }
  if (kind === 'year') return { start: today.slice(0, 5) + '01-01', end: today }
  if (kind !== 'quarter') return null
  // The same day three months back, held to the last day of that month, then one day on: 5.31 starts at 3.01, not at 3.04.
  const [year, month, date] = today.split('-').map(Number)
  const lastDay = new Date(Date.UTC(year, month - 3, 0)).getUTCDate()
  return { start: new Date(Date.UTC(year, month - 4, Math.min(date, lastDay) + 1)).toISOString().slice(0, 10), end: today }
}
// The queried period lives in the address as ?start=&end=. Nothing there means this week.
// Dates from the address get the same check as 조회: wrong ones stay in the fields with the note, and the chart keeps this week.
function readAddress(today: string, monday: string): { applied: Range; draft: Range; problem: string } {
  const week = { start: monday, end: today }
  const params = new URLSearchParams(location.hash.split('?')[1])
  const old = legacyRange(params.get('period') ?? '', today)
  if (old) return { applied: old, draft: old, problem: '' }
  if (!params.has('start') && !params.has('end')) return { applied: week, draft: week, problem: '' }
  // A date input shows only a whole date, so anything else is an empty field.
  const asked = { start: params.get('start') ?? '', end: params.get('end') ?? '' }
  const fields = { start: isoDate.test(asked.start) ? asked.start : '', end: isoDate.test(asked.end) ? asked.end : '' }
  const problem = rangeProblem(fields, today)
  return problem ? { applied: week, draft: fields, problem } : { applied: fields, draft: fields, problem: '' }
}
const rangeAddress = (range: Range, account = '') => (account ? '#/portfolio?' : '#/dashboard?') + new URLSearchParams({ ...(account ? { account } : {}), start: range.start, end: range.end })
// withYear names the year even when start and end share it, for a period set beside dates of another year.
const periodLabel = (start: string, end: string, withYear = false) => {
  const dated = (date: string) => (withYear || start.slice(0, 4) !== end.slice(0, 4) ? date.slice(2, 4) + '.' : '') + short(date)
  return start === end ? dated(end) : dated(start) + ' ~ ' + dated(end)
}
const tooLongText = '기간은 ' + longestDays + '일까지 고를 수 있습니다. 시작일을 늦추세요.'
// What is wrong with the dates in the fields, checked before anything is asked. Empty when they can be asked.
function rangeProblem(range: Range, today: string) {
  if (!isoDate.test(range.start) || !isoDate.test(range.end)) return '시작일과 종료일을 모두 고르세요.'
  if (range.start > range.end) return '종료일을 시작일과 같거나 이후로 선택하세요.'
  if (range.end > today) return '종료일은 오늘(' + short(today) + ')을 넘을 수 없습니다.'
  if (dayCount(range.start, range.end) > longestDays) return tooLongText
  return ''
}
function periodError(reason: unknown) {
  if (reason instanceof ApiError && reason.code === 'period_too_long') return tooLongText
  if (reason instanceof ApiError && reason.code === 'invalid_period') return '기간이 맞지 않습니다. 종료일은 시작일과 같거나 이후이고, 오늘을 넘을 수 없습니다.'
  return explain(reason)
}

// The return of a period with its chart: of every connected account on the dashboard, or of one `account` in the portfolio.
export function PeriodReturn({ today, week, account = '', action }: { today: string; week?: Week; account?: string; action?: ReactNode }) {
  const monday = week?.start ?? mondayOf(today)
  // The period that was queried, which the chart shows, and the dates in the fields, which change only the fields until 조회.
  const [first] = useState(() => readAddress(today, monday))
  const [applied, setApplied] = useState(first.applied)
  const [draft, setDraft] = useState(first.draft)
  const [problem, setProblem] = useState(first.problem)
  const [result, setResult] = useState<{ key: string; data: Performance | null; error: string } | null>(null)
  const errorId = useId()
  const endInput = useRef<HTMLInputElement>(null)
  // Every ask has its own number. Only the answer to the newest ask is shown, so an old answer for the same period cannot land last.
  const asked = useRef(0)
  useEffect(() => {
    // An old ?period= address is written as the dates it stands for, so a reload shows the same fields.
    if (/[?&]period=/.test(location.hash)) {
      history.replaceState(history.state, '', rangeAddress(readAddress(today, monday).applied, account))
    }
    const change = () => {
      // The app opens the dashboard for an empty address and for #/ as well.
      if (!(account ? /^#\/portfolio(?:\?|$)/ : /^(?:#\/?)?$|^#\/dashboard(?:\?|$)/).test(location.hash)) return
      const read = readAddress(today, monday)
      setApplied(read.applied)
      setDraft(read.draft)
      setProblem(read.problem)
    }
    window.addEventListener('hashchange', change)
    window.addEventListener('popstate', change)
    return () => {
      window.removeEventListener('hashchange', change)
      window.removeEventListener('popstate', change)
    }
  }, [today, monday, account])
  const { start, end } = applied
  const isWeek = start === monday && end === today
  // The dashboard brought this week along. Nothing else is at hand.
  const known = isWeek ? week : undefined
  const key = start + '/' + end
  const fetchPeriod = () => {
    const ask = ++asked.current
    setResult(null)
    api<Performance>('GET', '/performance?' + new URLSearchParams({ start, end, ...(account ? { account_id: account } : {}) })).then(
      (data) => asked.current === ask && setResult({ key, data, error: '' }),
      (reason) => asked.current === ask && setResult({ key, data: null, error: periodError(reason) }),
    )
  }
  useEffect(() => {
    if (known) {
      asked.current += 1
      return
    }
    fetchPeriod()
    // The key holds the start and end, so one period is asked once.
  }, [!!known, key])
  function query(event: FormEvent) {
    event.preventDefault()
    const wrong = rangeProblem(draft, today)
    setProblem(wrong)
    if (wrong) {
      endInput.current?.focus({ preventScroll: true })
      return
    }
    const next = { ...draft }
    setApplied(next)
    // This week is written as its dates too, so a reload on a later day shows the days that were asked, not the new week.
    const address = rangeAddress(next, account)
    if (location.hash !== address) history.pushState(history.state, '', address)
  }
  const dirty = draft.start !== start || draft.end !== end
  // The fields can hold another year than the chart, so the chart's period then names its year.
  const otherYear = [draft.start, draft.end].some((date) => date && date.slice(0, 4) !== start.slice(0, 4) && date.slice(0, 4) !== end.slice(0, 4))
  const current = known ? null : result?.key === key ? result : null
  const days = known ? known.days : (current?.data?.days ?? [])
  const baseEquity = known ? known.base_equity_krw : (current?.data?.base_equity_krw ?? null)
  const baseDate = isWeek ? null : (current?.data?.base_date ?? null)
  const change = days.at(-1)?.return_pct ?? null
  const goal = known?.goal_pct != null ? Number(known.goal_pct) : null
  const profit = days.at(-1)?.profit_krw ?? null
  // Money the investor moved in or out in the period. It is left out of the return.
  const moved = Number(days.at(-1)?.net_transfer_krw ?? 0)
  const loading = !known && !current
  const failed = current?.error ?? ''
  const drawable = days.some((day) => day.return_pct !== null) && !!baseEquity
  const title = isWeek ? '이번 주 수익률' : '기간 수익률'
  const against = isWeek ? '지난주 말 대비' : baseDate ? short(baseDate) + ' 대비' : '기준일 대비'
  return (
    <section className="card kpi period-return" aria-labelledby="period-return-title" aria-busy={loading}>
      <div className="section-head">
        <h2 id="period-return-title">
          {title} <small>평가손익 포함</small>
        </h2>
        {!loading && !failed && change !== null && (
          <strong className={profitClass(change)}>
            {account && profit !== null && signedWon(Math.round(Number(profit))) + ' '}
            {(change > 0 ? '+' : '') + change.toFixed(2)}%
          </strong>
        )}
      </div>
      {/* The same date fields as 주문 이력, with 조회 at the right end of their line. */}
      <form className="period-query" aria-label="수익률 기간" noValidate onSubmit={query}>
        <div className="filterbar period-dates">
          <DateRangeFields
            draft={draft}
            change={(field, value) => (setDraft((previous) => ({ ...previous, [field]: value })), setProblem(''))}
            error={problem}
            errorId={errorId}
            maxDate={today}
            endRef={endInput}
          />
          <button type="submit" className="primary">
            조회
          </button>
        </div>
        <p className="query-hint" role="status">
          {dirty && (
            <>
              <strong>조회 전 변경 사항</strong> / 그래프는 {periodLabel(start, end, otherYear)} 기간입니다. 조회를 누르면 반영됩니다.
            </>
          )}
        </p>
        {problem && (
          <p className="field-error" id={errorId} role="alert">
            {problem}
          </p>
        )}
      </form>
      {loading ? (
        <p className="muted period-state" role="status">
          {periodLabel(start, end)} 수익률을 불러오는 중입니다.
        </p>
      ) : failed ? (
        <div className="period-state">
          <p role="alert">{failed}</p>
          <button type="button" onClick={fetchPeriod}>
            다시 시도
          </button>
        </div>
      ) : drawable ? (
        <WeeklyReturnChart days={days} goal={goal} baseEquity={baseEquity} title={title + ' ' + periodLabel(start, end)} baseLabel={isWeek ? '지난주 말' : '기준일'} baseDate={baseDate} />
      ) : (
        <p className="muted period-state">{isWeek ? '이번 주 수익률을 계산할 잔고 기록이 아직 없습니다.' : '이 기간에는 수익률을 계산할 잔고 기록이 없습니다. 다른 기간을 고르세요.'}</p>
      )}
      <div className="kpi-foot">
        {/* The weekly goal is one goal for all accounts together. */}
        {known && (
          <small>
            <a href="#/goal">{goal === null ? '주간 목표 정하기' : '목표 ' + goal.toFixed(2) + '%' + (change !== null ? (change >= goal ? ', 달성' : ', ' + (goal - change).toFixed(2) + '%p 남음') : '')}</a>
          </small>
        )}
        {action}
        {(isWeek || drawable) && !loading && !failed && <small>{moved ? against + ', ' + (moved > 0 ? '입금 ' : '출금 ') + won(Math.abs(moved)) + ' 제외' : against + ', 이체한 돈 제외'}</small>}
      </div>
    </section>
  )
}
