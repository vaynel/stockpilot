import type { MouseEvent, ReactNode } from 'react'
import type { Side } from './model'

export function SideMark({ side }: { side: Side }) {
  return <span className={side === '매수' ? 'buy' : 'sell'}>{side === '매수' ? '▲ 매수' : '▼ 매도'}</span>
}
export function Badge({ tone, children }: { tone: 'ok' | 'bad' | 'none'; children: ReactNode }) {
  return <span className={'badge ' + tone}>{children}</span>
}
export const signClass = (text: string) => (text.startsWith('+') ? 'buy' : /^[−-]/.test(text) ? 'sell' : '')

export interface Column {
  label: string
  numeric?: boolean
}
export interface Row {
  key: string
  cells: ReactNode[]
  // A row with one destination can be clicked anywhere. The same link is also in a cell for the keyboard.
  href?: string
  tone?: 'saved' | 'diff'
}
// On a narrow container each row becomes a labelled block, so no column is left off screen.
export function DataTable({ label, columns, rows }: { label: string; columns: Column[]; rows: Row[] }) {
  function open(event: MouseEvent, href: string) {
    if ((event.target as HTMLElement).closest('a, button, input, select')) return
    if (getSelection()?.toString()) return
    location.hash = href.slice(1)
  }
  return (
    <div className="data-table-wrap">
      <table className="data-table" role="table" aria-label={label}>
        <thead role="rowgroup">
          <tr role="row">
            {columns.map((c) => (
              <th scope="col" role="columnheader" key={c.label} className={c.numeric ? 'numeric' : undefined}>
                {c.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody role="rowgroup">
          {rows.map((row) => (
            <tr
              role="row"
              key={row.key}
              className={[row.href ? 'row-link' : '', row.tone ? 'row-' + row.tone : ''].join(' ').trim() || undefined}
              onClick={row.href ? (event) => open(event, row.href!) : undefined}
            >
              {row.cells.map((cell, i) => (
                <td role="cell" key={i} data-label={columns[i].label} className={columns[i].numeric ? 'numeric' : undefined}>
                  <span className="cell">{cell}</span>
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
