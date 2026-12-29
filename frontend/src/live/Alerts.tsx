import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { Badge, DataTable, none } from '../strategy/Table'
import { Frame } from '../workspace/Frame'
import { ApiError, api, explain, stamp } from './api'
import { Icon } from './icons'

interface Channel {
  channel_id: string
  kind: 'discord' | 'slack'
  url_hint: string
  events: string[]
  enabled: boolean
  last_sent_at: string | null
  last_error: string | null
}
interface Sent {
  notification_id: string
  created_at: string
  kind: string
  text: string
  status: 'pending' | 'sent' | 'failed' | 'skipped'
  error: string | null
}
interface Alerts {
  channels: Channel[]
  kinds: string[]
  channel_limit: number
  recent: Sent[]
}

const channelNames = { discord: 'Discord', slack: 'Slack' } as const
// What a channel can ask for. The second text says when the message is sent.
export const kindNames: Record<string, [string, string]> = {
  order_sent: ['주문 전송', '자동 주문을 증권사로 보냈을 때. 주문 접수도 켜 두면 접수된 주문은 한 번만 알립니다'],
  order_accepted: ['주문 접수', '증권사가 자동 주문을 받았을 때. 함께 나간 주문은 한 메시지로 묶고, 안 팔려 다시 낸 주문은 한 번만 알립니다'],
  order_rejected: ['주문 거절', '증권사가 주문을 거절했거나 접수 여부를 확인하지 못했을 때'],
  filled: ['체결', '샀거나 팔았을 때. 팔면 번 돈이나 잃은 돈을 첫 줄에 적습니다'],
  order_cancelled: ['주문 취소', '증권사에서 잔량 취소가 확정됐을 때. 취소된 수량과 이미 체결된 수량을 보냅니다'],
  account_stopped: ['계좌 자동 중지', '하루 손실 한도에 닿았거나 주문이 3회 연속 거절됐을 때'],
  daily_briefing: ['오늘의 전략 브리핑', '거래일 장 시작(09:10)과 장 마감(15:35)에 그날 판 손익, 가진 종목, 전략이 한 일을 요약해 보냅니다'],
  public_offer: ['공모주 청약과 상장', '거래일 아침 8시에 그날 청약하거나 상장하는 공모주를 보냅니다. 청약할 증권사와 증거금을 적습니다. 한국투자증권 계좌가 연결돼 있어야 합니다'],
  paper_signal: ['모의 전략 신호', '시험 중인 전략이 그날 모의로 사고팔 종목을 보냅니다. 실제 주문은 내지 않습니다'],
  job_failed: ['서버 작업 실패', '수집이나 백업이 실패하거나 일일 점검에서 누락을 발견했을 때. 메시지에 확인할 작업을 표시합니다'],
  watcher_stalled: ['감시 프로세스 멈춤', '장중에 감시가 3분 넘게 돌지 않을 때. 5분마다 확인합니다'],
  risk_disclosure: ['보유 종목 위험 공시', '보유 종목에 유상증자, 감자, 거래정지 같은 위험 공시가 접수됐을 때. DART 키가 있어야 하고 종목마다 6시간에 한 번 확인합니다'],
}
const sentNames = { pending: '전송 대기', sent: '전송', failed: '전송 실패', skipped: '보내지 않음' } as const
const nameOf = (c: Channel) => channelNames[c.kind] + ' ' + c.url_hint

