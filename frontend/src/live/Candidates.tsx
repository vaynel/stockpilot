import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { Badge, DataTable, none } from '../strategy/Table'
import { Frame } from '../workspace/Frame'
import { ApiError, api, explain } from './api'

interface RunSummary {
  run_id: string
  strategy_name: string
  version_no: number
  start_date: string
  end_date: string
  trades: number | null
  return_pct: number | null
  max_drawdown_pct: number | null
}
interface Validation {
  validation_id: string
  run: RunSummary | null
  compare: RunSummary | null
  counter_example: string | null
  note: string | null
}
interface Candidate {
  candidate_id: string
  name: string
  source: string
  revision: string | null
  original_rule: string
  local_changes: string | null
  hypothesis: string | null
  status: 'open' | 'adopted' | 'rejected'
  decided_at: string | null
  validations: Validation[]
}
interface Run {
  run_id: string
  strategy_name: string
  version_no: number
  status: string
  start_date: string
  end_date: string
}
const statusNames = { open: '검토 중', adopted: '채택', rejected: '기각' } as const
const statusTone = { open: 'none', adopted: 'ok', rejected: 'bad' } as const
const dot = (day: string) => day.replaceAll('-', '.')
const pct = (value: number | null | undefined) => (value == null ? none : <span className={value > 0 ? 'buy' : value < 0 ? 'sell' : undefined}>{(value > 0 ? '+' : '') + value.toFixed(2) + '%'}</span>)
const runName = (r: Run | RunSummary) => r.strategy_name + ' v' + r.version_no + ' (' + dot(r.start_date) + '부터 ' + dot(r.end_date) + '까지)'
const blank = { name: '', source: '', revision: '', original_rule: '', local_changes: '', hypothesis: '' }

