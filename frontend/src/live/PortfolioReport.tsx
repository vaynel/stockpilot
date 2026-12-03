import { usePagination } from '../Pagination'
import type { ReactNode } from 'react'
import { won } from '../orders'
import { Badge, DataTable, none } from '../strategy/Table'
import { Frame } from '../workspace/Frame'
import { stamp } from './api'
import { ChartKey, HorizontalBarChart, PortfolioDrawdownChart, PortfolioLimitChart, PortfolioVersusChart } from './ReportCharts'
import { ReportState, useOpened } from './Reports'
import type { ReportDetail, ReportSource } from './Reports'

type Status = 'caution' | 'ok' | 'unknown'
interface Holding {
  symbol: string
  name: string
  qty: number
  price_krw?: number
  value_krw: number
  pnl_krw: number
  weight_pct: number | null
}
interface Risk {
  top_stock_pct: number | null
  top3_pct: number | null
  effective_count: number | null
  correlated_pct: number | null
  swing_krw: number | null
  swing_pct: number | null
  var_krw: number | null
  beta: number | null
  market_drop_krw: number | null
  top_stock_drop_krw: number | null
  top_theme_pct?: number | null
  top_theme?: string | null
  top_theme_drop_krw?: number | null
}
interface ThemeRow {
  theme_code: string
  name: string
  weight_pct: number
  value_krw: number
  stocks: { symbol: string; name: string; weight_pct: number | null }[]
}
interface Themes {
  as_of: string | null
  count: number
  rows: ThemeRow[]
  top: ThemeRow | null
  unmapped: string[]
}
interface DisclosureItem {
  rcept_no: string
  date: string
  symbol: string
  name: string
  report_nm: string
  filer_name?: string
  is_risk: boolean
  risk_words: string[]
  url: string
}
interface Disclosures {
  as_of: string | null
  recent_days: number
  risk_days: number
  risk_words: string[]
  checked: { symbol: string; name: string }[]
  unchecked: { symbol: string; name: string }[]
  recent_count: number
  recent: DisclosureItem[]
  risk: DisclosureItem[]
}
// Every number of the portfolio report, as the server computed it. A null is something the server could not work out.
interface Facts {
  as_of: string | null
  accounts: number
  thresholds: Record<string, number>
  totals: { equity_krw: number; stock_krw: number | null; cash_krw: number; pnl_krw: number | null; stock_pct: number | null; cash_pct: number | null }
  holdings: Holding[]
  versus: { points: { label: string; mine: number; kospi: number | null }[]; mine_pct: number; kospi_pct: number | null; excess_pct: number | null } | null
  risk: Risk
  themes?: Themes | null
  correlation: { symbols: string[]; pairs: { a: string; b: string; value: number }[] } | null
  liquidity: { symbol: string; name: string; qty: number; avg_volume: number | null; days: number | null }[]
  specific: { symbol: string; name: string; reasons: string[]; weight_pct: number | null; pnl_krw?: number | null; states?: string[]; risk_disclosures?: DisclosureItem[] }[]
  disclosures?: Disclosures | null
  equity_days: { date: string; equity_krw: number; drawdown_pct: number | null }[]
  max_drawdown_pct: number | null
  limits: { daily_loss_limit_krw: number | null; limited_accounts?: number; days: { date: string; used_pct: number | null }[]; worst_used_pct: number | null; assigned_budget_krw?: number | null; buying_power_krw?: number | null }
  rebalance: {
    needed: boolean
    trades: { symbol: string; name: string; sell_qty: number; amount_krw: number; weight_pct: number; after_weight_pct: number }[]
    freed_krw: number | null
    cash_pct_after: number | null
    after: Risk | null
  }
}
interface Body {
  conclusion: string
  summary: string
  verdict: string
  risks: { key: string; name: string; now: string; line: string; status: Status }[]
  chapters: Record<string, string>
  checks: string[]
}

