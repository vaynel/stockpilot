import { useEffect, useId, useState } from 'react'
import { api, explain, todayKst } from './api'
import { grouped, ungrouped } from './number'
import { readOnly } from './session'

type Rule = {
  enabled: boolean; loss_pct: string | null; sell_pct: number | null
  auto_sell_enabled: boolean; connected: boolean; orders_supported: boolean; halted: boolean
  signal_date: string | null; target_qty: number | null; filled_qty: number; order_status: string | null
}
const statuses: Record<string, string> = {
  pending: '시세 대기', skipped: '주문 생략', created: '전송 대기', held: '전송 보류',
  sending: '전송 중', unknown: '접수 확인 중', accepted: '주문 접수', done: '주문 종료',
  cancelled: '주문 취소', rejected: '주문 거절',
}

export function HoldingCloseStop({ accountId, alias, symbol, qty, basis }: {
  accountId: string; alias: string; symbol: string; qty: number; basis: number
}) {
  const prefix = useId()
  const path = '/trading/close-stops/' + encodeURIComponent(accountId) + '/' + encodeURIComponent(symbol)
  const [rule, setRule] = useState<Rule | null>(null)
  const [loss, setLoss] = useState('')
  const [share, setShare] = useState('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)
  const [retry, setRetry] = useState(0)
  useEffect(() => {
    let current = true
    setError('')
    api<Rule>('GET', path).then(next => {
      if (!current) return
      setRule(next)
      setLoss(next.loss_pct ?? '')
      setShare(String(next.sell_pct ?? ''))
    }, reason => { if (current) setError(explain(reason)) })
    return () => { current = false }
  }, [path, retry])
  const lossOK = /^\d+(\.\d{1,2})?$/.test(loss) && Number(loss) > 0 && Number(loss) < 100
  const shareOK = /^\d+$/.test(share) && Number(share) >= 1 && Number(share) <= 100
  async function save(enabled: boolean) {
    if (busy || (enabled && (!lossOK || !shareOK))) return
    setBusy(true)
    setError('')
    setNotice('')
    try {
      const next = await api<Rule>('PUT', path, enabled ? { enabled, loss_pct: loss, sell_pct: Number(share) } : { enabled })
      setRule(next)
      setNotice(enabled ? '실주문 설정을 저장했습니다.' : '마감 손절 실주문을 껐습니다.')
    } catch (reason) { setError(explain(reason)) }
    finally { setBusy(false) }
  }
  if (!qty && rule && !rule.enabled) return null
  return <section className="hd-paper hd-close-stop" aria-label={alias + ' 마감 손절 실주문'}>
    <h4>{alias} <span>{rule ? (rule.enabled ? '실주문 켜짐' : '실주문 꺼짐') : ''}</span></h4>
    {error && <p role="alert">{error}</p>}
    {!rule ? error ? <button onClick={() => setRetry(n => n + 1)}>다시 조회</button> : <p>설정을 불러오는 중입니다.</p> : <>
      <p>설정 후 마감 평가가가 평단보다 지정한 비율 이상 낮으면, 다음 정규장의 첫 거래 가능 시세를 확인하고 지정가 매도를 요청합니다.</p>
      {(!rule.auto_sell_enabled || !rule.orders_supported || !rule.connected || rule.halted) && <p role="note">주문 전송이 제한되어 있습니다. {[
        rule.halted && '전체 자동매매 정지', !rule.connected && '증권사 연결 확인 필요', !rule.auto_sell_enabled && '계좌 자동매도 꺼짐',
        !rule.orders_supported && '증권사 주문 전송 꺼짐',
      ].filter(Boolean).join(', ')}</p>}
      {rule.signal_date && <p>최근 신호 {rule.signal_date} / 대상 {grouped(rule.target_qty)}주 / 누적 체결 {grouped(rule.filled_qty)}주 / {statuses[rule.order_status ?? ''] ?? '확인 중'}{' '}
        <a href={'#/orders?' + new URLSearchParams({ q: symbol, account: alias, start: rule.signal_date, end: todayKst() })}>주문 이력 보기</a></p>}
      {!readOnly() && rule.enabled && (Number(loss) !== Number(rule.loss_pct) || Number(share) !== rule.sell_pct) &&
        <p>현재 적용 중인 하락률 {rule.loss_pct}% / 매도 비율 {rule.sell_pct}%</p>}
      {readOnly() ? rule.enabled && <p>손절 하락률 {rule.loss_pct}% / 매도 비율 {rule.sell_pct}%</p> :
        <form className="hd-paper-ratio" onSubmit={e => { e.preventDefault(); void save(true) }}>
          <label htmlFor={prefix + '-loss'}>마감 손절 하락률 (%)</label>
          <input id={prefix + '-loss'} aria-invalid={Boolean(loss) && !lossOK} aria-describedby={prefix + '-loss-help'} inputMode="decimal" value={grouped(loss)} disabled={busy} onChange={e => { setLoss(ungrouped(e.target.value)); setNotice('') }} />
          <small id={prefix + '-loss-help'}>{lossOK ? '현재 평단 기준 손절가 ' + Math.floor(basis * (10000 - Math.round(Number(loss) * 100)) / 10000).toLocaleString('ko-KR') + '원' : '0보다 크고 100보다 작은 값, 소수 둘째 자리까지'}</small>
          <label htmlFor={prefix + '-share'}>보유 수량 중 매도 비율 (%)</label>
          <input id={prefix + '-share'} aria-invalid={Boolean(share) && !shareOK} aria-describedby={prefix + '-share-help'} inputMode="numeric" value={grouped(share)} disabled={busy} onChange={e => { setShare(ungrouped(e.target.value)); setNotice('') }} />
          <small id={prefix + '-share-help'}>{shareOK ? '현재 ' + grouped(qty) + '주 기준 ' + grouped(Math.floor(qty * Number(share) / 100)) + '주 (소수점 버림)' : '1부터 100 사이의 정수'}</small>
          <p>신호 후 매도한 수량과 미체결 매도 주문은 차감합니다. 장중 고정 손절과 수익 보전은 별도로 적용됩니다. 부분 매도 후에는 마감 평가가가 기준가 위로 회복해야 다음 손절 신호를 받습니다.</p>
          <div className="hd-paper-ratio-controls">
            <button className="primary" disabled={busy || !qty || !lossOK || !shareOK || (rule.enabled && Number(loss) === Number(rule.loss_pct) && Number(share) === rule.sell_pct)}>
              {rule.enabled ? '실주문 설정 저장' : '마감 손절 실주문 켜기'}
            </button>
            {rule.enabled && <button type="button" disabled={busy} onClick={() => void save(false)}>실주문 끄기</button>}
          </div>
        </form>}
      <span role="status">{notice}</span>
    </>}
  </section>
}
