export interface Fill {
  id: string
  date: string
  time: string
  name: string
  code: string
  account: string
  source: '자동' | '직접'
  side: '매수' | '매도'
  quantity: number
  amount: number
  // Profit closed by a sell fill: (fill price - average cost) x quantity.
  realized?: number
  // Why StockPilot placed the order. Missing for an order placed by hand.
  reason?: string | null
}

export const sampleDate = '2026-11-27'
export const fills: Fill[] = [
  { id: 'sp-1127-04', date: sampleDate, time: '14:52:16', name: 'KT&G', code: '033780', account: '키움증권', source: '자동', side: '매도', quantity: 2, amount: 220000, realized: 7000 },
  { id: 'sp-1127-03', date: sampleDate, time: '13:48:02', name: '삼성전자', code: '005930', account: '한국투자증권', source: '직접', side: '매수', quantity: 4, amount: 338000 },
  { id: 'sp-1127-02', date: sampleDate, time: '10:12:38', name: '현대차', code: '005380', account: '키움증권', source: '자동', side: '매도', quantity: 1, amount: 218000, realized: -3000 },
  { id: 'sp-1127-01', date: sampleDate, time: '09:32:05', name: 'SK하이닉스', code: '000660', account: '키움증권', source: '자동', side: '매수', quantity: 2, amount: 490000 },
]

export const realizedOf = (rows: Fill[]) => rows.reduce((sum, fill) => sum + (fill.realized ?? 0), 0)
export const sampleRealizedProfit = realizedOf(fills.filter((fill) => fill.date === sampleDate))

export const defaults = { account: '', start: '2026-11-21', end: sampleDate, source: '' }
export type Conditions = typeof defaults
export const accounts = [...new Set(fills.map(fill => fill.account))]
export const won = (value: number) => value.toLocaleString('ko-KR') + '원'

export function filterFills(query: string, conditions: Conditions) {
  const text = query.trim().toLowerCase()
  return fills.filter(fill =>
    (fill.name.toLowerCase().includes(text) || fill.code.startsWith(text)) &&
    (!conditions.account || fill.account === conditions.account) &&
    (!conditions.source || fill.source === conditions.source) &&
    fill.date >= conditions.start && fill.date <= conditions.end)
}
