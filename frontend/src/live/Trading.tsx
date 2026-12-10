import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { won } from '../orders'
import { Badge, DataTable, none } from '../strategy/Table'
import { Frame } from '../workspace/Frame'
import { Tabs } from '../workspace/Tabs'
import { ApiError, api, explain, kst } from './api'
import { grouped, ungrouped } from './number'
import { readOnly } from './session'
import { Icon } from './icons'

interface TradingAccount {
  account_id: string
  account_alias: string
  broker: string
  connection_status: string
  orders_supported: boolean
  auto_sell_enabled: boolean
  auto_enabled: boolean
  max_order_krw: string | null
  daily_loss_limit_krw: string | null
  // The largest order as a share of what the account is worth, that worth, and the amount in force.
  max_order_pct?: string | null
  equity_krw?: string | null
  max_order_applied_krw?: string | null
  stop: { stop_id: string; stop_type: 'daily_loss' | 'order_failures'; reason: string; occurred_at: string } | null
}
interface PlanOrder {
  intent_id: string
  purpose: 'entry' | 'exit'
  qty: number
  limit_price_krw: string
  status: string
  hold_reason: string | null
  reason: string | null
  broker_order_no: string | null
  filled_qty: number
  order_id: string | null
}
interface Plan {
  strategy_name?: string | null
  version_no?: number | null
  profit_guard?: object | null
  plan_id: string
  account_id: string
  symbol: string
  name: string
  state: 'waiting' | 'entering' | 'holding' | 'exiting' | 'closed'
  close_reason: string | null
  held_qty: number
  avg_entry_krw: string | null
  bought_krw: string
  sold_krw: string
  stop_pct: string
  trail_pct: string
  exit_time: string
  close_stop_sell_pct?: number | null
  hold_days?: number
  trade_date?: string
  // When it buys, sells and ends. Missing from a server that does not send it yet.
  schedule?: PlanSchedule
  orders: PlanOrder[]
  events: { at: string; kind: string; detail: Record<string, unknown> | null }[]
}
interface PlanSchedule {
  line_krw: string | null
  entry_from: string | null
  entry_until: string | null
  price_krw: number | null
  price_at: string | null
  // The price bought at. Before the buy it is the line, and the prices that sell it are worked out from it (`estimated`).
  entry_price_krw?: number | null
  estimated?: boolean
  stop_price_krw: string | null
  trail_price_krw: string | null
  breakeven_from_krw: string | null
  step2_from_krw: string | null
  step2_trail_pct: string | null
  guard_floor_krw?: number | null
  guard_next_krw?: number | null
  exit_day: string | null
  exit_time: string | null
}
const dotted = (day: string) => day.slice(5).replace('-', '.')
// Prices in the plan table: the unit is said once beside the title, so four of them fit a phone.
const price = (value: number | string | null | undefined) => (value == null ? none : Math.round(Number(value)).toLocaleString('ko-KR'))
// The price from which a gain is locked: where the second, tighter trail starts, or else where the stop moves to breakeven.
const lockFrom = (s?: PlanSchedule) => s?.step2_from_krw ?? s?.breakeven_from_krw ?? null
// How far the last price is from the line, in words that say which way: "4.0% 아래", "0.1% 위".
function distance(s: PlanSchedule) {
  if (!s.line_krw || s.price_krw == null) return null
  const gap = (s.price_krw / Number(s.line_krw) - 1) * 100
  return Math.abs(gap).toFixed(1) + '% ' + (gap < 0 ? '아래' : '위')
}
// The next thing that can happen to a plan, in one line for the table.
function nextStep(p: Plan): string | null {
  const s = p.schedule
  if (!s) return null
  if (p.state === 'waiting') return s.entry_until ? s.entry_until + '까지 돌파 대기' : null
  if (p.state === 'holding' || p.state === 'exiting') {
    if (s.guard_floor_krw != null) return '안전선 ' + won(Number(s.guard_floor_krw))
    if (s.guard_next_krw != null) return '목표 ' + won(Number(s.guard_next_krw)) + ' 대기'
    if (p.close_stop_sell_pct) return '마감 손절 ' + p.close_stop_sell_pct + '% 매도 감시'
    return s.exit_day && s.exit_time ? dotted(s.exit_day) + ' ' + s.exit_time + ' 청산' : '보유 감시 중'
  }
  if (p.state === 'entering') return '매수 주문 체결 대기'
  return null
}
// What will happen to one plan and when: the conditions that buy it, sell it or end it, with their prices and times.
function PlanTimeline({ plan, schedule: s }: { plan: Plan; schedule: PlanSchedule }) {
  const steps: [string, string][] = []
  const line = s.line_krw ? won(Math.round(Number(s.line_krw))) : null
  if (plan.state === 'waiting') {
    steps.push(['매수', line ? (s.entry_from ?? '09:00') + '부터 ' + (s.entry_until ?? '') + '까지 1분봉 종가가 ' + line + '을 처음 넘는 분에 삽니다' : '진입 신호가 나면 삽니다'])
    if (s.price_krw != null) steps.push(['지금', won(Math.round(s.price_krw)) + (distance(s) ? ', 돌파선보다 ' + distance(s) : '')])
    steps.push(['종료', (s.entry_until ?? '진입 마감') + '까지 신호가 없으면 다음 바퀴에 끝납니다. 기록은 남습니다'])
    if (s.stop_price_krw) steps.push(['손절가', won(Number(s.stop_price_krw)) + '. 돌파선에 샀다고 보고 계산한 값입니다'])
    if (lockFrom(s)) steps.push(['익절가', won(Number(lockFrom(s))) + '에 닿으면 이익을 잠그는 추적 청산이 시작됩니다. 정해진 값에 파는 익절은 없습니다'])
    if (s.exit_day && s.exit_time) steps.push(['사면', dotted(s.exit_day) + ' ' + s.exit_time + '까지 보유하고, 그 전에 손절이나 추적 청산으로 팔 수 있습니다'])
  } else if (plan.state === 'holding' || plan.state === 'exiting' || plan.state === 'entering') {
    if (s.stop_price_krw) steps.push(['손절', won(Number(s.stop_price_krw)) + ' 이하로 내리면 팝니다'])
    if (s.breakeven_from_krw) steps.push(['본절 보호', won(Number(s.breakeven_from_krw)) + '에 닿으면 손절선을 매수가 위로 올립니다'])
    if (s.trail_price_krw) steps.push(['추적 청산', '지금은 ' + won(Number(s.trail_price_krw)) + ' 이하로 내리면 팝니다. 고가가 오르면 함께 올라갑니다'])
    if (s.step2_from_krw) steps.push(['2단계 추적', won(Number(s.step2_from_krw)) + '에 닿으면 고가에서 ' + Number(s.step2_trail_pct) + '%로 좁힙니다'])
    if (plan.close_stop_sell_pct) steps.push(['마감 손절', '마감 기준가 이탈 시 다음 정규장에 보유 수량의 ' + plan.close_stop_sell_pct + '% 매도'])
    if (s.guard_floor_krw != null) steps.push(['계단식 안전선', won(Number(s.guard_floor_krw)) + ' 이하로 내리면 설정한 비중만큼 팝니다'])
    if (s.guard_next_krw != null) steps.push(['다음 보전 단계', won(Number(s.guard_next_krw)) + '에 닿으면 안전선을 한 칸 올립니다'])
    if (s.exit_day && s.exit_time) steps.push(['시간 청산', dotted(s.exit_day) + ' ' + s.exit_time + '에 남은 주식을 모두 팝니다'])
    if (s.price_krw != null) steps.push(['지금', won(Math.round(s.price_krw))])
  } else {
    steps.push(['종료', closeNames[plan.close_reason ?? ''] ?? '끝났습니다'])
  }
  return (
    <section className="card" aria-labelledby="plan-schedule">
      <h2 id="plan-schedule">이 계획의 일정</h2>
      <dl className="work-facts">
        {steps.map(([label, text]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd>{text}</dd>
          </div>
        ))}
      </dl>
    </section>
  )
}
interface TradingState {
  halted: boolean
  watcher_seen_at: string | null
  accounts: TradingAccount[]
  plans: Plan[]
}
interface Assignment {
  assignment_id: string
  account_id: string
  account_alias: string
  version_id: string
  strategy_key?: string
  strategy_name: string
  version_no: number
  version_status: string
  hold_days?: number
  execution_mode?: 'swing' | 'daytrade' | 'overnight'
  // watch_group: the stocks of a watch group. bars_all: every stock with minute bars.
  universe?: 'watch_group' | 'bars_all'
  watch_group_id: string | null
  watch_group_name: string | null
  symbol_count: number
  // Wide assignments only: how many stocks today's daily bars let through, and whether those bars were there.
  candidates_today?: number | null
  candidates_ready?: boolean | null
  budget_krw: string
  // The budget as a share of what the account is worth, and the amount in force.
  budget_pct?: string | null
  budget_applied_krw?: string | null
  // What its open plans have at work, and what a new entry could still use.
  used_krw?: string | null
  available_krw?: string | null
  max_positions: number
  enabled: boolean
  plans_today: number
  plans_open: number
}
// The value of the stocks select that stands for every stock with minute bars.
const WIDE = 'bars_all'
// What an assignment trades, in one line of a table.
export const targetOf = (a: { universe?: string; watch_group_name: string | null; symbol_count: number; candidates_today?: number | null; candidates_ready?: boolean | null }) =>
  a.universe === WIDE
    ? '넓은 대상 ' + a.symbol_count.toLocaleString('ko-KR') + '종목, ' + (a.candidates_ready === false ? '일봉 대기' : '오늘 후보 ' + (a.candidates_today ?? 0) + '종목')
    : a.watch_group_name
      ? a.watch_group_name + ' ' + a.symbol_count + '종목'
      : '그룹 없음'
