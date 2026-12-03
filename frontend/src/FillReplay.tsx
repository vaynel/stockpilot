import { ChartBands, chartValue } from './ChartTooltip'
import { LinePath } from '@visx/shape'
import { orderLink } from './workspace/nav'
import type { Fill } from './orders'
import { won } from './orders'
import { TradeSide } from './FillTable'
import buy from './assets/replay-buy-dot.svg'
import sell from './assets/replay-sell-dot.svg'

const charts: Record<string, { prices: number[]; start: string; high: number; low: number }> = {
  'sp-1127-04': { prices: [109700, 109800, 109750, 109850, 109900, 109850, 110000], start: '14:46', high: 110000, low: 109700 },
  'sp-1127-03': { prices: [84300, 84350, 84400, 84350, 84450, 84400, 84500], start: '13:42', high: 84500, low: 84300 },
  'sp-1127-02': { prices: [218700, 218500, 218550, 218300, 218400, 218100, 218000], start: '10:06', high: 218700, low: 218000 },
  'sp-1127-01': { prices: [244100, 244300, 244200, 244500, 244750, 244600, 245000], start: '09:26', high: 245000, low: 244100 },
}

export function FillReplay({
  fill,
  note,
  onNote,
  readError,
  onLeave,
}: {
  fill: Fill
  note: string
  onNote: (value: string) => void
  readError: boolean
  onLeave: (href: string) => boolean
}) {
  const chart = charts[fill.id]
  const price = fill.amount / fill.quantity
  return (
    <section className="card replay" aria-labelledby="replay-title">
      <div className="section-head">
        <h2 id="replay-title">{fill.name} 체결 리플레이</h2>
        <small>
          {fill.date.slice(5).replace('-', '.')} {fill.time} / {fill.account}
        </small>
      </div>
      <div className="execution">
        <TradeSide side={fill.side} />
        <strong>{fill.quantity}주</strong>
        <strong>{won(fill.amount)}</strong>
        <small>{fill.source} 주문</small>
        <small>체결가 {won(price)}</small>
      </div>
      {chart ? (
        <figure
          className="replay-chart"
          aria-label={
            fill.name +
            ' 분봉 예시, ' +
            chart.start +
            '부터 ' +
            fill.time +
            '까지, 저가 ' +
            won(chart.low) +
            ', 고가 ' +
            won(chart.high) +
            ', ' +
            fill.side +
            ' 체결가 ' +
            won(price)
          }
        >
          <div className="plot">
            <i />
            <i />
            <i />
            <svg className="price-path" viewBox="0 0 600 104" preserveAspectRatio="none" role="img" aria-label={fill.name + ' 분봉 예시'}>
              <LinePath data={chart.prices} x={(_, i) => i * 600 / (chart.prices.length - 1)}
                y={value => 104 * (chart.high - value) / (chart.high - chart.low)} fill="none" stroke="var(--secondary)" strokeWidth={2} vectorEffect="non-scaling-stroke" />
              <ChartBands labels={chart.prices.map((value, i) => fill.name + ' 예시 ' + (i + 1) + '번째 종가 ' + won(value))} start={0} end={600} height={104} />
            </svg>
            <img
              className="fill-point"
              {...chartValue(fill.time + ' ' + fill.side + ' ' + fill.quantity + '주 ' + won(price))}
              style={{ top: ((chart.high - price) / (chart.high - chart.low)) * 100 + '%' }}
              src={fill.side === '매수' ? buy : sell}
              alt=""
            />
          </div>
          <div className="scale">
            <span>{won(chart.high)}</span>
            <span>{won((chart.high + chart.low) / 2)}</span>
            <span>{won(chart.low)}</span>
          </div>
          <figcaption>
            <span>{chart.start}</span>
            <span>{fill.time}</span>
          </figcaption>
        </figure>
      ) : (
        <p>이 체결의 분봉 시세가 없습니다.</p>
      )}
      <a
        className="replay-detail"
        href={orderLink('journal', new URLSearchParams({ day: fill.date, fill: fill.id }), fill.id)}
        onClick={(e) => {
          if (!e.ctrlKey && !e.metaKey && !e.shiftKey && !e.altKey && !onLeave(e.currentTarget.hash)) e.preventDefault()
        }}
      >
        체결 상세
      </a>
      <label className="stock-note">
        {fill.name} 종목 메모
        <textarea rows={2} value={note} disabled={readError} onChange={(e) => onNote(e.target.value)} />
      </label>
    </section>
  )
}
