import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import type { MouseEvent } from 'react'
import { FillTable, TradeSide } from './FillTable'
import { QueryBar } from './QueryBar'
import { accounts, defaults, fills, filterFills, sampleDate, won } from './orders'
import type { Fill } from './orders'
import { BackLink, Crumb, SectionTabs } from './workspace/Frame'
import { backLink, journalLink, onward } from './workspace/nav'
import { DataTable } from './strategy/Table'
import { runs } from './strategy/model'

// '' is the list, an id is a detail. An id that matches no order is shown as not found.
function readOrder() {
  return /^#\/orders\/([^?]+)/.exec(location.hash)?.[1] ?? ''
}
const orderParams = () => new URLSearchParams(location.hash.split('?')[1])

const onList = () => /^#\/orders(\?|$)/.test(location.hash)
// Conditions in the address of the list. Another screen's address is never read, and a reversed period is ignored.
function listConditions() {
  const params = onList() ? orderParams() : new URLSearchParams()
  const day = (key: string) => (/^\d{4}-\d{2}-\d{2}$/.test(params.get(key) ?? '') ? params.get(key)! : '')
  const start = day('start') || defaults.start
  const end = day('end') || defaults.end
  return {
    query: params.get('q') ?? '',
    active: {
      account: accounts.includes(params.get('account') ?? '') ? params.get('account')! : defaults.account,
      start: start <= end ? start : defaults.start,
      end: start <= end ? end : defaults.end,
      source: ['자동', '직접'].includes(params.get('source') ?? '') ? params.get('source')! : defaults.source,
    },
  }
}

function OrderDetail({ fill }: { fill: Fill }) {
  const price = fill.amount / fill.quantity
  const run = runs.find((r) => r.order === fill.id)
  const expected = run?.basePrice
  const params = orderParams()
  return (
    <section className="card" aria-labelledby="detail-title">
      <div className="section-head">
        <h2 id="detail-title">
          {fill.name} <TradeSide side={fill.side} /> {fill.quantity}주 전량 체결
        </h2>
        <small>주문 번호 {fill.id}</small>
      </div>
      <dl className="detail">
        <div>
          <dt>체결 금액</dt>
          <dd className="amount">{won(fill.amount)}</dd>
        </div>
        <div>
          <dt>체결 일시</dt>
          <dd>
            {fill.date.replaceAll('-', '.')} {fill.time}
          </dd>
        </div>
        <div>
          <dt>계좌</dt>
          <dd>{fill.account}</dd>
        </div>
        <div>
          <dt>종목 코드</dt>
          <dd>{fill.code}</dd>
        </div>
        <div>
          <dt>주문 출처</dt>
          <dd>{fill.source} 주문</dd>
        </div>
        <div>
          <dt>평균 체결가</dt>
          <dd>{won(price)}</dd>
        </div>
        <div>
          <dt>판단 당시 예상가</dt>
          <dd>{expected === undefined ? '자료 없음' : won(expected)}</dd>
        </div>
        <div>
          <dt>예상가와 체결가 차이 (주당)</dt>
          <dd>
            {expected === undefined
              ? '비교 불가'
              : price === expected
                ? '0원 (차이 없음)'
                : (price > expected ? '+' : '-') + won(Math.abs(price - expected)) + ((price > expected) === (fill.side === '매수') ? ' (불리)' : ' (유리)')}
          </dd>
        </div>
      </dl>
      <h3>처리 경과</h3>
      <DataTable
        compact
        label="처리 경과"
        columns={[{ label: '사건' }, { label: '일시' }, { label: '체결가', numeric: true }, { label: '수량', numeric: true }, { label: '누적 체결', numeric: true }, { label: '미체결 잔량', numeric: true }]}
        rows={[{ key: 'fill', cells: ['체결', fill.date.replaceAll('-', '.') + ' ' + fill.time, won(price), fill.quantity + '주', fill.quantity + '주', '0주'] }]}
      />
      <nav className="work-actions detail-links" aria-label="관련 기록">
        <a href={journalLink('order', new URLSearchParams([...params, ['order', fill.id]]), fill.date, { fill: fill.id })}>체결일 매매일지</a>
        {fill.source === '자동' && (
          <>
            {run && params.get('from')?.split(',').at(-1) !== 'decision' && (
              <a href={onward('order', 'decision', new URLSearchParams([...params, ['order', fill.id]]), { run: run.id })}>회차 판단 기록</a>
            )}
          </>
        )}
      </nav>
      {fill.source === '직접' && <p className="muted">직접 낸 주문이라 회차 판단 기록이 없습니다.</p>}
    </section>
  )
}

