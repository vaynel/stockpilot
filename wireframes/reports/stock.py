"""Builds the example stock report page. Every figure is made up."""
import math, random
random.seed(7)
INK, SUB, MUTE, LINE, UP, DOWN = "#16181d", "#5b6270", "#8b92a0", "#e6e8ec", "#d43d3d", "#2f6fd0"

# 60 closes through fixed anchors, so the text and the chart agree.
anchors = {0: 67980, 12: 70400, 22: 68300, 39: 66460, 47: 67900, 54: 69380, 58: 71800, 59: 74100}
ks = sorted(anchors)
close = []
for i in range(60):
    a = max(k for k in ks if k <= i); b = min(k for k in ks if k >= i)
    v = anchors[a] if a == b else anchors[a] + (anchors[b] - anchors[a]) * (i - a) / (b - a)
    close.append(v if i in anchors else v + random.uniform(-450, 450))
vol = [random.uniform(0.7, 1.3) for _ in range(60)]; vol[59] = 2.1; vol[58] = 1.6; vol[12] = 1.7
def ma(n): return [sum(close[max(0, i - n + 1):i + 1]) / len(close[max(0, i - n + 1):i + 1]) for i in range(60)]

def scale(vals, lo, hi, top, bottom): return [bottom - (v - lo) / (hi - lo) * (bottom - top) for v in vals]
def path(xs, ys): return " ".join(f"{x:.1f},{y:.1f}" for x, y in zip(xs, ys))
W = 680
xs = [40 + i * (W - 160) / 59 for i in range(60)]

def price_chart(marks=(), trades=()):
    lo, hi = 65000, 76000
    y = scale(close, lo, hi, 14, 150); y20 = scale(ma(20), lo, hi, 14, 150); y5 = scale(ma(5), lo, hi, 14, 150)
    yh = scale([75200], lo, hi, 14, 150)[0]
    s = f'<svg viewBox="0 0 {W} 215" width="100%">'
    for g in (66000, 69000, 72000, 75000):
        gy = scale([g], lo, hi, 14, 150)[0]
        s += f'<line x1="40" x2="{W-112}" y1="{gy:.1f}" y2="{gy:.1f}" stroke="{LINE}"/><text x="34" y="{gy+3:.1f}" font-size="10" fill="{MUTE}" text-anchor="end">{g//1000}천</text>'
    s += f'<line x1="40" x2="{W-112}" y1="{yh:.1f}" y2="{yh:.1f}" stroke="{INK}" stroke-dasharray="4 3"/><text x="{W-108}" y="{yh+3:.1f}" font-size="10" fill="{INK}">120일 고가 75,200</text>'
    s += f'<polyline points="{path(xs,y20)}" fill="none" stroke="{MUTE}" stroke-width="1.2"/><polyline points="{path(xs,y5)}" fill="none" stroke="#c9cdd4" stroke-width="1.2"/>'
    s += f'<polyline points="{path(xs,y)}" fill="none" stroke="{INK}" stroke-width="2"/><circle cx="{xs[59]:.1f}" cy="{y[59]:.1f}" r="3.5" fill="{UP}"/><text x="{xs[59]+7:.1f}" y="{y[59]+13:.1f}" font-size="11" font-weight="700" fill="{UP}">74,100</text>'
    s += f'<text x="{xs[30]:.1f}" y="{y20[30]+14:.1f}" font-size="10" fill="{MUTE}">20일선</text>'
    for i, label in marks:
        s += f'<line x1="{xs[i]:.1f}" x2="{xs[i]:.1f}" y1="{y[i]-6:.1f}" y2="{y[i]-26:.1f}" stroke="{SUB}"/><circle cx="{xs[i]:.1f}" cy="{y[i]:.1f}" r="3" fill="#fff" stroke="{INK}" stroke-width="1.5"/><text x="{xs[i]-6:.1f}" y="{y[i]-22:.1f}" font-size="10" fill="{INK}" text-anchor="end">{label}</text>'
    for i, side, label in trades:
        c = UP if side == "buy" else DOWN; d = 9 if side == "buy" else -9
        tri = f"{xs[i]:.1f},{y[i]+d*0.6:.1f} {xs[i]-5:.1f},{y[i]+d*1.7:.1f} {xs[i]+5:.1f},{y[i]+d*1.7:.1f}"
        s += f'<polygon points="{tri}" fill="{c}"/><text x="{xs[i]:.1f}" y="{y[i]+d*2.2+(9 if side=="buy" else 0):.1f}" font-size="10" fill="{c}" text-anchor="middle">{label}</text>'
    for i in range(60):
        h = vol[i] * 18
        s += f'<rect x="{xs[i]-3:.1f}" y="{205-h:.1f}" width="6" height="{h:.1f}" fill="{UP if i==59 else "#c9cdd4"}"/>'
    s += f'<text x="34" y="200" font-size="10" fill="{MUTE}" text-anchor="end">거래량</text>'
    for i, label in ((0, "9/7"), (20, "10/7"), (40, "11/4"), (59, "12/1")):
        s += f'<text x="{xs[i]:.1f}" y="214" font-size="10" fill="{MUTE}" text-anchor="middle">{label}</text>'
    return s + "</svg>"

