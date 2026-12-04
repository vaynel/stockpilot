import { usePagination } from './Pagination'
import { ChartBands } from './ChartTooltip'
import { LinePath } from '@visx/shape'
import { profitClass, signedWon } from './portfolioData'
import type { Holding } from './portfolioData'

export function ProfitTrend({ holding, start, end }: { holding: Holding; start: string; end: string }) {
  const points = holding.trend.filter((p) => p.date >= start && p.date <= end)
  const profits = points.map((p) => p.profit)
  const lo = Math.min(0, ...profits),
    hi = Math.max(0, ...profits)
  const x = (i: number) => (points.length === 1 ? 305 : 8 + (i / (points.length - 1)) * 594)
  const y = (value: number) => (hi === lo ? 80 : 142 - ((value - lo) / (hi - lo)) * 132)
  const ticks = [...new Set([hi, 0, lo])]
  const labels = ticks.filter((tick) => tick === 0 || Math.abs(y(tick) - y(0)) >= 18)
  const last = points.at(-1)
  return (
    <section className="trend" aria-label="평가손익 추이">
      <div className="section-head">
        <h3>평가손익 추이</h3>
        <small>일별 종가 기준</small>
      </div>
      <p className="period">
        {start} ~ {end}
      </p>
      {last ? (
        <>
          <div className="chart">
            <div className="profit-plot">
              <svg
                viewBox="0 0 610 152"
                preserveAspectRatio="none"
                role="img"
                aria-label={
                  holding.name +
                  ' 평가손익 추이, ' +
                  points.length +
                  '거래일, 마지막 평가손익 ' +
                  signedWon(last.profit)
                }
              >
                {ticks.map((tick) => (
                  <line key={tick} x1="0" x2="610" y1={y(tick)} y2={y(tick)} className="gridline" />
                ))}
                <LinePath data={points} x={(_, i) => x(i)} y={p => y(p.profit)} className="trend-line" />
                <ChartBands labels={points.map(p => p.date + '\n평가손익 ' + signedWon(p.profit))} start={8} end={602} height={152} />
              </svg>
              <span className={'chart-end ' + profitClass(last.profit)} style={{ left: x(points.length - 1) / 610 * 100 + '%', top: (y(last.profit) / 152) * 100 + '%' }} aria-hidden="true" />
            </div>
            <div className="chart-scale" aria-hidden="true">
              {labels.map((tick) => (
                <span key={tick} style={{ top: (y(tick) / 152) * 100 + '%' }}>
                  {signedWon(tick)}
                </span>
              ))}
            </div>
            <div className="chart-dates">
              <span>{points[0].date}</span>
              {points.length > 1 && <span>{last.date}</span>}
            </div>
          </div>
          <ProfitHistory points={points} name={holding.name} />
        </>
      ) : (
        <p className="empty">조회 기간에 평가 기록이 없습니다.</p>
      )}
    </section>
  )
}

export function ProfitHistory({ points, name }: { points: Holding['trend']; name: string }) {
  const { pageRows, pager } = usePagination(points, point => point.date, name + ' 일별 손익 내역')
  return (
    <details>
      <summary>일별 손익 내역 ({points.length}일)</summary>
      <table className="dates-table" aria-label={name + ' 일별 손익 내역'}>
        <thead>
          <tr>
            <th scope="col">거래일</th>
            <th scope="col">평가손익</th>
          </tr>
        </thead>
        <tbody>
          {pageRows.map((p) => (
            <tr key={p.date}>
              <td>{p.date}</td>
              <td className={profitClass(p.profit)}>{signedWon(p.profit)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {pager}
    </details>
  )
}
