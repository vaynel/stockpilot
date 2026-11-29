import { useMemo, useSyncExternalStore } from 'react'
import { balances, portfolioFor } from '../portfolioData'
import { sampleDate } from '../orders'
import { readGroups } from '../workspace/state'
import { conditionText, ruleFactors } from './factors'
import type { Condition } from './factors'

// Research objects carry no account. An assignment is the first record that does.
export type ValidationStatus = '통과' | '미달' | '미검증' | '만료'
export type Verdict = '채택' | '보류' | '기각'
export type Side = '매수' | '매도'

export interface Criterion {
  label: string
  threshold: string
  value: string
  pass: boolean
}
export interface Backtest {
  symbol: string
  period: string
  bar: string
  netReturn: string
  baseline: string
  drawdown: string
  trades: number
  criteria: Criterion[]
}
export interface Version {
  id: string
  strategy: string
  label: string
  change: string
  status: ValidationStatus
  validatedOn: string
  verdict: Verdict | ''
  reason: string
  backtest: Backtest
  // Numbers of the rules this version runs with, when they differ from the defaults.
  params?: Record<string, number[]>
}
// A strategy is one combination of rules: when to buy and when to sell. It is tested, adopted and
// assigned as one unit, so a position always has a way out. `entry` is empty for a strategy that only
// sells stocks the investor bought by hand.
export interface Strategy {
  id: string
  name: string
  summary: string
  entry: string
  exit: string
  // A strategy built from conditions on factors, instead of one ready-made rule for each side.
  conditions?: { entry: Condition[]; exit: Condition[]; takeProfit: number; stopLoss: number; closeAt: string }
}
export interface Rule {
  id: string
  name: string
  text: string
}
// An assignment is a standing approval: this account may run this version on this stock, up to this amount,
// from `date` on, until it is changed. It is not entered again each trading day.
export interface Assignment {
  id: string
  account: string
  // First trading day it applies to.
  date: string
  session: string
  version: string
  // Id of the stock group it trades.
  code: string
  amount: number
  // Realized loss in one day that stops this assignment for the rest of that day.
  lossLimit: number
  // What happens when the version passes its weekly check again after failing it.
  resume: '자동' | '확인'
  paused: boolean
  // A paper assignment decides and records like a real one but sends no order.
  mode: '모의' | '실전'
}
// A run keeps what was true when it was decided. Editing an assignment later must not rewrite it.
export interface Run {
  id: string
  assignment: string
  account: string
  session: string
  version: string
  code: string
  allocated: number
  decidedAt: string
  side: Side
  quantity: number
  basePrice: number
  result: string
  order: string
  evidence: [string, string][]
  replay: { ready: boolean; missing?: string; rows: [string, string, string][] }
}

export const tradingDays = [
  { date: sampleDate, label: '11월 27일 (오늘)' },
  { date: '2026-11-30', label: '11월 30일 (다음 거래일)' },
]
export const sessions = ['09:30', '10:00', '14:30']
export const accounts = balances.map((b) => ({
  name: b.account,
  label: b.account + ' •• ' + b.suffix,
  key: b.account === '키움증권' ? 'kiwoom' : 'korea',
}))
export const stocks = [
  { code: '000660', name: 'SK하이닉스', price: 245000, change: 1.24 },
  { code: '005930', name: '삼성전자', price: 84500, change: -0.35 },
  { code: '005380', name: '현대차', price: 218000, change: 0.46 },
  { code: '033780', name: 'KT&G', price: 110000, change: -0.9 },
  { code: '035420', name: 'NAVER', price: 201500, change: 2.03 },
  { code: '000270', name: '기아', price: 97800, change: 0.1 },
  { code: '051910', name: 'LG화학', price: 312000, change: -1.42 },
  { code: '068270', name: '셀트리온', price: 176300, change: 0.74 },
]
export const stock = (code: string) => stocks.find((s) => s.code === code)
// An assignment names a group of stocks, not one stock: nobody can enter every stock by hand.
// The feed carries a limited number of stocks in real time, so a group is a bounded list.
export const feedLimit = 100
const presetGroups = [
  { id: 'holdings', name: '보유 종목', note: '이 계좌가 보유한 종목' },
  { id: 'kospi30', name: '코스피 Top 30', note: '시가총액 상위 30종목', count: 30 },
  { id: 'kospi100', name: '코스피 Top 100', note: '시가총액 상위 100종목', count: 100 },
]
// The name of what an assignment trades. Records saved before groups existed hold one stock code.
// Groups an assignment can trade: the investor's own watch groups first, then the ready-made ones.
export const stockGroups = () => [...readGroups().map((g) => ({ id: g.id, name: g.name, note: '관심 그룹, ' + g.codes.length + '종목' })), ...presetGroups]
export const targetName = (id: string) => stockGroups().find((g) => g.id === id)?.name ?? stock(id)?.name ?? id

