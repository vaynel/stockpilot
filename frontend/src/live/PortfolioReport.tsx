import type { ReactNode } from 'react'
import { won } from '../orders'
import { Badge, DataTable, none } from '../strategy/Table'
import { Frame } from '../workspace/Frame'
import { stamp } from './api'
import { ReportState, useOpened } from './Reports'
import type { ReportDetail } from './Reports'

type Status = 'caution' | 'ok' | 'unknown'
interface Holding {
  symbol: string
  name: string
  qty: number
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
  correlation: { symbols: string[]; pairs: { a: string; b: string; value: number }[] } | null
  liquidity: { symbol: string; name: string; qty: number; avg_volume: number | null; days: number | null }[]
  specific: { symbol: string; name: string; reasons: string[]; weight_pct: number | null }[]
  equity_days: { date: string; equity_krw: number; drawdown_pct: number | null }[]
  max_drawdown_pct: number | null
  limits: { daily_loss_limit_krw: number | null; days: { date: string; used_pct: number | null }[]; worst_used_pct: number | null }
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
const share = (value: number | null, digits = 1) => (value === null ? '미확인' : value.toFixed(digits) + '%')
const money = (value: number | null) => (value === null ? '미확인' : won(Math.round(value)))
const statusNames: Record<Status, string> = { caution: '주의', ok: '정상', unknown: '미확인' }
const StatusBadge = ({ status }: { status: Status }) => <Badge tone={status === 'caution' ? 'bad' : status === 'ok' ? 'ok' : 'none'}>{statusNames[status]}</Badge>
// Six steps of one grey, dark to light: the largest holding is the darkest. Cash is drawn as an outline.
const greys = ['#0f172a', '#334155', '#64748b', '#94a3b8', '#cbd5e1', '#e2e8f0']

function Chapter({ no, name, status, text, caption, children }: { no: number; name: string; status?: Status; text: string | undefined; caption?: string; children?: ReactNode }) {
  return (
    <section className="card pr-chapter" aria-labelledby={'pr-' + no}>
      <h2 id={'pr-' + no}>
        <span>{no}</span> {name}
        {status === 'caution' && <StatusBadge status={status} />}
      </h2>
      {text && <p>{text}</p>}
      {children}
      {caption && <small className="pr-caption">{caption}</small>}
    </section>
  )
}

// What the assets are made of: one bar, one segment a holding, and the same parts named under it.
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
            {p.name} <b>{p.pct.toFixed(1)}%</b>
          </li>
        ))}
      </ul>
    </div>
  )
}

// Rows of bars from a shared zero: gains to the right, losses to the left. `mark` draws a line every bar is read against.
function Bars({ rows, mark, loss }: { rows: { name: string; value: number; text: string }[]; mark?: { value: number; text: string }; loss?: boolean }) {
  const rise = Math.max(...rows.map((r) => r.value), mark?.value ?? 0, 1)
  const fall = Math.max(...rows.map((r) => -r.value), 0)
  const zero = fall ? 196 : 100
  const scale = Math.min((330 - zero - 78) / rise, fall ? (zero - 100 - 70) / fall : Infinity)
  const height = rows.length * 22 + (mark ? 14 : 0)
  return (
    <svg className="wr-chart" viewBox={'0 0 330 ' + height} role="img" aria-label={rows.map((r) => r.name + ' ' + r.text).join(', ') + (mark ? ', ' + mark.text : '')}>
      <line x1={zero} x2={zero} y1="0" y2={rows.length * 22} className="wr-axis" />
      {rows.map((r, i) => {
        const width = Math.max(Math.abs(r.value) * scale, 1)
        const x = r.value >= 0 ? zero : zero - width
        return (
          <g key={r.name}>
            <text x="0" y={i * 22 + 14} className="wr-rowname">
              {r.name.length > 9 ? r.name.slice(0, 8) + '…' : r.name}
            </text>
            <rect x={x} y={i * 22 + 3} width={width} height="14" rx="3" className={r.value >= 0 && !loss ? 'wr-up' : 'wr-down'} />
            <text x={r.value >= 0 ? x + width + 5 : x - 5} y={i * 22 + 14} textAnchor={r.value >= 0 ? 'start' : 'end'} className="wr-value">
              {r.text}
            </text>
          </g>
        )
      })}
      {mark && (
        <>
          <line x1={zero + mark.value * scale} x2={zero + mark.value * scale} y1="0" y2={rows.length * 22} className="wr-goal wr-dash" />
          <text x={Math.min(zero + mark.value * scale, 326)} y={height - 2} textAnchor="end">
            {mark.text}
          </text>
        </>
      )}
    </svg>
  )
}

