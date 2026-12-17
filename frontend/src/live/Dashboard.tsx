import { RecommendedStocks, type RecommendationSnapshot } from '../RecommendedStocks'
import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import type { KeyboardEvent } from 'react'
import { Crumb } from '../workspace/Frame'
import { WeeklyReturnChart } from '../WeeklyReturnChart'
import { FillTable } from '../FillTable'
import { won } from '../orders'
import { profitClass, signedWon } from '../portfolioData'
import { api, explain, tableFill } from './api'
import type { FillRow } from './api'
import { Icon } from './icons'

interface Day {
  date: string
  realized_pnl_krw: string | null
  sell_count: number
  fill_count: number
  journal: 'saved' | 'draft' | null
}
interface Theme {
  theme_code: string
  name: string
  // The median change of the theme's stocks at 09:30.
  change_pct: string
  // Money traded in the theme's stocks from 09:00 to 09:30, and how many times its usual half hour that is.
  turnover_krw: string
  times: number
  stock_count: number
  rising_count: number
  main_stocks: string
}
// 614,866,000,000 becomes 6,149억.
const eok = (krw: string) => Math.round(Number(krw) / 1e8).toLocaleString('ko-KR') + '억'
interface Board {
  today: string
  has_accounts: boolean
  has_connected: boolean
  as_of: string | null
  equity_krw: string | null
  cash_krw: string | null
  stock_value_krw: string | null
  recommendations?: RecommendationSnapshot
  // The themes that led each day of the month, at most three a day.
  themes?: { date: string; themes: Theme[] }[]
  today_realized_pnl_krw: string
  today_sell_count: number
  week: { start: string; base_equity_krw: string | null; days: { date: string; equity_krw: string; return_pct: number | null; net_transfer_krw?: string; profit_krw?: string | null }[]; goal_pct?: number | null }
  month: string
  days: Day[]
  first_month: string
  recent_fills: FillRow[]
}
const weekdays = ['일요일', '월요일', '화요일', '수요일', '목요일', '금요일', '토요일']
const short = (date: string) => Number(date.slice(5, 7)) + '.' + date.slice(8)
const money = (value: string | null) => (value === null ? '미확인' : won(Math.round(Number(value))))

