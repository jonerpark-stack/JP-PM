"""JP SCREENING 갱신: JP INVESTMENT(my-market)가 모은 시세·실적으로 스윙 후보와 보유종목 레벨을 계산해 docs/에 저장
사용: python scraper/run.py <my-market 경로>
- 시세·실적: my-market data/scr (네이버 증권, 매일 15:40 이후 일봉 갱신)
- 종목 목록·업종·지수: my-market docs/krmkt.json
- 미국 보유종목: Yahoo 일봉 / 환율: my-market docs/rates.json / 공매도: my-market docs/squeeze.json
명세에 수치가 없는 값은 PROP(제안값)에 모아 화면에 '제안'으로 표시
"""
import json, os, sys, math, time, datetime as dt, urllib.request, urllib.parse
from collections import defaultdict
from zoneinfo import ZoneInfo

MM = sys.argv[1]
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOCS = os.path.join(ROOT, "docs")
CFG = json.load(open(os.path.join(ROOT, "config.json"), encoding="utf-8"))
PROP = CFG["prop"]
RULE = {"tp1": 10.0, "tp2": 20.0, "r_min": 2.0}   # GPT 명세 확정값
KST = dt.timezone(dt.timedelta(hours=9))
NOW = dt.datetime.now(KST)

def J(p):
    x = json.load(open(p, encoding="utf-8"))
    if isinstance(x, dict) and "d" in x:   # 거래정지일 등 시가·고가·저가 0 → 종가로 대체
        for k in ("d", "w"):
            x[k] = [[b[0]] + [v if v and v > 0 else b[4] for v in b[1:4]] + [b[4], b[5]] for b in (x.get(k) or []) if b[4] and b[4] > 0]
    return x

kr = J(os.path.join(MM, "docs/krmkt.json"))
names = {y[0]: y for y in kr["stocks"]}   # [코드, 이름, 등락률, 시총(억), 시장 K/Q, 업종, 종가]
ihist = {m: dict(v) for m, v in kr["ihist"].items()}
ks = sorted(ihist["KOSPI"]); ASOF = ks[-1]

def tick(p):
    for lim, t in ((2000, 1), (5000, 5), (20000, 10), (50000, 50), (200000, 100), (500000, 500)):
        if p < lim: return t
    return 1000
def rdn(p, us=False): return math.floor(p * 100) / 100 if us else math.floor(p / tick(p)) * tick(p)
def rup(p, us=False): return math.ceil(p * 100) / 100 if us else math.ceil(p / tick(p)) * tick(p)

def rsi(cl, n=14):
    out = [None] * len(cl)
    if len(cl) < n + 1: return out
    g = sum(max(cl[i] - cl[i-1], 0) for i in range(1, n+1)) / n
    l = sum(max(cl[i-1] - cl[i], 0) for i in range(1, n+1)) / n
    out[n] = 100 - 100 / (1 + g / l) if l else 100.0
    for i in range(n + 1, len(cl)):
        ch = cl[i] - cl[i-1]
        g = (g * (n-1) + max(ch, 0)) / n; l = (l * (n-1) + max(-ch, 0)) / n
        out[i] = 100 - 100 / (1 + g / l) if l else 100.0
    return out
def sma(xs, n):
    return [None if i < n-1 or any(v is None for v in xs[i-n+1:i+1]) else sum(xs[i-n+1:i+1]) / n for i in range(len(xs))]
def wk_key(d):
    iso = dt.date(int(d[:4]), int(d[4:6]), int(d[6:])).isocalendar(); return (iso[0], iso[1])
def is_prov(last_day, asof):
    """마지막 주봉이 아직 끝나지 않은 주인지: 기준일과 같은 주이고 기준일이 금요일 전"""
    return wk_key(last_day) == wk_key(asof) and dt.date(int(asof[:4]), int(asof[4:6]), int(asof[6:])).weekday() < 4

def weekly(px):
    """일봉을 주 단위로 묶음(첫날 시가·최고·최저·마지막 종가·거래량 합) · 일봉 이전 구간은 네이버 주봉으로 채움"""
    d = px.get("d") or []; wk = {}
    for b in d:
        k = wk_key(b[0])
        if k not in wk: wk[k] = [b[0], b[1], b[2], b[3], b[4], b[5]]
        else:
            w = wk[k]; w[0] = b[0]; w[2] = max(w[2], b[2]); w[3] = min(w[3], b[3]); w[4] = b[4]; w[5] += b[5]
    first = min(wk) if wk else None
    old = [list(b) for b in px.get("w", []) if first is None or wk_key(b[0]) < first]
    if d and first and dt.date(int(d[0][0][:4]), int(d[0][0][4:6]), int(d[0][0][6:])).weekday() != 0:
        nb = [list(b) for b in px.get("w", []) if wk_key(b[0]) == first]
        if nb: wk[first] = nb[0]
    return old + [wk[k] for k in sorted(wk)]

def pivots(bars, side, span=2, min_after=1):
    out = []
    for i in range(span, len(bars) - min_after):
        lo, hi = max(0, i - span), min(len(bars), i + span + 1)
        v = bars[i][2] if side == "h" else bars[i][3]
        rng = [b[2] if side == "h" else b[3] for b in bars[lo:hi]]
        if (side == "h" and v >= max(rng)) or (side == "l" and v <= min(rng)): out.append((v, bars[i][0]))
    return out

