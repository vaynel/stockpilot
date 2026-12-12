import { ReportView } from './ReportView'
import { PortfolioIndicators } from './PortfolioIndicators'
import { ChartBands, chartValue } from '../ChartTooltip'
import type { ReactNode } from 'react'
import { useChartWidth } from './useChartWidth'
import { Bar, LinePath } from '@visx/shape'
import { won } from '../orders'
import { Frame } from '../workspace/Frame'
import { stamp } from './api'
import { ReportState, useOpened, writerNames } from './Reports'
import type { ReportDetail } from './Reports'
import './portfolio-report.css'

type Metric = number | null | undefined
interface Named { symbol: string; name: string }
interface Holding extends Named { qty: number; value_krw: number; pnl_krw: number; weight_pct: Metric }
interface Theme { theme_code: string; name: string; weight_pct: Metric; stocks: Named[] }
interface Filing extends Named { rcept_no: string; date: string; report_nm: string; url: string; risk_words: string[] }
interface Highlight extends Named { report_nm: string; url: string; date: string; note?: string }
interface Digest { groups: { label: string; count: number }[]; highlights: Highlight[] }
interface Risk {
  top_stock_pct: Metric; top3_pct: Metric; effective_count: Metric; correlated_pct: Metric
  top_theme_pct?: Metric; top_theme?: string | null; top_theme_drop_krw?: Metric
  swing_krw: Metric; swing_pct: Metric; var_krw: Metric; beta: Metric; market_drop_krw: Metric; top_stock_drop_krw: Metric
}
interface Facts {
  as_of: string | null
  accounts: number
  thresholds: Record<string, number>
  totals: { equity_krw: Metric; stock_pct: Metric; cash_pct: Metric; pnl_krw: Metric }
  holdings: Holding[]
  unpriced?: string[]
  themes?: { as_of?: string; count: number; rows: Theme[]; unmapped: string[] } | null
  disclosures?: { as_of?: string; recent_days: number; risk_days: number; checked: Named[]; unchecked: Named[]; recent_count: number; recent: Filing[]; risk: Filing[]; digest?: Digest } | null
  versus: { base_date?: string | null; points: { label: string; mine: number; kospi: Metric }[]; mine_pct: Metric; kospi_pct: Metric } | null
  risk: Risk
  correlation: { pairs: { a: string; b: string; value: number }[] } | null
  liquidity: (Named & { avg_volume: Metric; days: Metric })[]
  specific: (Named & { reasons: string[]; states?: string[]; weight_pct: Metric })[]
  equity_days: { date: string; drawdown_pct: Metric }[]
  max_drawdown_pct: Metric
  limits: { daily_loss_limit_krw: Metric; limited_accounts?: number; days: { date: string; used_pct: Metric }[]; worst_used_pct: Metric; buying_power_krw?: Metric; assigned_budget_krw?: Metric }
  rebalance: {
    needed: boolean
    trades: (Named & { sell_qty: number; amount_krw: number; weight_pct: Metric; after_weight_pct: Metric })[]
    freed_krw: Metric; cash_pct_after: Metric; after: Risk | null; unresolved?: string[]; planned?: Record<string, number>
  }
}
interface Body {
  priority?: string; conclusion: string; summary: string
  risks: { key: string; name: string; now: string; line: string; status: 'caution' | 'ok' | 'unknown' }[]
  chapters: Record<string, string>
  checks: string[]
}

const pct = (value: Metric) => value == null ? '미측정' : value.toFixed(1) + '%'
const money = (value: Metric) => value == null ? '미측정' : won(Math.round(value))
const pnl = (value: Metric) => value == null ? '미측정' : (value > 0 ? '+' : value < 0 ? '−' : '') + money(Math.abs(value))
const count = (value: Metric, unit: string) => value == null ? '미측정' : value.toLocaleString('ko-KR') + unit
const dateOnly = (date: string) => date.slice(0, 10).replaceAll('-', '.')
const link = (url: string) => /^https?:\/\//i.test(url) ? url : undefined
type ChartRow = { label: string; value: Metric; muted?: boolean }

