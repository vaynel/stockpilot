import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { FillTable, TradeSide } from '../FillTable'
import { QueryBar } from '../QueryBar'
import { won } from '../orders'
import { profitClass, signedWon } from '../portfolioData'
import { DataTable, Stamp } from '../strategy/Table'
import { BackLink, Crumb, SectionTabs } from '../workspace/Frame'
import { api, explain, kst, sourceNames, tableFill, todayKst } from './api'
import type { FillRow } from './api'

interface Listing {
  total: number
  buy_amount_krw: string
  sell_amount_krw: string
  fills: FillRow[]
  accounts: { account_id: string; account_alias: string }[]
}
interface OrderDetail {
  order_id: string
  account_alias: string
  symbol: string
  name: string
  side: 'buy' | 'sell'
  source: keyof typeof sourceNames
  origin: 'myfin' | 'broker' | 'stockpilot'
  channel: string | null
  status: string
  ordered_at: string
  order_price_krw: string | null
  order_qty: number
  filled_qty: number
  avg_fill_price_krw: string | null
  open_qty: number
  broker_order_no: string | null
  fills: { fill_id: string; executed_at: string; qty: number; price_krw: string; amount_krw: string; granularity: string }[]
  realized: { qty: number; entry_price_krw: string; exit_price_krw: string; net_pnl_krw: string; fee_krw: string; tax_krw: string }[]
  realized_pnl_krw: string | null
  realized_by_day: boolean
  // Why StockPilot placed the order and the plan that placed it. Both null for an order placed by hand.
  reason: string | null
  plan_id: string | null
}
const statusNames: Record<string, string> = {
  sent: '전송됨', acceptance_pending: '접수 확인 중', accepted: '접수됨', rejected: '거절됨', partially_filled: '부분 체결', filled: '전량 체결',
  cancel_pending: '취소 확인 중', cancelled: '취소 완료', expired: '미체결로 마감', send_failed: '전송 실패',
}
const originNames = { myfin: 'MyFin에서 옮긴 기록', broker: '증권사 내역에서 수집', stockpilot: 'StockPilot 주문' }
const sourceCodes: Record<string, string> = { 자동: 'auto', 직접: 'personal' }
const daysAgo = (days: number) => kst(new Date(Date.now() - days * 86_400_000).toISOString()).date
const moment = (iso: string) => kst(iso).date.replaceAll('-', '.') + ' ' + kst(iso).time

// The list and the detail share one address pattern: #/orders?conditions and #/orders/{order}.
function read(hash: string) {
  const [path, search] = hash.slice(2).split('?')
  const params = new URLSearchParams(search)
  const day = (key: string) => (/^\d{4}-\d{2}-\d{2}$/.test(params.get(key) ?? '') ? params.get(key)! : '')
  const end = day('end') || todayKst()
  const start = day('start') || daysAgo(29)
  return {
    order: path.startsWith('orders/') ? path.slice(7) : '',
    query: params.get('q') ?? '',
    active: { account: params.get('account') ?? '', start: start <= end ? start : end, end, source: params.get('source') === '자동' || params.get('source') === '직접' ? params.get('source')! : '' },
  }
}