def fin_gate(f):
    if not f or len(f.get("q", [])) < 5: return "nodata", None
    q, s, o, m = f["q"], f["sales"], f["op"], f["opm"]
    if not (q[-1][4:] == q[-5][4:] and int(q[-1][:4]) - int(q[-5][:4]) == 1): return "nodata", None
    if None in (s[-1], s[-5], o[-1], o[-5]): return "nodata", None
    oa = m[-1] if m[-1] is not None else (o[-1] / s[-1] * 100 if s[-1] else None)
    ob = m[-5] if m[-5] is not None else (o[-5] / s[-5] * 100 if s[-5] else None)
    if oa is None or ob is None: return "nodata", None
    turn = o[-5] <= 0 < o[-1]
    ok = [s[-1] > s[-5], (o[-5] > 0 and o[-1] > o[-5]) or turn, oa > ob]
    info = {"q": q[-1], "qb": q[-5], "s": [s[-5], s[-1]], "o": [o[-5], o[-1]], "m": [round(ob, 2), round(oa, 2)],
            "sy": round((s[-1] / s[-5] - 1) * 100, 1) if s[-5] > 0 else None, "oy": round((o[-1] / o[-5] - 1) * 100, 1) if o[-5] > 0 else None,
            "turn": turn, "dm": round(oa - ob, 2), "ok": ok}
    return ("pass" if all(ok) else "fail"), info

def analyze(code, px, f):
    d = px.get("d") or []; y = names[code]
    res = {"c": code, "n": y[1], "mkt": y[4], "sec": y[5], "mv": y[3]}
    if not d or d[-1][0] != ASOF: res["st"] = "stale"; return res
    g, fi = fin_gate(f); res["g1"] = g; res["fin"] = fi
    cl = [b[4] for b in d]; tv = [b[4] * b[5] for b in d]
    tv20 = sum(tv[-21:-1]) / 20 / 1e8 if len(d) > 21 else 0
    v20 = sum(b[5] for b in d[-21:-1]) / 20 if len(d) > 21 else 0
    res.update(close=cl[-1], chg=round((cl[-1] / cl[-2] - 1) * 100, 2) if len(cl) > 1 else 0, tv20=round(tv20, 1),
               volx=round(d[-1][5] / v20, 2) if v20 else None, tvx=round(tv[-1] / 1e8 / tv20, 2) if tv20 else None,
               ret5=round((cl[-1] / cl[-6] - 1) * 100, 2) if len(cl) > 6 else None)
    idx = ihist["KOSPI" if y[4] == "K" else "KOSDAQ"]; ds_ = sorted(idx)
    if ASOF in idx and len(ds_) >= 6:
        i0 = ds_.index(ASOF)
        res["rs1"] = round(res["chg"] - (idx[ASOF] / idx[ds_[i0-1]] - 1) * 100, 2)
        res["rs5"] = round(res["ret5"] - (idx[ASOF] / idx[ds_[i0-5]] - 1) * 100, 2) if res["ret5"] is not None else None
    w = weekly(px); wc = [b[4] for b in w]; wr = rsi(wc); ws = sma(wr, 9)
    prov = is_prov(w[-1][0], ASOF)
    dr = rsi(cl); dsg = sma(dr, 6)
    res["drsi"] = round(dr[-1], 1) if dr[-1] is not None else None
    res["dsig"] = round(dsg[-1], 1) if dsg[-1] is not None else None
    res["dcross"] = bool(len(d) > 2 and dr[-1] and dsg[-1] and dr[-2] and dsg[-2] and dr[-1] > dsg[-1] and dr[-2] <= dsg[-2])
    res["bull"] = d[-1][4] > d[-1][1]
    if len(w) < 30 or wr[-1] is None or len(d) < 70: res["st"] = "short"; return res
    res["st"] = "ok"
    ci = len(w) - 2 if prov else len(w) - 1
    res["wrsi"] = round(wr[-1], 1); res["wrsi_c"] = round(wr[ci], 1); res["wsig"] = round(ws[-1], 1) if ws[-1] else None
    # A형: 완료 주봉 RSI가 최근 N주 안에 50 상향 돌파 후 50 위 유지 (또는 이번 주 잠정 돌파)
    cross_w = None
    for k in range(ci, ci - PROP["a_lookback_w"], -1):
        if wr[k] is not None and wr[k-1] is not None and wr[k] > 50 >= wr[k-1]: cross_w = k; break
    if cross_w is not None and not wr[ci] > 50: cross_w = None
    prov_cross = prov and wr[-1] > 50 >= wr[ci]
    kx = cross_w if cross_w is not None else (len(w) - 1 if prov_cross else None)
    a = None
    if kx is not None:
        pre = [x for x in wr[max(0, kx-13):kx] if x is not None]
        lowrec = bool(pre) and min(pre) <= PROP["a_low_rsi"]
        a = {"wk": w[kx][0], "prov": cross_w is None, "pdip": bool(prov and cross_w is not None and wr[-1] <= 50),
             "low": round(min(pre), 1) if pre else None, "ok": bool(lowrec and wr[-1] <= PROP["a_max_rsi"])}
    res["A"] = a
    # C형: 직전 박스 상단 돌파 + 거래대금 동반 + 추격 아님
    c = None; nb = PROP["c_box_days"]
    if len(d) > nb + 6:
        box = d[-(nb+5):-5]; box_hi = max(b[2] for b in box); box_dt = max(box, key=lambda b: b[2])[0]
        brk = [i for i in range(len(d)-5, len(d)) if d[i][4] > box_hi]
        if brk:
            i = brk[0]; tvb = sum(b[4] * b[5] for b in d[i-20:i]) / 20 / 1e8
            ext = (cl[-1] / box_hi - 1) * 100; after = d[i+1:]
            c = {"box": box_hi, "box_dt": box_dt, "brk": d[i][0], "tvx": round(d[i][4] * d[i][5] / 1e8 / tvb, 2) if tvb else None, "ext": round(ext, 1),
                 "retest": bool(after and min(b[3] for b in after) <= box_hi * 1.02 and cl[-1] > box_hi), "hold": cl[-1] > box_hi}
            c["ok"] = bool(c["tvx"] and c["tvx"] >= PROP["c_vol_x"] and ext <= PROP["c_ext"] and c["hold"])
    res["C"] = c
    # 저항 = 아직 넘지 못한 스윙 고점(일봉 ±5일, 주봉 ±2주) · 지지 = 최근 20일 스윙 저점 중 이후 깨지지 않은 것
    later_max = lambda dd: max([b[2] for b in d if b[0] > dd] + [b[2] for b in w if dd < b[0] < d[0][0]] or [0])
    later_min = lambda dd: min([b[3] for b in d if b[0] > dd] or [1e18])
    dh = [(v, dd, "일봉 스윙고점") for v, dd in pivots(d[-250:], "h", span=5) if later_max(dd) <= v]
    wh = [(v, dd, "주봉 스윙고점") for v, dd in pivots(w[-104:ci+1], "h", span=2) if later_max(dd) <= v]
    dl = [(v, dd, "일봉 스윙저점") for v, dd in pivots(d[-23:], "l", span=3, min_after=0) if later_min(dd) >= v]
    tr = [max(d[i][2], d[i-1][4]) - min(d[i][3], d[i-1][4]) for i in range(len(d)-14, len(d))]
    res["atr"] = round(sum(tr) / 14, 1)
    res["v20"] = v20; res["m20"] = sum(cl[-20:]) / 20; res["m60"] = sum(cl[-60:]) / 60
    lo1 = [v for v in dr[-10:] if v is not None]; lo0 = [v for v in dr[-30:-10] if v is not None]
    res["dlo"] = [round(min(lo0), 1), round(min(lo1), 1)] if lo0 and lo1 else None
    res["_res"] = sorted(dh + wh); res["_sup"] = sorted(dl); res["_last"] = d[-1]
    return res

