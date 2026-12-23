import { useMemo, useState } from 'react'
import type { KeyboardEvent, PointerEvent } from 'react'
import { scaleLinear } from '@visx/scale'
import { Bar, Circle, Line, LinePath } from '@visx/shape'
import { won } from '../orders'
import { profitClass } from '../portfolioData'
import type { ChartFill } from './TradeChart'
import { useChartWidth } from './useChartWidth'

export interface WholeTrade {
  fills: (ChartFill & { date: string })[]
  closes: { date: string; close: number }[]
  open: boolean
  unbought: boolean
}

const height = 200
const plotTop = 18
const plotBottom = height - 28
const sideName = { buy: '매수', sell: '매도' } as const
const priced = (value: number) => won(Math.round(value))
export const dayOf = (date: string) => date.slice(5).replace('-', '.')

// How long a finished trade took and how far the sale price was from the buy price. Fees and taxes are not in it.
export function TradeResult({ trade }: { trade: WholeTrade }) {
  if (trade.open || trade.unbought) return null
  const average = (side: 'buy' | 'sell') => {
    const mine = trade.fills.filter(fill => fill.side === side)
    return mine.reduce((sum, fill) => sum + Number(fill.price_krw) * fill.qty, 0) / mine.reduce((sum, fill) => sum + fill.qty, 0)
  }
  const [bought, sold] = [average('buy'), average('sell')]
  if (!(bought > 0 && sold > 0)) return null
  const days = Math.round((Date.parse(trade.fills[trade.fills.length - 1].date) - Date.parse(trade.fills[0].date)) / 86_400_000) + 1
  const rate = (sold / bought - 1) * 100
  return <p className="trade-result">{days}일 보유, 평균 {priced(bought)}에 사서 {priced(sold)}에 매도 <b className={profitClass(rate)}>{(rate > 0 ? '+' : '') + rate.toFixed(2)}%</b></p>
}

