import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { FillTable } from '../FillTable'
import { profitClass, signedWon } from '../portfolioData'
import { Badge } from '../strategy/Table'
import { BackLink, Crumb } from '../workspace/Frame'
import { ApiError, api, explain, noComposingEnter, stamp, tableFill, todayKst } from './api'
import type { FillRow } from './api'
import { Icon } from './icons'
import { NoteCard } from './Notes'
import { TradeChart } from './TradeChart'
import type { ChartBar, ChartFill } from './TradeChart'
import { TradeResult, WholeTradeChart, dayOf } from './WholeTradeChart'
import type { WholeTrade } from './WholeTradeChart'
import { TradeMoney } from './TradeMoney'
import type { TradeProfit } from './TradeMoney'
import { Tabs } from '../workspace/Tabs'

interface Entry {
  memo: string
  next_action: string
  stock_notes: Record<string, string>
}
interface Day extends Entry {
  date: string
  status: 'none' | 'draft' | 'saved'
  updated_at: string | null
  legacy_notes: { symbol: string; name: string; text: string }[]
  fills: FillRow[]
  realized_pnl_krw: number | null
  sell_count: number
  reviews: Review[]
}
// What was learned later about the day. It has its own time and never changes the journal.
interface Review {
  review_id: string
  created_at: string
  text: string
}
const weekdays = ['일', '월', '화', '수', '목', '금', '토']
const shift = (date: string, days: number) => new Date(Date.parse(date + 'T00:00:00Z') + days * 86_400_000).toISOString().slice(0, 10)
const title = (date: string) => Number(date.slice(5, 7)) + '월 ' + Number(date.slice(8)) + '일 (' + weekdays[new Date(date + 'T00:00:00Z').getUTCDay()] + ')'
const entryOf = (day: Entry): Entry => ({ memo: day.memo, next_action: day.next_action, stock_notes: day.stock_notes })
const same = (a: Entry, b: Entry) => JSON.stringify([a.memo, a.next_action, Object.entries(a.stock_notes).filter(([, v]) => v.trim()).sort()]) === JSON.stringify([b.memo, b.next_action, Object.entries(b.stock_notes).filter(([, v]) => v.trim()).sort()])
// What was typed and not stored yet stays in this browser, so leaving the screen or a reload does not lose it.
const localKey = (date: string) => 'stockpilot:journal:unsaved:' + date
function unsaved(date: string): Entry | null {
  try {
    const value = JSON.parse(localStorage.getItem(localKey(date)) ?? 'null')
    return value && typeof value.memo === 'string' ? value : null
  } catch {
    return null
  }
}
// A review that was typed and not added yet stays in this browser too.
const reviewKey = (date: string) => 'stockpilot:journal:review:' + date
function draftReview(date: string, text?: string) {
  try {
    if (text === undefined) return localStorage.getItem(reviewKey(date)) ?? ''
    if (text) localStorage.setItem(reviewKey(date), text)
    else localStorage.removeItem(reviewKey(date))
  } catch {
    /* The text stays on screen for this visit. */
  }
  return text ?? ''
}
function keep(date: string, entry: Entry | null) {
  try {
    if (entry) localStorage.setItem(localKey(date), JSON.stringify(entry))
    else localStorage.removeItem(localKey(date))
  } catch {
    /* The entry stays on screen for this visit. */
  }
}

// The journal address of the real screens: a real calendar day, today at the latest.
export function liveJournalDate(hash: string) {
  const date = /^#\/journal\/(\d{4}-\d{2}-\d{2})(?:\?.*)?$/.exec(hash)?.[1]
  if (!date || date > todayKst()) return null
  const time = Date.parse(date + 'T00:00:00Z')
  return Number.isFinite(time) && new Date(time).toISOString().slice(0, 10) === date ? date : null
}

interface DayChart {
  symbol: string
  name: string
  source: string | null
  bars: ChartBar[]
  fills: ChartFill[]
  // The trades of the day from their first buy to their last sell, when that reaches past the day.
  trade: WholeTrade | null
  profit?: TradeProfit | null
}

