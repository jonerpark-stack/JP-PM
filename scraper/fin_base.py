"""DART 정기보고서에서 순위 계산에 쓰는 숫자만 뽑아 data/fin_base.json 으로 저장 (주 1회, .github/workflows/fin.yml)
원자료: eddmpython/dartlab-data (CC BY 4.0, DART OpenAPI 재무제표 원문) · 단위 억 원
저장: {종목: {"q": [분기 t = 연*4+분기-1 …], "op": [분기 영업이익 …], "av": 마지막 분기 접수일(점수에 쓰기 시작하는 날), "rno": 접수번호, "cfs": 연결이면 1, "ni","cfo","div","bb": 최근 1년, "np": [마지막 분기, 전년 같은 분기, 1이면 지배주주 몫·0이면 전체 순이익]}}
사용: python scraper/fin_base.py <parquet 폴더>   폴더를 안 주면 데이터셋을 직접 받음"""
import glob, json, os, re, sys, warnings
import numpy as np, pandas as pd
warnings.filterwarnings("ignore")
OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "fin_base.json")
Y0 = pd.Timestamp.now(tz="Asia/Seoul").year - 4
KEY = {"op": (["IS", "CIS"], ["OperatingIncomeLoss", "ProfitLossFromOperatingActivities"], r"영업이익|영업이익\(손실\)"),
       "nip": (["IS", "CIS"], ["ProfitLossAttributableToOwnersOfParent"], None),
       "ni": (["IS", "CIS"], ["ProfitLoss"], r"(당기|분기|반기)순이익(\(손실\))?"),
       "ta": (["BS"], ["Assets"], r"자산총계"),
       "cfo": (["CF"], ["CashFlowsFromUsedInOperatingActivities"], r"영업활동(으로인한)?현금흐름"),
       "div": (["CF"], ["DividendsPaidClassifiedAsFinancingActivities", "DividendsPaid"], r"배당금(의)?지급(액)?"),
       "bb": (["CF"], ["AcquisitionOfTreasuryShares", "PaymentsToAcquireOrRedeemEntitysShares"], r"자기주식(의)?취득")}
ACC = {a for _, ac, _ in KEY.values() for a in ac}
NM = re.compile("^(?:[IVXⅠ-Ⅻ\\d]+[.,]?)?(?:" + "|".join(p for _, _, p in KEY.values() if p) + ")$")
AMT = ["thstrm_amount", "thstrm_add_amount"]

def load(folder):
    if folder:
        return pd.concat([pd.read_parquet(f) for f in sorted(glob.glob(folder + "/dart_*.parquet")) if int(f[-12:-8]) >= Y0], ignore_index=True)
    from huggingface_hub import snapshot_download
    p = snapshot_download("eddmpython/dartlab-data", repo_type="dataset", allow_patterns=["dart/finance/*.parquet"], max_workers=6)
    fs = sorted(glob.glob(p + "/dart/finance/**/*.parquet", recursive=True)); L = []; bad = 0; print("파일", len(fs), flush=True)
    for f in fs:
        try:
            d = pd.read_parquet(f); d = d[pd.to_numeric(d.bsns_year, errors="coerce") >= Y0]
            a = d.account_id.astype(str).str.replace(r"^(ifrs-full|ifrs|dart)_", "", regex=True); n = d.account_nm.astype(str).str.replace(r"\s", "", regex=True)
            m = (a.isin(ACC) | n.str.match(NM)) & (d.sj_div.astype(str) != "SCE"); e = d[m][["bsns_year", "reprt_code", "fs_div", "sj_div", "rcept_no"] + AMT].copy()
            e["acc"], e["nm"], e["code"] = a[m], n[m], os.path.basename(f)[:6]; L.append(e)
        except Exception: bad += 1
    print("못 읽음", bad, flush=True); return pd.concat(L, ignore_index=True)

