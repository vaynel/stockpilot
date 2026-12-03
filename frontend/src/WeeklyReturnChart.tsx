import { ChartBands } from './ChartTooltip'
import { useChartWidth } from './live/useChartWidth'
import { scaleLinear } from '@visx/scale'
import { Circle, Line, LinePath } from '@visx/shape'

interface ReturnDay {
  date: string
  return_pct: number | null
}

const dateLabel = (date: string) => Number(date.slice(5, 7)) + '.' + date.slice(8)

export function WeeklyReturnChart({ days, goal }: { days: ReturnDay[]; goal: number | null }) {
  const [parentRef, width] = useChartWidth()
  const points = [{ label: '지난주 말', value: 0 }, ...days.map(day => ({ label: dateLabel(day.date), value: day.return_pct }))]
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
          <ChartBands labels={points.map(p => p.label + ' 수익률 ' + (p.value === null ? '미확인' : p.value.toFixed(2) + '%') + (goal === null ? '' : '\n주간 목표 ' + goal.toFixed(2) + '%'))} start={left} end={width - 8} height={108} />
        </svg>
      )}
    </div>
  )
}
