import { useState } from 'react'
import { portfolioFor } from '../portfolioData'
import { won } from '../orders'
type Save = (changes: Record<string, string>) => boolean

export function LimitEditor({
  korea,
  values,
  onSave,
}: {
  korea: boolean
  values: Record<string, string>
  onSave: Save
}) {
  const prefix = korea ? 'korea' : 'kiwoom'
  const budget = values[prefix + 'Budget']
  const [mode, setMode] = useState(budget.startsWith('비율') ? '비율' : '정액')
  const [amount, setAmount] = useState(budget.replace(/[^0-9.]/g, ''))
  const [limit, setLimit] = useState(values[prefix + 'OrderLimit'].replace(/\D/g, ''))
  const [error, setError] = useState('')
  return (
    <form
      className="work-form"
      onSubmit={(event) => {
        event.preventDefault()
        const eligible =
          mode === '정액'
            ? Number(amount)
            : Math.floor((portfolioFor(korea ? '한국투자증권' : '키움증권').total * Number(amount)) / 100)
        if (Number(limit) > eligible) {
          setError('1회 주문 한도는 운용 한도 이하여야 합니다.')
          return
        }
        if (
          onSave({
            [prefix + 'Budget']: mode + ' ' + (mode === '정액' ? won(Number(amount)) : amount + '%'),
            [prefix + 'OrderLimit']: won(Number(limit)),
          })
        )
          location.hash = korea ? '/settings2' : '/settings'
      }}
    >
      <label>
        운용 방식
        <select
          value={mode}
          onChange={(e) => {
            setMode(e.target.value)
            setAmount('')
            setError('')
          }}
        >
          <option>정액</option>
          <option>비율</option>
        </select>
      </label>
      <label>
        {mode === '정액' ? '운용 금액 (원)' : '운용 비율 (%)'}
        <input
          type="number"
          min={mode === '정액' ? 1 : 0.01}
          step={mode === '정액' ? 1 : 0.01}
          max={mode === '비율' ? 100 : undefined}
          required
          value={amount}
          onChange={(e) => setAmount(e.target.value)}
        />
      </label>
      <label>
        1회 주문 한도 (원)
        <input type="number" min="1" required value={limit} onChange={(e) => setLimit(e.target.value)} />
      </label>
      {error && <p role="alert">{error}</p>}
      <div className="work-actions">
        <button className="primary">한도 저장</button>
        <a href={korea ? '#/settings2' : '#/settings'}>취소</a>
      </div>
    </form>
  )
}
export function GoalEditor({ value, onSave }: { value: string; onSave: Save }) {
  const [target, setTarget] = useState(value)
  return (
    <form
      className="work-inline"
      onSubmit={(e) => {
        e.preventDefault()
        onSave({ weeklyGoal: Number(target).toFixed(2) })
      }}
    >
      <label>
        주간 목표 (%)
        <input
          type="number"
          step=".01"
          min=".01"
          max="100"
          required
          value={target}
          onChange={(e) => setTarget(e.target.value)}
        />
      </label>
      <button>목표 저장</button>
    </form>
  )
}
export const watchUniverse = portfolioFor('').holdings
export function WatchEditor({ codes, onSave }: { codes: string[]; onSave: Save }) {
  const [choice, setChoice] = useState(watchUniverse[0].code)
  const included = codes.includes(choice)
  return (
    <form
      className="work-inline"
      onSubmit={(e) => {
        e.preventDefault()
        onSave({ watchCodes: (included ? codes.filter((c) => c !== choice) : [...codes, choice]).join(',') })
      }}
    >
      <label>
        관심종목 관리
        <select value={choice} onChange={(e) => setChoice(e.target.value)}>
          {watchUniverse.map((s) => (
            <option key={s.code} value={s.code}>
              {s.name}
            </option>
          ))}
        </select>
      </label>
      <button>{included ? '관심종목에서 삭제' : '관심종목에 추가'}</button>
    </form>
  )
}
