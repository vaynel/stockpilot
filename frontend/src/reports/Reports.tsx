import { demo } from '../live/api'
import { Frame } from '../workspace/Frame'
import { journalLink, onward, orderLink } from '../workspace/nav'
import { useWorkspaceValues } from '../workspace/state'
import { won } from '../orders'
import { Badge, DataTable, Stamp } from '../strategy/Table'

const reports = [
  { id: 'weekly', time: '2026.11.27 15:40', type: '주간 운용', title: '11월 4주차 운용 성과', state: '작성 완료' },
  { id: 'market', time: '2026.11.27 15:35', type: '종목 및 시장', title: 'SK하이닉스 거래량과 체결', state: '작성 완료' },
]
const types = [...new Set(reports.map((r) => r.type))]
const week = ['2026-11-23', '2026-11-24', '2026-11-25', '2026-11-26', '2026-11-27']
const weekStart = 12_000_000
const weekProfit = 240_000

export function ReportList({ params }: { params: URLSearchParams }) {
  const type = types.includes(params.get('type') ?? '') ? params.get('type')! : ''
  const rows = reports.filter((r) => !type || r.type === type)
  return (
    <Frame screen="reports" title="리포트" params={params} caption="AI가 작성한 주간 성과와 종목 분석입니다">
      <section className="card" aria-labelledby="report-list-title">
        <div className="section-head">
          <h2 id="report-list-title">리포트 목록</h2>
          <small role="status">{type ? reports.length + '편 중 ' + rows.length + '편' : reports.length + '편'}</small>
        </div>
        <div className="scope-filters">
          <label>
            리포트 유형
            <select
              value={type}
              onChange={(e) => location.replace('#/reports' + (e.target.value ? '?' + new URLSearchParams({ type: e.target.value }) : ''))}
            >
              <option value="">전체 유형</option>
              {types.map((t) => (
                <option key={t}>{t}</option>
              ))}
            </select>
          </label>
        </div>
        <DataTable
          grid
          label="리포트 목록"
          title={2}
          columns={[{ label: '작성 일시' }, { label: '유형' }, { label: '제목' }, { label: '작성 상태', detail: true }, { label: '본문', end: true, detail: true }]}
          rows={rows.map((r) => {
            const href = onward('reports', r.id, params)
            return {
              key: r.id,
              href,
              cells: [
                <Stamp date={r.time.slice(0, 10).replaceAll('.', '-')} time={r.time.slice(11)} />,
                r.type,
                r.title,
                <Badge tone="ok">{r.state}</Badge>,
                <a className="text-link" href={href}>
                  리포트 읽기<span className="visually-hidden"> {r.title}</span>
                </a>,
              ],
            }
          })}
        />
      </section>
    </Frame>
  )
}

export function WeeklyReport({ params }: { params: URLSearchParams }) {
  const goal = Number(useWorkspaceValues().weeklyGoal ?? '3.00')
  const target = Math.round((weekStart * goal) / 100)
  const reached = weekProfit >= target
  return (
    <Frame screen="weekly" title="11월 4주차 운용 성과" params={params} caption="주간 운용 리포트 / AI 작성 / 집계 기준 2026.11.27 15:30">
      <div className="card-row work-panels">
        <section className="card" aria-labelledby="weekly-result">
          <h2 id="weekly-result">2026.11.23 ~ 2026.11.27, 전체 계좌</h2>
          <dl className="state-grid quad">
            <div>
              <dt>실제 주간 수익률</dt>
              <dd className="buy">+2.00%</dd>
            </div>
            <div>
              <dt>주간 손익</dt>
              <dd className="buy">+{won(weekProfit)}</dd>
            </div>
            <div>
              <dt>목표 수익률</dt>
              <dd>{goal.toFixed(2)}%</dd>
            </div>
            <div>
              <dt>목표 금액</dt>
              <dd>{won(target)}</dd>
            </div>
          </dl>
          <p className={'notice' + (reached ? '' : ' warn')}>
            {reached ? '이번 주 목표를 달성했습니다.' : '목표에 ' + won(target - weekProfit) + ' 모자랍니다.'} 목표는 주초 운용 자산 {won(weekStart)} 기준입니다.
          </p>
          <div className="work-actions">
            <a href="#/goal">주간 목표 설정</a>
          </div>
        </section>
        <section className="card report-body" aria-labelledby="weekly-summary">
          <h2 id="weekly-summary">AI 운용 요약</h2>
          <p>월요일부터 금요일까지의 누적 손익은 +240,000원입니다. 23일에 +120,000원으로 가장 컸고, 24일과 26일은 손실이었습니다.</p>
          <p>주중 외부 입금 160,000원은 운용 성과가 아니므로 수익률 계산에서 뺐습니다.</p>
          <h3>근거 기록</h3>
          <ul className="link-list">
            {week.map((date) => (
              <li key={date}>
                <a className="text-link" href={journalLink('weekly', params, date)}>
                  {Number(date.slice(5, 7))}월 {Number(date.slice(8))}일 매매일지
                </a>
              </li>
            ))}
            <li>
              <a className="text-link" href={'#/orders?' + new URLSearchParams({ start: week[0], end: week[4] })}>
                이 주의 주문 이력
              </a>
            </li>
          </ul>
        </section>
      </div>
    </Frame>
  )
}

export function MarketReport({ params }: { params: URLSearchParams }) {
  return (
    <Frame screen="market" title="SK하이닉스 거래량과 체결" params={params} caption="종목 및 시장 분석 / AI 작성 / 자료 기준 2026.11.27 15:30">
      <div className="card-row work-panels">
        <section className="card report-body" aria-labelledby="market-body">
          <h2 id="market-body">09:30에 거래량이 기준을 넘었습니다</h2>
          <p>예시 분봉에서 관측한 거래량은 비교 기준의 1.8배로, 거래량 돌파 전략에 설정한 1.5배를 넘었습니다. 이후 예시 계좌에서 2주가 체결됐습니다.</p>
          <p>이 해석은 당일 분봉만 근거로 합니다. 공시와 수급 자료는 반영하지 않았습니다.</p>
        </section>
        <section className="card" aria-labelledby="market-facts">
          <h2 id="market-facts">분석 범위와 인용 기록</h2>
          <dl className="work-facts">
            <div>
              <dt>분석 종목</dt>
              <dd>SK하이닉스 000660</dd>
            </div>
            <div>
              <dt>시장 자료 기준</dt>
              <dd>2026.11.27 15:30</dd>
            </div>
            <div>
              <dt>전망 기간</dt>
              <dd>다음 거래일까지</dd>
            </div>
          </dl>
          {/* The round and the order cited here exist only in the sample data. Outside it the links would open "not found". */}
          {demo ? (
            <ul className="link-list">
              <li>
                <a className="text-link" href={onward('market', 'decision', params, { run: 'r-1' })}>
                  09:30 회차 판단 기록
                </a>
              </li>
              <li>
                <a className="text-link" href={orderLink('market', params, 'sp-1127-01')}>
                  09:32:05 체결의 주문 상세
                </a>
              </li>
            </ul>
          ) : (
            <p className="help">
              예시 리포트라서 근거로 든 09:30 회차와 09:32:05 체결은 실제 기록에 없습니다. 실제 회차는 <a className="text-link" href="#/log">회차 실행 이력</a>에서 봅니다.
            </p>
          )}
        </section>
      </div>
    </Frame>
  )
}
