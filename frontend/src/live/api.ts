// The example screens run without a server when VITE_DEMO is 1. Otherwise the login, the account connection and the portfolio use the API.
export const demo = import.meta.env.VITE_DEMO === '1'

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    public field: string | null,
    public retryable: boolean,
    public detail?: string,
  ) {
    super(code)
  }
}

export async function api<T>(method: string, path: string, body?: unknown): Promise<T> {
  let response: Response
  try {
    response = await fetch('/api' + path, {
      method,
      credentials: 'same-origin',
      headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    })
  } catch {
    throw new ApiError(0, 'server_unreachable', null, true)
  }
  if (response.status === 204) return undefined as T
  const data = await response.json().catch(() => null)
  if (!response.ok) {
    if (response.status === 401 && data?.code === 'session_expired') window.dispatchEvent(new Event('sessionexpired'))
    throw new ApiError(response.status, data?.code ?? 'server_error', data?.field ?? null, data?.retryable ?? response.status >= 500, data?.detail)
  }
  return data as T
}

const messages: Record<string, string> = {
  server_unreachable: '서버에 연결할 수 없습니다. 네트워크와 VPN 연결을 확인한 뒤 다시 시도하세요.',
  server_error: '서버에서 오류가 났습니다. 잠시 뒤 다시 시도하세요.',
  session_expired: '로그인이 만료됐습니다. 다시 로그인하세요.',
  authentication_failed: '아이디 또는 비밀번호가 맞지 않습니다.',
  too_many_attempts: '로그인에 여러 번 실패했습니다. 5분 뒤 다시 시도하세요.',
  signup_closed: '이 서버는 계정을 더 만들 수 없습니다. 이미 만든 계정으로 로그인하세요.',
  invalid_username: '아이디는 영문 소문자나 숫자로 시작하는 3자 이상 32자 이하로 입력하세요. 마침표, 밑줄, 하이픈을 쓸 수 있습니다.',
  password_too_short: '비밀번호는 10자 이상으로 입력하세요.',
  username_taken: '이미 있는 아이디입니다.',
  invalid_input: '입력한 값을 다시 확인하세요.',
  invalid_account_number: '계좌번호는 숫자 8자리 또는 10자리로 입력하세요. 예: 12345678-01',
  broker_auth_failed: '증권사가 이 앱 키와 시크릿을 받아들이지 않았습니다. 키와 실전, 모의 구분을 확인하세요.',
  account_mismatch: '이 키로는 입력한 계좌를 조회할 수 없습니다. 계좌번호와 키가 같은 계좌의 것인지 확인하세요.',
  account_already_connected: '이미 연결한 계좌입니다.',
  broker_unavailable: '증권사 서버가 응답하지 않습니다. 잠시 뒤 다시 시도하세요.',
  broker_response_invalid: '증권사 응답을 읽지 못했습니다. 잠시 뒤 다시 시도하세요.',
  account_disconnected: '연결을 해제한 계좌입니다. 키를 다시 등록하세요.',
  account_still_connected: '연결을 먼저 해제해야 계좌를 삭제할 수 있습니다.',
  account_not_found: '계좌를 찾을 수 없습니다.',
  backtest_running: '실행 중인 백테스트가 있습니다. 끝난 뒤 다시 실행하세요.',
  strategy_in_use: '켜진 배정이 있어 보관할 수 없습니다. 자동매매 배정에서 먼저 끄세요.',
  strategy_archived: '보관한 전략입니다. 전략 상세에서 보관함에서 꺼낸 뒤 배정하세요.',
  universe_empty: '고른 관심 그룹에 종목이 없습니다.',
  universe_too_large: '한 번에 300종목까지 백테스트할 수 있습니다.',
  invalid_period: '기간을 다시 확인하세요. 종료일은 오늘까지 고를 수 있습니다.',
  invalid_account: '예산, 주문 한 건의 최대 금액, 동시 보유 종목 수를 다시 확인하세요.',
  version_not_found: '전략 버전을 찾을 수 없습니다.',
  backtest_not_found: '백테스트를 찾을 수 없습니다.',
  plan_not_found: '회차를 찾을 수 없습니다.',
  version_not_passed: '정식 검증을 통과한 전략 버전만 배정할 수 있습니다.',
  group_empty: '고른 관심 그룹에 종목이 없습니다.',
  group_too_large: '배정할 관심 그룹은 30종목까지입니다.',
  group_not_found: '관심 그룹을 찾을 수 없습니다.',
  assignment_exists: '같은 계좌, 전략 버전, 대상 종목의 배정이 이미 있습니다.',
  key_format: '키의 모양이 다릅니다. 발급받은 키를 그대로 붙여 넣으세요.',
  key_refused: '서비스가 이 키를 받아 주지 않았습니다. 키를 다시 확인하세요.',
  agent_not_installed: '서버에 이 프로그램이 설치돼 있지 않습니다.',
  agent_failed: '에이전트가 답하지 못했습니다. 서버에서 로그인돼 있는지 확인하세요.',
  agent_timeout: '에이전트가 2분 안에 답하지 않았습니다.',
  no_key_needed: '이 서비스는 키가 필요 없습니다.',
  service_busy: '서비스의 하루 호출 수를 넘겼습니다. 내일 다시 시도하세요.',
  service_unavailable: '서비스가 답하지 않습니다. 잠시 뒤에 다시 시도하세요.',
  not_a_language_model: '이 서비스는 AI가 아니라 모델이 없습니다.',
  service_key_not_found: '저장한 키가 없습니다.',
  dart_key_required: 'DART 키가 없어 켤 수 없습니다. 외부 서비스 연동에서 DART 키를 먼저 등록하세요.',
  strategy_name_taken: '같은 이름의 전략이 이미 있습니다.',
  invalid_rules: '조건을 읽을 수 없습니다. 조건 팩터는 그대로, 값 팩터는 기준값과 함께 고르세요.',
  strategy_not_found: '전략을 찾을 수 없습니다.',
  strategy_assigned: '배정이 있는 전략은 지울 수 없습니다. 전략 배정에서 이 전략의 배정을 먼저 삭제하세요.',
  strategy_has_plans: '매매 계획이 생긴 적이 있는 전략은 지울 수 없습니다. 회차 실행 이력이 이 전략을 가리킵니다.',
  strategy_built_in: '기본 전략은 지울 수 없습니다. 직접 만든 전략만 지울 수 있습니다.',
  wide_not_supported: '이 전략은 넓은 대상으로 돌릴 수 없습니다. 장 시작 전에 돌파선을 아는 전략만 됩니다.',
  assignment_busy: '이 배정의 계획이 주문이나 주식을 갖고 있어 삭제할 수 없습니다. 배정을 끄고 계획이 끝난 뒤에 삭제하세요.',
  assignment_not_found: '배정을 찾을 수 없습니다.',
  position_not_found: '이 계좌의 최신 잔고에서 보유 종목을 찾지 못했습니다. 잔고를 새로 확인한 뒤 다시 시도하세요.',
  invalid_guard_steps: '단계 설정을 다시 확인하세요. 도달 수익률은 안전선보다 커야 하고, 단계마다 서로 달라야 합니다.',
  close_stop_conflict: '이 계좌의 같은 종목을 다른 매매 계획이 관리하고 있습니다. 자동매매 운용에서 진행 중인 계획을 확인하세요.',
  close_stop_exiting: '접수 중인 매도 주문이 끝난 뒤 설정을 변경할 수 있습니다.',
  guard_exiting: '이미 매도 주문이 진행 중이라 수익 보전 설정을 바꿀 수 없습니다.',
  guard_not_found: '켜 둔 수익 보전 설정이 없습니다.',
  broker_orders_unsupported: '이 증권사 계좌는 아직 자동 주문을 지원하지 않습니다.',
  kiwoom_orders_disabled: '키움 계좌의 주문은 서버 설정에서 꺼 두었습니다. 설정을 켜기 전에는 자동매매를 켤 수 없습니다.',
  invalid_webhook: 'Discord나 Slack의 웹훅 주소를 입력하세요. https://discord.com/api/webhooks/ 또는 https://hooks.slack.com/services/ 로 시작합니다.',
  too_many_channels: '알림 채널은 5개까지 등록할 수 있습니다.',
  channel_not_found: '알림 채널을 찾을 수 없습니다.',
  notification_failed: '알림을 보내지 못했습니다. 웹훅 주소가 지워졌는지, 서버에서 외부로 나갈 수 있는지 확인하세요.',
  journal_not_found: '이 날의 일지가 없습니다. 일지를 먼저 저장하세요.',
  journal_not_saved: '임시 저장한 일지에는 복기를 더할 수 없습니다. 일지를 먼저 저장하세요.',
  journal_reviewed: '사후 복기가 붙은 일지는 고칠 수 없습니다. 처음 쓴 글을 그대로 둡니다.',
  review_empty: '나중에 배운 점을 입력하세요.',
  review_not_found: '복기를 찾을 수 없습니다. 이미 삭제했을 수 있습니다.',
  too_many_reviews: '하루의 복기는 20개까지 더할 수 있습니다.',
  nothing_to_explain: '이 날에는 만든 회차도 계획이 되지 않은 후보도 없어 설명할 것이 없습니다.',
  nothing_to_review: '이 날에는 체결도 일지도 없어 복기 질문을 만들 수 없습니다.',
  notification_not_found: '알림을 찾을 수 없습니다.',
  notification_not_failed: '전송에 실패한 알림만 다시 보낼 수 있습니다.',
  no_channel_for_kind: '이 종류의 알림을 받는 켜진 채널이 없습니다. 채널의 받을 알림을 먼저 확인하세요.',
  no_active_channel: '켜진 알림 채널이 없습니다. 채널을 등록하고 켜세요.',
  audit_not_found: '기록을 찾을 수 없습니다.',
  audit_admin_required: '관리자만 감사 로그를 열 수 있습니다.',
  read_only: '조회 전용 계정은 값을 바꾸거나 증권사에 요청을 보낼 수 없습니다.',
  cross_site_request: '다른 주소에서 온 요청이라 처리하지 않았습니다. StockPilot 주소로 다시 접속하세요.',
}
// What to tell the user. A broker's own message follows when there is one, because it names the real cause.
export function explain(error: unknown) {
  if (!(error instanceof ApiError)) return messages.server_error
  const text = messages[error.code] ?? messages.server_error
  if (error.detail && error.code === 'notification_failed') return text + ' 응답: ' + error.detail
  return error.detail && error.code.startsWith('broker_') ? text + ' 증권사 응답: ' + error.detail : text
}

