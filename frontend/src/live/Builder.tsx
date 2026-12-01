import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { Sheet } from '../workspace/Frame'
import { onward } from '../workspace/nav'
import { api, explain } from './api'
import { grouped, ungrouped } from './number'

interface BuilderFactor {
  key: string
  name: string
  group: string
  kind: 'condition' | 'value'
  formula: string
  unit: string
}
interface Rule {
  factor: string
  op: '>=' | '<='
  value: string
}

// A strategy put together from factors: a stock that met every rule yesterday is bought when it breaks its recent high.
export function Builder({ params }: { params: URLSearchParams }) {
  const [factors, setFactors] = useState<BuilderFactor[] | null>(null)
  const [limit, setLimit] = useState(5)
  const [name, setName] = useState('')
  const [rules, setRules] = useState<Rule[]>([])
  const [highDays, setHighDays] = useState('20')
  const [hold, setHold] = useState('0')
  const [error, setError] = useState<{ field: string; text: string } | null>(null)
  const [busy, setBusy] = useState(false)
  const form = useRef<HTMLFormElement>(null)
  const byKey = new Map((factors ?? []).map((f) => [f.key, f]))
  useEffect(() => {
    api<{ factors: BuilderFactor[]; max_rules: number }>('GET', '/strategies/builder').then(
      (r) => {
        setFactors(r.factors)
        setLimit(r.max_rules)
        // The factor the investor came from starts the first rule.
        const first = r.factors.find((f) => f.key === params.get('factor')) ?? r.factors.find((f) => f.kind === 'condition') ?? r.factors[0]
        if (first) setRules([{ factor: first.key, op: '>=', value: '' }])
      },
      (reason) => (setFactors([]), setError({ field: 'form', text: explain(reason) })),
    )
  }, [])
  function fail(field: string, text: string) {
    setError({ field, text })
    form.current?.querySelector<HTMLElement>('[name="' + field + '"]')?.focus()
  }
  const change = (index: number, patch: Partial<Rule>) => (setRules(rules.map((r, k) => (k === index ? { ...r, ...patch } : r))), setError(null))
  const text = (r: Rule) => {
    const f = byKey.get(r.factor)
    if (!f) return ''
    return f.kind === 'condition' ? f.name : f.name + ' ' + (r.value || '?') + f.unit + (r.op === '>=' ? ' 이상' : ' 이하')
  }
  async function save(event: FormEvent) {
    event.preventDefault()
    const title = name.trim()
    if (!title) return fail('name', '전략의 이름을 입력하세요.')
    if (!rules.length) return fail('form', '조건을 하나 이상 추가하세요.')
    if (new Set(rules.map((r) => r.factor)).size !== rules.length) return fail('form', '같은 팩터를 두 번 쓸 수 없습니다.')
    for (const [i, r] of rules.entries()) {
      if (byKey.get(r.factor)?.kind === 'value' && (r.value.trim() === '' || !Number.isFinite(Number(r.value)))) return fail('value-' + i, byKey.get(r.factor)!.name + '의 기준값을 숫자로 입력하세요.')
    }
    if (!(Number.isInteger(Number(highDays)) && Number(highDays) >= 1 && Number(highDays) <= 120)) return fail('high_days', '돌파할 고가의 기간은 1부터 120 사이의 정수로 입력하세요.')
    if (!(Number.isInteger(Number(hold)) && Number(hold) >= 0 && Number(hold) <= 20)) return fail('hold_days', '보유 거래일은 0부터 20 사이의 정수로 입력하세요.')
    setBusy(true)
    try {
      const made = await api<{ strategy_id: string }>('POST', '/strategies', {
        name: title,
        rules: rules.map((r) => (byKey.get(r.factor)?.kind === 'value' ? { factor: r.factor, op: r.op, value: Number(r.value) } : { factor: r.factor })),
        high_days: Number(highDays),
        hold_days: Number(hold),
      })
      location.hash = onward('builder', 'strategy', params, { strategy: made.strategy_id }).slice(1)
    } catch (reason) {
      fail(reason instanceof Error && 'field' in reason && reason.field === 'name' ? 'name' : 'form', explain(reason))
    } finally {
      setBusy(false)
    }
  }
  const invalid = (field: string) => ({ 'aria-invalid': error?.field === field || undefined, 'aria-describedby': error?.field === field ? 'builder-error' : undefined })
  return (
    <Sheet screen="builder" title="전략 만들기" params={params} caption="팩터의 조건을 묶어 전략을 만듭니다">
      <section className="card" aria-labelledby="builder-title">
        <h2 id="builder-title">조건으로 만들기</h2>
        <form ref={form} className="work-form builder" noValidate onSubmit={save}>
          <label>
            전략 이름
            <input name="name" type="text" maxLength={40} value={name} onChange={(e) => (setName(e.target.value), setError(null))} {...invalid('name')} />
          </label>
          <div className="cond-list" role="group" aria-labelledby="cond-entry">
            <div className="list-head">
              <h3 id="cond-entry">전날까지 만족해야 하는 조건</h3>
              <button type="button" aria-label="조건 추가" disabled={!factors?.length || rules.length >= limit} onClick={() => (setRules([...rules, { factor: (factors ?? []).find((f) => !rules.some((r) => r.factor === f.key))?.key ?? factors![0].key, op: '>=', value: '' }]), setError(null))}>
                <span className="plus" aria-hidden="true">
                  +
                </span>
                조건 추가
              </button>
            </div>
            {rules.map((r, i) => {
              const f = byKey.get(r.factor)
              return (
                <div className="cond-row live-cond" key={i}>
                  <label>
                    <span className="visually-hidden">조건 {i + 1} 팩터</span>
                    <select value={r.factor} onChange={(e) => change(i, { factor: e.target.value })}>
                      {(factors ?? []).map((x) => (
                        <option key={x.key} value={x.key}>
                          {x.name}
                        </option>
                      ))}
                    </select>
                  </label>
                  {f?.kind === 'value' ? (
                    <>
                      <label>
                        <span className="visually-hidden">조건 {i + 1} 기준값{f.unit ? ' (' + f.unit + ')' : ''}</span>
                        <input name={'value-' + i} type="text" inputMode="decimal" placeholder={'기준값' + (f.unit ? ' (' + f.unit + ')' : '')} value={grouped(r.value)} onChange={(e) => change(i, { value: ungrouped(e.target.value) })} {...invalid('value-' + i)} />
                      </label>
                      <label>
                        <span className="visually-hidden">조건 {i + 1} 견주는 방법</span>
                        <select value={r.op} onChange={(e) => change(i, { op: e.target.value as Rule['op'] })}>
                          <option value=">=">이상</option>
                          <option value="<=">이하</option>
                        </select>
                      </label>
                    </>
                  ) : (
                    <span className="muted cond-holds">성립하는 날</span>
                  )}
                  <button type="button" className="icon-button" aria-label={'조건 ' + (i + 1) + ' 삭제'} onClick={() => (setRules(rules.filter((_, k) => k !== i)), setError(null))}>
                    ×
                  </button>
                  {f && <small className="cond-formula">{f.formula}</small>}
                </div>
              )
            })}
          </div>
          <p className="help">조건은 모두 만족해야 합니다. 전날 장 마감까지의 일봉으로 판단하므로 장 시작 전에 후보가 정해집니다. 조건은 {limit}개까지입니다.</p>
          <div className="run-fields">
            <label>
              돌파할 고가의 기간 (일)
              <input name="high_days" type="text" inputMode="numeric" value={grouped(highDays)} onChange={(e) => (setHighDays(ungrouped(e.target.value)), setError(null))} {...invalid('high_days')} />
            </label>
            <label>
              보유 거래일 (0은 단타)
              <input name="hold_days" type="text" inputMode="numeric" value={grouped(hold)} onChange={(e) => (setHold(ungrouped(e.target.value)), setError(null))} {...invalid('hold_days')} />
            </label>
          </div>
          <p className="help">손절 폭과 추적 폭은 ATR로 정하고 15:20에 청산합니다. 이 숫자들은 만든 뒤 백테스트 화면에서 새 버전으로 바꿉니다. 만든 전략은 검증 전 상태로 목록에 나오고, 정식 검증을 통과해야 계좌에 배정할 수 있습니다.</p>
          <p className="notice" role="status">
            {rules.length ? '전날까지 ' + rules.map(text).join(', 그리고 ') + '인 종목이 ' + (highDays === '1' ? '전날 고가' : highDays + '일 최고가') + '를 넘으면 매수' : '조건이 없습니다'}
          </p>
          {error && (
            <p id="builder-error" className="field-error" role="alert">
              {error.text}
            </p>
          )}
          <div className="work-actions">
            <a href="#/strategies">취소</a>
            <button className="primary" disabled={busy || !factors?.length}>
              {busy ? '만드는 중' : '전략 만들기'}
            </button>
          </div>
        </form>
      </section>
    </Sheet>
  )
}
