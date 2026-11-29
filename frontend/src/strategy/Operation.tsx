import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { Frame } from '../workspace/Frame'
import { backLink, onward } from '../workspace/nav'
import { recordAudit, saveValues, useWorkspaceValues } from '../workspace/state'
import { fills, sampleDate, won } from '../orders'
import { Badge, DataTable, SideMark, none } from './Table'
import {
  accounts,
  assignable,
  blocked,
  blockedReason,
  budgetOf,
  cashOf,
  dayLabel,
  flash,
  readFlash,
  clearFlash,
  knownDay,
  locked,
  nextDay,
  removeAssignment,
  runOf,
  saveAssignment,
  sessions,
  stock,
  stocks,
  tradingDays,
  useStrategyData,
  versionName,
} from './model'
import type { Assignment, Version } from './model'

function swap(screen: string, params: URLSearchParams, key: string, value: string) {
  const next = new URLSearchParams(params)
  if (value) next.set(key, value)
  else next.delete(key)
  location.replace('#/' + screen + (next.size ? '?' + next : ''))
}
const accountNamed = (name: string | null) => accounts.find((a) => a.name === name)
function useAccount(name: string) {
  const values = useWorkspaceValues()
  const account = accountNamed(name) ?? accounts[0]
  return {
    ...account,
    running: values[account.key + 'Automation'] === '운용 중',
    budget: budgetOf(account.name, values[account.key + 'Budget']),
    cash: cashOf(account.name),
  }
}
// Blocked assignments send no orders, so they do not use the limit.
const used = (list: Assignment[], versions: Version[], account: string, date: string, except = '') =>
  list
    .filter((a) => a.account === account && a.date === date && a.id !== except && !blocked(a, versions))
    .reduce((sum, a) => sum + a.amount, 0)

function ScopeFilters({ screen, params, account, date, all }: { screen: string; params: URLSearchParams; account: string; date: string; all?: boolean }) {
  return (
    <div className="scope-filters">
      <label>
        <span className="scope-name">계좌</span>
        <select value={account} onChange={(e) => swap(screen, params, 'account', e.target.value)}>
          {all && <option value="">전체 계좌</option>}
          {accounts.map((a) => (
            <option key={a.name} value={a.name}>
              {a.label}
            </option>
          ))}
        </select>
      </label>
      <label>
        <span className="scope-name">거래일</span>
        <select value={date} onChange={(e) => swap(screen, params, 'date', e.target.value)}>
          {tradingDays.map((d) => (
            <option key={d.date} value={d.date}>
              {d.label}
            </option>
          ))}
        </select>
      </label>
    </div>
  )
}

