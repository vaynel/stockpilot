import { Frame } from '../workspace/Frame'
import { onward, orderLink } from '../workspace/nav'
import { useWorkspaceState } from '../workspace/state'
import type { AuditEntry } from '../workspace/state'
import { SearchField } from '../SearchField'
import { fills, won } from '../orders'
import { Badge, DataTable, SideMark, Stamp, none } from '../strategy/Table'
import { accounts, runs, stock, useStrategyData, versionName } from '../strategy/model'

// One row per event of a session: the decision, the fill, or the reason nothing ran.
function sessionEvents(versions: ReturnType<typeof useStrategyData>['versions']) {
  const ran = runs.flatMap((run) => {
    const fill = fills.find((f) => f.id === run.order)
    const base = { account: run.account, strategy: versionName(versions, run.version), name: stock(run.code)?.name ?? '', code: run.code, side: run.side, run: run.id }
    return [
      { ...base, key: run.id + '-d', time: run.decidedAt, event: '수량 결정', ran: '실행함', amount: 0, order: '' },
      ...(fill ? [{ ...base, key: run.id + '-f', time: fill.time, event: '체결', ran: '실행함', amount: fill.amount, order: fill.id }] : []),
    ]
  })
  const skipped = [
    { key: 'skip-1', account: '한국투자증권', strategy: '배정 없음', name: '', code: '', side: null, run: '', time: '09:30:00', event: '시작 건너뜀', ran: '실행 안 함', amount: 0, order: '', reason: '계좌의 자동매매가 꺼져 있었습니다.' },
  ]
  return [...ran.map((e) => ({ ...e, reason: '' })), ...skipped].sort((a, b) => b.time.localeCompare(a.time))
}

export function SessionLog({ params }: { params: URLSearchParams }) {
  const { versions } = useStrategyData()
  const query = params.get('q') ?? ''
  const account = accounts.find((a) => a.name === params.get('account'))?.name ?? ''
  const all = sessionEvents(versions)
  const kinds = [...new Set(all.map((e) => e.event))]
  const kind = kinds.includes(params.get('kind') ?? '') ? params.get('kind')! : ''
  const term = query.replace(/\s/g, '').toLowerCase()
  const rows = all.filter(
    (e) => (!account || e.account === account) && (!kind || e.event === kind) && (e.strategy + e.name + e.code + e.order).replace(/\s/g, '').toLowerCase().includes(term),
  )
  function filter(key: string, value: string) {
    // Read from the address, not from this render: two conditions changed in a row must both stay.
    const next = new URLSearchParams(location.hash.split('?')[1])
    if (value) next.set(key, value)
    else next.delete(key)
    location.replace('#/log' + (next.size ? '?' + next : ''))
  }
  return (
    <Frame screen="log" title="회차 실행 이력" params={params} caption="자동매매 회차가 판단하고 실행한 기록입니다">
      <section className="card" aria-labelledby="session-log-title">
        <div className="section-head">
          <h2 id="session-log-title">11월 27일 회차</h2>
          <small role="status">{rows.length === all.length ? all.length + '건' : all.length + '건 중 ' + rows.length + '건'}</small>
        </div>
        <div className="scope-filters">
          <div className="work-search">
            <SearchField value={query} onSearch={(value) => filter('q', value)} label="전략 또는 종목 검색" placeholder="전략명, 종목명, 코드, 주문 번호" />
          </div>
          <label>
            계좌
            <select value={account} onChange={(e) => filter('account', e.target.value)}>
              <option value="">전체 계좌</option>
              {accounts.map((a) => (
                <option key={a.name} value={a.name}>
                  {a.label}
                </option>
              ))}
            </select>
          </label>
          <label>
            발생 사건
            <select value={kind} onChange={(e) => filter('kind', e.target.value)}>
              <option value="">전체 사건</option>
              {kinds.map((k) => (
                <option key={k}>{k}</option>
              ))}
            </select>
          </label>
        </div>
        {rows.length ? (
          <DataTable
            grid
            label="회차 실행 이력"
            title={4}
            columns={[
              { label: '발생 일시' },
              { label: '전략과 버전', detail: true },
              { label: '종목' },
              { label: '실행 여부', detail: true },
              { label: '발생 사건' },
              { label: '방향' },
              { label: '체결 금액', numeric: true, detail: true },
              { label: '계좌', detail: true },
              { label: '상세', end: true, detail: true },
            ]}
            rows={rows.map((e) => {
              const href = e.order ? orderLink('log', params, e.order) : e.run ? onward('log', 'decision', params, { run: e.run }) : undefined
              return {
                key: e.key,
                href,
                cells: [
                  <Stamp date="2026-11-27" time={e.time} />,
                  e.strategy,
                  e.name || none,
                  e.ran === '실행함' ? e.ran : <Badge tone="none">{e.ran}</Badge>,
                  <>
                    {e.event}
                    {e.reason && <small>{e.reason}</small>}
                  </>,
                  e.side ? <SideMark side={e.side} /> : none,
                  e.amount ? won(e.amount) : none,
                  e.account,
                  href ? (
                    <a className="text-link" href={href}>
                      {e.order ? '주문 상세' : '판단 기록'}
                      <span className="visually-hidden"> {e.name}</span>
                    </a>
                  ) : (
                    none
                  ),
                ],
              }
            })}
          />
        ) : (
          <div className="empty-state">
            <p>조회 조건에 맞는 회차 기록이 없습니다.</p>
            <button
              type="button"
              onClick={() => {
                location.replace('#/log')
                document.querySelector<HTMLInputElement>('.work-search input')?.focus()
              }}
            >
              조건 초기화
            </button>
          </div>
        )}
      </section>
    </Frame>
  )
}

