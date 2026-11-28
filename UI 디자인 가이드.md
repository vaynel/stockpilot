# StockPilot UI 디자인 가이드

**v1.0 · 2026-11-28 승인 · 데스크톱 라이트 테마**

새 데스크톱 화면은 완성된 운용 대시보드의 색상, 글자, 여백과 상태 표시를 따른다. 기준 프레임은 1440×1192px이며 화면 높이는 콘텐츠에 따라 달라진다. [승인된 Figma 대시보드](https://www.figma.com/design/oQqGd8cJrKcfYA4fZb9FLZ/StockPilot?node-id=38-789)

[Figma 기초 규격](https://www.figma.com/design/oQqGd8cJrKcfYA4fZb9FLZ/StockPilot?node-id=9-86) · [Figma 컴포넌트 라이브러리](https://www.figma.com/design/oQqGd8cJrKcfYA4fZb9FLZ/StockPilot?node-id=9-92) · [오프라인 HTML 보관본](docs/design/StockPilot-Design-Guide-v1.0.html)

라이브러리에는 35개 컴포넌트 패밀리와 57개 상태 견본이 있다. HTML 보관본에서 각 견본과 [KRDS 공식 컴포넌트](https://www.krds.go.kr/html/site/component/component_summary.html) 55종의 대응 관계를 확인할 수 있다.

## 화면 골격

- 1440px 화면에서 본문 최대 너비는 1200px, 좌우 여백은 각각 120px다. 흰색 헤더는 화면 전체 너비에 높이 64px로 두고 하단에 1px 구분선을 둔다. 헤더 안쪽은 본문과 같은 축에 맞춘다.
- 왼쪽에는 StockPilot, 중앙에는 대시보드·포트폴리오·매매일지 탭, 오른쪽에는 주 동작 ‘매매 기록 추가’를 둔다. 현재 탭은 2px 밑줄로 표시한다.
- 프레임은 Auto Layout으로 구성한다. 배치는 8px 그리드, 섹션 간격과 카드 안쪽 여백은 24px, 카드 모서리는 12px다. 카드 그림자는 `0 1px 2px rgba(15, 23, 42, 0.04)` 한 겹을 쓴다. 카드 안의 하위 그룹은 여백과 제목으로 나눈다.
- 대시보드 첫 줄은 384px 카드 세 장에 총 평가자산·오늘 실현손익·주간 수익률 추이를 표시한다. 다음 줄은 보유 종목 688px와 월별 수익 캘린더 488px 사이에 24px를 둔다. 마지막 줄은 최근 체결 표가 본문 전체 너비를 쓴다.

## 색상 변수

Figma의 `StockPilot / Desktop 1440 / Colors`에 있는 13개 역할을 사용한다. 각 역할은 같은 경로의 `Primitives` 컬렉션에 있는 원색을 참조한다. 화면 면적은 무채색 95%, 포인트 5%를 기준으로 삼는다.

| Figma 변수 | 값 | 쓰는 곳 |
| --- | --- | --- |
| `Surface/Canvas` | #F8FAFC | 앱 바탕, 선택한 행과 날짜의 옅은 바탕 |
| `Surface/Card` | #FFFFFF | 카드 |
| `Surface/Header` | #FFFFFF | 헤더 |
| `Border/Subtle` | #E2E8F0 | 헤더 하단과 선택 날짜 윤곽 |
| `Border/Table row` | #F1F5F9 | 보유 종목 표의 1px 가로선 |
| `Text/Primary` | #0F172A | 제목과 주요 수치 |
| `Text/Secondary` | #475569 | 본문, 열 이름과 단위 |
| `Text/Muted` | #94A3B8 | 보조 설명과 날짜 |
| `Brand/Accent` | #0F172A | 주 동작 버튼 한 개와 활성 탭 밑줄 |
| `Semantic/Up/Text` | #E11D48 | 이익·상승, ▲ 매수 |
| `Semantic/Up/Badge` | #FFF1F2 | 이익 배지 배경 |
| `Semantic/Down/Text` | #2563EB | 손실·하락, ▼ 매도 |
| `Semantic/Down/Badge` | #EFF6FF | 손실 배지 배경 |

## 타이포그래피

글꼴은 Noto Sans KR이다. 아래 이름은 Figma 텍스트 스타일 `StockPilot / Desktop 1440` 아래의 실제 이름이다.

| 스타일 | 크기 / 줄 높이 | 굵기 | 적용 |
| --- | --- | ---: | --- |
| `Page title` | 24 / 32px | 700 | 페이지 제목, 자간 −2% |
| `KPI` | 32 / 40px | 700 | 대표 금액. 숫자는 같은 자릿수에서 같은 폭을 유지한다. |
| `Section title` | 16 / 24px | 600 | 카드와 표 제목 |
| `Body` | 14 / 24px | 400 | 본문, 표 셀, 탭 |
| `Caption` | 12 / 16px | 500 | 단위, 기준 시각, 열 이름, 달력 손익 |

## 금융 데이터 표시와 동선

- **성과.** 총 평가자산에는 현금과 보유 종목 평가액을 함께 표시한다. 오늘 실현손익은 해당 일자 체결 기준이다. 주간 수익률에는 기간과 ‘실제’를 붙이고, 주초 운용 자산 기준 ‘목표 3.00%’를 따로 표시한다.
- **손익과 거래.** 이익은 빨강과 양수 부호, 손실은 파랑과 음수 부호를 쓴다. 확정 0은 중립색 숫자로 표시한다. 거래 방향은 ‘▲ 매수’와 ‘▼ 매도’를 사용한다. 선택 행에서도 문구와 방향색을 유지한다.
- **표와 검색.** 금액과 수량은 열 안에서 오른쪽 정렬한다. 보유 종목 표에는 가로 구분선을 쓴다. 체결 이력은 한 건에 한 행, 높이 52px이며 첫 열에는 일시, 마지막 한 열에는 체결 금액을 둔다. 주문 출처는 ‘자동’ 또는 ‘직접’으로 표시한다. 검색과 필터를 제공하는 목록은 두 조작을 한 줄에 배치한다.
- **달력.** 선택 날짜는 옅은 바탕과 윤곽선으로 표시한다. 4px 점과 ‘일지 있음’ 범례는 저장한 일지를 뜻한다. 일별 손익에는 부호를, 달력 아래에는 단위를 표시한다. 날짜를 선택하면 해당 날짜의 일지를 열거나 작성한다.

태블릿의 전체 계좌 요약과 계좌별 동작은 [화면 정의서](<화면 정의서.md#ui-002>)를 참고한다. 이전 색상 비교 이력은 [태블릿 3안](https://www.figma.com/design/oQqGd8cJrKcfYA4fZb9FLZ/StockPilot?node-id=25-498)과 [브랜드 후보 5안](https://www.figma.com/design/oQqGd8cJrKcfYA4fZb9FLZ/StockPilot?node-id=29-639)에서 확인할 수 있다.
