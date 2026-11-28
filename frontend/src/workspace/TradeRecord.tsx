import { useState } from 'react'
import { fills, sampleDate, won } from '../orders'
import { TradeSide } from '../FillTable'
import { readJournal, saveTradeNote } from '../journalData'

export function TradeRecord({ date = sampleDate }: { date?: string }) {
  const direct = fills.filter((fill) => fill.date === date && fill.source === '직접')
  const [id, setId] = useState(direct[0]?.id ?? '')
  const fill = direct.find((row) => row.id === id)
  function loadNote(code?: string) {
    try {
      if (!code) return ''
      const record = readJournal(date)
      return (record.draft ?? record.saved).notes[code] ?? ''
    } catch {
      return ''
    }
  }
  const [note, setNote] = useState(() => loadNote(fill?.code))
  const [error, setError] = useState('')
  return (
    <div className="work-panels">
      <section className="card">
        <h2>기록할 거래</h2>
        <dl className="work-facts">
          <div>
            <dt>거래일</dt>
            <dd>{date.replaceAll('-', '.')}</dd>
          </div>
          {fill && (
            <>
              <div>
                <dt>계좌</dt>
                <dd>{fill.account}</dd>
              </div>
              <div>
                <dt>방향</dt>
                <dd>
                  <TradeSide side={fill.side} />
                </dd>
              </div>
            </>
          )}
        </dl>
        <label>
          직접 체결
          <select
            value={id}
            onChange={(e) => {
              setId(e.target.value)
              setNote(loadNote(direct.find((row) => row.id === e.target.value)?.code))
            }}
            disabled={!fill}
          >
            {direct.map((row) => (
              <option key={row.id} value={row.id}>
                {row.name} {row.time}
              </option>
            ))}
            {!fill && <option>체결 없음</option>}
          </select>
        </label>
      </section>
      <section className="card">
        <h2>직접 체결 복기</h2>
        {fill ? (
          <form
            className="work-form"
            onSubmit={(e) => {
              e.preventDefault()
              try {
                saveTradeNote(date, fill.code, note)
                location.hash = '/added'
              } catch {
                setError('저장하지 못했습니다. 입력 내용을 확인하고 다시 시도하세요.')
              }
            }}
          >
            <strong className="amount">{won(fill.amount)}</strong>
            <small>
              {won(fill.amount / fill.quantity)} × {fill.quantity}주
            </small>
            <label>
              종목 메모
              <textarea required rows={4} value={note} onChange={(e) => setNote(e.target.value)} />
            </label>
            <div className="work-actions">
              <button className="primary" disabled={!note.trim()}>
                기록 저장
              </button>
              <a href={'#/journal/' + date}>일지로</a>
            </div>
            {error && <p role="alert">{error}</p>}
          </form>
        ) : (
          <p>
            이 날짜에 기록할 직접 체결이 없습니다. <a href={'#/journal/' + date}>하루 총평 작성</a>
          </p>
        )}
      </section>
    </div>
  )
}
