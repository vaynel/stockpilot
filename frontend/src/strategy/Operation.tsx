import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { Frame, Sheet } from '../workspace/Frame'
import { backLink, onward } from '../workspace/nav'
import { recordAudit, saveValues, useWorkspaceValues } from '../workspace/state'
import { fills, realizedOf, sampleDate, won } from '../orders'
import { signedWon } from '../portfolioData'
import { Limits } from '../settings/Settings'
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
  nextCheck,
  readFlash,
  clearFlash,
  knownDay,
  locked,
  nextDay,
  removeAssignment,
  runOf,
  saveAssignment,
  sessions,
  feedLimit,
  stockGroups,
  stock,
  targetName,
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
// Blocked, paused and paper assignments send no orders, so they do not use the limit.
const used = (list: Assignment[], versions: Version[], account: string, except = '') =>
  list
    .filter((a) => a.account === account && a.id !== except && !a.paused && a.mode === '실전' && !blocked(a, versions))
    .reduce((sum, a) => sum + a.amount, 0)
const numberOf = (text: string) => Number(text.replace(/\D/g, ''))

function AccountScope({ screen, params, account }: { screen: string; params: URLSearchParams; account: string }) {
  return (
    <div className="card-scope">
      <label>
        <span className="visually-hidden">계좌</span>
        <select value={account} onChange={(e) => swap(screen, params, 'account', e.target.value)}>
          {accounts.map((a) => (
            <option key={a.name} value={a.name}>
              {a.label}
            </option>
          ))}
        </select>
      </label>
    </div>
  )
}
// Why an assignment is or is not sending orders. One wording for the status screen and the setting screen.
function StateOf({ a, versions, running }: { a: Assignment; versions: Version[]; running: boolean }) {
  const version = versions.find((v) => v.id === a.version)
  if (version && blocked(a, versions))
    return (
      <span title={blockedReason(version)}>
        <Badge tone="bad">자동 중지</Badge>
      </span>
    )
  if (a.paused) return <Badge tone="none">일시 중지</Badge>
  if (!running) return <Badge tone="none">자동매매 꺼짐</Badge>
  if (!locked(a)) return <Badge tone="none">다음 거래일부터</Badge>
  if (a.mode === '모의') return <Badge tone="none">모의 운용</Badge>
  return <Badge tone="ok">운용</Badge>
}

