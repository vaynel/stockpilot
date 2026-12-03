import { ChartTooltip } from './ChartTooltip'
import { StrictMode, useEffect, useLayoutEffect, useRef, useSyncExternalStore } from 'react'
import { createRoot } from 'react-dom/client'
import { OrderHistory } from './OrderHistory'
import { Portfolio } from './Portfolio'
import { Dashboard } from './Dashboard'
import { DailyJournal } from './DailyJournal'
import { journalDate } from './journalData'
import { sampleDate } from './orders'
import { Crumb } from './workspace/Frame'
import { backLink, logSection, portfolioSection, sectionOf, settingsSection, strategySection, titleOf } from './workspace/nav'
import { MarketReport, ReportList, WeeklyReport } from './reports/Reports'
import { PlanCompare as LivePlanCompare, PlanDecision as LivePlanDecision, PlanLog as LivePlanLog, PlanReplay as LivePlanReplay } from './live/Plans'
import { Builder as LiveBuilder } from './live/Builder'
import { Candidates as LiveCandidates } from './live/Candidates'
import { Combos as LiveCombos } from './live/Combos'
import { CriteriaPage as LiveCriteria, Goal as LiveGoal, Services as LiveServices } from './live/Preferences'
import { AccountSettings, AlertSettings, GoalSettings, Login, ModelSettings } from './settings/Settings'
import type { Section } from './workspace/nav'
import { AssignForm, AssignList, Monitor } from './strategy/Operation'
import { AuditDetail, AuditLog, SessionLog } from './log/Log'
import { Compare, Decision, Replay, Research, Result, StrategyList, Watch } from './strategy/Research'
import { BacktestList, BarPage, Builder, FactorDetail, FactorList, StrategyDetail } from './strategy/Quant'
import './styles.css'
import './dashboard.css'
import './journal.css'
import './workspace/workspace.css'
import { ReportList as LiveReportList, WeeklyReport as LiveWeeklyReport } from './live/Reports'
import { PortfolioReport as LivePortfolioReport } from './live/PortfolioReport'
import { StockReport as LiveStockReport } from './live/StockReport'
import './live/live.css'
import './workspace/section-tabs.css'
import { demo } from './live/api'
import { rememberAddress, signOut, takeAddress, useSession } from './live/session'
import { Login as LiveLogin } from './live/Login'
import { Accounts as LiveAccounts } from './live/Accounts'
import { Portfolio as LivePortfolio } from './live/Portfolio'
import { Dashboard as LiveDashboard } from './live/Dashboard'
import { Orders as LiveOrders } from './live/Orders'
import { Journal as LiveJournal, liveJournalDate } from './live/Journal'
import { Watch as LiveWatch } from './live/Watch'
import { Backtests as LiveBacktests } from './live/Backtests'
import { Assign as LiveAssign, Monitor as LiveMonitor } from './live/Trading'
import { Alerts as LiveAlerts } from './live/Alerts'
import { AuditDetail as LiveAuditDetail, AuditLog as LiveAuditLog } from './live/Audit'
import { FactorDetail as LiveFactorDetail, FactorList as LiveFactorList } from './live/Factors'
import { StrategyDetail as LiveStrategyDetail, StrategyList as LiveStrategyList } from './live/Strategies'

function subscribeToNavigation(update: () => void) {
  window.addEventListener('hashchange', update)
  return () => window.removeEventListener('hashchange', update)
}

// An example screen that a real screen has replaced: its address leads to the real one.
const moved = (to: string) =>
  function Moved() {
    useEffect(() => location.replace('#/' + to), [])
    return null
  }
