import { useLayoutEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { SearchField } from './SearchField'
import { QueryBar } from './QueryBar'
import { sampleDate, won } from './orders'
import { balances, portfolioDefaults, portfolioFor, profitClass, signedWon } from './portfolioData'
import type { Holding } from './portfolioData'
import { ProfitTrend } from './ProfitTrend'
import { Badge, DataTable } from './strategy/Table'
import { useWorkspaceValues } from './workspace/state'
import { BackLink, Crumb, SectionTabs } from './workspace/Frame'

function HoldingDetail({
  stock,
  start,
  end,
  scopeLabel,
  children,
}: {
  stock: Holding
  start: string
  end: string
  scopeLabel: string
  children: ReactNode
}) {
  const rate = (stock.profit / stock.cost) * 100
  return (
    <section className="holding-detail" aria-label={stock.name + ' 보유 상세'}>
      <div className="stock-title">
        <h2>{stock.name}</h2>
        <small>
          {stock.code} / {stock.market}
        </small>
        <Badge tone="none">{scopeLabel} 보유분</Badge>
      </div>
      <dl className="metrics">
        <div>
          <dt>평가손익</dt>
          <dd className={'pnl ' + profitClass(stock.profit)}>
            {signedWon(stock.profit)}{' '}
            <small>
              수익률 {rate > 0 ? '+' : ''}
              {rate.toFixed(2)}%
            </small>
          </dd>
        </div>
        <div>
          <dt>평가금액</dt>
          <dd>{won(stock.value)}</dd>
        </div>
        <div>
          <dt>현재가</dt>
          <dd>{won(stock.price)}</dd>
        </div>
        <div>
          <dt>보유 수량</dt>
          <dd>{stock.quantity}주</dd>
        </div>
      </dl>
      {children}
      <ProfitTrend key={stock.code} holding={stock} start={start} end={end} />
      <h3>계좌별 보유 내역</h3>
      <DataTable
        compact
        grid
        label="계좌별 보유 내역"
        columns={[{ label: '계좌' }, { label: '수량', numeric: true }, { label: '평균 매입가', numeric: true, detail: true }, { label: '평가금액', numeric: true }, { label: '평가손익', numeric: true }]}
        rows={stock.lots.map((lot) => {
          const profit = (stock.price - lot.averageCost) * lot.quantity
          return {
            key: lot.account,
            cells: [
              lot.account + ' •• ' + balances.find((b) => b.account === lot.account)?.suffix,
              lot.quantity + '주',
              won(lot.averageCost),
              won(stock.price * lot.quantity),
              <span className={profitClass(profit)}>{signedWon(profit)}</span>,
            ],
          }
        })}
      />
    </section>
  )
}

const scopeKey = 'stockpilot:demo:portfolio-account'

function validScope(value: string | null): value is string {
  return value === '' || balances.some((balance) => balance.account === value)
}

function lastScope() {
  try {
    const saved = localStorage.getItem(scopeKey)
    if (validScope(saved)) return saved
  } catch {
    /* The selection still works for this visit. */
  }
  return ''
}

export function Portfolio({ route }: { route: string }) {
  const [query, setQuery] = useState('')
  const [active, setActive] = useState(portfolioDefaults)
  const lastOpened = useRef<string | null>(null)
  const detailTitle = useRef<HTMLHeadingElement>(null)
  const params = new URLSearchParams(route.split('?')[1])
  const code = params.get('stock')
  const [remembered, setRemembered] = useState(lastScope)
  const linked = params.get('account')
  const scope = validScope(linked) ? linked : linked === null && params.get('view') === 'accounts' ? (remembered || balances[0].account) : ''
  const listScreen = scope ? 'portfolioByAccount' : 'portfolio'

  function remember(value: string) {
    setRemembered(value)
    try {
      localStorage.setItem(scopeKey, value)
    } catch {
      /* Keep the in-memory selection. */
    }
  }
  function switchScope(value: string) {
    remember(value)
    // The address always names the account, so a reload or a shared link shows the same scope.
    const params = new URLSearchParams(route.split('?')[1])
    params.delete('view')
    params.set('account', value)
    location.replace('#/portfolio?' + params)
  }
  // Resolve the account tab to a concrete account, keeping the combined view as the entry point.
  const unknownScope = linked !== null && !validScope(linked)
  const [corrected, setCorrected] = useState(false)
  useLayoutEffect(() => {
    if (!route || validScope(linked)) return
    if (unknownScope) setCorrected(true)
    const next = new URLSearchParams(route.split('?')[1])
    next.delete('view')
    next.set('account', scope)
    location.replace('#/portfolio?' + next)
  }, [route, linked, scope])
  useLayoutEffect(() => {
    if (!route) {
      lastOpened.current = null
    } else if (code) {
      lastOpened.current = code
      detailTitle.current?.focus()
    } else if (lastOpened.current) {
      document.getElementById('holding-' + lastOpened.current)?.focus()
      lastOpened.current = null
    } else if (!document.activeElement?.closest('.portfolio')) detailTitle.current?.focus({ preventScroll: true })
  }, [route, code])
  const values = useWorkspaceValues()
  const { holdings, equity, cash, total } = portfolioFor(scope)
  const everywhere = portfolioFor('').holdings.find((h) => h.code === code)
  const balance = balances.find((b) => b.account === scope)
  const key = scope === '키움증권' ? 'kiwoom' : 'korea'
  // Name and code match the same way: any part, ignoring spaces and case.
  const term = query.replace(/\s/g, '').toLowerCase()
  const matches = (h: Holding) => h.name.replace(/\s/g, '').toLowerCase().includes(term) || h.code.includes(term)
  const visible = holdings.filter(matches)
  const elsewhere = term && !visible.length ? portfolioFor('').holdings.filter(matches) : []
  const [syncMessage, setSyncMessage] = useState('')
  const stock = holdings.find((h) => h.code === code)
  const listUrl = '#/portfolio?' + new URLSearchParams({ account: scope })
  const pnl = holdings.reduce((sum, h) => sum + h.profit, 0)
  useLayoutEffect(() => {
    if (route) document.title = (code ? (everywhere ? everywhere.name + ' ' : '') + '보유 종목 상세' : '포트폴리오') + ' | StockPilot'
  })
  return (
    <main className="container work-page portfolio">
      <Crumb screen={code ? 'holding' : listScreen} note={code ? undefined : '예시 데이터 기준일 ' + sampleDate.replaceAll('-', '.') + ' 장 마감'} />
      <div className="page-head">
        {code && <BackLink href={listUrl} label="포트폴리오로" />}
        <h1 tabIndex={-1} ref={detailTitle}>
          {code ? '보유 종목 상세' : '포트폴리오'}
        </h1>
        <small>예시 데이터 기준일 {sampleDate.replaceAll('-', '.')} 장 마감</small>
        {!code && <SectionTabs screen={listScreen} params={params} />}
      </div>
      {corrected && (
        <p className="notice warn" role="status">
          요청한 계좌를 찾을 수 없어 전체 계좌를 보여줍니다.
        </p>
      )}
      {code ? (
        <section className="card portfolio-card">
          <div className="scope-title">
            <label className="card-scope">
              <span className="visually-hidden">계좌</span>
              <select value={scope} onChange={(event) => switchScope(event.target.value)}>
                <option value="">전체 계좌</option>
                {balances.map((b) => (
                  <option key={b.account} value={b.account}>
                    {b.account} •• {b.suffix}
                  </option>
                ))}
              </select>
            </label>
            보유분
          </div>
          {stock ? (
            <HoldingDetail stock={stock} start={active.start} end={active.end} scopeLabel={balance ? balance.account + ' •• ' + balance.suffix : '전체 계좌'}>
              <QueryBar title="손익 추이 조회 기간" initial={portfolioDefaults} active={active} onApply={setActive} maxDate={sampleDate} />
            </HoldingDetail>
          ) : everywhere ? (
            <div className="empty-state">
              <p>
                {scope}에는 {everywhere.name} 보유 내역이 없습니다. 다른 계좌에서 보유하고 있습니다.
              </p>
              <a className="button-link" href={'#/portfolio?' + new URLSearchParams({ account: '', stock: everywhere.code })}>
                전체 계좌에서 보기
              </a>
            </div>
          ) : (
            <div className="empty-state">
              <p>보유하지 않은 종목이거나 주소가 바뀌었습니다.</p>

            </div>
          )}
        </section>
      ) : (
        <>
          <section className="card portfolio-overview" aria-label="계좌 자산 요약">
            <div>
              <h2 className="scope-title">
                {scope && (
                  <label className="card-scope">
                    <span className="visually-hidden">계좌</span>
                    <select value={scope} onChange={(event) => switchScope(event.target.value)}>
                      {balances.map((b) => (
                        <option key={b.account} value={b.account}>{b.account} •• {b.suffix}</option>
                      ))}
                    </select>
                  </label>
                )}
                평가자산
              </h2>
              <strong className="asset-total">{won(total)}</strong>
            </div>
            <dl>
              {[
                ['보유 주식', won(equity)],
                ['현금', won(cash)],
                ['평가손익', signedWon(pnl) + ' (' + (pnl > 0 ? '+' : '') + ((pnl / (equity - pnl || 1)) * 100).toFixed(2) + '%)'],
              ].map(([label, value]) => (
                <div key={label}>
                  <dt>{label}</dt>
                  <dd className={label === '평가손익' ? profitClass(pnl) : ''}>{value}</dd>
                </div>
              ))}
            </dl>
            {balance && (
              <div className="account-meta">
                <span>
                  자동매매 <Badge tone={values[key + 'Automation'] === '운용 중' ? 'ok' : 'bad'}>{values[key + 'Automation']}</Badge>
                </span>
                <span>
                  매수 가능액 <b>{won(balance.cash)}</b>
                </span>
                <span>
                  증권사 연결 <b>{values[key + 'Connection']}</b>
                </span>
                <span>
                  마지막 잔고 확인 <b>{sampleDate.replaceAll('-', '.')} 15:30</b>
                </span>
                <span className="account-actions">
                  <button type="button" className="small" onClick={() => setSyncMessage(balance.account + ' 잔고 재동기화를 요청했습니다. 예시 데이터라 값은 바뀌지 않습니다.')}>
                    잔고 재동기화
                  </button>
                  <a className="text-link" href={'#/assign?' + new URLSearchParams({ account: scope })}>
                    전략 배정
                  </a>
                  <a className="text-link" href={'#/monitor?' + new URLSearchParams({ account: balance.account })}>
                    오늘의 운용
                  </a>
                </span>
                <p className="work-status" role="status">
                  {syncMessage}
                </p>
              </div>
            )}
          </section>
          <section className="card portfolio-card" aria-labelledby="holdings-title">
            <div className="section-head holdings-tools">
              <h2 id="holdings-title">보유 종목</h2>
              <small role="status">{term ? holdings.length + '종목 중 ' + visible.length + '종목' : holdings.length + '종목'}</small>
            </div>
            {holdings.length > 0 && (
              <div className="work-search">
                <SearchField value={query} onSearch={setQuery} />
              </div>
            )}
            {visible.length ? (
              <DataTable
                grid
                label="보유 종목"
                columns={[
                  { label: '종목' },
                  { label: '보유 수량', numeric: true },
                  { label: '현재가', numeric: true, detail: true },
                  { label: '평가금액', numeric: true },
                  { label: '평가손익', numeric: true, detail: true },
                  { label: '수익률', numeric: true },
                  { label: '평가자산 대비 비중', numeric: true, detail: true },
                ]}
                rows={[...visible.map((h) => {
                  const rate = (h.profit > 0 ? '+' : '') + ((h.profit / h.cost) * 100).toFixed(2) + '%'
                  const href = listUrl + '&stock=' + h.code
                  return {
                    key: h.code,
                    href,
                    cells: [
                      <>
                        <a className="text-link" id={'holding-' + h.code} href={href} aria-label={h.name + ' 보유 종목 상세'}>
                          {h.name}
                        </a>{' '}
                        <small>{h.code}</small>
                      </>,
                      h.quantity + '주',
                      won(h.price),
                      won(h.value),
                      <span className={profitClass(h.profit)}>{signedWon(h.profit)}</span>,
                      <span className={profitClass(h.profit)}>{rate}</span>,
                      ((h.value / total) * 100).toFixed(1) + '%',
                    ],
                  }
                }), ...(term ? [] : [{ key: 'cash', cells: ['현금', '', '', won(cash), '', '', ((cash / total) * 100).toFixed(1) + '%'] }])]}
              />
            ) : (
              <div className="empty-state">
                <p>
                  {!holdings.length
                    ? '이 계좌에는 보유 종목이 없습니다.'
                    : elsewhere.length
                      ? '이 계좌에는 없지만 다른 계좌에서 보유한 종목이 있습니다: ' + elsewhere.map((h) => h.name).join(', ')
                      : '조회 조건에 맞는 보유 종목이 없습니다.'}
                </p>
                {elsewhere.length > 0 && (
                  <button type="button" onClick={() => switchScope('')}>
                    전체 계좌에서 찾기
                  </button>
                )}
                {holdings.length > 0 && (
                  <button
                    type="button"
                    onClick={() => {
                      setQuery('')
                      document.querySelector<HTMLInputElement>('.portfolio .work-search input')?.focus()
                    }}
                  >
                    검색 초기화
                  </button>
                )}
              </div>
            )}
          </section>
        </>
      )}
    </main>
  )
}
