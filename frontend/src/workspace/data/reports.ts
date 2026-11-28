import type { WorkspacePage } from '../types'

export default {
  reports: {
    title: 'AI 리포트',
    panels: [
      {
        heading: '리포트 목록',
        blocks: [
          {
            columns: ['기준 일시', '유형', '제목', '작성 상태'],
            rows: [
              {
                cells: ['11.27 15:40', '주간 운용', '11월 4주차 운용 성과', '작성 완료'],
                to: 'weekly',
              },
              {
                cells: ['11.27 15:35', '종목 및 시장', 'SK하이닉스 거래량과 체결', '작성 완료'],
                to: 'market',
              },
            ],
          },
        ],
      },
    ],
  },
  weekly: {
    title: '11월 4주차 운용 성과',
    panels: [
      {
        heading: '11.23 – 11.27 / 전체 계좌',
        blocks: [
          {
            metric: ['주간 실제 수익률', '+2.00%', '주초 운용 자산 12,000,000원'],
          },
          {
            facts: [
              ['주간 손익', '+240,000원'],
              ['주간 목표', '3.00% / 360,000원'],
              ['목표까지 남은 손익', '120,000원'],
            ],
          },
        ],
      },
      {
        heading: 'AI 운용 요약',
        blocks: [
          {
            text: '월요일부터 금요일까지의 누적 손익은 +240,000원입니다. 외부 순입금 160,000원은 성과 계산에서 제외했습니다.',
          },
          {
            facts: [
              ['집계 기준', '11.27 15:30'],
              ['근거', '계좌 원장 / 체결 이력'],
            ],
          },
          {
            actions: [
              {
                label: '근거 체결 열기',
                to: 'orders',
              },
              {
                label: '리포트 목록',
                to: 'reports',
              },
            ],
          },
        ],
      },
    ],
  },
  market: {
    title: 'SK하이닉스 거래량과 체결',
    panels: [
      {
        heading: '종목 및 시장 분석 / AI 작성',
        blocks: [
          {
            text: '09:30의 거래량이 기준을 넘었습니다.',
          },
          {
            text: '예시 분봉에서 관측한 거래량은 비교 기준의 1.8배로, 전략에 설정한 1.5배를 넘었습니다. 이후 실제 계좌에서 2주가 체결됐습니다.',
          },
          {
            facts: [
              ['분석 종목', 'SK하이닉스 000660'],
              ['시장 자료 기준', '11.27 15:30'],
              ['인용 기록', '09:30 회차 / 09:32:05 체결'],
            ],
          },
          {
            actions: [
              {
                label: '인용한 판단 기록',
                to: 'decision?run=r-1',
              },
              {
                label: '체결 원문',
                to: 'detail3',
              },
              {
                label: '리포트 목록',
                to: 'reports',
              },
            ],
          },
        ],
      },
    ],
  },
} satisfies Record<string, WorkspacePage>