// Rules the investor is looking into before they are strategies, each with the table of backtests its decision rests on.
export function Candidates({ params }: { params: URLSearchParams }) {
  const [list, setList] = useState<Candidate[] | null>(null)
  const [runs, setRuns] = useState<Run[]>([])
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  const [draft, setDraft] = useState(blank)
  const [formError, setFormError] = useState<{ field: string; text: string } | null>(null)
  const [row, setRow] = useState({ run: '', compare: '', counter: '' })
  const [rowError, setRowError] = useState<{ field: string; text: string } | null>(null)
  const addDialog = useRef<HTMLDialogElement>(null)
  const removeDialog = useRef<HTMLDialogElement>(null)
  const rowForm = useRef<HTMLFormElement>(null)
  const load = () => api<{ candidates: Candidate[] }>('GET', '/research-candidates').then((r) => (setList(r.candidates), setError('')), (reason) => setError(explain(reason)))
  useEffect(() => {
    load()
    api<{ backtests: Run[] }>('GET', '/backtests').then((r) => setRuns(r.backtests.filter((b) => b.status === 'succeeded')), () => undefined)
  }, [])
  const chosen = list?.find((c) => c.candidate_id === params.get('candidate'))
  const invalid = (field: string) => ({ 'aria-invalid': formError?.field === field || undefined, 'aria-describedby': formError?.field === field ? 'candidate-error' : undefined })
  const set = (key: keyof typeof blank) => (event: { target: { value: string } }) => (setDraft({ ...draft, [key]: event.target.value }), setFormError(null))
  const failForm = (field: string, text: string) => (setFormError({ field, text }), (addDialog.current?.querySelector('[name="' + field + '"]') as HTMLElement | null)?.focus())
  async function add(event: FormEvent) {
    event.preventDefault()
    if (!draft.name.trim()) return failForm('name', '후보의 이름을 입력하세요.')
    if (!draft.source.trim()) return failForm('source', '출처를 입력하세요. 공개 구현의 주소나 논문, 책의 이름입니다.')
    if (!draft.original_rule.trim()) return failForm('original_rule', '원본의 규칙을 입력하세요.')
    try {
      const made = await api<Candidate>('POST', '/research-candidates', draft)
      addDialog.current?.close()
      await load()
      location.hash = '#/candidates?candidate=' + made.candidate_id
    } catch (reason) {
      const taken = reason instanceof ApiError && reason.code === 'candidate_name_taken'
      failForm(taken ? 'name' : 'form', taken ? '같은 이름의 후보가 있습니다. 다른 이름을 입력하세요.' : explain(reason))
    }
  }
  async function addRow(event: FormEvent) {
    event.preventDefault()
    if (!chosen) return
    if (!row.run) return (setRowError({ field: 'run', text: '후보를 돌린 백테스트 실행을 고르세요.' }), rowForm.current?.querySelector<HTMLElement>('[name="run"]')?.focus())
    try {
      await api('POST', '/research-candidates/' + chosen.candidate_id + '/validations', { run_id: row.run, compare_run_id: row.compare || null, counter_example: row.counter })
      setRow({ run: '', compare: '', counter: '' })
      setRowError(null)
      setMessage('검증표에 줄을 더했습니다.')
      await load()
    } catch (reason) {
      const differ = reason instanceof ApiError && reason.code === 'periods_differ'
      setRowError({ field: differ ? 'compare' : 'form', text: differ ? '비교 실행은 후보의 실행과 평가 기간이 같아야 합니다. 같은 기간으로 돌린 실행을 고르세요.' : explain(reason) })
    }
  }
  async function decide(status: Candidate['status']) {
    if (!chosen) return
    try {
      await api('PUT', '/research-candidates/' + chosen.candidate_id, { name: chosen.name, source: chosen.source, revision: chosen.revision ?? '', original_rule: chosen.original_rule, local_changes: chosen.local_changes ?? '', hypothesis: chosen.hypothesis ?? '', status })
      setMessage(status === 'open' ? '결정을 되돌렸습니다. 후보는 검토 중입니다.' : '후보를 ' + statusNames[status] + '으로 기록했습니다.')
      await load()
    } catch (reason) {
      setMessage(reason instanceof ApiError && reason.code === 'candidate_not_validated' ? '검증표에 줄이 없는 후보는 채택할 수 없습니다. 백테스트 결과를 먼저 붙이세요.' : explain(reason))
    }
  }
  async function removeRow(v: Validation) {
    if (!chosen) return
    await api('DELETE', '/research-candidates/' + chosen.candidate_id + '/validations/' + v.validation_id).then(() => (setMessage('검증표의 줄을 지웠습니다.'), load()), (reason) => setMessage(explain(reason)))
  }
  async function remove() {
    if (!chosen) return
    await api('DELETE', '/research-candidates/' + chosen.candidate_id).then(
      () => (removeDialog.current?.close(), setMessage(chosen.name + ' 후보를 지웠습니다.'), (location.hash = '#/candidates'), load()),
      (reason) => (removeDialog.current?.close(), setMessage(explain(reason))),
    )
  }
  // A comparison covers the same period as the candidate's run.
  const base = runs.find((r) => r.run_id === row.run)
  const comparable = base ? runs.filter((r) => r.run_id !== base.run_id && r.start_date === base.start_date && r.end_date === base.end_date) : []
  return (
    <Frame screen="candidates" title={chosen ? chosen.name : '연구 후보'} params={params} caption="">
      {error && !list && (
        <section className="card">
          <div className="empty-state">
            <p role="alert">{error}</p>
            <button type="button" onClick={load}>
              다시 시도
            </button>
          </div>
        </section>
      )}
      {message && <p role="status">{message}</p>}
      {list && !chosen && (
        <section className="card" aria-labelledby="candidate-list-title">
          <div className="list-head">
            <h2 id="candidate-list-title">
              후보 목록 <small>{list.length}개</small>
            </h2>
            <button type="button" className="primary" onClick={() => (setDraft(blank), setFormError(null), addDialog.current?.showModal())}>
              <span className="plus" aria-hidden="true">+</span>후보 추가
            </button>
          </div>
          {list.length ? (
            <DataTable
              grid
              label="연구 후보"
              columns={[{ label: '후보' }, { label: '출처', detail: true }, { label: '리비전', detail: true }, { label: '검증', numeric: true }, { label: '상태' }]}
              rows={list.map((c) => {
                const href = '#/candidates?candidate=' + c.candidate_id
                return {
                  key: c.candidate_id,
                  href,
                  cells: [
                    <a className="text-link" href={href} aria-label={c.name + ' 후보 상세'}>
                      {c.name}
                    </a>,
                    c.source,
                    c.revision ?? none,
                    c.validations.length + '건',
                    <Badge tone={statusTone[c.status]}>{statusNames[c.status]}</Badge>,
                  ],
                }
              })}
            />
          ) : (
            <div className="empty-state">
              <p>연구 후보가 없습니다. 공개 구현이나 책에서 본 규칙을 출처와 함께 적어 두고, 백테스트 결과를 붙여 채택할지 정합니다.</p>
            </div>
          )}
        </section>
      )}
      {chosen && (
        <>
          <section className="card" aria-labelledby="candidate-facts-title">
            <div className="list-head">
              <a className="head-link" href="#/candidates">
                후보 목록
              </a>
              <h2 id="candidate-facts-title">후보</h2>
              <Badge tone={statusTone[chosen.status]}>{statusNames[chosen.status]}</Badge>
            </div>
            <dl className="work-facts">
              {(
                [
                  ['출처', chosen.source],
                  ['리비전', chosen.revision ?? '적지 않음'],
                  ['원본 규칙', chosen.original_rule],
                  ['국내 적용 변경점', chosen.local_changes ?? '적지 않음'],
                  ['검증할 가설', chosen.hypothesis ?? '적지 않음'],
                ] as [string, string][]
              ).map(([label, value]) => (
                <div key={label}>
                  <dt>{label}</dt>
                  <dd>{value}</dd>
                </div>
              ))}
            </dl>
            <div className="work-actions">
              <button type="button" onClick={() => removeDialog.current?.showModal()}>
                후보 삭제
              </button>
              {chosen.status === 'open' ? (
                <>
                  <button type="button" onClick={() => decide('rejected')}>
                    기각
                  </button>
                  <button type="button" className="primary" disabled={!chosen.validations.length} onClick={() => decide('adopted')}>
                    채택
                  </button>
                </>
              ) : (
                <button type="button" onClick={() => decide('open')}>
                  결정 되돌리기
                </button>
              )}
            </div>
            <p className="help">채택과 기각은 기록입니다. 채택해도 전략이 만들어지거나 배정되지 않습니다. 채택은 검증표에 줄이 있어야 합니다.</p>
          </section>
          <section className="card" aria-labelledby="candidate-table-title">
            <h2 id="candidate-table-title">
              검증표 <small>{chosen.validations.length}건</small>
            </h2>
            {chosen.validations.length ? (
              <DataTable
                grid
                label="검증표"
                columns={[{ label: '평가 기간' }, { label: '후보 수익률', numeric: true }, { label: '비교 수익률', numeric: true }, { label: '최대 낙폭', numeric: true }, { label: '거래', numeric: true, detail: true }, { label: '반례', detail: true }, { label: '삭제', end: true }]}
                rows={chosen.validations.map((v) => ({
                  key: v.validation_id,
                  cells: [
                    v.run ? <span title={runName(v.run)}>{dot(v.run.start_date) + '부터 ' + dot(v.run.end_date) + '까지'}</span> : <span className="muted">실행이 지워짐</span>,
                    pct(v.run?.return_pct),
                    v.compare ? <span title={runName(v.compare)}>{pct(v.compare.return_pct)}</span> : none,
                    v.run?.max_drawdown_pct == null ? none : v.run.max_drawdown_pct.toFixed(2) + '%',
                    v.run?.trades == null ? none : v.run.trades + '건',
                    v.counter_example ? <span title={v.counter_example}>{v.counter_example}</span> : none,
                    <button type="button" className="icon-button" aria-label={(v.run ? dot(v.run.start_date) + ' ' : '') + '검증 줄 삭제'} onClick={() => removeRow(v)}>
                      ×
                    </button>,
                  ],
                }))}
              />
            ) : (
              <p className="muted">아직 붙인 백테스트 결과가 없습니다.</p>
            )}
            <p className="help">수익률은 수수료, 세금, 미끄러짐을 뺀 값입니다. 비교 수익률은 같은 평가 기간에 돌린 비교 전략의 수익률입니다.</p>
            <form ref={rowForm} className="work-form" noValidate onSubmit={addRow}>
              <label>
                후보의 백테스트 실행
                <select name="run" value={row.run} onChange={(e) => (setRow({ ...row, run: e.target.value, compare: '' }), setRowError(null))} aria-invalid={rowError?.field === 'run' || undefined} aria-describedby={rowError?.field === 'run' ? 'candidate-row-error' : undefined}>
                  <option value="">고르지 않음</option>
                  {runs.map((r) => (
                    <option key={r.run_id} value={r.run_id}>
                      {runName(r)}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                비교 전략의 실행 <span className="optional">(선택)</span>
                <select name="compare" value={row.compare} disabled={!base} onChange={(e) => (setRow({ ...row, compare: e.target.value }), setRowError(null))} aria-invalid={rowError?.field === 'compare' || undefined} aria-describedby={rowError?.field === 'compare' ? 'candidate-row-error' : undefined}>
                  <option value="">{base && !comparable.length ? '같은 기간의 실행이 없음' : '고르지 않음'}</option>
                  {comparable.map((r) => (
                    <option key={r.run_id} value={r.run_id}>
                      {runName(r)}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                가설이 성립하지 않은 사례 <span className="optional">(선택)</span>
                <textarea name="counter" maxLength={1000} rows={2} value={row.counter} onChange={(e) => setRow({ ...row, counter: e.target.value })} />
              </label>
              {!runs.length && <p className="help">끝난 백테스트 실행이 없습니다. 백테스트 화면에서 후보의 규칙으로 만든 전략을 먼저 돌리세요.</p>}
              {rowError && (
                <p id="candidate-row-error" className="field-error" role="alert">
                  {rowError.text}
                </p>
              )}
              <div className="work-actions">
                <a href="#/backtests">백테스트</a>
                <button className="primary" disabled={!runs.length}>
                  검증표에 더하기
                </button>
              </div>
            </form>
          </section>
          <dialog ref={removeDialog} aria-labelledby="candidate-remove-title">
            <h2 id="candidate-remove-title">후보 삭제</h2>
            <p>{chosen.name} 후보와 검증표 {chosen.validations.length}건을 삭제합니다. 백테스트 실행은 남습니다.</p>
            <div className="work-actions">
              <button type="button" onClick={() => removeDialog.current?.close()}>
                취소
              </button>
              <button type="button" className="danger-fill" onClick={remove}>
                삭제
              </button>
            </div>
          </dialog>
        </>
      )}
      <dialog ref={addDialog} aria-labelledby="candidate-add-title">
        <h2 id="candidate-add-title">후보 추가</h2>
        <form className="work-form" noValidate onSubmit={add}>
          <label>
            이름
            <input name="name" type="text" maxLength={60} value={draft.name} onChange={set('name')} {...invalid('name')} />
          </label>
          <label>
            출처
            <input name="source" type="text" maxLength={300} placeholder="github.com/example/turtle" value={draft.source} onChange={set('source')} {...invalid('source')} />
          </label>
          <label>
            리비전 <span className="optional">(선택)</span>
            <input name="revision" type="text" maxLength={100} placeholder="a1b2c3d" value={draft.revision} onChange={set('revision')} />
          </label>
          <label>
            원본 규칙
            <textarea name="original_rule" maxLength={2000} rows={3} value={draft.original_rule} onChange={set('original_rule')} {...invalid('original_rule')} />
          </label>
          <label>
            국내 적용 변경점 <span className="optional">(선택)</span>
            <textarea name="local_changes" maxLength={2000} rows={2} value={draft.local_changes} onChange={set('local_changes')} />
          </label>
          <label>
            검증할 가설 <span className="optional">(선택)</span>
            <textarea name="hypothesis" maxLength={1000} rows={2} value={draft.hypothesis} onChange={set('hypothesis')} />
          </label>
          {formError && (
            <p id="candidate-error" className="field-error" role="alert">
              {formError.text}
            </p>
          )}
          <div className="work-actions">
            <button type="button" onClick={() => addDialog.current?.close()}>
              취소
            </button>
            <button className="primary">후보 추가</button>
          </div>
        </form>
      </dialog>
    </Frame>
  )
}
