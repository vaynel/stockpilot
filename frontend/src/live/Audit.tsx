import { useEffect, useState } from 'react'
import { won } from '../orders'
import { SearchField } from '../SearchField'
import { Badge, DataTable, none } from '../strategy/Table'
import { Frame } from '../workspace/Frame'
import { onward } from '../workspace/nav'
import { api, ApiError, explain, stamp } from './api'
import { kindNames } from './Alerts'
import { useSession } from './session'

interface AuditEvent {
  actor: string
  audit_id: string
  occurred_at: string
  action: string
  outcome: 'succeeded' | 'failed'
  target_type: string
  target_id: string | null
  account_id: string | null
  account_alias: string | null
  reason_code: string | null
  changes: Record<string, [unknown, unknown]>
  // The viewer account that did it, when it was not the investor.
  viewer: string | null
}
interface Page {
  events: AuditEvent[]
  next_before: string | null
  groups: string[]
}

const groupNames: Record<string, string> = { trading: '자동매매 스위치와 한도', assignment: '전략 배정', strategy: '전략', account: '계좌 연결', cash_flow: '입출금 기록', notification: '알림 채널', service_key: '외부 서비스 키', session: '로그인', viewer: '조회 전용 계정', user: '계정' }
const actionNames: Record<string, string> = {
  'trading.halt': '전체 정지',
  'trading.resume': '전체 정지 풀기',
  'trading.account_on': '계좌 자동매수 켜기',
  'trading.auto_sell': '계좌 자동매도 설정',
  'trading.account_off': '계좌 자동매수 끄기',
  'trading.stop_resolved': '자동 중지 풀기',
  'assignment.create': '배정 추가',
  'assignment.change': '배정 수정',
  'assignment.delete': '배정 삭제',
  'account.connect': '계좌 연결',
  'cash_flow.add': '입출금 기록 추가',
  'cash_flow.remove': '입출금 기록 삭제',
  'account.replace_key': '키 교체',
  'account.disconnect': '계좌 연결 해제',
  'account.remove': '계좌 삭제',
  'notification.channel_add': '알림 채널 추가',
  'notification.channel_change': '알림 채널 수정',
  'notification.channel_remove': '알림 채널 삭제',
  'session.log_in': '로그인',
  'session.log_out': '로그아웃',
  'user.sign_up': '계정 만들기',
  'user.goal': '주간 목표 저장',
  'user.criteria': '검증 기준 저장',
  'user.entry_filters': '위험 공시 제외 설정',
  'trading.max_order_pct': '주문 한 건의 최대 비율',
  'service_key.save': '외부 서비스 키 저장',
  'service_key.delete': '외부 서비스 키 삭제',
  'service_key.ai': '사용할 AI 저장',
  'report.request': '리포트 만들기',
  'report.delete': '리포트 삭제',
  'strategy.build': '전략 만들기',
  'strategy.archive': '전략 보관',
  'strategy.restore': '전략 복원',
  'strategy.delete': '전략 삭제',
  'factor.register': '팩터 등록',
  'factor.remove': '팩터 삭제',
  'candidate.create': '연구 후보 추가',
  'candidate.decide': '연구 후보 판정',
  'candidate.delete': '연구 후보 삭제',
  'viewer.add': '조회 전용 계정 추가',
  'viewer.remove': '조회 전용 계정 삭제',
}
const fieldNames: Record<string, string> = {
  halted: '전체 정지',
  auto_enabled: '자동매수',
  auto_sell_enabled: '자동매도',
  max_order_krw: '주문 한 건의 최대 금액',
  daily_loss_limit_krw: '하루 손실 한도',
  flow_date: '날짜',
  direction: '구분',
  amount_krw: '금액',
  budget_krw: '예산',
  max_positions: '동시 보유 종목 수',
  enabled: '사용',
  version_id: '전략 버전 번호',
  events: '받을 알림',
  kind: '채널 종류',
  address: '웹훅 주소',
  broker: '증권사',
  viewer: '조회 전용 계정',
  masked_key: '앱 키의 끝자리',
  environment: '실전과 모의 구분',
  archive_reason: '보관 사유',
  symbol: '종목 코드',
  week: '대상 주',
}
const reportKinds: Record<string, string> = { stock: '종목 분석', weekly: '주간 리포트', portfolio: '포트폴리오 분석' }
const fieldLabel = (action: string, field: string) => (action.startsWith('report.') && field === 'kind' ? '리포트 종류' : (fieldNames[field] ?? field))
const reasonNames: Record<string, string> = {
  authentication_failed: '아이디 또는 비밀번호가 맞지 않음',
  broker_auth_failed: '증권사가 키를 받아들이지 않음',
  account_mismatch: '키와 계좌번호가 맞지 않음',
  broker_unavailable: '증권사 응답 없음',
  daily_loss: '하루 손실 한도 도달',
  order_failures: '주문 거절 3회 연속',
}
const same = (pair: [unknown, unknown]) => JSON.stringify(pair[0]) === JSON.stringify(pair[1])
// Saving new limits leaves the switch where it was. That record is a change of limits, not a switching on or off.
const actionOf = (e: AuditEvent) => (e.action.startsWith('trading.account_') && e.changes.auto_enabled && same(e.changes.auto_enabled) ? '계좌 한도 변경' : (actionNames[e.action] ?? e.action))
function valueText(field: string, value: unknown, action = ''): string {
  if (value === null || value === undefined || value === '') return '없음'
  if (typeof value === 'boolean') return field === 'halted' ? (value ? '정지' : '주문 가능') : value ? '켜짐' : '꺼짐'
  if (Array.isArray(value)) return value.map((v) => kindNames[String(v)]?.[0] ?? String(v)).join(', ') || '없음'
  if (field.endsWith('_krw')) return won(Number(value))
  if (field === 'broker') return { kis: '한국투자증권', kiwoom: '키움증권' }[String(value)] ?? String(value)
  if (field === 'environment') return { real: '실전', paper: '모의' }[String(value)] ?? String(value)
  if (action.startsWith('report.') && field === 'kind') return reportKinds[String(value)] ?? String(value)
  return String(value)
}
function summary(e: AuditEvent) {
  // Values that stayed the same are left to the detail screen.
  const fields = Object.keys(e.changes).filter((field) => !same(e.changes[field]))
  if (!fields.length) return e.reason_code ? (reasonNames[e.reason_code] ?? e.reason_code) : ''
  const [before, after] = e.changes[fields[0]]
  return fieldLabel(e.action, fields[0]) + ': ' + valueText(fields[0], before, e.action) + ' → ' + valueText(fields[0], after, e.action) + (fields.length > 1 ? ' 외 ' + (fields.length - 1) + '건' : '')
}
const outcome = (e: AuditEvent) => <Badge tone={e.outcome === 'succeeded' ? 'ok' : 'bad'}>{e.outcome === 'succeeded' ? '성공' : '실패'}</Badge>
const accountOf = (e: AuditEvent) => (e.account_id ? (e.account_alias ?? '삭제한 계좌') : '')

