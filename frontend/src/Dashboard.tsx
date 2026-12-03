import { usePagination } from './Pagination'
import { useLayoutEffect, useRef } from 'react'
import { Crumb } from './workspace/Frame'
import { fills, sampleDate, sampleRealizedProfit, won } from './orders'
import { portfolioFor, profitClass, signedWon } from './portfolioData'
import { FillTable } from './FillTable'
import { orderLink } from './workspace/nav'
import { ProfitCalendar } from './ProfitCalendar'
import { useWorkspaceValues } from './workspace/state'
import { WeeklyReturnChart } from './WeeklyReturnChart'

const sampleWeek = [1, 0.75, 1.42, 1.08, 2].map((return_pct, i) => ({ date: '2026-11-' + (23 + i), return_pct }))

export function Dashboard({
  selected,
  restoreFocus,
  onOpen,
}: {
  selected: string
  restoreFocus: boolean
  onOpen: (date: string) => void
}) {
  const goal = useWorkspaceValues().weeklyGoal ?? '3.00'
  const { cash, equity, total, holdings } = portfolioFor('')
  const { pageRows, pager } = usePagination(holdings, stock => stock.code, '보유 종목 리스트')
  const heading = useRef<HTMLHeadingElement>(null)
  // Returning from the journal puts focus on the calendar day. Any other arrival starts at the title.
  useLayoutEffect(() => {
    if (!restoreFocus) heading.current?.focus({ preventScroll: true })
  }, [restoreFocus])
  return (
    <main className="container dashboard">
      <Crumb screen="dashboard" />
      <div className="page-head">
        <h1 ref={heading} tabIndex={-1}>
          대시보드
        </h1>
        <small>
          예시 계좌 전체 <span className="as-of">{sampleDate.replaceAll('-', '.')} 15:30 기준</span>
        </small>
      </div>
      <div className="kpi-row">
        <section className="card account-kpis" aria-label="자산 및 실현손익">
          <div className="kpi">
            <h2>총 평가자산</h2>
            <strong className="amount">₩{total.toLocaleString('ko-KR')}</strong>
            <small>
              <span>보유 종목 {won(equity)}</span> <span>현금 {won(cash)}</span>
            </small>
          </div>
          <div className="kpi">
            <h2>오늘 실현손익</h2>
            <strong className={'amount ' + profitClass(sampleRealizedProfit)}>{signedWon(sampleRealizedProfit)}</strong>
            <small>11월 27일 매도 체결 {fills.filter((fill) => fill.date === sampleDate && fill.realized !== undefined).length}건의 실현손익</small>
          </div>
        </section>
        <section className="card kpi">
          <div className="section-head">
            <h2>주간 수익률 추이</h2>
            <strong className="buy">실제 +2.00%</strong>
          </div>
          <WeeklyReturnChart days={sampleWeek} goal={Number(goal)} />
          <div className="kpi-foot">
            <small>11.23 — 11.27</small>
            <small>주초 자산 기준 목표 {goal}%</small>
          </div>
        </section>
      </div>
      <div className="dashboard-middle">
        <section className="card positions">
          <div className="section-head">
            <h2>
              보유 종목 리스트 <small>{holdings.length}종목</small>
            </h2>
            <a className="text-link" href="#/portfolio">
              포트폴리오
            </a>
          </div>
          <div className="scroll">
            <table aria-label="보유 종목 리스트">
              <thead>
                <tr>
                  {['종목', '보유 수량', '현재가', '평가금액', '수익률'].map((name) => (
                    <th scope="col" key={name}>
                      {name}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {pageRows.map((stock) => (
                  <tr
                    key={stock.code}
                    className="row-link"
                    onClick={(event) => {
                      if (!(event.target as HTMLElement).closest('a') && !getSelection()?.toString()) event.currentTarget.querySelector('a')?.click()
                    }}
                  >
                    <td>
                      <a className="text-link" href={'#/portfolio?' + new URLSearchParams({ account: '', stock: stock.code })} aria-label={stock.name + ' 보유 종목 상세'}>
                        {stock.name}
                      </a>
                    </td>
                    <td>{stock.quantity}주</td>
                    <td>{won(stock.price)}</td>
                    <td>{won(stock.value)}</td>
                    <td className={profitClass(stock.profit)}>
                      {stock.profit > 0 ? '+' : ''}
                      {((stock.profit / stock.cost) * 100).toFixed(2)}%
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {pager}
          <div className="equity-total">
            <span>평가액 합계</span>
            <strong>{won(equity)}</strong>
          </div>
        </section>
        <ProfitCalendar selected={selected} restoreFocus={restoreFocus} onOpen={onOpen} />
      </div>
      <section className="card recent">
        <div className="section-head">
          <h2>최근 체결 내역</h2>
          <div className="trade-actions">
            <a className="text-link" href="#/orders">
              주문 이력
            </a>
          </div>
        </div>
        <FillTable rows={fills.slice(0, 4)} label="최근 체결 내역" href={(fill) => orderLink('dashboard', new URLSearchParams(), fill.id)} />
      </section>
    </main>
  )
}