export function Monitor({ params }: { params: URLSearchParams }) {
  const { versions, assignments } = useStrategyData()
  const date = knownDay(params.get('date'), sampleDate)
  const account = useAccount(params.get('account') ?? '')
  const dialog = useRef<HTMLDialogElement>(null)
  const [notice, setNotice] = useState({ account: '', text: '' })
  const message = notice.account === account.name ? notice.text : ''
  const list = assignments
    .filter((a) => a.account === account.name && a.date === date)
    .sort((a, b) => a.session.localeCompare(b.session))
  const stopped = list.filter((a) => blocked(a, versions))
  const next = account.running ? '끄기' : '켜기'
  // What happened to each assignment: the fill of its order, or why nothing ran yet.
  const filled = list.flatMap((a) => fills.filter((f) => f.id === runOf(a.id)?.order))
  const waiting = list.filter((a) => !runOf(a.id) && !blocked(a, versions)).length
  const assignHref = '#/assign?' + new URLSearchParams({ account: account.name, date: locked({ date }) ? nextDay : date })
  return (
    <Frame screen="monitor" title="오늘의 운용" params={params} caption="배정한 전략이 회차마다 판단하고 주문한 현황입니다" scope={<ScopeFilters screen="monitor" params={params} account={account.name} date={date} />}>
      <section className="card account-state" aria-labelledby="account-state-title">
        <div className="section-head">
          <h2 id="account-state-title">
            {account.label} <Badge tone={account.running ? 'ok' : 'bad'}>{account.running ? '자동매매 운용 중' : '자동매매 중지'}</Badge>
          </h2>
          <button type="button" className={account.running ? undefined : 'primary'} onClick={() => dialog.current?.showModal()}>
            자동매매 {next}
          </button>
        </div>
        {!account.running && <p className="notice">자동매매가 꺼져 있어 새 주문을 보내지 않습니다. 이미 전송한 주문은 계속 추적합니다.</p>}
        {stopped.length > 0 && (
          <p className="notice warn">
            배정 {stopped.length}건은 버전의 채택이 풀려 주문을 보내지 않습니다. 배정 합계에서도 뺐습니다. 표의 수정 링크에서 버전을 다시 고르세요.
          </p>
        )}
        <dl className="state-grid">
          <div>
            <dt>배정한 전략</dt>
            <dd>{list.length}건</dd>
          </div>
          <div>
            <dt>주문 체결</dt>
            <dd>{filled.length}건</dd>
          </div>
          <div>
            <dt>평가 전</dt>
            <dd>{waiting}건</dd>
          </div>
          <div>
            <dt>체결 금액</dt>
            <dd>{won(filled.reduce((sum, f) => sum + f.amount, 0))}</dd>
          </div>
        </dl>
        <p className="work-status" role="status">
          {message}
        </p>
      </section>
      <dialog ref={dialog} aria-labelledby="automation-title">
        <h2 id="automation-title">
          {account.label} 자동매매 {next}
        </h2>
        <p>
          {account.running
            ? '새 자동주문을 보내지 않습니다. 이미 전송한 주문과 직접 낸 주문은 계속 추적합니다.'
            : '다음 회차부터 배정한 전략으로 자동주문을 보냅니다.'}
        </p>
        <div className="work-actions">
          <button type="button" autoFocus onClick={() => dialog.current?.close()}>
            취소
          </button>
          <button
            type="button"
            className={account.running ? 'danger-fill' : 'primary'}
            onClick={() => {
              saveValues({ [account.key + 'Automation']: account.running ? '중지' : '운용 중' }, '자동매매 ' + next)
              setNotice({ account: account.name, text: account.label + ' 자동매매를 ' + (account.running ? '껐습니다.' : '켰습니다.') })
              dialog.current?.close()
            }}
          >
            자동매매 {next}
          </button>
        </div>
      </dialog>
      <section className="card" aria-labelledby="assignments-title">
        <div className="section-head">
          <h2 id="assignments-title">
            {dayLabel(date)} 운용 현황 <small>{list.length}건</small>
          </h2>
          {list.length > 0 && (
            <a className="text-link" href={assignHref}>
              배정 변경
            </a>
          )}
        </div>
        {list.length ? (
          <DataTable
            grid
            label="운용 현황"
            title={1}
            columns={[
              { label: '시작 회차' },
              { label: '종목' },
              { label: '전략과 버전', detail: true },
              { label: '진행 상태' },
              { label: '배정액', numeric: true, detail: true },
              { label: '체결 금액', numeric: true },
              { label: '판단 기록', end: true, detail: true },
            ]}
            rows={list.map((a) => {
              const run = runOf(a.id)
              const stop = blocked(a, versions)
              const href = run ? onward('monitor', 'decision', params, { run: run.id }) : stop ? onward('monitor', 'assignment', params, { id: a.id }) : undefined
              return {
                key: a.id,
                href,
                cells: [
                  a.session,
                  stock(run?.code ?? a.code)?.name,
                  versionName(versions, run?.version ?? a.version),
                  run ? (
                    <>
                      <SideMark side={run.side} /> {run.quantity}주 {run.result}
                    </>
                  ) : stop ? (
                    <Badge tone="bad">배정 불가</Badge>
                  ) : account.running ? (
                    '평가 전'
                  ) : (
                    '자동매매 중지'
                  ),
                  won(run?.allocated ?? a.amount),
                  fills.find((f) => f.id === run?.order) ? won(fills.find((f) => f.id === run?.order)!.amount) : none,
                  href ? (
                    <a className="text-link" href={href}>
                      {run ? '판단 기록' : '수정'}
                      <span className="visually-hidden"> {stock(run?.code ?? a.code)?.name}</span>
                    </a>
                  ) : (
                    <span className="muted">아직 없음</span>
                  ),
                ],
              }
            })}
          />
        ) : (
          <div className="empty-state">
            <p>이 계좌와 거래일에 배정한 전략이 없어 운용할 것이 없습니다.</p>
            <a className={'button-link' + (account.running ? ' primary' : '')} href={assignHref}>
              전략 배정에서 배정하기
            </a>
          </div>
        )}
      </section>
    </Frame>
  )
}

