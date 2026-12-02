import { LinePath } from '@visx/shape'
import { useLayoutEffect, useRef, useState } from 'react'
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

const H = 240
const minutes = (clock: string) => Number(clock.slice(0, 2)) * 60 + Number(clock.slice(3))
const sideName = { buy: '매수', sell: '매도' } as const
const priced = (value: number) => won(Math.round(value))

// One stock's day as a line of minute closes, with the investor's own buys and sells marked where they happened.
// The price line is neutral, so the only color on the chart is the marks: red up for a buy, blue down for a sell.
export function TradeChart({ name, bars, fills }: { name: string; bars: ChartBar[]; fills: ChartFill[] }) {
  const plot = useRef<SVGSVGElement>(null)
  const frame = useRef<HTMLDivElement>(null)
  const [at, setAt] = useState<number | null>(null)
  // The drawing is as wide as its place on the page, so a label of 12px is 12px on a phone too.
  const [W, setW] = useState(640)
  useLayoutEffect(() => {
    const el = frame.current
    if (!el) return
    const fit = () => el.clientWidth && setW(el.clientWidth)
    fit()
    const watch = new ResizeObserver(fit)
    watch.observe(el)
    return () => watch.disconnect()
  }, [])
  // The time axis covers the minutes that have bars: a half day fills the width as a whole day does.
  const first = Math.min(...bars.map((b) => minutes(b.time)), ...fills.map((f) => minutes(f.time)))
  const last = Math.max(first + 1, ...bars.map((b) => minutes(b.time)), ...fills.map((f) => minutes(f.time)))
  const clockOf = (minute: number) => String(Math.floor(minute / 60)).padStart(2, '0') + ':' + String(Math.round(minute) % 60).padStart(2, '0')
  const prices = [...bars.flatMap((b) => [b.high, b.low]), ...fills.map((f) => Number(f.price_krw))]
  const top = Math.max(...prices)
  const bottom = Math.min(...prices)
  const span = top - bottom || top * 0.01 || 1
  const high = top + span * 0.08
  const low = bottom - span * 0.08
  const pad = { left: Math.max(48, Math.round(high).toLocaleString('ko-KR').length * 8 + 8), right: 8, top: 20, bottom: 24 }
  const x = (clock: string) => pad.left + ((minutes(clock) - first) / (last - first)) * (W - pad.left - pad.right)
  const y = (price: number) => pad.top + ((high - price) / (high - low)) * (H - pad.top - pad.bottom)
  const levels = [...new Set([top, (top + bottom) / 2, bottom])]
  // A few fills carry their label on the chart. More than that would cover the line, so they are read from the table and the pointer.
  const labelled = fills.length <= 4
  const shown = at === null ? null : bars[at]
  const here = shown ? fills.filter((f) => f.time === shown.time) : []
  function move(clientX: number) {
    const box = plot.current?.getBoundingClientRect()
    if (!box || !bars.length) return
    const minute = first + (((clientX - box.left) / box.width) * W - pad.left) / (W - pad.left - pad.right) * (last - first)
    let nearest = 0
    bars.forEach((b, i) => {
      if (Math.abs(minutes(b.time) - minute) < Math.abs(minutes(bars[nearest].time) - minute)) nearest = i
    })
    setAt(nearest)
  }
  const summary = name + ' 분봉, ' + bars[0].time + '부터 ' + bars.at(-1)!.time + '까지, 저가 ' + priced(bottom) + ', 고가 ' + priced(top) + '. ' + fills.map((f) => f.time + ' ' + sideName[f.side] + ' ' + f.qty + '주 ' + priced(Number(f.price_krw))).join(', ')
  return (
    <figure className="trade-chart">
      <div className="trade-plot" ref={frame}>
        <svg ref={plot} viewBox={'0 0 ' + W + ' ' + H} role="img" aria-label={summary} onPointerMove={(e) => move(e.clientX)} onPointerDown={(e) => move(e.clientX)} onPointerLeave={() => setAt(null)}>
          {levels.map((price) => (
            <g key={price}>
              <line x1={pad.left} x2={W - pad.right} y1={y(price)} y2={y(price)} className="grid" />
              <text x={pad.left - 7} textAnchor="end" y={y(price) + 4} className="tick">
                {Math.round(price).toLocaleString('ko-KR')}
              </text>
            </g>
          ))}
          {[clockOf(first), clockOf(Math.round((first + last) / 2)), clockOf(last)].map((clock, i) => (
            <text key={clock} x={x(clock)} y={H - 6} className="tick" textAnchor={i === 0 ? 'start' : i === 2 ? 'end' : 'middle'}>
              {clock}
            </text>
          ))}
          <LinePath data={bars} x={b => x(b.time)} y={b => y(b.close)} className="price" />
          {bars.length === 1 && <circle cx={x(bars[0].time)} cy={y(bars[0].close)} r={3} fill="var(--secondary)" />}
          {shown && <line x1={x(shown.time)} x2={x(shown.time)} y1={pad.top} y2={H - pad.bottom} className="cross" />}
          {fills.map((f, i) => {
            const cx = x(f.time)
            const cy = y(Number(f.price_krw))
            const up = f.side === 'buy'
            // A triangle that points the way the trade went, ringed in the surface color so it stays whole over the line.
            const points = up ? `${cx},${cy - 7} ${cx - 7},${cy + 6} ${cx + 7},${cy + 6}` : `${cx},${cy + 7} ${cx - 7},${cy - 6} ${cx + 7},${cy - 6}`
            const label = sideName[f.side] + ' ' + f.qty + '주 ' + priced(Number(f.price_krw))
            const right = cx - pad.left >= label.length * 7 + 12 && cx > (pad.left + W - pad.right) / 2
            return (
              <g key={i}>
                <polygon points={points} className={'mark ' + f.side} />
                {labelled && (
                  <text x={cx + (right ? -11 : 11)} y={cy + (up ? 18 : -10)} textAnchor={right ? 'end' : 'start'} className="mark-label">
                    {sideName[f.side]} {f.qty}주 {Math.round(Number(f.price_krw)).toLocaleString('ko-KR')}
                  </text>
                )}
              </g>
            )
          })}
        </svg>
        {shown && (
          <div className="trade-tip" style={{ left: (x(shown.time) / W) * 100 + '%' }} data-side={x(shown.time) > W / 2 ? 'left' : 'right'}>
            <b>{shown.time}</b> {priced(shown.close)}
            {here.map((f, i) => (
              <span key={i} className={f.side}>
                {f.side === 'buy' ? '▲' : '▼'} {sideName[f.side]} {f.qty}주 {priced(Number(f.price_krw))}
              </span>
            ))}
          </div>
        )}
      </div>
      <figcaption>
        <span className="buy">▲ 매수</span>
        <span className="sell">▼ 매도</span>
        <span>선은 1분봉 종가입니다</span>
      </figcaption>
    </figure>
  )
}
