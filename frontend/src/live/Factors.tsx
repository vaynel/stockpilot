import { useEffect, useState } from 'react'
import { DataTable, none } from '../strategy/Table'
import { Frame } from '../workspace/Frame'
import { onward } from '../workspace/nav'
import { api, explain, stamp } from './api'

interface Stat {
  computed_at: string
  start_date: string
  end_date: string
  symbol_count: number
  day_count: number
  horizon_days: number
  ic: number | null
  ic_ir: number | null
  fifths: (number | null)[] | null
  monthly: { month: string; ic: number }[] | null
  turnover_pct: number | null
  spread_pct: number | null
}
interface Factor {
  key: string
  name: string
  group: string
  source: string
  formula: string
  unit: string
  period: string
  available: string
  strategies: { strategy_id: string; key: string; name: string }[]
  stat: Stat | null
}
const signed = (value: number, digits = 2) => (value > 0 ? '+' : '') + value.toFixed(digits)
const tone = (value: number | null | undefined) => ((value ?? 0) > 0 ? 'buy' : (value ?? 0) < 0 ? 'sell' : undefined)
const dot = (day: string) => day.replaceAll('-', '.')

function useFactors() {
  const [factors, setFactors] = useState<Factor[] | null>(null)
  const [error, setError] = useState('')
  const load = () => api<{ factors: Factor[] }>('GET', '/factors').then((found) => (setFactors(found.factors), setError('')), (reason) => setError(explain(reason)))
  useEffect(() => {
    load()
  }, [])
  return { factors, error, load }
}
const Failed = ({ error, load }: { error: string; load: () => void }) => (
  <section className="card">
    <div className="empty-state">
      <p role="alert">{error}</p>
      <button type="button" onClick={load}>
        다시 시도
      </button>
    </div>
  </section>
)

// Every factor of the server's catalog with its newest measurement. A row opens the factor.
export function FactorList({ params }: { params: URLSearchParams }) {
  const { factors, error, load } = useFactors()
  const measured = factors?.find((f) => f.stat)?.stat
  return (
    <Frame screen="factors" title="팩터" params={params} caption="전략의 조건에 쓰는 값입니다">
      {error && !factors && <Failed error={error} load={load} />}
      {factors && (
        <section className="card" aria-labelledby="factor-list-title">
          <div className="list-head">
            <h2 id="factor-list-title">
              팩터 목록 <small>{factors.length}개</small>
            </h2>
          </div>
          <DataTable
            grid
            label="팩터 목록"
            title={0}
            columns={[
              { label: '팩터' },
              { label: '분류', detail: true },
              { label: '주기', detail: true },
              { label: '정보계수', numeric: true },
              { label: '상하위 묶음 수익 차', numeric: true },
              { label: '회전율', numeric: true, detail: true },
              { label: '쓰는 전략', numeric: true, detail: true },
            ]}
            rows={factors.map((f) => {
              const href = onward('factors', 'factor', params, { factor: f.key })
              return {
                key: f.key,
                href,
                cells: [
                  <a className="text-link" href={href} aria-label={f.name + ' 팩터 상세'}>
                    {f.name}
                  </a>,
                  f.group,
                  f.period,
                  f.stat?.ic == null ? none : <span className={tone(f.stat.ic)}>{signed(f.stat.ic, 3)}</span>,
                  f.stat?.spread_pct == null ? none : <span className={tone(f.stat.spread_pct)}>{signed(f.stat.spread_pct)}%p</span>,
                  f.stat?.turnover_pct == null ? none : f.stat.turnover_pct.toFixed(1) + '%',
                  f.strategies.length + '개',
                ],
              }
            })}
          />
          <p className="help">
            정보계수는 팩터 값의 순위와 그 뒤 수익률 순위의 상관입니다. 0에서 멀수록 종목을 잘 가려냅니다. 상하위 묶음 수익 차는 값이 가장 큰 다섯째 묶음의 수익률에서 가장 작은 첫째 묶음의 수익률을 뺀 값입니다.
            {measured &&
              ' ' + dot(measured.start_date) + '부터 ' + dot(measured.end_date) + '까지, 연구용 ' + measured.symbol_count.toLocaleString('ko-KR') + '종목에서 쟀습니다. 값이 나온 다음 날 시가에 사서 ' + measured.horizon_days + '거래일째 종가에 판 수익률입니다.'}
          </p>
        </section>
      )}
    </Frame>
  )
}

