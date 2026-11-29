import { useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { Frame } from '../workspace/Frame'
import { backLink, onward, orderLink } from '../workspace/nav'
import { saveValues, useWorkspaceValues } from '../workspace/state'
import { SearchField } from '../SearchField'
import { sampleDate, won } from '../orders'
import { Badge, DataTable, SideMark, signClass } from './Table'
import {
  accounts,
  assignable,
  blockedReason,
  locked,
  recordBacktest,
  recordVerdict,
  runs,
  stock,
  stocks,
  strategies,
  useStrategyData,
  versionName,
} from './model'
import type { Verdict, Version } from './model'

const dot = (date: string) => (date ? date.replaceAll('-', '.') : '기록 없음')
function StatusBadge({ version }: { version: Version }) {
  const tone = ({ 통과: 'ok', 미달: 'bad', 미검증: 'none', 만료: 'bad' } as const)[version.status]
  return <Badge tone={tone}>{version.status}</Badge>
}
function NotFound({ screen, params, title, text, to, label }: { screen: string; params: URLSearchParams; title: string; text: string; to: string; label: string }) {
  return (
    <Frame screen={screen} title={title} params={params}>
      <section className="card">
        <div className="empty-state">
          <p>{text}</p>
          <a className="button-link" href={to}>
            {label}
          </a>
        </div>
      </section>
    </Frame>
  )
}

export function StrategyList({ params }: { params: URLSearchParams }) {
  const { versions, assignments } = useStrategyData()
  return (
    <Frame screen="strategies" title="전략 목록" params={params}>
      <div className="card-row strategy-cards">
        {strategies.map((s) => {
          const own = versions.filter((v) => v.strategy === s.id)
          const ready = own.find(assignable)
          return (
            <section className="card strategy-card" key={s.id} aria-labelledby={'strategy-' + s.id}>
              <div>
                <h2 id={'strategy-' + s.id}>{s.name}</h2>
                <p>{s.summary}</p>
              </div>
              <DataTable
                grid
                label={s.name + ' 버전'}
                columns={[{ label: '버전' }, { label: '검증' }, { label: '결정' }, { label: '배정', end: true }]}
                rows={own.map((v) => {
                  const href = onward('strategies', v.status === '미검증' ? 'research' : 'result', params, { version: v.id })
                  return {
                    key: v.id,
                    href,
                    cells: [
                      <>
                        <a className="text-link" href={href}>
                          {v.label}
                          <span className="visually-hidden"> {v.status === '미검증' ? '퀀트 연구' : '백테스트 결과'}</span>
                        </a>
                        <small>{v.change}</small>
                      </>,
                      <>
                        <StatusBadge version={v} />
                        <small>{v.status === '미검증' ? '백테스트 필요' : dot(v.validatedOn)}</small>
                      </>,
                      v.verdict || '미결정',
                      assignable(v) ? (assignments.some((a) => a.version === v.id) ? '배정 중' : '배정 가능') : assignments.some((a) => a.version === v.id && locked(a)) ? '오늘만 운용' : '배정 불가',
                    ],
                  }
                })}
              />
              <div className="work-actions">
                {ready ? (
                  <a href={onward('strategies', 'assignment', params, { version: ready.id })}>자동매매 운용에서 {ready.label} 배정</a>
                ) : (
                  <span className="muted">배정할 수 있는 버전이 없습니다. 버전을 검증하고 채택하세요.</span>
                )}
              </div>
            </section>
          )
        })}
      </div>
    </Frame>
  )
}

function useVersion(params: URLSearchParams) {
  const data = useStrategyData()
  const id = params.get('version')
  const version = id ? data.versions.find((v) => v.id === id) : data.versions[0]
  return { ...data, version, strategy: strategies.find((s) => s.id === version?.strategy) }
}
const missingVersion = (screen: string, params: URLSearchParams, title: string) => (
  <NotFound screen={screen} params={params} title={title} text="전략 버전을 찾을 수 없습니다. 전략 목록에서 버전을 선택하세요." to="#/strategies" label="전략 목록" />
)

export function Research({ params }: { params: URLSearchParams }) {
  const { versions, version, strategy } = useVersion(params)
  if (!version || !strategy) return missingVersion('research', params, '퀀트 연구')
  const test = version.backtest
  const pick = (id: string) => {
    const next = new URLSearchParams(params)
    next.set('version', id)
    location.replace('#/research?' + next)
  }
  return (
    <Frame screen="research" title="퀀트 연구" params={params}>
      <section className="card" aria-labelledby="research-version">
        <h2 id="research-version">백테스트</h2>
        <div className="scope-filters">
          <label>
            전략
            <select value={strategy.id} onChange={(e) => pick(versions.find((v) => v.strategy === e.target.value)!.id)}>
              {strategies.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
            </select>
          </label>
          <label>
            버전
            <select value={version.id} onChange={(e) => pick(e.target.value)}>
              {versions
                .filter((v) => v.strategy === strategy.id)
                .map((v) => (
                  <option key={v.id} value={v.id}>
                    {v.label} ({v.status})
                  </option>
                ))}
            </select>
          </label>
        </div>
        <p>{strategy.summary}</p>
        <dl className="state-grid plain">
          <div>
            <dt>이 버전의 변경점</dt>
            <dd>{version.change}</dd>
          </div>
          <div>
            <dt>검증 종목</dt>
            <dd>{test.symbol}</dd>
          </div>
          <div>
            <dt>검증 기간</dt>
            <dd>{test.period}</dd>
          </div>
          <div>
            <dt>봉 주기</dt>
            <dd>{test.bar}</dd>
          </div>
          <div>
            <dt>검증 상태</dt>
            <dd>
              <StatusBadge version={version} /> {version.validatedOn && dot(version.validatedOn)}
            </dd>
          </div>
        </dl>
        <div className="work-actions">
          <button
            type="button"
            className="primary"
            onClick={() => {
              recordBacktest(version)
              location.hash = onward('research', 'result', params, { version: version.id }).slice(1)
            }}
          >
            {version.status === '미검증' ? '백테스트 실행' : '백테스트 다시 실행'}
          </button>
          {version.status !== '미검증' && <a href={onward('research', 'result', params, { version: version.id })}>최근 백테스트 결과</a>}
        </div>
      </section>
      <section className="card" aria-labelledby="research-runs">
        <h2 id="research-runs">
          실제 회차 재생 <Badge tone="none">실계좌 기록</Badge>
        </h2>
        <p>실계좌에서 판단한 회차를 당시 자료로 다시 계산해 체결과 비교합니다. 새 주문은 보내지 않습니다.</p>
        <DataTable
          grid
          label="실제 회차"
          title={1}
          columns={[{ label: '시작 회차' }, { label: '종목' }, { label: '전략과 버전' }, { label: '방향' }, { label: '계좌', detail: true }, { label: '재생', end: true, detail: true }]}
          rows={runs.map((run) => {
            const href = onward('research', 'replay', params, { run: run.id })
            return {
              key: run.id,
              href,
              cells: [
                '11.27 ' + run.session,
                stock(run.code)?.name,
                versionName(versions, run.version),
                <>
                  <SideMark side={run.side} /> {run.quantity}주
                </>,
                run.account,
                <a className="text-link" href={href}>
                  회차 재생<span className="visually-hidden"> {stock(run.code)?.name}</span>
                </a>,
              ],
            }
          })}
        />
      </section>
    </Frame>
  )
}

export function Result({ params }: { params: URLSearchParams }) {
  const { version } = useVersion(params)
  if (!version) return missingVersion('result', params, '백테스트 결과')
  return <ResultBody key={version.id + version.validatedOn + version.status} params={params} version={version} />
}
function ResultBody({ params, version }: { params: URLSearchParams; version: Version }) {
  const { versions, assignments } = useStrategyData()
  const test = version.backtest
  const name = versionName(versions, version.id)
  const [verdict, setVerdict] = useState<Verdict | ''>(version.verdict)
  const [reason, setReason] = useState(version.reason)
  // A reason the investor typed stays when the choice changes. Only the stored reason of another choice is dropped.
  const [typed, setTyped] = useState(false)
  const [error, setError] = useState<{ field: 'verdict' | 'reason'; text: string } | null>(null)
  const [message, setMessage] = useState('')
  const reasonField = useRef<HTMLTextAreaElement>(null)
  const firstChoice = useRef<HTMLInputElement>(null)
  if (version.status === '미검증')
    return (
      <NotFound screen="result" params={params} title="백테스트 결과" text={name + '은 아직 백테스트를 실행하지 않았습니다. 퀀트 연구에서 실행하면 결과가 여기에 나옵니다.'} to={'#/research?version=' + version.id} label="퀀트 연구" />
    )
  const passed = version.status === '통과'
  const pending = assignments.filter((a) => a.version === version.id && !locked(a)).length
  const metrics: [string, string, string][] = [
    ['순수익률 (비용 차감)', test.netReturn, signClass(test.netReturn)],
    ['기준 전략 수익률', test.baseline, signClass(test.baseline)],
    ['최대 낙폭', test.drawdown, signClass(test.drawdown)],
    ['청산 완료 거래', test.trades + '건', ''],
  ]
  return (
    <Frame screen="result" title="백테스트 결과" params={params}>
      <div className="card-row work-panels">
        <section className="card" aria-labelledby="result-version">
          <h2 id="result-version">
            {name} <StatusBadge version={version} />
          </h2>
          <p>
            {test.symbol}, {test.period}, {test.bar}봉. 검증일 {dot(version.validatedOn)}
          </p>
          <dl className="state-grid quad">
            {metrics.map(([label, value, tone]) => (
              <div key={label}>
                <dt>{label}</dt>
                <dd className={tone}>{value}</dd>
              </div>
            ))}
          </dl>
          <DataTable
            compact
            grid
            label="검증 기준"
            columns={[{ label: '검증 기준' }, { label: '통과 조건', wide: true }, { label: '측정값', numeric: true }, { label: '판정' }]}
            rows={test.criteria.map((c) => ({
              key: c.label,
              cells: [c.label, c.threshold, <span className={signClass(c.value)}>{c.value}</span>, <Badge tone={c.pass ? 'ok' : 'bad'}>{c.pass ? '통과' : '미달'}</Badge>],
            }))}
          />
        </section>
        <section className="card" aria-labelledby="verdict-title">
          <h2 id="verdict-title">채택 결정</h2>
          <p id="verdict-help">
            {passed
              ? '검증을 통과했습니다. 채택한 버전만 자동매매에 배정할 수 있습니다.'
              : '검증 기준에 미달해 채택할 수 없습니다. 보류하거나 기각한 사유를 남기세요.'}
          </p>
          <form
            className="work-form"
            noValidate
            onSubmit={(event) => {
              event.preventDefault()
              if (!verdict) {
                setError({ field: 'verdict', text: '채택, 보류, 기각 중 하나를 선택하세요.' })
                return firstChoice.current?.focus()
              }
              if (!reason.trim()) {
                setError({ field: 'reason', text: '결정 사유를 입력하세요.' })
                return reasonField.current?.focus()
              }
              recordVerdict(version, verdict, reason.trim())
              setError(null)
              setMessage('결정을 저장했습니다. ' + name + ', ' + verdict)
            }}
          >
            <fieldset className="choice-row" aria-describedby="verdict-help verdict-error">
              <legend className="field-caption">결정 (필수)</legend>
              {(['채택', '보류', '기각'] as const).map((v, i) => (
                <label key={v} className={v === '채택' && !passed ? 'disabled' : undefined}>
                  <input
                    ref={i === (passed ? 0 : 1) ? firstChoice : undefined}
                    type="radio"
                    name="verdict"
                    value={v}
                    checked={verdict === v}
                    disabled={v === '채택' && !passed}
                    onChange={() => {
                      setVerdict(v)
                      if (!typed) setReason(v === version.verdict ? version.reason : '')
                      setError(null)
                      setMessage('')
                    }}
                  />
                  {v}
                </label>
              ))}
            </fieldset>
            {error?.field === 'verdict' && (
              <p id="verdict-error" className="field-error" role="alert">
                {error.text}
              </p>
            )}
            {pending > 0 && verdict && verdict !== '채택' && (
              <p className="notice warn">다음 거래일 배정 {pending}건이 이 버전을 씁니다. {verdict === '보류' ? '보류로' : '기각으로'} 저장하면 그 배정은 '배정 불가'로 표시되고 주문을 보내지 않습니다.</p>
            )}
            <label>
              결정 사유 (필수)
              <textarea
                ref={reasonField}
                rows={3}
                value={reason}
                aria-invalid={error?.field === 'reason'}
                aria-describedby="reason-error"
                onChange={(e) => {
                  setReason(e.target.value)
                  setTyped(true)
                  setError(null)
                  setMessage('')
                }}
              />
            </label>
            {error?.field === 'reason' && (
              <p id="reason-error" className="field-error" role="alert">
                {error.text}
              </p>
            )}
            <div className="work-actions">
              <button className="primary">결정 저장</button>
            </div>
          </form>
          <p className="work-status" role="status">
            {message}
          </p>
          <div className="next-step">
            <h3>다음 단계</h3>
            {assignable(version) && verdict === version.verdict ? (
              <div className="work-actions">
                <a href={onward('result', 'assignment', params, { version: version.id })}>자동매매 운용에서 종목 배정</a>
              </div>
            ) : (
              <p className="muted">종목 배정은 아직 할 수 없습니다. {assignable(version) ? '바꾼 결정을 저장하지 않았습니다.' : blockedReason(version)}</p>
            )}
          </div>
        </section>
      </div>
    </Frame>
  )
}

function useRun(params: URLSearchParams) {
  const data = useStrategyData()
  const run = runs.find((r) => r.id === params.get('run'))
  return run ? { ...data, run, item: stock(run.code)!, account: accounts.find((a) => a.name === run.account)! } : null
}
const missingRun = (screen: string, params: URLSearchParams, title: string) => (
  <NotFound screen={screen} params={params} title={title} text="회차를 찾을 수 없습니다. 회차 실행 이력에서 회차를 선택하세요." to="#/log" label="회차 실행 이력" />
)
const sessionTitle = (name: string, session: string) => name + ', 11월 27일 ' + session + ' 회차'
function Facts({ items }: { items: [string, ReactNode][] }) {
  return (
    <dl className="work-facts">
      {items.map(([label, value]) => (
        <div key={label}>
          <dt>{label}</dt>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  )
}

export function Decision({ params }: { params: URLSearchParams }) {
  const found = useRun(params)
  if (!found) return missingRun('decision', params, '회차 판단 기록')
  const { run, item, account, versions } = found
  return (
    <Frame screen="decision" title="회차 판단 기록" params={params}>
      <div className="card-row work-panels">
        <section className="card" aria-labelledby="decision-title">
          <h2 id="decision-title">{sessionTitle(item.name, run.session)}</h2>
          <div className="work-metric">
            <small>AI 결정 수량</small>
            <strong>
              <SideMark side={run.side} /> {run.quantity}주
            </strong>
          </div>
          <Facts
            items={[
              ['계좌', account.label],
              ['전략과 버전', versionName(versions, run.version)],
              ['시작 회차', run.session],
              ['판단 시각', run.decidedAt],
              ['기준가', won(run.basePrice)],
              ['예상 금액', won(run.basePrice * run.quantity)],
              ['주문 결과', run.result],
            ]}
          />
        </section>
        <section className="card" aria-labelledby="evidence-title">
          <h2 id="evidence-title">판단 근거</h2>
          <Facts items={[...run.evidence, ['당시 종목 배정액', won(run.allocated)]]} />
          <div className="work-actions">
            <a href={orderLink('decision', params, run.order)}>주문 상세</a>
            <a href={onward('decision', 'replay', params, { run: run.id })}>전략 연구에서 회차 재생</a>
          </div>
        </section>
      </div>
    </Frame>
  )
}

export function Replay({ params }: { params: URLSearchParams }) {
  const found = useRun(params)
  if (!found) return missingRun('replay', params, '회차 재생')
  const { run, item, account, versions } = found
  const fromDecision = backLink('replay', params)?.[0].startsWith('#/decision')
  return (
    <Frame screen="replay" title="회차 재생" params={params}>
      <div className="card-row work-panels">
        <section className="card" aria-labelledby="replay-origin">
          <h2 id="replay-origin">
            {sessionTitle(item.name, run.session)} <Badge tone="none">실계좌 기록</Badge>
          </h2>
          <div className="work-metric">
            <small>실제 체결</small>
            <strong>
              <SideMark side={run.side} /> {run.quantity}주
            </strong>
          </div>
          <Facts
            items={[
              ['계좌', account.label],
              ['적용 버전', versionName(versions, run.version)],
              ['판단 시각', run.decidedAt],
              ['기준가', won(run.basePrice)],
            ]}
          />
          {!fromDecision && (
            <div className="work-actions">
              <a href={onward('replay', 'decision', params, { run: run.id })}>회차 판단 기록</a>
            </div>
          )}
        </section>
        <section className="card" aria-labelledby="replay-input">
          <h2 id="replay-input">
            재생 자료 <Badge tone={run.replay.ready ? 'ok' : 'bad'}>{run.replay.ready ? '재생 가능' : '재생 불가'}</Badge>
          </h2>
          <p>당시 저장한 후보 순위, 분봉, AI 응답과 계좌 한도로 신호와 수량, 체결을 다시 계산합니다. 새 주문은 보내지 않습니다.</p>
          <Facts
            items={[
              ['후보 순위', run.replay.ready ? '확보' : '없음'],
              ['분봉', '확보'],
              ['판단과 체결 기록', '확보'],
            ]}
          />
          {run.replay.ready ? (
            <div className="work-actions">
              <a className="primary" href={onward('replay', 'compare', params, { run: run.id })}>
                재생하고 실전과 비교
              </a>
            </div>
          ) : (
            <p className="notice">{run.replay.missing}</p>
          )}
        </section>
      </div>
    </Frame>
  )
}

export function Compare({ params }: { params: URLSearchParams }) {
  const found = useRun(params)
  if (!found) return missingRun('compare', params, '실전과 재생 비교')
  const { run, item } = found
  if (!run.replay.ready)
    return (
      <NotFound screen="compare" params={params} title="실전과 재생 비교" text={sessionTitle(item.name, run.session) + '는 비교할 수 없습니다. ' + run.replay.missing} to={'#/replay?run=' + run.id} label="회차 재생" />
    )
  const first = run.replay.rows.findIndex(([, actual, replayed]) => actual !== replayed)
  const value = (text: string) => (/^[▲▼]/.test(text) ? <SideMark side={text.includes('매수') ? '매수' : '매도'} /> : text)
  return (
    <Frame screen="compare" title="실전과 재생 비교" params={params}>
      <section className="card" aria-labelledby="compare-title">
        <h2 id="compare-title">
          {sessionTitle(item.name, run.session)} <Badge tone={first < 0 ? 'ok' : 'bad'}>{first < 0 ? '모든 항목 일치' : '첫 불일치: ' + run.replay.rows[first][0]}</Badge>
        </h2>
        <p>{first < 0 ? '재생 결과가 실전 기록과 같습니다.' : run.replay.rows[first][0] + '부터 달라졌습니다. 그 앞의 항목은 실전과 같습니다.'}</p>
        <DataTable
          compact
          grid
          label="실전과 재생 비교"
          columns={[{ label: '비교 항목' }, { label: '실전 기록', numeric: true }, { label: '재생 결과', numeric: true }, { label: '판정' }]}
          rows={run.replay.rows.map(([label, actual, replayed], i) => ({
            key: label,
            tone: actual !== replayed ? ('diff' as const) : undefined,
            cells: [label, value(actual), value(replayed), <Badge tone={actual === replayed ? 'ok' : 'bad'}>{actual === replayed ? '일치' : i === first ? '첫 불일치' : '불일치'}</Badge>],
          }))}
        />
        <div className="work-actions">
          <a href={orderLink('compare', params, run.order)}>주문 상세</a>
        </div>
      </section>
    </Frame>
  )
}

export function Watch({ params }: { params: URLSearchParams }) {
  const values = useWorkspaceValues()
  const codes = (values.watchCodes ?? '').split(',').filter(Boolean)
  const [query, setQuery] = useState('')
  const candidates = stocks.filter((s) => !codes.includes(s.code))
  const [choice, setChoice] = useState('')
  const [message, setMessage] = useState('')
  const [undo, setUndo] = useState<string[][]>([])
  const status = useRef<HTMLParagraphElement>(null)
  const selected = candidates.find((s) => s.code === choice) ?? candidates[0]
  const text = query.trim().toLowerCase()
  const rows = codes.flatMap((code) => {
    const s = stock(code)
    return s && (s.name.toLowerCase().includes(text) || s.code.includes(text)) ? [s] : []
  })
  const save = (next: string[]) => saveValues({ watchCodes: next.join(',') }, '관심종목', false)
  function announce(text: string, history: string[][]) {
    setMessage(text)
    setUndo(history)
    // Move focus to the message so the keyboard user lands next to the undo button.
    requestAnimationFrame(() => status.current?.focus())
  }
  return (
    <Frame screen="watch" title="관심종목" params={params} caption={'종가 기준일 ' + sampleDate.replaceAll('-', '.')}>
      <section className="card" aria-labelledby="watch-list">
        <h2 id="watch-list">
          내 관심종목 <small>{codes.length}종목</small>
        </h2>
        {codes.length > 0 && (
          <div className="work-search">
            <SearchField value={query} onSearch={setQuery} />
          </div>
        )}
        <div className="status-row">
          <p className="work-status" role="status" tabIndex={-1} ref={status}>
            {message}
          </p>
          {undo.length > 0 && (
            <button
              type="button"
              onClick={() => {
                save(undo.at(-1)!)
                announce('삭제를 되돌렸습니다.' + (undo.length > 1 ? ' 되돌릴 삭제가 ' + (undo.length - 1) + '건 더 있습니다.' : ''), undo.slice(0, -1))
              }}
            >
              되돌리기
            </button>
          )}
        </div>
        {!codes.length ? (
          <div className="empty-state">
            <p>등록한 관심종목이 없습니다. 아래에서 종목을 골라 추가하세요.</p>
          </div>
        ) : !rows.length ? (
          <div className="empty-state">
            <p>검색어에 맞는 관심종목이 없습니다.</p>
            <button
              type="button"
              onClick={() => {
                setQuery('')
                document.querySelector<HTMLInputElement>('.work-search input')?.focus()
              }}
            >
              검색어 지우기
            </button>
          </div>
        ) : (
          <DataTable
            grid
            label="관심종목"
            columns={[{ label: '종목' }, { label: '코드', detail: true }, { label: '종가', numeric: true }, { label: '전일 대비', numeric: true }, { label: 'AI 리포트', wide: true }, { label: '관리', end: true }]}
            rows={rows.map((s) => {
              const change = (s.change > 0 ? '+' : s.change < 0 ? '−' : '') + Math.abs(s.change).toFixed(2) + '%'
              return {
                key: s.code,
                cells: [
                  <>
                    {s.name}
                    <small className="grid-only" aria-hidden="true">
                      {s.code}
                    </small>
                  </>,
                  s.code,
                  won(s.price),
                  <span className={signClass(change)}>{change}</span>,
                  s.code === '000660' ? (
                    <a className="text-link" href="#/market?from=watch">
                      종목 분석 리포트<span className="visually-hidden"> {s.name}</span>
                    </a>
                  ) : (
                    <span className="muted">작성된 리포트 없음</span>
                  ),
                  <button
                    type="button"
                    className="small"
                    onClick={() => {
                      save(codes.filter((c) => c !== s.code))
                      announce('관심종목에서 삭제했습니다. ' + s.name, [...undo, codes])
                    }}
                  >
                    삭제<span className="visually-hidden"> {s.name}</span>
                  </button>,
                ],
              }
            })}
          />
        )}
      </section>
      <section className="card" aria-labelledby="watch-add">
        <h2 id="watch-add">종목 추가</h2>
        {candidates.length ? (
          <form
            className="work-inline"
            onSubmit={(e) => {
              e.preventDefault()
              save([...codes, selected.code])
              setQuery('')
              announce('관심종목에 추가했습니다. ' + selected.name, [])
            }}
          >
            <label>
              추가할 종목
              <select value={selected.code} onChange={(e) => setChoice(e.target.value)}>
                {candidates.map((s) => (
                  <option key={s.code} value={s.code}>
                    {s.name} ({s.code})
                  </option>
                ))}
              </select>
            </label>
            <button className="primary">관심종목에 추가</button>
          </form>
        ) : (
          <p className="muted">추가할 수 있는 종목을 모두 등록했습니다.</p>
        )}
      </section>
    </Frame>
  )
}
