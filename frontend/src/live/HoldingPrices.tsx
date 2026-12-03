import { chartValue } from '../ChartTooltip'
import { useState } from 'react'
import { scaleLinear } from '@visx/scale'
import { LinePath } from '@visx/shape'
import { won } from '../orders'
import { stamp } from './api'
import { useChartWidth } from './useChartWidth'
import './holding-prices.css'

type Price = string | number
type Buy = { id: string; date: string; at: string; account: string; qty: number; price: Price; amount: Price; granularity: string }
type SellLine = { id: string; account: string; strategy: string; qty: number; price: Price; reason: string }
export interface PriceHistory {
  prices?: { date: string; close: Price; source?: string }[]
  buys?: Buy[]
  sell_lines?: SellLine[]
}
const amount = (n: Price) => won(Number(n))
const tradeDay = (date: string) => date.replaceAll('-', '.')

export function HoldingPrices({ history, start, end, average }: { history: PriceHistory; start: string; end: string; average: number }) {
  const [ref, width] = useChartWidth()
  const [hoverDay, setHoverDay] = useState('')
  const [picked, setPicked] = useState('')
  const prices = (history.prices ?? []).filter(p => p.date >= start && p.date <= end)
  const buys = (history.buys ?? []).filter(b => b.date >= start && b.date <= end)
  const lines = history.sell_lines ?? []
  const active = buys.find(b => b.id === picked) ?? buys.at(-1)
  const dates = [...new Set([...prices.map(p => p.date), ...buys.map(b => b.date)])].sort()
  const slots = new Map(dates.map((d, i) => [d, i]))
  const values = [...prices.map(p => Number(p.close)), ...buys.map(b => Number(b.price)), ...lines.map(l => Number(l.price))]
  if (average > 0) values.push(average)
  const lo = values.length ? values.reduce((a, b) => Math.min(a, b), Infinity) : 0
  const hi = values.reduce((a, b) => Math.max(a, b), 0)
  const pad = Math.max((hi - lo) * .1, hi * .005, 1)
  const bottom = Math.max(0, lo - pad)
  const top = hi + pad
  const left = Math.max(46, Math.ceil(Math.round(top).toLocaleString('ko-KR').length * 8 + 10))
  const right = Math.max(left + 2, width - 10)
  const x = (date: string) => left + (right - left) * (dates.length === 1 ? .5 : (slots.get(date) ?? 0) / Math.max(1, dates.length - 1))
  const priceScale = scaleLinear<number>({ domain: [bottom, top], range: [156, 12], nice: true })
  const y = (price: Price) => priceScale(Number(price))
  const selectedDay = slots.has(hoverDay) ? hoverDay : prices.at(-1)?.date
  const quote = prices.find(p => p.date === selectedDay)
  const latestBuy = history.buys?.filter(b => b.date <= end).at(-1)
  function pickDay(event: React.PointerEvent<SVGSVGElement>) {
    const px = event.clientX - event.currentTarget.getBoundingClientRect().left
    const index = Math.round((px - left) / (right - left) * (dates.length - 1))
    setHoverDay(dates[Math.min(dates.length - 1, Math.max(0, index))])
  }
  return <section className="hp-chart" aria-label="주가 차트">
    <div className="hp-head"><h3>주가 차트</h3>
      <span aria-live="polite">{selectedDay && tradeDay(selectedDay)} {quote ? (quote.source === 'balance' ? '잔고 기준가 ' : '종가 ') + amount(quote.close) : ''}</span>
    </div>
    <div ref={ref} className="hp-plot">
      {!!dates.length && <svg width="100%" height="188" role="img" tabIndex={0} aria-label="주가와 매수 체결 위치. 좌우 방향키로 날짜별 가격 확인"
        onPointerMove={pickDay} onPointerDown={pickDay} onPointerLeave={event => { if (event.pointerType !== 'touch') setHoverDay('') }} onBlur={() => setHoverDay('')}
        onKeyDown={e => {
          if (e.key === 'Escape') return setHoverDay('')
          if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return
          e.preventDefault()
          const at = slots.get(selectedDay ?? '') ?? dates.length - 1
          setHoverDay(dates[Math.min(dates.length - 1, Math.max(0, at + (e.key === 'ArrowRight' ? 1 : -1)))])
        }}>
        {priceScale.ticks(4).map((v, i) => <g key={i}>
          <line x1={left} x2={right} y1={y(v)} y2={y(v)} stroke="var(--divider)" />
          <text x={left - 6} y={y(v) + 4} textAnchor="end">{Math.round(v).toLocaleString('ko-KR')}</text>
        </g>)}
        {hoverDay && slots.has(hoverDay) && <line className="hp-cross" x1={x(hoverDay)} x2={x(hoverDay)} y1={10} y2={156} />}
        {average > 0 && <line {...chartValue('평균 매수가 ' + amount(average))} className="hp-avg" x1={left} x2={right} y1={y(average)} y2={y(average)} />}
        {lines.map(l => <line {...chartValue(l.account + ' ' + l.strategy + '\n매도 기준가 ' + amount(l.price) + ' / ' + l.qty + '주')} className="hp-exit" key={l.id} x1={left} x2={right} y1={y(l.price)} y2={y(l.price)} />)}
        <LinePath data={prices} x={p => x(p.date)} y={p => y(p.close)} fill="none" stroke="#0d9488" strokeWidth={2} />
        {prices.length === 1 && <circle cx={x(prices[0].date)} cy={y(prices[0].close)} r={3} fill="#0d9488" />}
        {buys.map(b => <g key={b.id} {...chartValue(tradeDay(b.date) + ' 매수 ' + amount(b.price) + ' / ' + b.qty + '주 / ' + amount(b.amount))} onClick={() => setPicked(b.id)} className="hp-marker">
          <circle cx={x(b.date)} cy={y(b.price)} r={9} fill="transparent" />
          <circle cx={x(b.date)} cy={y(b.price)} r={b.id === active?.id ? 5 : 3.5} fill="#b45309" stroke="white" strokeWidth={1.5} />
        </g>)}
        <text x={left} y={180}>{tradeDay(dates[0])}</text>
        {dates.length > 1 && <text x={right} y={180} textAnchor="end">{tradeDay(dates[dates.length - 1])}</text>}
      </svg>}
    </div>
    {!dates.length && <p className="muted">이 기간에 기록된 종가와 매수 체결이 없습니다.</p>}
    <div className="hp-key">
      {prices.length > 0 && <span><i className="hp-close-key" />주가</span>}
      {buys.length > 0 && <span><i className="hp-buy-key" />매수 체결</span>}
      {average > 0 && <span><i className="hp-avg-key" />현재 평균 매입가 {amount(average)}</span>}
    </div>
    {lines.map(l => <p className="hp-strategy" key={l.id}><i className="hp-exit-key" />{l.strategy} / {l.account} / {l.qty.toLocaleString('ko-KR')}주<br />
      <strong>현재 {l.reason === 'trail' ? '추적 매도선' : '손절선'} {amount(l.price)}</strong></p>)}
    {active ? <div className="hp-fill">
      <label>매수 체결 <select aria-label="매수 체결 선택" value={active.id} onChange={e => setPicked(e.target.value)}>
        {[...buys].reverse().map(b => <option key={b.id} value={b.id}>{stamp(b.at)} / {b.account} / {b.qty.toLocaleString('ko-KR')}주</option>)}
      </select></label>
      <p>{active.granularity === 'order_total' ? '주문 평균 체결가' : '체결가'} {amount(active.price)} × {active.qty.toLocaleString('ko-KR')}주 <strong>매수금액 {amount(active.amount)}</strong></p>
    </div> : dates.length > 0 && <p className="muted">이 기간에 확인된 매수 체결이 없습니다.{latestBuy && <> 최근 매수는 {tradeDay(latestBuy.date)}, {amount(latestBuy.amount)}입니다.</>}</p>}
  </section>
}