// Lines over time on one scale. Each line is named at its end.
function Lines({ series, labels, label }: { series: { name: string; values: (number | null)[]; strong?: boolean }[]; labels: [string, string]; label: string }) {
  const all = series.flatMap((s) => s.values).filter((v): v is number => v !== null)
  const low = Math.min(...all)
  const span = Math.max(...all) - low || 1
  const count = Math.max(...series.map((s) => s.values.length))
  const x = (i: number) => 4 + (i / Math.max(count - 1, 1)) * 250
  const y = (v: number) => 76 - ((v - low) / span) * 68
  // The names at the ends of the lines keep eleven units apart, so two lines that end together are both read.
  const ends = series.map((s) => s.values.filter((v): v is number => v !== null).pop()).map((v) => (v === undefined ? 0 : y(v)))
  const order = ends.map((_, i) => i).sort((a, b) => ends[a] - ends[b])
  const labelY = [...ends]
  order.forEach((i, n) => n && (labelY[i] = Math.max(labelY[i], labelY[order[n - 1]] + 11)))
  return (
    <svg className="wr-chart" viewBox="0 0 330 96" role="img" aria-label={label}>
      {series.map((s, index) => {
        const points = s.values.map((v, i) => (v === null ? null : [x(i), y(v)] as const)).filter((p) => p !== null)
        const last = points[points.length - 1] && ([points[points.length - 1][0], labelY[index]] as const)
        return (
          <g key={s.name}>
            <polyline points={points.map((p) => p.join(',')).join(' ')} className={s.strong ? 'pr-line' : 'pr-line pr-line-past'} />
            {last && (
              <text x={last[0] + 5} y={last[1] + 3} className={s.strong ? 'wr-strong' : undefined}>
                {s.name}
              </text>
            )}
          </g>
        )
      })}
      <text x="4" y="94">
        {labels[0]}
      </text>
      <text x="254" y="94" textAnchor="end">
        {labels[1]}
      </text>
    </svg>
  )
}

