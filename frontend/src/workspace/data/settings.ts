import type { WorkspacePage } from '../types'

export default {
  settings: {
    title: '설정',
    panels: [
      {
        heading: '키움증권 •• 4821',
        blocks: [
          {
            facts: [
              ['연결', '$kiwoomConnection'],
              ['앱 키', '•••• •••• 7621'],
              ['자동매매', '$kiwoomAutomation'],
            ],
          },
          {
            actions: [
              {
                label: '연결 관리',
                to: 'cred',
              },
              {
                label: '자동매매 변경',
                to: 'confirm',
              },
            ],
          },
        ],
      },
      {
        heading: '운용 한도',
        blocks: [
          {
            facts: [
              ['운용 방식', '$kiwoomBudget'],
              ['1회 주문 한도', '$kiwoomOrderLimit'],
              ['주문 수량', '설정 한도 내 AI 결정'],
            ],
          },
          {
            actions: [
              {
                label: '한도 변경',
                to: 'limits',
              },
            ],
          },
        ],
      },
    ],
  },
  confirm: {
    title: '자동매매 변경',
    panels: [
      {
        heading: '키움증권 •• 4821',
        blocks: [
          {
            facts: [
              ['현재 상태', '$kiwoomAutomation'],
              ['주문 한도', '$kiwoomOrderLimit'],
            ],
          },
          {
            text: '시작하면 설정한 한도에서 새 자동 주문을 허용합니다. 중지하면 신규 자동 주문을 멈추고 보유 수량은 유지합니다.',
          },
          {
            actions: [
              {
                label: '운용 시작 확인',
                to: 'settings',
                changes: {
                  kiwoomAutomation: '운용 중',
                },
              },
              {
                label: '운용 중지 확인',
                to: 'settings',
                changes: {
                  kiwoomAutomation: '중지',
                },
              },
              {
                label: '취소',
                to: 'settings',
              },
            ],
          },
        ],
      },
    ],
  },
  limits: {
    title: '운용 한도 변경',
    panels: [
      {
        heading: '키움증권 •• 4821',
        blocks: [
          {
            facts: [
              ['현재 운용 한도', '$kiwoomBudget'],
              ['1회 주문 한도', '$kiwoomOrderLimit'],
            ],
          },
          {
            text: '예시 한도 조합을 선택하면 해당 계좌에 저장합니다.',
          },
          {
            actions: [
              {
                label: '정액 200만 / 1회 50만',
                to: 'settings',
                changes: {
                  kiwoomBudget: '정액 2,000,000원',
                  kiwoomOrderLimit: '500,000원',
                },
              },
              {
                label: '비율 30% / 1회 30만',
                to: 'settings',
                changes: {
                  kiwoomBudget: '비율 30%',
                  kiwoomOrderLimit: '300,000원',
                },
              },
              {
                label: '취소',
                to: 'settings',
              },
            ],
          },
        ],
      },
    ],
  },
  alerts: {
    title: '설정',
    panels: [
      {
        heading: '키움증권 •• 4821 / 체결 알림',
        blocks: [
          {
            facts: [
              ['알림 상태', '$kiwoomAlerts'],
              ['대상', '선택 계좌의 주문 및 체결'],
              ['채널', '앱 알림'],
            ],
          },
          {
            actions: [
              {
                label: '켜기',
                changes: {
                  kiwoomAlerts: '체결 알림 켜짐',
                },
              },
              {
                label: '끄기',
                changes: {
                  kiwoomAlerts: '체결 알림 꺼짐',
                },
              },
            ],
          },
        ],
      },
    ],
  },
  ai: {
    title: '설정',
    panels: [
      {
        heading: 'AI 모델',
        blocks: [
          {
            facts: [['선택 모델', '$analysisModel']],
          },
          {
            actions: [
              {
                label: '기본 모델',
                changes: {
                  analysisModel: '기본 분석 모델',
                },
              },
              {
                label: '검토용 모델',
                changes: {
                  analysisModel: '검토용 모델',
                },
              },
            ],
          },
        ],
      },
      {
        heading: '주간 목표',
        blocks: [
          {
            metric: ['주초 운용 자산 기준', '3.00%'],
          },
          {
            text: '목표와 실제 성과는 주간 리포트에서 따로 집계합니다.',
          },
          {
            actions: [
              {
                label: '실제 성과 보기',
                to: 'weekly',
              },
            ],
          },
        ],
      },
    ],
  },
  cred: {
    title: '증권사 연결 관리',
    panels: [
      {
        heading: '키움증권 •• 4821',
        blocks: [
          {
            facts: [
              ['현재 키', '•••• •••• 7621'],
              ['연결 상태', '$kiwoomConnection'],
            ],
          },
          {
            text: '예시 자격 증명으로 연결 상태와 키 교체 결과를 확인합니다.',
          },
          {
            actions: [
              {
                label: '연결 확인',
                changes: {
                  kiwoomConnection: '연결 확인 완료',
                },
              },
              {
                label: '예시 키 교체',
                to: 'settings',
                changes: {
                  kiwoomConnection: '키 교체 및 연결 확인 완료',
                },
              },
              {
                label: '설정으로',
                to: 'settings',
              },
            ],
          },
        ],
      },
    ],
  },
  settings2: {
    title: '설정',
    panels: [
      {
        heading: '한국투자증권 •• 1907',
        blocks: [
          {
            facts: [
              ['연결', '$koreaConnection'],
              ['앱 키', '•••• •••• 7621'],
              ['자동매매', '$koreaAutomation'],
            ],
          },
          {
            actions: [
              {
                label: '연결 관리',
                to: 'cred2',
              },
              {
                label: '자동매매 변경',
                to: 'confirm2',
              },
            ],
          },
        ],
      },
      {
        heading: '운용 한도',
        blocks: [
          {
            facts: [
              ['운용 방식', '$koreaBudget'],
              ['1회 주문 한도', '$koreaOrderLimit'],
              ['주문 수량', '설정 한도 내 AI 결정'],
            ],
          },
          {
            actions: [
              {
                label: '한도 변경',
                to: 'limits2',
              },
            ],
          },
        ],
      },
    ],
  },
  confirm2: {
    title: '자동매매 변경',
    panels: [
      {
        heading: '한국투자증권 •• 1907',
        blocks: [
          {
            facts: [
              ['현재 상태', '$koreaAutomation'],
              ['주문 한도', '$koreaOrderLimit'],
            ],
          },
          {
            text: '시작하면 설정한 한도에서 새 자동 주문을 허용합니다. 중지하면 신규 자동 주문을 멈추고 보유 수량은 유지합니다.',
          },
          {
            actions: [
              {
                label: '운용 시작 확인',
                to: 'settings2',
                changes: {
                  koreaAutomation: '운용 중',
                },
              },
              {
                label: '운용 중지 확인',
                to: 'settings2',
                changes: {
                  koreaAutomation: '중지',
                },
              },
              {
                label: '취소',
                to: 'settings2',
              },
            ],
          },
        ],
      },
    ],
  },
  limits2: {
    title: '운용 한도 변경',
    panels: [
      {
        heading: '한국투자증권 •• 1907',
        blocks: [
          {
            facts: [
              ['현재 운용 한도', '$koreaBudget'],
              ['1회 주문 한도', '$koreaOrderLimit'],
            ],
          },
          {
            text: '예시 한도 조합을 선택하면 해당 계좌에 저장합니다.',
          },
          {
            actions: [
              {
                label: '정액 200만 / 1회 50만',
                to: 'settings2',
                changes: {
                  koreaBudget: '정액 2,000,000원',
                  koreaOrderLimit: '500,000원',
                },
              },
              {
                label: '비율 30% / 1회 30만',
                to: 'settings2',
                changes: {
                  koreaBudget: '비율 30%',
                  koreaOrderLimit: '300,000원',
                },
              },
              {
                label: '취소',
                to: 'settings2',
              },
            ],
          },
        ],
      },
    ],
  },
  alerts2: {
    title: '설정',
    panels: [
      {
        heading: '한국투자증권 •• 1907 / 체결 알림',
        blocks: [
          {
            facts: [
              ['알림 상태', '$koreaAlerts'],
              ['대상', '선택 계좌의 주문 및 체결'],
              ['채널', '앱 알림'],
            ],
          },
          {
            actions: [
              {
                label: '켜기',
                changes: {
                  koreaAlerts: '체결 알림 켜짐',
                },
              },
              {
                label: '끄기',
                changes: {
                  koreaAlerts: '체결 알림 꺼짐',
                },
              },
            ],
          },
        ],
      },
    ],
  },
  ai2: {
    title: '설정',
    panels: [
      {
        heading: 'AI 모델',
        blocks: [
          {
            facts: [['선택 모델', '$analysisModel']],
          },
          {
            actions: [
              {
                label: '기본 모델',
                changes: {
                  analysisModel: '기본 분석 모델',
                },
              },
              {
                label: '검토용 모델',
                changes: {
                  analysisModel: '검토용 모델',
                },
              },
            ],
          },
        ],
      },
      {
        heading: '주간 목표',
        blocks: [
          {
            metric: ['주초 운용 자산 기준', '3.00%'],
          },
          {
            text: '목표와 실제 성과는 주간 리포트에서 따로 집계합니다.',
          },
          {
            actions: [
              {
                label: '실제 성과 보기',
                to: 'weekly',
              },
            ],
          },
        ],
      },
    ],
  },
  cred2: {
    title: '증권사 연결 관리',
    panels: [
      {
        heading: '한국투자증권 •• 1907',
        blocks: [
          {
            facts: [
              ['현재 키', '•••• •••• 7621'],
              ['연결 상태', '$koreaConnection'],
            ],
          },
          {
            text: '예시 자격 증명으로 연결 상태와 키 교체 결과를 확인합니다.',
          },
          {
            actions: [
              {
                label: '연결 확인',
                changes: {
                  koreaConnection: '연결 확인 완료',
                },
              },
              {
                label: '예시 키 교체',
                to: 'settings2',
                changes: {
                  koreaConnection: '키 교체 및 연결 확인 완료',
                },
              },
              {
                label: '설정으로',
                to: 'settings2',
              },
            ],
          },
        ],
      },
    ],
  },
} satisfies Record<string, WorkspacePage>
