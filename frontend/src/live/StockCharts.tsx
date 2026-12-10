import { chartValue } from '../ChartTooltip'
import { useState } from 'react'
import { useChartWidth } from './useChartWidth'
import type { KeyboardEvent, ReactNode } from 'react'
import { localPoint } from '@visx/event'
import { scaleBand, scaleLinear } from '@visx/scale'
import { Bar, LinePath } from '@visx/shape'
import { Threshold } from '@visx/threshold'
import { TooltipWithBounds } from '@visx/tooltip'
import { won } from '../orders'

// The charts of the stock report. One color says one thing: teal is this stock, a grey dash is an average, red and blue are up and down.
export const day = (date: string) => Number(date.slice(5, 7)) + '월 ' + Number(date.slice(8, 10)) + '일'
const priced = (value: number) => won(Math.round(value))
export const signedPct = (value: number, unit = '%') => (value > 0 ? '+' : value < 0 ? '−' : '') + Math.abs(value).toFixed(1) + unit
const qty = (value: number) => (value > 0 ? '+' : value < 0 ? '−' : '') + Math.abs(value).toLocaleString('ko-KR') + '주'

// A chart read left to right, one point after another. The pointer or the arrow keys pick a point, and its values show beside it.
function Plot({ label, height, count, left, tip, children }: { label: string; left: number; height: number; count: number; tip: (index: number) => ReactNode; children: (x: (index: number) => number, width: number) => ReactNode }) {
  const [ref, width] = useChartWidth()
  const [at, setAt] = useState<number | null>(null)
  const scale = scaleLinear<number>({ domain: [0, Math.max(count - 1, 1)], range: [0, Math.max(1, width - left)] })
  const pick = (event: React.PointerEvent<SVGSVGElement>) => {
    const point = localPoint(event.currentTarget, event)
    if (point) setAt(Math.max(0, Math.min(count - 1, Math.round(scale.invert(point.x - left)))))
  }
  function step(event: KeyboardEvent) {
    const move = event.key === 'ArrowLeft' ? -1 : event.key === 'ArrowRight' ? 1 : 0
    if (event.key === 'Escape') return setAt(null)
    if (!move) return
    event.preventDefault()
    setAt((now) => Math.max(0, Math.min(count - 1, (now ?? count - 1 - move) + move)))
  }
  return (
    <div className="sr-plot" ref={ref}>
      <svg width={width} height={height} role="img" aria-label={label} tabIndex={0} onPointerMove={pick} onPointerDown={pick} onPointerLeave={event => { if (event.pointerType !== 'touch') setAt(null) }} onKeyDown={step} onBlur={() => setAt(null)}>
        <g transform={`translate(${left},0)`}>{children(scale, Math.max(1, width - left))}</g>
        {at !== null && <line x1={left + scale(at)} x2={left + scale(at)} y1={0} y2={height} className="sr-cross" />}
      </svg>
      {at !== null && (
        <TooltipWithBounds key={at} left={left + scale(at)} top={0} unstyled applyPositionStyle className="sr-tip" role="status">
          {tip(at)}
        </TooltipWithBounds>
      )}
    </div>
  )
}
const compactQty = new Intl.NumberFormat('ko-KR', { notation: 'compact' })
const tickNumber = (value: number) => value.toLocaleString('ko-KR', { maximumFractionDigits: 2 })
const axisWidth = (ticks: number[]) => Math.max(22, ...ticks.map(t => tickNumber(t).length * 8 + 8))

function TickLabels({ ticks, y }: { ticks: number[]; y: (value: number) => number }) {
  return <g className="value-ticks" textAnchor="end">
    {ticks.map(t => <text key={t} x={-6} y={y(t)} dy="0.35em">{tickNumber(t)}</text>)}
  </g>
}

