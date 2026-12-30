"""NH투자증권(N2 PLUG) 잔고·체결 받아서 비밀번호로 잠근 뒤 docs/nh.json 으로 저장.
공개 저장소라서: 로그에는 성공 여부·개수·필드 이름만(계좌번호·금액·종목 X), 파일은 AES-256-GCM 암호문만.
키 = PBKDF2-SHA256(NH_VIEW_PW, salt "JP-PM:nh:v1", 600,000회) · 휴대폰이 같은 방식으로 키를 만들어 풂.
실패하면 기존 nh.json 을 건드리지 않음."""
import base64, json, os, re, sys, time, urllib.request, urllib.parse, urllib.error
from datetime import datetime, timedelta, timezone

BASE = "https://api.n2plug.com:8443"
KEY, SEC, PW, ACC = (os.environ.get(k, "") for k in ("NH_APP_KEY", "NH_APP_SECRET", "NH_VIEW_PW", "NH_ACCOUNT"))
OUT = os.path.join(os.path.dirname(__file__), "..", "docs", "nh.json")
STF = os.path.join(os.path.dirname(__file__), "..", "docs", "nh_st.json")   # 연동 상태(성공 여부·단계·HTTP 코드만, 개인정보 없음) → 화면 경고용
KST = timezone(timedelta(hours=9))
DAYS = 30          # 체결 조회 기간(달력일) · 평일만 하루씩 조회
IT, SALT = 600_000, b"JP-PM:nh:v1"

def log(*a): print("[NH]", *a, flush=True)

def status(ok, step="", http=None, why=""):
    """성공·실패를 남김 · 실패가 이어지면 처음 실패한 때(since)와 마지막 성공(last)을 유지"""
    now = datetime.now(KST).strftime("%Y-%m-%dT%H:%M")
    try: old = json.load(open(STF))
    except Exception: old = {}
    d = {"ts": now, "ok": bool(ok), "last": now if ok else old.get("last"), "since": None if ok else (old.get("since") or now), "step": step, "http": http, "why": why}
    with open(STF, "w") as fo: json.dump(d, fo, ensure_ascii=False)

def safe(t):
    """오류 문구에서 키·긴 숫자·긴 영숫자(토큰·계좌)를 가림"""
    t = str(t)
    for k in (KEY, SEC, PW, ACC):
        if k: t = t.replace(k, "***")
    return re.sub(r"[A-Za-z0-9+/=_-]{20,}|\d{6,}", "***", re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", t))).strip()[:240]

def errinfo(path, form=None):
    """실패 원인 구분용: 응답 서버·형식·문구만(가림 처리)"""
    url = BASE + path + ("?" + urllib.parse.urlencode(form) if form else "")
    h = {"Content-Type": "application/x-www-form-urlencoded" if form else "application/json; charset=utf-8"}
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=b"" if form else b'{"Input_0": {}}', headers=h, method="POST"), timeout=25) as r:
            return r.status, r.headers.get("Server"), r.headers.get("Content-Type"), "(성공 응답 본문은 안 찍음)"
    except urllib.error.HTTPError as e: return e.code, e.headers.get("Server"), e.headers.get("Content-Type"), safe(e.read().decode("utf-8", "replace"))
    except Exception as e: return None, None, None, type(e).__name__ + " " + safe(e)

def call(path, body=None, tok=None, form=None, cts=None):
    time.sleep(0.25)                                   # 유량 제한 초당 5건
    url = BASE + path + ("?" + urllib.parse.urlencode(form) if form else "")
    h = {"Content-Type": "application/x-www-form-urlencoded" if form else "application/json; charset=utf-8"}
    if tok: h["Authorization"] = "Bearer " + tok
    if cts: h["cts"] = cts
    data = b"" if form else json.dumps(body or {"Input_0": {}}).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=h, method="POST"), timeout=25) as r:
            return r.status, json.loads(r.read().decode("utf-8", "replace") or "{}"), r.headers
    except urllib.error.HTTPError as e:
        try: return e.code, json.loads(e.read().decode("utf-8", "replace") or "{}"), e.headers
        except Exception: return e.code, {}, {}
    except Exception as e:
        return None, {"err": type(e).__name__}, {}

def paged(path, body, tok, block="Output_0"):
    rows, cts, st, j = [], None, None, {}
    for _ in range(20):
        st, j, hd = call(path, body, tok, cts=cts)
        if st != 200: break
        b = j.get(block) or []
        rows += b if isinstance(b, list) else [b]
        flag, nxt = (hd.get("cts_flag") or "").strip(), (hd.get("cts") or "").strip()
        if not nxt or flag in ("", "N", "0"): break
        cts = nxt
    return st, j, rows

def n(v):
    try: return float(str(v).replace(",", "").strip() or 0)
    except Exception: return 0.0

def code(v):
    s = str(v or "").strip()
    return s[1:] if len(s) == 7 and s[0] in "AQJ" else s

