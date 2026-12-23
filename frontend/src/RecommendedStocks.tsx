import { HelpTip } from './live/HelpTip'
import './recommended-stocks.css'

export interface RecommendationSnapshot {
  date: string | null
  read_at: string | null
  ready: boolean
  stocks: { theme_code: string; theme_name: string; symbol: string; name: string | null; turnover_krw: number | string; change_pct: number | string | null }[]
}

const compact = new Intl.NumberFormat('ko-KR', { notation: 'compact', maximumFractionDigits: 1 })

export function RecommendedStocks({ snapshot }: { snapshot?: RecommendationSnapshot }) {
  const stocks = snapshot?.stocks ?? []
  const time = snapshot?.read_at && new Date(snapshot.read_at).toLocaleTimeString('ko-KR', { timeZone: 'Asia/Seoul', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })
  return (
    <section className="card recommended-stocks" aria-labelledby="recommend-title">
      <div className="section-head">
        <div className="tip-head">
          <h2 id="recommend-title">돈이 몰린 종목</h2>
          <HelpTip about="돈이 몰린 종목">주도 테마마다, 종목의 거래대금이 그 종목 평소의 2배를 넘은 종목 가운데 가장 큰 종목입니다.</HelpTip>
        </div>
        {snapshot?.date && <small>{snapshot.date.slice(5).replace('-', '.')} {time ? time + ' 기준' : '09:30 회차'}</small>}
      </div>
      {stocks.length > 0 ? <>
        <table aria-label="주도 테마별 돈이 몰린 종목">
          <thead><tr><th scope="col">종목과 테마</th><th scope="col">09:30까지 거래대금</th><th scope="col">등락률</th></tr></thead>
          <tbody>{stocks.map(stock => {
            const rate = stock.change_pct === null ? null : Number(stock.change_pct)
            const amount = Number(stock.turnover_krw)
            return <tr key={stock.theme_code}>
              <th scope="row"><strong>{stock.name || stock.symbol}</strong><small>{stock.theme_name.replaceAll('_', ' ')}</small></th>
              <td title={amount.toLocaleString('ko-KR') + '원'}>{compact.format(amount)}원</td>
              <td className={rate === null || rate === 0 ? '' : rate > 0 ? 'buy' : 'sell'}>{rate === null ? '미확인' : (rate > 0 ? '+' : '') + rate.toFixed(2) + '%'}</td>
            </tr>
          })}</tbody>
        </table>
        <small>매수 추천이 아닙니다.</small>
      </> : <p className="muted">{snapshot?.ready ? '이날은 평소보다 돈이 몰린 테마가 없습니다.' : '09:30 회차의 종목별 거래대금 자료를 기다리고 있습니다.'}</p>}
    </section>
  )
}