const Dates = ({ from, to, at, y }: { from: string; to: string; at: number; y: number }) => (
  <>
    <text x={0} y={y}>
      {from}
    </text>
    <text x={at} y={y} textAnchor="end">
      {to}
    </text>
  </>
)
const spread = (values: (number | null | undefined)[]): [number, number] => {
  const known = values.filter((v): v is number => v !== null && v !== undefined)
  const low = Math.min(...known)
  const high = Math.max(...known)
  // A price that never moved still needs a height to be drawn in.
  return low === high ? [low - 1, high + 1] : [low, high]
}
export function Key({ items }: { items: [string, string][] }) {
  return (
    <span className="sr-key">
      {items.map(([mark, name]) => (
        <span key={name}>
          <i className={'sr-mark-' + mark} aria-hidden="true" />
          {name}
        </span>
      ))}
    </span>
  )
}

export interface PricePoint {
  date: string
  close_krw: number
  volume: number
  ma20: number | null
}
export interface CloudPoint {
  date: string | null
  lead1_krw: number | null
  lead2_krw: number | null
}
// The close and its 20-day average over the cloud, which reaches 26 days past the last bar. The volume stands under them.
export function PriceChart({ name, price, cloud, summary, priceAxis = false }: { priceAxis?: boolean; name: string; price: PricePoint[]; cloud: CloudPoint[] | null; summary: string }) {
  const points = cloud ?? price.map((p) => ({ date: p.date, lead1_krw: null, lead2_krw: null }))
  const top = 128
  const floor = 166
  const y = scaleLinear<number>({ domain: spread([...price.flatMap((p) => [p.close_krw, p.ma20]), ...points.flatMap((p) => [p.lead1_krw, p.lead2_krw])]), range: [top, 6] })
  const ticks = y.ticks(3).filter(Number.isInteger)
  const most = Math.max(...price.map((p) => p.volume), 0)
  const spans = points.map((p, i) => ({ i, one: p.lead1_krw, two: p.lead2_krw })).filter((p): p is { i: number; one: number; two: number } => p.one !== null && p.two !== null)
  return (
    <Plot
      label={name + ' ' + summary}
      height={184}
      left={Math.max(axisWidth(ticks), (compactQty.format(most).length + 1) * 10 + 8)}
      count={points.length}
      tip={(i) => (
        <>
          <b>{price[i] ? day(price[i].date) : i - price.length + 1 + '거래일 뒤'}</b>
          {price[i] && <span>종가 {priced(price[i].close_krw)}</span>}
          {price[i]?.ma20 != null && <span>20일선 {priced(price[i].ma20!)}</span>}
          {points[i].lead1_krw !== null && points[i].lead2_krw !== null && <span>구름대 {priced(Math.min(points[i].lead1_krw!, points[i].lead2_krw!))}에서 {priced(Math.max(points[i].lead1_krw!, points[i].lead2_krw!))}</span>}
          {price[i] && <span>거래량 {price[i].volume.toLocaleString('ko-KR')}주</span>}
        </>
      )}
    >
      {(x, width) => {
        const now = x(price.length - 1)
        const thick = priceAxis ? Math.max(1, Math.min(16, now / points.length * 0.65)) : Math.max(1, width / points.length - 1.5)
        return (
          <>
            {ticks.map(tick => (
              <line key={tick} x1={0} x2={width} y1={y(tick)} y2={y(tick)} className="sr-axis" />
            ))}
            <TickLabels ticks={ticks} y={y} />
            {!!spans.length && (
              <>
                <Threshold id="sr-cloud" data={spans} x={(p) => x(p.i)} y0={(p) => y(p.one)} y1={(p) => y(p.two)} clipAboveTo={0} clipBelowTo={top} aboveAreaProps={{ className: 'sr-cloud-up' }} belowAreaProps={{ className: 'sr-cloud-down' }} />
                <LinePath data={spans} x={(p) => x(p.i)} y={(p) => y(p.one)} className="sr-lead1" />
                <LinePath data={spans} x={(p) => x(p.i)} y={(p) => y(p.two)} className="sr-lead2" />
              </>
            )}
            <LinePath data={price.map((p, i) => ({ i, v: p.ma20 })).filter((p): p is { i: number; v: number } => p.v !== null)} x={(p) => x(p.i)} y={(p) => y(p.v)} className="sr-average" />
            <LinePath data={price} x={(_, i) => x(i)} y={(p) => y(p.close_krw)} className="sr-line" />
            {points.length > price.length && <line x1={now} x2={now} y1={6} y2={top} className="sr-axis" />}
            <line x1={0} x2={width} y1={top + 2} y2={top + 2} className="sr-axis" />
            <text x={-6} y={floor - 20} textAnchor="end">{compactQty.format(most)}주</text>
            {price.map((p, i) => (
              <Bar key={p.date} x={Math.min(Math.max(x(i) - thick / 2, 0), width - thick)} width={thick} y={floor - (p.volume / (most || 1)) * 30} height={(p.volume / (most || 1)) * 30} className="sr-volume" />
            ))}
            <Dates from={day(price[0].date)} to={day(price.at(-1)!.date)} at={priceAxis ? now : Math.min(now + 24, width)} y={181} />
          </>
        )
      }}
    </Plot>
  )
}