const strategyScreens = {
  monitor: demo ? Monitor : LiveMonitor,
  assign: demo ? AssignList : LiveAssign,
  assignment: demo ? AssignForm : moved('assign'),
  strategies: demo ? StrategyList : LiveStrategyList,
  factors: demo ? FactorList : LiveFactorList,
  factor: demo ? FactorDetail : LiveFactorDetail,
  builder: demo ? Builder : LiveBuilder,
  // No example screen: the example site goes back to the list.
  combos: demo ? moved('strategies') : LiveCombos,
  candidates: demo ? moved('strategies') : LiveCandidates,
  strategy: demo ? StrategyDetail : LiveStrategyDetail,
  backtests: demo ? BacktestList : LiveBacktests,
  bar: demo ? BarPage : LiveCriteria,
  research: demo ? Research : moved('backtests'),
  result: demo ? Result : moved('backtests'),
  replay: demo ? Replay : LivePlanReplay,
  compare: demo ? Compare : LivePlanCompare,
  watch: demo ? Watch : LiveWatch,
  decision: demo ? Decision : LivePlanDecision,
  log: demo ? SessionLog : LivePlanLog,
  audit: demo ? AuditLog : LiveAuditLog,
  auditDetails: demo ? AuditDetail : LiveAuditDetail,
  reports: demo ? ReportList : LiveReportList,
  weekly: demo ? WeeklyReport : LiveWeeklyReport,
  holdingsReport: LivePortfolioReport,
  stockReport: LiveStockReport,
  market: MarketReport,
  // With a server, the account connection and the login are the real ones.
  settings: demo ? AccountSettings : LiveAccounts,
  alerts: demo ? AlertSettings : LiveAlerts,
  model: demo ? ModelSettings : moved('services'),
  goal: demo ? GoalSettings : LiveGoal,
  ...(demo ? {} : { services: LiveServices }),
  login: demo ? Login : LiveLogin,
}
const sheets = new Set(['builder', 'research', 'assignment'])
// Screens that show real data when a server is connected. Every other screen says it is example data.
const liveScreens = new Set(['dashboard', 'journal', 'orders', 'portfolio', 'watch', 'backtests', 'strategies', 'strategy', 'factors', 'factor', 'monitor', 'assign', 'audit', 'auditDetails', 'alerts', 'settings', 'goal', 'bar', 'services', 'model', 'reports', 'weekly', 'holdingsReport', 'stockReport', 'log', 'decision', 'replay', 'compare', 'builder', 'combos', 'candidates', 'research', 'result', 'assignment', 'login', 'missing'])
// Each top item is a top-level group. `path` is the first screen of the group.
const primaryMenu: { path: string; label: string; children: string[]; section?: Section }[] = [
  { path: 'dashboard', label: '대시보드', children: ['journal'] },
  { path: 'portfolio', label: portfolioSection.label, section: portfolioSection, children: [] },
  { path: 'monitor', label: strategySection.label, section: strategySection, children: [] },
  { path: 'reports', label: '리포트', children: ['weekly', 'holdingsReport', 'stockReport', 'market'] },
  { path: 'orders', label: logSection.label, section: logSection, children: [] },
]