export function AssignList({ params }: { params: URLSearchParams }) {
  const { versions, assignments } = useStrategyData()
  const date = knownDay(params.get('date'), nextDay)
  const account = accountNamed(params.get('account'))?.name ?? ''
  const [saved] = useState(() => readFlash().split('|'))
  useEffect(clearFlash, [])
  const list = assignments
    .filter((a) => a.date === date && (!account || a.account === account))
    .sort((a, b) => a.account.localeCompare(b.account) || a.session.localeCompare(b.session))
  const active = list.filter((a) => !blocked(a, versions))
  const rules = [...new Set(active.map((a) => a.version))].map((version) => ({
    version,
    total: active.filter((a) => a.version === version).reduce((sum, a) => sum + a.amount, 0),
    byAccount: accounts.map((acc) => active.filter((a) => a.version === version && a.account === acc.name).reduce((sum, a) => sum + a.amount, 0)),
  }))
  rules.sort((a, b) => b.total - a.total)
  const editable = !locked({ date })
  const values = useWorkspaceValues()
  // How much each account may use on this day, and how much of it is assigned.
  const limits = accounts
    .filter((acc) => !account || acc.name === account)
    .map((acc) => ({ ...acc, budget: budgetOf(acc.name, values[acc.key + 'Budget']), total: used(assignments, versions, acc.name, date), running: values[acc.key + 'Automation'] === '운용 중' }))
  const add = editable && (
    <a className="button-link primary" href={onward('assign', 'assignment', params)}>
      배정 추가
    </a>
  )
  return (
    <Frame
      screen="assign"
      title="전략 배정"
      params={params}
      caption="거래일마다 계좌와 종목에 전략과 금액을 정합니다"
      scope={<ScopeFilters screen="assign" params={params} account={account} date={date} all />}
    >
      <section className="card" aria-labelledby="limit-title">
        <h2 id="limit-title">
          계좌별 한도와 배정 <small>{dayLabel(date)}</small>
        </h2>
        {limits
          .filter((l) => l.total > l.budget)
          .map((l) => (
            <p className="notice warn" role="alert" key={l.name}>
              {l.name}의 배정 합계가 운용 한도를 {won(l.total - l.budget)} 넘었습니다. {editable ? '배정을 줄이거나 운용 한도를 올리세요.' : '이 거래일의 배정은 바꿀 수 없으니 계좌 운용 한도를 확인하세요.'}
            </p>
          ))}
        <DataTable
          compact
          grid
          label="계좌별 한도와 배정"
          columns={[{ label: '계좌' }, { label: '자동매매', detail: true }, { label: '운용 한도', numeric: true }, { label: '배정 합계', numeric: true }, { label: '남은 한도', numeric: true }]}
          rows={limits.map((l) => ({
            key: l.name,
            cells: [l.label, <Badge tone={l.running ? 'ok' : 'bad'}>{l.running ? '운용 중' : '중지'}</Badge>, won(l.budget), won(l.total), <strong>{won(Math.max(0, l.budget - l.total))}</strong>],
          }))}
        />
      </section>
      <section className="card" aria-labelledby="assignment-rows-title">
        {!editable && <p className="notice">이 거래일은 회차가 이미 시작돼 배정을 바꿀 수 없습니다. 다음 거래일을 선택해 배정하세요.</p>}
        <div className="section-head">
          <h2 id="assignment-rows-title">
            종목별 배정 내역 <small>{list.length}건</small>
          </h2>
          {list.length > 0 && add}
        </div>
        <p className="work-status" role="status">
          {saved[1]}
        </p>
        {list.length ? (
          <DataTable
            grid
            label="종목별 배정 내역"
            title={2}
            columns={[{ label: '계좌', detail: true }, { label: '시작 회차' }, { label: '종목' }, { label: '전략과 버전' }, { label: '배정액', numeric: true }, { label: '변경', end: true, detail: true }]}
            rows={list.map((a) => {
              const href = editable ? onward('assign', 'assignment', params, { id: a.id }) : undefined
              return {
                key: a.id,
                href,
                tone: a.id === saved[0] ? ('saved' as const) : undefined,
                cells: [
                  a.account,
                  a.session,
                  stock(a.code)?.name,
                  <>
                    {versionName(versions, a.version)} {blocked(a, versions) && <Badge tone="bad">배정 불가</Badge>}
                  </>,
                  won(a.amount),
                  href ? (
                    <a className="text-link" href={href}>
                      수정<span className="visually-hidden"> {stock(a.code)?.name}</span>
                    </a>
                  ) : (
                    <span className="muted">변경 불가</span>
                  ),
                ],
              }
            })}
          />
        ) : (
          <div className="empty-state">
            <p>{dayLabel(date)}에 배정한 전략이 없습니다.</p>
            {add}
          </div>
        )}
      </section>
      {rules.length > 0 && (
        <section className="card" aria-labelledby="rule-total-title">
          <h2 id="rule-total-title">전략별 배정 금액</h2>
          <DataTable
            compact
            grid
            label="전략별 배정 금액"
            columns={[{ label: '전략과 버전' }, { label: '배정 총액', numeric: true }, ...accounts.map((a) => ({ label: a.name, numeric: true }))]}
            rows={rules.map((rule) => ({
              key: rule.version,
              cells: [versionName(versions, rule.version), <strong>{won(rule.total)}</strong>, ...rule.byAccount.map((amount) => won(amount))],
            }))}
          />
        </section>
      )}
    </Frame>
  )
}