function Detail({ id }: { id: string }) {
  const [order, setOrder] = useState<OrderDetail | null>(null)
  const [error, setError] = useState('')
  useEffect(() => {
    setOrder(null)
    api<OrderDetail>('GET', '/orders/' + id).then(setOrder, (reason) => setError(reason?.code === 'order_not_found' ? '주문을 찾을 수 없습니다. 주문 번호가 바뀌었거나 조회할 수 없는 주문입니다.' : explain(reason)))
  }, [id])
  if (error)
    return (
      <section className="card">
        <div className="empty-state">
          <p role="alert">{error}</p>
        </div>
      </section>
    )
  if (!order)
    return (
      <section className="card">
        <p className="muted">주문을 불러오는 중입니다.</p>
      </section>
    )
  const side = order.side === 'buy' ? '매수' : '매도'
  const amount = order.fills.reduce((sum, f) => sum + Number(f.amount_krw), 0)
  const profit = order.realized_pnl_krw === null ? null : Math.round(Number(order.realized_pnl_krw))
  let filled = 0
  return (
    <section className="card" aria-labelledby="detail-title">
      <div className="section-head">
        <h2 id="detail-title">
          {order.name} <TradeSide side={side} /> {order.order_qty.toLocaleString('ko-KR')}주 {statusNames[order.status] ?? order.status}
        </h2>
        <small>증권사 주문 번호 {order.broker_order_no ?? '없음'}</small>
      </div>
      {order.reason && (
        <div className="order-why">
          <span className="order-why-label">주문 이유</span>
          <p>{order.reason}</p>
          {order.plan_id && (
            <a className="text-link" href={'#/monitor?plan=' + order.plan_id}>
              이 주문을 낸 매매 계획 보기
            </a>
          )}
        </div>
      )}
      <dl className="detail">
        <div>
          <dt>체결 금액</dt>
          <dd className="amount">{order.filled_qty ? won(Math.round(amount)) : '체결 없음'}</dd>
        </div>
        <div>
          <dt>주문 일시</dt>
          <dd>{moment(order.ordered_at)}</dd>
        </div>
        <div>
          <dt>계좌</dt>
          <dd>{order.account_alias}</dd>
        </div>
        <div>
          <dt>종목 코드</dt>
          <dd>{order.symbol}</dd>
        </div>
        <div>
          <dt>주문 출처</dt>
          <dd>
            {sourceNames[order.source]} 주문{order.channel ? ', ' + order.channel : ''}
          </dd>
        </div>
        <div>
          <dt>주문가</dt>
          <dd>{order.order_price_krw && Number(order.order_price_krw) > 0 ? won(Number(order.order_price_krw)) : '시장가 또는 미확인'}</dd>
        </div>
        <div>
          <dt>평균 체결가</dt>
          <dd>{order.avg_fill_price_krw ? won(Math.round(Number(order.avg_fill_price_krw))) : '체결 없음'}</dd>
        </div>
        <div>
          <dt>체결 수량과 미체결 잔량</dt>
          <dd>
            {order.filled_qty.toLocaleString('ko-KR')}주, 잔량 {order.open_qty.toLocaleString('ko-KR')}주
          </dd>
        </div>
        {order.side === 'sell' && (
          <div>
            <dt>{order.realized_by_day ? '그날 이 종목 매도 전체의 실현손익' : '실현손익 (수수료와 세금 차감)'}</dt>
            <dd className={profit === null ? undefined : profitClass(profit)}>{profit === null ? '대응한 매수 기록 없음' : signedWon(profit)}</dd>
          </div>
        )}
        <div>
          <dt>기록 출처</dt>
          <dd>{originNames[order.origin]}</dd>
        </div>
      </dl>
      <h3>처리 경과</h3>
      <DataTable
        compact
        grid
        label="처리 경과"
        columns={[{ label: '사건' }, { label: '일시' }, { label: '체결가', numeric: true }, { label: '수량', numeric: true }, { label: '누적 체결', numeric: true, detail: true }, { label: '미체결 잔량', numeric: true, detail: true }]}
        rows={[
          { key: 'order', cells: ['주문', <Stamp {...kst(order.ordered_at)} />, order.order_price_krw && Number(order.order_price_krw) > 0 ? won(Number(order.order_price_krw)) : '', order.order_qty + '주', '0주', order.order_qty + '주'] },
          ...order.fills.map((f) => {
            filled += f.qty
            return { key: f.fill_id, cells: [f.granularity === 'order_total' ? '체결 합계' : '체결', <Stamp {...kst(f.executed_at)} />, won(Math.round(Number(f.price_krw))), f.qty + '주', filled + '주', Math.max(0, order.order_qty - filled) + '주'] }
          }),
          ...(order.fills.length || order.status === 'accepted' ? [] : [{ key: 'end', cells: [statusNames[order.status] ?? order.status, '', '', '', '0주', '0주'] }]),
        ]}
      />
      {order.realized.length > 0 && (
        <>
          <h3>실현손익 내역</h3>
          <DataTable
            compact
            grid
            label="실현손익 내역"
            columns={[{ label: '수량', numeric: true }, { label: '매입가', numeric: true }, { label: '매도가', numeric: true }, { label: '수수료와 세금', numeric: true, detail: true }, { label: '실현손익', numeric: true }]}
            rows={order.realized.map((m, i) => {
              const net = Math.round(Number(m.net_pnl_krw))
              return { key: String(i), cells: [m.qty + '주', won(Math.round(Number(m.entry_price_krw))), won(Math.round(Number(m.exit_price_krw))), won(Math.round(Number(m.fee_krw) + Number(m.tax_krw))), <span className={profitClass(net)}>{signedWon(net)}</span>] }
            })}
          />
        </>
      )}
    </section>
  )
}