export function RsiChart({ data, high, low, summary, showDates = false }: { data: { date: string; value: number | null }[]; high: number; low: number; summary: string; showDates?: boolean }) {
  const y = scaleLinear<number>({ domain: [0, 100], range: [64, 4] })
  const height = showDates ? 84 : 68
  return (
    <Plot
      label={summary}
      left={axisWidth([high, low])}
      height={height}
      count={data.length}
      tip={(i) => (
        <>
          <b>{day(data[i].date)}</b>
          <span>RSI {data[i].value === null ? '없음' : data[i].value!.toFixed(1)}</span>
        </>
      )}
    >
      {(x, width) => (
        <>
          <rect x={0} width={width} y={y(100)} height={y(high) - y(100)} className="sr-band-up" />
          <rect x={0} width={width} y={y(low)} height={y(0) - y(low)} className="sr-band-down" />
          <TickLabels ticks={[high, low]} y={y} />
          {[high, low].map((v) => (
            <line key={v} x1={0} x2={width} y1={y(v)} y2={y(v)} className="sr-axis" />
          ))}
          <LinePath data={data.map((p, i) => ({ i, v: p.value })).filter((p): p is { i: number; v: number } => p.v !== null)} x={(p) => x(p.i)} y={(p) => y(p.v)} className="sr-line" />
          {showDates && data.length > 1 && <Dates from={day(data[0].date)} to={day(data.at(-1)!.date)} at={width} y={81} />}
        </>
      )}
    </Plot>
  )
}

export function MacdChart({ data, summary, showDates = false }: { data: { date: string; macd: number | null; signal: number | null; hist: number | null }[]; summary: string; showDates?: boolean }) {
  const most = Math.max(...data.flatMap((p) => [p.macd, p.signal, p.hist]).map((v) => Math.abs(v ?? 0)), 1)
  const y = scaleLinear<number>({ domain: [-most, most], range: [80, 4] })
  const height = showDates ? 98 : 84
  const line = (pick: (p: (typeof data)[number]) => number | null) => data.map((p, i) => ({ i, v: pick(p) })).filter((p): p is { i: number; v: number } => p.v !== null)
  return (
    <Plot
      label={summary}
      left={axisWidth(y.ticks(3))}
      height={height}
      count={data.length}
      tip={(i) => (
        <>
          <b>{day(data[i].date)}</b>
          {data[i].macd !== null && <span>MACD {priced(data[i].macd!)}</span>}
          {data[i].signal !== null && <span>시그널 {priced(data[i].signal!)}</span>}
          {data[i].hist !== null && <span>차이 {priced(data[i].hist!)}</span>}
        </>
      )}
    >
      {(x, width) => {
        const thick = Math.max(1, width / data.length - 1.5)
        return (
          <>
            <TickLabels ticks={y.ticks(3)} y={y} />
            {data.map((p, i) => p.hist !== null && <Bar key={p.date} x={Math.min(Math.max(x(i) - thick / 2, 0), width - thick)} width={thick} y={Math.min(y(p.hist), y(0))} height={Math.max(1, Math.abs(y(p.hist) - y(0)))} className={p.hist >= 0 ? 'sr-hist-up' : 'sr-hist-down'} />)}
            <line x1={0} x2={width} y1={y(0)} y2={y(0)} className="sr-axis" />
            <LinePath data={line((p) => p.signal)} x={(p) => x(p.i)} y={(p) => y(p.v)} className="sr-average" />
            <LinePath data={line((p) => p.macd)} x={(p) => x(p.i)} y={(p) => y(p.v)} className="sr-line" />
            {showDates && data.length > 1 && <Dates from={day(data[0].date)} to={day(data.at(-1)!.date)} at={width} y={95} />}
          </>
        )
      }}
    </Plot>
  )
}