def index_chart():
    stock = [c / close[0] * 100 for c in close]
    kospi = [100 + 4.6 * i / 59 + 0.8 * math.sin(i / 6) * (1 - i / 59) for i in range(60)]
    theme = [100 + 7.2 * i / 59 + 1.0 * math.sin(i / 7) * (1 - i / 59) for i in range(60)]
    lo, hi = 95, 112
    s = f'<svg viewBox="0 0 {W} 170" width="100%">'
    for g in (100, 105, 110):
        gy = scale([g], lo, hi, 10, 150)[0]
        s += f'<line x1="40" x2="{W-112}" y1="{gy:.1f}" y2="{gy:.1f}" stroke="{LINE if g!=100 else MUTE}"/><text x="34" y="{gy+3:.1f}" font-size="10" fill="{MUTE}" text-anchor="end">{g}</text>'
    for vals, color, width, label, dy in ((kospi, MUTE, 1.5, "코스피 104.6", 8), (theme, "#b9792a", 1.5, "반도체 테마 107.2", 10), (stock, INK, 2.2, "가나전자 109.0", -4)):
        y = scale(vals, lo, hi, 10, 150)
        s += f'<polyline points="{path(xs,y)}" fill="none" stroke="{color}" stroke-width="{width}"/><text x="{xs[59]+8:.1f}" y="{y[59]+dy:.1f}" font-size="11" font-weight="600" fill="{color}">{label}</text>'
    s += f'<text x="40" y="166" font-size="10" fill="{MUTE}">9월 7일을 100으로 맞춤</text>'
    return s + "</svg>"

def supply_chart():
    foreign = [random.uniform(-25, 20) for _ in range(14)] + [22, 31, 18, 44, 39, 50]
    inst = [random.uniform(-15, 18) for _ in range(14)] + [-6, -12, 4, -9, -14, -10]
    s = f'<svg viewBox="0 0 {W} 150" width="100%">'
    for row, (vals, name) in enumerate(((foreign, "외국인"), (inst, "기관"))):
        mid = 38 + row * 62
        s += f'<line x1="70" x2="{W-20}" y1="{mid}" y2="{mid}" stroke="{LINE}"/><text x="0" y="{mid+4}" font-size="11" fill="{SUB}">{name}</text>'
        for i, v in enumerate(vals):
            x = 78 + i * (W - 110) / 20; h = abs(v) * 0.55
            s += f'<rect x="{x:.1f}" y="{mid-h if v>0 else mid:.1f}" width="20" height="{h:.1f}" rx="2" fill="{UP if v>0 else DOWN}" opacity="{1 if i>=14 else .45}"/>'
    s += f'<text x="{78+14*(W-110)/20:.1f}" y="10" font-size="10" fill="{INK}">외국인 6일 연속 순매수</text><text x="70" y="146" font-size="10" fill="{MUTE}">최근 20거래일, 단위 억 원. 진한 막대가 최근 6일</text>'
    return s + "</svg>"

