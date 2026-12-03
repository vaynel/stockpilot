import { useEffect, useState } from 'react'
import './weekly-inspect.css'
import { useChartWidth } from './live/useChartWidth'
import { won } from './orders'
import { signedWon } from './portfolioData'
import { scaleLinear } from '@visx/scale'
import { Circle, Line, LinePath } from '@visx/shape'

interface ReturnDay {
  date: string
  return_pct: number | null
  equity_krw?: string | null
  profit_krw?: string | null
}

const dateLabel = (date: string) => Number(date.slice(5, 7)) + '.' + date.slice(8)

export function WeeklyReturnChart({ days, goal, baseEquity }: { days: ReturnDay[]; goal: number | null; baseEquity?: string | null }) {
  const [parentRef, width] = useChartWidth()
  const points = [
    { label: '지난주 말', value: 0 as number | null, equity: baseEquity ?? null, profit: null as string | null },
    ...days.map(day => ({ label: dateLabel(day.date), value: day.return_pct, equity: day.equity_krw ?? null, profit: day.profit_krw ?? null })),
  ]
  const [hover, setHover] = useState<string | null>(null)
  const [pinned, setPinned] = useState<string | null>(null)
  const active = points.findIndex(point => point.label === (hover ?? pinned))
  useEffect(() => {
    const clear = () => { setPinned(null); setHover(null) }
    const outside = (event: PointerEvent) => {
      if (event.target instanceof Node && !parentRef.current?.contains(event.target)) clear()
    }
    const escape = (event: KeyboardEvent) => { if (event.key === 'Escape') clear() }
    document.addEventListener('pointerdown', outside)
    document.addEventListener('keydown', escape)
    return () => {
      document.removeEventListener('pointerdown', outside)
      document.removeEventListener('keydown', escape)
    }
  }, [parentRef])
  const values = points.flatMap(point => point.value === null ? [] : [point.value])
  const end = points.length - 1
  const goalLabel = goal === null ? '' : '목표 ' + goal + '%'
  const left = Math.max(44, goalLabel.length * 8 + 8)
  const x = scaleLinear({ domain: [0, end], range: [left, width - 8] })
  const y = scaleLinear({
    domain: [Math.min(-0.5, ...values, goal ?? 0), Math.max(0.5, ...values, goal ?? 0)],
    range: [82, 12],
  })
  const closeToGoal = goal !== null && Math.abs(y(goal) - y(0)) < 14
  const last = points.map(point => point.value !== null).lastIndexOf(true)
  const stroke = (values.at(-1) ?? 0) >= 0 ? 'var(--up)' : 'var(--down)'
  const description = days.map(day => dateLabel(day.date) + ' ' + (day.return_pct === null ? '미확인' : day.return_pct.toFixed(2) + '%')).join(', ')

  return (
    <div className="weekly-return" ref={parentRef}>
      {width > 0 && (
        <svg width={width} height="108" role="img" aria-label={'이번 주 수익률: ' + description + (goal === null ? '' : ', 목표 ' + goal.toFixed(2) + '%')}>
          <Line from={{ x: x(0), y: y(0) }} to={{ x: x(end), y: y(0) }} stroke="var(--border)" />
          <text x={left - 6} textAnchor="end" y={y(0)} dy={closeToGoal ? '1em' : '0.35em'}>0%</text>
          {y.ticks(3).filter(t => Math.abs(y(t) - y(0)) > 16 && (goal === null || Math.abs(y(t) - y(goal)) > 16)).map(t => (
            <text key={t} x={left - 6} textAnchor="end" y={y(t)} dy="0.35em">{t}%</text>
          ))}
          {goal !== null && (
            <g>
              <Line from={{ x: x(0), y: y(goal) }} to={{ x: x(end), y: y(goal) }} stroke="var(--secondary)" strokeDasharray="3 4" />
              <text x={left - 6} textAnchor="end" y={y(goal)} dy={closeToGoal ? '-0.2em' : '0.35em'}>{goalLabel}</text>
            </g>
          )}
          <LinePath data={points} x={(_, index) => x(index)} y={point => y(point.value ?? 0)} defined={point => point.value !== null} fill="none" stroke={stroke} strokeWidth={2.5} />
          {points.map((point, index) => point.value !== null && (
            <Circle key={point.label} cx={x(index)} cy={y(point.value)} r={index === last ? 4.5 : 3} fill={stroke} />
          ))}
          {points.map((point, index) => (
            (index === 0 || index === end || x(1) - x(0) >= 48) &&
            <text key={point.label} x={x(index)} y="103" textAnchor={index === end ? 'end' : 'middle'}>{point.label}</text>
          ))}
          {active >= 0 && <g pointerEvents="none">
            <Line from={{ x: x(active), y: 8 }} to={{ x: x(active), y: 85 }} stroke="var(--secondary)" strokeDasharray="2 3" />
            {points[active].value !== null && <Circle cx={x(active)} cy={y(points[active].value)} r={5} fill={stroke} stroke="var(--card)" strokeWidth={2} />}
          </g>}
          <g className="chart-bands" onPointerLeave={() => setHover(null)} onBlur={() => setHover(null)}>
            {points.map((point, index) => {
              const from = index === 0 ? 0 : (x(index - 1) + x(index)) / 2
              const to = index === end ? width : (x(index + 1) + x(index)) / 2
              const value = point.value === null ? '미확인' : point.value.toFixed(2) + '%'
              return <rect key={point.label} x={from} y={0} width={to - from} height={108}
                tabIndex={index === 0 ? 0 : -1} role="button" aria-pressed={pinned === point.label}
                aria-label={point.label + ' 수익률 ' + value}
                onPointerMove={() => setHover(point.label)} onFocus={() => setHover(point.label)}
                onClick={() => {
                  setPinned(prev => {
                    const next = prev === point.label ? null : point.label
                    setHover(next)
                    return next
                  })
                }}
                onKeyDown={event => {
                  if (event.key === 'Enter' || event.key === ' ') {
                    event.preventDefault()
                    setPinned(prev => prev === point.label ? null : point.label)
                  } else if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
                    event.preventDefault()
                    const next = event.key === 'ArrowLeft' ? event.currentTarget.previousElementSibling : event.currentTarget.nextElementSibling
                    if (next instanceof SVGElement) next.focus()
                  }
                }} />
            })}
          </g>
        </svg>
      )}
      {active >= 0 && (
        <div className="weekly-readout" role="tooltip" style={active > end / 2 ? { right: 0 } : { left: 0 }}>
          {points[active].label} 수익률 {points[active].value === null ? '미확인' : points[active].value.toFixed(2) + '%'}
          {points[active].profit != null && ', 손익 ' + signedWon(Math.round(Number(points[active].profit)))}
          {points[active].equity != null && ', 평가자산 ' + won(Math.round(Number(points[active].equity)))}
          {goal !== null && ', 목표 ' + goal.toFixed(2) + '%'}
        </div>
      )}
    </div>
  )
}
