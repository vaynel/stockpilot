import { StrictMode, useEffect, useLayoutEffect, useRef, useSyncExternalStore } from 'react'
import { createRoot } from 'react-dom/client'
import { OrderHistory } from './OrderHistory'
import { Portfolio } from './Portfolio'
import { Dashboard } from './Dashboard'
import { DailyJournal } from './DailyJournal'
import { journalDate } from './journalData'
import { sampleDate } from './orders'
import { Workspace } from './workspace/Workspace'
import { pages, logSection, strategyBranches, strategyLocation } from './workspace/catalog'
import './styles.css'
import './dashboard.css'
import './journal.css'
import './workspace/workspace.css'

function subscribeToNavigation(update: () => void) {
  window.addEventListener('hashchange', update)
  return () => window.removeEventListener('hashchange', update)
}

const logScreens = ['log', 'audit', 'auditDetails', 'decision', 'sellDecision']
// Each top item is a top-level group. `path` is the first screen of the group.
const primaryMenu = [
  { path: 'dashboard', label: '대시보드', children: ['journal', 'add', 'added', 'recap'] },
  { path: 'portfolio', label: '포트폴리오', children: ['account', 'account2', 'scopes', 'picker'] },
  { path: logSection.links[0][0], label: logSection.label, children: logScreens },
  { path: 'reports', label: '리포트', children: ['weekly', 'market'] },
  { path: 'monitor', label: '전략', children: [] },
]
const settingsScreen = /^(settings|ai|alerts|cred|confirm|limits)2?$/

function App() {
  const hash = useSyncExternalStore(subscribeToNavigation, () => location.hash)
  const [path, search] = hash.slice(2).split('?')
  const params = new URLSearchParams(search)
  const workspace = Object.hasOwn(pages, path)
  const date = journalDate(hash)
  const page = date
    ? 'journal'
    : workspace
      ? 'workspace'
      : path === 'portfolio'
        ? 'portfolio'
        : /^#\/orders(?:\/|$)/.test(hash)
          ? 'orders'
          : 'dashboard'
  const selectedDay = useRef(sampleDate)
  const focusDay = useRef(false)
  const fromCalendar = useRef(false)
  useLayoutEffect(() => {
    if (date) {
      selectedDay.current = date
      focusDay.current = true
    }
    if (page === 'orders' || page === 'portfolio' || page === 'workspace') {
      fromCalendar.current = false
      focusDay.current = false
    }
  }, [page, date])
  useEffect(() => {
    const names = {
      dashboard: '운용 대시보드',
      portfolio: '포트폴리오',
      orders: '주문 이력',
      journal: '매매일지',
      workspace: pages[path]?.title,
    }
    document.title = names[page] + ' | StockPilot'
  }, [page, path])
  function returnToCalendar() {
    if (fromCalendar.current) {
      fromCalendar.current = false
      history.back()
    } else location.replace('#/dashboard')
  }
  const openDay = (day: string) => {
    selectedDay.current = day
    fromCalendar.current = true
  }
  return (
    <>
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
                  if (!event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey)
                    window.scrollTo(0, 0)
                }}
                aria-current={
                  page === item.path ||
                  path === item.path ||
                  item.children.includes(date ? 'journal' : path) ||
                  (item.path === 'monitor' && strategyLocation(path))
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
              <a href="#/settings" aria-current={settingsScreen.test(path) ? 'page' : undefined}>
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
        <OrderHistory />
      </div>
      {workspace && <Workspace key={path} screen={path} params={params} />}
      {date && <DailyJournal date={date} onReturn={returnToCalendar} />}
    </>
  )
}
createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
