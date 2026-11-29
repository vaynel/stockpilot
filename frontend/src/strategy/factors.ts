// A factor is one number per stock at one time. A strategy is conditions on factors.
// A model score has the same shape, so it is a factor too: it differs only in how the number is made.
export interface Factor {
  key: string
  name: string
  group: '가격' | '거래량' | '모멘텀' | '변동성' | '모델'
  kind: '계산식' | '모델 점수'
  source: string
  formula: string
  unit: string
  // How often a new value appears, and when it can first be used by a condition.
  period: string
  available: string
  version: string
  // Last day of the data a model was trained on. A backtest may only use a score whose model had not seen that day.
  trainedTo?: string
  ic?: number
  fifths?: number[]
  monthly?: number[]
  turnover?: number
}
export const baseFactors: Factor[] = [
  { key: 'ta.rsi', name: '상대강도지수', group: '모멘텀', kind: '계산식', source: 'TA-Lib', formula: '최근 14봉의 평균 상승분을 평균 상승분과 평균 하락분의 합으로 나눠 100을 곱한다', unit: '', period: '1분봉', available: '봉이 확정된 직후', version: 'v1', ic: 0.04, fifths: [-0.2, -0.1, 0.1, 0.2, 0.4], monthly: [0.03, 0.05, 0.02, 0.06, 0.04, 0.03], turnover: 58 },
  { key: 'ta.tema', name: '삼중 지수이동평균', group: '가격', kind: '계산식', source: 'TA-Lib', formula: '종가에 같은 기간의 지수이동평균을 세 번 적용한 값으로 3×E1 − 3×E2 + E3', unit: '원', period: '1분봉', available: '봉이 확정된 직후', version: 'v1', ic: 0.02, fifths: [0.0, 0.1, 0.1, 0.2, 0.2], monthly: [0.01, 0.03, 0.02, 0.02, 0.01, 0.03], turnover: 41 },
  { key: 'bar.volume', name: '봉 거래량', group: '거래량', kind: '계산식', source: 'StockPilot', formula: '확정된 봉 한 개의 거래량', unit: '주', period: '1분봉', available: '봉이 확정된 직후', version: 'v1', ic: 0.03, fifths: [-0.1, 0.0, 0.1, 0.2, 0.3], monthly: [0.02, 0.04, 0.03, 0.02, 0.03, 0.04], turnover: 66 },
  { key: 'qlib.roc_ratio', name: '과거 종가 대비 비율', group: '모멘텀', kind: '계산식', source: 'Qlib Alpha158', formula: 'N봉 전 종가를 현재 종가로 나눈 값', unit: '배', period: '일봉', available: '전날 장 마감 뒤', version: 'v1', ic: 0.05, fifths: [-0.3, -0.1, 0.1, 0.3, 0.5], monthly: [0.04, 0.06, 0.05, 0.03, 0.06, 0.05], turnover: 22 },
  { key: 'qlib.std_ratio', name: '종가 변동성 비율', group: '변동성', kind: '계산식', source: 'Qlib Alpha158', formula: '최근 N봉 종가의 표준편차를 현재 종가로 나눈 값', unit: '배', period: '일봉', available: '전날 장 마감 뒤', version: 'v1', ic: -0.03, fifths: [0.3, 0.2, 0.1, -0.1, -0.2], monthly: [-0.02, -0.04, -0.03, -0.02, -0.04, -0.03], turnover: 18 },
  { key: 'qlib.vma_ratio', name: '평균 대비 거래량', group: '거래량', kind: '계산식', source: 'Qlib Alpha158', formula: '현재 거래량을 최근 N봉 평균 거래량으로 나눈 값', unit: '배', period: '1분봉', available: '봉이 확정된 직후', version: 'v1', ic: 0.08, fifths: [-0.3, -0.1, 0.1, 0.4, 0.9], monthly: [0.07, 0.09, 0.06, 0.1, 0.08, 0.08], turnover: 62 },
  { key: 'lean.mom', name: '가격 모멘텀', group: '모멘텀', kind: '계산식', source: 'LEAN', formula: '현재 가격에서 N봉 전 가격을 뺀 값', unit: '원', period: '일봉', available: '전날 장 마감 뒤', version: 'v1', ic: 0.06, fifths: [-0.2, 0.0, 0.2, 0.3, 0.6], monthly: [0.05, 0.07, 0.04, 0.06, 0.07, 0.06], turnover: 25 },
  { key: 'alphalens.open_gap', name: '시초 갭', group: '가격', kind: '계산식', source: 'Alphalens 예제', formula: '당일 시가에서 전 거래일 종가를 뺀 값을 전 거래일 종가로 나눈 값', unit: '%', period: '하루 한 번', available: '당일 시가를 받은 직후', version: 'v1', ic: 0.01, fifths: [0.1, 0.0, 0.0, 0.1, 0.1], monthly: [0.0, 0.02, -0.01, 0.01, 0.02, 0.01], turnover: 88 },
]
const key = 'stockpilot:demo:factors:v1'
export function customFactors(): Factor[] {
  try {
    const stored = JSON.parse(localStorage.getItem(key) ?? '[]')
    return Array.isArray(stored) ? stored : []
  } catch {
    return []
  }
}
export const allFactors = () => [...baseFactors, ...customFactors()]
export function addFactor(factor: Factor) {
  localStorage.setItem(key, JSON.stringify([...customFactors().filter((f) => f.key !== factor.key), factor]))
  window.dispatchEvent(new Event('strategychange'))
}
export const factorOf = (id: string) => allFactors().find((f) => f.key === id)

// One line of a strategy: a factor, how it is read, and the number it is held against.
// `순위` reads the factor across the whole stock group at one time, which a model score usually needs.
export interface Condition {
  factor: string
  kind: '비교' | '순위'
  op: '이상' | '이하' | '상향 돌파' | '하향 돌파' | '상위' | '하위'
  value: number
}
export const conditionOps = { 비교: ['이상', '이하', '상향 돌파', '하향 돌파'], 순위: ['상위', '하위'] } as const
export function conditionText(c: Condition) {
  const f = factorOf(c.factor)
  const name = f?.name ?? c.factor
  return c.kind === '순위' ? name + ' 그룹 안 ' + c.op + ' ' + c.value + '종목' : name + ' ' + c.value + (f?.unit ?? '') + ' ' + c.op
}
// The factor each ready-made rule reads, so the factor screen can say which strategies use it.
export const ruleFactors: Record<string, string[]> = { volume: ['qlib.vma_ratio'], ma: ['ta.tema'], pullback: ['ta.tema', 'qlib.roc_ratio'], maexit: ['ta.tema'], target: [], time: [] }
