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
    { label: '자동매매 운용', links: [['monitor', '오늘의 운용'], ['assign', '전략 배정']] },
    { label: '전략 연구', links: [['strategies', '전략 목록'], ['research', '퀀트 연구'], ['watch', '관심종목']] },
  ],
}
const sections = [logSection, strategySection]

export const detailTitles: Record<string, string> = {
  decision: '회차 판단 기록',
  auditDetails: '설정 변경 상세',
  assignment: '배정 추가와 수정',
  result: '백테스트 결과',
  replay: '회차 재생',
  compare: '실전과 재생 비교',
}
const parents: Record<string, string> = {
  decision: 'log',
  auditDetails: 'audit',
  assignment: 'assign',
  result: 'research',
  replay: 'research',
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
}
const passed = ['run', 'version', 'account', 'date']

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
const trail = (params: URLSearchParams) => (params.get('from') ?? '').split(',').filter(titleOf)
// Address of the next screen in a flow. It remembers every screen passed so far, in order.
export function onward(screen: string, target: string, params: URLSearchParams, query: Record<string, string> = {}) {
  const next = new URLSearchParams()
  for (const key of passed) if (params.get(key)) next.set(key, params.get(key)!)
  for (const [key, value] of Object.entries(query)) next.set(key, value)
  next.set('from', [...trail(params), screen].join(','))
  return '#/' + target + '?' + next
}
// A screen returns to the screen it was opened from. Opened directly, it returns to its parent in the menu tree.
export function backLink(screen: string, params: URLSearchParams): [string, string] | undefined {
  const from = trail(params)
  const target = from.at(-1) ?? parents[screen]
  if (!target) return undefined
  const query = new URLSearchParams()
  for (const key of context[target] ?? []) if (params.get(key)) query.set(key, params.get(key)!)
  if (from.length > 1) query.set('from', from.slice(0, -1).join(','))
  const title = titleOf(target)
  return ['#/' + target + (query.size ? '?' + query : ''), title + (hasFinalConsonant(title) ? '으로' : '로')]
}
function hasFinalConsonant(text: string) {
  const code = text.charCodeAt(text.length - 1) - 0xac00
  if (code < 0 || code > 11171) return false
  const final = code % 28
  return final !== 0 && final !== 8
}
