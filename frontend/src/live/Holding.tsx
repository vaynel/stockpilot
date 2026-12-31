import { useEffect, useState } from 'react'
import { won } from '../orders'
import { profitClass, signedWon } from '../portfolioData'
import { Tabs } from '../workspace/Tabs'
import { useHoldingCloseStops } from './useHoldingCloseStops'
import { HoldingAutoSell } from './HoldingAutoSell'
import { HoldingPaperStop } from './HoldingPaperStop'
import { HoldingFills } from './HoldingFills'
import { DataTable } from '../strategy/Table'
import { api, explain, stamp, todayKst } from './api'
import type { AccountDetail, Position } from './api'
import { PricePeriod, type TradingPeriod } from './PricePeriod'
import { HelpTip } from './HelpTip'
import { signedWhole } from './TradeMoney'
import './holding-detail.css'
import { StockState } from './StockState'
import type { GuardRecord } from './HoldingGuard'
import { HoldingPrices, type Held, type PriceHistory } from './HoldingPrices'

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
const percent = (value: number) => (value > 0 ? '+' : '') + value.toFixed(2) + '%'
const daysAgo = (days: number) => new Date(Date.now() + 9 * 3_600_000 - days * 86_400_000).toISOString().slice(0, 10)
const shifted = (date: string, days: number) => new Date(Date.parse(date) + days * 86_400_000).toISOString().slice(0, 10)

// The period the chart opens on: the holding and some days around it, more for a longer holding.
function periodOf(held: Held): TradingPeriod {
  const today = todayKst()
  const around = Math.min(45, Math.max(14, Math.round((Date.parse(held.until ?? today) - Date.parse(held.since)) / 86_400_000 / 4)))
  const end = held.until ? shifted(held.until, around) : today
  return { start: shifted(held.since, -around), end: end < today ? end : today }
}

