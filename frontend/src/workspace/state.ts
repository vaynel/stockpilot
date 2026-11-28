import { useMemo, useSyncExternalStore } from 'react'
import { defaults } from './data/defaults'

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
  validation: '검증 상태',
}
function fieldLabel(key: string) {
  const match = /^(kiwoom|korea)(Automation|Budget|OrderLimit|Connection|Alerts)$/.exec(key)
  if (!match) return fields[key] ?? key
  const labels: Record<string, string> = {
    Automation: '자동매매',
    Budget: '운용 한도',
    OrderLimit: '주문 한도',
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