def levels(x, kind):
    close = x["close"]
    if kind == "C" and not (x["C"]["brk"] == ASOF and x["C"]["ext"] <= 5): lo_e, hi_e = x["C"]["box"], x["C"]["box"] * 1.02
    else: lo_e = hi_e = close
    lo_e, hi_e = rup(lo_e), rup(hi_e)
    sups = [s for s in x["_sup"] if s[0] < lo_e * 0.995]
    if not sups: return {"err": "지지 저점 없음"}
    sv, sd, sk = max(sups, key=lambda s: s[0]); stop = rdn(sv * (1 - PROP["stop_buf"] / 100))
    out = {"e": [lo_e, hi_e], "stop": stop, "stop_b": f"{sd[4:6]}/{sd[6:]} {sk} {int(sv):,} 이탈", "stop_pct": round((hi_e - stop) / hi_e * 100, 1),
           "satr": round((hi_e - stop) / x["atr"], 2) if x.get("atr") else None}
    rs_ = [r for r in x["_res"] if r[0] > hi_e * 1.01]
    if not rs_: out["tp1"] = None; out["why"] = "위쪽 과거 고점 없음(신고가 영역) → 목표가 근거 미확보"; return out
    r1 = min(rs_, key=lambda r: r[0])
    out.update(tp1=rdn(r1[0]), tp1_b=f"{r1[1][2:4]}.{r1[1][4:6]}.{r1[1][6:]} {r1[2]}")
    out["up1"] = round((out["tp1"] / hi_e - 1) * 100, 1); out["r1"] = round((out["tp1"] - hi_e) / (hi_e - stop), 2)
    out["r_atr"] = round((out["tp1"] - hi_e) / max(hi_e - stop, x["atr"]), 2) if x.get("atr") else None
    r2s = [r for r in rs_ if r[0] > r1[0] * 1.03]
    if r2s:
        r2 = min(r2s, key=lambda r: r[0])
        out.update(tp2=rdn(r2[0]), tp2_b=f"{r2[1][2:4]}.{r2[1][4:6]}.{r2[1][6:]} {r2[2]}")
        out["up2"] = round((out["tp2"] / hi_e - 1) * 100, 1); out["r2"] = round((out["tp2"] - hi_e) / (hi_e - stop), 2)
    else: out["tp2"] = None
    return out

ORDER = {"S": 0, "A": 1, "B": 2}
def grade_one(x, kind):
    lv = levels(x, kind); fails = []
    if lv.get("err"): fails.append(lv["err"])
    else:
        if lv["stop_pct"] > PROP["max_stop_pct"]: fails.append(f"손절폭 {lv['stop_pct']}% > {PROP['max_stop_pct']:.0f}%")
        if lv.get("tp1") is None: fails.append(lv.get("why", "TP1 근거 없음"))
        else:
            if lv["up1"] < RULE["tp1"]: fails.append(f"TP1 상승여력 {lv['up1']}% < 10%")
            if lv["r1"] < RULE["r_min"]: fails.append(f"TP1 손익비 {lv['r1']}R < 2R")
            if lv.get("tp2") is None: fails.append("TP2 근거 고점 없음")
            elif lv["up2"] < RULE["tp2"]: fails.append(f"TP2 상승여력 {lv['up2']}% < 20%")
    # 주봉이 아직 안 끝난 상태의 RSI 50 '잠정' 돌파만으로는 A·S를 주지 않음(B까지) · 국내 1년 검증: 잠정 돌파 2,968건 중 주 마감 때 50 위 유지 59.4%(월요일 55.3%)
    if kind == "A" and x["A"].get("prov"): fails.append("주봉 RSI 50 돌파가 잠정(이번 주 마감 전) · 금요일 마감 확인 전까지 B")
    if kind == "A": trig = x["dcross"] and x["bull"]; trig_t = "일봉 RSI(14)가 Signal(6) 상향 돌파 + 양봉 마감"
    elif x["C"]["brk"] == ASOF and x["C"]["ext"] <= 5: trig = True; trig_t = "박스 상단 돌파 당일 종가(거래대금 동반)"
    else:
        dl_ = x["_last"]; box = x["C"]["box"]
        trig = dl_[3] <= box * 1.02 and dl_[4] > box and dl_[4] > dl_[1]; trig_t = "박스 상단까지 눌린 뒤 위에서 양봉 마감(리테스트)"
    return {"g": "B" if fails else ("S" if trig else "A"), "use": kind, "lv": lv, "fails": fails, "trig": bool(trig), "trig_t": trig_t}