function Chart({ title, rows, max, format, note }: { title: string; rows: ChartRow[]; max: number; format: (value: Metric) => string; note: string }) {
  return <figure className="pf-chart" aria-label={title}>
    <figcaption>{title}</figcaption>
    {rows.map((r, i) => <div className="pf-bar" key={i} {...chartValue(r.label + ' ' + format(r.value))}>
      <span>{r.label}</span><strong>{format(r.value)}</strong>
      {r.value != null && <svg aria-hidden="true" viewBox="0 0 100 6" preserveAspectRatio="none">
        <Bar width={100} height={6} fill="var(--pf-track)" />
        <Bar width={Math.min(100, Math.max(0, r.value) / max * 100)} height={6} fill={r.muted ? '#859ba9' : 'var(--pf-teal)'} />
      </svg>}
    </div>)}
    <small>{note}</small>
  </figure>
}

function PerformanceChart({ series }: { series: NonNullable<Facts['versus']> }) {
  const [ref, width] = useChartWidth()
  const points = series.points
  const hasMarket = points.some(p => p.kospi != null)
  const values = points.flatMap(p => p.kospi == null ? [p.mine] : [p.mine, p.kospi])
  const low = Math.min(100, ...values)
  const high = Math.max(100, ...values)
  const y = (value: number) => high === low ? 44 : 80 - 72 * (value - low) / (high - low)
  const ticks = [...new Set([low, 100, high])].filter(v => v === 100 || Math.abs(y(v) - y(100)) >= 15)
  const left = Math.max(...ticks.map(v => v.toFixed(1).length * 8)) + 8
  const x = (i: number) => left + i * (width - left - 4) / Math.max(1, points.length - 1)
  const last = points[points.length - 1]
  const description = points.map(p => p.label + ' 계좌 ' + p.mine.toFixed(1) + (p.kospi != null ? ', 코스피 ' + p.kospi.toFixed(1) : '')).join('. ')
  return <figure className="pf-chart pf-trend" aria-label="주별 계좌와 코스피 추이">
    <figcaption>주별 누적 성과</figcaption>
    <div className="pf-legend"><span>계좌 {last.mine.toFixed(1)}</span>{hasMarket && <span>코스피 {last.kospi == null ? '미측정' : last.kospi.toFixed(1)}</span>}</div>
    <div ref={ref}><svg width={width} height={88} role="img" aria-label={description}>
      {ticks.map(v => <text key={v} x={left - 6} y={y(v) + 3} textAnchor="end" fill="var(--secondary)" fontSize={11}>{v.toFixed(1)}</text>)}
      <line x1={left} x2={width} y1={y(100)} y2={y(100)} stroke="#ccd6db" />
      {hasMarket && <LinePath data={points} defined={p => p.kospi != null} x={(_, i) => x(i)} y={p => y(p.kospi!)} stroke="#738696" strokeWidth={1.8} strokeDasharray="4 3" vectorEffect="non-scaling-stroke" />}
      <LinePath data={points} x={(_, i) => x(i)} y={p => y(p.mine)} stroke="var(--pf-teal)" strokeWidth={2.3} vectorEffect="non-scaling-stroke" />
      <ChartBands labels={points.map(p => p.label + '\n계좌 ' + p.mine.toFixed(1) + (hasMarket ? '\n코스피 ' + (p.kospi == null ? '미측정' : p.kospi.toFixed(1)) : ''))} start={left} end={width - 4} height={88} />
    </svg></div>
    <div className="pf-dates" style={{ paddingLeft: left }}><span>{points[0].label}</span><span>{last.label}</span></div>
    <small>{series.base_date ? dateOnly(series.base_date) + ' 기준값 100' : '기간 시작 기준값 100'}</small>
  </figure>
}