// One day: its trades on their charts, one review of the whole day, and what to do differently next time.
export function Journal({ date }: { date: string }) {
  const [day, setDay] = useState<Day | null>(null)
  const [entry, setEntry] = useState<Entry>({ memo: '', next_action: '', stock_notes: {} })
  const [loadError, setLoadError] = useState('')
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  const [busy, setBusy] = useState('')
  const heading = useRef<HTMLHeadingElement>(null)
  const memo = useRef<HTMLTextAreaElement>(null)
  const remover = useRef<HTMLDialogElement>(null)
  const statusLine = useRef<HTMLParagraphElement>(null)
  const today = todayKst()
  // The stock whose chart is shown, and that chart. A day's first stock is shown without a click.
  const [symbol, setSymbol] = useState('')
  const [chart, setChart] = useState<DayChart | null>(null)
  const [chartError, setChartError] = useState('')
  const [dayOnly, setDayOnly] = useState(false)
  const picker = useRef<HTMLInputElement>(null)
  // The later review being typed, and the review about to be removed.
  const [review, setReview] = useState('')
  const [reviewError, setReviewError] = useState('')
  const [reviewMessage, setReviewMessage] = useState('')
  const [removing, setRemoving] = useState<Review | null>(null)
  const reviewBox = useRef<HTMLTextAreaElement>(null)
  const reviewRemover = useRef<HTMLDialogElement>(null)
  const reviewStatus = useRef<HTMLParagraphElement>(null)
  function load(done = '') {
    setLoadError('')
    api<Day>('GET', '/journal/days/' + date).then(
      (next) => {
        // A journal with a review is not rewritten, so input kept for it is not brought back.
        const local = next.reviews.length ? null : unsaved(date)
        setDay(next)
        setReview(draftReview(date))
        setSymbol((now) => (next.fills.some((f) => f.symbol === now) ? now : (next.fills.at(-1)?.symbol ?? '')))
        setEntry(local ?? entryOf(next))
        setMessage(local && !same(local, entryOf(next)) ? '저장하지 않은 입력을 복구했습니다.' : done)
        setError('')
      },
      (reason) => setLoadError(explain(reason)),
    )
  }
  useEffect(() => (setSymbol(''), setReviewError(''), setReviewMessage(''), load()), [date])
  useEffect(() => {
    setChart(null)
    setChartError('')
    if (!symbol) return
    let current = true
    api<DayChart>('GET', '/journal/days/' + date + '/chart?symbol=' + encodeURIComponent(symbol)).then(
      (next) => current && setChart(next),
      (reason) => current && setChartError(explain(reason)),
    )
    return () => {
      current = false
    }
  }, [date, symbol])
  useLayoutEffect(() => {
    document.title = title(date) + ' 매매일지 | StockPilot'
    window.scrollTo(0, 0)
    heading.current?.focus({ preventScroll: true })
  }, [date])
  const dirty = !!day && !same(entry, entryOf(day))
  function change(next: Entry) {
    setEntry(next)
    setMessage('')
    setError('')
    keep(date, day && same(next, entryOf(day)) ? null : next)
  }
  async function save(status: 'draft' | 'saved') {
    if (busy || (status === 'saved' && !dirty && day?.status === 'saved')) return
    if (status === 'saved' && !entry.memo.trim() && !entry.next_action.trim() && !Object.values(entry.stock_notes).some((v) => v.trim())) {
      setError('저장할 내용이 없습니다. 하루 일지나 다음 거래일에 지킬 한 가지를 입력하세요.')
      return memo.current?.focus()
    }
    setBusy(status)
    setError('')
    try {
      const next = await api<Day>('PUT', '/journal/days/' + date, { ...entry, status })
      keep(date, null)
      setDay(next)
      setEntry(entryOf(next))
      setMessage(status === 'saved' ? '일지를 저장했습니다.' : '임시 저장했습니다. 달력에는 작성 중으로 표시됩니다.')
      // The result is where the keyboard and a screen reader continue from.
      requestAnimationFrame(() => statusLine.current?.focus())
    } catch (reason) {
      // The input stays on screen and in this browser, so the same button tries again.
      setError((reason instanceof ApiError && reason.code === 'journal_empty' ? '저장할 내용이 없습니다.' : explain(reason)) + ' 입력한 내용은 그대로 있습니다. 다시 눌러 저장하세요.')
    } finally {
      setBusy('')
    }
  }
  const locked = !!day && day.reviews.length > 0
  async function addReview(event: FormEvent) {
    event.preventDefault()
    if (busy || !day) return
    const text = review.trim()
    if (!text) {
      setReviewError('나중에 배운 점을 입력하세요.')
      return reviewBox.current?.focus()
    }
    if (dirty) {
      // The first review fixes the journal as it is stored. Edits that are not stored yet would be lost.
      setReviewError('하루 일지에 저장하지 않은 입력이 있습니다. 먼저 저장하거나 되돌리세요.')
      return
    }
    setBusy('review')
    setReviewError('')
    try {
      const made = await api<Review>('POST', '/journal/days/' + date + '/reviews', { text })
      draftReview(date, '')
      setReview('')
      setDay({ ...day, reviews: [...day.reviews, made] })
      setReviewMessage('복기를 더했습니다. 하루 일지는 처음 쓴 그대로입니다.')
      requestAnimationFrame(() => reviewStatus.current?.focus())
    } catch (reason) {
      setReviewError(explain(reason) + ' 입력한 내용은 그대로 있습니다.')
    } finally {
      setBusy('')
    }
  }
  // Notes per stock written before the journal became one entry a day. They are kept and shown, not edited.
  const names = new Map((day?.fills ?? []).map((f) => [f.symbol, f.name]))
  const listed: (ChartFill & { date?: string })[] = chart?.trade?.fills ?? chart?.fills ?? []
  const oldNotes = Object.entries(day?.stock_notes ?? {}).filter(([, text]) => text.trim())
  const profit = day?.realized_pnl_krw == null ? null : Math.round(day.realized_pnl_krw)
  return (
    <main className="container work-page live-journal" data-live="true">
      <Crumb screen="journal" />
      <div className="page-head">
        <BackLink href="#/dashboard" label="대시보드로" />
        <h1 tabIndex={-1} ref={heading}>
          매매일지
        </h1>
      </div>
      <section className="card" aria-labelledby="journal-day">
        <div className="list-head journal-day-head">
          <div className="journal-date-nav">
            <a className="icon-button" href={'#/journal/' + shift(date, -1)} aria-label="이전 날" title="이전 날">
              <Icon name="prev" />
            </a>
            {/* The date is shown once. The heading is also the picker: the date input lies over it. */}
            <span className="journal-date">
              <h2 id="journal-day">{title(date)}</h2>
              <span className="caret" aria-hidden="true">
                ▾
              </span>
              <input
                ref={picker}
                type="date"
                aria-label="날짜 선택"
                value={date}
                max={today}
                onClick={() => {
                  try {
                    picker.current?.showPicker()
                  } catch {
                    /* The browser opens its own picker, or the date is typed. */
                  }
                }}
                onChange={(e) => e.target.value && e.target.value <= today && (location.hash = '/journal/' + e.target.value)}
              />
            </span>
            {date < today ? (
              <a className="icon-button" href={'#/journal/' + shift(date, 1)} aria-label="다음 날" title="다음 날">
                <Icon name="next" />
              </a>
            ) : (
              <span className="icon-button disabled" aria-hidden="true">
                <Icon name="next" />
              </span>
            )}
          </div>
          {day && (dirty ? <Badge tone="bad">저장 안 됨</Badge> : day.status !== 'none' && <Badge tone={day.status === 'saved' ? 'ok' : 'none'}>{day.status === 'saved' ? '저장됨' : '작성 중'}</Badge>)}
          {day && (
            <span className="journal-stats">
              {day.fills.length > 0 && '체결 ' + day.fills.length + '건'}
              {profit !== null && <b className={profitClass(profit)}> {signedWon(profit)}</b>}
            </span>
          )}
        </div>
        {loadError && (
          <div className="empty-state">
            <p role="alert">{loadError}</p>
            <button type="button" onClick={() => load()}>
              다시 시도
            </button>
          </div>
        )}
        {!day && !loadError && <p className="muted">일지를 불러오는 중입니다.</p>}
        {day &&
          (day.fills.length ? (
            <FillTable rows={day.fills.map(tableFill)} label="그날의 체결" chart={{ selected: symbol, onSelect: (fill) => setSymbol(fill.code) }} />
          ) : (
            <p className="muted">체결이 없는 날입니다.</p>
          ))}
      </section>
      {day && (
        <div className={'journal-workbench' + (symbol ? ' with-chart' : '')}>
          {symbol && (
            <section className="card" aria-labelledby="journal-chart-title">
              <div className="list-head">
                <h2 id="journal-chart-title">{names.get(symbol) ?? symbol} 차트</h2>
              </div>
              {chartError && (
                <p className="field-error" role="alert">
                  {chartError}
                </p>
              )}
              {!chart && !chartError && <p className="muted">차트를 불러오는 중입니다.</p>}
              {chart?.profit && <TradeMoney profit={chart.profit} />}
              {chart?.trade && <TradeResult trade={chart.trade} />}
              {/* One chart at a time. A trade over several days opens on the whole of it: that chart has both its buys and its sells. */}
              {chart?.trade && (
                <Tabs
                  label="차트 기간"
                  views={[
                    { label: '매매 전체', selected: !dayOnly, select: () => setDayOnly(false) },
                    { label: dayOf(date) + ' 하루', selected: dayOnly, select: () => setDayOnly(true) },
                  ]}
                />
              )}
              {chart &&
                (chart.trade && !dayOnly ? (
                  <WholeTradeChart key={date + symbol} name={chart.name} date={date} trade={chart.trade} />
                ) : chart.bars.length ? (
                  <TradeChart key={date + symbol} name={chart.name} bars={chart.bars} fills={chart.fills} />
                ) : (
                  <p className="muted">이 날의 분봉을 읽지 못했습니다. 체결은 위 표에 있습니다.</p>
                ))}
              {chart?.trade?.open && <p className="muted">{chart.trade.fills.some((f) => f.side === 'sell') ? '일부는 아직 보유 중입니다.' : '아직 보유 중이라 매도가 없습니다.'}</p>}
              {chart?.trade?.unbought && <p className="muted">산 기록이 없는 매도가 있습니다. 계좌를 연결하기 전에 산 주식일 수 있습니다.</p>}
              {chart && listed.length > 0 && (
                <ul className="trade-list" aria-label={chart.name + ' 체결 요약'}>
                  {listed.map((f, i) => (
                    <li key={i} className={f.date && f.date !== date ? 'other-day' : undefined}>
                      {f.date && dayOf(f.date) + ' '}{f.time} <span className={f.side}>{f.side === 'buy' ? '매수' : '매도'}</span> {f.qty}주, {Math.round(Number(f.price_krw)).toLocaleString('ko-KR')}원
                    </li>
                  ))}
                </ul>
              )}
            </section>
          )}
          <section className="card" aria-labelledby="journal-form-title">
            <form
              className="work-form"
              noValidate
              onSubmit={(event: FormEvent) => {
                event.preventDefault()
                save('saved')
              }}
            >
              <div className="list-head journal-form-head">
                <h2 id="journal-form-title">하루 일지</h2>
                {day.status !== 'none' && (
                  <button type="button" className="tool-button compact danger" aria-label="일지 삭제" title="일지 삭제" onClick={() => remover.current?.showModal()}>
                    <Icon name="trash" />
                    <span>삭제</span>
                  </button>
                )}
              </div>
              {oldNotes.length > 0 && (
                <ul className="legacy-notes" aria-label="예전에 적은 종목 메모">
                  {oldNotes.map(([code, text]) => (
                    <li key={code}>
                      <b>{names.get(code) ?? code}</b> {text} <small>예전에 적은 종목 메모</small>
                    </li>
                  ))}
                </ul>
              )}
              {day.legacy_notes.length > 0 && (
                <ul className="legacy-notes" aria-label="MyFin에서 옮긴 종목 메모">
                  {day.legacy_notes.map((note, i) => (
                    <li key={i}>
                      <b>{note.name}</b> {note.text} <small>MyFin에서 옮김</small>
                    </li>
                  ))}
                </ul>
              )}
              {locked && (
                // The journal as it was first written. A review is attached to it, so it is read and not edited.
                <div className="journal-original" role="group" aria-label="처음 쓴 일지">
                  {entry.memo && <p className="journal-written">{entry.memo}</p>}
                  {entry.next_action && (
                    <p>
                      <b>다음 거래일에 지킬 한 가지</b> {entry.next_action}
                    </p>
                  )}
                  <p className="help">작성 {stamp(day.updated_at)}. 사후 복기가 붙은 일지는 고칠 수 없습니다. 처음 쓴 글을 그대로 둡니다.</p>
                </div>
              )}
              {!locked && (
                <label>
                  오늘의 매매를 돌아보며
                  <textarea ref={memo} rows={6} maxLength={20000} value={entry.memo} aria-invalid={!!error} aria-describedby={error ? 'journal-error' : undefined} onChange={(e) => change({ ...entry, memo: e.target.value })} />
                </label>
              )}
              {!locked && (
                <label>
                  다음 거래일에 지킬 한 가지 <span className="optional">(선택)</span>
                  <input type="text" maxLength={500} value={entry.next_action} onKeyDown={noComposingEnter} onChange={(e) => change({ ...entry, next_action: e.target.value })} />
                </label>
              )}
              {error && (
                <p id="journal-error" className="field-error" role="alert">
                  {error}
                </p>
              )}
              {/* A journal with a review has nothing to save. */}
              <div className="work-actions" style={locked ? { display: 'none' } : undefined}>
                {dirty && (
                  <button
                    type="button"
                    className="quiet"
                    onClick={() => {
                      keep(date, null)
                      setEntry(entryOf(day))
                      setMessage('입력을 되돌렸습니다.')
                      setError('')
                    }}
                  >
                    되돌리기
                  </button>
                )}
                {day.status !== 'saved' && (
                  <button type="button" aria-disabled={!!busy || !dirty} onClick={() => dirty && save('draft')}>
                    {busy === 'draft' ? '저장 중' : '임시 저장'}
                  </button>
                )}
                <button className="primary" aria-disabled={!!busy || (!dirty && day.status === 'saved')}>
                  {busy === 'saved' ? '저장 중' : '저장'}
                </button>
              </div>
              <p className="work-status" role="status" tabIndex={-1} ref={statusLine}>
                {message}
              </p>
            </form>
          </section>
        </div>
      )}
      {day && (day.fills.length > 0 || day.status !== 'none') && (
        <div className={'journal-review-grid' + (day.status === 'saved' ? ' two-col' : '')}>
          <NoteCard
            id="journal-questions-title"
            title="복기 질문"
            path={'/journal/days/' + date + '/questions'}
            make="복기 질문 만들기"
            numbered
            empty="그날의 체결과 메모에서 스스로 답해 볼 질문 서너 개를 만듭니다. 금액과 계좌는 AI에 보내지 않습니다."
            footer={<p className="help">{day.status === 'saved' ? '답은 아래 사후 복기에 남깁니다.' : '일지를 저장하면 사후 복기에 답을 남길 수 있습니다.'}</p>}
          />
          {day.status === 'saved' && (
            <section className="card" aria-labelledby="journal-review-title">
              <div className="list-head">
                <h2 id="journal-review-title">사후 복기</h2>
                <small>결과를 확인한 뒤에 배운 점을 덧붙입니다</small>
              </div>
              {day.reviews.length > 0 && (
                <ol className="review-list" aria-label="사후 복기 목록">
                  {day.reviews.map((r) => (
                    <li key={r.review_id}>
                      <time dateTime={r.created_at}>복기 {stamp(r.created_at)}</time>
                      <button type="button" className="tool-button compact danger" aria-label={'복기 삭제 ' + stamp(r.created_at)} title="복기 삭제" onClick={() => (setRemoving(r), reviewRemover.current?.showModal())}>
                        <Icon name="trash" />
                        <span>삭제</span>
                      </button>
                      <p>{r.text}</p>
                    </li>
                  ))}
                </ol>
              )}
              <form className="work-form" noValidate onSubmit={addReview}>
                <label>
                  나중에 배운 점
                  <textarea
                    ref={reviewBox}
                    rows={3}
                    maxLength={5000}
                    value={review}
                    aria-invalid={!!reviewError}
                    aria-describedby={reviewError ? 'review-error' : 'review-help'}
                    onChange={(e) => (setReview(e.target.value), draftReview(date, e.target.value), setReviewError(''), setReviewMessage(''))}
                  />
                </label>
                <p id="review-help" className="help">
                  {locked ? '복기는 쓴 시각과 함께 따로 남습니다. 하루 일지는 바뀌지 않습니다.' : '복기를 더하면 하루 일지는 처음 쓴 그대로 남고 고칠 수 없습니다. 복기는 쓴 시각과 함께 따로 남습니다.'}
                </p>
                {reviewError && (
                  <p id="review-error" className="field-error" role="alert">
                    {reviewError}
                  </p>
                )}
                <div className="work-actions">
                  <button aria-disabled={!!busy}>
                    {busy === 'review' ? '더하는 중' : '복기 추가'}
                  </button>
                </div>
                {/* The result takes the focus when it appears, so it is rendered only when there is one. */}
                {reviewMessage && (
                  <p className="work-status" role="status" tabIndex={-1} ref={reviewStatus}>
                    {reviewMessage}
                  </p>
                )}
              </form>
            </section>
          )}
        </div>
      )}
      <dialog ref={reviewRemover} aria-labelledby="review-remove-title">
        <h2 id="review-remove-title">복기 삭제</h2>
        <p>{removing && stamp(removing.created_at)}에 쓴 복기를 삭제합니다. 되돌릴 수 없습니다. 하루 일지는 그대로 남습니다.</p>
        <div className="work-actions">
          <button type="button" autoFocus onClick={() => reviewRemover.current?.close()}>
            취소
          </button>
          <button
            type="button"
            className="danger-fill"
            onClick={async () => {
              reviewRemover.current?.close()
              if (!removing || !day) return
              try {
                await api('DELETE', '/journal/days/' + date + '/reviews/' + removing.review_id)
                const left = day.reviews.filter((r) => r.review_id !== removing.review_id)
                setDay({ ...day, reviews: left })
                setReviewMessage(left.length ? '복기를 삭제했습니다.' : '복기를 삭제했습니다. 하루 일지를 다시 고칠 수 있습니다.')
                setReviewError('')
              } catch (reason) {
                setReviewError(explain(reason))
              }
            }}
          >
            복기 삭제
          </button>
        </div>
      </dialog>
      <dialog ref={remover} aria-labelledby="journal-remove-title">
        <h2 id="journal-remove-title">{title(date)} 일지 삭제</h2>
        <p>
          이 날의 일지를 삭제합니다. {locked && '사후 복기 ' + day.reviews.length + '개도 함께 삭제합니다. '}되돌릴 수 없습니다. 체결 기록은 그대로 남습니다.
        </p>
        <div className="work-actions">
          <button type="button" autoFocus onClick={() => remover.current?.close()}>
            취소
          </button>
          <button
            type="button"
            className="danger-fill"
            onClick={async () => {
              remover.current?.close()
              try {
                await api('DELETE', '/journal/days/' + date)
                keep(date, null)
                load('일지를 삭제했습니다.')
                memo.current?.focus()
              } catch (reason) {
                setError(explain(reason))
              }
            }}
          >
            일지 삭제
          </button>
        </div>
      </dialog>
    </main>
  )
}