def grade(x):
    kinds = [k for k in ("A", "C") if x.get(k) and x[k]["ok"]]
    best = None
    for k in kinds:
        r = grade_one(x, k)
        if best is None or (ORDER[r["g"]], -(r["lv"].get("r1") or 0)) < (ORDER[best["g"]], -(best["lv"].get("r1") or 0)): best = r
    best["kind"] = "+".join(kinds); return best

def series(px, nd=90, nw=52, asof=None):
    d = px["d"]; w = weekly(px)
    dr = rsi([b[4] for b in d]); dsg = sma(dr, 6); wr = rsi([b[4] for b in w]); ws = sma(wr, 9)
    rd = lambda v: None if v is None else round(v, 1)
    return {"d": [list(b) for b in d[-nd:]], "w": [list(b) for b in w[-nw:]], "dr": [rd(v) for v in dr[-nd:]], "ds": [rd(v) for v in dsg[-nd:]],
            "wr": [rd(v) for v in wr[-nw:]], "ws": [rd(v) for v in ws[-nw:]], "wprov": is_prov(w[-1][0], asof or ASOF)}

def hold(px, asof, us=False):
    """보유종목 레벨: 1차 지지=최근 5거래일 최저 · 1차 저항=최근 5거래일 고가 중 현재가+1% 위 최저 · 2차 지지=최근 8개 완료 주봉 저가 중 1차 지지×0.97 이하 최고 · 2차 저항=최근 4개 완료 주봉 고가 중 1차 저항×1.03 이상 최저"""
    d = px["d"]; w = weekly(px); prov = is_prov(w[-1][0], asof); ci = len(w) - 2 if prov else len(w) - 1
    cl = d[-1][4]; v20 = sum(b[5] for b in d[-21:-1]) / 20
    wr = rsi([b[4] for b in w]); ws = sma(wr, 9); dr = rsi([b[4] for b in d]); dsg = sma(dr, 6)
    def cdesc(b, prev):
        o, h, l, c = b[1:5]; r = h - l or 1
        return {"o": o, "h": h, "l": l, "c": c, "v": b[5], "dir": "양봉" if c > o else "음봉" if c < o else "보합", "body": round(abs(c - o) / r * 100),
                "uw": round((h - max(o, c)) / r * 100), "lw": round((min(o, c) - l) / r * 100),
                "gap": round((o / prev - 1) * 100, 2) if prev else None, "chg": round((c / prev - 1) * 100, 2) if prev else None, "dt": b[0]}
    s1b = min(d[-5:], key=lambda b: b[3]); s1 = (s1b[3], s1b[0]) if s1b[3] < cl else None
    rh = [(b[2], b[0]) for b in d[-5:] if b[2] > cl * 1.01]; r1 = min(rh) if rh else None
    wl = [(b[3], b[0]) for b in w[ci-7:ci+1] if s1 and b[3] <= s1[0] * 0.97]; s2 = max(wl) if wl else None
    wh2 = [(b[2], b[0]) for b in w[ci-3:ci+1] if r1 and b[2] >= r1[0] * 1.03]; r2 = min(wh2) if wh2 else None
    def wk_dt(v, side):
        for b in reversed(d):
            if (side == "l" and b[3] == v) or (side == "h" and b[2] == v): return b[0]
        return None
    if s2: s2 = (s2[0], wk_dt(s2[0], "l") or s2[1])
    if r2: r2 = (r2[0], wk_dt(r2[0], "h") or r2[1])
    if not r1:   # 최근 5일 고가가 모두 현재가 근처면 최근 4주 주봉 고가 중 가장 낮은 것
        wh1 = [(b[2], b[0]) for b in w[ci-3:ci+1] if b[2] > cl * 1.01]; r1 = min(wh1) if wh1 else None
    return {"close": cl, "asof": d[-1][0], "day": cdesc(d[-1], d[-2][4]), "w_last": cdesc(w[ci], w[ci-1][4]), "w_prov": cdesc(w[-1], w[ci][4]) if prov else None,
            "volx": round(d[-1][5] / v20, 2) if v20 else None, "v20": round(v20), "wrsi_c": round(wr[ci], 1), "wrsi_p": round(wr[-1], 1) if prov else None,
            "wsig": round(ws[-1], 1) if ws[-1] else None, "drsi": round(dr[-1], 1), "dsig": round(dsg[-1], 1), "dcross": bool(dr[-1] > dsg[-1] and dr[-2] <= dsg[-2]),
            "s1": s1, "s2": s2, "r1": r1, "r2": r2, "lc": rdn(s1[0] * 0.995, us) if s1 else None,
            "trend_w": "고점·저점 하락" if w[ci][2] < w[ci-1][2] and w[ci][3] < w[ci-1][3] else "고점·저점 상승" if w[ci][2] > w[ci-1][2] and w[ci][3] > w[ci-1][3] else "혼조",
            "m20": round(sum(b[4] for b in d[-20:]) / 20, 2), "m60": round(sum(b[4] for b in d[-60:]) / 60, 2), "s": series(px, asof=asof)}

def yahoo(t, tz="America/New_York"):
    """Yahoo 일봉. 날짜는 tz 기준(주식 = 뉴욕 현지일, 환율 KRW=X = UTC 날짜: 일봉 시각이 런던 0시라 뉴욕 기준이면 하루 앞당겨짐)"""
    u = f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(t, safe='=')}?range=2y&interval=1d"
    with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0 (JP SCREENING personal dashboard)"}), timeout=30) as r:
        j = json.loads(r.read())
    res = j["chart"]["result"][0]; q = res["indicators"]["quote"][0]; ET = ZoneInfo(tz)
    rows = []
    for i, ts in enumerate(res["timestamp"]):
        o, h, l, c, v = (q[k][i] for k in ("open", "high", "low", "close", "volume"))
        if None in (o, h, l, c): continue
        rows.append([dt.datetime.fromtimestamp(ts, ET).strftime("%Y%m%d"), round(o, 2), round(h, 2), round(l, 2), round(c, 2), int(v or 0)])
    return {"d": rows, "w": []}

