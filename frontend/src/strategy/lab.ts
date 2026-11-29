import { useMemo, useSyncExternalStore } from 'react'
import { fills, sampleDate } from '../orders'
import { runs, stocks } from './model'
import type { Backtest, Version } from './model'

// What a backtest run is done with. The same settings and the same data give the same result again.
export interface RunSettings {
  group: string
  start: string
  end: string
  bar: '1분' | '5분' | '일'
  capital: number
  // Fee and tax of one round trip, in percent of the traded amount.
  cost: number
  fill: '다음 봉 시가' | '신호 가격'
}
export const defaultSettings: RunSettings = { group: 'watch', start: '2026-11-02', end: sampleDate, bar: '1분', capital: 10_000_000, cost: 0.25, fill: '다음 봉 시가' }
// The bar a version must clear. The investor sets it before a version is judged, not after.
export interface Bar {
  maxDrawdown: number
  minTrades: number
  minExcess: number
  minWinRate: number
}
export const defaultBar: Bar = { maxDrawdown: 3, minTrades: 10, minExcess: 0, minWinRate: 40 }
export interface Execution {
  id: string
  version: string
  day: string
  purpose: '최초 검증' | '주간 재검증' | '수동 실행'
  settings: RunSettings
  net: number
  base: number
  drawdown: number
  trades: number
  winRate: number
  average: number
  profitFactor: number
  symbols: number
  passed: boolean
}
interface Stored {
  bar: Bar
  executions: Execution[]
}
const key = 'stockpilot:demo:lab:v1'
const number = (text: string) => Number(text.replace('−', '-').replace(/[^0-9.-]/g, ''))
// A small repeatable number from a text, so the example rows are the same on every load.
const seedOf = (text: string) => [...text].reduce((sum, ch, i) => (sum + ch.charCodeAt(0) * (i + 7)) % 9973, 17)
function measure(version: Version, settings: RunSettings, shift = 0): Omit<Execution, 'id' | 'day' | 'purpose' | 'passed'> {
  const test = version.backtest
  const seed = seedOf(version.id)
  // A higher cost and a later fill both take from the result, as they would in a real run.
  const drag = (settings.cost - defaultSettings.cost) * 2 + (settings.fill === '신호 가격' ? -0.15 : 0)
  const net = Math.round((number(test.netReturn) - drag + shift) * 100) / 100
  const winRate = 45 + (seed % 20) + Math.round(shift * 4)
  const average = Math.round((net / test.trades) * 100) / 100
  return {
    version: version.id,
    settings,
    net,
    base: number(test.baseline),
    drawdown: Math.round((Math.abs(number(test.drawdown)) - shift / 4) * 100) / 100,
    trades: test.trades,
    winRate,
    average,
    profitFactor: Math.round((1 + Math.max(net, -0.8) / 2 + (seed % 5) / 10) * 100) / 100,
    symbols: Math.min(test.trades, 2 + (seed % 3)),
  }
}
export function judge(e: Pick<Execution, 'net' | 'base' | 'drawdown' | 'trades' | 'winRate'>, bar: Bar) {
  const pct = (n: number) => (n > 0 ? '+' : n < 0 ? '−' : '') + Math.abs(n).toFixed(2) + '%'
  const rows = [
    { label: '기준 대비 순수익률', threshold: '기준 전략보다 ' + bar.minExcess.toFixed(2) + '%p 넘게 높음', value: pct(e.net - e.base), pass: e.net - e.base > bar.minExcess },
    { label: '최대 낙폭', threshold: bar.maxDrawdown.toFixed(2) + '% 이내', value: pct(-e.drawdown), pass: e.drawdown <= bar.maxDrawdown },
    { label: '청산 완료 거래 수', threshold: bar.minTrades + '건 이상', value: e.trades + '건', pass: e.trades >= bar.minTrades },
    { label: '승률', threshold: bar.minWinRate + '% 이상', value: e.winRate + '%', pass: e.winRate >= bar.minWinRate },
  ]
  return { rows, passed: rows.every((r) => r.pass) }
}
// Two earlier weekly runs for a version that was already verified, so its history is not empty.
function seedExecutions(versions: Version[], bar: Bar): Execution[] {
  return versions
    .filter((v) => v.status !== '미검증')
    .flatMap((v) =>
      [
        ['2026-11-13', '최초 검증', -0.4],
        ['2026-11-20', '주간 재검증', 0.2],
        [v.validatedOn || sampleDate, '주간 재검증', 0],
      ].map(([day, purpose, shift], i) => {
        const m = measure(v, { ...defaultSettings, end: day as string }, shift as number)
        return { ...m, id: 'x-' + v.id + '-' + i, day: day as string, purpose: purpose as Execution['purpose'], passed: judge(m, bar).passed }
      }),
    )
}
function read(raw: string | null): Stored {
  try {
    const stored = raw ? JSON.parse(raw) : null
    if (stored && stored.bar) return { bar: { ...defaultBar, ...stored.bar }, executions: stored.executions ?? [] }
  } catch {
    // Fall through to the defaults.
  }
  return { bar: defaultBar, executions: [] }
}
const snapshot = () => {
  try {
    return localStorage.getItem(key)
  } catch {
    return null
  }
}
function subscribe(callback: () => void) {
  window.addEventListener('storage', callback)
  window.addEventListener('labchange', callback)
  return () => {
    window.removeEventListener('storage', callback)
    window.removeEventListener('labchange', callback)
  }
}
function write(change: (stored: Stored) => Stored) {
  localStorage.setItem(key, JSON.stringify(change(read(snapshot()))))
  window.dispatchEvent(new Event('labchange'))
}
export function useLab(versions: Version[]) {
  const raw = useSyncExternalStore(subscribe, snapshot)
  return useMemo(() => {
    const stored = read(raw)
    const executions = [...seedExecutions(versions, stored.bar), ...stored.executions].sort((a, b) => a.day.localeCompare(b.day))
    return { bar: stored.bar, executions }
  }, [raw, versions])
}
export const saveBar = (bar: Bar) => write((s) => ({ ...s, bar }))
// Runs the version with the settings and keeps the record. Returns whether it cleared the bar.
export function execute(version: Version, settings: RunSettings, purpose: Execution['purpose']) {
  const stored = read(snapshot())
  const m = measure(version, settings)
  const execution: Execution = { ...m, id: 'x-' + crypto.randomUUID().slice(0, 8), day: sampleDate, purpose, passed: judge(m, stored.bar).passed }
  write((s) => ({ ...s, executions: [...s.executions, execution] }))
  return execution
}

