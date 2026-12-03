import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { won } from '../orders'
import { Badge, DataTable, none } from '../strategy/Table'
import { Frame } from '../workspace/Frame'
import { ApiError, api, explain, stamp } from './api'
import { grouped, ungrouped } from './number'
import { Icon } from './icons'
import { readOnly } from './session'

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
      <div className="goal-layout">
        <section className="card" aria-labelledby="goal-title">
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
                value={grouped(target)}
                disabled={saved === undefined}
                aria-invalid={!!error}
                aria-describedby={(error ? 'goal-error ' : '') + 'goal-help'}
                onChange={(e) => (setTarget(ungrouped(e.target.value)), setError(''), setMessage(''))}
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
              <button className="primary" disabled={saved === undefined}>
                목표 저장
              </button>
            </div>
          </form>
          <p className="work-status" role="status">
            {message}
          </p>
        </section>
        <section className="card goal-summary" aria-labelledby="goal-preview-title">
          <h2 id="goal-preview-title">목표 금액 미리보기</h2>
          <dl className="work-facts">
            <div>
              <dt>기준 운용 자산 (지난주 말)</dt>
              <dd>{base === null ? '기록 없음' : won(base)}</dd>
            </div>
            <div>
              <dt>입력한 주간 목표</dt>
              <dd>{Number.isFinite(number) && number > 0 ? number.toFixed(2) + '%' : '목표 없음'}</dd>
            </div>
            <div>
              <dt>목표 수익 금액</dt>
              <dd className="goal-preview-amount">
                {base === null ? '계산 불가' : Number.isFinite(number) && number > 0 ? won(Math.round((base * number) / 100)) : '0원'}
              </dd>
            </div>
          </dl>
          <p className="goal-link-row">
            <a className="text-link" href="#/dashboard">
              대시보드의 이번 주 수익률
            </a>
          </p>
        </section>
      </div>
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
          통과 조건 {data && <Badge tone={data.custom ? 'ok' : 'none'}>{data.custom ? '저장한 기준' : '기본값'}</Badge>}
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
                  value={grouped(draft?.[key])}
                  disabled={!draft}
                  aria-invalid={error?.field === key || undefined}
                  aria-describedby={'criteria-help-' + key + (error?.field === key ? ' criteria-error' : '')}
                  onChange={(e) => (setDraft({ ...draft!, [key]: ungrouped(e.target.value) }), setError(null), setMessage(''))}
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

interface Service {
  provider: string
  // key: a service reached with a stored key. agent: a coding agent signed in on the server, such as Claude Code. It has no key.
  access?: 'key' | 'agent'
  installed?: boolean | null
  name: string
  category: 'data' | 'ai'
  purpose: string
  configured: boolean
  key_hint: string | null
  verified_at: string | null
}
interface AiChoice {
  provider: string | null
  model: string | null
}
const categoryNames = { data: '자료', ai: 'AI' } as const
// Where each key comes from and what it looks like, for the key dialog.
const keyHelp: Record<string, string> = {
  dart: 'opendart.fss.or.kr에서 받은 40자 인증키입니다.',
  tavily: 'app.tavily.com에서 받은 키입니다. tvly로 시작합니다.',
  finnhub: 'finnhub.io의 대시보드에 있는 API 키입니다.',
  anthropic: 'console.anthropic.com에서 만든 API 키입니다.',
  openai: 'platform.openai.com에서 만든 API 키입니다.',
  google: 'aistudio.google.com에서 만든 Gemini API 키입니다.',
}