# ---------------- 전수 스캔 ----------------
uni = [y[0] for y in kr["stocks"] if (y[3] or 0) >= 1000 and not y[1].endswith(("우", "우B", "우C")) and "스팩" not in y[1]]
cnt = defaultdict(int); rows, allx = [], {}
for c in uni:
    pp, fp = os.path.join(MM, "data/scr/px", c + ".json"), os.path.join(MM, "data/scr/fin", c + ".json")
    if not os.path.exists(pp): cnt["px_none"] += 1; continue
    try: x = analyze(c, J(pp), J(fp) if os.path.exists(fp) else None)
    except Exception as e: cnt["err"] += 1; print("[ERR]", c, e); continue
    allx[c] = x
    if x["st"] == "stale": cnt["px_stale"] += 1; continue
    cnt["px_ok"] += 1; cnt["g1_" + x["g1"]] += 1
    if x["g1"] != "pass": continue
    if x["st"] != "ok": cnt["w_short"] += 1; continue
    if x["tv20"] < PROP["min_tv20_eok"]: cnt["illiq"] += 1; continue
    if (x["ret5"] or 0) > PROP["hot_ret5"]: cnt["hot"] += 1; continue
    cnt["g2_pass"] += 1
    a_ok, c_ok = bool(x.get("A") and x["A"]["ok"]), bool(x.get("C") and x["C"]["ok"])
    cnt["patA"] += a_ok; cnt["patC"] += c_ok
    if not (a_ok or c_ok): cnt["nopat"] += 1; continue
    x["grade"] = grade(x); cnt["g" + x["grade"]["g"]] += 1; rows.append(x)
rows.sort(key=lambda x: (ORDER[x["grade"]["g"]], -(x["grade"]["lv"].get("r1") or 0), -x["mv"]))
print(f"[SCR] 기준일 {ASOF} · " + " · ".join(f"{k} {v}" for k, v in sorted(cnt.items())))

# ---------------- 종목별 투자자 수급 (네이버 증권: 외국인·기관·개인 순매수 수량, 최근 20거래일) ----------------
from concurrent.futures import ThreadPoolExecutor
NH = {"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X)", "Referer": "https://m.stock.naver.com/"}
def num_q(v):
    try: return int(str(v).replace(",", "").replace("+", ""))
    except Exception: return None
def flow(code):
    for i in range(2):
        try:
            with urllib.request.urlopen(urllib.request.Request(f"https://m.stock.naver.com/api/stock/{code}/trend?pageSize=20", headers=NH), timeout=15) as r:
                j = json.loads(r.read().decode("utf-8"))
            return code, [[x["bizdate"], num_q(x.get("foreignerPureBuyQuant")), num_q(x.get("organPureBuyQuant")), num_q(x.get("individualPureBuyQuant"))] for x in j][::-1]
        except Exception:
            time.sleep(0.5)
    return code, None
fcodes = list(dict.fromkeys(uni + CFG["hold_kr"]))
t0 = time.time(); FLOW = {}
with ThreadPoolExecutor(max_workers=4) as ex:
    for code, rows_ in ex.map(flow, [] if os.environ.get("NO_NET") else fcodes):
        if rows_: FLOW[code] = rows_