// Rules are the parts. Research tries every pair of them and a pair that holds up becomes a strategy.
export const entryRules: Rule[] = [
  { id: 'volume', name: '거래량 돌파', text: '거래량이 평소의 1.5배로 늘며 직전 고점을 넘으면 매수' },
  { id: 'ma', name: '이동평균 돌파', text: '가격이 20분 이동평균을 아래에서 위로 넘으면 매수' },
  { id: 'pullback', name: '눌림목 반등', text: '급락한 뒤 기준선을 다시 회복하면 매수' },
]
export const exitRules: Rule[] = [
  { id: 'target', name: '목표가와 손절', text: '평균 단가 +3%에서 익절, -2%에서 손절' },
  { id: 'maexit', name: '이동평균 이탈', text: '가격이 20분 이동평균 아래로 내려가면 매도' },
  { id: 'time', name: '시간 청산', text: '14:50에 남은 수량을 모두 매도' },
]
// The numbers of a rule that a new version can change, and the sentence they make.
export const ruleSpecs: Record<string, { fields: [string, number, string][]; text: (p: number[]) => string }> = {
  volume: { fields: [['거래량 배수', 1.5, '배']], text: (p) => '거래량이 평소의 ' + p[0] + '배로 늘며 직전 고점을 넘으면 매수' },
  ma: { fields: [['이동평균 길이', 20, '분']], text: (p) => '가격이 ' + p[0] + '분 이동평균을 아래에서 위로 넘으면 매수' },
  pullback: { fields: [['기준선 길이', 20, '분']], text: (p) => '급락한 뒤 ' + p[0] + '분 기준선을 다시 회복하면 매수' },
  target: { fields: [['익절', 3, '%'], ['손절', 2, '%']], text: (p) => '평균 단가 +' + p[0] + '%에서 익절, -' + p[1] + '%에서 손절' },
  maexit: { fields: [['이동평균 길이', 20, '분']], text: (p) => '가격이 ' + p[0] + '분 이동평균 아래로 내려가면 매도' },
  time: { fields: [['청산 시각', 1450, '시분']], text: (p) => String(Math.floor(p[0] / 100)).padStart(2, '0') + ':' + String(p[0] % 100).padStart(2, '0') + '에 남은 수량을 모두 매도' },
}
export const ruleOf = (id: string) => [...entryRules, ...exitRules].find((r) => r.id === id)
// The sentence of a rule with the numbers of one version.
export const ruleText = (id: string, params?: Record<string, number[]>) => (ruleSpecs[id] ? ruleSpecs[id].text(params?.[id] ?? ruleSpecs[id].fields.map((f) => f[1])) : (ruleOf(id)?.text ?? ''))
export const strategies: Strategy[] = [
  { id: 'volume', name: '거래량 돌파', summary: '거래량이 늘며 직전 고점을 넘을 때 사고, 목표가나 손절선에 닿으면 판다.', entry: 'volume', exit: 'target' },
  { id: 'rebound', name: '가격 회복', summary: '급락 뒤 기준선을 회복할 때 사고, 이동평균을 이탈하면 판다.', entry: 'pullback', exit: 'maexit' },
  { id: 'target', name: '목표가 매도', summary: '직접 산 보유 종목이 목표가나 손절선에 닿으면 판다.', entry: '', exit: 'target' },
]
// One trial of a pair of rules. `chosen` is the period the pair was picked on and `confirm` is a later
// period it never saw: a pair that only did well by luck fails there.
export interface Trial {
  entry: string
  exit: string
  chosen: number
  confirm: number
  drawdown: number
  trades: number
}
export const trialPeriods = { chosen: '2026.11.02 ~ 2026.11.20', confirm: '2026.11.23 ~ 2026.11.27' }
export const trials: Trial[] = [
  { entry: 'volume', exit: 'target', chosen: 2.4, confirm: 1.1, drawdown: 1.2, trades: 12 },
  { entry: 'volume', exit: 'maexit', chosen: 1.6, confirm: 0.4, drawdown: 1.9, trades: 14 },
  { entry: 'volume', exit: 'time', chosen: 3.1, confirm: -0.8, drawdown: 2.6, trades: 18 },
  { entry: 'ma', exit: 'target', chosen: 0.9, confirm: 0.3, drawdown: 1.4, trades: 11 },
  { entry: 'ma', exit: 'maexit', chosen: 0.2, confirm: -0.1, drawdown: 2.2, trades: 16 },
  { entry: 'ma', exit: 'time', chosen: -0.4, confirm: -0.6, drawdown: 2.9, trades: 19 },
  { entry: 'pullback', exit: 'target', chosen: 1.8, confirm: 0.9, drawdown: 1.6, trades: 9 },
  { entry: 'pullback', exit: 'maexit', chosen: 1.3, confirm: 0.6, drawdown: 1.8, trades: 14 },
  { entry: 'pullback', exit: 'time', chosen: 0.7, confirm: 0.2, drawdown: 3.4, trades: 21 },
]
// Why a pair cannot become a strategy, or '' when it holds up in both periods.
export function trialFault(t: Trial) {
  if (t.chosen <= 0) return '고른 기간 손실'
  if (t.confirm <= 0) return '확인 기간 손실'
  if (t.drawdown > 3) return '낙폭 3% 초과'
  if (t.trades < 10) return '거래 10건 미만'
  return ''
}

