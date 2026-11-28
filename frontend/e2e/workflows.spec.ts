import { expect, test } from '@playwright/test'

test('달력으로 돌아오면 작성 중인 일지를 복원하고 최종 저장한 날짜만 표시한다', async ({ page }) => {
  await page.goto('/#/dashboard')
  const day = page.getByRole('link', { name: /2026-11-26,/ })
  await day.click()
  const summary = page.getByRole('textbox', { name: '하루 총평' })
  const nextAction = page.getByLabel(/다음 거래일에 개선/)
  await summary.fill('종가를 다시 확인했다.')
  await nextAction.fill('내일 주문 전에 수량 확인')
  await page.getByRole('button', { name: '달력으로' }).click()
  await expect(day).toHaveAccessibleName(/일지 작성/)
  await day.click()
  await expect(summary).toHaveValue('종가를 다시 확인했다.')
  await expect(nextAction).toHaveValue('내일 주문 전에 수량 확인')
  await page.getByRole('button', { name: '일지 저장', exact: true }).click()
  await expect(day).toHaveAccessibleName(/일지 있음/)
  await day.click()
  await expect(page.getByText('저장된 일지', { exact: true })).toBeVisible()
  await expect(summary).toHaveValue('종가를 다시 확인했다.')
})

test('종목 메모와 수정한 총평은 상단 메뉴, 뒤로 가기, 새로고침 후에도 남는다', async ({ page }) => {
  await page.goto('/#/journal/2026-11-27')
  const note = page.getByLabel('KT&G 종목 메모')
  const summary = page.getByRole('textbox', { name: '하루 총평' })
  await note.fill('매도 체결 수량 확인')
  await summary.fill('다시 확인할 총평')
  await page.getByRole('link', { name: 'StockPilot 대시보드' }).click()
  await expect(page).toHaveURL(/#\/dashboard$/)
  await page.goBack()
  await expect(note).toHaveValue('매도 체결 수량 확인')
  await summary.fill('새로고침 직전 수정')
  await page.reload()
  await expect(summary).toHaveValue('새로고침 직전 수정')
  await expect(note).toHaveValue('매도 체결 수량 확인')
})

test('전략 목록에서 전략별 카드를 비교하고 퀀트 연구 본문에서 목록으로 돌아온다', async ({ page }) => {
  await page.goto('/#/dashboard')
  await page.getByRole('navigation', { name: '주 메뉴' }).getByRole('link', { name: '전략', exact: true }).click()
  await expect(page.getByRole('heading', { level: 1, name: '오늘의 전략 운용' })).toBeVisible()
  await page.getByRole('navigation', { name: '전략 영역' }).getByRole('link', { name: '전략 연구' }).click()
  const list = page.getByRole('heading', { level: 1, name: '전략 목록' })
  await expect(list).toBeVisible()
  for (const name of ['거래량 돌파', '가격 회복', '목표가 매도']) {
    await expect(page.getByRole('heading', { level: 2, name, exact: true })).toBeVisible()
  }
  await page.getByRole('link', { name: '백테스트', exact: true }).click()
  await expect(page.getByRole('heading', { name: '퀀트 연구', level: 1 })).toBeVisible()
  await page.reload()
  await page.getByRole('main').getByRole('link', { name: '전략 목록으로' }).click()
  await expect(list).toBeVisible()
  await expect(page.getByRole('navigation', { name: '전략 연구' }).getByRole('link', { name: '전략 목록' })).toHaveAttribute('aria-current', 'page')
})

test('주문 필터 대기, 적용, 취소를 구분하고 검색어만 지우면 적용한 출처를 유지한다', async ({ page }) => {
  await page.goto('/#/orders')
  const form = page.getByRole('form', { name: '체결 조회' })
  const search = form.getByRole('searchbox')
  const source = form.getByLabel('주문 출처')
  const results = page.getByRole('status', { name: '적용된 조회 결과' })
  const pending = page.getByText('조회 전 변경 사항', { exact: true })
  await search.fill('005930')
  await expect(results).toContainText('체결 1건')
  await source.selectOption('자동')
  await expect(pending).toBeInViewport()
  expect((await pending.boundingBox())!.width).toBeGreaterThan(20)
  await expect(results).toContainText('전체 출처')
  await expect(page.getByRole('cell', { name: '삼성전자' })).toBeVisible()
  await search.press('Enter')
  await expect(results).toContainText('자동 주문')
  await expect(results).toContainText('체결 0건')
  await expect(pending).toHaveCount(0)
  await expect(page.getByText('조회 조건에 맞는 결과가 없습니다.', { exact: true })).toBeVisible()
  await form.getByRole('button', { name: '검색어 지우기' }).click()
  await expect(results).toContainText('체결 3건')
  await source.selectOption('직접')
  await page.getByRole('button', { name: '변경 취소' }).click()
  await expect(source).toHaveValue('자동')
  await expect(results).toContainText('체결 3건')
  await source.selectOption('직접')
  await form.getByRole('button', { name: '조회', exact: true }).click()
  await expect(results).toContainText('체결 1건')
  await expect(results).toContainText('직접 주문')
})

test('일지 저장 공간이 부족하면 내용을 보존하고 다시 저장할 수 있다', async ({ page }) => {
  await page.goto('/#/journal/2026-11-26')
  // Block writes only in this browser context until the retry below.
  await page.evaluate(() => {
    const setItem = Storage.prototype.setItem
    Storage.prototype.setItem = function (key, value) {
      if (this === localStorage && sessionStorage.getItem('simulate-quota') === 'on') {
        throw new DOMException('', 'QuotaExceededError')
      }
      setItem.call(this, key, value)
    }
    sessionStorage.setItem('simulate-quota', 'on')
  })
  const summary = page.getByRole('textbox', { name: '하루 총평' })
  await summary.fill('공간 확보 후 저장할 기록')
  await expect(page.getByRole('alert')).toContainText('저장하지 못했습니다')
  await page.getByRole('button', { name: '달력으로' }).click()
  await expect(summary).toHaveValue('공간 확보 후 저장할 기록')
  await page.getByRole('link', { name: 'StockPilot 대시보드' }).click()
  await page.getByRole('link', { name: /2026-11-26,/ }).click()
  await expect(summary).toHaveValue('공간 확보 후 저장할 기록')
  await page.evaluate(() => sessionStorage.removeItem('simulate-quota'))
  await page.getByRole('button', { name: '임시 저장', exact: true }).click()
  await page.reload()
  await expect(summary).toHaveValue('공간 확보 후 저장할 기록')
  await expect(page.getByRole('alert')).toHaveCount(0)
})

test('한글 조합 중 Enter로는 필터를 적용하지 않고 잘못된 조회 기간은 수정할 수 있다', async ({ page }) => {
  await page.goto('/#/orders')
  const form = page.getByRole('form', { name: '체결 조회' })
  const search = form.getByRole('searchbox')
  const results = page.getByRole('status', { name: '적용된 조회 결과' })
  await form.getByRole('combobox', { name: /^계좌/ }).selectOption('한국투자증권')
  await search.focus()
  await search.dispatchEvent('compositionstart')
  await search.press('Enter')
  await expect(results).toContainText('전체 계좌')
  await expect(form.getByText('조회 전 변경 사항')).toBeVisible()
  await search.dispatchEvent('compositionend')
  await form.getByLabel('종료일').fill('2026-11-20')
  await search.press('Enter')
  await expect(form.getByRole('alert')).toContainText('종료일')
  await expect(results).toContainText('체결 4건')
  await form.getByLabel('종료일').fill('2026-11-27')
  await search.press('Enter')
  await expect(results).toContainText('한국투자증권')
  await expect(results).toContainText('체결 1건')
})

test('매매일지 카드 경계와 다음 섹션 간격이 체결 건수와 날짜 선택 상태에 맞는다', async ({ page }) => {
  await page.goto('/#/journal/2026-11-27')
  const summary = page.getByRole('region', { name: '거래일 요약' })
  const review = page.getByRole('region', { name: '종목별 복기' })
  async function checkLayout() {
    const left = (await summary.boundingBox())!
    const right = (await review.boundingBox())!
    if (page.viewportSize()!.width > 850) {
      expect(right.y).toBeCloseTo(left.y, 0)
      expect(right.y + right.height).toBeCloseTo(left.y + left.height, 0)
      expect(right.x - left.x - left.width).toBeCloseTo(24, 0)
    } else {
      expect(right.x).toBeCloseTo(left.x, 0)
      expect(right.width).toBeCloseTo(left.width, 0)
      expect(right.y - left.y - left.height).toBeCloseTo(24, 0)
    }
    const next = (await page.getByRole('region', { name: /체결 리플레이|하루 총평/ }).first().boundingBox())!
    expect(next.y - right.y - right.height).toBeCloseTo(24, 0)
  }
  await page.evaluate(() => document.fonts.ready)
  await checkLayout()
  await summary.getByRole('combobox').selectOption('한국투자증권')
  await expect(review.getByText('당일 체결 1건')).toBeVisible()
  await checkLayout()
  await summary.getByText('날짜 선택', { exact: true }).click()
  await checkLayout()
  await summary.getByLabel('거래일', { exact: true }).fill('2026-11-26')
  await summary.getByRole('button', { name: '이동' }).click()
  await expect(review.getByText('당일 체결 0건')).toBeVisible()
  await checkLayout()
})

test('연구 결과에서 배정 검토를 열고 운용으로 복귀한다', async ({ page }) => {
  await page.goto('/#/research')
  const branches = page.getByRole('navigation', { name: '전략 영역' })
  const primary = page.getByRole('navigation', { name: '주 메뉴' })
  await expect(primary.getByRole('link')).toHaveCount(5)
  await page.getByRole('button', { name: '예시 백테스트 실행' }).click()
  await expect(branches.getByRole('link', { name: '전략 연구' })).toHaveAttribute('aria-current', 'location')
  await page.getByRole('link', { name: '자동매매 운용에서 배정 검토' }).click()
  await expect(branches.getByRole('link', { name: '자동매매 운용' })).toHaveAttribute('aria-current', 'location')
  await expect(page.getByRole('heading', { name: '전략 배정', exact: true })).toBeVisible()
  await expect(page.getByRole('navigation', { name: '자동매매 운용', exact: true }).getByRole('link', { name: '전략 배정' })).toHaveAttribute('aria-current', 'page')
  await page.getByRole('button', { name: '50만 원 배정' }).click()
  await expect(page.getByRole('heading', { name: '전략 배정 완료' })).toBeVisible()
  await page.getByRole('link', { name: '오늘의 운용', exact: true }).click()
  await expect(page.getByText('다음 회차 배정 500,000원')).toBeVisible()
  await page.getByRole('link', { name: '09:30', exact: true }).click()
  await page.reload()
  await expect(primary.getByRole('link', { name: '로그', exact: true })).toHaveAttribute('aria-current', 'page')
  await expect(page.getByRole('navigation', { name: '로그', exact: true }).getByRole('link', { name: '회차 실행 이력' })).toHaveAttribute('aria-current', 'location')
  await page.getByRole('link', { name: '회차 실행 이력으로' }).click()
  await expect(page.getByRole('heading', { level: 1, name: '회차 실행 이력' })).toBeVisible()
})

test('전략 카드의 경계와 항목 위치가 행마다 맞고 재생 결과는 연구 영역에 남는다', async ({ page }) => {
  await page.goto('/#/strategies')
  await page.evaluate(() => document.fonts.ready)
  const cards = page.getByRole('main').locator('section.card')
  const bounds = await cards.evaluateAll(nodes => nodes.map(node => {
    const { left, top, bottom, width } = node.getBoundingClientRect()
    return { left, top, bottom, width, factsTop: node.querySelector('dl')!.getBoundingClientRect().top }
  }))
  expect(bounds).toHaveLength(3)
  for (const card of bounds.slice(1)) {
    if (card.top === bounds[0].top) {
      expect(card.bottom).toBeCloseTo(bounds[0].bottom, 0)
      expect(card.factsTop).toBeCloseTo(bounds[0].factsTop, 0)
    } else {
      expect(card.left).toBeCloseTo(bounds[0].left, 0)
      expect(card.width).toBeCloseTo(bounds[0].width, 0)
    }
  }
  await page.getByRole('link', { name: '매도 회차 재생', exact: true }).click()
  await page.getByRole('link', { name: '예시 매도 회차 재생', exact: true }).click()
  await page.reload()
  await expect(page.getByRole('navigation', { name: '전략 연구', exact: true }).getByRole('link', { name: '퀀트 연구' })).toHaveAttribute('aria-current', 'location')
  await page.getByRole('link', { name: '매도 회차 재생으로' }).click()
  await expect(page.getByRole('heading', { name: 'KT&G 매도 회차 재생' })).toBeVisible()
})

test('상단 메뉴는 최상위 묶음 다섯 개이고 로그에서 세 이력을 오간다', async ({ page }) => {
  await page.goto('/#/dashboard')
  const primary = page.getByRole('navigation', { name: '주 메뉴' })
  await expect(primary.getByRole('link')).toHaveText(['대시보드', '포트폴리오', '로그', '리포트', '전략'])
  await expect(page.getByText('전체 메뉴')).toHaveCount(0)
  await primary.getByRole('link', { name: '로그', exact: true }).click()
  await expect(page.getByRole('heading', { level: 1, name: '주문 이력' })).toBeVisible()
  const tabs = page.getByRole('navigation', { name: '로그', exact: true })
  await expect(tabs.getByRole('link', { name: '주문 이력' })).toHaveAttribute('aria-current', 'page')
  for (const name of ['회차 실행 이력', '감사 로그']) {
    await tabs.getByRole('link', { name }).click()
    await expect(page.getByRole('heading', { level: 1, name })).toBeVisible()
    await expect(primary.getByRole('link', { name: '로그', exact: true })).toHaveAttribute('aria-current', 'page')
    await expect(page.getByRole('navigation', { name: '로그', exact: true }).getByRole('link', { name })).toHaveAttribute('aria-current', 'page')
  }
  await page.getByRole('link', { name: '설정', exact: true }).click()
  await expect(page.getByRole('heading', { level: 1, name: '설정' })).toBeVisible()
  await page.goto('/#/journal/2026-11-27')
  await expect(primary.getByRole('link', { name: '대시보드', exact: true })).toHaveAttribute('aria-current', 'page')
})