export function DayChart({ data, before, summary }: { data: { time: string; close_krw: number }[]; before: number; summary: string }) {
  const y = scaleLinear<number>({ domain: spread([...data.map((p) => p.close_krw), before]), range: [62, 6] })
  return (
    <Plot
      label={summary}
      left={axisWidth(y.ticks(3))}
      height={84}
      count={data.length}
      tip={(i) => (
        <>
          <b>{data[i].time}</b>
          <span>{priced(data[i].close_krw)}</span>
        </>
      )}
    >
      {(x, width) => (
        <>
          <TickLabels ticks={y.ticks(3).filter(Number.isInteger)} y={y} />
          <line x1={0} x2={width} y1={y(before)} y2={y(before)} className="sr-axis" />
          <LinePath data={data} x={(_, i) => x(i)} y={(p) => y(p.close_krw)} className="sr-line" />
          <Dates from={data[0].time} to={data.at(-1)!.time} at={width} y={81} />
        </>
      )}
    </Plot>
  )
}

const mkrw = (value: number) => (value > 0 ? '+' : value < 0 ? '−' : '') + Math.abs(value).toLocaleString('ko-KR') + '백만 원'

// Net buying day by day, one row for each of the two. The bars of a row are measured against its own largest day.
export function SupplyChart({ data, summary, showDates = false }: { data: { date: string; foreign_qty: number; institution_qty: number; foreign_mkrw?: number; institution_mkrw?: number }[]; summary: string; showDates?: boolean }) {
  const [ref, width] = useChartWidth()
  const [at, setAt] = useState<number | null>(null)
  const left = 61
  const height = showDates ? 142 : 104
  const maxBar = showDates ? 24 : 22
  const band = scaleBand<number>({ domain: data.map((_, i) => i), range: [left, width], padding: 0.2 })
  const rows = [
    ['외국인', (p: (typeof data)[number]) => p.foreign_qty, showDates ? 32 : 26],
    ['기관', (p: (typeof data)[number]) => p.institution_qty, showDates ? 96 : 78],
  ] as const
  const pick = (event: React.PointerEvent<SVGSVGElement>) => {
    const point = localPoint(event.currentTarget, event)
    if (point) setAt(Math.max(0, Math.min(data.length - 1, Math.floor((point.x - left) / band.step()))))
  }
  function step(event: KeyboardEvent) {
    const move = event.key === 'ArrowLeft' ? -1 : event.key === 'ArrowRight' ? 1 : 0
    if (event.key === 'Escape') return setAt(null)
    if (!move) return
    event.preventDefault()
    setAt((now) => Math.max(0, Math.min(data.length - 1, (now ?? data.length - 1 - move) + move)))
  }
  return (
    <div className="sr-plot" ref={ref}>
      <svg width={width} height={height} role="img" aria-label={summary} tabIndex={0} onPointerMove={pick} onPointerDown={pick} onPointerLeave={event => { if (event.pointerType !== 'touch') setAt(null) }} onKeyDown={step} onBlur={() => setAt(null)}>
        {rows.map(([name, value, zero]) => {
          const most = Math.max(...data.map((p) => Math.abs(value(p))), 0)
          return (
            <g key={name}>
              <line x1={left} x2={width} y1={zero} y2={zero} className="sr-axis" />
              <text x={left - 6} y={zero + 4} textAnchor="end" className="sr-mine">
                {name}
              </text>
              <text x={left - 6} y={zero - (showDates ? 16 : 14)} textAnchor="end">{compactQty.format(most)}</text>
              <text x={left - 6} y={zero + (showDates ? 22 : 20)} textAnchor="end">{most > 0 ? '−' + compactQty.format(most) : ''}</text>
              {data.map((p, i) => {
                const barH = Math.max(1, (Math.abs(value(p)) / (most || 1)) * maxBar)
                return <Bar key={p.date} x={band(i)} width={band.bandwidth()} y={value(p) > 0 ? zero - barH : zero} height={barH} rx={1.5} className={value(p) > 0 ? 'sr-up' : value(p) < 0 ? 'sr-down' : 'sr-volume'} />
              })}
            </g>
          )
        })}
        {showDates && data.length > 1 && (
          <g transform={`translate(${left},0)`}>
            <Dates from={day(data[0].date)} to={day(data.at(-1)!.date)} at={Math.max(1, width - left)} y={138} />
          </g>
        )}
        {at !== null && <line x1={band(at)! + band.bandwidth() / 2} x2={band(at)! + band.bandwidth() / 2} y1={0} y2={showDates ? 124 : height} className="sr-cross" />}
      </svg>
      {at !== null && (
        <TooltipWithBounds key={at} left={band(at)!} top={0} unstyled applyPositionStyle className="sr-tip" role="status">
          <b>{day(data[at].date)}</b>
          <span>외국인 {data[at].foreign_mkrw != null ? mkrw(data[at].foreign_mkrw!) + ' (' + qty(data[at].foreign_qty) + ')' : qty(data[at].foreign_qty)}</span>
          <span>기관 {data[at].institution_mkrw != null ? mkrw(data[at].institution_mkrw!) + ' (' + qty(data[at].institution_qty) + ')' : qty(data[at].institution_qty)}</span>
        </TooltipWithBounds>
      )}
    </div>
  )
}

