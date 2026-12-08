import { useState } from 'react'
import type { KeyboardEvent, PointerEvent, ReactNode } from 'react'
import { scaleBand, scaleLinear } from '@visx/scale'
import { AreaClosed, Bar, Circle, Line, LinePath } from '@visx/shape'
import { won } from '../orders'
import { useChartWidth } from './useChartWidth'

// Shared visx time-series and comparison charts for StockPilot reports.
// Value ticks sit on the left of each graph and dates or times sit along the bottom.

export const shortDate = (date: string) => Number(date.slice(5, 7)) + '/' + Number(date.slice(8, 10))
export const koreanDay = (date: string) => Number(date.slice(5, 7)) + '월 ' + Number(date.slice(8, 10)) + '일'
export const signedPct = (value: number, digits = 1, unit = '%') => (value > 0 ? '+' : value < 0 ? '−' : '') + Math.abs(value).toFixed(digits) + unit
const priced = (value: number) => won(Math.round(value))
const signedQty = (value: number) => (value > 0 ? '+' : value < 0 ? '−' : '') + Math.abs(value).toLocaleString('ko-KR') + '주'
const compactNum = new Intl.NumberFormat('ko-KR', { notation: 'compact' })

const tickText = (value: number, digits = 0) =>
  digits > 0 ? value.toLocaleString('ko-KR', { minimumFractionDigits: digits, maximumFractionDigits: digits }) : Math.round(value).toLocaleString('ko-KR')

const leftMargin = (labels: string[], min = 44) => Math.max(min, ...labels.map((s) => s.length * 8.2 + 12))

function spread(values: (number | null | undefined)[], padRatio = 0.08): [number, number] {
  const known = values.filter((v): v is number => v !== null && v !== undefined && Number.isFinite(v))
  if (!known.length) return [0, 1]
  const low = Math.min(...known)
  const high = Math.max(...known)
  if (low === high) return [low - 1, high + 1]
  const pad = (high - low) * padRatio
  return [low - pad, high + pad]
}

// Interactive visx plot container: exact pixel width via ResizeObserver, pointer/keyboard scrub, and bounded tooltip.
function PlotFrame({
  label,
  height,
  left,
  right = 12,
  count,
  tip,
  children,
}: {
  label: string
  height: number
  left: number
  right?: number
  count: number
  tip: (index: number) => ReactNode
  children: (x: (index: number) => number, plotWidth: number, active: number | null) => ReactNode
}) {
  const [ref, width] = useChartWidth()
  const [at, setAt] = useState<number | null>(null)
  const plotWidth = Math.max(1, width - left - right)
  const scale = scaleLinear<number>({ domain: [0, Math.max(count - 1, 1)], range: [0, plotWidth] })

  function pick(event: PointerEvent<SVGSVGElement>) {
    if (count < 1) return
    const rect = event.currentTarget.getBoundingClientRect()
    const px = event.clientX - rect.left - left
    setAt(Math.max(0, Math.min(count - 1, Math.round(scale.invert(px)))))
  }

  function step(event: KeyboardEvent<SVGSVGElement>) {
    if (count < 1) return
    const move = event.key === 'ArrowLeft' ? -1 : event.key === 'ArrowRight' ? 1 : 0
    if (event.key === 'Escape') return setAt(null)
    if (!move) return
    event.preventDefault()
    setAt((now) => Math.max(0, Math.min(count - 1, (now ?? count - 1 - move) + move)))
  }

  const activeX = at === null ? 0 : left + scale(at)
  return (
    <div className="vc-plot" ref={ref}>
      <svg
        className="vc-svg"
        width={width}
        height={height}
        role="img"
        aria-label={label}
        tabIndex={0}
        onPointerMove={pick}
        onPointerDown={pick}
        onPointerLeave={(e) => {
          if (e.pointerType === 'mouse') setAt(null)
        }}
        onBlur={() => setAt(null)}
        onKeyDown={step}
      >
        <g transform={`translate(${left},0)`}>{children(scale, plotWidth, at)}</g>
        {at !== null && <Line from={{ x: activeX, y: 8 }} to={{ x: activeX, y: height - 24 }} className="vc-cross" />}
      </svg>
      {at !== null && (
        <div className="vc-tip" role="status" style={activeX > width / 2 ? { right: Math.max(4, width - activeX + 10) } : { left: Math.max(4, activeX + 10) }}>
          {tip(at)}
        </div>
      )}
    </div>
  )
}

export function ChartKey({ items }: { items: [string, string][] }) {
  return (
    <span className="vc-key">
      {items.map(([mark, name]) => (
        <span key={name}>
          <i className={'vc-mark-' + mark} aria-hidden="true" />
          {name}
        </span>
      ))}
    </span>
  )
}

// 1. Portfolio: account vs KOSPI indexed line chart (visx).
export function PortfolioVersusChart({
  points,
  minePct,
  kospiPct,
}: {
  points: { label: string; mine: number; kospi: number | null }[]
  minePct: number
  kospiPct: number | null
}) {
  const hasMarket = points.some((p) => p.kospi !== null)
  const values = points.flatMap((p) => (p.kospi === null ? [p.mine] : [p.mine, p.kospi]))
  const [low, high] = spread([100, ...values], 0.12)
  const height = 212
  const top = 16
  const bottom = height - 28
  const y = scaleLinear<number>({ domain: [low, high], range: [bottom, top] })
  const ticks = y.ticks(4)
  const left = leftMargin(ticks.map((t) => tickText(t, 1)), 52)
  const aria = '내 자산 ' + minePct.toFixed(1) + '%' + (kospiPct === null ? '' : ', 코스피 ' + kospiPct.toFixed(1) + '%')

  return (
    <PlotFrame
      label={aria}
      height={height}
      left={left}
      count={points.length}
      tip={(i) => (
        <>
          <b>{points[i].label}</b>
          <span>내 계좌 {points[i].mine.toFixed(1)}</span>
          {points[i].kospi !== null && <span>코스피 {points[i].kospi!.toFixed(1)}</span>}
        </>
      )}
    >
      {(x, plotWidth, active) => (
        <>
          {ticks.map((t) => (
            <g key={t}>
              <Line from={{ x: 0, y: y(t) }} to={{ x: plotWidth, y: y(t) }} className={Math.abs(t - 100) < 0.01 ? 'vc-axis' : 'vc-grid'} />
              <text x={-8} y={y(t)} dy="0.35em" textAnchor="end" className="vc-tick">
                {tickText(t, 1)}
              </text>
            </g>
          ))}
          {!ticks.some((t) => Math.abs(t - 100) < 0.01) && <Line from={{ x: 0, y: y(100) }} to={{ x: plotWidth, y: y(100) }} className="vc-axis" />}
          {hasMarket && <LinePath data={points} defined={(p) => p.kospi !== null} x={(_, i) => x(i)} y={(p) => y(p.kospi!)} className="vc-line-muted" />}
          <LinePath data={points} x={(_, i) => x(i)} y={(p) => y(p.mine)} className="vc-line-primary" />
          <Circle cx={x(points.length - 1)} cy={y(points[points.length - 1].mine)} r={4} className="vc-dot-primary" />
          {active !== null && <Circle cx={x(active)} cy={y(points[active].mine)} r={4.5} className="vc-dot-primary" />}
          <text x={0} y={height - 6} className="vc-tick">
            {points[0].label}
          </text>
          <text x={plotWidth} y={height - 6} textAnchor="end" className="vc-tick">
            {points[points.length - 1].label}
          </text>
        </>
      )}
    </PlotFrame>
  )
}

