# JP PM

국내 주식 1~2주 스윙 후보, 보유종목 매도 전략, 관심 종목·장기 스크리너를 보는 개인용 모바일 사이트입니다.
주소: https://jonerpark-stack.github.io/JP-PM/

## 하는 일
- **스크리닝**: 실적 Gate → 거래대금·과열 → A형(주봉 RSI 50 회복)/C형(박스 돌파) → 진입·손절·TP1·TP2·손익비 → S/A/B 등급
- **종목 검사**: 종목명을 넣으면 5단계 중 어디까지 통과했는지 표시
- **보유종목**: 일봉·주봉 캔들, 지지·저항, Loss Cut, 1·2차 매도 가격
- **관심종목**: 스윙·장기보유 관심 종목(공시·리포트·차트·스크리닝 단계) + 장기 스크리너(실적 관문 + 주봉 RSI × 시그널 9) · JP INVESTMENT 데이터를 같은 주소에서 읽음
- **성과**: 후보에 오른 날부터 10거래일 동안 TP1·손절 중 먼저 닿은 쪽과 5·10일 수익률 기록

## 데이터
- 시세·분기 실적·종목 목록·환율·미국 공매도: [JP INVESTMENT(my-market)](https://github.com/jonerpark-stack/my-market)가 매일 모은 파일을 그대로 읽음 (중복 수집 없음)
- 미국 보유종목 일봉: Yahoo
- 평일 20:10·20:40(한국시간) GitHub Actions가 자동 계산 → `docs/data.json`, `docs/all.json`, `docs/log.json`
- 수동 실행: **Actions → JP SCREENING 갱신 → Run workflow**

## 바꾸는 곳
- 보유 종목 목록: `config.json`의 `hold_kr`(국내 코드), `hold_us`(미국 티커)
- 제안 기준값(거래대금 하한 등): `config.json`의 `prop`
- 보유 수량·평단·예수금은 저장소에 올리지 않고 사이트의 **보유 입력**에서 넣습니다(그 기기 브라우저에만 저장).

규칙 계산 결과이며 매매 권고가 아닙니다.