// Status only: what the approved strategies decided and ordered today. Nothing is set on this screen.
export function Monitor({ params }: { params: URLSearchParams }) {
  const { versions, assignments } = useStrategyData()
  const values = useWorkspaceValues()
  const account = useAccount(params.get('account') ?? '')
  const list = assignments.filter((a) => a.account === account.name).sort((a, b) => a.session.localeCompare(b.session))
  const fillOf = (a: Assignment) => fills.find((f) => f.id === runOf(a.id)?.order)
  const filled = list.flatMap((a) => fillOf(a) ?? [])
  const waiting = list.filter((a) => !runOf(a.id) && locked(a) && !a.paused && !blocked(a, versions) && account.running).length
  const profit = realizedOf(filled)
  const lossLimit = numberOf(values[account.key + 'LossLimit'])
  const assignHref = '#/assign?' + new URLSearchParams({ account: account.name })
  return (
    <Frame
      screen="monitor"
      title="오늘의 운용"
      params={params}
      caption="승인한 전략이 오늘 판단하고 주문한 현황입니다"
    >
      <section className="card account-state" aria-labelledby="account-state-title">
        <div className="section-head">
          <h2 id="account-state-title" className="scope-title">
            <AccountScope screen="monitor" params={params} account={account.name} />
            <Badge tone={account.running ? 'ok' : 'bad'}>{account.running ? '자동매매 운용 중' : '자동매매 중지'}</Badge>
          </h2>
          <a className="text-link" href={assignHref}>
            전략 배정에서 설정
          </a>
        </div>
        {!account.running && <p className="notice">자동매매가 꺼져 있어 새 주문을 보내지 않습니다. 이미 전송한 주문은 계속 추적합니다.</p>}
        {profit <= -lossLimit && (
          <p className="notice warn" role="alert">
            오늘 실현손실이 계좌의 하루 손실 한도 {won(lossLimit)}에 닿아 새 자동주문을 멈췄습니다. 다음 거래일에 다시 시작합니다.
          </p>
        )}
        <dl className="state-grid">
          <div>
            <dt>승인한 전략</dt>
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
          <div>
            <dt>오늘 실현손익</dt>
            <dd className={profit > 0 ? 'buy' : profit < 0 ? 'sell' : undefined}>{signedWon(profit)}</dd>
          </div>
        </dl>
        <p className="help">
          하루 손실 한도 {won(lossLimit)}, 주간 손실 한도 {values[account.key + 'WeekLoss']}, 1회 거래 손실 한도 {values[account.key + 'TradeLoss']}, 동시 보유 {values[account.key + 'MaxHold']}까지. 한도에 닿으면 새 자동주문을 멈춥니다.
        </p>
      </section>
      <section className="card" aria-labelledby="assignments-title">
        <div className="section-head">
          <h2 id="assignments-title">
            {dayLabel(sampleDate)} 운용 현황 <small>{list.length}건</small>
          </h2>
        </div>
        {list.length ? (
          <DataTable
            grid
            label="운용 현황"
            title={1}
            columns={[
              { label: '운용 회차' },
              { label: '종목' },
              { label: '전략과 버전', detail: true },
              { label: '진행 상태' },
              { label: '체결 금액', numeric: true },
              { label: '실현손익', numeric: true, detail: true },
              { label: '손실 한도', numeric: true, detail: true },
              { label: '판단 기록', end: true, detail: true },
            ]}
            rows={list.map((a) => {
              const run = runOf(a.id)
              const fill = fillOf(a)
              const href = run ? onward('monitor', 'decision', params, { run: run.id }) : undefined
              return {
                key: a.id,
                href,
                cells: [
                  a.session,
                  run ? stock(run.code)?.name : targetName(a.code),
                  versionName(versions, run?.version ?? a.version),
                  run ? (
                    <>
                      <SideMark side={run.side} /> {run.quantity}주<span className="wide-only"> {run.result}</span>
                    </>
                  ) : locked(a) && !a.paused && !blocked(a, versions) && account.running ? (
                    '평가 전'
                  ) : (
                    <StateOf a={a} versions={versions} running={account.running} />
                  ),
                  fill ? won(fill.amount) : none,
                  fill?.realized !== undefined ? <span className={fill.realized > 0 ? 'buy' : fill.realized < 0 ? 'sell' : undefined}>{signedWon(fill.realized)}</span> : none,
                  won(a.lossLimit),
                  href ? (
                    <a className="text-link" href={href}>
                      판단 기록<span className="visually-hidden"> {run && stock(run.code)?.name}</span>
                    </a>
                  ) : (
                    none
                  ),
                ],
              }
            })}
          />
        ) : (
          <div className="empty-state">
            <p>이 계좌에 승인한 전략이 없어 운용할 것이 없습니다.</p>
            <a className={'button-link' + (account.running ? ' primary' : '')} href={assignHref}>
              전략 배정에서 승인하기
            </a>
          </div>
        )}
      </section>
    </Frame>
  )
}

