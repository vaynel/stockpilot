import { useEffect, useState } from 'react'
import type { ReactNode } from 'react'

// The search bar of a list with one condition: the label above the field, and the search button at the right end.
// The condition applies when the button is pressed, like the search bar of the order history.
// A list that is searched by words puts its SearchField first. The words narrow the list as they are typed, as in the order history.
export function FilterBar({ title, label, value, options, search, onApply }: { title: string; label: string; value: string; options: [string, string][]; search?: ReactNode; onApply: (value: string) => void }) {
  const [draft, setDraft] = useState(value)
  useEffect(() => setDraft(value), [value])
  return (
    <form
      className="filter-form"
      aria-label={title}
      onSubmit={(event) => {
        event.preventDefault()
        onApply(draft)
      }}
    >
      <div className={'filterbar one-filter' + (search ? ' with-search' : '')}>
        {search}
        <label>
          {label}
          <select value={draft} onChange={(event) => setDraft(event.target.value)}>
            {options.map(([key, name]) => (
              <option key={key} value={key}>
                {name}
              </option>
            ))}
          </select>
        </label>
        <button type="submit" className="primary">
          조회
        </button>
      </div>
      <p className="query-hint" role="status">
        {draft !== value ? '조회를 누르면 반영됩니다.' : ''}
      </p>
    </form>
  )
}