export function AssignForm({ params }: { params: URLSearchParams }) {
  const { versions, assignments } = useStrategyData()
  const id = params.get('id')
  const existing = assignments.find((a) => a.id === id)
  if (id && !existing)
    return (
      <Frame screen="assignment" title="배정 수정" params={params}>
        <section className="card">
          <div className="empty-state">
            <p>배정을 찾을 수 없습니다. 삭제했거나 주소가 바뀌었습니다.</p>
            <a className="button-link" href="#/assign">
              전략 배정
            </a>
          </div>
        </section>
      </Frame>
    )
  if (existing && locked(existing))
    return (
      <Frame screen="assignment" title="배정 보기" params={params}>
        <section className="card form-card">
          <h2>{dayLabel(existing.date)} 배정</h2>
          <p className="notice">회차가 이미 시작된 배정은 바꾸거나 삭제할 수 없습니다. 다음 거래일의 배정을 바꾸세요.</p>
          <dl className="work-facts">
            <div>
              <dt>계좌</dt>
              <dd>{accountNamed(existing.account)?.label}</dd>
            </div>
            <div>
              <dt>시작 회차</dt>
              <dd>{existing.session}</dd>
            </div>
            <div>
              <dt>전략과 버전</dt>
              <dd>{versionName(versions, existing.version)}</dd>
            </div>
            <div>
              <dt>종목</dt>
              <dd>{stock(existing.code)?.name}</dd>
            </div>
            <div>
              <dt>배정액</dt>
              <dd>{won(existing.amount)}</dd>
            </div>
          </dl>
          <div className="work-actions">
            <a href={'#/assign?' + new URLSearchParams({ date: existing.date })}>{dayLabel(existing.date)} 배정 목록</a>
          </div>
        </section>
      </Frame>
    )
  return <AssignFields key={(id ?? 'new') + (params.get('version') ?? '')} params={params} existing={existing} />
}

