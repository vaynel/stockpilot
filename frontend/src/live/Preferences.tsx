import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { won } from '../orders'
import { Badge } from '../strategy/Table'
import { Frame } from '../workspace/Frame'
import { api, explain } from './api'

const decimal = (text: string) => (/^\d+(\.\d+)?$/.test(text.trim()) ? Number(text) : NaN)

// The return the investor wants from a week. The dashboard holds this week's return against it.
export function Goal({ params }: { params: URLSearchParams }) {
  const [saved, setSaved] = useState<number | null | undefined>(undefined)
  const [target, setTarget] = useState('')
  const [base, setBase] = useState<number | null>(null)
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  const field = useRef<HTMLInputElement>(null)
  useEffect(() => {
    api<{ weekly_goal_pct: number | null }>('GET', '/settings/goal')
      .then((r) => (setSaved(r.weekly_goal_pct), setTarget(r.weekly_goal_pct === null ? '' : String(r.weekly_goal_pct))))
      .catch((reason) => (setSaved(null), setError(explain(reason))))
    api<{ week: { base_equity_krw: number | null } }>('GET', '/dashboard')
      .then((r) => setBase(r.week.base_equity_krw === null ? null : Number(r.week.base_equity_krw)))
      .catch(() => undefined)
  }, [])
  const number = decimal(target)
  async function save(event: FormEvent) {
    event.preventDefault()
    const empty = target.trim() === ''
    if (!empty && (!Number.isFinite(number) || number < 0.01 || number > 100)) {
      setError('목표 수익률을 0.01 이상 100 이하인 숫자로 입력하세요. 목표를 없애려면 비워 두세요.')
      setMessage('')
      return field.current?.focus()
    }
    try {
      const r = await api<{ weekly_goal_pct: number | null }>('PUT', '/settings/goal', { weekly_goal_pct: empty ? null : number })
      setSaved(r.weekly_goal_pct)
      setTarget(r.weekly_goal_pct === null ? '' : String(r.weekly_goal_pct))
      setError('')
      setMessage(r.weekly_goal_pct === null ? '주간 목표를 없앴습니다.' : '주간 목표 ' + r.weekly_goal_pct.toFixed(2) + '%를 저장했습니다.')
    } catch (reason) {
      setError(explain(reason))
      setMessage('')
    }
  }
  return (
    <Frame screen="goal" title="주간 목표 설정" params={params} caption="모든 계좌의 합계에 적용됩니다">
      <section className="card form-card" aria-labelledby="goal-title">
        <h2 id="goal-title">
          주간 목표 수익률 {saved !== undefined && <Badge tone={saved === null ? 'none' : 'ok'}>{saved === null ? '목표 없음' : '적용 중 ' + saved.toFixed(2) + '%'}</Badge>}
        </h2>
        <form className="work-form" noValidate onSubmit={save}>
          <label>
            목표 수익률 (%)
            <input
              ref={field}
              type="text"
              inputMode="decimal"
              placeholder="3.00"
              value={target}
              disabled={saved === undefined}
              aria-invalid={!!error}
              aria-describedby={(error ? 'goal-error ' : '') + 'goal-help'}
              onChange={(e) => (setTarget(e.target.value), setError(''), setMessage(''))}
            />
          </label>
          {error && (
            <p id="goal-error" className="field-error" role="alert">
              {error}
            </p>
          )}
          <p id="goal-help" className="help">
            {base === null
              ? '지난주 말의 잔고 기록이 없어 금액으로 바꿔 보여 줄 수 없습니다. 이체한 돈은 수익으로 세지 않습니다.'
              : '지난주 말 운용 자산 ' + won(base) + ' 기준으로 ' + (Number.isFinite(number) && number > 0 ? won(Math.round((base * number) / 100)) : '0원') + '입니다. 이체한 돈은 수익으로 세지 않습니다.'}
          </p>
          <div className="work-actions">
            <a href="#/dashboard">대시보드의 이번 주 수익률</a>
            <button className="primary" disabled={saved === undefined}>
              목표 저장
            </button>
          </div>
        </form>
        <p className="work-status" role="status">
          {message}
        </p>
      </section>
    </Frame>
  )
}

interface Criteria {
  min_trades: number
  min_return_pct: number
  min_profit_factor: number
  max_drawdown_pct: number
}
interface CriteriaAnswer {
  criteria: Criteria
  defaults: Criteria
  custom: boolean
}
const criteriaFields: [keyof Criteria, string, string][] = [
  ['min_trades', '최소 거래 수 (건)', '거래가 적으면 운으로 나온 결과일 수 있습니다.'],
  ['min_return_pct', '최소 수익률 (%)', '검증 기간 전체의 수익률입니다.'],
  ['min_profit_factor', '최소 손익비', '번 돈을 잃은 돈으로 나눈 값입니다. 1이면 본전입니다.'],
  ['max_drawdown_pct', '최대 낙폭 한도 (%)', '검증 기간 중 고점에서 가장 많이 빠진 폭입니다.'],
]
const textOf = (c: Criteria) => Object.fromEntries(criteriaFields.map(([key]) => [key, String(c[key])])) as Record<keyof Criteria, string>

