import type { MouseEvent } from 'react'
import { won, type Fill } from './orders'

export function TradeSide({ side }: Pick<Fill, 'side'>) {
  return (
    <span className={side === '매수' ? 'buy' : 'sell'}>
      <span aria-hidden="true">{side === '매수' ? '▲' : '▼'}</span> {side}
    </span>
  )
}

export function FillTable({
  rows,
  label = '체결 내역',
  onOpen,
  review,
}: {
  rows: Fill[]
  label?: string
  review?: { selected: string; onSelect: (fill: Fill) => void }
  onOpen?: (event: MouseEvent<HTMLAnchorElement>, fill: Fill) => void
}) {
  const columns = review
    ? ['체결 일시', '종목', '출처', '방향', '체결 금액']
    : ['체결 일시', '종목', '계좌', '출처', '방향', '수량', '체결 금액']
  return (
    <div className="scroll">
      <table aria-label={label}>
        <thead>
          <tr>
            {columns.map((column) => (
              <th scope="col" key={column}>
                {column}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((fill) => (
            <tr
              key={fill.id}
              className={review?.selected === fill.id ? 'review-selected' : undefined}
              onClick={review ? () => review.onSelect(fill) : undefined}
            >
              <td>
                {fill.date.replaceAll('-', '.')} {fill.time}
              </td>
              <td>
                {review ? (
                  <button
                    type="button"
                    className="quiet stock-choice"
                    aria-pressed={review.selected === fill.id}
                    aria-label={fill.name + ' ' + fill.time + ' 복기'}
                  >
                    {fill.name}
                  </button>
                ) : (
                  <a
                    href={'#/orders/' + fill.id}
                    id={onOpen ? fill.id : undefined}
                    aria-label={fill.name + ' 체결 상세'}
                    onClick={(event) => onOpen?.(event, fill)}
                  >
                    {fill.name}
                  </a>
                )}
              </td>
              {!review && <td>{fill.account}</td>}
              <td>{fill.source}</td>
              <td>
                <TradeSide side={fill.side} />
              </td>
              {!review && <td>{fill.quantity}주</td>}
              <td>{won(fill.amount)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
