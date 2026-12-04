import { useState, type ReactNode } from 'react'
import { StockIndicators } from './StockIndicators'
import { won } from '../orders'
import { Badge, DataTable, none } from '../strategy/Table'
import { Frame } from '../workspace/Frame'
import { stamp } from './api'
import { ReportState, useOpened, writerNames } from './Reports'
import type { ReportDetail } from './Reports'
import { DayChart, FinanceChart, Key, MacdChart, PriceChart, ReturnBars, RsiChart, SupplyChart, day, signedPct } from './StockCharts'
import type { CloudPoint, PricePoint } from './StockCharts'
import { StockState } from './StockState'
import type { TradingState } from './StockState'

type Returns = Record<'d1' | 'd5' | 'd20' | 'd60', number | null>
interface Filing {
  rcept_no: string
}
// Every number of the stock report, as the server computed it. A null is data the server could not read.
interface Facts {
  stock: TradingState & { symbol: string; name: string; market: string | null }
  price: { as_of: string; close_krw: number; returns_pct: Returns; series: PricePoint[] } | null
  market: { name: string; excess_pct: Partial<Returns> } | null
  technical: {
    cloud: { series: CloudPoint[] } | null
    rsi: { value: number; high: number; low: number; series: { date: string; value: number | null }[] } | null
    macd: { value_krw: number; signal_krw: number; series: { date: string; macd: number | null; signal: number | null; hist: number | null }[] } | null
  } | null
  intraday: { date: string; before_krw: number; series: { time: string; close_krw: number }[] } | null
  finance: { basis: string; years: { year: number; revenue_krw: number | null; operating_krw: number | null }[] } | null
  peers: { days: number; rows: { symbol: string; name: string; return_pct: number; mine: boolean }[] } | null
  supply: { rows: { date: string; foreign_qty: number; institution_qty: number }[] } | null
  themes: { rows: { theme_code: string; name: string; change_pct: number | null }[] } | null
  disclosures: { rows: Filing[] } | null
  strategy: { name: string; version_no: number; passed: boolean }[] | null
  trades: { days: number; rows: { date: string; return_pct: number | null }[] } | null
  past: { report_id: string; date: string; met: number; missed: number } | null
}
interface Body {
  conclusion: string
  signals: { for: string[]; against: string[] }
  lines: Record<'trend' | 'rsi' | 'macd' | 'intraday' | 'finance' | 'peers' | 'supply' | 'disclosures' | 'news' | 'strategy' | 'holding', string[]>
  limits: string[]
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
interface Source {
  kind: 'disclosure' | 'news'
  title: string
  url: string
  date: string | null
  source: string
}
const results = { pending: ['none', '판정 전'], met: ['ok', '맞음'], missed: ['bad', '틀림'], void: ['none', '판정 못 함'] } as const
// The condition in the few words a one-line row holds. The server's whole sentence is the cell's title.
const brief = (c: Check, index: string) => (c.kind === 'above_ma' ? '종가가 ' + c.ma_days + '일선 위' : c.kind === 'close_above' ? '종가가 ' + won(Math.round(c.threshold_krw ?? 0)) + ' 위' : '수익률이 ' + index + '보다 높음')
const short = (date: string) => Number(date.slice(5, 7)) + '/' + Number(date.slice(8, 10))
const tone = (value: number) => (value > 0 ? 'buy' : value < 0 ? 'sell' : undefined)
// Only an address the server gave, and only one a browser opens as a page.
const safe = (url: string) => (/^https?:\/\//.test(url) ? url : undefined)

// A part of the report: up to three sentences, and one small figure beside them. On a phone the figure goes under.
function Part({ title, lines, caption, children, sub }: { title: string; lines: string[]; caption?: ReactNode; children?: ReactNode; sub?: boolean }) {
  const Heading = sub ? 'h3' : 'h2'
  return (
    <div className="sr-part">
      <div className="sr-words">
        <Heading>{title}</Heading>
        {lines.map((line) => (
          <p key={line}>{line}</p>
        ))}
      </div>
      {children && (
        <figure>
          {children}
          {caption && <figcaption>{caption}</figcaption>}
        </figure>
      )}
    </div>
  )
}

function Stock({ report }: { report: ReportDetail }) {
  const f = report.facts as unknown as Facts
  const body = report.body as unknown as Body
  const checks = (report.checks ?? []) as unknown as Check[]
  const sources = (report.sources ?? []) as unknown as Source[]
  const { lines } = body
  const tech = f.technical
  const spans = ['d1', 'd5', 'd20', 'd60'] as const
  const price = f.price
  const excess = f.market?.excess_pct
  const recent = [...sources].sort((a, b) => (b.date ?? '').localeCompare(a.date ?? '')).slice(0, 4)
  const trades = (f.trades?.rows ?? []).filter((t): t is { date: string; return_pct: number } => t.return_pct !== null).slice(-6)
  const values = price?.series.map((p, i) => ({ ...p, rsi: tech?.rsi?.series[i - price.series.length + tech.rsi.series.length]?.value ?? null, macd: tech?.macd?.series[i - price.series.length + tech.macd.series.length]?.macd ?? null })) ?? []
  const states = [f.stock.trading_status !== 'normal' && f.stock.trading_status, f.stock.is_managed, f.stock.caution].some(Boolean)
  return (
    <>
      <header className="sr-head">
        {states && (
          <p className="sr-states">
            <StockState stock={f.stock} all />
          </p>
        )}
        <dl>
          {(
            [
              ['받치는 것', body.signals.for],
              ['걸리는 것', body.signals.against],
            ] as const
          ).map(
            ([name, list]) =>
              !!list.length && (
                <div key={name}>
                  <dt>{name}</dt>
                  <dd>{list.join(', ')}</dd>
                </div>
              ),
          )}
        </dl>
        {price && (
          <table className="sr-returns" aria-label="기간별 수익률">
            <thead>
              <tr>
                <th scope="col">
                  <span className="visually-hidden">구분</span>
                </th>
                {spans.map((s) => (
                  <th key={s} scope="col">
                    {s.slice(1)}일
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              <tr>
                <th scope="row">수익률</th>
                {spans.map((s) => (
                  <td key={s} className={tone(price.returns_pct[s] ?? 0)}>
                    {price.returns_pct[s] === null ? none : signedPct(price.returns_pct[s]!)}
                  </td>
                ))}
              </tr>
              {excess && (
                <tr>
                  <th scope="row">{f.market!.name} 대비</th>
                  {spans.map((s) => (
                    <td key={s} className={tone(excess[s] ?? 0)}>
                      {excess[s] == null ? '' : signedPct(excess[s]!, '%p')}
                    </td>
                  ))}
                </tr>
              )}
            </tbody>
          </table>
        )}
      </header>

      {price && tech && (
        <section aria-labelledby="sr-tech">
          <h2 id="sr-tech">기술적 분석</h2>
          <Part sub title={tech.cloud ? '추세와 구름대' : '추세'} lines={lines.trend} caption={<Key items={[['line', '종가'], ['average', '20일선'], ...((tech.cloud ? [['cloud-up', '양운'], ['cloud-down', '음운']] : []) as [string, string][]), ['volume', '거래량']]} />}>
            <PriceChart name={f.stock.name} price={price.series} cloud={tech.cloud && tech.cloud.series.length > price.series.length ? tech.cloud.series : null} summary={price.series.length + '거래일의 종가와 20일선' + (tech.cloud ? ', 구름대' : '') + ', 거래량. 마지막 종가 ' + won(Math.round(price.close_krw))} />
          </Part>
          {tech.rsi && (
            <Part sub title="RSI 14일" lines={lines.rsi} caption={tech.rsi.high + ' 위는 과열, ' + tech.rsi.low + ' 아래는 침체'}>
              <RsiChart data={tech.rsi.series} high={tech.rsi.high} low={tech.rsi.low} summary={'RSI ' + tech.rsi.series.length + '거래일, 마지막 값 ' + tech.rsi.value.toFixed(1)} />
            </Part>
          )}
          {tech.macd && (
            <Part sub title="MACD 12, 26, 9" lines={lines.macd} caption={<Key items={[['line', 'MACD'], ['average', '시그널'], ['hist', '차이']]} />}>
              <MacdChart data={tech.macd.series} summary={'MACD ' + tech.macd.series.length + '거래일, 마지막 값 ' + won(tech.macd.value_krw) + ', 시그널 ' + won(tech.macd.signal_krw)} />
            </Part>
          )}
        </section>
      )}
      {f.intraday && (
        <section>
          <Part title={day(f.intraday.date) + '의 흐름'} lines={lines.intraday} caption="분봉. 가로선은 전날 종가">
            <DayChart data={f.intraday.series} before={f.intraday.before_krw} summary={day(f.intraday.date) + ' 분봉의 종가, 마지막 ' + won(Math.round(f.intraday.series.at(-1)!.close_krw)) + ', 전날 종가 ' + won(Math.round(f.intraday.before_krw))} />
          </Part>
        </section>
      )}
      {f.finance && (
        <section>
          <Part title="실적과 가치" lines={lines.finance} caption={f.finance.basis + ' 사업보고서'}>
            <FinanceChart years={f.finance.years} />
          </Part>
        </section>
      )}
      {f.peers && (
        <section>
          <Part title="같은 테마와 비교" lines={lines.peers} caption={'최근 ' + f.peers.days + '거래일 수익률'}>
            <ReturnBars rows={f.peers.rows.map((r) => ({ key: r.symbol, name: r.name, value: r.return_pct, mine: r.mine }))} />
          </Part>
        </section>
      )}
      {f.supply && (
        <section>
          <Part title="수급" lines={lines.supply} caption={'최근 ' + f.supply.rows.length + '거래일의 순매수'}>
            <SupplyChart data={f.supply.rows} summary={'외국인과 기관의 ' + f.supply.rows.length + '거래일 순매수. ' + lines.supply.join(' ')} />
          </Part>
        </section>
      )}
      {(f.disclosures || !!sources.length) && (
        <section>
          <Part title="공시와 뉴스" lines={[...lines.disclosures, ...lines.news].slice(0, 4)}>
            {!!recent.length && (
              <ul className="sr-list">
                {recent.map((s) => (
                  <li key={s.url + s.title}>
                    <time>{s.date ? short(s.date) : '미확인'}</time>
                    <a href={safe(s.url)} target="_blank" rel="noreferrer" title={s.title}>
                      {s.title}
                    </a>
                  </li>
                ))}
              </ul>
            )}
          </Part>
        </section>
      )}
      {f.strategy && (
        <section>
          <Part title="전략의 관점" lines={lines.strategy}>
            <ul className="sr-list">
              {f.strategy.map((s) => (
                <li key={s.name + s.version_no}>
                  <span>
                    {s.name} v{s.version_no}
                  </span>
                  <Badge tone={s.passed ? 'ok' : 'none'}>{s.passed ? '통과' : '미통과'}</Badge>
                </li>
              ))}
            </ul>
          </Part>
        </section>
      )}
      {(!!lines.holding.length || !!trades.length) && (
        <section>
          <Part title="내 보유와 매매" lines={lines.holding.length ? lines.holding : ['지금은 보유하지 않는다.']} caption={trades.length ? '최근 ' + f.trades!.days + '일에 청산한 매매의 수익률' : undefined}>
            {!!trades.length && <ReturnBars rows={trades.map((t, i) => ({ key: t.date + i, name: day(t.date), value: t.return_pct }))} />}
          </Part>
        </section>
      )}
      {!!checks.length && (
        <section aria-labelledby="sr-checks">
          <h2 id="sr-checks">확인할 조건</h2>
          {f.past && (
            <p>
              지난 리포트({day(f.past.date)})의 조건 {f.past.met + f.past.missed}개 가운데 {f.past.met}개가 맞았다.
            </p>
          )}
          <DataTable
            grid
            label="확인할 조건"
            columns={[{ label: '조건' }, { label: '기한' }, { label: '결과', end: true }]}
            rows={checks.map((c) => ({ key: c.check_id, cells: [<span title={c.label}>{brief(c, f.market?.name ?? '코스피')}</span>, short(c.due_on), <Badge tone={results[c.status][0]}>{results[c.status][1]}</Badge>] }))}
          />
          {checks.map(
            (c) =>
              c.note && (
                <p key={c.check_id} className="sr-note">
                  {c.note}
                </p>
              ),
          )}
        </section>
      )}
      <footer className="sr-foot">
        {!!f.themes?.rows.length && <p>테마: {f.themes.rows.slice(0, 6).map((t) => t.name + (t.change_pct === null ? '' : ' ' + signedPct(t.change_pct))).join(', ')}</p>}
        {body.limits.map((line) => (
          <p key={line}>{line}</p>
        ))}
        {!!sources.length && (
          <details>
            <summary>근거 자료 {sources.length}건</summary>
            <ul className="sr-list">
              {sources.map((s) => (
                <li key={s.url + s.title}>
                  <time>{s.date ? short(s.date) : '미확인'}</time>
                  <a href={safe(s.url)} target="_blank" rel="noreferrer" title={s.title}>
                    {s.title}
                  </a>
                </li>
              ))}
            </ul>
          </details>
        )}
        {!!values.length && (
          <details>
            <summary>차트의 값</summary>
            <DataTable
              grid
              label="날짜별 종가와 지표"
              columns={[{ label: '날짜' }, { label: '종가', numeric: true }, { label: '20일선', numeric: true, detail: true }, { label: 'RSI', numeric: true }, { label: 'MACD', numeric: true, detail: true }, { label: '거래량', numeric: true, detail: true }]}
              rows={[...values].reverse().map((v) => ({
                key: v.date,
                cells: [short(v.date), won(Math.round(v.close_krw)), v.ma20 === null ? none : won(Math.round(v.ma20)), v.rsi === null ? none : v.rsi.toFixed(1), v.macd === null ? none : won(Math.round(v.macd)), v.volume.toLocaleString('ko-KR') + '주'],
              }))}
            />
          </details>
        )}
        <p>
          숫자는 서버가 계산했고 문장은 {report.writer === 'rule' || !report.writer ? '서버의 규칙이' : (writerNames[report.writer] ?? report.writer) + '와 서버의 규칙이'} 썼다. 사거나 팔라는 권유가 아니다. 작성 {stamp(report.finished_at)}.
        </p>
      </footer>
    </>
  )
}

function StockSheet({ report }: { report: ReportDetail }) {
  const [view, setView] = useState<'indicators' | 'article'>('indicators')
  const hasArticle = Boolean(report.body?.lines)
  const detailed = view === 'indicators' || !hasArticle
  return (
    <article className={'card stock-sheet ' + (detailed ? 'pr-doc sr-doc' : 'sr')}>
      <header className="stock-sheet-head">
        <div className="stock-sheet-toolbar">
          <h2>종합 판단</h2>
          {hasArticle && (
            <div role="group" aria-label="리포트 보기" className="stock-view-picker">
              <button type="button" aria-pressed={detailed} onClick={() => setView('indicators')}>상세 지표</button>
              <button type="button" aria-pressed={!detailed} onClick={() => setView('article')}>분석 본문</button>
            </div>
          )}
        </div>
        <p className="stock-verdict">{String(report.body?.conclusion ?? report.title)}</p>
      </header>
      {detailed ? <StockIndicators report={report} /> : <Stock report={report} />}
    </article>
  )
}

export function StockReport({ params }: { params: URLSearchParams }) {
  const { report, failed, none: nothing } = useOpened('stock', params)
  const ready = report?.status === 'done' && report.kind === 'stock' && report.facts
  const f = ready ? (report.facts as unknown as Facts) : null
  const caption = f ? [f.stock.symbol, f.stock.market === 'KOSDAQ' ? '코스닥' : f.stock.market === 'KOSPI' ? '코스피' : null, f.price && '종가 ' + won(Math.round(f.price.close_krw)), f.price && '기준일 ' + day(f.price.as_of)].filter(Boolean).join(', ') : ''
  return (
    <Frame screen="stockReport" title={report?.title ?? '종목 분석 리포트'} params={params} caption={caption}>
      <ReportState report={report} failed={failed} none={nothing} name="종목 리포트" />
      {ready && <StockSheet key={report.report_id} report={report} />}
    </Frame>
  )
}
