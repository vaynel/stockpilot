import type { ReactNode } from 'react'
import { won } from '../orders'
import { Badge, DataTable, none } from '../strategy/Table'
import { stamp } from './api'
import {
  ChartKey,
  StockDayChart,
  StockDayCompareChart,
  StockFinanceChart,
  StockMacdChart,
  StockPriceChart,
  StockRelativeChart,
  StockReturnBars,
  StockRsiChart,
  StockSupplyChart,
  koreanDay,
  shortDate,
  signedPct,
} from './ReportCharts'
import type { CloudPoint, StockPricePoint } from './ReportCharts'
import { writerNames } from './Reports'
import type { ReportDetail, ReportSource } from './Reports'
import { StockState } from './StockState'
import type { TradingState } from './StockState'

type Returns = Record<'d1' | 'd5' | 'd20' | 'd60', number | null> & { d120?: number | null }

interface StockFiling {
  rcept_no: string
  date: string
  report_nm: string
  is_risk?: boolean
  risk_words?: string[]
  url: string
}

interface StockFacts {
  as_of: string
  stock: TradingState & { symbol: string; name: string; market: string | null }
  price: {
    as_of: string
    bars: number
    close_krw: number
    returns_pct: Returns
    averages?: Record<string, { value_krw: number; above: boolean; gap_pct: number } | null>
    volatility?: { daily_pct: number | null; atr_pct: number | null }
    range_52w?: { high_krw: number; low_krw: number; position_pct: number | null; from_high_pct: number | null; bars: number; complete: boolean }
    turnover?: { last_krw: number; avg20_krw: number | null; ratio: number | null }
    series: StockPricePoint[]
  } | null
  market: {
    index: string
    name: string
    index_returns_pct?: Partial<Returns>
    excess_pct?: Partial<Returns>
    series?: { date: string; stock: number; index: number }[]
  } | null
  technical?: {
    order?: 'rising' | 'falling' | 'mixed' | null
    cloud?: { position: 'above' | 'below' | 'inside'; top_krw: number; bottom_krw: number; gap_pct?: number | null; ahead: 'rising' | 'falling'; ahead_days: number; series: CloudPoint[] } | null
    rsi?: { value: number; high: number; low: number; zone: string; before5?: number | null; series: { date: string; value: number | null }[] } | null
    macd?: {
      value_krw: number
      signal_krw: number
      hist_krw?: number
      above: boolean
      cross?: { kind: 'golden' | 'dead'; days_ago: number } | null
      series: { date: string; macd: number | null; signal: number | null; hist: number | null }[]
    } | null
    levels?: { above: Level | null; below: Level | null }
  } | null
  intraday?: {
    date: string
    open_krw: number
    high_krw: number
    low_krw: number
    close_krw: number
    before_krw: number
    position_pct: number | null
    series: { time: string; close_krw: number }[]
    compare?: {
      market: { symbol: string; name: string } | null
      theme: { code: string; count: number } | null
      series: { time: string; stock: number; market: number | null; theme: number | null }[]
    } | null
  } | null
  day_supply?: {
    day: string
    source: 'kis_estimate' | 'kis_ranking'
    complete: boolean
    points: { at: string; foreign_qty: number; institution_qty: number }[]
    day_total: { foreign_qty: number; institution_qty: number } | null
    parts: Record<'institution_mkrw' | 'trust_mkrw' | 'insurance_mkrw' | 'bank_mkrw' | 'pension_mkrw' | 'corporate_mkrw' | 'state_mkrw', number> & { at: string } | null
  } | null
  finance?: {
    year: number
    basis: string
    revenue_growth_pct: number | null
    operating_growth_pct: number | null
    margin_pct: number | null
    roe_pct: number | null
    debt_ratio_pct: number | null
    value?: { market_cap_krw: number; per: number | null; pbr: number | null } | null
    years: { year: number; revenue_krw: number | null; operating_krw: number | null }[]
  } | null
  peers?: { theme: string; days: number; count: number; place: number; median_pct: number; rows: { symbol: string; name: string; return_pct: number; mine: boolean }[] } | null
  supply: {
    as_of: string
    days: number
    foreign: { d5_qty: number; d20_qty: number; streak_days: number }
    institution: { d5_qty: number; d20_qty: number; streak_days: number }
    rows: { date: string; foreign_qty: number; institution_qty: number }[]
  } | null
  themes: { count: number; rows: { theme_code: string; name: string; change_pct: number | null }[] } | null
  disclosures: { days: number; count: number; rows: StockFiling[]; risk: StockFiling[] } | null
  held: boolean
  holding: { qty: number; avg_price_krw: number; price_krw: number; value_krw: number; pnl_krw: number; return_pct: number | null; weight_pct: number | null } | null
  trades: { days: number; count: number; wins: number; losses: number; win_rate_pct: number | null; avg_return_pct: number | null; pnl_krw: number; rows: { date: string; return_pct: number | null; pnl_krw?: number }[] } | null
  strategy?: { name: string; version_no: number; passed: boolean; line_krw?: number | null; gap_pct?: number | null }[] | null
  past?: { report_id: string; date: string; met: number; missed: number } | null
}

interface StockBody {
  conclusion: string
  summary?: string[]
  signals?: { for: string[]; against: string[] }
  chapters?: Partial<Record<'price' | 'market' | 'supply' | 'themes' | 'disclosures' | 'holding' | 'trades' | 'news', string | null>>
  lines?: Partial<Record<'trend' | 'rsi' | 'macd' | 'intraday' | 'finance' | 'peers' | 'supply' | 'day_supply' | 'disclosures' | 'news' | 'strategy' | 'holding', string[]>>
  limits?: string[]
}

