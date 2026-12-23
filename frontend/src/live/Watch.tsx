import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { won } from '../orders'
import { SearchField } from '../SearchField'
import { Badge, DataTable, none } from '../strategy/Table'
import { Frame } from '../workspace/Frame'
import { onward } from '../workspace/nav'
import { ApiError, api, explain, noComposingEnter, stamp } from './api'
import { Icon } from './icons'
import type { ReportRow } from './Reports'
import { WatchChange, WatchSparkline, type WatchTrendData } from './WatchTrend'
import { WatchStock } from './WatchStock'
import { StockState } from './StockState'
import { HelpTip } from './HelpTip'

interface Item {
  symbol: string
  name: string
  trend?: WatchTrendData | null
  memo: string | null
  registered_price_krw: number | null
  held: boolean
  price_krw: number | null
  // When the price is the close of a collected minute bar: the time of that bar. Null for a price from the balance.
  price_at?: string | null
  trading_status?: 'normal' | 'halted' | 'delisted'
  is_managed?: boolean
  caution?: string | null
}
interface Group {
  group_id: string
  name: string
  items: Item[]
}
interface Found {
  symbol: string
  name: string
  market: string | null
  trading_status?: 'normal' | 'halted' | 'delisted'
}

// Watch groups the investor makes and fills. The groups and their stocks are stored on the server.
export function Watch({ params }: { params: URLSearchParams }) {
  const [groups, setGroups] = useState<Group[] | null>(null)
  const [editing, setEditing] = useState(false)
  const [limit, setLimit] = useState(100)
  const [loadError, setLoadError] = useState('')
  const [message, setMessage] = useState('')
  const [undo, setUndo] = useState<{ group: string; symbol: string } | null>(null)
  const namer = useRef<HTMLDialogElement>(null)
  const adder = useRef<HTMLDialogElement>(null)
  const remover = useRef<HTMLDialogElement>(null)
  const undoButton = useRef<HTMLButtonElement>(null)
  const [name, setName] = useState('')
  const [nameError, setNameError] = useState('')
  const [query, setQuery] = useState('')
  const [find, setFind] = useState('')
  const [found, setFound] = useState<Found[]>([])
  const [picked, setPicked] = useState<Found[]>([])
  const [addError, setAddError] = useState('')
  const [destinationId, setDestinationId] = useState('')
  const [removing, setRemoving] = useState<Group | null>(null)
  const load = () =>
    api<{ groups: Group[]; limit: number }>('GET', '/watch-groups').then(
      (next) => (setGroups(next.groups), setLimit(next.limit), setLoadError('')),
      (reason) => setLoadError(explain(reason)),
    )
  useEffect(() => {
    load()
  }, [])
  // The newest stock report of each stock. Without the list the column offers to make one, which is always possible.
  const [reports, setReports] = useState<Record<string, ReportRow>>({})
  useEffect(() => {
    api<{ reports: ReportRow[] }>('GET', '/reports?kind=stock&limit=200').then(
      (r) => setReports(Object.fromEntries([...r.reports].reverse().map((one) => [one.symbol ?? '', one]))),
      () => undefined,
    )
  }, [])
  const openReport = (id: string) => onward('watch', 'stockReport', new URLSearchParams(current ? { group: current.group_id } : {}), { report: id })
  // Asks the server to write a stock report and opens it. The report screen shows it while it is being written.
  // Returns the reason when it can not be made, for the place that asked to show.
  async function makeReport(symbol: string): Promise<string | null> {
    try {
      const made = await api<ReportRow>('POST', '/reports', { kind: 'stock', symbol })
      location.hash = openReport(made.report_id).slice(1)
      return null
    } catch (reason) {
      return explain(reason)
    }
  }
  const current = groups?.find((g) => g.group_id === params.get('group'))
  const unique = new Map<string, Item>()
  const prices = new Map<string, Set<number>>()
  for (const group of groups ?? []) {
    for (const item of group.items) {
      if (!unique.has(item.symbol)) unique.set(item.symbol, item)
      if (item.registered_price_krw != null) {
        const known = prices.get(item.symbol) ?? new Set<number>()
        known.add(item.registered_price_krw)
        prices.set(item.symbol, known)
      }
    }
  }
  const items = current?.items ?? Array.from(unique.values(), item => {
    const known = prices.get(item.symbol)
    return { ...item, registered_price_krw: known?.size === 1 ? [...known][0] : null }
  }).sort((a, b) => a.name.localeCompare(b.name, 'ko'))
  const term = query.trim().toLowerCase()
  const visible = term ? items.filter((item) => item.name.toLowerCase().includes(term) || item.symbol.toLowerCase().includes(term)) : items
  const heldCount = visible.filter((item) => item.held).length
  const destination = current ?? groups?.find(g => g.group_id === destinationId)
  // A message about one group does not stay under another.
  const shownGroup = current?.group_id
  // Deleting the open group opens another one, and the word about the deletion stays there.
  const keepMessage = useRef(false)
  useEffect(() => {
    if (!keepMessage.current) setMessage('')
    keepMessage.current = false
    setEditing(false)
    setUndo(null)
  }, [shownGroup])
  const open = (id: string) => id ? '#/watch?' + new URLSearchParams({ group: id }) : '#/watch'
  const replace = (next: Group) => setGroups((list) => list?.map((g) => (g.group_id === next.group_id ? next : g)) ?? null)
  // Search runs a moment after typing stops, so each key does not ask the server.
  useEffect(() => {
    const term = find.trim()
    if (!term) return setFound([])
    const timer = setTimeout(() => api<{ stocks: Found[] }>('GET', '/stocks?' + new URLSearchParams({ q: term })).then((r) => setFound(r.stocks), () => setFound([])), 250)
    return () => clearTimeout(timer)
  }, [find])
  async function addGroup(event: FormEvent) {
    event.preventDefault()
    if (!name.trim()) return setNameError('그룹의 이름을 입력하세요.')
    try {
      const made = await api<Group>('POST', '/watch-groups', { name })
      namer.current?.close()
      await load()
      location.hash = open(made.group_id).slice(1)
    } catch (reason) {
      setNameError(reason instanceof ApiError && reason.code === 'group_name_taken' ? '같은 이름의 그룹이 이미 있습니다.' : explain(reason))
    }
  }
  async function addItems(event: FormEvent) {
    event.preventDefault()
    if (!destination || !picked.length) return
    try {
      replace(await api<Group>('POST', '/watch-groups/' + destination.group_id + '/items', { symbols: picked.map((p) => p.symbol) }))
      adder.current?.close()
      setUndo(null)
      setMessage(destination.name + '에 추가했습니다. ' + picked.map((p) => p.name).join(', '))
    } catch (reason) {
      setAddError(reason instanceof ApiError && reason.code === 'group_full' ? '한 그룹에는 ' + limit + '종목까지 넣을 수 있습니다.' : explain(reason))
    }
  }
  async function removeItem(group: Group, item: Item) {
    try {
      replace(await api<Group>('DELETE', '/watch-groups/' + group.group_id + '/items/' + item.symbol))
      setUndo({ group: group.group_id, symbol: item.symbol })
      setMessage(group.name + '에서 삭제했습니다. ' + item.name)
      // The removed row took the focus with it. The undo is the next thing a keyboard user wants.
      requestAnimationFrame(() => undoButton.current?.focus())
    } catch (reason) {
      setUndo(null)
      setMessage(explain(reason))
    }
  }
  const have = new Set(destination?.items.map((i) => i.symbol))
  const room = limit - (destination?.items.length ?? 0)
  const symbol = params.get('stock')
  if (symbol) return <WatchStock key={symbol} symbol={symbol} params={params} report={reports[symbol] ? { ...reports[symbol], href: openReport(reports[symbol].report_id) } : undefined} onMakeReport={() => makeReport(symbol)} item={items.find(item => item.symbol === symbol)} />
  return (
    <Frame screen="watch" title="관심종목" params={params} caption="">
      {loadError && (
        <section className="card">
          <div className="empty-state">
            <p role="alert">{loadError}</p>
            <button type="button" onClick={load}>
              다시 시도
            </button>
          </div>
        </section>
      )}
      {!groups && !loadError && (
        <section className="card">
          <p className="muted">관심 그룹을 불러오는 중입니다.</p>
        </section>
      )}
      {groups && (
        <section className="card watch-panel" aria-labelledby="watch-list-title">
          <div className="section-head watch-head">
            <div className="tip-head">
              <h2 id="watch-list-title">관심종목 조회</h2>
              {!!items.length && (
                <HelpTip about="가격과 추이">
                  <p>추이는 최근 최대 20거래일의 가격입니다. 오늘은 전 거래일 종가 대비, 1주는 마지막 시세와 7일 전 종가를 비교합니다. 휴장일에는 직전 거래일 종가를 씁니다.</p>
                  {items.some((item) => item.price_at) && (
                    <p>보유하지 않은 종목의 현재가는 마지막으로 수집한 1분봉의 종가입니다. 가장 최근 분봉은 {stamp(items.map((item) => item.price_at ?? '').sort().at(-1)!)}입니다.</p>
                  )}
                </HelpTip>
              )}
            </div>
            {groups.length > 0 && (
              <div className="watch-toolbar-actions">
                <button type="button" aria-pressed={editing} onClick={() => setEditing(!editing)}>{editing ? '완료' : '편집'}</button>
                <button type="button" className="primary" disabled={!!current && room <= 0} onClick={() => {
                  setDestinationId(groups.length === 1 ? groups[0].group_id : '')
                  setFind('')
                  setPicked([])
                  setAddError('')
                  adder.current?.showModal()
                }}>종목 추가</button>
              </div>
            )}
          </div>
          {groups.length > 0 && (
            <div className="filterbar watch-filters">
              <label className="watch-group-field">
                관심 그룹
                <select value={current?.group_id ?? ''} onChange={(e) => (location.hash = open(e.target.value).slice(1))}>
                  <option value="">전체 ({unique.size})</option>
                  {groups.map((g) => <option key={g.group_id} value={g.group_id}>{g.name} ({g.items.length})</option>)}
                </select>
              </label>
              {items.length > 0 && (
                <div className="watch-search">
                  <SearchField value={query} onSearch={setQuery} label="종목 검색" placeholder="종목명 또는 코드" />
                </div>
              )}
              {(current || term) && (
                <button
                  type="button"
                  className="quiet watch-reset"
                  onClick={() => {
                    setQuery('')
                    if (current) location.hash = '#/watch'
                  }}
                >
                  조건 초기화
                </button>
              )}
            </div>
          )}
          {(editing || !groups.length) && (
            <div className="watch-group-actions">
              <button type="button" onClick={() => {
                setName('')
                setNameError('')
                namer.current?.showModal()
              }}>그룹 추가</button>
              {current && (
                <button type="button" className="danger" aria-label={current.name + ' 그룹 삭제'} onClick={() => {
                  setRemoving(current)
                  remover.current?.showModal()
                }}>그룹 삭제</button>
              )}
            </div>
          )}
          <div className="status-row">
            <p className="work-status" role="status">
              {message}
            </p>
            {undo && undo.group === current?.group_id && (
              <button
                type="button"
                ref={undoButton}
                onClick={async () => {
                  try {
                    replace(await api<Group>('POST', '/watch-groups/' + undo.group + '/items', { symbols: [undo.symbol] }))
                    setMessage('삭제를 되돌렸습니다.')
                  } catch (reason) {
                    setMessage(explain(reason))
                  }
                  setUndo(null)
                }}
              >
                되돌리기
              </button>
            )}
          </div>
          {groups.length > 0 && items.length > 0 && (
            <div className="summary watch-search-summary" role="status" aria-live="polite" aria-atomic="true">
              <strong>{term ? '검색 결과 ' + visible.length + '종목' : '관심종목 ' + visible.length + '종목'}</strong>{' '}
              <span>
                {term ? (current?.name ?? '전체') + ' ' + items.length + '종목 중' : '보유 중 ' + heldCount + '종목'}
              </span>
            </div>
          )}
          {!groups.length ? (
            <p className="muted">그룹이 없습니다. 그룹을 만들고 종목을 넣으세요.</p>
          ) : visible.length ? (
            <DataTable
              grid
              label={(current?.name ?? '전체') + ' 종목'}
              columns={[{ label: '종목' }, { label: '현재가', numeric: true, detail: true }, { label: '최근 추이' }, { label: '오늘', numeric: true }, { label: '1주 대비', numeric: true }, { label: '등록가', numeric: true, detail: true }, { label: '등록 후', numeric: true, detail: true }, { label: '보유', detail: true }, ...(editing && current ? [{ label: '관리', end: true }] : [])]}
              rows={visible.map((item) => {
                const href = '#/watch?' + new URLSearchParams({ ...(current ? { group: current.group_id } : {}), stock: item.symbol })
                const move = item.price_krw && item.registered_price_krw ? (item.price_krw / item.registered_price_krw - 1) * 100 : null
                return {
                  key: item.symbol,
                  href,
                  cells: [
                    <>
                      <a className="text-link" href={href} aria-label={item.name + ' 관심종목 상세'}>{item.name}</a>
                      {item.price_krw != null && <small className="watch-inline-price" aria-label="현재가">{won(Math.round(item.price_krw))}</small>} <StockState stock={item} />
                    </>,
                    item.price_krw ? item.price_at ? <span title={stamp(item.price_at) + ' 분봉의 종가'}>{won(Math.round(item.price_krw))}</span> : won(Math.round(item.price_krw)) : none,
                    <WatchSparkline name={item.name} points={item.trend?.points ?? []} />,
                    <WatchChange value={item.trend?.today_pct} basis={item.trend?.today_pct == null ? '오늘 시세 또는 전 거래일 종가 없음' : '전 거래일 종가 대비'} />,
                    <WatchChange value={item.trend?.week_pct} basis={item.trend?.week_pct == null ? '1주 비교 가격 없음' : item.trend.week_base + ' 종가 대비 ' + item.trend.points.at(-1)?.date + ' 기준'} />,
                    item.registered_price_krw ? won(Math.round(item.registered_price_krw)) : none,
                    move === null ? none : <span className={move > 0 ? 'buy' : move < 0 ? 'sell' : undefined}>{(move > 0 ? '+' : '') + move.toFixed(2) + '%'}</span>,
                    item.held ? <Badge tone="none">보유 중</Badge> : none,
                    ...(editing && current ? [<button key="remove" type="button" className="icon-button danger" aria-label={'삭제 ' + item.name} title="관심종목에서 삭제" onClick={() => removeItem(current, item)}>
                      <Icon name="trash" />
                    </button>] : []),
                  ],
                }
              })}
            />
          ) : (
            <div className="empty-state">
              <p>{items.length ? '검색어에 맞는 관심종목이 없습니다.' : current ? '이 그룹에 종목이 없습니다.' : '등록한 관심종목이 없습니다.'}</p>
              {items.length > 0 && term && (
                <button type="button" onClick={() => setQuery('')}>
                  검색어 지우기
                </button>
              )}
            </div>
          )}
        </section>
      )}
      <dialog ref={namer} aria-labelledby="group-name-title">
        <h2 id="group-name-title">관심 그룹 추가</h2>
        <form className="work-form" noValidate onSubmit={addGroup}>
          <label>
            그룹 이름
            <input type="text" autoFocus maxLength={20} value={name} aria-invalid={!!nameError} aria-describedby={nameError ? 'group-name-error' : undefined} onKeyDown={noComposingEnter} onChange={(e) => (setName(e.target.value), setNameError(''))} />
          </label>
          {nameError && (
            <p id="group-name-error" className="field-error" role="alert">
              {nameError}
            </p>
          )}
          <div className="work-actions">
            <button type="button" onClick={() => namer.current?.close()}>
              취소
            </button>
            <button className="primary">그룹 만들기</button>
          </div>
        </form>
      </dialog>
      <dialog ref={adder} aria-labelledby="stock-add-title" className="stock-add">
        <h2 id="stock-add-title">{current ? current.name + '에 종목 추가' : '종목 추가'}</h2>
        <form onSubmit={addItems}>
          {!current && (
            <label>추가할 그룹
              <select value={destinationId} onChange={e => { setDestinationId(e.target.value); setPicked([]); setAddError('') }}>
                <option value="">그룹 선택</option>
                {groups?.map(g => <option key={g.group_id} value={g.group_id}>{g.name}</option>)}
              </select>
            </label>
          )}
          <label>
            추가할 종목 검색
            <input type="search" autoFocus value={find} placeholder="종목명 또는 코드" onKeyDown={noComposingEnter} onChange={(e) => (setFind(e.target.value), setAddError(''))} />
          </label>
          <fieldset className="stock-options">
            <legend className="visually-hidden">추가할 종목</legend>
            {[...picked, ...found.filter((f) => !picked.some((p) => p.symbol === f.symbol))].map((stock) => {
              const checked = picked.some((p) => p.symbol === stock.symbol)
              const inGroup = have.has(stock.symbol)
              return (
                <label key={stock.symbol}>
                  <input type="checkbox" checked={checked} disabled={!destination || inGroup || (!checked && picked.length >= room)} onChange={(e) => setPicked(e.target.checked ? [...picked, stock] : picked.filter((p) => p.symbol !== stock.symbol))} />
                  <span>{stock.name}</span>
                  <small className="numeric">{inGroup ? '이미 있음' : stock.trading_status === 'delisted' ? '상장폐지' : stock.trading_status === 'halted' ? '거래정지' : stock.market}</small>
                </label>
              )
            })}
            {!found.length && <p className="muted">{find.trim() ? '검색어에 맞는 종목이 없습니다.' : picked.length ? '' : '종목명이나 코드를 입력하세요.'}</p>}
          </fieldset>
          {addError && (
            <p className="field-error" role="alert">
              {addError}
            </p>
          )}
          <div className="work-actions">
            <button type="button" onClick={() => adder.current?.close()}>
              취소
            </button>
            <button className="primary" disabled={!picked.length}>
              {picked.length ? picked.length + '종목 추가' : '종목을 고르세요'}
            </button>
          </div>
        </form>
      </dialog>
      <dialog ref={remover} aria-labelledby="group-remove-title">
        <h2 id="group-remove-title">{removing?.name} 그룹 삭제</h2>
        <p>그룹과 그 안의 종목 {removing?.items.length}개 목록을 삭제합니다. 되돌릴 수 없습니다. 종목과 보유 내역은 바뀌지 않습니다.</p>
        <div className="work-actions">
          <button type="button" autoFocus onClick={() => remover.current?.close()}>
            취소
          </button>
          <button
            type="button"
            className="danger-fill"
            onClick={async () => {
              remover.current?.close()
              if (!removing) return
              try {
                await api('DELETE', '/watch-groups/' + removing.group_id)
                setMessage(removing.name + ' 그룹을 삭제했습니다.')
                setUndo(null)
                keepMessage.current = removing.group_id === current?.group_id
                await load()
                if (removing.group_id === current?.group_id) location.hash = '/watch'
              } catch (reason) {
                setMessage(explain(reason))
              }
            }}
          >
            그룹 삭제
          </button>
        </div>
      </dialog>
    </Frame>
  )
}
