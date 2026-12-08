// Check the built application on a private port. Every API call is intercepted.
import assert from 'node:assert/strict'
import { readdir, readFile } from 'node:fs/promises'
import { join } from 'node:path'
import { chromium } from '@playwright/test'
import { preview } from 'vite'

async function checkSources(dir) {
  for (const entry of await readdir(dir, { withFileTypes: true })) {
    const path = join(dir, entry.name)
    if (entry.isDirectory()) { await checkSources(path); continue }
    if (!/\.(tsx|css)$/.test(path)) continue
    const src = await readFile(path, 'utf8')
    if (path.endsWith('.css') && !path.endsWith('/workspace/section-tabs.css')) {
      assert.doesNotMatch(src, /\.sp-tab(?:s|\b)/, path + '에서 공통 탭 스타일을 덮어쓸 수 없습니다.')
    }
    if (path.endsWith('.tsx') && !path.endsWith('/workspace/Tabs.tsx')) {
      assert.doesNotMatch(src, /role\s*=\s*["'](?:tablist|tab)["']|className\s*=\s*["'][^"']*\b(?:sp-tab(?:s)?|[\w-]+-switcher|[\w-]+-view-picker|[\w-]+-tab-bar|[\w-]+-tabs)\b[^"']*["']/g,
        path + '에서 화면 전환은 workspace/Tabs.tsx를 사용하세요.')
    }
  }
}

const report = {
  report_id: '1', kind: 'stock', title: '테스트 종목분석', status: 'done',
  facts: { stock: { name: '테스트', symbol: '000000' } },
  body: { conclusion: '테스트 리포트', signals: { for: [], against: [] }, lines: { holding: [] }, limits: [] },
}

async function checkStrip(strip, name, expectSelection = true) {
  await strip.waitFor({ timeout: 5000 })
  await strip.evaluate(async el => {
    await Promise.allSettled(el.getAnimations({ subtree: true }).map(animation => animation.finished))
  })
  const items = await strip.locator(':scope > *').evaluateAll(elements => elements.map(el => {
    const style = getComputedStyle(el)
    const active = el.matches('[aria-current], [aria-pressed="true"]')
    const probe = document.createElement('span')
    probe.style.color = active ? 'var(--text)' : 'var(--secondary)'
    el.append(probe)
    const expectedColor = getComputedStyle(probe).color
    probe.remove()
    return {
      expectedColor, component: el.classList.contains('sp-tab'), active,
      height: el.getBoundingClientRect().height, width: el.getBoundingClientRect().width,
      radius: style.borderRadius, underline: style.borderBottomWidth, lineColor: style.borderBottomColor,
      weight: style.fontWeight, color: style.color, background: style.backgroundColor, shadow: style.boxShadow,
    }
  }))
  assert.ok(items.length >= 2, name)
  assert.equal(items.filter(item => item.active).length, expectSelection ? 1 : 0, name)
  for (const item of items) {
    const context = name + ' ' + JSON.stringify(item)
    assert.ok(item.component && item.height === 44 && item.width >= 44, context)
    assert.ok(item.radius === '0px' && item.shadow === 'none' && item.background === 'rgba(0, 0, 0, 0)', context)
    assert.equal(item.color, item.expectedColor, context)
    assert.equal(item.underline, '2px', context)
    assert.equal(item.lineColor, item.active ? item.color : 'rgba(0, 0, 0, 0)', context)
    assert.equal(item.weight, item.active ? '700' : '500', context)
  }
}