// 2. Portfolio: equity curve and drawdown from peak (visx).
export function PortfolioDrawdownChart({
  days,
}: {
  days: { date: string; equity_krw: number; drawdown_pct: number | null }[]
}) {
  const height = 240
  const eqTop = 14
  const eqBottom = 128
  const ddZero = 148
  const ddBottom = 204
  const [low, high] = spread(days.map((d) => d.equity_krw), 0.1)
  const y = scaleLinear<number>({ domain: [low, high], range: [eqBottom, eqTop] })
  const ticks = y.ticks(3)
  const deepest = Math.min(...days.map((d) => d.drawdown_pct ?? 0), -0.01)
  const ddScale = scaleLinear<number>({ domain: [deepest, 0], range: [ddBottom, ddZero] })
  const fmtMan = (v: number) => (Math.abs(v) >= 1e8 ? (v / 1e8).toFixed(1) + '억' : Math.round(v / 1e4).toLocaleString('ko-KR') + '만')
  const ddLabel = '−' + Math.abs(deepest).toFixed(1) + '%'
  const left = leftMargin([...ticks.map(fmtMan), ddLabel, '0%'], 60)
  const worst = days.reduce((a, d) => ((d.drawdown_pct ?? 0) < (a.drawdown_pct ?? 0) ? d : a), days[0])
  const worstIndex = days.indexOf(worst)
  const aria = '평가자산 ' + days.length + '일, 고점 대비 가장 깊은 하락 ' + Math.abs(deepest).toFixed(1) + '% (' + shortDate(worst.date) + ')'

  return (
    <PlotFrame
      label={aria}
      height={height}
      left={left}
      count={days.length}
      tip={(i) => (
        <>
          <b>{koreanDay(days[i].date)}</b>
          <span>평가자산 {priced(days[i].equity_krw)}</span>
          <span>고점 대비 {(days[i].drawdown_pct ?? 0).toFixed(1)}%</span>
        </>
      )}
    >
      {(x, plotWidth, active) => {
        const bw = Math.max(2.5, Math.min(10, plotWidth / Math.max(days.length, 1) - 2))
        return (
          <>
            {ticks.map((t) => (
              <g key={t}>
                <Line from={{ x: 0, y: y(t) }} to={{ x: plotWidth, y: y(t) }} className="vc-grid" />
                <text x={-8} y={y(t)} dy="0.35em" textAnchor="end" className="vc-tick">
                  {fmtMan(t)}
                </text>
              </g>
            ))}
            <AreaClosed data={days} x={(_, i) => x(i)} y={(d) => y(d.equity_krw)} yScale={y} className="vc-area-primary" />
            <LinePath data={days} x={(_, i) => x(i)} y={(d) => y(d.equity_krw)} className="vc-line-primary" />
            {active !== null && <Circle cx={x(active)} cy={y(days[active].equity_krw)} r={4.5} className="vc-dot-primary" />}
            <Line from={{ x: 0, y: ddZero }} to={{ x: plotWidth, y: ddZero }} className="vc-axis" />
            <text x={-8} y={ddZero} dy="0.35em" textAnchor="end" className="vc-tick">
              0%
            </text>
            <text x={-8} y={ddBottom} dy="0.35em" textAnchor="end" className="vc-tick">
              {ddLabel}
            </text>
            {days.map((d, i) => {
              const dd = d.drawdown_pct ?? 0
              const h = Math.max(dd < 0 ? 2 : 0, ddScale(dd) - ddZero)
              return h > 0 ? (
                <Bar
                  key={d.date}
                  x={Math.min(Math.max(x(i) - bw / 2, 0), plotWidth - bw)}
                  width={bw}
                  y={ddZero}
                  height={h}
                  rx={1.5}
                  className={i === worstIndex ? 'vc-bar-down' : 'vc-bar-down vc-past'}
                />
              ) : null
            })}
            <text x={0} y={height - 6} className="vc-tick">
              {shortDate(days[0].date)}
            </text>
            <text x={plotWidth / 2} y={height - 6} textAnchor="middle" className="vc-tick-strong">
              최대 낙폭 {ddLabel} ({shortDate(worst.date)})
            </text>
            <text x={plotWidth} y={height - 6} textAnchor="end" className="vc-tick">
              {shortDate(days[days.length - 1].date)}
            </text>
          </>
        )
      }}
    </PlotFrame>
  )
}