export interface ReturnCompareRow {
  key: string
  label: string
  stock: number
  index?: number | null
  excess?: number | null
}

// Grouped horizontal diverging bar chart comparing this stock's period returns against the market index.
export function ReturnCompareChart({ rows, indexName }: { rows: ReturnCompareRow[]; indexName?: string }) {
  const [ref, width] = useChartWidth()
  const [at, setAt] = useState<number | null>(null)
  const hasIndex = Boolean(indexName && rows.some((r) => r.index != null))
  const rowHeight = hasIndex ? 38 : 28
  const height = rows.length * rowHeight + 4
  const names = 54
  const room = 58
  const all = rows.flatMap((r) => (r.index != null ? [r.stock, r.index] : [r.stock]))
  const rise = Math.max(...all, 0)
  const fall = Math.max(...all.map((v) => -v), 0)
  const x = scaleLinear<number>({
    domain: [-fall, rise || (fall ? 0 : 1)],
    range: [names + (fall ? room : 0), Math.max(names + (fall ? room : 0) + 20, width - (rise ? room : 0))],
  })
  const zero = x(0)
  function step(event: KeyboardEvent) {
    const move = event.key === 'ArrowUp' ? -1 : event.key === 'ArrowDown' ? 1 : 0
    if (event.key === 'Escape') return setAt(null)
    if (!move) return
    event.preventDefault()
    setAt((now) => Math.max(0, Math.min(rows.length - 1, (now ?? (move > 0 ? -1 : rows.length)) + move)))
  }
  const summary = rows
    .map((r) => r.label + ' 종목 ' + signedPct(r.stock) + (r.index != null && indexName ? ' ' + indexName + ' ' + signedPct(r.index) : ''))
    .join(', ')
  return (
    <div className="sr-plot" ref={ref}>
      <svg
        width={width}
        height={height}
        role="img"
        aria-label={'기간별 수익률 비교: ' + summary}
        tabIndex={0}
        onPointerLeave={(e) => { if (e.pointerType !== 'touch') setAt(null) }}
        onKeyDown={step}
        onBlur={() => setAt(null)}
      >
        <line x1={zero} x2={zero} y1={0} y2={height} className="sr-axis" />
        {rows.map((r, i) => {
          const y0 = i * rowHeight + 2
          const stockEnd = x(r.stock)
          const idxEnd = r.index != null ? x(r.index) : zero
          return (
            <g
              key={r.key}
              onPointerEnter={() => setAt(i)}
              onPointerDown={() => setAt(i)}
            >
              <rect y={y0} width={width} height={rowHeight - 2} rx={4} className={at === i ? 'sr-row-hover' : 'sr-row-hit'} />
              <text x={0} y={y0 + (hasIndex ? 22 : 18)} className="sr-mine">
                {r.label}
              </text>
              <Bar
                x={Math.min(zero, stockEnd)}
                width={Math.max(2, Math.abs(stockEnd - zero))}
                y={y0 + (hasIndex ? 6 : 7)}
                height={10}
                rx={3}
                className={hasIndex ? 'sr-own' : r.stock >= 0 ? 'sr-up' : 'sr-down'}
              />
              <text
                x={r.stock >= 0 ? stockEnd + 6 : stockEnd - 6}
                y={y0 + (hasIndex ? 15 : 16)}
                textAnchor={r.stock >= 0 ? 'start' : 'end'}
                className={r.stock > 0 ? 'sr-val-up' : r.stock < 0 ? 'sr-val-down' : undefined}
              >
                {signedPct(r.stock)}
              </text>
              {hasIndex && r.index != null && (
                <>
                  <Bar
                    x={Math.min(zero, idxEnd)}
                    width={Math.max(2, Math.abs(idxEnd - zero))}
                    y={y0 + 20}
                    height={8}
                    rx={3}
                    className="sr-benchmark"
                  />
                  <text
                    x={r.index >= 0 ? idxEnd + 6 : idxEnd - 6}
                    y={y0 + 28}
                    textAnchor={r.index >= 0 ? 'start' : 'end'}
                  >
                    {signedPct(r.index)}
                  </text>
                </>
              )}
            </g>
          )
        })}
      </svg>
      {at !== null && (
        <TooltipWithBounds key={at} left={zero} top={at * rowHeight} unstyled applyPositionStyle className="sr-tip" role="status">
          <b>{rows[at].label}</b>
          <span>종목 {signedPct(rows[at].stock)}</span>
          {indexName && rows[at].index != null && <span>{indexName} {signedPct(rows[at].index!)}</span>}
          {rows[at].excess != null && <span>시장 대비 {signedPct(rows[at].excess!, '%p')}</span>}
        </TooltipWithBounds>
      )}
    </div>
  )
}