json.dump({"asof": ASOF, "at": NOW.isoformat(timespec="minutes"), "src": "네이버 증권 투자자별 매매동향", "rows": FLOW},
          open(os.path.join(DOCS, "flow.json"), "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
print(f"[FLOW] 수급 {len(FLOW)}/{len(fcodes)} · {time.time() - t0:.0f}초")

# ---------------- 점수 (100점 만점, 가중치는 config.json score_w · 제안값) ----------------
W = CFG.get("score_w", {"fin": 20, "flow": 20, "chart": 25, "liq": 10, "trade": 25})
lin = lambda v, a, b: 0.0 if v is None else max(0.0, min(1.0, (v - a) / (b - a)))
def score(x):
    if x.get("st") != "ok": return None
    p = {}
    fi = x.get("fin")
    p["fin"] = W["fin"] * (0.25 * lin(fi["sy"], 0, 30) + 0.40 * (1.0 if fi["turn"] else lin(fi["oy"], 0, 50)) + 0.35 * lin(fi["dm"], 0, 3)) if fi else 0.0
    fl, v20 = FLOW.get(x["c"]), x.get("v20") or 0
    if fl and len(fl) >= 5 and v20:
        f5 = sum(r[1] or 0 for r in fl[-5:]) / v20; o5 = sum(r[2] or 0 for r in fl[-5:]) / v20
        def streak(k):
            n = 0
            for r in reversed(fl):
                if (r[k] or 0) > 0: n += 1
                else: break
            return n
        L, P = fl[-1], fl[-2]
        turn = ((L[1] or 0) > 0 > (P[1] or 0)) or ((L[2] or 0) > 0 > (P[2] or 0))
        p["flow"] = W["flow"] * (0.50 * lin(f5, -0.3, 0.3) + 0.35 * lin(o5, -0.3, 0.3) + 0.15 * (1.0 if streak(1) >= 3 or streak(2) >= 3 or turn else 0.0))
        x["f5"], x["o5"] = round(f5, 3), round(o5, 3)
    else: p["flow"] = None
    a_ok, c_ok, wr = bool(x.get("A") and x["A"]["ok"]), bool(x.get("C") and x["C"]["ok"]), x["wrsi_c"]
    wk = 1.0 if (a_ok or c_ok) else 0.7 if 50 < wr <= 65 else 0.6 if 45 <= wr <= 50 else 0.3 if wr > 65 else 0.2
    dk = (0.6 if x["dcross"] and (x["drsi"] or 0) < 50 else 0.4 if (x["drsi"] or 0) > (x["dsig"] or 0) else 0.0) + (0.4 if x.get("dlo") and x["dlo"][1] > x["dlo"][0] else 0.0)
    tk = (0.5 if x["close"] > x["m20"] else 0.0) + (0.5 if x["m20"] > x["m60"] else 0.0)
    p["chart"] = W["chart"] * (0.4 * wk + 0.4 * min(1.0, dk) + 0.2 * tk)
    p["liq"] = W["liq"] * (0.6 * lin(x["tv20"], 10, 50) + 0.4 * lin(x.get("tvx"), 0.8, 1.5))
    try: lv = levels(x, "C" if c_ok and not a_ok else "A")
    except Exception: lv = {"err": "계산 불가"}
    p["trade"] = 0.0 if lv.get("err") or lv.get("tp1") is None else W["trade"] * (0.32 * lin(lv["up1"], 0, 10) + 0.36 * lin(lv["r1"], 0, 2) + 0.16 * lin(lv.get("satr"), 0.3, 1) + 0.16 * lin(lv.get("up2"), 0, 20))
    if p["trade"] and lv.get("stop_pct", 0) > PROP["max_stop_pct"]: p["trade"] *= 0.5   # 손절폭이 너무 넓으면 손익비가 좋아도 절반만
    x["lv_all"] = lv
    pen = -10.0 if (x.get("ret5") or 0) > PROP["hot_ret5"] else 0.0
    have = [k for k in W if p.get(k) is not None]; cap = sum(W[k] for k in have)
    t = max(0.0, min(100.0, sum(p[k] for k in have) / cap * 100 + pen)) if cap else None
    return {"t": None if t is None else round(t, 1), "p": {k: (None if v is None else round(v, 1)) for k, v in p.items()}, "pen": pen}
for x in allx.values():
    try: x["sc"] = score(x)
    except Exception as e: x["sc"] = None; print("[SC]", x["c"], e)
for x in rows: x["sc"] = allx[x["c"]].get("sc")
rows.sort(key=lambda x: (ORDER[x["grade"]["g"]], -((x.get("sc") or {}).get("t") or 0)))

KEEP = ("c", "n", "mkt", "sec", "mv", "close", "chg", "tv20", "volx", "tvx", "ret5", "rs1", "rs5", "wrsi", "wrsi_c", "wsig", "drsi", "dsig", "dcross", "bull", "fin", "A", "C", "atr", "sc", "f5", "o5")
cands = []
for x in rows:
    y = {k: x.get(k) for k in KEEP}; g = x["grade"]
    y.update(g=g["g"], kind=g["kind"], use=g["use"], lv=g["lv"], fails=g["fails"], trig=g["trig"], trig_t=g["trig_t"])
    y["s"] = series(J(os.path.join(MM, "data/scr/px", x["c"] + ".json")))
    cands.append(y)

# A형 직전 관찰: 실적·거래대금 통과, 주봉 RSI 45~50
graded = {x["c"] for x in rows}
watch = sorted([{"c": c, "n": x["n"], "sec": x["sec"], "wrsi": x["wrsi"], "wrsi_c": x["wrsi_c"], "close": x["close"], "chg": x["chg"], "dcross": x["dcross"]}
                for c, x in allx.items() if x.get("st") == "ok" and x.get("g1") == "pass" and x["tv20"] >= PROP["min_tv20_eok"]
                and (x["ret5"] or 0) <= PROP["hot_ret5"] and c not in graded and 45 <= x["wrsi"] <= 50], key=lambda z: -z["wrsi"])[:15]

# 업종 상대강도 (KOSPI 대비, 유니버스 안 구성 종목 시총가중)
i0 = ks.index(ASOF)
k1 = (ihist["KOSPI"][ASOF] / ihist["KOSPI"][ks[i0-1]] - 1) * 100; k5 = (ihist["KOSPI"][ASOF] / ihist["KOSPI"][ks[i0-5]] - 1) * 100
q1 = (ihist["KOSDAQ"][ASOF] / ihist["KOSDAQ"][ks[i0-1]] - 1) * 100; q5 = (ihist["KOSDAQ"][ASOF] / ihist["KOSDAQ"][ks[i0-5]] - 1) * 100
sec = defaultdict(lambda: [0.0, 0.0, 0.0, 0])
for x in allx.values():
    if x.get("st") in ("ok", "short") and x.get("ret5") is not None:
        s = sec[x["sec"]]; s[0] += x["mv"] * x["chg"]; s[1] += x["mv"] * x["ret5"]; s[2] += x["mv"]; s[3] += 1
sectors = sorted([{"n": n, "k": k, "r1": round(a1 / ws_, 2), "r5": round(a5 / ws_, 2), "rs1": round(a1 / ws_ - k1, 2), "rs5": round(a5 / ws_ - k5, 2)}
                  for n, (a1, a5, ws_, k) in sec.items() if k >= 3], key=lambda s: -s["rs5"])

# 종목 검사용 전체 표 (몇 단계까지 통과했는지)
def stage(x):
    if x.get("st") == "stale": return 0, "12/8 시세 미반영(데이터 지연)"
    if x.get("g1") != "pass": return 0, "실적 Gate " + ("미검증(데이터 없음)" if x.get("g1") == "nodata" else "탈락")
    if x.get("st") != "ok": return 1, "주봉·일봉 이력 부족"
    if x["tv20"] < PROP["min_tv20_eok"]: return 1, f"20일 평균 거래대금 {x['tv20']}억 < {PROP['min_tv20_eok']}억"
    if (x["ret5"] or 0) > PROP["hot_ret5"]: return 1, f"5일 +{x['ret5']}% 과열"
    if x["c"] not in graded: return 2, "A형·C형 미충족"
    g = x["grade"]
    return (3 if g["g"] == "B" else 4 if g["g"] == "A" else 5), ("B: " + " · ".join(g["fails"]) if g["g"] == "B" else f"{g['g']}등급")
ALL = []
for c, x in allx.items():
    st, why = stage(x)
    ALL.append({"c": c, "n": x["n"], "sec": x["sec"], "st": st, "why": why, "close": x.get("close"), "chg": x.get("chg"), "g1": x.get("g1"), "fin": x.get("fin"),
                "tv20": x.get("tv20"), "ret5": x.get("ret5"), "wrsi": x.get("wrsi"), "wrsi_c": x.get("wrsi_c"), "drsi": x.get("drsi"), "dsig": x.get("dsig"),
                "dcross": x.get("dcross"), "A": bool(x.get("A") and x["A"]["ok"]), "C": bool(x.get("C") and x["C"]["ok"]), "sc": x.get("sc"),
                "f5": x.get("f5"), "o5": x.get("o5"), "lv": {k: (x.get("lv_all") or {}).get(k) for k in ("tp1", "up1", "r1", "stop", "satr")} if x.get("lv_all") else None})
top = sorted([r for r in ALL if r["sc"] and r["sc"]["t"] is not None], key=lambda r: -r["sc"]["t"])[:15]

# ---------------- 보유종목용 미국 일봉 (화면에서 직접 추가할 수 있게 시총 상위 N + 설정 종목) ----------------
# 국내 보유종목 분석은 화면이 JP INVESTMENT의 px/ 파일로 직접 계산 · 수량·평단은 저장소에 올리지 않음
errs = []
fx = None
try: fx = next(i for i in J(os.path.join(MM, "docs/rates.json"))["items"] if i["code"] == "FX_USDKRW")
except Exception as e: errs.append(f"환율: {e}")
try: sq = J(os.path.join(MM, "docs/squeeze.json")); sqr = {r["t"]: r for r in sq["rows"]}
except Exception: sq, sqr = {}, {}
try: usm = J(os.path.join(MM, "docs/usmap.json"))["stocks"]
except Exception: usm = []
us_name = {x[0]: x[1] for x in usm}; us_sec = {x[0]: x[3] for x in usm}
us_list = list(dict.fromkeys(CFG["hold_us"] + [x[0] for x in sorted(usm, key=lambda x: -(x[2] or 0))[:CFG.get("us_top", 100)]]))
os.makedirs(os.path.join(DOCS, "us"), exist_ok=True)
us_idx = []
for t in ([] if os.environ.get("NO_NET") else us_list):
    try:
        px = yahoo(t.replace(".", "-"))
        if len(px["d"]) < 60: raise ValueError("일봉 부족")
        wk = weekly({"d": px["d"], "w": []})
        r = sqr.get(t) or {}
        out = {"n": us_name.get(t, t), "d": px["d"][-260:], "w": [b for b in wk if b[0] < px["d"][-260:][0][0]][-60:],
               "short": ({k: r.get(k) for k in ("si", "si_prev", "sichg", "dtc", "svr")} | {"si_date": sq.get("si_date"), "regsho_date": sq.get("regsho_date")}) if r else None}
        json.dump(out, open(os.path.join(DOCS, "us", t + ".json"), "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
        us_idx.append([t, us_name.get(t, t), us_sec.get(t, "")])
    except Exception as e: errs.append(f"{t}: {e}")
    time.sleep(0.25)
json.dump(us_idx, open(os.path.join(DOCS, "us", "index.json"), "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
print(f"[US] 미국 일봉 {len(us_idx)}/{len(us_list)}")

# ---------------- 벤치마크 (포트폴리오 비교·베타·상관용) ----------------
# KOSPI·KOSDAQ = JP INVESTMENT 지수 이력(네이버) · S&P 500·원/달러 = Yahoo 일봉 종가(현지 날짜) · 무위험 금리 대용 = 국고채 3년
BENCH = os.path.join(DOCS, "bench.json")
try: bench_old = json.load(open(BENCH, encoding="utf-8"))
except Exception: bench_old = {}
bench = {"asof": ASOF, "at": NOW.isoformat(timespec="minutes"), "kospi": kr["ihist"]["KOSPI"], "kosdaq": kr["ihist"]["KOSDAQ"]}
for key, t, tz in (("spx", "^GSPC", "America/New_York"), ("usdkrw", "KRW=X", "UTC")):
    try:
        if os.environ.get("NO_NET"): raise RuntimeError("NO_NET")
        bench[key] = [[b[0], b[4]] for b in yahoo(t, tz)["d"]][-520:]
    except Exception as e:
        bench[key] = bench_old.get(key, []); errs.append(f"{t}: {e}")
try:
    rt = {i["code"]: i for i in J(os.path.join(MM, "docs/rates.json"))["items"]}
    bench["rf"] = {"kr3y": rt["KR3YT=RR"]["price"], "us3m": None, "at": rt["KR3YT=RR"].get("at")}
except Exception as e: bench["rf"] = bench_old.get("rf"); errs.append(f"금리: {e}")
json.dump(bench, open(BENCH, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
print(f"[BENCH] KOSPI {len(bench['kospi'])} · S&P500 {len(bench['spx'])} · 원/달러 {len(bench['usdkrw'])}")

# ---------------- 종목별 단계 이력 (관심종목 등급 변화 추적: 0~5단계, 3=B 4=A 5=S, - = 판정 안 함) ----------------
SH = os.path.join(DOCS, "stage_hist.json")
try: sh = json.load(open(SH, encoding="utf-8"))
except Exception: sh = {"d": [], "c": {}}
if ASOF not in sh["d"]:
    sh["d"].append(ASOF); sh["c"] = {c: v + "-" for c, v in sh["c"].items()}
k = sh["d"].index(ASOF); n = len(sh["d"])
today = {r["c"]: str(r["st"]) for r in ALL}
for c in set(sh["c"]) | set(today):
    v = sh["c"].get(c, "-" * n).ljust(n, "-"); sh["c"][c] = v[:k] + today.get(c, "-") + v[k + 1:]
KEEP_D = 120
if n > KEEP_D: sh["d"] = sh["d"][-KEEP_D:]; sh["c"] = {c: v[-KEEP_D:] for c, v in sh["c"].items()}
sh["c"] = {c: v for c, v in sh["c"].items() if v.strip("-")}
sh["at"] = NOW.isoformat(timespec="minutes")
json.dump(sh, open(SH, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
print(f"[STAGE] 단계 이력 {len(sh['d'])}일 · {len(sh['c'])}종목")
# 등급 사유 기록(승격·강등 이유 설명용): 오늘 B 이상이거나 어제 B 이상이던 종목만 · [단계, 사유, 일봉RSI, Signal, 완료 주봉RSI, TP1 손익비, A형, C형, 종가]
GW = os.path.join(DOCS, "grade_why.json")
try: gw = json.load(open(GW, encoding="utf-8"))
except Exception: gw = {}
ki = sh["d"].index(ASOF)
for r in ALL:
    v = sh["c"].get(r["c"], ""); prev = v[ki - 1] if ki > 0 and len(v) > ki - 1 else "-"
    if r["st"] >= 3 or (prev.isdigit() and int(prev) >= 3):
        rd = lambda x: None if x is None else round(x, 1)
        gw.setdefault(r["c"], {})[ASOF] = [r["st"], r["why"], rd(r["drsi"]), rd(r["dsig"]), rd(r["wrsi_c"]), (r["lv"] or {}).get("r1"), int(r["A"]), int(r["C"]), r["close"]]
keep = set(sh["d"]); gw = {c: {d: x for d, x in m.items() if d in keep} for c, m in gw.items()}; gw = {c: m for c, m in gw.items() if m}
json.dump(gw, open(GW, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
print(f"[WHY] 등급 사유 {len(gw)}종목")

# ---------------- 신호 기록·성과 ----------------
LOG = os.path.join(DOCS, "log.json")
try: lg = json.load(open(LOG, encoding="utf-8"))
except Exception: lg = {"rows": []}
have = {(r["d"], r["c"]) for r in lg["rows"]}
for x in cands:
    if (ASOF, x["c"]) in have or not x["lv"].get("e"): continue
    lv = x["lv"]
    lg["rows"].append({"d": ASOF, "c": x["c"], "n": x["n"], "g": x["g"], "kind": x["kind"], "e": lv["e"][1], "stop": lv.get("stop"), "tp1": lv.get("tp1"), "tp2": lv.get("tp2"), "sc": (x.get("sc") or {}).get("t")})
for r in lg["rows"]:
    try: d = J(os.path.join(MM, "data/scr/px", r["c"] + ".json"))["d"]
    except Exception: continue
    i = next((k for k, b in enumerate(d) if b[0] == r["d"]), None)
    if i is None: continue
    base = d[i][4]; nxt = d[i+1:i+11]; r["days"] = len(nxt)
    for h in (5, 10):
        if len(nxt) >= h: r[f"r{h}"] = round((nxt[h-1][4] / base - 1) * 100, 2)
    r["hit"] = None
    for b in nxt:   # 10거래일 안에 손절과 TP1 중 먼저 닿은 쪽 (같은 날 둘 다면 판단 불가)
        lo_hit = r.get("stop") and b[3] <= r["stop"]; hi_hit = r.get("tp1") and b[2] >= r["tp1"]
        if lo_hit and hi_hit: r["hit"] = "동시"; break
        if lo_hit: r["hit"] = "손절"; break
        if hi_hit: r["hit"] = "TP1"; break
lg["generated"] = NOW.isoformat(timespec="minutes")
# 점수 보정용: 매일 점수 상위 30종목과 그 뒤 5·10거래일 수익률 (가중치를 실제 성과로 다시 맞출 때 사용)
SLOG = os.path.join(DOCS, "score_log.json")
try: sl = json.load(open(SLOG, encoding="utf-8"))
except Exception: sl = {"rows": []}
if not any(r["d"] == ASOF for r in sl["rows"]):
    for r in sorted([r for r in ALL if r["sc"] and r["sc"]["t"] is not None], key=lambda r: -r["sc"]["t"])[:30]:
        sl["rows"].append({"d": ASOF, "c": r["c"], "n": r["n"], "t": r["sc"]["t"], "p": r["sc"]["p"], "e": r["close"]})
for r in sl["rows"]:
    try: d = J(os.path.join(MM, "data/scr/px", r["c"] + ".json"))["d"]
    except Exception: continue
    i = next((k for k, b in enumerate(d) if b[0] == r["d"]), None)
    if i is None: continue
    for h in (5, 10):
        if i + h < len(d): r[f"r{h}"] = round((d[i + h][4] / d[i][4] - 1) * 100, 2)
json.dump(sl, open(SLOG, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
json.dump(lg, open(LOG, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))

meta = {"asof": ASOF, "generated": NOW.isoformat(timespec="minutes"), "src_at": kr.get("generated"), "universe": len(uni), "cnt": dict(cnt), "prop": PROP, "rule": RULE,
        "kospi": [ihist["KOSPI"][ASOF], round(k1, 2), round(k5, 2)], "kosdaq": [ihist["KOSDAQ"][ASOF], round(q1, 2), round(q5, 2)], "d5": ks[i0-5],
        "fx": {"price": fx["price"], "at": fx["at"]} if fx else None, "errs": errs, "default_hold": {"kr": CFG["hold_kr"], "us": CFG["hold_us"]}}
meta["score_w"] = W
json.dump({"meta": meta, "cands": cands, "watch": watch, "sectors": sectors, "top": top},
          open(os.path.join(DOCS, "data.json"), "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
json.dump({"asof": ASOF, "rows": ALL}, open(os.path.join(DOCS, "all.json"), "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
print(f"[OUT] 후보 {len(cands)} · 관찰 {len(watch)} · 미국 일봉 {len(us_idx)} · 기록 {len(lg['rows'])}" + (f" · 오류 {errs[:5]}" if errs else ""))
