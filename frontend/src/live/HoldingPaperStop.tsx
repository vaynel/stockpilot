import { useEffect, useState } from 'react'
import { won } from '../orders'
import { api, explain, stamp } from './api'

type Money = string | number | null
type Exit = {
  signal_date: string; signal_qty: number; remaining: number; threshold: Money; mark: Money
  status: 'pending' | 'filled' | 'sold' | 'missing'; filled_at: string | null; qty: number; price: Money
}
type Account = {
  account_id: string; alias: string; as_of: string | null; basis: Money; mark: Money; threshold: Money; shadow_qty: number; events: Exit[]
}
type Report = { start: string | null; loss_pct: Money; accounts: Account[] }
const money = (n: Money) => n === null ? '미확인' : won(Number(n))
const quantity = (n: number) => n.toLocaleString('ko-KR') + '주'
const labels = { pending: '모의 매도 대기', filled: '모의 매도 완료', sold: '대상 수량 소진', missing: '체결 시세 확인 대기' }

function Signal({ event }: { event: Exit }) {
  return <li>
    <strong>{labels[event.status]}</strong>
    <span>{event.signal_date} 신호 / {quantity(event.signal_qty)}</span>
    <span>마감 평가가 {money(event.mark)} / 손절 기준가 {money(event.threshold)}</span>
    {event.status === 'filled' && <span>{stamp(event.filled_at)} / {quantity(event.qty)} / 주당 {money(event.price)}</span>}
    {event.status === 'pending' && <span>다음 정규장 거래 가능 시세에 잔여 {quantity(event.remaining)} 모의 매도</span>}
    {event.status === 'sold' && <span>실제 매도 또는 잔고 감소로 남은 대상 수량이 없습니다.</span>}
    {event.status === 'missing' && <span>해당 거래일의 시세와 가격 기준이 확인되면 모의 체결을 계산합니다.</span>}
  </li>
}

export function HoldingPaperStop({ symbol, scope }: { symbol: string; scope: string }) {
  const [data, setData] = useState<Report | null>(null)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    let active = true
    setData(null)
    setError('')
    const query = scope ? '?' + new URLSearchParams({ account_ids: scope }) : ''
    api<Report>('GET', '/positions/' + encodeURIComponent(symbol) + '/paper-stop' + query).then(
      next => { if (active) setData(next) },
      reason => { if (active) setError(explain(reason)) },
    )
    return () => { active = false }
  }, [symbol, scope, attempt])
  return <section className="hd-paper" aria-label="손절 모의운용 현황">
    {error ? <><p role="alert">{error}</p><button type="button" onClick={() => setAttempt(n => n + 1)}>다시 시도</button></> :
      !data ? <p role="status">손절 기록을 불러오는 중입니다.</p> :
      data.loss_pct === null || !data.start ? <p>손절 모의운용을 시작하기 전입니다.</p> :
      <>
        <h4>마감 손절 <span>모의운용</span></h4>
        <p>계좌별 마감 평가가가 평단보다 {Number(data.loss_pct)}% 이상 낮으면 다음 정규장의 첫 거래 가능 가격으로 모의 매도합니다. 실제 주문은 전송하지 않습니다.</p>
        <small>모의운용 시작 {data.start}</small>
        {data.accounts.length === 0 && <p>시작일 이후 이 종목의 마감 보유 기록이 없습니다.</p>}
        {data.accounts.map(a => <section className="hd-paper-account" key={a.account_id} aria-label={a.alias + ' 손절 기록'}>
          <h4>{a.alias}</h4>
          <small>{a.as_of} 마감 기준</small>
          <dl>
            <div><dt>평단</dt><dd>{money(a.basis)}</dd></div>
            <div><dt>마감 평가가</dt><dd>{money(a.mark)}</dd></div>
            <div><dt>손절 기준가</dt><dd>{money(a.threshold)}</dd></div>
            <div><dt>모의 보유 수량</dt><dd>{quantity(a.shadow_qty)}</dd></div>
          </dl>
          {a.events.length ? <><ul><Signal event={a.events[0]} /></ul>
            {a.events.length > 1 && <details><summary>이전 신호 {a.events.length - 1}건</summary><ul>{a.events.slice(1).map(e => <Signal key={e.signal_date} event={e} />)}</ul></details>}
          </> : <p>{a.mark === null ? '마감 평가가를 확인할 수 없습니다.' : '손절 신호가 없습니다.'}</p>}
        </section>)}
      </>}
  </section>
}
