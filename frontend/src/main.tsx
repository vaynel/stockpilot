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

function subscribeToNavigation(update: () => void) {
  window.addEventListener('hashchange', update)
  return () => window.removeEventListener('hashchange', update)
}

const strategyScreens = {
  monitor: Monitor,
  assign: AssignList,
  assignment: AssignForm,
  strategies: StrategyList,
  factors: FactorList,
  factor: FactorDetail,
  builder: Builder,
  strategy: StrategyDetail,
  backtests: BacktestList,
  bar: BarPage,
  research: Research,
  result: Result,
  replay: Replay,
  compare: Compare,
  watch: Watch,
  decision: Decision,
  log: SessionLog,
  audit: AuditLog,
  auditDetails: AuditDetail,
  reports: ReportList,
  weekly: WeeklyReport,
  market: MarketReport,
  settings: AccountSettings,
  alerts: AlertSettings,
  model: ModelSettings,
  goal: GoalSettings,
  login: Login,
}
const sheets = new Set(['builder', 'research', 'assignment'])
// Each top item is a top-level group. `path` is the first screen of the group.
const primaryMenu: { path: string; label: string; children: string[]; section?: Section }[] = [
  { path: 'dashboard', label: '대시보드', children: ['journal'] },
  { path: 'portfolio', label: portfolioSection.label, section: portfolioSection, children: [] },
  { path: 'monitor', label: strategySection.label, section: strategySection, children: [] },
  { path: 'reports', label: '리포트', children: ['weekly', 'market'] },
  { path: 'orders', label: logSection.label, section: logSection, children: [] },
]

function App() {
  const hash = useSyncExternalStore(subscribeToNavigation, () => location.hash)
  const [path, search] = hash.slice(2).split('?')
  const params = new URLSearchParams(search)
  const Strategy = Object.hasOwn(strategyScreens, path) ? strategyScreens[path as keyof typeof strategyScreens] : null
  // An add form is a modal: the list it returns to stays on screen behind it.
  const under = Strategy && sheets.has(path) ? (backLink(path, params)?.[0] ?? '').slice(2).split('?') : null
  const Under = under && Object.hasOwn(strategyScreens, under[0]) ? strategyScreens[under[0] as keyof typeof strategyScreens] : null
  const date = journalDate(hash)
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
      dashboard: '운용 대시보드',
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
          {path !== 'login' && <nav aria-label="주 메뉴">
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
          {path !== 'login' && (
            <div className="header-tools">
              <a href="#/settings" aria-current={sectionOf(path) === settingsSection ? 'page' : undefined}>
                설정
              </a>
              <a href="#/login">로그아웃</a>
            </div>
          )}
        </div>
      </header>
      {page === 'dashboard' && (
        <Dashboard selected={selectedDay.current} restoreFocus={focusDay.current} onOpen={openDay} />
      )}
      <div hidden={page !== 'portfolio'}>
        <Portfolio route={page === 'portfolio' ? hash : ''} />
      </div>
      <div hidden={page !== 'orders'}>
        <OrderHistory shown={page === 'orders'} />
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
      {date && <DailyJournal date={date} onReturn={returnToCalendar} />}
    </>
  )
}
createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
