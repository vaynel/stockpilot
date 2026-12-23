import { chartValue } from '../ChartTooltip'
import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { DataTable, none } from '../strategy/Table'
import { Frame } from '../workspace/Frame'
import { onward } from '../workspace/nav'
import { ApiError, api, explain, stamp } from './api'
import { grouped, ungrouped } from './number'
import { HelpTip } from './HelpTip'

interface Stat {
  computed_at: string
  start_date: string
  end_date: string
  symbol_count: number
  day_count: number
  horizon_days: number
  ic: number | null
  ic_ir: number | null
  fifths: (number | null)[] | null
  monthly: { month: string; ic: number }[] | null
  turnover_pct: number | null
  spread_pct: number | null
  // For a condition: how often it held, and the mean return after a day it held and after the others.
  condition: { met: number; share_pct: number; on_pct: number; off_pct: number; gap_pct: number; steady: number | null } | null
}
interface Factor {
  key: string
  name: string
  group: string
  source: string
  formula: string
  unit: string
  kind: 'value' | 'condition'
  period: string
  available: string
  strategies: { strategy_id: string; key: string; name: string }[]
  // True for a factor the investor registered. It is not measured.
  custom?: boolean
  stat: Stat | null
}
// A value that shows as zero has no sign and no colour.
const shown = (value: number, digits: number) => Number(value.toFixed(digits)) || 0
const signed = (value: number, digits = 2) => (shown(value, digits) > 0 ? '+' : '') + shown(value, digits).toFixed(digits)
const tone = (value: number | null | undefined, digits = 2) => (shown(value ?? 0, digits) > 0 ? 'buy' : shown(value ?? 0, digits) < 0 ? 'sell' : undefined)
const dot = (day: string) => day.replaceAll('-', '.')
// What followed, in one number: for a value the top group minus the bottom group, for a condition the days it held minus the others.
const gapOf = (f: Factor) => f.stat?.condition?.gap_pct ?? f.stat?.spread_pct ?? null

// A formula a factor of the investor's own may use, with "N" where the period goes.
interface Template {
  formula: string
  name: string
  group: string
  unit: string
  description: string
}
function useFactors() {
  const [factors, setFactors] = useState<Factor[] | null>(null)
  const [templates, setTemplates] = useState<Template[]>([])
  const [bounds, setBounds] = useState({ min: 2, max: 120 })
  const [error, setError] = useState('')
  const load = () =>
    api<{ factors: Factor[]; templates?: Template[]; period_min?: number; period_max?: number }>('GET', '/factors').then(
      (found) => (setFactors(found.factors), setTemplates(found.templates ?? []), setBounds({ min: found.period_min ?? 2, max: found.period_max ?? 120 }), setError('')),
      (reason) => setError(explain(reason)),
    )
  useEffect(() => {
    load()
  }, [])
  return { factors, templates, bounds, error, load }
}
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

