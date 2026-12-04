import { useId, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { DateRangeFields } from '../QueryBar'
import { todayKst } from './api'
import './price-period.css'

export type TradingPeriod = { start: string; end: string }

export function PricePeriod({ initial, onApply, children, onCancel }: { initial: TradingPeriod; onApply: (range: TradingPeriod) => void; children?: ReactNode; onCancel?: () => void }) {
  const [draft, setDraft] = useState(initial)
  const [error, setError] = useState('')
  const errorId = useId()
  const endRef = useRef<HTMLInputElement>(null)
  return <form className="price-period" aria-label="주가 조회 기간" onSubmit={event => {
    event.preventDefault()
    if (draft.start > draft.end) {
      setError('종료일을 시작일과 같거나 이후로 선택하세요.')
      endRef.current?.focus()
      return
    }
    setError('')
    onApply({ ...draft })
  }}>
    <DateRangeFields draft={draft} change={(field, value) => {
      setDraft(previous => ({ ...previous, [field]: value }))
      setError('')
    }} error={error} errorId={errorId} maxDate={todayKst()} endRef={endRef} />
    {children}
    {onCancel && <button type="button" onClick={onCancel}>취소</button>}
    <button type="submit" className="primary">조회</button>
    {error && <p className="field-error" id={errorId} role="alert">{error}</p>}
  </form>
}