function Section({ title, children, chart, chartFirst }: { title: string; children: ReactNode; chart?: ReactNode; chartFirst?: boolean }) {
  if (chartFirst) return <section className="pf-section pf-illustrated pf-weight-section" aria-label={title}>
    <h2>{title}</h2>{chart}<div className="pf-copy">{children}</div>
  </section>
  return <section className={'pf-section' + (chart ? ' pf-illustrated' : '')} aria-label={title}>
    <div className="pf-copy"><h2>{title}</h2>{children}</div>{chart}
  </section>
}

function stockWeights(f: Facts): ChartRow[] {
  const first = f.holdings.slice(0, 3)
  const rest = f.holdings.slice(first.length)
  const rows: ChartRow[] = first.map(h => ({ label: h.name, value: h.weight_pct }))
  if (rest.length) {
    const total = rest.reduce<number | null>((sum, h) => sum == null || h.weight_pct == null ? null : sum + h.weight_pct, 0)
    rows.push({ label: '그 밖의 ' + rest.length + '종목', value: total, muted: true })
  }
  rows.push({ label: '현금', value: f.totals.cash_pct, muted: true })
  return rows
}

function exposureText(f: Facts) {
  const top = f.holdings[0]
  const theme = f.themes?.rows[0]
  const stockOver = top.weight_pct != null && top.weight_pct > f.thresholds.top_stock_pct
  const paired = (f.correlation?.pairs ?? []).filter(p => p.value > f.thresholds.correlation).sort((a, b) => b.value - a.value)[0]
  const names = Object.fromEntries(f.holdings.map(h => [h.symbol, h.name]))
  const lines = [
    f.holdings.length === 1 ? '주식으로 보유한 자금은 모두 ' + top.name + ' 한 종목의 가격에 따라 움직입니다.' :
    stockOver ? top.name + '의 비중이 단일 종목 기준을 넘었습니다. 이 종목의 등락은 작은 비중의 보유 종목보다 계좌 손익에 더 크게 반영됩니다.' :
    top.weight_pct == null ? '종목별 평가 비중을 구할 수 없어 한 종목에 얼마나 쏠렸는지 판단하기 어렵습니다.' :
    '최대 보유 종목인 ' + top.name + '의 비중은 단일 종목 점검 기준 안에 있습니다.',
  ]
  if (theme) {
    const stocks = theme.stocks.slice(0, 3).map(s => s.name).join(', ')
    const members = stocks + (theme.stocks.length > 3 ? ' 외 ' + (theme.stocks.length - 3) + '종목' : '')
    if (theme.stocks.length > 1) lines.push(theme.name + ' 테마에는 ' + members + ' 등이 함께 들어 있어 이 테마가 일제히 내리면 손실이 여러 보유분에 겹칠 수 있습니다.')
    else lines.push('가장 비중이 큰 ' + theme.name + ' 테마의 보유분은 ' + stocks + ' 한 종목입니다.')
  } else if (!f.themes) lines.push('테마 편입 자료를 조회하지 못했습니다.')
  else lines.push('보유 종목 중 증권사의 테마 분류에 연결된 종목이 없습니다.')
  if (paired) lines.push('최근 ' + (names[paired.a] ?? paired.a) + ', ' + (names[paired.b] ?? paired.b) + '의 일간 수익률 상관계수는 ' + paired.value.toFixed(2) + '로 높아 두 종목의 등락이 서로 상쇄되는 효과가 작았습니다.')
  return lines
}

