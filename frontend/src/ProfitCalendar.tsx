import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { sampleDate } from './orders'
import { profitClass, signedWon } from './portfolioData'
import { dayResult, hasContent, readJournal } from './journalData'
import dot from './assets/journal-dot.svg'

const weekdays = ['일', '월', '화', '수', '목', '금', '토']
export function ProfitCalendar({
  selected,
  restoreFocus,
  onOpen,
}: {
  selected: string
  restoreFocus: boolean
  onOpen: (date: string) => void
}) {
  const [month, setMonth] = useState(selected.slice(0, 7))
  const [, refresh] = useState(0)
  const selectedLink = useRef<HTMLAnchorElement>(null)
  useLayoutEffect(() => {
    if (restoreFocus) selectedLink.current?.focus()
  }, [restoreFocus])
  useEffect(() => {
    const change = () => refresh((n) => n + 1)
    window.addEventListener('storage', change)
    return () => window.removeEventListener('storage', change)
  }, [])
  const first = new Date(month + '-01T00:00:00Z')
  const year = first.getUTCFullYear(),
    index = first.getUTCMonth()
  function shift(delta: number) {
    const next = new Date(Date.UTC(year, index + delta, 1))
    setMonth(next.toISOString().slice(0, 7))
  }
  const days = new Date(Date.UTC(year, index + 1, 0)).getUTCDate()
  let readFailed = false
  const cells = Array.from({ length: days }, (_, i) => {
    const date = month + '-' + String(i + 1).padStart(2, '0')
    const { profit, label } = dayResult(date)
    const future = date > sampleDate
    let marked = false
    try {
      marked = hasContent(readJournal(date).saved)
    } catch {
      readFailed = true
    }
    const content = (
      <>
        <span className="day-number">
          {i + 1}
          {marked && <img src={dot} alt="" />}
        </span>
        {profit !== undefined ? (
          <small className={profitClass(profit)}>
            <span className="calendar-exact">{signedWon(profit)}</span>
            <span className="calendar-compact">
              {Math.abs(profit) < 10000
                ? signedWon(profit)
                : (profit > 0 ? '+' : '-') +
                  Math.round(Math.abs(profit) / 10000).toLocaleString('ko-KR') +
                  '만'}
            </span>
          </small>
        ) : (
          !future && label !== '휴장일' && <small>미집계</small>
        )}
      </>
    )
    return future ? (
      <span key={date} className="calendar-day future" aria-label={date + ' 미래 날짜'}>
        {content}
      </span>
    ) : (
      <a
        key={date}
        className="calendar-day"
        href={'#/journal/' + date}
        ref={date === selected ? selectedLink : undefined}
        title={date + ' 손익 ' + label}
        aria-current={date === selected ? 'date' : undefined}
        aria-label={[date, label, marked ? '일지 있음' : '일지 작성'].join(', ')}
        onClick={(event) => {
          if (!event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey) onOpen(date)
        }}
      >
        {content}
      </a>
    )
  })
  return (
    <section className="card calendar-card" aria-label="월별 수익 캘린더">
      <div className="section-head">
        <h2>월별 수익 캘린더</h2>
        <div className="month-nav">
          <button type="button" className="quiet" aria-label="이전 달" onClick={() => shift(-1)}>
            ‹
          </button>
          <span aria-live="polite">
            {year}년 {index + 1}월
          </span>
          <button
            type="button"
            className="quiet"
            aria-label="다음 달"
            disabled={month >= sampleDate.slice(0, 7)}
            onClick={() => shift(1)}
          >
            ›
          </button>
        </div>
      </div>
      <div className="calendar-grid">
        {weekdays.map((day) => (
          <small className="weekday" key={day}>
            {day}
          </small>
        ))}
        {Array.from({ length: first.getUTCDay() }, (_, i) => (
          <span key={'blank' + i} />
        ))}
        {cells}
      </div>
      <div className="calendar-legend">
        <span className="calendar-exact">일별 손익 (원)</span>
        <span className="calendar-compact">1만원 이상은 만원 단위 반올림</span>
        <span>
          <img src={dot} alt="" /> 일지 있음
        </span>
      </div>
      {readFailed && (
        <p role="alert">
          저장된 일지 표시를 불러올 수 없습니다.{' '}
          <button className="quiet" onClick={() => refresh((n) => n + 1)}>
            다시 조회
          </button>
        </p>
      )}
    </section>
  )
}
