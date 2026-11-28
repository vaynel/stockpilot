import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import type { KeyboardEvent } from 'react'
import { sampleDate } from './orders'
import { profitClass, signedWon } from './portfolioData'
import { clearNotice, dateTitle, dayResult, journalState, readNotice } from './journalData'

const weekdays = ['일요일', '월요일', '화요일', '수요일', '목요일', '금요일', '토요일']
const firstMonth = '2026-01'
const today = sampleDate
const stateLabel = { saved: '일지 있음', draft: '일지 작성 중', editing: '일지 있음, 수정 중', none: '일지 없음', error: '일지를 읽을 수 없음' }

// The calendar is the list of daily journals: every past day opens that day's journal.
export function ProfitCalendar({
  selected,
  restoreFocus,
  onOpen,
}: {
  selected: string
  restoreFocus: boolean
  onOpen: (date: string) => void
}) {
  // Coming back from a journal shows that journal's month. Any other arrival shows the current month.
  const [month, setMonth] = useState((restoreFocus ? selected : today).slice(0, 7))
  const [active, setActive] = useState(restoreFocus ? selected : today)
  const [notice] = useState(readNotice)
  const [, refresh] = useState(0)
  const grid = useRef<HTMLTableElement>(null)
  const monthLabel = useRef<HTMLSpanElement>(null)
  const moved = useRef(false)
  useEffect(clearNotice, [])
  useLayoutEffect(() => {
    if (restoreFocus) grid.current?.querySelector<HTMLElement>('[tabindex="0"]')?.focus()
  }, [restoreFocus])
  useLayoutEffect(() => {
    if (!moved.current) return
    moved.current = false
    grid.current?.querySelector<HTMLElement>('[tabindex="0"]')?.focus()
  }, [active, month])
  useEffect(() => {
    const change = () => refresh((n) => n + 1)
    window.addEventListener('storage', change)
    return () => window.removeEventListener('storage', change)
  }, [])
  const first = new Date(month + '-01T00:00:00Z')
  const year = first.getUTCFullYear(),
    index = first.getUTCMonth()
  const count = new Date(Date.UTC(year, index + 1, 0)).getUTCDate()
  const dates = Array.from({ length: count }, (_, i) => month + '-' + String(i + 1).padStart(2, '0'))
  const open = dates.filter((date) => date <= today)
  // One day in the month takes Tab. The arrow keys move between days.
  const stop = open.includes(active) ? active : open.at(-1)
  function shift(delta: number, keepGridFocus = false) {
    const next = new Date(Date.UTC(year, index + delta, 1)).toISOString().slice(0, 7)
    if (next < firstMonth || next > today.slice(0, 7)) return
    setMonth(next)
    if (keepGridFocus) moved.current = true
    // The pressed button may become disabled at the first or current month. Keep focus on the month name then.
    else if (next === firstMonth || next === today.slice(0, 7)) monthLabel.current?.focus()
  }
  function move(event: KeyboardEvent, date: string) {
    if (event.key === 'PageUp' || event.key === 'PageDown') {
      event.preventDefault()
      return shift(event.key === 'PageUp' ? -1 : 1, true)
    }
    const step = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 }[event.key]
    const at = open.indexOf(date)
    const next = event.key === 'Home' ? 0 : event.key === 'End' ? open.length - 1 : step ? at + step : -1
    if (next < 0 || next >= open.length) return
    event.preventDefault()
    moved.current = true
    setActive(open[next])
  }
  const cells: (string | null)[] = [...Array(first.getUTCDay()).fill(null), ...dates]
  while (cells.length % 7) cells.push(null)
  const todayState = journalState(today)
  const failed = dates.some((date) => date <= today && journalState(date) === 'error')
  return (
    <section className="card calendar-card" aria-labelledby="calendar-title">
      <div className="section-head">
        <h2 id="calendar-title">월별 수익 캘린더</h2>
        <div className="month-nav">
          <button type="button" className="quiet" aria-label="이전 달" disabled={month <= firstMonth} onClick={() => shift(-1)}>
            ‹
          </button>
          <span aria-live="polite" tabIndex={-1} ref={monthLabel}>
            {year}년 {index + 1}월
          </span>
          <button type="button" className="quiet" aria-label="다음 달" disabled={month >= today.slice(0, 7)} onClick={() => shift(1)}>
            ›
          </button>
        </div>
      </div>
      <div className="calendar-entry">
        <p id="calendar-help" role="status" className={notice ? 'saved-notice' : undefined}>
          {notice ? '✓ ' + notice : '날짜를 누르면 그날의 매매일지가 열립니다.'}
        </p>
        <a className="button-link primary" href={'#/journal/' + today} onClick={() => onOpen(today)}>
          {todayState === 'saved' ? '오늘 일지 보기' : todayState === 'none' || todayState === 'error' ? '오늘 일지 쓰기' : '오늘 일지 이어 쓰기'}
        </a>
      </div>
      <table className="calendar-grid" ref={grid} aria-labelledby="calendar-title" aria-describedby="calendar-help">
        <thead>
          <tr>
            {weekdays.map((day) => (
              <th scope="col" key={day} abbr={day}>
                {day[0]}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {Array.from({ length: cells.length / 7 }, (_, week) => (
            <tr key={week}>
              {cells.slice(week * 7, week * 7 + 7).map((date, i) => {
                if (!date) return <td key={i} />
                const { profit, label } = dayResult(date)
                const day = Number(date.slice(8))
                const future = date > today
                const state = future ? 'none' : journalState(date)
                const compact =
                  profit === undefined || Math.abs(profit) < 10000
                    ? label
                    : (profit > 0 ? '+' : '-') + Math.round(Math.abs(profit) / 10000).toLocaleString('ko-KR') + '만'
                const content = (
                  <>
                    <span className="day-number">{day}</span>
                    {profit !== undefined ? (
                      <small className={profitClass(profit)}>
                        <span className="calendar-exact">{signedWon(profit)}</span>
                        <span className="calendar-compact">{compact}</span>
                      </small>
                    ) : (
                      !future && label !== '휴장일' && <small>{label}</small>
                    )}
                    {state !== 'none' && state !== 'error' && (
                      <span className="journal-marks" aria-hidden="true">
                        {state !== 'draft' && <span className="journal-mark saved" />}
                        {state !== 'saved' && <span className="journal-mark draft" />}
                      </span>
                    )}
                  </>
                )
                return (
                  <td key={i}>
                    {future ? (
                      <span className="calendar-day future">
                        {content}
                        <span className="visually-hidden"> 미래 날짜</span>
                      </span>
                    ) : (
                      <a
                        className={'calendar-day' + (date === today ? ' today' : '') + (restoreFocus && date === selected ? ' last-opened' : '')}
                        href={'#/journal/' + date}
                        tabIndex={date === stop ? 0 : -1}
                        aria-current={date === today ? 'date' : undefined}
                        aria-label={[dateTitle(date, false) + (date === today ? ' 오늘' : ''), '손익 ' + (profit === undefined ? label : signedWon(profit)), stateLabel[state], ...(restoreFocus && date === selected ? ['방금 본 날짜'] : [])].join(', ')}
                        onKeyDown={(event) => move(event, date)}
                        onFocus={() => setActive(date)}
                        onClick={(event) => {
                          if (!event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey) onOpen(date)
                        }}
                      >
                        {content}
                      </a>
                    )}
                  </td>
                )
              })}
            </tr>
          ))}
        </tbody>
      </table>
      <div className="calendar-legend">
        <span>
          <span className="calendar-exact">일별 손익 (원)은 실현손익에 보유 종목의 평가 변동을 더한 값입니다.</span>
          <span className="calendar-compact">일별 손익은 평가 변동을 포함합니다. 1만원 이상은 만원 단위로 반올림했습니다.</span>
        </span>
        <span className="legend-marks">
          <span>
            <span className="journal-mark saved" aria-hidden="true" /> 일지 있음
          </span>
          <span>
            <span className="journal-mark draft" aria-hidden="true" /> 작성 중
          </span>
          {restoreFocus && (
            <span>
              <span className="last-opened-key" aria-hidden="true" /> 방금 본 날
            </span>
          )}
        </span>
      </div>
      {failed && (
        <p role="alert">
          읽을 수 없는 일지가 있습니다. 해당 날짜를 열어 초기화할 수 있습니다.{' '}
          <button className="quiet" onClick={() => refresh((n) => n + 1)}>
            다시 조회
          </button>
        </p>
      )}
    </section>
  )
}
