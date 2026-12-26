"""2027년 모의 계좌: 주간 확정 순위(data/wk/*.json.gz)와 일봉으로 규칙을 그대로 돌려 docs/paper.json 저장
A = 10등 안에서 무작위로 고른 계좌 500개의 분포, B = 1등부터 고른 계좌. 실제 선택이 A 분포의 어디쯤인지 보는 기준선
스윙 3 × 20% + 장투 1 × 30%, 현금은 자산의 5% 이상 남김, 주 1회 교체, 손절은 장중 저가가 닿으면 손절가(갭 하락이면 시가), 1주 단위
비용: 매수 0.1%, 매도 0.1% + 거래세 0.2% · 배당 제외
사용: python scraper/paper.py <my-market 경로>"""
import datetime as dt, glob, gzip, json, os, random, sys
START = "20270101"; N = 500; CAP = 1e7; BUY = .001; SELL = .003
WT = (.2, .2, .2, .3)

def simulate(days, wk, sig, px, seed=0, first=False, cap=CAP):
    """days: 거래일 목록, wk[날짜] = 그날 시가 매매에 쓸 주간 순위 키, sig[키] = {sw, lt: 순위순 상위 목록, sr, lr: {종목: 순위}, keep}
    px[종목] = {날짜: (시, 고, 저, 종, 전일 종가, 전일까지 ATR20)}. 돌려주는 값: 날짜별 자산, 매매 목록"""
    rnd = random.Random(seed); pos = [None] * 4; cash = E = cap; nav = []; tr = []; last = {}
    for i, d in enumerate(days):
        w = sig[wk[d]]; trade = i == 0 or wk[d] != wk[days[i - 1]]
        for k, p in enumerate(pos):
            b = p and px.get(p["c"], {}).get(d)
            if not b or not trade: continue
            n = i - p["i"]; r = w["lr" if k == 3 else "sr"].get(p["c"])
            if n >= (60 if k == 3 else 10) and (r is None or r > (w["keep"] if k == 3 else 20)): v = p["q"] * b[0] * (1 - SELL); cash += v; tr.append((p["c"], p["d"], d, v / p["v"] - 1, "교체", k)); pos[k] = None
        for k in range(4):
            if pos[k]: continue
            amt = min(WT[k] * E, cash - .05 * E)
            if amt < .05 * E: continue
            have = {p["c"] for p in pos if p}; C = []
            for c in w["lt" if k == 3 else "sw"][:10]:
                b = px.get(c, {}).get(d)
                if c in have or not b or not b[5] or b[0] >= 1.29 * b[4] or b[0] > amt: continue
                C.append((c, b))
            if not C: continue
            c, b = C[0] if first else rnd.choice(C); q = int(amt / b[0]); cost = q * b[0]
            st = b[0] * .8 if k == 3 else max(b[0] - 6 * b[5], b[0] * .7); cash -= cost; pos[k] = {"c": c, "q": q * (1 - BUY), "v": cost, "i": i, "d": d, "st": st}
        E = cash
        for k, p in enumerate(pos):
            if not p: continue
            b = px.get(p["c"], {}).get(d)
            if b and b[2] <= p["st"]:
                v = p["q"] * (min(b[0], p["st"]) if p["i"] < i else p["st"]) * (1 - SELL); cash += v; E += v; tr.append((p["c"], p["d"], d, v / p["v"] - 1, "손절", k)); pos[k] = None; continue
            if b: last[p["c"]] = b[3]
            E += p["q"] * last.get(p["c"], p["v"] / p["q"])
        nav.append(E)
    return nav, tr, pos

def main(mm):
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); J = lambda p: json.load(open(p, encoding="utf-8"))
    ks = [x for x in J(os.path.join(mm, "docs/krmkt.json"))["ihist"]["KOSPI"]]; sig = {}
    for f in sorted(glob.glob(os.path.join(root, "data/wk/*.json.gz"))):
        z = json.loads(gzip.open(f).read()); R = z["rows"]; a = lambda k: sorted([x for x in R if x.get(k)], key=lambda x: x[k])
        sig[z["asof"]] = {"sw": [x["c"] for x in a("sr")[:10]], "lt": [x["c"] for x in a("lr")[:10]], "sr": {x["c"]: x["sr"] for x in a("sr")}, "lr": {x["c"]: x["lr"] for x in a("lr")}, "keep": z["keep_lt"]}
    days = [x[0] for x in ks if x[0] >= START]; keys = sorted(sig); wk = {}
    for d in days:
        k = [x for x in keys if x < d]
        if k: wk[d] = k[-1]
    days = [d for d in days if d in wk]; out = {"start": START, "n": N, "at": dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).isoformat(timespec="minutes"), "d": days}
    if days:
        px = {}
        for c in {c for k in set(wk.values()) for c in sig[k]["sw"] + sig[k]["lt"]}:
            try: b = [x for x in J(os.path.join(mm, "data/scr/px", c + ".json")).get("d") or [] if x[4] and x[4] > 0]
            except Exception: continue
            m = {}
            for i in range(1, len(b)):
                if b[i][0] < START or not b[i][1] or not b[i][5]: continue
                t = [max(b[j][2] or b[j][4], b[j - 1][4]) - min(b[j][3] or b[j][4], b[j - 1][4]) for j in range(max(1, i - 20), i)]
                m[b[i][0]] = (b[i][1], b[i][2] or b[i][4], b[i][3] or b[i][4], b[i][4], b[i - 1][4], sum(t) / len(t) if len(t) >= 10 else 0)
            px[c] = m
        A = [simulate(days, wk, sig, px, s)[0] for s in range(N)]; bn, bt, bp = simulate(days, wk, sig, px, 0, True); q = lambda i, p: sorted(a[i] for a in A)[round(p * (N - 1))]
        pct = lambda v: round((v / CAP - 1) * 100, 2); k0 = [x[1] for x in ks if x[0] < days[0]][-1]; kd = dict((x[0], x[1]) for x in ks)
        out.update({"p": {str(int(p * 100)): [pct(q(i, p)) for i in range(len(days))] for p in (.05, .1, .5, .9, .95)}, "b": [pct(v) for v in bn], "k": [round((kd[d] / k0 - 1) * 100, 2) for d in days], "bt": [[t[0], t[1], t[2], round(t[3] * 100, 1), t[4]] for t in bt], "bp": [[p["c"], p["d"]] if p else None for p in bp]})
    json.dump(out, open(os.path.join(root, "docs/paper.json"), "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":")); print("[PAPER] 거래일", len(days), "주간 순위", len(sig))
if __name__ == "__main__": main(sys.argv[1])
