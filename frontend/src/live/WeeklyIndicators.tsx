import type { ReactNode } from 'react'
import { won } from '../orders'
import { Badge, DataTable, none } from '../strategy/Table'
import { onward } from '../workspace/nav'
import { stamp } from './api'
import { writerNames } from './Reports'
import type { ReportDetail, ReportSource, Tile, WeeklyFacts, JournalNote } from './Reports'
import { HorizontalBarChart, MiniSpark, WeeklyTrendChart } from './ReportCharts'

const weekdays = '일월화수목금토'
const weekday = (date: string) => weekdays[new Date(date + 'T00:00:00Z').getUTCDay()]
const short = (date: string) => Number(date.slice(5, 7)) + '/' + Number(date.slice(8))
const pct = (value: number, digits = 1) => (value > 0 ? '+' : value < 0 ? '−' : '') + Math.abs(value).toFixed(digits) + '%'
const signedWon = (value: number) => (value > 0 ? '+' : value < 0 ? '−' : '') + won(Math.abs(Math.round(value)))
const tone = (value: number | null | undefined) => (value ? (value > 0 ? 'buy' : 'sell') : undefined)
const exitNames: Record<string, string> = { trail: '추적 청산', stop: '손절', time: '시간 청산', manual: '직접 청산', unfilled: '미체결' }
const methodNames: Record<string, string> = { auto: '자동', personal: '직접', mixed: '혼합', unknown: '미확인' }
const changeText = (tile: Tile) => {
  const shown = Number(tile.change.toFixed(tile.unit === '%p' ? 2 : 1))
  return (shown > 0 ? '+' : shown < 0 ? '−' : '') + Math.abs(shown).toFixed(tile.unit === '%p' ? 2 : 1) + tile.unit
}
const closeText = (tile: Tile) => (tile.unit === '%p' ? tile.close.toFixed(2) + '%' : tile.close.toLocaleString('ko-KR', { maximumFractionDigits: 1 }))
const hundredMillion = (value: number) => (value > 0 ? '+' : value < 0 ? '−' : '') + Math.abs(value).toLocaleString('ko-KR') + '억'

function jumpTo(id: string) {
  document.getElementById(id)?.scrollIntoView({ behavior: 'smooth', block: 'start' })
}

