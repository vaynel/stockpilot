// One source for the menu tree: which tab a screen belongs to and where its return link leads.
export interface Section {
  label: string
  groups: { label?: string; links: [string, string][] }[]
}
export const logSection: Section = {
  label: '로그',
  groups: [{ links: [['orders', '주문 이력'], ['log', '회차 실행 이력'], ['audit', '감사 로그']] }],
}
export const strategySection: Section = {
  label: '전략',
  groups: [
    { label: '자동매매 운용', links: [['monitor', '오늘의 운용'], ...(import.meta.env.VITE_DEMO ? [] : ([['daytrade', '실시간 단타']] as [string, string][])), ['assign', '전략 배정']] },
    // The list of strategies comes first: it is where research starts and what it returns to. Then what a strategy is made of, then its runs.
    { label: '전략 연구', links: [['strategies', '전략 목록'], ['factors', '팩터'], ['backtests', '백테스트']] },
  ],
}
export const settingsSection: Section = {
  label: '설정',
  // With a server, the keys of outside services and the choice of the AI are one screen. The example screens keep their AI model screen.
  groups: [{ links: [['settings', '계좌 연결'], ['alerts', '알림'], ...(import.meta.env.VITE_DEMO ? ([['model', 'AI 모델']] as [string, string][]) : ([['services', '외부 서비스 연동']] as [string, string][])), ['goal', '주간 목표']] }],
}
// The watchlist sits beside the holdings: both are lists of stocks the investor follows.
export const portfolioSection: Section = {
  label: '포트폴리오',
  groups: [{ links: [['portfolio', '전체'], ['portfolioByAccount', '계좌별'], ['watch', '관심종목']] }],
}
const sections = [logSection, strategySection, settingsSection, portfolioSection]

export const detailTitles: Record<string, string> = {
  order: '주문 상세',
  dashboard: '대시보드',
  journal: '매매일지',
  portfolio: '포트폴리오',
  holding: '보유 종목 상세',
  reports: '리포트',
  weekly: '주간 운용 리포트',
  holdingsReport: '포트폴리오 종합 리포트',
  stockReport: '종목 분석 리포트',
  market: '종목 및 시장 리포트',
  decision: '회차 판단 기록',
  auditDetails: '설정 변경 상세',
  assignment: '배정 추가와 수정',
  factor: '팩터 상세',
  strategy: '전략 상세',
  builder: '전략 만들기',
  combos: '규칙 조합 시험',
  candidates: '연구 후보',
  research: '새 백테스트',
  bar: '검증 기준',
  result: '백테스트 결과',
  replay: '회차 재생',
  compare: '실전과 재생 비교',
}
const parents: Record<string, string> = {
  order: 'orders',
  holding: 'portfolio',
  weekly: 'reports',
  holdingsReport: 'reports',
  stockReport: 'reports',
  market: 'reports',
  decision: 'log',
  auditDetails: 'audit',
  assignment: 'assign',
  factor: 'factors',
  strategy: 'strategies',
  builder: 'strategies',
  combos: 'strategies',
  candidates: 'strategies',
  research: 'backtests',
  bar: 'backtests',
  result: 'backtests',
  replay: 'log',
  compare: 'replay',
}
// What a screen needs in its address to show the same thing again when a link returns to it.
const context: Record<string, string[]> = {
  decision: ['run'],
  replay: ['run'],
  compare: ['run'],
  result: ['version'],
  research: ['version'],
  assign: ['account', 'date'],
  monitor: ['account', 'date'],
  daytrade: ['date'],
  settings: ['account'],
  alerts: ['account'],
}
// A sub-menu link keeps what both screens share, such as the chosen account.
export function tabLink(id: string, params?: URLSearchParams) {
  if (id === 'portfolioByAccount') {
    const account = params?.get('account')
    return '#/portfolio?' + new URLSearchParams(account ? { account } : { view: 'accounts' })
  }
  const query = new URLSearchParams()
  for (const key of context[id] ?? []) if (params?.get(key)) query.set(key, params.get(key)!)
  return '#/' + id + (query.size ? '?' + query : '')
}
const passed = ['run', 'version', 'account', 'date', 'order', 'kind', 'q', 'show', 'fill', 'day', 'type', 'factor', 'strategy', 'group']
// A screen that shows one record cannot be a return target without the id of that record.
const needs: Record<string, string> = { decision: 'run', replay: 'run', compare: 'run', order: 'order', journal: 'day', factor: 'factor', strategy: 'strategy' }
// Screens whose address carries the record in the path, not in the query.
const paths: Record<string, string> = { order: 'orders/', journal: 'journal/' }