// Every account on one line each: whether it trades by itself, and how much it may use.
function AccountsTable({ selected, params }: { selected: string; params: URLSearchParams }) {
  const { versions, assignments } = useStrategyData()
  const values = useWorkspaceValues()
  const dialog = useRef<HTMLDialogElement>(null)
  const [asking, setAsking] = useState(accounts[0])
  const [message, setMessage] = useState('')
  const running = (key: string) => values[key + 'Automation'] === '운용 중'
  const on = running(asking.key)
  return (
    <section className="card" aria-labelledby="accounts-title">
      <h2 id="accounts-title">
        계좌별 자동매매와 한도 <small>계좌를 누르면 아래에 그 계좌의 한도와 승인한 전략이 나옵니다</small>
      </h2>
      <DataTable
        grid
        label="계좌별 자동매매와 한도"
        columns={[
          { label: '계좌' },
          { label: '자동매매' },
          { label: '운용 한도', numeric: true, detail: true },
          { label: '1회 주문 한도', numeric: true, detail: true },
          { label: '하루 손실 한도', numeric: true, detail: true },
          { label: '배정 합계', numeric: true, detail: true },
          { label: '남은 한도', numeric: true },
          { label: '선택', end: true, detail: true },
        ]}
        rows={accounts.map((acc) => {
          const budget = budgetOf(acc.name, values[acc.key + 'Budget'])
          const total = used(assignments, versions, acc.name)
          // The table is the account picker of this screen: a row opens that account below.
          const href = acc.name === selected ? undefined : '#/assign?' + new URLSearchParams([...[...params].filter(([k]) => k !== 'account'), ['account', acc.name]])
          return {
            key: acc.name,
            href,
            tone: acc.name === selected ? ('saved' as const) : undefined,
            cells: [
              acc.label,
              <button
                type="button"
                role="switch"
                aria-checked={running(acc.key)}
                aria-label={acc.name + ' 자동매매'}
                className="switch"
                onClick={() => {
                  setAsking(acc)
                  dialog.current?.showModal()
                }}
              >
                <span aria-hidden="true" />
                {running(acc.key) ? '켜짐' : '꺼짐'}
              </button>,
              won(budget),
              values[acc.key + 'OrderLimit'],
              values[acc.key + 'LossLimit'],
              won(total),
              <strong>{won(Math.max(0, budget - total))}</strong>,
              href ? (
                <a className="text-link" href={href}>
                  선택<span className="visually-hidden"> {acc.name}</span>
                </a>
              ) : (
                <span aria-current="true">선택됨</span>
              ),
            ],
          }
        })}
      />
      <p className="work-status" role="status">
        {message}
      </p>
      <dialog ref={dialog} aria-labelledby="automation-title">
        <h2 id="automation-title">
          {asking.label} 자동매매 {on ? '끄기' : '켜기'}
        </h2>
        <p>{on ? '새 자동주문을 보내지 않습니다. 이미 전송한 주문과 직접 낸 주문은 계속 추적합니다.' : '다음 회차부터 승인한 전략으로 자동주문을 보냅니다.'}</p>
        <div className="work-actions">
          <button type="button" autoFocus onClick={() => dialog.current?.close()}>
            취소
          </button>
          <button
            type="button"
            className={on ? 'danger-fill' : 'primary'}
            onClick={() => {
              saveValues({ [asking.key + 'Automation']: on ? '중지' : '운용 중' }, '자동매매 ' + (on ? '끄기' : '켜기'))
              setMessage(asking.label + ' 자동매매를 ' + (on ? '껐습니다.' : '켰습니다.'))
              dialog.current?.close()
            }}
          >
            자동매매 {on ? '끄기' : '켜기'}
          </button>
        </div>
      </dialog>
    </section>
  )
}

// Settings of one account: how much it may use, whether it trades by itself, and which strategies it runs.
export function AssignList({ params }: { params: URLSearchParams }) {
  const { versions, assignments } = useStrategyData()
  const values = useWorkspaceValues()
  const account = useAccount(params.get('account') ?? '')
  const [saved] = useState(() => readFlash().split('|'))
  useEffect(clearFlash, [])
  const list = assignments
    .filter((a) => a.account === account.name)
    .sort((a, b) => versionName(versions, a.version).localeCompare(versionName(versions, b.version)) || a.session.localeCompare(b.session))
  const total = used(assignments, versions, account.name)
  const stopped = list.filter((a) => blocked(a, versions))
  const add = (
    <a className="button-link primary" href={onward('assign', 'assignment', params, { account: account.name })}>
      <span className="plus" aria-hidden="true">+</span>배정 추가
    </a>
  )
  return (
    <Frame
      screen="assign"
      title="전략 배정"
      params={params}
      caption="계좌에 허용할 금액과 승인할 전략을 정합니다"
    >
      <AccountsTable selected={account.name} params={params} />
      <Limits key={account.key + 'l'} name={account.name} label={account.label} prefix={account.key} values={values} />
      <section className="card" aria-labelledby="assignment-rows-title">
        <div className="list-head">
          <h2 id="assignment-rows-title">
            승인한 전략 <small>{list.length}건</small>
          </h2>
          {list.length > 0 && add}
        </div>
        <p className="work-status" role="status">
          {saved[1]}
        </p>
        {total > account.budget && (
          <p className="notice warn" role="alert">
            배정 합계가 계좌 운용 한도를 {won(total - account.budget)} 넘었습니다. 배정을 줄이거나 운용 한도를 올리세요.
          </p>
        )}
        {stopped.length > 0 && (
          <p className="notice warn">배정 {stopped.length}건은 버전이 검증에 미달했거나 채택이 풀려 자동으로 멈췄습니다. 다시 통과하면 정한 방식대로 재개합니다.</p>
        )}
        <dl className="state-grid">
          <div>
            <dt>계좌 운용 한도</dt>
            <dd>{won(account.budget)}</dd>
          </div>
          <div>
            <dt>배정 합계</dt>
            <dd>{won(total)}</dd>
          </div>
          <div>
            <dt>남은 한도</dt>
            <dd>{won(Math.max(0, account.budget - total))}</dd>
          </div>
        </dl>
        {list.length ? (
          <DataTable
            grid
            label="승인한 전략"
            columns={[
              { label: '전략과 버전' },
              { label: '대상 종목' },
              { label: '운용 회차', detail: true },
              { label: '배정 금액', numeric: true },
              { label: '하루 손실 한도', numeric: true, detail: true },
              { label: '재검증', detail: true },
              { label: '실행 모드', detail: true },
              { label: '상태' },
              { label: '변경', end: true, detail: true },
            ]}
            rows={list.map((a) => {
              const href = onward('assign', 'assignment', params, { id: a.id })
              const version = versions.find((v) => v.id === a.version)
              return {
                key: a.id,
                href,
                tone: a.id === saved[0] ? ('saved' as const) : undefined,
                cells: [
                  versionName(versions, a.version),
                  targetName(a.code),
                  a.session,
                  won(a.amount),
                  won(a.lossLimit),
                  (version && nextCheck(version) ? '다음 ' + nextCheck(version) : '검증 기록 없음') + ', 통과하면 ' + (a.resume === '자동' ? '자동 재개' : '확인 후 재개'),
                  a.mode,
                  <StateOf a={a} versions={versions} running={account.running} />,
                  <a className="text-link" href={href}>
                    수정<span className="visually-hidden"> {versionName(versions, a.version)}</span>
                  </a>,
                ],
              }
            })}
          />
        ) : (
          <div className="empty-state">
            <p>이 계좌에 승인한 전략이 없습니다. 검증을 통과하고 채택한 전략을 종목과 금액을 정해 승인하세요.</p>
            {add}
          </div>
        )}
        <p className="help">바꾼 내용은 다음 회차부터 적용합니다. 이미 실행한 회차의 기록은 당시 값으로 남습니다.</p>
      </section>
    </Frame>
  )
}

