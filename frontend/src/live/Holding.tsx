import { useEffect, useState } from 'react'
import { won } from '../orders'
import { profitClass, signedWon } from '../portfolioData'
import { ProfitHistory } from '../ProfitTrend'
import { DataTable } from '../strategy/Table'
import { api, explain, todayKst } from './api'
import type { AccountDetail, Position } from './api'
import { PricePeriod, type TradingPeriod } from './PricePeriod'
import './holding-detail.css'
import { StockState } from './StockState'
import { HoldingGuard, type GuardRecord } from './HoldingGuard'
import { HoldingPrices, type PriceHistory, type ChartLayer } from './HoldingPrices'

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
const daysAgo = (days: number) => new Date(Date.now() + 9 * 3_600_000 - days * 86_400_000).toISOString().slice(0, 10)

// One holding: what it is worth now, how its profit moved day by day, and which accounts hold it.
export function Holding({ symbol, position, accounts, scope }: { symbol: string; position: Position | undefined; accounts: AccountDetail[]; scope: string }) {
  const [guards, setGuards] = useState<GuardRecord[]>([])
  const [history, setHistory] = useState<History | null>(null)
  const [error, setError] = useState('')
  const [period, setPeriod] = useState<TradingPeriod>()
  const [hidden, setHidden] = useState<ChartLayer[]>([])
  const [reload, setReload] = useState(0)
  const active = period ?? { start: daysAgo(91), end: todayKst() }
  useEffect(() => {
    let current = true
    setHistory(null)
    setError('')
    const params = new URLSearchParams(period)
    if (scope) params.append('account_ids', scope)
    api<History>('GET', '/positions/' + encodeURIComponent(symbol) + '/history?' + params).then(
      result => { if (current) setHistory(result) },
      reason => { if (current) setError(explain(reason)) },
    )
    return () => { current = false }
  }, [symbol, scope, period, reload])
  if (!period && history && !position && !history.first_date && !history.days.length && !history.buys?.length)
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
  const accountGuards = guards.filter(g => accounts.some(a => a.account_id === g.account_id))
  const name = position?.name ?? history?.name ?? symbol
  const profit = position ? Number(position.valuation_pnl_krw) : 0
  const paid = position ? Number(position.value_krw) - profit : 0
  const visibleDays = (history?.days ?? []).filter(d => d.date >= active.start && d.date <= active.end)
  const profits = visibleDays.map(d => ({ date: d.date, profit: Math.round(d.valuation_pnl_krw) }))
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
            <dt>현재가</dt>
            <dd>{won(Number(position.price_krw))}</dd>
          </div>
          <div>
            <dt>보유 수량</dt>
            <dd>{position.position_qty.toLocaleString('ko-KR')}주</dd>
          </div>
        </dl>
      ) : (
        <p className="muted">지금은 보유하지 않은 종목입니다. 아래는 보유했던 기간의 기록입니다.</p>
      )}
      {error && <PricePeriod initial={active} onApply={setPeriod} />}
      {error && <p role="alert">{error}</p>}
      {!history && !error && <p role="status">시세를 불러오는 중입니다.</p>}
      {history && <>
        <HoldingPrices key={symbol + scope + active.start + active.end} onApplyPeriod={setPeriod} history={history} profits={profits} start={active.start} end={active.end}
          hidden={hidden} toggle={layer => setHidden(prev => prev.includes(layer) ? prev.filter(item => item !== layer) : [...prev, layer])}
          guards={active.end >= todayKst() ? accountGuards : []}
          average={active.end === todayKst() ? Number(position?.avg_price_krw ?? 0) : 0} />
        {visibleDays.length > 0
          ? <ProfitHistory points={profits} name={name} />
          : <p className="muted">이 기간에 일별 평가손익 기록이 없습니다.</p>}
      </>}
      {lots.length > 0 && (
        <>
          <details className="hd-disclosure">
            <summary>계좌별 보유 내역 <small>{lots.length}개 계좌</small></summary>
            {position && <dl className="hd-costs">
              <div>
                <dt>평가금액</dt>
                <dd>{won(Math.round(Number(position.value_krw)))}</dd>
              </div>
              <div>
                <dt>평균 매입가</dt>
                <dd>{won(Math.round(Number(position.avg_price_krw)))}</dd>
              </div>
              <div>
                <dt>보유분 매입금액</dt>
                <dd>{won(Math.round(Number(position.avg_price_krw) * position.position_qty))}</dd>
              </div>
            </dl>}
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
          </details>
          <details className="hd-disclosure">
            <summary>수익 보전 설정 {accountGuards.length > 0 && <small>감시 중 {accountGuards.length}개 계좌</small>}</summary>
            <HoldingGuard symbol={symbol} lots={lots} guards={guards} setGuards={setGuards} onChanged={() => setReload((n) => n + 1)} />
          </details>
        </>
      )}
      <div className="work-actions">
        <a href={'#/orders?' + new URLSearchParams({ q: symbol, start: history?.first_date ?? daysAgo(180), end: todayKst(), ...(scope && accounts[0] ? { account: accounts[0].account_alias } : {}) })}>이 종목의 체결</a>
      </div>
    </section>
  )
}