def finance_chart():
    rev, op = [3.42, 3.68, 3.99], [0.26, 0.31, 0.363]
    s = f'<svg viewBox="0 0 {W} 150" width="100%">'
    for i, year in enumerate(("2023", "2024", "2025")):
        x = 120 + i * 180
        hr, ho = rev[i] * 28, op[i] * 28 * 6
        s += f'<rect x="{x}" y="{125-hr:.1f}" width="46" height="{hr:.1f}" rx="3" fill="{INK}" opacity="{.45 if i<2 else 1}"/><text x="{x+23}" y="{120-hr:.1f}" font-size="11" text-anchor="middle" fill="{INK}">{rev[i]:.2f}조</text>'
        s += f'<rect x="{x+54}" y="{125-ho:.1f}" width="46" height="{ho:.1f}" rx="3" fill="#b9792a" opacity="{.45 if i<2 else 1}"/><text x="{x+77}" y="{120-ho:.1f}" font-size="11" text-anchor="middle" fill="#8a5a1c">{op[i]*10000:,.0f}억</text>'
        s += f'<text x="{x+50}" y="142" font-size="11" text-anchor="middle" fill="{SUB}">{year}</text>'
    s += f'<text x="0" y="60" font-size="11" fill="{INK}">■ 매출</text><text x="0" y="78" font-size="11" fill="#8a5a1c">■ 영업이익</text><text x="0" y="96" font-size="9" fill="{MUTE}">(영업이익은 6배 확대)</text>'
    return s + "</svg>"

