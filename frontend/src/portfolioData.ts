import { sampleDate, won } from './orders'
import type { QueryConditions } from './QueryBar'

export const portfolioDefaults: QueryConditions = {
  start: '2026-10-30',
  end: sampleDate,
  account: '',
  source: '',
}
export const balances = [
  { account: '키움증권', suffix: '4821', cash: 2_400_000 },
  { account: '한국투자증권', suffix: '1907', cash: 1_026_000 },
]
interface Lot {
  account: string
  quantity: number
  averageCost: number
}
interface Stock {
  name: string
  code: string
  market: string
  lots: Lot[]
  closes: number[]
}

// Example end-of-day valuations for constant positions over these trading sessions.
const dates = [
  '2026-10-30',
  ...[
    '02',
    '03',
    '04',
    '05',
    '06',
    '09',
    '10',
    '11',
    '12',
    '13',
    '16',
    '17',
    '18',
    '19',
    '20',
    '23',
    '24',
    '25',
    '26',
    '27',
  ].map((day) => '2026-11-' + day),
]
const stocks: Stock[] = [
  {
    name: '삼성전자',
    code: '005930',
    market: 'KOSPI',
    lots: [
      { account: '키움증권', quantity: 24, averageCost: 81500 },
      { account: '한국투자증권', quantity: 16, averageCost: 82750 },
    ],
    closes: [
      81300, 81550, 81450, 81800, 81700, 82100, 82200, 81900, 82150, 82500, 82300, 82800, 83000, 82850, 83300,
      83700, 83450, 84000, 83800, 84200, 84500,
    ],
  },
  {
    name: 'SK하이닉스',
    code: '000660',
    market: 'KOSPI',
    lots: [{ account: '키움증권', quantity: 8, averageCost: 234000 }],
    closes: [
      230000, 231000, 229500, 230500, 232500, 232000, 233000, 232000, 234500, 236000, 235500, 237000, 238000,
      237500, 239000, 240000, 239000, 241000, 242000, 243000, 245000,
    ],
  },
  {
    name: '현대차',
    code: '005380',
    market: 'KOSPI',
    lots: [
      { account: '키움증권', quantity: 5, averageCost: 221000 },
      { account: '한국투자증권', quantity: 3, averageCost: 222000 },
    ],
    closes: [
      226000, 225500, 224000, 223500, 224500, 222500, 223000, 222000, 221500, 223000, 222000, 221000, 220500,
      222000, 220000, 221500, 220500, 219000, 220000, 219500, 218000,
    ],
  },
  {
    name: 'NAVER',
    code: '035420',
    market: 'KOSPI',
    lots: [{ account: '한국투자증권', quantity: 5, averageCost: 202000 }],
    closes: [
      200000, 201500, 201000, 203000, 202000, 203500, 203000, 204000, 203500, 202000, 201000, 202500, 202000,
      201500, 202500, 203000, 202000, 203000, 202500, 201500, 202000,
    ],
  },
  {
    name: 'KT&G',
    code: '033780',
    market: 'KOSPI',
    lots: [{ account: '키움증권', quantity: 8, averageCost: 106500 }],
    closes: [
      105000, 106000, 105500, 106500, 107000, 107500, 107000, 106500, 107500, 108000, 107500, 108500, 108000,
      107500, 108000, 108500, 109000, 108500, 109500, 109000, 110000,
    ],
  },
]

export function sampleCloses(code: string) {
  const stock = stocks.find(s => s.code === code)
  return stock ? stock.closes.map((price, i) => ({ date: dates[i], price })) : []
}

export function portfolioFor(account: string) {
  const holdings = stocks
    .flatMap((stock) => {
      const lots = stock.lots.filter((lot) => !account || lot.account === account)
      if (!lots.length) return []
      const quantity = lots.reduce((sum, lot) => sum + lot.quantity, 0)
      const cost = lots.reduce((sum, lot) => sum + lot.quantity * lot.averageCost, 0)
      const price = stock.closes[stock.closes.length - 1]
      const value = price * quantity
      return [
        {
          ...stock,
          lots,
          price,
          quantity,
          cost,
          value,
          profit: value - cost,
          trend: dates.map((date, i) => ({ date, profit: stock.closes[i] * quantity - cost })),
        },
      ]
    })
    .sort((a, b) => b.value - a.value)
  const equity = holdings.reduce((sum, stock) => sum + stock.value, 0)
  const cash = balances.filter((b) => !account || b.account === account).reduce((sum, b) => sum + b.cash, 0)
  return { holdings, equity, cash, total: equity + cash }
}
export type Holding = ReturnType<typeof portfolioFor>['holdings'][number]
export const signedWon = (n: number) => (n > 0 ? '+' : '') + won(n)
export const profitClass = (n: number) => (n > 0 ? 'buy' : n < 0 ? 'sell' : '')
