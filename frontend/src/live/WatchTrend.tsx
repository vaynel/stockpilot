import { scaleLinear } from '@visx/scale'
import { Circle, LinePath } from '@visx/shape'
import { ChartBands } from '../ChartTooltip'
import { won } from '../orders'

export interface WatchTrendData {
  points: { date: string; price: number }[]
  today_pct: number | null
  week_pct: number | null
  week_base: string | null
}

export function WatchSparkline({ name, points }: { name: string; points: WatchTrendData['points'] }) {
  if (points.length < 2) return <span className="muted" aria-label="가격 기록 부족">—</span>
  const prices = points.map(p => p.price)
  const x = scaleLinear({ domain: [0, points.length - 1], range: [2, 78] })
  const y = scaleLinear({ domain: [Math.min(...prices), Math.max(...prices)], range: [21, 3] })
  const last = prices.length - 1
  const color = prices[last] > prices[0] ? 'buy' : prices[last] < prices[0] ? 'sell' : 'muted'
  return (
    <svg viewBox="0 0 80 24" className={'watch-spark ' + color} role="group" aria-label={name + ' 최근 가격 추이'}
      onClick={event => event.stopPropagation()}>
      <LinePath data={points} x={(_, i) => x(i)} y={p => y(p.price)} fill="none" stroke="currentColor" strokeWidth={1.7} />
      <Circle cx={x(last)} cy={y(prices[last])} r={2} fill="currentColor" />
      <ChartBands start={0} end={80} height={24} labels={points.map(p => p.date + ' ' + won(p.price))} />
    </svg>
  )
}

export function WatchChange({ value, basis }: { value?: number | null; basis: string }) {
  if (value == null) return <span className="muted" title={basis} aria-label={basis}>—</span>
  return <span className={value > 0 ? 'buy' : value < 0 ? 'sell' : ''} title={basis}>
    {value > 0 ? '+' : ''}{value.toFixed(2)}%
  </span>
}