// 3. Portfolio: daily loss limit usage bars (visx).
export function PortfolioLimitChart({
  days,
  thresholdPct,
}: {
  days: { date: string; loss_krw?: number; used_pct: number | null }[]
  thresholdPct: number
}) {
  const [ref, width] = useChartWidth()
  const [at, setAt] = useState<number | null>(null)
  const height = 200
  const top = 16
  const bottom = height - 28
  const peak = Math.max(...days.map((d) => d.used_pct ?? 0), 0)
  const ceiling = Math.max(thresholdPct * 1.15, peak, 100)
  const y = scaleLinear<number>({ domain: [0, ceiling], range: [bottom, top] })
  const ticks = [0, thresholdPct, 100].filter((v, i, a) => a.indexOf(v) === i && v <= ceiling)
  const left = leftMargin(ticks.map((t) => t + '%'), 48)
  const plotWidth = Math.max(1, width - left - 10)
  const band = scaleBand<number>({ domain: days.map((_, i) => i), range: [0, plotWidth], padding: 0.28 })
  const aria = '최근 ' + days.length + '거래일 가운데 한도에 가장 가까웠던 날 ' + peak.toFixed(1) + '%'

  const pick = (event: PointerEvent<SVGSVGElement>) => {
    const px = event.clientX - event.currentTarget.getBoundingClientRect().left - left
    setAt(Math.max(0, Math.min(days.length - 1, Math.floor(px / Math.max(band.step(), 1)))))
  }
  const activeX = at === null ? 0 : left + (band(at) ?? 0) + band.bandwidth() / 2

  return (
    <div className="vc-plot" ref={ref}>
      <svg
        className="vc-svg"
        width={width}
        height={height}
        role="img"
        aria-label={aria}
        tabIndex={0}
        onPointerMove={pick}
        onPointerDown={pick}
        onPointerLeave={(e) => {
          if (e.pointerType === 'mouse') setAt(null)
        }}
        onBlur={() => setAt(null)}
      >
        <g transform={`translate(${left},0)`}>
          {ticks.map((t) => (
            <g key={t}>
              <Line from={{ x: 0, y: y(t) }} to={{ x: plotWidth, y: y(t) }} className={t === 100 ? 'vc-goal-line' : 'vc-grid'} />
              <text x={-8} y={y(t)} dy="0.35em" textAnchor="end" className="vc-tick">
                {t}%
              </text>
            </g>
          ))}
          {days.map((d, i) => {
            const used = d.used_pct ?? 0
            const h = Math.max(2, bottom - y(used))
            return <Bar key={d.date} x={band(i) ?? 0} width={band.bandwidth()} y={bottom - h} height={h} rx={2} className={used >= thresholdPct ? 'vc-bar-up' : used === peak && peak > 0 ? 'vc-bar-strong' : 'vc-bar-neutral'} />
          })}
          <text x={0} y={height - 6} className="vc-tick">
            {shortDate(days[0].date)}
          </text>
          <text x={plotWidth} y={height - 6} textAnchor="end" className="vc-tick">
            {shortDate(days[days.length - 1].date)}
          </text>
        </g>
        {at !== null && <Line from={{ x: activeX, y: top }} to={{ x: activeX, y: bottom }} className="vc-cross" />}
      </svg>
      {at !== null && (
        <div className="vc-tip" role="status" style={activeX > width / 2 ? { right: Math.max(4, width - activeX + 10) } : { left: Math.max(4, activeX + 10) }}>
          <b>{koreanDay(days[at].date)}</b>
          <span>한도 사용 {(days[at].used_pct ?? 0).toFixed(1)}%</span>
          {days[at].loss_krw != null && <span>손실 {priced(days[at].loss_krw!)}</span>}
        </div>
      )}
    </div>
  )
}

// 4. Weekly report: recent 8 weeks bar chart with left ticks & goal line (visx).
export function WeeklyTrendChart({
  rows,
  goal,
}: {
  rows: { start: string; label: string; return_pct: number | null }[]
  goal: number | null
}) {
  const [ref, width] = useChartWidth()
  const [at, setAt] = useState<number | null>(null)
  const height = 196
  const top = 20
  const bottom = height - 28
  const values = rows.flatMap((r) => (r.return_pct === null ? [] : [r.return_pct]))
  const maxPos = Math.max(goal ?? 0, ...values, 1) * 1.2
  const maxNeg = Math.max(...values.map((v) => -v), 0) * 1.25
  const y = scaleLinear<number>({ domain: [-Math.max(maxNeg, maxPos * 0.25), maxPos], range: [bottom, top] })
  const goalLabel = goal === null ? '' : '목표 ' + goal + '%'
  const rawTicks = y.ticks(4).filter((t) => Math.abs(t) > 0.01 && (goal === null || Math.abs(y(t) - y(goal)) >= 16))
  const left = leftMargin(['0%', goalLabel, ...rawTicks.map((t) => t + '%')], 54)
  const plotWidth = Math.max(1, width - left - 10)
  const band = scaleBand<number>({ domain: rows.map((_, i) => i), range: [0, plotWidth], padding: 0.28 })
  const zeroY = y(0)

  const pick = (event: PointerEvent<SVGSVGElement>) => {
    const px = event.clientX - event.currentTarget.getBoundingClientRect().left - left
    setAt(Math.max(0, Math.min(rows.length - 1, Math.floor(px / Math.max(band.step(), 1)))))
  }
  const activeX = at === null ? 0 : left + (band(at) ?? 0) + band.bandwidth() / 2
  const tight = plotWidth < 320

  return (
    <div className="vc-plot" ref={ref}>
      <svg
        className="vc-svg"
        width={width}
        height={height}
        role="img"
        aria-label={'최근 ' + rows.length + '주의 주간 수익률'}
        tabIndex={0}
        onPointerMove={pick}
        onPointerDown={pick}
        onPointerLeave={(e) => {
          if (e.pointerType === 'mouse') setAt(null)
        }}
        onBlur={() => setAt(null)}
      >
        <g transform={`translate(${left},0)`}>
          {rawTicks.map((t) => (
            <g key={t}>
              <Line from={{ x: 0, y: y(t) }} to={{ x: plotWidth, y: y(t) }} className="vc-grid" />
              <text x={-8} y={y(t)} dy="0.35em" textAnchor="end" className="vc-tick">
                {t}%
              </text>
            </g>
          ))}
          <Line from={{ x: 0, y: zeroY }} to={{ x: plotWidth, y: zeroY }} className="vc-axis" />
          <text x={-8} y={zeroY} dy="0.35em" textAnchor="end" className="vc-tick">
            0%
          </text>
          {goal !== null && (
            <g>
              <Line from={{ x: 0, y: y(goal) }} to={{ x: plotWidth, y: y(goal) }} className="vc-goal-line" />
              <text x={-8} y={y(goal)} dy="0.35em" textAnchor="end" className="vc-tick-strong">
                {goalLabel}
              </text>
            </g>
          )}
          {rows.map((r, i) => {
            const v = r.return_pct
            const last = i === rows.length - 1
            const bx = band(i) ?? 0
            const bw = band.bandwidth()
            const mid = bx + bw / 2
            const showDate = !tight || last || (i < rows.length - 2 && i % 2 === 0)
            return (
              <g key={r.start}>
                {v !== null && (
                  <Bar
                    x={bx}
                    width={bw}
                    y={Math.min(y(v), zeroY)}
                    height={Math.max(2, Math.abs(y(v) - zeroY))}
                    rx={3}
                    className={(v >= 0 ? 'vc-bar-up' : 'vc-bar-down') + (last ? '' : ' vc-past')}
                  />
                )}
                {showDate && (
                  <text x={last ? plotWidth : mid} y={height - 6} textAnchor={last ? 'end' : 'middle'} className={last ? 'vc-tick-strong' : 'vc-tick'}>
                    {last ? '이번 주' : v === null ? '없음' : shortDate(r.start)}
                  </text>
                )}
              </g>
            )
          })}
        </g>
        {at !== null && <Line from={{ x: activeX, y: top }} to={{ x: activeX, y: bottom }} className="vc-cross" />}
      </svg>
      {at !== null && (
        <div className="vc-tip" role="status" style={activeX > width / 2 ? { right: Math.max(4, width - activeX + 10) } : { left: Math.max(4, activeX + 10) }}>
          <b>{rows[at].label}</b>
          <span>{rows[at].return_pct === null ? '기록 없음' : signedPct(rows[at].return_pct!, 2)}</span>
        </div>
      )}
    </div>
  )
}

