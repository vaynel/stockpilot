import { profitClass, signedWon } from '../portfolioData'

// What trades earned in won, as the server adds it up: the sales so far and the shares still held.
export interface TradeProfit {
  total_krw: number | null
  return_pct: number | null
  realized_krw: number | null
  valuation_krw: number | null
  after_costs: boolean
  left_out_qty: number
}

export const signedWhole = (value: number) => signedWon(Math.round(Number(value)))

// The basis of the figure beside it: which part is sold, and whether fees and taxes are taken off.
export function moneyBasis(profit: TradeProfit) {
  const costs = profit.after_costs ? '수수료와 세금 뺀 값' : '수수료와 세금 빼기 전'
  const parts =
    profit.realized_krw === null ? '아직 보유 중인 평가손익'
    : profit.valuation_krw === null ? costs
    : '판 것 ' + signedWhole(profit.realized_krw) + ' (' + costs + '), 보유 중 ' + signedWhole(profit.valuation_krw)
  return [parts, profit.left_out_qty > 0 && '손익 기록이 없는 ' + profit.left_out_qty.toLocaleString('ko-KR') + '주는 제외'].filter(Boolean).join(', ')
}

// The first thing asked of a trade: did it make money, and how much.
export function TradeMoney({ profit }: { profit: TradeProfit }) {
  if (profit.total_krw === null) return <p className="trade-money"><span>이 매매의 손익</span> <strong>기록 없음</strong></p>
  return (
    <p className="trade-money">
      <span>이 매매의 손익</span>
      <strong className={profitClass(Math.round(profit.total_krw))}>
        {signedWhole(profit.total_krw)}
        {profit.return_pct !== null && <small> {(profit.return_pct > 0 ? '+' : '') + profit.return_pct.toFixed(2)}%</small>}
      </strong>
      <span>{moneyBasis(profit)}</span>
    </p>
  )
}