interface Version {
  strategy_key?: string
  version_id: string
  version_no: number
  status: string
}

export const stateNames = { waiting: '진입 대기', entering: '진입 주문 중', holding: '보유', exiting: '청산 주문 중', closed: '종료' } as const
export const closeNames: Record<string, string> = { close_stop: '마감 손절', expired: '신호 없이 마감', unfilled: '진입 미체결', stop: '손절', trail: '추적 청산', time: '시간 청산', manual: '직접 종료', refused: '주문 불가', chase: '추격 상한 초과', size: '한 주도 못 삼' }
// Why an order was held back or refused, in the investor's words.
const holdNames: Record<string, string> = {
  halted: '전체 정지 중',
  account_off: '계좌의 자동매수가 꺼짐',
  auto_sell_off: '계좌의 자동매도가 꺼짐',
  account_stopped: '계좌가 자동 중지됨',
  account_disconnected: '계좌 연결이 끊김',
  broker_orders_unsupported: '이 증권사는 주문을 지원하지 않음',
  kiwoom_orders_disabled: '서버에서 키움 주문을 꺼 둠',
  awaiting_reconcile: '접수를 확인 중인 주문이 있음',
  stock_restricted: '거래정지나 관리종목',
  duplicate_plan: '같은 종목의 계획이 이미 있음',
  over_max_order: '주문 한 건의 최대 금액 초과',
  no_buying_power: '매수 가능액 부족',
  over_budget: '배정 예산 초과',
  max_positions: '동시 보유 수 한도',
  nothing_sellable: '매도할 수량 없음',
  not_found_at_broker: '증권사에 접수되지 않음',
  plan_closed: '계획이 진입 대기가 아님',
  entry_expired: '신호나 거래일이 지남',
  assignment_off: '배정이 꺼짐',
  broker_unavailable: '증권사 응답 없음',
  broker_auth_failed: '증권사가 키를 거부',
}
const orderStatusNames: Record<string, string> = { created: '대기', held: '보류', sending: '전송 중', unknown: '접수 확인 중', accepted: '접수', rejected: '거절', cancelled: '취소', done: '완료' }
export const eventNames: Record<string, string> = {
  created: '계획 생성', signal: '진입 신호', signal_skipped: '신호를 건너뜀', order_held: '주문 보류', order_accepted: '주문 접수', order_rejected: '주문 거절', order_unknown: '접수 확인 필요',
  order_found: '증권사에서 주문 확인', order_not_found: '증권사에 주문 없음', filled: '체결', cancel_requested: '잔량 취소 요청', cancel_failed: '취소 실패', exit_signal: '청산 신호', exit_reduced: '매도 수량 줄임', closed: '계획 종료', reopened: '늦은 체결로 다시 감시',
}
const stopNames = { daily_loss: '하루 손실 한도 도달', order_failures: '주문 거절 3회 연속' } as const
function planStrategy(plan: Plan) {
  if (plan.strategy_name) return plan.strategy_name + (plan.version_no != null ? ' v' + plan.version_no : '')
  if (plan.profit_guard && plan.close_stop_sell_pct) return '수익 보전 / 마감 손절'
  if (plan.profit_guard) return '수익 보전'
  if (plan.close_stop_sell_pct) return '마감 손절'
  return plan.strategy_name === null ? '직접 만든 계획' : '전략 정보 없음'
}
const clock = (iso: string) => kst(iso).time.slice(0, 5)
const pnlOf = (plan: Plan) => Number(plan.sold_krw) - Number(plan.bought_krw) + Number(plan.avg_entry_krw ?? 0) * plan.held_qty
const signedWon = (value: number) => (Math.round(value) > 0 ? '+' : '') + won(Math.round(value))
const tone = (value: number) => (value > 0 ? 'buy' : value < 0 ? 'sell' : undefined)
// The watcher works from 08:55 to 15:40 on weekdays. Outside that a quiet watcher is normal.
function watcherLate(seen: string | null) {
  const now = new Date(Date.now() + 9 * 3_600_000)
  const minutes = now.getUTCHours() * 60 + now.getUTCMinutes()
  const working = now.getUTCDay() >= 1 && now.getUTCDay() <= 5 && minutes >= 8 * 60 + 58 && minutes <= 15 * 60 + 40
  return working && (!seen || Date.now() - Date.parse(seen) > 3 * 60_000)
}
export function detailText(kind: string, detail: Record<string, unknown> | null) {
  if (!detail) return ''
  const reason = String(detail.reason ?? '')
  if (kind === 'order_held') return holdNames[reason] ?? reason
  if (kind === 'closed' || kind === 'exit_signal' || kind === 'signal_skipped') return closeNames[reason] ?? reason
  if (kind === 'filled') return detail.qty + '주, ' + won(Math.round(Number(detail.price))) + ', 보유 ' + detail.held + '주'
  if (kind === 'order_accepted') return detail.qty + '주, 지정가 ' + won(Number(detail.price)) + ', 주문번호 ' + detail.order_no
  if (kind === 'signal') return detail.minute + ' 신호, ' + detail.qty + '주'
  if (kind === 'exit_reduced') return detail.wanted + '주에서 ' + detail.sent + '주로'
  return String(detail.detail ?? detail.order_no ?? '')
}

