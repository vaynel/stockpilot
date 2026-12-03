import { chartValue } from '../ChartTooltip'
import { useRef, useState } from 'react'
import { Frame, Sheet } from '../workspace/Frame'
import { onward } from '../workspace/nav'
import { sampleDate } from '../orders'
import { Badge, DataTable, none, signClass } from './Table'
import { addFactor, allFactors, conditionOps, conditionText, factorOf } from './factors'
import type { Condition, Factor } from './factors'
import { assignable, entryText, exitText, factorsOf, nextCheck, registerStrategy, useStrategyData, versionName } from './model'
import { useLab } from './lab'
import { BarCard, RevisionCard, TrialLab } from './Research'

const pct = (n: number) => (n > 0 ? '+' : n < 0 ? '−' : '') + Math.abs(n).toFixed(2) + '%'
const dot = (date: string) => date.replaceAll('-', '.')

// Factors: the material strategies are made of. One line per factor, compared by how well it sorts stocks.
export function FactorList({ params }: { params: URLSearchParams }) {
  const { strategies } = useStrategyData()
  const factors = allFactors()
  const dialog = useRef<HTMLDialogElement>(null)
  const [form, setForm] = useState({ name: '', kind: '계산식' as Factor['kind'], formula: '', period: '일봉', available: '전날 장 마감 뒤', trainedTo: sampleDate })
  const [error, setError] = useState('')
  return (
    <Frame screen="factors" title="팩터" params={params} caption="">
      <section className="card" aria-labelledby="factor-list-title">
        <div className="list-head">
          <h2 id="factor-list-title">
            팩터 목록 <small>{factors.length}개</small>
          </h2>
          <button
            type="button"
            className="primary"
            onClick={() => {
              setError('')
              dialog.current?.showModal()
            }}
          >
            <span className="plus" aria-hidden="true">+</span>팩터 추가
          </button>
        </div>
        <DataTable
          grid
          label="팩터 목록"
          columns={[
            { label: '팩터' },
            { label: '분류', detail: true },
            { label: '종류', detail: true },
            { label: '주기', detail: true },
            { label: '정보계수', numeric: true },
            { label: '상하위 묶음 수익 차', numeric: true, detail: true },
            { label: '쓰는 전략', numeric: true },
            { label: '상세', end: true, detail: true },
          ]}
          rows={factors.map((f) => {
            const href = onward('factors', 'factor', params, { factor: f.key })
            const users = strategies.filter((s) => factorsOf(s).includes(f.key)).length
            return {
              key: f.key,
              href,
              cells: [
                <>
                  <strong>{f.name}</strong>
                  <small>{f.key}</small>
                </>,
                f.group,
                f.kind,
                f.period,
                f.ic === undefined ? none : <span className={f.ic > 0 ? 'buy' : f.ic < 0 ? 'sell' : undefined}>{f.ic.toFixed(2)}</span>,
                f.fifths ? pct(f.fifths[4] - f.fifths[0]) + 'p' : none,
                users + '개',
                <a className="text-link" href={href}>
                  팩터 상세<span className="visually-hidden"> {f.name}</span>
                </a>,
              ],
            }
          })}
        />
        <p className="help">정보계수는 팩터 값의 순위와 이후 수익 순위의 상관입니다. 0에서 멀수록 종목을 잘 가려냅니다. 숫자는 예시 데이터입니다.</p>
      </section>
      <dialog ref={dialog} aria-labelledby="factor-add-title">
        <h2 id="factor-add-title">팩터 추가</h2>
        <form
          className="work-form"
          noValidate
          onSubmit={(e) => {
            e.preventDefault()
            const name = form.name.trim()
            if (!name) return setError('팩터의 이름을 입력하세요.')
            if (factors.some((f) => f.name === name)) return setError('같은 이름의 팩터가 이미 있습니다.')
            if (!form.formula.trim()) return setError(form.kind === '계산식' ? '계산식을 입력하세요.' : '모델이 무엇을 예측하는지 입력하세요.')
            addFactor({
              key: 'my.' + crypto.randomUUID().slice(0, 6),
              name,
              group: form.kind === '모델 점수' ? '모델' : '가격',
              kind: form.kind,
              source: '직접 작성',
              formula: form.formula.trim(),
              unit: '',
              period: form.period,
              available: form.available,
              version: 'v1',
              trainedTo: form.kind === '모델 점수' ? form.trainedTo : undefined,
            })
            dialog.current?.close()
            setForm({ ...form, name: '', formula: '' })
          }}
        >
          <label>
            팩터 이름
            <input type="text" autoFocus maxLength={20} value={form.name} onChange={(e) => (setForm({ ...form, name: e.target.value }), setError(''))} />
          </label>
          <fieldset className="choice-row">
            <legend className="field-caption">종류</legend>
            {(['계산식', '모델 점수'] as const).map((k) => (
              <label key={k}>
                <input type="radio" name="factor-kind" checked={form.kind === k} onChange={() => setForm({ ...form, kind: k })} />
                {k}
              </label>
            ))}
          </fieldset>
          <label>
            {form.kind === '계산식' ? '계산식' : '모델이 예측하는 값'}
            <input type="text" value={form.formula} onChange={(e) => (setForm({ ...form, formula: e.target.value }), setError(''))} />
          </label>
          <label>
            주기
            <select value={form.period} onChange={(e) => setForm({ ...form, period: e.target.value })}>
              {['1분봉', '일봉', '하루 한 번'].map((p) => (
                <option key={p}>{p}</option>
              ))}
            </select>
          </label>
          <label>
            값을 쓸 수 있게 되는 시각
            <select value={form.available} onChange={(e) => setForm({ ...form, available: e.target.value })}>
              {['봉이 확정된 직후', '전날 장 마감 뒤', '당일 시가를 받은 직후'].map((p) => (
                <option key={p}>{p}</option>
              ))}
            </select>
          </label>
          {form.kind === '모델 점수' && (
            <>
              <label>
                학습 기준일
                <input type="date" value={form.trainedTo} max={sampleDate} onChange={(e) => setForm({ ...form, trainedTo: e.target.value })} />
              </label>
              <p className="help">모델이 이 날까지의 자료로 학습했다는 뜻입니다. 백테스트는 이 날 이후의 기간에만 이 버전의 점수를 씁니다.</p>
            </>
          )}
          {error && (
            <p className="field-error" role="alert">
              {error}
            </p>
          )}
          <div className="work-actions">
            <button type="button" onClick={() => dialog.current?.close()}>
              취소
            </button>
            <button className="primary">팩터 추가</button>
          </div>
        </form>
      </dialog>
    </Frame>
  )
}