const period = '2026.11.02 ~ 2026.11.27'
function backtest(symbol: string, net: number, base: number, dd: number, trades: number): Backtest {
  const pct = (n: number) => (n > 0 ? '+' : n < 0 ? '−' : '') + Math.abs(n).toFixed(2) + '%'
  return {
    symbol,
    period,
    bar: '1분',
    netReturn: pct(net),
    baseline: pct(base),
    drawdown: pct(-dd),
    trades,
    criteria: [
      { label: '기준 대비 순수익률', threshold: '기준 전략보다 높음', value: pct(net - base), pass: net > base },
      { label: '최대 낙폭', threshold: '3.00% 이내', value: pct(-dd), pass: dd <= 3 },
      { label: '청산 완료 거래 수', threshold: '10건 이상', value: trades + '건', pass: trades >= 10 },
    ],
  }
}
const seedVersions: Version[] = [
  { id: 'volume@1.2', strategy: 'volume', label: 'v1.2', change: '거래량 기준 1.5배', status: '통과', validatedOn: '2026-11-27', verdict: '채택', reason: '세 기준을 모두 통과했다.', backtest: backtest('SK하이닉스', 2.4, 1.1, 1.2, 12) },
  { id: 'volume@1.3', strategy: 'volume', label: 'v1.3', change: '거래량 기준 2.0배로 강화', status: '미검증', validatedOn: '', verdict: '', reason: '', backtest: backtest('SK하이닉스', 2.9, 1.1, 0.9, 11) },
  { id: 'rebound@2.0', strategy: 'rebound', label: 'v2.0', change: '기준선 20분 이동평균', status: '통과', validatedOn: '2026-11-24', verdict: '채택', reason: '낙폭 기준 안에서 손실을 줄였다.', backtest: backtest('현대차', 1.3, 0.6, 1.8, 14) },
  { id: 'rebound@2.1', strategy: 'rebound', label: 'v2.1', change: '기준선 5분 이동평균', status: '미검증', validatedOn: '', verdict: '', reason: '', backtest: backtest('현대차', 0.4, 0.6, 3.4, 21) },
  { id: 'target@1.1', strategy: 'target', label: 'v1.1', change: '목표가 평균 단가 +3%', status: '통과', validatedOn: '2026-11-25', verdict: '채택', reason: '기준 전략보다 순수익률이 높았다.', backtest: backtest('KT&G', 1.9, 1.2, 0.7, 10) },
]
const seedAssignments: Assignment[] = [
  { id: 'a-1', account: '키움증권', date: sampleDate, session: '09:30', version: 'volume@1.2', code: 'watch', amount: 1_000_000, lossLimit: 30_000, resume: '자동', paused: false, mode: '실전' },
  { id: 'a-2', account: '키움증권', date: sampleDate, session: '10:00', version: 'rebound@2.0', code: 'holdings', amount: 500_000, lossLimit: 15_000, resume: '자동', paused: false, mode: '실전' },
  { id: 'a-3', account: '키움증권', date: sampleDate, session: '14:30', version: 'target@1.1', code: 'holdings', amount: 300_000, lossLimit: 10_000, resume: '확인', paused: false, mode: '실전' },
]
export const runs: Run[] = [
  {
    id: 'r-1', assignment: 'a-1', account: '키움증권', session: '09:30', version: 'volume@1.2', code: '000660', allocated: 1_000_000, decidedAt: '09:30:00', side: '매수', quantity: 2, basePrice: 245000, result: '전량 체결', order: 'sp-1127-01',
    evidence: [['관측 거래량과 기준', '1.8배, 기준 1.5배'], ['1회 주문 한도', '1,000,000원'], ['전송 직전 한도 검사', '통과']],
    replay: { ready: true, rows: [['선정 종목', 'SK하이닉스', 'SK하이닉스'], ['전략 신호', '▲ 매수', '▲ 매수'], ['주문 수량', '2주', '2주'], ['체결가', '245,000원', '245,100원'], ['체결 금액', '490,000원', '490,200원']] },
  },
  {
    id: 'r-2', assignment: 'a-2', account: '키움증권', session: '10:00', version: 'rebound@2.0', code: '005380', allocated: 500_000, decidedAt: '10:12:20', side: '매도', quantity: 1, basePrice: 218000, result: '전량 체결', order: 'sp-1127-02',
    evidence: [['기준선과 현재가', '219,400원, 218,000원'], ['매도 가능 수량', '5주'], ['전송 직전 수량 검사', '통과']],
    replay: { ready: false, missing: '당시 후보 순위가 저장되지 않아 재생할 수 없습니다.', rows: [] },
  },
  {
    id: 'r-3', assignment: 'a-3', account: '키움증권', session: '14:30', version: 'target@1.1', code: '033780', allocated: 300_000, decidedAt: '14:50:10', side: '매도', quantity: 2, basePrice: 110000, result: '전량 체결', order: 'sp-1127-04',
    evidence: [['목표가와 현재가', '109,695원, 110,000원'], ['매도 가능 수량', '8주'], ['전송 직전 수량 검사', '통과']],
    replay: { ready: true, rows: [['선정 종목', 'KT&G', 'KT&G'], ['전략 신호', '▼ 매도', '▼ 매도'], ['주문 수량', '2주', '2주'], ['체결가', '110,000원', '110,000원'], ['체결 금액', '220,000원', '220,000원']] },
  },
]

