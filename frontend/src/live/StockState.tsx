import { Badge } from '../strategy/Table'

export interface TradingState {
  trading_status?: 'normal' | 'halted' | 'delisted'
  is_managed?: boolean
  caution?: string | null
}

// Every state of a stock that limits trading, most serious first.
export function tradingStates(s: TradingState) {
  const found: { text: string; tone: 'bad' | 'none' }[] = []
  if (s.trading_status === 'delisted') found.push({ text: '상장폐지', tone: 'bad' })
  if (s.trading_status === 'halted') found.push({ text: '거래정지', tone: 'bad' })
  if (s.is_managed) found.push({ text: '관리종목', tone: 'none' })
  if (s.caution) found.push({ text: s.caution, tone: s.caution === '정리매매' ? 'bad' : 'none' })
  return found
}

// A table row stays on one line, so it shows the most serious state only. The detail screen passes all to show each.
export function StockState({ stock, all = false }: { stock: TradingState; all?: boolean }) {
  const states = tradingStates(stock)
  return (
    <>
      {(all ? states : states.slice(0, 1)).map((s) => (
        <Badge key={s.text} tone={s.tone}>
          {s.text}
        </Badge>
      ))}
    </>
  )
}