// Returns as bars from a shared zero. With one row marked, that row is drawn in full and the others are faint.
export function ReturnBars({ rows, labelWidth = 84 }: { rows: { key: string; name: string; value: number; mine?: boolean }[]; labelWidth?: number }) {
  const [ref, width] = useChartWidth()
  const names = Math.min(labelWidth, Math.max(84, Math.floor(width * 0.3)))
  const maxChars = Math.max(7, Math.floor((names - 8) / 11))
  const room = 54
  const rise = Math.max(...rows.map((r) => r.value), 0)
  const fall = Math.max(...rows.map((r) => -r.value), 0)
  const x = scaleLinear<number>({ domain: [-fall, rise || (fall ? 0 : 1)], range: [names + (fall ? room : 0), width - (rise ? room : 0)] })
  const marked = rows.some((r) => r.mine)
  return (
    <div className="sr-plot" ref={ref}>
      <svg width={width} height={rows.length * 26 + 2} role="img" aria-label={rows.map((r) => r.name + ' ' + signedPct(r.value)).join(', ')}>
        <line x1={x(0)} x2={x(0)} y1={0} y2={rows.length * 26 + 2} className="sr-axis" />
        {rows.map((r, i) => (
          <g key={r.key} {...chartValue(r.name + ' 수익률 ' + signedPct(r.value))} className={marked && !r.mine ? 'sr-faint' : undefined}>
            <rect y={i * 26} width={width} height={26} fill="transparent" />
            <text x={0} y={i * 26 + 18} className={r.mine ? 'sr-mine' : undefined}>
              {r.name.length > maxChars ? r.name.slice(0, maxChars - 1) + '…' : r.name}
            </text>
            <Bar x={Math.min(x(0), x(r.value))} width={Math.max(1, Math.abs(x(r.value) - x(0)))} y={i * 26 + 8} height={12} rx={3} className={r.value >= 0 ? 'sr-up' : 'sr-down'} />
            <text x={r.value >= 0 ? x(r.value) + 6 : x(r.value) - 6} y={i * 26 + 18} textAnchor={r.value >= 0 ? 'start' : 'end'}>
              {signedPct(r.value)}
            </text>
          </g>
        ))}
      </svg>
    </div>
  )
}