const key = 'stockpilot:demo:strategy:v2'
interface Stored {
  versions: Record<string, Pick<Version, 'status' | 'validatedOn' | 'verdict' | 'reason'>>
  assignments: Assignment[]
  // Strategies the investor made from a pair of rules that held up in a trial.
  custom?: Strategy[]
  // Versions the investor made by changing the numbers of a rule.
  revisions?: Version[]
}
// The first version of a strategy made from a trial carries the numbers of that trial.
function trialVersion(s: Strategy): Version {
  const t = trials.find((x) => x.entry === s.entry && x.exit === s.exit)!
  return { id: s.id + '@1.0', strategy: s.id, label: 'v1.0', change: '규칙 조합 시험에서 등록', status: '통과', validatedOn: sampleDate, verdict: '', reason: '', backtest: backtest('관심종목', t.chosen, 1.1, t.drawdown, t.trades) }
}
export function registerTrial(t: Trial) {
  const id = 'c-' + t.entry + '-' + t.exit
  const strategy: Strategy = { id, name: ruleOf(t.entry)!.name + '와 ' + ruleOf(t.exit)!.name, summary: ruleOf(t.entry)!.text + '하고, ' + ruleOf(t.exit)!.text + '한다.', entry: t.entry, exit: t.exit }
  write((s) => ({ ...s, custom: [...(s.custom ?? []).filter((c) => c.id !== id), strategy] }))
  return id + '@1.0'
}
// A change of a number makes a new version. It starts unverified, so it cannot be assigned until it is tested and adopted.
export function addRevision(from: Version, siblings: Version[], params: Record<string, number[]>, change: string) {
  const minors = siblings.filter((v) => v.strategy === from.strategy).map((v) => Number(v.label.split('.')[1] ?? 0))
  const label = from.label.split('.')[0] + '.' + (Math.max(...minors) + 1)
  const version: Version = { ...from, id: from.strategy + '@' + label.slice(1), label, change, status: '미검증', validatedOn: '', verdict: '', reason: '', params }
  write((s) => ({ ...s, revisions: [...(s.revisions ?? []), version] }))
  return version.id
}
// What a strategy does, in words: when it buys and when it sells, with the numbers of one version.
export function entryText(s: Strategy, params?: Record<string, number[]>) {
  if (s.conditions) return s.conditions.entry.map(conditionText).join(', 그리고 ') + '이면 매수'
  return s.entry ? ruleText(s.entry, params) : '직접 산 보유 종목에만 적용'
}
export function exitText(s: Strategy, params?: Record<string, number[]>) {
  if (!s.conditions) return ruleText(s.exit, params)
  const c = s.conditions
  return [...c.exit.map(conditionText), '평균 단가 +' + c.takeProfit + '%에서 익절', '-' + c.stopLoss + '%에서 손절', ...(c.closeAt ? [c.closeAt + '에 모두 매도'] : [])].join(', ')
}
export const factorsOf = (s: Strategy) => (s.conditions ? [...s.conditions.entry, ...s.conditions.exit].map((c) => c.factor) : [...(ruleFactors[s.entry] ?? []), ...(ruleFactors[s.exit] ?? [])])
// A strategy made in the builder starts with one unverified version. Its example result comes from its conditions.
export function registerStrategy(name: string, conditions: NonNullable<Strategy['conditions']>) {
  const id = 'u-' + crypto.randomUUID().slice(0, 8)
  const strategy: Strategy = { id, name, summary: '', entry: '', exit: '', conditions }
  const seed = [...JSON.stringify(conditions)].reduce((sum, ch, i) => (sum + ch.charCodeAt(0) * (i + 3)) % 997, 5)
  const version: Version = { id: id + '@1.0', strategy: id, label: 'v1.0', change: '전략 만들기에서 등록', status: '미검증', validatedOn: '', verdict: '', reason: '', backtest: backtest('관심종목', 0.6 + (seed % 22) / 10, 1.1, 1 + (seed % 26) / 10, 8 + (seed % 12)) }
  write((s) => ({ ...s, custom: [...(s.custom ?? []), strategy], revisions: [...(s.revisions ?? []), version] }))
  return version.id
}
const allStrategies = (stored: Stored) => [...strategies, ...(stored.custom ?? [])]
// True once an assignment applies to today's sessions. A newer one starts on the next trading day.
export const locked = (a: Pick<Assignment, 'date'>) => a.date <= sampleDate
export const nextDay = '2026-11-30'
export const knownDay = (date: string | null, fallback: string) => (tradingDays.some((d) => d.date === date) ? date! : fallback)
function read(raw: string | null): Stored {
  try {
    const stored = raw ? JSON.parse(raw) : null
    if (stored && Array.isArray(stored.assignments))
      return {
        versions: stored.versions ?? {},
        custom: stored.custom ?? [],
        revisions: stored.revisions ?? [],
        // Records saved before the safeguards existed get the defaults.
        assignments: stored.assignments.map((a: Assignment) => ({ ...a, lossLimit: a.lossLimit ?? Math.round(a.amount * 0.03), resume: a.resume ?? '자동', paused: a.paused ?? false, mode: a.mode ?? '실전' })),
      }
  } catch {
    // Fall through to the seed data.
  }
  return { versions: {}, assignments: seedAssignments }
}
function snapshot() {
  try {
    return localStorage.getItem(key)
  } catch {
    return null
  }
}
function subscribe(callback: () => void) {
  window.addEventListener('storage', callback)
  window.addEventListener('strategychange', callback)
  return () => {
    window.removeEventListener('storage', callback)
    window.removeEventListener('strategychange', callback)
  }
}
function write(change: (stored: Stored) => Stored) {
  localStorage.setItem(key, JSON.stringify(change(read(snapshot()))))
  window.dispatchEvent(new Event('strategychange'))
}
export function useStrategyData() {
  const raw = useSyncExternalStore(subscribe, snapshot)
  return useMemo(() => {
    const stored = read(raw)
    const versions = [...seedVersions, ...(stored.custom ?? []).filter((c) => !c.conditions).map(trialVersion), ...(stored.revisions ?? [])].map((v) => ({ ...v, ...stored.versions[v.id] }))
    return { versions, assignments: stored.assignments, strategies: allStrategies(stored) }
  }, [raw])
}

