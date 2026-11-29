import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { BackLink, Crumb } from './workspace/Frame'
import { backLink } from './workspace/nav'
import { accounts, fills, realizedOf, sampleDate } from './orders'
import {
  dateTitle,
  dayResult,
  discardDraft,
  hasContent,
  leaveNotice,
  readJournal,
  resetJournal,
  shiftDate,
  writeJournal,
  type JournalEntry,
} from './journalData'
import { profitClass, signedWon } from './portfolioData'
import { FillTable } from './FillTable'
import { FillReplay } from './FillReplay'

// A failed write can be retried even after navigating to another screen in this tab.
const pendingDrafts = new Map<string, JournalEntry>()
function warnBeforeUnload(event: BeforeUnloadEvent) {
  event.preventDefault()
  event.returnValue = true
}

export function DailyJournal({ date, onReturn }: { date: string; onReturn: () => void }) {
  const [account, setAccount] = useState('')
  return <JournalDay key={date} date={date} account={account} onAccount={setAccount} onReturn={onReturn} />
}
function JournalDay({
  date,
  account,
  onAccount,
  onReturn,
}: {
  date: string
  account: string
  onAccount: (account: string) => void
  onReturn: () => void
}) {
  const [entry, setEntry] = useState<JournalEntry>({ summary: '', notes: {} })
  const [readError, setReadError] = useState(false)
  const [saveError, setSaveError] = useState(false)
  const [retryFailed, setRetryFailed] = useState(false)
  const [pick, setPick] = useState(date)
  const [pickError, setPickError] = useState('')
  const [status, setStatus] = useState('')
  // A link from an order opens the journal on that order's fill.
  const [selected, setSelected] = useState(() => new URLSearchParams(location.hash.split('?')[1]).get('fill') ?? '')
  const [hasDraft, setHasDraft] = useState(false)
  // Set when a save fails while leaving: the place the investor was going to.
  const [blocked, setBlocked] = useState<(() => void) | null>(null)
  const discard = useRef<HTMLDialogElement>(null)
  const blockedAlert = useRef<HTMLDivElement>(null)
  const title = useRef<HTMLHeadingElement>(null)
  const rows = fills.filter((fill) => fill.date === date && (!account || fill.account === account))
  const fill = rows.find((row) => row.id === selected) ?? rows[0]
  const auto = rows.filter((row) => row.source === '자동').length
  const result = dayResult(date)
  const sells = rows.filter((row) => row.realized !== undefined)
  function load() {
    try {
      const record = readJournal(date)
      const pending = pendingDrafts.get(date)
      setEntry(pending ?? record.draft ?? record.saved)
      setHasDraft(!!pending || !!record.draft)
      setSaveError(!!pending)
      setStatus(pending ? '저장 전' : record.draft ? '임시 저장한 일지' : hasContent(record.saved) ? '저장된 일지' : '')
      setReadError(false)
    } catch {
      setReadError(true)
    }
  }
  useLayoutEffect(() => {
    load()
    title.current?.focus()
  }, [date])
  function edit(value: JournalEntry) {
    setEntry(value)
    setHasDraft(true)
    save('auto', value)
  }
  function save(mode: 'auto' | 'draft' | 'final', value = entry) {
    try {
      writeJournal(date, value, mode !== 'final')
    } catch {
      pendingDrafts.set(date, value)
      window.addEventListener('beforeunload', warnBeforeUnload)
      setSaveError(true)
      setStatus('저장 전')
      return false
    }
    pendingDrafts.delete(date)
    if (pendingDrafts.size === 0) window.removeEventListener('beforeunload', warnBeforeUnload)
    setSaveError(false)
    setRetryFailed(false)
    // A text typed back to the saved one is no longer a draft.
    if (mode !== 'final') setHasDraft(!!readJournal(date).draft)
    setBlocked(null)
    if (mode === 'final') {
      setHasDraft(false)
      leaveNotice(dateTitle(date, false) + ' 일지를 저장했습니다.')
      onReturn()
    }
    else setStatus(mode === 'auto' ? '자동 임시 저장됨' : '임시 저장됨')
    return true
  }
  function preserveDraft() {
    return !saveError || save('draft')
  }
  // Leaving is never silent: a failed save stops it and says so next to what was pressed.
  function leave(go: () => void) {
    if (preserveDraft()) return go(), true
    setBlocked(() => go)
    requestAnimationFrame(() => blockedAlert.current?.focus())
    return false
  }
  const goTo = (target: string) => leave(() => (location.hash = target.slice(1)))
  function select(id: string) {
    setSelected(id)
    history.replaceState(history.state, '', '#/journal/' + date + '?fill=' + id)
    // On a narrow screen the review is below the list, so bring it into view.
    if (innerWidth < 700) requestAnimationFrame(() => document.querySelector('.replay')?.scrollIntoView({ behavior: 'smooth', block: 'start' }))
  }
  // The date field moves only when the date is complete: on Enter or when focus leaves it.
  function movePicked() {
    if (pick === date) return setPickError('')
    if (!/^\d{4}-\d{2}-\d{2}$/.test(pick)) return setPickError('날짜를 끝까지 입력하세요.')
    if (pick > sampleDate) return setPickError('미래 날짜의 일지는 열 수 없습니다.')
    if (pick < '2026-01-01') return setPickError('2026년 1월 1일부터 열 수 있습니다.')
    setPickError('')
    goTo('#/journal/' + pick)
  }
  // The header is outside this screen, so a failed save is checked there too before the address changes.
  useEffect(() => {
    if (!saveError) return
    function guard(event: MouseEvent) {
      const link = (event.target as HTMLElement).closest<HTMLAnchorElement>('header a, .skip-link')
      if (!link || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return
      event.preventDefault()
      event.stopPropagation()
      leave(() => (location.hash = link.hash.slice(1)))
    }
    document.addEventListener('click', guard, true)
    return () => document.removeEventListener('click', guard, true)
  })
  // Opened from a report or an order, the journal returns there. Opened from the calendar, it returns to the calendar.
  const back = backLink('journal', new URLSearchParams([...new URLSearchParams(location.hash.split('?')[1]), ['day', date]]))
  const focusSummary = () => requestAnimationFrame(() => document.getElementById('daily-memo')?.focus())
  return (
    <main className="container daily-journal">
      <Crumb screen="journal" />
      {blocked && (
        <div className="notice warn leave-blocked" role="alert" tabIndex={-1} ref={blockedAlert}>
          <p>일지를 저장하지 못해 이동을 멈췄습니다. 입력한 내용은 이 화면에 남아 있습니다. 브라우저 저장 공간을 확인한 뒤 다시 저장하세요.</p>
          {retryFailed && <p>다시 저장했지만 이번에도 실패했습니다.</p>}
          <div className="work-actions">
            <button type="button" onClick={() => (save('draft') ? blocked() : setRetryFailed(true))}>
              다시 저장하고 이동
            </button>
            <button
              type="button"
              onClick={() => {
                pendingDrafts.delete(date)
                if (pendingDrafts.size === 0) window.removeEventListener('beforeunload', warnBeforeUnload)
                blocked()
              }}
            >
              저장하지 않고 이동
            </button>
          </div>
        </div>
      )}
      <div className="page-head">
        <BackLink label={back ? back[1] : '달력으로'} onClick={() => leave(back ? () => (location.hash = back[0].slice(1)) : onReturn)} />
        <h1 tabIndex={-1} ref={title}>
          매매일지
        </h1>
        <small>예시 데이터 / {date.replaceAll('-', '.')}</small>
      </div>
      <div className="card-row journal-overview">
        <section className="card day-stats" aria-label="거래일 요약">
          <h2>
            <time dateTime={date}>{dateTitle(date)}</time>
          </h2>
          <small>{account || '전체 계좌'} 실현손익</small>
          {sells.length ? (
            <strong className={'amount ' + profitClass(realizedOf(sells))}>{signedWon(realizedOf(sells))}</strong>
          ) : (
            <strong className="no-amount">매도 체결 없음</strong>
          )}
          <small className="amount-note">{sells.length ? '매도 체결 ' + sells.length + '건의 체결가와 평균 단가 차이입니다.' : '실현손익은 매도 체결이 있는 날에만 생깁니다.'}</small>
          <dl>
            <div>
              <dt>전체 계좌 일일 손익 (평가 변동 포함)</dt>
              <dd className={profitClass(result.profit ?? 0)}>{result.label}</dd>
            </div>
            <div>
              <dt>거래 계좌</dt>
              <dd>{new Set(rows.map((row) => row.account)).size}개</dd>
            </div>
            <div>
              <dt>당일 체결</dt>
              <dd>
                {rows.length}건{' '}
                <small>
                  (자동 {auto}건, 직접 {rows.length - auto}건)
                </small>
              </dd>
            </div>
          </dl>
          <nav className="date-nav" aria-label="날짜 이동">
            <a href={'#/journal/' + shiftDate(date, -1)} onClick={(e) => (e.preventDefault(), goTo('#/journal/' + shiftDate(date, -1)))}>
              <span aria-hidden="true">‹ </span>전날
            </a>
            <label>
              날짜
              <input
                type="date"
                min="2026-01-01"
                max={sampleDate}
                value={pick}
                aria-describedby="date-error"
                aria-invalid={!!pickError}
                onChange={(e) => setPick(e.target.value)}
                onBlur={movePicked}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') movePicked()
                }}
              />
            </label>
            {date < sampleDate ? (
              <a href={'#/journal/' + shiftDate(date, 1)} onClick={(e) => (e.preventDefault(), goTo('#/journal/' + shiftDate(date, 1)))}>
                다음 날<span aria-hidden="true"> ›</span>
              </a>
            ) : (
              <span className="muted" aria-disabled="true">
                다음 날<span aria-hidden="true"> ›</span>
              </span>
            )}
          </nav>
          <p id="date-error" className="field-error" role="alert">
            {pickError}
          </p>
          <div className="journal-filters">
            <label>
              계좌
              <select
                value={account}
                onChange={(e) => {
                  onAccount(e.target.value)
                  history.replaceState(history.state, '', '#/journal/' + date)
                }}
              >
                <option value="">전체 계좌</option>
                {accounts.map((a) => (
                  <option key={a}>{a}</option>
                ))}
              </select>
            </label>
          </div>
        </section>
        <section className="card review-fills" aria-labelledby="review-title">
          <div className="section-head">
            <h2 id="review-title">종목별 복기</h2>
            <small>당일 체결 {rows.length}건</small>
          </div>
          {fill ? (
            <FillTable
              rows={rows}
              label="당일 체결 내역"
              review={{ selected: fill.id, onSelect: (row) => select(row.id), noted: (row) => !!entry.notes[row.code]?.trim() }}
            />
          ) : (
            <p className="empty">이 날짜와 계좌에는 체결이 없습니다. 아래 하루 총평에 그날의 판단과 다음 거래일 계획을 남길 수 있습니다.</p>
          )}
        </section>
      </div>
      {fill && (
        <FillReplay
          fill={fill}
          note={entry.notes[fill.code] ?? ''}
          onNote={(note) => edit({ ...entry, notes: { ...entry.notes, [fill.code]: note } })}
          readError={readError}
          onLeave={(href) => leave(() => (location.hash = href.slice(1)))}
        />
      )}
      <section className="card day-summary" aria-labelledby="day-summary-title">
        <div className="section-head">
          <h2 id="day-summary-title">
            <label htmlFor="daily-memo">하루 총평</label>
          </h2>
          <div className="summary-state">
            <small role="status">{status}</small>
            {hasDraft && !readError && (
              <button type="button" className="small" onClick={() => discard.current?.showModal()}>
                초안 버리기
              </button>
            )}
          </div>
        </div>
        {readError ? (
          <div className="notice warn" role="alert">
            <p>이 날짜의 일지 기록이 손상돼 읽을 수 없습니다. 다시 조회해도 같으면 기록을 초기화하고 새로 쓸 수 있습니다.</p>
            <div className="work-actions">
              <button type="button" onClick={load}>
                다시 조회
              </button>
              <button
                type="button"
                onClick={() => {
                  resetJournal(date)
                  load()
                  focusSummary()
                }}
              >
                이 날짜 기록 초기화
              </button>
            </div>
          </div>
        ) : (
          <form
            onSubmit={(e) => {
              e.preventDefault()
              if (hasContent(entry)) save('final')
            }}
          >
            <textarea
              id="daily-memo"
              rows={3}
              value={entry.summary}
              onChange={(e) => edit({ ...entry, summary: e.target.value })}
            />
            <label htmlFor="next-action">다음 거래일에 개선할 한 가지 (선택)</label>
            <textarea
              id="next-action"
              rows={2}
              value={entry.nextAction ?? ''}
              onChange={(event) => edit({ ...entry, nextAction: event.target.value })}
            />
            <div className="journal-actions">
              <small>{hasContent(entry) ? '입력 중에는 이 브라우저에 임시 저장됩니다.' : '내용을 입력하면 저장할 수 있습니다.'}</small>
              <div>
                <button type="button" disabled={!hasDraft && !saveError} onClick={() => save('draft')}>
                  임시 저장
                </button>
                <button className="primary" disabled={!hasContent(entry)}>
                  일지 저장
                </button>
              </div>
            </div>
          </form>
        )}
        <dialog ref={discard} aria-labelledby="discard-title">
          <h2 id="discard-title">초안 버리기</h2>
          <p>저장하지 않은 수정 내용을 지우고 마지막으로 저장한 일지로 되돌립니다. 저장한 일지가 없으면 빈 일지가 됩니다.</p>
          <div className="work-actions">
            <button type="button" autoFocus onClick={() => discard.current?.close()}>
              취소
            </button>
            <button
              type="button"
              className="danger-fill"
              onClick={() => {
                pendingDrafts.delete(date)
                if (pendingDrafts.size === 0) window.removeEventListener('beforeunload', warnBeforeUnload)
                setSaveError(false)
                setBlocked(null)
                try {
                  discardDraft(date)
                } catch {
                  // The record could not be read. Loading below shows the recovery choices.
                }
                discard.current?.close()
                load()
                focusSummary()
              }}
            >
              초안 버리기
            </button>
          </div>
        </dialog>
        {saveError && !blocked && (
          <p className="notice warn" role="alert">
            일지를 저장하지 못했습니다. 입력한 내용은 유지됩니다. 저장 공간을 확인한 뒤 다시 저장하세요.
          </p>
        )}
      </section>
    </main>
  )
}
