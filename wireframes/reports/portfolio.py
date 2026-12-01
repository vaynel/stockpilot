"""Builds the example portfolio report page. Every figure is made up; the text is computed from the same numbers the charts draw."""
import math, random
random.seed(11)
INK, SUB, MUTE, LINE, UP, DOWN, AMB, SOFT = "#16181d", "#5b6270", "#8b92a0", "#e6e8ec", "#d43d3d", "#2f6fd0", "#b9792a", "#f5f6f8"
W = 680
H = [  # name, theme, price, qty, pnl, days to sell
    ("가나전자", "반도체", 74100, 8, 41300, 0.1), ("마바반도체", "반도체", 31200, 12, 12100, 0.2), ("사아화학", "화학", 15400, 20, -9800, 0.3),
    ("자차통신", "통신", 49300, 5, 2400, 0.1), ("카타제약", "제약", 18500, 10, -4100, 0.4)]
CASH, LIMIT = 369300, 50000
val = {n: p * q for n, _, p, q, _, _ in H}
total = sum(val.values()) + CASH
w = {n: v / total * 100 for n, v in val.items()}
cashw = CASH / total * 100
themes = {}
for n, t, *_ in H: themes[t] = themes.get(t, 0) + w[n]
pnl = sum(h[4] for h in H)
won = lambda v: f"{v:,.0f}원"
pct = lambda v, d=1: f"{v:.{d}f}%"
eff = 1 / sum((v / sum(val.values())) ** 2 for v in val.values())
BETA, VAR95, DAYMOVE, MDD = 1.21, 38000, 31400, 6.2
sc = [("코스피가 5% 내릴 때", total * 0.05 * BETA), ("반도체 테마가 10% 내릴 때", total * themes["반도체"] / 100 * 0.10), ("가나전자가 하한가일 때", val["가나전자"] * 0.30)]
# Proposal: bring the semiconductor theme under 40% by whole shares, larger holding first.
sell = {"가나전자": 1, "마바반도체": 3}
price = {h[0]: h[2] for h in H}
after_val = {n: v - sell.get(n, 0) * price[n] for n, v in val.items()}
freed = sum(q * price[n] for n, q in sell.items())
aw = {n: v / total * 100 for n, v in after_val.items()}
acash = (CASH + freed) / total * 100
atheme = aw["가나전자"] + aw["마바반도체"]
asc = [total * 0.05 * 1.12, total * atheme / 100 * 0.10, after_val["가나전자"] * 0.30]
realized = 41300 / 8 * 1 + 12100 / 12 * 3

def svg(h, body): return f'<svg viewBox="0 0 {W} {h}" width="100%">{body}</svg>'
SH = [INK, "#4a4f5a", "#8b92a0", "#b4b9c2", "#d3d6dc"]

def weights_bar(ws, cw, y=10, label=True):
    s, x = "", 0
    for (n, v), c in zip(ws.items(), SH):
        ww = v / 100 * W
        s += f'<rect x="{x:.1f}" y="{y}" width="{ww-2:.1f}" height="26" rx="3" fill="{c}"/>'
        if label: s += f'<text x="{x+4:.1f}" y="{y+42}" font-size="10" fill="{INK}">{n}</text><text x="{x+4:.1f}" y="{y+54}" font-size="10" fill="{SUB}">{v:.1f}%</text>'
        else: s += f'<text x="{x+5:.1f}" y="{y+17}" font-size="10" fill="{"#fff" if c in SH[:2] else INK}">{v:.1f}</text>'
        x += ww
    s += f'<rect x="{x:.1f}" y="{y}" width="{cw/100*W:.1f}" height="26" rx="3" fill="#fff" stroke="{MUTE}" stroke-dasharray="3 2"/>'
    s += (f'<text x="{x+4:.1f}" y="{y+42}" font-size="10" fill="{INK}">현금</text><text x="{x+4:.1f}" y="{y+54}" font-size="10" fill="{SUB}">{cw:.1f}%</text>' if label else f'<text x="{x+5:.1f}" y="{y+17}" font-size="10" fill="{INK}">현금 {cw:.1f}</text>')
    return s