function App() {
  const hash = useSyncExternalStore(subscribeToNavigation, () => location.hash)
  const [path, search] = hash.slice(2).split('?')
  const params = new URLSearchParams(search)
  const user = useSession()
  // Without a session every address leads to the login. The address is kept, so a reload after login returns to it.
  const locked = !demo && !user && path !== 'login'
  useEffect(() => {
    if (!demo && user === null && path !== 'login') {
      rememberAddress(hash)
      location.replace('#/login')
    }
    if (!demo && user && path === 'login') location.replace(takeAddress())
  }, [user, path])
  const Strategy = Object.hasOwn(strategyScreens, path) ? strategyScreens[path as keyof typeof strategyScreens] : null
  // An add form is a modal: the list it returns to stays on screen behind it.
  const under = Strategy && sheets.has(path) ? (backLink(path, params)?.[0] ?? '').slice(2).split('?') : null
  const Under = under && Object.hasOwn(strategyScreens, under[0]) ? strategyScreens[under[0] as keyof typeof strategyScreens] : null
  // The example screens stop at their example day. The real ones go up to today.
  const date = demo ? journalDate(hash) : liveJournalDate(hash)
  const page = date
    ? 'journal'
    : Strategy
      ? 'strategy'
      : path === 'portfolio'
        ? 'portfolio'
        : /^#\/orders(?:[/?]|$)/.test(hash)
          ? 'orders'
          : !path || path === 'dashboard'
            ? 'dashboard'
            : 'missing'
  const selectedDay = useRef(sampleDate)
  const focusDay = useRef(false)
  const fromCalendar = useRef(false)
  useLayoutEffect(() => {
    if (date) {
      selectedDay.current = date
      focusDay.current = true
    }
    if (page !== 'dashboard' && page !== 'journal') {
      fromCalendar.current = false
      focusDay.current = false
    }
  }, [page, date])
  useEffect(() => {
    const names = {
      dashboard: '대시보드',
      portfolio: '',
      orders: '',
      journal: '매매일지',
      strategy: titleOf(path),
      missing: '찾을 수 없는 주소',
    }
    if (page !== 'strategy' && page !== 'portfolio' && page !== 'orders') document.title = names[page] + ' | StockPilot'
  }, [page, path])
  // The journal can move between days, so the return does not count history entries: it always opens the dashboard.
  function returnToCalendar() {
    fromCalendar.current = false
    location.hash = '/dashboard'
  }
  const openDay = (day: string) => {
    selectedDay.current = day
    fromCalendar.current = true
  }
  return (
    <>
      <a
        className="skip-link"
        href={hash || '#/dashboard'}
        onClick={(event) => {
          event.preventDefault()
          const heading = document.querySelector<HTMLElement>('main:not([hidden] main) h1')
          heading?.setAttribute('tabindex', '-1')
          heading?.focus()
        }}
      >
        본문으로 건너뛰기
      </a>
      <header>
        <div className="container app-header">
          <a
            className="brand"
            href="#/dashboard"
            aria-label="StockPilot 대시보드"
            onClick={(event) => {
              if (!event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey) {
                focusDay.current = false
                fromCalendar.current = false
                window.scrollTo(0, 0)
              }
            }}
          >
            StockPilot
          </a>
          {path !== 'login' && !locked && <nav aria-label="주 메뉴">
            {primaryMenu.map((item) => (
              <a
                key={item.path}
                href={'#/' + item.path}
                onClick={(event) => {
                  if (!event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey) {
                    // Like the logo, the menu starts a screen from its top, not from the last calendar day.
                    focusDay.current = false
                    fromCalendar.current = false
                    window.scrollTo(0, 0)
                  }
                }}
                aria-current={
                  page === item.path ||
                  path === item.path ||
                  item.children.includes(date ? 'journal' : path) ||
                  (item.section && item.section === sectionOf(path))
                    ? 'page'
                    : undefined
                }
              >
                {item.label}
              </a>
            ))}
          </nav>}
          {path !== 'login' && !locked && (
            <div className="header-tools">
              {user?.role === 'viewer' && (
                <span className="viewer-mark" title={user.viewing + '의 화면을 조회만 할 수 있는 계정입니다'}>
                  조회 전용
                </span>
              )}
              <a href="#/settings" aria-current={sectionOf(path) === settingsSection ? 'page' : undefined}>
                설정
              </a>
              {demo ? (
                <a href="#/login">로그아웃</a>
              ) : (
                <a
                  href="#/login"
                  onClick={(event) => {
                    event.preventDefault()
                    signOut()
                  }}
                >
                  로그아웃
                </a>
              )}
            </div>
          )}
        </div>
      </header>
      {locked ? null : (
      <>
      {!demo && !liveScreens.has(page === 'strategy' ? path : page) && (
        <p className="container notice demo-note" role="note">
          이 화면은 아직 예시 데이터입니다. 실제 계좌의 값은 포트폴리오와 설정의 계좌 연결에 나옵니다.
        </p>
      )}
      {page === 'dashboard' && (demo ? <Dashboard selected={selectedDay.current} restoreFocus={focusDay.current} onOpen={openDay} /> : <LiveDashboard key={user?.user_id} />)}
      <div hidden={page !== 'portfolio'}>
        {demo ? <Portfolio route={page === 'portfolio' ? hash : ''} /> : <LivePortfolio key={user?.user_id} route={page === 'portfolio' ? hash : ''} />}
      </div>
      <div hidden={page !== 'orders'}>
        {demo ? <OrderHistory shown={page === 'orders'} /> : <LiveOrders key={user?.user_id} shown={page === 'orders'} />}
      </div>
      {Under && under ? <Under key={under[0]} params={new URLSearchParams(under[1])} /> : Strategy && <Strategy key={path} params={params} />}
      {Under && Strategy && <Strategy key={path} params={params} />}
      {page === 'missing' && (
        <main className="container work-page">
          <Crumb screen="dashboard" />
          <div className="page-head">
            <h1 tabIndex={-1} ref={(el) => el?.focus()}>
              찾을 수 없는 주소입니다
            </h1>
            <small>주소를 다시 확인하세요</small>
          </div>
          <section className="card">
            <p>주소가 바뀌었거나 없는 화면입니다.</p>
            <div className="work-actions">
              <a href="#/dashboard">대시보드</a>
            </div>
          </section>
        </main>
      )}
      {date && (demo ? <DailyJournal date={date} onReturn={returnToCalendar} /> : <LiveJournal key={date} date={date} />)}
      </>
      )}
    </>
  )
}
createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
    <ChartTooltip />
  </StrictMode>,
)
