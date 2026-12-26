"""스윙·장투 순위: 백테스트로 정한 규칙(2026-12-26 확정)을 그대로 계산해 docs/rank.json(오늘 기준), docs/rank_wk.json(지난 주 마감 확정), docs/rank_log.json(주간 기록)으로 저장
사용: python scraper/rank.py <my-market 경로> [기준일 YYYYMMDD]
대상: 시총 1,000억·20일 평균 거래대금 10억 이상, 금융 제외, DART 재무 있음
스윙: 실적 = (1년 영업이익 증가액÷시총 순위 + 분기 영업이익 증가율 순위)/2, 추세 = (6개월 수익률 순위 + 52주 고점 근접 순위)/2, 점수 = 평균
     1그룹(분기 영업이익 증가 + 증가율 가속 + 공시 60일 안)이 항상 2그룹보다 앞
장투: ((1년 배당+자사주)÷시총 순위 + 60일 변동성 낮은 순위)/2, 순이익·영업현금흐름이 플러스가 아니면 환원 0점
가격은 순위·점수·비율만 공개 저장(일봉 원자료는 저장하지 않음)"""
import datetime as dt, json, os, sys
MM = sys.argv[1]; ARG = sys.argv[2] if len(sys.argv) > 2 else None
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); DOCS = os.path.join(ROOT, "docs")
KST = dt.timezone(dt.timedelta(hours=9)); NOW = dt.datetime.now(KST)
RULE = {"mv": 1000, "tv": 10, "age": 60, "buy": 10, "keep_sw": 20, "keep_lt": 0.15, "hold_sw": 10, "hold_lt": 60, "atr_x": 6, "stop_sw": 30, "stop_lt": 20}
FIN = {"은행", "증권", "생명보험", "손해보험", "카드", "기타금융", "창업투자"}
def J(p, d=None):
    try: return json.load(open(p, encoding="utf-8"))
    except Exception: return d
