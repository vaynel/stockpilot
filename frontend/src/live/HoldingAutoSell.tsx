import { useEffect, useState } from 'react'
import type { Dispatch, SetStateAction } from 'react'
import { won } from '../orders'
import { Tabs } from '../workspace/Tabs'
import { api, explain } from './api'
import type { AccountDetail, Position } from './api'
import { HoldingCloseStop, type CloseStopRule } from './HoldingCloseStop'
import { HoldingDialog } from './HoldingDialog'
import { HoldingGuard, guardStatus, type GuardRecord } from './HoldingGuard'
import { closeStopPath } from './useHoldingCloseStops'
import { guardLevels } from './guardChart'

export function HoldingAutoSell({ symbol, account, accounts, position, selectAccount, guards, setGuards, onChanged, stop, retryStop, saveStop }: {
  symbol: string; account: AccountDetail; accounts: AccountDetail[]; position?: Position; selectAccount: (id: string) => void
  stop?: { rule?: CloseStopRule; error?: string }; retryStop: () => void; saveStop: (rule: CloseStopRule) => void
  guards: GuardRecord[]; setGuards: Dispatch<SetStateAction<GuardRecord[]>>; onChanged: () => void
}) {
  const [editing, setEditing] = useState(false)
  const [tab, setTab] = useState('수익 보전')
  const [busy, setBusy] = useState(false)
  const rule = stop?.rule
  const stopError = stop?.error
  const [loaded, setLoaded] = useState(false)
  const [guardError, setGuardError] = useState('')
  const [retry, setRetry] = useState(0)
  const real = account.environment === 'real'
  const path = closeStopPath(account.account_id, symbol)
  const guard = guards.find(g => g.account_id === account.account_id && g.symbol === symbol) ?? null
  const levels = guard ? guardLevels(guard) : []
  useEffect(() => {
    if (busy) return
    let active = true
    let timer: ReturnType<typeof setTimeout>
    async function load() {
      await api<{ guards: GuardRecord[] }>('GET', '/trading/guards?symbol=' + encodeURIComponent(symbol)).then(
        next => { if (active) { setGuards(next.guards); setLoaded(true); setGuardError('') } },
        reason => { if (active) setGuardError(explain(reason)) },
      )
      if (active) timer = setTimeout(load, 60_000)
    }
    void load()
    return () => { active = false; clearTimeout(timer) }
  }, [busy, retry, setGuards, symbol])

  const retryLoad = <button type="button" onClick={() => setRetry(n => n + 1)}>다시 조회</button>
  const guardProblems = guardError ? <p role="alert">{guardError} {retryLoad}</p> : null
  const stopProblems = stopError ? <p role="alert">{stopError} <button type="button" onClick={retryStop}>다시 조회</button></p> : null
  const stopState = !real ? '실계좌 전용' : stopError ? '조회 실패' : !rule ? '조회 중' : rule.enabled ? '켜짐' : '꺼짐'
  const restricted = rule && [
    rule.halted && '전체 자동매매 정지', !rule.connected && '증권사 연결 확인 필요',
    !rule.auto_sell_enabled && '계좌 자동매도 꺼짐', !rule.orders_supported && '증권사 주문 전송 꺼짐',
  ].filter(Boolean).join(', ')

  return <section className="hd-guard" aria-label="자동매도">
    <div className="hd-chart-head"><h3>자동매도</h3>
      <button type="button" aria-haspopup="dialog" onClick={() => { setTab(position ? '수익 보전' : '마감 손절'); setEditing(true) }}>설정</button>
    </div>
    {accounts.length > 1 ? <select className="hd-auto-account" aria-label="자동매도 계좌" value={account.account_id}
      onChange={e => selectAccount(e.target.value)}>{accounts.map(a => <option key={a.account_id} value={a.account_id}>{a.account_alias}</option>)}</select> :
      <p className="hd-auto-account">{account.account_alias}</p>}
    <dl className="hd-rule-list">
      <div><dt>수익 보전</dt><dd>{guardError ? '조회 실패' : loaded ? guardStatus(guard) : '조회 중'}</dd>
        {loaded && guard && !guardError && <dd className="hd-rule-terms">
          {guard.active_floor_krw === null ? '보호 매도선 도달 대기' : <>장중 <strong>{won(Math.round(guard.active_floor_krw))}</strong> 이하에서 {guard.active_sell_pct != null && `${guard.active_sell_pct}% `}매도</>}
          {guard.next_trigger_krw !== null && <small>다음 도달가 {won(Math.round(guard.next_trigger_krw))}</small>}
        </dd>}
      </div>
      <div><dt>마감 손절</dt><dd>{stopState}</dd>
        {rule?.enabled && !stopError && <dd className="hd-rule-terms">평단 대비 <strong>{Number(rule.loss_pct)}% 이상 하락</strong>한 채 마감하면 다음 정규장에 {rule.sell_pct}% 매도</dd>}
      </div>
    </dl>
    {guardProblems}{stopProblems}
    {guard && guard.stop_pct > 0 && !guardError && <p className="hd-stop-note">장중 고정 손절 켜짐 / 매입가 대비 {guard.stop_pct}% 하락 시 감시 수량 전량 매도</p>}
    {restricted && (guard || rule?.enabled) && !stopError && <p role="note">주문 전송 제한 / {restricted}</p>}
    {levels.length > 0 && !guardError && <details className="hd-levels"><summary>단계별 기준가</summary>
      <div className="hp-level-table"><table aria-label={account.account_alias + ' 수익 보전 단계'}>
        <thead><tr><th>단계</th><th>도달가</th><th>매도 기준가</th><th>매도 비중</th></tr></thead>
        <tbody>{levels.map(level => <tr key={level.label}><th scope="row">{level.label}</th>
          <td>{level.trigger === null ? '항상 적용' : won(Math.round(level.trigger))}</td>
          <td>{won(Math.round(level.floor))}</td><td>{level.sellPct}%</td></tr>)}</tbody>
      </table></div>
    </details>}
    {editing && <HoldingDialog title="자동매도 설정" busy={busy} onClose={() => setEditing(false)}>
      <p className="hd-rule-context">{account.account_alias} / {position?.name ?? symbol}</p>
      <fieldset className="hd-rule-picker" disabled={busy}>
        <Tabs label="자동매도 규칙" views={['수익 보전', '마감 손절'].map(label => ({ label, selected: tab === label, select: () => setTab(label) }))} />
      </fieldset>
      <div hidden={tab !== '수익 보전'}>
        {guardProblems}
        {!loaded ? !guardError && <p>수익 보전 설정을 불러오는 중입니다.</p> : !position ? <p>현재 이 계좌에 보유 수량이 없습니다.</p> :
          <fieldset className="hd-rule-editor" disabled={Boolean(guardError)}><HoldingGuard symbol={symbol} activeAccountId={account.account_id} position={position} currentGuard={guard} busy={busy} setBusy={setBusy}
            onSaved={saved => {
              setGuards(prev => [...prev.filter(g => g.account_id !== account.account_id), ...(saved ? [saved] : [])])
              onChanged()
            }} /></fieldset>}
      </div>
      <div hidden={tab !== '마감 손절'}>
        {stopProblems}
        {!real ? <p>마감 손절 실주문은 실계좌에서 설정할 수 있습니다.</p> : !rule ? !stopError && <p>마감 손절 설정을 불러오는 중입니다.</p> :
          <fieldset className="hd-rule-editor" disabled={Boolean(stopError)}><HoldingCloseStop path={path} alias={account.account_alias} symbol={symbol} qty={position?.position_qty ?? 0}
            basis={Number(position?.avg_price_krw ?? 0)} rule={rule} onSaved={saveStop} busy={busy} setBusy={setBusy} /></fieldset>}
      </div>
    </HoldingDialog>}
  </section>
}
