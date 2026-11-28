import type { WorkspacePage } from '../types'

export default {
  login: {
    title: 'StockPilot 로그인',
    panels: [
      {
        heading: '예시 계정',
        blocks: [
          {
            facts: [
              ['접속 환경', '로컬 계정 / 데모'],
              ['사용자', '개인 투자자'],
            ],
          },
          {
            actions: [
              {
                label: '예시 계정으로 시작',
                to: 'home',
              },
            ],
          },
        ],
      },
    ],
  },
  account: {
    title: '계좌 대시보드',
    panels: [
      {
        heading: '키움증권 •• 4821',
        blocks: [
          {
            metric: ['보유 종목 평가액', '5,632,000원'],
          },
          {
            facts: [
              ['자동매매', '$kiwoomAutomation'],
              ['운용 한도', '$kiwoomBudget'],
            ],
          },
          {
            actions: [
              {
                label: '계좌 설정',
                to: 'settings',
              },
            ],
          },
        ],
      },
      {
        heading: '보유 종목',
        blocks: [
          {
            columns: ['종목', '수량', '평가액'],
            rows: [
              {
                cells: ['삼성전자', '24주', '2,028,000원'],
                to: 'portfolio',
                stock: '005930',
              },
              {
                cells: ['SK하이닉스', '4주', '980,000원'],
                to: 'portfolio',
                stock: '000660',
              },
              {
                cells: ['현대차', '8주', '1,744,000원'],
                to: 'portfolio',
                stock: '005380',
              },
              {
                cells: ['KT&G', '8주', '880,000원'],
                to: 'portfolio',
                stock: '033780',
              },
            ],
          },
          {
            actions: [
              {
                label: '포트폴리오',
                to: 'portfolio',
              },
            ],
          },
        ],
      },
    ],
  },
  account2: {
    title: '계좌 대시보드',
    panels: [
      {
        heading: '한국투자증권 •• 1907',
        blocks: [
          {
            metric: ['보유 종목 평가액', '3,342,000원'],
          },
          {
            facts: [
              ['자동매매', '$koreaAutomation'],
              ['운용 한도', '$koreaBudget'],
            ],
          },
          {
            actions: [
              {
                label: '계좌 설정',
                to: 'settings2',
              },
            ],
          },
        ],
      },
      {
        heading: '보유 종목',
        blocks: [
          {
            columns: ['종목', '수량', '평가액'],
            rows: [
              {
                cells: ['삼성전자', '16주', '1,352,000원'],
                to: 'portfolio',
                stock: '005930',
              },
              {
                cells: ['SK하이닉스', '4주', '980,000원'],
                to: 'portfolio',
                stock: '000660',
              },
              {
                cells: ['NAVER', '5주', '1,010,000원'],
                to: 'portfolio',
                stock: '035420',
              },
            ],
          },
          {
            actions: [
              {
                label: '포트폴리오',
                to: 'portfolio',
              },
            ],
          },
        ],
      },
    ],
  },
  picker: {
    title: '보유 종목 찾기',
    panels: [
      {
        heading: '종목명 또는 코드',
        blocks: [
          {
            text: '전체 계좌 / 보유 종목 5개',
          },
          {
            columns: ['종목', '종목 코드', '평가액'],
            rows: [
              {
                cells: ['삼성전자', '005930', '3,380,000원'],
                to: 'portfolio',
              },
              {
                cells: ['SK하이닉스', '000660', '1,960,000원'],
                to: 'portfolio',
              },
              {
                cells: ['현대차', '005380', '1,744,000원'],
                to: 'portfolio',
              },
              {
                cells: ['NAVER', '035420', '1,010,000원'],
                to: 'portfolio',
              },
              {
                cells: ['KT&G', '033780', '880,000원'],
                to: 'portfolio',
              },
            ],
          },
        ],
      },
    ],
  },
  scopes: {
    title: '계좌 선택',
    panels: [
      {
        heading: '조회할 계좌',
        blocks: [
          {
            actions: [
              {
                label: '전체 계좌',
                to: 'portfolio',
              },
              {
                label: '키움증권 •• 4821',
                to: 'account',
              },
              {
                label: '한국투자증권 •• 1907',
                to: 'account2',
              },
            ],
          },
        ],
      },
    ],
  },
} satisfies Record<string, WorkspacePage>
