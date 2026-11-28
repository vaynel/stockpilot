import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import type { MouseEvent } from 'react'
import { FillTable, TradeSide } from './FillTable'
import { QueryBar } from './QueryBar'
import { accounts, defaults, fills, filterFills, sampleDate, won } from './orders'
import type { Fill } from './orders'
import { SectionTabs } from './workspace/Frame'
import { backLink } from './workspace/nav'
import { DataTable } from './strategy/Table'
import { runs } from './strategy/model'

// '' is the list, an id is a detail. An id that matches no order is shown as not found.
function readOrder() {
  return /^#\/orders\/([^?]+)/.exec(location.hash)?.[1] ?? ''
}
const orderParams = () => new URLSearchParams(location.hash.split('?')[1])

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
            {fill.date} {fill.time}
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
          <dt>거래 방향</dt>
          <dd>
            <TradeSide side={fill.side} />
          </dd>
        </div>
        <div>
          <dt>체결 수량</dt>
          <dd>{fill.quantity}주</dd>
        </div>
        <div>
          <dt>평균 체결가</dt>
          <dd>{won(price)}</dd>
        </div>
        <div>
          <dt>당시 예상가</dt>
          <dd>{expected === undefined ? '자료 없음' : won(expected)}</dd>
        </div>
        <div>
          <dt>예상가와 주당 차이</dt>
          <dd>{expected === undefined ? '비교 불가' : won(price - expected)}</dd>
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
        <a href={'#/journal/' + fill.date + '?fill=' + fill.id}>체결일 매매일지</a>
        {fill.source === '자동' && (
          <>
            {run && params.get('from')?.split(',').at(-1) !== 'decision' && (
              <a href={'#/decision?' + new URLSearchParams({ run: run.id, order: fill.id, from: 'order' })}>회차 판단 기록</a>
            )}
          </>
        )}
      </nav>
    </section>
  )
}

export function OrderHistory({ shown }: { shown: boolean }) {
  const [query, setQuery] = useState('')
  const [active, setActive] = useState(defaults)
  const [order, setOrder] = useState(readOrder)
  const lastFill = useRef<string | null>(null)
  const heading = useRef<HTMLHeadingElement>(null)
  const rows = filterFills(query, active)
  const detail = fills.find((fill) => fill.id === order)

  useEffect(() => {
    const readLocation = () => setOrder(readOrder())
    window.addEventListener('popstate', readLocation)
    window.addEventListener('hashchange', readLocation)
    return () => {
      window.removeEventListener('popstate', readLocation)
      window.removeEventListener('hashchange', readLocation)
    }
  }, [])
  useLayoutEffect(() => {
    if (!shown) return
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
  function goBack(event: MouseEvent<HTMLAnchorElement>) {
    if (!history.state?.fromList || event.metaKey || event.ctrlKey) return
    event.preventDefault()
    history.back()
  }
  return (
    <main className="container work-page orders">
      <SectionTabs screen="orders" />
      {back && (
        <a className="work-parent" href={back[0]} onClick={goBack}>
          <span aria-hidden="true">← </span>
          {back[1]}
        </a>
      )}
      <div className="page-head">
        <h1 tabIndex={-1} ref={heading}>
          {order ? '주문 상세' : '주문 이력'}
        </h1>
        <small>예시 데이터 기준일 {sampleDate.replaceAll('-', '.')}</small>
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
        </div>
        <FillTable rows={rows} onOpen={openDetail} />
        {!rows.length && <p className="empty">조회 조건에 맞는 결과가 없습니다.</p>}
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