export function OrderHistory({ shown }: { shown: boolean }) {
  const [query, setQuery] = useState(() => listConditions().query)
  const [active, setActive] = useState(() => listConditions().active)
  const [order, setOrder] = useState(readOrder)
  const lastFill = useRef<string | null>(null)
  const heading = useRef<HTMLHeadingElement>(null)
  const rows = filterFills(query, active)
  const detail = fills.find((fill) => fill.id === order)

  useEffect(() => {
    const readLocation = () => setOrder(readOrder())
    // A link from another screen can carry conditions, such as the week of a report.
    const readConditions = () => {
      readLocation()
      if (!onList() || !location.hash.includes('?')) return
      const next = listConditions()
      setQuery(next.query)
      setActive(next.active)
    }
    window.addEventListener('popstate', readLocation)
    window.addEventListener('hashchange', readConditions)
    return () => {
      window.removeEventListener('popstate', readLocation)
      window.removeEventListener('hashchange', readConditions)
    }
  }, [])
  // The applied conditions are written to the address so a reload or a shared link shows the same list.
  useEffect(() => {
    // This component can render once more while the router is leaving, so the address is checked too.
    if (!shown || order || !/^#\/orders(\?|$)/.test(location.hash)) return
    const next = new URLSearchParams()
    if (query) next.set('q', query)
    for (const key of ['account', 'start', 'end', 'source'] as const) if (active[key] !== defaults[key]) next.set(key, active[key])
    const address = '#/orders' + (next.size ? '?' + next : '')
    if (location.hash !== address) history.replaceState(history.state, '', address)
  }, [query, active, order, shown])
  useLayoutEffect(() => {
    if (!shown) return
    if (order) window.scrollTo(0, 0)
    document.title = (detail ? detail.name + ' 주문 상세' : order ? '주문 상세' : '주문 이력') + ' | StockPilot'
    // This screen stays mounted while hidden. `shown` comes from the router, so focus moves once it is visible.
    const row = !order && lastFill.current
    if (!order) lastFill.current = null
    ;(row ? document.getElementById(row) : heading.current)?.focus({ preventScroll: true })
  }, [order, shown])

  function openDetail(event: MouseEvent<HTMLAnchorElement>, fill: Fill) {
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button !== 0) return
    event.preventDefault()
    lastFill.current = fill.id
    history.pushState({ fromList: true }, '', '#/orders/' + fill.id)
    setOrder(fill.id)
    window.scrollTo(0, 0)
  }
  // Opened from the list, the return goes back to the same list state. Opened from elsewhere, it follows the trail.
  const back = order ? (backLink('order', new URLSearchParams([...orderParams(), ['order', order]])) ?? ['#/orders', '주문 이력으로']) : null
  function goBack(event: MouseEvent<HTMLElement>) {
    if (!history.state?.fromList || event.metaKey || event.ctrlKey) return
    event.preventDefault()
    history.back()
  }
  return (
    <main className="container work-page orders">
      <Crumb screen={back ? 'order' : 'orders'} note={back ? undefined : '증권사에서 확인한 주문과 체결입니다'} />
      <div className="page-head">
        {back && <BackLink href={back[0]} label={back[1]} onClick={goBack} />}
        <h1 tabIndex={-1} ref={heading}>
          {order ? '주문 상세' : '주문 이력'}
        </h1>
        <small>증권사에서 확인한 주문과 체결입니다</small>
        {!back && <SectionTabs screen="orders" />}
      </div>
      <section className="card" hidden={!!order} aria-label="체결 조회">
        <QueryBar title="체결 조회" accounts={accounts} initial={defaults} maxDate={sampleDate} query={query} onSearch={setQuery} active={active} onApply={setActive} orderSource />
        <div className="summary" role="status" aria-label="적용된 조회 결과" aria-live="polite" aria-atomic="true">
          <strong>체결 {rows.length}건</strong>
          <span>
            {active.start.replaceAll('-', '.')} ~ {active.end.replaceAll('-', '.')}
          </span>
          <span>{active.account || '전체 계좌'}</span>
          <span>{active.source ? active.source + ' 주문' : '전체 출처'}</span>
          {query.trim() && <span>검색 {query.trim()}</span>}
        </div>
        <FillTable rows={rows} onOpen={openDetail} />
        {!rows.length && (
          <div className="empty-state">
            <p>조회 조건에 맞는 결과가 없습니다.</p>
            <button
              type="button"
              onClick={() => {
                setQuery('')
                setActive(defaults)
                document.querySelector<HTMLInputElement>('.orders .search-field input')?.focus()
              }}
            >
              조건 초기화
            </button>
          </div>
        )}
      </section>
      {detail && <OrderDetail fill={detail} />}
      {order && !detail && (
        <section className="card">
          <div className="empty-state">
            <p>주문을 찾을 수 없습니다. 주문 번호가 바뀌었거나 조회할 수 없는 주문입니다.</p>
          </div>
        </section>
      )}
    </main>
  )
}