// What the investor changed and when: switches, limits, assignments, account connections, channels and logins.
function AuditList({ params }: { params: URLSearchParams }) {
  const group = params.get('kind') ?? ''
  const [draftKind, setDraftKind] = useState(group)
  const [words, setWords] = useState('')
  const [events, setEvents] = useState<AuditEvent[] | null>(null)
  const [next, setNext] = useState<string | null>(null)
  const [groups, setGroups] = useState<string[]>([])
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  useEffect(() => setDraftKind(group), [group])
  const read = (before?: string) => {
    const query = new URLSearchParams()
    if (group) query.set('group', group)
    if (before) query.set('before', before)
    setLoading(true)
    return api<Page>('GET', '/audit' + (query.size ? '?' + query : ''))
      .then(
        (page) => {
          setEvents((shown) => (before && shown ? [...shown, ...page.events] : page.events))
          setNext(page.next_before)
          setGroups(page.groups)
          setError('')
        },
        (reason) => {
          if (reason instanceof ApiError && reason.status === 403) {
            setEvents(null)
            setNext(null)
          }
          setError(explain(reason))
        },
      )
      .finally(() => setLoading(false))
  }
  useEffect(() => {
    setEvents(null)
    read()
  }, [group])
  function applyKind(kind: string) {
    const query = new URLSearchParams(params)
    if (kind) query.set('kind', kind)
    else query.delete('kind')
    location.replace('#/audit' + (query.size ? '?' + query : ''))
  }
  const dirty = draftKind !== group
  const options: [string, string][] = [['', '전체'], ...(groups.length ? groups : Object.keys(groupNames)).map((g): [string, string] => [g, groupNames[g] ?? g])]
  const term = words.trim().toLowerCase()
  const visible = (events ?? []).filter((e) => {
    if (!term) return true
    const text = [stamp(e.occurred_at), actionOf(e), e.actor, e.outcome === 'succeeded' ? '성공' : '실패', accountOf(e), summary(e)].join(' ').toLowerCase()
    return text.includes(term)
  })
  return (
    <Frame screen="audit" title="감사 로그" params={params} caption="">
      <section className="card" aria-labelledby="audit-title">
        <div className="section-head">
          <h2 id="audit-title">기록 조회</h2>
          <div className="query-actions">
            {dirty && (
              <button type="button" className="quiet" onClick={() => setDraftKind(group)}>
                변경 취소
              </button>
            )}
            <button
              type="button"
              className="quiet"
              onClick={() => {
                setWords('')
                setDraftKind('')
                if (group) applyKind('')
              }}
            >
              조건 초기화
            </button>
          </div>
        </div>
        <form
          className="filter-form"
          aria-label="기록 조회"
          onSubmit={(event) => {
            event.preventDefault()
            applyKind(draftKind)
          }}
          onKeyDown={(event) => {
            if (event.key === 'Escape' && !event.nativeEvent.isComposing) setDraftKind(group)
          }}
        >
          <div className="filterbar one-filter with-search">
            <SearchField value={words} onSearch={setWords} label="기록 검색" placeholder="작업, 수행자, 계좌, 내용" />
            <label>
              기록 종류
              <select value={draftKind} onChange={(event) => setDraftKind(event.target.value)}>
                {options.map(([key, name]) => (
                  <option key={key} value={key}>
                    {name}
                  </option>
                ))}
              </select>
            </label>
            <button type="submit" className="primary">
              조회
            </button>
          </div>
          <p className="query-hint" role="status">
            {dirty ? '조회를 누르면 반영됩니다.' : ''}
          </p>
        </form>
        {events && !error && (
          <div className="summary" role="status" aria-live="polite" aria-atomic="true">
            <strong>기록 {visible.length + '건' + (!term && next ? ' 이상' : '')}</strong>
            {term && (
              <>
                {' '}
                <span>불러온 {events.length}건 중</span>
              </>
            )}
          </div>
        )}
        {error && (
          <div className="empty-state">
            <p role="alert">{error}</p>
            <button type="button" onClick={() => read()}>
              다시 시도
            </button>
          </div>
        )}
        {events && !visible.length && !error && (
          <div className="empty-state">
            <p>{term ? '검색어에 맞는 기록이 없습니다.' : group ? '이 종류의 기록이 없습니다.' : '기록이 없습니다.'}</p>
            {term && (
              <button type="button" onClick={() => setWords('')}>
                검색어 지우기
              </button>
            )}
          </div>
        )}
        {events && visible.length > 0 && (
          <>
            <DataTable
              grid
              label="감사 로그"
              title={1}
              columns={[{ label: '발생 일시' }, { label: '작업' }, { label: '수행자' }, { label: '결과' }, { label: '계좌', detail: true }, { label: '내용', detail: true, wide: true }]}
              rows={visible.map((e) => {
                const href = onward('audit', 'auditDetails', params, { event: e.audit_id })
                return {
                  key: e.audit_id,
                  href,
                  cells: [
                    stamp(e.occurred_at),
                    <a className="text-link" href={href} aria-label={actionOf(e) + ' ' + stamp(e.occurred_at) + ' 상세'}>
                      {actionOf(e)}
                    </a>,
                    <span title={e.actor}>{e.actor}</span>,
                    outcome(e),
                    accountOf(e) || none,
                    summary(e) ? (
                      <span className="clip" title={summary(e)}>
                        {summary(e)}
                      </span>
                    ) : (
                      none
                    ),
                  ],
                }
              })}
            />
            {next && (
              <div className="work-actions">
                <button type="button" disabled={loading} onClick={() => read(next)}>
                  이전 기록 더 보기
                </button>
              </div>
            )}
          </>
        )}
      </section>
    </Frame>
  )
}