def build(Z):
    for c in AMT: Z[c] = pd.to_numeric(Z[c].astype(str).str.replace(",", ""), errors="coerce")
    Z["y"] = pd.to_numeric(Z.bsns_year).astype(int); Z["q"] = Z.reprt_code.astype(str).map({"11013": 1, "11012": 2, "11014": 3, "11011": 4}); Z = Z[Z.q.notna()].copy(); Z["q"] = Z.q.astype(int)
    nmc = Z.nm.astype(str).str.replace(r"^(?:[IVXⅠ-Ⅻ\d]+[.,]?)", "", regex=True); out = []
    for k, (sj, ac, pat) in KEY.items():
        a = Z.acc.values; p = np.full(len(Z), 9)
        for r, x in enumerate(ac): p[(a == x) & (p == 9)] = r
        if pat: p[(p == 9) & nmc.str.fullmatch(pat).fillna(False).values] = 5
        g = Z.sj_div.isin(sj).values & (p < 9); t = Z[g].copy(); t["p"] = p[g]; t["s"] = t.sj_div.map({s: i for i, s in enumerate(sj)}); t = t[t[AMT].notna().any(axis=1)]
        t = t.sort_values(["p", "s"], kind="stable").drop_duplicates(["code", "y", "q", "fs_div"]); t["k"] = k; out.append(t[["code", "y", "q", "fs_div", "rcept_no", "k"] + AMT])
    L = pd.concat(out); c = L[(L.k == "ta") & (L.fs_div == "CFS")][["code", "y", "q"]].drop_duplicates(); c["cfs"] = 1
    L = L.merge(c, how="left"); L = L[(L.fs_div == "CFS") == (L.cfs == 1)]                       # 연결 우선
    L["cum"] = np.where(L.q == 4, L.thstrm_amount, np.where(L.k.isin(["op", "nip", "ni"]), L.thstrm_add_amount.where(L.thstrm_add_amount.notna(), L.thstrm_amount.where(L.q == 1)), L.thstrm_amount))
    W = L.pivot_table(index=["code", "y", "q"], columns="k", values="cum", aggfunc="first"); W["rc"] = pd.to_datetime(L.groupby(["code", "y", "q"]).rcept_no.max().astype(str).str[:8], errors="coerce"); W["rno"] = L.groupby(["code", "y", "q"]).rcept_no.max().astype(str); W["cfs"] = L.groupby(["code", "y", "q"]).cfs.max().fillna(0); W = W.reset_index()
    for k in KEY:
        if k not in W: W[k] = np.nan
    q3 = L[L.k.isin(["nip", "ni"])].pivot_table(index=["code", "y", "q"], columns="k", values="thstrm_amount", aggfunc="first"); q3c = L[L.k.isin(["nip", "ni"])].pivot_table(index=["code", "y", "q"], columns="k", values="cum", aggfunc="first")
    W = W[W.ta.notna()].copy(); W["ni"] = W.nip.where(W.nip.notna(), W.ni); W["t"] = W.y * 4 + W.q - 1; S = W.set_index(["code", "y", "q"])
    at = lambda k, dy, q: S[k].reindex(pd.MultiIndex.from_arrays([W.code, W.y - dy, q])).values.astype(float)
    for k in ("ni", "cfo", "div", "bb"):
        z = k in ("div", "bb"); f = (lambda x: np.nan_to_num(np.abs(x))) if z else (lambda x: x)
        W[k + "_t"] = np.where(W.q == 4, f(W[k].values.astype(float)), f(at(k, 1, np.full(len(W), 4))) + f(W[k].values.astype(float)) - f(at(k, 1, W.q)))
    def nq(k, dy):                                                                                 # 분기 순이익: 1~3분기는 3개월 값, 4분기는 연간 - 3분기 누적
        ix = lambda q: pd.MultiIndex.from_arrays([W.code, W.y - dy, q]); g = lambda t, q: t[k].reindex(ix(q)).values.astype(float) if k in t else np.full(len(W), np.nan)
        return np.where(W.q == 4, g(q3c, W.q) - g(q3c, W.q - 1), g(q3, W.q))
    a, b, c0, d0 = nq("nip", 0), nq("nip", 1), nq("ni", 0), nq("ni", 1); own = np.isfinite(a) & np.isfinite(b); W["np0"], W["np1"], W["own"] = np.where(own, a, c0), np.where(own, b, d0), own.astype(int)
    W["op_q"] = np.where(W.q == 1, W.op, W.op - at("op", 0, W.q - 1))
    dl = pd.to_datetime(np.select([W.q == 1, W.q == 2, W.q == 3], [W.y.astype(str) + "-05-15", W.y.astype(str) + "-08-14", W.y.astype(str) + "-11-14"], (W.y + 1).astype(str) + "-03-31")); dl = pd.Series(dl, index=W.index)
    late = (W.rc - dl).dt.days; W["av"] = W.rc.where(~(late > 10), dl + pd.Timedelta(days=10)).fillna(dl + pd.Timedelta(days=10))    # 정정으로 접수일이 한참 뒤면 법정기한+10일
    W = W[(late > -60) | late.isna()].sort_values(["code", "t"]); r1 = lambda v: None if v is None or not np.isfinite(v) else round(v / 1e8, 1); R = {}
    for c, g in W.groupby("code"):
        g = g.tail(10); z = g.iloc[-1]
        R[c] = {"q": [int(x) for x in g.t], "op": [r1(x) for x in g.op_q], "av": z.av.strftime("%Y%m%d"), "rno": z.rno, "cfs": int(z.cfs), **{k: r1(z[k + "_t"]) for k in ("ni", "cfo", "div", "bb")}, "np": [r1(z.np0), r1(z.np1), int(z.own)]}
    return R

if __name__ == "__main__":
    R = build(load(sys.argv[1] if len(sys.argv) > 1 else None)); last = max(max(v["q"]) for v in R.values()); n = sum(v["q"][-1] == last for v in R.values())
    print("회사", len(R), "가장 최근 분기", f"{last // 4}년 {last % 4 + 1}분기", n)
    if len(R) < 1500: sys.exit("회사 수가 너무 적어 저장하지 않음")
    json.dump({"src": "eddmpython/dartlab-data (CC BY 4.0, DART OpenAPI)", "at": pd.Timestamp.now(tz="Asia/Seoul").strftime("%Y-%m-%d"), "c": R}, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    print("저장", os.path.getsize(OUT) // 1024, "KB")
