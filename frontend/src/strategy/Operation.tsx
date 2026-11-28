import { useRef, useState } from 'react'
import { Frame } from '../workspace/Frame'
import { saveValues, useWorkspaceValues } from '../workspace/state'
import { sampleDate, won } from '../orders'
import {
  accounts,
  assignable,
  blockedReason,
  budgetOf,
  dayLabel,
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
import type { Assignment, Side } from './model'

export function SideMark({ side }: { side: Side }) {
  return <span className={side === '매수' ? 'buy' : 'sell'}>{side === '매수' ? '▲ 매수' : '▼ 매도'}</span>
}
function go(screen: string, query: Record<string, string>) {
  location.hash = '/' + screen + '?' + new URLSearchParams(query)
}
function swap(screen: string, params: URLSearchParams, key: string, value: string) {
  const next = new URLSearchParams(params)
  next.set(key, value)
  next.delete('saved')
  location.replace('#/' + screen + '?' + next)
}
function useAccount(name: string) {
  const values = useWorkspaceValues()
  const account = accounts.find((a) => a.name === name) ?? accounts[0]
  return {
    ...account,
    running: values[account.key + 'Automation'] === '운용 중',
    budget: budgetOf(account.name, values[account.key + 'Budget']),
    budgetText: values[account.key + 'Budget'],
  }
}
const used = (list: Assignment[], account: string, date: string, except = '') =>
  list.filter((a) => a.account === account && a.date === date && a.id !== except).reduce((sum, a) => sum + a.amount, 0)

function ScopeFilters({ screen, params, account, date, all }: { screen: string; params: URLSearchParams; account: string; date: string; all?: boolean }) {
  return (
    <div className="scope-filters">
      <label>
        계좌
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
        거래일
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
  const date = params.get('date') ?? sampleDate
  const account = useAccount(params.get('account') ?? accounts[0].name)
  const dialog = useRef<HTMLDialogElement>(null)
  const [message, setMessage] = useState('')
  const rows = assignments
    .filter((a) => a.account === account.name && a.date === date)
    .sort((a, b) => a.session.localeCompare(b.session))
  const total = used(assignments, account.name, date)
  const next = account.running ? '끄기' : '켜기'
  return (
    <Frame screen="monitor" title="오늘의 운용" params={params}>
      <section className="card" aria-label="조회 범위">
        <ScopeFilters screen="monitor" params={params} account={account.name} date={date} />
      </section>
      <section className="card account-state" aria-labelledby="account-state-title">
        <div className="section-head">
          <h2 id="account-state-title">{account.label}</h2>
          <button type="button" onClick={() => dialog.current?.showModal()}>
            자동매매 {next}
          </button>
        </div>
        {!account.running && <p className="notice">자동매매가 꺼져 있어 새 주문을 보내지 않습니다. 이미 전송한 주문은 계속 추적합니다.</p>}
        <dl className="state-grid">
          <div>
            <dt>자동매매</dt>
            <dd>{account.running ? '운용 중' : '중지'}</dd>
          </div>
          <div>
            <dt>운용 한도</dt>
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
        <p className="work-status" role="status">
          {message}
        </p>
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
              className="primary"
              onClick={() => {
                saveValues({ [account.key + 'Automation']: account.running ? '중지' : '운용 중' }, '오늘의 운용')
                setMessage(account.label + ' 자동매매를 ' + (account.running ? '껐습니다.' : '켰습니다.'))
                dialog.current?.close()
              }}
            >
              자동매매 {next}
            </button>
          </div>
        </dialog>
      </section>
      <section className="card" aria-labelledby="assignments-title">
        <div className="section-head">
          <h2 id="assignments-title">
            {dayLabel(date)} 배정 <small>{rows.length}건</small>
          </h2>
          <a className="button-link" href={'#/assign?' + new URLSearchParams({ account: account.name, date })}>
            전략 배정
          </a>
        </div>
        {rows.length ? (
          <div className="work-table scroll" tabIndex={0} role="region" aria-label="배정 표, 가로로 스크롤할 수 있습니다">
            <table>
              <thead>
                <tr>
                  <th scope="col">시작 회차</th>
                  <th scope="col">전략과 버전</th>
                  <th scope="col">종목</th>
                  <th scope="col">상태</th>
                  <th scope="col">주문 결과</th>
                  <th scope="col" className="numeric">
                    배정액
                  </th>
                  <th scope="col">판단 기록</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((a) => {
                  const run = runOf(a.id)
                  return (
                    <tr key={a.id}>
                      <td>{a.session}</td>
                      <td>{versionName(versions, a.version)}</td>
                      <td>{stock(a.code)?.name}</td>
                      <td>{run ? '판단 완료' : account.running ? '평가 전' : '중지'}</td>
                      <td>
                        {run ? (
                          <>
                            <SideMark side={run.side} /> {run.quantity}주 {run.result}
                          </>
                        ) : (
                          '주문 없음'
                        )}
                      </td>
                      <td className="numeric">{won(a.amount)}</td>
                      <td>
                        {run ? (
                          <a className="text-link" href={'#/decision?' + new URLSearchParams({ run: run.id, from: 'monitor' })}>
                            판단 기록<span className="visually-hidden"> {stock(a.code)?.name}</span>
                          </a>
                        ) : (
                          <span className="muted">아직 없음</span>
                        )}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="empty">이 계좌와 거래일에 배정한 전략이 없습니다. 전략 배정에서 종목과 금액을 정하세요.</p>
        )}
      </section>
    </Frame>
  )
}

export function AssignList({ params }: { params: URLSearchParams }) {
  const { versions, assignments } = useStrategyData()
  const date = params.get('date') ?? tradingDays[1].date
  const account = params.get('account') ?? ''
  const saved = params.get('saved')
  const removed = params.get('removed')
  const rows = assignments
    .filter((a) => a.date === date && (!account || a.account === account))
    .sort((a, b) => a.account.localeCompare(b.account) || a.session.localeCompare(b.session))
  const rules = [...new Set(rows.map((a) => a.version))].map((version) => ({
    version,
    total: rows.filter((a) => a.version === version).reduce((sum, a) => sum + a.amount, 0),
    byAccount: accounts.map((acc) => rows.filter((a) => a.version === version && a.account === acc.name).reduce((sum, a) => sum + a.amount, 0)),
  }))
  rules.sort((a, b) => b.total - a.total)
  const editable = date > sampleDate
  const savedRow = assignments.find((a) => a.id === saved)
  return (
    <Frame screen="assign" title="전략 배정" params={params}>
      <section className="card" aria-label="조회 범위">
        <div className="section-head">
          <ScopeFilters screen="assign" params={params} account={account} date={date} all />
          {editable && (
            <a className="button-link primary" href={'#/assignment?' + new URLSearchParams({ date, ...(account && { account }) })}>
              배정 추가
            </a>
          )}
        </div>
        {!editable && <p className="notice">오늘 거래일의 배정은 이미 회차가 시작돼 바꿀 수 없습니다. 다음 거래일을 선택해 배정하세요.</p>}
        <p className="work-status" role="status">
          {savedRow && '배정을 저장했습니다. ' + versionName(versions, savedRow.version) + ', ' + stock(savedRow.code)?.name + ', ' + won(savedRow.amount)}
          {removed && '배정을 삭제했습니다. ' + removed}
        </p>
      </section>
      <section className="card" aria-labelledby="rule-total-title">
        <h2 id="rule-total-title">전략별 배정 금액</h2>
        {rules.length ? (
          <div className="work-table scroll" tabIndex={0} role="region" aria-label="전략별 배정 금액 표, 가로로 스크롤할 수 있습니다">
            <table>
              <thead>
                <tr>
                  <th scope="col">전략과 버전</th>
                  <th scope="col" className="numeric">
                    배정 총액
                  </th>
                  {accounts.map((a) => (
                    <th scope="col" className="numeric" key={a.name}>
                      {a.name}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rules.map((rule) => (
                  <tr key={rule.version}>
                    <td>{versionName(versions, rule.version)}</td>
                    <td className="numeric">
                      <strong>{won(rule.total)}</strong>
                    </td>
                    {rule.byAccount.map((amount, i) => (
                      <td className="numeric" key={i}>
                        {amount ? won(amount) : '0원'}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="empty">{dayLabel(date)}에 배정한 전략이 없습니다.{editable && ' 배정 추가로 종목과 금액을 정하세요.'}</p>
        )}
      </section>
      {rows.length > 0 && (
        <section className="card" aria-labelledby="assignment-rows-title">
          <h2 id="assignment-rows-title">
            종목별 배정 내역 <small>{rows.length}건</small>
          </h2>
          <div className="work-table scroll" tabIndex={0} role="region" aria-label="종목별 배정 내역 표, 가로로 스크롤할 수 있습니다">
            <table>
              <thead>
                <tr>
                  <th scope="col">계좌</th>
                  <th scope="col">시작 회차</th>
                  <th scope="col">전략과 버전</th>
                  <th scope="col">종목</th>
                  <th scope="col" className="numeric">
                    배정액
                  </th>
                  <th scope="col">변경</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((a) => (
                  <tr key={a.id} className={a.id === saved ? 'row-saved' : undefined}>
                    <td>{a.account}</td>
                    <td>{a.session}</td>
                    <td>{versionName(versions, a.version)}</td>
                    <td>{stock(a.code)?.name}</td>
                    <td className="numeric">{won(a.amount)}</td>
                    <td>
                      {editable ? (
                        <a className="text-link" href={'#/assignment?id=' + a.id}>
                          수정<span className="visually-hidden"> {stock(a.code)?.name}</span>
                        </a>
                      ) : (
                        <span className="muted">진행 중</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </Frame>
  )
}

export function AssignForm({ params }: { params: URLSearchParams }) {
  const { versions, assignments } = useStrategyData()
  const existing = assignments.find((a) => a.id === params.get('id'))
  const choices = versions.filter(assignable)
  const blocked = versions.filter((v) => !assignable(v))
  const [form, setForm] = useState({
    account: existing?.account ?? (params.get('account') || accounts[0].name),
    session: existing?.session ?? sessions[0],
    version: existing?.version ?? (choices.find((v) => v.id === params.get('version')) ?? choices[0])?.id ?? '',
    code: existing?.code ?? stocks[0].code,
    amount: existing ? String(existing.amount) : '',
  })
  const [error, setError] = useState('')
  const dialog = useRef<HTMLDialogElement>(null)
  const date = existing?.date ?? tradingDays[1].date
  const account = useAccount(form.account)
  const remaining = account.budget - used(assignments, form.account, date, existing?.id)
  const set = (key: keyof typeof form) => (e: { target: { value: string } }) => {
    setForm({ ...form, [key]: e.target.value })
    setError('')
  }
  const list = '#/assign?' + new URLSearchParams({ date })
  const requested = versions.find((v) => v.id === params.get('version'))
  return (
    <Frame screen="assignment" title={existing ? '배정 수정' : '배정 추가'} params={params}>
      <section className="card form-card">
        <h2>{dayLabel(date)} 배정</h2>
        {requested && !assignable(requested) && (
          <p className="notice" role="alert">
            {versionName(versions, requested.id)}은 배정할 수 없습니다. {blockedReason(requested)}
          </p>
        )}
        <form
          className="work-form"
          noValidate
          onSubmit={(event) => {
            event.preventDefault()
            const amount = Number(form.amount)
            if (!form.version) return setError('배정할 수 있는 전략 버전이 없습니다. 퀀트 연구에서 검증하고 채택하세요.')
            if (!Number.isInteger(amount) || amount <= 0) return setError('배정 금액을 1원 이상의 숫자로 입력하세요.')
            if (amount > remaining) return setError('남은 한도 ' + won(Math.max(0, remaining)) + '을 넘습니다. 금액을 줄이거나 계좌 운용 한도를 바꾸세요.')
            const id = saveAssignment({ id: existing?.id, account: form.account, date, session: form.session, version: form.version, code: form.code, amount })
            go('assign', { date, saved: id })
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
            <select value={form.version} onChange={set('version')} aria-describedby="version-help">
              {choices.map((v) => (
                <option key={v.id} value={v.id}>
                  {versionName(versions, v.id)}
                </option>
              ))}
            </select>
          </label>
          <p id="version-help" className="help">
            검증을 통과하고 채택한 버전만 고를 수 있습니다.
            {blocked.length > 0 && ' 배정할 수 없는 버전 ' + blocked.length + '개는 '}
            {blocked.length > 0 && (
              <a className="text-link" href="#/strategies">
                전략 목록
              </a>
            )}
            {blocked.length > 0 && '에서 사유를 확인하세요.'}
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
            <input type="text" inputMode="numeric" value={form.amount} onChange={(e) => set('amount')({ target: { value: e.target.value.replace(/\D/g, '') } })} aria-describedby="amount-help" aria-invalid={!!error} />
          </label>
          <p id="amount-help" className="help">
            {account.label} 운용 한도 {won(account.budget)}, 이 거래일의 다른 배정 {won(account.budget - remaining)}, 남은 한도 {won(Math.max(0, remaining))}
          </p>
          {error && <p role="alert">{error}</p>}
          <div className="work-actions">
            <button className="primary">배정 저장</button>
            <a href={list}>취소</a>
            {existing && (
              <button type="button" className="danger" onClick={() => dialog.current?.showModal()}>
                배정 삭제
              </button>
            )}
          </div>
        </form>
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
                className="primary"
                onClick={() => {
                  removeAssignment(existing.id)
                  go('assign', { date, removed: versionName(versions, existing.version) + ', ' + stock(existing.code)?.name })
                }}
              >
                배정 삭제
              </button>
            </div>
          </dialog>
        )}
      </section>
    </Frame>
  )
}