function useTrading(every: number) {
  const [state, setState] = useState<TradingState | null>(null)
  const [error, setError] = useState('')
  const load = () => api<TradingState>('GET', '/trading').then((next) => (setState(next), setError('')), (reason) => setError(explain(reason)))
  useEffect(() => {
    load()
    const timer = setInterval(load, every)
    return () => clearInterval(timer)
  }, [])
  return { state, error, load }
}

function Notices({ state }: { state: TradingState }) {
  return (
    <>
      {watcherLate(state.watcher_seen_at) && (
        <p className="notice warn" role="alert">
          감시 프로세스가 3분 넘게 돌지 않았습니다. 보유 중인 계획의 손절과 청산이 멈춰 있습니다. 서버에서 stockpilot-trader 서비스를 확인하세요.
          {state.watcher_seen_at ? ' 마지막 실행 ' + clock(state.watcher_seen_at) : ''}
        </p>
      )}
      {state.halted && (
        <p className="notice" role="status">
          전체 정지 중입니다. 어떤 계좌에서도 자동 주문이 나가지 않습니다.
        </p>
      )}
    </>
  )
}

interface HoldingCheck {
  symbol: string
  name: string
  plan_qty: number
  broker_qty: number
  diff_qty: number
  status: 'match' | 'broker_less' | 'broker_more' | 'outside'
  plan_ids: string[]
}
interface Reconciliation {
  mismatched: number
  accounts: { account_id: string; account_alias: string; as_of: string | null; sync_error: string | null; mismatched: number; outside: number; holdings: HoldingCheck[] }[]
}
const checkNames = { match: '같음', broker_less: '증권사가 적음', broker_more: '증권사가 많음', outside: '직접 보유' } as const
// What the open plans say they hold next to the balance read from the broker. It only shows: nothing here changes a plan or sends an order.
function HoldingsCheck() {
  const [data, setData] = useState<Reconciliation | null>(null)
  const [error, setError] = useState('')
  useEffect(() => {
    api<Reconciliation>('GET', '/trading/reconciliation').then(setData, (reason) => setError(explain(reason)))
  }, [])
  if (error) return null // The check is an extra: the plans above are shown whether or not it can be read.
  if (!data) return null
  // Stocks held without a plan are the investor's own and are only counted.
  const rows = data.accounts.flatMap((a) => a.holdings.filter((h) => h.status !== 'outside').map((h) => ({ ...h, account: a.account_alias, account_id: a.account_id })))
  const outside = data.accounts.reduce((sum, a) => sum + a.outside, 0)
  const read = data.accounts.filter((a) => a.as_of).map((a) => a.account_alias + ' ' + kst(a.as_of!).time.slice(0, 5))
  const failed = data.accounts.filter((a) => a.sync_error)
  return (
    <section className="card" aria-labelledby="holdings-check">
      <div className="list-head">
        <h2 id="holdings-check">증권사 잔고 대조</h2>
        <Badge tone={data.mismatched ? 'bad' : 'ok'}>{data.mismatched ? '차이 ' + data.mismatched + '종목' : '차이 없음'}</Badge>
      </div>
      {failed.length > 0 && <p className="notice warn">{failed.map((a) => a.account_alias).join(', ')} 계좌의 마지막 잔고 읽기가 실패했습니다. 아래는 마지막으로 읽은 잔고와 견준 결과입니다.</p>}
      {rows.length ? (
        <DataTable
          grid
          label="계획의 보유와 증권사 잔고"
          columns={[{ label: '종목' }, { label: '계좌', detail: true }, { label: '계획 보유', numeric: true }, { label: '증권사 잔고', numeric: true }, { label: '차이', numeric: true }, { label: '결과' }]}
          rows={rows.map((h) => ({
            key: h.account_id + h.symbol,
            href: h.plan_ids.length === 1 ? '#/monitor?plan=' + h.plan_ids[0] : undefined,
            cells: [
              <>
                {h.plan_ids.length === 1 ? (
                  <a className="text-link" href={'#/monitor?plan=' + h.plan_ids[0]}>
                    {h.name}
                  </a>
                ) : (
                  h.name
                )}{' '}
                <small>{h.symbol}</small>
              </>,
              h.account,
              h.plan_qty + '주',
              h.broker_qty + '주',
              h.diff_qty ? (h.diff_qty > 0 ? '+' : '') + h.diff_qty + '주' : '0주',
              <Badge tone={h.status === 'match' ? 'ok' : h.status === 'broker_less' ? 'bad' : 'none'}>{checkNames[h.status]}</Badge>,
            ],
          }))}
        />
      ) : (
        <p className="muted">주식을 보유한 계획이 없습니다.</p>
      )}
      <p className="help">
        열려 있는 계획이 보유한다고 적은 수량을 마지막으로 읽은 증권사 잔고와 견줍니다{read.length ? ' (' + read.join(', ') + ' 기준)' : ''}. 자동으로 고치지 않습니다.
        {outside ? ' 계획 없이 계좌에만 있는 ' + outside + '종목은 직접 보유로 보고 차이로 세지 않습니다.' : ''}
      </p>
    </section>
  )
}

