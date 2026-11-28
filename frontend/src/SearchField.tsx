import { useId, useRef, useState } from 'react'

interface Props {
  value: string
  onSearch: (value: string) => void
  label?: string
  placeholder?: string
}

export function SearchField({ value, onSearch, label = '종목 검색', placeholder = '종목명 또는 코드' }: Props) {
  const id = useId()
  const [composition, setComposition] = useState<string | null>(null)
  const composing = useRef(false)
  const input = useRef<HTMLInputElement>(null)
  const displayed = composition ?? value
  function clear() {
    composing.current = false
    setComposition(null)
    onSearch('')
    input.current?.focus()
  }
  return <div>
    <label htmlFor={id}>{label}</label>
    <div className="search-field">
      <svg aria-hidden="true" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8">
        <circle cx="10" cy="10" r="6.8"/><path d="m15.2 15.2 5.5 5.5"/>
      </svg>
      <input ref={input} type="search" id={id} value={displayed} placeholder={placeholder} autoComplete="off"
        onCompositionStart={event => { composing.current = true; setComposition(event.currentTarget.value) }}
        onCompositionEnd={event => { composing.current = false; setComposition(null); onSearch(event.currentTarget.value) }}
        onChange={event => composing.current ? setComposition(event.target.value) : onSearch(event.target.value)}
        onKeyDown={event => { if (event.key === 'Enter' && (composing.current || event.nativeEvent.isComposing || event.nativeEvent.keyCode === 229)) event.preventDefault() }} />
      {displayed && <button type="button" className="clear-search" aria-label="검색어 지우기" onClick={clear}>×</button>}
    </div>
  </div>
}
