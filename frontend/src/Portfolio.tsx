import { useLayoutEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { SearchField } from './SearchField'
import { QueryBar } from './QueryBar'
import { sampleDate, won } from './orders'
import { balances, portfolioDefaults, portfolioFor, profitClass, signedWon } from './portfolioData'
import type { Holding } from './portfolioData'
import { ProfitTrend } from './ProfitTrend'

function HoldingDetail({
  stock,
  start,
  end,
  children,
}: {
  stock: Holding
  start: string
  end: string
  children: ReactNode
}) {
  const rate = (stock.profit / stock.cost) * 100
  return (
    <section className="holding-detail" aria-label={stock.name + ' 보유 상세'}>
      <div className="stock-title">
        <h2>{stock.name}</h2>
        <small>
          {stock.code} / {stock.market}
        </small>
      </div>
      <dl className="metrics">
        <div>
          <dt>평가손익</dt>
          <dd className={'pnl ' + profitClass(stock.profit)}>
            {signedWon(stock.profit)}{' '}
            <small>
              {rate > 0 ? '+' : ''}
              {rate.toFixed(2)}%
            </small>
          </dd>
        </div>
        <div>
          <dt>평가금액</dt>
          <dd>{won(stock.value)}</dd>
        </div>
        <div>
          <dt>현재가</dt>
          <dd>{won(stock.price)}</dd>
        </div>
        <div>
          <dt>보유 수량</dt>
          <dd>{stock.quantity}주</dd>
        </div>
      </dl>
      {children}
      <ProfitTrend key={stock.code} holding={stock} start={start} end={end} />
      <h3>계좌별 보유 내역</h3>
      <div className="scroll">
        <table className="lots" aria-label="계좌별 보유 내역">
          <thead>
            <tr>
              {['계좌', '수량', '평균 매입가', '평가금액', '평가손익'].map((c) => (
                <th key={c} scope="col">
                  {c}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {stock.lots.map((lot) => {
              const profit = (stock.price - lot.averageCost) * lot.quantity
              return (
                <tr key={lot.account}>
                  <td>
                    {lot.account} <small>•• {balances.find((b) => b.account === lot.account)?.suffix}</small>
                  </td>
                  <td>{lot.quantity}주</td>
                  <td>{won(lot.averageCost)}</td>
                  <td>{won(stock.price * lot.quantity)}</td>
                  <td className={profitClass(profit)}>{signedWon(profit)}</td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </section>
  )
}

const scopeKey = 'stockpilot:demo:portfolio-account'

function validScope(value: string | null): value is string {
  return value === '' || balances.some((balance) => balance.account === value)
}

function lastScope() {
  try {
    const saved = localStorage.getItem(scopeKey)
    if (validScope(saved)) return saved
  } catch {
    /* The selection still works for this visit. */
  }
  return balances[0].account
}

export function Portfolio({ route }: { route: string }) {
  const [query, setQuery] = useState('')
  const [active, setActive] = useState(portfolioDefaults)
  const lastOpened = useRef<string | null>(null)
  const detailTitle = useRef<HTMLHeadingElement>(null)
  const params = new URLSearchParams(route.split('?')[1])
  const code = params.get('stock')
  const [remembered, setRemembered] = useState(lastScope)
  const linked = params.get('account')
  const scope = validScope(linked) ? linked : remembered

  function remember(value: string) {
    setRemembered(value)
    try {
      localStorage.setItem(scopeKey, value)
    } catch {
      /* Keep the in-memory selection. */
    }
  }
  function switchScope(value: string) {
    remember(value)
    if (linked !== null) {
      const params = new URLSearchParams(route.split('?')[1])
      params.set('account', value)
      location.replace('#/portfolio?' + params)
    }
  }
  useLayoutEffect(() => {
    if (validScope(linked)) remember(linked)
  }, [linked])
  useLayoutEffect(() => {
    if (!route) {
      lastOpened.current = null
    } else if (code) {
      lastOpened.current = code
      detailTitle.current?.focus()
    } else if (lastOpened.current) {
      document.getElementById('holding-' + lastOpened.current)?.focus()
      lastOpened.current = null
    }
  }, [route, code])
  const { holdings, equity, cash, total } = portfolioFor(scope)
  const term = query.trim().toLowerCase()
  const visible = holdings.filter((h) => h.name.toLowerCase().includes(term) || h.code.startsWith(term))
  const stock = holdings.find((h) => h.code === code)
  const listUrl = '#/portfolio?' + new URLSearchParams({ account: scope })
  const pnl = holdings.reduce((sum, h) => sum + h.profit, 0)
  return (
    <main className="container">
      <div className="page-head">
        <div className="portfolio-heading">
          <h1 tabIndex={-1} ref={detailTitle}>
            {code ? '보유 종목 상세' : '포트폴리오'}
          </h1>
          <select
            aria-label="포트폴리오 계좌"
            value={scope}
            onChange={(event) => switchScope(event.target.value)}
          >
            {balances.map((balance) => (
              <option key={balance.account} value={balance.account}>
                {balance.account} •• {balance.suffix}
              </option>
            ))}
            <option value="">전체 계좌</option>
          </select>
        </div>
        <small>예시 데이터 기준일 {sampleDate.replaceAll('-', '.')} 장 마감</small>
      </div>
      {code ? (
        <section className="card portfolio-card">
          <a href={listUrl}>보유 종목 목록으로</a>
          {stock ? (
            <>
              <HoldingDetail stock={stock} start={active.start} end={active.end}>
                <QueryBar
                  title="손익 추이 조회 기간"
                  initial={portfolioDefaults}
                  active={active}
                  onApply={setActive}
                  maxDate={sampleDate}
                />
              </HoldingDetail>
            </>
          ) : (
            <p className="empty">선택한 계좌에 해당 종목의 보유 내역이 없습니다.</p>
          )}
        </section>
      ) : (
        <>
          <section className="card portfolio-overview" aria-label="계좌 자산 요약">
            <div>
              <h2>{scope || '전체 계좌'} 평가자산</h2>
              <strong className="asset-total">{won(total)}</strong>
            </div>
            <dl>
              {[
                ['보유 주식', won(equity)],
                ['현금', won(cash)],
                ['평가손익', signedWon(pnl)],
              ].map(([label, value]) => (
                <div key={label}>
                  <dt>{label}</dt>
                  <dd className={label === '평가손익' ? profitClass(pnl) : ''}>{value}</dd>
                </div>
              ))}
            </dl>
          </section>
          <section className="card portfolio-card">
            <div className="section-head holdings-tools">
              <h2>
                보유 종목 <span role="status">{visible.length}개</span>
              </h2>
              <SearchField value={query} onSearch={setQuery} />
            </div>
            <div className="scroll">
              <table className="holdings-grid" aria-label="보유 종목">
                <thead>
                  <tr>
                    {['종목', '보유 수량', '현재가', '평가금액', '평가손익', '수익률', '자산 비중'].map(
                      (label) => (
                        <th key={label} scope="col">
                          {label}
                        </th>
                      ),
                    )}
                  </tr>
                </thead>
                <tbody>
                  {visible.map((h) => (
                    <tr key={h.code}>
                      <th scope="row">
                        <a id={'holding-' + h.code} href={listUrl + '&stock=' + h.code}>
                          {h.name}
                        </a>
                        <small>{h.code}</small>
                      </th>
                      <td>{h.quantity}주</td>
                      <td>{won(h.price)}</td>
                      <td>{won(h.value)}</td>
                      <td className={profitClass(h.profit)}>{signedWon(h.profit)}</td>
                      <td className={profitClass(h.profit)}>
                        {h.profit > 0 ? '+' : ''}
                        {((h.profit / h.cost) * 100).toFixed(2)}%
                      </td>
                      <td>{((h.value / total) * 100).toFixed(1)}%</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {!visible.length && <p className="empty">검색 조건에 맞는 보유 종목이 없습니다.</p>}
          </section>
        </>
      )}
    </main>
  )
}