// Every factor of the server's catalog with its newest measurement. A row opens the factor.
export function FactorList({ params }: { params: URLSearchParams }) {
  const { factors, templates, bounds, error, load } = useFactors()
  const measured = factors?.find((f) => f.stat)?.stat
  const dialog = useRef<HTMLDialogElement>(null)
  const [draft, setDraft] = useState({ name: '', formula: '', period: '' })
  const [problem, setProblem] = useState<{ field: string; text: string } | null>(null)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const chosen = templates.find((t) => t.formula === draft.formula)
  const period = Number(draft.period)
  const periodOk = Number.isInteger(period) && period >= bounds.min && period <= bounds.max
  const invalid = (field: string) => ({ 'aria-invalid': problem?.field === field || undefined, 'aria-describedby': problem?.field === field ? 'factor-form-error' : undefined })
  function open() {
    setDraft({ name: '', formula: templates[0]?.formula ?? '', period: '' })
    setProblem(null)
    dialog.current?.showModal()
  }
  const fail = (field: string, text: string) => (setProblem({ field, text }), (dialog.current?.querySelector('[name="' + field + '"]') as HTMLElement | null)?.focus())
  async function save(event: FormEvent) {
    event.preventDefault()
    if (!draft.name.trim()) return fail('name', '팩터의 이름을 입력하세요.')
    if (!periodOk) return fail('period', '기간은 ' + bounds.min + '부터 ' + bounds.max + ' 사이의 정수로 입력하세요.')
    setBusy(true)
    try {
      await api('POST', '/factors', { name: draft.name.trim(), formula: draft.formula, period })
      dialog.current?.close()
      setMessage(draft.name.trim() + ' 팩터를 등록했습니다. 전략 만들기의 조건에서 고를 수 있습니다.')
      await load()
    } catch (reason) {
      const code = reason instanceof ApiError ? reason.code : ''
      setProblem({ field: code === 'factor_name_taken' ? 'name' : code === 'factor_exists' ? 'period' : 'form', text: code === 'factor_name_taken' ? '같은 이름의 팩터가 있습니다. 다른 이름을 입력하세요.' : code === 'factor_exists' ? '같은 계산식과 기간의 팩터를 이미 등록했습니다.' : code === 'factor_limit' ? '팩터는 50개까지 등록합니다. 쓰지 않는 팩터를 지운 뒤 다시 등록하세요.' : explain(reason) })
    } finally {
      setBusy(false)
    }
  }
  return (
    <Frame screen="factors" title="팩터" params={params} caption="">
      {error && !factors && <Failed error={error} load={load} />}
      {factors && (
        <section className="card" aria-labelledby="factor-list-title">
          <div className="list-head">
            <h2 id="factor-list-title">
              팩터 목록 <small>{factors.length}개</small>
            </h2>
            <HelpTip about="팩터 표">
              <p>값은 종목마다 다른 숫자이고, 조건은 전략 안의 규칙 하나가 그날 맞았는지입니다.</p>
              <p>이후 수익 차는 값이면 가장 큰 묶음에서 가장 작은 묶음을 뺀 수익률이고, 조건이면 맞은 날에서 맞지 않은 날을 뺀 수익률입니다. 정보계수는 값의 순위와 그 뒤 수익률 순위의 상관입니다.</p>
              {measured && <p>{dot(measured.start_date)}부터 {dot(measured.end_date)}까지, 연구용 {measured.symbol_count.toLocaleString('ko-KR')}종목에서 쟀습니다. 값이 나온 다음 날 시가에 사서 {measured.horizon_days}거래일째 종가에 판 수익률입니다.</p>}
            </HelpTip>
            {templates.length > 0 && (
              <button type="button" className="primary" onClick={open}>
                팩터 등록
              </button>
            )}
          </div>
          {message && <p role="status">{message}</p>}
          <dialog ref={dialog} aria-labelledby="factor-form-title">
            <h2 id="factor-form-title">팩터 등록</h2>
            <form className="work-form" noValidate onSubmit={save}>
              <label>
                이름
                <input name="name" type="text" maxLength={30} placeholder="7일 수익률" value={draft.name} onChange={(event) => (setDraft({ ...draft, name: event.target.value }), setProblem(null))} {...invalid('name')} />
              </label>
              <label>
                계산식
                <select name="formula" value={draft.formula} onChange={(event) => (setDraft({ ...draft, formula: event.target.value }), setProblem(null))}>
                  {templates.map((t) => (
                    <option key={t.formula} value={t.formula}>
                      {t.name} ({t.group})
                    </option>
                  ))}
                </select>
              </label>
              <label>
                기간 N (거래일)
                <input name="period" type="text" inputMode="numeric" placeholder="7" value={grouped(draft.period)} onChange={(event) => (setDraft({ ...draft, period: ungrouped(event.target.value) }), setProblem(null))} {...invalid('period')} />
              </label>
              <p className="help">
                {chosen ? (periodOk ? chosen.description.replaceAll('N', String(period)) : chosen.description) + '. 단위는 ' + (chosen.unit || '없음') + '입니다. ' : ''}
                기간은 {bounds.min}일부터 {bounds.max}일까지입니다. 값은 그날 장 마감 뒤에 나오고 다음 거래일부터 조건에 씁니다. 등록한 팩터는 정보계수를 재지 않습니다.
              </p>
              {problem && (
                <p id="factor-form-error" className="field-error" role="alert">
                  {problem.text}
                </p>
              )}
              <div className="work-actions">
                <button type="button" onClick={() => dialog.current?.close()}>
                  취소
                </button>
                <button className="primary" disabled={busy}>
                  {busy ? '등록 중' : '등록'}
                </button>
              </div>
            </form>
          </dialog>
          <DataTable
            grid
            label="팩터 목록"
            title={0}
            columns={[
              { label: '팩터' },
              { label: '종류' },
              { label: '분류', detail: true },
              { label: '정보계수', numeric: true, detail: true },
              { label: '이후 수익 차', numeric: true },
              { label: '맞은 비율', numeric: true, detail: true },
              { label: '쓰는 전략', numeric: true, detail: true },
            ]}
            rows={factors.map((f) => {
              const href = onward('factors', 'factor', params, { factor: f.key })
              return {
                key: f.key,
                href,
                cells: [
                  <a className="text-link" href={href} aria-label={f.name + ' 팩터 상세'}>
                    {f.name}
                  </a>,
                  f.custom ? '값 (내 팩터)' : f.kind === 'condition' ? '조건' : '값',
                  f.group,
                  f.stat?.ic == null ? none : <span className={tone(f.stat.ic, 3)}>{signed(f.stat.ic, 3)}</span>,
                  gapOf(f) === null ? none : <span className={tone(gapOf(f))}>{signed(gapOf(f)!)}%p</span>,
                  f.stat?.condition ? f.stat.condition.share_pct.toFixed(1) + '%' : none,
                  f.strategies.length + '개',
                ],
              }
            })}
          />
        </section>
      )}
    </Frame>
  )
}