const short = (date: string) => Number(date.slice(5, 7)) + '/' + Number(date.slice(8))
const signedWon = (value: number) => (value > 0 ? '+' : value < 0 ? '−' : '') + won(Math.abs(Math.round(value)))
const signedPct = (value: number, digits = 1) => (value > 0 ? '+' : value < 0 ? '−' : '') + Math.abs(value).toFixed(digits) + '%'
const share = (value: number | null | undefined, digits = 1) => (value === null || value === undefined ? '미확인' : value.toFixed(digits) + '%')
const money = (value: number | null | undefined) => (value === null || value === undefined ? '미확인' : won(Math.round(value)))
const tone = (value: number | null | undefined) => (value ? (value > 0 ? 'buy' : 'sell') : undefined)
const statusNames: Record<Status, string> = { caution: '주의', ok: '정상', unknown: '미확인' }
const StatusBadge = ({ status }: { status: Status }) => <Badge tone={status === 'caution' ? 'bad' : status === 'ok' ? 'ok' : 'none'}>{statusNames[status]}</Badge>
// Six steps of one slate scale, dark to light: the largest holding is the darkest. Cash is drawn as a dashed outline.
const greys = ['#0f172a', '#334155', '#475569', '#64748b', '#94a3b8', '#cbd5e1']
const riskSection: Record<string, string> = {
  concentration: 'pr-sec-2',
  correlation: 'pr-sec-2',
  volatility: 'pr-sec-3',
  market: 'pr-sec-3',
  liquidity: 'pr-sec-4',
  specific: 'pr-sec-4',
}

function combinedStatus(...statuses: (Status | undefined)[]): Status {
  const valid = statuses.filter((s): s is Status => !!s)
  if (valid.includes('caution')) return 'caution'
  if (valid.includes('ok')) return 'ok'
  return 'unknown'
}

function jumpTo(id: string) {
  const target = document.getElementById(id)
  if (!target) return
  target.scrollIntoView({ behavior: 'smooth', block: 'start' })
}

function Section({ id, no, name, status, children }: { id: string; no: number; name: string; status?: Status; children: ReactNode }) {
  return (
    <section id={id} className="pr-section" aria-labelledby={id + '-title'}>
      <div className="pr-section-head">
        <h2 id={id + '-title'}>
          <span className="pr-sec-no">{no}.</span> {name}
        </h2>
        {status && <StatusBadge status={status} />}
      </div>
      {children}
    </section>
  )
}