// 5. Sparkline for macro tiles (visx LinePath, no ticks per UI guide).
export function MiniSpark({ values, up }: { values: number[]; up: boolean }) {
  if (values.length < 2) return <svg className="wr-spark" viewBox="0 0 80 18" aria-hidden="true" />
  const x = scaleLinear<number>({ domain: [0, values.length - 1], range: [1, 79] })
  const [low, high] = spread(values, 0.1)
  const y = scaleLinear<number>({ domain: [low, high], range: [16, 2] })
  return (
    <svg className="wr-spark" viewBox="0 0 80 18" preserveAspectRatio="none" aria-hidden="true">
      <LinePath data={values} x={(_, i) => x(i)} y={(v) => y(v)} className={up ? 'wr-upline' : 'wr-downline'} />
    </svg>
  )
}

export interface StockPricePoint {
  date: string
  close_krw: number
  volume: number
  ma20: number | null
  ma60?: number | null
}
export interface CloudPoint {
  date: string | null
  lead1_krw: number | null
  lead2_krw: number | null
}

// 6. Stock report hero chart: 60d close + MA20 + MA60 or Ichimoku cloud + volume bars (visx).
export function StockPriceChart({
  name,
  price,
  cloud,
  summary,
}: {
  name: string
  price: StockPricePoint[]
  cloud?: CloudPoint[] | null
  summary: string
}) {
  const points = cloud && cloud.length > price.length ? cloud : price.map((p) => ({ date: p.date, lead1_krw: null, lead2_krw: null }))
  const priceTop = 14
  const priceBottom = 172
  const volTop = 186
  const volBottom = 226
  const height = 252
  const [low, high] = spread(
    [...price.flatMap((p) => [p.close_krw, p.ma20, p.ma60]), ...points.flatMap((p) => [p.lead1_krw, p.lead2_krw])],
    0.08,
  )
  const y = scaleLinear<number>({ domain: [low, high], range: [priceBottom, priceTop] })
  const ticks = y.ticks(4).filter(Number.isInteger)
  const maxVol = Math.max(...price.map((p) => p.volume), 1)
  const volLabel = compactNum.format(maxVol) + '주'
  const left = leftMargin([...ticks.map((t) => tickText(t)), volLabel], 66)
  const cloudSpans = points
    .map((p, i) => ({ i, one: p.lead1_krw, two: p.lead2_krw }))
    .filter((p): p is { i: number; one: number; two: number } => p.one !== null && p.two !== null)
  const hasMa60 = !cloudSpans.length && price.some((p) => p.ma60 != null)

  // Split cloud into contiguous up/down polygons so we stay on installed @visx packages without extra dependencies.
  function cloudPolygons(x: (i: number) => number) {
    if (cloudSpans.length < 2) return null
    const segs: { up: boolean; pts: typeof cloudSpans }[] = []
    for (const pt of cloudSpans) {
      const up = pt.one >= pt.two
      const prev = segs[segs.length - 1]
      if (!prev || prev.up !== up) {
        segs.push({ up, pts: prev ? [prev.pts[prev.pts.length - 1], pt] : [pt] })
      } else {
        prev.pts.push(pt)
      }
    }
    return segs.map((seg, idx) => {
      const upper = seg.pts.map((p) => `${x(p.i).toFixed(1)},${y(p.one).toFixed(1)}`).join(' ')
      const lower = [...seg.pts]
        .reverse()
        .map((p) => `${x(p.i).toFixed(1)},${y(p.two).toFixed(1)}`)
        .join(' ')
      return <polygon key={idx} points={upper + ' ' + lower} className={seg.up ? 'vc-cloud-up' : 'vc-cloud-down'} />
    })
  }

  return (
    <PlotFrame
      label={name + ' ' + summary}
      height={height}
      left={left}
      count={points.length}
      tip={(i) => (
        <>
          <b>{price[i] ? koreanDay(price[i].date) : i - price.length + 1 + '거래일 뒤'}</b>
          {price[i] && <span>종가 {priced(price[i].close_krw)}</span>}
          {price[i]?.ma20 != null && <span>20일선 {priced(price[i].ma20!)}</span>}
          {hasMa60 && price[i]?.ma60 != null && <span>60일선 {priced(price[i].ma60!)}</span>}
          {points[i].lead1_krw !== null && points[i].lead2_krw !== null && (
            <span>
              구름대 {priced(Math.min(points[i].lead1_krw!, points[i].lead2_krw!))} ~ {priced(Math.max(points[i].lead1_krw!, points[i].lead2_krw!))}
            </span>
          )}
          {price[i] && <span>거래량 {price[i].volume.toLocaleString('ko-KR')}주</span>}
        </>
      )}
    >
      {(x, plotWidth, active) => {
        const nowX = x(price.length - 1)
        const thick = Math.max(2, Math.min(12, plotWidth / Math.max(points.length, 1) - 1.5))
        return (
          <>
            {ticks.map((t) => (
              <g key={t}>
                <Line from={{ x: 0, y: y(t) }} to={{ x: plotWidth, y: y(t) }} className="vc-grid" />
                <text x={-8} y={y(t)} dy="0.35em" textAnchor="end" className="vc-tick">
                  {tickText(t)}
                </text>
              </g>
            ))}
            {!!cloudSpans.length && (
              <>
                {cloudPolygons(x)}
                <LinePath data={cloudSpans} x={(p) => x(p.i)} y={(p) => y(p.one)} className="vc-lead1" />
                <LinePath data={cloudSpans} x={(p) => x(p.i)} y={(p) => y(p.two)} className="vc-lead2" />
              </>
            )}
            {hasMa60 && (
              <LinePath
                data={price.map((p, i) => ({ i, v: p.ma60 })).filter((p): p is { i: number; v: number } => p.v != null)}
                x={(p) => x(p.i)}
                y={(p) => y(p.v)}
                className="vc-line-ma60"
              />
            )}
            <LinePath
              data={price.map((p, i) => ({ i, v: p.ma20 })).filter((p): p is { i: number; v: number } => p.v != null)}
              x={(p) => x(p.i)}
              y={(p) => y(p.v)}
              className="vc-line-muted"
            />
            <LinePath data={price} x={(_, i) => x(i)} y={(p) => y(p.close_krw)} className="vc-line-stock" />
            {points.length > price.length && <Line from={{ x: nowX, y: priceTop }} to={{ x: nowX, y: priceBottom }} className="vc-axis" />}
            {active !== null && price[active] && <Circle cx={x(active)} cy={y(price[active].close_krw)} r={4} className="vc-dot-stock" />}
            <Line from={{ x: 0, y: volTop - 4 }} to={{ x: plotWidth, y: volTop - 4 }} className="vc-axis" />
            <text x={-8} y={volTop + 10} textAnchor="end" className="vc-tick">
              {volLabel}
            </text>
            {price.map((p, i) => {
              const vh = Math.max(1, (p.volume / maxVol) * (volBottom - volTop))
              return <Bar key={p.date} x={Math.min(Math.max(x(i) - thick / 2, 0), plotWidth - thick)} width={thick} y={volBottom - vh} height={vh} className="vc-volume" />
            })}
            <text x={0} y={height - 6} className="vc-tick">
              {shortDate(price[0].date)}
            </text>
            <text x={Math.min(nowX + 12, plotWidth)} y={height - 6} textAnchor="end" className="vc-tick">
              {shortDate(price[price.length - 1].date)}
            </text>
          </>
        )
      }}
    </PlotFrame>
  )
}