// Today's trade plans: where each one stands, what its orders did, and why an order was held back.
export function Monitor({ params }: { params: URLSearchParams }) {
  const { state, error, load } = useTrading(15_000)
  const plan = state?.plans.find((p) => p.plan_id === params.get('plan'))
  const alias = (id: string) => state?.accounts.find((a) => a.account_id === id)?.account_alias ?? ''
  const open = state?.plans.filter((p) => p.state !== 'closed') ?? []
  const total = state?.plans.reduce((sum, p) => sum + pnlOf(p), 0) ?? 0
  return (
    <Frame screen="monitor" title="오늘의 운용" params={params} caption="">
      {error && !state && (
        <section className="card">
          <div className="empty-state">
            <p role="alert">{error}</p>
            <button type="button" onClick={load}>
              다시 시도
            </button>
          </div>
        </section>
      )}
      {state && <Notices state={state} />}
      {state && !plan && (
        <section className="card" aria-labelledby="plans-today">
          <div className="list-head">
            <h2 id="plans-today">
              오늘의 매매 계획 <small>가격 단위 원</small>
            </h2>
            <a className="head-link" href="#/assign">
              전략 배정
            </a>
          </div>
          {state.plans.length ? (
            <>
              <dl className="summary plan-summary" aria-label="매매 계획 현황">
                <div>
                  <dt>진행 중</dt>
                  <dd><strong>{open.length.toLocaleString('ko-KR')}건</strong> <small>(보유 {open.filter(p => p.held_qty > 0).length.toLocaleString('ko-KR')}건 포함)</small></dd>
                </div>
                <div>
                  <dt>종료</dt>
                  <dd><strong>{(state.plans.length - open.length).toLocaleString('ko-KR')}건</strong></dd>
                </div>
                <div className="plan-pnl">
                  <dt>오늘 손익</dt>
                  <dd className={tone(total)}>{signedWon(total)}</dd>
                </div>
              </dl>
              <DataTable
                grid
                label="오늘의 매매 계획"
                columns={[{ label: '종목' }, { label: '전략' }, { label: '계좌', detail: true }, { label: '상태', detail: true }, { label: '다음 일', detail: true }, { label: '현재가', numeric: true }, { label: '진입가', numeric: true }, { label: '손절가', numeric: true }, { label: '익절가', numeric: true }, { label: '보유', numeric: true, detail: true }, { label: '손익', numeric: true, detail: true }, { label: '보류 사유', detail: true }]}
                rows={state.plans.map((p) => {
                  const strategy = planStrategy(p)
                  const href = '#/monitor?plan=' + p.plan_id
                  const held = p.orders.find((o) => o.status === 'held')
                  const profit = pnlOf(p)
                  return {
                    key: p.plan_id,
                    href,
                    cells: [
                      <>
                        <a className="text-link" href={href} aria-label={p.name + ' 계획 상세'}>
                          {p.name}
                        </a>{' '}
                        <small>{p.symbol}</small>
                      </>,
                      <span className="plan-strategy-name" title={strategy}>{strategy}</span>,
                      alias(p.account_id),
                      p.state === 'closed' ? <Badge tone="none">{closeNames[p.close_reason ?? ''] ?? '종료'}</Badge> : <Badge tone={p.state === 'waiting' ? 'none' : 'ok'}>{stateNames[p.state]}</Badge>,
                      nextStep(p) ?? none,
                      p.schedule?.price_krw != null && p.state !== 'closed' ? price(p.schedule.price_krw) : none,
                      p.state === 'closed' ? none : price(p.schedule?.entry_price_krw),
                      p.state === 'closed' ? none : price(p.schedule?.stop_price_krw),
                      p.state === 'closed' ? none : price(lockFrom(p.schedule)),
                      p.held_qty ? p.held_qty + '주' : none,
                      Number(p.bought_krw) ? <span className={tone(profit)}>{signedWon(profit)}</span> : none,
                      held ? holdNames[held.hold_reason ?? ''] ?? held.hold_reason : none,
                    ],
                  }
                })}
              />
            </>
          ) : (
            <div className="empty-state">
              <p>오늘 만든 매매 계획이 없습니다. 전체 정지가 풀려 있고, 자동매수를 켠 계좌에 켜진 배정이 있어야 계획이 생깁니다.</p>
            </div>
          )}
        </section>
      )}
      {state && !plan && <HoldingsCheck />}
      {state && plan && (
        <>
          <section className="card" aria-labelledby="plan-title">
            <div className="list-head">
              <a className="head-link" href="#/monitor">
                오늘의 매매 계획
              </a>
              <h2 id="plan-title">
                {plan.name} <small>{plan.symbol}</small>
              </h2>
              <Badge tone={plan.state === 'closed' ? 'none' : 'ok'}>{plan.state === 'closed' ? closeNames[plan.close_reason ?? ''] ?? '종료' : stateNames[plan.state]}</Badge>
            </div>
            <dl className="backtest-metrics">
              <div><dt>전략</dt><dd>{planStrategy(plan)}</dd></div>
              <div>
                <dt>보유</dt>
                <dd>{plan.held_qty}주</dd>
              </div>
              <div>
                <dt>평균 진입가</dt>
                <dd>{plan.avg_entry_krw ? won(Math.round(Number(plan.avg_entry_krw))) : '없음'}</dd>
              </div>
              <div>
                <dt>손익</dt>
                <dd className={tone(pnlOf(plan))}>{Number(plan.bought_krw) ? signedWon(pnlOf(plan)) : '없음'}</dd>
              </div>
              <div>
                <dt>손절 폭</dt>
                <dd>{Number(plan.stop_pct)}%</dd>
              </div>
              <div>
                <dt>추적 폭</dt>
                <dd>{Number(plan.trail_pct)}%</dd>
              </div>
              <div>
                <dt>시간 청산</dt>
                <dd>{plan.close_stop_sell_pct ? '시간 청산 없음' : plan.hold_days ? '진입 ' + plan.hold_days + '거래일 뒤 ' + plan.exit_time : plan.exit_time}</dd>
              </div>
              <div>
                <dt>진입일</dt>
                <dd>{plan.trade_date?.replaceAll('-', '.') ?? '없음'}</dd>
              </div>
            </dl>
          </section>
          {plan.schedule && <PlanTimeline plan={plan} schedule={plan.schedule} />}
          <section className="card" aria-labelledby="plan-orders">
            <h2 id="plan-orders">주문</h2>
            {plan.orders.length ? (
              <DataTable
                grid
                label="계획의 주문"
                columns={[{ label: '구분' }, { label: '수량', numeric: true }, { label: '지정가', numeric: true }, { label: '체결', numeric: true }, { label: '상태' }, { label: '사유', detail: true }]}
                rows={plan.orders.map((o) => ({
                  key: o.intent_id,
                  href: o.order_id ? '#/orders/' + o.order_id : undefined,
                  cells: [
                    o.order_id ? (
                      <a className="text-link" href={'#/orders/' + o.order_id}>
                        {o.purpose === 'entry' ? '진입 매수' : '청산 매도' + (o.reason ? ' (' + (closeNames[o.reason] ?? o.reason) + ')' : '')}
                      </a>
                    ) : o.purpose === 'entry' ? (
                      '진입 매수'
                    ) : (
                      '청산 매도' + (o.reason ? ' (' + (closeNames[o.reason] ?? o.reason) + ')' : '')
                    ),
                    o.qty + '주',
                    won(Number(o.limit_price_krw)),
                    o.filled_qty + '주',
                    <Badge tone={o.status === 'accepted' || o.status === 'done' ? 'ok' : o.status === 'rejected' ? 'bad' : 'none'}>{orderStatusNames[o.status] ?? o.status}</Badge>,
                    o.hold_reason ? holdNames[o.hold_reason] ?? o.hold_reason : none,
                  ],
                }))}
              />
            ) : (
              <p className="muted">아직 주문이 없습니다.</p>
            )}
          </section>
          <section className="card" aria-labelledby="plan-events">
            <h2 id="plan-events">진행 기록</h2>
            <DataTable
              grid
              label="계획의 진행 기록"
              columns={[{ label: '시각' }, { label: '사건' }, { label: '내용' }]}
              rows={plan.events.map((e, i) => ({ key: String(i), cells: [clock(e.at), eventNames[e.kind] ?? e.kind, detailText(e.kind, e.detail) || none] }))}
            />
          </section>
        </>
      )}
    </Frame>
  )
}

// The switches of automatic trading and the assignments of strategies to accounts.
interface EntryFilters {
  exclude_risk_disclosures: boolean
  risk_words: string[]
  risk_days: number
  dart_key: boolean
}
// A condition that keeps a stock from getting a trade plan whatever its strategy says. It is off unless the investor turns it on.
function EntryFilterCard() {
  const [data, setData] = useState<EntryFilters | null>(null)
  const [note, setNote] = useState<{ text: string; bad: boolean } | null>(null)
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    api<EntryFilters>('GET', '/settings/entry-filters')
      .then(setData)
      .catch((reason) => setNote({ text: explain(reason), bad: true }))
  }, [])
  async function toggle() {
    if (!data || busy) return
    setBusy(true)
    try {
      const saved = await api<EntryFilters>('PUT', '/settings/entry-filters', { exclude_risk_disclosures: !data.exclude_risk_disclosures })
      setData(saved)
      setNote({ text: saved.exclude_risk_disclosures ? '위험 공시 종목 제외를 켰습니다. 다음 매매 계획부터 적용합니다.' : '위험 공시 종목 제외를 껐습니다.', bad: false })
    } catch (reason) {
      setNote({ text: explain(reason), bad: true })
    }
    setBusy(false)
  }
  const on = !!data?.exclude_risk_disclosures
  // Turning it off is always possible. Turning it on needs the key that reads the disclosures.
  const blocked = !!data && !data.dart_key && !on
  return (
    <section className="card" aria-labelledby="entry-filter-title">
      <div className="list-head">
        <h2 id="entry-filter-title">위험 공시 종목 제외</h2>
        {data && (
          <button type="button" role="switch" aria-checked={on} aria-label="위험 공시 종목 제외" aria-describedby="entry-filter-help" className="switch" disabled={busy || blocked} onClick={toggle}>
            <span aria-hidden="true" />
            {on ? '켜짐' : '꺼짐'}
          </button>
        )}
      </div>
      <p id="entry-filter-help" className="muted">
        켜면 최근 {data?.risk_days ?? 30}일 안에 위험 공시가 난 종목에는 새 매매 계획을 만들지 않습니다. 이미 보유한 종목과 열려 있는 계획은 그대로 둡니다. 위험 공시는 보고서 이름에{' '}
        {(data?.risk_words ?? []).join(', ')}
        {data ? ' 가운데 하나가' : ' 위험 낱말이'} 든 공시입니다.
      </p>
      <p className="muted">
        수집해 둔 공시만 봅니다. 공시를 아직 읽지 못한 종목은 막지 않습니다. 제외한 종목과 사유는{' '}
        <a className="text-link" href="#/log">
          회차 실행 이력의 계획이 되지 않은 후보
        </a>
        에 남습니다.
      </p>
      {blocked && (
        <p className="muted">
          DART 키가 없어 켤 수 없습니다.{' '}
          <a className="text-link" href="#/services">
            외부 서비스 연동에서 DART 키 등록
          </a>
        </p>
      )}
      {note && <p role={note.bad ? 'alert' : 'status'}>{note.text}</p>}
    </section>
  )
}