def main():
    log(f"키 {'있음' if KEY else '없음'} · 시크릿 {'있음' if SEC else '없음'} · 열람 비밀번호 {'있음' if PW else '없음'}")
    if not (KEY and SEC and PW): return
    st, j, _ = call("/oauth2/token", form={"appkey": KEY, "appsecretkey": SEC, "grant_type": "client_credentials", "scope": "oob"})
    tok = j.get("access_token")
    log(f"토큰 HTTP {st} · {'발급됨' if tok else '실패'}")
    if not tok:
        time.sleep(1); a = errinfo("/oauth2/token", {"appkey": KEY, "appsecretkey": SEC, "grant_type": "client_credentials", "scope": "oob"}); log("진단 A 토큰 재요청(코드, 서버, 형식, 문구):", a)
        time.sleep(1); log("진단 B 키 없이 다른 주소(정상이면 401류):", errinfo("/n2/acctinfo"))
        m = str(a[3])
        status(False, "token", st, "ip" if "IGW40302" in m or "않은 IP" in m else "auth" if "IGW40301" in m else "key" if "IGW40031" in m or "IGW40032" in m else ""); return
    st, j, _ = call("/n2/acctinfo", tok=tok)
    live = [a for a in (j.get("Output_0") or []) if a.get("acct_type") in ("01", "02")]
    want = re.sub(r"\D", "", ACC)
    hit = [a for a in live if want and re.sub(r"\D", "", str(a.get("acct_no"))).startswith(want[:11])]
    pick = hit or live
    log(f"계좌 목록 HTTP {st} · 실계좌 {len(live)}개 · NH_ACCOUNT와 일치 {'예' if hit else '아니오(첫 실계좌 사용)'}")
    if not pick: status(False, "acct", st); return
    act = pick[0]["acct_no"]
    st, b, _ = call("/krstock/inquiry/v1/balance", {"Input_0": {"act_no": act, "bnc_bse_cd": "1", "ltg_aot_dit_cd": "9", "aet_bse": "2", "qut_dit_cd": "UNT", "aly_qut_cd": "2"}}, tok)
    o0 = b.get("Output_0") or {}
    o0 = o0[0] if isinstance(o0, list) and o0 else o0
    if st != 200 or not isinstance(o0, dict) or "dca" not in o0:
        log(f"잔고 HTTP {st} · 예수금 칸 없음 → 저장 안 함 · {b.get('rsp_msg', '')}"); status(False, "balance", st); return
    # 잔량수량(rsdl_qty) = 체결 기준 실제 보유 · 통합잔고(itg_bnc_qty)는 결제(D+2) 기준이라 오늘 산 건 0, 오늘 판 건 남아 있음 → 잔량 우선
    qty = lambda x: int(n(x.get("rsdl_qty")) if "rsdl_qty" in x else n(x.get("itg_bnc_qty")))
    hold = [[code(x.get("iem_cd")), (x.get("iem_nm") or "").strip(), qty(x), round(n(x.get("phs_pr")), 2), n(x.get("now_pr"))]
            for x in (b.get("Output_1") or []) if qty(x) > 0]
    o1 = b.get("Output_1") or []
    log("잔고 행별(통합>0, 잔량>0, 미결제>0, 매도금액>0):", [(n(x.get('itg_bnc_qty')) > 0, n(x.get('rsdl_qty')) > 0, n(x.get('ny_stl_qty')) > 0, n(x.get('sll_amt')) > 0) for x in o1])
    log(f"잔고 HTTP {st} · 보유 {len(hold)}종목 · 잔고 행 {len(o1)}개(통합잔고>0 {sum(n(x.get('itg_bnc_qty')) > 0 for x in o1)} · 잔량>0 {sum(n(x.get('rsdl_qty')) > 0 for x in o1)} · 매도금액>0 {sum(n(x.get('sll_amt')) > 0 for x in o1)})")
    today = datetime.now(KST).date()
    ex, ok_days, bad = [], [], 0
    for k in range(DAYS, -1, -1):
        d = today - timedelta(days=k)
        if d.weekday() >= 5: continue
        st, j, rows = paged("/krstock/inquiry/v1/dailyOrderExecution", {"Input_0": {"orr_dt": d.strftime("%Y%m%d"), "act_no": act, "orr_mkt_cd": "00", "ost_cns_dit": "1"}}, tok)
        if st != 200: bad += 1; continue
        ok_days.append(d.isoformat())
        for x in rows:
            q, nm = int(n(x.get("tot_cns_qty"))), x.get("sby_dit_cd_nm") or ""
            side = "s" if "매도" in nm else "b" if "매수" in nm else None
            if q <= 0 or not side: continue
            p = n(x.get("cns_avg_uit_pr")) or (n(x.get("cns_amt")) / q if q else 0)
            ex.append([d.isoformat(), int(n(x.get("itg_orr_no"))), code(x.get("iem_cd")), (x.get("iem_nm") or "").strip(), side, q, round(p, 2)])
    log(f"체결 조회 {len(ok_days)}일 성공 · {bad}일 실패 · 체결 {len(ex)}건(매수 {sum(e[4] == 'b' for e in ex)} · 매도 {sum(e[4] == 's' for e in ex)})")
    doc = {"ts": datetime.now(KST).strftime("%Y-%m-%dT%H:%M"), "asof": today.isoformat(),
           "cash": {"d0": n(o0.get("dca")), "d1": n(o0.get("nxt_dd_dca")), "d2": n(o0.get("nxt2_dd_dca"))},
           "tot": n(o0.get("tot_eal_amt")), "aet": n(o0.get("tot_aet_amt")), "hold": hold, "ex": ex, "days": ok_days}
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
    from cryptography.hazmat.primitives import hashes
    key = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=SALT, iterations=IT).derive(PW.encode("utf-8"))
    iv = os.urandom(12)
    ct = AESGCM(key).encrypt(iv, json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode(), None)
    with open(OUT, "w") as fo:
        json.dump({"v": 1, "kdf": "pbkdf2-sha256", "it": IT, "iv": base64.b64encode(iv).decode(), "ct": base64.b64encode(ct).decode()}, fo)
    log("암호화 저장 완료(docs/nh.json)"); status(True)

if __name__ == "__main__":
    try: main()
    except Exception as e: log("오류", type(e).__name__); status(False, "error", None, type(e).__name__); sys.exit(0)
