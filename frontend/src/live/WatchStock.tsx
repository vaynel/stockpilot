import { useEffect, useState } from 'react'
import { won } from '../orders'
import { Badge, DataTable } from '../strategy/Table'
import { Frame } from '../workspace/Frame'
import { PricePeriod, type TradingPeriod } from './PricePeriod'
import { api, explain, kst, todayKst } from './api'
import type { ReportRow } from './Reports'
import {
  Key,
  MacdChart,
  PriceChart,
  ReturnBars,
  ReturnCompareChart,
  RsiChart,
  SupplyChart,
  signedPct,
  type PricePoint,
  type ReturnCompareRow,
} from './StockCharts'
import { StockState, type TradingState } from './StockState'
import './watch-stock.css'

interface Day extends PricePoint {
  open_krw: number
  high_krw: number
  low_krw: number
}
interface Quote extends TradingState {
  name: string
  market: string | null
  days: Day[]
  previous_close_krw?: number | null
}
interface AveragePoint {
  value_krw: number
  above: boolean
  gap_pct: number
}
interface Level {
  name: string
  price_krw: number
  gap_pct: number
}
interface StockSummary {
  symbol: string
  name: string
  market: string | null
  as_of: string
  price?: {
    as_of: string
    bars: number
    close_krw: number
    returns_pct: Record<string, number | null>
    averages: Partial<Record<'ma5' | 'ma20' | 'ma60' | 'ma120', AveragePoint | null>>
    volatility: { daily_pct?: number | null; atr_pct?: number | null }
    range_52w: { high_krw: number; high_date: string; low_krw: number; low_date: string; position_pct?: number | null; from_high_pct?: number | null; bars: number; complete: boolean }
    turnover: { last_krw: number; avg20_krw?: number | null; ratio?: number | null }
  } | null
  market_versus?: {
    index: string
    name: string
    as_of: string
    index_returns_pct: Record<string, number | null>
    excess_pct: Record<string, number | null>
  } | null
  technical?: {
    order?: 'rising' | 'falling' | 'mixed' | null
    cloud?: { position: 'above' | 'below' | 'inside'; top_krw: number; bottom_krw: number; gap_pct?: number | null; ahead: 'rising' | 'falling'; ahead_days: number } | null
    rsi?: { value: number; high: number; low: number; zone: string; before5?: number | null; series?: { date: string; value: number | null }[] } | null
    macd?: { value_krw: number; signal_krw: number; hist_krw: number; above: boolean; cross?: { kind: 'golden' | 'dead'; days_ago: number } | null; series?: { date: string; macd: number | null; signal: number | null; hist: number | null }[] } | null
    levels?: { above?: Level | null; below?: Level | null }
  } | null
  supply?: {
    as_of: string
    days: number
    foreign: { d5_qty: number; d20_qty: number; d5_mkrw: number; d20_mkrw: number; streak_days: number }
    institution: { d5_qty: number; d20_qty: number; d5_mkrw: number; d20_mkrw: number; streak_days: number }
    rows: { date: string; foreign_qty: number; institution_qty: number; foreign_mkrw: number; institution_mkrw: number }[]
  } | null
  themes?: {
    as_of: string
    day?: string | null
    count: number
    rows: { theme_code: string; name: string; change_pct?: number | null; stock_count?: number | null }[]
  } | null
  disclosures?: {
    as_of: string
    days: number
    count: number
    risk_count: number
    rows: { rcept_no: string; date: string; report_nm: string; filer_name: string; is_risk: boolean; risk_words: string[]; url: string }[]
  } | null
  trades?: {
    days: number
    count: number
    wins: number
    losses: number
    win_rate_pct?: number | null
    avg_return_pct?: number | null
    pnl_krw: number
  } | null
  watch_groups: { group_id: string; name: string; registered_price_krw?: number | null; memo?: string | null }[]
}

const tone = (value: number | null | undefined) => (value ? (value > 0 ? 'buy' : 'sell') : undefined)
const formatTurnover = (krw: number) =>
  krw >= 1e8 ? (krw / 1e8).toFixed(krw >= 1e10 ? 0 : 1) + '억 원' : krw >= 1e4 ? Math.round(krw / 1e4).toLocaleString('ko-KR') + '만 원' : won(Math.round(krw))
