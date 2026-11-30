import { useEffect, useState } from 'react'

// The search bar of a list with one condition: the label above the field, and the search button at the right end.
// The condition applies when the button is pressed, like the search bar of the order history.
export function FilterBar({ title, label, value, options, onApply }: { title: string; label: string; value: string; options: [string, string][]; onApply: (value: string) => void }) {
  const [draft, setDraft] = useState(value)
  useEffect(() => setDraft(value), [value])
  return (
    <form
      className="filterbar one-filter"
      aria-label={title}
      onSubmit={(event) => {
        event.preventDefault()
        onApply(draft)
      }}
    >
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
      <p className="query-hint" role="status">
        {draft !== value ? '조회를 누르면 반영됩니다.' : ''}
      </p>
      <button type="submit" className="primary">
        조회
      </button>
    </form>
  )
}