def W(p, x): json.dump(x, open(os.path.join(DOCS, p), "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
D = lambda s: dt.date(int(s[:4]), int(s[4:6]), int(s[6:8]))
def wkey(d): return d.isocalendar()[:2]

kr = J(os.path.join(MM, "docs/krmkt.json")); KS = [x for x in kr["ihist"]["KOSPI"]]; ASOF = ARG or max(x[0] for x in KS)
base = J(os.path.join(ROOT, "data/fin_base.json"))["c"]; ST = J(os.path.join(DOCS, "rank_state.json"), {}) or {}; FLOW = (J(os.path.join(DOCS, "flow.json"), {}) or {}).get("rows", {})

def bars(code):
    """일봉(거래정지일은 종가로 채움), 일봉 이전은 주봉"""
    j = J(os.path.join(MM, "data/scr/px", code + ".json"))
    if not j: return None, None
    fx = lambda b: [b[0]] + [v if v and v > 0 else b[4] for v in b[1:4]] + [b[4], b[5] or 0]
    d = [fx(b) for b in j.get("d") or [] if b[4] and b[4] > 0 and b[0] <= ASOF]
    return d, [fx(b) for b in j.get("w") or [] if b[4] and b[4] > 0 and d and b[0] < d[0][0]]

def yoy(a, b):
    if a is None or b is None: return None
    if b > 0: return max(-3.0, min(3.0, a / b - 1))
    return 2.0 if a > 0 else None                          # 흑자 전환은 +200%로 봄

def fund(code):
    """분기 영업이익 열: DART(정기보고서) + 더 최근 분기가 네이버(잠정실적 포함)에 있으면 이어 붙임"""
    b = base.get(code)
    if not b: return None
    op = {q: v for q, v in zip(b["q"], b["op"])}; last, av = b["q"][-1], b["av"]; src = "DART"
    if ARG and av > ARG: return None
    f = J(os.path.join(MM, "data/scr/fin", code + ".json"))
    if f and f.get("q") and not ARG:
        for q, v in zip(f["q"], f["op"]):
            if int(q[4:]) % 3 or v is None: continue
            t = int(q[:4]) * 4 + int(q[4:]) // 3 - 1
            if t == last + 1: last, src = t, "잠정·네이버"; op[t] = v
        if src != "DART":
            s = ST.setdefault("seen", {}).setdefault(code, {})
            if s.get("t") != last: s.update(t=last, d=ASOF)
            av = s["d"]
    y, m = int(ASOF[:4]), int(ASOF[4:6])
    if last < y * 4 + (m - 1) // 3 - 3: return None           # 1년 넘게 새 실적이 없으면 제외
    g = lambda k: op.get(last - k)
    t4 = lambda k: None if any(g(i) is None for i in range(k, k + 4)) else sum(g(i) for i in range(k, k + 4))
    a, p = t4(0), t4(4)
    return {"t": last, "av": av, "src": src, "opq": g(0), "opq1": g(4), "oy": yoy(g(0), g(4)), "oyp": yoy(g(1), g(5)), "tp": (g(5) or 0) <= 0 < (g(1) or 0), "dop": None if a is None or p is None else a - p,
            "ni": b["ni"], "cfo": b["cfo"], "ret": (b["div"] or 0) + (b["bb"] or 0)}

def rank(xs):
    """백분위 순위(동점은 평균 등수), 없는 값은 None"""
    v = sorted((x, i) for i, x in enumerate(xs) if x is not None); n = len(v); r = [None] * len(xs); k = 0
    while k < n:
        e = k
        while e + 1 < n and v[e + 1][0] == v[k][0]: e += 1
        for q in range(k, e + 1): r[v[q][1]] = ((k + e) / 2 + 1) / n
        k = e + 1
    return r
def mean(*a):
    a = [x for x in a if x is not None]; return sum(a) / len(a) if a else None

R = []; cnt = {"no_px": 0, "stale": 0, "small": 0, "fin": 0, "no_fund": 0}
for y in kr["stocks"]:
    c, n, mv, sec = y[0], y[1], y[3] or 0, y[5]
    if mv < (RULE["mv"] * .5 if ARG else RULE["mv"]) or c not in base: cnt["no_fund" if mv >= RULE["mv"] else "small"] += 1; continue
    if sec in FIN: cnt["fin"] += 1; continue
    d, w = bars(c)
    if not d or len(d) < 21: cnt["no_px"] += 1; continue
    if d[-1][0] != ASOF or d[-1][5] <= 0: cnt["stale"] += 1; continue
    cl = [b[4] for b in d]
    if ARG: mv = mv * cl[-1] / (y[6] or cl[-1])
    tv = sum(b[4] * b[5] for b in d[-20:]) / 20 / 1e8
    if mv < RULE["mv"] or tv < RULE["tv"]: cnt["small"] += 1; continue
    f = fund(c)
    if not f: cnt["no_fund"] += 1; continue
    hh = [b[2] for b in d[-252:]]; need = 252 - len(hh); wk = [b[2] for b in w[-(need // 5 + 1):]] if need > 0 and w else []
    m6 = cl[-1] / cl[-127] - 1 if len(cl) > 126 else None
    rr = [cl[i] / cl[i-1] - 1 for i in range(max(1, len(cl) - 60), len(cl))]; mu = sum(rr) / len(rr)
    vol = (sum((x - mu) ** 2 for x in rr) / (len(rr) - 1)) ** .5 if len(rr) >= 60 else None
    tr = [max(d[i][2], d[i-1][4]) - min(d[i][3], d[i-1][4]) for i in range(max(1, len(d) - 20), len(d))]
    age = (D(ASOF) - D(f["av"])).days
    fl = FLOW.get(c) or []; f20 = [round(sum((x[k] or 0) * cl[-1] for x in fl[-20:]) / 1e8) for k in (1, 2)] if len(fl) >= 15 else None
    R.append({"c": c, "n": n, "sec": sec, "close": cl[-1], "mv": round(mv), "tv": round(tv, 1), "atr": round(sum(tr) / len(tr) / cl[-1] * 100, 2), "age": age, "q": f"{f['t'] // 4}.{f['t'] % 4 + 1}Q", "src": f["src"],
              "opq": f["opq"], "opq1": f["opq1"], "oy": f["oy"], "oyp": f["oyp"], "tp": f["tp"], "dop": None if f["dop"] is None else f["dop"] / mv, "m6": m6, "hi": cl[-1] / max(hh + wk) if len(hh) >= 120 else None, "vol": vol,
              "sy": f["ret"] / mv if (f["ni"] or 0) > 0 and (f["cfo"] or 0) > 0 else None, "ret": f["ret"] / mv, "f20": f20, "hc": any(k in n for k in ("홀딩스", "지주"))})

for k in ("dop", "oy", "m6", "hi"):
    for x, v in zip(R, rank([x[k] for x in R])): x["r_" + k] = v
for x, a, b in zip(R, rank([x["sy"] for x in R]), rank([None if x["vol"] is None else -x["vol"] for x in R])): x["r_sy"], x["r_vol"] = a or 0.0, b
for x in R:
    im, px = mean(x["r_dop"], x["r_oy"]), mean(x["r_m6"], x["r_hi"])
    x["s"] = None if im is None or px is None else (im + px) / 2
    x["g"] = 1 if x["oy"] is not None and x["oyp"] is not None and x["oy"] > 0 and x["oy"] > x["oyp"] and x["age"] <= RULE["age"] else 2
    x["ls"] = None if x["r_vol"] is None else (x["r_sy"] + x["r_vol"]) / 2
sw = sorted([x for x in R if x["s"] is not None], key=lambda x: (x["g"], -x["s"], -x["mv"])); lt = sorted([x for x in R if x["ls"] is not None], key=lambda x: (-x["ls"], -x["mv"]))
for i, x in enumerate(sw): x["sr"] = i + 1
for i, x in enumerate(lt): x["lr"] = i + 1
p1 = lambda v, k=1: None if v is None else round(v * 100, k)
rows = [{"c": x["c"], "n": x["n"], "sec": x["sec"], "close": x["close"], "mv": x["mv"], "sr": x.get("sr"), "lr": x.get("lr"), "g": x["g"], "s": p1(x["s"]), "p": [None if x["r_" + k] is None else round(x["r_" + k] * 100) for k in ("dop", "oy", "m6", "hi")],
         "ls": p1(x["ls"]), "lp": [round(x["r_sy"] * 100), None if x["r_vol"] is None else round(x["r_vol"] * 100)], "oy": p1(x["oy"], 0), "oyp": p1(x["oyp"], 0), "tp": x["tp"], "op": [x["opq1"], x["opq"]], "q": x["q"], "age": x["age"], "src": x["src"],
         "m6": p1(x["m6"], 0), "hi": p1(x["hi"], 0), "ret": p1(x["ret"]), "vol": p1(x["vol"], 2), "atr": x["atr"], "f20": x["f20"], "hc": x["hc"]} for x in sorted(R, key=lambda x: (x.get("sr") or 9999, x.get("lr") or 9999))]
out = {"asof": ASOF, "at": NOW.isoformat(timespec="minutes"), "rule": RULE, "n_sw": len(sw), "n_lt": len(lt), "n_g1": sum(x["g"] == 1 for x in sw), "keep_lt": int(len(lt) * RULE["keep_lt"]), "rows": rows}
print(f"[RANK] 기준 {ASOF} · 스윙 {len(sw)} · 1그룹 {out['n_g1']} · 장투 {len(lt)} · 제외 {cnt}")
if ARG: json.dump(out, open(f"/tmp/rank_{ARG}.json", "w"), ensure_ascii=False); sys.exit()
if len(sw) < 200: print("[RANK] 대상이 너무 적어 저장하지 않음(기존 파일 유지)"); sys.exit()
old = J(os.path.join(DOCS, "rank_wk.json")); W("rank.json", out)
# 주 마감 확정: 기준일이 속한 주가 끝났을 때(금요일 마감, 또는 주말·다음 주로 넘어감 = 금요일이 휴장이면 목요일이 마지막 거래일)
fin_wk = D(ASOF).weekday() == 4 or NOW.weekday() >= 5 or wkey(NOW.date()) != wkey(D(ASOF))
if fin_wk and (not old or old["asof"] <= ASOF):
    keep = old.get("prev") if old and old["asof"] == ASOF else ({"asof": old["asof"], "r": {x["c"]: [x["sr"], x["lr"]] for x in old["rows"]}} if old else None)
    W("rank_wk.json", {**out, "prev": keep}); print("[RANK] 주간 확정 저장", ASOF)
    LG = J(os.path.join(DOCS, "rank_log.json")) or {"rows": []}
    if not any(r["d"] == ASOF for r in LG["rows"]):
        LG["rows"].append({"d": ASOF, "sw": [[x["c"], x["n"]] for x in sw[:10]], "lt": [[x["c"], x["n"]] for x in lt[:10]]}); W("rank_log.json", LG)
# 주간 기록 채우기: 다음 거래일 시가에 샀다고 보고 5·10·20거래일째 종가, 같은 기간 KOSPI(기준일 종가 → 같은 날 종가)
LG = J(os.path.join(DOCS, "rank_log.json")) or {"rows": []}; ks = dict(KS); PX = {}
for r in LG["rows"]:
    for key in ("sw", "lt"):
        res = {}
        for k in (5, 10, 20):
            v, e = [], None
            for c, _ in r[key]:
                if c not in PX: PX[c] = bars(c)[0] or []
                a = [b for b in PX[c] if b[0] > r["d"]]
                if len(a) >= k and a[0][1]: v.append(a[k-1][4] / a[0][1] - 1); e = a[k-1][0]
            if len(v) >= 7: res[str(k)] = [round(sum(v) / len(v) * 100, 2), round((ks[e] / ks[r["d"]] - 1) * 100, 2) if e in ks and r["d"] in ks else (r.get(key + "_r", {}).get(str(k)) or [0, None])[1]]
        r[key + "_r"] = {**r.get(key + "_r", {}), **res}
W("rank_log.json", LG); ST["at"] = NOW.isoformat(timespec="minutes"); W("rank_state.json", ST)