// 7. Stock vs KOSPI relative 60d chart (indexed at 100, visx).
export function StockRelativeChart({
  stockName,
  indexName,
  series,
}: {
  stockName: string
  indexName: string
  series: { date: string; stock: number; index: number }[]
}) {
  const height = 192
  const top = 16
  const bottom = height - 28
  const [low, high] = spread([100, ...series.flatMap((p) => [p.stock, p.index])], 0.12)
  const y = scaleLinear<number>({ domain: [low, high], range: [bottom, top] })
  const ticks = y.ticks(4)
  const left = leftMargin(ticks.map((t) => tickText(t, 0)), 48)
  const last = series[series.length - 1]
  const aria = stockName + ' ' + last.stock.toFixed(1) + ', ' + indexName + ' ' + last.index.toFixed(1) + ' (시작 100 기준)'

  return (
    <PlotFrame
      label={aria}
      height={height}
      left={left}
      count={series.length}
      tip={(i) => (
        <>
          <b>{koreanDay(series[i].date)}</b>
          <span>
            {stockName} {series[i].stock.toFixed(1)}
          </span>
          <span>
            {indexName} {series[i].index.toFixed(1)}
          </span>
        </>
      )}
    >
      {(x, plotWidth, active) => (
        <>
          {ticks.map((t) => (
            <g key={t}>
              <Line from={{ x: 0, y: y(t) }} to={{ x: plotWidth, y: y(t) }} className={Math.abs(t - 100) < 0.01 ? 'vc-axis' : 'vc-grid'} />
              <text x={-8} y={y(t)} dy="0.35em" textAnchor="end" className="vc-tick">
                {tickText(t, 0)}
              </text>
            </g>
          ))}
          <LinePath data={series} x={(_, i) => x(i)} y={(p) => y(p.index)} className="vc-line-muted" />
          <LinePath data={series} x={(_, i) => x(i)} y={(p) => y(p.stock)} className="vc-line-stock" />
          {active !== null && <Circle cx={x(active)} cy={y(series[active].stock)} r={4} className="vc-dot-stock" />}
          <text x={0} y={height - 6} className="vc-tick">
            {shortDate(series[0].date)}
          </text>
          <text x={plotWidth} y={height - 6} textAnchor="end" className="vc-tick">
            {shortDate(last.date)}
          </text>
        </>
      )}
    </PlotFrame>
  )
}

// 8. RSI 14d chart (visx).
export function StockRsiChart({
  data,
  high,
  low,
  summary,
}: {
  data: { date: string; value: number | null }[]
  high: number
  low: number
  summary: string
}) {
  const height = 160
  const top = 12
  const bottom = height - 26
  const y = scaleLinear<number>({ domain: [0, 100], range: [bottom, top] })
  const left = leftMargin(['100', String(high), String(low)], 42)
  return (
    <PlotFrame
      label={summary}
      height={height}
      left={left}
      count={data.length}
      tip={(i) => (
        <>
          <b>{koreanDay(data[i].date)}</b>
          <span>RSI {data[i].value === null ? '없음' : data[i].value!.toFixed(1)}</span>
        </>
      )}
    >
      {(x, plotWidth) => (
        <>
          <rect x={0} width={plotWidth} y={y(100)} height={y(high) - y(100)} className="vc-band-up" />
          <rect x={0} width={plotWidth} y={y(low)} height={y(0) - y(low)} className="vc-band-down" />
          {[high, 50, low].map((v) => (
            <g key={v}>
              <Line from={{ x: 0, y: y(v) }} to={{ x: plotWidth, y: y(v) }} className={v === 50 ? 'vc-grid' : 'vc-axis'} />
              <text x={-8} y={y(v)} dy="0.35em" textAnchor="end" className="vc-tick">
                {v}
              </text>
            </g>
          ))}
          <LinePath
            data={data.map((p, i) => ({ i, v: p.value })).filter((p): p is { i: number; v: number } => p.v !== null)}
            x={(p) => x(p.i)}
            y={(p) => y(p.v)}
            className="vc-line-stock"
          />
          <text x={0} y={height - 6} className="vc-tick">
            {shortDate(data[0].date)}
          </text>
          <text x={plotWidth} y={height - 6} textAnchor="end" className="vc-tick">
            {shortDate(data[data.length - 1].date)}
          </text>
        </>
      )}
    </PlotFrame>
  )
}

// 9. MACD 12, 26, 9 chart (visx).
export function StockMacdChart({
  data,
  summary,
}: {
  data: { date: string; macd: number | null; signal: number | null; hist: number | null }[]
  summary: string
}) {
  const height = 160
  const top = 12
  const bottom = height - 26
  const most = Math.max(...data.flatMap((p) => [p.macd, p.signal, p.hist]).map((v) => Math.abs(v ?? 0)), 1)
  const y = scaleLinear<number>({ domain: [-most, most], range: [bottom, top] })
  const ticks = y.ticks(3)
  const left = leftMargin(ticks.map((t) => tickText(t)), 54)
  const line = (pick: (p: (typeof data)[number]) => number | null) =>
    data.map((p, i) => ({ i, v: pick(p) })).filter((p): p is { i: number; v: number } => p.v !== null)
  return (
    <PlotFrame
      label={summary}
      height={height}
      left={left}
      count={data.length}
      tip={(i) => (
        <>
          <b>{koreanDay(data[i].date)}</b>
          {data[i].macd !== null && <span>MACD {priced(data[i].macd!)}</span>}
          {data[i].signal !== null && <span>시그널 {priced(data[i].signal!)}</span>}
          {data[i].hist !== null && <span>차이 {priced(data[i].hist!)}</span>}
        </>
      )}
    >
      {(x, plotWidth) => {
        const thick = Math.max(1.5, Math.min(8, plotWidth / Math.max(data.length, 1) - 1.5))
        return (
          <>
            {ticks.map((t) => (
              <g key={t}>
                <Line from={{ x: 0, y: y(t) }} to={{ x: plotWidth, y: y(t) }} className={t === 0 ? 'vc-axis' : 'vc-grid'} />
                <text x={-8} y={y(t)} dy="0.35em" textAnchor="end" className="vc-tick">
                  {tickText(t)}
                </text>
              </g>
            ))}
            {data.map(
              (p, i) =>
                p.hist !== null && (
                  <Bar
                    key={p.date}
                    x={Math.min(Math.max(x(i) - thick / 2, 0), plotWidth - thick)}
                    width={thick}
                    y={Math.min(y(p.hist), y(0))}
                    height={Math.max(1, Math.abs(y(p.hist) - y(0)))}
                    className={p.hist >= 0 ? 'vc-hist-up' : 'vc-hist-down'}
                  />
                ),
            )}
            <LinePath data={line((p) => p.signal)} x={(p) => x(p.i)} y={(p) => y(p.v)} className="vc-line-muted" />
            <LinePath data={line((p) => p.macd)} x={(p) => x(p.i)} y={(p) => y(p.v)} className="vc-line-stock" />
            <text x={0} y={height - 6} className="vc-tick">
              {shortDate(data[0].date)}
            </text>
            <text x={plotWidth} y={height - 6} textAnchor="end" className="vc-tick">
              {shortDate(data[data.length - 1].date)}
            </text>
          </>
        )
      }}
    </PlotFrame>
  )
}

