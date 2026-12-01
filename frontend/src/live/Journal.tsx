import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { FillTable } from '../FillTable'
import { profitClass, signedWon } from '../portfolioData'
import { Badge } from '../strategy/Table'
import { BackLink, Crumb } from '../workspace/Frame'
import { ApiError, api, explain, noComposingEnter, tableFill, todayKst } from './api'
import type { FillRow } from './api'
import { Icon } from './icons'
import { TradeChart } from './TradeChart'
import type { ChartBar, ChartFill } from './TradeChart'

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
  const picker = useRef<HTMLInputElement>(null)
  function load(done = '') {
    setLoadError('')
    api<Day>('GET', '/journal/days/' + date).then(
      (next) => {
        const local = unsaved(date)
        setDay(next)
        setSymbol((now) => (next.fills.some((f) => f.symbol === now) ? now : (next.fills.at(-1)?.symbol ?? '')))
        setEntry(local ?? entryOf(next))
        setMessage(local && !same(local, entryOf(next)) ? '저장하지 않은 입력을 복구했습니다.' : done)
        setError('')
      },
      (reason) => setLoadError(explain(reason)),
    )
  }
  useEffect(() => (setSymbol(''), load()), [date])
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
  // Notes per stock written before the journal became one entry a day. They are kept and shown, not edited.
  const names = new Map((day?.fills ?? []).map((f) => [f.symbol, f.name]))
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
        <div className="list-head">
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
      {day && symbol && (
        <section className="card" aria-labelledby="journal-chart-title">
          <div className="list-head">
            <h2 id="journal-chart-title">{names.get(symbol) ?? symbol} 차트</h2>
            <small>종목을 누르면 그 종목의 차트로 바뀝니다</small>
          </div>
          {chartError && (
            <p className="field-error" role="alert">
              {chartError}
            </p>
          )}
          {!chart && !chartError && <p className="muted">차트를 불러오는 중입니다.</p>}
          {chart && (chart.bars.length ? <TradeChart name={chart.name} bars={chart.bars} fills={chart.fills} /> : <p className="muted">이 날의 분봉을 읽지 못했습니다. 체결은 위 표에 있습니다.</p>)}
          {chart && chart.fills.length > 0 && (
            <ul className="trade-list" aria-label={chart.name + ' 체결 요약'}>
              {chart.fills.map((f, i) => (
                <li key={i}>
                  {f.time} <span className={f.side}>{f.side === 'buy' ? '▲ 매수' : '▼ 매도'}</span> {f.qty}주, {Math.round(Number(f.price_krw)).toLocaleString('ko-KR')}원
                </li>
              ))}
            </ul>
          )}
        </section>
      )}
      {day && (
        <section className="card" aria-labelledby="journal-form-title">
          <form
            className="work-form"
            noValidate
            onSubmit={(event: FormEvent) => {
              event.preventDefault()
              save('saved')
            }}
          >
            <div className="list-head">
              <h2 id="journal-form-title">하루 일지</h2>
              {day.status !== 'none' && (
                <button type="button" className="icon-button danger" aria-label="일지 삭제" title="일지 삭제" onClick={() => remover.current?.showModal()}>
                  <Icon name="trash" />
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
            <label>
              오늘의 매매를 돌아보며
              <textarea ref={memo} rows={6} maxLength={20000} value={entry.memo} aria-invalid={!!error} aria-describedby={error ? 'journal-error' : undefined} onChange={(e) => change({ ...entry, memo: e.target.value })} />
            </label>
            <label>
              다음 거래일에 지킬 한 가지 <span className="optional">(선택)</span>
              <input type="text" maxLength={500} value={entry.next_action} onKeyDown={noComposingEnter} onChange={(e) => change({ ...entry, next_action: e.target.value })} />
            </label>
            {error && (
              <p id="journal-error" className="field-error" role="alert">
                {error}
              </p>
            )}
            <div className="work-actions">
              <button className="primary" aria-disabled={!!busy || (!dirty && day.status === 'saved')}>
                {busy === 'saved' ? '저장 중' : '저장'}
              </button>
              {day.status !== 'saved' && (
                <button type="button" aria-disabled={!!busy || !dirty} onClick={() => dirty && save('draft')}>
                  {busy === 'draft' ? '저장 중' : '임시 저장'}
                </button>
              )}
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
            </div>
            <p className="work-status" role="status" tabIndex={-1} ref={statusLine}>
              {message}
            </p>
          </form>
        </section>
      )}
      <dialog ref={remover} aria-labelledby="journal-remove-title">
        <h2 id="journal-remove-title">{title(date)} 일지 삭제</h2>
        <p>이 날의 일지를 삭제합니다. 되돌릴 수 없습니다. 체결 기록은 그대로 남습니다.</p>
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
