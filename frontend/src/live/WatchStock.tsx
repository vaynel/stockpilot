import { useEffect, useState } from 'react'
import { won } from '../orders'
import { Frame } from '../workspace/Frame'
import { api, explain } from './api'
import { Key, PriceChart, signedPct, type PricePoint } from './StockCharts'
import { StockState, type TradingState } from './StockState'
import './watch-stock.css'

interface Day extends PricePoint {
  open_krw: number
  high_krw: number
  low_krw: number
}
interface Quote extends TradingState {
  name: string
  market: string | null
  days: Day[]
}

export function WatchStock({ symbol, params, item, reportHref }: {
  symbol: string
  params: URLSearchParams
  reportHref?: string
  item?: { name: string; held: boolean; registered_price_krw: number | null; memo: string | null }
}) {
  const [quote, setQuote] = useState<Quote>()
  const [error, setError] = useState('')
  const [retry, setRetry] = useState(0)
  const [period, setPeriod] = useState(20)
  useEffect(() => {
    let active = true
    setError('')
    api<Quote>('GET', '/stocks/' + encodeURIComponent(symbol) + '/daily-prices').then(
      (data) => { if (active) setQuote(data) },
      (reason) => { if (active) setError(explain(reason)) },
    )
    return () => { active = false }
  }, [symbol, retry])
  const group = params.get('group')
  const days = quote?.days ?? []
  const latest = days.at(-1)
  const previous = days.at(-2)
  const prices = days.slice(-period)
  const name = quote?.name ?? item?.name ?? symbol
  const delta = latest && previous ? latest.close_krw - previous.close_krw : null
  return (
    <Frame screen="watch" title={name} params={params} caption="">
      <div className="ws-detail">
        <a className="ws-back" href={group ? '#/watch?' + new URLSearchParams({ group }) : '#/watch'} >← 관심종목으로</a>
        <section className="card ws-price" aria-label="종목 시세">
          <div className="ws-meta">{[quote?.market, symbol].filter(Boolean).join(' / ')} {quote && <StockState stock={quote} all />}</div>
          {latest && <>
            <div className="ws-close"><strong>{won(latest.close_krw)}</strong>
              {delta !== null && previous && previous.close_krw > 0 && <span className={delta > 0 ? 'buy' : delta < 0 ? 'sell' : ''}>전일 대비 {delta > 0 ? '+' : ''}{won(delta)} ({signedPct(delta / previous.close_krw * 100)})</span>}
            </div>
            <p className="muted">{latest.date} 종가 기준</p>
          </>}
          {error ? <div role="alert">{error} <button type="button" onClick={() => setRetry(n => n + 1)}>다시 시도</button></div>
            : !quote ? <p role="status">시세를 불러오는 중입니다.</p>
            : !latest ? <p>수집된 일봉이 없습니다.</p> : <>
              <div className="ws-chart-head"><h2>최근 주가</h2><div className="ws-period" role="group" aria-label="차트 기간">
                {[5, 20, 60].map(n => <button type="button" key={n} aria-pressed={period === n} onClick={() => setPeriod(n)}>{n}거래일</button>)}
              </div></div>
              {prices.length > 1 ? <figure key={period}>
                <PriceChart name={name} price={prices} priceAxis cloud={null} summary={'최근 ' + prices.length + '거래일 종가와 거래량'} />
                <figcaption><Key items={[['price', '종가'], ...(prices.some(d => d.ma20 !== null) ? [['average', '20일 이동평균'] as [string, string]] : []), ['volume', '거래량']]} /></figcaption>
              </figure> : <p>일봉이 하루치만 있습니다. 두 거래일부터 추이를 표시합니다.</p>}
              <dl className="ws-values">
                <div><dt>시가</dt><dd>{won(latest.open_krw)}</dd></div><div><dt>고가</dt><dd>{won(latest.high_krw)}</dd></div>
                <div><dt>저가</dt><dd>{won(latest.low_krw)}</dd></div><div><dt>거래량</dt><dd>{latest.volume.toLocaleString('ko-KR')}주</dd></div>
              </dl>
            </>}
        </section>
        {item && <section className="card"><h2>관심종목 정보</h2><dl className="ws-values">
          <div><dt>등록가</dt><dd>{item.registered_price_krw == null ? '기록 없음' : won(item.registered_price_krw)}</dd></div>
          <div><dt>보유 상태</dt><dd>{item.held ? <a href={'#/portfolio?' + new URLSearchParams({ stock: symbol })}>보유 중</a> : '미보유'}</dd></div>
        </dl>{reportHref && <p><a href={reportHref}>최근 종목 분석 리포트</a></p>}{item.memo && <p>{item.memo}</p>}</section>}
      </div>
    </Frame>
  )
}