function Prose({ lines }: { lines: (string | undefined | null)[] }) {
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

// What the assets are made of: one full-width bar, one segment a holding, and the same parts named under it.
function WeightBar({ parts, label }: { parts: { name: string; pct: number; cash?: boolean }[]; label: string }) {
  let n = 0
  const drawn = parts.filter((p) => p.pct > 0).map((p) => ({ ...p, color: p.cash ? undefined : greys[Math.min(n++, greys.length - 1)] }))
  return (
    <div className="pr-weights" role="img" aria-label={label + ': ' + drawn.map((p) => p.name + ' ' + p.pct.toFixed(1) + '%').join(', ')}>
      <div className="pr-weightbar">
        {drawn.map((p) => (
          <i key={p.name} className={p.cash ? 'pr-cash' : undefined} style={{ flexGrow: p.pct, background: p.color }} />
        ))}
      </div>
      <ul>
        {drawn.map((p) => (
          <li key={p.name}>
            <i className={p.cash ? 'pr-cash' : undefined} style={{ background: p.color }} />
            <span>{p.name}</span>
            <b>{p.pct.toFixed(1)}%</b>
          </li>
        ))}
      </ul>
    </div>
  )
}

// How the held stocks moved together: one cell a pair, darker the closer they move. Pairs over the line are marked.
function Correlation({ data, names, line }: { data: NonNullable<Facts['correlation']>; names: Record<string, string>; line: number }) {
  const value = (a: string, b: string) => data.pairs.find((p) => (p.a === a && p.b === b) || (p.a === b && p.b === a))?.value
  const { pageRows, pager, offset } = usePagination(data.symbols.slice(1), symbol => symbol, '종목끼리의 60거래일 상관')
  const cut = (symbol: string) => {
    const full = names[symbol] ?? symbol
    return full.length > 5 ? full.slice(0, 5) : full
  }
  return (
    <div className="pr-corr">
      <table aria-label="종목끼리의 60거래일 상관">
        <thead>
          <tr>
            <td />
            {data.symbols.slice(0, -1).map((s) => (
              <th key={s} scope="col" title={names[s]}>
                {cut(s)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {pageRows.map((row, i) => (
            <tr key={row}>
              <th scope="row" title={names[row]}>
                {cut(row)}
              </th>
              {data.symbols.slice(0, -1).map((column, j) => {
                const v = j <= offset + i ? value(row, column) : undefined
                return (
                  <td
                    key={column}
                    className={v !== undefined && v > line ? 'pr-high' : undefined}
                    style={v !== undefined && v <= line ? { background: 'rgba(15, 23, 42, ' + Math.max(v, 0) * 0.16 + ')' } : undefined}
                  >
                    {v === undefined ? '' : v.toFixed(2)}
                  </td>
                )
              })}
            </tr>
          ))}
        </tbody>
      </table>
      {pager}
    </div>
  )
}

function Portfolio({ report }: { report: ReportDetail }) {
  const f = report.facts as unknown as Facts
  const body = report.body as unknown as Body
  const { totals, risk, rebalance: reb, thresholds: t } = f
  const c = body.chapters
  const names = Object.fromEntries(f.holdings.map((h) => [h.symbol, h.name]))
  const statusOf = (key: string) => body.risks.find((r) => r.key === key)?.status
  const weights = (sold: Record<string, number>, cashPct: number | null) => [
    ...f.holdings.map((h) => ({ name: h.name, pct: sold[h.symbol] ?? h.weight_pct ?? 0 })),
    { name: '현금', pct: cashPct ?? 0, cash: true },
  ]
  const after = Object.fromEntries(reb.trades.map((x) => [x.symbol, x.after_weight_pct]))
  const scenarios = [
    ...(risk.market_drop_krw === null ? [] : [{ name: '코스피 5% 하락', value: risk.market_drop_krw, text: '−' + won(Math.round(risk.market_drop_krw)) }]),
    ...(risk.top_theme && risk.top_theme_drop_krw != null ? [{ name: risk.top_theme + ' 10% 하락', value: risk.top_theme_drop_krw, text: '−' + won(Math.round(risk.top_theme_drop_krw)) }] : []),
    ...(risk.top_stock_drop_krw === null ? [] : [{ name: '최대 종목 하한가', value: risk.top_stock_drop_krw, text: '−' + won(Math.round(risk.top_stock_drop_krw)) }]),
  ]
  const limit = f.limits.daily_loss_limit_krw
  const compare: [string, string, string, string][] = reb.after
    ? [
        ['최대 종목 비중', share(risk.top_stock_pct), share(reb.after.top_stock_pct), t.top_stock_pct + '%'],
        ...(risk.top_theme_pct != null ? [['최대 테마 비중', share(risk.top_theme_pct), share(reb.after.top_theme_pct), t.top_theme_pct + '%'] as [string, string, string, string]] : []),
        ['상관 높은 쌍 비중', share(risk.correlated_pct), share(reb.after.correlated_pct), t.correlated_pct + '%'],
        ['하루 변동', money(risk.swing_krw), money(reb.after.swing_krw), '평가자산의 ' + t.swing_pct + '%'],
        ['95% 하루 손실', money(risk.var_krw), money(reb.after.var_krw), limit ? won(limit) : '한도 없음'],
        ['코스피 5% 하락', money(risk.market_drop_krw), money(reb.after.market_drop_krw), limit ? won(limit * t.scenario_limit_multiple) : '한도 없음'],
      ]
    : []
  const themeRows = (f.themes?.rows ?? []).slice(0, 8)
  const liquidityCaution = statusOf('liquidity') === 'caution'
  const measuredLiquidity = f.liquidity.filter((x) => x.days !== null)
  const slowest = measuredLiquidity.reduce((a, b) => ((b.days ?? 0) > (a.days ?? 0) ? b : a), measuredLiquidity[0])
  const disclosures = f.disclosures ?? null
  const sources: ReportSource[] = (report.sources ?? []).filter((s) => !!s?.title)
  const hasThemeChart = themeRows.length > 0
  const hasCorrTable = !!f.correlation
  const hasScenarios = scenarios.length > 0
  const hasLimitDays = f.limits.days.length > 0

  if (!f.holdings.length)
    return (
      <article className="card pr-doc">
        <header className="pr-doc-head">
          <h2 id="pr-conclusion" className="pr-conclusion">
            {body.conclusion}
          </h2>
          <p className="pr-summary">{body.summary}</p>
        </header>
      </article>
    )

  return (
    <article className="card pr-doc">
      {/* Executive one-liner, core figures, and a compact risk map linking to each section. */}
      <header className="pr-doc-head" aria-labelledby="pr-conclusion">
        <h2 id="pr-conclusion" className="pr-conclusion">
          {body.conclusion}
        </h2>
        <p className="pr-summary">{body.summary}</p>

        <dl className="pr-kpi-strip">
          <div>
            <dt>평가자산</dt>
            <dd>{won(Math.round(totals.equity_krw))}</dd>
          </div>
          <div>
            <dt>주식 비중</dt>
            <dd>{share(totals.stock_pct)}</dd>
          </div>
          <div>
            <dt>현금 비중</dt>
            <dd>{share(totals.cash_pct)}</dd>
          </div>
          <div>
            <dt>평가손익</dt>
            <dd className={tone(totals.pnl_krw)}>{totals.pnl_krw === null ? '미확인' : signedWon(totals.pnl_krw)}</dd>
          </div>
        </dl>

        <div className="pr-risk-overview">
          <DataTable
            grid
            label="한눈에 보는 위험"
            columns={[
              { label: '위험 항목' },
              { label: '현재 상태' },
              { label: '기준', detail: true },
              { label: '판정', end: true },
            ]}
            rows={body.risks.map((r) => ({
              key: r.key,
              tone: r.status === 'caution' ? 'diff' : undefined,
              cells: [
                <button type="button" className="pr-jump" onClick={() => jumpTo(riskSection[r.key] ?? 'pr-sec-2')}>
                  {r.name}
                </button>,
                <span className="clip" title={r.now}>
                  {r.now}
                </span>,
                <span className="muted">{r.line}</span>,
                <StatusBadge status={r.status} />,
              ],
            }))}
          />
          <div className={'pr-verdict-bar' + (reb.needed ? ' warn' : '')}>
            <p className="pr-verdict">{body.verdict}</p>
            {reb.needed && (
              <button type="button" className="pr-jump-action" onClick={() => jumpTo('pr-sec-5')}>
                5장 제안 보기
              </button>
            )}
          </div>
        </div>

        <nav className="wk-toc" aria-label="리포트 목차">
          <button type="button" className="pr-jump" onClick={() => jumpTo('pr-sec-1')}>
            1. 보유 구성과 성과
          </button>
          <button type="button" className="pr-jump" onClick={() => jumpTo('pr-sec-2')}>
            2. 쏠림과 동조 위험
          </button>
          <button type="button" className="pr-jump" onClick={() => jumpTo('pr-sec-3')}>
            3. 손실 위험과 한도
          </button>
          <button type="button" className="pr-jump" onClick={() => jumpTo('pr-sec-4')}>
            4. 종목 고유 이슈와 유동성
          </button>
          <button type="button" className="pr-jump" onClick={() => jumpTo('pr-sec-5')}>
            5. 리밸런싱 제안과 점검할 것
          </button>
        </nav>
      </header>

      {/* Section 1: Holdings composition, P&L contribution, and 8-week performance against KOSPI. */}
      <Section id="pr-sec-1" no={1} name="보유 구성과 성과">
        <Prose lines={[c.composition, c.sources, c.versus]} />

        <figure className="pr-figure">
          <WeightBar parts={weights({}, totals.cash_pct)} label="종목과 현금의 비중" />
          <figcaption className="pr-caption">평가자산에서 보유 종목과 현금이 차지하는 비중</figcaption>
        </figure>

        <div className="pr-block">
          <h3 className="pr-sub">보유 종목 현황</h3>
          <DataTable
            grid
            label="보유 종목 현황"
            columns={[
              { label: '종목' },
              { label: '보유 수량', numeric: true, detail: true },
              { label: '비중', numeric: true },
              { label: '평가금액', numeric: true, detail: true },
              { label: '평가손익', numeric: true },
            ]}
            rows={f.holdings.map((h) => ({
              key: h.symbol,
              cells: [
                h.name,
                h.qty.toLocaleString('ko-KR') + '주',
                share(h.weight_pct),
                won(Math.round(h.value_krw)),
                <span className={tone(h.pnl_krw)}>{signedWon(h.pnl_krw)}</span>,
              ],
            }))}
          />
        </div>

        <figure className="pr-figure">
          <h3 className="pr-sub">종목별 평가손익</h3>
          <HorizontalBarChart rows={f.holdings.map((h) => ({ name: h.name, value: h.pnl_krw, text: signedWon(h.pnl_krw) }))} />
          <figcaption className="pr-caption">종목별 평가손익 기여</figcaption>
        </figure>

        {f.versus && (
          <figure className="pr-figure">
            <h3 className="pr-sub">시장 대비 8주 추이</h3>
            <ChartKey
              items={[
                ['primary', '내 자산 ' + signedPct(f.versus.mine_pct)],
                ...(f.versus.kospi_pct !== null ? ([['muted', '코스피 ' + signedPct(f.versus.kospi_pct)]] as [string, string][]) : []),
              ]}
            />
            <PortfolioVersusChart
              points={[{ label: '시작', mine: 100, kospi: f.versus.kospi_pct === null ? null : 100 }, ...f.versus.points]}
              minePct={f.versus.mine_pct}
              kospiPct={f.versus.kospi_pct}
            />
            <figcaption className="pr-caption">첫 주 직전을 100으로 맞춘 추이 (입출금 제외)</figcaption>
          </figure>
        )}
      </Section>

      {/* Section 2: Stock/theme concentration and pairwise correlation side by side on desktop. */}
      <Section id="pr-sec-2" no={2} name="쏠림과 동조 위험" status={combinedStatus(statusOf('concentration'), statusOf('correlation'))}>
        <Prose lines={[c.concentration, c.correlation]} />

        {(hasThemeChart || hasCorrTable) && (
          <div className={hasThemeChart && hasCorrTable ? 'pr-pair' : 'pr-block'}>
            {hasThemeChart && (
              <figure className="pr-figure">
                <h3 className="pr-sub">테마별 비중</h3>
                <HorizontalBarChart
                  highlightOver={t.top_theme_pct}
                  mark={{ value: t.top_theme_pct, text: '기준 ' + t.top_theme_pct + '%' }}
                  rows={themeRows.map((th) => ({ name: th.name, value: th.weight_pct, text: th.weight_pct.toFixed(1) + '%' }))}
                />
                <figcaption className="pr-caption">한 종목이 여러 테마에 들 수 있어 합이 100%를 넘을 수 있습니다</figcaption>
              </figure>
            )}
            {hasCorrTable && (
              <figure className="pr-figure">
                <h3 className="pr-sub">종목 간 60거래일 상관</h3>
                <Correlation data={f.correlation!} names={names} line={t.correlation} />
                <figcaption className="pr-caption">상관 {t.correlation}을 넘는 쌍을 강조</figcaption>
              </figure>
            )}
          </div>
        )}
      </Section>

      {/* Section 3: Volatility, drawdown, shock scenarios, and daily loss limit capacity. */}
      <Section id="pr-sec-3" no={3} name="손실 위험과 한도" status={combinedStatus(statusOf('volatility'), statusOf('market'))}>
        <dl className="pr-metric-band">
          <div>
            <dt>하루 평균 변동</dt>
            <dd>{money(risk.swing_krw)}</dd>
            <small>평가자산의 {share(risk.swing_pct)}</small>
          </div>
          <div>
            <dt>95% 하루 손실</dt>
            <dd>{money(risk.var_krw)}</dd>
            <small>{limit ? '한도 ' + won(limit) : '한도 없음'}</small>
          </div>
          <div>
            <dt>고점 대비 최대 낙폭</dt>
            <dd className={f.max_drawdown_pct && f.max_drawdown_pct < -t.drawdown_pct ? 'sell' : undefined}>
              {f.max_drawdown_pct === null ? '미확인' : '−' + Math.abs(f.max_drawdown_pct).toFixed(1) + '%'}
            </dd>
            <small>기준 {t.drawdown_pct}%</small>
          </div>
          <div>
            <dt>코스피 베타</dt>
            <dd>{risk.beta === null ? '미확인' : risk.beta.toFixed(2)}</dd>
            <small>기준 {t.beta}</small>
          </div>
        </dl>

        <Prose lines={[c.volatility, c.market, c.limits]} />

        {f.equity_days.length > 1 && (
          <figure className="pr-figure">
            <h3 className="pr-sub">평가자산과 고점 대비 하락 폭</h3>
            <PortfolioDrawdownChart days={f.equity_days} />
            <figcaption className="pr-caption">입출금을 뺀 평가자산과 고점 대비 하락 폭</figcaption>
          </figure>
        )}

        {(hasScenarios || hasLimitDays) && (
          <div className={hasScenarios && hasLimitDays ? 'pr-pair' : 'pr-block'}>
            {hasScenarios && (
              <figure className="pr-figure">
                <h3 className="pr-sub">급락 시나리오별 예상 손실</h3>
                <HorizontalBarChart
                  loss
                  rows={scenarios}
                  mark={limit ? { value: limit * t.scenario_limit_multiple, text: '한도의 ' + t.scenario_limit_multiple + '배 ' + won(limit * t.scenario_limit_multiple) } : undefined}
                />
                <figcaption className="pr-caption">과거 변동성 기준 추정 손실</figcaption>
              </figure>
            )}
            {hasLimitDays && (
              <figure className="pr-figure">
                <h3 className="pr-sub">최근 {f.limits.days.length}거래일 한도 소진율</h3>
                <PortfolioLimitChart days={f.limits.days} thresholdPct={t.limit_use_pct} />
                <figcaption className="pr-caption">날마다의 손실을 하루 손실 한도로 나눈 값</figcaption>
              </figure>
            )}
          </div>
        )}

        {(f.limits.assigned_budget_krw != null || f.limits.buying_power_krw != null) && (
          <dl className="pr-inline-facts">
            <div>
              <dt>하루 손실 한도</dt>
              <dd>{limit ? won(Math.round(limit)) : '미설정'}</dd>
            </div>
            <div>
              <dt>켜진 배정 예산</dt>
              <dd>{money(f.limits.assigned_budget_krw)}</dd>
            </div>
            <div>
              <dt>매수 가능액</dt>
              <dd>{money(f.limits.buying_power_krw)}</dd>
            </div>
          </dl>
        )}
      </Section>

      {/* Section 4: Specific stock flags, disclosures, and liquidation days. Healthy detail tables stay folded by default. */}
      <Section id="pr-sec-4" no={4} name="종목 고유 이슈와 유동성" status={combinedStatus(statusOf('specific'), statusOf('liquidity'))}>
        <Prose lines={[c.specific, c.liquidity]} />

        {!!f.specific.length && (
          <div className="pr-block">
            <h3 className="pr-sub">주의가 필요한 보유 종목</h3>
            <DataTable
              grid
              label="주의가 필요한 보유 종목"
              columns={[
                { label: '종목' },
                { label: '이슈' },
                { label: '비중', numeric: true },
                { label: '평가손익', numeric: true, detail: true },
              ]}
              rows={f.specific.map((s) => ({
                key: s.symbol,
                tone: 'diff',
                cells: [
                  s.name,
                  <span className="clip" title={s.reasons.join(', ')}>
                    {s.reasons.join(', ')}
                  </span>,
                  share(s.weight_pct),
                  s.pnl_krw === null || s.pnl_krw === undefined ? none : <span className={tone(s.pnl_krw)}>{signedWon(s.pnl_krw)}</span>,
                ],
              }))}
            />
          </div>
        )}

        {disclosures && !!disclosures.risk.length && (
          <div className="pr-block">
            <h3 className="pr-sub">최근 {disclosures.risk_days}일 위험 공시</h3>
            <DataTable
              grid
              label="보유 종목 위험 공시"
              columns={[
                { label: '접수일' },
                { label: '종목' },
                { label: '공시명' },
                { label: '위험 낱말', detail: true },
              ]}
              rows={disclosures.risk.map((d) => ({
                key: d.rcept_no,
                tone: 'diff',
                cells: [
                  short(d.date),
                  d.name,
                  <a href={d.url} target="_blank" rel="noreferrer" className="clip" title={d.report_nm}>
                    {d.report_nm}
                  </a>,
                  d.risk_words.join(', '),
                ],
              }))}
            />
          </div>
        )}

        {disclosures && !!disclosures.recent.length && (
          <div className="pr-block">
            <details className="pr-fold">
              <summary>
                최근 {disclosures.recent_days}일 보유 종목 공시 {disclosures.recent_count}건 보기
              </summary>
              <DataTable
                grid
                label="최근 보유 종목 공시"
                columns={[
                  { label: '접수일' },
                  { label: '종목' },
                  { label: '공시명' },
                  { label: '구분', end: true, detail: true },
                ]}
                rows={disclosures.recent.map((d) => ({
                  key: d.rcept_no,
                  tone: d.is_risk ? 'diff' : undefined,
                  cells: [
                    short(d.date),
                    d.name,
                    <a href={d.url} target="_blank" rel="noreferrer" className="clip" title={d.report_nm}>
                      {d.report_nm}
                    </a>,
                    <Badge tone={d.is_risk ? 'bad' : 'none'}>{d.is_risk ? '위험' : '일반'}</Badge>,
                  ],
                }))}
              />
            </details>
          </div>
        )}

        {!!f.liquidity.length && (
          <div className="pr-block">
            {liquidityCaution ? (
              <>
                <h3 className="pr-sub">종목별 청산 소요일</h3>
                <LiquidityTable rows={f.liquidity} line={t.liquidation_days} />
              </>
            ) : (
              <details className="pr-fold">
                <summary>
                  종목별 청산 소요일 표 보기 ({slowest ? '최대 ' + (slowest.days! < 0.1 ? '0.1일 미만' : slowest.days!.toFixed(1) + '일') : f.liquidity.length + '종목'})
                </summary>
                <LiquidityTable rows={f.liquidity} line={t.liquidation_days} />
              </details>
            )}
          </div>
        )}
      </Section>

      {/* Section 5: Rebalancing proposal and manual checks. */}
      <Section id="pr-sec-5" no={5} name="리밸런싱 제안과 점검할 것" status={reb.needed ? 'caution' : 'ok'}>
        <Prose lines={[c.rebalance]} />

        {!!reb.trades.length && (
          <>
            <div className="pr-block">
              <h3 className="pr-sub">줄일 종목</h3>
              <DataTable
                grid
                label="줄일 종목"
                columns={[
                  { label: '종목' },
                  { label: '지금', numeric: true, detail: true },
                  { label: '제안 뒤', numeric: true },
                  { label: '매도', numeric: true },
                  { label: '금액', numeric: true, detail: true },
                ]}
                rows={reb.trades.map((x) => ({
                  key: x.symbol,
                  cells: [x.name, share(x.weight_pct), share(x.after_weight_pct), x.sell_qty + '주', won(Math.round(x.amount_krw))],
                }))}
              />
            </div>

            <div className="pr-before-after">
              <div>
                <h3 className="pr-sub">지금 비중</h3>
                <WeightBar parts={weights({}, totals.cash_pct)} label="지금의 비중" />
              </div>
              <div>
                <h3 className="pr-sub">제안 뒤 비중</h3>
                <WeightBar parts={weights(after, reb.cash_pct_after)} label="제안 뒤의 비중" />
              </div>
            </div>

            <div className="pr-block">
              <h3 className="pr-sub">제안 전후 위험 지표 비교</h3>
              <DataTable
                grid
                label="제안 전과 후의 위험 지표"
                columns={[
                  { label: '위험 지표' },
                  { label: '지금', numeric: true },
                  { label: '제안 뒤', numeric: true },
                  { label: '기준', numeric: true, detail: true },
                ]}
                rows={compare.map(([name, nowVal, thenVal, line]) => ({
                  key: name,
                  cells: [name, nowVal, <strong>{thenVal}</strong>, line],
                }))}
              />
            </div>
          </>
        )}

        {!!body.checks.length && (
          <div className="pr-block">
            <h3 className="pr-sub">직접 점검할 것</h3>
            <ul className="wr-points pr-checks">
              {body.checks.map((line) => (
                <li key={line}>{line}</li>
              ))}
            </ul>
          </div>
        )}
      </Section>

      {/* Appendix and metadata footer */}
      <footer className="pr-doc-foot">
        <details className="pr-fold">
          <summary>부록: 위험 기준과 근거 자료{sources.length ? ' (' + sources.length + '건)' : ''}</summary>
          <div className="pr-appendix">
            <dl className="pr-criteria">
              <div>
                <dt>집중 위험</dt>
                <dd>
                  한 종목 {t.top_stock_pct}% 초과, 한 테마 {t.top_theme_pct}% 초과
                </dd>
              </div>
              <div>
                <dt>동조 위험</dt>
                <dd>
                  60거래일 상관 {t.correlation} 이상 쌍의 비중 합 {t.correlated_pct}% 초과
                </dd>
              </div>
              <div>
                <dt>변동 위험</dt>
                <dd>
                  하루 변동 평가자산의 {t.swing_pct}% 초과, 95% 하루 손실 한도 초과, 최대 낙폭 {t.drawdown_pct}% 초과
                </dd>
              </div>
              <div>
                <dt>시장 위험</dt>
                <dd>
                  베타 {t.beta} 초과, 시나리오 손실 하루 손실 한도의 {t.scenario_limit_multiple}배 초과
                </dd>
              </div>
              <div>
                <dt>유동성과 고유 위험</dt>
                <dd>일 거래량 10% 기준 청산 {t.liquidation_days}일 초과, 거래 상태 경고 또는 30일 이내 위험 공시</dd>
              </div>
            </dl>
            {!!sources.length && (
              <div className="pr-sources">
                <h4 className="pr-sub">인용 자료</h4>
                <ul>
                  {sources.map((s) => (
                    <li key={s.url + s.title}>
                      <a href={s.url} target="_blank" rel="noreferrer">
                        {s.title}
                      </a>
                      {s.date && <small>{s.date}</small>}
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        </details>
        <p className="muted wr-foot">
          숫자와 리밸런싱의 종목, 수량은 서버가 규칙으로 계산했고 문장은 {report.writer === 'rule' || !report.writer ? '서버의 규칙이' : report.writer + '가'} 썼습니다. 기준은 눈에 띄게 하려고 둔 선입니다. 이 리포트는 주문을 내지 않습니다.
          {report.warnings?.includes('themes') ? ' 테마 쏠림은 아직 읽지 않아 계산하지 않았습니다.' : ''}
          {report.warnings?.includes('disclosures') ? ' 공시는 DART 키를 등록하면 함께 읽습니다.' : ''} 잔고 기준 {f.as_of ? stamp(f.as_of) : '미확인'}, 작성 {stamp(report.finished_at)}.
        </p>
      </footer>
    </article>
  )
}

function LiquidityTable({ rows, line }: { rows: Facts['liquidity']; line: number }) {
  return (
    <DataTable
      grid
      label="종목별 청산에 걸리는 날"
      columns={[
        { label: '종목' },
        { label: '보유', numeric: true },
        { label: '20일 평균 거래량', numeric: true, detail: true },
        { label: '파는 데 걸리는 날', numeric: true },
      ]}
      rows={rows.map((x) => ({
        key: x.symbol,
        tone: x.days !== null && x.days > line ? 'diff' : undefined,
        cells: [
          x.name,
          x.qty.toLocaleString('ko-KR') + '주',
          x.avg_volume === null ? none : x.avg_volume.toLocaleString('ko-KR') + '주',
          x.days === null ? none : x.days < 0.1 ? '0.1일 미만' : x.days.toFixed(1) + '일',
        ],
      }))}
    />
  )
}

export function PortfolioReport({ params }: { params: URLSearchParams }) {
  const { report, failed, none: nothing } = useOpened('portfolio', params)
  const ready = report?.status === 'done' && report.kind === 'portfolio' && report.facts
  const facts = ready ? (report.facts as unknown as Facts) : null
  return (
    <Frame
      screen="holdingsReport"
      title="포트폴리오 종합 리포트"
      params={params}
      caption={facts ? '계좌 ' + facts.accounts + '개 합산, 보유 ' + facts.holdings.length + '종목' : ''}
    >
      <ReportState report={report} failed={failed} none={nothing} name="포트폴리오 리포트" />
      {ready && <Portfolio report={report} />}
    </Frame>
  )
}
