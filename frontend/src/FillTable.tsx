import { usePagination } from './Pagination'
import { useRef } from 'react'
import type { MouseEvent } from 'react'
import { Stamp } from './strategy/Table'
import { won, type Fill } from './orders'

export function TradeSide({ side }: Pick<Fill, 'side'>) {
  const buy = side === '매수'
  return (
    <span className={'trade-side ' + (buy ? 'trade-side-buy' : 'trade-side-sell')}>
      <span className="trade-arrow" aria-hidden="true">
        {buy ? '▲' : '▼'}
      </span>
      <span className={buy ? 'buy' : 'sell'}>{side}</span>
    </span>
  )
}

// A row opens its order, or in the journal selects the fill to review. Narrow containers stack each row.
export function FillTable({
  rows,
  label = '체결 내역',
  onOpen,
  review,
  chart,
  href = (fill) => '#/orders/' + fill.id,
}: {
  rows: Fill[]
  label?: string
  review?: { selected: string; onSelect: (fill: Fill) => void; noted: (fill: Fill) => boolean }
  // In the real journal a stock opens its chart of the day: which stock is shown, and how to show another.
  chart?: { selected: string; onSelect: (fill: Fill) => void }
  onOpen?: (event: MouseEvent<HTMLAnchorElement>, fill: Fill) => void
  // Address of an order detail. The caller adds where the detail returns to.
  href?: (fill: Fill) => string
}) {
  const columns: [string, string?][] = review
    ? [['체결 일시'], ['종목', 'title'], ['출처', 'col-detail'], ['매매 구분'], ['체결 금액', 'numeric']]
    : [['체결 일시'], ['종목', 'title'], ['계좌', 'col-detail'], ['출처', 'col-detail'], ['매매 구분'], ['수량', 'numeric'], ['체결 금액', 'numeric']]
  const { pageRows, pager } = usePagination(rows, row => row.id, label)
  const wrap = useRef<HTMLDivElement>(null)
  function activate(event: MouseEvent<HTMLTableRowElement>, fill: Fill) {
    if ((event.target as HTMLElement).closest('a, button')) return
    if (getSelection()?.toString()) return
    if (review) return review.onSelect(fill)
    if (chart) return chart.onSelect(fill)
    if (getComputedStyle(event.currentTarget).display !== 'table-row') return
    const link = event.currentTarget.querySelector('a')
    if (event.ctrlKey || event.metaKey) window.open(link?.href, '_blank', 'noopener')
    else link?.click()
  }
  if (!rows.length) return null
  return (
    <>
      <div ref={wrap} className={'data-table-wrap fill-table grid' + (review ? ' compact' : '')}>
        <table className="data-table" role="table" aria-label={label}>
          <thead role="rowgroup">
            <tr role="row">
              {columns.map(([name, kind]) => (
                <th scope="col" role="columnheader" key={name} className={kind}>
                  {name}
                </th>
              ))}
            </tr>
          </thead>
          <tbody role="rowgroup">
            {pageRows.map((fill) => {
              const cells = [
                <Stamp date={fill.date} time={fill.time} />,
                review ? (
                  <>
                    <button type="button" className="stock-choice" aria-pressed={review.selected === fill.id} aria-label={fill.name + ' ' + fill.time + ' 복기'} onClick={() => review.onSelect(fill)}>
                      {fill.name}
                    </button>
                    {review.noted(fill) && <span className="badge none"> 메모 있음</span>}
                  </>
                ) : chart ? (
                  <button type="button" className="stock-choice" aria-pressed={chart.selected === fill.code} aria-label={fill.name + ' ' + fill.time.slice(0, 5) + ' 차트'} onClick={() => chart.onSelect(fill)}>
                    {fill.name}
                  </button>
                ) : (
                  <a className="text-link" href={href(fill)} id={onOpen ? fill.id : undefined} aria-label={fill.name + ' 체결 상세'} onClick={(event) => onOpen?.(event, fill)}>
                    {fill.name}
                  </a>
                ),
                ...(review ? [] : [fill.account]),
                fill.source,
                <TradeSide side={fill.side} />,
                ...(review ? [] : [fill.quantity + '주']),
                won(fill.amount),
              ]
              return (
                <tr role="row" key={fill.id} className={'row-link' + (review?.selected === fill.id || chart?.selected === fill.code ? ' review-selected' : '')} onClick={(event) => activate(event, fill)}>
                  {cells.map((cell, i) => (
                    <td role="cell" key={i} className={columns[i][1]}>
                      <span className="cell-label" aria-hidden="true">
                        {columns[i][0]}
                      </span>
                      <span className="cell">{cell}</span>
                    </td>
                  ))}
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      {pager}
    </>
  )
}