def hbars(rows, unit, maxv, limit=None, limit_label=""):
    s = ""
    for i, (name, v) in enumerate(rows):
        y = 8 + i * 30; mid = 230; ln = abs(v) / maxv * 330
        c = UP if v > 0 else DOWN
        s += f'<text x="0" y="{y+14}" font-size="12" fill="{INK}">{name}</text>'
        s += f'<rect x="{mid if v>0 or limit else mid-ln:.1f}" y="{y}" width="{ln:.1f}" height="20" rx="3" fill="{c if not limit else (UP if abs(v)>limit else MUTE)}"/>'
        tx = mid + ln + 6 if (v > 0 or limit) else mid - ln - 6
        s += f'<text x="{tx:.1f}" y="{y+14}" font-size="11" font-weight="600" fill="{INK}" text-anchor="{"start" if (v>0 or limit) else "end"}">{"-" if (limit or v<0) else "+"}{abs(v):,.0f}{unit}</text>'
    if limit:
        lx = 230 + limit / maxv * 330
        s += f'<line x1="{lx:.1f}" x2="{lx:.1f}" y1="0" y2="{len(rows)*30+6}" stroke="{INK}" stroke-dasharray="4 3"/><text x="{lx+4:.1f}" y="{len(rows)*30+18}" font-size="10" fill="{INK}">{limit_label}</text>'
    else:
        s += f'<line x1="230" x2="230" y1="2" y2="{len(rows)*30+4}" stroke="{MUTE}"/>'
    return svg(len(rows) * 30 + 24, s)

def lines(series, lo, hi, days, note):
    xs = [44 + i * (W - 170) / (days - 1) for i in range(days)]
    s = ""
    for g in range(int(lo), int(hi) + 1, 2):
        gy = 150 - (g - lo) / (hi - lo) * 136
        s += f'<line x1="44" x2="{W-120}" y1="{gy:.1f}" y2="{gy:.1f}" stroke="{MUTE if g==100 else LINE}"/><text x="38" y="{gy+3:.1f}" font-size="10" fill="{MUTE}" text-anchor="end">{g}</text>'
    for vals, c, wd, label, dy in series:
        pts = " ".join(f"{x:.1f},{150-(v-lo)/(hi-lo)*136:.1f}" for x, v in zip(xs, vals))
        s += f'<polyline points="{pts}" fill="none" stroke="{c}" stroke-width="{wd}"/><text x="{xs[-1]+8:.1f}" y="{150-(vals[-1]-lo)/(hi-lo)*136+dy:.1f}" font-size="11" font-weight="600" fill="{c}">{label} {vals[-1]:.1f}</text>'
    s += f'<text x="44" y="168" font-size="10" fill="{MUTE}">{note}</text>'
    return svg(174, s)

mine = [100]; kospi = [100]
for i in range(1, 40):
    k = 0.11 + random.uniform(-0.7, 0.7)
    kospi.append(kospi[-1] * (1 + k / 100)); mine.append(mine[-1] * (1 + (0.17 + BETA * (k - 0.11) + random.uniform(-0.4, 0.4)) / 100))
f = 106.8 / mine[-1]; mine = [100 + (v - 100) * (6.8 / (mine[-1] - 100)) for v in mine]
kospi = [100 + (v - 100) * (4.4 / (kospi[-1] - 100)) for v in kospi]

def theme_chart():
    s = ""
    for i, (t, v) in enumerate(sorted(themes.items(), key=lambda kv: -kv[1])):
        y = 6 + i * 28
        s += f'<text x="0" y="{y+14}" font-size="12" fill="{INK}">{t}</text><rect x="90" y="{y}" width="{v/60*520:.1f}" height="20" rx="3" fill="{UP if v>40 else MUTE}"/><text x="{96+v/60*520:.1f}" y="{y+14}" font-size="11" font-weight="600" fill="{INK}">{v:.1f}%</text>'
    lx = 90 + 40 / 60 * 520
    s += f'<line x1="{lx:.1f}" x2="{lx:.1f}" y1="0" y2="118" stroke="{INK}" stroke-dasharray="4 3"/><text x="{lx+4:.1f}" y="128" font-size="10" fill="{INK}">기준 40%</text>'
    return svg(132, s)

