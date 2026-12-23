import { chartValue } from '../ChartTooltip'
import { useEffect, useRef, useState } from 'react'
import { scaleLinear } from '@visx/scale'
import { LinePath } from '@visx/shape'
import { won } from '../orders'
import { profitClass, signedWon } from '../portfolioData'
import { stamp, todayKst } from './api'
import { signedWhole, type TradeProfit } from './TradeMoney'
import { useChartWidth } from './useChartWidth'
import type { GuardRecord } from './HoldingGuard'
import { guardLevels } from './guardChart'
import { PricePeriod, type TradingPeriod } from './PricePeriod'
import { HoldingDialog } from './HoldingDialog'
import './holding-prices.css'

type Price = string | number
type Fill = { id: string; date: string; at: string; account: string; qty: number; price: Price; amount: Price; granularity: string }
type SellLine = { id: string; account: string; strategy: string; qty: number; price: Price; reason: string }
type Close = { date: string; close: Price }
// The holding the screen is about: the shares held now, or the last ones that were sold.
export interface Held { since: string; until: string | null; first_price: Price; last_price: Price | null; high: Close | null; low: Close | null; profit?: TradeProfit }
export interface PriceHistory {
  // What every trade of the stock earned, with the shares held now. `trades` counts the finished ones.
  profit?: TradeProfit & { trades: number }
  held?: Held | null
  prices?: { date: string; close: Price; source?: string }[]
  buys?: Fill[]
  sells?: Fill[]
  sell_lines?: SellLine[]
}
// How a buy and a sell are drawn: a triangle up and a triangle down, so that they differ without the color.
const sides = {
  buy: { name: '매수', mark: '▲', shape: 'M 0 -6 L 6 5 L -6 5 Z', fill: 'var(--up)' },
  sell: { name: '매도', mark: '▼', shape: 'M 0 6 L 6 -5 L -6 -5 Z', fill: 'var(--down)' },
} as const
const amount = (n: Price) => won(Number(n))
const tradeDay = (date: string) => date.replaceAll('-', '.')

type Profit = { date: string; profit: number }
const series = {
  close: ['주가', 'hp-close-key'], profit: ['평가손익', 'hp-profit-key'],
  average: ['평균 매입가', 'hp-avg-key'], buys: ['매수 체결', 'hp-buy-key'], sells: ['매도 체결', 'hp-sell-key'],
  exits: ['전략 매도선', 'hp-exit-key'], floors: ['보호 매도선', 'hp-floor-key'], targets: ['도달가', 'hp-target-key'],
} as const
export type ChartLayer = keyof typeof series
type GuardMark = { id: string; label: string; price: number; kind: 'target' | 'floor' | 'planned' }

function GuardGuides({ marks, left, right, y }: { marks: GuardMark[]; left: number; right: number; y: (price: number) => number }) {
  const groups: GuardMark[][] = []
  // Within one hit target, show the actual price interval and expose every threshold in one tooltip.
  for (const mark of [...marks].sort((a, b) => b.price - a.price)) {
    const group = groups.at(-1)
    if (group && y(mark.price) - y(group[0].price) <= 6) group.push(mark)
    else groups.push([mark])
  }
  return groups.map(group => {
    const first = group[0]
    const top = y(first.price)
    const bottom = y(group[group.length - 1].price)
    const text = group.map(mark => mark.label + ' ' + amount(Math.round(mark.price))).join('\n')
    return <g key={first.id} {...chartValue(text)}>
      <rect x={left} y={top - 3} width={right - left} height={bottom - top + 6} fill="transparent" />
      {group.length === 1
        ? <line className={'hp-guard-' + first.kind} x1={left} x2={right} y1={top} y2={top} />
        : <line className="hp-guard-band" x1={left} x2={right} y1={(top + bottom) / 2} y2={(top + bottom) / 2}
            strokeWidth={Math.max(1, bottom - top)} />}
    </g>
  })
}

const daysBetween = (from: string, to: string) => Math.round((Date.parse(to) - Date.parse(from)) / 86_400_000)

