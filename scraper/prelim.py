"""잠정실적·손익구조 변동 공시의 영업이익과 최초 공개일(접수일)·접수번호를 data/prelim.json 으로 저장 (주 1회, fin.yml)
원자료: eddmpython/dartlab-data 의 dart/allFilings (CC BY 4.0, DART 공시 원문) 최근 110일
저장: {종목: {분기 t: [접수일, 접수번호, "P" 잠정실적 | "S" 손익구조 변동, 영업이익(억 원, S는 연간), 전년 값, (P만) 지배주주순이익, 전년 값, 1이면 지배주주 몫·0이면 전체 순이익]}} · 정정공시는 최초 공개일을 바꾸지 않으므로 제외
수집일(at)과 공개일은 따로 저장. 공개일이 확인되지 않은 실적에는 날짜를 만들지 않음
최근 며칠치 잠정실적은 rank.py가 my-market docs/dart.json(DART API, 10분마다)에서 fresh()로 더 받음
사용: python scraper/prelim.py [이미 추린 parquet(rows 열 포함)]"""
import datetime as dt, html, json, os, re, sys, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); OUT = os.path.join(ROOT, "data", "prelim.json"); R = "eddmpython/dartlab-data"; DAYS = 110
cell = lambda c: re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", c))).strip()
def table(raw):
    out = []
    for tr in re.findall(r"<tr.*?</tr>", raw, re.S | re.I):
        t = [c for c in (cell(c) for c in re.findall(r"<t[dhe][^>]*>(.*?)</t[dhe]>", tr, re.S | re.I)) if c]
        if t: out.append([c[:60] for c in t[:14]])
        if len(out) >= 26: break
    return out
def want(n): return (("잠정" in n and "실적" in n) or "손익구조" in n) and not re.search("자회사|정정|첨부", n)
def load():
    import pandas as pd
    from concurrent.futures import ThreadPoolExecutor
    from huggingface_hub import HfApi, hf_hub_download
    cut = (dt.datetime.now(dt.timezone(dt.timedelta(hours=9))) - dt.timedelta(days=DAYS)).strftime("%Y%m%d")
    fs = sorted(x.path for x in HfApi().list_repo_tree(R, repo_type="dataset", path_in_repo="dart/allFilings", recursive=False) if re.search(r"/(20\d{6})\.parquet$", x.path) and x.path[-16:-8] >= cut)
    def one(p):
        for k in range(4):
            try: d = pd.read_parquet(hf_hub_download(R, p, repo_type="dataset")); break
            except Exception:
                if k == 3: raise
                time.sleep(5 * (k + 1))
        d = d[d.corp_cls.isin(["Y", "K"])]; n = d.report_nm.astype(str).str.replace(r"\s", "", regex=True); d = d[[want(x) for x in n]]
        return [(r.stock_code, str(r.rcept_dt), str(r.rcept_no), r.report_nm, table(str(r.content_raw))) for r in d.itertuples()]
    with ThreadPoolExecutor(6) as ex: L = [x for a in ex.map(one, fs) for x in a]
    print("공시 파일", len(fs), fs[-1][-16:-8] if fs else "-", "잠정·손익구조", len(L), flush=True); return L, fs[-1][-16:-8] if fs else None

def val(s):
    s = s.strip()
    if not re.fullmatch(r"[-△▲(]?\s*[\d,]+(\.\d+)?\)?", s): return None
    v = float(re.search(r"[\d,]*\d(\.\d+)?", s).group(0).replace(",", "")); return -v if s[0] in "-△▲(" else v
def unit(t):
    m = re.search(r"단위\s*[:：]?\s*([^,)\]]+)", t); u = m.group(1).replace(" ", "") if m else ""
    return next((v for k, v in (("백만", 1e6), ("천만", 1e7), ("십억", 1e9), ("조원", 1e12), ("억", 1e8), ("천원", 1e3), ("원", 1.0)) if k in u), None)