// A backtest run records the verdict of the three criteria. An adopted version keeps its adoption decision
// whatever the result, so the weekly check can stop it and start it again without a new decision:
// a failing version sends no orders, and it runs again once it passes. An assignment set to resume
// only after a look is paused when its version fails, and stays paused until the investor resumes it.
export function recordBacktest(version: Version, passed = version.backtest.criteria.every((c) => c.pass)) {
  const status: ValidationStatus = passed ? '통과' : '미달'
  write((s) => ({
    ...s,
    versions: { ...s.versions, [version.id]: { status, validatedOn: sampleDate, verdict: version.verdict, reason: version.reason } },
    assignments: s.assignments.map((a) => (status !== '통과' && a.version === version.id && a.resume === '확인' ? { ...a, paused: true } : a)),
  }))
  return status
}
// The check runs every week. This is the day of the next one.
export function nextCheck(version: Version) {
  if (!version.validatedOn) return ''
  const day = new Date(Date.parse(version.validatedOn + 'T00:00:00Z') + 7 * 86_400_000)
  return day.toISOString().slice(0, 10).replaceAll('-', '.')
}
export function recordVerdict(version: Version, verdict: Verdict, reason: string) {
  write((s) => ({
    ...s,
    versions: { ...s.versions, [version.id]: { status: version.status, validatedOn: version.validatedOn, verdict, reason } },
  }))
}
// A change applies from the next session. Sessions that already ran keep their own record in `runs`.
export function saveAssignment(assignment: Omit<Assignment, 'id'> & { id?: string }) {
  const id = assignment.id ?? 'a-' + crypto.randomUUID().slice(0, 8)
  write((s) => ({ ...s, assignments: [...s.assignments.filter((a) => a.id !== id), { ...assignment, id }] }))
  return id
}
export function removeAssignment(id: string) {
  write((s) => ({ ...s, assignments: s.assignments.filter((a) => a.id !== id) }))
}