interface Check {
  check_id: string
  kind: 'close_above' | 'above_ma' | 'beats_index'
  label: string
  note: string | null
  due_on: string
  ma_days: number | null
  threshold_krw: number | null
  status: 'pending' | 'met' | 'missed' | 'void'
}

const results = { pending: ['none', '판정 전'], met: ['ok', '맞음'], missed: ['bad', '틀림'], void: ['none', '판정 못 함'] } as const
const brief = (c: Check, index: string) =>
  c.kind === 'above_ma'
    ? '종가가 ' + c.ma_days + '일선 위'
    : c.kind === 'close_above'
      ? '종가가 ' + won(Math.round(c.threshold_krw ?? 0)) + ' 위'
      : '수익률이 ' + index + '보다 높음'
const tone = (value: number | null | undefined) => (value ? (value > 0 ? 'buy' : 'sell') : undefined)

interface Level {
  name: string
  price_krw: number
  gap_pct: number
}
type Averages = Partial<Record<'ma5' | 'ma20' | 'ma60' | 'ma120', { value_krw: number; gap_pct: number; above: boolean } | null>>

// One row per indicator: what it is now and how it reads. A verdict longer than the row is cut and kept whole on hover.
function TechTable({ tech, averages }: { tech: NonNullable<StockFacts['technical']>; averages?: Averages | null }) {
  const verdict = (text: string) => <span title={text}>{text}</span>
  const orders = { rising: ['정배열', '오르는 추세'], falling: ['역배열', '내리는 추세'], mixed: ['엇갈림', '방향 없음'] } as const
  const rows: { key: string; cells: ReactNode[] }[] = []
  if (tech.order) rows.push({ key: 'order', cells: [<span title="5, 20, 60, 120일선의 순서">이동평균 배열</span>, orders[tech.order][0], verdict(orders[tech.order][1])] })
  // The 120-day line is read in the order above and as the nearest price: ten rows would bring a pager.
  for (const days of [20, 60] as const) {
    const line = averages?.[('ma' + days) as 'ma20']
    if (line) rows.push({ key: 'ma' + days, cells: [days + '일선', won(Math.round(line.value_krw)), verdict('종가 ' + Math.abs(line.gap_pct).toFixed(1) + '% ' + (line.above ? '위' : '아래'))] })
  }
  // An older report keeps only the cloud's series: the rows need its place and band.
  if (tech.cloud?.position && tech.cloud.top_krw != null) {
    const where = { above: '구름 위', below: '구름 아래', inside: '구름 안' }[tech.cloud.position]
    const gap = tech.cloud.position !== 'inside' && tech.cloud.gap_pct != null ? ' ' + Math.abs(tech.cloud.gap_pct).toFixed(1) + '%' : ''
    rows.push({ key: 'cloud', cells: ['일목 구름', won(Math.round(tech.cloud.bottom_krw)).replace('원', '') + '~' + won(Math.round(tech.cloud.top_krw)), verdict('종가 ' + where + gap)] })
    rows.push({ key: 'ahead', cells: [tech.cloud.ahead_days + '일 뒤 구름', tech.cloud.ahead === 'rising' ? '양운' : '음운', verdict(tech.cloud.ahead === 'rising' ? '오르는 구름' : '내리는 구름')] })
  }
  if (tech.rsi) {
    const zone = tech.rsi.value >= tech.rsi.high ? '과열' : tech.rsi.value <= tech.rsi.low ? '침체' : '중립'
    rows.push({ key: 'rsi', cells: ['RSI 14일', tech.rsi.value.toFixed(1), verdict(zone + (tech.rsi.before5 != null ? ', 5일 전 ' + tech.rsi.before5.toFixed(1) : ''))] })
  }
  if (tech.macd) {
    const hist = tech.macd.hist_krw ?? tech.macd.value_krw - tech.macd.signal_krw
    const cross = tech.macd.cross ? (tech.macd.cross.kind === 'golden' ? '골든크로스 ' : '데드크로스 ') + (tech.macd.cross.days_ago ? tech.macd.cross.days_ago + '일 전' : '오늘') : '시그널 ' + ((tech.macd.above ?? hist > 0) ? '위' : '아래')
    rows.push({ key: 'macd', cells: ['MACD 차이', <span className={tone(hist)}>{(hist > 0 ? '+' : '') + won(Math.round(hist))}</span>, verdict(cross)] })
  }
  for (const [key, label] of [['above', '바로 위 가격'], ['below', '바로 아래 가격']] as const) {
    const level = tech.levels?.[key]
    if (level) rows.push({ key, cells: [label, won(Math.round(level.price_krw)), verdict(level.name + ', ' + signedPct(level.gap_pct))] })
  }
  if (!rows.length) return null
  return (
    <div className="pr-block tech-table">
      <h3 className="pr-sub">기술 지표 요약</h3>
      <DataTable compact grid label="기술 지표 요약" columns={[{ label: '지표' }, { label: '현재', numeric: true }, { label: '판정' }]} rows={rows} />
    </div>
  )
}
const signedWon = (value: number) => (value > 0 ? '+' : value < 0 ? '−' : '') + won(Math.abs(Math.round(value)))
const signedQty = (value: number) => (value > 0 ? '+' : value < 0 ? '−' : '') + Math.abs(value).toLocaleString('ko-KR') + '주'
const signedMkrw = (value: number) => (value > 0 ? '+' : value < 0 ? '−' : '') + Math.abs(value).toLocaleString('ko-KR')
// The institutions' parts from the broker's intraday chart, in million won. Other corporations are not institutions and come last.
const partsLine = (p: NonNullable<NonNullable<StockFacts['day_supply']>['parts']>) =>
  '기관 세부(' + p.at.slice(0, 2) + ':' + p.at.slice(2) + ' 추정, 백만 원): ' +
  ([['투신', p.trust_mkrw], ['연기금 등', p.pension_mkrw], ['보험', p.insurance_mkrw], ['은행', p.bank_mkrw], ['국가', p.state_mkrw]] as const).map(([name, v]) => name + ' ' + signedMkrw(v)).join(', ') +
  '. 기타법인 ' + signedMkrw(p.corporate_mkrw) + '.'