C = [[1, .86, .31, .22, .18], [.86, 1, .28, .25, .12], [.31, .28, 1, .19, .34], [.22, .25, .19, 1, .09], [.18, .12, .34, .09, 1]]
def corr_chart():
    names = [h[0] for h in H]; s = ""
    for i, n in enumerate(names):
        s += f'<text x="112" y="{44+i*34}" font-size="11" fill="{INK}" text-anchor="end">{n}</text><text x="{150+i*76}" y="14" font-size="10" fill="{SUB}" text-anchor="middle">{n}</text>'
        for j in range(5):
            v = C[i][j]
            if j > i: continue
            fill = "#fff" if i == j else f"rgba(212,61,61,{max(0.06, v):.2f})"
            s += f'<rect x="{114+j*76}" y="{24+i*34}" width="72" height="30" rx="3" fill="{fill}" stroke="{INK if v>0.8 and i!=j else LINE}" stroke-width="{2 if v>0.8 and i!=j else 1}"/><text x="{150+j*76}" y="{43+i*34}" font-size="11" text-anchor="middle" fill="{INK}" font-weight="{700 if v>0.8 and i!=j else 400}">{"" if i==j else f"{v:.2f}"}</text>'
    return svg(200, s)

def equity_chart():
    eq = [total * 0.94]
    for i in range(1, 60): eq.append(eq[-1] * (1 + (0.11 + random.uniform(-1.1, 1.1)) / 100))
    eq = [v * total / eq[-1] for v in eq]
    for i in range(24, 31): eq[i] *= 1 - 0.008 * (i - 23)
    for i in range(31, 38): eq[i] *= 1 - 0.008 * (38 - i)
    lo, hi = min(eq) * 0.99, max(eq) * 1.01
    xs = [44 + i * (W - 60) / 59 for i in range(60)]
    y = [120 - (v - lo) / (hi - lo) * 108 for v in eq]
    peak, dd = eq[0], []
    for v in eq: peak = max(peak, v); dd.append((v / peak - 1) * 100)
    worst = min(dd); s = ""
    s += f'<polyline points="{" ".join(f"{a:.1f},{b:.1f}" for a,b in zip(xs,y))}" fill="none" stroke="{INK}" stroke-width="2"/>'
    s += f'<line x1="44" x2="{W-16}" y1="140" y2="140" stroke="{LINE}"/>'
    for a, d in zip(xs, dd):
        s += f'<rect x="{a-3:.1f}" y="140" width="6" height="{abs(d)/abs(worst)*40:.1f}" fill="{DOWN}" opacity=".55"/>'
    wi = dd.index(worst)
    s += f'<text x="{xs[wi]:.1f}" y="194" font-size="10" fill="{DOWN}" text-anchor="middle" font-weight="600">가장 깊은 하락 -{MDD}%</text>'
    s += f'<text x="0" y="16" font-size="10" fill="{MUTE}">평가자산</text><text x="0" y="152" font-size="10" fill="{MUTE}">고점 대비</text>'
    return svg(200, s)

def limit_chart():
    use = [random.uniform(5, 45) for _ in range(20)]; use[13] = 71; use[6] = 52
    s = f'<line x1="30" x2="{W}" y1="20" y2="20" stroke="{INK}" stroke-dasharray="4 3"/><text x="{W}" y="14" font-size="10" fill="{INK}" text-anchor="end">하루 손실 한도 50,000원</text><line x1="30" x2="{W}" y1="36" y2="36" stroke="{LINE}"/><text x="0" y="40" font-size="10" fill="{MUTE}">80%</text><text x="0" y="24" font-size="10" fill="{MUTE}">100%</text>'
    for i, u in enumerate(use):
        x = 40 + i * (W - 50) / 20; h = u / 100 * 80
        s += f'<rect x="{x:.1f}" y="{100-h:.1f}" width="22" height="{h:.1f}" rx="2" fill="{INK if u>60 else "#c9cdd4"}"/>'
        if u > 60: s += f'<text x="{x+11:.1f}" y="{96-h:.1f}" font-size="10" text-anchor="middle" fill="{INK}" font-weight="600">71%</text>'
    s += f'<text x="40" y="116" font-size="10" fill="{MUTE}">최근 20거래일, 그날의 가장 큰 손실을 한도로 나눈 값</text>'
    return svg(120, s)

