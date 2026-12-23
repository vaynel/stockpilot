# StockPilot UI 디자인 가이드

**v1.0 · 2026-11-28 승인 · 데스크톱 라이트 테마**

새 데스크톱 화면은 완성된 운용 대시보드의 색상, 글자, 여백과 상태 표시를 따른다. 기준 프레임은 1440×1192px이며 화면 높이는 콘텐츠에 따라 달라진다. [승인된 Figma 대시보드](https://www.figma.com/design/oQqGd8cJrKcfYA4fZb9FLZ/StockPilot?node-id=38-789)

[Figma 기초 규격](https://www.figma.com/design/oQqGd8cJrKcfYA4fZb9FLZ/StockPilot?node-id=9-86) · [Figma 컴포넌트 라이브러리](https://www.figma.com/design/oQqGd8cJrKcfYA4fZb9FLZ/StockPilot?node-id=9-92) · [오프라인 HTML 보관본](docs/design/StockPilot-Design-Guide-v1.0.html)

라이브러리에는 35개 컴포넌트 패밀리와 59개 상태 견본이 있다. HTML 보관본에서 각 견본과 [KRDS 공식 컴포넌트](https://www.krds.go.kr/html/site/component/component_summary.html) 55종의 대응 관계를 확인할 수 있다.

## 운영 화면의 탭

현재 탭은 굵은 글씨와 2px 밑줄로 표시한다. 각 탭의 조작 영역은 높이 44px, 너비 44px 이상이며 키보드 포커스는 윤곽선으로 표시한다. 주 메뉴와 화면 제목 아래 메뉴는 링크, 같은 리포트의 보기 전환은 버튼으로 구현한다. 두 경우 모두 [공통 탭](frontend/src/workspace/Tabs.tsx)의 스타일을 사용한다. 작은 화면에서 짧은 이름을 표시할 때도 접근성 이름은 전체 이름을 유지한다.

## 화면 골격

- 1440px 화면에서 본문 최대 너비는 1200px, 좌우 여백은 각각 120px다. 흰색 헤더는 화면 전체 너비에 높이 64px로 두고 하단에 1px 구분선을 둔다. 헤더 안쪽은 본문과 같은 축에 맞춘다.
- 왼쪽에는 StockPilot, 중앙에는 대시보드·포트폴리오·매매일지 탭, 오른쪽에는 주 동작 ‘매매 기록 추가’를 둔다. 현재 탭은 2px 밑줄로 표시한다.
- 프레임은 Auto Layout으로 구성한다. 배치는 8px 그리드, 섹션 간격과 카드 안쪽 여백은 24px, 카드 모서리는 12px다. 카드 그림자는 `0 1px 2px rgba(15, 23, 42, 0.04)` 한 겹을 쓴다. 카드 안의 하위 그룹은 여백과 제목으로 나눈다.
- 같은 행의 카드는 바깥쪽 위끝과 아래끝을 맞춘다. 웹에서는 부모 그리드가 가장 긴 카드의 높이를 정하고 나머지 카드가 행 높이를 채운다. Figma에서는 가로 Auto Layout의 짧은 카드 높이를 Fill container로 둔다. 표의 행 높이와 입력칸 높이는 해당 컴포넌트의 규격을 유지한다. 한 열로 쌓으면 좌우 경계와 섹션 간격 24px을 유지하고 각 카드는 내용에 맞춰 늘어난다.
- 대시보드 첫 줄은 384px 카드 세 장에 총 평가자산·오늘 실현손익·주간 수익률 추이를 표시한다. 다음 줄은 보유 종목 688px와 월별 수익 캘린더 488px 사이에 24px를 둔다. 마지막 줄은 최근 체결 표가 본문 전체 너비를 쓴다.

## 로고와 파비콘

로고는 오른쪽 위로 나는 종이비행기다. 2026-12-23에 사용자가 골랐다. 접힌 면을 흰색과 회색으로 나눠 메신저의 보내기 아이콘과 구분한다. 빨강과 파랑은 상승과 하락을 뜻하므로 로고에 쓰지 않는다.

| 쓰는 곳 | 파일 | 기준 |
| --- | --- | --- |
| 헤더 | [Logo.tsx](frontend/src/Logo.tsx) | 28px 마크와 이름 사이 10px. 621px에서 740px 사이, 그리고 조회 전용 계정의 360px 이하 화면에서는 메뉴 자리를 위해 마크만 보인다. |
| 브라우저 탭 | [favicon.svg](frontend/public/favicon.svg), `favicon-32.png` | 16px에서도 읽히게 비행기를 더 크게, 접힌 면을 더 밝게 그린 별도 그림이다. 어두운 탭에서는 바탕과 비행기의 색을 뒤집는다. |
| 휴대폰 홈 화면 | `apple-touch-icon.png`, `icon-512.png` | 기기가 모서리를 자르므로 바탕을 네모로 채우고 그림을 76퍼센트로 줄인다. |

색은 바탕 `#0f172a`, 앞면 `#ffffff`, 접힌 면 `#94a3b8`(탭용 `#a9b7c9`)이다. 모양을 바꾸면 `Logo.tsx`와 `favicon.svg`를 함께 고치고 PNG를 다시 만든다.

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
- **번 돈 먼저.** 한 종목이나 한 매매를 보여주는 화면은 얼마를 벌었는지를 원 단위로 맨 앞에 가장 크게 쓴다. 산 가격, 판 가격, 주가 등락은 그 아래에 둔다. 금액 옆에는 수수료와 세금을 뺀 값인지 적는다.
- **설명 문구.** 표나 숫자를 읽는 법은 본문에 늘 펼쳐 두지 않는다. 제목 옆에 [물음표 버튼](frontend/src/live/HelpTip.tsx)을 두고 누르면 설명을 연다. 주문이 나가는 조건처럼 돈에 영향을 주는 문구는 본문에 남긴다. 화면에서 바로 알 수 있는 사용법은 쓰지 않는다.
- **추이 차트.** 시계열 차트는 visx로 그린다. 가격, 손익, 수익률의 값 눈금은 그래프 왼쪽에 두고 날짜와 시각은 아래에 둔다. 작은 표 안의 스파크라인은 추이만 표시한다.
- **표와 검색.** 금액과 수량은 열 안에서 오른쪽 정렬한다. 보유 종목 표에는 가로 구분선을 쓴다. 체결 이력은 한 건에 한 행, 높이 52px이며 첫 열에는 일시, 마지막 한 열에는 체결 금액을 둔다. 주문 출처는 ‘자동’ 또는 ‘직접’으로 표시한다. 검색과 필터를 제공하는 목록은 두 조작을 한 줄에 배치한다.
- **달력.** 선택 날짜는 옅은 바탕과 윤곽선으로 표시한다. 4px 점과 ‘일지 있음’ 범례는 저장한 일지를 뜻한다. 일별 손익에는 부호를, 달력 아래에는 단위를 표시한다. 날짜를 선택하면 해당 날짜의 일지를 열거나 작성한다.

태블릿의 전체 계좌 요약과 계좌별 동작은 [화면 정의서](<화면 정의서.md#ui-002>)를 참고한다. 이전 색상 비교 이력은 [태블릿 3안](https://www.figma.com/design/oQqGd8cJrKcfYA4fZb9FLZ/StockPilot?node-id=25-498)과 [브랜드 후보 5안](https://www.figma.com/design/oQqGd8cJrKcfYA4fZb9FLZ/StockPilot?node-id=29-639)에서 확인할 수 있다.

### 데스크톱 공통 검색바

포트폴리오와 주문·체결 이력은 같은 검색바를 사용한다. 40px 높이의 입력칸 위에 검색 대상 레이블을 유지하고, 왼쪽에 돋보기, 오른쪽에 검색어 지우기를 둔다. 빈 입력·포커스·입력 중·적용 상태를 제공한다. 화면마다 레이블과 안내 문구를 바꿀 수 있다. 검색어를 지워도 선택한 계좌와 주문 출처는 유지한다. [Figma 검색바 견본](https://www.figma.com/design/oQqGd8cJrKcfYA4fZb9FLZ/StockPilot?node-id=47-606) · [HTML 검색바 견본](docs/design/StockPilot-Design-Guide-v1.0.html#c-search)

## 태블릿·컴포넌트 설계 참고 자료

아래에는 v0.7까지 작성한 태블릿 견본과 컴포넌트 동작을 보존한다. 데스크톱의 색상·서체·배치는 위 v1.0을 적용한다.

<details>
<summary>이전 시안 및 컴포넌트 카탈로그 보기</summary>

**v0.7 · 라이트 테마 디자인 가이드 초안**  
브랜드 색상은 검토 중이다. [신규 가이드 5안](https://www.figma.com/design/oQqGd8cJrKcfYA4fZb9FLZ/StockPilot?node-id=29-639) · [이전 태블릿 대시보드 3안](https://www.figma.com/design/oQqGd8cJrKcfYA4fZb9FLZ/StockPilot?node-id=25-498)

[전체 부품을 그림으로 보기](wireframes/spec-index.svg) · [공통 스케일](wireframes/spec-scale.svg) · [화면 조립 예시](wireframes/component-library.svg#assembly)

**입력과 동작**  
[버튼](wireframes/spec-button.svg) · [입력 필드](wireframes/spec-form-field.svg) · [검색 바](wireframes/spec-search-bar.svg) · [단일 선택 그룹](wireframes/spec-choice-group.svg) · [펼침 목록](wireframes/spec-select-field.svg) · [기간 선택](wireframes/spec-date-range.svg) · [스위치](wireframes/spec-switch-field.svg)

**화면 골격과 조회 결과**  
[화면 골격](wireframes/spec-page.svg) · [필터 바](wireframes/spec-filter-bar.svg) · [결과 제목](wireframes/spec-result-header.svg) · [데이터 그리드](wireframes/spec-data-grid.svg) · [매매 금액](wireframes/spec-trade-amount.svg) · [상태 레이블](wireframes/spec-status-label.svg) · [페이지 이동](wireframes/spec-pagination.svg) · [조회 상태](wireframes/spec-query-state.svg) · [상세 패널](wireframes/spec-detail-panel.svg)

**차트·리포트·운용**  
[스파크라인](wireframes/spec-sparkline.svg) · [가격·체결 차트](wireframes/spec-price-chart.svg) · [지표 카드](wireframes/spec-metric-card.svg) · [손익 달력](wireframes/spec-pnl-calendar.svg) · [리포트 문단](wireframes/spec-report-section.svg) · [설정 폼](wireframes/spec-settings-form.svg)

## 신규 브랜드 후보와 공통 규칙

다섯 후보는 공통 컴포넌트 원본 하나에서 만든 인스턴스다. 비교할 때는 같은 주간 손익, 같은 날짜, 같은 체결 행을 본다. 초록색은 브랜드 후보에서 제외했다. 최종 색상과 다른 화면 적용은 사용자 승인 후 결정한다.

| 후보 | 헤더 바탕 | 주 버튼·선택 윤곽 | 선택 탭·행 바탕 | 주 버튼 글자 대비 | 선택 행의 매도 글자 대비 |
| --- | --- | --- | --- | ---: | ---: |
| [에스프레소 × 황동](https://www.figma.com/design/oQqGd8cJrKcfYA4fZb9FLZ/StockPilot?node-id=31-610) | #513A31 | #795514 | #F4EDDC | 6.73:1 | 5.72:1 |
| [파우더 블루 × 로즈우드](https://www.figma.com/design/oQqGd8cJrKcfYA4fZb9FLZ/StockPilot?node-id=31-670) | #C3E1EF | #794451 | #F5ECEF | 7.61:1 | 5.77:1 |
| [테라코타](https://www.figma.com/design/oQqGd8cJrKcfYA4fZb9FLZ/StockPilot?node-id=31-743) | #984823 | #984823 | #FAEEE8 | 6.39:1 | 5.87:1 |
| [세룰리안](https://www.figma.com/design/oQqGd8cJrKcfYA4fZb9FLZ/StockPilot?node-id=31-803) | #00678B | #00678B | #E8F3F8 | 6.34:1 | 5.92:1 |
| [라즈베리](https://www.figma.com/design/oQqGd8cJrKcfYA4fZb9FLZ/StockPilot?node-id=31-863) | #A12562 | #A12562 | #F8EBF2 | 7.10:1 | 5.77:1 |

파우더 블루 헤더에는 진한 글자(#1B2023), 나머지 헤더와 모든 주 버튼에는 흰 글자를 쓴다. 위 대비는 Figma 견본의 전경과 배경에서 읽은 sRGB 값의 상대 휘도로 계산했다.

### 색상과 배치

- **토큰.** 신규 원색은 Figma의 `SP Guide 05 / Core Colors`에 둔다. `SP Guide 05 / Color System`에서 후보별로 `Surface/Header`, `Action/Primary`, `Surface/Selected`, `Text/Selected`, `Border/Selected`를 원색에 연결한다. 컴포넌트는 용도별 변수에 바인딩한다. 본문, 배경, 손익·거래 색은 기존 공통 변수를 쓴다.
- **면적.** 라이트 테마에서는 중립 바탕 약 60%, 카드와 보조 영역 약 30%, 브랜드 강조 10% 이내를 초안의 배치 기준으로 삼는다. 버튼과 선택 표시가 손익 숫자보다 먼저 읽히면 강조 면적을 줄인다.
- **글자.** 기본 본문은 Noto Sans KR 14px, 줄 높이 24px다. 대표 금액은 Inter Semi Bold 36px, 줄 높이 44px를 쓴다. 표에서는 일시를 첫 열에 한 줄로 두고 금액은 한 열에 오른쪽 정렬한다.
- **간격과 조작.** 기존 `SP2 · Dimensions`의 4px 배수 간격과 Auto Layout을 쓴다. 인접 조작은 8px, 영역 안쪽은 16·24px, 태블릿 본문 바깥은 32px가 기준이다. 태블릿 조작 높이는 48px, 키보드 초점은 2px 외곽선으로 표시한다. 카드 경계는 1px 선이나 배경 명도 차이로 구분한다. 네온 그라데이션, 장식용 그림자, 이모지 아이콘은 사용하지 않는다.

### 컴포넌트 검토 기준

| 견본 | 확인할 동작과 표시 |
| --- | --- |
| 주간 성과 | 주간 누적 손익을 가장 크게 표시한다. 실제 수익률·목표 수익률·남은 금액에 각각 레이블을 붙인다. 예시는 주초 운용 자산 3,015,000원, 실제 손익 +15,000원(+0.50%), 목표 3.00%, 목표까지 75,450원이다. |
| 손익 달력 | 26일의 선택 윤곽, 일지 점, +12,000원을 함께 읽을 수 있어야 한다. 점에는 ‘● 일지 있음’ 범례를 둔다. 날짜를 누르면 그날 일지가 열린다. 손실은 파란 음수, 이익은 빨간 양수, 확정 0원은 중립색으로 표시한다. |
| 체결 이력 | 한 건에 한 행을 쓴다. 선택 배경 위에서도 ‘▼ 매도’와 ‘▲ 매수’를 색·기호·문구로 읽을 수 있어야 한다. 금액은 양쪽 방향 모두 같은 열에 둔다. 전체 이력의 검색과 필터는 한 줄을 유지한다. |
| 버튼·탭 | 후보 하나의 동작색으로 주 버튼을 채우고 선택 탭에는 같은 계열의 옅은 바탕과 진한 글자를 쓴다. 선택 여부와 키보드 초점은 각자 구분되는 형태로 표시한다. |

## 이전 라이트 테마 색상 검토 기록

2026-11-28 · 초기 색상 실험 기록. 이 절의 녹색 주 동작은 현재 브랜드 후보에서 제외했다. [이전 Figma 색상 검토판](https://www.figma.com/design/oQqGd8cJrKcfYA4fZb9FLZ/StockPilot?node-id=5-191) · [검토 이미지](wireframes/figma-color-review.png)

UI Color Palette의 공식 엔진 1.12.2로 5개 색상군을 각각 OKLCH 명도 7단계로 생성했다. 흰색을 포함한 원색 36개를 Figma Variables에 등록하고, 용도별 변수 21개를 원색에 연결했다. 주 동작 견본은 파일에 연결된 Figma Simple Design System의 Button 인스턴스다. [엔진 소스](https://github.com/a-ng-d/engine-ui-color-palette)

| 용도 | 글자색 | 배경색 | 명암비 |
| --- | --- | --- | ---: |
| 본문 | #1B2023 | #FFFFFF | 16.44:1 |
| 보조 문구 | #575F63 | #F7F9FA | 6.17:1 |
| 주 동작 버튼 | #FFFFFF | #005244 | 9.17:1 |
| 선택한 탭 | #005244 | #E1EFEB | 7.75:1 |
| 매수 | #A12E39 | #FFF2F1 | 6.48:1 |
| 매도 | #395AA0 | #F1F9FF | 6.28:1 |
| 검토 필요 | #663900 | #F4E9DE | 8.17:1 |
| 주문 실패 | #811022 | #FEE4E3 | 8.58:1 |

체결 위치는 매수 ▲, 매도 ▼와 방향 이름을 함께 표시한다. 손익에는 원화 단위와 부호를 쓴다. 포커스 링은 흰 바탕에서 6.25:1, 입력 테두리는 화면 바탕에서 6.17:1이다.

### 주문 이력과 설정에서의 사용

[색상 사용 규칙 · Figma](https://www.figma.com/design/oQqGd8cJrKcfYA4fZb9FLZ/StockPilot?node-id=8-18) · [검토 이미지](wireframes/figma-color-patterns.png)

| 대상 | 공식 참고 예시 | StockPilot 적용 |
| --- | --- | --- |
| 데이터 그리드 | [IBM Carbon의 행 상태별 색상 명세](https://carbondesignsystem.com/components/data-table/style/) | 선택은 옅은 배경과 왼쪽 표시선, 키보드 초점은 2px 외곽선으로 표시한다. 거래 방향은 별도 열에 둔다. |
| 주요 동작 | [Figma Simple Design System](https://github.com/figma/sds) | 같은 저장 버튼에서 기본·호버·비활성 변형을 나란히 비교한다. |
| 거래 방향과 오류 | [Adobe Spectrum의 색상 사용 원칙](https://spectrum.adobe.com/page/color-system/) | 매수 금액과 오류가 같은 계열 색을 쓰므로 ‘▲ 매수’와 ‘× 주문 실패’처럼 기호와 구체적인 문구를 함께 표시한다. |

## 버튼

**긍정 동작은 오른쪽에 둔다 (2026-11-30).** 추가, 조회, 생성, 저장, 실행처럼 일을 진행시키는 버튼은 그 줄의 오른쪽 끝에 둔다. 목록에 더하는 버튼은 목록 제목 줄의 오른쪽 끝, 검색 바의 조회는 조건 칸들의 오른쪽 끝, 폼과 대화상자의 실행 버튼은 아래 줄의 오른쪽 끝이다. 취소는 실행 버튼의 왼쪽에 둔다. 삭제와 전체 정지 같은 위험한 동작과 행마다 있는 아이콘 동작은 이 규칙의 대상이 아니다. 조건이 하나뿐인 목록도 레이블을 위에 둔 검색 바와 조회 버튼을 쓴다.

| 규격 | 사용 기준 |
| --- | --- |
| 용도 | 주 동작 ‘저장’은 채움, 보조 동작 ‘취소’는 외곽선, ‘초기화’는 텍스트 버튼을 쓸 수 있다. 레이블은 동사로 쓴다. |
| 크기 | 데스크톱 소형 32px·중형 40px, 태블릿 기본 48px. 좌우 최소 여백은 각각 12·16·20px이다. 긴 레이블은 폭을 늘린다. |
| 상태 | 기본, 포인터 올림, 누름, 키보드 초점, 처리 중, 비활성을 각각 표시한다. 초점선 두께 2px, 바깥 간격 2px, 모서리 4px. |
| 동작 | Enter·Space로 실행한다. 처리 중에는 원래 폭과 초점을 유지하고 ‘저장 중…’을 알린다. 같은 요청을 연속 전송하지 않는다. |

## 검색 바

레이블, 돋보기, 입력값, 지우기 순으로 구성한다. 높이는 48px이며 기본·입력 중·조건 적용 상태를 따로 확인할 수 있다. 지우기는 검색어만 비우고 입력에 초점을 돌린다. [검색 바 단독 견본](wireframes/spec-search-bar.svg)

## 필터 바

계좌·기간처럼 선택지가 많은 필드는 현재 값을 항상 표시한다. 짧은 테마 목록은 선택 버튼을 나열한다. 조건을 바꾼 상태에서 초기화를 누르면 화면의 기본값을 복원한다. [필터 바 단독 견본](wireframes/spec-filter-bar.svg)

## 스케일

| 항목 | StockPilot 초안 |
| --- | --- |
| 간격 | 4px 세부 간격, 8px 인접 조작, 12px 소형 버튼 안쪽, 16px 필터 그룹 간격, 24px 영역 안쪽, 32px 태블릿 본문 여백, 48px 큰 영역 사이. |
| 글자 | 보조 12px, 레이블·입력 14px, 영역 제목 20px, 화면 제목 28px. 시스템 글꼴을 사용한다. |
| 높이 | 버튼은 32·40·48px. 태블릿 조작은 48px를 기본으로 한다. |
| 매매 표기 | 매수는 빨강과 ‘매수’, 매도는 파랑과 ‘매도’를 함께 쓴다. 금액은 단위를 통일해 오른쪽 정렬한다. |

실제 길이와 글자 크기를 같은 배율로 대조할 수 있다. [스케일 견본](wireframes/spec-scale.svg)

공통 수치를 정한 뒤 컴포넌트별 용도·크기·상태에 연결하는 문서 구조는 GitHub의 스킬을 참고했다. 위 수치는 StockPilot의 설계값이다. [Design System Starter 원문](https://github.com/softaworks/agent-toolkit/blob/3027f20f3181758385a1bb8c022d4041dfb4de84/skills/design-system-starter/SKILL.md)

## 컴포넌트 카탈로그

표의 이름은 구현 시 공유할 부품명이다. 화면이 조회 조건과 서버 상태를 소유한다. 입력 부품은 현재 값과 변경 함수를 받고, 표시 부품은 화면이 넘긴 결과를 그린다.

### 입력과 동작

| 컴포넌트 | 입력과 동작 | 형태와 상태 |
| --- | --- | --- |
| [버튼](wireframes/spec-button.svg) · `Button` | 글자, 용도, `onClick`, `pending`, `disabled` | 저장은 채움, 보조 동작은 외곽선. 처리 중에는 진행 문구를 표시하고 중복 실행을 막는다. |
| [입력 필드](wireframes/spec-form-field.svg) · `FormField` | 레이블, 입력 부품, 단위, 도움말, 오류 | 입력과 레이블·오류를 ID로 연결한다. 숫자(원·%), 텍스트, 비밀번호, 여러 줄 입력을 같은 레이아웃에 끼운다. 비밀값은 가려 표시한다. |
| [검색 바](wireframes/spec-search-bar.svg) · `SearchField` | `label`, `value`, `onChange`, `onClear` | 돋보기, 입력값, 지우기. 한글 입력과 초기화 기준은 아래 검색 규칙을 따른다. |
| [단일 선택 그룹](wireframes/spec-choice-group.svg) · `ChoiceGroup` | 레이블, 선택값, 값·이름·개수가 있는 선택지, `onChange` | 짧은 단일 선택. 선택값 하나를 채워 표시한다. 폭이 좁으면 같은 값의 `SelectField`로 전환한다. |
| [펼침 목록](wireframes/spec-select-field.svg) · `SelectField` | 레이블, 선택값, 선택지, `onChange` | 닫힘·열림·선택·비활성. 계좌·종목처럼 대상이 많으면 목록 안에서 찾는다. |
| [기간 선택](wireframes/spec-date-range.svg) · `DateRangeField` | 시작일, 종료일, `onApply` | 시작일 선택, 종료일 선택, 확정. 불가능한 날짜 범위는 이유를 표시한다. |
| [스위치](wireframes/spec-switch-field.svg) · `SwitchField` | 레이블, 켜짐 값, `onChange` | 설정값을 ‘사용 중’ 또는 ‘꺼짐’으로 함께 표시한다. 저장 실패 시 마지막 저장값과 오류를 보여준다. |

### 화면 골격과 조회 결과

| 컴포넌트 | 받는 값 또는 하위 부품 | 조립 규칙 |
| --- | --- | --- |
| [화면 골격](wireframes/spec-page.svg) · `Page` | 제목, 메뉴 경로, 본문, 선택적 상단 동작 | 페이지당 화면 제목 하나. 태블릿과 PC에서 동일한 본문을 사용한다. |
| [필터 바](wireframes/spec-filter-bar.svg) · `FilterBar` | 첫 칸에 `search` 또는 대상 선택, `filters`에 조건 부품, 필요 시 `onReset` | 왼쪽부터 조립한다. UI-013의 한 줄 검색 바는 폭이 부족하면 가로로 스크롤한다. 등록·저장은 본문 폼에 둔다. |
| [결과 제목](wireframes/spec-result-header.svg) · `ResultHeader` | 결과명, 건수, 선택적 기준 시각 | 표 바로 위. 조회 중에는 아직 확정되지 않은 건수를 0으로 표시하지 않는다. |
| [데이터 그리드](wireframes/spec-data-grid.svg) · `DataGrid` | 열 정의, 행, 행 식별자, 선택적 그룹·정렬·상세 열기 | 한 레코드는 한 줄, 한 셀은 한 값이다. 날짜와 시간을 첫 열 한 줄에 표시한다. 너비가 부족하면 표를 가로로 스크롤한다. 상세 행은 키보드로도 연다. |
| [매매 금액](wireframes/spec-trade-amount.svg) · `TradeAmount` | 매매 방향, 금액, 통화 | 데이터 그리드의 금액 셀. 미체결 사건은 금액 미발생을 표시하고 실제 0원과 구분한다. |
| [상태 레이블](wireframes/spec-status-label.svg) · `StatusLabel` | 상태 코드, 표시 문구 | 주문 상태·검증 판정을 텍스트로 표시한다. 판정 대기, 미검증, 실패를 각각 구분한다. |
| [페이지 이동](wireframes/spec-pagination.svg) / `Pagination` | 현재 페이지 또는 다음 커서, 다음 자료 유무, 이동 함수 | 페이지를 아는 목록은 이전, 번호, 다음 버튼을 가로로 둔다. 현재 번호를 강조하고 좁은 화면에서는 번호 줄을 좌우로 민다. 다음 커서만 알 때는 ‘더 보기’를 제공한다. 조건 변경 시 첫 결과로 이동한다. |
| [조회 상태](wireframes/spec-query-state.svg) · `QueryState` | 조회 상태, 결과 부품, 빈 결과 안내, 초기화·재시도 동작 | 로딩·정상·0건·오류 중 한 상태를 표시한다. 재시도는 같은 조건으로 요청한다. |
| [상세 패널](wireframes/spec-detail-panel.svg) · `DetailPanel` | 제목, 선택 ID, 상세 본문, 돌아가기 동작 | 넓은 화면은 목록 옆, 태블릿은 본문 전체에 표시한다. 닫으면 선택 행으로 초점을 돌린다. |

### 차트·리포트·운용 화면

| 컴포넌트 | 입력과 표시 규칙 | 사용 예시 |
| --- | --- | --- |
| [스파크라인](wireframes/spec-sparkline.svg) · `Sparkline` | 날짜별 값, 공통 기간·눈금, 설명. 빈 구간은 선을 끊고 첫날 값이 없으면 ‘자료 부족’을 표시한다. | [관심종목 표의 추이 셀](wireframes/watchlist.svg) |
| [가격·체결 차트](wireframes/spec-price-chart.svg) · `PriceChart` | 시각·가격 시계열, 선택적 체결 표식, 단위와 범례. 실전·재생은 채움으로, 매수·매도는 삼각형 방향으로 구분한다. 정확한 값은 인접한 표에서도 읽는다. | [회차 재생](wireframes/replay-result.svg) |
| [지표 카드](wireframes/spec-metric-card.svg) · `MetricCard` | 지표명, 값, 단위, 비교 기준, 선택적 추이. 손익률에는 산정 기간을 붙인다. | [홈 자산과 주간 성과](wireframes/portfolio.svg) |
| [손익 달력](wireframes/spec-pnl-calendar.svg) · `PnLCalendar` | 월, 날짜별 손익·일지 유무, 선택일, 날짜 선택 함수. 0원과 자료 없음은 다르게 표시한다. | [손익 달력](wireframes/portfolio.svg) |
| [리포트 문단](wireframes/spec-report-section.svg) · `ReportSection` | 모든 리포트에 공통으로 쓰는 AI 작성 본문, 제목, 기준 시각, 근거 참조, 선택적 평가 상태. 자료가 빠졌으면 관련 문단에 표시한다. | [AI 리포트](wireframes/market.svg) |
| [설정 폼](wireframes/spec-settings-form.svg) · `SettingsForm` | 대상 계좌, 입력 부품, 저장 가능한 변경값, 저장 함수. 저장 중·성공·오류를 표시하고 오류 시 입력을 보존한다. | [계좌 설정](wireframes/account-settings.svg) |

## 화면 조립 예시

[화면 조립 비교](wireframes/component-library.svg#assembly) · [목록·상태 견본](wireframes/component-library.svg#data) · [차트·리포트 견본](wireframes/component-library.svg#analysis)

| 화면 | 위에서 아래로 조립 | 화면이 결정할 값 |
| --- | --- | --- |
| UI-012 관심종목 | Page → FilterBar(SearchField, ChoiceGroup) → ResultHeader → QueryState(DataGrid) | 테마별 그룹, 20거래일 Sparkline 열, 등락률 열. 추가 폼은 결과 아래에 둔다. |
| UI-013 주문·체결 이력 | Page → FilterBar(SearchField, SelectField, DateRangeField, SelectField) → ResultHeader → QueryState(DataGrid, Pagination) | 계좌·기간·출처와 주문 행 ID. 상태 열에 StatusLabel을 넣고 행 선택 시 UI-014를 연다. |
| UI-011 종목·시장 분석 | Page → FilterBar(종목과 기준 시각 선택) → QueryState(ReportSection 목록) | 최초 전망, 근거 링크, 사후 평가를 받은 순서와 기준에 맞춰 배치한다. |
| UI-010 회차 재생 | Page → 검증 요약 → PriceChart → DataGrid | 같은 체결 자료를 차트와 표에 전달한다. 시세·모의 체결의 누락 상태를 표시한다. |
| UI-002 홈 | Page → MetricCard 두 칸 → 진행 중인 전략 → PnLCalendar | 달력에서 선택한 날짜를 UI-026 일지 화면으로 넘긴다. |
| UI-021 계좌 설정 | Page → SelectField → SettingsForm(FormField, SwitchField, Button) | 선택 계좌의 운용 여부·금액·비율, 변경한 값, 저장 결과를 관리한다. |

두 목록 화면은 같은 검색 칸과 조회 상태 부품을 사용한다. 다음은 관심종목 화면 상단을 조립하는 JSX 설계 예시다. 주문 이력에서는 같은 `FilterBar`의 `filters` 자리에 계좌·기간·출처 입력을 넣는다.

```jsx
<FilterBar
  search={<SearchField label="종목 검색" value={query} onChange={setQuery} onClear={clearQuery} />}
  filters={<ChoiceGroup label="테마" value={theme} options={themes} onChange={setTheme} />}
  onReset={resetWatchlistFilters}
/>
```

새 화면의 정의서에는 사용하는 부품, 전달할 데이터, 사용자 동작, 조회 실패나 누락 시 표시를 기록한다. 새 모양이나 동작을 여러 화면에서 공유하면 카탈로그에 해당 변형과 실제 사용 화면을 함께 추가한다.


조회 화면에서는 제목 바로 아래에서 대상을 찾고, 그 오른쪽에서 결과 범위를 좁힌다. 같은 종목을 찾을 때 관심종목과 주문 이력 모두 첫 입력칸을 사용한다. [관심종목 예시](wireframes/watchlist.svg) · [주문·체결 이력 예시](wireframes/orders.svg)

## 상단 배치

| 위에서부터 | 배치와 동작 |
| --- | --- |
| 화면 제목 | 메뉴의 화면명을 왼쪽에 둔다. 제목 아래에 조회 조건을 모은다. |
| 검색 | 왼쪽 첫 칸에 ‘종목 검색’처럼 대상을 밝힌 레이블을 둔다. 입력칸에는 돋보기와 ‘종목명 또는 코드’를 표시한다. 관심종목에서는 내 목록 안에서 찾는다. |
| 필터 | 검색 오른쪽에 조회 범위를 결정하는 조건부터 둔다. 주문 이력은 검색·계좌·시작일·종료일·주문 출처를 한 줄로 배치하고 좁은 폭에서는 가로로 스크롤한다. |
| 결과 | 조건 아래에 목록명과 결과 건수를 둔다. 종가나 보고서의 기준 시각은 해당 결과 옆에 표시한다. 항목을 추가하거나 저장하는 입력은 조회 영역 밖에 둔다. |

## 조건에 맞는 조작 방식

| 조건 | 표시 | 적용 시점 |
| --- | --- | --- |
| 문자열 검색 | 항상 보이는 레이블, 돋보기, 입력칸. 입력값이 있으면 ‘검색어 지우기’를 제공한다. | 한글 조합이 끝난 뒤 목록을 갱신한다. Enter로도 적용한다. 지우면 다른 필터는 유지한다. |
| 짧은 단일 선택 | 자주 바꾸는 값이 한 줄에 들어가면 선택 버튼을 나열한다. 선택한 값은 채움과 굵은 글자로 표시하고 보조기술에도 선택 상태를 전달한다. | 하나를 누르면 즉시 적용한다. 테마 필터의 ‘전체’는 모든 테마를 뜻한다. |
| 긴 목록·날짜 | 계좌처럼 선택지가 늘어나는 값은 펼침 목록을 쓴다. 기간은 시작일과 종료일을 함께 선택한다. | 단일 값은 선택과 함께, 기간은 두 날짜를 확정할 때 적용한다. |
| 분석 대상 선택 | AI 리포트처럼 한 건을 여는 화면은 첫 칸에 ‘분석 종목’, 다음 칸에 ‘자료 기준 시각’을 둔다. | 선택한 종목과 시각의 리포트를 연다. |

검색어와 필터는 모두 충족해야 한다. 조건이 바뀌면 첫 페이지부터 조회한다. 검색·필터 영역의 ‘초기화’는 검색어와 사용자 변경 필터를 지우고 화면의 기본 기간·진입 계좌로 복원한다. 결과가 0건이면 입력을 유지하고 ‘조회 조건에 맞는 결과가 없습니다’와 ‘초기화’를 표시한다. 조회 실패 시에는 조건을 유지하고 ‘다시 시도’를 제공한다. 상세에서 돌아오면 조건·페이지·스크롤 위치를 복원한다.

## 화면 크기와 접근성

- 768px 태블릿 시안은 좌우 여백 32px, 조작 높이 48px, 모서리 4px를 쓴다. 레이블과 입력은 왼쪽을 맞추고 같은 줄의 입력은 아래쪽을 맞춘다. 선택 버튼 사이는 8px, 서로 다른 조건 그룹 사이는 16px를 둔다.
- 제목은 28px, 결과 제목은 20px, 레이블·입력값은 14px를 기본으로 한다. 본문과 조작부에는 같은 시스템 글꼴을 쓴다.
- 좁은 화면에서는 화면별 배치 기준을 따른다. UI-013은 한 줄 검색 바를 유지한다. 선택 버튼이 한 줄을 넘으면 동일한 레이블의 펼침 목록으로 바꾼다. 넓은 화면에서도 읽는 순서는 같다.
- 키보드 초점은 검색 → 필터 → 결과 순으로 이동한다. 레이블은 입력 후에도 남긴다. 입력 지우기와 초기화는 각각 이름을 제공하고 결과 건수 변경을 보조기술에 알린다.

## 화면별 적용

| 화면 | 첫 칸 | 이어지는 조건 | 시안 상태 |
| --- | --- | --- | --- |
| UI-012 관심종목 | 종목 검색 | 테마 | [상단 배치 반영](wireframes/watchlist.svg) |
| UI-013 주문·체결 이력 | 종목 검색 | 계좌, 기간, 주문 출처 | [상단 배치 반영](wireframes/orders.svg) |
| UI-011 AI 종목·시장 리포트 | 분석 종목 | 자료 기준 시각 | [대상 선택형 예시](wireframes/market.svg) |
| UI-008 실행 이력 | 전략명·종목·주문번호 검색 | 계좌, 기간, 실행 여부, 사건, 출처 | 다음 개정에서 검색과 필터 순서 적용 |

</details>
