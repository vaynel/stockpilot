import { useState } from 'react'
import { Frame } from '../workspace/Frame'
import { onward, orderLink } from '../workspace/nav'
import { useWorkspaceState } from '../workspace/state'
import type { AuditEntry } from '../workspace/state'
import { SearchField } from '../SearchField'
import { fills, won } from '../orders'
import { Badge, DataTable, SideMark } from '../strategy/Table'
import { accounts, runs, stock, useStrategyData, versionName } from '../strategy/model'

const stamp = (time: string) => '2026.11.27 ' + time
// One row per event of a session: the decision, the fill, or the reason nothing ran.
function sessionEvents(versions: ReturnType<typeof useStrategyData>['versions']) {
  const ran = runs.flatMap((run) => {
    const fill = fills.find((f) => f.id === run.order)
    const base = { account: run.account, strategy: versionName(versions, run.version), name: stock(run.code)?.name ?? '', side: run.side, run: run.id }
    return [
      { ...base, key: run.id + '-d', time: run.decidedAt, event: '수량 결정', ran: '실행함', amount: run.basePrice * run.quantity, order: '' },
      ...(fill ? [{ ...base, key: run.id + '-f', time: fill.time, event: '체결', ran: '실행함', amount: fill.amount, order: fill.id }] : []),
    ]
  })
  const skipped = [
    { key: 'skip-1', account: '한국투자증권', strategy: '배정 없음', name: '', side: null, run: '', time: '09:30:00', event: '시작 건너뜀', ran: '실행 안 함', amount: 0, order: '', reason: '계좌의 자동매매가 꺼져 있었습니다.' },
  ]
  return [...ran.map((e) => ({ ...e, reason: '' })), ...skipped].sort((a, b) => b.time.localeCompare(a.time))
}

export function SessionLog({ params }: { params: URLSearchParams }) {
  const { versions } = useStrategyData()
  const [query, setQuery] = useState('')
  const account = accounts.find((a) => a.name === params.get('account'))?.name ?? ''
  const kind = params.get('kind') ?? ''
  const all = sessionEvents(versions)
  const kinds = [...new Set(all.map((e) => e.event))]
  const term = query.replace(/\s/g, '').toLowerCase()
  const rows = all.filter(
    (e) => (!account || e.account === account) && (!kind || e.event === kind) && (e.strategy + e.name).replace(/\s/g, '').toLowerCase().includes(term),
  )
  function filter(key: string, value: string) {
    const next = new URLSearchParams(params)
    if (value) next.set(key, value)
    else next.delete(key)
    location.replace('#/log' + (next.size ? '?' + next : ''))
  }
  return (
    <Frame screen="log" title="회차 실행 이력" params={params}>
      <section className="card" aria-labelledby="session-log-title">
        <div className="section-head">
          <h2 id="session-log-title">11월 27일 회차</h2>
          <small role="status">{rows.length === all.length ? all.length + '건' : all.length + '건 중 ' + rows.length + '건'}</small>
        </div>
        <div className="scope-filters">
          <div className="work-search">
            <SearchField value={query} onSearch={setQuery} />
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
            label="회차 실행 이력"
            title={2}
            columns={[
              { label: '발생 일시' },
              { label: '전략과 버전' },
              { label: '종목' },
              { label: '실행 여부' },
              { label: '발생 사건' },
              { label: '방향' },
              { label: '금액', numeric: true },
              { label: '계좌' },
              { label: '상세', end: true },
            ]}
            rows={rows.map((e) => {
              const href = e.order ? orderLink('log', params, e.order) : e.run ? onward('log', 'decision', params, { run: e.run }) : undefined
              return {
                key: e.key,
                href,
                cells: [
                  stamp(e.time),
                  e.strategy,
                  e.name || '해당 없음',
                  <Badge tone={e.ran === '실행함' ? 'ok' : 'none'}>{e.ran}</Badge>,
                  e.event,
                  e.side ? <SideMark side={e.side} /> : '해당 없음',
                  e.amount ? won(e.amount) : '없음',
                  e.account,
                  href ? (
                    <a className="text-link" href={href}>
                      {e.order ? '주문 상세' : '판단 기록'}
                      <span className="visually-hidden"> {e.name}</span>
                    </a>
                  ) : (
                    <span className="muted">{e.reason}</span>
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
                setQuery('')
                location.replace('#/log')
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
  const [query, setQuery] = useState('')
  const term = query.replace(/\s/g, '').toLowerCase()
  const rows = events.filter((e) => (e.source + e.items.map((i) => i.field + i.before + i.after).join('')).replace(/\s/g, '').toLowerCase().includes(term))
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
            label="감사 로그"
            title={1}
            columns={[{ label: '발생 일시' }, { label: '작업' }, { label: '결과' }, { label: '행위자' }, { label: '계좌' }, { label: '내용' }, { label: '상세', end: true }]}
            rows={rows.map((e) => {
              const href = onward('audit', 'auditDetails', params, { event: e.id })
              const first = e.items[0]
              return {
                key: e.id,
                href,
                cells: [
                  when(e.time),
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
            <button type="button" onClick={() => setQuery('')}>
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
      <section className="card form-card" aria-labelledby="audit-detail-title">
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
          label="변경 전후 값"
          columns={[{ label: '항목' }, { label: '변경 전' }, { label: '변경 후' }]}
          rows={entry.items.map((item) => ({ key: item.field, cells: [item.field, item.before, <strong>{item.after}</strong>] }))}
        />
        <div className="work-actions">
          <a href={account === '한국투자증권' ? '#/settings2' : '#/settings'}>계좌 운용 설정</a>
        </div>
      </section>
    </Frame>
  )
}