export function AssignForm({ params }: { params: URLSearchParams }) {
  const { assignments } = useStrategyData()
  const id = params.get('id')
  const existing = assignments.find((a) => a.id === id)
  if (id && !existing)
    return (
      <Sheet screen="assignment" title="배정 수정" params={params}>
        <section className="card">
          <div className="empty-state">
            <p>배정을 찾을 수 없습니다. 삭제했거나 주소가 바뀌었습니다.</p>
            <a className="button-link" href="#/assign">
              전략 배정
            </a>
          </div>
        </section>
      </Sheet>
    )
  return <AssignFields key={(id ?? 'new') + (params.get('version') ?? '')} params={params} existing={existing} />
}

function AssignFields({ params, existing }: { params: URLSearchParams; existing?: Assignment }) {
  const { versions, assignments, strategies } = useStrategyData()
  const choices = versions.filter(assignable)
  const blockedVersions = versions.filter((v) => !assignable(v))
  const wanted = existing?.version ?? params.get('version')
  const requested = versions.find((v) => v.id === wanted)
  const [form, setForm] = useState({
    account: existing?.account ?? accountNamed(params.get('account'))?.name ?? accounts[0].name,
    session: existing?.session ?? sessions[0],
    version: requested ? (assignable(requested) ? requested.id : '') : (choices[0]?.id ?? ''),
    code: existing?.code ?? stockGroups()[0].id,
    amount: existing ? String(existing.amount) : '',
    loss: existing ? String(existing.lossLimit) : '',
    resume: existing?.resume ?? ('자동' as Assignment['resume']),
    mode: existing?.mode ?? ('모의' as Assignment['mode']),
    paused: existing?.paused ?? false,
  })
  const [error, setError] = useState<{ field: 'version' | 'amount' | 'loss' | 'form'; text: string } | null>(null)
  const caret = useRef<number | null>(null)
  const dialog = useRef<HTMLDialogElement>(null)
  const versionField = useRef<HTMLSelectElement>(null)
  const amountField = useRef<HTMLInputElement>(null)
  const lossField = useRef<HTMLInputElement>(null)
  const date = existing?.date ?? nextDay
  const account = useAccount(form.account)
  const others = used(assignments, versions, form.account, existing?.id)
  const available = Math.max(0, Math.min(account.budget - others, account.cash))
  const set = (key: 'account' | 'session' | 'version' | 'code' | 'amount' | 'loss') => (e: { target: { value: string } }) => {
    setForm({ ...form, [key]: e.target.value })
    setError(null)
  }
  function fail(field: 'version' | 'amount' | 'loss' | 'form', text: string) {
    setError({ field, text })
    ;(field === 'amount' ? amountField : field === 'loss' ? lossField : versionField).current?.focus()
  }
  const back = backLink('assignment', params)!
  const done = () => (location.hash = '/assign?' + new URLSearchParams({ account: form.account }))
  const digits = form.amount.trim().replaceAll(',', '')
  const shown = /^\d+$/.test(digits) ? digits.replace(/^0+(?=\d)/, '').replace(/\B(?=(\d{3})+$)/g, ',') : form.amount
  const lossDigits = form.loss.trim().replaceAll(',', '')
  const lossShown = /^\d+$/.test(lossDigits) ? Number(lossDigits).toLocaleString('ko-KR') : form.loss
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
    <Sheet screen="assignment" title={existing ? '배정 수정' : '배정 추가'} params={params}>
      <section className="card form-card">
        <h2>{existing ? '승인한 전략 수정' : '전략 승인'}</h2>
        <p className="help">
          {existing && locked(existing) ? '저장하면 다음 회차부터 적용합니다.' : dayLabel(date) + '부터 적용합니다.'} 이미 실행한 회차의 기록은 당시 값으로 남습니다.
        </p>
        {wanted && !requested && <p className="notice warn">요청한 전략 버전을 찾을 수 없습니다. 아래에서 버전을 고르세요.</p>}
        {requested && !assignable(requested) && (
          <p className="notice warn">
            {versionName(versions, requested.id)}은 배정할 수 없습니다. {blockedReason(requested)}{' '}
            <a className="text-link" href={'#/research?version=' + requested.id}>
              새 백테스트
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
            if (assignments.some((a) => a.id !== existing?.id && a.account === form.account && a.session === form.session && a.version === form.version && a.code === form.code))
              return fail('form', '같은 계좌, 회차, 버전, 종목 그룹의 배정이 이미 있습니다. 그 배정을 수정하세요.')
            // A strategy with no entry rule only sells, so it can only work on stocks the account already holds.
            const chosen = strategies.find((st) => st.id === versions.find((v) => v.id === form.version)?.strategy)
            if (chosen && !chosen.entry && form.code !== 'holdings') return fail('form', chosen.name + '은 청산 전용 전략이라 보유 종목 그룹에만 배정할 수 있습니다.')
            if (!form.paused && form.mode === '실전' && amount > available) return fail('amount', '배정 가능액 ' + won(available) + '을 넘습니다. 금액을 줄이거나 계좌 운용 한도를 바꾸세요.')
            if (!/^\d+$/.test(lossDigits) || Number(lossDigits) <= 0) return fail('loss', '하루 손실 한도를 1원 이상의 숫자로 입력하세요. 예: 20,000')
            const lossLimit = Number(lossDigits)
            if (lossLimit > amount) return fail('loss', '하루 손실 한도는 배정 금액 ' + won(amount) + ' 이하여야 합니다.')
            const saved = saveAssignment({ id: existing?.id, account: form.account, date, session: form.session, version: form.version, code: form.code, amount, lossLimit, resume: form.resume, paused: form.paused, mode: form.mode })
            const name = form.account + ' ' + versionName(versions, form.version) + ' ' + targetName(form.code)
            recordAudit(existing ? '전략 배정 수정' : '전략 배정 추가', [
              { field: name, before: existing ? won(existing.amount) : '없음', after: won(amount) },
              { field: name + ' 하루 손실 한도', before: existing ? won(existing.lossLimit) : '없음', after: won(lossLimit) },
              { field: name + ' 상태', before: existing ? (existing.paused ? '일시 중지' : '운용') : '없음', after: form.paused ? '일시 중지' : '운용' },
              { field: name + ' 실행 모드', before: existing ? existing.mode : '없음', after: form.mode },
            ])
            flash(saved + '|배정을 저장했습니다. ' + versionName(versions, form.version) + ', ' + targetName(form.code) + ', ' + won(amount))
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
            전략 버전
            <select ref={versionField} value={form.version} onChange={set('version')} aria-describedby={(error?.field === 'version' ? 'version-error ' : '') + 'version-help'} aria-invalid={error?.field === 'version'}>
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
            {blockedVersions.length > 0 && (
              <>
                {' '}
                배정할 수 없는 버전 {blockedVersions.length}개의 사유는{' '}
                <a className="text-link" href="#/strategies">
                  전략 목록
                </a>
                에 있습니다.
              </>
            )}
          </p>
          <label>
            대상 종목 그룹
            <select value={form.code} onChange={set('code')} aria-describedby="group-help">
              {stockGroups().map((g) => (
                <option key={g.id} value={g.id}>
                  {g.name} ({g.note})
                </option>
              ))}
            </select>
          </label>
          <p id="group-help" className="help">
            전략은 이 그룹 안에서 종목을 고릅니다. 실시간 시세는 최대 {feedLimit}종목까지 받으므로 그룹으로 범위를 정합니다. 관심 그룹은 포트폴리오의 관심종목에서 만들고 바꿉니다.
          </p>
          <label>
            운용 회차
            <select value={form.session} onChange={set('session')}>
              {sessions.map((s) => (
                <option key={s}>{s}</option>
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
              aria-describedby={(error?.field === 'amount' ? 'amount-error ' : '') + 'amount-help'}
              aria-invalid={error?.field === 'amount'}
            />
          </label>
          {error?.field === 'amount' && (
            <p id="amount-error" className="field-error" role="alert">
              {error.text}
            </p>
          )}
          <p id="amount-help" className="help">
            배정 가능액 {won(available)}. 계좌 운용 한도 {won(account.budget)}에서 다른 배정 {won(others)}을 뺀 금액과 예수금 {won(account.cash)} 중 작은 값입니다.
          </p>
          <label>
            하루 손실 한도 (원)
            <input
              ref={lossField}
              type="text"
              inputMode="numeric"
              autoComplete="off"
              placeholder="예: 20,000"
              value={lossShown}
              onChange={set('loss')}
              aria-describedby={(error?.field === 'loss' ? 'loss-error ' : '') + 'loss-help'}
              aria-invalid={error?.field === 'loss'}
            />
          </label>
          {error?.field === 'loss' && (
            <p id="loss-error" className="field-error" role="alert">
              {error.text}
            </p>
          )}
          <p id="loss-help" className="help">
            이 배정의 하루 실현손실이 이 금액에 닿으면 그날은 이 배정으로 주문을 보내지 않습니다.
          </p>
          <fieldset className="choice-row">
            <legend className="field-caption">실행 모드</legend>
            {(['모의', '실전'] as const).map((m) => (
              <label key={m}>
                <input type="radio" name="mode" checked={form.mode === m} onChange={() => setForm({ ...form, mode: m })} />
                {m}
              </label>
            ))}
          </fieldset>
          <p className="help">모의는 판단과 기록은 실전과 같고 주문만 보내지 않습니다. 계좌 한도도 쓰지 않습니다. 모의로 지켜본 뒤 실전으로 바꾸세요.</p>
          <fieldset className="choice-row">
            <legend className="field-caption">매주 재검증에 미달했다가 다시 통과하면</legend>
            {(
              [
                ['자동', '자동 재개'],
                ['확인', '확인 후 재개'],
              ] as const
            ).map(([value, text]) => (
              <label key={value}>
                <input type="radio" name="resume" checked={form.resume === value} onChange={() => setForm({ ...form, resume: value })} />
                {text}
              </label>
            ))}
          </fieldset>
          <p className="help">버전은 매주 백테스트로 다시 검증합니다. 미달하면 이 배정은 자동으로 멈춥니다.</p>
          {existing && (
            <label className="check-row">
              <input type="checkbox" checked={form.paused} onChange={(e) => setForm({ ...form, paused: e.target.checked })} />
              일시 중지 (설정은 남기고 주문만 보내지 않음)
            </label>
          )}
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
            {versionName(versions, existing.version)}, {targetName(existing.code)}, {won(existing.amount)} 배정을 삭제합니다. 다음 회차부터 이 배정으로는 주문을 보내지 않습니다.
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
                recordAudit('전략 배정 삭제', [{ field: existing.account + ' ' + versionName(versions, existing.version) + ' ' + targetName(existing.code), before: won(existing.amount), after: '없음' }])
                flash('|배정을 삭제했습니다. ' + versionName(versions, existing.version) + ', ' + targetName(existing.code))
                done()
              }}
            >
              배정 삭제
            </button>
          </div>
        </dialog>
      )}
    </Sheet>
  )
}
