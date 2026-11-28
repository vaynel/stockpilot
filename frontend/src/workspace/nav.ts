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
// Detail screens that show one record keep the record id when a link returns to them.
const keyed: Record<string, string> = { decision: 'run', replay: 'run', compare: 'run', result: 'version' }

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
// A screen opened from another area returns there when the address carries `from`.
// A step inside a flow returns to its own parent and hands `from` on to it.
const steps = ['compare']
export function backLink(screen: string, params: URLSearchParams): [string, string] | undefined {
  const from = titleOf(params.get('from') ?? '') ? params.get('from')! : ''
  const step = steps.includes(screen)
  const target = from && !step ? from : parents[screen]
  if (!target) return undefined
  const query = new URLSearchParams()
  const id = keyed[target] && params.get(keyed[target])
  if (id) query.set(keyed[target], id)
  if (from && step) query.set('from', from)
  return ['#/' + target + (query.size ? '?' + query : ''), titleOf(target) + (/[가-힣]$/.test(titleOf(target)) && hasFinalConsonant(titleOf(target)) ? '으로' : '로')]
}
function hasFinalConsonant(text: string) {
  const code = text.charCodeAt(text.length - 1) - 0xac00
  const final = code % 28
  return final !== 0 && final !== 8
}