// The numbers a formal backtest has to show before its version may trade.
export function CriteriaPage({ params }: { params: URLSearchParams }) {
  const [data, setData] = useState<CriteriaAnswer | null>(null)
  const [draft, setDraft] = useState<Record<keyof Criteria, string> | null>(null)
  const [error, setError] = useState<{ field: string; text: string } | null>(null)
  const [message, setMessage] = useState('')
  const form = useRef<HTMLFormElement>(null)
  const take = (r: CriteriaAnswer) => (setData(r), setDraft(textOf(r.criteria)))
  useEffect(() => {
    api<CriteriaAnswer>('GET', '/settings/criteria')
      .then(take)
      .catch((reason) => setError({ field: 'form', text: explain(reason) }))
  }, [])
  function fail(field: string, text: string) {
    setError({ field, text })
    setMessage('')
    form.current?.querySelector<HTMLInputElement>('[name="' + field + '"]')?.focus()
  }
  async function save(event: FormEvent) {
    event.preventDefault()
    if (!draft) return
    for (const [key, label] of criteriaFields) {
      const text = draft[key].trim()
      const value = Number(text)
      if (text === '' || !Number.isFinite(value)) return fail(key, label + '을(를) 숫자로 입력하세요.')
    }
    if (!Number.isInteger(Number(draft.min_trades)) || Number(draft.min_trades) < 1) return fail('min_trades', '최소 거래 수는 1 이상의 정수로 입력하세요.')
    if (Number(draft.min_profit_factor) < 0) return fail('min_profit_factor', '최소 손익비는 0 이상으로 입력하세요.')
    if (!(Number(draft.max_drawdown_pct) > 0 && Number(draft.max_drawdown_pct) <= 100)) return fail('max_drawdown_pct', '최대 낙폭 한도는 0보다 크고 100 이하로 입력하세요.')
    try {
      take(await api<CriteriaAnswer>('PUT', '/settings/criteria', Object.fromEntries(criteriaFields.map(([key]) => [key, Number(draft[key])]))))
      setError(null)
      setMessage('검증 기준을 저장했습니다. 다음에 시작하는 백테스트부터 적용합니다.')
    } catch (reason) {
      setError({ field: 'form', text: explain(reason) })
      setMessage('')
    }
  }
  async function reset() {
    try {
      take(await api<CriteriaAnswer>('DELETE', '/settings/criteria'))
      setError(null)
      setMessage('검증 기준을 기본값으로 되돌렸습니다.')
    } catch (reason) {
      setError({ field: 'form', text: explain(reason) })
    }
  }
  return (
    <Frame screen="bar" title="검증 기준" params={params} caption="저장한 뒤에 시작하는 모든 백테스트에 적용합니다">
      <section className="card" aria-labelledby="bar-title">
        <h2 id="bar-title">
          검증 기준 {data && <Badge tone={data.custom ? 'ok' : 'none'}>{data.custom ? '저장한 기준' : '기본값'}</Badge>}
        </h2>
        <p>정식 검증이 아래 네 가지를 모두 넘어야 "통과"입니다. 통과한 버전만 계좌에 배정할 수 있습니다. 이미 난 판정은 기준을 바꿔도 그대로입니다.</p>
        <form ref={form} className="run-form" noValidate onSubmit={save}>
          <div className="run-fields criteria-fields">
            {criteriaFields.map(([key, label, help]) => (
              <label key={key}>
                {label}
                <input
                  name={key}
                  type="text"
                  inputMode="decimal"
                  value={draft?.[key] ?? ''}
                  disabled={!draft}
                  aria-invalid={error?.field === key || undefined}
                  aria-describedby={'criteria-help-' + key + (error?.field === key ? ' criteria-error' : '')}
                  onChange={(e) => (setDraft({ ...draft!, [key]: e.target.value }), setError(null), setMessage(''))}
                />
                <small id={'criteria-help-' + key}>
                  {help} 기본값 {data ? data.defaults[key] : ''}
                </small>
              </label>
            ))}
          </div>
          {error && (
            <p id="criteria-error" className="field-error" role="alert">
              {error.text}
            </p>
          )}
          <div className="work-actions">
            <a href="#/backtests">백테스트</a>
            <button type="button" disabled={!data?.custom} onClick={reset}>
              기본값으로 되돌리기
            </button>
            <button className="primary" disabled={!draft}>
              기준 저장
            </button>
          </div>
        </form>
        <p className="work-status" role="status">
          {message}
        </p>
      </section>
    </Frame>
  )
}