export interface AccountSummary {
  account_id: string
  account_alias: string
  broker: 'kiwoom' | 'kis'
  environment: 'real' | 'paper'
  account_number_masked: string
  masked_key: string | null
  connection_status: 'connected' | 'disconnected' | 'check_failed'
  verified_at: string | null
  sync_status: 'never' | 'succeeded' | 'failed'
  sync_error: string | null
  last_successful_sync_at: string | null
}
export interface Position {
  symbol: string
  name: string
  position_qty: number
  sellable_qty: number
  avg_price_krw: string
  price_krw: string
  value_krw: string
  valuation_pnl_krw: string
  trading_status?: 'normal' | 'halted' | 'delisted'
  is_managed?: boolean
  caution?: string | null
}
export interface AccountDetail extends AccountSummary {
  as_of: string | null
  cash_krw: string | null
  equity_krw: string | null
  buying_power_krw: string | null
  positions: Position[]
}
export interface PortfolioData {
  as_of: string | null
  cash_krw: string | null
  equity_krw: string | null
  buying_power_krw: string | null
  positions: Position[]
  accounts: AccountDetail[]
}

export const brokerNames = { kiwoom: '키움증권', kis: '한국투자증권' } as const
export const accountLabel = (a: AccountSummary) => a.account_alias + ' ' + a.account_number_masked
// 2026-11-30T05:10:00Z becomes 2026.11.30 14:10 in Korean time.
export function stamp(iso: string | null) {
  if (!iso) return '없음'
  const kst = new Date(Date.parse(iso) + 9 * 3_600_000).toISOString()
  return kst.slice(0, 10).replaceAll('-', '.') + ' ' + kst.slice(11, 16)
}