// How long the stock was held and how far its price went meanwhile, all against the price of the first buy.
function HeldSummary({ held, price, whole }: { held: Held; price: number; whole: TradeProfit | undefined }) {
  // The money of this holding alone, when no figure at the top of the screen is the same: a holding without a sale is its 평가손익.
  const mine = held.profit?.total_krw != null && held.profit.realized_krw !== null && Math.round(held.profit.total_krw) !== Math.round(whole?.total_krw ?? NaN) ? held.profit : null
  const today = todayKst()
  const last = held.until ? Number(held.last_price) : price
  const day = (date: string) => date === today ? '오늘' : date.slice(0, 4) === today.slice(0, 4) ? tradeDay(date.slice(5)) : tradeDay(date)
  const days = daysBetween(held.since, held.until ?? today) + 1
  const closes = [held.high, held.low].filter(p => p !== null)
  // While it is held, the price of now can be beyond every close so far.
  const seen = held.until || !price ? closes : [...closes.filter(p => p.date !== today), { date: today, close: price }]
  const high = seen.length ? seen.reduce((a, b) => Number(b.close) > Number(a.close) ? b : a) : null
  const low = seen.length ? seen.reduce((a, b) => Number(b.close) < Number(a.close) ? b : a) : null
  const moved = (label: string, to: number, note: string) => {
    const rate = (to / Number(held.first_price) - 1) * 100
    return <div><dt>{label}</dt><dd className={profitClass(rate)}>{(rate > 0 ? '+' : '') + rate.toFixed(2)}%</dd><dd className="hp-held-note">{note}</dd></div>
  }
  return <dl className="hp-held" aria-label="보유 기간의 손익과 주가">
    {mine && <div><dt>{held.until ? '마지막 매매 손익' : '이번 보유 손익'}</dt><dd className={profitClass(Math.round(mine.total_krw!))}>{signedWhole(mine.total_krw!)}</dd>
      <dd className="hp-held-note">{mine.return_pct === null ? '' : '산 금액의 ' + (mine.return_pct > 0 ? '+' : '') + mine.return_pct.toFixed(2) + '%'}</dd></div>}
    <div><dt>보유 기간</dt><dd>{days}일{held.until ? '' : '째'}</dd>
      <dd className="hp-held-note">{held.until && held.until !== held.since ? day(held.since) + ' ~ ' + day(held.until) : day(held.since) + (held.until ? ' 하루' : ' 첫 매수')}</dd></div>
    {last > 0 && moved(held.until ? '첫 매수가 대비 매도가' : '첫 매수가 대비 지금', last, amount(held.first_price) + ' → ' + amount(last))}
    {high && low && high.date !== low.date && <>
      {moved('가장 높았던 날', Number(high.close), day(high.date) + ' ' + amount(high.close))}
      {moved('가장 낮았던 날', Number(low.close), day(low.date) + ' ' + amount(low.close))}
    </>}
  </dl>
}

