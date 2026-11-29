import { useMemo, useSyncExternalStore } from 'react'

const defaults: Record<string, string> = {
  weeklyGoal: '3.00',
  watchCodes: '000660,005930',
  kiwoomAutomation: '운용 중',
  kiwoomBudget: '정액 3,000,000원',
  koreaAutomation: '중지',
  koreaBudget: '비율 30%',
  allocation: '현재 배정 1,000,000원',
  kiwoomConnection: '연결 확인 완료',
  kiwoomOrderLimit: '1,000,000원',
  kiwoomLossLimit: '100,000원',
  koreaLossLimit: '50,000원',
  kiwoomWeekLoss: '300,000원',
  koreaWeekLoss: '150,000원',
  kiwoomTradeLoss: '2%',
  koreaTradeLoss: '2%',
  kiwoomMaxHold: '5종목',
  koreaMaxHold: '3종목',
  kiwoomAlerts: '체결 알림 켜짐',
  analysisModel: '기본 분석 모델',
  koreaConnection: '연결 확인 완료',
  koreaOrderLimit: '500,000원',
  koreaAlerts: '체결 알림 꺼짐',
  validation: '검증 전',
}
const key = 'stockpilot:demo:workspace:v1'
export interface AuditEntry {
  id: string
  time: string
  source: string
  items: { field: string; before: string; after: string }[]
}
interface WorkspaceState {
  values: Record<string, string>
  events: AuditEntry[]
}
function subscribe(callback: () => void) {
  window.addEventListener('storage', callback)
  window.addEventListener('workspacechange', callback)
  return () => {
    window.removeEventListener('storage', callback)
    window.removeEventListener('workspacechange', callback)
  }
}
function snapshot() {
  try {
    return localStorage.getItem(key)
  } catch {
    return null
  }
}
function decode(raw: string | null): WorkspaceState {
  if (!raw) return { values: { ...defaults }, events: [] }
  const stored = JSON.parse(raw)
  if (!stored || typeof stored !== 'object') throw Error('Invalid workspace state')
  return { values: { ...defaults, ...(stored.values ?? stored) }, events: stored.events ?? [] }
}
export function useWorkspaceState() {
  const raw = useSyncExternalStore(subscribe, snapshot)
  return useMemo(() => {
    try {
      return decode(raw)
    } catch {
      return decode(null)
    }
  }, [raw])
}
export function useWorkspaceValues() {
  return useWorkspaceState().values
}
const fields: Record<string, string> = {
  weeklyGoal: '주간 목표 (%)',
  analysisModel: 'AI 모델',
  allocation: '배정액',
  watchCodes: '관심종목',
  watchGroups: '관심 그룹',
  validation: '검증 상태',
}
function fieldLabel(key: string) {
  const match = /^(kiwoom|korea)(Automation|Budget|OrderLimit|LossLimit|WeekLoss|TradeLoss|MaxHold|Connection|Alerts)$/.exec(key)
  if (!match) return fields[key] ?? key
  const labels: Record<string, string> = {
    Automation: '자동매매',
    Budget: '운용 한도',
    OrderLimit: '주문 한도',
    LossLimit: '하루 손실 한도',
    WeekLoss: '주간 손실 한도',
    TradeLoss: '1회 거래 손실 한도',
    MaxHold: '동시 보유 종목 수',
    Connection: '연결 상태',
    Alerts: '체결 알림',
  }
  return (match[1] === 'kiwoom' ? '키움증권' : '한국투자증권') + ' ' + labels[match[2]]
}
// `audit` is false for changes that are not account or strategy settings, such as the watchlist.
export function saveValues(changes: Record<string, string>, source: string, audit = true) {
  const existing = decode(localStorage.getItem(key))
  const items = Object.entries(changes)
    .filter(([field, after]) => existing.values[field] !== after)
    .map(([field, after]) => ({
      field: fieldLabel(field),
      before: existing.values[field] ?? '미설정',
      after,
    }))
  if (!items.length) return
  const event = { id: crypto.randomUUID(), time: exampleNow(), source, items }
  localStorage.setItem(
    key,
    JSON.stringify({ values: { ...existing.values, ...changes }, events: audit ? [event, ...existing.events] : existing.events }),
  )
  window.dispatchEvent(new Event('workspacechange'))
}

// The example data is one trading day, so a change made now is recorded at this clock time on that day (KST).
function exampleNow() {
  const now = new Date()
  const hourInKorea = (now.getUTCHours() + 9) % 24
  return new Date(Date.UTC(2026, 10, 27, hourInKorea - 9, now.getUTCMinutes(), now.getUTCSeconds())).toISOString()
}
// A change that is not a stored setting, such as an assignment, is recorded here.
export function recordAudit(source: string, items: AuditEntry['items']) {
  const existing = decode(localStorage.getItem(key))
  const event = { id: crypto.randomUUID(), time: exampleNow(), source, items }
  localStorage.setItem(key, JSON.stringify({ values: existing.values, events: [event, ...existing.events] }))
  window.dispatchEvent(new Event('workspacechange'))
}

// Watch groups: lists of stocks the investor makes and names. An assignment trades one group.
export interface StockGroup {
  id: string
  name: string
  codes: string[]
}
export function groupsOf(values: Record<string, string>): StockGroup[] {
  try {
    const stored = JSON.parse(values.watchGroups ?? '')
    if (Array.isArray(stored) && stored.length) return stored
  } catch {
    // Fall through to the first group, made from the old single watchlist.
  }
  return [{ id: 'watch', name: '관심종목', codes: (values.watchCodes ?? '').split(',').filter(Boolean) }]
}
export function readGroups() {
  try {
    return groupsOf(decode(localStorage.getItem(key)).values)
  } catch {
    return groupsOf(defaults)
  }
}
export const saveGroups = (groups: StockGroup[]) => saveValues({ watchGroups: JSON.stringify(groups) }, '관심 그룹', false)