export const assignable = (v: Version) => v.status === '통과' && v.verdict === '채택'
// An assignment sends no orders while its version fails the check or is not adopted.
export function blocked(a: Assignment, versions: Version[]) {
  const version = versions.find((v) => v.id === a.version)
  return !!version && !assignable(version)
}
export function blockedReason(v: Version) {
  if (v.status === '미검증') return '백테스트를 실행하지 않았습니다.'
  if (v.status === '미달') return '검증 기준에 미달했습니다.'
  if (v.status === '만료') return '검증 유효 기간이 지났습니다.'
  if (v.verdict !== '채택') return v.verdict ? v.verdict + '한 버전입니다.' : '채택 여부를 기록하지 않았습니다.'
  return ''
}
export function versionName(versions: Version[], id: string) {
  const v = versions.find((item) => item.id === id)
  return v ? (allStrategies(read(snapshot())).find((s) => s.id === v.strategy)?.name ?? v.strategy) + ' ' + v.label : id
}
// Budget text is owned by the account settings: "정액 3,000,000원" or "비율 30%".
export function budgetOf(account: string, budget: string) {
  const number = Number(budget.replace(/[^0-9.]/g, ''))
  return budget.startsWith('비율') ? Math.floor((portfolioFor(account).total * number) / 100) : number
}
export const runOf = (assignment: string) => runs.find((r) => r.assignment === assignment)
export const cashOf = (account: string) => balances.find((b) => b.account === account)?.cash ?? 0
// One message shown once on the next screen, for example after a save.
export function flash(message: string) {
  sessionStorage.setItem('stockpilot:flash', message)
}
export const readFlash = () => sessionStorage.getItem('stockpilot:flash') ?? ''
export const clearFlash = () => sessionStorage.removeItem('stockpilot:flash')
export const dayLabel = (date: string) => tradingDays.find((d) => d.date === date)?.label ?? date
