import { useState } from 'react'
import { Frame } from '../workspace/Frame'
import { saveValues, useWorkspaceValues } from '../workspace/state'
import { SearchField } from '../SearchField'
import { sampleDate, won } from '../orders'
import { SideMark } from './Operation'
import {
  accounts,
  assignable,
  blockedReason,
  recordBacktest,
  recordVerdict,
  runs,
  stock,
  stocks,
  strategies,
  useStrategyData,
  versionName,
} from './model'
import type { Run, Verdict, Version } from './model'

const dot = (date: string) => (date ? date.replaceAll('-', '.') : '기록 없음')
function StatusBadge({ version }: { version: Version }) {
  const tone = { 통과: 'ok', 미달: 'bad', 미검증: 'none', 만료: 'bad' }[version.status]
  return <span className={'badge ' + tone}>{version.status}</span>
}
const assignmentOf = (run: Run, list: ReturnType<typeof useStrategyData>['assignments']) => list.find((a) => a.id === run.assignment)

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
              <table className="version-table" aria-label={s.name + ' 버전'}>
                <thead>
                  <tr>
                    <th scope="col">버전</th>
                    <th scope="col">검증</th>
                    <th scope="col">결정</th>
                    <th scope="col">운용</th>
                  </tr>
                </thead>
                <tbody>
                  {own.map((v) => (
                    <tr key={v.id}>
                      <th scope="row">
                        <a className="text-link" href={'#/research?version=' + v.id}>
                          {v.label}
                        </a>
                        <small>{v.change}</small>
                      </th>
                      <td>
                        <StatusBadge version={v} />
                        <small>{dot(v.validatedOn)}</small>
                      </td>
                      <td>{v.verdict || '미결정'}</td>
                      <td>{assignments.some((a) => a.version === v.id) ? '배정됨' : '없음'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <div className="work-actions">
                {ready ? (
                  <a href={'#/assignment?version=' + ready.id}>{ready.label} 종목 배정</a>
                ) : (
                  <span className="muted">배정할 수 있는 버전이 없습니다.</span>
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
  const version = data.versions.find((v) => v.id === params.get('version')) ?? data.versions[0]
  return { ...data, version, strategy: strategies.find((s) => s.id === version.strategy)! }
}

export function Research({ params }: { params: URLSearchParams }) {
  const { versions, assignments, version, strategy } = useVersion(params)
  const test = version.backtest
  const pick = (id: string) => location.replace('#/research?version=' + id)
  return (
    <Frame screen="research" title="퀀트 연구" params={params}>
      <div className="card-row work-panels">
        <section className="card" aria-labelledby="research-version">
          <h2 id="research-version">검증할 버전</h2>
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
          <dl className="work-facts">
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
                location.hash = '/result?version=' + version.id
              }}
            >
              {version.status === '미검증' ? '백테스트 실행' : '다시 검증'}
            </button>
            {version.status !== '미검증' && <a href={'#/result?version=' + version.id}>최근 백테스트 결과</a>}
          </div>
        </section>
        <section className="card" aria-labelledby="research-runs">
          <h2 id="research-runs">실제 회차 재생</h2>
          <p>실계좌에서 판단한 회차를 당시 자료로 다시 계산해 체결과 비교합니다. 새 주문은 보내지 않습니다.</p>
          <div className="work-table scroll" tabIndex={0} role="region" aria-label="실제 회차 표, 가로로 스크롤할 수 있습니다">
            <table>
              <thead>
                <tr>
                  <th scope="col">판단 시각</th>
                  <th scope="col">종목</th>
                  <th scope="col">전략과 버전</th>
                  <th scope="col">방향</th>
                  <th scope="col">계좌</th>
                  <th scope="col">재생</th>
                </tr>
              </thead>
              <tbody>
                {runs.map((run) => {
                  const a = assignmentOf(run, assignments)
                  if (!a) return null
                  return (
                    <tr key={run.id}>
                      <td>11.27 {run.decidedAt.slice(0, 5)}</td>
                      <td>{stock(a.code)?.name}</td>
                      <td>{versionName(versions, a.version)}</td>
                      <td>
                        <SideMark side={run.side} /> {run.quantity}주
                      </td>
                      <td>{a.account}</td>
                      <td>
                        <a className="text-link" href={'#/replay?run=' + run.id}>
                          회차 재생<span className="visually-hidden"> {stock(a.code)?.name}</span>
                        </a>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        </section>
      </div>
    </Frame>
  )
}

export function Result({ params }: { params: URLSearchParams }) {
  const { versions, version } = useVersion(params)
  const test = version.backtest
  const name = versionName(versions, version.id)
  const [verdict, setVerdict] = useState<Verdict | ''>(version.verdict)
  const [reason, setReason] = useState(version.reason)
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  if (version.status === '미검증')
    return (
      <Frame screen="result" title="백테스트 결과" params={params}>
        <section className="card">
          <h2>{name}</h2>
          <p className="empty">아직 백테스트를 실행하지 않았습니다. 퀀트 연구에서 실행하면 결과가 여기에 나옵니다.</p>
          <div className="work-actions">
            <a href={'#/research?version=' + version.id}>퀀트 연구</a>
          </div>
        </section>
      </Frame>
    )
  const passed = version.status === '통과'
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
          <dl className="state-grid">
            <div>
              <dt>순수익률 (비용 차감)</dt>
              <dd className={test.netReturn.startsWith('+') ? 'buy' : 'sell'}>{test.netReturn}</dd>
            </div>
            <div>
              <dt>기준 전략 수익률</dt>
              <dd>{test.baseline}</dd>
            </div>
            <div>
              <dt>최대 낙폭</dt>
              <dd className="sell">{test.drawdown}</dd>
            </div>
            <div>
              <dt>청산 완료 거래</dt>
              <dd>{test.trades}건</dd>
            </div>
          </dl>
          <div className="work-table scroll" tabIndex={0} role="region" aria-label="검증 기준 표, 가로로 스크롤할 수 있습니다">
            <table>
              <thead>
                <tr>
                  <th scope="col">검증 기준</th>
                  <th scope="col">통과 조건</th>
                  <th scope="col" className="numeric">
                    측정값
                  </th>
                  <th scope="col">판정</th>
                </tr>
              </thead>
              <tbody>
                {test.criteria.map((c) => (
                  <tr key={c.label}>
                    <td>{c.label}</td>
                    <td>{c.threshold}</td>
                    <td className="numeric">{c.value}</td>
                    <td>
                      <span className={'badge ' + (c.pass ? 'ok' : 'bad')}>{c.pass ? '통과' : '미달'}</span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
        <section className="card" aria-labelledby="verdict-title">
          <h2 id="verdict-title">채택 결정</h2>
          <p>
            {passed
              ? '검증을 통과했습니다. 채택한 버전만 자동매매에 배정할 수 있습니다.'
              : '검증 기준에 미달해 채택할 수 없습니다. 보류하거나 기각한 사유를 남기세요.'}
          </p>
          <form
            className="work-form"
            noValidate
            onSubmit={(event) => {
              event.preventDefault()
              if (!verdict) return setError('채택, 보류, 기각 중 하나를 선택하세요.')
              if (!reason.trim()) return setError('결정 사유를 입력하세요.')
              recordVerdict(version, verdict, reason.trim())
              setError('')
              setMessage(name + '을(를) ' + verdict + '으로 기록했습니다.')
            }}
          >
            <fieldset className="choice-row">
              <legend>결정</legend>
              {(['채택', '보류', '기각'] as const).map((v) => (
                <label key={v} className={v === '채택' && !passed ? 'disabled' : undefined}>
                  <input type="radio" name="verdict" value={v} checked={verdict === v} disabled={v === '채택' && !passed} onChange={() => { setVerdict(v); setError(''); setMessage('') }} />
                  {v}
                </label>
              ))}
            </fieldset>
            <label>
              결정 사유
              <textarea rows={3} value={reason} onChange={(e) => { setReason(e.target.value); setError(''); setMessage('') }} />
            </label>
            {error && <p role="alert">{error}</p>}
            <div className="work-actions">
              <button className="primary">결정 기록</button>
            </div>
          </form>
          <p className="work-status" role="status">
            {message}
          </p>
          <div className="next-step">
            <h3>다음 단계</h3>
            {assignable(version) ? (
              <div className="work-actions">
                <a href={'#/assignment?version=' + version.id}>자동매매 운용에서 종목 배정</a>
              </div>
            ) : (
              <p className="muted">종목 배정은 아직 할 수 없습니다. {blockedReason(version)}</p>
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
  const assignment = run && assignmentOf(run, data.assignments)
  return run && assignment ? { ...data, run, assignment, item: stock(assignment.code)!, account: accounts.find((a) => a.name === assignment.account)! } : null
}
function Missing({ screen, params, title }: { screen: string; params: URLSearchParams; title: string }) {
  return (
    <Frame screen={screen} title={title} params={params}>
      <section className="card">
        <p className="empty">회차를 찾을 수 없습니다. 회차 실행 이력에서 회차를 선택하세요.</p>
        <div className="work-actions">
          <a href="#/log">회차 실행 이력</a>
        </div>
      </section>
    </Frame>
  )
}

export function Decision({ params }: { params: URLSearchParams }) {
  const found = useRun(params)
  if (!found) return <Missing screen="decision" params={params} title="회차 판단 기록" />
  const { run, assignment, item, account, versions } = found
  return (
    <Frame screen="decision" title="회차 판단 기록" params={params}>
      <div className="card-row work-panels">
        <section className="card" aria-labelledby="decision-title">
          <h2 id="decision-title">
            {item.name}, 11월 27일 {run.decidedAt.slice(0, 5)} 판단
          </h2>
          <div className="work-metric">
            <small>AI 결정 수량</small>
            <strong>
              <SideMark side={run.side} /> {run.quantity}주
            </strong>
          </div>
          <dl className="work-facts">
            <div>
              <dt>계좌</dt>
              <dd>{account.label}</dd>
            </div>
            <div>
              <dt>전략과 버전</dt>
              <dd>{versionName(versions, assignment.version)}</dd>
            </div>
            <div>
              <dt>시작 회차</dt>
              <dd>{assignment.session}</dd>
            </div>
            <div>
              <dt>판단 시각</dt>
              <dd>{run.decidedAt}</dd>
            </div>
            <div>
              <dt>기준가</dt>
              <dd>{won(run.basePrice)}</dd>
            </div>
            <div>
              <dt>예상 금액</dt>
              <dd>{won(run.basePrice * run.quantity)}</dd>
            </div>
            <div>
              <dt>주문 결과</dt>
              <dd>{run.result}</dd>
            </div>
          </dl>
        </section>
        <section className="card" aria-labelledby="evidence-title">
          <h2 id="evidence-title">판단 근거</h2>
          <dl className="work-facts">
            {run.evidence.map(([label, value]) => (
              <div key={label}>
                <dt>{label}</dt>
                <dd>{value}</dd>
              </div>
            ))}
          </dl>
          <div className="work-actions">
            <a href={'#/orders/' + run.order}>주문 상세</a>
            <a href={'#/replay?' + new URLSearchParams({ run: run.id, from: 'decision' })}>회차 재생</a>
          </div>
        </section>
      </div>
    </Frame>
  )
}

export function Replay({ params }: { params: URLSearchParams }) {
  const found = useRun(params)
  if (!found) return <Missing screen="replay" params={params} title="회차 재생" />
  const { run, assignment, item, account, versions } = found
  return (
    <Frame screen="replay" title="회차 재생" params={params}>
      <div className="card-row work-panels">
        <section className="card" aria-labelledby="replay-origin">
          <h2 id="replay-origin">
            {item.name}, 11월 27일 {run.decidedAt.slice(0, 5)} 회차
          </h2>
          <div className="work-metric">
            <small>실제 체결</small>
            <strong>
              <SideMark side={run.side} /> {run.quantity}주
            </strong>
            <small>실계좌 기록입니다. 재생은 새 주문을 보내지 않습니다.</small>
          </div>
          <dl className="work-facts">
            <div>
              <dt>계좌</dt>
              <dd>{account.label}</dd>
            </div>
            <div>
              <dt>적용 버전</dt>
              <dd>{versionName(versions, assignment.version)}</dd>
            </div>
            <div>
              <dt>판단 시각</dt>
              <dd>{run.decidedAt}</dd>
            </div>
            <div>
              <dt>기준가</dt>
              <dd>{won(run.basePrice)}</dd>
            </div>
          </dl>
          <div className="work-actions">
            <a href={'#/decision?run=' + run.id}>회차 판단 기록</a>
          </div>
        </section>
        <section className="card" aria-labelledby="replay-input">
          <h2 id="replay-input">
            재생 자료 <span className={'badge ' + (run.replay.ready ? 'ok' : 'bad')}>{run.replay.ready ? '재생 가능' : '미검증'}</span>
          </h2>
          <p>당시 저장한 후보, 분봉, AI 응답과 계좌 한도로 신호와 수량, 체결을 다시 계산합니다.</p>
          <dl className="work-facts">
            <div>
              <dt>후보와 분봉</dt>
              <dd>{run.replay.ready ? '확보' : '부족'}</dd>
            </div>
            <div>
              <dt>판단과 체결 기록</dt>
              <dd>확보</dd>
            </div>
          </dl>
          {run.replay.ready ? (
            <div className="work-actions">
              <a className="primary" href={'#/compare?' + new URLSearchParams({ run: run.id, ...(params.get('from') && { from: params.get('from')! }) })}>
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
  if (!found || !found.run.replay.ready) return <Missing screen="compare" params={params} title="실전과 재생 비교" />
  const { run, item } = found
  const first = run.replay.rows.findIndex(([, actual, replayed]) => actual !== replayed)
  return (
    <Frame screen="compare" title="실전과 재생 비교" params={params}>
      <section className="card" aria-labelledby="compare-title">
        <h2 id="compare-title">
          {item.name}, 11월 27일 {run.decidedAt.slice(0, 5)} 회차{' '}
          <span className={'badge ' + (first < 0 ? 'ok' : 'bad')}>{first < 0 ? '모든 항목 일치' : '첫 불일치: ' + run.replay.rows[first][0]}</span>
        </h2>
        <p>
          {first < 0
            ? '재생 결과가 실전 기록과 같습니다.'
            : run.replay.rows[first][0] + '부터 달라졌습니다. 그 앞의 항목은 실전과 같습니다.'}
        </p>
        <div className="work-table scroll" tabIndex={0} role="region" aria-label="실전과 재생 비교 표, 가로로 스크롤할 수 있습니다">
          <table>
            <thead>
              <tr>
                <th scope="col">비교 항목</th>
                <th scope="col" className="numeric">
                  실전 기록
                </th>
                <th scope="col" className="numeric">
                  재생 결과
                </th>
                <th scope="col">판정</th>
              </tr>
            </thead>
            <tbody>
              {run.replay.rows.map(([label, actual, replayed], i) => (
                <tr key={label} className={actual !== replayed ? 'row-diff' : undefined}>
                  <td>{label}</td>
                  <td className="numeric">{actual}</td>
                  <td className="numeric">{replayed}</td>
                  <td>
                    <span className={'badge ' + (actual === replayed ? 'ok' : 'bad')}>{actual === replayed ? '일치' : i === first ? '첫 불일치' : '불일치'}</span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="work-actions">
          <a href={'#/orders/' + run.order}>주문 상세</a>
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
  const [undo, setUndo] = useState<string[] | null>(null)
  const selected = candidates.find((s) => s.code === choice) ?? candidates[0]
  const text = query.trim().toLowerCase()
  const rows = codes.map((code) => stock(code)).filter((s) => s && (s.name.toLowerCase().includes(text) || s.code.startsWith(text)))
  const save = (next: string[]) => saveValues({ watchCodes: next.join(',') }, '관심종목')
  return (
    <Frame screen="watch" title="관심종목" params={params} caption={'종가 기준일 ' + sampleDate.replaceAll('-', '.')}>
      <section className="card" aria-labelledby="watch-add">
        <h2 id="watch-add">종목 추가</h2>
        {candidates.length ? (
          <form
            className="work-inline"
            onSubmit={(e) => {
              e.preventDefault()
              save([...codes, selected.code])
              setQuery('')
              setUndo(null)
              setMessage(selected.name + '을(를) 관심종목에 추가했습니다.')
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
        <p className="work-status" role="status">
          {message}{' '}
          {undo && (
            <button
              type="button"
              className="text-button"
              onClick={() => {
                save(undo)
                setUndo(null)
                setMessage('삭제를 되돌렸습니다.')
              }}
            >
              되돌리기
            </button>
          )}
        </p>
      </section>
      <section className="card" aria-labelledby="watch-list">
        <div className="section-head">
          <h2 id="watch-list">
            내 관심종목 <small>{codes.length}종목</small>
          </h2>
          {codes.length > 0 && (
            <div className="work-search">
              <SearchField value={query} onSearch={setQuery} />
            </div>
          )}
        </div>
        {!codes.length ? (
          <p className="empty">등록한 관심종목이 없습니다. 위에서 종목을 골라 추가하세요.</p>
        ) : !rows.length ? (
          <p className="empty">
            검색어에 맞는 관심종목이 없습니다.{' '}
            <button type="button" className="text-button" onClick={() => setQuery('')}>
              검색어 지우기
            </button>
          </p>
        ) : (
          <div className="work-table scroll" tabIndex={0} role="region" aria-label="관심종목 표, 가로로 스크롤할 수 있습니다">
            <table>
              <thead>
                <tr>
                  <th scope="col">종목</th>
                  <th scope="col">코드</th>
                  <th scope="col" className="numeric">
                    종가
                  </th>
                  <th scope="col" className="numeric">
                    전일 대비
                  </th>
                  <th scope="col">AI 리포트</th>
                  <th scope="col">관리</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((s) => (
                  <tr key={s!.code}>
                    <td>{s!.name}</td>
                    <td>{s!.code}</td>
                    <td className="numeric">{won(s!.price)}</td>
                    <td className={'numeric ' + (s!.change > 0 ? 'buy' : s!.change < 0 ? 'sell' : '')}>
                      {(s!.change > 0 ? '+' : s!.change < 0 ? '−' : '') + Math.abs(s!.change).toFixed(2)}%
                    </td>
                    <td>
                      {s!.code === '000660' ? (
                        <a className="text-link" href="#/market?from=watch">
                          종목 분석 리포트<span className="visually-hidden"> {s!.name}</span>
                        </a>
                      ) : (
                        <span className="muted">작성된 리포트 없음</span>
                      )}
                    </td>
                    <td>
                      <button
                        type="button"
                        className="text-button"
                        onClick={() => {
                          setUndo(codes)
                          save(codes.filter((c) => c !== s!.code))
                          setMessage(s!.name + '을(를) 관심종목에서 삭제했습니다.')
                        }}
                      >
                        삭제<span className="visually-hidden"> {s!.name}</span>
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </Frame>
  )
}
