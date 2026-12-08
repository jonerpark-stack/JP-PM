"""임시 점검: 종목별 투자자 수급을 무료로 받을 수 있는 주소가 GitHub Actions에서 열리는지 확인 (확인 후 삭제)"""
import urllib.request
H = {"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X)", "Referer": "https://m.stock.naver.com/"}
for u in ["https://m.stock.naver.com/api/stock/252990/trend?pageSize=10",
          "https://m.stock.naver.com/api/stock/252990/investor?pageSize=10",
          "https://api.stock.naver.com/stock/252990/trend?pageSize=10",
          "https://finance.naver.com/item/frgn.naver?code=252990"]:
    try:
        with urllib.request.urlopen(urllib.request.Request(u, headers=H), timeout=15) as r:
            b = r.read(); enc = "euc-kr" if "finance.naver.com" in u else "utf-8"
            t = b.decode(enc, "replace")
            if "frgn" in u:
                i = t.find("2026.12.08"); t = t[i - 200:i + 1500] if i >= 0 else t[:800]
            print("OK", r.status, u, "\n", t[:1500].replace("\n", " "), "\n")
    except Exception as e:
        print("FAIL", u, e, "\n")