export interface FillRow {
  fill_id: string
  order_id: string | null
  account_id: string
  account_alias: string
  executed_at: string
  symbol: string
  name: string
  side: 'buy' | 'sell'
  source: 'auto' | 'personal' | 'unknown'
  qty: number
  price_krw: string
  amount_krw: string
  realized_pnl_krw: string | null
  reason: string | null
}
export const sourceNames = { auto: '자동', personal: '직접', unknown: '미확인' } as const
// Korean calendar date and clock time of an instant, for the tables that show them apart.
export function kst(iso: string) {
  const text = new Date(Date.parse(iso) + 9 * 3_600_000).toISOString()
  return { date: text.slice(0, 10), time: text.slice(11, 19) }
}
export const todayKst = () => kst(new Date().toISOString()).date
// The fill table of the example screens, fed with real fills. A row opens its order.
export const tableFill = (f: FillRow) => ({
  id: f.order_id ?? 'fill-' + f.fill_id,
  ...kst(f.executed_at),
  name: f.name,
  code: f.symbol,
  account: f.account_alias,
  source: sourceNames[f.source] as '자동' | '직접',
  side: (f.side === 'buy' ? '매수' : '매도') as '매수' | '매도',
  quantity: f.qty,
  amount: Math.round(Number(f.amount_krw)),
  realized: f.realized_pnl_krw === null ? undefined : Number(f.realized_pnl_krw),
  reason: f.reason,
})
// Enter that ends a Korean composition must not submit the form it is in.
export function noComposingEnter(event: { key: string; nativeEvent: { isComposing: boolean; keyCode: number }; preventDefault: () => void }) {
  if (event.key === 'Enter' && (event.nativeEvent.isComposing || event.nativeEvent.keyCode === 229)) event.preventDefault()
}
