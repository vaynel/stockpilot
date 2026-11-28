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
} satisfies Record<string, WorkspacePage>