def parse(nm, T):
    """(종류, 당기 영업이익, 전년 값, 연결 여부, 기간 표기)"""
    n = re.sub(r"\s", "", nm); txt = " | ".join(" ".join(x) for x in T); u = unit(txt); cur = yo = None; lab = ""
    if "손익구조" in n:
        k = "S"; m = re.search(r"재무제표의\s*종류\s+(\S+)", txt); cons = bool(m and "연결" in m.group(1))
        for x in T:
            if "영업이익" in x[0] and len(x) >= 3: cur, yo = val(x[1]), val(x[2]); break
    else:
        k = "P"; cons = "연결" in n; N = {}
        for i, x in enumerate(T):
            if "구분" in x[0].replace(" ", "") and i + 1 < len(T) and not lab: lab = " ".join(x[1:] + T[i + 1]).replace(" ", "")
            if "영업이익" in x[0] and len(x) >= 5 and cur is None:
                y = x[2 if "당해" in x[1] or "당기" in x[1] else 1:]; cur = val(y[0]); yo = val(y[4]) if len(y) >= 7 else val(y[3]) if len(y) >= 5 else None
            for key, pat in (("own", "지배"), ("all", "순이익")):
                if pat in x[0].replace(" ", "") and "순이익" in x[0].replace(" ", "") and len(x) >= 5 and key not in N and (key == "own" or "지배" not in x[0]):
                    y = x[2 if "당해" in x[1] or "당기" in x[1] else 1:]; N[key] = (val(y[0]), val(y[4]) if len(y) >= 7 else val(y[3]) if len(y) >= 5 else None)
    f = lambda v: None if v is None or u is None else round(v * u / 1e8, 2); np_ = [] if k == "S" else next(([f(v[0]), f(v[1]), int(q == "own")] for q in ("own", "all") for v in [N.get(q)] if v and None not in v), [])
    return k, f(cur), f(yo), cons, lab, np_

def fresh(items):
    """my-market docs/dart.json의 잠정실적 공시 → build()에 넣을 목록"""
    return [(x.get("code"), x["dt"], x["rno"], x["nm"], x["tbl"]) for x in items if x.get("cat") == "earn" and x.get("code") and x.get("tbl") and want(re.sub(r"\s", "", x["nm"]))]

def build(L, base):
    out, cnt = {}, {"표 없음": 0, "기준 다름": 0, "분기 확인 안 됨": 0}
    for code, d, rno, nm, T in sorted(L, key=lambda x: x[2]):
        code = str(code).zfill(6); b = base.get(code)
        if not b: continue
        k, cur, yo, cons, lab, np_ = parse(nm, T)
        if cur is None: cnt["표 없음"] += 1; continue
        if b.get("cfs") and not cons: cnt["기준 다름"] += 1; continue       # 연결 회사의 별도 잠정은 쓰지 않음
        D = dt.date(int(d[:4]), int(d[4:6]), int(d[6:8])); t = D.year * 4 + (D.month - 1) // 3 - 1 if k == "P" else (D.year - 1) * 4 + 3
        e = dt.date(t // 4 + (t % 4 == 3), (t % 4 * 3 + 3) % 12 + 1, 1) - dt.timedelta(days=1)
        if not 0 < (D - e).days <= 100: cnt["분기 확인 안 됨"] += 1; continue
        op = dict(zip(b["q"], b["op"])); a = [op.get(t - 4 - i) for i in range(1 if k == "P" else 4)]; f1 = None if any(v is None for v in a) else sum(a)
        near = yo is not None and f1 is not None and abs(yo - f1) <= max(.15 * abs(f1), 1.5); month = bool(re.search(r"\d월", lab)) and not re.search(r"분기|~|∼|[1-4]Q", lab)
        lq = k == "S" or bool(re.search(r"분기|[1-4]Q", lab)); ratio = yo is not None and f1 is not None and .5 <= abs(yo) / max(abs(f1), .1) <= 2
        if month or not (near or f1 is None or (lq and ratio)): cnt["분기 확인 안 됨"] += 1; continue
        out.setdefault(code, {}).setdefault(str(t), [d, rno, k, cur, yo] + np_)      # 접수번호 순서라 가장 먼저 나온 것만 남음
    return out, cnt

if __name__ == "__main__":
    base = json.load(open(os.path.join(ROOT, "data", "fin_base.json"), encoding="utf-8"))["c"]
    if len(sys.argv) > 1: import pandas as pd; z = pd.read_parquet(sys.argv[1]); z = z[z.rcept_dt.astype(str) >= "20260908"]; L = [(r.stock_code, str(r.rcept_dt), str(r.rcept_no), r.report_nm, json.loads(r.rows)) for r in z.itertuples() if want(re.sub(r"\s", "", r.report_nm))]; upto = max(x[1] for x in L)
    else: L, upto = load()
    out, cnt = build(L, base); old = {}
    try: old = json.load(open(OUT, encoding="utf-8"))["c"]
    except Exception: pass
    for c, m in old.items():                                                   # 예전에 확인한 최초 공개일은 바꾸지 않음(최근 6개 분기만 보관)
        for t, v in m.items():
            if t not in out.get(c, {}) or v[1] < out[c][t][1]: out.setdefault(c, {})[t] = v
    hi = max((int(t) for m in out.values() for t in m), default=0); out = {c: {t: v for t, v in m.items() if int(t) > hi - 6} for c, m in out.items()}
    print("종목", len(out), "제외", cnt, "공시 자료 마지막 날", upto)
    json.dump({"src": "eddmpython/dartlab-data (CC BY 4.0, DART)", "at": dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).isoformat(timespec="minutes"), "upto": upto, "c": out}, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