// Fills as the server has them: imported history and what the broker sync collected.
export function Orders({ shown }: { shown: boolean }) {
  const [state, setState] = useState(() => read(location.hash))
  const [data, setData] = useState<Listing | null>(null)
  const [error, setError] = useState('')
  const heading = useRef<HTMLHeadingElement>(null)
  // The address of the list the detail was opened from, so the return shows the same conditions.
  const listAddress = useRef('#/orders')
  useEffect(() => {
    const change = () => /^#\/orders(?:[/?]|$)/.test(location.hash) && setState(read(location.hash))
    window.addEventListener('hashchange', change)
    return () => window.removeEventListener('hashchange', change)
  }, [])
  const { order, query, active } = state
  const accountId = data?.accounts.find((a) => a.account_alias === active.account)?.account_id
  useEffect(() => {
    // The address can already be a detail while this state still says list, so the address itself is asked.
    if (!shown || order || read(location.hash).order) return
    listAddress.current = /^#\/orders(\?|$)/.test(location.hash) ? location.hash : '#/orders'
    const params = new URLSearchParams({ start: active.start, end: active.end })
    if (query.trim()) params.set('q', query.trim())
    if (sourceCodes[active.source]) params.set('source', sourceCodes[active.source])
    if (accountId) params.append('account_ids', accountId)
    let current = true
    api<Listing>('GET', '/fills?' + params).then(
      (next) => current && (setData(next), setError('')),
      (reason) => current && setError(explain(reason)),
    )
    return () => {
      current = false
    }
  }, [shown, order, query, active.start, active.end, active.source, accountId])
  useLayoutEffect(() => {
    if (!shown) return
    document.title = (order ? '주문 상세' : '주문 이력') + ' | StockPilot'
    if (order) window.scrollTo(0, 0)
    heading.current?.focus({ preventScroll: true })
  }, [shown, order])
  // Conditions live in the address, so a reload, a shared link and the return from a detail show the same list.
  // Reset changes the conditions and the search in one go, as two calls. The second must see what the first asked for.
  const asked = useRef({ query, active })
  asked.current = { query, active }
  function apply(nextQuery: string, next: typeof active, typing = false) {
    asked.current = { query: nextQuery, active: next }
    const params = new URLSearchParams({ start: next.start, end: next.end })
    if (nextQuery.trim()) params.set('q', nextQuery.trim())
    if (next.account) params.set('account', next.account)
    if (next.source) params.set('source', next.source)
    // The state changes at once, so the search field never lags behind the keys. The address follows without a navigation:
    // typing rewrites it in place, and an applied condition is one step of the back button.
    const address = '#/orders?' + params
    setState({ order: '', query: nextQuery, active: next })
    listAddress.current = address
    if (typing) history.replaceState(history.state, '', address)
    else if (location.hash !== address) history.pushState(history.state, '', address)
  }
  const defaults = { account: '', start: daysAgo(29), end: todayKst(), source: '' }
  const rows = data?.fills ?? []
  return (
    <main className="container work-page orders" data-live="true">
      <Crumb screen={order ? 'order' : 'orders'} />
      <div className="page-head">
        {order && <BackLink href={listAddress.current} label="주문 이력으로" />}
        <h1 tabIndex={-1} ref={heading}>
          {order ? '주문 상세' : '주문 이력'}
        </h1>
        {!order && <SectionTabs screen="orders" />}
      </div>
      <section className="card" hidden={!!order} aria-label="체결 조회">
        <QueryBar
          title="체결 조회"
          accounts={data?.accounts.map((a) => a.account_alias) ?? []}
          initial={defaults}
          maxDate={todayKst()}
          query={query}
          onSearch={(next) => apply(next, asked.current.active, true)}
          active={active}
          onApply={(next) => apply(asked.current.query, next)}
          orderSource
        />
        {error ? (
          <div className="empty-state">
            <p role="alert">{error}</p>
            <button type="button" onClick={() => setState({ ...state })}>
              다시 시도
            </button>
          </div>
        ) : (
          <>
            <div className="summary" role="status" aria-label="적용된 조회 결과" aria-live="polite" aria-atomic="true">
              <strong>체결 {(data?.total ?? 0).toLocaleString('ko-KR')}건</strong>
              {data && (
                <span>
                  매수 {won(Math.round(Number(data.buy_amount_krw)))}, 매도 {won(Math.round(Number(data.sell_amount_krw)))}
                </span>
              )}
            </div>
            <FillTable rows={rows.map(tableFill)} why />
            {data && data.total > rows.length && <p className="help">최근 {rows.length}건만 표시했습니다. 기간을 좁히면 나머지를 볼 수 있습니다.</p>}
            {data && !rows.length && (
              <div className="empty-state">
                <p>조회 조건에 맞는 체결이 없습니다.</p>
                <button
                  type="button"
                  onClick={() => {
                    apply('', defaults)
                    heading.current?.focus()
                  }}
                >
                  조건 초기화
                </button>
              </div>
            )}
            {!data && <p className="muted">체결을 불러오는 중입니다.</p>}
          </>
        )}
      </section>
      {order && <Detail key={order} id={order} />}
    </main>
  )
}
