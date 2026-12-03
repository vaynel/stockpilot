import { RecommendedStocks } from './RecommendedStocks'
import { useLayoutEffect, useRef } from 'react'
import { Crumb } from './workspace/Frame'
import { fills, sampleDate, sampleRealizedProfit, won } from './orders'
import { portfolioFor, profitClass, signedWon } from './portfolioData'
import { FillTable } from './FillTable'
import { orderLink } from './workspace/nav'
import { ProfitCalendar } from './ProfitCalendar'
import { useWorkspaceValues } from './workspace/state'
import { WeeklyReturnChart } from './WeeklyReturnChart'

const sampleWeek = [1, 0.75, 1.42, 1.08, 2].map((return_pct, index) => ({
  date: '2026-11-' + (23 + index),
  return_pct,
}))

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
  const { cash, equity, total } = portfolioFor('')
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
        <RecommendedStocks snapshot={{ date: sampleDate, read_at: sampleDate + 'T09:30:00+09:00', ready: true, stocks: [
          { theme_code: 'example', theme_name: '반도체', symbol: '005930', name: '삼성전자', turnover_krw: 15200000000, change_pct: 1.25 },
        ] }} />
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
