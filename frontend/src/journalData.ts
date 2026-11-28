import { sampleDate } from './orders'
import { signedWon } from './portfolioData'

const dailyProfit: Record<string, number> = {}
const november = [4, -2, 6, 1, 3, -3, 0, 2, 5, -1, 4, -2, 6, 2, 3, 12, -3, 8, -4, 11]
const tradingDays = [2, 3, 4, 5, 6, 9, 10, 11, 12, 13, 16, 17, 18, 19, 20, 23, 24, 25, 26, 27]
tradingDays.forEach((day, i) => {
  dailyProfit['2026-11-' + String(day).padStart(2, '0')] = november[i] * 10000
})

const examples: Record<string, string> = {
  '2026-11-06': '오전 체결 가격과 주문 당시 기준가를 비교했다.',
  '2026-11-13': '손실이 난 거래의 주문 수량을 다시 확인했다.',
  '2026-11-20': '주간 운용 결과와 계좌별 현금 비중을 정리했다.',
  '2026-11-27': '삼성전자 직접 매수와 자동 주문 체결을 구분해 확인했다.',
}
const prefix = 'stockpilot:demo:daily-journal:'
export interface JournalEntry {
  summary: string
  nextAction?: string
  notes: Record<string, string>
}
interface JournalRecord {
  saved: JournalEntry
  draft?: JournalEntry
}

function isEntry(value: unknown): value is JournalEntry {
  if (!value || typeof value !== 'object') return false
  const entry = value as Partial<JournalEntry>
  return (
    typeof entry.summary === 'string' &&
    (entry.nextAction === undefined || typeof entry.nextAction === 'string') &&
    !!entry.notes &&
    typeof entry.notes === 'object' &&
    !Array.isArray(entry.notes) &&
    Object.values(entry.notes).every((note) => typeof note === 'string')
  )
}

export function readJournal(date: string): JournalRecord {
  const raw = localStorage.getItem(prefix + 'v2:' + date)
  if (raw === null)
    return { saved: { summary: localStorage.getItem(prefix + date) ?? examples[date] ?? '', notes: {} } }
  const record = JSON.parse(raw)
  if (!record || !isEntry(record.saved) || (record.draft !== undefined && !isEntry(record.draft))) {
    throw new Error('Invalid journal record')
  }
  return record
}
export function hasContent(entry: JournalEntry) {
  return (
    !!entry.summary.trim() ||
    !!entry.nextAction?.trim() ||
    Object.values(entry.notes).some((note) => note.trim() !== '')
  )
}
const same = (a: JournalEntry, b: JournalEntry) =>
  a.summary === b.summary && (a.nextAction ?? '') === (b.nextAction ?? '') && JSON.stringify(a.notes) === JSON.stringify(b.notes)
// A draft that equals the saved entry is not a draft, so an unchanged journal never turns into "being written".
export function writeJournal(date: string, entry: JournalEntry, draft: boolean) {
  const saved = draft ? readJournal(date).saved : entry
  const record: JournalRecord = draft && !same(saved, entry) ? { saved, draft: entry } : { saved }
  if (!record.draft && !hasContent(saved) && !examples[date]) localStorage.removeItem(prefix + 'v2:' + date)
  else localStorage.setItem(prefix + 'v2:' + date, JSON.stringify(record))
}
export function journalDate(hash: string) {
  const date = /^#\/journal\/(\d{4}-\d{2}-\d{2})(?:\?.*)?$/.exec(hash)?.[1]
  if (!date || date > sampleDate) return null
  const time = Date.parse(date + 'T00:00:00Z')
  return Number.isFinite(time) && new Date(time).toISOString().slice(0, 10) === date ? date : null
}
export function dayResult(date: string) {
  const profit = dailyProfit[date]
  if (profit !== undefined) return { profit, label: signedWon(profit) }
  if (date > sampleDate) return { label: '미래 날짜' }
  const weekday = new Date(date + 'T00:00:00Z').getUTCDay()
  return { label: weekday === 0 || weekday === 6 ? '휴장일' : '미집계' }
}

// A draft is shown in place of the saved entry, so the investor needs a way back to the saved one.
export function discardDraft(date: string) {
  const { saved } = readJournal(date)
  if (hasContent(saved)) localStorage.setItem(prefix + 'v2:' + date, JSON.stringify({ saved }))
  else localStorage.removeItem(prefix + 'v2:' + date)
}
// A record that cannot be parsed blocks the day for good unless it can be cleared.
export function resetJournal(date: string) {
  localStorage.removeItem(prefix + 'v2:' + date)
  localStorage.removeItem(prefix + date)
}
// 'editing' is a saved journal with unsaved changes on top of it.
export function journalState(date: string): 'saved' | 'draft' | 'editing' | 'none' | 'error' {
  try {
    const record = readJournal(date)
    if (record.draft) return hasContent(record.saved) ? 'editing' : hasContent(record.draft) ? 'draft' : 'none'
    return hasContent(record.saved) ? 'saved' : 'none'
  } catch {
    return 'error'
  }
}
const noticeKey = 'stockpilot:journal-notice'
// One message for the calendar, shown once after a journal is saved.
export const leaveNotice = (text: string) => sessionStorage.setItem(noticeKey, text)
export const readNotice = () => sessionStorage.getItem(noticeKey) ?? ''
export const clearNotice = () => sessionStorage.removeItem(noticeKey)
export function dateTitle(date: string, year = true) {
  return new Intl.DateTimeFormat('ko-KR', { ...(year && { year: 'numeric' }), month: 'long', day: 'numeric', weekday: 'long', timeZone: 'UTC' }).format(new Date(date + 'T00:00:00Z'))
}
export function shiftDate(date: string, days: number) {
  const next = new Date(date + 'T00:00:00Z')
  next.setUTCDate(next.getUTCDate() + days)
  return next.toISOString().slice(0, 10)
}
