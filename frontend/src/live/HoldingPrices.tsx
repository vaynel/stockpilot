import { chartValue } from '../ChartTooltip'
import { useState } from 'react'
import { scaleLinear } from '@visx/scale'
import { LinePath } from '@visx/shape'
import { won } from '../orders'
import { stamp } from './api'
import { useChartWidth } from './useChartWidth'
import type { GuardRecord } from './HoldingGuard'
import { guardLevels } from './guardChart'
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

export function HoldingPrices({ history, start, end, average, guards }: { guards: GuardRecord[]; history: PriceHistory; start: string; end: string; average: number }) {
  const [ref, width] = useChartWidth()
  const [hoverDay, setHoverDay] = useState('')
  const [picked, setPicked] = useState('')
  const prices = (history.prices ?? []).filter(p => p.date >= start && p.date <= end)
  const buys = (history.buys ?? []).filter(b => b.date >= start && b.date <= end)
  const [allLevels, setAllLevels] = useState(false)
  const lines = (history.sell_lines ?? []).filter(line => !guards.some(g => g.plan_id === line.id))
  const plans = guards.map(guard => {
    const levels = guardLevels(guard)
    // The API rounds its next trigger to two decimals. Two tiers can share that price.
    const nextLevels = levels.filter(l => l.trigger !== null && l.trigger > guard.highest_krw &&
      guard.next_trigger_krw !== null && Math.abs(l.trigger - guard.next_trigger_krw) < 0.006)
    return { guard, levels, nextLevels }
  })
  const guardLines = plans.flatMap(({ guard, levels, nextLevels }) => levels.flatMap(level => {
    const pending = level.trigger !== null && level.trigger > guard.highest_krw
    const next = nextLevels.includes(level)
    const current = !pending && (level.trigger === null || (guard.active_floor_krw !== null && Math.abs(level.floor - guard.active_floor_krw) < 0.006))
    const key = guard.plan_id + '-' + level.label
    const marks: { id: string; label: string; price: number; kind: string }[] = []
    if (current || next || allLevels) {
      marks.push({ id: key + '-floor', label: guard.account_alias + ' ' + level.label + (pending ? ' 도달 후 매도선' : ' 매도선'),
        price: level.floor, kind: pending ? 'planned' : 'floor' })
    }
    if (level.trigger !== null && (next || (pending && allLevels))) {
      marks.push({ id: key + '-trigger', label: guard.account_alias + ' ' + level.label + ' 도달가', price: level.trigger, kind: 'target' })
    }
    return marks
  }))
  const active = buys.find(b => b.id === picked) ?? buys.at(-1)
  const dates = [...new Set([...prices.map(p => p.date), ...buys.map(b => b.date)])].sort()
  const slots = new Map(dates.map((d, i) => [d, i]))
  const values = [...prices.map(p => Number(p.close)), ...buys.map(b => Number(b.price)), ...lines.map(l => Number(l.price)), ...guardLines.map(l => l.price)]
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
  // Keep nearby thresholds at their exact prices. Offset only the labels and connect them to their lines.
  const labels = !allLevels && plans.length === 1 ? guardLines.map(line => ({ ...line, labelY: y(line.price) }))
    .sort((a, b) => a.labelY - b.labelY) : []
  labels.forEach((l, i) => { l.labelY = Math.max(l.labelY, i ? labels[i - 1].labelY + 16 : 12) })
  for (let i = labels.length - 1; i >= 0; i--) {
    labels[i].labelY = Math.min(labels[i].labelY, i + 1 < labels.length ? labels[i + 1].labelY - 16 : 156)
  }
  const selectedDay = slots.has(hoverDay) ? hoverDay : prices.at(-1)?.date
  const quote = prices.find(p => p.date === selectedDay)
  const latestBuy = history.buys?.filter(b => b.date <= end).at(-1)
  function pickDay(event: React.PointerEvent<SVGSVGElement>) {
    if (!dates.length) return
    const px = event.clientX - event.currentTarget.getBoundingClientRect().left
    const index = Math.round((px - left) / (right - left) * (dates.length - 1))
    setHoverDay(dates[Math.min(dates.length - 1, Math.max(0, index))])
  }
  return <section className="hp-chart" aria-label="주가 차트">
    <div className="hp-head"><h3>주가 차트</h3>
      <span aria-live="polite">{selectedDay && tradeDay(selectedDay)} {quote ? (quote.source === 'balance' ? '잔고 기준가 ' : '종가 ') + amount(quote.close) : ''}</span>
    </div>
    <div ref={ref} className="hp-plot">
      {(dates.length > 0 || guardLines.length > 0) && <svg width="100%" height="188" role="img" tabIndex={0} aria-label="주가와 매수 체결 위치, 매도 기준가와 도달가. 좌우 방향키로 날짜별 가격 확인"
        onPointerMove={pickDay} onPointerDown={pickDay} onPointerLeave={event => { if (event.pointerType !== 'touch') setHoverDay('') }} onBlur={() => setHoverDay('')}
        onKeyDown={e => {
          if (e.key === 'Escape') return setHoverDay('')
          if (!dates.length) return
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
        {guardLines.map(l => <g key={l.id} {...chartValue(l.label + ' ' + amount(Math.round(l.price)))}>
          <rect x={left} y={y(l.price) - 3} width={right - left} height={6} fill="transparent" />
          <line className={'hp-guard-' + l.kind} x1={left} x2={right} y1={y(l.price)} y2={y(l.price)} />
        </g>)}
        <LinePath data={prices} x={p => x(p.date)} y={p => y(p.close)} fill="none" stroke="#0d9488" strokeWidth={2} />
        {prices.length === 1 && <circle cx={x(prices[0].date)} cy={y(prices[0].close)} r={3} fill="#0d9488" />}
        {buys.map(b => <g key={b.id} {...chartValue(tradeDay(b.date) + ' 매수 ' + amount(b.price) + ' / ' + b.qty + '주 / ' + amount(b.amount))} onClick={() => setPicked(b.id)} className="hp-marker">
          <circle cx={x(b.date)} cy={y(b.price)} r={9} fill="transparent" />
          <circle cx={x(b.date)} cy={y(b.price)} r={b.id === active?.id ? 5 : 3.5} fill="#b45309" stroke="white" strokeWidth={1.5} />
        </g>)}
        <g className="hp-direct-labels" aria-hidden="true" pointerEvents="none">
          {labels.map(l => <g key={l.id} className={'hp-direct-' + l.kind}>
            <path d={`M${left},${y(l.price)} l5,0 L${left + 12},${l.labelY} h4`} />
            <text x={left + 19} y={l.labelY + 4}>
              {l.kind === 'target' ? '도달가' : l.kind === 'planned' ? '도달 후 매도' : '매도선'} {amount(Math.round(l.price))}
            </text>
          </g>)}
        </g>
        {dates.length > 0 && <text x={left} y={180}>{tradeDay(dates[0])}</text>}
        {dates.length > 1 && <text x={right} y={180} textAnchor="end">{tradeDay(dates[dates.length - 1])}</text>}
      </svg>}
    </div>
    {!dates.length && <p className="muted">이 기간에 기록된 종가와 매수 체결이 없습니다.</p>}
    <div className="hp-key">
      {prices.length > 0 && <span><i className="hp-close-key" />주가</span>}
      {buys.length > 0 && <span><i className="hp-buy-key" />매수 체결</span>}
      {average > 0 && <span><i className="hp-avg-key" />현재 평균 매입가 {amount(average)}</span>}
    </div>
    {plans.length > 0 && <div className="hp-protection">
      <div className="hp-head"><h4>수익 보전 기준가</h4>
        <label><input type="checkbox" checked={allLevels} onChange={e => setAllLevels(e.target.checked)} /> 모든 단계 선 표시</label>
      </div>
      {plans.map(({ guard, levels, nextLevels }) => <div key={guard.plan_id} className="hp-plan">
        <p><strong>{guard.account_alias}</strong>{!guard.auto_sell_enabled || !guard.orders_supported ? ' / 자동매도 꺼짐' : guard.state === 'exiting' ? ' / 매도 주문 처리 중' : ''}</p>
        <div className="hp-key">
          {guard.active_floor_krw !== null && <span><i className="hp-floor-key" />현재 보호 매도선 {amount(Math.round(guard.active_floor_krw))}</span>}
          {guard.next_trigger_krw !== null && <span><i className="hp-target-key" />다음 도달가 {amount(Math.round(guard.next_trigger_krw))}</span>}
          {nextLevels.map(l => <span key={l.label}><i className="hp-planned-key" />{l.label} 도달 후 매도선 {amount(Math.round(l.floor))}</span>)}
        </div>
        <table aria-label={guard.account_alias + ' 수익 보전 단계'}><thead><tr><th>단계</th><th>도달가</th><th>매도 기준가</th><th>매도 비중</th></tr></thead>
          <tbody>{levels.map(l => <tr key={l.label}><th scope="row">{l.label}</th>
            <td>{l.trigger === null ? '항상 적용' : amount(Math.round(l.trigger))}</td>
            <td>{amount(Math.round(l.floor))}</td><td>{l.sellPct}%</td></tr>)}</tbody>
        </table>
      </div>)}
    </div>}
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
