import type { Fill } from './orders'
import { won } from './orders'
import { TradeSide } from './FillTable'
import ktg from './assets/replay-ktg.svg'
import samsung from './assets/replay-samsung.svg'
import hyundai from './assets/replay-hyundai.svg'
import sk from './assets/replay-sk.svg'
import buy from './assets/replay-buy-dot.svg'
import sell from './assets/replay-sell-dot.svg'

const charts: Record<string, { line: string; start: string; high: number; low: number }> = {
  'sp-1127-04': { line: ktg, start: '14:46', high: 110000, low: 109700 },
  'sp-1127-03': { line: samsung, start: '13:42', high: 84500, low: 84300 },
  'sp-1127-02': { line: hyundai, start: '10:06', high: 218700, low: 218000 },
  'sp-1127-01': { line: sk, start: '09:26', high: 245000, low: 244100 },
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
  onLeave: () => boolean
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
            <img className="price-path" src={chart.line} alt="" />
            <img
              className="fill-point"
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
        href={'#/orders/' + fill.id}
        onClick={(e) => {
          if (!e.ctrlKey && !e.metaKey && !e.shiftKey && !e.altKey && !onLeave()) e.preventDefault()
        }}
      >
        체결 상세
      </a>
      {fill.source === '직접' && (
        <a
          className="replay-detail"
          href={'#/add?date=' + fill.date}
          onClick={(e) => {
            if (!onLeave()) e.preventDefault()
          }}
        >
          매매 기록 추가
        </a>
      )}
      <label className="stock-note">
        {fill.name} 종목 메모
        <textarea rows={2} value={note} disabled={readError} onChange={(e) => onNote(e.target.value)} />
      </label>
    </section>
  )
}