// 10. Intraday minute bar chart (visx).
export function StockDayChart({
  data,
  before,
  summary,
}: {
  data: { time: string; close_krw: number }[]
  before: number
  summary: string
}) {
  const height = 160
  const top = 14
  const bottom = height - 26
  const [low, high] = spread([...data.map((p) => p.close_krw), before], 0.1)
  const y = scaleLinear<number>({ domain: [low, high], range: [bottom, top] })
  const ticks = y.ticks(3).filter(Number.isInteger)
  const left = leftMargin(ticks.map((t) => tickText(t)), 64)
  return (
    <PlotFrame
      label={summary}
      height={height}
      left={left}
      count={data.length}
      tip={(i) => (
        <>
          <b>{data[i].time}</b>
          <span>{priced(data[i].close_krw)}</span>
        </>
      )}
    >
      {(x, plotWidth) => (
        <>
          {ticks.map((t) => (
            <g key={t}>
              <Line from={{ x: 0, y: y(t) }} to={{ x: plotWidth, y: y(t) }} className="vc-grid" />
              <text x={-8} y={y(t)} dy="0.35em" textAnchor="end" className="vc-tick">
                {tickText(t)}
              </text>
            </g>
          ))}
          <Line from={{ x: 0, y: y(before) }} to={{ x: plotWidth, y: y(before) }} className="vc-goal-line" />
          <LinePath data={data} x={(_, i) => x(i)} y={(p) => y(p.close_krw)} className="vc-line-stock" />
          <text x={0} y={height - 6} className="vc-tick">
            {data[0].time}
          </text>
          <text x={plotWidth} y={height - 6} textAnchor="end" className="vc-tick">
            {data[data.length - 1].time}
          </text>
        </>
      )}
    </PlotFrame>
  )
}

// 10b. The day of the stock beside its market's ETF and the median of its theme, each as the change from its own close before.
export function StockDayCompareChart({
  stockName,
  marketName,
  hasTheme,
  series,
  prices,
  summary,
}: {
  stockName: string
  marketName: string | null
  hasTheme: boolean
  series: { time: string; stock: number; market: number | null; theme: number | null }[]
  prices: number[]
  summary: string
}) {
  const height = 176
  const top = 14
  const bottom = height - 26
  const [low, high] = spread([0, ...series.flatMap((p) => [p.stock, p.market, p.theme])], 0.12)
  const y = scaleLinear<number>({ domain: [low, high], range: [bottom, top] })
  const ticks = y.ticks(4)
  const left = leftMargin(ticks.map((t) => signedPct(t, 0)), 48)
  const lineOf = (key: 'market' | 'theme') => series.map((p, i) => ({ i, v: p[key] })).filter((p): p is { i: number; v: number } => p.v !== null)
  return (
    <PlotFrame
      label={summary}
      height={height}
      left={left}
      count={series.length}
      tip={(i) => (
        <>
          <b>{series[i].time}</b>
          <span>
            {stockName} {signedPct(series[i].stock, 2)}
            {prices[i] !== undefined ? ' (' + priced(prices[i]) + ')' : ''}
          </span>
          {marketName && series[i].market !== null && (
            <span>
              {marketName} {signedPct(series[i].market!, 2)}
            </span>
          )}
          {hasTheme && series[i].theme !== null && <span>테마 중간값 {signedPct(series[i].theme!, 2)}</span>}
        </>
      )}
    >
      {(x, plotWidth, active) => (
        <>
          {ticks.map((t) => (
            <g key={t}>
              <Line from={{ x: 0, y: y(t) }} to={{ x: plotWidth, y: y(t) }} className={t === 0 ? 'vc-axis' : 'vc-grid'} />
              <text x={-8} y={y(t)} dy="0.35em" textAnchor="end" className="vc-tick">
                {signedPct(t, 0)}
              </text>
            </g>
          ))}
          {marketName && <LinePath data={lineOf('market')} x={(p) => x(p.i)} y={(p) => y(p.v)} className="vc-line-muted" />}
          {hasTheme && <LinePath data={lineOf('theme')} x={(p) => x(p.i)} y={(p) => y(p.v)} className="vc-line-ma60" />}
          <LinePath data={series} x={(_, i) => x(i)} y={(p) => y(p.stock)} className="vc-line-stock" />
          {active !== null && <Circle cx={x(active)} cy={y(series[active].stock)} r={4} className="vc-dot-stock" />}
          <text x={0} y={height - 6} className="vc-tick">
            {series[0].time}
          </text>
          <text x={plotWidth} y={height - 6} textAnchor="end" className="vc-tick">
            {series[series.length - 1].time}
          </text>
        </>
      )}
    </PlotFrame>
  )
}