// How the held stocks moved together: one cell a pair, darker the closer they move. Pairs over the line are marked.
function Correlation({ data, names, line }: { data: NonNullable<Facts['correlation']>; names: Record<string, string>; line: number }) {
  const value = (a: string, b: string) => data.pairs.find((p) => (p.a === a && p.b === b) || (p.a === b && p.b === a))?.value
  const cut = (symbol: string) => (names[symbol] ?? symbol).slice(0, 4)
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
          {data.symbols.slice(1).map((row, i) => (
            <tr key={row}>
              <th scope="row" title={names[row]}>
                {cut(row)}
              </th>
              {data.symbols.slice(0, -1).map((column, j) => {
                const v = j <= i ? value(row, column) : undefined
                return (
                  <td key={column} className={v !== undefined && v > line ? 'pr-high' : undefined} style={v !== undefined && v <= line ? { background: 'rgba(15, 23, 42, ' + Math.max(v, 0) * 0.16 + ')' } : undefined}>
                    {v === undefined ? '' : v.toFixed(2)}
                  </td>
                )
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

// Assets by day, and under it how far each day sat below the highest day before it.
function Drawdown({ days }: { days: Facts['equity_days'] }) {
  const values = days.map((d) => d.equity_krw)
  const low = Math.min(...values)
  const span = Math.max(...values) - low || 1
  const deepest = Math.min(...days.map((d) => d.drawdown_pct ?? 0), -0.01)
  const x = (i: number) => (i / Math.max(days.length - 1, 1)) * 326 + 2
  const worst = days.reduce((a, d) => ((d.drawdown_pct ?? 0) < (a.drawdown_pct ?? 0) ? d : a), days[0])
  return (
    <svg className="wr-chart" viewBox="0 0 330 118" role="img" aria-label={'평가자산 ' + days.length + '일, 고점 대비 가장 깊은 하락 ' + (-deepest).toFixed(1) + '% (' + short(worst.date) + ')'}>
      <polyline points={days.map((d, i) => x(i).toFixed(1) + ',' + (58 - ((d.equity_krw - low) / span) * 54).toFixed(1)).join(' ')} className="pr-line" />
      <line x1="0" x2="330" y1="70" y2="70" className="wr-axis" />
      {days.map((d, i) => (
        <rect key={d.date} x={x(i) - 1.6} y="70" width="3.2" height={((d.drawdown_pct ?? 0) / deepest) * 30} className="wr-down wr-past" />
      ))}
      <text x="2" y="116">
        {short(days[0].date)}
      </text>
      <text x="328" y="116" textAnchor="end">
        {short(days[days.length - 1].date)}
      </text>
      <text x={Math.min(Math.max(x(days.indexOf(worst)), 110), 220)} y="116" textAnchor="middle" className="wr-strong">
        가장 깊은 하락 −{(-deepest).toFixed(1)}%
      </text>
    </svg>
  )
}

// A day's largest loss against the daily loss limit, one bar a day.
function LimitDays({ days }: { days: Facts['limits']['days'] }) {
  const top = Math.max(...days.map((d) => d.used_pct ?? 0), 100)
  const width = 330 / days.length
  const worst = Math.max(...days.map((d) => d.used_pct ?? 0))
  return (
    <svg className="wr-chart" viewBox="0 0 330 64" role="img" aria-label={'최근 ' + days.length + '거래일 가운데 한도에 가장 가까웠던 날 ' + worst.toFixed(1) + '%'}>
      <line x1="0" x2="330" y1={50 - (100 / top) * 44} y2={50 - (100 / top) * 44} className="wr-goal wr-dash" />
      <text x="328" y={50 - (100 / top) * 44 - 3} textAnchor="end">
        하루 손실 한도
      </text>
      {days.map((d, i) => {
        const height = Math.max(((d.used_pct ?? 0) / top) * 44, 1)
        return <rect key={d.date} x={i * width + 2} y={50 - height} width={width - 4} height={height} rx="2" className={d.used_pct === worst && worst > 0 ? 'pr-bar-strong' : 'wr-track'} />
      })}
      <text x="2" y="62">
        {short(days[0].date)}
      </text>
      <text x="328" y="62" textAnchor="end">
        {short(days[days.length - 1].date)}
      </text>
    </svg>
  )
}

function Portfolio({ report }: { report: ReportDetail }) {
  const f = report.facts as unknown as Facts
  const body = report.body as unknown as Body
  const { totals, risk, rebalance: reb, thresholds: t } = f
  const c = body.chapters
  const names = Object.fromEntries(f.holdings.map((h) => [h.symbol, h.name]))
  const status = (key: string) => body.risks.find((r) => r.key === key)?.status
  const weights = (sold: Record<string, number>, cashPct: number | null) => [
    ...f.holdings.map((h) => ({ name: h.name, pct: sold[h.symbol] ?? h.weight_pct ?? 0 })),
    { name: '현금', pct: cashPct ?? 0, cash: true },
  ]
  const after = Object.fromEntries(reb.trades.map((x) => [x.symbol, x.after_weight_pct]))
  const scenarios = [
    ...(risk.market_drop_krw === null ? [] : [{ name: '코스피 5% 하락', value: risk.market_drop_krw, text: '−' + won(Math.round(risk.market_drop_krw)) }]),
    ...(risk.top_stock_drop_krw === null ? [] : [{ name: '최대 종목 하한가', value: risk.top_stock_drop_krw, text: '−' + won(Math.round(risk.top_stock_drop_krw)) }]),
  ]
  const limit = f.limits.daily_loss_limit_krw
  const compare: [string, string, string, string][] = reb.after
    ? [
        ['최대 종목 비중', share(risk.top_stock_pct), share(reb.after.top_stock_pct), t.top_stock_pct + '%'],
        ['상관 높은 쌍 비중', share(risk.correlated_pct), share(reb.after.correlated_pct), t.correlated_pct + '%'],
        ['하루 변동', money(risk.swing_krw), money(reb.after.swing_krw), '평가자산의 ' + t.swing_pct + '%'],
        ['95% 하루 손실', money(risk.var_krw), money(reb.after.var_krw), limit ? won(limit) : '한도 없음'],
        ['코스피 5% 하락', money(risk.market_drop_krw), money(reb.after.market_drop_krw), limit ? won(limit * t.scenario_limit_multiple) : '한도 없음'],
      ]
    : []
  if (!f.holdings.length)
    return (
      <div className="portfolio-report">
        <section className="card pr-head">
          <h2>{body.conclusion}</h2>
          <p>{body.summary}</p>
        </section>
      </div>
    )
  return (
    <div className="portfolio-report">
      <section className="card pr-head" aria-labelledby="pr-conclusion">
        <h2 id="pr-conclusion">{body.conclusion}</h2>
        <p>{body.summary}</p>
        <dl className="wr-stats pr-stats">
          {(
            [
              ['평가자산', won(Math.round(totals.equity_krw)), undefined],
              ['주식', share(totals.stock_pct), undefined],
              ['현금', share(totals.cash_pct), undefined],
              ['평가손익', totals.pnl_krw === null ? '미확인' : signedWon(totals.pnl_krw), totals.pnl_krw ? (totals.pnl_krw > 0 ? 'buy' : 'sell') : undefined],
            ] as const
          ).map(([label, value, cls]) => (
            <div key={label}>
              <dt>{label}</dt>
              <dd className={cls}>{value}</dd>
            </div>
          ))}
        </dl>
      </section>

      <section className="card pr-chapter" aria-labelledby="pr-risks">
        <h2 id="pr-risks">한눈에 보는 위험</h2>
        <ul className="pr-risks">
          {body.risks.map((r) => (
            <li key={r.key}>
              <b>{r.name}</b>
              <StatusBadge status={r.status} />
              <p>{r.now}</p>
              <small>기준: {r.line}</small>
            </li>
          ))}
        </ul>
        <p className="pr-verdict">{body.verdict}</p>
      </section>

      {/* Each part's chapters flow in one column on a phone, two on a tablet, three on a desktop. */}
      <h2 className="pr-part">현황</h2>
      <div className="pr-cols">
      <Chapter no={1} name="구성" text={c.composition} caption="평가자산에서 종목과 현금이 차지하는 비중">
        <WeightBar parts={weights({}, totals.cash_pct)} label="종목과 현금의 비중" />
      </Chapter>
      <Chapter no={2} name="손익의 출처" text={c.sources} caption="종목별 평가손익">
        <Bars rows={f.holdings.map((h) => ({ name: h.name, value: h.pnl_krw, text: signedWon(h.pnl_krw) }))} />
      </Chapter>
      <Chapter no={3} name="시장 대비 성과" text={c.versus} caption={f.versus ? '첫 주의 직전을 100으로 맞춘 값. 이체는 뺐다' : undefined}>
        {f.versus && (
          <Lines
            label={'내 자산 ' + f.versus.mine_pct.toFixed(1) + '%' + (f.versus.kospi_pct === null ? '' : ', 코스피 ' + f.versus.kospi_pct.toFixed(1) + '%')}
            labels={[f.versus.points[0].label, f.versus.points[f.versus.points.length - 1].label]}
            series={[
              { name: '코스피 ' + (f.versus.points[f.versus.points.length - 1].kospi ?? ''), values: [100, ...f.versus.points.map((p) => p.kospi)] },
              { name: '내 자산 ' + f.versus.points[f.versus.points.length - 1].mine, values: [100, ...f.versus.points.map((p) => p.mine)], strong: true },
            ]}
          />
        )}
      </Chapter>
      </div>

      <h2 className="pr-part">위험</h2>
      <div className="pr-cols">
      <Chapter no={4} name="집중 위험" status={status('concentration')} text={c.concentration} />
      <Chapter no={5} name="동조 위험" status={status('correlation')} text={c.correlation} caption={f.correlation ? '종목끼리의 60거래일 상관. ' + t.correlation + '을 넘는 칸에 표시' : undefined}>
        {f.correlation && <Correlation data={f.correlation} names={names} line={t.correlation} />}
      </Chapter>
      <Chapter no={6} name="변동 위험" status={status('volatility')} text={c.volatility} caption={f.equity_days.length > 1 ? '이체를 뺀 평가자산과 고점 대비 하락 폭' : undefined}>
        {f.equity_days.length > 1 && <Drawdown days={f.equity_days} />}
      </Chapter>
      <Chapter no={7} name="시장 위험" status={status('market')} text={c.market} caption={scenarios.length ? '경우별 예상 손실' : undefined}>
        {!!scenarios.length && <Bars loss rows={scenarios} mark={limit ? { value: limit * t.scenario_limit_multiple, text: '한도의 ' + t.scenario_limit_multiple + '배 ' + won(limit * t.scenario_limit_multiple) } : undefined} />}
      </Chapter>
      <Chapter no={8} name="유동성 위험" status={status('liquidity')} text={c.liquidity}>
        <DataTable
          grid
          label="종목별 청산에 걸리는 날"
          columns={[{ label: '종목' }, { label: '보유', numeric: true }, { label: '20일 평균 거래량', numeric: true, detail: true }, { label: '파는 데 걸리는 날', numeric: true }]}
          rows={f.liquidity.map((x) => ({
            key: x.symbol,
            cells: [x.name, x.qty.toLocaleString('ko-KR') + '주', x.avg_volume === null ? none : x.avg_volume.toLocaleString('ko-KR') + '주', x.days === null ? none : x.days < 0.1 ? '0.1일 미만' : x.days.toFixed(1) + '일'],
          }))}
        />
      </Chapter>
      <Chapter no={9} name="종목 고유 위험" status={status('specific')} text={c.specific} />
      </div>

      <h2 className="pr-part">점검</h2>
      <div className="pr-cols">
      <Chapter no={10} name="한도와 여력" text={c.limits} caption={f.limits.days.length ? '날마다의 손실을 하루 손실 한도로 나눈 값' : undefined}>
        {!!f.limits.days.length && <LimitDays days={f.limits.days} />}
      </Chapter>
      <Chapter no={11} name="리밸런싱 제안" text={c.rebalance}>
        {!!reb.trades.length && (
          <>
            <DataTable
              grid
              label="줄일 종목"
              columns={[{ label: '종목' }, { label: '지금', numeric: true, detail: true }, { label: '제안 뒤', numeric: true }, { label: '매도', numeric: true }, { label: '금액', numeric: true, detail: true }]}
              rows={reb.trades.map((x) => ({ key: x.symbol, cells: [x.name, share(x.weight_pct), share(x.after_weight_pct), x.sell_qty + '주', won(Math.round(x.amount_krw))] }))}
            />
            <h3 className="wr-sub">지금</h3>
            <WeightBar parts={weights({}, totals.cash_pct)} label="지금의 비중" />
            <h3 className="wr-sub">제안 뒤</h3>
            <WeightBar parts={weights(after, reb.cash_pct_after)} label="제안 뒤의 비중" />
            <DataTable
              grid
              label="제안 전과 후의 위험 지표"
              columns={[{ label: '위험 지표' }, { label: '지금', numeric: true }, { label: '제안 뒤', numeric: true }, { label: '기준', numeric: true, detail: true }]}
              rows={compare.map(([name, now, then, line]) => ({ key: name, cells: [name, now, <strong>{then}</strong>, line] }))}
            />
          </>
        )}
      </Chapter>
      {!!body.checks.length && (
        <section className="card pr-chapter" aria-labelledby="pr-12">
          <h2 id="pr-12">
            <span>12</span> 점검할 것
          </h2>
          <ul className="wr-points">
            {body.checks.map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
        </section>
      )}
      </div>
      <p className="muted wr-foot">
        숫자와 리밸런싱의 종목, 수량은 서버가 규칙으로 계산했고 문장은 {report.writer === 'rule' || !report.writer ? '서버의 규칙이' : report.writer + '가'} 썼습니다. 기준은 눈에 띄게 하려고 둔 선입니다. 이 리포트는 주문을 내지 않습니다.
        {report.warnings?.includes('themes') ? ' 테마 쏠림과 공시는 아직 읽지 않습니다.' : ''} 잔고 기준 {f.as_of ? stamp(f.as_of) : '미확인'}, 작성 {stamp(report.finished_at)}.
      </p>
    </div>
  )
}

export function PortfolioReport({ params }: { params: URLSearchParams }) {
  const { report, failed, none: nothing } = useOpened('portfolio', params)
  const ready = report?.status === 'done' && report.kind === 'portfolio' && report.facts
  return (
    <Frame screen="holdingsReport" title="포트폴리오 종합 리포트" params={params} caption={ready ? '계좌 ' + (report.facts as unknown as Facts).accounts + '개 합산' : ''}>
      <ReportState report={report} failed={failed} none={nothing} name="포트폴리오 리포트" />
      {ready && <Portfolio report={report} />}
    </Frame>
  )
}
