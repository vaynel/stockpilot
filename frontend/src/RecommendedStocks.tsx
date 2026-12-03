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
        <h2 id="recommend-title">오늘의 추천 종목</h2>
        {snapshot?.date && <small>{snapshot.date.slice(5).replace('-', '.')} {time ? time + ' 기준' : '09:30 회차'}</small>}
      </div>
      {stocks.length > 0 ? <>
        <table aria-label="주도 테마별 추천 종목">
          <thead><tr><th scope="col">종목 · 테마</th><th scope="col">추정 거래대금</th><th scope="col">등락률</th></tr></thead>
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
        <small>09:30 회차의 주도 테마별 거래대금 1위입니다. 거래대금은 수집 당시 현재가 × 누적 거래량입니다.{!snapshot?.ready && ' 일부 테마의 자료가 누락됐습니다.'}</small>
      </> : <p className="muted">{snapshot?.ready ? '이번 회차에 선정 기준을 충족한 테마가 없습니다.' : '09:30 회차의 종목별 거래대금 자료를 기다리고 있습니다.'}</p>}
    </section>
  )
}