// One holding: what it is worth now, how its profit moved day by day, and which accounts hold it.
export function Holding({ symbol, position, accounts, scope, asOf }: { symbol: string; position: Position | undefined; accounts: AccountDetail[]; scope: string; asOf: string | null }) {
  const stops = useHoldingCloseStops(symbol, accounts)
  const [sellAccountId, selectSellAccount] = useState('')
  const [guards, setGuards] = useState<GuardRecord[]>([])
  const [history, setHistory] = useState<History | null>(null)
  const [error, setError] = useState('')
  const [period, setPeriod] = useState<TradingPeriod>()
  const [tab, setTab] = useState('체결 내역')
  const [loadedPeriod, setLoadedPeriod] = useState<TradingPeriod>()
  const [loading, setLoading] = useState(true)
  const [reload, setReload] = useState(0)
  // The fills can disagree with the balance when shares came from before the account was connected. Then no holding is claimed.
  const held = history?.held && !history.held.until === !!position ? history.held : null
  const active = loadedPeriod ?? (held ? periodOf(held) : { start: daysAgo(91), end: todayKst() })
  useEffect(() => {
    let current = true
    setLoading(true)
    setError('')
    const params = new URLSearchParams(period)
    if (scope) params.append('account_ids', scope)
    api<History>('GET', '/positions/' + encodeURIComponent(symbol) + '/history?' + params).then(
      result => {
        if (!current) return
        setHistory(result)
        setLoadedPeriod(period)
        setLoading(false)
      },
      reason => {
        if (!current) return
        setError(explain(reason))
        setLoading(false)
      },
    )
    return () => { current = false }
  }, [symbol, scope, period, reload])
  if (!loadedPeriod && history && !position && !history.first_date && !history.days.length && !history.buys?.length)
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
  const sellAccounts = accounts.filter(a => lots.some(lot => lot.account === a) || stops.readings[a.account_id]?.rule?.enabled || stops.readings[a.account_id]?.error)
  const sellAccount = sellAccounts.find(a => a.account_id === sellAccountId) ?? lots[0]?.account ?? sellAccounts[0]
  const accountGuards = guards.filter(g => accounts.some(a => a.account_id === g.account_id))
  const ordersQuery = new URLSearchParams({ q: symbol, start: history?.first_date ?? daysAgo(180), end: todayKst() })
  if (scope && accounts[0]) ordersQuery.set('account', accounts[0].account_alias)
  const name = position?.name ?? history?.name ?? symbol
  const profit = position ? Number(position.valuation_pnl_krw) : 0
  const paid = position ? Number(position.value_krw) - profit : 0
  const visibleDays = (history?.days ?? []).filter(d => d.date >= active.start && d.date <= active.end)
  const whole = history?.profit
  const traded = whole?.total_krw != null && whole.realized_krw !== null
  const views = ['체결 내역', '일별 손익', '계좌별 보유', '손절 모의운용']
  const profits = visibleDays.map(d => ({ date: d.date, profit: Math.round(d.valuation_pnl_krw) }))
  return (
    <section className="card portfolio-card holding-detail" aria-label={name + ' 보유 상세'}>
      <div className="stock-title">
        <h2>{name}</h2>
        {history?.market && <small>{history.market}</small>}
        {history && <StockState stock={history} all />}
        {asOf && <small className="hd-asof">잔고 기준 {stamp(asOf)}</small>}
      </div>
      {/* Did this stock make money, and what does it trade at now: the two figures read first, side by side. */}
      {(traded || position) && (
        <dl className="hd-lead">
          <div>
            <dt>
              {traded ? '이 종목 총손익' : '평가손익'}
              {traded && (
                <HelpTip about="이 종목 총손익">
                  {position ? '지금까지 판 손익에 지금 보유분의 평가손익을 더한 금액입니다.' : '지금까지 판 손익을 더한 금액입니다.'}{' '}
                  {whole!.after_costs ? '판 손익은 수수료와 세금을 뺀 값입니다.' : '판 손익은 수수료와 세금을 빼기 전 값입니다.'}
                  {!!whole!.trades && ' 사고판 매매는 ' + whole!.trades + '번입니다.'}
                </HelpTip>
              )}
            </dt>
            {traded
              ? <dd className={profitClass(Math.round(whole!.total_krw!))}>{signedWhole(whole!.total_krw!)} {whole!.return_pct !== null && <small>{percent(whole!.return_pct)}</small>}</dd>
              : <dd className={profitClass(profit)}>{signedWhole(profit)} {paid > 0 && <small>{percent((profit / paid) * 100)}</small>}</dd>}
            {traded && whole!.left_out_qty > 0 && <dd className="hd-note">손익 기록이 없는 {whole!.left_out_qty.toLocaleString('ko-KR')}주는 제외</dd>}
          </div>
          {position && (
            <div>
              <dt>현재가</dt>
              <dd>{won(Number(position.price_krw))}</dd>
            </div>
          )}
        </dl>
      )}
      {position ? (
        <dl className="hd-facts">
          <div>
            <dt>평균 매입가</dt>
            <dd>{won(Math.round(Number(position.avg_price_krw)))}</dd>
          </div>
          <div>
            <dt>보유 수량</dt>
            <dd>{position.position_qty.toLocaleString('ko-KR')}주</dd>
          </div>
          {traded && (
            <>
              <div>
                <dt>보유분 평가손익</dt>
                <dd className={profitClass(profit)}>{signedWhole(profit)} {paid > 0 && <small>{percent((profit / paid) * 100)}</small>}</dd>
              </div>
              <div>
                <dt>실현손익</dt>
                <dd className={profitClass(Math.round(whole!.realized_krw!))}>{signedWhole(whole!.realized_krw!)}</dd>
              </div>
            </>
          )}
        </dl>
      ) : (
        <p className="muted">지금은 보유하지 않은 종목입니다. 아래는 보유했던 기간의 기록입니다.</p>
      )}
      <div className={'hd-overview' + (sellAccount ? '' : ' chart-only')}>
        <div className="hd-chart-column">
          {error && <><p role="alert">{error}</p><PricePeriod initial={period ?? active} onApply={setPeriod} /></>}
          {loading && <p role="status">시세를 불러오는 중입니다.</p>}
          {history && <HoldingPrices held={held} price={Number(position?.price_krw ?? 0)} onApplyPeriod={setPeriod} history={history} profits={profits} start={active.start} end={active.end}
            defaultPeriod={!loadedPeriod} guards={active.end >= todayKst() ? accountGuards : []}
            average={active.end === todayKst() ? Number(position?.avg_price_krw ?? 0) : 0} />}
        </div>
        {sellAccount && <HoldingAutoSell key={sellAccount.account_id} symbol={symbol} account={sellAccount} accounts={sellAccounts}
          selectAccount={selectSellAccount} position={lots.find(lot => lot.account === sellAccount)?.p}
          stop={stops.readings[sellAccount.account_id]} retryStop={stops.retry} saveStop={rule => stops.saved(sellAccount.account_id, rule)}
          guards={guards} setGuards={setGuards} onChanged={() => setReload(n => n + 1)} />}
      </div>
      <section className="hd-records" aria-label="내역">
        <h3>내역</h3>
        <Tabs label="내역 보기" views={views.map(label => ({ label, selected: label === tab, select: () => setTab(label) }))} />
        {tab === '손절 모의운용' && <HoldingPaperStop symbol={symbol} scope={scope} />}
        {tab === '체결 내역' && <>
          {(history || error) && <HoldingFills symbol={symbol} scope={scope} start={active.start} end={active.end} />}
          <a className="hd-orders-link" href={'#/orders?' + ordersQuery}>이 종목의 체결 전체 보기 <span aria-hidden="true">→</span></a>
        </>}
        {tab === '일별 손익' && (visibleDays.length ? <DataTable compact grid label={name + ' 일별 손익 내역'}
          columns={[{ label: '날짜' }, { label: '잔고 기준가', numeric: true }, { label: '평가손익', numeric: true }]}
          rows={visibleDays.slice().reverse().map(d => ({ key: d.date, cells: [d.date, d.close_price_krw > 0 ? won(Number(d.close_price_krw)) : '기록 없음',
            <span className={profitClass(Number(d.valuation_pnl_krw))}>{signedWon(Math.round(d.valuation_pnl_krw))}</span>] }))}/>
          : <p className="muted">{loading ? '기록을 불러오는 중입니다.' : error ? '일별 손익을 조회할 수 없습니다.' : '이 기간에 일별 평가손익 기록이 없습니다.'}</p>)}
        {tab === '계좌별 보유' && (lots.length ? <>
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
        </> : <p className="muted">현재 이 종목을 보유한 계좌가 없습니다.</p>)}
      </section>
    </section>
  )
}