flag = lambda bad: f'<td class="{"bad" if bad else "ok"}">{"주의" if bad else "정상"}</td>'
risk_rows = [
    ("집중", f"가장 큰 종목 {pct(max(w.values()))}, 가장 큰 테마 {pct(themes['반도체'])}", "종목 30%, 테마 40%", themes["반도체"] > 40),
    ("동조", f"상관 0.86인 쌍의 비중 합 {pct(w['가나전자']+w['마바반도체'])}", "상관 0.8을 넘는 쌍의 합 40%", True),
    ("변동", f"95% 하루 손실 {won(VAR95)}, 고점 대비 최대 하락 {MDD}%", f"하루 손실 한도 {won(LIMIT)}, 하락 10%", False),
    ("시장", f"베타 {BETA}, 가장 큰 시나리오 손실 {won(max(v for _, v in sc))}", f"베타 1.3, 한도의 3배 {won(LIMIT*3)}", max(v for _, v in sc) > LIMIT * 3),
    ("유동성", "가장 오래 걸리는 종목 0.4일", "1일", False),
    ("종목 고유", "사아화학 유상증자 결정 공시 (11월 28일)", "위험 공시, 거래정지, 관리종목", True)]
bad = sum(1 for r in risk_rows if r[3])

page = f'''<!doctype html><html lang="ko"><meta charset="utf-8"><style>
body{{margin:0;background:#fff;color:{INK};font:15px/1.75 "Noto Sans KR",-apple-system,sans-serif}}
.doc{{max-width:720px;margin:0 auto;padding:36px 28px 48px}}
.meta{{font-size:12px;color:{MUTE};display:flex;justify-content:space-between;border-bottom:2px solid {INK};padding-bottom:8px}}
h1{{font-size:28px;line-height:1.3;margin:18px 0 4px;letter-spacing:-.5px}}.code{{font-size:13px;color:{SUB}}}
.lead{{font-size:18px;font-weight:700;line-height:1.55;margin:16px 0 8px}}
.sum{{margin:0 0 6px;padding:12px 16px;background:{SOFT};border-left:3px solid {INK};font-size:14px}}
table{{border-collapse:collapse;width:100%;font-size:13px;margin:10px 0}}th,td{{padding:6px 8px;border-bottom:1px solid {LINE};text-align:right}}th{{color:{MUTE};font-weight:500;font-size:12px;white-space:nowrap}}td:first-child,th:first-child{{text-align:left;white-space:nowrap}}
table.l td,table.l th{{text-align:left}}table.l td:last-child,table.l th:last-child{{text-align:right;white-space:nowrap}}
.bad{{color:{UP};font-weight:700}}.ok{{color:{MUTE}}}
.part{{margin:34px 0 0;font-size:12px;font-weight:700;letter-spacing:2px;color:#fff;background:{INK};display:inline-block;padding:2px 10px;border-radius:3px}}
h2{{font-size:17px;margin:14px 0 6px;padding-top:14px;border-top:1px solid {LINE}}}h2 span{{color:{MUTE};font-weight:400;margin-right:8px}}
p{{margin:8px 0}}.fig{{margin:10px 0 2px}}.cap{{font-size:11px;color:{MUTE};margin:0 0 6px}}
.up{{color:{UP};font-weight:600}}.down{{color:{DOWN};font-weight:600}}
.verdict{{margin:12px 0;padding:10px 14px;border:2px solid {INK};border-radius:6px;font-weight:700}}
ul{{margin:6px 0;padding-left:18px}}li{{margin:3px 0}}.src{{font-size:12px;line-height:1.6;color:{SUB}}}
.note{{font-size:12px;color:{MUTE};margin-top:26px;border-top:1px solid {LINE};padding-top:10px}}
svg text{{font-family:"Noto Sans KR",sans-serif}}
</style><div class="doc">
<div class="meta"><span>AI 포트폴리오 종합 리포트</span><span>기준 시각 2026-12-05 08:00 | 예시, 종목과 숫자는 지어낸 것</span></div>
<h1>포트폴리오 종합</h1><div class="code">계좌 2개 합산 | 보유 5종목 | 자동매매가 든 주식 없음</div>
<p class="lead">자산의 {themes["반도체"]:.1f}%가 반도체 두 종목에 있고, 두 종목은 거의 같이 움직인다. 리밸런싱이 필요하다.</p>
<div class="sum">위험 여섯 가지 가운데 {bad}가지가 기준을 넘었다. 반도체 테마의 비중이 {pct(themes["반도체"])}로 기준 40%보다 높고, 가나전자가 하한가를 맞으면 {won(sc[2][1])}을 잃는다. 사아화학은 유상증자를 공시했다. 가나전자 1주와 마바반도체 3주를 줄이면 반도체 비중이 {pct(atheme)}로 내려간다.</div>
<table><tr><th>평가자산</th><th>주식</th><th>현금</th><th>평가손익</th><th>8주 수익률</th><th>코스피 대비</th></tr>
<tr><td><b>{won(total)}</b></td><td>{pct(100-cashw)}</td><td>{pct(cashw)}</td><td class="up">+{won(pnl)}</td><td class="up">+6.8%</td><td class="up">+2.4%p</td></tr></table>

<h2><span>요약</span>한눈에 보는 위험</h2>
<table class="l"><tr><th>위험</th><th>지금</th><th>기준</th><th>판정</th></tr>
{"".join(f"<tr><td><b>{a}</b></td><td>{b}</td><td>{c}</td>{flag(d)}</tr>" for a,b,c,d in risk_rows)}</table>
<div class="verdict">리밸런싱 필요. 까닭은 반도체 테마의 쏠림이다. 제안은 11장에 있다.</div>

<div class="part">현황</div>
<h2><span>1</span>구성</h2>
<p>다섯 종목에 {won(sum(val.values()))}, 현금으로 {won(CASH)}을 들고 있다. 가장 큰 종목은 가나전자로 {pct(w["가나전자"])}다. 한 종목의 기준인 30%에는 닿지 않았다. 상위 세 종목의 합은 {pct(w["가나전자"]+w["마바반도체"]+w["사아화학"])}다.</p>
<div class="fig">{svg(70, weights_bar(w, cashw))}</div><p class="cap">그림 1. 종목과 현금의 비중.</p>

<h2><span>2</span>손익의 출처</h2>
<p>평가손익은 +{won(pnl)}이다. 이 가운데 {won(41300)}이 가나전자 한 종목에서 나왔다. 가나전자를 빼면 나머지 네 종목의 합은 +{won(pnl-41300)}이다. 수익이 한 종목에 기대고 있다.</p>
<div class="fig">{hbars([(h[0], h[4]) for h in H], "원", 45000)}</div><p class="cap">그림 2. 종목별 평가손익.</p>

<h2><span>3</span>시장 대비 성과</h2>
<p>8주 동안 이체를 뺀 수익률은 +6.8%이고 코스피는 +4.4%다. 2.4%p 앞섰다. 코스피가 오른 날에 더 오르고 내린 날에 더 내렸다. 앞선 것의 일부는 시장보다 크게 움직인 결과다.</p>
<div class="fig">{lines([(kospi, MUTE, 1.5, "코스피", 12), (mine, INK, 2.2, "내 자산", -4)], 96, 112, 40, "10월 12일을 100으로 맞춤. 이체는 뺌")}</div><p class="cap">그림 3. 내 자산과 코스피의 8주 흐름.</p>

<div class="part">위험</div>
<h2><span>4</span>집중 위험 <b class="bad">주의</b></h2>
<p>반도체 테마에 든 가나전자와 마바반도체의 비중 합이 {pct(themes["반도체"])}다. 기준 40%를 {themes["반도체"]-40:.1f}%p 넘었다. 다른 세 테마는 15% 아래다. 실질 종목 수는 {eff:.1f}개로, 다섯 종목을 들고 있지만 고르게 든 {eff:.1f}종목과 같은 분산이다.</p>
<div class="fig">{theme_chart()}</div><p class="cap">그림 4. 테마별 비중.</p>

<h2><span>5</span>동조 위험 <b class="bad">주의</b></h2>
<p>가나전자와 마바반도체의 60거래일 상관은 0.86이다. 한쪽이 내리는 날 다른 쪽도 내렸다. 두 종목은 사실상 한 종목처럼 움직이고, 그 비중이 {pct(w["가나전자"]+w["마바반도체"])}다. 나머지 종목끼리의 상관은 모두 0.35 아래다.</p>
<div class="fig">{corr_chart()}</div><p class="cap">그림 5. 종목끼리의 60거래일 상관. 굵은 칸이 0.8을 넘는 쌍이다.</p>

<h2><span>6</span>변동 위험</h2>
<p>지금의 보유로는 평소에 하루 {won(DAYMOVE)}이 오르내린다. 평가자산의 {DAYMOVE/total*100:.1f}%다. 60거래일 가운데 나쁜 쪽 5%에 해당하는 하루 손실은 {won(VAR95)}으로, 하루 손실 한도 {won(LIMIT)} 안에 있다. 고점에서 가장 많이 빠진 폭은 {MDD}%였고 11거래일 만에 회복했다.</p>
<div class="fig">{equity_chart()}</div><p class="cap">그림 6. 60거래일의 평가자산과 고점 대비 하락 폭.</p>

<h2><span>7</span>시장 위험 <b class="bad">주의</b></h2>
<p>베타는 {BETA}다. 코스피가 1% 움직이면 내 자산은 {BETA}% 움직였다. 세 가지 경우의 예상 손실을 계산했다. 가나전자가 하한가를 맞는 경우가 {won(sc[2][1])}으로 가장 크고, 하루 손실 한도의 3배인 {won(LIMIT*3)}을 넘는다.</p>
<p>이 숫자는 과거의 움직임으로 계산한 추정이다. 실제 급락에서는 종목들이 함께 더 크게 빠지는 일이 많다.</p>
<div class="fig">{hbars(sc, "원", 210000, LIMIT*3, "한도의 3배 150,000원")}</div><p class="cap">그림 7. 경우별 예상 손실.</p>

<h2><span>8</span>유동성 위험</h2>
<p>다섯 종목 모두 하루 안에 팔 수 있다. 하루 거래량의 10%씩만 판다고 볼 때 가장 오래 걸리는 종목은 카타제약으로 0.4일이다.</p>
<table><tr><th>종목</th><th>보유 수량</th><th>20일 평균 거래량</th><th>파는 데 걸리는 날</th></tr>
{"".join(f"<tr><td>{h[0]}</td><td>{h[3]}주</td><td>{int(h[3]/h[5]/0.1):,}주</td><td>{h[5]}일</td></tr>" for h in H)}</table>

<h2><span>9</span>종목 고유 위험 <b class="bad">주의</b></h2>
<p>사아화학이 11월 28일에 유상증자 결정을 공시했다. 새 주식이 나오면 기존 주식의 가치가 묽어진다. 공시 다음 거래일에 주가는 4.2% 내렸다. 거래정지, 관리종목, 거래소 경고가 붙은 보유 종목은 없다.</p>
<table class="l"><tr><th>종목</th><th>내용</th><th>날짜</th></tr><tr><td>사아화학</td><td>유상증자 결정 (비중 {pct(w["사아화학"])}, 평가손익 -9,800원)</td><td>11월 28일</td></tr></table>

<div class="part">점검</div>
<h2><span>10</span>한도와 여력</h2>
<p>최근 20거래일 가운데 하루 손실 한도에 가장 가까웠던 날은 한도의 71%였다. 자동 중지는 없었다. 켜진 배정 두 개의 예산 합은 600,000원이고 매수 가능액은 {won(CASH)}이다. 두 배정의 계획이 같은 날 모두 진입하면 뒤의 주문은 보류된다.</p>
<div class="fig">{limit_chart()}</div><p class="cap">그림 8. 하루 손실 한도까지의 거리.</p>

<h2><span>11</span>리밸런싱 제안</h2>
<div class="verdict">필요. 기준을 넘은 만큼만 줄인다. 매도 4주, {won(freed)}.</div>
<p>반도체 테마를 40% 아래로 내리려면 {won((themes["반도체"]-40)/100*total)} 이상을 줄여야 한다. 비중이 큰 가나전자에서 1주, 마바반도체에서 3주를 줄이면 {pct(atheme)}가 된다. 줄인 돈은 현금으로 둔다. 새 종목은 제안하지 않는다.</p>
<table><tr><th>종목</th><th>지금</th><th>제안</th><th>조정</th><th>금액</th></tr>
<tr><td>가나전자</td><td>{pct(w["가나전자"])}</td><td>{pct(aw["가나전자"])}</td><td>1주 매도</td><td>{won(74100)}</td></tr>
<tr><td>마바반도체</td><td>{pct(w["마바반도체"])}</td><td>{pct(aw["마바반도체"])}</td><td>3주 매도</td><td>{won(93600)}</td></tr>
<tr><td>현금</td><td>{pct(cashw)}</td><td>{pct(acash)}</td><td>늘어남</td><td>+{won(freed)}</td></tr></table>
<div class="fig">{svg(86, f'<text x="0" y="10" font-size="10" fill="{MUTE}">지금</text>' + weights_bar(w, cashw, 14, False) + f'<text x="0" y="56" font-size="10" fill="{MUTE}">제안 뒤</text>' + weights_bar(aw, acash, 60, False))}</div><p class="cap">그림 9. 지금과 제안 뒤의 비중. 진한 순서대로 가나전자, 마바반도체, 사아화학, 자차통신, 카타제약이다.</p>
<table><tr><th>위험 지표</th><th>지금</th><th>제안 뒤</th><th>기준</th><th>판정</th></tr>
<tr><td>반도체 테마의 비중</td><td>{pct(themes["반도체"])}</td><td>{pct(atheme)}</td><td>40%</td><td class="ok">풀림</td></tr>
<tr><td>상관이 높은 쌍의 비중 합</td><td>{pct(themes["반도체"])}</td><td>{pct(atheme)}</td><td>40%</td><td class="ok">풀림</td></tr>
<tr><td>가장 큰 종목의 비중</td><td>{pct(w["가나전자"])}</td><td>{pct(aw["가나전자"])}</td><td>30%</td><td class="ok">정상</td></tr>
<tr><td>반도체 테마 10% 하락의 손실</td><td>{won(sc[1][1])}</td><td>{won(asc[1])}</td><td>{won(LIMIT*3)}</td><td class="ok">정상</td></tr>
<tr><td>가나전자 하한가의 손실</td><td>{won(sc[2][1])}</td><td>{won(asc[2])}</td><td>{won(LIMIT*3)}</td><td class="bad">남음</td></tr></table>
<p>이 매도로 실현되는 손익은 약 +{won(round(realized,-2))}이고, 수수료와 세금은 약 {won(round(freed*0.002,-1))}이다.</p>
<p><b>이 제안으로 풀리지 않는 것.</b> 가나전자가 하한가를 맞는 경우의 손실은 {won(asc[2])}으로 여전히 기준을 넘는다. 기준 안으로 넣으려면 가나전자를 1주 더 줄여야 한다. 사아화학의 유상증자는 비중을 줄이는 규칙에 들지 않아 제안에 넣지 않았다. 공시를 읽고 판단할 일이다.</p>

<h2><span>12</span>점검할 것</h2>
<ul><li>사아화학의 유상증자 공시에서 발행 규모와 발행 가격, 자금의 쓰임을 확인한다.</li><li>가나전자를 1주 더 줄여 하한가 경우의 손실을 기준 안으로 넣을지 정한다.</li><li>배정 두 개가 같은 날 진입할 때 어느 쪽을 먼저 살지 정한다. 지금은 먼저 선을 넘은 계획이 먼저 산다.</li></ul>

<h2><span>부록</span>근거 자료와 계산 방법</h2>
<ul class="src"><li>공시: 사아화학 주요사항보고서(유상증자 결정) (2026-11-28, DART 접수번호 00000000000000)</li><li>보유와 현금: 2026-12-04 장 마감 뒤 증권사에서 읽은 잔고</li><li>상관과 베타: 60거래일의 일간 수익률. 코스피 지수는 증권사 지수 조회</li><li>하루 변동 금액: 종목마다 14일 ATR에 수량을 곱해 더함</li><li>95% 하루 손실: 지금의 보유를 60거래일 동안 들고 있었다고 볼 때의 하루 손익 가운데 아래에서 5%째 값</li><li>실질 종목 수: 주식 안에서의 비중을 제곱해 더한 값의 역수</li><li>리밸런싱: 기준을 넘은 만큼을 비중이 큰 종목부터 주 단위로 줄임. 평가자산의 1%보다 작은 조정은 제안하지 않음</li><li>읽지 못한 자료: 없음</li></ul>
<div class="note">이 리포트의 숫자와 리밸런싱 수량은 서버가 규칙으로 계산했고 문장은 AI(claude)가 썼다. 주문은 나가지 않는다. 제안을 따를지는 본인이 정한다.</div>
</div></html>'''
open("portfolio.html", "w").write(page)
print(round(total), {k: round(v,1) for k,v in w.items()}, round(cashw,1), {k: round(v,1) for k,v in themes.items()}, round(atheme,1), [round(v) for _,v in sc], [round(v) for v in asc], round(eff,2), freed)