function FilingBrief({ f, refreshFailed }: { f: Facts; refreshFailed: boolean }) {
  const d = f.disclosures
  if (!d) return <p>보유 종목의 DART 공시를 조회하지 못했습니다.</p>
  const recent: Highlight[] = d.digest?.highlights ?? d.recent
  const riskFiling = d.risk[0]
  const first = riskFiling && (recent.find(h => h.url === riskFiling.url) ?? riskFiling)
  const highlights: Highlight[] = first ? [first, ...recent.filter(h => h.url !== first.url)].slice(0, 2) : recent.slice(0, 2)
  const riskWord = riskFiling?.risk_words?.join(', ')
  const groups = d.digest?.groups.slice(0, 2).map(g => g.label + ' ' + g.count + '건').join(', ')
  return <>
    <p>조회한 {d.checked.length}개 종목의 최근 {d.recent_days}일 공시{groups ? ' ' + d.recent_count + '건 중 주요 유형은 ' + groups + '입니다.' : '는 ' + d.recent_count + '건입니다.'}
      {d.risk.length > 0 ? ' 최근 ' + d.risk_days + '일에 확인된 위험 공시 중에는 ' + d.risk[0].name + '의 ' + (riskWord ? '‘' + riskWord + '’ 관련 공시' : '‘' + d.risk[0].report_nm + '’') + '가 있습니다.' :
        d.recent_count > 0 && ' 최근 ' + d.risk_days + '일 동안 조회한 제목에는 위험 관련 단어가 없었습니다.'}</p>
    {highlights.length > 0 && <ul className="pf-filings">{highlights.map(h => <li key={h.url}>
      <div><a href={link(h.url)} target="_blank" rel="noreferrer">{h.name} {h.report_nm}</a><time dateTime={h.date}>{dateOnly(h.date)}</time></div>
      {h.note && h.note !== h.report_nm && <p>{h.note}</p>}
    </li>)}</ul>}
    {d.unchecked.length > 0 && <p className="pf-note">공시 미조회 종목은 {d.unchecked.map(s => s.name).join(', ')}입니다.</p>}
    {refreshFailed && <p className="pf-note">공시 갱신이 완료되지 않아 마지막 조회 결과를 사용했습니다.{d.as_of && ' 조회 기준 ' + dateOnly(d.as_of)}</p>}
  </>
}