await checkSources('src')
const server = await preview({ preview: { host: '127.0.0.1', port: 0 }, logLevel: 'error' })
let browser
try {
  browser = await chromium.launch()
  const page = await browser.newPage()
  await page.route('**/api/**', route => {
    const path = new URL(route.request().url()).pathname
    if (path === '/api/sessions/current') return route.fulfill({ json: { user_id: '1', username: 'fixture', role: 'viewer' } })
    if (path === '/api/portfolio') return route.fulfill({ json: {
      accounts: [{ account_id: '1', account_alias: '예시 계좌', environment: 'real', connection_status: 'connected',
        positions: [{ symbol: '005930', name: '삼성전자', position_qty: 1, value_krw: 100, price_krw: 100, avg_price_krw: 100, valuation_pnl_krw: 0 }] }],
      positions: [{ symbol: '005930', name: '삼성전자', position_qty: 1, value_krw: 100, price_krw: 100, avg_price_krw: 100, valuation_pnl_krw: 0 }],
    } })
    if (path === '/api/positions/005930/history') return route.fulfill({ json: { name: '삼성전자', days: [], prices: [], buys: [] } })
    if (path === '/api/trading/guards') return route.fulfill({ json: { guards: [] } })
    if (path.startsWith('/api/trading/close-stops/')) return route.fulfill({ json: { enabled: false, auto_sell_enabled: true, orders_supported: true, connected: true } })
    if (path === '/api/fills') return route.fulfill({ json: { total: 0, buy_amount_krw: '0', sell_amount_krw: '0', fills: [], accounts: [] } })
    if (path === '/api/daytrade') return route.fulfill({ json: {
      today: '2026-12-09',
      config: { config_id: '1', enabled: false, mode: 'shadow', account_id: null, version_id: null, watch_group_id: null, budget_krw: '1000000', max_positions: 3, updated_at: '2026-12-09T00:00:00Z' },
      session: { status: 'stopped', ws_connected: false, subscribed_count: 0, tick_count: 0, last_tick_at: null, heartbeat_at: null, active_mode: 'shadow', last_error: null, watchlist_state: [] },
      summary: { trade_date: '2026-12-09', entries: 0, exits: 0, skips: 0, avg_slippage_bps: null, avg_latency_ms: null, net_pnl_krw: '0' },
      events: [], assignments: [], accounts: [], versions: [], groups: [],
    } })
    if (path === '/api/trading') return route.fulfill({ json: { halted: false, watcher_seen_at: null, accounts: [], plans: [] } })
    if (path === '/api/assignments') return route.fulfill({ json: {
      group_limit: 30, wide_symbol_count: 1000, wide_strategy_keys: [],
      assignments: [
        { assignment_id: '1', account_id: '1', account_alias: '예시 계좌', version_id: '1', strategy_name: '추세추종 돌파', version_no: 10, version_status: 'passed', execution_mode: 'swing', hold_days: 5, universe: 'bars_all', watch_group_id: null, watch_group_name: null, symbol_count: 1000, budget_krw: '1000000', max_positions: 3, enabled: true, plans_today: 0, plans_open: 0 },
        { assignment_id: '2', account_id: '1', account_alias: '예시 계좌', version_id: '2', strategy_name: '비과세 ETF 실시간 ORB 단타', version_no: 3, version_status: 'passed', execution_mode: 'daytrade', hold_days: 0, universe: 'watch_group', watch_group_id: '1', watch_group_name: 'ETF 1X 10종', symbol_count: 10, budget_krw: '1000000', max_positions: 3, enabled: true, plans_today: 0, plans_open: 0 },
      ],
    } })
    if (path === '/api/strategies') return route.fulfill({ json: { strategies: [] } })
    if (path === '/api/watch-groups') return route.fulfill({ json: { groups: [] } })
    if (path === '/api/settings/entry-filters') return route.fulfill({ json: { exclude_risk_disclosures: false, dart_configured: false, risk_days: 30, risk_words: [] } })
    if (path === '/api/reports/1') return route.fulfill({ json: report })
    return route.fulfill({ status: 503, json: { code: 'fixture' } })
  })
  const url = 'http://127.0.0.1:' + server.httpServer.address().port
  for (const width of [320, 768, 1440]) {
    await page.setViewportSize({ width, height: 900 })
    for (const [path, name] of [['monitor', '전략'], ['portfolio', '포트폴리오'], ['orders', '로그'], ['settings', '설정']]) {
      await page.goto(url + '/#/' + path)
      const local = page.getByRole('navigation', { name, exact: true })
      await checkStrip(local, width + ' ' + name)
      await checkStrip(page.getByRole('navigation', { name: '주 메뉴' }), width + ' 주 메뉴', path !== 'settings')
      assert.ok(await local.evaluate(el => el.scrollWidth <= el.clientWidth + 1), width + ' ' + name + ' 탭 잘림')
      const destinations = await local.getByRole('link').evaluateAll(links => links.map(link => link.href))
      for (const destination of destinations) {
        if (page.url() === destination) continue
        await page.goto(destination)
        await checkStrip(local, width + ' ' + new URL(destination).hash)
      }
    }
    if (process.env.VITE_DEMO !== '1') {
      await page.goto(url + '/#/portfolio?stock=005930')
      const holdingViews = page.getByRole('group', { name: '내역 보기' })
      await checkStrip(holdingViews, width + ' 보유 종목 내역')
      await holdingViews.getByRole('button', { name: '계좌별 보유' }).press('Enter')
      await checkStrip(holdingViews, width + ' 계좌별 보유')
      await page.getByRole('region', { name: '자동매도', exact: true }).getByRole('button', { name: '설정' }).click()
      const ruleViews = page.getByRole('group', { name: '자동매도 규칙' })
      await checkStrip(ruleViews, width + ' 자동매도 설정')
      await ruleViews.getByRole('button', { name: '마감 손절' }).press('Enter')
      await checkStrip(ruleViews, width + ' 마감 손절 설정')
      await page.getByRole('dialog').press('Escape')
      await page.goto(url + '/#/stockReport?report=1')
      const picker = page.getByRole('group', { name: '리포트 보기' })
      await checkStrip(picker, width + ' 상세 지표')
      await picker.getByRole('button', { name: '분석 본문' }).focus()
      await page.keyboard.press('Space')
      const focus = await picker.getByRole('button', { name: '분석 본문' }).evaluate(el => ({
        visible: el.matches(':focus-visible'), width: getComputedStyle(el).outlineWidth,
      }))
      assert.deepEqual(focus, { visible: true, width: '2px' }, '키보드로 선택한 탭의 포커스')
      await checkStrip(picker, width + ' 분석 본문')
      assert.equal(await picker.getByRole('button', { name: '분석 본문' }).getAttribute('aria-pressed'), 'true')
      await page.goto(url + '/#/daytrade')
      const dtWatch = page.getByRole('group', { name: '감시 상태 필터' })
      await checkStrip(dtWatch, width + ' 단타 감시 상태 필터')
      await dtWatch.getByRole('button', { name: /제외/ }).press('Enter')
      await checkStrip(dtWatch, width + ' 단타 제외 상태 필터')
      const dtFilter = page.getByRole('group', { name: '기록 모드 필터' })
      await checkStrip(dtFilter, width + ' 단타 기록 필터')
      await dtFilter.getByRole('button', { name: '섀도우' }).press('Enter')
      await checkStrip(dtFilter, width + ' 단타 섀도우 필터')
      await page.goto(url + '/#/assign')
      const assignKind = page.getByRole('group', { name: '배정 전략 구분' })
      await checkStrip(assignKind, width + ' 배정 전략 구분 필터')
      await assignKind.getByRole('button', { name: /단타/ }).press('Enter')
      await checkStrip(assignKind, width + ' 배정 단타 필터')
    }
  }
  console.log('공통 탭 확인 완료 (320px, 768px, 1440px)')
} finally {
  await browser?.close()
  await server.close()
}
