import accounts from './data/accounts'
import reports from './data/reports'
import settings from './data/settings'
import type { WorkspacePage, Action } from './types'
import { fills, sampleDate } from '../orders'

export const pages: Record<string, WorkspacePage> = { ...accounts, ...reports, ...settings }
const directRoutes: Record<string, string> = {
  home: 'dashboard',
  journal: 'journal/' + sampleDate,
  ...Object.fromEntries(fills.map((fill, i) => ['detail' + i, 'orders/' + fill.id])),
}
export function destination(action: Action, page: string) {
  if (!action.to) return undefined
  const params = new URLSearchParams()
  if (['scopes', 'picker'].includes(page) && action.to === 'portfolio') params.set('account', '')
  if (action.stock) params.set('stock', action.stock)
  if (action.to === 'portfolio' && ['account', 'account2'].includes(page))
    params.set('account', page === 'account' ? '키움증권' : '한국투자증권')
  return '#/' + (directRoutes[action.to] ?? action.to) + (params.size ? '?' + params : '')
}