export function FactorDetail({ params }: { params: URLSearchParams }) {
  const { strategies } = useStrategyData()
  const f = factorOf(params.get('factor') ?? '')
  if (!f)
    return (
      <Frame screen="factor" title="팩터 상세" params={params}>
        <section className="card">
          <div className="empty-state">
            <p>팩터를 찾을 수 없습니다. 팩터 목록에서 고르세요.</p>
            <a className="button-link" href="#/factors">
              팩터
            </a>
          </div>
        </section>
      </Frame>
    )
  const users = strategies.filter((s) => factorsOf(s).includes(f.key))
  const high = Math.max(...(f.monthly ?? [0]).map(Math.abs), 0.01)
  return (
    <Frame screen="factor" title={f.name} params={params} caption={f.key + ' / ' + f.version}>
      <div className="card-row work-panels">
        <section className="card" aria-labelledby="factor-def-title">
          <div className="list-head">
            <h2 id="factor-def-title">정의</h2>
            <a className="button-link primary" href={onward('factor', 'builder', params, { factor: f.key })}>
              이 팩터로 전략 만들기
            </a>
          </div>
          <dl className="work-facts">
            {(
              [
                ['종류', f.kind],
                ['분류', f.group],
                [f.kind === '계산식' ? '계산식' : '예측하는 값', f.formula],
                ['출처', f.source],
                ['주기', f.period],
                ['값을 쓸 수 있게 되는 시각', f.available],
                ['정의 버전', f.version],
                ...(f.trainedTo ? [['학습 기준일', dot(f.trainedTo)]] : []),
              ] as [string, string][]
            ).map(([label, value]) => (
              <div key={label}>
                <dt>{label}</dt>
                <dd>{value}</dd>
              </div>
            ))}
          </dl>
          {f.kind === '모델 점수' && <p className="notice">모델 점수는 학습 기준일 이후의 기간에만 백테스트에 쓸 수 있습니다. 그 전 기간에는 그때의 모델 버전이 낸 점수가 필요합니다.</p>}
        </section>
        <section className="card" aria-labelledby="factor-use-title">
          <h2 id="factor-use-title">
            이 팩터를 쓰는 전략 <small>{users.length}개</small>
          </h2>
          {users.length ? (
            <ul className="link-list">
              {users.map((s) => (
                <li key={s.id}>
                  <a className="text-link" href={onward('factor', 'strategy', params, { strategy: s.id })}>
                    {s.name}
                  </a>
                </li>
              ))}
            </ul>
          ) : (
            <p className="muted">아직 이 팩터를 쓰는 전략이 없습니다.</p>
          )}
        </section>
      </div>
      {f.fifths && f.ic !== undefined ? (
        <div className="card-row work-panels">
          <section className="card" aria-labelledby="factor-fifths-title">
            <h2 id="factor-fifths-title">묶음별 이후 수익률</h2>
            <p>팩터 값이 작은 종목부터 큰 종목까지 다섯 묶음으로 나눴을 때 각 묶음의 이후 수익입니다. 한쪽으로 고르게 커지거나 작아져야 종목을 가려냅니다.</p>
            <div className="fifths" role="img" aria-label={'다섯 묶음의 이후 수익률: ' + f.fifths.map((v) => pct(v)).join(', ')}>
              {f.fifths.map((v, i) => (
                <div key={i} {...chartValue((i + 1) + '번째 묶음 수익률 ' + pct(v))}>
                  <span className={v >= 0 ? 'buy' : 'sell'} style={{ height: Math.max(4, Math.abs(v) * 60) + 'px' }} />
                  <small>{pct(v)}</small>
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
                <dd className={f.ic > 0 ? 'buy' : 'sell'}>{f.ic.toFixed(2)}</dd>
              </div>
              <div>
                <dt>회전율</dt>
                <dd>{f.turnover}%</dd>
              </div>
            </dl>
            <div className="fifths months" role="img" aria-label={'최근 여섯 달의 월별 정보계수: ' + (f.monthly ?? []).map((v) => v.toFixed(2)).join(', ')}>
              {(f.monthly ?? []).map((v, i) => (
                <div key={i} {...chartValue((6 + i) + '월 정보계수 ' + v.toFixed(2))}>
                  <span className={v >= 0 ? 'buy' : 'sell'} style={{ height: Math.max(4, (Math.abs(v) / high) * 56) + 'px' }} />
                  <small>{v.toFixed(2)}</small>
                  <small>{6 + i}월</small>
                </div>
              ))}
            </div>
            <p className="help">달마다 부호가 바뀌면 운으로 나온 값일 수 있습니다. 회전율이 높으면 거래가 잦아 비용이 커집니다.</p>
          </section>
        </div>
      ) : (
        <section className="card">
          <p className="muted">아직 진단하지 않은 팩터입니다. 진단은 과거 자료로 계산한 뒤에 나옵니다.</p>
        </section>
      )}
    </Frame>
  )
}

// Builder: a strategy is conditions on factors for the entry, and conditions plus fixed exits for the way out.
export function Builder({ params }: { params: URLSearchParams }) {
  const factors = allFactors()
  const first = factorOf(params.get('factor') ?? '')?.key ?? factors[0].key
  const blank = (): Condition => ({ factor: first, kind: '비교', op: '이상', value: 1 })
  const [name, setName] = useState('')
  const [entry, setEntry] = useState<Condition[]>([blank()])
  const [exit, setExit] = useState<Condition[]>([])
  const [takeProfit, setTakeProfit] = useState('3')
  const [stopLoss, setStopLoss] = useState('2')
  const [closeAt, setCloseAt] = useState('14:50')
  const [error, setError] = useState('')
  const { strategies } = useStrategyData()
  const rows = (list: Condition[], set: (next: Condition[]) => void, legend: string, id: string) => (
    <div className="cond-list" role="group" aria-labelledby={id}>
      <div className="list-head">
        <h3 id={id}>{legend}</h3>
        <button type="button" aria-label={legend + ' 추가'} onClick={() => set([...list, blank()])}>
          <span className="plus" aria-hidden="true">+</span>조건 추가
        </button>
      </div>
      {list.map((c, i) => {
        const change = (patch: Partial<Condition>) => set(list.map((x, k) => (k === i ? { ...x, ...patch } : x)))
        const unit = c.kind === '순위' ? '종목' : (factorOf(c.factor)?.unit ?? '')
        return (
          <div className="cond-row" key={i}>
            <label>
              <span className="visually-hidden">{legend} {i + 1} 팩터</span>
              <select value={c.factor} onChange={(e) => change({ factor: e.target.value })}>
                {factors.map((f) => (
                  <option key={f.key} value={f.key}>
                    {f.name}
                  </option>
                ))}
              </select>
            </label>
            <label>
              <span className="visually-hidden">{legend} {i + 1} 읽는 방식</span>
              <select value={c.kind} onChange={(e) => change({ kind: e.target.value as Condition['kind'], op: conditionOps[e.target.value as Condition['kind']][0] })}>
                <option value="비교">기준값 비교</option>
                <option value="순위">그룹 안 순위</option>
              </select>
            </label>
            <label>
              <span className="visually-hidden">{legend} {i + 1} 조건</span>
              <select value={c.op} onChange={(e) => change({ op: e.target.value as Condition['op'] })}>
                {conditionOps[c.kind].map((op) => (
                  <option key={op}>{op}</option>
                ))}
              </select>
            </label>
            <label>
              <span className="visually-hidden">{legend} {i + 1} 값{unit && ' (' + unit + ')'}</span>
              <input type="text" inputMode="decimal" value={String(c.value)} onChange={(e) => change({ value: Number(e.target.value) || 0 })} />
            </label>
            <button type="button" className="quiet" aria-label={legend + ' ' + (i + 1) + ' 삭제'} title="조건 삭제" onClick={() => set(list.filter((_, k) => k !== i))}>
              <span aria-hidden="true">×</span>
            </button>
          </div>
        )
      })}
    </div>
  )
  return (
    <Sheet screen="builder" title="전략 만들기" params={params} caption="팩터의 조건을 묶어 전략을 만듭니다">
      <section className="card" aria-labelledby="builder-title">
        <h2 id="builder-title">조건으로 만들기</h2>
        <form
          className="work-form builder"
          noValidate
          onSubmit={(e) => {
            e.preventDefault()
            const title = name.trim()
            if (!title) return setError('전략의 이름을 입력하세요.')
            if (strategies.some((s) => s.name === title)) return setError('같은 이름의 전략이 이미 있습니다.')
            if (!entry.length) return setError('진입 조건을 하나 이상 추가하세요.')
            const stop = Number(stopLoss)
            const profit = Number(takeProfit)
            if (!(stop > 0)) return setError('손절 기준을 0보다 큰 숫자로 입력하세요. 손절이 없는 전략은 만들 수 없습니다.')
            if (!(profit > 0)) return setError('익절 기준을 0보다 큰 숫자로 입력하세요.')
            const version = registerStrategy(title, { entry, exit, takeProfit: profit, stopLoss: stop, closeAt })
            location.hash = onward('builder', 'strategy', params, { strategy: version.split('@')[0] }).slice(1)
          }}
        >
          <label>
            전략 이름
            <input type="text" maxLength={20} value={name} onChange={(e) => (setName(e.target.value), setError(''))} />
          </label>
          {rows(entry, setEntry, '진입 조건', 'cond-entry')}
          <p className="help">진입 조건은 모두 충족해야 매수합니다. "그룹 안 순위"는 같은 시각에 대상 종목 그룹 전체를 견주어 정합니다.</p>
          {rows(exit, setExit, '청산 조건', 'cond-exit')}
          <div className="run-fields">
            <label>
              익절 (%)
              <input type="text" inputMode="decimal" value={takeProfit} onChange={(e) => (setTakeProfit(e.target.value), setError(''))} />
            </label>
            <label>
              손절 (%)
              <input type="text" inputMode="decimal" value={stopLoss} onChange={(e) => (setStopLoss(e.target.value), setError(''))} />
            </label>
            <label>
              시간 청산
              <select value={closeAt} onChange={(e) => setCloseAt(e.target.value)}>
                <option value="">쓰지 않음</option>
                {['14:30', '14:50', '15:10'].map((t) => (
                  <option key={t}>{t}</option>
                ))}
              </select>
            </label>
          </div>
          <p className="help">청산은 조건, 익절, 손절, 시간 중 하나라도 해당하면 매도합니다. 손절은 반드시 있어야 합니다.</p>
          <p className="notice" role="status">
            {entry.length ? entry.map(conditionText).join(', 그리고 ') + '이면 매수' : '진입 조건이 없습니다'}
          </p>
          {error && (
            <p className="field-error" role="alert">
              {error}
            </p>
          )}
          <div className="work-actions">
            <button className="primary">전략 저장</button>
            <a href="#/strategies">취소</a>
          </div>
        </form>
      </section>
      <TrialLab params={params} strategies={strategies} />
    </Sheet>
  )
}

export function StrategyDetail({ params }: { params: URLSearchParams }) {
  const { strategies, versions, assignments } = useStrategyData()
  const { executions } = useLab(versions)
  const strategy = strategies.find((s) => s.id === params.get('strategy'))
  if (!strategy)
    return (
      <Frame screen="strategy" title="전략 상세" params={params}>
        <section className="card">
          <div className="empty-state">
            <p>전략을 찾을 수 없습니다. 전략 목록에서 고르세요.</p>
            <a className="button-link" href="#/strategies">
              전략 목록
            </a>
          </div>
        </section>
      </Frame>
    )
  const own = versions.filter((v) => v.strategy === strategy.id)
  const current = own.find(assignable) ?? own.find((v) => v.verdict === '채택') ?? own[own.length - 1]
  const used = factorsOf(strategy)
  return (
    <Frame screen="strategy" title={strategy.name} params={params} caption={current.label + ' 기준'}>
      <div className="card-row work-panels">
        <section className="card" aria-labelledby="strategy-rules-title">
          <div className="list-head">
            <h2 id="strategy-rules-title">조건</h2>
            {assignable(current) ? (
              <a className="button-link primary" href={onward('strategy', 'assignment', params, { version: current.id })}>
                계좌에 배정
              </a>
            ) : (
              <a className="button-link primary" href={onward('strategy', 'research', params, { version: current.id })}>
                백테스트 실행
              </a>
            )}
          </div>
          <dl className="strategy-rules">
            <div>
              <dt className="buy">진입</dt>
              <dd>{entryText(strategy, current.params)}</dd>
            </div>
            <div>
              <dt className="sell">청산</dt>
              <dd>{exitText(strategy, current.params)}</dd>
            </div>
          </dl>
          <h3>쓰는 팩터</h3>
          {used.length ? (
            <ul className="link-list">
              {[...new Set(used)].map((key) => (
                <li key={key}>
                  <a className="text-link" href={onward('strategy', 'factor', params, { factor: key })}>
                    {factorOf(key)?.name ?? key}
                  </a>
                </li>
              ))}
            </ul>
          ) : (
            <p className="muted">팩터를 쓰지 않는 청산 전용 전략입니다.</p>
          )}
        </section>
        <section className="card" aria-labelledby="strategy-versions-title">
          <h2 id="strategy-versions-title">
            버전 <small>{own.length}개</small>
          </h2>
          <DataTable
            compact
            grid
            label={strategy.name + ' 버전'}
            columns={[{ label: '버전' }, { label: '바뀐 점', detail: true }, { label: '검증' }, { label: '결정', detail: true }, { label: '배정', numeric: true }, { label: '결과', end: true, detail: true }]}
            rows={[...own].reverse().map((v) => {
              const run = executions.filter((e) => e.version === v.id).at(-1)
              const href = onward('strategy', run ? 'result' : 'research', params, { version: v.id })
              return {
                key: v.id,
                href,
                tone: v.id === current.id ? ('saved' as const) : undefined,
                cells: [
                  v.label,
                  v.change,
                  <Badge tone={v.status === '통과' ? 'ok' : v.status === '미검증' ? 'none' : 'bad'}>{v.status}</Badge>,
                  v.verdict || '미결정',
                  assignments.filter((a) => a.version === v.id).length + '건',
                  <a className="text-link" href={href}>
                    {run ? '백테스트 결과' : '백테스트 실행'}
                    <span className="visually-hidden"> {v.label}</span>
                  </a>,
                ],
              }
            })}
          />
          <p className="help">{current.validatedOn ? '다음 주간 재검증은 ' + nextCheck(current) + '입니다.' : '아직 검증하지 않았습니다.'}</p>
        </section>
      </div>
      {!strategy.conditions && <RevisionCard key={current.id} version={current} versions={versions} strategy={strategy} params={params} />}
    </Frame>
  )
}

// Backtests: every run is a record. The list is where a run is found again, compared and opened.
export function BacktestList({ params }: { params: URLSearchParams }) {
  const { versions } = useStrategyData()
  const { executions } = useLab(versions)
  const rows = [...executions].reverse()
  return (
    <Frame screen="backtests" title="백테스트" params={params} caption="실행한 백테스트의 기록입니다">
      <section className="card" aria-labelledby="backtest-list-title">
        <div className="list-head">
          <h2 id="backtest-list-title">
            실행 기록 <small>{rows.length}건</small>
          </h2>
          <a className="button-link primary" href={onward('backtests', 'research', params)}>
            <span className="plus" aria-hidden="true">+</span>새 백테스트
          </a>
          <a className="head-link" href={onward('backtests', 'bar', params)}>
            검증 기준
          </a>
        </div>
        <DataTable
          grid
          label="백테스트 실행 기록"
          title={1}
          columns={[
            { label: '실행일' },
            { label: '전략과 버전' },
            { label: '목적', detail: true },
            { label: '검증 기간', detail: true },
            { label: '순수익률', numeric: true },
            { label: '최대 낙폭', numeric: true, detail: true },
            { label: '승률', numeric: true, detail: true },
            { label: '판정' },
            { label: '결과', end: true, detail: true },
          ]}
          rows={rows.map((e) => {
            const href = onward('backtests', 'result', params, { version: e.version, run: e.id })
            return {
              key: e.id,
              href,
              cells: [
                dot(e.day),
                versionName(versions, e.version),
                e.purpose,
                dot(e.settings.start) + ' ~ ' + dot(e.settings.end),
                <span className={signClass(pct(e.net))}>{pct(e.net)}</span>,
                pct(-e.drawdown),
                e.winRate + '%',
                <Badge tone={e.passed ? 'ok' : 'bad'}>{e.passed ? '통과' : '미달'}</Badge>,
                <a className="text-link" href={href}>
                  백테스트 결과<span className="visually-hidden"> {versionName(versions, e.version)} {dot(e.day)}</span>
                </a>,
              ],
            }
          })}
        />
      </section>
    </Frame>
  )
}

export function BarPage({ params }: { params: URLSearchParams }) {
  const { versions } = useStrategyData()
  return (
    <Frame screen="bar" title="검증 기준" params={params} caption="모든 백테스트와 주간 재검증에 적용합니다">
      <BarCard versions={versions} />
    </Frame>
  )
}