interface Props {
  held: Held | null
  price: number
  guards: GuardRecord[]
  history: PriceHistory
  profits: Profit[]
  start: string
  end: string
  average: number
  defaultPeriod: boolean
  onApplyPeriod: (range: TradingPeriod) => void
}
export function HoldingPrices({ held, price, history, profits, start, end, average, guards, defaultPeriod, onApplyPeriod }: Props) {
  const [settingsOpen, setSettingsOpen] = useState(false)
  const [hidden, setHidden] = useState<ChartLayer[]>(['average', 'exits', 'floors', 'targets'])
  const [draftHidden, setDraftHidden] = useState<ChartLayer[]>(hidden)
  const [draftAll, setDraftAll] = useState(false)
  const markerRef = useRef<SVGGElement | null>(null)
  const fillRef = useRef<HTMLDivElement>(null)
  const [ref, width] = useChartWidth()
  const [hoverDay, setHoverDay] = useState('')
  const [picked, setPicked] = useState('')
  useEffect(() => {
    if (picked && !fillRef.current?.contains(document.activeElement)) fillRef.current?.focus()
  }, [picked])
  const prices = (history.prices ?? []).filter(p => p.date >= start && p.date <= end)
  const buys = (history.buys ?? []).filter(b => b.date >= start && b.date <= end)
  const sells = (history.sells ?? []).filter(s => s.date >= start && s.date <= end)
  // Fills before the period are not on the chart. They are counted, so that a sale just outside it is not taken for missing.
  const before = { buy: (history.buys ?? []).filter(b => b.date < start), sell: (history.sells ?? []).filter(s => s.date < start) }
  const firstFill = [...before.buy, ...before.sell].map(fill => fill.date).sort()[0]
  const [allLevels, setAllLevels] = useState(false)
  const lines = (history.sell_lines ?? []).filter(line => !guards.some(g => g.plan_id === line.id))
  const plans = guards.map(guard => {
    const levels = guardLevels(guard)
    // The API rounds its next trigger to two decimals. Two tiers can share that price.
    const nextLevels = levels.filter(l => l.trigger !== null && l.trigger > guard.highest_krw &&
      guard.next_trigger_krw !== null && Math.abs(l.trigger - guard.next_trigger_krw) < 0.006)
    return { guard, levels, nextLevels }
  })
  const guardLines = plans.flatMap(({ guard, levels, nextLevels }) => {
    const marks = levels.flatMap(level => {
      const pending = level.trigger !== null && level.trigger > guard.highest_krw
      const next = nextLevels.includes(level)
      const current = !pending && (level.trigger === null || (guard.active_floor_krw !== null && Math.abs(level.floor - guard.active_floor_krw) < 0.006))
      const key = guard.plan_id + '-' + level.label
      const marks: GuardMark[] = []
      if (current || next || allLevels) {
        marks.push({ id: key + '-floor', label: guard.account_alias + ' ' + level.label + (pending ? ' 도달 후 매도선' : ' 매도선'),
          price: level.floor, kind: pending ? 'planned' : 'floor' })
      }
      if (level.trigger !== null && (next || (pending && allLevels))) {
        marks.push({ id: key + '-trigger', label: guard.account_alias + ' ' + level.label + ' 도달가', price: level.trigger, kind: 'target' })
      }
      return marks
    })
    const floor = guard.active_floor_krw
    if (floor !== null && !marks.some(m => m.kind === 'floor' && Math.abs(m.price - floor) < 0.006)) {
      marks.push({ id: guard.plan_id + '-active', label: guard.account_alias + ' 현재 보호 매도선', price: floor, kind: 'floor' })
    }
    return marks
  })
  const fills = [
    ...(hidden.includes('buys') ? [] : buys.map(fill => ({ ...fill, side: 'buy' as const }))),
    ...(hidden.includes('sells') ? [] : sells.map(fill => ({ ...fill, side: 'sell' as const }))),
  ].sort((a, b) => a.at.localeCompare(b.at))
  // A day with both sides sets them apart, or one would cover the other at a close price.
  const apart = (fill: { date: string; side: 'buy' | 'sell' }) =>
    fills.some(other => other.date === fill.date && other.side !== fill.side) ? (fill.side === 'buy' ? -6 : 6) : 0
  const active = fills.find(fill => fill.id === picked)
  const available: Record<ChartLayer, boolean> = {
    close: !!prices.length, profit: !!profits.length, average: average > 0, buys: !!buys.length, sells: !!sells.length, exits: !!lines.length,
    floors: guardLines.some(l => l.kind !== 'target'), targets: guardLines.some(l => l.kind === 'target'),
  }
  const shown = (layer: ChartLayer) => available[layer] && !hidden.includes(layer)
  const visibleGuards = guardLines.filter(l => shown(l.kind === 'target' ? 'targets' : 'floors'))
  const dates = [...new Set([...prices.map(p => p.date), ...buys.map(b => b.date), ...sells.map(s => s.date), ...profits.map(p => p.date)])].sort()
  const profitByDate = new Map(profits.map(p => [p.date, p.profit]))
  const slots = new Map(dates.map((d, i) => [d, i]))
  const values = [
    ...(shown('close') ? prices.map(p => Number(p.close)) : []),
    ...fills.map(fill => Number(fill.price)),
    ...(shown('exits') ? lines.map(l => Number(l.price)) : []),
    ...visibleGuards.map(l => l.price),
  ]
  if (shown('average')) values.push(average)
  const lo = values.length ? values.reduce((a, b) => Math.min(a, b), Infinity) : 0
  const hi = values.reduce((a, b) => Math.max(a, b), 0)
  const pad = Math.max((hi - lo) * .1, hi * .005, 1)
  const bottom = Math.max(0, lo - pad)
  const top = hi + pad
  const priceScale = scaleLinear<number>({ domain: [bottom, top], range: [160, 14], nice: true })
  const profitLow = Math.min(0, ...profits.map(p => p.profit))
  const profitHigh = Math.max(0, ...profits.map(p => p.profit))
  const profitScale = scaleLinear<number>({ domain: profitLow === profitHigh ? [-1, 1] : [profitLow, profitHigh], range: [160, 14], nice: true })
  const axes = []
  if (values.length) axes.push({ name: '주당 가격', scale: priceScale })
  if (shown('profit')) axes.push({ name: '평가손익', scale: profitScale })
  const labeledAxes = axes.map(axis => {
    const unit = Math.max(...axis.scale.domain().map(Math.abs)) >= 100000 ? 10000 : 1
    const ticks = axis.scale.ticks(4).filter(Number.isInteger).map(value => ({
      value, text: (value / unit).toLocaleString('ko-KR', { maximumFractionDigits: 4 }),
    }))
    return { ...axis, ticks, title: axis.name + (unit === 1 ? ' (원)' : ' (만원)'),
      margin: Math.max(18, ...ticks.map(t => t.text.length * 8 + 10)) }
  })
  const left = labeledAxes[0]?.margin ?? 10
  const right = Math.max(left + 2, width - (labeledAxes[1]?.margin ?? 10))
  const x = (date: string) => left + (right - left) * (dates.length === 1 ? .5 : (slots.get(date) ?? 0) / Math.max(1, dates.length - 1))
  const y = (price: Price) => priceScale(Number(price))
  // The days of the holding are shaded, half a day beyond the first and the last, so that one day is a band too.
  const heldDays = held ? dates.filter(date => date >= held.since && (!held.until || date <= held.until)) : []
  const half = dates.length > 1 ? (right - left) / (dates.length - 1) / 2 : (right - left) / 2
  const band = heldDays.length ? { from: Math.max(left, x(heldDays[0]) - half), to: Math.min(right, x(heldDays[heldDays.length - 1]) + half) } : null
  const selectedDay = active?.date ?? (slots.has(hoverDay) ? hoverDay : dates.at(-1))
  const quote = prices.find(p => p.date === selectedDay)
  const dailyProfit = profitByDate.get(selectedDay ?? '')
  function showFill(id: string, marker: SVGGElement) {
    markerRef.current = marker
    setPicked(id)
  }
  function closeFill() {
    setPicked('')
    markerRef.current?.focus()
  }
  function pickDay(event: React.PointerEvent<SVGSVGElement>) {
    if (!dates.length) return
    const px = event.clientX - event.currentTarget.getBoundingClientRect().left
    const index = Math.round((px - left) / (right - left) * (dates.length - 1))
    setHoverDay(dates[Math.min(dates.length - 1, Math.max(0, index))])
  }
  return <section className="hp-chart" aria-label="주가 차트">
    <div className="hd-chart-head">
      <h3>주가와 평가손익</h3>
      <button type="button" aria-haspopup="dialog" onClick={() => {
        setDraftHidden(hidden)
        setDraftAll(allLevels)
        setSettingsOpen(true)
      }}>기간 및 표시</button>
    </div>
    {held && <HeldSummary held={held} price={price} whole={history.profit} />}
    <div className="hd-chart-meta"><span>{defaultPeriod && !held ? '최근 3개월' : tradeDay(start) + ' ~ ' + tradeDay(end)}</span>
      <div className="hd-legend">{band && <span><i aria-hidden="true" className="hp-held-key" />보유한 날</span>}{(Object.keys(series) as ChartLayer[]).filter(shown).map(layer =>
        <span key={layer}><i aria-hidden="true" className={series[layer][1]} />{series[layer][0]}</span>)}</div>
    </div>
    {settingsOpen && <HoldingDialog title="기간 및 표시" onClose={() => setSettingsOpen(false)}>
      <PricePeriod initial={{ start, end }} onCancel={() => setSettingsOpen(false)} onApply={range => {
        setHidden(draftHidden)
        setAllLevels(draftAll)
        setPicked('')
        setHoverDay('')
        setSettingsOpen(false)
        if (range.start !== start || range.end !== end) onApplyPeriod(range)
      }}>
        <fieldset className="hd-layers"><legend>표시 항목</legend>
          {(Object.keys(series) as ChartLayer[]).filter(layer => available[layer]).map(layer =>
            <label key={layer}><input type="checkbox" checked={!draftHidden.includes(layer)}
              onChange={e => setDraftHidden(e.target.checked ? draftHidden.filter(item => item !== layer) : [...draftHidden, layer])} />
              {series[layer][0]}</label>)}
          {plans.length > 0 && <label><input type="checkbox" checked={draftAll} onChange={e => setDraftAll(e.target.checked)} />모든 단계 선 표시</label>}
        </fieldset>
      </PricePeriod>
    </HoldingDialog>}
    <div ref={ref} className="hp-plot">
      {axes.length > 0 && <>
        <div className="hp-axis-titles">{labeledAxes.map(axis => <span key={axis.name}>{axis.title}</span>)}</div>
        <svg width="100%" height="190" role="img" tabIndex={0} aria-label="보유 종목 추이. 좌우 방향키로 날짜별 금액 확인"
        onPointerMove={pickDay} onPointerDown={pickDay} onPointerLeave={event => { if (event.pointerType !== 'touch') setHoverDay('') }} onBlur={() => setHoverDay('')}
        onKeyDown={e => {
          if (e.key === 'Escape') return setHoverDay('')
          if (!dates.length) return
          if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return
          e.preventDefault()
          const at = slots.get(selectedDay ?? '') ?? dates.length - 1
          setPicked('')
          setHoverDay(dates[Math.min(dates.length - 1, Math.max(0, at + (e.key === 'ArrowRight' ? 1 : -1)))])
        }}>
        {band && <rect className="hp-held-band" x={band.from} y={10} width={band.to - band.from} height={150} />}
        {labeledAxes.map((axis, index) => <g key={axis.name} aria-hidden="true">
          {axis.ticks.map(t => <g key={t.value}>
            {index === 0 && <line x1={left} x2={right} y1={axis.scale(t.value)} y2={axis.scale(t.value)} stroke="var(--divider)" />}
            <text x={index === 0 ? left - 6 : right + 6} y={axis.scale(t.value) + 4} textAnchor={index === 0 ? 'end' : 'start'}>{t.text}</text>
          </g>)}
        </g>)}
        {hoverDay && slots.has(hoverDay) && <line className="hp-cross" x1={x(hoverDay)} x2={x(hoverDay)} y1={10} y2={156} />}
        {shown('average') && <line {...chartValue('평균 매수가 ' + amount(average))} className="hp-avg" x1={left} x2={right} y1={y(average)} y2={y(average)} />}
        {shown('exits') && lines.map(l => <line {...chartValue(l.account + ' ' + l.strategy + '\n매도 기준가 ' + amount(l.price) + ' / ' + l.qty + '주')} className="hp-exit" key={l.id} x1={left} x2={right} y1={y(l.price)} y2={y(l.price)} />)}
        <GuardGuides marks={visibleGuards} left={left} right={right} y={y} />
        {shown('close') && <LinePath data={prices} x={p => x(p.date)} y={p => y(p.close)} fill="none" stroke="#1e293b" strokeWidth={2} />}
        {shown('close') && prices.length === 1 && <circle cx={x(prices[0].date)} cy={y(prices[0].close)} r={3} fill="#1e293b" />}
        {shown('profit') && <g className="hp-profit">
          <LinePath data={dates} defined={date => profitByDate.has(date)} x={x} y={date => profitScale(profitByDate.get(date)!)} />
          {profits.filter(p => profits.length === 1 || p.date === selectedDay).map(p => <circle key={p.date} cx={x(p.date)} cy={profitScale(p.profit)} r={p.date === selectedDay ? 4 : 2.5} />)}
        </g>}
        {fills.map(f => <g key={f.id} tabIndex={0} aria-label={tradeDay(f.date) + ' ' + sides[f.side].name + ' ' + amount(f.price) + ' / ' + f.qty + '주 / ' + amount(f.amount)} role="button" aria-pressed={active?.id === f.id} onClick={event => showFill(f.id, event.currentTarget)} onKeyDown={event => {
          if (event.key === 'Enter' || event.key === ' ') {
            event.preventDefault()
            showFill(f.id, event.currentTarget)
          }
        }} className="hp-marker" transform={`translate(${x(f.date) + apart(f)} ${y(f.price)})`}>
          <rect x={apart(f) > 0 ? -6 : -22} y={-22} width={apart(f) ? 28 : 44} height={44} fill="transparent" />
          <path d={sides[f.side].shape} fill={sides[f.side].fill} stroke="white" strokeWidth={1} />
        </g>)}
        {dates.length > 0 && <text x={left} y={180}>{tradeDay(dates[0])}</text>}
        {dates.length > 1 && <text x={right} y={180} textAnchor="end">{tradeDay(dates[dates.length - 1])}</text>}
      </svg></>}
    </div>
    {!axes.length && <p className="muted">{Object.values(available).some(Boolean) ? '표시할 항목을 선택하세요.' : '이 기간에 표시할 기록이 없습니다.'}</p>}
    {selectedDay && axes.length > 0 && <div className="hp-readout" aria-live="polite">
      <time>{tradeDay(selectedDay)}</time>
      {shown('close') && <span>{quote?.source === 'balance' ? '잔고 기준가' : '종가'} <b>{quote ? amount(quote.close) : '기록 없음'}</b></span>}
      {shown('profit') && <span>평가손익 <b className={dailyProfit === undefined ? '' : profitClass(dailyProfit)}>{dailyProfit === undefined ? '기록 없음' : signedWon(dailyProfit)}</b></span>}
    </div>}
    {firstFill && <p className="muted">이 기간 전에 {[before.buy.length && '매수 ' + before.buy.length + '건', before.sell.length && '매도 ' + before.sell.length + '건'].filter(Boolean).join(', ')}이 더 있습니다.{' '}
      <button type="button" className="text-button" onClick={() => onApplyPeriod({ start: firstFill, end })}>첫 체결부터 보기</button></p>}
    {active && <div ref={fillRef} tabIndex={-1} className="hp-fill" role="region" aria-label={'선택한 ' + sides[active.side].name + ' 체결'}>
      <div>{fills.length > 1 && <label>체결 선택
        <select value={active.id} onChange={event => setPicked(event.target.value)}>
          {fills.map(f => <option key={f.id} value={f.id}>{sides[f.side].name} / {stamp(f.at)} / {f.account} / {amount(f.price)} / {f.qty}주</option>)}
        </select>
      </label>}<strong className={active.side}>{sides[active.side].mark} {sides[active.side].name}</strong>　{stamp(active.at)}　{active.account}
        <p>{active.granularity === 'order_total' ? '주문 평균 체결가' : '체결가'} {amount(active.price)} × {active.qty.toLocaleString('ko-KR')}주
          <strong>{sides[active.side].name}금액 {amount(active.amount)}</strong></p>
      </div>
      <button type="button" onClick={closeFill}>닫기</button>
    </div>}
    {shown('exits') && lines.map(l => <p className="hp-strategy" key={l.id}><i className="hp-exit-key" />{l.strategy} / {l.account} / {l.qty.toLocaleString('ko-KR')}주<br />
      <strong>현재 {l.reason === 'trail' ? '추적 매도선' : '손절선'} {amount(l.price)}</strong></p>)}
  </section>
}
