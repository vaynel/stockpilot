import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import type { MouseEvent } from 'react'
import { FillTable, TradeSide } from './FillTable'
import { QueryBar } from './QueryBar'
import { accounts, defaults, fills, filterFills, sampleDate, won } from './orders'
import type { Fill } from './orders'
import { logSection } from './workspace/catalog'

function readDetail() {
  return fills.find((fill) => location.hash === '#/orders/' + fill.id)
}

function OrderDetail({ fill, onBack }: { fill: Fill; onBack: () => void }) {
  const price = fill.amount / fill.quantity
  const expected = fill.id === 'sp-1127-01' ? 245000 : fill.id === 'sp-1127-04' ? 110000 : undefined
  const back = useRef<HTMLButtonElement>(null)
  useLayoutEffect(() => {
    back.current?.focus()
  }, [])
  return (
    <section className="card" aria-labelledby="detail-title">
      <div className="section-head">
        <h2 id="detail-title">{fill.name} 주문 상세</h2>
        <button ref={back} onClick={onBack}>
          목록으로
        </button>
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
      <nav className="work-actions detail-links" aria-label="관련 기록">
        <a href={'#/journal/' + fill.date}>체결일 매매일지</a>
        {fill.source === '직접' && <a href={'#/add?date=' + fill.date}>매매 기록 추가</a>}
        {fill.source === '자동' && (
          <>
            {fill.code === '033780' && <a href="#/sellDecision">매도 판단 기록</a>}
            {fill.code === '000660' && (
              <>
                <a href="#/decision">매수 판단 기록</a>
                <a href="#/recap">종목별 체결 복기</a>
              </>
            )}
            <a href="#/log">회차 실행 이력</a>
          </>
        )}
      </nav>
    </section>
  )
}

export function OrderHistory() {
  const [query, setQuery] = useState('')
  const [active, setActive] = useState(defaults)
  const [detail, setDetail] = useState(readDetail)
  const lastFill = useRef<string | null>(null)
  const rows = filterFills(query, active)

  useEffect(() => {
    const readLocation = () => setDetail(readDetail())
    window.addEventListener('popstate', readLocation)
    window.addEventListener('hashchange', readLocation)
    return () => {
      window.removeEventListener('popstate', readLocation)
      window.removeEventListener('hashchange', readLocation)
    }
  }, [])
  useLayoutEffect(() => {
    if (!detail && lastFill.current) document.getElementById(lastFill.current)?.focus({ preventScroll: true })
  }, [detail])

  function openDetail(event: MouseEvent<HTMLAnchorElement>, fill: Fill) {
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button !== 0) return
    event.preventDefault()
    lastFill.current = fill.id
    history.pushState({ fromList: true }, '', '#/orders/' + fill.id)
    setDetail(fill)
  }
  function goBack() {
    if (history.state?.fromList) return history.back()
    history.replaceState(null, '', '#/orders')
    setDetail(undefined)
  }
  return (
    <>
      <main className="container">
        <nav className="work-tabs log-tabs" aria-label={logSection.label}>
          {logSection.links.map(([id, label]) => (
            <a key={id} href={'#/' + id} aria-current={id === 'orders' ? 'page' : undefined}>
              {label}
            </a>
          ))}
        </nav>
        <div className="page-head">
          <h1>주문 이력</h1>
          <small>예시 데이터 기준일 {sampleDate.replaceAll('-', '.')}</small>
        </div>
        <section className="card" hidden={!!detail} aria-label="체결 조회">
          <QueryBar
            title="체결 조회"
            accounts={accounts}
            initial={defaults}
            maxDate={sampleDate}
            query={query}
            onSearch={setQuery}
            active={active}
            onApply={setActive}
            orderSource
          />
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
        {detail && <OrderDetail fill={detail} onBack={goBack} />}
      </main>
    </>
  )
}