// 11. Foreign & Institution net buying bars (visx): 20 trading days, or the estimates of one day.
export function StockSupplyChart({
  data,
  summary,
  label = koreanDay,
  faint,
}: {
  data: { date: string; foreign_qty: number; institution_qty: number }[]
  summary: string
  /** How a column is named under the bars and in the tooltip. Without it, `date` is a day. */
  label?: (date: string) => string
  /** Columns drawn lighter, such as estimates beside the day's final count. */
  faint?: (index: number) => boolean
}) {
  const named = label !== koreanDay
  const [ref, width] = useChartWidth()
  const [at, setAt] = useState<number | null>(null)
  const height = 188
  const left = 64
  const plotWidth = Math.max(1, width - left - 8)
  const band = scaleBand<number>({ domain: data.map((_, i) => i), range: [0, plotWidth], padding: 0.22 })
  const rows = [
    ['외국인', (p: (typeof data)[number]) => p.foreign_qty, 44],
    ['기관', (p: (typeof data)[number]) => p.institution_qty, 126],
  ] as const

  const pick = (event: PointerEvent<SVGSVGElement>) => {
    const px = event.clientX - event.currentTarget.getBoundingClientRect().left - left
    setAt(Math.max(0, Math.min(data.length - 1, Math.floor(px / Math.max(band.step(), 1)))))
  }
  const activeX = at === null ? 0 : left + (band(at) ?? 0) + band.bandwidth() / 2

  return (
    <div className="vc-plot" ref={ref}>
      <svg
        className="vc-svg"
        width={width}
        height={height}
        role="img"
        aria-label={summary}
        tabIndex={0}
        onPointerMove={pick}
        onPointerDown={pick}
        onPointerLeave={(e) => {
          if (e.pointerType === 'mouse') setAt(null)
        }}
        onBlur={() => setAt(null)}
      >
        <g transform={`translate(${left},0)`}>
          {rows.map(([name, value, zero]) => {
            const most = Math.max(...data.map((p) => Math.abs(value(p))), 0)
            return (
              <g key={name}>
                <Line from={{ x: 0, y: zero }} to={{ x: plotWidth, y: zero }} className="vc-axis" />
                <text x={-8} y={zero + 4} textAnchor="end" className="vc-tick-strong">
                  {name}
                </text>
                {most > 0 && (
                  <text x={-8} y={zero - 20} textAnchor="end" className="vc-tick">
                    {compactNum.format(most)}
                  </text>
                )}
                {data.map((p, i) => {
                  const h = Math.max(1.5, (Math.abs(value(p)) / (most || 1)) * 30)
                  return (
                    <Bar
                      key={p.date}
                      x={band(i) ?? 0}
                      width={band.bandwidth()}
                      y={value(p) >= 0 ? zero - h : zero}
                      height={h}
                      rx={2}
                      fillOpacity={faint?.(i) ? 0.45 : undefined}
                      className={value(p) > 0 ? 'vc-bar-up' : value(p) < 0 ? 'vc-bar-down' : 'vc-volume'}
                    />
                  )
                })}
              </g>
            )
          })}
          {named ? (
            data.map((p, i) => (
              <text key={p.date} x={(band(i) ?? 0) + band.bandwidth() / 2} y={height - 6} textAnchor="middle" className="vc-tick">
                {label(p.date)}
              </text>
            ))
          ) : (
            <>
              <text x={0} y={height - 6} className="vc-tick">
                {shortDate(data[0].date)}
              </text>
              <text x={plotWidth} y={height - 6} textAnchor="end" className="vc-tick">
                {shortDate(data[data.length - 1].date)}
              </text>
            </>
          )}
        </g>
        {at !== null && <Line from={{ x: activeX, y: 10 }} to={{ x: activeX, y: height - 24 }} className="vc-cross" />}
      </svg>
      {at !== null && (
        <div className="vc-tip" role="status" style={activeX > width / 2 ? { right: Math.max(4, width - activeX + 10) } : { left: Math.max(4, activeX + 10) }}>
          <b>{label(data[at].date)}</b>
          <span>외국인 {signedQty(data[at].foreign_qty)}</span>
          <span>기관 {signedQty(data[at].institution_qty)}</span>
        </div>
      )}
    </div>
  )
}