function Portfolio({ report }: { report: ReportDetail }) {
  const f = report.facts as unknown as Facts
  const body = report.body as unknown as Body
  const { totals, risk, rebalance, limits } = f
  const largest = f.holdings[0]
  const scenarios: ChartRow[] = [
    { label: '코스피 5% 하락', value: risk.market_drop_krw },
    { label: '최대 종목 30% 하락', value: risk.top_stock_drop_krw },
    { label: '최대 테마 10% 하락', value: risk.top_theme_drop_krw },
  ]
  const measured = scenarios.filter((r): r is ChartRow & { value: number } => r.value != null)
  const highest = Math.max(...measured.map(r => r.value), 0)
  const worst = measured.filter(r => r.value === highest)
  const unknown = body.risks.filter(r => r.status === 'unknown').map(r => r.name)
  const names = Object.fromEntries(f.holdings.map(h => [h.symbol, h.name]))
  const riskNames = Object.fromEntries(body.risks.map(r => [r.key, r.name]))
  const after = rebalance.after
  const reductions = rebalance.trades
  const blocked = f.specific.map(s => s.name)
  const planned = Object.entries(rebalance.planned ?? {}).filter(([, qty]) => qty > 0)
  const remains = (rebalance.unresolved ?? []).map(key => riskNames[key] ?? key)
  const slow = f.liquidity.filter(s => s.days != null && s.days > f.thresholds.liquidation_days)
  const unreadVolume = f.liquidity.filter(s => s.days == null)
  const hasState = f.specific.some(s => (s.states ?? s.reasons).length > 0)
  const threshold = limits.daily_loss_limit_krw
  const usableLimit = threshold != null && threshold > 0 && limits.limited_accounts === f.accounts
  return <article className="card report-brief pf-report">
    <header className="pf-lead">
      <p className="pf-dateline">{f.as_of ? '잔고 기준 ' + stamp(f.as_of) : '잔고 기준일 미확인'}<span>계좌 {f.accounts}개 합산</span></p>
      <h2>{body.priority ?? body.conclusion}</h2>
      {!largest ? <p>{body.summary}</p> : blocked.length > 0 ? <p>거래 상태나 위험 공시가 확인된 종목은 비중을 줄이는 계산에서 제외했습니다.</p> :
        unknown.length > 0 && <p>{unknown.join(', ')} 위험은 판정에 필요한 자료가 부족합니다.</p>}
      {largest && <dl className="pf-totals">{([
        ['평가자산', money(totals.equity_krw)], ['보유 종목', count(f.holdings.length, '개')], ['평가손익', pnl(totals.pnl_krw)],
      ] as const).map(([name, value]) => <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}</dl>}
    </header>
    {largest && <>
      <Section title="어디에 위험이 모였나" chartFirst chart={<Chart title="종목과 현금의 비중" rows={stockWeights(f)} max={100} format={pct} note="현금을 포함한 평가자산 전체를 100%로 봅니다." />}>
        {exposureText(f).map(line => <p key={line}>{line}</p>)}
      </Section>
      <Section title="하락하면 얼마나 줄어드나" chart={<Chart title="상황별 가정 손실" rows={scenarios} max={Math.max(highest, 1)} format={money} note="현재 보유량과 가격에서 가정 하나씩 적용한 손실입니다." />}>
        {highest > 0 ? <p>{worst.length === 1 && worst[0] === scenarios[1] && risk.market_drop_krw != null ?
          '현재 보유 비중에서는 ' + largest.name + ' 한 종목의 급락이 코스피 전반의 조정보다 계좌에 더 큰 충격을 줍니다.' :
          worst.length === 1 && worst[0] === scenarios[2] && risk.top_theme ?
          risk.top_theme + '의 구성 종목이 함께 밀리는 경우가 보유분 전체에 가장 큰 손실을 줍니다.' :
          '계산한 하락 가정 중 손실이 가장 큰 경우는 ' + worst.map(r => r.label).join(', ') + '입니다.'}
          {usableLimit && highest > threshold && ' 이 경우에 줄어드는 평가자산은 계좌에 설정된 하루 손실 한도의 ' + (highest / threshold).toFixed(1) + '배입니다.'}</p>
        : measured.length === 0 ? <p>현재 자료로는 세 가지 하락 가정 중 어느 경우의 손실이 가장 클지 비교하기 어렵습니다.</p> : null}
        {risk.beta == null && <p>계좌와 코스피의 수익률을 함께 비교할 기록이나 지수의 변동이 부족해 시장 하락에 따른 손실을 추정하지 못했습니다.</p>}
        {risk.top_theme_drop_krw == null && <p>테마 편입 비중을 확인할 수 없어 테마 하락 시 손실도 계산하지 못했습니다.</p>}
        {risk.var_krw != null ? <p>과거의 일별 가격 변동에 지금 수량을 적용하면 손실이 큰 쪽 5%의 경계는 {money(risk.var_krw)}입니다. 실제 하루 손실은 이 금액을 넘을 수 있습니다.</p> :
          <p>최근 최대 60거래일 중 보유 종목 모두의 가격 변화를 함께 확인한 날이 30일 이상이어야 하루 손실 분포를 추정할 수 있습니다.{!!f.unpriced?.length && ' 일봉이 부족한 종목은 ' + f.unpriced.join(', ') + '입니다.'}</p>}
      </Section>
      <Section title="실제 계좌의 움직임" chart={f.versus && f.versus.points.length > 1 && <PerformanceChart series={f.versus} />}>
        <p>{body.chapters.versus || '연속된 주간 계좌 기록이 부족해 코스피와 수익률을 비교하지 못했습니다.'}</p>
        {f.max_drawdown_pct != null && f.equity_days.length > 1 && <p>{dateOnly(f.equity_days[0].date)}부터 {dateOnly(f.equity_days[f.equity_days.length - 1].date)}까지 입출금을 제외한 계좌가 이전 고점 아래로 가장 깊게 내려간 폭은 {pct(Math.abs(f.max_drawdown_pct))}입니다.</p>}
        {limits.worst_used_pct != null && <p>한도가 있는 계좌에서 하루 손실이 가장 컸던 날에는 설정한 손실 한도의 {pct(limits.worst_used_pct)}를 썼습니다.</p>}
      </Section>
      <Section title="거래 상태와 공시">
        {hasState && <ul className="pf-issues">{f.specific.filter(s => (s.states ?? s.reasons).length > 0).map(s => <li key={s.symbol}><strong>{s.name}</strong> {(s.states ?? s.reasons).join(', ')}</li>)}</ul>}
        {f.specific.some(s => (s.states ?? s.reasons).includes('거래정지')) ? <p>거래정지 종목은 거래가 재개돼야 보유분을 줄일 수 있습니다. 이 종목의 비중은 조정 후에도 남습니다.</p> :
          hasState ? <p>거래소가 주의를 요구하는 보유분은 비중 조정 계산에서 제외했습니다.</p> :
          <p>확인한 거래 상태에는 거래정지나 거래소 경고가 붙은 보유 종목이 없습니다.</p>}
        <FilingBrief f={f} refreshFailed={!!report.warnings?.some(warning => warning.startsWith('disclosures:'))} />
      </Section>
      <Section title="비중을 조정한다면">
        {reductions.length > 0 ? <>
          <p>{reductions.map(t => t.name + ' ' + count(t.sell_qty, '주')).join(', ')}를 줄이고 해당 금액을 현금으로 남기는 가정입니다.
            {after?.top_stock_pct != null && risk.top_stock_pct != null && after.top_stock_pct < risk.top_stock_pct && ' 가장 큰 보유 종목 하나가 계좌 손익에 미치는 영향이 줄어듭니다.'}</p>
          <dl className="pf-adjust"><div><dt>현금 비중 변화</dt><dd>{pct(totals.cash_pct)} → {pct(rebalance.cash_pct_after)}</dd></div>
            {after && <div><dt>최대 종목 비중 변화</dt><dd>{pct(risk.top_stock_pct)} → {pct(after.top_stock_pct)}</dd></div>}</dl>
          {remains.length > 0 && <p>비중을 줄여도 {remains.join(', ')} 위험은 점검 기준 밖에 남습니다.</p>}
          <p className="pf-note">현재 가격 기준의 가정이며 수수료와 세금은 제외했습니다.</p>
        </> : <p>{rebalance.needed ? '점검 기준을 넘은 위험이 있지만, 제약 종목과 계획 물량을 제외한 보유분에서 계산된 비중 조정안은 없습니다.' :
          '현재 판정 결과에서 따로 줄이도록 계산된 보유 종목은 없습니다.'}</p>}
        {planned.length > 0 && <p>자동매매 계획에 배정한 {planned.map(([symbol, qty]) => (names[symbol] ?? symbol) + ' ' + count(qty, '주')).join(', ')}는 조정 대상에서 제외했습니다.</p>}
        {!!slow.length && <p>{slow.map(s => s.name).join(', ')} 보유분은 최근 평균 거래량의 10%씩 매일 판다고 가정해도 {f.thresholds.liquidation_days}거래일 안에 줄이기 어렵습니다.</p>}
        {!!unreadVolume.length && <p className="pf-note">{unreadVolume.map(s => s.name).join(', ')} 보유분은 거래량 기록이 부족해 처분 소요일을 추정하지 못했습니다.</p>}
      </Section>
    </>}
    <footer className="pf-footer"><p>작성 {stamp(report.finished_at)} / {writerNames[report.writer ?? ''] ?? '서버 규칙'}</p></footer>
  </article>
}

export function PortfolioReport({ params }: { params: URLSearchParams }) {
  const { report, failed, none: nothing } = useOpened('portfolio', params)
  const ready = report?.status === 'done' && report.kind === 'portfolio' && report.facts && report.body
  const facts = ready ? (report.facts as unknown as Facts) : null
  const caption = facts ? [facts.as_of ? '잔고 기준 ' + stamp(facts.as_of) : '잔고 기준일 미확인', '계좌 ' + facts.accounts + '개 합산'].join(', ') : ''
  return <Frame screen="holdingsReport" title={ready ? report.title : '포트폴리오 종합 리포트'} params={params} caption={caption}>
    <ReportState report={report} failed={failed} none={nothing} name="포트폴리오 리포트" />
    {ready && <ReportView key={report.report_id} article={<Portfolio report={report} />} indicators={<PortfolioIndicators report={report} />} />}
  </Frame>
}