// Every outside service that is not a broker, in one table: its key, and for the language models which one to use.
export function Services({ params }: { params: URLSearchParams }) {
  const [services, setServices] = useState<Service[] | null>(null)
  const [ai, setAi] = useState<AiChoice>({ provider: null, model: null })
  const [pick, setPick] = useState<AiChoice>({ provider: null, model: null })
  const [models, setModels] = useState<{ id: string; name: string }[] | null>(null)
  const [editing, setEditing] = useState<Service | null>(null)
  const [removing, setRemoving] = useState<Service | null>(null)
  const [key, setKey] = useState('')
  const [formError, setFormError] = useState('')
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  const [busy, setBusy] = useState('')
  const dialog = useRef<HTMLDialogElement>(null)
  const removeDialog = useRef<HTMLDialogElement>(null)
  const field = useRef<HTMLInputElement>(null)
  const viewer = readOnly()
  const told = (reason: unknown) => explain(reason) + (reason instanceof ApiError && reason.detail ? ' (' + reason.detail + ')' : '')
  const load = () =>
    api<{ services: Service[]; ai: AiChoice }>('GET', '/settings/service-keys').then(
      (r) => (setServices(r.services), setAi(r.ai), setPick(r.ai)),
      (reason) => setError(explain(reason)),
    )
  useEffect(() => {
    load()
  }, [])
  // The models of a service are asked from the service itself, with the stored key.
  useEffect(() => {
    setModels(null)
    if (!pick.provider) return
    let current = true
    api<{ models: { id: string; name: string }[] }>('GET', '/settings/service-keys/' + pick.provider + '/models').then(
      (r) => current && setModels(r.models),
      (reason) => current && (setModels([]), setError(told(reason))),
    )
    return () => {
      current = false
    }
  }, [pick.provider])
  function open(s: Service) {
    setEditing(s)
    setKey('')
    setFormError('')
    dialog.current?.showModal()
  }
  async function save(event: FormEvent) {
    event.preventDefault()
    if (!editing) return
    if (!key.trim()) return (setFormError('키를 입력하세요.'), field.current?.focus())
    setBusy(editing.provider)
    try {
      await api<Service>('PUT', '/settings/service-keys/' + editing.provider, { api_key: key.trim() })
      dialog.current?.close()
      setKey('')
      setError('')
      setMessage(editing.name + ' 키를 확인하고 저장했습니다.')
      await load()
    } catch (reason) {
      setFormError(told(reason))
      field.current?.focus()
    } finally {
      setBusy('')
    }
  }
  async function act(s: Service, work: () => Promise<unknown>, done: string) {
    setBusy(s.provider)
    setError('')
    setMessage('')
    try {
      await work()
      setMessage(done)
      await load()
    } catch (reason) {
      setError(s.name + ': ' + told(reason))
    } finally {
      setBusy('')
    }
  }
  async function saveAi(event: FormEvent) {
    event.preventDefault()
    if (pick.provider && !pick.model) return setError('모델을 고르세요.')
    try {
      const saved = await api<AiChoice>('PUT', '/settings/ai', { provider: pick.provider, model: pick.provider ? pick.model : null })
      setAi(saved)
      setPick(saved)
      setError('')
      setMessage(saved.provider ? '리포트와 판단에 ' + (services ?? []).find((s) => s.provider === saved.provider)?.name + '의 ' + saved.model + '을(를) 씁니다.' : 'AI를 고르지 않은 상태로 저장했습니다.')
    } catch (reason) {
      setError(told(reason))
    }
  }
  const usable = (services ?? []).filter((s) => s.category === 'ai' && s.configured)
  const changed = pick.provider !== ai.provider || pick.model !== ai.model
  return (
    <Frame screen="services" title="외부 서비스 연동" params={params} caption="증권사 키는 계좌 연결에, 알림 주소는 알림에 있습니다">
      <section className="card" aria-labelledby="services-title">
        <div className="list-head">
          <h2 id="services-title">서비스와 키</h2>
          <small>키는 저장할 때 그 서비스에 물어 확인하고, 마지막 네 글자만 보여 줍니다. Claude Code, Codex, Gemini CLI는 키 없이 서버에 로그인된 것을 씁니다.</small>
        </div>
        {services === null ? (
          !error && <p role="status">불러오는 중입니다.</p>
        ) : (
          <DataTable
            grid
            label="외부 서비스"
            columns={[{ label: '서비스' }, { label: '구분', detail: true }, { label: '용도', detail: true }, { label: '상태' }, { label: '키', detail: true }, { label: '마지막 확인', detail: true }, { label: '관리', end: true }]}
            rows={services.map((s) => ({
              key: s.provider,
              cells: [
                <strong>{s.name}</strong>,
                categoryNames[s.category],
                s.purpose,
                <Badge tone={s.configured ? 'ok' : 'none'}>{s.configured ? '연결됨' : s.access !== 'agent' ? '키 없음' : s.installed ? '확인 전' : '설치 안 됨'}</Badge>,
                s.access === 'agent' ? '서버의 로그인' : (s.key_hint ?? none),
                s.verified_at ? stamp(s.verified_at) : none,
                viewer ? (
                  none
                ) : (
                  <span className="row-tools">
                    {/* An agent has no key to enter: checking it once is what connects it. Its slot stays, so the tools of every row line up. */}
                    <button type="button" className="tool-button compact" aria-label={s.name + (s.configured ? ' 키 바꾸기' : ' 키 입력')} title={s.configured ? '키 바꾸기' : '키 입력'} onClick={() => open(s)}
                      style={s.access === 'agent' ? { visibility: 'hidden' } : undefined} disabled={s.access === 'agent'}>
                      <Icon name="key" />
                      <span className="tool-label">{s.configured ? '키 변경' : '키 입력'}</span>
                    </button>
                    <button type="button" className="tool-button compact" aria-label={s.name + ' 연결 확인'} title={busy === s.provider ? '확인하는 중' : '연결 확인'} disabled={(s.access === 'agent' ? !s.installed : !s.configured) || busy === s.provider}
                      onClick={() => act(s, () => api('POST', '/settings/service-keys/' + s.provider + '/checks'), s.access === 'agent' ? s.name + '가 답했습니다. 사용할 AI로 고를 수 있습니다.' : s.name + '가 저장한 키를 받아 주었습니다.')}>
                      <Icon name="refresh" />
                      <span className="tool-label">확인</span>
                    </button>
                    <button type="button" className="tool-button compact danger" aria-label={s.name + (s.access === 'agent' ? ' 연결 해제' : ' 키 삭제')} title={s.access === 'agent' ? '연결 해제' : '키 삭제'} disabled={!s.configured || busy === s.provider} onClick={() => (setRemoving(s), removeDialog.current?.showModal())}>
                      <Icon name="trash" />
                      <span className="tool-label">{s.access === 'agent' ? '해제' : '삭제'}</span>
                    </button>
                  </span>
                ),
              ],
            }))}
          />
        )}
        {error && (
          <p className="field-error" role="alert">
            {error}
          </p>
        )}
        <p className="work-status" role="status">
          {message}
        </p>
      </section>
      <section className="card" aria-labelledby="ai-title">
        <div className="list-head">
          <h2 id="ai-title">
            사용할 AI <Badge tone={ai.provider ? 'ok' : 'none'}>{ai.provider ? (services ?? []).find((s) => s.provider === ai.provider)?.name + ', ' + ai.model : '고르지 않음'}</Badge>
          </h2>
          <small>주간과 종목 리포트, 복기 질문, 회차와 하루 설명의 글에 씁니다.</small>
        </div>
        {services === null ? (
          error && (
            <button type="button" onClick={() => (setError(''), load())}>
              다시 시도
            </button>
          )
        ) : !usable.length ? (
          <p className="muted">키를 저장한 AI 서비스가 없습니다. 위 표에서 Anthropic, OpenAI, Google 가운데 하나의 키를 넣으면 모델을 고를 수 있습니다.</p>
        ) : (
          <form className="run-form" noValidate onSubmit={saveAi}>
            <div className="run-fields">
              <label>
                AI 서비스
                <select value={pick.provider ?? ''} disabled={viewer} onChange={(e) => (setPick({ provider: e.target.value || null, model: null }), setError(''), setMessage(''))}>
                  <option value="">고르지 않음</option>
                  {usable.map((s) => (
                    <option key={s.provider} value={s.provider}>
                      {s.name}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                모델
                <select value={pick.model ?? ''} disabled={viewer || !pick.provider || !models?.length} onChange={(e) => (setPick({ ...pick, model: e.target.value || null }), setError(''), setMessage(''))}>
                  <option value="">{!pick.provider ? '서비스를 먼저 고르세요' : models === null ? '모델을 불러오는 중' : '모델을 고르세요'}</option>
                  {/* A saved model the service no longer lists stays visible, so the choice is not lost silently. */}
                  {pick.model && models && !models.some((m) => m.id === pick.model) && <option value={pick.model}>{pick.model}</option>}
                  {(models ?? []).map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.name === m.id ? m.id : m.name + ' (' + m.id + ')'}
                    </option>
                  ))}
                </select>
              </label>
            </div>
            {!viewer && (
              <div className="work-actions">
                <button className="primary" disabled={!changed}>
                  AI 저장
                </button>
              </div>
            )}
          </form>
        )}
      </section>
      <dialog ref={dialog} aria-labelledby="service-key-title">
        <h2 id="service-key-title">{editing ? editing.name + (editing.configured ? ' 키 바꾸기' : ' 키 입력') : ''}</h2>
        <form className="work-form" noValidate onSubmit={save}>
          <label>
            {editing?.category === 'ai' ? 'API 키' : '인증키'}
            <input ref={field} type="password" autoComplete="off" spellCheck={false} value={key} aria-invalid={!!formError || undefined} aria-describedby={'service-key-help' + (formError ? ' service-key-error' : '')} onChange={(e) => (setKey(e.target.value), setFormError(''))} />
          </label>
          <p id="service-key-help" className="help">
            {editing ? keyHelp[editing.provider] : ''} 저장할 때 서비스에 한 번 물어 확인합니다. 틀린 키는 저장하지 않습니다.
          </p>
          {formError && (
            <p id="service-key-error" className="field-error" role="alert">
              {formError}
            </p>
          )}
          <div className="work-actions">
            <button type="button" onClick={() => dialog.current?.close()}>
              취소
            </button>
            <button className="primary" disabled={!!busy}>
              {busy ? '확인 중' : '확인하고 저장'}
            </button>
          </div>
        </form>
      </dialog>
      <dialog ref={removeDialog} aria-labelledby="service-remove-title">
        <h2 id="service-remove-title">{removing?.access === 'agent' ? '연결 해제' : '키 삭제'}</h2>
        <p>
          {removing?.access === 'agent' ? removing.name + '의 연결을 해제합니다. 서버의 로그인은 그대로 남습니다.' : removing?.name + ' 키를 삭제합니다.'}
          {removing && removing.provider === ai.provider ? ' 이 서비스를 사용할 AI로 골라 두었으므로 그 선택도 없어집니다.' : ''}
        </p>
        <div className="work-actions">
          <button type="button" autoFocus onClick={() => removeDialog.current?.close()}>
            취소
          </button>
          <button type="button" className="danger-fill" onClick={() => (removeDialog.current?.close(), removing && act(removing, () => api('DELETE', '/settings/service-keys/' + removing.provider), removing.name + (removing.access === 'agent' ? '의 연결을 해제했습니다.' : ' 키를 지웠습니다.')))}>
            {removing?.access === 'agent' ? '해제' : '삭제'}
          </button>
        </div>
      </dialog>
    </Frame>
  )
}