export function Assign({ params }: { params: URLSearchParams }) {
  const { state, error, load } = useTrading(30_000)
  const [assignments, setAssignments] = useState<Assignment[]>([])
  const [modeFilter, setModeFilter] = useState<'all' | 'swing' | 'daytrade' | 'overnight'>(() => {
    const k = params.get('kind')
    return k === 'daytrade' || k === 'swing' || k === 'overnight' ? k : 'all'
  })
  const [groupLimit, setGroupLimit] = useState(30)
  // How many stocks a wide assignment covers, and the strategies that can run wide.
  const [wide, setWide] = useState<{ count: number; keys: string[] }>({ count: 0, keys: [] })
  const [versions, setVersions] = useState<(Version & { label: string })[]>([])
  const [groups, setGroups] = useState<{ group_id: string; name: string; items: unknown[] }[]>([])
  const [message, setMessage] = useState('')
  const resume = useRef<HTMLDialogElement>(null)
  const accountDialog = useRef<HTMLDialogElement>(null)
  const assignDialog = useRef<HTMLDialogElement>(null)
  const removeDialog = useRef<HTMLDialogElement>(null)
  const [savingSell, setSavingSell] = useState<string | null>(null)
  const [editing, setEditing] = useState<TradingAccount | null>(null)
  const [setting, setSetting] = useState({ on: false, order: '', orderPct: '', loss: '' })
  const [draft, setDraft] = useState({ id: '', account: '', version: '', group: '', budget: '', budgetPct: '', positions: '2', enabled: true })
  // A share is more than 0 and at most 100. An empty one means the fixed amount.
  const shareOk = (text: string) => !text || (Number(text) > 0 && Number(text) <= 100)
  const shareOf = (text: string) => (text ? Number(text) : null)
  // An amount with its share when one is set, on one line: "3,000,000원 (평가액의 30%)".
  const withShare = (amount: string | null | undefined, pct: string | null | undefined) => won(Number(amount)) + (pct ? ' (평가액의 ' + Number(pct) + '%)' : '')
  const [removing, setRemoving] = useState<Assignment | null>(null)
  const [formError, setFormError] = useState<{ field: string; text: string } | null>(null)
  const loadAll = () =>
    Promise.all([
      load(),
      api<{ assignments: Assignment[]; group_limit: number; wide_symbol_count?: number; wide_strategy_keys?: string[] }>('GET', '/assignments').then(
        (r) => (setAssignments(r.assignments), setGroupLimit(r.group_limit), setWide({ count: r.wide_symbol_count ?? 0, keys: r.wide_strategy_keys ?? [] })),
      ),
      api<{ strategies: { key: string; name: string; versions: Version[] }[] }>('GET', '/strategies').then((r) => setVersions(r.strategies.flatMap((s) => s.versions.map((v) => ({ ...v, strategy_key: s.key, label: s.name + ' v' + v.version_no }))))),
      api<{ groups: { group_id: string; name: string; items: unknown[] }[] }>('GET', '/watch-groups').then((r) => setGroups(r.groups)),
    ]).catch(() => undefined)
  useEffect(() => {
    loadAll()
  }, [])
  const passed = versions.filter((v) => v.status === 'passed')
  const tradable = state?.accounts.filter((a) => a.orders_supported) ?? []
  const fail = (dialog: HTMLDialogElement | null, field: string, text: string) => (setFormError({ field, text }), (dialog?.querySelector('[name="' + field + '"]') as HTMLElement | null)?.focus())
  const invalid = (field: string) => ({ 'aria-invalid': formError?.field === field || undefined, 'aria-describedby': formError?.field === field ? 'trading-error' : undefined })
  const problem = formError && (
    <p id="trading-error" className="field-error" role="alert">
      {formError.text}
    </p>
  )

  async function setHalt(halted: boolean) {
    try {
      await api('PUT', '/trading/control', { halted })
      setMessage(halted ? '전체 정지를 켰습니다. 자동 주문이 나가지 않습니다.' : '전체 정지를 풀었습니다. 계좌별 매수와 매도 설정에 따라 주문이 나갈 수 있습니다.')
      await load()
    } catch (reason) {
      setMessage(explain(reason))
    }
  }
  async function toggleSell(account: TradingAccount) {
    setSavingSell(account.account_id)
    try {
      const saved = await api<{ auto_sell_enabled: boolean }>('PUT', '/accounts/' + account.account_id + '/trading/auto-sell', { auto_sell_enabled: !account.auto_sell_enabled })
      setMessage(account.account_alias + ' 자동매도 ' + (saved.auto_sell_enabled ? '켜짐' : '꺼짐'))
      await load()
    } catch (reason) {
      setMessage(explain(reason))
    } finally {
      setSavingSell(null)
    }
  }
  function openAccount(account: TradingAccount, on = account.auto_enabled) {
    setEditing(account)
    setSetting({ on, order: account.max_order_krw ? String(Number(account.max_order_krw)) : '', orderPct: account.max_order_pct ? String(Number(account.max_order_pct)) : '', loss: account.daily_loss_limit_krw ? String(Number(account.daily_loss_limit_krw)) : '' })
    setFormError(null)
    accountDialog.current?.showModal()
  }
  async function saveAccount(event: FormEvent) {
    event.preventDefault()
    if (!editing) return
    if (!(Number(setting.order) > 0)) return fail(accountDialog.current, 'order', '주문 한 건의 최대 금액은 0보다 큰 숫자로 입력하세요.')
    if (!shareOk(setting.orderPct)) return fail(accountDialog.current, 'orderPct', '비율은 0보다 크고 100 이하인 숫자로 입력하거나 비워 두세요.')
    if (setting.loss && !(Number(setting.loss) > 0)) return fail(accountDialog.current, 'loss', '하루 손실 한도는 0보다 큰 숫자로 입력하거나 비워 두세요.')
    try {
      await api('PUT', '/accounts/' + editing.account_id + '/trading', { auto_enabled: setting.on, max_order_krw: Number(setting.order), max_order_pct: shareOf(setting.orderPct), daily_loss_limit_krw: setting.loss ? Number(setting.loss) : null })
      accountDialog.current?.close()
      setMessage(editing.account_alias + ' 계좌의 자동매매 설정을 저장했습니다. 자동매수 ' + (setting.on ? '켜짐' : '꺼짐') + '.')
      await load()
    } catch (reason) {
      setFormError({ field: 'form', text: explain(reason) })
    }
  }
  // The stocks of an assignment as the server takes them: a watch group, or every stock with bars.
  const stocksOf = (choice: string) => (choice === WIDE ? { universe: WIDE } : { universe: 'watch_group', watch_group_id: choice })
  const wideAllowed = wide.keys.includes(versions.find((v) => v.version_id === draft.version)?.strategy_key ?? '')
  function openAssignment(a?: Assignment) {
    setDraft(
      a
        ? { id: a.assignment_id, account: a.account_id, version: a.version_id, group: a.universe === WIDE ? WIDE : (a.watch_group_id ?? ''), budget: String(Number(a.budget_krw)), budgetPct: a.budget_pct ? String(Number(a.budget_pct)) : '', positions: String(a.max_positions), enabled: a.enabled }
        : { id: '', account: tradable[0]?.account_id ?? '', version: passed[0]?.version_id ?? '', group: groups.find((g) => g.items.length && g.items.length <= groupLimit)?.group_id ?? '', budget: '', budgetPct: '', positions: '2', enabled: true },
    )
    setFormError(null)
    assignDialog.current?.showModal()
  }
  async function saveAssignment(event: FormEvent) {
    event.preventDefault()
    if (!draft.account) return fail(assignDialog.current, 'account', '주문을 지원하는 계좌를 고르세요.')
    if (!draft.version) return fail(assignDialog.current, 'version', '검증을 통과한 전략 버전을 고르세요.')
    if (!draft.group) return fail(assignDialog.current, 'group', '대상 종목을 고르세요.')
    if (draft.group === WIDE && !wideAllowed) return fail(assignDialog.current, 'group', '이 전략은 넓은 대상으로 돌릴 수 없습니다. 관심 그룹을 고르세요.')
    if (!(Number(draft.budget) > 0)) return fail(assignDialog.current, 'budget', '예산은 0보다 큰 숫자로 입력하세요.')
    if (!shareOk(draft.budgetPct)) return fail(assignDialog.current, 'budgetPct', '비율은 0보다 크고 100 이하인 숫자로 입력하거나 비워 두세요.')
    if (!(Number(draft.positions) >= 1 && Number(draft.positions) <= 10 && Number.isInteger(Number(draft.positions)))) return fail(assignDialog.current, 'positions', '동시 보유 종목 수는 1부터 10 사이의 정수로 입력하세요.')
    const body = { account_id: draft.account, version_id: draft.version, ...stocksOf(draft.group), budget_krw: Number(draft.budget), budget_pct: shareOf(draft.budgetPct), max_positions: Number(draft.positions), enabled: draft.enabled }
    try {
      await (draft.id ? api('PUT', '/assignments/' + draft.id, body) : api('POST', '/assignments', body))
      assignDialog.current?.close()
      setMessage(draft.id ? '배정을 고쳤습니다.' : '배정을 추가했습니다. 다음 거래일의 장 시작부터 계획이 만들어집니다.')
      await loadAll()
    } catch (reason) {
      const code = reason instanceof ApiError ? reason.code : ''
      setFormError({ field: code === 'version_not_passed' ? 'version' : code.startsWith('group') || code === 'assignment_exists' || code === 'wide_not_supported' ? 'group' : 'form', text: explain(reason) })
    }
  }
  async function toggleAssignment(a: Assignment) {
    try {
      await api('PUT', '/assignments/' + a.assignment_id, { account_id: a.account_id, version_id: a.version_id, ...stocksOf(a.universe === WIDE ? WIDE : (a.watch_group_id ?? '')), budget_krw: Number(a.budget_krw), budget_pct: a.budget_pct ? Number(a.budget_pct) : null, max_positions: a.max_positions, enabled: !a.enabled })
      setMessage(a.strategy_name + ' v' + a.version_no + ' 배정을 ' + (a.enabled ? '껐습니다.' : '켰습니다.'))
      await loadAll()
    } catch (reason) {
      setMessage(explain(reason))
    }
  }

  const isDaytrade = (a: Assignment) => a.execution_mode === 'daytrade' || a.hold_days === 0
  const isOvernight = (a: Assignment) => a.execution_mode === 'overnight'
  const swingAll = assignments.filter((a) => !isDaytrade(a) && !isOvernight(a))
  const daytradeAll = assignments.filter((a) => isDaytrade(a))
  const overnightAll = assignments.filter((a) => isOvernight(a))
  const visibleAssignments =
    modeFilter === 'all'
      ? assignments
      : modeFilter === 'daytrade'
        ? daytradeAll
        : modeFilter === 'overnight'
          ? overnightAll
          : swingAll

  return (
    <Frame screen="assign" title="전략 배정" params={params} caption="">
      {error && !state && (
        <section className="card">
          <div className="empty-state">
            <p role="alert">{error}</p>
            <button type="button" onClick={loadAll}>
              다시 시도
            </button>
          </div>
        </section>
      )}
      {state && (
        <>
          {watcherLate(state.watcher_seen_at) && (
            <p className="notice warn" role="alert">
              감시 프로세스가 3분 넘게 돌지 않았습니다. 서버에서 stockpilot-trader 서비스를 확인하세요.
            </p>
          )}
          <section className="card" aria-labelledby="halt-title">
            <div className="list-head">
              <h2 id="halt-title">전체 정지</h2>
              <Badge tone={state.halted ? 'none' : 'ok'}>{state.halted ? '정지 중' : '주문 가능'}</Badge>
              {state.halted ? (
                <button type="button" onClick={() => resume.current?.showModal()}>
                  전체 정지 풀기
                </button>
              ) : (
                <button type="button" className="danger-fill" onClick={() => setHalt(true)}>
                  전체 정지
                </button>
              )}
            </div>
            <p className="muted">
              {state.halted ? '어떤 계좌에서도 자동 주문이 나가지 않습니다. 보유 중인 계획의 청산 주문도 멈춥니다.' : '자동매수는 신규 진입을, 자동매도는 수익 보전과 전략 청산을 허용합니다. 전체 정지는 양쪽 주문을 멈춥니다.'}
            </p>
            {message && <p role="status">{message}</p>}
          </section>
          <section className="card" aria-labelledby="accounts-title">
            <h2 id="accounts-title">계좌별 자동매매</h2>
            {state.accounts.length ? (
              <DataTable
                grid
                label="계좌별 자동매매"
                columns={[{ label: '계좌' }, { label: '자동매수' }, { label: '자동매도' }, { label: '주문 한 건 최대', numeric: true, detail: true }, { label: '하루 손실 한도', numeric: true, detail: true }, { label: '자동 중지' }, { label: '관리', end: true }]}
                rows={state.accounts.map((a) => ({
                  key: a.account_id,
                  cells: [
                    a.account_alias,
                    a.orders_supported ? (
                      <button type="button" role="switch" aria-checked={a.auto_enabled} aria-label={a.account_alias + ' 자동매수'} disabled={readOnly()} className="switch" onClick={() => openAccount(a, !a.auto_enabled)}>
                        <span aria-hidden="true" />
                        {a.auto_enabled ? '켜짐' : '꺼짐'}
                      </button>
                    ) : (
                      <span className="muted">{a.broker === 'kiwoom' ? '키움 주문 꺼 둠' : '주문 미지원'}</span>
                    ),
                    a.orders_supported ? (
                      <button type="button" role="switch" aria-checked={a.auto_sell_enabled} aria-label={a.account_alias + ' 자동매도'} disabled={readOnly() || savingSell !== null} className="switch" onClick={() => toggleSell(a)}>
                        <span aria-hidden="true" />
                        {a.auto_sell_enabled ? '켜짐' : '꺼짐'}
                      </button>
                    ) : none,
                    a.max_order_krw ? withShare(a.max_order_applied_krw ?? a.max_order_krw, a.max_order_pct) : none,
                    a.daily_loss_limit_krw ? won(Number(a.daily_loss_limit_krw)) : none,
                    a.stop ? (
                      <>
                        <Badge tone="bad">{stopNames[a.stop.stop_type]}</Badge>{' '}
                        <button
                          type="button"
                          className="small"
                          onClick={async () => {
                            try {
                              await api('POST', '/accounts/' + a.account_id + '/trading/stops/' + a.stop!.stop_id + '/resolution')
                              setMessage(a.account_alias + ' 계좌의 자동 중지를 풀었습니다.')
                              await load()
                            } catch (reason) {
                              setMessage(explain(reason))
                            }
                          }}
                        >
                          중지 풀기
                        </button>
                      </>
                    ) : (
                      none
                    ),
                    a.orders_supported ? (
                      <button type="button" className="icon-button" aria-label={'자동매매 설정 ' + a.account_alias} title="자동매매 설정" disabled={readOnly()} onClick={() => openAccount(a)}>
                        <Icon name="gear" />
                      </button>
                    ) : (
                      none
                    ),
                  ],
                }))}
              />
            ) : (
              <div className="empty-state">
                <p>연결한 계좌가 없습니다.</p>
                <a className="text-link" href="#/settings">
                  계좌 연결
                </a>
              </div>
            )}
          </section>
          <EntryFilterCard />
          <section className="card assign-list-card" aria-labelledby="assign-title">
            <div className="list-head">
              <h2 id="assign-title">배정</h2>
              <span className="muted">
                사용 중 스윙 {swingAll.filter((a) => a.enabled).length}개, 단타 {daytradeAll.filter((a) => a.enabled).length}개
                {overnightAll.length > 0 ? `, 오버나잇 ${overnightAll.filter((a) => a.enabled).length}개` : ''}
              </span>
              {daytradeAll.length > 0 && (
                <a className="head-link" href="#/daytrade">
                  실시간 단타 모니터
                </a>
              )}
              <button type="button" className="primary" disabled={!passed.length || !tradable.length} onClick={() => openAssignment()}>
                <span className="plus" aria-hidden="true">+</span>배정 추가
              </button>
              {!passed.length && (
                <span className="muted">
                  정식 검증을 통과한 전략 버전이 없어 배정할 수 없습니다. <a className="text-link" href="#/backtests">백테스트</a>
                </span>
              )}
            </div>
            {assignments.length > 0 && (
              <div style={{ marginBottom: 14 }}>
                <Tabs
                  label="배정 전략 구분"
                  views={[
                    { label: `전체 (${assignments.length})`, selected: modeFilter === 'all', select: () => setModeFilter('all') },
                    { label: `스윙 (${swingAll.length})`, selected: modeFilter === 'swing', select: () => setModeFilter('swing') },
                    { label: `단타 (${daytradeAll.length})`, selected: modeFilter === 'daytrade', select: () => setModeFilter('daytrade') },
                    ...(overnightAll.length > 0 ? [{ label: `오버나잇 (${overnightAll.length})`, selected: modeFilter === 'overnight', select: () => setModeFilter('overnight') }] : []),
                  ]}
                />
              </div>
            )}
            {visibleAssignments.length ? (
              <DataTable
                grid
                label="전략 배정"
                columns={[{ label: '전략' }, { label: '계좌', detail: true }, { label: '대상', detail: true }, { label: '예산', numeric: true, detail: true }, { label: '동시 보유', numeric: true, detail: true }, { label: '오늘 계획', numeric: true, detail: true }, { label: '사용' }, { label: '관리', end: true }]}
                rows={visibleAssignments.map((a) => {
                  const target = targetOf(a)
                  return {
                  key: a.assignment_id,
                  cells: [
                    <span className="assign-strategy-cell" title={a.strategy_name + ' v' + a.version_no}>
                      <strong className="assign-strategy-name">
                        {a.strategy_name}
                      </strong>{' '}
                      <strong className="assign-strategy-ver">v{a.version_no}</strong>{' '}
                      {isDaytrade(a) ? (
                        <Badge tone="ok">단타 WS</Badge>
                      ) : isOvernight(a) ? (
                        <Badge tone="ok">오버나잇 동시호가</Badge>
                      ) : (
                        <Badge tone="none">스윙</Badge>
                      )}
                      {a.version_status !== 'passed' && (
                        <>
                          {' '}
                          <Badge tone="bad">검증 미달</Badge>
                        </>
                      )}
                    </span>,
                    <span className="assign-cell-clip" title={a.account_alias}>{a.account_alias}</span>,
                    <span className="assign-cell-clip" title={target}>{target}</span>,
                    withShare(a.budget_applied_krw ?? a.budget_krw, a.budget_pct),
                    a.max_positions + '종목',
                    a.plans_today + '건',
                    <button type="button" role="switch" aria-checked={a.enabled} aria-label={a.strategy_name + ' v' + a.version_no + ' 배정 사용'} className="switch" onClick={() => toggleAssignment(a)}>
                      <span aria-hidden="true" />
                      {a.enabled ? '켜짐' : '꺼짐'}
                    </button>,
                    <span className="row-tools">
                      <button type="button" className="icon-button" aria-label={'배정 수정 ' + a.strategy_name} title="배정 수정" onClick={() => openAssignment(a)}>
                        <Icon name="gear" />
                      </button>
                      <button type="button" className="icon-button danger" aria-label={'배정 삭제 ' + a.strategy_name} title="배정 삭제" onClick={() => (setRemoving(a), removeDialog.current?.showModal())}>
                        <Icon name="trash" />
                      </button>
                    </span>,
                  ],
                }})}
              />
            ) : (
              <div className="empty-state">
                <p>
                  {assignments.length
                    ? modeFilter === 'daytrade'
                      ? '배정한 단타 전략이 없습니다. + 배정 추가에서 검증 통과한 단타 버전을 추가하세요.'
                      : '배정한 스윙 전략이 없습니다.'
                    : '배정이 없습니다. 배정은 전략 버전이 어느 계좌에서 어느 종목을 얼마의 예산으로 매매할지 정합니다.'}
                </p>
              </div>
            )}
          </section>
        </>
      )}
      <dialog ref={resume} aria-labelledby="resume-title">
        <h2 id="resume-title">전체 정지 풀기</h2>
        <p>전체 정지를 풀면 실제 주문이 나갈 수 있습니다. 자동매수가 켜진 계좌는 {tradable.filter((a) => a.auto_enabled).length}개, 자동매도가 켜진 계좌는 {tradable.filter((a) => a.auto_sell_enabled).length}개입니다.</p>
        <div className="work-actions">
          <button type="button" autoFocus onClick={() => resume.current?.close()}>
            취소
          </button>
          <button type="button" className="primary" onClick={() => (resume.current?.close(), setHalt(false))}>
            전체 정지 풀기
          </button>
        </div>
      </dialog>
      <dialog ref={accountDialog} aria-labelledby="account-trading-title">
        <h2 id="account-trading-title">{editing?.account_alias} 자동매매</h2>
        <form className="work-form" noValidate onSubmit={saveAccount}>
          <label className="check-line">
            <input type="checkbox" checked={setting.on} onChange={(event) => setSetting({ ...setting, on: event.target.checked })} />
            이 계좌에서 자동매수를 켭니다
          </label>
          {setting.on && <p className="notice warn">켜면 이 계좌의 배정이 실제 매수 주문을 냅니다. 전체 정지가 풀려 있어야 주문이 나갑니다.</p>}
          <label>
            주문 한 건의 최대 금액 (원)
            <input name="order" type="text" inputMode="numeric" value={grouped(setting.order)} onChange={(event) => (setSetting({ ...setting, order: ungrouped(event.target.value) }), setFormError(null))} {...invalid('order')} />
          </label>
          <label>
            계좌 평가액 대비 비율 (%) <span className="optional">(선택)</span>
            <input name="orderPct" type="text" inputMode="decimal" placeholder="2" value={grouped(setting.orderPct)} onChange={(event) => (setSetting({ ...setting, orderPct: ungrouped(event.target.value) }), setFormError(null))} {...invalid('orderPct')} />
          </label>
          <p className="help">
            비율을 적으면 주문 한 건의 최대 금액이 마지막으로 읽은 평가액의 그 비율이 됩니다.
            {editing?.equity_krw && shareOk(setting.orderPct) && setting.orderPct ? ' 지금 평가액 ' + won(Number(editing.equity_krw)) + '의 ' + Number(setting.orderPct) + '%는 ' + won(Math.floor((Number(editing.equity_krw) * Number(setting.orderPct)) / 100)) + '입니다.' : ''} 비워 두면 위의 금액을 씁니다. 잔고를 읽지 못한 동안에도 위의 금액을 씁니다.
          </p>
          <label>
            하루 손실 한도 (원) <span className="optional">(선택)</span>
            <input name="loss" type="text" inputMode="numeric" value={grouped(setting.loss)} onChange={(event) => (setSetting({ ...setting, loss: ungrouped(event.target.value) }), setFormError(null))} {...invalid('loss')} />
          </label>
          <p className="help">오늘의 자동매매 손익이 이 금액만큼 손실이면 그 계좌의 새 진입을 멈춥니다. 보유분의 청산은 계속합니다.</p>
          {problem}
          <div className="work-actions">
            <button type="button" onClick={() => accountDialog.current?.close()}>
              취소
            </button>
            <button className="primary">저장</button>
          </div>
        </form>
      </dialog>
      <dialog ref={assignDialog} aria-labelledby="assignment-title">
        <h2 id="assignment-title">{draft.id ? '배정 수정' : '배정 추가'}</h2>
        <form className="work-form" noValidate onSubmit={saveAssignment}>
          <label>
            계좌
            <select name="account" value={draft.account} disabled={!!draft.id} onChange={(event) => setDraft({ ...draft, account: event.target.value })} {...invalid('account')}>
              {tradable.map((a) => (
                <option key={a.account_id} value={a.account_id}>
                  {a.account_alias}
                </option>
              ))}
            </select>
          </label>
          <label>
            전략 버전
            <select name="version" value={draft.version} disabled={!!draft.id} onChange={(event) => setDraft({ ...draft, version: event.target.value })} {...invalid('version')}>
              {(draft.id ? versions.filter((v) => v.version_id === draft.version) : passed).map((v) => (
                <option key={v.version_id} value={v.version_id}>
                  {v.label}
                </option>
              ))}
            </select>
          </label>
          <label>
            대상 종목
            <select
              name="group"
              value={draft.group}
              onChange={(event) => (setDraft({ ...draft, group: event.target.value }), setFormError(null))}
              {...invalid('group')}
              aria-describedby={['assign-stocks-help', invalid('group')['aria-describedby']].filter(Boolean).join(' ')}
            >
              {!draft.group && <option value="">고르지 않음</option>}
              <option value={WIDE} disabled={!wideAllowed || !wide.count}>
                넓은 대상 (분봉이 있는 {wide.count.toLocaleString('ko-KR')}종목{wideAllowed ? '' : ', 이 전략은 쓸 수 없음'})
              </option>
              {groups.map((g) => (
                <option key={g.group_id} value={g.group_id} disabled={!g.items.length || g.items.length > groupLimit}>
                  {g.name} ({g.items.length}종목{g.items.length > groupLimit ? ', ' + groupLimit + '종목 초과' : ''})
                </option>
              ))}
            </select>
            <small id="assign-stocks-help">{draft.group === WIDE ? '아침에 일봉으로 후보를 고르고, 장중에 돌파선에 3% 안으로 다가온 종목만 감시합니다. 한 번에 60종목까지 감시합니다.' : '관심 그룹은 ' + groupLimit + '종목까지이고, 모든 종목을 매분 감시합니다.'}</small>
          </label>
          <label>
            예산 (원)
            <input name="budget" type="text" inputMode="numeric" value={grouped(draft.budget)} onChange={(event) => (setDraft({ ...draft, budget: ungrouped(event.target.value) }), setFormError(null))} {...invalid('budget')} />
          </label>
          <label>
            계좌 평가액 대비 비율 (%) <span className="optional">(선택)</span>
            <input name="budgetPct" type="text" inputMode="decimal" placeholder="30" value={grouped(draft.budgetPct)} onChange={(event) => (setDraft({ ...draft, budgetPct: ungrouped(event.target.value) }), setFormError(null))} {...invalid('budgetPct')} aria-describedby={['budget-pct-help', invalid('budgetPct')['aria-describedby']].filter(Boolean).join(' ')} />
            <small id="budget-pct-help">
              비율을 적으면 예산이 마지막으로 읽은 평가액의 그 비율이 됩니다.
              {(() => {
                const equity = Number(state?.accounts.find((a) => a.account_id === draft.account)?.equity_krw)
                return equity && draft.budgetPct && shareOk(draft.budgetPct) ? ' 지금 평가액 ' + won(equity) + '의 ' + Number(draft.budgetPct) + '%는 ' + won(Math.floor((equity * Number(draft.budgetPct)) / 100)) + '입니다.' : ''
              })()}{' '}
              비워 두면 위의 예산을 씁니다. 새로 만드는 계획부터 적용합니다.
              {(() => {
                const editing = assignments.find((a) => a.assignment_id === draft.id)
                return editing?.available_krw != null ? ' 지금 이 배정은 ' + won(Number(editing.used_krw ?? 0)) + '을 운용 중이고, 새 진입에 쓸 수 있는 금액은 ' + won(Number(editing.available_krw)) + '입니다.' : ''
              })()}
            </small>
          </label>
          <label>
            동시 보유 종목 수
            <input name="positions" type="text" inputMode="numeric" value={grouped(draft.positions)} onChange={(event) => (setDraft({ ...draft, positions: ungrouped(event.target.value) }), setFormError(null))} {...invalid('positions')} />
          </label>
          {problem}
          <div className="work-actions">
            <button type="button" onClick={() => assignDialog.current?.close()}>
              취소
            </button>
            <button className="primary">{draft.id ? '저장' : '배정 추가'}</button>
          </div>
        </form>
      </dialog>
      <dialog ref={removeDialog} aria-labelledby="assignment-remove-title">
        <h2 id="assignment-remove-title">배정 삭제</h2>
        <p>
          {removing?.strategy_name} v{removing?.version_no} 배정을 삭제합니다. 진입을 기다리는 계획은 종료됩니다. 지난 계획과 주문 기록은 남습니다.
        </p>
        <div className="work-actions">
          <button type="button" autoFocus onClick={() => removeDialog.current?.close()}>
            취소
          </button>
          <button
            type="button"
            className="danger-fill"
            onClick={async () => {
              removeDialog.current?.close()
              if (!removing) return
              try {
                await api('DELETE', '/assignments/' + removing.assignment_id)
                setMessage('배정을 삭제했습니다.')
                await loadAll()
              } catch (reason) {
                setMessage(explain(reason))
              }
            }}
          >
            삭제
          </button>
        </div>
      </dialog>
    </Frame>
  )
}