// Where notifications go and what was sent lately. The address of a channel is shown only by its last four characters.
export function Alerts({ params }: { params: URLSearchParams }) {
  const [data, setData] = useState<Alerts | null>(null)
  const [error, setError] = useState('')
  const [message, setMessage] = useState<{ text: string; bad?: boolean } | null>(null)
  const dialog = useRef<HTMLDialogElement>(null)
  const removeDialog = useRef<HTMLDialogElement>(null)
  const [draft, setDraft] = useState({ id: '', url: '', events: [] as string[], enabled: true })
  const [removing, setRemoving] = useState<Channel | null>(null)
  const [formError, setFormError] = useState<{ field: string; text: string } | null>(null)
  const [testing, setTesting] = useState('')
  const [sendingBriefing, setSendingBriefing] = useState(false)
  const [resending, setResending] = useState('')
  const [sentMessage, setSentMessage] = useState<{ text: string; bad?: boolean } | null>(null)
  const load = () => api<Alerts>('GET', '/notifications').then((next) => (setData(next), setError('')), (reason) => setError(explain(reason)))
  useEffect(() => {
    load()
  }, [])

  function open(channel?: Channel) {
    setDraft(channel ? { id: channel.channel_id, url: '', events: channel.events, enabled: channel.enabled } : { id: '', url: '', events: data?.kinds ?? [], enabled: true })
    setFormError(null)
    dialog.current?.showModal()
  }
  const fail = (field: string, text: string) => (setFormError({ field, text }), (dialog.current?.querySelector('[name="' + field + '"]') as HTMLElement | null)?.focus())
  async function save(event: FormEvent) {
    event.preventDefault()
    const url = draft.url.trim()
    if (!draft.id && !url) return fail('url', '웹훅 주소를 입력하세요.')
    if (!draft.events.length) return fail('events', '받을 알림을 하나 이상 고르세요.')
    // In the order the screen lists them, whatever order they were ticked in.
    const events = (data?.kinds ?? []).filter((kind) => draft.events.includes(kind))
    try {
      if (draft.id) await api('PUT', '/notifications/channels/' + draft.id, { url: url || null, events, enabled: draft.enabled })
      else await api('POST', '/notifications/channels', { url, events, enabled: true })
      dialog.current?.close()
      setMessage({ text: draft.id ? '채널을 고쳤습니다.' : '채널을 추가했습니다. 시험 전송으로 메시지가 도착하는지 확인하세요.' })
      await load()
    } catch (reason) {
      const field = reason instanceof ApiError && (reason.code === 'invalid_webhook' || reason.code === 'too_many_channels') ? 'url' : 'form'
      fail(field, explain(reason))
    }
  }
  async function toggle(channel: Channel) {
    try {
      await api('PUT', '/notifications/channels/' + channel.channel_id, { url: null, events: channel.events, enabled: !channel.enabled })
      setMessage({ text: nameOf(channel) + ' 채널을 ' + (channel.enabled ? '껐습니다.' : '켰습니다.') })
      await load()
    } catch (reason) {
      setMessage({ text: explain(reason), bad: true })
    }
  }
  async function test(channel: Channel) {
    setTesting(channel.channel_id)
    try {
      await api('POST', '/notifications/channels/' + channel.channel_id + '/test')
      setMessage({ text: nameOf(channel) + ' 채널로 시험 알림을 보냈습니다. 채널에서 메시지를 확인하세요.' })
    } catch (reason) {
      setMessage({ text: nameOf(channel) + ': ' + explain(reason), bad: true })
    }
    setTesting('')
    await load()
  }
  // Sends one failed message again. The result is said beside the list it belongs to.
  async function resend(note: Sent) {
    setResending(note.notification_id)
    try {
      await api('POST', '/notifications/' + note.notification_id + '/deliveries')
      setSentMessage({ text: '알림을 다시 보냈습니다. 주문은 다시 나가지 않습니다.' })
    } catch (reason) {
      setSentMessage({ text: explain(reason), bad: true })
    }
    setResending('')
    await load()
  }
  // Sends today's strategy briefing immediately so the user can check running strategies on demand.
  async function sendBriefing() {
    setSendingBriefing(true)
    try {
      const result = await api<{ notification_id: string; sent_channels: number; text: string }>('POST', '/notifications/daily-briefing')
      setMessage({ text: '오늘의 전략 브리핑을 ' + result.sent_channels + '개 채널로 보냈습니다. 최근 알림에서도 내용을 확인할 수 있습니다.' })
    } catch (reason) {
      setMessage({ text: explain(reason), bad: true })
    }
    setSendingBriefing(false)
    await load()
  }
  const full = !!data && data.channels.length >= data.channel_limit
  const hasEnabledChannel = !!data && data.channels.some((c) => c.enabled)
  return (
    <Frame screen="alerts" title="알림" params={params} caption="">
      {error && !data && (
        <section className="card">
          <div className="empty-state">
            <p role="alert">{error}</p>
            <button type="button" onClick={load}>
              다시 시도
            </button>
          </div>
        </section>
      )}
      {data && (
        <>
          <section className="card alert-list" aria-labelledby="channels-title">
            <div className="list-head">
              <h2 id="channels-title">알림 채널</h2>
              {full && <span className="muted">채널은 {data.channel_limit}개까지 등록할 수 있습니다.</span>}
              <div className="list-head-actions">
                <button type="button" disabled={sendingBriefing || !hasEnabledChannel} onClick={sendBriefing}>
                  {sendingBriefing ? '브리핑 보내는 중…' : '지금 브리핑 보내기'}
                </button>
                <button type="button" className="primary" disabled={full} onClick={() => open()}>
                  <span className="plus" aria-hidden="true">+</span>채널 추가
                </button>
              </div>
            </div>
            {message && (
              <p className={message.bad ? 'field-error' : undefined} role={message.bad ? 'alert' : 'status'}>
                {message.text}
              </p>
            )}
            {data.channels.length ? (
              <DataTable
                grid
                label="알림 채널"
                columns={[{ label: '채널' }, { label: '받을 알림', detail: true }, { label: '마지막 전송', detail: true }, { label: '상태' }, { label: '사용', detail: true }, { label: '관리', end: true }]}
                rows={data.channels.map((c) => ({
                  key: c.channel_id,
                  cells: [
                    <strong>{nameOf(c)}</strong>,
                    // More than three names would push the tools out of the row. The count stands for them and the title lists them.
                    <span title={c.events.map((k) => kindNames[k]?.[0] ?? k).join(', ')}>
                      {c.events.length === data.kinds.length ? '전체' : c.events.length > 3 ? data.kinds.length + '종 가운데 ' + c.events.length + '종' : c.events.map((k) => kindNames[k]?.[0] ?? k).join(', ')}
                    </span>,
                    c.last_sent_at ? stamp(c.last_sent_at) : none,
                    // A phone hides the switch column, so the status says when a channel is off. The dialog can switch it there.
                    !c.enabled ? <Badge tone="none">꺼짐</Badge> : c.last_error ? <Badge tone="bad">전송 실패</Badge> : c.last_sent_at ? <Badge tone="ok">정상</Badge> : <Badge tone="none">전송 전</Badge>,
                    <button type="button" role="switch" aria-checked={c.enabled} aria-label={nameOf(c) + ' 사용'} className="switch" onClick={() => toggle(c)}>
                      <span aria-hidden="true" />
                      {c.enabled ? '켜짐' : '꺼짐'}
                    </button>,
                    <span className="row-tools">
                      <button type="button" className="tool-button compact" aria-label={'시험 전송 ' + nameOf(c)} title="시험 전송" disabled={testing === c.channel_id} onClick={() => test(c)}>
                        <Icon name="send" />
                        <span className="tool-label">시험 전송</span>
                      </button>
                      <button type="button" className="tool-button compact" aria-label={'채널 수정 ' + nameOf(c)} title="채널 수정" onClick={() => open(c)}>
                        <Icon name="gear" />
                        <span className="tool-label">수정</span>
                      </button>
                      <button type="button" className="tool-button compact danger" aria-label={'채널 삭제 ' + nameOf(c)} title="채널 삭제" onClick={() => (setRemoving(c), removeDialog.current?.showModal())}>
                        <Icon name="trash" />
                        <span className="tool-label">삭제</span>
                      </button>
                    </span>,
                  ],
                }))}
              />
            ) : (
              <div className="empty-state">
                <p>등록한 채널이 없습니다. Discord나 Slack의 웹훅 주소를 등록하면 주문, 체결, 자동 중지, 감시 멈춤을 그 채널로 보냅니다.</p>
              </div>
            )}
            <p className="help">알림은 주문을 내지 않습니다. 같은 알림이 다시 가도 주문이 다시 나가지 않습니다. 채널에서 "오늘의 전략 브리핑"을 켜 두면 거래일 09:10과 15:35에 자동 전송됩니다.</p>
          </section>
          <section className="card alert-list" aria-labelledby="sent-title">
            <h2 id="sent-title">최근 알림</h2>
            {sentMessage && (
              <p className={sentMessage.bad ? 'field-error' : undefined} role={sentMessage.bad ? 'alert' : 'status'}>
                {sentMessage.text}
              </p>
            )}
            {data.recent.length ? (
              <DataTable
                grid
                label="최근 알림"
                columns={[{ label: '발생 일시' }, { label: '종류', detail: true }, { label: '내용', wide: true }, { label: '결과' }, { label: '관리', end: true }]}
                rows={data.recent.map((n) => ({
                  key: n.notification_id,
                  cells: [
                    stamp(n.created_at),
                    kindNames[n.kind]?.[0] ?? n.kind,
                    <span className="clip" title={n.text}>
                      {n.text}
                    </span>,
                    <Badge tone={n.status === 'sent' ? 'ok' : n.status === 'failed' ? 'bad' : 'none'}>{sentNames[n.status]}</Badge>,
                    // Only a message that failed can be sent again. The other rows keep the cell empty.
                    n.status === 'failed' ? (
                      <span className="row-tools">
                        <button type="button" className="tool-button compact" aria-label={'다시 보내기 ' + (kindNames[n.kind]?.[0] ?? n.kind) + ' ' + stamp(n.created_at)} title="다시 보내기" disabled={resending === n.notification_id} onClick={() => resend(n)}>
                          <Icon name="send" />
                          <span className="tool-label">다시 보내기</span>
                        </button>
                      </span>
                    ) : null,
                  ],
                }))}
              />
            ) : (
              <div className="empty-state">
                <p>아직 알릴 일이 없었습니다.</p>
              </div>
            )}
            <p className="help">"보내지 않음"은 그 종류를 받는 켜진 채널이 없었다는 뜻입니다. "전송 실패"는 다섯 번 보내도 닿지 않은 알림이고, 그 줄에서 다시 보낼 수 있습니다.</p>
          </section>
        </>
      )}
      <dialog ref={dialog} aria-labelledby="channel-title">
        <h2 id="channel-title">{draft.id ? '채널 수정' : '채널 추가'}</h2>
        <form className="work-form" noValidate onSubmit={save}>
          <label>
            웹훅 주소 {draft.id && <span className="optional">(바꿀 때만 입력)</span>}
            <input
              name="url"
              type="url"
              autoComplete="off"
              spellCheck={false}
              placeholder="https://discord.com/api/webhooks/..."
              value={draft.url}
              onChange={(event) => (setDraft({ ...draft, url: event.target.value }), setFormError(null))}
              aria-invalid={formError?.field === 'url' || undefined}
              aria-describedby={formError?.field === 'url' ? 'alerts-error' : 'url-help'}
            />
          </label>
          <p id="url-help" className="help">
            Discord는 채널 설정의 연동에서, Slack은 Incoming Webhooks 앱에서 만듭니다. 주소는 암호화해 저장하고 다시 보여 주지 않습니다.
          </p>
          <fieldset className="check-group" aria-invalid={formError?.field === 'events' || undefined} aria-describedby={formError?.field === 'events' ? 'alerts-error' : undefined}>
            <legend>받을 알림</legend>
            {(data?.kinds ?? []).map((kind, i) => (
              // The explanation sits outside the label, so the checkbox is named by its kind alone.
              <div className="check-item" key={kind}>
                <label className="check-line">
                  <input
                    type="checkbox"
                    name={i ? undefined : 'events'}
                    checked={draft.events.includes(kind)}
                    aria-describedby={'kind-' + kind}
                    onChange={(event) => (setDraft({ ...draft, events: event.target.checked ? [...draft.events, kind] : draft.events.filter((k) => k !== kind) }), setFormError(null))}
                  />
                  {kindNames[kind]?.[0] ?? kind}
                </label>
                <small id={'kind-' + kind}>{kindNames[kind]?.[1]}</small>
              </div>
            ))}
          </fieldset>
          {draft.id && (
            <label className="check-line">
              <input type="checkbox" checked={draft.enabled} onChange={(event) => setDraft({ ...draft, enabled: event.target.checked })} />
              이 채널로 알림을 보냅니다
            </label>
          )}
          {formError && (
            <p id="alerts-error" className="field-error" role="alert">
              {formError.text}
            </p>
          )}
          <div className="work-actions">
            <button type="button" onClick={() => dialog.current?.close()}>
              취소
            </button>
            <button className="primary">{draft.id ? '저장' : '채널 추가'}</button>
          </div>
        </form>
      </dialog>
      <dialog ref={removeDialog} aria-labelledby="channel-remove-title">
        <h2 id="channel-remove-title">채널 삭제</h2>
        <p>{removing && nameOf(removing)} 채널을 삭제합니다. 이 채널로는 알림이 가지 않습니다. 보낸 알림의 기록은 남습니다.</p>
        <div className="work-actions">
          <button type="button" autoFocus onClick={() => removeDialog.current?.close()}>
            취소
          </button>
          <button
            type="button"
            className="danger-fill"
            onClick={async () => {
              removeDialog.current?.close()
              if (!removing) return
              try {
                await api('DELETE', '/notifications/channels/' + removing.channel_id)
                setMessage({ text: '채널을 삭제했습니다.' })
                await load()
              } catch (reason) {
                setMessage({ text: explain(reason), bad: true })
              }
            }}
          >
            삭제
          </button>
        </div>
      </dialog>
    </Frame>
  )
}
