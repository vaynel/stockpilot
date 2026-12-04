import { Fragment, useLayoutEffect, useRef, useState } from 'react'
import './pagination.css'

const pageSize = 10

function PageNumbers({ page, pages, go }: { page: number; pages: number; go: (n: number) => void }) {
  const rail = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    const strip = rail.current
    if (!strip) return
    function reveal() {
      const active = strip?.querySelector('[aria-current="page"]')
      if (!strip || !active) return
      const box = active.getBoundingClientRect()
      const bounds = strip.getBoundingClientRect()
      if (box.left < bounds.left || box.right > bounds.right)
        strip.scrollLeft += (box.left + box.right - bounds.left - bounds.right) / 2
    }
    reveal()
    const observer = new ResizeObserver(reveal)
    observer.observe(strip)
    return () => observer.disconnect()
  }, [page, pages])
  const count = pages <= 7 ? pages : 5
  const first = Math.max(1, Math.min(page - 2, pages - count + 1))
  const numbers = Array.from(new Set([1, ...Array.from({ length: count }, (_, i) => first + i), pages]))
  return <div className="pagination-numbers" ref={rail}>
    {numbers.map((n, i) => <Fragment key={n}>
      {i > 0 && n > numbers[i - 1] + 1 && <span aria-hidden="true">…</span>}
      <button type="button" className={page === n ? 'primary' : undefined} aria-label={n + '페이지'} aria-current={page === n ? 'page' : undefined} onClick={() => go(n)}>{n}</button>
    </Fragment>)}
  </div>
}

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
      <div className="pagination-controls">
        <button type="button" aria-label="이전 페이지" disabled={page === 1} onClick={() => go(page - 1)}>이전</button>
        <PageNumbers page={page} pages={pages} go={go} />
        <button type="button" aria-label="다음 페이지" disabled={page === pages} onClick={() => go(page + 1)}>다음</button>
      </div>
    </nav>
  )
  return { pageRows: rows.slice(offset, offset + pageSize), offset, pager }
}
