import { useEffect, useState } from 'react'
import { won } from '../orders'
import { profitClass, signedWon } from '../portfolioData'
import type { Holding as TrendHolding } from '../portfolioData'
import { ProfitTrend } from '../ProfitTrend'
import { DataTable } from '../strategy/Table'
import { api, explain, todayKst } from './api'
import type { AccountDetail, Position } from './api'
import { StockState } from './StockState'
import { HoldingPrices, type PriceHistory } from './HoldingPrices'

interface History extends PriceHistory {
  symbol: string
  name: string
  market: string | null
  trading_status?: 'normal' | 'halted' | 'delisted'
  is_managed?: boolean
  caution?: string | null
  first_date: string | null
  last_date: string | null
  days: { date: string; position_qty: number; value_krw: number; valuation_pnl_krw: number; close_price_krw: number }[]
}
const periods = [
  ['1개월', 30],
  ['3개월', 91],
  ['전체', 0],
] as const
const daysAgo = (days: number) => new Date(Date.now() + 9 * 3_600_000 - days * 86_400_000).toISOString().slice(0, 10)

// One holding: what it is worth now, how its profit moved day by day, and which accounts hold it.
export function Holding({ symbol, position, accounts, scope }: { symbol: string; position: Position | undefined; accounts: AccountDetail[]; scope: string }) {
  const [history, setHistory] = useState<History | null>(null)
  const [error, setError] = useState('')
  const [period, setPeriod] = useState<number>(91)
  useEffect(() => {
    let current = true
    setHistory(null)
    setError('')
    const params = new URLSearchParams()
    if (scope) params.append('account_ids', scope)
    api<History>('GET', '/positions/' + encodeURIComponent(symbol) + '/history?' + params).then(
      result => { if (current) setHistory(result) },
      reason => { if (current) setError(explain(reason)) },
    )
    return () => { current = false }
  }, [symbol, scope])
  if (history && !position && !history.days.length && !history.buys?.length)
    return (
      <section className="card">
        <div className="empty-state">
          <p>찾을 수 없는 종목입니다. 보유한 적이 없거나 종목 코드가 바뀌었습니다.</p>
          <a className="button-link" href="#/portfolio">
            포트폴리오
          </a>
        </div>
      </section>
    )
  const lots = accounts.flatMap((a) => a.positions.filter((p) => p.symbol === symbol).map((p) => ({ account: a, p })))
  const name = position?.name ?? history?.name ?? symbol
  const profit = position ? Number(position.valuation_pnl_krw) : 0
  const paid = position ? Number(position.value_krw) - profit : 0
  // The period never starts before the first recorded day, so the heading shows the days that are really drawn.
  const first = history?.first_date ?? ''
  const cutoff = period ? daysAgo(period) : ''
  const start = cutoff > first ? cutoff : first
  const trend = { name, trend: (history?.days ?? []).map((d) => ({ date: d.date, profit: Math.round(d.valuation_pnl_krw) })) } as TrendHolding
  return (
    <section className="card portfolio-card holding-detail" aria-label={name + ' 보유 상세'}>
      <div className="stock-title">
        <h2>{name}</h2>
        <small>
          {symbol}
          {history?.market ? ' / ' + history.market : ''}
        </small>
        {history && <StockState stock={history} all />}
      </div>
      {position ? (
        <dl className="metrics">
          <div>
            <dt>평가손익</dt>
            <dd className={'pnl ' + profitClass(profit)}>
              {signedWon(Math.round(profit))} {paid > 0 && <small>{(profit > 0 ? '+' : '') + ((profit / paid) * 100).toFixed(2)}%</small>}
            </dd>
          </div>
          <div>
            <dt>평가금액</dt>
            <dd>{won(Math.round(Number(position.value_krw)))}</dd>
          </div>
          <div>
            <dt>현재가</dt>
            <dd>{won(Number(position.price_krw))}</dd>
          </div>
          <div>
            <dt>평균 매입가</dt>
            <dd>{won(Math.round(Number(position.avg_price_krw)))}</dd>
          </div>
          <div>
            <dt>보유분 매입금액</dt>
            <dd>{won(Math.round(Number(position.avg_price_krw) * position.position_qty))}</dd>
          </div>
          <div>
            <dt>보유 수량</dt>
            <dd>{position.position_qty.toLocaleString('ko-KR')}주</dd>
          </div>
        </dl>
      ) : (
        <p className="muted">지금은 보유하지 않은 종목입니다. 아래는 보유했던 기간의 기록입니다.</p>
      )}
      {error && <p role="alert">{error}</p>}
      {history && (history.days.length > 0 || !!history.prices?.length || !!history.buys?.length || !!position) && (
        <>
          <div className="choice-row period-choice" role="group" aria-label="추이 기간">
            {periods.map(([label, days]) => (
              <button type="button" key={label} className="small" aria-pressed={period === days} onClick={() => setPeriod(days)}>
                {label}
              </button>
            ))}
          </div>
          <HoldingPrices history={history} start={cutoff} average={Number(position?.avg_price_krw ?? 0)} />
          {history.days.length > 0 && <ProfitTrend holding={trend} start={start} end={history.last_date ?? todayKst()} />}
        </>
      )}
      {history && !history.days.length && <p className="muted">이 종목의 일별 평가손익 기록이 아직 없습니다.</p>}
      {lots.length > 0 && (
        <>
          <h3>계좌별 보유 내역</h3>
          <DataTable
            compact
            grid
            label="계좌별 보유 내역"
            columns={[{ label: '계좌' }, { label: '수량', numeric: true }, { label: '평균 매입가', numeric: true, detail: true }, { label: '평가금액', numeric: true }, { label: '평가손익', numeric: true }]}
            rows={lots.map(({ account, p }) => ({
              key: account.account_id,
              cells: [account.account_alias, p.position_qty.toLocaleString('ko-KR') + '주', won(Math.round(Number(p.avg_price_krw))), won(Math.round(Number(p.value_krw))), <span className={profitClass(Number(p.valuation_pnl_krw))}>{signedWon(Math.round(Number(p.valuation_pnl_krw)))}</span>],
            }))}
          />
        </>
      )}
      <div className="work-actions">
        <a href={'#/orders?' + new URLSearchParams({ q: symbol, start: history?.first_date ?? daysAgo(180), end: todayKst(), ...(scope && accounts[0] ? { account: accounts[0].account_alias } : {}) })}>이 종목의 체결</a>
      </div>
    </section>
  )
}