function AssignFields({ params, existing }: { params: URLSearchParams; existing?: Assignment }) {
  const { versions, assignments } = useStrategyData()
  const choices = versions.filter(assignable)
  const blocked = versions.filter((v) => !assignable(v))
  const wanted = existing?.version ?? params.get('version')
  const requested = versions.find((v) => v.id === wanted)
  const [form, setForm] = useState({
    account: existing?.account ?? accountNamed(params.get('account'))?.name ?? accounts[0].name,
    session: existing?.session ?? sessions[0],
    version: requested ? (assignable(requested) ? requested.id : '') : (choices[0]?.id ?? ''),
    code: existing?.code ?? stocks[0].code,
    amount: existing ? String(existing.amount) : '',
  })
  const [error, setError] = useState<{ field: 'version' | 'amount' | 'form'; text: string } | null>(null)
  const caret = useRef<number | null>(null)
  const dialog = useRef<HTMLDialogElement>(null)
  const versionField = useRef<HTMLSelectElement>(null)
  const amountField = useRef<HTMLInputElement>(null)
  const date = existing?.date ?? nextDay
  const account = useAccount(form.account)
  const others = used(assignments, versions, form.account, date, existing?.id)
  const available = Math.max(0, Math.min(account.budget - others, account.cash))
  const set = (key: keyof typeof form) => (e: { target: { value: string } }) => {
    setForm({ ...form, [key]: e.target.value })
    setError(null)
  }
  function fail(field: 'version' | 'amount' | 'form', text: string) {
    setError({ field, text })
    ;(field === 'amount' ? amountField : versionField).current?.focus()
  }
  const back = backLink('assignment', params)!
  // The list keeps its account filter, moved to the saved account so the saved row is visible.
  const done = () => (location.hash = '/assign?' + new URLSearchParams({ date, ...(params.get('account') && { account: form.account }) }))
  const digits = form.amount.trim().replaceAll(',', '')
  const shown = /^\d+$/.test(digits) ? digits.replace(/^0+(?=\d)/, '').replace(/\B(?=(\d{3})+$)/g, ',') : form.amount
  // Reformatting moves the caret to the end, so put it back after the same number of digits.
  useLayoutEffect(() => {
    const field = amountField.current
    if (caret.current === null || !field || !/^[\d,]*$/.test(shown)) return
    let index = 0
    for (let left = caret.current; left > 0 && index < shown.length; index++) if (shown[index] !== ',') left--
    field.setSelectionRange(index, index)
    caret.current = null
  })
  return (
    <Frame screen="assignment" title={existing ? '배정 수정' : '배정 추가'} params={params}>
      <section className="card form-card">
        <h2>{dayLabel(date)} 배정</h2>
        {wanted && !requested && <p className="notice warn">요청한 전략 버전을 찾을 수 없습니다. 아래에서 버전을 고르세요.</p>}
        {requested && !assignable(requested) && (
          <p className="notice warn">
            {versionName(versions, requested.id)}은 배정할 수 없습니다. {blockedReason(requested)}{' '}
            <a className="text-link" href={'#/research?version=' + requested.id}>
              퀀트 연구
            </a>
            에서 검증하거나 다른 버전을 고르세요.
          </p>
        )}
        <form
          className="work-form"
          noValidate
          onSubmit={(event) => {
            event.preventDefault()
            if (!form.version) return fail('version', '배정할 전략 버전을 선택하세요.')
            if (!digits) return fail('amount', '배정 금액을 입력하세요. 예: 500,000')
            if (!/^\d+$/.test(digits)) return fail('amount', '배정 금액은 숫자만 입력하세요. 예: 500,000')
            if (digits.replace(/^0+/, '').length > 12) return fail('amount', '배정 금액이 너무 큽니다. 배정 가능액은 ' + won(available) + '입니다.')
            const amount = Number(digits)
            if (amount <= 0) return fail('amount', '배정 금액을 1원 이상으로 입력하세요.')
            if (assignments.some((a) => a.id !== existing?.id && a.account === form.account && a.date === date && a.session === form.session && a.version === form.version && a.code === form.code))
              return fail('form', '같은 계좌, 회차, 버전, 종목의 배정이 이미 있습니다. 그 배정을 수정하세요.')
            if (amount > available) return fail('amount', '배정 가능액 ' + won(available) + '을 넘습니다. 금액을 줄이거나 계좌 운용 한도를 바꾸세요.')
            const saved = saveAssignment({ id: existing?.id, account: form.account, date, session: form.session, version: form.version, code: form.code, amount })
            recordAudit(existing ? '전략 배정 수정' : '전략 배정 추가', [
              { field: form.account + ' ' + versionName(versions, form.version) + ' ' + stock(form.code)?.name, before: existing ? won(existing.amount) : '없음', after: won(amount) },
            ])
            flash(saved + '|배정을 저장했습니다. ' + versionName(versions, form.version) + ', ' + stock(form.code)?.name + ', ' + won(amount))
            done()
          }}
        >
          <label>
            계좌
            <select value={form.account} onChange={set('account')}>
              {accounts.map((a) => (
                <option key={a.name} value={a.name}>
                  {a.label}
                </option>
              ))}
            </select>
          </label>
          {!account.running && <p className="notice">자동매매가 꺼진 계좌입니다. 켜기 전에는 이 배정으로 주문을 보내지 않습니다.</p>}
          <label>
            시작 회차
            <select value={form.session} onChange={set('session')}>
              {sessions.map((s) => (
                <option key={s}>{s}</option>
              ))}
            </select>
          </label>
          <label>
            전략 버전
            <select ref={versionField} value={form.version} onChange={set('version')} aria-describedby="version-help version-error" aria-invalid={error?.field === 'version'}>
              {!form.version && <option value="">버전을 선택하세요</option>}
              {choices.map((v) => (
                <option key={v.id} value={v.id}>
                  {versionName(versions, v.id)}
                </option>
              ))}
            </select>
          </label>
          {error?.field === 'version' && (
            <p id="version-error" className="field-error" role="alert">
              {error.text}
            </p>
          )}
          <p id="version-help" className="help">
            검증을 통과하고 채택한 버전만 고를 수 있습니다.
            {blocked.length > 0 && (
              <>
                {' '}
                배정할 수 없는 버전 {blocked.length}개의 사유는{' '}
                <a className="text-link" href="#/strategies">
                  전략 목록
                </a>
                에 있습니다.
              </>
            )}
          </p>
          <label>
            종목
            <select value={form.code} onChange={set('code')}>
              {stocks.map((s) => (
                <option key={s.code} value={s.code}>
                  {s.name} ({s.code})
                </option>
              ))}
            </select>
          </label>
          <label>
            배정 금액 (원)
            <input
              ref={amountField}
              type="text"
              inputMode="numeric"
              autoComplete="off"
              placeholder="예: 500,000"
              value={shown}
              onChange={(e) => {
                caret.current = e.target.value.slice(0, e.target.selectionStart ?? 0).replace(/\D/g, '').length
                set('amount')(e)
              }}
              aria-describedby="amount-error amount-help"
              aria-invalid={error?.field === 'amount'}
            />
          </label>
          {error?.field === 'amount' && (
            <p id="amount-error" className="field-error" role="alert">
              {error.text}
            </p>
          )}
          <p id="amount-help" className="help">
            배정 가능액 {won(available)}. 운용 한도 {won(account.budget)}에서 이 거래일의 다른 배정 {won(others)}을 뺀 금액과 예수금 {won(account.cash)} 중 작은 값입니다.
          </p>
          {error?.field === 'form' && (
            <p className="field-error" role="alert">
              {error.text}
            </p>
          )}
          <div className="work-actions">
            <button className="primary">배정 저장</button>
            <a href={back[0]}>취소</a>
            {existing && (
              <button type="button" className="danger" onClick={() => dialog.current?.showModal()}>
                배정 삭제
              </button>
            )}
          </div>
        </form>
      </section>
      {existing && (
        <dialog ref={dialog} aria-labelledby="remove-title">
          <h2 id="remove-title">배정 삭제</h2>
          <p>
            {versionName(versions, existing.version)}, {stock(existing.code)?.name}, {won(existing.amount)} 배정을 삭제합니다. 이 거래일에 이 배정으로는 주문을 보내지 않습니다.
          </p>
          <div className="work-actions">
            <button type="button" autoFocus onClick={() => dialog.current?.close()}>
              취소
            </button>
            <button
              type="button"
              className="danger-fill"
              onClick={() => {
                removeAssignment(existing.id)
                recordAudit('전략 배정 삭제', [{ field: existing.account + ' ' + versionName(versions, existing.version) + ' ' + stock(existing.code)?.name, before: won(existing.amount), after: '없음' }])
                flash('|배정을 삭제했습니다. ' + versionName(versions, existing.version) + ', ' + stock(existing.code)?.name)
                done()
              }}
            >
              배정 삭제
            </button>
          </div>
        </dialog>
      )}
    </Frame>
  )
}