page = f'''<!doctype html><html lang="ko"><meta charset="utf-8"><style>
body{{margin:0;background:#fff;color:{INK};font:15px/1.75 "Noto Serif KR","Noto Sans KR",-apple-system,sans-serif}}
.doc{{max-width:720px;margin:0 auto;padding:36px 28px 48px}}
.meta{{font:12px/1.4 "Noto Sans KR",sans-serif;color:{MUTE};display:flex;justify-content:space-between;border-bottom:2px solid {INK};padding-bottom:8px}}
h1{{font-size:28px;line-height:1.3;margin:18px 0 4px;letter-spacing:-.5px}}.code{{font:13px "Noto Sans KR",sans-serif;color:{SUB}}}
.lead{{font-size:18px;font-weight:700;line-height:1.55;margin:16px 0 8px}}
.sum{{margin:0 0 6px;padding:12px 16px;background:#f5f6f8;border-left:3px solid {INK};font-size:14px}}
table{{border-collapse:collapse;width:100%;font:13px "Noto Sans KR",sans-serif;margin:10px 0}}th,td{{padding:6px 8px;border-bottom:1px solid {LINE};text-align:right;white-space:nowrap}}th{{color:{MUTE};font-weight:500;font-size:12px}}td:first-child,th:first-child{{text-align:left}}
h2{{font-size:17px;margin:30px 0 6px;padding-top:14px;border-top:1px solid {LINE}}}h2 span{{color:{MUTE};font-weight:400;margin-right:8px}}
p{{margin:8px 0}}.fig{{margin:10px 0 2px}}.cap{{font:11px "Noto Sans KR",sans-serif;color:{MUTE};margin:0 0 6px}}
.up{{color:{UP};font-weight:600}}.down{{color:{DOWN};font-weight:600}}
ul{{margin:6px 0;padding-left:18px}}li{{margin:3px 0}}.src{{font:12px/1.6 "Noto Sans KR",sans-serif;color:{SUB}}}
.note{{font:12px "Noto Sans KR",sans-serif;color:{MUTE};margin-top:26px;border-top:1px solid {LINE};padding-top:10px}}
svg text{{font-family:"Noto Sans KR",sans-serif}}
</style><div class="doc">
<div class="meta"><span>AI 종목 분석 리포트</span><span>기준 시각 2026-12-01 15:40 | 예시, 종목과 숫자는 지어낸 것</span></div>
<h1>가나전자</h1><div class="code">000000 | 코스피 | 반도체 테마 | 거래 상태 정상</div>
<p class="lead">120일 고가의 1.4% 아래까지 올라왔고, 외국인이 6거래일째 사고 있다.</p>
<div class="sum">오늘 3.2% 올라 74,100원에 마감했다. 20거래일 수익률은 11.5%로 코스피를 7.9%p 앞섰다. 지난 사업연도의 매출은 8.4% 늘었고 PER은 14.2배다. 최근 30일에 위험 공시는 없다.</div>
<table><tr><th>지금 가격</th><th>1일</th><th>5일</th><th>20일</th><th>60일</th><th>120일 고가까지</th><th>거래대금 (20일 평균 대비)</th></tr>
<tr><td><b>74,100원</b></td><td class="up">+3.2%</td><td class="up">+6.8%</td><td class="up">+11.5%</td><td class="up">+9.0%</td><td>-1.4%</td><td>2.1배</td></tr></table>

<h2><span>1</span>주가 흐름</h2>
<p>주가는 9월 말 70,400원까지 오른 뒤 11월 초 66,460원까지 5.6% 밀렸다. 그 뒤 20거래일 동안 쉬지 않고 올라 오늘 74,100원이 됐다. 5일선과 20일선이 모두 오르고 있고 주가는 두 선 위에 있다.</p>
<p>오늘의 거래대금은 20일 평균의 2.1배다. 60거래일 가운데 가장 많다. 120일 고가인 75,200원까지는 1,100원이 남았다.</p>
<div class="fig">{price_chart()}</div><p class="cap">그림 1. 최근 60거래일의 종가와 거래량. 점선은 120일 고가다.</p>

<h2><span>2</span>시장 대비 성과</h2>
<p>60거래일 동안 가나전자는 9.0%, 반도체 테마는 7.2%, 코스피는 4.6% 올랐다. 11월 초까지는 지수보다 뒤처졌고, 앞선 것은 최근 20거래일이다. 같은 테마 안에서도 평균보다 1.8%p 더 올랐다.</p>
<div class="fig">{index_chart()}</div><p class="cap">그림 2. 종목, 속한 테마, 코스피의 상대 흐름.</p>

<h2><span>3</span>수급</h2>
<p>외국인이 6거래일 연속으로 샀다. 6일의 합은 204억 원이고 최근 5일의 합은 182억 원이다. 기관은 같은 5일 동안 41억 원을 팔았다. 주가를 올린 쪽은 외국인이다.</p>
<p>외국인의 20거래일 합은 121억 원 순매수다. 앞의 14일은 사고팔기를 되풀이해 합이 -83억 원이었다.</p>
<div class="fig">{supply_chart()}</div><p class="cap">그림 3. 외국인과 기관의 날마다 순매수.</p>

<h2><span>4</span>실적과 재무</h2>
<p>2025 사업연도의 매출은 3.99조 원으로 한 해 전보다 8.4% 늘었다. 영업이익은 3,630억 원으로 17.1% 늘어 매출보다 빨리 자랐다. 영업이익률은 8.4%에서 9.1%로 올랐다.</p>
<p>ROE는 12.6%, 부채비율은 64%다. 빚은 자본보다 적다. 올해의 분기 실적은 이 리포트에 넣지 않았다.</p>
<div class="fig">{finance_chart()}</div><p class="cap">그림 4. 3개 사업연도의 매출과 영업이익 (연결).</p>

<h2><span>5</span>가치 평가</h2>
<p>지금 가격은 지난해 순이익의 14.2배, 자본의 1.7배다. 이익이 지난해만큼 나온다고 볼 때의 값이다. 영업이익이 한 해에 17% 늘고 있어, 올해 이익이 그만큼 늘면 PER은 12배 수준으로 내려간다. 같은 업종의 평균과는 견주지 않았다.</p>
<table><tr><th>지표</th><th>값</th><th>계산</th></tr><tr><td>PER</td><td>14.2배</td><td>시가총액을 지난 사업연도의 순이익으로 나눔</td></tr><tr><td>PBR</td><td>1.7배</td><td>시가총액을 자본총계로 나눔</td></tr><tr><td>시가총액</td><td>3.9조 원</td><td>상장 주식 수에 지금 가격을 곱함</td></tr></table>

<h2><span>6</span>공시와 뉴스</h2>
<p>최근 30일의 공시는 4건이고 주가에 닿은 것은 한 건이다. 11월 27일에 공급 계약 체결을 공시했고 그날 주가는 2.4% 올랐다. 유상증자, 감자, 거래정지 같은 위험 공시는 없다.</p>
<p>뉴스는 11월 30일에 새 공장의 가동 시점을 내년 2분기로 앞당긴다는 보도가 있었다. 다음 거래일인 오늘 주가가 3.2% 올랐다. 보도와 상승이 이어졌다는 것은 날짜가 가깝다는 뜻이고, 원인이라고 확인한 것은 아니다.</p>
<div class="fig">{price_chart(marks=((56, "11/27 공급 계약 공시"), (58, "11/30 공장 가동 보도")))}</div><p class="cap">그림 5. 공시와 뉴스가 나온 날. </p>

<h2><span>7</span>전략의 관점</h2>
<p>배정한 전략인 예시 전략 A의 조건을 모두 통과했다. 이 전략이 사는 가격은 75,200원을 넘을 때다. 넓은 대상 배정의 오늘 후보에 들어 있고, 오늘 고가 74,300원은 그 가격의 1.2% 아래여서 매매 계획이 만들어졌다.</p>

<h2><span>8</span>나의 매매 기록</h2>
<p>최근 90일에 이 종목을 세 번 매매해 두 번 이겼다. 평균 수익률은 +1.9%다. 세 번 모두 자동매매였고 지금은 보유하고 있지 않다. 진 한 번은 10월 중순의 손절이다. 그때는 고가를 넘은 다음 날 바로 밀렸다.</p>
<div class="fig">{price_chart(trades=((11, "buy", "매수"), (13, "sell", "+2.9%"), (24, "buy", "매수"), (26, "sell", "-2.1%"), (50, "buy", "매수"), (53, "sell", "+4.9%")))}</div><p class="cap">그림 6. 내 매수(▲)와 매도(▼).</p>

<h2><span>9</span>확인할 조건</h2>
<table><tr><th>조건</th><th>기한</th><th>지금 값</th><th>결과</th></tr>
<tr><td>종가가 75,200원을 넘는다</td><td>5거래일 (12월 8일)</td><td>74,100원</td><td>판정 전</td></tr>
<tr><td>외국인의 5일 순매수 합이 0보다 크다</td><td>5거래일 (12월 8일)</td><td>+182억 원</td><td>판정 전</td></tr>
<tr><td>20일 수익률이 코스피보다 높다</td><td>20거래일 (12월 29일)</td><td>+7.9%p</td><td>판정 전</td></tr></table>
<p>지난 리포트(11월 10일)의 조건 세 개 가운데 두 개가 맞았다.</p>

<h2><span>부록</span>근거 자료</h2>
<ul class="src"><li>공시: 단일판매 및 공급계약 체결 (2026-11-27, DART 접수번호 00000000000000)</li><li>뉴스: 가나전자, 새 공장 가동 내년 2분기로 앞당긴다 (2026-11-30, 예시일보)</li><li>재무: 2025 사업연도 사업보고서, 연결 재무제표 (DART)</li><li>가격과 수급: 2026-12-01 15:40까지 저장한 값</li><li>읽지 못한 자료: 없음</li></ul>
<div class="note">이 리포트의 숫자는 서버가 계산했고 문장은 AI(claude)가 썼다. 사거나 팔라는 권유가 아니다.</div>
</div></html>'''
open("stock.html", "w").write(page)