// A trade from its first buy to its last sell over the daily closes. The day the journal is about is shaded.
export function WholeTradeChart({ name, date, trade }: { name: string; date: string; trade: WholeTrade }) {
  const [parentRef, width] = useChartWidth()
  const [selected, setSelected] = useState<number | null>(null)
  const { fills, closes } = trade
  const days = useMemo(() => [...new Set([...closes, ...fills].map(row => row.date).concat(date))].sort(), [closes, fills, date])
  const at = new Map(days.map((day, index) => [day, index]))
  const prices = [...closes.map(row => row.close), ...fills.map(fill => fill.price_krw)]
  const high = Math.max(...prices)
  const low = Math.min(...prices)
  const padding = (high - low || high * 0.01 || 1) * 0.12
  const right = width - 10
  const left = Math.max(48, Math.round(high).toLocaleString('ko-KR').length * 7 + 14)
  const x = scaleLinear({ domain: [-0.5, days.length - 0.5], range: [left, right] })
  const y = scaleLinear({ domain: [low - padding, high + padding], range: [plotBottom, plotTop] })
  // Within its day a fill sits by the clock, so a buy and a sell of one day do not cover each other.
  const place = (fill: { date: string; time: string }) => {
    const minute = Number(fill.time.slice(0, 2)) * 60 + Number(fill.time.slice(3, 5))
    return x(at.get(fill.date)! + (Math.min(1, Math.max(0, (minute - 540) / 390)) - 0.5) * 0.7)
  }
  const levels = low === high ? [low] : y.ticks(3).filter(Number.isInteger)
  // The dates that matter are written: both ends and every day with a fill, unless two would touch.
  const labels: number[] = []
  for (const index of [...new Set([0, days.length - 1, ...fills.map(fill => at.get(fill.date)!)])].sort((a, b) =>
    Number(fills.some(f => f.date === days[b])) - Number(fills.some(f => f.date === days[a])) || a - b)) {
    if (labels.every(other => Math.abs(x(other) - x(index)) >= 42)) labels.push(index)
  }
  const activeDay = selected === null ? undefined : days[selected]
  const close = closes.find(row => row.date === activeDay)
  const trades = fills.filter(fill => fill.date === activeDay)

  function point(event: PointerEvent<SVGSVGElement>) {
    const index = Math.round(x.invert(event.clientX - event.currentTarget.getBoundingClientRect().left))
    setSelected(Math.min(days.length - 1, Math.max(0, index)))
  }
  function navigate(event: KeyboardEvent<SVGSVGElement>) {
    const index = selected ?? 0
    switch (event.key) {
      case 'ArrowRight': setSelected(Math.min(index + 1, days.length - 1)); break
      case 'ArrowLeft': setSelected(Math.max(index - 1, 0)); break
      case 'Home': setSelected(0); break
      case 'End': setSelected(days.length - 1); break
      case 'Escape': setSelected(null); break
      default: return
    }
    event.preventDefault()
  }

  const summary = name + ' 매매 전체. ' + fills.map(f => dayOf(f.date) + ' ' + f.time + ' ' + sideName[f.side] + ' ' + f.qty + '주 ' + priced(f.price_krw)).join(', ')
  const tipLeft = selected === null ? 0 : x(selected)
  return (
    <figure className="trade-chart">
      <figcaption>
        {closes.length > 0 && <span className="price-key">일별 종가</span>}
        <span className="buy">매수</span>
        <span className="sell">매도</span>
        <span className="day-key">이 일지의 날</span>
      </figcaption>
      <div className="trade-plot whole" ref={parentRef}>
        <svg width={width} height={height} role="img" tabIndex={0} aria-label={summary}
          onPointerMove={point} onPointerDown={point} onPointerLeave={event => { if (event.pointerType === 'mouse') setSelected(null) }}
          onFocus={() => setSelected(current => current ?? at.get(date)!)} onBlur={() => setSelected(null)} onKeyDown={navigate}>
          <Bar className="day" x={x(at.get(date)! - 0.5)} y={plotTop - 6} width={Math.max(2, x(1) - x(0))} height={plotBottom - plotTop + 6} />
          {levels.map(price => (
            <g key={price}>
              <Line from={{ x: left, y: y(price) }} to={{ x: right, y: y(price) }} className="grid" />
              <text x={left - 7} textAnchor="end" y={y(price)} dy="0.35em" className="tick">{price.toLocaleString('ko-KR')}</text>
            </g>
          ))}
          {labels.map(index => (
            <text key={index} x={Math.min(right - 16, Math.max(left + 16, x(index)))} y={height - 6} className="tick" textAnchor="middle">{dayOf(days[index])}</text>
          ))}
          <LinePath data={closes} x={row => x(at.get(row.date)!)} y={row => y(row.close)} className="price" />
          {closes.length === 1 && <Circle cx={x(at.get(closes[0].date)!)} cy={y(closes[0].close)} r={3} fill="var(--secondary)" />}
          {selected !== null && <Line from={{ x: x(selected), y: plotTop }} to={{ x: x(selected), y: plotBottom }} className="cross" />}
          {fills.map((fill, i) => fill.side === 'buy'
            ? <Circle key={i} cx={place(fill)} cy={y(fill.price_krw)} r={5} className="mark buy" />
            : <Bar key={i} x={place(fill) - 4.5} y={y(fill.price_krw) - 4.5} width={9} height={9} className="mark sell" />)}
        </svg>
        {activeDay && (
          <div className="trade-tip" role="status" style={{ left: tipLeft }} data-side={tipLeft > width / 2 ? 'left' : 'right'}>
            <b>{dayOf(activeDay)}</b>
            <span>종가 {close ? priced(close.close) : '미확인'}</span>
            {trades.map((fill, i) => <span key={i} className={fill.side}>{fill.time} {sideName[fill.side]} {fill.qty}주 {priced(fill.price_krw)}</span>)}
          </div>
        )}
      </div>
    </figure>
  )
}