function WeeklySection({ id, no, name, badge, children }: { id: string; no: number; name: string; badge?: ReactNode; children: ReactNode }) {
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

function GoalProgress({ value, goal }: { value: number; goal: number | null }) {
  const top = Math.max(goal ?? 0, Math.abs(value), 1) * 1.25
  const barPct = Math.min((Math.max(0, value) / top) * 100, 100)
  const goalPct = goal !== null ? Math.min((Math.max(0, goal) / top) * 100, 100) : null
  const aria = '주간 수익률 ' + pct(value, 2) + (goal === null ? '' : ', 목표 ' + goal + '%')
  return (
    <div className="wk-goalbar" role="img" aria-label={aria}>
      <div className="wk-goalbar-track">
        <i className={value >= 0 ? 'wr-up' : 'wr-down'} style={{ width: Math.max(barPct, value === 0 ? 0.5 : 1.5) + '%' }} />
        {goalPct !== null && <span className="wk-goalbar-line" style={{ left: goalPct + '%' }} />}
      </div>
      <div className="wk-goalbar-meta">
        <strong className={tone(value)}>{pct(value, 2)}</strong>
        {goal !== null && <span>목표 {goal}%</span>}
      </div>
    </div>
  )
}

function PlanBar({ plans }: { plans: WeeklyFacts['plans'] }) {
  const parts = [
    ['매수', plans.bought, 'wr-part-a'],
    ['선을 못 넘음', plans.missed_line, 'wr-part-b'],
    ['너무 오름', plans.chased, 'wr-part-c'],
    ['그 밖', plans.other + plans.open, 'wr-part-d'],
  ].filter((p) => p[1]) as [string, number, string][]
  return (
    <div className="wk-planbar" role="img" aria-label={parts.map(([label, n]) => label + ' ' + n + '건').join(', ')}>
      <div className="wk-planbar-track">
        {parts.map(([label, n, cls]) => (
          <i key={label} className={cls} style={{ flexGrow: n }} />
        ))}
      </div>
      <ul className="wk-planbar-legend">
        {parts.map(([label, n, cls]) => (
          <li key={label}>
            <i className={cls} />
            <span>{label}</span>
            <b>{n}건</b>
          </li>
        ))}
      </ul>
    </div>
  )
}

export function WeeklyIndicators({ report }: { report: ReportDetail }) {
  const f = report.facts!
  const t = report.body?.titles ?? {}
  const chapters = report.body?.chapters ?? {}
  const { goal, weeks, trades, plans } = f
  const exits = Object.entries(plans.exits)
  const measured = weeks.rows.filter((w) => w.return_pct !== null)
  const compound = (measured.reduce((level, w) => level * (1 + w.return_pct! / 100), 1) - 1) * 100
  const bestWeek = measured.reduce((a, w) => (w.return_pct! > a.return_pct! ? w : a), measured[0])
  const worstWeek = measured.reduce((a, w) => (w.return_pct! < a.return_pct! ? w : a), measured[0])
  const known = goal.return_pct !== null
  const kospi = f.market.indices?.find((i) => i.key === 'kospi')
  const ahead = known && kospi ? goal.return_pct! - kospi.change : null
  const cash = f.next.carry?.cash_pct

  // Fallbacks keep older stored weekly reports readable even before `summary` and `chapters` existed.
  const summaryText =
    report.body?.summary ??
    (known
      ? '이번 주 수익률은 ' +
        pct(goal.return_pct!, 2) +
        (goal.profit_krw !== null ? ' (' + signedWon(goal.profit_krw) + ')' : '') +
        '입니다.' +
        (ahead !== null ? ' 코스피 대비 ' + (ahead > 0 ? '+' : ahead < 0 ? '−' : '') + Math.abs(ahead).toFixed(1) + '%p입니다.' : '')
      : '이번 주 자산 기록이 없어 수익률을 계산하지 못했습니다. 계좌를 연결하면 날마다 기록됩니다.')

  const performanceProse = chapters.performance ?? (t.weeks ? t.weeks + '.' : '')
  const tradesProse = chapters.trades ?? (t.trades ? t.trades + '.' : '')
  const marketProse = chapters.market ?? [t.market, t.movers].filter(Boolean).join('. ')
  const nextProse = chapters.next ?? (t.next ? t.next + '.' : '')

  const led = f.market.themes.map((d) => d.name).filter((name): name is string => !!name)
  const sameTheme = led.length > 1 && led.every((name) => name === led[0]) ? led[0] : null
  const ranks = f.market.theme_ranks
  const explainedHoldings = (f.holdings ?? []).filter((h) => !!h.why)
  const newsSchedule = f.next.news_schedule?.items ?? []
  const journalNotes: JournalNote[] =
    f.journal_notes && f.journal_notes.length
      ? f.journal_notes
      : f.journal.map((j) => ({ date: j.date, memo: '', next_action: j.next_action, reviews: [] }))
  const sources: ReportSource[] = (report.sources ?? []).filter((s) => !!s?.title)
  const missingLabels = [
    !f.market.indices && '지수',
    !f.market.investors && '외국인과 기관 수급',
    !f.market.tiles && '환율, 금리, 미국 증시',
    report.warnings?.includes('news') && '뉴스 기반 움직임 까닭과 일정',
  ].filter((x): x is string => !!x)

  const kpis: [string, ReactNode, string | undefined, string][] = [
    [
      '주간 수익률',
      known ? pct(goal.return_pct!, 2) : '없음',
      tone(goal.return_pct),
      goal.goal_pct === null ? '목표 없음' : goal.reached ? '목표 ' + goal.goal_pct + '% 달성' : '목표 ' + goal.goal_pct + '%에 ' + Math.abs(goal.gap_pct ?? 0) + '%p 부족',
    ],
    [
      '이번 주 손익',
      goal.profit_krw === null ? '없음' : signedWon(goal.profit_krw),
      tone(goal.profit_krw),
      goal.base_equity_krw === null ? '주초 자산 없음' : '주초 ' + Math.round(goal.base_equity_krw / 10000).toLocaleString('ko-KR') + '만원',
    ],
    [
      '코스피 대비',
      ahead === null ? '없음' : (ahead > 0 ? '+' : ahead < 0 ? '−' : '') + Math.abs(ahead).toFixed(1) + '%p',
      tone(ahead),
      kospi ? '코스피 ' + pct(kospi.change) : '지수 미확인',
    ],
    [
      '청산한 매매',
      trades.count ? trades.wins + '승 ' + trades.losses + '패' : '없음',
      undefined,
      trades.win_rate_pct === null ? '이번 주 청산 없음' : '승률 ' + trades.win_rate_pct + '%',
    ],
    ['현금 비중', cash == null ? '없음' : cash + '%', undefined, f.holdings ? '보유 ' + f.holdings.length + '종목' : '보유 기록 없음'],
  ]

  return (
    <article className="card pr-doc wk-doc">
      {/* Executive one-liner, 5 core KPIs, and section jump bar */}
      <header className="pr-doc-head" aria-labelledby="wk-conclusion">
        <h2 id="wk-conclusion" className="pr-conclusion">
          {t.goal ?? f.week.label + ' 주간 운용 리포트'}
        </h2>
        <p className="pr-summary">{summaryText}</p>

        <dl className="wk-kpi-strip">
          {kpis.map(([label, value, cls, note]) => (
            <div key={label}>
              <dt>{label}</dt>
              <dd className={cls}>{value}</dd>
              <small>{note}</small>
            </div>
          ))}
        </dl>

        <nav className="wk-toc" aria-label="리포트 목차">
          <button type="button" className="pr-jump" onClick={() => jumpTo('wk-sec-1')}>
            1. 주간 성과와 흐름
          </button>
          <button type="button" className="pr-jump" onClick={() => jumpTo('wk-sec-2')}>
            2. 내 매매와 전략 복기
          </button>
          <button type="button" className="pr-jump" onClick={() => jumpTo('wk-sec-3')}>
            3. 보유 종목과 시장 배경
          </button>
          <button type="button" className="pr-jump" onClick={() => jumpTo('wk-sec-4')}>
            4. 다음 주 준비
          </button>
        </nav>
      </header>

      {/* Section 1: Weekly performance against goal + daily P&L + 8-week trend */}
      <WeeklySection
        id="wk-sec-1"
        no={1}
        name="주간 성과와 흐름"
        badge={goal.reached !== null ? <Badge tone={goal.reached ? 'ok' : 'none'}>{goal.reached ? '목표 달성' : Math.abs(goal.gap_pct ?? 0) + '%p 부족'}</Badge> : undefined}
      >
        {performanceProse && (
          <div className="pr-prose">
            <p>{performanceProse}</p>
          </div>
        )}

        {known ? (
          <div className="pr-block">
            <GoalProgress value={goal.return_pct!} goal={goal.goal_pct} />
          </div>
        ) : (
          <p className="muted pr-block">이 주의 자산 기록이 없어 수익률을 계산하지 못했습니다. 계좌를 연결하면 날마다 기록됩니다.</p>
        )}

        <div className={known && goal.days.length && weeks.rows.length ? 'pr-pair' : 'pr-block'}>
          {known && !!goal.days.length && (
            <figure className="pr-figure">
              <h3 className="pr-sub">요일별 손익</h3>
              <HorizontalBarChart
                rows={goal.days.map((d) => ({
                  name: weekday(d.date) + ' ' + short(d.date),
                  value: d.profit_krw ?? 0,
                  text: d.profit_krw === null ? '없음' : signedWon(d.profit_krw),
                }))}
              />
              <figcaption className="pr-caption">입출금을 제외한 날마다의 평가자산 증감</figcaption>
            </figure>
          )}
          {!!weeks.rows.length && (
            <figure className="pr-figure">
              <h3 className="pr-sub">최근 {weeks.rows.length}주 수익률 추이</h3>
              <WeeklyTrendChart rows={weeks.rows} goal={goal.goal_pct} />
              <figcaption className="pr-caption">막대는 주간 수익률, 점선은 주간 목표</figcaption>
            </figure>
          )}
        </div>

        {!!measured.length && (
          <dl className="pr-metric-band wk-band-top">
            <div>
              <dt>{measured.length}주 누적</dt>
              <dd className={tone(compound)}>{pct(compound, 2)}</dd>
              <small>주 평균 {pct(measured.reduce((sum, w) => sum + w.return_pct!, 0) / measured.length, 2)}</small>
            </div>
            <div>
              <dt>가장 좋은 주</dt>
              <dd className={tone(bestWeek.return_pct)}>{pct(bestWeek.return_pct!, 2)}</dd>
              <small>{bestWeek.label}</small>
            </div>
            <div>
              <dt>가장 나쁜 주</dt>
              <dd className={tone(worstWeek.return_pct)}>{pct(worstWeek.return_pct!, 2)}</dd>
              <small>{worstWeek.label}</small>
            </div>
            <div>
              <dt>주중 입출금</dt>
              <dd>{goal.net_transfer_krw === null ? none : signedWon(goal.net_transfer_krw).replace(/^\+0/, '0')}</dd>
              <small>{weeks.reached === null ? '목표 미설정' : '목표 달성 ' + weeks.reached + '주'}</small>
            </div>
          </dl>
        )}

        {goal.goal_pct === null && (
          <p className="muted pr-block">
            주간 목표를 정하면 달성 여부를 함께 봅니다. <a href={onward('weekly', 'goal', new URLSearchParams())}>주간 목표 정하기</a>
          </p>
        )}
      </WeeklySection>

      {/* Section 2: Trade & strategy review + journal reflections */}
      <WeeklySection
        id="wk-sec-2"
        no={2}
        name="내 매매와 전략 복기"
        badge={trades.count ? <Badge tone={trades.wins >= trades.losses ? 'ok' : 'bad'}>{trades.wins}승 {trades.losses}패</Badge> : undefined}
      >
        {tradesProse && (
          <div className="pr-prose">
            <p>{tradesProse}</p>
          </div>
        )}

        {!!trades.count && (
          <>
            <dl className="pr-metric-band wk-band-top">
              <div>
                <dt>승률</dt>
                <dd>{trades.win_rate_pct === null ? none : trades.win_rate_pct + '%'}</dd>
                <small>{trades.wins}승 {trades.losses}패</small>
              </div>
              <div>
                <dt>손익비</dt>
                <dd>{trades.payoff ?? none}</dd>
                <small>평균 이익 ÷ 평균 손실</small>
              </div>
              <div>
                <dt>자동매매 실현손익</dt>
                <dd className={tone(trades.auto_pnl_krw)}>{trades.auto_pnl_krw === null ? none : signedWon(trades.auto_pnl_krw)}</dd>
                <small>자동 주문 청산 합계</small>
              </div>
              <div>
                <dt>직접 매매 실현손익</dt>
                <dd className={tone(trades.personal_pnl_krw)}>{trades.personal_pnl_krw === null ? none : signedWon(trades.personal_pnl_krw)}</dd>
                <small>직접 주문 청산 합계</small>
              </div>
            </dl>
            <p className="wr-dots wk-dots" role="img" aria-label={trades.wins + '승 ' + trades.losses + '패'}>
              {trades.results.slice(0, 40).map((win, i) => (
                <i key={i} className={win ? 'wr-up' : 'wr-down'} />
              ))}
            </p>
          </>
        )}

        {!!f.strategies?.length && (
          <div className="pr-block">
            <h3 className="pr-sub">전략별 이번 주 성과</h3>
            <DataTable
              grid
              label="전략별 이번 주 성과"
              columns={[
                { label: '전략' },
                { label: '계획 / 매수', numeric: true, detail: true },
                { label: '청산 승패', numeric: true },
                { label: '이번 주 손익', numeric: true },
                { label: '실전 수익률', numeric: true },
                { label: '백테스트 수익률', numeric: true, detail: true },
              ]}
              rows={f.strategies.map((s) => ({
                key: s.version_id,
                cells: [
                  s.strategy_name + ' v' + s.version_no,
                  s.plans + '건 / ' + s.bought + '건',
                  s.closed ? s.wins + '승 ' + s.losses + '패' : '청산 없음',
                  s.pnl_krw === null ? none : <span className={tone(s.pnl_krw)}>{signedWon(s.pnl_krw)}</span>,
                  s.return_pct === null ? none : <span className={tone(s.return_pct)}>{pct(s.return_pct, 2)}</span>,
                  s.backtest_return_pct === null ? none : pct(s.backtest_return_pct, 1),
                ],
              }))}
            />
          </div>
        )}

        {!!plans.total && (
          <div className="pr-block">
            <h3 className="pr-sub">자동매매 계획 {plans.total}건 실행 결과</h3>
            <PlanBar plans={plans} />
            <ul className="wr-points pr-checks">
              {!!exits.length && <li>청산 사유: {exits.map(([reason, n]) => (exitNames[reason] ?? reason) + ' ' + n + '건').join(', ')}</li>}
              {(plans.account_stops > 0 || plans.watcher_stalls > 0) && (
                <li>
                  운용 이상: 자동 중지 {plans.account_stops}번, 감시 멈춤 {plans.watcher_stalls}번
                </li>
              )}
            </ul>
          </div>
        )}

        {!!f.auto_review?.market_leaders?.stocks?.length && (
          <div className="pr-block">
            <h3 className="pr-sub">이번 주 시장 주도주와 자동매매 대조</h3>
            <DataTable
              grid
              label="시장 주도주와 자동매매 대조"
              columns={[
                { label: '종목' },
                { label: '주간 등락', numeric: true },
                { label: '자동매매', end: true },
                { label: '실현손익', numeric: true, detail: true },
              ]}
              rows={f.auto_review.market_leaders.stocks.map((s) => ({
                key: s.symbol,
                cells: [
                  s.name,
                  s.change_pct === null ? none : <span className={tone(s.change_pct)}>{pct(s.change_pct)}</span>,
                  <Badge tone={s.buy_days.length ? 'ok' : 'none'}>{s.buy_days.length ? '매수 ' + s.buy_days.length + '일' : s.plan_days.length ? '계획만' : '미진입'}</Badge>,
                  s.realized_pnl_krw === null ? none : <span className={tone(s.realized_pnl_krw)}>{signedWon(s.realized_pnl_krw)}</span>,
                ],
              }))}
            />
          </div>
        )}

        {!!trades.rows?.length && (
          <div className="pr-block">
            <h3 className="pr-sub">청산한 매매 {trades.rows.length}건</h3>
            <DataTable
              grid
              label="청산한 매매"
              columns={[
                { label: '요일' },
                { label: '종목' },
                { label: '방식', detail: true },
                { label: '수익률', numeric: true },
                { label: '실현손익', numeric: true },
              ]}
              rows={trades.rows.map((r, i) => ({
                key: r.date + '-' + r.name + '-' + i,
                cells: [
                  short(r.date) + ' ' + weekday(r.date),
                  r.name,
                  r.method ? (methodNames[r.method] ?? r.method) : '미확인',
                  r.return_pct === null ? none : <span className={tone(r.return_pct)}>{pct(r.return_pct)}</span>,
                  r.pnl_krw === null ? none : <span className={tone(r.pnl_krw)}>{signedWon(r.pnl_krw)}</span>,
                ],
              }))}
            />
          </div>
        )}

        {!!journalNotes.length && (
          <div className="pr-block">
            <h3 className="pr-sub">이번 주 매매일지 기록</h3>
            <ul className="wk-journal-list">
              {journalNotes.map((j) => (
                <li key={j.date}>
                  <div className="wk-journal-day">
                    {short(j.date)} ({weekday(j.date)})
                  </div>
                  <div className="wk-journal-body">
                    {j.memo && <p>{j.memo}</p>}
                    {j.next_action && (
                      <p className="wk-journal-next">
                        <strong>다짐:</strong> {j.next_action}
                      </p>
                    )}
                    {!!j.reviews?.length &&
                      j.reviews.map((rev, idx) => (
                        <p key={idx} className="muted">
                          사후 복기: {rev}
                        </p>
                      ))}
                  </div>
                </li>
              ))}
            </ul>
          </div>
        )}
      </WeeklySection>

      {/* Section 3: Holdings performance + market context (details folded to keep focus on investor's portfolio) */}
      <WeeklySection id="wk-sec-3" no={3} name="보유 종목과 시장 배경">
        {marketProse && (
          <div className="pr-prose">
            <p>{marketProse}</p>
          </div>
        )}

        {!!f.market.indices?.length && (
          <figure className="pr-figure">
            <h3 className="pr-sub">내 계좌와 국내 지수 비교</h3>
            <HorizontalBarChart
              rows={[
                ...(known ? [{ name: '내 계좌', value: goal.return_pct!, text: pct(goal.return_pct!), strong: true }] : []),
                ...f.market.indices.map((i) => ({ name: i.name, value: i.change, text: pct(i.change) })),
              ]}
            />
          </figure>
        )}

        {!!f.holdings?.length && (
          <div className="pr-block">
            <h3 className="pr-sub">내 보유 종목의 한 주 ({f.holdings.length}종목)</h3>
            <DataTable
              grid
              label="보유 종목 주간 등락"
              columns={[
                { label: '종목' },
                { label: '구분', detail: true },
                { label: '주간 등락', numeric: true },
                { label: '평가손익', numeric: true },
              ]}
              rows={f.holdings.map((h) => ({
                key: h.symbol,
                cells: [
                  h.name,
                  h.new ? <Badge tone="none">신규</Badge> : <span className="muted">보유</span>,
                  h.change_pct === null ? none : <span className={tone(h.change_pct)}>{pct(h.change_pct)}</span>,
                  h.pnl_krw === null ? none : <span className={tone(h.pnl_krw)}>{signedWon(h.pnl_krw)}</span>,
                ],
              }))}
            />
            {!!explainedHoldings.length && (
              <div className="wk-why-box">
                <p className="pr-caption">{f.why?.note ?? '뉴스에서 찾은 움직임 까닭입니다.'}</p>
                <ul className="wk-why-list">
                  {explainedHoldings.map((h) => (
                    <li key={h.symbol}>
                      <strong>{h.name}</strong>{' '}
                      {h.change_pct !== null && <b className={tone(h.change_pct)}>{pct(h.change_pct)}</b>}
                      <p>{h.why!.replaceAll('\n', ' ')}</p>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}

        {!!f.market.tiles?.length && (
          <div className="pr-block">
            <h3 className="pr-sub">환율, 금리, 미국 증시</h3>
            <ul className="wk-macro-grid">
              {f.market.tiles.map((tile) => (
                <li key={tile.key}>
                  <div className="wk-macro-top">
                    <span>{tile.key === 'sox' ? '미 반도체 지수' : tile.name}</span>
                    <b className={tone(tile.change)}>{changeText(tile)}</b>
                  </div>
                  <div className="wk-macro-bottom">
                    <strong>{tile.key === 'night_futures' ? short(tile.as_of) + ' 밤' : closeText(tile)}</strong>
                    <MiniSpark values={tile.spark} up={tile.change >= 0} />
                  </div>
                </li>
              ))}
            </ul>
          </div>
        )}

        {f.market.investors && (
          <div className="pr-block">
            <details className="pr-fold">
              <summary>
                외국인과 기관 수급 표 보기 (주간 합계: 외국인 {hundredMillion(f.market.investors.foreign_100m)}, 기관 {hundredMillion(f.market.investors.institution_100m)})
              </summary>
              <DataTable
                grid
                label="요일별 외국인과 기관 순매수"
                columns={[
                  { label: '구분' },
                  { label: '외국인', numeric: true },
                  { label: '기관', numeric: true },
                ]}
                rows={[
                  ...(f.market.investor_days ?? []).map((d) => ({
                    key: d.date,
                    cells: [
                      short(d.date) + ' ' + weekday(d.date) + '요일',
                      <span className={tone(d.foreign_100m)}>{hundredMillion(d.foreign_100m)}</span>,
                      <span className={tone(d.institution_100m)}>{hundredMillion(d.institution_100m)}</span>,
                    ],
                  })),
                  {
                    key: 'total',
                    tone: 'saved' as const,
                    cells: [
                      '주간 합계',
                      <span className={tone(f.market.investors.foreign_100m)}>{hundredMillion(f.market.investors.foreign_100m)}</span>,
                      <span className={tone(f.market.investors.institution_100m)}>{hundredMillion(f.market.investors.institution_100m)}</span>,
                    ],
                  },
                ]}
              />
            </details>
          </div>
        )}

        {(ranks && (ranks.up.length > 0 || ranks.down.length > 0)) || !!led.length ? (
          <div className="pr-block">
            <details className="pr-fold">
              <summary>
                이번 주 테마 흐름 보기 ({sameTheme ? '닷새 내내 주도 테마 ' + sameTheme : ranks?.up[0] ? '강세 1위 ' + ranks.up[0].name + ' ' + pct(ranks.up[0].change_pct) : '테마 요약'})
              </summary>
              <div className="wk-theme-detail">
                {ranks && (ranks.up.length > 0 || ranks.down.length > 0) && (
                  <div className="pr-pair wk-theme-pair">
                    {(
                      [
                        ['많이 오른 테마', ranks.up],
                        ['많이 내린 테마', ranks.down],
                      ] as const
                    ).map(
                      ([name, list]) =>
                        !!list.length && (
                          <div key={name}>
                            <h4 className="pr-sub">{name}</h4>
                            <ol className="wr-grid wr-grid-2 wr-ranks">
                              {list.map((theme) => (
                                <li key={theme.name}>
                                  <span>
                                    {theme.name}
                                    {theme.stocks && <small>{theme.stocks}</small>}
                                    {theme.why && <small className="wk-theme-why">{theme.why.replaceAll('\n', ' ')}</small>}
                                  </span>
                                  <b className={tone(theme.change_pct)}>{pct(theme.change_pct)}</b>
                                </li>
                              ))}
                            </ol>
                          </div>
                        ),
                    )}
                  </div>
                )}
                {!!f.market.themes.length && (
                  <div className="wk-daily-themes">
                    <h4 className="pr-sub">요일별 09:30 주도 테마</h4>
                    <ol className="wk-day-chips">
                      {f.market.themes.map((d) => (
                        <li key={d.date}>
                          <span>{weekday(d.date)}요일</span>
                          <b>{d.name ?? '없음'}</b>
                        </li>
                      ))}
                    </ol>
                  </div>
                )}
              </div>
            </details>
          </div>
        ) : null}
      </WeeklySection>

      {/* Section 4: Next week preparation */}
      <WeeklySection id="wk-sec-4" no={4} name="다음 주 준비">
        {nextProse && (
          <div className="pr-prose">
            <p>{nextProse}</p>
          </div>
        )}

        <dl className="pr-metric-band wk-band-top">
          <div>
            <dt>주말 평가자산</dt>
            <dd>{f.next.carry?.equity_krw != null ? won(Math.round(f.next.carry.equity_krw)) : none}</dd>
            <small>{f.next.carry?.date ? short(f.next.carry.date) + ' 기준' : '기록 없음'}</small>
          </div>
          <div>
            <dt>현금 비중</dt>
            <dd>{cash != null ? cash + '%' : none}</dd>
            <small>주말 이월 기준</small>
          </div>
          <div>
            <dt>이월 보유 종목</dt>
            <dd>{f.holdings ? f.holdings.length + '종목' : none}</dd>
            <small>{plans.open ? '진행 중 계획 ' + plans.open + '건' : '열린 자동매매 계획 없음'}</small>
          </div>
          <div>
            <dt>금요일 밤 야간선물</dt>
            <dd className={tone(f.next.night_futures_pct)}>{f.next.night_futures_pct !== null ? pct(f.next.night_futures_pct, 2) : none}</dd>
            <small>코스피200 야간 종가</small>
          </div>
        </dl>

        <div className="pr-block">
          <h3 className="pr-sub">다음 주 주요 일정</h3>
          {f.next.schedule.length || newsSchedule.length ? (
            <ul className="wr-schedule wk-schedule">
              {f.next.schedule.map((s) => (
                <li key={'exp-' + s.date}>
                  <b>
                    {short(s.date)} {weekday(s.date)}
                  </b>
                  <span>{s.label}</span>
                  <Badge tone="none">만기</Badge>
                </li>
              ))}
              {newsSchedule.map((item, idx) => (
                <li key={'news-' + item.date + '-' + idx}>
                  <b>
                    {short(item.date)} {weekday(item.date)}
                  </b>
                  <span>
                    {item.source?.url ? (
                      <a href={/^https?:\/\//i.test(item.source.url) ? item.source.url : undefined} target="_blank" rel="noreferrer">
                        {item.label}
                      </a>
                    ) : (
                      item.label
                    )}
                  </span>
                  <Badge tone="none">뉴스 일정</Badge>
                </li>
              ))}
            </ul>
          ) : (
            <p className="muted">다음 주에는 선물이나 옵션 만기일이 없습니다.</p>
          )}
          {!!newsSchedule.length && f.next.news_schedule?.note && <small className="pr-caption">{f.next.news_schedule.note}</small>}
        </div>

        {!!f.journal.length && (
          <div className="pr-block">
            <h3 className="pr-sub">다음 주에 지킬 다짐</h3>
            <ul className="wr-points pr-checks">
              {f.journal.map((j) => (
                <li key={j.date}>
                  <span className="muted">{short(j.date)} </span>
                  {j.next_action}
                </li>
              ))}
            </ul>
          </div>
        )}
      </WeeklySection>

      {/* Appendix and metadata footer */}
      <footer className="pr-doc-foot">
        {(!!sources.length || !!missingLabels.length) && (
          <details className="pr-fold">
            <summary>부록: 참고한 뉴스와 미수집 자료 안내{sources.length ? ' (' + sources.length + '건)' : ''}</summary>
            <div className="pr-appendix">
              {!!missingLabels.length && <p className="muted">이번 리포트에서 읽지 못한 자료: {missingLabels.join(', ')}</p>}
              {!!sources.length && (
                <div className="pr-sources">
                  <h4 className="pr-sub">읽은 뉴스</h4>
                  <ul>
                    {sources.map((s) => (
                      <li key={s.url + s.title}>
                        <span>
                          <a href={/^https?:\/\//i.test(s.url) ? s.url : undefined} target="_blank" rel="noreferrer">
                            {s.title}
                          </a>
                          {s.about && <small> ({s.about})</small>}
                        </span>
                        {s.date && <small>{s.date}</small>}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          </details>
        )}
        <p className="wr-foot muted">
          {f.week.complete ? '' : '이 주는 아직 끝나지 않았습니다. '}숫자는 서버가 계산했고 제목은{' '}
          {report.writer === 'rule' || !report.writer ? '서버의 규칙이' : (writerNames[report.writer] ?? report.writer) + '가'} 썼습니다.
          {report.warnings?.some((w) => w.startsWith('ai')) ? ' AI가 쓰지 못했거나 확인되지 않은 숫자를 쓴 제목은 서버의 규칙이 쓴 것으로 두었습니다.' : ''} 작성 {stamp(report.finished_at)}.
        </p>
      </footer>
    </article>
  )
}
