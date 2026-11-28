import { useLayoutEffect, useRef, useState } from 'react'
import { accounts, fills, sampleDate, sampleRealizedProfit } from './orders'
import {
  dayResult,
  hasContent,
  journalDate,
  readJournal,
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
  const [status, setStatus] = useState('')
  // A link from an order opens the journal on that order's fill.
  const [selected, setSelected] = useState(() => new URLSearchParams(location.hash.split('?')[1]).get('fill') ?? '')
  const [pickDate, setPickDate] = useState(date)
  const title = useRef<HTMLHeadingElement>(null)
  const rows = fills.filter((fill) => fill.date === date && (!account || fill.account === account))
  const fill = rows.find((row) => row.id === selected) ?? rows[0]
  const auto = rows.filter((row) => row.source === '자동').length
  const result = dayResult(date)
  const dateTitle = new Intl.DateTimeFormat('ko-KR', {
    month: 'long',
    day: 'numeric',
    weekday: 'long',
    timeZone: 'UTC',
  }).format(new Date(date + 'T00:00:00Z'))
  function load() {
    try {
      const record = readJournal(date)
      const pending = pendingDrafts.get(date)
      setEntry(pending ?? record.draft ?? record.saved)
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
    if (mode === 'final') onReturn()
    else setStatus(mode === 'auto' ? '자동 임시 저장됨' : '임시 저장됨')
    return true
  }
  function preserveDraft() {
    return !saveError || save('draft')
  }
  function changeDate() {
    const hash = '#/journal/' + pickDate
    if (pickDate !== date && journalDate(hash) && preserveDraft()) location.replace(hash)
  }
  return (
    <main className="container daily-journal">
      <button type="button" className="work-parent journal-back" onClick={() => { if (preserveDraft()) onReturn() }}>
        <span aria-hidden="true">← </span>
        달력으로
      </button>
      <div className="page-head">
        <h1 tabIndex={-1} ref={title}>
          매매일지
        </h1>
        <small>예시 데이터 / {date.replaceAll('-', '.')}</small>
      </div>
      <div className="card-row journal-overview">
        <section className="card day-stats" aria-label="거래일 요약">
          <h2>
            <time dateTime={date}>{dateTitle}</time>
          </h2>
          <small>전체 계좌 실현손익</small>
          {date === sampleDate ? (
            <strong className="amount buy">{signedWon(sampleRealizedProfit)}</strong>
          ) : (
            <strong>집계 자료 없음</strong>
          )}
          <dl>
            <div>
              <dt>달력 일일 손익</dt>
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
          <div className="journal-filters">
            <label>
              계좌
              <select value={account} onChange={(e) => onAccount(e.target.value)}>
                <option value="">전체 계좌</option>
                {accounts.map((a) => (
                  <option key={a}>{a}</option>
                ))}
              </select>
            </label>
            <details>
              <summary>날짜 선택</summary>
              <form
                onSubmit={(e) => {
                  e.preventDefault()
                  changeDate()
                }}
              >
                <label>
                  거래일
                  <input
                    type="date"
                    required
                    max={sampleDate}
                    value={pickDate}
                    onChange={(e) => setPickDate(e.target.value)}
                  />
                </label>
                <button>이동</button>
              </form>
            </details>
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
              review={{ selected: fill.id, onSelect: (row) => setSelected(row.id) }}
            />
          ) : (
            <p className="empty">조회한 날짜와 계좌에 체결 내역이 없습니다.</p>
          )}
        </section>
      </div>
      {fill && (
        <FillReplay
          fill={fill}
          note={entry.notes[fill.code] ?? ''}
          onNote={(note) => edit({ ...entry, notes: { ...entry.notes, [fill.code]: note } })}
          readError={readError}
          onLeave={preserveDraft}
        />
      )}
      <section className="card day-summary" aria-labelledby="day-summary-title">
        <div className="section-head">
          <h2 id="day-summary-title">
            <label htmlFor="daily-memo">하루 총평</label>
          </h2>
          <small role="status">{status}</small>
        </div>
        {readError ? (
          <p role="alert">
            일지를 불러오지 못했습니다. <button onClick={load}>다시 조회</button>
          </p>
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
              <small>입력 중에는 이 브라우저에 임시 저장됩니다.</small>
              <div>
                <button type="button" disabled={!saveError && status !== '자동 임시 저장됨'} onClick={() => save('draft')}>
                  임시 저장
                </button>
                <button className="primary" disabled={!hasContent(entry)}>
                  일지 저장
                </button>
              </div>
            </div>
          </form>
        )}
        {saveError && (
          <p role="alert">
            일지를 저장하지 못했습니다. 입력한 내용은 유지됩니다. 저장 공간을 확인한 뒤 다시 저장하세요.
          </p>
        )}
      </section>
    </main>
  )
}
