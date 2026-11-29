import { useEffect, useRef, useState } from 'react'
import { SearchField } from '../SearchField'
import { won } from '../orders'
import { profitClass, signedWon } from '../portfolioData'
import { Badge, DataTable } from '../strategy/Table'
import { Crumb, SectionTabs } from '../workspace/Frame'
import { accountLabel, api, explain, stamp } from './api'
import type { AccountDetail, PortfolioData } from './api'

// A balance older than this is read again from the broker when the screen opens.
const staleAfter = 60_000
const amount = (value: string | null) => (value === null ? '미확인' : won(Math.round(Number(value))))

// Holdings and cash as the brokers report them. Nothing here is example data.
export function Portfolio({ route }: { route: string }) {
  const params = new URLSearchParams(route.split('?')[1])
  const [data, setData] = useState<PortfolioData | null>(null)
  const [loadError, setLoadError] = useState('')
  const [syncing, setSyncing] = useState(false)
  const [syncErrors, setSyncErrors] = useState<string[]>([])
  const [query, setQuery] = useState('')
  const title = useRef<HTMLHeadingElement>(null)
  const started = useRef(false)

  const load = () => api<PortfolioData>('GET', '/portfolio').then((next) => (setData(next), setLoadError(''), next))
  // Reads the chosen accounts again from the broker, one after another, and keeps what failed.
  async function sync(accounts: AccountDetail[]) {
    setSyncing(true)
    const failed: string[] = []
    for (const account of accounts) {
      try {
        await api('POST', '/accounts/' + account.account_id + '/sync-runs')
      } catch (reason) {
        failed.push(account.account_alias + ': ' + explain(reason))
      }
    }
    await load().catch(() => undefined)
    setSyncErrors(failed)
    setSyncing(false)
  }
  useEffect(() => {
    if (!route || started.current) return
    started.current = true
    title.current?.focus({ preventScroll: true })
    load().then(
      (first) => {
        const stale = first.accounts.filter((a) => a.connection_status === 'connected' && (!a.last_successful_sync_at || Date.now() - Date.parse(a.last_successful_sync_at) > staleAfter))
        if (stale.length) sync(stale)
      },
      (reason) => setLoadError(explain(reason)),
    )
  }, [route])
  useEffect(() => {
    if (route) document.title = '포트폴리오 | StockPilot'
  })

  const accounts = data?.accounts ?? []
  const wanted = params.get('account') ?? ''
  const account = accounts.find((a) => a.account_id === wanted)
  const scope = account ? [account] : accounts
  const switchScope = (id: string) => location.replace('#/portfolio' + (id ? '?' + new URLSearchParams({ account: id }) : ''))
  const positions = account ? [...account.positions].sort((a, b) => Number(b.value_krw) - Number(a.value_krw)) : (data?.positions ?? [])
  const known = scope.filter((a) => a.equity_krw !== null)
  const sum = (pick: (a: AccountDetail) => string | null) => (known.length ? String(known.reduce((total, a) => total + Number(pick(a) ?? 0), 0)) : null)
  const total = sum((a) => a.equity_krw)
  const cash = sum((a) => a.cash_krw)
  const stockValue = positions.reduce((value, p) => value + Number(p.value_krw), 0)
  const pnl = positions.reduce((value, p) => value + Number(p.valuation_pnl_krw), 0)
  const cost = stockValue - pnl
  const term = query.replace(/\s/g, '').toLowerCase()
  const visible = positions.filter((p) => p.name.replace(/\s/g, '').toLowerCase().includes(term) || p.symbol.toLowerCase().includes(term))
  const oldest = scope.map((a) => a.last_successful_sync_at).filter(Boolean).sort()[0] ?? null
  const failed = scope.filter((a) => a.sync_status === 'failed')
  const share = (value: number) => (total && Number(total) > 0 ? ((value / Number(total)) * 100).toFixed(1) + '%' : '')
  return (
    <main className="container work-page portfolio" data-live="true">
      <Crumb screen="portfolio" note={oldest ? '잔고 확인 ' + stamp(oldest) : undefined} />
      <div className="page-head">
        <h1 tabIndex={-1} ref={title}>
          포트폴리오
        </h1>
        <small>{oldest ? '잔고 확인 ' + stamp(oldest) : '증권사 잔고'}</small>
        <SectionTabs screen="portfolio" />
      </div>
      {loadError && (
        <section className="card">
          <div className="empty-state">
            <p role="alert">{loadError}</p>
            <button type="button" onClick={() => load().catch((reason) => setLoadError(explain(reason)))}>
              다시 시도
            </button>
          </div>
        </section>
      )}
      {!loadError && !data && (
        <section className="card">
          <p className="muted">잔고를 불러오는 중입니다.</p>
        </section>
      )}
      {data && !accounts.length && (
        <section className="card">
          <div className="empty-state">
            <p>연결한 계좌가 없습니다. 계좌를 연결하면 증권사의 잔고와 보유 종목이 여기에 나옵니다.</p>
            <a className="button-link primary" href="#/settings">
              계좌 연결
            </a>
          </div>
        </section>
      )}
      {data && accounts.length > 0 && (
        <>
          <section className="card portfolio-overview" aria-label="계좌 자산 요약">
            <div>
              {/* The refresh and the link to the connection act on the chosen account, so they sit beside its picker. */}
              <h2 className="scope-title">
                <span className="visually-hidden">평가자산</span>
                <label className="card-scope">
                  <span className="visually-hidden">계좌</span>
                  <select value={account ? account.account_id : ''} onChange={(event) => switchScope(event.target.value)}>
                    <option value="">전체 계좌</option>
                    {accounts.map((a) => (
                      <option key={a.account_id} value={a.account_id}>
                        {accountLabel(a)}
                      </option>
                    ))}
                  </select>
                </label>
                <button
                  type="button"
                  className={'icon-button' + (syncing ? ' spinning' : '')}
                  disabled={syncing}
                  aria-label="잔고 새로 확인"
                  title={'잔고 새로 확인. 마지막 확인 ' + stamp(oldest)}
                  onClick={() => sync(scope.filter((a) => a.connection_status !== 'disconnected'))}
                >
                  <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                    <path d="M20 11a8 8 0 1 0-2.3 5.7" />
                    <path d="M20 4v7h-7" />
                  </svg>
                </button>
                <a className="icon-button" href="#/settings" aria-label="계좌 연결 설정" title="계좌 연결 설정">
                  <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                    <path d="M10 13a5 5 0 0 0 7 0l3-3a5 5 0 0 0-7-7l-1 1" />
                    <path d="M14 11a5 5 0 0 0-7 0l-3 3a5 5 0 0 0 7 7l1-1" />
                  </svg>
                </a>
                {account && account.connection_status !== 'connected' && <Badge tone={account.connection_status === 'check_failed' ? 'bad' : 'none'}>{account.connection_status === 'check_failed' ? '확인 실패' : '연결 해제됨'}</Badge>}
                {account?.environment === 'paper' && <Badge tone="none">모의투자</Badge>}
              </h2>
              <strong className="asset-total">{amount(total)}</strong>
              <p className="visually-hidden" role="status">
                {syncing ? '증권사에서 잔고를 읽고 있습니다.' : ''}
              </p>
            </div>
            <dl>
              <div>
                <dt>보유 주식</dt>
                <dd>{won(stockValue)}</dd>
              </div>
              <div>
                <dt>현금 (D+2 예수금)</dt>
                <dd>{amount(cash)}</dd>
              </div>
              {account && (
                <div>
                  <dt>매수 가능액</dt>
                  <dd>{amount(account.buying_power_krw)}</dd>
                </div>
              )}
              <div>
                <dt>평가손익</dt>
                <dd className={profitClass(pnl)}>
                  {signedWon(pnl)}
                  {cost > 0 && ' (' + (pnl > 0 ? '+' : '') + ((pnl / cost) * 100).toFixed(2) + '%)'}
                </dd>
              </div>
            </dl>
            {!syncing && (syncErrors.length > 0 || failed.length > 0) && (
              <p className="notice warn" role="alert">
                {syncErrors.length ? syncErrors.join(' ') : failed.map((a) => a.account_alias).join(', ') + ' 계좌의 잔고를 새로 읽지 못했습니다.'} 아래 값은 마지막으로 확인한 잔고입니다.
              </p>
            )}
          </section>
          <section className="card portfolio-card" aria-labelledby="holdings-title">
            <div className="section-head holdings-tools">
              <h2 id="holdings-title">보유 종목</h2>
              <small role="status">{term ? positions.length + '종목 중 ' + visible.length + '종목' : positions.length + '종목'}</small>
            </div>
            {positions.length > 0 && (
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
                  { label: '평균 매입가', numeric: true, detail: true },
                  { label: '현재가', numeric: true, detail: true },
                  { label: '평가금액', numeric: true },
                  { label: '평가손익', numeric: true, detail: true },
                  { label: '수익률', numeric: true },
                  { label: '평가자산 대비 비중', numeric: true, detail: true },
                ]}
                rows={[
                  ...visible.map((p) => {
                    const profit = Number(p.valuation_pnl_krw)
                    const paid = Number(p.value_krw) - profit
                    return {
                      key: p.symbol,
                      cells: [
                        <>
                          <strong>{p.name}</strong> <small>{p.symbol}</small>
                        </>,
                        p.position_qty.toLocaleString('ko-KR') + '주',
                        won(Math.round(Number(p.avg_price_krw))),
                        won(Number(p.price_krw)),
                        won(Number(p.value_krw)),
                        <span className={profitClass(profit)}>{signedWon(profit)}</span>,
                        <span className={profitClass(profit)}>{paid > 0 ? (profit > 0 ? '+' : '') + ((profit / paid) * 100).toFixed(2) + '%' : ''}</span>,
                        share(Number(p.value_krw)),
                      ],
                    }
                  }),
                  ...(term || cash === null ? [] : [{ key: 'cash', cells: ['현금', '', '', '', amount(cash), '', '', share(Number(cash))] }]),
                ]}
              />
            ) : (
              <div className="empty-state">
                <p>{positions.length ? '검색어에 맞는 보유 종목이 없습니다.' : known.length ? '보유 종목이 없습니다.' : '아직 잔고를 확인하지 못했습니다.'}</p>
                {positions.length > 0 && (
                  <button type="button" onClick={() => setQuery('')}>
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