// 12. 3-year revenue and operating profit (visx).
export function StockFinanceChart({ years }: { years: { year: number; revenue_krw: number | null; operating_krw: number | null }[] }) {
  const [ref, width] = useChartWidth()
  const stacked = width < 520
  const panelWidth = stacked ? width : (width - 28) / 2
  const panelHeight = 160
  const parts = [
    ['매출', years.map((y) => y.revenue_krw)],
    ['영업이익', years.map((y) => y.operating_krw)],
  ] as const
  const fmtAmt = (v: number) => (Math.abs(v) >= 1e12 ? (v / 1e12).toFixed(2) + '조 원' : Math.round(v / 1e8).toLocaleString('ko-KR') + '억 원')
  const aria = parts.map(([name, values]) => name + ' ' + years.map((y, i) => y.year + '년 ' + (values[i] === null ? '없음' : fmtAmt(values[i]!))).join(', ')).join('. ')

  return (
    <div className="vc-plot" ref={ref}>
      <svg className="vc-svg" width={width} height={stacked ? panelHeight * 2 + 12 : panelHeight} role="img" aria-label={aria}>
        {parts.map(([name, values], n) => {
          const known = values.filter((v): v is number => v !== null)
          if (!known.length) return null
          const unit = Math.max(...known.map(Math.abs)) >= 1e12 ? 1e12 : 1e8
          const y = scaleLinear<number>({ domain: [Math.min(0, ...known) / unit, Math.max(0, ...known) / unit * 1.15], range: [126, 38] })
          const ticks = y.ticks(3)
          const axis = leftMargin(ticks.map((t) => (unit === 1e12 ? t.toFixed(1) : tickText(t))), 44)
          const band = scaleBand<number>({ domain: years.map((v) => v.year), range: [axis, panelWidth - 8], padding: 0.35 })
          return (
            <g key={name} transform={`translate(${stacked ? 0 : n * (panelWidth + 28)},${stacked ? n * (panelHeight + 12) : 0})`}>
              <text x={0} y={16} className="vc-tick-strong">
                {name} ({unit === 1e12 ? '조 원' : '억 원'})
              </text>
              {ticks.map((t) => (
                <g key={t}>
                  <Line from={{ x: axis, y: y(t) }} to={{ x: panelWidth - 8, y: y(t) }} className={t === 0 ? 'vc-axis' : 'vc-grid'} />
                  <text x={axis - 8} y={y(t)} dy="0.35em" textAnchor="end" className="vc-tick">
                    {unit === 1e12 ? t.toFixed(1) : tickText(t)}
                  </text>
                </g>
              ))}
              {years.map((one, i) => {
                const value = values[i]
                const mid = (band(one.year) ?? 0) + band.bandwidth() / 2
                const thick = Math.min(band.bandwidth(), 34)
                return (
                  <g key={one.year}>
                    {value !== null && (
                      <>
                        <Bar
                          x={mid - thick / 2}
                          width={thick}
                          y={Math.min(y(value / unit), y(0))}
                          height={Math.max(2, Math.abs(y(value / unit) - y(0)))}
                          rx={3}
                          className={i === years.length - 1 ? 'vc-bar-stock' : 'vc-bar-stock-past'}
                        />
                        <text x={mid} y={Math.min(y(value / unit), y(0)) - 6} textAnchor="middle" className="vc-tick">
                          {unit === 1e12 ? (value / 1e12).toFixed(2) : Math.round(value / 1e8).toLocaleString('ko-KR')}
                        </text>
                      </>
                    )}
                    <text x={mid} y={150} textAnchor="middle" className="vc-tick">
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

// 13. Horizontal return comparison bars (same-theme peers or my closed trades, visx).
export function StockReturnBars({ rows }: { rows: { key: string; name: string; value: number; mine?: boolean }[] }) {
  const [ref, width] = useChartWidth()
  const names = 98
  const room = 62
  const rise = Math.max(...rows.map((r) => r.value), 0)
  const fall = Math.max(...rows.map((r) => -r.value), 0)
  const x = scaleLinear<number>({
    domain: [-fall, rise || (fall ? 0 : 1)],
    range: [names + (fall ? room : 4), Math.max(names + 40, width - (rise ? room : 4))],
  })
  const marked = rows.some((r) => r.mine)
  const rowH = 30
  return (
    <div className="vc-plot" ref={ref}>
      <svg className="vc-svg" width={width} height={rows.length * rowH + 6} role="img" aria-label={rows.map((r) => r.name + ' ' + signedPct(r.value)).join(', ')}>
        <Line from={{ x: x(0), y: 2 }} to={{ x: x(0), y: rows.length * rowH + 2 }} className="vc-axis" />
        {rows.map((r, i) => (
          <g key={r.key} className={marked && !r.mine ? 'vc-faint' : undefined}>
            <text x={0} y={i * rowH + 20} className={r.mine ? 'vc-tick-strong' : 'vc-tick'}>
              {r.name.length > 7 ? r.name.slice(0, 6) + '…' : r.name}
            </text>
            <Bar
              x={Math.min(x(0), x(r.value))}
              width={Math.max(2, Math.abs(x(r.value) - x(0)))}
              y={i * rowH + 8}
              height={14}
              rx={3}
              className={r.value >= 0 ? 'vc-bar-up' : 'vc-bar-down'}
            />
            <text
              x={r.value >= 0 ? x(r.value) + 8 : x(r.value) - 8}
              y={i * rowH + 20}
              textAnchor={r.value >= 0 ? 'start' : 'end'}
              className={r.mine ? 'vc-tick-strong' : 'vc-tick'}
            >
              {signedPct(r.value)}
            </text>
          </g>
        ))}
      </svg>
    </div>
  )
}

// 14. Unified horizontal bar chart (visx) for P&L contribution, theme weights, shock scenarios, daily P&L, and index comparison.
export function HorizontalBarChart({
  rows,
  mark,
  loss,
  highlightOver,
}: {
  rows: { name: string; value: number; text: string; strong?: boolean }[]
  mark?: { value: number; text: string }
  loss?: boolean
  highlightOver?: number
}) {
  const [ref, width] = useChartWidth()
  const [at, setAt] = useState<number | null>(null)
  const narrow = width < 420
  const maxChars = narrow ? 7 : 10
  const clipName = (name: string) => (name.length > maxChars ? name.slice(0, maxChars - 1) + '…' : name)
  const labelW = Math.min(narrow ? 94 : 126, Math.max(70, ...rows.map((r) => clipName(r.name).length * 11.5 + 8)))
  const valueW = Math.max(66, ...rows.map((r) => r.text.length * 8.4 + 8))
  const trackLeft = labelW + 10
  const trackRight = Math.max(trackLeft + 48, width - valueW - 10)
  const rise = Math.max(...rows.map((r) => r.value), mark?.value ?? 0, 0)
  const fall = Math.max(...rows.map((r) => -r.value), 0)
  const x = scaleLinear<number>({ domain: [-fall, rise || (fall ? 0 : 1)], range: [trackLeft, trackRight] })
  const zeroX = x(0)
  const rowH = 32
  const bodyH = rows.length * rowH
  const height = bodyH + (mark ? 22 : 4)
  const aria = rows.map((r) => r.name + ' ' + r.text).join(', ') + (mark ? ', ' + mark.text : '')
  const markX = mark ? Math.min(Math.max(x(mark.value), trackLeft), trackRight) : null
  const markAnchor = markX === null ? 'middle' : markX > trackRight - 44 ? 'end' : markX < trackLeft + 44 ? 'start' : 'middle'

  return (
    <div className="vc-plot" ref={ref}>
      <svg
        className="vc-svg"
        width={width}
        height={height}
        role="img"
        aria-label={aria}
        onPointerLeave={(e) => {
          if (e.pointerType === 'mouse') setAt(null)
        }}
      >
        {rows.map((r, i) => {
          const y = i * rowH
          const barClass = loss
            ? 'vc-bar-down'
            : highlightOver !== undefined
              ? r.value > highlightOver
                ? 'vc-bar-up'
                : 'vc-bar-slate'
              : (r.value >= 0 ? 'vc-bar-up' : 'vc-bar-down') + (r.strong === false ? ' vc-past' : '')
          const valClass = loss
            ? 'vc-val-down'
            : highlightOver !== undefined
              ? r.value > highlightOver
                ? 'vc-val-up'
                : 'vc-tick-strong'
              : r.value > 0
                ? 'vc-val-up'
                : r.value < 0
                  ? 'vc-val-down'
                  : 'vc-tick-strong'
          const barX = Math.min(zeroX, x(r.value))
          const barW = Math.max(r.value === 0 ? 2 : 4, Math.abs(x(r.value) - zeroX))
          return (
            <g
              key={r.name}
              onPointerEnter={() => setAt(i)}
              onPointerDown={() => setAt(i)}
            >
              <title>{r.name + ' ' + r.text}</title>
              <text x={0} y={y + 20} className={r.strong ? 'vc-tick-strong' : 'vc-name'}>
                {clipName(r.name)}
              </text>
              <Bar x={trackLeft} width={trackRight - trackLeft} y={y + 7} height={18} rx={4} className="vc-track" />
              <Bar x={barX} width={barW} y={y + 9} height={14} rx={3} className={barClass} />
              <text x={width} y={y + 20} textAnchor="end" className={valClass}>
                {r.text}
              </text>
            </g>
          )
        })}
        <Line from={{ x: zeroX, y: 4 }} to={{ x: zeroX, y: bodyH - 2 }} className="vc-axis" />
        {mark && markX !== null && (
          <g>
            <Line from={{ x: markX, y: 3 }} to={{ x: markX, y: bodyH }} className="vc-goal-line" />
            <text x={markX} y={bodyH + 16} textAnchor={markAnchor} className="vc-tick">
              {mark.text}
            </text>
          </g>
        )}
      </svg>
      {at !== null && rows[at] && (
        <div className="vc-tip" role="status" style={{ right: 8, top: Math.max(0, at * rowH - 4) }}>
          <b>{rows[at].name}</b>
          <span>{rows[at].text}</span>
        </div>
      )}
    </div>
  )
}
