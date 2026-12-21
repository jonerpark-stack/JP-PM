"""NH PLUG 연결 시험 — 공개 저장소라 로그에 계좌번호·금액·종목을 절대 찍지 않음(상태 코드·개수·필드 이름만)."""
import json, os, time, urllib.request, urllib.parse
KEY, SEC = os.environ.get("NH_APP_KEY", ""), os.environ.get("NH_APP_SECRET", "")
print(f"[NH] 키 {'있음' if KEY else '없음'} · 시크릿 {'있음' if SEC else '없음'} · 계좌 {'있음' if os.environ.get('NH_ACCOUNT') else '없음'}")
if not KEY: raise SystemExit(0)
def call(base, path, body=None, tok=None, form=None):
    url = base + path
    if form: url += "?" + urllib.parse.urlencode(form)
    h = {"Content-Type": "application/x-www-form-urlencoded" if form else "application/json; charset=utf-8"}
    if tok: h["Authorization"] = "Bearer " + tok
    req = urllib.request.Request(url, data=(b"" if form else json.dumps(body or {"Input_0": {}}).encode()), headers=h, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=20) as r: return r.status, json.loads(r.read().decode("utf-8", "replace") or "{}")
    except urllib.error.HTTPError as e:
        try: return e.code, json.loads(e.read().decode("utf-8", "replace") or "{}")
        except Exception: return e.code, {}
    except Exception as e: return None, {"err": type(e).__name__}
for base in ("https://api.n2plug.com:8443",):
    st, j = call(base, "/oauth2/token", form={"appkey": KEY, "appsecretkey": SEC, "grant_type": "client_credentials", "scope": "oob"})
    tok = j.get("access_token")
    print(f"[NH] 토큰 {base.split('//')[1]}: HTTP {st} · {'발급됨' if tok else '실패'} · 키 {sorted(k for k in j if k != 'access_token')} · 메시지 {j.get('rsp_msg') or j.get('error') or j.get('err') or ''}")
    if not tok: continue
    time.sleep(0.3); st, j = call(base, "/n2/acctinfo", tok=tok)
    accts = j.get("Output_0") or []
    print(f"[NH] 계좌 목록: HTTP {st} · {len(accts)}개 · 유형 {[a.get('acct_type') for a in accts]} · {j.get('rsp_msg', '')}")
    for a in accts:
        if a.get("acct_type") not in ("01", "02"): continue
        time.sleep(0.3)
        st, b = call(base, "/krstock/inquiry/v1/balance", {"Input_0": {"act_no": a["acct_no"], "bnc_bse_cd": "1", "ltg_aot_dit_cd": "9", "aet_bse": "2", "qut_dit_cd": "UNT", "aly_qut_cd": "2"}}, tok)
        o0, o1 = b.get("Output_0") or {}, b.get("Output_1") or []
        print(f"[NH] 국내 잔고(유형 {a.get('acct_type')}): HTTP {st} · 예수금 필드 {'있음' if 'dca' in o0 else '없음'} · 보유 {len(o1)}종목 · 필드 {sorted(o1[0])[:8] if o1 else []} · {b.get('rsp_msg', '')}")
