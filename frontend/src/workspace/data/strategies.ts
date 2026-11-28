import type { WorkspacePage } from '../types'

export default {
  monitor: {
    title: '오늘의 전략 운용',
    panels: [
      {
        heading: '키움증권 / 11월 27일',
        blocks: [
          {
            facts: [['계좌 자동매매', '$kiwoomAutomation'], ['운용 한도', '$kiwoomBudget']],
          },
          {
            columns: ['시작 회차', '전략 / 버전', '종목', '상태', '배정액'],
            rows: [
              {
                cells: ['09:30', '거래량 돌파 v1.2', 'SK하이닉스', '매수 체결', '1,000,000원'],
                to: 'decision',
              },
              {
                cells: ['10:00', '가격 회복 v2.0', '현대차', '매도 체결', '500,000원'],
                to: 'detail2',
              },
              {
                cells: ['14:30', '목표가 매도 v1.1', 'KT&G', '매도 체결', '300,000원'],
                to: 'detail0',
              },
            ],
          },
          {
            actions: [
              {
                label: '계좌 운용 설정',
                to: 'settings',
              },
              {
                label: '회차 실행 이력',
                to: 'log',
              },
            ],
          },
          {
            text: '$allocation',
          },
        ],
      },
    ],
  },
  strategies: {
    title: '전략 목록',
    panels: [
      {
        heading: '거래량 돌파',
        blocks: [
          {
            facts: [
              ['전략 버전', 'v1.2'],
              ['검증 상태', '필수 항목 3/3 통과'],
              ['최근 검증일', '2026.11.23'],
            ],
          },
          { actions: [{ label: '백테스트', to: 'research' }] },
        ],
      },
      {
        heading: '가격 회복',
        blocks: [
          { facts: [['전략 버전', 'v2.0'], ['검증 상태', '자료 없음'], ['최근 검증일', '기록 없음']] },
        ],
      },
      {
        heading: '목표가 매도',
        blocks: [
          { facts: [['전략 버전', 'v1.1'], ['검증 상태', '자료 없음'], ['최근 검증일', '기록 없음']] },
          { actions: [{ label: '매도 회차 재생', to: 'sellReplay' }] },
        ],
      },
    ],
  },
  research: {
    title: '퀀트 연구',
    panels: [
      {
        heading: '거래량 돌파 v1.2',
        blocks: [
          { text: '거래량이 증가하며 직전 가격대를 돌파한 매수 신호를 과거 분봉으로 검증합니다.' },
          {
            facts: [
              ['검증 종목', 'SK하이닉스'],
              ['검증 기간', '2026.11.02 – 11.27'],
              ['봉 주기', '1분'],
            ],
          },
          { actions: [{ label: '예시 백테스트 실행', to: 'result', changes: { validation: '검증 완료' } }] },
        ],
      },
      {
        heading: '체결 회차 재생',
        blocks: [
          {
            columns: ['판단 시각', '종목', '전략', '거래 방향', '체결 수량'],
            rows: [
              { cells: ['11.27 14:50', 'KT&G', '목표가 매도 v1.1', '▼ 매도', '2주'], to: 'sellReplay' },
              { cells: ['11.27 09:30', 'SK하이닉스', '거래량 돌파 v1.2', '▲ 매수', '2주'], to: 'replay' },
            ],
          },
        ],
      },
    ],
  },
  result: {
    title: '백테스트 결과',
    panels: [
      {
        heading: '거래량 돌파 v1.2',
        blocks: [
          { text: 'SK하이닉스 / 2026.11.02 – 11.27 / 1분봉' },
          {
            facts: [
              ['검증 기간 수익률', '+2.40%'],
              ['최대 낙폭', '−1.20%'],
              ['거래 수', '12건'],
            ],
          },
        ],
      },
      {
        heading: '검증 내역',
        blocks: [
          {
            facts: [
              ['신호 재계산', '통과'],
              ['한도 초과 검사', '통과'],
              ['체결 자료 범위', '통과'],
            ],
          },
          {
            actions: [
              { label: '자동매매 운용에서 배정 검토', to: 'assign' },
              { label: '조건 다시 보기', to: 'research' },
            ],
          },
        ],
      },
    ],
  },
  assign: {
    title: '전략 배정',
    panels: [
      {
        heading: '배정 대상',
        blocks: [
          {
            facts: [
              ['계좌', '키움증권 •• 4821'],
              ['전략', '거래량 돌파 v1.2'],
              ['종목', 'SK하이닉스'],
              ['시작 회차', '다음 거래일 09:30'],
            ],
          },
        ],
      },
      {
        heading: '종목별 배정액',
        blocks: [
          {
            metric: ['기존 운용 항목', '1,000,000원'],
          },
          {
            text: '다음 회차의 예시 배정액을 선택하세요.',
          },
          {
            actions: [
              {
                label: '50만 원 배정',
                to: 'assigned',
                changes: {
                  allocation: '다음 회차 배정 500,000원',
                },
              },
              {
                label: '100만 원 배정',
                to: 'assigned',
                changes: {
                  allocation: '다음 회차 배정 1,000,000원',
                },
              },
            ],
          },
        ],
      },
    ],
  },
  assigned: {
    title: '전략 배정 완료',
    panels: [
      {
        heading: 'SK하이닉스 / 다음 거래일 09:30',
        blocks: [
          {
            text: '$allocation',
          },
          {
            text: '기존 체결 내역은 유지하고 다음 회차의 종목별 매수 한도에 적용합니다.',
          },
          {
            actions: [
              {
                label: '오늘의 운용',
                to: 'monitor',
              },
              {
                label: '배정 변경',
                to: 'assign',
              },
            ],
          },
        ],
      },
    ],
  },
  watch: {
    title: '관심종목',
    panels: [
      {
        heading: '관찰 목록',
        blocks: [
          {
            columns: ['종목', '종목 코드', '관찰 내용', '현재가'],
            rows: [
              {
                cells: ['SK하이닉스', '000660', '거래량 돌파', '245,000원'],
                to: 'market',
              },
              {
                cells: ['삼성전자', '005930', '보유 비중', '84,500원'],
                to: 'portfolio',
                stock: '005930',
              },
            ],
          },
          {
            actions: [
              {
                label: '종목 분석 읽기',
                to: 'market',
              },
            ],
          },
        ],
      },
    ],
  },
  decision: {
    title: '회차 판단 기록',
    panels: [
      {
        heading: 'SK하이닉스 / 09:30',
        blocks: [
          {
            metric: ['결정 수량', '2주', '▲ 매수 / 거래량 돌파 v1.2'],
          },
          {
            facts: [
              ['계좌', '키움증권 •• 4821'],
              ['기준가', '245,000원'],
              ['예상 금액', '490,000원'],
            ],
          },
        ],
      },
      {
        heading: '판단 근거',
        blocks: [
          {
            facts: [
              ['관측 거래량 / 기준', '1.8배 / 1.5배'],
              ['종목 배정액', '1,000,000원'],
              ['1회 주문 한도', '1,000,000원'],
              ['최종 한도 검사', '통과'],
            ],
          },
          {
            actions: [
              {
                label: '실제 체결 보기',
                to: 'detail3',
              },
              {
                label: '당시 회차 재생',
                to: 'replay',
              },
            ],
          },
        ],
      },
    ],
  },
  replay: {
    title: '과거 회차 재생',
    panels: [
      {
        heading: '원래 회차',
        blocks: [
          {
            metric: ['실제 체결', '490,000원', 'SK하이닉스 2주 / ▲ 매수'],
          },
          {
            facts: [
              ['판단 시각', '11.27 09:30'],
              ['체결 시각', '09:32:05'],
              ['적용 버전', '거래량 돌파 v1.2'],
            ],
          },
        ],
      },
      {
        heading: '재생 입력',
        blocks: [
          {
            text: '당시 저장한 후보 및 분봉 및 AI 응답과 계좌 한도로 수량과 체결을 다시 계산합니다.',
          },
          {
            facts: [
              ['후보 및 분봉', '확보'],
              ['판단 및 체결 기록', '확보'],
            ],
          },
          {
            actions: [
              {
                label: '예시 회차 재생하기',
                to: 'compare',
              },
              {
                label: '원래 판단',
                to: 'decision',
              },
            ],
          },
        ],
      },
    ],
  },
  compare: {
    title: '실전과 재생 비교',
    panels: [
      {
        heading: '첫 불일치 / 체결가',
        blocks: [
          {
            metric: [
              '재생 체결가 차이',
              '+100원',
              '같은 수량으로 매수했으며, 재생 체결 금액이 200원 높습니다.',
            ],
          },
          {
            columns: ['비교 항목', '실전 기록', '재생 결과', '판정'],
            rows: [
              {
                cells: ['선정 종목', 'SK하이닉스', 'SK하이닉스', '일치'],
              },
              {
                cells: ['전략 신호', '▲ 매수', '▲ 매수', '일치'],
              },
              {
                cells: ['주문 수량', '2주', '2주', '일치'],
              },
              {
                cells: ['체결가', '245,000원', '245,100원', '첫 불일치'],
              },
              {
                cells: ['체결 금액', '490,000원', '490,200원', '불일치'],
              },
            ],
          },
          {
            actions: [
              {
                label: '체결 상세',
                to: 'detail3',
              },
              {
                label: '다시 재생',
                to: 'replay',
              },
            ],
          },
        ],
      },
    ],
  },
  sellDecision: {
    title: 'KT&G 매도 판단 기록',
    panels: [
      {
        heading: '14:50 회차',
        blocks: [
          {
            metric: ['결정 수량', '2주', '▼ 매도 / 목표가 매도 v1.1'],
          },
          {
            facts: [
              ['계좌', '키움증권 •• 4821'],
              ['당시 보유량', '10주'],
              ['매도 후 보유량', '8주'],
            ],
          },
        ],
      },
      {
        heading: '판단 근거',
        blocks: [
          {
            facts: [
              ['목표가', '110,000원'],
              ['관측가', '110,000원'],
              ['주문 금액', '220,000원'],
            ],
          },
          {
            actions: [
              {
                label: '실제 체결',
                to: 'detail0',
              },
              {
                label: '매도 회차 재생',
                to: 'sellReplay',
              },
            ],
          },
        ],
      },
    ],
  },
  sellReplay: {
    title: 'KT&G 매도 회차 재생',
    panels: [
      {
        heading: '원래 회차',
        blocks: [
          {
            metric: ['실제 매도 체결', '220,000원', '110,000원 × 2주'],
          },
          {
            facts: [
              ['판단 시각', '11.27 14:50'],
              ['체결 시각', '14:52:16'],
            ],
          },
        ],
      },
      {
        heading: '재생 입력',
        blocks: [
          {
            text: '목표가 도달 시점의 시세와 계좌 보유량을 기준으로 매도 신호와 주문 수량을 재계산합니다.',
          },
          {
            actions: [
              {
                label: '예시 매도 회차 재생',
                to: 'sellCompare',
              },
              {
                label: '판단 근거',
                to: 'sellDecision',
              },
            ],
          },
        ],
      },
    ],
  },
  sellCompare: {
    title: 'KT&G 실전과 재생 비교',
    panels: [
      {
        heading: '매도 신호와 체결 일치',
        blocks: [
          {
            metric: ['재생 체결 금액', '220,000원', '실제 및 재생 모두 2주 매도'],
          },
          {
            columns: ['비교 항목', '실전 기록', '재생 결과', '판정'],
            rows: [
              {
                cells: ['선정 종목', 'KT&G', 'KT&G', '일치'],
              },
              {
                cells: ['전략 신호', '▼ 매도', '▼ 매도', '일치'],
              },
              {
                cells: ['주문 수량', '2주', '2주', '일치'],
              },
              {
                cells: ['체결 시각', '14:52:16', '14:52:16', '일치'],
              },
              {
                cells: ['체결가', '110,000원', '110,000원', '일치'],
              },
            ],
          },
          {
            actions: [
              {
                label: '체결 상세',
                to: 'detail0',
              },
              {
                label: '다시 재생',
                to: 'sellReplay',
              },
            ],
          },
        ],
      },
    ],
  },
} satisfies Record<string, WorkspacePage>