const signedMkrw = (value: number) => (value > 0 ? '+' : value < 0 ? '−' : '') + Math.abs(value).toLocaleString('ko-KR') + '백만 원'
const signedWon = (value: number) => (value > 0 ? '+' : value < 0 ? '−' : '') + won(Math.abs(Math.round(value)))
const streakText = (days: number) => (days >= 2 ? days + '일 연속 순매수' : days <= -2 ? Math.abs(days) + '일 연속 순매도' : '')
const orderLabel = { rising: ['정배열', 'ok'], falling: ['역배열', 'bad'], mixed: ['엇갈림', 'none'] } as const

export function WatchStock({ symbol, params, item, report, onMakeReport }: {
  symbol: string
  params: URLSearchParams
  // The newest stock report of this stock, and how to ask for a new one. The answer is null when it was asked.
  report?: ReportRow & { href: string }
  onMakeReport: () => Promise<string | null>
  item?: { name: string; held: boolean; registered_price_krw: number | null; memo: string | null }
}) {
  const [quote, setQuote] = useState<Quote>()
  const [summary, setSummary] = useState<StockSummary | null>(null)
  const [error, setError] = useState('')
  const [retry, setRetry] = useState(0)
  const [period, setPeriod] = useState<TradingPeriod>()
  const [asking, setAsking] = useState(false)
  const [refused, setRefused] = useState('')
  async function analyse() {
    setAsking(true)
    setRefused('')
    const failed = await onMakeReport()
    if (failed) (setRefused(failed), setAsking(false))
  }
  useEffect(() => {
    let active = true
    setError('')
    setQuote(undefined)
    api<Quote>('GET', '/stocks/' + encodeURIComponent(symbol) + '/daily-prices' + (period ? '?' + new URLSearchParams(period) : '')).then(
      (data) => { if (active) setQuote(data) },
      (reason) => { if (active) setError(explain(reason)) },
    )
    return () => { active = false }
  }, [symbol, retry, period])
  useEffect(() => {
    let active = true
    setSummary(null)
    api<StockSummary>('GET', '/stocks/' + encodeURIComponent(symbol) + '/summary').then(
      (data) => { if (active) setSummary(data) },
      () => undefined,
    )
    return () => { active = false }
  }, [symbol])
  const group = params.get('group')
  const days = quote?.days ?? []
  const latest = days.at(-1)
  const previous = quote?.previous_close_krw ?? days.at(-2)?.close_krw
  const prices = period ? days : days.slice(-20)
  const active = period ?? { start: prices[0]?.date ?? todayKst(), end: latest?.date ?? todayKst() }
  const name = quote?.name ?? summary?.name ?? item?.name ?? symbol
  const delta = latest && previous ? latest.close_krw - previous : null
  const range = summary?.price?.range_52w
  const turnover = summary?.price?.turnover
  const atr = summary?.price?.volatility?.atr_pct
  const returnPeriods: [string, string][] = [['d1', '1일'], ['d5', '1주'], ['d20', '1개월'], ['d60', '3개월'], ['d120', '6개월']]
  const returnSeries: ReturnCompareRow[] = summary?.price
    ? returnPeriods
        .filter(([k]) => summary.price!.returns_pct[k] != null)
        .map(([k, label]) => ({
          key: k,
          label,
          stock: summary.price!.returns_pct[k]!,
          index: summary.market_versus?.index_returns_pct[k] ?? null,
          excess: summary.market_versus?.excess_pct[k] ?? null,
        }))
    : []
  const hasMarketIndex = Boolean(summary?.market_versus && returnSeries.some((r) => r.index != null))
  const tech = summary?.technical
  const rsiSeries = tech?.rsi?.series ?? []
  const macdSeries = tech?.macd?.series ?? []
  const hasTech = Boolean(
    tech && (tech.order || tech.cloud || tech.rsi || tech.macd || tech.levels?.above || tech.levels?.below),
  )
  const themeBars = (summary?.themes?.rows ?? [])
    .filter((t): t is { theme_code: string; name: string; change_pct: number; stock_count?: number | null } => t.change_pct != null)
    .sort((a, b) => b.change_pct - a.change_pct)
    .map((t) => ({ key: t.theme_code, name: t.name, value: t.change_pct }))
  const registered = item?.registered_price_krw ?? summary?.watch_groups.find((g) => g.registered_price_krw != null)?.registered_price_krw ?? null
  const sinceRegistered = registered && latest && registered > 0 ? ((latest.close_krw - registered) / registered) * 100 : null
  const rangeLabel = range ? (range.complete ? '52주' : `최근 ${range.bars}거래일`) : ''
  const rsiZone: readonly [string, 'ok' | 'bad' | 'none'] | null = tech?.rsi
    ? tech.rsi.value >= tech.rsi.high
      ? ['과열', 'bad']
      : tech.rsi.value <= tech.rsi.low
        ? ['침체', 'ok']
        : ['중립', 'none']
    : null
  const macdCross = tech?.macd
    ? tech.macd.cross
      ? (tech.macd.cross.kind === 'golden' ? '골든크로스 ' : '데드크로스 ') + (tech.macd.cross.days_ago ? tech.macd.cross.days_ago + '일 전' : '오늘')
      : '시그널 ' + (tech.macd.above ? '위' : '아래')
    : ''
  return (
    <Frame screen="watch" title={name} params={params} caption="">
      <div className="ws-detail">
        <a className="ws-back" href={group ? '#/watch?' + new URLSearchParams({ group }) : '#/watch'} >← 관심종목으로</a>
        <section className="card ws-price" aria-label="종목 시세">
          <div className="ws-price-head">
            <div className="ws-price-summary">
              <div className="ws-meta">{[quote?.market ?? summary?.market, symbol].filter(Boolean).join(' / ')} {quote && <StockState stock={quote} all />}</div>
              {latest && <>
                <div className="ws-close"><strong>{won(latest.close_krw)}</strong>
                  {delta !== null && previous && previous > 0 && <span className={delta > 0 ? 'buy' : delta < 0 ? 'sell' : ''}>전일 대비 {delta > 0 ? '+' : ''}{won(delta)} ({signedPct(delta / previous * 100)})</span>}
                </div>
                <p className="muted">{latest.date} 종가 기준</p>
              </>}
            </div>
            <div className="ws-ai-actions" aria-label="AI 종목 분석">
              <button
                key={report ? 'reanalyse' : 'analyse'}
                type="button"
                className={report ? undefined : 'primary'}
                onClick={analyse}
                disabled={asking || report?.status === 'writing'}
              >
                {asking ? '요청하는 중' : report ? '다시 분석하기' : 'AI 종목 분석'}
              </button>
              {report && (
                <a className="button-link primary" href={report.href}>
                  {report.status === 'writing' ? '분석 중, 리포트 보기' : kst(report.created_at).date.replaceAll('-', '.') + ' 분석 리포트 열기'}
                </a>
              )}
            </div>
          </div>
          {refused && <p className="field-error ws-ai-error" role="alert">{refused}</p>}
          <div className="ws-chart-head"><h2>최근 주가</h2>
            {(quote || period) && <PricePeriod key={active.start + active.end} initial={active} onApply={setPeriod} />}
          </div>
          {error ? <div role="alert">{error} <button type="button" onClick={() => setRetry(n => n + 1)}>다시 시도</button></div>
            : !quote ? <p role="status">시세를 불러오는 중입니다.</p>
            : !latest ? <p>이 기간에 수집된 일봉이 없습니다.</p> : <>
              {prices.length > 1 ? <figure key={active.start + active.end}>
                <PriceChart name={name} price={prices} priceAxis cloud={null} summary={prices.length + '거래일 종가와 거래량'} />
                <figcaption><Key items={[['price', '종가'], ...(prices.some(d => d.ma20 !== null) ? [['average', '20일 이동평균'] as [string, string]] : []), ['volume', '거래량']]} /></figcaption>
              </figure> : <p>일봉이 하루치만 있습니다. 두 거래일부터 추이를 표시합니다.</p>}
              <dl className="ws-values">
                <div><dt>시가</dt><dd>{won(latest.open_krw)}</dd></div>
                <div><dt>고가</dt><dd>{won(latest.high_krw)}</dd></div>
                <div><dt>저가</dt><dd>{won(latest.low_krw)}</dd></div>
                <div><dt>거래량</dt><dd>{latest.volume.toLocaleString('ko-KR')}주</dd></div>
                {turnover && (
                  <div>
                    <dt>거래대금</dt>
                    <dd>
                      {formatTurnover(turnover.last_krw)}
                      {turnover.ratio != null && <small className="ws-sub">20일 평균 {turnover.ratio.toFixed(1)}배</small>}
                    </dd>
                  </div>
                )}
                {range && (
                  <div>
                    <dt>{rangeLabel} 최고</dt>
                    <dd>
                      {won(Math.round(range.high_krw))}
                      {range.from_high_pct != null && <small className={'ws-sub ' + (tone(range.from_high_pct) ?? '')}>고점 대비 {signedPct(range.from_high_pct)}</small>}
                    </dd>
                  </div>
                )}
                {range && (
                  <div>
                    <dt>{rangeLabel} 최저</dt>
                    <dd>{won(Math.round(range.low_krw))}</dd>
                  </div>
                )}
                {atr != null && (
                  <div>
                    <dt>일 변동성 (ATR 14일)</dt>
                    <dd>{atr.toFixed(1)}%</dd>
                  </div>
                )}
              </dl>
            </>}
        </section>

        {(returnSeries.length > 0 || hasTech) && (
          <div className="card-row ws-grid">
            {returnSeries.length > 0 && (
              <section className="card" aria-labelledby="ws-returns-title">
                <div className="section-head">
                  <h2 id="ws-returns-title">기간별 수익률</h2>
                  {summary?.price?.as_of && <small>{summary.price.as_of} 기준</small>}
                </div>
                <figure>
                  <ReturnCompareChart rows={returnSeries} indexName={summary?.market_versus?.name} />
                  <figcaption>
                    {hasMarketIndex ? (
                      <Key items={[['own', '종목'], ['benchmark', summary!.market_versus!.name]]} />
                    ) : (
                      <Key items={[['up', '상승'], ['down', '하락']]} />
                    )}
                  </figcaption>
                </figure>
                {hasMarketIndex && <p className="ws-chart-note">막대에 마우스를 올리거나 방향키로 이동하면 시장 대비 초과 수익률(%p)을 확인합니다.</p>}
                {range && range.position_pct != null && (
                  <div className="ws-range-box">
                    <div className="ws-range-head">
                      <span>{rangeLabel} 가격 위치</span>
                      <strong>{range.position_pct.toFixed(1)}%</strong>
                    </div>
                    <div className="ws-range-track" aria-hidden="true">
                      <span className="ws-range-dot" style={{ left: Math.max(0, Math.min(100, range.position_pct)) + '%' }} />
                    </div>
                    <div className="ws-range-bounds">
                      <span>최저 {won(Math.round(range.low_krw))} ({range.low_date.slice(5).replace('-', '.')})</span>
                      <span>최고 {won(Math.round(range.high_krw))} ({range.high_date.slice(5).replace('-', '.')})</span>
                    </div>
                  </div>
                )}
              </section>
            )}
            {hasTech && tech && (
              <section className="card" aria-labelledby="ws-tech-title">
                <div className="section-head">
                  <h2 id="ws-tech-title">기술 지표</h2>
                  {summary?.price?.as_of && <small>{summary.price.as_of} 종가 기준</small>}
                </div>
                {(tech.order || tech.cloud || tech.levels?.above || tech.levels?.below) && (
                  <dl className="ws-tech-strip">
                    {tech.order && (
                      <div>
                        <dt>이동평균 배열</dt>
                        <dd>
                          <Badge tone={orderLabel[tech.order][1]}>{orderLabel[tech.order][0]}</Badge>
                          {summary?.price?.averages?.ma20 && <small>20일선 {signedPct(summary.price.averages.ma20.gap_pct)}</small>}
                        </dd>
                      </div>
                    )}
                    {tech.cloud && (
                      <div>
                        <dt>일목 구름</dt>
                        <dd>
                          <span>{{ above: '구름 위', below: '구름 아래', inside: '구름 안' }[tech.cloud.position]}</span>
                          {tech.cloud.position !== 'inside' && tech.cloud.gap_pct != null && <small>{signedPct(tech.cloud.gap_pct)}</small>}
                        </dd>
                      </div>
                    )}
                    {tech.levels?.above && (
                      <div>
                        <dt>바로 위 저항</dt>
                        <dd>
                          <span>{won(Math.round(tech.levels.above.price_krw))}</span>
                          <small>{tech.levels.above.name} ({signedPct(tech.levels.above.gap_pct)})</small>
                        </dd>
                      </div>
                    )}
                    {tech.levels?.below && (
                      <div>
                        <dt>바로 아래 지지</dt>
                        <dd>
                          <span>{won(Math.round(tech.levels.below.price_krw))}</span>
                          <small>{tech.levels.below.name} ({signedPct(tech.levels.below.gap_pct)})</small>
                        </dd>
                      </div>
                    )}
                  </dl>
                )}
                {tech.rsi && (
                  <div className="ws-subchart">
                    <div className="ws-subchart-head">
                      <h3>RSI 14일</h3>
                      <span className="ws-subchart-meta">
                        <strong>{tech.rsi.value.toFixed(1)}</strong>
                        {rsiZone && <Badge tone={rsiZone[1]}>{rsiZone[0]}</Badge>}
                        {tech.rsi.before5 != null && <span>5일 전 {tech.rsi.before5.toFixed(1)}</span>}
                      </span>
                    </div>
                    {rsiSeries.length > 1 && (
                      <figure>
                        <RsiChart
                          data={rsiSeries}
                          high={tech.rsi.high}
                          low={tech.rsi.low}
                          showDates
                          summary={'RSI 14일 ' + rsiSeries.length + '거래일 추이, 현재 ' + tech.rsi.value.toFixed(1)}
                        />
                        <figcaption>{tech.rsi.high} 이상 과열, {tech.rsi.low} 이하 침체 구간</figcaption>
                      </figure>
                    )}
                  </div>
                )}
                {tech.macd && (
                  <div className="ws-subchart">
                    <div className="ws-subchart-head">
                      <h3>MACD (12, 26, 9)</h3>
                      <span className="ws-subchart-meta">
                        <strong className={tone(tech.macd.hist_krw)}>{signedWon(tech.macd.hist_krw)}</strong>
                        <span>{macdCross}</span>
                      </span>
                    </div>
                    {macdSeries.length > 1 && (
                      <figure>
                        <MacdChart
                          data={macdSeries}
                          showDates
                          summary={'MACD ' + macdSeries.length + '거래일 추이, 현재 차이 ' + signedWon(tech.macd.hist_krw)}
                        />
                        <figcaption><Key items={[['line', 'MACD'], ['average', '시그널'], ['hist', '차이']]} /></figcaption>
                      </figure>
                    )}
                  </div>
                )}
              </section>
            )}
          </div>
        )}

        {summary?.supply && (
          <section className="card" aria-labelledby="ws-supply-title">
            <div className="section-head">
              <h2 id="ws-supply-title">외국인과 기관 수급</h2>
              <small>{summary.supply.as_of} 기준 최근 {summary.supply.days}거래일</small>
            </div>
            <dl className="ws-values ws-supply-kpis">
              <div>
                <dt>외국인 5일 순매수</dt>
                <dd className={tone(summary.supply.foreign.d5_mkrw)}>
                  {signedMkrw(summary.supply.foreign.d5_mkrw)}
                  {streakText(summary.supply.foreign.streak_days) && <small className="ws-sub">{streakText(summary.supply.foreign.streak_days)}</small>}
                </dd>
              </div>
              <div>
                <dt>외국인 20일 순매수</dt>
                <dd className={tone(summary.supply.foreign.d20_mkrw)}>{signedMkrw(summary.supply.foreign.d20_mkrw)}</dd>
              </div>
              <div>
                <dt>기관 5일 순매수</dt>
                <dd className={tone(summary.supply.institution.d5_mkrw)}>
                  {signedMkrw(summary.supply.institution.d5_mkrw)}
                  {streakText(summary.supply.institution.streak_days) && <small className="ws-sub">{streakText(summary.supply.institution.streak_days)}</small>}
                </dd>
              </div>
              <div>
                <dt>기관 20일 순매수</dt>
                <dd className={tone(summary.supply.institution.d20_mkrw)}>{signedMkrw(summary.supply.institution.d20_mkrw)}</dd>
              </div>
            </dl>
            {summary.supply.rows.length > 0 && (
              <figure className="ws-supply-chart">
                <SupplyChart
                  data={summary.supply.rows}
                  showDates
                  summary={'최근 ' + summary.supply.rows.length + '거래일 외국인과 기관 일별 순매수 추이'}
                />
                <figcaption>
                  <Key items={[['up', '순매수'], ['down', '순매도']]} />
                </figcaption>
              </figure>
            )}
          </section>
        )}

        {summary?.themes && summary.themes.rows.length > 0 && (
          <section className="card" aria-labelledby="ws-themes-title">
            <div className="section-head">
              <h2 id="ws-themes-title">소속 테마</h2>
              <small>{summary.themes.count}개{summary.themes.day ? ` (${summary.themes.day} 종가 기준)` : ''}</small>
            </div>
            {themeBars.length > 0 ? (
              <figure>
                <ReturnBars rows={themeBars} labelWidth={140} />
                <figcaption><Key items={[['up', '상승'], ['down', '하락']]} /></figcaption>
              </figure>
            ) : (
              <ul className="ws-theme-list">
                {summary.themes.rows.map((t) => (
                  <li key={t.theme_code}>
                    <span>{t.name}</span>
                  </li>
                ))}
              </ul>
            )}
          </section>
        )}

        {summary?.disclosures && (
          <section className="card" aria-labelledby="ws-disclosures-title">
            <div className="section-head">
              <div className="ws-head-inline">
                <h2 id="ws-disclosures-title">최근 {summary.disclosures.days}일 공시</h2>
                <small>{summary.disclosures.count}건</small>
                {summary.disclosures.risk_count > 0 && <Badge tone="bad">위험 공시 {summary.disclosures.risk_count}건</Badge>}
              </div>
            </div>
            {summary.disclosures.rows.length > 0 ? (
              <DataTable
                compact
                grid
                label="최근 공시"
                title={1}
                columns={[{ label: '접수일' }, { label: '보고서' }, { label: '제출인', detail: true }, { label: '구분', end: true }]}
                rows={summary.disclosures.rows.map((d) => ({
                  key: d.rcept_no,
                  cells: [
                    d.date.replaceAll('-', '.'),
                    <a className="text-link ws-clip" href={d.url} target="_blank" rel="noopener noreferrer" title={d.report_nm}>
                      {d.report_nm}
                    </a>,
                    <span className="ws-clip" title={d.filer_name}>{d.filer_name}</span>,
                    d.is_risk ? <Badge tone="bad">위험 공시</Badge> : <Badge tone="none">일반</Badge>,
                  ],
                }))}
              />
            ) : (
              <p className="muted">최근 {summary.disclosures.days}일 안에 접수된 공시가 없습니다.</p>
            )}
          </section>
        )}

        {(item || (summary?.watch_groups.length ?? 0) > 0 || summary?.trades) && (
          <section className="card" aria-labelledby="ws-info-title">
            <div className="section-head">
              <h2 id="ws-info-title">관심종목 정보</h2>
              <a className="text-link" href={'#/orders?' + new URLSearchParams({ q: symbol })}>
                이 종목 주문 이력
              </a>
            </div>
            <dl className="ws-values">
              <div>
                <dt>등록가</dt>
                <dd>
                  {registered == null ? '기록 없음' : won(Math.round(registered))}
                  {sinceRegistered != null && <small className={'ws-sub ' + (tone(sinceRegistered) ?? '')}>등록 후 {signedPct(sinceRegistered)}</small>}
                </dd>
              </div>
              <div>
                <dt>보유 상태</dt>
                <dd>{item?.held ? <a href={'#/portfolio?' + new URLSearchParams({ stock: symbol })}>보유 중</a> : '미보유'}</dd>
              </div>
              {summary?.watch_groups && summary.watch_groups.length > 0 && (
                <div>
                  <dt>속한 관심 그룹</dt>
                  <dd className="ws-group-links">
                    {summary.watch_groups.map((g, idx) => (
                      <span key={g.group_id}>
                        {idx > 0 && ', '}
                        <a className="text-link" href={'#/watch?' + new URLSearchParams({ group: g.group_id })}>
                          {g.name}
                        </a>
                      </span>
                    ))}
                  </dd>
                </div>
              )}
              {summary?.trades && (
                <div>
                  <dt>최근 {summary.trades.days}일 매매</dt>
                  <dd>
                    <span className={tone(summary.trades.pnl_krw)}>{signedWon(summary.trades.pnl_krw)}</span>
                    <small className="ws-sub">
                      {summary.trades.count}건{summary.trades.win_rate_pct != null ? `, 승률 ${summary.trades.win_rate_pct.toFixed(1)}%` : ''}
                    </small>
                  </dd>
                </div>
              )}
            </dl>
            {item?.memo && <p className="ws-memo">{item.memo}</p>}
          </section>
        )}
      </div>
    </Frame>
  )
}