const safe = (url: string) => (/^https?:\/\//.test(url) ? url : undefined)

function jumpTo(id: string) {
  document.getElementById(id)?.scrollIntoView({ behavior: 'smooth', block: 'start' })
}

function deriveSignals(f: StockFacts): { for: string[]; against: string[] } {
  const good: string[] = []
  const bad: string[] = []
  const ma20 = f.price?.averages?.ma20
  if (ma20) (ma20.above ? good : bad).push(ma20.above ? '20일선 위' : '20일선 아래')
  const ex20 = f.market?.excess_pct?.d20
  if (ex20 != null) (ex20 >= 0 ? good : bad).push((f.market?.name ?? '코스피') + ' 대비 ' + signedPct(ex20, 1, '%p'))
  if (f.supply) {
    for (const [who, side] of [
      ['외국인', f.supply.foreign],
      ['기관', f.supply.institution],
    ] as const) {
      if (side && Math.abs(side.streak_days) >= 3) {
        ;(side.streak_days > 0 ? good : bad).push(who + ' ' + Math.abs(side.streak_days) + '일 연속 ' + (side.streak_days > 0 ? '순매수' : '순매도'))
      }
    }
  }
  if (f.disclosures?.risk?.length) bad.unshift('위험 공시 ' + f.disclosures.risk.length + '건')
  return { for: good.slice(0, 4), against: bad.slice(0, 4) }
}

function StockSection({ id, no, name, badge, children }: { id: string; no: number; name: string; badge?: ReactNode; children: ReactNode }) {
  return (
    <section id={id} className="pr-section" aria-labelledby={id + '-title'}>
      <div className="pr-section-head">
        <h2 id={id + '-title'}>
          <span className="pr-sec-no">{no}.</span> {name}
        </h2>
        {badge}
      </div>
      {children}
    </section>
  )
}

function Prose({ lines }: { lines: (string | null | undefined)[] }) {
  const items = lines.filter((line): line is string => !!line && !!line.trim())
  if (!items.length) return null
  return (
    <div className="pr-prose">
      {items.map((line, i) => (
        <p key={i}>{line}</p>
      ))}
    </div>
  )
}

export function StockIndicators({ report }: { report: ReportDetail }) {
  const f = report.facts as unknown as StockFacts
  const body = (report.body ?? { conclusion: report.title }) as unknown as StockBody
  const checks = (report.checks ?? []) as unknown as Check[]
  const sources = (report.sources ?? []) as unknown as ReportSource[]
  const lines = body.lines ?? {}
  const chapters = body.chapters ?? {}
  const signals = body.signals ?? deriveSignals(f)
  const price = f.price
  const tech = f.technical ?? null
  const excess = f.market?.excess_pct
  const spans = ['d1', 'd5', 'd20', 'd60'] as const
  const states = [f.stock.trading_status && f.stock.trading_status !== 'normal', f.stock.is_managed, f.stock.caution].some(Boolean)
  const recentSources = [...sources].sort((a, b) => (b.date ?? '').localeCompare(a.date ?? '')).slice(0, 6)
  const closedTrades = (f.trades?.rows ?? []).filter((t): t is { date: string; return_pct: number; pnl_krw?: number } => t.return_pct !== null).slice(-6)
  const tableValues =
    price?.series.map((p, i) => ({
      ...p,
      rsi: tech?.rsi?.series[i - price.series.length + tech.rsi.series.length]?.value ?? null,
      macd: tech?.macd?.series[i - price.series.length + tech.macd.series.length]?.macd ?? null,
    })) ?? []

  const hasCloud = !!(tech?.cloud && price && tech.cloud.series.length > price.series.length)
  const hasMa60 = !hasCloud && !!price?.series.some((p) => p.ma60 != null)
  const summaryText = body.summary?.length ? body.summary.join(' ') : ''
  const trendProse = lines.trend?.length ? lines.trend : [chapters.price]
  const marketProse = [chapters.market]
  const supplyProse = lines.supply?.length ? lines.supply : [chapters.supply]
  const peersProse = lines.peers?.length ? lines.peers : [chapters.themes]
  const disclosureProse = [...(lines.disclosures ?? []), ...(lines.news ?? [])]
  const fallbackNewsProse = disclosureProse.length ? disclosureProse : [chapters.disclosures, chapters.news]
  const holdingProse = lines.holding?.length ? lines.holding : [chapters.holding, chapters.trades]
  const limits = body.limits ?? []

  const hasSupplyChart = !!(f.supply && f.supply.rows.length > 0)
  const hasPeersChart = !!(f.peers && f.peers.rows.length > 0)
  const hasRsi = !!tech?.rsi
  const hasMacd = !!tech?.macd
  const hasRelative = !!(f.market?.series && f.market.series.length > 1)
  const hasIntraday = !!(f.intraday && f.intraday.series.length > 1)
  const compare = hasIntraday && f.intraday!.compare && f.intraday!.compare.series.length > 1 ? f.intraday!.compare : null
  const daySupply = f.day_supply && f.day_supply.points.length > 0 ? f.day_supply : null
  const hasRiskFilings = !!(f.disclosures?.risk && f.disclosures.risk.length > 0)

  return (
    <article className="card pr-doc sr-doc">
      <header className="pr-doc-head" aria-labelledby="sr-conclusion">
        {states && (
          <p className="sr-states">
            <StockState stock={f.stock} all />
          </p>
        )}
        <h2 id="sr-conclusion" className="pr-conclusion stock-verdict">
          {String(body.conclusion ?? report.title)}
        </h2>
        {summaryText && <p className="pr-summary">{summaryText}</p>}

        <dl className="wk-kpi-strip">
          <div>
            <dt>기준일 종가</dt>
            <dd>{price ? won(Math.round(price.close_krw)) : '미확인'}</dd>
            <small>{price?.returns_pct.d1 != null ? '전일 대비 ' + signedPct(price.returns_pct.d1) : price ? koreanDay(price.as_of) : '일봉 없음'}</small>
          </div>
          <div>
            <dt>20일 수익률</dt>
            <dd className={tone(price?.returns_pct.d20)}>{price?.returns_pct.d20 != null ? signedPct(price.returns_pct.d20) : '미확인'}</dd>
            <small>{excess?.d20 != null ? (f.market?.name ?? '코스피') + ' 대비 ' + signedPct(excess.d20, 1, '%p') : '지수 비교 없음'}</small>
          </div>
          <div>
            <dt>52주 위치</dt>
            <dd>{price?.range_52w?.position_pct != null ? price.range_52w.position_pct.toFixed(1) + '%' : '미확인'}</dd>
            <small>{price?.range_52w?.from_high_pct != null ? '고점 대비 ' + signedPct(price.range_52w.from_high_pct) : '범위 미확인'}</small>
          </div>
          <div>
            <dt>외국인 5일 수급</dt>
            <dd className={tone(f.supply?.foreign?.d5_qty)}>{f.supply?.foreign?.d5_qty != null ? signedQty(f.supply.foreign.d5_qty) : '미확인'}</dd>
            <small>
              {f.supply?.foreign?.streak_days != null
                ? f.supply.foreign.streak_days !== 0
                  ? Math.abs(f.supply.foreign.streak_days) + '일 연속 ' + (f.supply.foreign.streak_days > 0 ? '순매수' : '순매도')
                  : '연속 흐름 없음'
                : '수급 기록 없음'}
            </small>
          </div>
          <div>
            <dt>내 보유</dt>
            <dd className={tone(f.holding?.return_pct)}>{f.holding ? f.holding.qty.toLocaleString('ko-KR') + '주' : '미보유'}</dd>
            <small>
              {f.holding
                ? (f.holding.return_pct != null ? signedPct(f.holding.return_pct) : '수익률 미확인') + (f.holding.weight_pct != null ? ', 비중 ' + f.holding.weight_pct.toFixed(1) + '%' : '')
                : f.trades
                  ? '최근 ' + f.trades.days + '일 청산 ' + (f.trades.count ?? f.trades.rows?.length ?? 0) + '건'
                  : '보유 및 거래 없음'}
            </small>
          </div>
        </dl>

        {(signals.for.length > 0 || signals.against.length > 0) && (
          <div className="sr-signals-grid">
            <div className="sr-signal-box sr-signal-for">
              <h3>받치는 것</h3>
              {signals.for.length ? (
                <ul>
                  {signals.for.map((s) => (
                    <li key={s}>{s}</li>
                  ))}
                </ul>
              ) : (
                <p className="muted">뚜렷한 상승 신호가 없습니다.</p>
              )}
            </div>
            <div className="sr-signal-box sr-signal-against">
              <h3>걸리는 것</h3>
              {signals.against.length ? (
                <ul>
                  {signals.against.map((s) => (
                    <li key={s}>{s}</li>
                  ))}
                </ul>
              ) : (
                <p className="muted">눈에 띄는 주의 신호가 없습니다.</p>
              )}
            </div>
          </div>
        )}

        <nav className="wk-toc" aria-label="리포트 목차">
          <button type="button" className="pr-jump" onClick={() => jumpTo('sr-sec-1')}>
            1. 가격 추세와 기술 지표
          </button>
          <button type="button" className="pr-jump" onClick={() => jumpTo('sr-sec-2')}>
            2. 수급과 테마 내 위치
          </button>
          <button type="button" className="pr-jump" onClick={() => jumpTo('sr-sec-3')}>
            3. 실적, 공시와 뉴스
          </button>
          <button type="button" className="pr-jump" onClick={() => jumpTo('sr-sec-4')}>
            4. 내 보유, 전략과 점검 조건
          </button>
        </nav>
      </header>

      {/* Section 1: Price trend, period returns, hero visx chart, paired oscillators/relative flow. */}
      <StockSection
        id="sr-sec-1"
        no={1}
        name="가격 추세와 기술 지표"
        badge={price?.averages?.ma20 ? <Badge tone={price.averages.ma20.above ? 'ok' : 'none'}>{price.averages.ma20.above ? '20일선 위' : '20일선 아래'}</Badge> : undefined}
      >
        {price ? (
          <>
            <Prose lines={trendProse} />

            {tech && <TechTable tech={tech} averages={price.averages as Averages | undefined} />}

            <div className="pr-block">
              <h3 className="pr-sub">기간별 수익률</h3>
              <DataTable
                grid
                label="기간별 수익률"
                columns={[{ label: '구분' }, ...spans.map((s) => ({ label: s.slice(1) + '일', numeric: true }))]}
                rows={[
                  {
                    key: 'stock',
                    cells: [
                      f.stock.name,
                      ...spans.map((s) => (
                        <span key={s} className={tone(price.returns_pct[s])}>
                          {price.returns_pct[s] === null ? none : signedPct(price.returns_pct[s]!)}
                        </span>
                      )),
                    ],
                  },
                  ...(excess
                    ? [
                        {
                          key: 'excess',
                          cells: [
                            (f.market?.name ?? '코스피') + ' 대비',
                            ...spans.map((s) => (
                              <span key={s} className={tone(excess[s])}>
                                {excess[s] == null ? none : signedPct(excess[s]!, 1, '%p')}
                              </span>
                            )),
                          ],
                        },
                      ]
                    : []),
                ]}
              />
            </div>

            {price.series.length > 1 && (
              <figure className="pr-figure">
                <h3 className="pr-sub">{hasCloud ? '종가, 이동평균과 일목 구름대' : '최근 60거래일 주가와 거래량'}</h3>
                <ChartKey
                  items={[
                    ['stock', '종가'],
                    ['muted', '20일선'],
                    ...(hasMa60 ? ([['ma60', '60일선']] as [string, string][]) : []),
                    ...(hasCloud ? ([['cloud-up', '양운'], ['cloud-down', '음운']] as [string, string][]) : []),
                    ['volume', '거래량'],
                  ]}
                />
                <StockPriceChart
                  name={f.stock.name}
                  price={price.series}
                  cloud={hasCloud ? tech!.cloud!.series : null}
                  summary={price.series.length + '거래일의 종가와 20일선' + (hasCloud ? ', 구름대' : hasMa60 ? ', 60일선' : '') + ', 거래량. 마지막 종가 ' + won(Math.round(price.close_krw))}
                />
                <figcaption className="pr-caption">왼쪽 눈금은 가격과 거래량, 하단은 거래일 기준</figcaption>
              </figure>
            )}

            {(hasRsi || hasMacd) && (
              <div className={hasRsi && hasMacd ? 'pr-pair' : 'pr-block'}>
                {hasRsi && (
                  <figure className="pr-figure">
                    <h3 className="pr-sub">RSI 14일</h3>
                    <StockRsiChart
                      data={tech!.rsi!.series}
                      high={tech!.rsi!.high}
                      low={tech!.rsi!.low}
                      summary={'RSI ' + tech!.rsi!.series.length + '거래일, 마지막 값 ' + tech!.rsi!.value.toFixed(1)}
                    />
                    <figcaption className="pr-caption">
                      {tech!.rsi!.high} 위는 과열, {tech!.rsi!.low} 아래는 침체
                    </figcaption>
                    {lines.rsi && <Prose lines={lines.rsi} />}
                  </figure>
                )}
                {hasMacd && (
                  <figure className="pr-figure">
                    <h3 className="pr-sub">MACD 12, 26, 9</h3>
                    <ChartKey items={[['stock', 'MACD'], ['muted', '시그널'], ['hist', '차이']]} />
                    <StockMacdChart
                      data={tech!.macd!.series}
                      summary={'MACD ' + tech!.macd!.series.length + '거래일, 마지막 값 ' + won(Math.round(tech!.macd!.value_krw)) + ', 시그널 ' + won(Math.round(tech!.macd!.signal_krw))}
                    />
                    {lines.macd && <Prose lines={lines.macd} />}
                  </figure>
                )}
              </div>
            )}

            {(hasRelative || hasIntraday) && (
              <div className={hasRelative && hasIntraday ? 'pr-pair' : 'pr-block'}>
                {hasRelative && (
                  <figure className="pr-figure">
                    <h3 className="pr-sub">{f.market!.name} 대비 상대 추이</h3>
                    <ChartKey items={[['stock', f.stock.name], ['muted', f.market!.name]]} />
                    <StockRelativeChart stockName={f.stock.name} indexName={f.market!.name} series={f.market!.series!} />
                    <figcaption className="pr-caption">기간 시작일을 100으로 맞춘 비교</figcaption>
                    <Prose lines={marketProse} />
                  </figure>
                )}
                {hasIntraday && (
                  <figure className="pr-figure">
                    <h3 className="pr-sub">{koreanDay(f.intraday!.date)} 장중 흐름</h3>
                    {compare ? (
                      <>
                        <ChartKey
                          items={[
                            ['stock', f.stock.name],
                            ...(compare.market ? [['muted', compare.market.name] as [string, string]] : []),
                            ...(compare.theme ? [['ma60', '테마 중간값'] as [string, string]] : []),
                          ]}
                        />
                        <StockDayCompareChart
                          stockName={f.stock.name}
                          marketName={compare.market?.name ?? null}
                          hasTheme={!!compare.theme}
                          series={compare.series}
                          prices={f.intraday!.series.map((p) => p.close_krw)}
                          summary={koreanDay(f.intraday!.date) + ' 전날 종가 대비 등락. ' + (lines.intraday ?? []).join(' ')}
                        />
                        <figcaption className="pr-caption">
                          각자의 전날 종가 대비 등락, 5분 간격{compare.theme ? ', 테마 중간값은 ' + (f.peers?.theme ?? '') + ' ' + compare.theme.count + '종목' : ''}
                        </figcaption>
                      </>
                    ) : (
                      <>
                        <StockDayChart
                          data={f.intraday!.series}
                          before={f.intraday!.before_krw}
                          summary={koreanDay(f.intraday!.date) + ' 분봉의 종가, 마지막 ' + won(Math.round(f.intraday!.close_krw ?? f.intraday!.series.at(-1)!.close_krw)) + ', 전날 종가 ' + won(Math.round(f.intraday!.before_krw))}
                        />
                        <figcaption className="pr-caption">분봉 종가 추이, 점선은 전날 종가 ({won(Math.round(f.intraday!.before_krw))})</figcaption>
                      </>
                    )}
                    {lines.intraday && <Prose lines={lines.intraday} />}
                  </figure>
                )}
              </div>
            )}

            {(price.volatility || price.turnover) && (
              <dl className="pr-inline-facts">
                <div>
                  <dt>20일 일간 변동성</dt>
                  <dd>{price.volatility?.daily_pct != null ? price.volatility.daily_pct.toFixed(2) + '%' : '미확인'}</dd>
                </div>
                <div>
                  <dt>14일 ATR</dt>
                  <dd>{price.volatility?.atr_pct != null ? '종가의 ' + price.volatility.atr_pct.toFixed(2) + '%' : '미확인'}</dd>
                </div>
                <div>
                  <dt>거래대금 배수</dt>
                  <dd>{price.turnover?.ratio != null ? '20일 평균의 ' + price.turnover.ratio.toFixed(2) + '배' : '미확인'}</dd>
                </div>
              </dl>
            )}
          </>
        ) : (
          <p className="muted">저장된 일봉이 부족해 가격과 추세를 계산하지 못했습니다.</p>
        )}
      </StockSection>

      {/* Section 2: Foreign/Institution supply and same-theme peer comparison. */}
      <StockSection id="sr-sec-2" no={2} name="수급과 테마 내 위치">
        {(hasSupplyChart || hasPeersChart) ? (
          <div className={hasSupplyChart && hasPeersChart ? 'pr-pair' : 'pr-block'}>
            {hasSupplyChart && (
              <figure className="pr-figure">
                <h3 className="pr-sub">외국인과 기관 {f.supply!.days ?? f.supply!.rows.length}거래일 순매수</h3>
                <StockSupplyChart
                  data={f.supply!.rows}
                  summary={'외국인과 기관의 ' + f.supply!.rows.length + '거래일 순매수'}
                />
                <figcaption className="pr-caption">각 주체별 최대 일간 거래량 기준 상대 막대</figcaption>
                <Prose lines={supplyProse} />
              </figure>
            )}
            {hasPeersChart && (
              <figure className="pr-figure">
                <h3 className="pr-sub">{f.peers!.theme} 테마 {f.peers!.days}거래일 비교</h3>
                <StockReturnBars rows={f.peers!.rows.map((r) => ({ key: r.symbol, name: r.name, value: r.return_pct, mine: r.mine }))} />
                <figcaption className="pr-caption">
                  {f.peers!.place != null && f.peers!.count + '종목 중 ' + f.peers!.place + '위'}{f.peers!.median_pct != null && ' 중간값 ' + signedPct(f.peers!.median_pct)}
                </figcaption>
                <Prose lines={peersProse} />
              </figure>
            )}
          </div>
        ) : (
          <Prose lines={[...supplyProse, ...peersProse]} />
        )}

        {daySupply && (
          <div className="pr-block">
            <figure className="pr-figure">
              <h3 className="pr-sub">{koreanDay(daySupply.day)} 장중 외국인과 기관 순매수</h3>
              <StockSupplyChart
                data={[
                  ...daySupply.points.map((p) => ({ date: p.at.slice(0, 2) + ':' + p.at.slice(2), foreign_qty: p.foreign_qty, institution_qty: p.institution_qty })),
                  ...(daySupply.day_total ? [{ date: '확정', ...daySupply.day_total }] : []),
                ]}
                label={(at) => at}
                faint={(i) => i < daySupply.points.length}
                summary={koreanDay(daySupply.day) + ' 장중 추정 순매수. ' + (lines.day_supply ?? []).join(' ')}
              />
              <figcaption className="pr-caption">
                {daySupply.source === 'kis_ranking' ? '순위에 든 시각의 거래소 추정' : '거래소 추정'}, 장 시작부터 누적한 주식 수
                {daySupply.day_total ? '. 진한 막대는 마감 뒤 확정치' : daySupply.complete ? '' : '. 아직 하루의 추정이 다 나오지 않았습니다'}
              </figcaption>
              <Prose lines={[...(lines.day_supply ?? []), ...(daySupply.parts ? [partsLine(daySupply.parts)] : [])]} />
            </figure>
          </div>
        )}

        {!!f.themes?.rows.length && (
          <div className="pr-block">
            <h3 className="pr-sub">소속 테마 ({f.themes.count ?? f.themes.rows.length}개)</h3>
            <ul className="sr-theme-tags">
              {f.themes.rows.slice(0, 8).map((t) => (
                <li key={t.theme_code}>
                  <span>{t.name}</span>
                  {t.change_pct !== null && <b className={tone(t.change_pct)}>{signedPct(t.change_pct)}</b>}
                </li>
              ))}
            </ul>
          </div>
        )}
        {!hasSupplyChart && !hasPeersChart && !f.themes?.rows.length && <p className="muted">저장된 수급과 테마 정보가 없습니다.</p>}
      </StockSection>

      {/* Section 3: Fundamentals (finance), DART disclosures, and recent news. */}
      <StockSection
        id="sr-sec-3"
        no={3}
        name="실적, 공시와 뉴스"
        badge={hasRiskFilings ? <Badge tone="bad">위험 공시 {f.disclosures!.risk.length}건</Badge> : f.disclosures ? <Badge tone="ok">위험 공시 없음</Badge> : undefined}
      >
        {f.finance && (
          <div className="pr-block">
            <h3 className="pr-sub">실적과 가치 ({f.finance.year ?? f.finance.years.at(-1)?.year ?? ''}년 {f.finance.basis})</h3>
            <dl className="pr-metric-band">
              <div>
                <dt>매출 성장률</dt>
                <dd className={tone(f.finance.revenue_growth_pct)}>{f.finance.revenue_growth_pct != null ? signedPct(f.finance.revenue_growth_pct) : '미확인'}</dd>
                <small>전년 대비</small>
              </div>
              <div>
                <dt>영업이익률</dt>
                <dd>{f.finance.margin_pct != null ? f.finance.margin_pct.toFixed(1) + '%' : '미확인'}</dd>
                <small>{f.finance.operating_growth_pct != null ? '영업이익 ' + signedPct(f.finance.operating_growth_pct) : '성장률 미확인'}</small>
              </div>
              <div>
                <dt>ROE</dt>
                <dd>{f.finance.roe_pct != null ? f.finance.roe_pct.toFixed(1) + '%' : '미확인'}</dd>
                <small>{f.finance.debt_ratio_pct != null ? '부채비율 ' + f.finance.debt_ratio_pct.toFixed(1) + '%' : '부채비율 미확인'}</small>
              </div>
              <div>
                <dt>PER / PBR</dt>
                <dd>
                  {f.finance.value?.per != null ? f.finance.value.per.toFixed(1) + '배' : '미확인'}
                  {' / '}
                  {f.finance.value?.pbr != null ? f.finance.value.pbr.toFixed(2) + '배' : '미확인'}
                </dd>
                <small>사업보고서 기준</small>
              </div>
            </dl>
            <Prose lines={lines.finance ?? []} />
            {f.finance.years.length > 0 && (
              <figure className="pr-figure">
                <StockFinanceChart years={f.finance.years} />
                <figcaption className="pr-caption">최근 3개년 {f.finance.basis} 사업보고서 기준</figcaption>
              </figure>
            )}
          </div>
        )}

        <div className="pr-block">
          <h3 className="pr-sub">최근 공시와 뉴스</h3>
          <Prose lines={fallbackNewsProse} />

          {hasRiskFilings && (
            <div className="pr-block">
              <DataTable
                grid
                label="종목 위험 공시"
                columns={[{ label: '접수일' }, { label: '공시 제목' }, { label: '키워드', end: true }]}
                rows={f.disclosures!.risk.map((r) => ({
                  key: r.rcept_no,
                  tone: 'diff',
                  cells: [
                    shortDate(r.date),
                    <a href={safe(r.url)} target="_blank" rel="noreferrer" className="clip" title={r.report_nm}>
                      {r.report_nm}
                    </a>,
                    <Badge tone="bad">{(r.risk_words ?? ['위험']).join(', ')}</Badge>,
                  ],
                }))}
              />
            </div>
          )}

          {recentSources.length > 0 ? (
            <ul className="sr-source-list">
              {recentSources.map((s) => (
                <li key={s.url + s.title}>
                  <time>{s.date ? shortDate(s.date) : '미확인'}</time>
                  <Badge tone="none">{s.kind === 'disclosure' ? '공시' : '뉴스'}</Badge>
                  <a href={safe(s.url)} target="_blank" rel="noreferrer" title={s.title}>
                    {s.title}
                  </a>
                  {s.source && <small>{s.source}</small>}
                </li>
              ))}
            </ul>
          ) : (
            !f.finance && <p className="muted">최근 읽은 공시와 뉴스가 없습니다.</p>
          )}
        </div>
      </StockSection>

      {/* Section 4: My holding, assigned strategy view, and verifiable conditions. */}
      <StockSection id="sr-sec-4" no={4} name="내 보유, 전략과 점검 조건">
        <div className="pr-block">
          <h3 className="pr-sub">내 보유와 최근 매매</h3>
          {f.holding ? (
            <dl className="pr-metric-band">
              <div>
                <dt>보유 수량</dt>
                <dd>{f.holding.qty.toLocaleString('ko-KR')}주</dd>
                <small>평가금액 {won(Math.round(f.holding.value_krw))}</small>
              </div>
              <div>
                <dt>평균 매입가</dt>
                <dd>{won(Math.round(f.holding.avg_price_krw))}</dd>
                <small>현재가 {won(Math.round(f.holding.price_krw))}</small>
              </div>
              <div>
                <dt>평가손익</dt>
                <dd className={tone(f.holding.pnl_krw)}>{signedWon(f.holding.pnl_krw)}</dd>
                <small>{f.holding.return_pct != null ? signedPct(f.holding.return_pct) : '수익률 미확인'}</small>
              </div>
              <div>
                <dt>포트폴리오 비중</dt>
                <dd>{f.holding.weight_pct != null ? f.holding.weight_pct.toFixed(1) + '%' : '미확인'}</dd>
                <small>연결 계좌 합산</small>
              </div>
            </dl>
          ) : (
            <p className="muted">현재 보유하지 않는 종목입니다.</p>
          )}
          <Prose lines={holdingProse} />

          {closedTrades.length > 0 && (
            <figure className="pr-figure">
              <h4 className="pr-sub">
                최근 {f.trades!.days}일 청산 수익률
                {f.trades!.wins != null && f.trades!.losses != null ? ` (${f.trades!.wins}승 ${f.trades!.losses}패)` : ` (${closedTrades.length}건)`}
              </h4>
              <StockReturnBars rows={closedTrades.map((t, i) => ({ key: t.date + i, name: koreanDay(t.date), value: t.return_pct }))} />
            </figure>
          )}
        </div>

        {!!f.strategy?.length && (
          <div className="pr-block">
            <h3 className="pr-sub">배정 전략의 관점</h3>
            <Prose lines={lines.strategy ?? []} />
            <DataTable
              grid
              label="배정 전략 통과 여부"
              columns={[
                { label: '전략' },
                { label: '매수 기준선', numeric: true, detail: true },
                { label: '현재가 거리', numeric: true, detail: true },
                { label: '판정', end: true },
              ]}
              rows={f.strategy.map((s) => ({
                key: s.name + s.version_no,
                cells: [
                  s.name + ' v' + s.version_no,
                  s.line_krw != null ? won(Math.round(s.line_krw)) : none,
                  s.gap_pct != null ? signedPct(s.gap_pct) : none,
                  <Badge tone={s.passed ? 'ok' : 'none'}>{s.passed ? '통과' : '미통과'}</Badge>,
                ],
              }))}
            />
          </div>
        )}

        {!!checks.length && (
          <div className="pr-block">
            <h3 className="pr-sub">앞으로 확인할 조건</h3>
            {f.past && (
              <p className="pr-summary">
                지난 리포트({koreanDay(f.past.date)})의 조건 {f.past.met + f.past.missed}개 가운데 {f.past.met}개가 맞았습니다.
              </p>
            )}
            <DataTable
              grid
              label="확인할 조건"
              columns={[{ label: '조건' }, { label: '기한' }, { label: '결과', end: true }]}
              rows={checks.map((c) => ({
                key: c.check_id,
                cells: [
                  <span className="clip" title={c.label}>
                    {brief(c, f.market?.name ?? '코스피')}
                  </span>,
                  shortDate(c.due_on),
                  <Badge tone={results[c.status][0]}>{results[c.status][1]}</Badge>,
                ],
              }))}
            />
            {checks.some((c) => !!c.note) && (
              <ul className="wr-points pr-checks">
                {checks
                  .filter((c) => !!c.note)
                  .map((c) => (
                    <li key={c.check_id}>{c.note}</li>
                  ))}
              </ul>
            )}
          </div>
        )}
      </StockSection>

      {/* Footer & folded appendix tables. */}
      <footer className="pr-doc-foot">
        {!!limits.length && (
          <div className="sr-limits">
            {limits.map((line) => (
              <p key={line}>{line}</p>
            ))}
          </div>
        )}

        {!!sources.length && (
          <details className="pr-fold">
            <summary>근거 자료 전체 보기 ({sources.length}건)</summary>
            <div className="pr-appendix">
              <div className="pr-sources">
                <ul>
                  {sources.map((s) => (
                    <li key={s.url + s.title}>
                      <a href={safe(s.url)} target="_blank" rel="noreferrer">
                        {s.title}
                      </a>
                      <small>{[s.source, s.date ? shortDate(s.date) : null].filter(Boolean).join(', ')}</small>
                    </li>
                  ))}
                </ul>
              </div>
            </div>
          </details>
        )}

        {!!tableValues.length && (
          <details className="pr-fold">
            <summary>차트 수치 표 보기 ({tableValues.length}거래일)</summary>
            <DataTable
              grid
              label="날짜별 종가와 지표"
              columns={[
                { label: '날짜' },
                { label: '종가', numeric: true },
                { label: '20일선', numeric: true, detail: true },
                ...(tech?.rsi ? [{ label: 'RSI', numeric: true }] : []),
                ...(tech?.macd ? [{ label: 'MACD', numeric: true, detail: true }] : []),
                { label: '거래량', numeric: true, detail: true },
              ]}
              rows={[...tableValues].reverse().map((v) => ({
                key: v.date,
                cells: [
                  shortDate(v.date),
                  won(Math.round(v.close_krw)),
                  v.ma20 === null ? none : won(Math.round(v.ma20)),
                  ...(tech?.rsi ? [v.rsi === null ? none : v.rsi.toFixed(1)] : []),
                  ...(tech?.macd ? [v.macd === null ? none : won(Math.round(v.macd))] : []),
                  v.volume.toLocaleString('ko-KR') + '주',
                ],
              }))}
            />
          </details>
        )}

        <p className="muted wr-foot">
          숫자는 서버가 계산했고 문장은 {report.writer === 'rule' || !report.writer ? '서버의 규칙이' : (writerNames[report.writer] ?? report.writer) + '와 서버의 규칙이'} 썼습니다. 사거나 팔라는 권유가 아닙니다. 작성 {stamp(report.finished_at)}.
        </p>
      </footer>
    </article>
  )
}