// One factor: how it is made, who uses it, and how the stocks it ranked high and low did afterwards.
export function FactorDetail({ params }: { params: URLSearchParams }) {
  const { factors, error, load } = useFactors()
  const f = factors?.find((x) => x.key === params.get('factor'))
  const s = f?.stat
  const months = s?.monthly ?? []
  const high = Math.max(...months.map((m) => Math.abs(m.ic)), 0.01)
  const tall = Math.max(...(s?.fifths ?? []).map((v) => Math.abs(v ?? 0)), 0.01)
  return (
    <Frame screen="factor" title={f?.name ?? '팩터 상세'} params={params} caption={f?.key ?? ''}>
      {error && !factors && <Failed error={error} load={load} />}
      {factors && !f && (
        <section className="card">
          <div className="empty-state">
            <p>팩터를 찾을 수 없습니다. 팩터 목록에서 고르세요.</p>
            <a className="button-link" href="#/factors">
              팩터
            </a>
          </div>
        </section>
      )}
      {f && (
        <>
          <div className="card-row work-panels">
            <section className="card" aria-labelledby="factor-def-title">
              <h2 id="factor-def-title">정의</h2>
              <dl className="work-facts">
                {(
                  [
                    ['분류', f.group],
                    ['계산식', f.formula],
                    ['단위', f.unit || '없음'],
                    ['출처', f.source],
                    ['주기', f.period],
                    ['값을 쓸 수 있게 되는 시각', f.available],
                  ] as [string, string][]
                ).map(([label, value]) => (
                  <div key={label}>
                    <dt>{label}</dt>
                    <dd>{value}</dd>
                  </div>
                ))}
              </dl>
            </section>
            <section className="card" aria-labelledby="factor-use-title">
              <h2 id="factor-use-title">
                이 팩터를 쓰는 전략 <small>{f.strategies.length}개</small>
              </h2>
              {f.strategies.length ? (
                <ul className="link-list">
                  {f.strategies.map((u) => (
                    <li key={u.strategy_id}>
                      <a className="text-link" href={onward('factor', 'strategy', params, { strategy: u.strategy_id })}>
                        {u.name}
                      </a>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="muted">아직 이 팩터를 쓰는 전략이 없습니다.</p>
              )}
            </section>
          </div>
          {s && s.fifths && s.ic !== null ? (
            <>
              <div className="card-row work-panels">
                <section className="card" aria-labelledby="factor-fifths-title">
                  <h2 id="factor-fifths-title">묶음별 이후 수익률</h2>
                  <p>팩터 값이 작은 종목부터 큰 종목까지 다섯 묶음으로 나눴을 때 각 묶음의 그 뒤 {s.horizon_days}거래일 수익률입니다. 한쪽으로 고르게 커지거나 작아져야 종목을 가려내는 값입니다.</p>
                  <div className="fifths" role="img" aria-label={'다섯 묶음의 이후 수익률: ' + s.fifths.map((v) => (v === null ? '없음' : signed(v) + '%')).join(', ')}>
                    {s.fifths.map((v, i) => (
                      <div key={i}>
                        <span className={(v ?? 0) >= 0 ? 'buy' : 'sell'} style={{ height: Math.max(4, (Math.abs(v ?? 0) / tall) * 60) + 'px' }} />
                        <small>{v === null ? '없음' : signed(v) + '%'}</small>
                        <small>{i === 0 ? '값이 가장 작음' : i === 4 ? '값이 가장 큼' : i + 1 + '번째'}</small>
                      </div>
                    ))}
                  </div>
                </section>
                <section className="card" aria-labelledby="factor-ic-title">
                  <h2 id="factor-ic-title">정보계수</h2>
                  <dl className="state-grid">
                    <div>
                      <dt>평균 정보계수</dt>
                      <dd className={tone(s.ic)}>{signed(s.ic, 3)}</dd>
                    </div>
                    <div>
                      <dt>꾸준함</dt>
                      <dd>{s.ic_ir === null ? '없음' : signed(s.ic_ir)}</dd>
                    </div>
                    <div>
                      <dt>회전율</dt>
                      <dd>{s.turnover_pct === null ? '없음' : s.turnover_pct.toFixed(1) + '%'}</dd>
                    </div>
                  </dl>
                  <p className="help">꾸준함은 평균 정보계수를 날마다의 흔들림으로 나눈 값입니다. 회전율은 값이 가장 큰 묶음의 종목이 하루 사이에 바뀌는 비율이고, 높으면 거래가 잦아 비용이 커집니다.</p>
                </section>
              </div>
              <section className="card" aria-labelledby="factor-months-title">
                <h2 id="factor-months-title">월별 정보계수</h2>
                <div className="fifths months all-months" style={{ gridTemplateColumns: 'repeat(' + months.length + ', minmax(0, 1fr))' }} role="img" aria-label={'월별 정보계수: ' + months.map((m) => m.month + ' ' + signed(m.ic, 3)).join(', ')}>
                  {months.map((m) => (
                    <div key={m.month}>
                      <span className={m.ic >= 0 ? 'buy' : 'sell'} style={{ height: Math.max(4, (Math.abs(m.ic) / high) * 56) + 'px' }} />
                      <small>{signed(m.ic, 2)}</small>
                      <small>{m.month.slice(2).replace('-', '.')}</small>
                    </div>
                  ))}
                </div>
                <p className="help">
                  달마다 부호가 바뀌면 운으로 나온 값일 수 있습니다. {dot(s.start_date)}부터 {dot(s.end_date)}까지 {s.day_count}거래일, 연구용 {s.symbol_count.toLocaleString('ko-KR')}종목에서 쟀습니다. 정식 검증에 쓰는 종목은 읽지 않았습니다. 잰 시각은 {stamp(s.computed_at)}입니다.
                </p>
              </section>
            </>
          ) : (
            <section className="card">
              <p className="muted">아직 재지 않은 팩터입니다. 일봉을 채운 뒤 서버에서 다시 재면 나옵니다.</p>
            </section>
          )}
        </>
      )}
    </Frame>
  )
}
