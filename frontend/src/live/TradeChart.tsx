import { useMemo, useState } from 'react'
import type { KeyboardEvent, PointerEvent } from 'react'
import { useChartWidth } from './useChartWidth'
import { scaleLinear } from '@visx/scale'
import { Bar, Circle, Line, LinePath } from '@visx/shape'
import { won } from '../orders'

export interface ChartBar {
  time: string
  open: number
  high: number
  low: number
  close: number
  volume: number
}
export interface ChartFill {
  time: string
  side: 'buy' | 'sell'
  qty: number
  price_krw: number
  account_alias: string
}

const height = 240
const plotTop = 18
const plotBottom = height - 28
const minutes = (time: string) => Number(time.slice(0, 2)) * 60 + Number(time.slice(3, 5))
const clock = (minute: number) => String(Math.floor(minute / 60)).padStart(2, '0') + ':' + String(minute % 60).padStart(2, '0')
const sideName = { buy: '매수', sell: '매도' } as const
const priced = (value: number) => won(Math.round(value))

export function TradeChart({ name, bars, fills }: { name: string; bars: ChartBar[]; fills: ChartFill[] }) {
  const [parentRef, width] = useChartWidth()
  const [selected, setSelected] = useState<number | null>(null)
  // Include executions that fall in a minute with no recorded bar.
  const times = useMemo(() => [...new Set([...bars, ...fills].map(row => minutes(row.time)))].sort((a, b) => a - b), [bars, fills])
  const first = times[0]
  const last = times[times.length - 1]
  const prices = [...bars.flatMap(bar => [bar.low, bar.high]), ...fills.map(fill => Number(fill.price_krw))]
  const high = Math.max(...prices)
  const low = Math.min(...prices)
  const padding = (high - low || high * 0.01 || 1) * 0.08
  const right = width - 10
  const left = Math.max(48, Math.round(high).toLocaleString('ko-KR').length * 7 + 14)
  const x = scaleLinear({ domain: [first, last], range: [left, right] })
  const y = scaleLinear({ domain: [low - padding, high + padding], range: [plotBottom, plotTop] })
  const levels = low === high ? [low] : y.ticks(4).filter(Number.isInteger)
  const minStep = (last - first) / Math.max(1, Math.floor((right - left) / 85))
  const step = [1, 5, 15, 30, 60, 120, 240, 480].find(interval => interval >= minStep) ?? 720
  const timeTicks = [first]
  for (let time = Math.ceil(first / step) * step; time < last; time += step) {
    if (x(time) - x(first) >= 50 && x(last) - x(time) >= 50) timeTicks.push(time)
  }
  if (last !== first) timeTicks.push(last)
  const activeTime = selected === null ? undefined : times[selected]
  const bar = activeTime === undefined ? undefined : bars.find(row => minutes(row.time) === activeTime)
  const trades = activeTime === undefined ? [] : fills.filter(row => minutes(row.time) === activeTime)

  function point(event: PointerEvent<SVGSVGElement>) {
    const minute = x.invert(event.clientX - event.currentTarget.getBoundingClientRect().left)
    setSelected(times.reduce((best, time, index) => Math.abs(time - minute) < Math.abs(times[best] - minute) ? index : best, 0))
  }

  function navigate(event: KeyboardEvent<SVGSVGElement>) {
    const index = selected ?? 0
    switch (event.key) {
      case 'ArrowRight': setSelected(Math.min(index + 1, times.length - 1)); break
      case 'ArrowLeft': setSelected(Math.max(index - 1, 0)); break
      case 'Home': setSelected(0); break
      case 'End': setSelected(times.length - 1); break
      case 'Escape': setSelected(null); break
      default: return
    }
    event.preventDefault()
  }

  const summary = name + ' 분봉, ' + bars[0].time + '부터 ' + bars.at(-1)!.time + '까지, 저가 ' + priced(Math.min(...bars.map(row => row.low))) + ', 고가 ' + priced(Math.max(...bars.map(row => row.high))) + '. ' + fills.map(f => f.time + ' ' + sideName[f.side] + ' ' + f.qty + '주 ' + priced(Number(f.price_krw))).join(', ')
  return (
    <figure className="trade-chart">
      <figcaption>
        <span className="price-key">1분봉 종가</span>
        <span className="buy">매수</span>
        <span className="sell">매도</span>
      </figcaption>
      <div className="trade-plot" ref={parentRef}>
        {width > 0 && (
          <svg width={width} height={height} role="img" tabIndex={0} aria-label={summary}
            onPointerMove={point} onPointerDown={point} onPointerLeave={event => { if (event.pointerType === 'mouse') setSelected(null) }}
            onFocus={() => setSelected(current => current ?? 0)} onBlur={() => setSelected(null)} onKeyDown={navigate}>
            {levels.map(price => (
              <g key={price}>
                <Line from={{ x: left, y: y(price) }} to={{ x: right, y: y(price) }} className="grid" />
                <text x={left - 7} textAnchor="end" y={y(price)} dy="0.35em" className="tick">{price.toLocaleString('ko-KR')}</text>
              </g>
            ))}
            {timeTicks.map((time, i) => (
              <text key={time} x={x(time)} y={height - 6} className="tick" textAnchor={timeTicks.length === 1 ? 'middle' : i === 0 ? 'start' : time === last ? 'end' : 'middle'}>{clock(time)}</text>
            ))}
            <LinePath data={bars} x={row => x(minutes(row.time))} y={row => y(row.close)} className="price" />
            {bars.length === 1 && <Circle cx={x(minutes(bars[0].time))} cy={y(bars[0].close)} r={3} fill="var(--secondary)" />}
            {activeTime !== undefined && <Line from={{ x: x(activeTime), y: plotTop }} to={{ x: x(activeTime), y: plotBottom }} className="cross" />}
            {fills.map((fill, i) => {
              const cx = x(minutes(fill.time))
              const cy = y(Number(fill.price_krw))
              const alignLeft = cx > (left + right) / 2
              return (
                <g key={i}>
                  {fill.side === 'buy'
                    ? <Circle cx={cx} cy={cy} r={5} className="mark buy" />
                    : <Bar x={cx - 4.5} y={cy - 4.5} width={9} height={9} className="mark sell" />}
                  {fills.length === 1 && (
                    <text x={cx + (alignLeft ? -10 : 10)} y={cy - 9} textAnchor={alignLeft ? 'end' : 'start'} className="mark-label">
                      {sideName[fill.side]} {fill.qty}주 {priced(Number(fill.price_krw))}
                    </text>
                  )}
                </g>
              )
            })}
          </svg>
        )}
        {activeTime !== undefined && (
          <div className="trade-tip" role="status" style={{ left: x(activeTime) }} data-side={x(activeTime) > width / 2 ? 'left' : 'right'}>
            <b>{clock(activeTime)}</b>
            <span>종가 {bar ? priced(bar.close) : '미확인'}</span>
            {trades.map((fill, i) => <span key={i} className={fill.side}>{sideName[fill.side]} {fill.qty}주 {priced(Number(fill.price_krw))}</span>)}
          </div>
        )}
      </div>
    </figure>
  )
}
