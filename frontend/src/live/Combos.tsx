import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { Badge, DataTable, none } from '../strategy/Table'
import { Frame } from '../workspace/Frame'
import { onward } from '../workspace/nav'
import { ApiError, api, explain, todayKst } from './api'
import { grouped, ungrouped } from './number'
import { HelpTip } from './HelpTip'

interface BuilderFactor {
  key: string
  name: string
  kind: 'condition' | 'value'
  unit: string
}
interface Rule {
  factor: string
  op: '>=' | '<='
  value: string
}
interface Period {
  trades: number | null
  net_pnl_krw: number | null
  return_pct: number | null
  max_drawdown_pct: number | null
}
interface Combination {
  index: number
  rules: string
  description: string
  hold_days: number
  select: Period
  check: Period
  reason: 'select_loss' | 'check_loss' | 'drawdown' | 'few_trades' | null
  strategy_id: string | null
}
interface Trial {
  trial_id: string
  status: 'queued' | 'running' | 'succeeded' | 'failed'
  progress_pct: number
  error: string | null
  select_start: string
  select_end: string
  check_start: string
  check_end: string
  universe: { name: string | null; symbol_count: number }
  combination_count: number
  passed_count: number | null
  limits: { max_drawdown_pct: number; min_trades: number }
  combinations: Combination[]
}
const HOLDS = [0, 3, 5, 10]
const holdName = (days: number) => (days ? days + '거래일 보유' : '그날 청산')
const dot = (day: string) => day.replaceAll('-', '.')
const signed = (value: number | null) => (value === null ? null : (value > 0 ? '+' : '') + value.toFixed(2) + '%')
const tone = (value: number | null) => ((value ?? 0) > 0 ? 'buy' : (value ?? 0) < 0 ? 'sell' : undefined)

