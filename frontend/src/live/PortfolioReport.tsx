import type { ReactNode } from 'react'
import { Bar } from '@visx/shape'
import { won } from '../orders'
import { DataTable } from '../strategy/Table'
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
interface Source { title: string; date: string; url: string; source: string }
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
  disclosures?: { as_of?: string; recent_days: number; risk_days: number; checked: Named[]; unchecked: Named[]; recent_count: number; recent: Filing[]; risk: Filing[] } | null
  versus: { points: { label: string; mine: number; kospi: Metric }[]; mine_pct: Metric; kospi_pct: Metric } | null
  risk: Risk
  correlation: { pairs: { a: string; b: string; value: number }[] } | null
  liquidity: (Named & { avg_volume: Metric; days: Metric })[]
  specific: (Named & { reasons: string[]; weight_pct: Metric })[]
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
const riskStatus = { caution: '주의', ok: '기준 안', unknown: '미판정' }
function Section({ title, children }: { title: string; children: ReactNode }) {
  return <section className="pf-section" aria-label={title}><h2>{title}</h2><div>{children}</div></section>
}
function Evidence({ name, children }: { name: string; children: ReactNode }) {
  return <details className="pf-evidence"><summary>{name}</summary><div>{children}</div></details>
}
function Metrics({ rows }: { rows: [string, string][] }) {
  return <dl className="pf-metrics">{rows.map(([name, value]) => <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}</dl>
}
function Basis({ scope, date }: { scope: string; date?: string }) {
  return <p className="pf-note">{scope}{date && ' / 기준 ' + dateOnly(date)}</p>
}
function FilingTable({ rows, label }: { rows: Filing[]; label: string }) {
  return <DataTable grid label={label} columns={[{ label: '종목' }, { label: '공시 원문', wide: true }, { label: '접수일' }]}
    rows={rows.map(d => ({ key: d.rcept_no, cells: [d.name, <a href={link(d.url)} target="_blank" rel="noreferrer" title={d.report_nm}>{d.report_nm}</a>, dateOnly(d.date)] }))} />
}
function Portfolio({ report }: { report: ReportDetail }) {
  const f = report.facts as unknown as Facts
  const body = report.body as unknown as Body
  const { totals, risk, rebalance, limits, themes, disclosures } = f
  const names = Object.fromEntries(f.holdings.map(h => [h.symbol, h.name]))
  const theme = themes?.rows[0]
  const largest = f.holdings[0]
  const pairs = f.correlation?.pairs ?? []
  const holdingCount = f.holdings.length
  const common = pairs.length === holdingCount * (holdingCount - 1) / 2
  const refreshFailed = report.warnings?.some(warning => warning.startsWith('disclosures:'))
  const scenarios: [string, Metric][] = [
    ['코스피 5% 하락', risk.market_drop_krw],
    ['최대 종목 30% 하락', risk.top_stock_drop_krw],
    ['최대 테마 10% 하락', risk.top_theme_drop_krw],
  ]
  const maxLoss = Math.max(...scenarios.map(([, value]) => value ?? 0), 1)
  const sources = (report.sources ?? []) as Source[]
  const after = rebalance.after
  const riskByKey = Object.fromEntries(body.risks.map(r => [r.key, r.name]))
  const status = (r: Body['risks'][number]) => r.key === 'correlation' && !common && r.status === 'ok' ? 'unknown' : r.status
  const review = body.risks.filter(r => status(r) === 'caution')
  const gaps = body.risks.filter(r => status(r) === 'unknown')
  const beyond = theme && theme.weight_pct != null && theme.weight_pct > f.thresholds.top_theme_pct
  const compare: [string, Metric, Metric, (v: Metric) => string][] = after ? [
    ['현금 비중', totals.cash_pct, rebalance.cash_pct_after, pct],
    ['최대 종목 비중', risk.top_stock_pct, after.top_stock_pct, pct],
    ['최대 테마 비중', risk.top_theme_pct, after.top_theme_pct, pct],
    ['동조 종목 비중', common ? risk.correlated_pct : null, after.correlated_pct, pct],
    ['하루 변동 폭', risk.swing_krw, after.swing_krw, money],
    ['95% 하루 손실', risk.var_krw, after.var_krw, money],
    ['코스피 5% 하락 손실', risk.market_drop_krw, after.market_drop_krw, money],
  ] : []
  return <article className="pf-report">
    <header className="pf-lead">
      <p className="pf-dateline">{f.as_of ? '잔고 기준 ' + stamp(f.as_of) : '잔고 기준일 미확인'}<span>계좌 {f.accounts}개 합산</span></p>
      <h2>{body.priority ?? body.conclusion}</h2>
      {!largest ? <p>{body.summary}</p> :
        f.specific.length > 0 ? <p>거래 제약이나 위험 공시가 있는 종목은 비중 조정안에서 제외했습니다. 거래 상태와 공시 원문을 함께 확인하세요.</p> :
        gaps.length > 0 ? <p>{gaps.map(r => r.name).join(', ')} 위험은 자료가 부족해 판정하지 못했습니다.</p> : null}
      {largest && <dl className="pf-totals">{([
        ['평가자산', money(totals.equity_krw)], ['보유 종목', count(f.holdings.length, '개')],
        ['현금 비중', pct(totals.cash_pct)], ['평가손익', pnl(totals.pnl_krw)],
      ] as const).map(([name, value]) => <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}</dl>}
    </header>
    {largest && <>
      <Section title="어디에 위험이 모였나">
        <p>{beyond ? theme.stocks.length + '개 보유 종목이 ' + theme.name + ' 테마에 함께 편입돼 테마 비중 기준을 넘었습니다.' :
          risk.top_stock_pct != null && risk.top_stock_pct > f.thresholds.top_stock_pct ? '가장 큰 종목의 비중이 점검 기준을 넘었습니다. 이 종목의 가격 변동이 계좌 손익에 얼마나 반영되는지 확인하세요.' :
          review.length ? '현재 보유 구성에서 주의할 항목은 ' + review.map(r => r.name).join(', ') + '입니다.' :
          '종목과 테마별로 묶어 현재 보유 구성의 쏠림을 살폈습니다.'}</p>
        {f.specific.length > 0 && gaps.length > 0 && <p className="pf-note">{gaps.map(r => r.name).join(', ')} 위험은 자료가 부족해 판정하지 못했습니다.</p>}
        <Metrics rows={[
          [largest.name + ' 비중', pct(largest.weight_pct)], ['상위 3종목 비중', pct(risk.top3_pct)],
          [theme ? theme.name + ' 테마 비중' : '최대 테마 비중', pct(risk.top_theme_pct)],
        ]} />
        <Basis scope="비중은 현금을 포함한 전체 평가자산을 기준으로 합니다." />
        <Evidence name="종목별 비중과 평가손익">
          <DataTable grid label="종목별 비중과 평가손익" columns={[{ label: '종목' }, { label: '수량', numeric: true }, { label: '비중', numeric: true }, { label: '평가손익', numeric: true }]}
            rows={f.holdings.map(h => ({ key: h.symbol, cells: [h.name, count(h.qty, '주'), pct(h.weight_pct), pnl(h.pnl_krw)] }))} />
        </Evidence>
        <Evidence name="테마별 보유 종목">
          {!themes ? <p>테마 편입 자료를 조회하지 못했습니다.</p> : <>
            <Basis scope={'한 종목이 여러 테마에 포함돼 비중의 합계가 100%를 넘을 수 있습니다. 전체 ' + themes.count + '개 중 ' + themes.rows.length + '개를 표시합니다.'} date={themes.as_of} />
            {themes.rows.length > 0 && <DataTable grid label="테마별 보유 종목" columns={[{ label: '테마' }, { label: '편입 종목 수', numeric: true }, { label: '비중', numeric: true }]}
              rows={themes.rows.map(t => ({ key: t.theme_code, cells: [t.name, count(t.stocks.length, '개'), pct(t.weight_pct)] }))} />}
            {themes.rows.map(t => <p key={t.theme_code} className="pf-note"><strong>{t.name}</strong> {t.stocks.map(s => s.name).join(', ')}</p>)}
            {themes.unmapped.length > 0 && <p className="pf-note">연결된 테마가 없는 종목은 {themes.unmapped.join(', ')}입니다.</p>}
          </>}
        </Evidence>
        <Evidence name="여섯 위험의 판정 근거">
          <ul className="pf-risklist">{body.risks.map(r => <li key={r.key}>
            <strong>{r.name}</strong><span className={'pf-status ' + status(r)}>{riskStatus[status(r)]}</span>
            <p>{r.key === 'correlation' && !common ? '종목 간 상관을 계산할 공통 일봉이 부족합니다.' : r.now}</p><small>판정 기준 {r.line}</small>
          </li>)}</ul>
          {pairs.length > 0 && <DataTable grid label="종목 간 수익률 상관" columns={[{ label: '종목' }, { label: '비교 종목' }, { label: '상관계수', numeric: true }]}
            rows={pairs.map(p => ({ key: p.a + ':' + p.b, cells: [names[p.a], names[p.b], p.value.toFixed(2)] }))} />}
          <Basis scope="수익률 상관은 최근 최대 60거래일 중 두 종목에 공통으로 관측된 40일 이상을 사용합니다." />
        </Evidence>
      </Section>
      <Section title="하락하면 얼마나 줄어드나">
        <p>현재 보유 수량으로 세 가지 하락 상황을 각각 가정했습니다. 아래 금액은 각 상황에서 줄어드는 평가자산입니다.</p>
        <figure className="pf-loss" aria-label="상황별 가정 손실"><figcaption>하락 가정별 손실</figcaption>
          {scenarios.map(([label, value]) => <div key={label}><span>{label}</span><strong>{money(value)}</strong>
            {value != null && <svg viewBox="0 0 100 6" preserveAspectRatio="none" aria-hidden="true"><Bar width={100} height={6} fill="var(--pf-track)" /><Bar width={100 * value / maxLoss} height={6} fill="var(--pf-teal)" /></svg>}
          </div>)}
        </figure>
        <Basis scope={risk.beta == null ? '코스피와 견줄 가격 기록이 부족해 시장 민감도를 측정하지 못했습니다.' : '코스피 하락 시나리오는 과거 가격에서 추정한 시장 민감도(베타 ' + risk.beta.toFixed(2) + ')를 적용합니다.'} />
        {Boolean(f.unpriced?.length) && <p className="pf-note">일봉 기록이 부족한 종목은 {f.unpriced!.join(', ')}입니다.</p>}
        <Evidence name="과거 변동과 손실 한도">
          <Metrics rows={[['14일 평균 진폭 기준 하루 변동', money(risk.swing_krw)], ['95% 하루 손실 추정', money(risk.var_krw)], ['계좌의 최대 낙폭', pct(f.max_drawdown_pct)], ['하루 손실 한도', money(limits.daily_loss_limit_krw)], ['가장 큰 한도 사용률', pct(limits.worst_used_pct)], ['켜진 전략의 배정 예산', money(limits.assigned_budget_krw)], ['매수 가능액', money(limits.buying_power_krw)]]} />
          <p>하루 변동은 종목별 평균 진폭에 현재 수량을 곱해 합산합니다. 하루 손실 추정은 최근 최대 60거래일의 가격 변동을 현재 수량에 적용한 손익의 하위 5%입니다.</p>
          <p>계좌 낙폭은 기록된 평가자산에서 입출금을 제외해 계산합니다.{f.equity_days.length > 0 && ' 기록 기간은 ' + dateOnly(f.equity_days[0].date) + '부터 ' + dateOnly(f.equity_days[f.equity_days.length - 1].date) + '까지입니다.'} 한도 사용률은 한도가 있는 계좌의 손실을 해당 계좌들의 한도 합계와 비교합니다.</p>
          {!!limits.days.length && <DataTable grid label="날짜별 한도 사용률" columns={[{ label: '날짜' }, { label: '한도 사용률', numeric: true }]} rows={limits.days.map(d => ({ key: d.date, cells: [dateOnly(d.date), pct(d.used_pct)] }))} />}
        </Evidence>
        <Evidence name="시장 대비 성과와 유동성">
          <p>{body.chapters.versus}</p>
          {f.versus?.points.length ? <DataTable grid label="주별 누적 지수" columns={[{ label: '주' }, { label: '계좌 지수', numeric: true }, { label: '코스피 지수', numeric: true }]}
            rows={f.versus.points.map(p => ({ key: p.label, cells: [p.label, p.mine.toFixed(1), p.kospi == null ? '미측정' : p.kospi.toFixed(1)] }))} /> : null}
          <Basis scope="청산 소요일은 최근 20거래일 평균 거래량의 10%씩 매일 팔 수 있다고 가정합니다." />
          <DataTable grid label="종목별 청산 소요일" columns={[{ label: '종목' }, { label: '평균 거래량', numeric: true }, { label: '청산 소요일', numeric: true }]} rows={f.liquidity.map(s => ({ key: s.symbol, cells: [s.name, count(s.avg_volume, '주'), s.days == null ? '미측정' : s.days < 0.1 ? '0.1일 미만' : s.days.toFixed(1) + '일'] }))} />
        </Evidence>
      </Section>
      <Section title="거래 상태와 공시">
        {f.specific.length > 0 && <ul className="pf-issues">{f.specific.map(s => <li key={s.symbol}><strong>{s.name}</strong> {s.reasons.join(', ')}</li>)}</ul>}
        {disclosures ? <>
          <p>조회한 보유 종목 {disclosures.checked.length}개의 최근 {disclosures.recent_days}일 공시는 {disclosures.recent_count}건입니다. 최근 {disclosures.risk_days}일 공시 중 제목에 위험 관련 단어가 있는 공시는 {disclosures.risk.length}건입니다.</p>
          {refreshFailed && <p className="pf-note">공시 갱신이 완료되지 않아 마지막으로 저장한 조회 결과를 표시합니다.</p>}
          {disclosures.unchecked.length > 0 && <p className="pf-note">공시 미조회 종목은 {disclosures.unchecked.map(s => s.name).join(', ')}입니다.</p>}
          {!!disclosures.risk.length && <Evidence name={'위험 관련 공시 ' + disclosures.risk.length + '건'}><FilingTable rows={disclosures.risk} label="위험 관련 공시" /></Evidence>}
          {!!disclosures.recent.length && <Evidence name={'최근 공시 ' + disclosures.recent.length + '건 보기'}><FilingTable rows={disclosures.recent} label="최근 공시" /></Evidence>}
          {disclosures.as_of && <Basis scope="DART 조회 시점 중 가장 오래된 기록" date={disclosures.as_of} />}
        </> : <p>보유 종목의 DART 공시를 조회하지 못했습니다.</p>}
      </Section>
      <Section title="비중을 조정한다면">
        <p>{rebalance.trades.length ? '현재 가격에 다음 수량을 줄이고 그 금액을 현금으로 보유하는 경우입니다. 계산에서 수수료와 세금은 제외했습니다.' :
          rebalance.needed ? '점검 기준을 넘은 항목이 있지만 계산된 비중 조정안은 없습니다.' : '현재 판정 결과에서 제시된 비중 조정안은 없습니다.'}</p>
        {rebalance.trades.length > 0 && <>
          <DataTable grid label="가정한 조정 수량" columns={[{ label: '종목' }, { label: '줄일 수량', numeric: true }, { label: '조정 전', numeric: true }, { label: '조정 후', numeric: true }]}
            rows={rebalance.trades.map(t => ({ key: t.symbol, cells: [t.name, count(t.sell_qty, '주'), pct(t.weight_pct), pct(t.after_weight_pct)] }))} />
          <p>현금으로 남는 금액은 {money(rebalance.freed_krw)}입니다.{rebalance.unresolved?.length ? ' 조정 후에도 주의할 항목은 ' + rebalance.unresolved.map(key => riskByKey[key] ?? key).join(', ') + '입니다.' : ''}</p>
          {after && <Evidence name="조정 전후 위험 비교"><DataTable grid label="조정 전후 위험 비교" columns={[{ label: '항목' }, { label: '현재', numeric: true }, { label: '조정 후', numeric: true }]}
            rows={compare.map(([name, now, next, format]) => ({ key: name, cells: [name, format(now), format(next)] }))} /></Evidence>}
        </>}
        {body.checks.length > 0 && <ul className="pf-checks">{body.checks.map(line => <li key={line}>{line}</li>)}</ul>}
      </Section>
    </>}
    <footer className="pf-footer">
      <Evidence name="근거 자료와 작성 기록">
        <p>작성 {stamp(report.finished_at)} / {writerNames[report.writer ?? ''] ?? '서버 규칙'}</p>
        {sources.length ? <ul>{sources.map(s => <li key={s.url}><a href={link(s.url)} target="_blank" rel="noreferrer">{s.title}</a> <small>{s.source} {dateOnly(s.date)}</small></li>)}</ul> : <p>저장된 외부 원문 링크가 없습니다.</p>}
      </Evidence>
    </footer>
  </article>
}

export function PortfolioReport({ params }: { params: URLSearchParams }) {
  const { report, failed, none: nothing } = useOpened('portfolio', params)
  const ready = report?.status === 'done' && report.kind === 'portfolio' && report.facts && report.body
  return <Frame screen="holdingsReport" title={ready ? report.title : '포트폴리오 종합 리포트'} params={params} caption="">
    <ReportState report={report} failed={failed} none={nothing} name="포트폴리오 리포트" />
    {ready && <Portfolio report={report} />}
  </Frame>
}