const seeded: AuditEntry = {
  id: 'seed-1',
  time: '2026-11-26T23:55:00.000Z',
  source: '운용 한도 변경',
  items: [{ field: '키움증권 주문 한도', before: '500,000원', after: '1,000,000원' }],
}
const when = (time: string) =>
  new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Seoul', year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit' })
    .format(new Date(time))
    .replaceAll('-', '.')
const accountOf = (entry: AuditEntry) => accounts.find((a) => entry.items.some((item) => item.field.startsWith(a.name)))?.name ?? '공통'
function useAuditEvents() {
  const { events } = useWorkspaceState()
  return [...events, seeded]
}

export function AuditLog({ params }: { params: URLSearchParams }) {
  const events = useAuditEvents()
  const query = params.get('q') ?? ''
  const setQuery = (value: string) => {
    const next = new URLSearchParams(params)
    if (value) next.set('q', value)
    else next.delete('q')
    location.replace('#/audit' + (next.size ? '?' + next : ''))
  }
  const term = query.replace(/\s/g, '').toLowerCase()
  const rows = events.filter((e) => (e.source + accountOf(e) + when(e.time) + e.items.map((i) => i.field + i.before + i.after).join('')).replace(/[\s,]/g, '').toLowerCase().includes(term.replaceAll(',', '')))
  return (
    <Frame screen="audit" title="감사 로그" params={params} caption="설정과 운용 상태를 바꾼 기록입니다">
      <section className="card" aria-labelledby="audit-title">
        <div className="section-head">
          <h2 id="audit-title">변경 기록</h2>
          <small role="status">{rows.length === events.length ? events.length + '건' : events.length + '건 중 ' + rows.length + '건'}</small>
        </div>
        <div className="work-search">
          <SearchField value={query} onSearch={setQuery} label="기록 검색" placeholder="작업, 계좌, 값" />
        </div>
        {rows.length ? (
          <DataTable
            grid
            label="감사 로그"
            title={1}
            columns={[{ label: '발생 일시' }, { label: '작업' }, { label: '결과', detail: true }, { label: '행위자', detail: true }, { label: '계좌' }, { label: '내용', detail: true }, { label: '상세', end: true, detail: true }]}
            rows={rows.map((e) => {
              const href = onward('audit', 'auditDetails', params, { event: e.id })
              const first = e.items[0]
              return {
                key: e.id,
                href,
                cells: [
                  <Stamp date={when(e.time).slice(0, 10).replaceAll('.', '-')} time={when(e.time).slice(11)} />,
                  e.source,
                  <Badge tone="ok">저장</Badge>,
                  '투자자',
                  accountOf(e),
                  first.field + ': ' + first.before + ' → ' + first.after + (e.items.length > 1 ? ' 외 ' + (e.items.length - 1) + '건' : ''),
                  <a className="text-link" href={href}>
                    변경 상세<span className="visually-hidden"> {when(e.time)}</span>
                  </a>,
                ],
              }
            })}
          />
        ) : (
          <div className="empty-state">
            <p>조회 조건에 맞는 기록이 없습니다.</p>
            <button
              type="button"
              onClick={() => {
                setQuery('')
                document.querySelector<HTMLInputElement>('.work-search input')?.focus()
              }}
            >
              검색 초기화
            </button>
          </div>
        )}
      </section>
    </Frame>
  )
}

export function AuditDetail({ params }: { params: URLSearchParams }) {
  const entry = useAuditEvents().find((e) => e.id === params.get('event'))
  if (!entry)
    return (
      <Frame screen="auditDetails" title="설정 변경 상세" params={params}>
        <section className="card">
          <div className="empty-state">
            <p>변경 기록을 찾을 수 없습니다. 감사 로그에서 기록을 선택하세요.</p>
          </div>
        </section>
      </Frame>
    )
  const account = accountOf(entry)
  return (
    <Frame screen="auditDetails" title="설정 변경 상세" params={params}>
      <section className="card" aria-labelledby="audit-detail-title">
        <h2 id="audit-detail-title">
          {entry.source} <Badge tone="ok">저장</Badge>
        </h2>
        <dl className="work-facts">
          <div>
            <dt>발생 일시</dt>
            <dd>{when(entry.time)}</dd>
          </div>
          <div>
            <dt>행위자</dt>
            <dd>투자자</dd>
          </div>
          <div>
            <dt>계좌</dt>
            <dd>{account}</dd>
          </div>
        </dl>
        <DataTable
          compact
          grid
          label="변경 전후 값"
          columns={[{ label: '항목' }, { label: '변경 전' }, { label: '변경 후' }]}
          rows={entry.items.map((item) => ({ key: item.field, cells: [item.field, item.before, <strong>{item.after}</strong>] }))}
        />
        <div className="work-actions">
          {account !== '공통' && /연결|키 교체|알림/.test(entry.source) ? (
            <a href={'#/settings?' + new URLSearchParams({ account })}>계좌 연결 설정</a>
          ) : account !== '공통' ? (
            <a href={'#/assign?' + new URLSearchParams({ account })}>전략 배정</a>
          ) : entry.items.some((item) => item.field === 'AI 모델') ? (
            <a href="#/model">AI 모델 설정</a>
          ) : entry.items.some((item) => item.field.startsWith('주간 목표')) ? (
            <a href="#/goal">주간 목표 설정</a>
          ) : null}
        </div>
      </section>
    </Frame>
  )
}