// A month of realized profit. A day opens the fills of that day.
function Calendar({ board, month, onMonth }: { board: Board; month: string; onMonth: (month: string) => void }) {
  const today = board.today
  const grid = useRef<HTMLTableElement>(null)
  const moved = useRef(false)
  const [active, setActive] = useState(today)
  const first = new Date(month + '-01T00:00:00Z')
  const year = first.getUTCFullYear()
  const index = first.getUTCMonth()
  const count = new Date(Date.UTC(year, index + 1, 0)).getUTCDate()
  const dates = Array.from({ length: count }, (_, i) => month + '-' + String(i + 1).padStart(2, '0'))
  const open = dates.filter((date) => date <= today)
  const stop = open.includes(active) ? active : open.at(-1)
  const byDate = new Map(board.month === month ? board.days.map((d) => [d.date, d]) : [])
  const shift = (delta: number) => {
    const next = new Date(Date.UTC(year, index + delta, 1)).toISOString().slice(0, 7)
    if (next >= board.first_month && next <= today.slice(0, 7)) onMonth(next)
  }
  useLayoutEffect(() => {
    if (!moved.current) return
    moved.current = false
    grid.current?.querySelector<HTMLElement>('[tabindex="0"]')?.focus()
  }, [active])
  function move(event: KeyboardEvent, date: string) {
    const step = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 }[event.key]
    const at = open.indexOf(date)
    const next = event.key === 'Home' ? 0 : event.key === 'End' ? open.length - 1 : step ? at + step : -1
    if (next < 0 || next >= open.length) return
    event.preventDefault()
    moved.current = true
    setActive(open[next])
  }
  const cells: (string | null)[] = [...Array(first.getUTCDay()).fill(null), ...dates]
  while (cells.length % 7) cells.push(null)
  // The theme under a day is hidden at 620px and narrower (live.css), so the line that explains it follows the same width.
  const themeShown = useWide('(min-width: 621px)')
  const themesOf = new Map((board.themes ?? []).map((d) => [d.date, d.themes]))
  const total = [...byDate.values()].reduce((sum, d) => sum + Number(d.realized_pnl_krw ?? 0), 0)
  return (
    <section className="card calendar-card live-calendar" aria-labelledby="calendar-title">
      <div className="section-head">
        <h2 id="calendar-title">월별 실현손익 캘린더</h2>
        <div className="month-nav">
          <button type="button" className="icon-button" aria-label="이전 달" title="이전 달" disabled={month <= board.first_month} onClick={() => shift(-1)}>
            <Icon name="prev" />
          </button>
          <span aria-live="polite">
            {year}년 {index + 1}월
          </span>
          <button type="button" className="icon-button" aria-label="다음 달" title="다음 달" disabled={month >= today.slice(0, 7)} onClick={() => shift(1)}>
            <Icon name="next" />
          </button>
        </div>
      </div>
      <div className="calendar-entry">
        <p id="calendar-help" role="status">
          {index + 1}월 실현손익 <strong className={profitClass(total)}>{signedWon(Math.round(total))}</strong>
        </p>
      </div>
      <table className="calendar-grid" ref={grid} aria-labelledby="calendar-title" aria-describedby="calendar-help">
        <thead>
          <tr>
            {weekdays.map((day) => (
              <th scope="col" key={day} abbr={day}>
                {day[0]}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {Array.from({ length: cells.length / 7 }, (_, week) => (
            <tr key={week}>
              {cells.slice(week * 7, week * 7 + 7).map((date, i) => {
                if (!date) return <td key={i} />
                const day = byDate.get(date)
                const led = themesOf.get(date) ?? []
                const profit = day?.realized_pnl_krw == null ? undefined : Math.round(Number(day.realized_pnl_krw))
                const size = Math.abs(profit ?? 0)
                const compact = profit === undefined ? '' : (profit > 0 ? '+' : profit < 0 ? '-' : '') + (size >= 10000 ? Math.round(size / 10000).toLocaleString('ko-KR') + '만' : size >= 1000 ? Math.round(size / 1000) + '천' : String(size))
                const content = (
                  <>
                    <span className="day-number">{Number(date.slice(8))}</span>
                    {/* The slots of a day are always there, so every cell is as tall as the others and its number, amount and theme sit on the same lines. */}
                    <small className={'day-value ' + (profit !== undefined ? profitClass(profit) : '')}>
                      {profit !== undefined ? (
                        <>
                          <span className="calendar-exact">{signedWon(profit)}</span>
                          <span className="calendar-compact">{compact}</span>
                        </>
                      ) : day && day.fill_count > 0 ? (
                        '체결 ' + day.fill_count + '건'
                      ) : (
                        ''
                      )}
                    </small>
                    <span className="calendar-theme" title={led.length ? '그날의 주도 테마, 09:30까지 테마 거래대금이 평소보다 많이 몰린 순. ' + led.map((t) => t.name.replaceAll('_', ' ') + ' 평소의 ' + t.times.toFixed(1) + '배').join(', ') : undefined}>
                      {led.length ? led[0].name.replaceAll('_', ' ') : ''}
                    </span>
                    {day?.journal && (
                      <span className="journal-marks" aria-hidden="true">
                        <span className={'journal-mark ' + day.journal} />
                      </span>
                    )}
                  </>
                )
                const label = [
                  Number(date.slice(5, 7)) + '월 ' + Number(date.slice(8)) + '일' + (date === today ? ' 오늘' : ''),
                  profit !== undefined ? '실현손익 ' + signedWon(profit) : day?.fill_count ? '체결 ' + day.fill_count + '건, 매도 없음' : '체결 없음',
                  day?.journal === 'saved' ? '일지 있음' : day?.journal === 'draft' ? '일지 작성 중' : '일지 없음',
                  ...(led.length ? ['주도 테마 ' + led.map((t) => t.name).join(', ')] : []),
                ].join(', ')
                return (
                  <td key={i}>
                    {date > today ? (
                      <span className="calendar-day future">
                        {content}
                        <span className="visually-hidden"> 미래 날짜</span>
                      </span>
                    ) : (
                      <a
                        className={'calendar-day' + (date === today ? ' today' : '')}
                        href={'#/journal/' + date}
                        tabIndex={date === stop ? 0 : -1}
                        aria-current={date === today ? 'date' : undefined}
                        aria-label={label}
                        onKeyDown={(event) => move(event, date)}
                        onFocus={() => setActive(date)}
                      >
                        {content}
                      </a>
                    )}
                  </td>
                )
              })}
            </tr>
          ))}
        </tbody>
      </table>
      <div className="calendar-legend">
        <span>
          <span className="calendar-exact">수수료와 세금을 뺀 실현손익</span>
          <span className="calendar-compact">실현손익, 천원과 만원 단위</span>
        </span>
        {/* The word under a day is that day's first leading theme, not a stock that was traded. */}
        {themeShown && [...themesOf.values()].some((t) => t.length) && <span>날짜 아래 글은 그날의 주도 테마 1위</span>}
        {[...byDate.values()].some((d) => d.journal) && (
          <span className="legend-marks">
            <span>
              <span className="journal-mark saved" aria-hidden="true" /> 일지 있음
            </span>
            {[...byDate.values()].some((d) => d.journal === 'draft') && (
              <span>
                <span className="journal-mark draft" aria-hidden="true" /> 작성 중
              </span>
            )}
          </span>
        )}
      </div>
    </section>
  )
}

function useWide(query: string) {
  const [wide, setWide] = useState(() => matchMedia(query).matches)
  useEffect(() => {
    const list = matchMedia(query)
    const change = () => setWide(list.matches)
    list.addEventListener('change', change)
    return () => list.removeEventListener('change', change)
  }, [query])
  return wide
}

// Assets of the connected accounts, and trades and profit of every account, as the server has them.
export function Dashboard() {
  const [board, setBoard] = useState<Board | null>(null)
  const [month, setMonth] = useState('')
  const [error, setError] = useState('')
  const heading = useRef<HTMLHeadingElement>(null)
  const load = (wanted: string) =>
    api<Board>('GET', '/dashboard' + (wanted ? '?month=' + wanted : '')).then(
      (next) => (setBoard(next), setError('')),
      (reason) => setError(explain(reason)),
    )
  useEffect(() => {
    heading.current?.focus({ preventScroll: true })
    document.title = '대시보드 | StockPilot'
  }, [])
  useEffect(() => {
    load(month)
  }, [month])
  const week = board?.week.days ?? []
  const change = week.at(-1)?.return_pct ?? null
  const goal = board?.week.goal_pct == null ? null : Number(board.week.goal_pct)
  // Money the investor moved in or out this week. It is left out of the return.
  const moved = Number(week.at(-1)?.net_transfer_krw ?? 0)
  const realized = board ? Math.round(Number(board.today_realized_pnl_krw)) : 0
  // The newest day of the shown month that has leading themes: today after the close, else the last trading day.
  const latestThemes = board?.themes?.filter((d) => d.date <= board.today).at(-1)
  return (
    <main className="container dashboard" data-live="true">
      <Crumb screen="dashboard" />
      <div className="page-head">
        <h1 ref={heading} tabIndex={-1}>
          대시보드
        </h1>
      </div>
      {error && (
        <section className="card">
          <div className="empty-state">
            <p role="alert">{error}</p>
            <button type="button" onClick={() => load(month)}>
              다시 시도
            </button>
          </div>
        </section>
      )}
      {!error && !board && (
        <section className="card">
          <p className="muted">대시보드를 불러오는 중입니다.</p>
        </section>
      )}
      {board && !board.has_accounts && (
        <section className="card">
          <div className="empty-state">
            <p>연결한 계좌가 없습니다. 계좌를 연결하면 자산과 체결, 실현손익이 여기에 나옵니다.</p>
            <a className="button-link primary" href="#/settings">
              계좌 연결
            </a>
          </div>
        </section>
      )}
      {board && !board.has_accounts && <RecommendedStocks snapshot={board.recommendations} />}
      {board && board.has_accounts && (
        <>
          <div className="kpi-row">
            <section className="card account-kpis" aria-label="자산 및 실현손익">
              <div className="kpi">
                <h2>총 평가자산</h2>
                <strong className="amount">{board.equity_krw === null ? '미확인' : '₩' + Math.round(Number(board.equity_krw)).toLocaleString('ko-KR')}</strong>
                <small>
                  {board.has_connected ? (
                    <>
                      <span>보유 종목 {money(board.stock_value_krw)}</span> <span>현금 {money(board.cash_krw)}</span>
                    </>
                  ) : (
                    <span>연결한 계좌가 없어 잔고를 읽지 못합니다</span>
                  )}
                </small>
              </div>
              <div className="kpi">
                <h2>오늘 실현손익</h2>
                <strong className={'amount ' + profitClass(realized)}>{signedWon(realized)}</strong>
                <small>매도 {board.today_sell_count}건</small>
              </div>
            </section>
            <section className="card kpi">
              <div className="section-head">
                <h2>
                  이번 주 수익률 <small>평가손익 포함</small>
                </h2>
                {change !== null && <strong className={profitClass(change)}>{(change > 0 ? '+' : '') + change.toFixed(2)}%</strong>}
              </div>
              {week.some(day => day.return_pct !== null) && board.week.base_equity_krw ? <WeeklyReturnChart days={week} goal={goal} baseEquity={board.week.base_equity_krw} /> : <p className="muted">이번 주 수익률을 계산할 잔고 기록이 아직 없습니다.</p>}
              <div className="kpi-foot">
                <small>{board.week.start === board.today ? short(board.today) : short(board.week.start) + ' ~ ' + short(board.today)}</small>
                <small>
                  <a href="#/goal">{goal === null ? '주간 목표 정하기' : '목표 ' + goal.toFixed(2) + '%' + (change !== null ? (change >= goal ? ', 달성' : ', ' + (goal - change).toFixed(2) + '%p 남음') : '')}</a>
                </small>
                <small>{moved ? '지난주 말 대비, ' + (moved > 0 ? '입금 ' : '출금 ') + won(Math.abs(moved)) + ' 제외' : '지난주 말 대비, 이체한 돈 제외'}</small>
              </div>
            </section>
          </div>
          <div className="dashboard-middle">
            <div className="dashboard-side">
              <RecommendedStocks snapshot={board.recommendations} />
              {latestThemes && (
                <section className="card themes-card" aria-labelledby="themes-title">
                  <div className="section-head">
                    <h2 id="themes-title">주도 테마</h2>
                    <small>{(latestThemes.date === board.today ? '오늘' : latestThemes.date.slice(5).replace('-', '.')) + ', 09:30까지 테마 거래대금이 평소보다 많이 몰린 순'}</small>
                  </div>
                  <div className="theme-list">
                    <ol>
                      {latestThemes.themes.map((t, index) => (
                        <li key={t.theme_code}>
                          <span className="theme-rank" aria-hidden="true">{index + 1}</span>
                          <div className="theme-body">
                            <div className="theme-top">
                              <strong>{t.name.replaceAll('_', ' ')}</strong>
                              <span className="theme-turnover">
                                테마 평소의 {t.times.toFixed(1)}배, {eok(t.turnover_krw)}
                              </span>
                            </div>
                            <small>
                              등락 중간값 <span className={profitClass(Number(t.change_pct))}>{(Number(t.change_pct) > 0 ? '+' : '') + Number(t.change_pct).toFixed(2)}%</span>
                              {t.main_stocks ? ', 몰린 종목 ' + t.main_stocks : ''}
                            </small>
                          </div>
                        </li>
                      ))}
                    </ol>
                  </div>
                </section>
              )}
            </div>
            <Calendar board={board} month={month || board.month} onMonth={setMonth} />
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
            {board.recent_fills.length ? <FillTable rows={board.recent_fills.map(tableFill)} label="최근 체결 내역" /> : <p className="muted">체결 기록이 없습니다.</p>}
          </section>
        </>
      )}
    </main>
  )
}
