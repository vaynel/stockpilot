import accounts from './data/accounts'
import strategies from './data/strategies'
import reports from './data/reports'
import settings from './data/settings'
import type { WorkspacePage, Action } from './types'
import { fills, sampleDate } from '../orders'

export const pages: Record<string, WorkspacePage> = { ...accounts, ...strategies, ...reports, ...settings }
// Parent links also work when a detail is opened directly.
export const strategyParents: Readonly<Partial<Record<string, [string, string]>>> = {
  assigned: ['assign', '전략 배정으로'],
  decision: ['log', '회차 실행 이력으로'],
  sellDecision: ['log', '회차 실행 이력으로'],
  auditDetails: ['audit', '감사 로그로'],
  research: ['strategies', pages.strategies.title + '으로'],
  result: ['research', '퀀트 연구로'],
  replay: ['research', '퀀트 연구로'],
  sellReplay: ['research', '퀀트 연구로'],
  compare: ['replay', '매수 회차 재생으로'],
  sellCompare: ['sellReplay', '매도 회차 재생으로'],
}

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
export const strategyBranches = [
  {
    label: '자동매매 운용',
    links: [['monitor', pages.monitor.title], ['assign', pages.assign.title]],
  },
  {
    label: '전략 연구',
    links: [['strategies', pages.strategies.title], ['research', pages.research.title], ['watch', pages.watch.title]],
  },
]

// Follow parents to find the visible local menu item on a detail page.
export function strategyLocation(screen: string) {
  let id = screen
  while (id) {
    const branch = strategyBranches.find(group => group.links.some(([link]) => link === id))
    if (branch) return { branch, item: id }
    id = strategyParents[id]?.[0] ?? ''
  }
}

export const logSection = {
  label: '로그',
  links: [['orders', '주문 이력'], ['log', '회차 실행 이력'], ['audit', '감사 로그']],
}
