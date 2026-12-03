import { usePagination } from '../Pagination'
import { useLayoutEffect, useRef, useState } from 'react'
import type { MouseEvent, ReactNode, RefObject } from 'react'
import type { Side } from './model'

export function SideMark({ side }: { side: Side }) {
  return <span className={side === '매수' ? 'buy' : 'sell'}>{side === '매수' ? '▲ 매수' : '▼ 매도'}</span>
}
export function Badge({ tone, children }: { tone: 'ok' | 'bad' | 'none'; children: ReactNode }) {
  return <span className={'badge ' + tone}>{children}</span>
}
// A value that does not exist for this row. A stacked row keeps it for screen readers and drops it from view.
export const none = <span className="muted empty-value">없음</span>
// A date and time such as 2026-11-27 and 14:52:16. A stacked row drops the year to fit half a line.
export function Stamp({ date, time }: { date: string; time: string }) {
  return (
    <span className="stamp">
      <span>
        <span className="year">{date.slice(0, 4)}.</span>
        {date.slice(5).replace('-', '.')}
      </span>{' '}
      <span>
        {time.slice(0, 5)}
        <span className="seconds">{time.slice(5)}</span>
      </span>
    </span>
  )
}
export const signClass = (text: string) => (text.startsWith('+') ? 'buy' : /^[−-]/.test(text) ? 'sell' : '')

export interface Column {
  label: string
  numeric?: boolean
  // The action column sits at the right edge of the table.
  end?: boolean
  // A long value takes a whole line of a stacked row.
  wide?: boolean
  // In a grid table, a phone shows the columns without this mark and the detail screen shows the rest.
  detail?: boolean
}
export interface Row {
  key: string
  cells: ReactNode[]
  // A row with one destination can be clicked anywhere. The same link is also in a cell for the keyboard.
  href?: string
  tone?: 'saved' | 'diff'
}
// True while the table is wider than a narrow container. The table then shows each row as a block.
// A wide container keeps the table and scrolls sideways, so a list stays one line per record on a desktop.
const narrow = 720
export function useStacked(wrap: RefObject<HTMLDivElement | null>) {
  const [stacked, setStacked] = useState(false)
  const needed = useRef(0)
  useLayoutEffect(() => {
    const el = wrap.current
    if (!el) return
    const measure = () => {
      if (!el.clientWidth) return
      if (!el.classList.contains('stacked')) {
        if (el.clientWidth < narrow && el.scrollWidth > el.clientWidth + 1) {
          needed.current = el.scrollWidth
          setStacked(true)
        }
      } else if (el.clientWidth >= needed.current || el.clientWidth >= narrow) setStacked(false)
    }
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(el)
    return () => observer.disconnect()
  })
  return stacked
}
// On a narrow container each row becomes a block: the `title` column first, then one labelled line per value.
// `grid` keeps one line per record on a phone: records that are compared row by row, such as fills and holdings.
export function DataTable({ label, columns, rows, title = 0, compact, grid }: { label: string; columns: Column[]; rows: Row[]; title?: number; compact?: boolean; grid?: boolean }) {
  function open(event: MouseEvent<HTMLTableRowElement>, href: string) {
    if ((event.target as HTMLElement).closest('a, button, input, select, label')) return
    if (getSelection()?.toString()) return
    // A stacked block is tall and easy to hit while scrolling, so only its link navigates.
    if (getComputedStyle(event.currentTarget).display !== 'table-row') return
    if (event.metaKey || event.ctrlKey) window.open(href, '_blank', 'noopener')
    else location.hash = href.slice(1)
  }
  const { pageRows, pager } = usePagination(rows, row => row.key, label)
  const wrap = useRef<HTMLDivElement>(null)
  const stacked = useStacked(wrap) && !grid
  const cellClass = (i: number) =>
    [columns[i].numeric ? 'numeric' : '', columns[i].end ? 'end' : '', columns[i].wide ? 'wide' : '', columns[i].detail ? 'col-detail' : '', i === title ? 'title' : ''].join(' ').trim() || undefined
  return (
    <>
      <div ref={wrap} className={'data-table-wrap' + (compact ? ' compact' : '') + (grid ? ' grid' : '') + (stacked ? ' stacked' : '')}>
        <table className="data-table" role="table" aria-label={label}>
          <thead role="rowgroup">
            <tr role="row">
              {columns.map((c, i) => (
                <th scope="col" role="columnheader" key={c.label} className={cellClass(i)}>
                  {c.label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody role="rowgroup">
            {pageRows.map((row) => (
              <tr
                role="row"
                key={row.key}
                className={[row.href ? 'row-link' : '', row.tone ? 'row-' + row.tone : ''].join(' ').trim() || undefined}
                onClick={row.href ? (event) => open(event, row.href!) : undefined}
              >
                {row.cells.map((cell, i) => (
                  <td role="cell" key={i} className={cellClass(i)}>
                    <span className="cell-label" aria-hidden="true">
                      {columns[i].label}
                    </span>
                    <span className="cell">{cell}</span>
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {pager}
    </>
  )
}
