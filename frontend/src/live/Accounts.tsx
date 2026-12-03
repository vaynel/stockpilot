import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { Frame } from '../workspace/Frame'
import { Badge } from '../strategy/Table'
import { ApiError, api, brokerNames, explain, stamp } from './api'
import type { AccountDetail, AccountSummary } from './api'
import { CashFlowDialog } from './CashFlows'
import { Icon } from './icons'

const statusText = { connected: '연결됨', disconnected: '연결 해제됨', check_failed: '확인 실패' } as const
const statusTone = { connected: 'ok', disconnected: 'none', check_failed: 'bad' } as const

type Field = 'account_alias' | 'account_number' | 'app_key' | 'app_secret'
const blank = { broker: 'kiwoom' as AccountSummary['broker'], environment: 'real' as AccountSummary['environment'], account_alias: '', account_number: '', app_key: '', app_secret: '' }

// Broker accounts of the signed-in user: connect one with its API key, check it, replace the key, or disconnect it.
export function Accounts({ params }: { params: URLSearchParams }) {
  const [accounts, setAccounts] = useState<AccountSummary[] | null>(null)
  const [loadError, setLoadError] = useState('')
  const [message, setMessage] = useState('')
  const [working, setWorking] = useState('')
  const [rowError, setRowError] = useState<{ id: string; text: string } | null>(null)
  const adder = useRef<HTMLDialogElement>(null)
  const [form, setForm] = useState(blank)
  // Which account the key dialog is for. null while the dialog adds a new account.
  const [replacing, setReplacing] = useState<AccountSummary | null>(null)
  const [error, setError] = useState<{ field: Field | null; text: string } | null>(null)
  const [busy, setBusy] = useState(false)
  const flowDialog = useRef<HTMLDialogElement>(null)
  const [flowsOf, setFlowsOf] = useState<AccountSummary | null>(null)
  const remover = useRef<HTMLDialogElement>(null)
  const [removing, setRemoving] = useState<AccountSummary | null>(null)
  const inputs = { account_alias: useRef<HTMLInputElement>(null), account_number: useRef<HTMLInputElement>(null), app_key: useRef<HTMLInputElement>(null), app_secret: useRef<HTMLInputElement>(null) }

  async function load() {
    try {
      setAccounts((await api<{ accounts: AccountSummary[] }>('GET', '/accounts')).accounts)
      setLoadError('')
    } catch (reason) {
      setLoadError(explain(reason))
    }
  }
  useEffect(() => {
    load()
  }, [])
  function open(account: AccountSummary | null) {
    // A disconnected account has no key to replace. It is connected again like a new one, and keeps its history.
    setReplacing(account && account.connection_status !== 'disconnected' ? account : null)
    setForm(account ? { ...blank, broker: account.broker, environment: account.environment, account_alias: account.account_alias } : blank)
    setError(null)
    // The dialog opens after the form for this account is on screen, so the focus lands in a field that stays.
    requestAnimationFrame(() => {
      adder.current?.showModal()
      if (account) inputs.app_key.current?.focus()
    })
  }
  function fail(field: Field | null, text: string) {
    setError({ field, text })
    if (field) inputs[field].current?.focus()
  }
  async function submit(event: FormEvent) {
    event.preventDefault()
    if (busy) return
    if (!replacing && !form.account_alias.trim()) return fail('account_alias', '계좌 이름을 입력하세요.')
    const number = form.account_number.replace(/\D/g, '')
    if (!replacing && form.broker === 'kis' && number.length !== 8 && number.length !== 10) return fail('account_number', '계좌번호를 숫자 8자리 또는 10자리로 입력하세요. 예: 12345678-01')
    if (!replacing && number && number.length !== 8 && number.length !== 10) return fail('account_number', '계좌번호는 숫자 8자리 또는 10자리입니다. 모르면 비워 두세요.')
    if (!form.app_key.trim()) return fail('app_key', '앱 키를 입력하세요.')
    if (!form.app_secret.trim()) return fail('app_secret', '시크릿을 입력하세요.')
    setBusy(true)
    setError(null)
    try {
      const saved = replacing
        ? await api<AccountDetail>('PUT', '/accounts/' + replacing.account_id + '/credentials/current', { app_key: form.app_key, app_secret: form.app_secret })
        : await api<AccountDetail>('POST', '/accounts', form)
      adder.current?.close()
      setForm(blank)
      setRowError(null)
      setMessage((replacing ? '키를 교체하고 잔고를 확인했습니다. ' : '계좌를 연결하고 잔고를 확인했습니다. ') + saved.account_alias)
      await load()
    } catch (reason) {
      const field = reason instanceof ApiError ? reason.field : null
      fail(field === 'account_alias' || field === 'account_number' || field === 'app_key' || field === 'app_secret' ? field : null, explain(reason))
    } finally {
      setBusy(false)
    }
  }
  async function act(account: AccountSummary, label: string, call: () => Promise<unknown>, done: string) {
    setWorking(account.account_id + label)
    setRowError(null)
    setMessage('')
    try {
      await call()
      setMessage(done)
    } catch (reason) {
      setRowError({ id: account.account_id, text: explain(reason) })
    }
    await load()
    setWorking('')
  }
  const describe = (field: Field, help: string) => (error?.field === field ? field + '-error ' : '') + help
  const problem = (field: Field) =>
    error?.field === field && (
      <p id={field + '-error'} className="field-error" role="alert">
        {error.text}
      </p>
    )
  const set = (field: Field) => (e: { target: { value: string } }) => {
    setForm({ ...form, [field]: e.target.value })
    setError(null)
  }
  const add = (
    <button type="button" className="primary" onClick={() => open(null)}>
      <span className="plus" aria-hidden="true">+</span>계좌 추가
    </button>
  )
  return (
    <Frame screen="settings" title="계좌 연결 설정" params={params} caption="">
      <section className="card" aria-labelledby="accounts-title">
        <div className="list-head">
          <h2 id="accounts-title">
            연결한 계좌 {accounts && <small>{accounts.length}개</small>}
          </h2>
          {accounts && accounts.length > 0 && add}
        </div>
        <p className="work-status" role="status">
          {message}
        </p>
        {loadError && (
          <div className="empty-state">
            <p role="alert">{loadError}</p>
            <button type="button" onClick={load}>
              다시 시도
            </button>
          </div>
        )}
        {!loadError && !accounts && <p className="muted">계좌를 불러오는 중입니다.</p>}
        {accounts && !accounts.length && (
          <div className="empty-state">
            <p>연결한 계좌가 없습니다. 증권사에서 발급한 API 키로 계좌를 연결하면 잔고와 보유 종목을 볼 수 있습니다.</p>
            {add}
          </div>
        )}
        {accounts && accounts.length > 0 && (
          <ul className="account-list">
            {accounts.map((a) => {
              const connected = a.connection_status !== 'disconnected'
              const doing = (label: string) => working === a.account_id + label
              return (
                <li key={a.account_id} aria-label={a.account_alias}>
                  <div className="account-name">
                    {/* The name opens the holdings of that account. What is done to the account sits on its own row, as icons. */}
                    <a className="text-link" href={'#/portfolio?' + new URLSearchParams({ account: a.account_id })} aria-label={'보유 종목 ' + a.account_alias}>
                      {a.account_alias}
                    </a>
                    <Badge tone={statusTone[a.connection_status]}>{statusText[a.connection_status]}</Badge>
                    {a.environment === 'paper' && <Badge tone="none">모의투자</Badge>}
                    {a.sync_status === 'failed' && connected && <Badge tone="bad">잔고 확인 실패</Badge>}
                    <span className="account-tools">
                      {connected && (
                        <button
                          type="button"
                          className={'tool-button' + (doing('check') ? ' spinning' : '')}
                          aria-disabled={!!working}
                          aria-label={'연결 확인 ' + a.account_alias}
                          title={'연결 확인. 마지막 잔고 확인 ' + stamp(a.last_successful_sync_at)}
                          onClick={() => !working && act(a, 'check', () => api('POST', '/accounts/' + a.account_id + '/connection-checks'), a.account_alias + ' 연결을 확인했습니다.')}
                        >
                          <Icon name="check" />
                          <span>연결 확인</span>
                        </button>
                      )}
                      <button
                        type="button"
                        className="tool-button"
                        aria-label={'입출금 기록 ' + a.account_alias}
                        title="입출금 기록"
                        onClick={() => {
                          setFlowsOf(a)
                          flowDialog.current?.showModal()
                        }}
                      >
                        <Icon name="transfer" />
                        <span>입출금</span>
                      </button>
                      <button type="button" className="tool-button" disabled={!!working} aria-label={(connected ? '키 교체 ' : '키 다시 등록 ') + a.account_alias} title={connected ? '키 교체' : '키 다시 등록'} onClick={() => open(a)}>
                        <Icon name="key" />
                        <span>{connected ? '키 교체' : '키 등록'}</span>
                      </button>
                      <button
                        type="button"
                        className="tool-button danger"
                        disabled={!!working}
                        aria-label={(connected ? '연결 해제 ' : '계좌 삭제 ') + a.account_alias}
                        title={connected ? '연결 해제' : '계좌 삭제'}
                        onClick={() => {
                          setRemoving(a)
                          remover.current?.showModal()
                        }}
                      >
                        <Icon name={connected ? 'unlink' : 'trash'} />
                        <span>{connected ? '연결 해제' : '계좌 삭제'}</span>
                      </button>
                    </span>
                  </div>
                  <p className="account-line">
                    {brokerNames[a.broker]} {a.account_number_masked}
                    {a.masked_key && <span>키 {a.masked_key}</span>}
                  </p>
                  {rowError?.id === a.account_id && (
                    <p className="field-error" role="alert">
                      {rowError.text}
                    </p>
                  )}
                </li>
              )
            })}
          </ul>
        )}
      </section>
      <dialog ref={adder} aria-labelledby="account-add-title" className="account-dialog">
        <h2 id="account-add-title">{replacing ? replacing.account_alias + ' 키 교체' : '계좌 추가'}</h2>
        <form className="work-form" noValidate onSubmit={submit}>
          {replacing ? (
            <p>새 키로 이 계좌를 조회해 확인한 뒤 교체합니다. 확인에 실패하면 기존 연결을 유지합니다.</p>
          ) : (
            <>
              <fieldset className="choice-row">
                <legend className="field-caption">증권사</legend>
                {(['kiwoom', 'kis'] as const).map((b) => (
                  <label key={b}>
                    <input type="radio" name="broker" checked={form.broker === b} onChange={() => (setForm({ ...form, broker: b }), setError(null))} />
                    {brokerNames[b]}
                  </label>
                ))}
              </fieldset>
              <fieldset className="choice-row">
                <legend className="field-caption">투자 구분</legend>
                {(
                  [
                    ['real', '실전투자'],
                    ['paper', '모의투자'],
                  ] as const
                ).map(([value, text]) => (
                  <label key={value}>
                    <input type="radio" name="environment" checked={form.environment === value} onChange={() => (setForm({ ...form, environment: value }), setError(null))} />
                    {text}
                  </label>
                ))}
              </fieldset>
              <div className="field">
                <label>
                  계좌 이름
                  <input ref={inputs.account_alias} type="text" maxLength={30} placeholder="예: 키움 주계좌" value={form.account_alias} aria-invalid={error?.field === 'account_alias'} aria-describedby={describe('account_alias', '') || undefined} onChange={set('account_alias')} />
                </label>
                {problem('account_alias')}
              </div>
              <div className="field">
                <label>
                  계좌번호{form.broker === 'kiwoom' && <span className="optional"> (선택)</span>}
                  <input ref={inputs.account_number} type="text" inputMode="numeric" autoComplete="off" placeholder="12345678-01" value={form.account_number} aria-invalid={error?.field === 'account_number'} aria-describedby={describe('account_number', 'account_number-help')} onChange={set('account_number')} />
                </label>
                {problem('account_number')}
                <p id="account_number-help" className="help">
                  {form.broker === 'kiwoom'
                    ? '키움 키는 계좌 하나에 묶여 있어 비워 두어도 됩니다. 입력하면 키의 계좌와 같은지 확인합니다.'
                    : '종합계좌번호 8자리와 상품코드 2자리입니다. 8자리만 넣으면 상품코드는 01로 봅니다.'}
                </p>
              </div>
            </>
          )}
          <div className="field">
            <label>
              앱 키
              <input ref={inputs.app_key} type="text" autoComplete="off" spellCheck={false} value={form.app_key} aria-invalid={error?.field === 'app_key'} aria-describedby={describe('app_key', '') || undefined} onChange={set('app_key')} />
            </label>
            {problem('app_key')}
          </div>
          <div className="field">
            <label>
              시크릿
              <input ref={inputs.app_secret} type="password" autoComplete="off" value={form.app_secret} aria-invalid={error?.field === 'app_secret'} aria-describedby={describe('app_secret', 'app_secret-help')} onChange={set('app_secret')} />
            </label>
            {problem('app_secret')}
            <p id="app_secret-help" className="help">
              암호화해 저장합니다. 연결할 때 주문은 보내지 않습니다.
            </p>
          </div>
          {error && !error.field && (
            <p className="field-error" role="alert">
              {error.text}
            </p>
          )}
          <div className="work-actions">
            <button type="button" disabled={busy} onClick={() => adder.current?.close()}>
              취소
            </button>
            <button className="primary" disabled={busy}>
              {busy ? '증권사에 확인 중' : replacing ? '확인하고 교체' : '확인하고 연결'}
            </button>
          </div>
        </form>
      </dialog>
      <CashFlowDialog dialog={flowDialog} account={flowsOf} />
      <dialog ref={remover} aria-labelledby="account-remove-title">
        {removing && (
          <>
            <h2 id="account-remove-title">
              {removing.account_alias} {removing.connection_status === 'disconnected' ? '계좌 삭제' : '연결 해제'}
            </h2>
            <p>
              {removing.connection_status === 'disconnected'
                ? '이 계좌와 저장한 잔고, 주문, 체결 기록을 모두 삭제합니다. 되돌릴 수 없습니다. 증권사 계좌에는 아무 일도 일어나지 않습니다.'
                : '서버에 저장한 키를 지웁니다. 잔고와 주문 기록은 남고, 키를 다시 등록하기 전에는 새로 조회하지 않습니다.'}
            </p>
            <div className="work-actions">
              <button type="button" autoFocus onClick={() => remover.current?.close()}>
                취소
              </button>
              <button
                type="button"
                className="danger-fill"
                onClick={() => {
                  remover.current?.close()
                  const gone = removing.connection_status === 'disconnected'
                  act(
                    removing,
                    'remove',
                    () => api('DELETE', '/accounts/' + removing.account_id + (gone ? '' : '/credentials/current')),
                    removing.account_alias + (gone ? ' 계좌를 삭제했습니다.' : ' 연결을 해제했습니다.'),
                  )
                }}
              >
                {removing.connection_status === 'disconnected' ? '계좌 삭제' : '연결 해제'}
              </button>
            </div>
          </>
        )}
      </dialog>
    </Frame>
  )
}