// One record with every value it changed, before and after.
function AuditRecord({ params }: { params: URLSearchParams }) {
  const id = params.get('event')
  const [entry, setEntry] = useState<AuditEvent | null>(null)
  const [error, setError] = useState('')
  useEffect(() => {
    setEntry(null)
    if (id) api<AuditEvent>('GET', '/audit/' + id).then((found) => (setEntry(found), setError('')), (reason) => setError(explain(reason)))
  }, [id])
  const fields = entry ? Object.keys(entry.changes) : []
  return (
    <Frame screen="auditDetails" title="설정 변경 상세" params={params} caption="">
      {(!id || error) && (
        <section className="card">
          <div className="empty-state">
            <p role={error ? 'alert' : undefined}>{error || '기록을 고르지 않았습니다. 감사 로그에서 기록을 선택하세요.'}</p>
            <a className="text-link" href="#/audit">
              감사 로그
            </a>
          </div>
        </section>
      )}
      {entry && (
        <section className="card" aria-labelledby="audit-detail-title">
          <div className="list-head">
            <h2 id="audit-detail-title">{actionOf(entry)}</h2>
            {outcome(entry)}
          </div>
          <dl className="work-facts">
            <div>
              <dt>발생 일시</dt>
              <dd>{stamp(entry.occurred_at)}</dd>
            </div>
            <div>
              <dt>계좌</dt>
              <dd>{accountOf(entry) || '해당 없음'}</dd>
            </div>
            <div>
              <dt>수행자</dt>
              <dd>{entry.actor}</dd>
            </div>
            {entry.reason_code && (
              <div>
                <dt>사유</dt>
                <dd>{reasonNames[entry.reason_code] ?? entry.reason_code}</dd>
              </div>
            )}
          </dl>
          {fields.length ? (
            <DataTable
              compact
              grid
              label="변경 전후 값"
              columns={[{ label: '항목' }, { label: '변경 전' }, { label: '변경 후' }]}
              rows={fields.map((field) => ({ key: field, cells: [fieldLabel(entry.action, field), valueText(field, entry.changes[field][0], entry.action), same(entry.changes[field]) ? valueText(field, entry.changes[field][1], entry.action) : <strong>{valueText(field, entry.changes[field][1], entry.action)}</strong>] }))}
            />
          ) : (
            <p className="muted">이 작업은 바꾼 값이 없습니다.</p>
          )}
        </section>
      )}
    </Frame>
  )
}

function AuditAccessDenied() {
  return <main className="container work-page"><h1>감사 로그</h1><p role="alert">관리자만 감사 로그를 열 수 있습니다.</p><a href="#/orders">주문 이력으로</a></main>
}

export function AuditLog({ params }: { params: URLSearchParams }) {
  return useSession()?.can_read_audit === true ? <AuditList params={params} /> : <AuditAccessDenied />
}

export function AuditDetail({ params }: { params: URLSearchParams }) {
  return useSession()?.can_read_audit === true ? <AuditRecord params={params} /> : <AuditAccessDenied />
}
