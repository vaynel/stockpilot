import { useEffect, useState } from 'react'
import type { FormEvent, RefObject } from 'react'
import { won } from '../orders'
import { Badge, DataTable, none } from '../strategy/Table'
import { api, explain, todayKst } from './api'
import { grouped, ungrouped } from './number'
import type { AccountSummary } from './api'
import { Icon } from './icons'
import { readOnly } from './session'

interface Flow {
  flow_id: string
  flow_date: string
  direction: 'in' | 'out'
  category: 'transfer' | 'income'
  amount_krw: string
  remark: string | null
  source: string
}
const blank = () => ({ date: todayKst(), direction: 'in', amount: '', remark: '' })

// The deposits and withdrawals of one account. A broker that lists them fills this by itself each evening.
// For a broker that does not, the investor enters each transfer here, so the week's return leaves it out.
export function CashFlowDialog({ dialog, account }: { dialog: RefObject<HTMLDialogElement | null>; account: AccountSummary | null }) {
  const [flows, setFlows] = useState<Flow[] | null>(null)
  const [collected, setCollected] = useState(true)
  const [form, setForm] = useState(blank)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const load = (id: string) =>
    api<{ collected: boolean; cash_flows: Flow[] }>('GET', '/accounts/' + id + '/cash-flows').then(
      (found) => (setFlows(found.cash_flows), setCollected(found.collected), setError('')),
      (reason) => setError(explain(reason)),
    )
  useEffect(() => {
    setFlows(null)
    setForm(blank())
    setError('')
    if (account) load(account.account_id)
  }, [account?.account_id])
  async function add(event: FormEvent) {
    event.preventDefault()
    if (!account || busy) return
    const amount = Number(form.amount.replaceAll(',', ''))
    if (!form.date || form.date > todayKst()) return setError('날짜는 오늘까지 고를 수 있습니다.')
    if (!Number.isFinite(amount) || amount <= 0) return setError('금액을 0보다 큰 숫자로 적으세요.')
    setBusy(true)
    try {
      await api('POST', '/accounts/' + account.account_id + '/cash-flows', { flow_date: form.date, direction: form.direction, amount_krw: amount, remark: form.remark })
      setForm(blank())
      await load(account.account_id)
    } catch (reason) {
      setError(explain(reason))
    } finally {
      setBusy(false)
    }
  }
  async function remove(flow: Flow) {
    if (!account || busy) return
    setBusy(true)
    try {
      await api('DELETE', '/accounts/' + account.account_id + '/cash-flows/' + flow.flow_id)
      await load(account.account_id)
    } catch (reason) {
      setError(explain(reason))
    } finally {
      setBusy(false)
    }
  }
  const canEdit = !collected && !readOnly()
  return (
    <dialog ref={dialog} aria-labelledby="cash-flow-title" className="cash-flow-dialog">
      <h2 id="cash-flow-title">{account?.account_alias} 입출금 기록</h2>
      <p className="muted">
        {collected
          ? '증권사의 입출금 내역을 매일 저녁에 읽어 옵니다. 이체로 넣고 뺀 돈은 수익률에서 빠지고, 배당과 이자는 수익으로 남습니다.'
          : '이 증권사는 입출금 내역을 제공하지 않습니다. 넣거나 뺀 돈을 여기에 적으면 수익률에서 빠집니다.'}
      </p>
      {canEdit && (
        <form className="work-form cash-flow-form" onSubmit={add} noValidate>
          <label>
            날짜
            <input type="date" name="date" value={form.date} max={todayKst()} onChange={(e) => setForm({ ...form, date: e.target.value })} />
          </label>
          <label>
            구분
            <select name="direction" value={form.direction} onChange={(e) => setForm({ ...form, direction: e.target.value })}>
              <option value="in">입금</option>
              <option value="out">출금</option>
            </select>
          </label>
          <label>
            금액 (원)
            <input type="text" name="amount" inputMode="numeric" placeholder="1,000,000" value={grouped(form.amount)} onChange={(e) => setForm({ ...form, amount: ungrouped(e.target.value) })} />
          </label>
          <label>
            메모
            <input type="text" name="remark" maxLength={100} value={form.remark} onChange={(e) => setForm({ ...form, remark: e.target.value })} />
          </label>
          <button className="primary" disabled={busy}>
            기록 추가
          </button>
        </form>
      )}
      {error && (
        <p className="field-error" role="alert">
          {error}
        </p>
      )}
      {flows && flows.length > 0 && (
        <DataTable
          compact
          grid
          label="입출금 기록"
          columns={[{ label: '날짜' }, { label: '구분' }, { label: '금액', numeric: true }, { label: '종류', detail: true }, { label: '내용', detail: true }, ...(canEdit ? [{ label: '삭제', end: true }] : [])]}
          rows={flows.map((f) => ({
            key: f.flow_id,
            cells: [
              f.flow_date.replaceAll('-', '.'),
              <span className={f.direction === 'in' ? 'buy' : 'sell'}>{f.direction === 'in' ? '입금' : '출금'}</span>,
              won(Number(f.amount_krw)),
              <Badge tone="none">{f.category === 'transfer' ? '이체' : '수익'}</Badge>,
              f.remark || none,
              ...(canEdit
                ? [
                    <button type="button" className="icon-button danger" aria-label={f.flow_date + ' ' + won(Number(f.amount_krw)) + ' 기록 삭제'} title="기록 삭제" disabled={busy} onClick={() => remove(f)}>
                      <Icon name="trash" />
                    </button>,
                  ]
                : []),
            ],
          }))}
        />
      )}
      {flows && flows.length === 0 && <p className="muted">{collected ? '입출금 기록이 없습니다.' : '아직 적은 기록이 없습니다.'}</p>}
      <div className="work-actions">
        <button type="button" onClick={() => dialog.current?.close()}>
          닫기
        </button>
      </div>
    </dialog>
  )
}