const amount = (won: number) => (Math.abs(won) >= 1e12 ? (won / 1e12).toFixed(2) : Math.round(won / 1e8).toLocaleString('ko-KR'))
// Three years of sales and of operating profit. Each has its own scale and its own heading: one axis for both would hide the smaller.
export function FinanceChart({ years }: { years: { year: number; revenue_krw: number | null; operating_krw: number | null }[] }) {
  const [ref, width] = useChartWidth()
  const stacked = width < 460
  const panelWidth = stacked ? width : width / 2 - 8
  const parts = [
    ['매출', years.map((y) => y.revenue_krw)],
    ['영업이익', years.map((y) => y.operating_krw)],
  ] as const
  return (
    <div className="sr-plot" ref={ref}>
      <svg width={width} height={stacked ? 224 : 112} role="img" aria-label={parts.map(([name, values]) => name + ' ' + years.map((y, i) => y.year + '년 ' + (values[i] === null ? '없음' : amount(values[i]!) + (Math.abs(values[i]!) >= 1e12 ? '조 원' : '억 원'))).join(', ')).join('. ')}>
        {parts.map(([name, values], n) => {
          const known = values.filter((v): v is number => v !== null)
          if (!known.length) return null
          const unit = Math.max(...known.map(Math.abs)) >= 1e12 ? 1e12 : 1e8
          const y = scaleLinear<number>({ domain: [Math.min(0, ...known) / unit, Math.max(0, ...known) / unit], range: [80, 32] })
          const ticks = y.ticks(2)
          const axis = axisWidth(ticks)
          const band = scaleBand<number>({ domain: years.map(v => v.year), range: [axis, panelWidth], padding: 0.35 })
          return (
            <g key={name} transform={`translate(${stacked ? 0 : n * (panelWidth + 16)},${stacked ? n * 112 : 0})`}>
              <g transform={`translate(${axis},0)`}><TickLabels ticks={ticks} y={y} /></g>
              <text x={0} y={12}>
                {name} ({unit === 1e12 ? '조 원' : '억 원'})
              </text>
              {years.map((one, i) => {
                const value = values[i]
                const mid = band(one.year)! + band.bandwidth() / 2
                const thick = Math.min(band.bandwidth(), 24)
                return (
                  <g key={one.year} {...chartValue(one.year + '년 ' + name + ' ' + (value === null ? '없음' : priced(value)))}>
                    <rect x={mid - band.step() / 2} y={18} width={band.step()} height={94} fill="transparent" />
                    {value !== null && (
                      <>
                        <Bar x={mid - thick / 2} width={thick} y={Math.min(y(value / unit), y(0))} height={Math.max(1, Math.abs(y(value / unit) - y(0)))} rx={3} className={i === years.length - 1 ? 'sr-own' : 'sr-own-past'} />
                        <text x={mid} y={Math.min(y(value / unit), y(0)) - 5} textAnchor="middle">
                          {unit === 1e12 ? (value / 1e12).toFixed(2) : Math.round(value / 1e8).toLocaleString('ko-KR')}
                        </text>
                      </>
                    )}
                    <text x={mid} y={108} textAnchor="middle">
                      {one.year}
                    </text>
                  </g>
                )
              })}
            </g>
          )
        })}
      </svg>
    </div>
  )
}