// Entry rules and exits are tried in every pairing over a chosen period and a later one that checks it. Only a pairing that held up on both becomes a strategy.
export function Combos({ params }: { params: URLSearchParams }) {
  const [factors, setFactors] = useState<BuilderFactor[]>([])
  const [groups, setGroups] = useState<{ group_id: string; name: string; items: unknown[] }[]>([])
  const [trials, setTrials] = useState<Trial[] | null>(null)
  const [loadError, setLoadError] = useState('')
  const [entries, setEntries] = useState<Rule[]>([])
  const [holds, setHolds] = useState<number[]>([0])
  const [form, setForm] = useState({ group: 'watch_all', selectStart: '', selectEnd: '', checkStart: '', checkEnd: '' })
  const [error, setError] = useState<{ field: string; text: string } | null>(null)
  const [busy, setBusy] = useState(false)
  const [naming, setNaming] = useState<Combination | null>(null)
  const [name, setName] = useState('')
  const [nameError, setNameError] = useState('')
  const formRef = useRef<HTMLFormElement>(null)
  const nameDialog = useRef<HTMLDialogElement>(null)
  const byKey = new Map(factors.map((f) => [f.key, f]))
  const shown = trials?.[0]
  const running = shown && (shown.status === 'queued' || shown.status === 'running')
  const loadTrials = () => api<{ trials: Trial[] }>('GET', '/combination-trials').then((r) => (setTrials(r.trials), setLoadError('')), (reason) => (setTrials((old) => old ?? []), setLoadError(explain(reason))))
  useEffect(() => {
    api<{ factors: BuilderFactor[] }>('GET', '/strategies/builder').then((r) => {
      setFactors(r.factors)
      const first = r.factors.find((f) => f.kind === 'condition') ?? r.factors[0]
      if (first) setEntries([{ factor: first.key, op: '>=', value: '' }])
    }, (reason) => setLoadError(explain(reason)))
    api<{ groups: { group_id: string; name: string; items: unknown[] }[] }>('GET', '/watch-groups').then((r) => setGroups(r.groups), () => undefined)
    loadTrials()
  }, [])
  // A trial runs behind the answer: its progress is asked again until it ends.
  useEffect(() => {
    if (!running) return
    const timer = setInterval(loadTrials, 3000)
    return () => clearInterval(timer)
  }, [running])
  const fail = (field: string, text: string) => (setError({ field, text }), formRef.current?.querySelector<HTMLElement>('[name="' + field + '"]')?.focus())
  const invalid = (field: string) => ({ 'aria-invalid': error?.field === field || undefined, 'aria-describedby': error?.field === field ? 'combo-error' : undefined })
  const change = (index: number, patch: Partial<Rule>) => (setEntries(entries.map((r, k) => (k === index ? { ...r, ...patch } : r))), setError(null))
  const set = (key: keyof typeof form) => (event: { target: { value: string } }) => (setForm({ ...form, [key]: event.target.value }), setError(null))
  const count = entries.length * holds.length
  async function run(event: FormEvent) {
    event.preventDefault()
    if (!entries.length) return fail('form', '진입 규칙을 하나 이상 추가하세요.')
    for (const [i, r] of entries.entries()) {
      if (byKey.get(r.factor)?.kind === 'value' && (r.value.trim() === '' || !Number.isFinite(Number(r.value)))) return fail('value-' + i, byKey.get(r.factor)!.name + '의 기준값을 숫자로 입력하세요.')
    }
    if (!holds.length) return fail('form', '청산 규칙을 하나 이상 고르세요.')
    if (count > 12) return fail('form', '조합은 12개까지입니다. 지금은 ' + count + '개입니다. 진입 규칙이나 청산 규칙을 줄이세요.')
    if (!form.selectStart || !form.selectEnd || form.selectStart > form.selectEnd) return fail('selectStart', '고른 기간의 시작일과 종료일을 순서대로 입력하세요.')
    if (!form.checkStart || !form.checkEnd || form.checkStart > form.checkEnd) return fail('checkStart', '확인 기간의 시작일과 종료일을 순서대로 입력하세요.')
    if (form.checkStart <= form.selectEnd) return fail('checkStart', '확인 기간은 고른 기간이 끝난 다음 날부터여야 합니다.')
    setBusy(true)
    try {
      await api('POST', '/combination-trials', {
        entries: entries.map((r) => [byKey.get(r.factor)?.kind === 'value' ? { factor: r.factor, op: r.op, value: Number(r.value) } : { factor: r.factor }]),
        exits: holds.map((hold_days) => ({ hold_days })),
        select_start: form.selectStart, select_end: form.selectEnd, check_start: form.checkStart, check_end: form.checkEnd,
        universe: form.group === 'watch_all' ? { kind: 'watch_all' } : { kind: 'watch_group', group_id: form.group },
      })
      setError(null)
      await loadTrials()
    } catch (reason) {
      const code = reason instanceof ApiError ? reason.code : ''
      const texts: Record<string, string> = {
        trial_running: '돌고 있는 시험이 있습니다. 끝난 뒤에 다시 실행하세요.',
        duplicate_rule: '같은 진입 규칙이 두 번 있습니다. 하나를 지우거나 바꾸세요.',
        universe_empty: '고른 대상에 종목이 없습니다. 관심종목을 추가하거나 다른 그룹을 고르세요.',
        universe_too_large: '대상 종목이 300개를 넘습니다. 더 작은 관심 그룹을 고르세요.',
        periods_overlap: '확인 기간은 고른 기간이 끝난 다음 날부터여야 합니다.',
        invalid_period: '기간을 다시 확인하세요. 종료일은 오늘보다 뒤일 수 없습니다.',
      }
      fail(code === 'periods_overlap' || code === 'invalid_period' ? 'checkStart' : code.startsWith('universe') ? 'group' : 'form', texts[code] ?? explain(reason))
    } finally {
      setBusy(false)
    }
  }
  function openName(c: Combination) {
    setNaming(c)
    setName('')
    setNameError('')
    nameDialog.current?.showModal()
  }
  async function register(event: FormEvent) {
    event.preventDefault()
    if (!naming || !shown) return
    if (!name.trim()) return setNameError('전략의 이름을 입력하세요.')
    try {
      const made = await api<{ strategy_id: string }>('POST', '/combination-trials/' + shown.trial_id + '/strategies', { index: naming.index, name: name.trim() })
      nameDialog.current?.close()
      location.hash = onward('combos', 'strategy', params, { strategy: made.strategy_id }).slice(1)
    } catch (reason) {
      setNameError(reason instanceof ApiError && reason.code === 'strategy_name_taken' ? '같은 이름의 전략이 있습니다. 다른 이름을 입력하세요.' : explain(reason))
    }
  }
  const reasonNames = (limits: Trial['limits']) => ({ select_loss: '고른 기간 손실', check_loss: '확인 기간 손실', drawdown: '낙폭 ' + limits.max_drawdown_pct + '% 초과', few_trades: '거래 ' + limits.min_trades + '건 미만' })
  return (
    <Frame screen="combos" title="규칙 조합 시험" params={params} caption="">
      <section className="card" aria-labelledby="combo-form-title">
        <div className="tip-head">
          <h2 id="combo-form-title">시험할 규칙</h2>
          <HelpTip about="규칙 조합 시험">
            <p>규칙마다 따로 시험합니다. 전날까지 규칙을 만족한 종목이 20일 최고가를 넘으면 삽니다. 규칙은 6개까지입니다.</p>
            <p>손절과 추적 청산은 모든 조합에 같게 걸립니다. 그날 청산은 15:20에 팔고, 보유는 그 거래일 뒤 15:20에 팝니다.</p>
            <p>고른 기간은 규칙을 고를 때 본 기간이고, 확인 기간은 그 뒤의 보지 않은 기간입니다. 두 기간에서 모두 버틴 조합만 전략으로 등록할 수 있습니다.</p>
          </HelpTip>
        </div>
        <form ref={formRef} className="work-form builder" noValidate onSubmit={run}>
          <div className="cond-list" role="group" aria-labelledby="combo-entries">
            <div className="list-head">
              <h3 id="combo-entries">진입 규칙 후보</h3>
              <button type="button" aria-label="진입 규칙 추가" disabled={!factors.length || entries.length >= 6} onClick={() => (setEntries([...entries, { factor: factors.find((f) => !entries.some((r) => r.factor === f.key))?.key ?? factors[0].key, op: '>=', value: '' }]), setError(null))}>
                <span className="plus" aria-hidden="true">
                  +
                </span>
                규칙 추가
              </button>
            </div>
            {entries.map((r, i) => {
              const f = byKey.get(r.factor)
              return (
                <div className="cond-row live-cond" key={i}>
                  <label>
                    <span className="visually-hidden">진입 규칙 {i + 1} 팩터</span>
                    <select value={r.factor} onChange={(e) => change(i, { factor: e.target.value })}>
                      {factors.map((x) => (
                        <option key={x.key} value={x.key}>
                          {x.name}
                        </option>
                      ))}
                    </select>
                  </label>
                  {f?.kind === 'value' ? (
                    <>
                      <label>
                        <span className="visually-hidden">진입 규칙 {i + 1} 기준값{f.unit ? ' (' + f.unit + ')' : ''}</span>
                        <input name={'value-' + i} type="text" inputMode="decimal" placeholder={'기준값' + (f.unit ? ' (' + f.unit + ')' : '')} value={grouped(r.value)} onChange={(e) => change(i, { value: ungrouped(e.target.value) })} {...invalid('value-' + i)} />
                      </label>
                      <label>
                        <span className="visually-hidden">진입 규칙 {i + 1} 견주는 방법</span>
                        <select value={r.op} onChange={(e) => change(i, { op: e.target.value as Rule['op'] })}>
                          <option value=">=">이상</option>
                          <option value="<=">이하</option>
                        </select>
                      </label>
                    </>
                  ) : (
                    <span className="muted cond-holds">성립하는 날</span>
                  )}
                  <button type="button" className="icon-button" aria-label={'진입 규칙 ' + (i + 1) + ' 삭제'} onClick={() => (setEntries(entries.filter((_, k) => k !== i)), setError(null))}>
                    ×
                  </button>
                </div>
              )
            })}
          </div>
          <fieldset className="check-group">
            <legend>청산 규칙 후보</legend>
            {HOLDS.map((days) => (
              <label className="check-line" key={days}>
                <input type="checkbox" checked={holds.includes(days)} onChange={(e) => (setHolds(e.target.checked ? [...holds, days].sort((a, b) => a - b) : holds.filter((d) => d !== days)), setError(null))} />
                {holdName(days)}
              </label>
            ))}
          </fieldset>
          <label>
            대상 종목
            <select name="group" value={form.group} onChange={set('group')} {...invalid('group')}>
              <option value="watch_all">관심종목 전체</option>
              {groups.map((g) => (
                <option key={g.group_id} value={g.group_id}>
                  {g.name} ({g.items.length}종목)
                </option>
              ))}
            </select>
          </label>
          <div className="run-fields">
            <label>
              고른 기간 시작일
              <input name="selectStart" type="date" value={form.selectStart} max={form.selectEnd || todayKst()} onChange={set('selectStart')} {...invalid('selectStart')} />
            </label>
            <label>
              고른 기간 종료일
              <input name="selectEnd" type="date" value={form.selectEnd} min={form.selectStart || undefined} max={todayKst()} onChange={set('selectEnd')} />
            </label>
            <label>
              확인 기간 시작일
              <input name="checkStart" type="date" value={form.checkStart} min={form.selectEnd || undefined} max={todayKst()} onChange={set('checkStart')} {...invalid('checkStart')} />
            </label>
            <label>
              확인 기간 종료일
              <input name="checkEnd" type="date" value={form.checkEnd} min={form.checkStart || undefined} max={todayKst()} onChange={set('checkEnd')} />
            </label>
          </div>
          <p className="notice" role="status">
            진입 규칙 {entries.length}개와 청산 규칙 {holds.length}개로 조합 {count}개를 두 기간에서 돌립니다. 주문은 보내지 않습니다.
          </p>
          {error && (
            <p id="combo-error" className="field-error" role="alert">
              {error.text}
            </p>
          )}
          <div className="work-actions">
            <a href="#/strategies">전략 목록</a>
            <button className="primary" disabled={busy || !!running || !factors.length}>
              {busy ? '요청 중' : running ? '시험 중' : '시험 실행'}
            </button>
          </div>
        </form>
      </section>
      {loadError && (
        <section className="card">
          <p role="alert">{loadError}</p>
        </section>
      )}
      {shown && (
        <section className="card" aria-labelledby="combo-result-title">
          <div className="list-head">
            <h2 id="combo-result-title">가장 최근 시험</h2>
            {shown.status === 'succeeded' ? <Badge tone={shown.passed_count ? 'ok' : 'none'}>{'통과 ' + shown.passed_count + '개'}</Badge> : shown.status === 'failed' ? <Badge tone="bad">실패</Badge> : <Badge tone="none">{'진행 ' + shown.progress_pct + '%'}</Badge>}
          </div>
          <p className="help">
            고른 기간 {dot(shown.select_start)}부터 {dot(shown.select_end)}까지, 확인 기간 {dot(shown.check_start)}부터 {dot(shown.check_end)}까지, {shown.universe.name ?? '고른 종목'} {shown.universe.symbol_count.toLocaleString('ko-KR')}종목.
          </p>
          {shown.status === 'failed' && <p role="alert">시험이 끝나지 못했습니다. {shown.error} 조건을 확인하고 다시 실행하세요.</p>}
          {running && <p role="status">조합 {shown.combination_count}개를 돌리고 있습니다. 끝나면 결과가 여기에 나옵니다.</p>}
          {shown.combinations.length > 0 && (
            <DataTable
              grid
              label="조합별 결과"
              columns={[{ label: '조합' }, { label: '고른 기간 수익률', numeric: true }, { label: '확인 기간 수익률', numeric: true }, { label: '거래', numeric: true, detail: true }, { label: '최대 낙폭', numeric: true, detail: true }, { label: '판정' }, { label: '등록', end: true }]}
              rows={shown.combinations.map((c) => {
                const drawdown = Math.max(c.select.max_drawdown_pct ?? 0, c.check.max_drawdown_pct ?? 0)
                return {
                  key: String(c.index),
                  cells: [
                    <span title={c.description}>{c.rules.split(';').map((rule) => byKey.get(rule.split(/[<>]=/)[0])?.name ?? rule).join(', ') + ' / ' + holdName(c.hold_days)}</span>,
                    c.select.return_pct === null ? none : <span className={tone(c.select.return_pct)}>{signed(c.select.return_pct)}</span>,
                    c.check.return_pct === null ? none : <span className={tone(c.check.return_pct)}>{signed(c.check.return_pct)}</span>,
                    (c.select.trades ?? 0) + '건, ' + (c.check.trades ?? 0) + '건',
                    drawdown.toFixed(2) + '%',
                    c.reason ? <Badge tone="bad">{reasonNames(shown.limits)[c.reason]}</Badge> : <Badge tone="ok">통과</Badge>,
                    c.strategy_id ? (
                      <a className="text-link" href={onward('combos', 'strategy', params, { strategy: c.strategy_id })}>
                        전략 보기
                      </a>
                    ) : c.reason ? (
                      none
                    ) : (
                      <button type="button" onClick={() => openName(c)}>
                        전략으로 등록
                      </button>
                    ),
                  ],
                }
              })}
            />
          )}
          {shown.status === 'succeeded' && <p className="help">판정은 처음 해당하는 사유 하나입니다. 고른 기간 손실, 확인 기간 손실, 낙폭 {shown.limits.max_drawdown_pct}% 초과, 고른 기간 거래 {shown.limits.min_trades}건 미만의 순서로 봅니다. 거래는 고른 기간, 확인 기간의 순서입니다.</p>}
        </section>
      )}
      <dialog ref={nameDialog} aria-labelledby="combo-name-title">
        <h2 id="combo-name-title">전략으로 등록</h2>
        <form className="work-form" noValidate onSubmit={register}>
          <p>{naming?.description}</p>
          <label>
            전략 이름
            <input name="name" type="text" maxLength={40} value={name} onChange={(e) => (setName(e.target.value), setNameError(''))} aria-invalid={!!nameError || undefined} aria-describedby={nameError ? 'combo-name-error' : undefined} />
          </label>
          <p className="help">미검증 상태의 전략으로 등록합니다. 배정하려면 백테스트 화면에서 정식 검증을 통과해야 합니다.</p>
          {nameError && (
            <p id="combo-name-error" className="field-error" role="alert">
              {nameError}
            </p>
          )}
          <div className="work-actions">
            <button type="button" onClick={() => nameDialog.current?.close()}>
              취소
            </button>
            <button className="primary">등록</button>
          </div>
        </form>
      </dialog>
    </Frame>
  )
}
