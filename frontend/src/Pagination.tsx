import { useState } from 'react'
import './pagination.css'

const pageSize = 10

export function usePagination<T>(rows: readonly T[], keyOf: (row: T, index: number) => string, label: string) {
  const keys = rows.map(keyOf)
  const [selection, setSelection] = useState({ label, keys, page: 1 })
  // Keep the current page when a cursor request appends rows. New filters and sort orders start on page one.
  const sameList = selection.label === label && selection.keys.length <= keys.length && selection.keys.every((key, i) => keys[i] === key)
  const pages = Math.max(1, Math.ceil(rows.length / pageSize))
  const page = sameList ? Math.min(selection.page, pages) : 1
  if (!sameList) setSelection({ label, keys, page })
  const offset = (page - 1) * pageSize
  const go = (next: number) => setSelection({ label, keys, page: next })
  const pager = rows.length >= pageSize && (
    <nav className="grid-pagination" aria-label={label + ' 페이지 이동'}>
      <span aria-live="polite">{offset + 1}–{Math.min(offset + pageSize, rows.length)} / {rows.length.toLocaleString('ko-KR')}건</span>
      <button type="button" aria-label="이전 페이지" disabled={page === 1} onClick={() => go(page - 1)}>이전</button>
      {pages > 1 ? <label>
        <select aria-label="페이지 선택" value={page} onChange={event => go(Number(event.target.value))}>
          {Array.from({ length: pages }, (_, i) => <option key={i + 1} value={i + 1}>{i + 1}</option>)}
        </select> / {pages}
      </label> : <span>1 / 1</span>}
      <button type="button" aria-label="다음 페이지" disabled={page === pages} onClick={() => go(page + 1)}>다음</button>
    </nav>
  )
  return { pageRows: rows.slice(offset, offset + pageSize), offset, pager }
}
