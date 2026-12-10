import { useEffect, useState } from 'react'
import { won } from '../orders'
import { Frame } from '../workspace/Frame'
import { PricePeriod, type TradingPeriod } from './PricePeriod'
import { api, explain, kst, todayKst } from './api'
import type { ReportRow } from './Reports'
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
  previous_close_krw?: number | null
}

export function WatchStock({ symbol, params, item, report, onMakeReport }: {
  symbol: string
  params: URLSearchParams
  // The newest stock report of this stock, and how to ask for a new one. The answer is null when it was asked.
  report?: ReportRow & { href: string }
  onMakeReport: () => Promise<string | null>
  item?: { name: string; held: boolean; registered_price_krw: number | null; memo: string | null }
}) {
  const [quote, setQuote] = useState<Quote>()
  const [error, setError] = useState('')
  const [retry, setRetry] = useState(0)
  const [period, setPeriod] = useState<TradingPeriod>()
  const [asking, setAsking] = useState(false)
  const [refused, setRefused] = useState('')
  async function analyse() {
    setAsking(true)
    setRefused('')
    const failed = await onMakeReport()
    if (failed) (setRefused(failed), setAsking(false))
  }
  useEffect(() => {
    let active = true
    setError('')
    setQuote(undefined)
    api<Quote>('GET', '/stocks/' + encodeURIComponent(symbol) + '/daily-prices' + (period ? '?' + new URLSearchParams(period) : '')).then(
      (data) => { if (active) setQuote(data) },
      (reason) => { if (active) setError(explain(reason)) },
    )
    return () => { active = false }
  }, [symbol, retry, period])
  const group = params.get('group')
  const days = quote?.days ?? []
  const latest = days.at(-1)
  const previous = quote?.previous_close_krw ?? days.at(-2)?.close_krw
  const prices = period ? days : days.slice(-20)
  const active = period ?? { start: prices[0]?.date ?? todayKst(), end: latest?.date ?? todayKst() }
  const name = quote?.name ?? item?.name ?? symbol
  const delta = latest && previous ? latest.close_krw - previous : null
  return (
    <Frame screen="watch" title={name} params={params} caption="">
      <div className="ws-detail">
        <a className="ws-back" href={group ? '#/watch?' + new URLSearchParams({ group }) : '#/watch'} >← 관심종목으로</a>
        {/* The analysis comes before the chart: it is the action of this screen, and a phone reaches it without scrolling. */}
        <section className="card ws-ai" aria-labelledby="ws-ai-title">
          <div className="ws-ai-head">
            <h2 id="ws-ai-title">AI 종목 분석</h2>
            <button type="button" className="primary" onClick={analyse} disabled={asking || report?.status === 'writing'}>
              {asking ? '요청하는 중' : report ? '다시 분석하기' : '분석하기'}
            </button>
          </div>
          {report ? (
            <p>
              <a className="text-link" href={report.href}>
                {report.status === 'writing' ? '분석을 쓰는 중입니다. 리포트 보기' : kst(report.created_at).date.replaceAll('-', '.') + ' 분석 리포트 열기'}
              </a>
            </p>
          ) : (
            <p className="muted">시세, 수급, 재무, 공시를 읽어 판단과 근거를 리포트로 씁니다. 20초쯤 걸립니다.</p>
          )}
          {refused && <p className="field-error" role="alert">{refused}</p>}
        </section>
        <section className="card ws-price" aria-label="종목 시세">
          <div className="ws-meta">{[quote?.market, symbol].filter(Boolean).join(' / ')} {quote && <StockState stock={quote} all />}</div>
          {latest && <>
            <div className="ws-close"><strong>{won(latest.close_krw)}</strong>
              {delta !== null && previous && previous > 0 && <span className={delta > 0 ? 'buy' : delta < 0 ? 'sell' : ''}>전일 대비 {delta > 0 ? '+' : ''}{won(delta)} ({signedPct(delta / previous * 100)})</span>}
            </div>
            <p className="muted">{latest.date} 종가 기준</p>
          </>}
          <div className="ws-chart-head"><h2>최근 주가</h2>
            {(quote || period) && <PricePeriod key={active.start + active.end} initial={active} onApply={setPeriod} />}
          </div>
          {error ? <div role="alert">{error} <button type="button" onClick={() => setRetry(n => n + 1)}>다시 시도</button></div>
            : !quote ? <p role="status">시세를 불러오는 중입니다.</p>
            : !latest ? <p>이 기간에 수집된 일봉이 없습니다.</p> : <>
              {prices.length > 1 ? <figure key={active.start + active.end}>
                <PriceChart name={name} price={prices} priceAxis cloud={null} summary={prices.length + '거래일 종가와 거래량'} />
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
        </dl>{item.memo && <p>{item.memo}</p>}</section>}
      </div>
    </Frame>
  )
}