// How to read the months of a factor, and what they were measured on.
function MonthsHelp({ stat: s }: { stat: { start_date: string; end_date: string; day_count: number; symbol_count: number; computed_at: string } }) {
  return (
    <HelpTip about="월별 값">
      달마다 부호가 바뀌면 운으로 나온 값일 수 있습니다. {dot(s.start_date)}부터 {dot(s.end_date)}까지 {s.day_count}거래일, 연구용 {s.symbol_count.toLocaleString('ko-KR')}종목에서 쟀습니다. 정식 검증에 쓰는 종목은 읽지 않았습니다. 잰 시각은 {stamp(s.computed_at)}입니다.
    </HelpTip>
  )
}

// One factor: how it is made, who uses it, and how the stocks it ranked high and low did afterwards.
export function FactorDetail({ params }: { params: URLSearchParams }) {
  const { factors, error, load } = useFactors()
  const f = factors?.find((x) => x.key === params.get('factor'))
  const s = f?.stat
  const months = s?.monthly ?? []
  const high = Math.max(...months.map((m) => Math.abs(m.ic)), 0.01)
  const tall = Math.max(...(s?.fifths ?? []).map((v) => Math.abs(v ?? 0)), 0.01)
  const removeDialog = useRef<HTMLDialogElement>(null)
  const [removeError, setRemoveError] = useState('')
  async function remove(factor: Factor) {
    try {
      await api('DELETE', '/factors/' + encodeURIComponent(factor.key))
      removeDialog.current?.close()
      location.hash = '#/factors'
    } catch (reason) {
      removeDialog.current?.close()
      setRemoveError(reason instanceof ApiError && reason.code === 'factor_in_use' ? '내 전략의 조건이 쓰는 팩터는 지울 수 없습니다.' : explain(reason))
    }
  }
  return (
    <Frame screen="factor" title={f?.name ?? '팩터 상세'} params={params} caption={f?.key ?? ''}>
      {error && !factors && <Failed error={error} load={load} />}
      {factors && !f && (
        <section className="card">
          <div className="empty-state">
            <p>팩터를 찾을 수 없습니다. 팩터 목록에서 고르세요.</p>
            <a className="button-link" href="#/factors">
              팩터
            </a>
          </div>
        </section>
      )}
      {f && (
        <>
          <div className="card-row work-panels">
            <section className="card" aria-labelledby="factor-def-title">
              <h2 id="factor-def-title">정의</h2>
              <dl className="work-facts">
                {(
                  [
                    ['종류', f.kind === 'condition' ? '조건. 전략 안의 규칙 하나가 그날 맞았는지를 본다' : '값. 종목마다 다른 숫자다'],
                    ['분류', f.group],
                    ['계산식', f.formula],
                    ['단위', f.unit || '없음'],
                    ['출처', f.source],
                    ['주기', f.period],
                    ['값을 쓸 수 있게 되는 시각', f.available],
                  ] as [string, string][]
                ).map(([label, value]) => (
                  <div key={label}>
                    <dt>{label}</dt>
                    <dd>{value}</dd>
                  </div>
                ))}
              </dl>
              {f.custom && (
                <>
                  {removeError && <p role="alert">{removeError}</p>}
                  <div className="work-actions">
                    <button type="button" disabled={f.strategies.length > 0} onClick={() => (setRemoveError(''), removeDialog.current?.showModal())}>
                      팩터 삭제
                    </button>
                  </div>
                  {f.strategies.length > 0 && <p className="help">내 전략의 조건이 쓰는 팩터는 지울 수 없습니다. 그 전략을 먼저 지우세요.</p>}
                  <dialog ref={removeDialog} aria-labelledby="factor-remove-title">
                    <h2 id="factor-remove-title">팩터 삭제</h2>
                    <p>{f.name} 팩터를 삭제합니다. 같은 계산식과 기간으로 다시 등록할 수 있습니다.</p>
                    <div className="work-actions">
                      <button type="button" onClick={() => removeDialog.current?.close()}>
                        취소
                      </button>
                      <button type="button" className="danger-fill" onClick={() => remove(f)}>
                        삭제
                      </button>
                    </div>
                  </dialog>
                </>
              )}
            </section>
            <section className="card" aria-labelledby="factor-use-title">
              <h2 id="factor-use-title">
                이 팩터를 쓰는 전략 <small>{f.strategies.length}개</small>
              </h2>
              {f.strategies.length ? (
                <ul className="link-list">
                  {f.strategies.map((u) => (
                    <li key={u.strategy_id}>
                      <a className="text-link" href={onward('factor', 'strategy', params, { strategy: u.strategy_id })}>
                        {u.name}
                      </a>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="muted">아직 이 팩터를 쓰는 전략이 없습니다.</p>
              )}
            </section>
          </div>
          {s?.condition && (
            <>
              <div className="card-row work-panels">
                <section className="card" aria-labelledby="factor-cond-title">
                  <div className="tip-head">
                    <h2 id="factor-cond-title">맞은 날과 아닌 날의 이후 수익률</h2>
                    <HelpTip about="이후 수익률">이 조건이 맞은 종목과 맞지 않은 종목을 같은 날끼리 견준 그 뒤 {s.horizon_days}거래일 수익률입니다. 맞은 쪽이 꾸준히 높아야 전략에 쓸 만한 조건입니다.</HelpTip>
                  </div>
                  <div className="fifths two" role="img" aria-label={'조건이 맞은 날 ' + signed(s.condition.on_pct) + '%, 맞지 않은 날 ' + signed(s.condition.off_pct) + '%'}>
                    {([['맞은 날', s.condition.on_pct], ['맞지 않은 날', s.condition.off_pct]] as const).map(([label, v]) => (
                      <div key={label} {...chartValue(label + ' 이후 수익률 ' + signed(v) + '%')}>
                        <span className={v >= 0 ? 'buy' : 'sell'} style={{ height: Math.max(4, (Math.abs(v) / Math.max(Math.abs(s.condition!.on_pct), Math.abs(s.condition!.off_pct), 0.01)) * 60) + 'px' }} />
                        <small>{signed(v)}%</small>
                        <small>{label}</small>
                      </div>
                    ))}
                  </div>
                </section>
                <section className="card" aria-labelledby="factor-cond-stat-title">
                  <div className="tip-head">
                    <h2 id="factor-cond-stat-title">조건의 성적</h2>
                    <HelpTip about="조건의 성적">맞은 횟수는 {s.condition.met.toLocaleString('ko-KR')}번입니다(종목과 날짜의 짝). 꾸준함은 수익 차의 평균을 날마다의 흔들림으로 나눈 값입니다.</HelpTip>
                  </div>
                  <dl className="state-grid">
                    <div>
                      <dt>이후 수익 차</dt>
                      <dd className={tone(s.condition.gap_pct)}>{signed(s.condition.gap_pct)}%p</dd>
                    </div>
                    <div>
                      <dt>꾸준함</dt>
                      <dd>{s.condition.steady === null ? '없음' : signed(s.condition.steady)}</dd>
                    </div>
                    <div>
                      <dt>맞은 비율</dt>
                      <dd>{s.condition.share_pct.toFixed(1)}%</dd>
                    </div>
                  </dl>
                </section>
              </div>
              <section className="card" aria-labelledby="factor-months-title">
                <div className="tip-head">
                  <h2 id="factor-months-title">월별 이후 수익 차</h2>
                  <MonthsHelp stat={s} />
                </div>
                <div className="fifths months all-months" style={{ gridTemplateColumns: 'repeat(' + months.length + ', minmax(0, 1fr))' }} role="img" aria-label={'월별 이후 수익 차: ' + months.map((m) => m.month + ' ' + signed(m.ic) + '%p').join(', ')}>
                  {months.map((m) => (
                    <div key={m.month} {...chartValue(m.month + ' 이후 수익 차 ' + signed(m.ic) + '%p')}>
                      <span className={m.ic >= 0 ? 'buy' : 'sell'} style={{ height: Math.max(4, (Math.abs(m.ic) / high) * 56) + 'px' }} />
                      <small>{signed(m.ic)}</small>
                      <small>{m.month.slice(2).replace('-', '.')}</small>
                    </div>
                  ))}
                </div>
              </section>
            </>
          )}
          {s?.condition ? null : s && s.fifths && s.ic !== null ? (
            <>
              <div className="card-row work-panels">
                <section className="card" aria-labelledby="factor-fifths-title">
                  <div className="tip-head">
                    <h2 id="factor-fifths-title">묶음별 이후 수익률</h2>
                    <HelpTip about="묶음별 수익률">팩터 값이 작은 종목부터 큰 종목까지 다섯 묶음으로 나눴을 때 각 묶음의 그 뒤 {s.horizon_days}거래일 수익률입니다. 한쪽으로 고르게 커지거나 작아져야 종목을 가려내는 값입니다.</HelpTip>
                  </div>
                  <div className="fifths" role="img" aria-label={'다섯 묶음의 이후 수익률: ' + s.fifths.map((v) => (v === null ? '없음' : signed(v) + '%')).join(', ')}>
                    {s.fifths.map((v, i) => (
                      <div key={i} {...chartValue((i + 1) + '번째 묶음 수익률 ' + (v === null ? '없음' : signed(v) + '%'))}>
                        <span className={(v ?? 0) >= 0 ? 'buy' : 'sell'} style={{ height: Math.max(4, (Math.abs(v ?? 0) / tall) * 60) + 'px' }} />
                        <small>{v === null ? '없음' : signed(v) + '%'}</small>
                        <small>{i === 0 ? '값이 가장 작음' : i === 4 ? '값이 가장 큼' : i + 1 + '번째'}</small>
                      </div>
                    ))}
                  </div>
                </section>
                <section className="card" aria-labelledby="factor-ic-title">
                  <div className="tip-head">
                    <h2 id="factor-ic-title">정보계수</h2>
                    <HelpTip about="정보계수">꾸준함은 평균 정보계수를 날마다의 흔들림으로 나눈 값입니다. 회전율은 값이 가장 큰 묶음의 종목이 하루 사이에 바뀌는 비율이고, 높으면 거래가 잦아 비용이 커집니다.</HelpTip>
                  </div>
                  <dl className="state-grid">
                    <div>
                      <dt>평균 정보계수</dt>
                      <dd className={tone(s.ic, 3)}>{signed(s.ic, 3)}</dd>
                    </div>
                    <div>
                      <dt>꾸준함</dt>
                      <dd>{s.ic_ir === null ? '없음' : signed(s.ic_ir)}</dd>
                    </div>
                    <div>
                      <dt>회전율</dt>
                      <dd>{s.turnover_pct === null ? '없음' : s.turnover_pct.toFixed(1) + '%'}</dd>
                    </div>
                  </dl>
                </section>
              </div>
              <section className="card" aria-labelledby="factor-months-title">
                <div className="tip-head">
                  <h2 id="factor-months-title">월별 정보계수</h2>
                  <MonthsHelp stat={s} />
                </div>
                <div className="fifths months all-months" style={{ gridTemplateColumns: 'repeat(' + months.length + ', minmax(0, 1fr))' }} role="img" aria-label={'월별 정보계수: ' + months.map((m) => m.month + ' ' + signed(m.ic, 3)).join(', ')}>
                  {months.map((m) => (
                    <div key={m.month} {...chartValue(m.month + ' 정보계수 ' + signed(m.ic, 3))}>
                      <span className={m.ic >= 0 ? 'buy' : 'sell'} style={{ height: Math.max(4, (Math.abs(m.ic) / high) * 56) + 'px' }} />
                      <small>{signed(m.ic, 2)}</small>
                      <small>{m.month.slice(2).replace('-', '.')}</small>
                    </div>
                  ))}
                </div>
              </section>
            </>
          ) : (
            <section className="card">
              <p className="muted">아직 재지 않은 팩터입니다. 일봉을 채운 뒤 서버에서 다시 재면 나옵니다.</p>
            </section>
          )}
        </>
      )}
    </Frame>
  )
}