// The trades of one run: where it bought, where it sold and why it sold.
export interface Trade {
  id: string
  name: string
  code: string
  inAt: string
  inPrice: number
  outAt: string
  outPrice: number
  reason: string
  quantity: number
  profit: number
  checks: [string, string, boolean][]
}
export function tradesOf(e: Execution, exitReasons: string[], entryChecks: string[]): Trade[] {
  const seed = seedOf(e.id + e.version)
  const wins = Math.round((e.trades * e.winRate) / 100)
  return Array.from({ length: e.trades }, (_, i) => {
    const s = stocks[(seed + i * 3) % stocks.length]
    const win = (i * 7 + seed) % e.trades < wins
    const move = (win ? 1 : -1) * (0.6 + ((seed + i * 7) % 24) / 10)
    const day = 3 + ((seed + i * 2) % 22)
    const hour = 9 + ((seed + i) % 5)
    const quantity = Math.max(1, Math.floor(e.settings.capital / 10 / s.price))
    const outPrice = Math.round((s.price * (1 + move / 100)) / 100) * 100
    return {
      id: e.id + '-' + i,
      name: s.name,
      code: s.code,
      inAt: '11.' + String(day).padStart(2, '0') + ' ' + String(hour).padStart(2, '0') + ':' + String((seed + i * 11) % 60).padStart(2, '0'),
      inPrice: s.price,
      outAt: '11.' + String(day).padStart(2, '0') + ' ' + String(hour + 1).padStart(2, '0') + ':' + String((seed + i * 5) % 60).padStart(2, '0'),
      outPrice,
      reason: win ? (exitReasons[0] ?? '청산 조건') : (exitReasons[1] ?? exitReasons[0] ?? '청산 조건'),
      quantity,
      profit: (outPrice - s.price) * quantity,
      checks: entryChecks.map((text, k) => [text, k === 0 ? '기준의 ' + (1.5 + ((seed + i) % 6) / 10).toFixed(1) + '배' : '충족', true] as [string, string, boolean]),
    }
  }).sort((a, b) => a.inAt.localeCompare(b.inAt))
}
// Value of the account over the run, in percent from the start, with the baseline beside it.
export function curveOf(e: Execution) {
  const seed = seedOf(e.id)
  const steps = 20
  const strategy = [0]
  for (let i = 1; i <= steps; i++) strategy.push(Math.round(((e.net * i) / steps + Math.sin((i + seed) * 0.9) * e.drawdown * 0.45 * (1 - i / steps / 1.5)) * 100) / 100)
  strategy[steps] = e.net
  // The deepest fall of the curve is the drawdown the run reports.
  strategy[7] = Math.round((Math.max(...strategy.slice(0, 7)) - e.drawdown) * 100) / 100
  const baseline = strategy.map((_, i) => Math.round(((e.base * i) / steps) * 100) / 100)
  let peak = 0
  const drawdown = strategy.map((v) => {
    peak = Math.max(peak, v)
    return Math.round((v - peak) * 100) / 100
  })
  return { strategy, baseline, drawdown }
}
// How the real account did with this version, beside what the backtest expected.
export function liveOf(version: string, e?: Execution) {
  const live = runs.filter((r) => r.version === version).flatMap((r) => fills.filter((f) => f.id === r.order).map((f) => ({ run: r, fill: f })))
  const slips = live.map(({ run, fill }) => ((fill.amount / fill.quantity - run.basePrice) / run.basePrice) * 100 * (run.side === '매수' ? 1 : -1))
  return {
    count: live.length,
    slip: slips.length ? Math.round((slips.reduce((a, b) => a + b, 0) / slips.length) * 100) / 100 : 0,
    realized: live.reduce((sum, { fill }) => sum + (fill.realized ?? 0), 0),
    expected: e ? Math.round(e.average * 100) / 100 : 0,
  }
}
// Whether the entry rule sorts stocks at all: rank correlation with the later return, and the return of each fifth.
export function diagnosisOf(entry: string) {
  const table: Record<string, { ic: number; fifths: number[]; turnover: number }> = {
    volume: { ic: 0.08, fifths: [-0.3, -0.1, 0.1, 0.4, 0.9], turnover: 62 },
    ma: { ic: 0.02, fifths: [0.1, 0.0, 0.1, 0.2, 0.2], turnover: 48 },
    pullback: { ic: 0.05, fifths: [-0.2, 0.0, 0.2, 0.3, 0.6], turnover: 55 },
  }
  return table[entry]
}
export type { Backtest }