export function titleOf(screen: string) {
  for (const section of sections)
    for (const group of section.groups) for (const [id, label] of group.links) if (id === screen) return label
  return detailTitles[screen] ?? ''
}
export function tabOf(screen: string) {
  let id = screen
  while (parents[id]) id = parents[id]
  return id
}
export function sectionOf(screen: string) {
  const tab = tabOf(screen)
  return sections.find((section) => section.groups.some((group) => group.links.some(([id]) => id === tab)))
}
// The trail comes from the address, so it is checked: known screens only, no repeats in a row, and a bounded length.
function trail(params: URLSearchParams, screen: string) {
  const steps = (params.get('from') ?? '')
    .split(',')
    .filter((id) => titleOf(id) && (!needs[id] || params.get(needs[id])))
    .filter((id, i, all) => id !== all[i - 1])
  while (steps.at(-1) === screen) steps.pop()
  return steps.slice(-6)
}
// Address of the next screen in a flow. It remembers every screen passed so far, in order.
export function onward(screen: string, target: string, params: URLSearchParams, query: Record<string, string> = {}) {
  const next = new URLSearchParams()
  for (const key of passed) if (params.get(key)) next.set(key, params.get(key)!)
  for (const [key, value] of Object.entries(query)) next.set(key, value)
  next.set('from', [...trail(params, screen), screen].join(','))
  return '#/' + target + '?' + next
}
// An order detail and a journal carry their record in the path, so their links are built here with the same trail as other screens.
function recordLink(screen: string, target: string, params: URLSearchParams, id: string, query: Record<string, string> = {}) {
  const link = new URL(onward(screen, target, params, { ...query, [needs[target]]: id }).slice(1), 'http://x')
  link.searchParams.delete(needs[target])
  return '#/' + paths[target] + id + link.search
}
export const orderLink = (screen: string, params: URLSearchParams, order: string) => recordLink(screen, 'order', params, order)
export const journalLink = (screen: string, params: URLSearchParams, day: string, query: Record<string, string> = {}) =>
  recordLink(screen, 'journal', params, day, query)
// A screen returns to the screen it was opened from. Opened directly, it returns to its parent in the menu tree.
export function backLink(screen: string, params: URLSearchParams): [string, string] | undefined {
  // A screen that is itself a menu item has no parent to return to.
  if (sections.some((section) => section.groups.some((group) => group.links.some(([id]) => id === screen)))) return undefined
  const from = trail(params, screen)
  const target = from.at(-1) ?? parents[screen]
  if (!target) return undefined
  const rest = from.slice(0, -1)
  const query = new URLSearchParams()
  for (const key of passed) {
    const value = params.get(key)
    // The id of a record travels only while a screen that shows that record is still ahead on the way back.
    const owner = Object.keys(needs).find((id) => needs[id] === key)
    if (!value || (owner && owner !== 'decision' && target !== owner && !rest.includes(owner)) || needs[target] === key && paths[target]) continue
    query.set(key, value)
  }
  if (rest.length) query.set('from', rest.join(','))
  const title = titleOf(target)
  const path = paths[target] ? paths[target] + params.get(needs[target]) : target
  return ['#/' + path + (query.size ? '?' + query : ''), title + (hasFinalConsonant(title) ? '으로' : '로')]
}
function hasFinalConsonant(text: string) {
  const code = text.charCodeAt(text.length - 1) - 0xac00
  if (code < 0 || code > 11171) return false
  const final = code % 28
  return final !== 0 && final !== 8
}
// Where a screen sits in the menu tree, from the top menu down to the screen itself.
const topAreas: Record<string, string> = { dashboard: '대시보드', journal: '대시보드', portfolio: '포트폴리오', reports: '리포트', login: '로그인' }
export function pathOf(screen: string) {
  const tab = tabOf(screen)
  const section = sectionOf(screen)
  const group = section?.groups.find((g) => g.links.some(([id]) => id === tab))
  const steps = section ? [section.label, group?.label ?? '', titleOf(tab)] : [topAreas[tab] ?? '']
  // Every screen between the menu item and this screen, such as the replay above a comparison.
  const chain: string[] = []
  for (let id = screen; id !== tab; id = parents[id]) chain.unshift(titleOf(id))
  if (!section && screen === tab && detailTitles[screen] && detailTitles[screen] !== topAreas[tab]) chain.push(titleOf(screen))
  steps.push(...chain)
  return steps.filter((step, i, all) => step && step !== all[i - 1])
}
