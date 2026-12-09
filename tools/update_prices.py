"""tickers.txt 의 종목들 + (선택) 시가총액 상위 종목들의 일봉(시/고/저/종/거래량)과 종목명을 받아 data/prices.json 으로 저장.
표준 라이브러리만 사용. 네이버 금융의 비공식 주소를 쓰므로 바뀌면 동작이 멈출 수 있음.

- tickers.txt 에 적은 종목: 항상 받음 (관심 종목, 400일치)
- 자동 종목(AUTO_PAGES): 코스피/코스닥 시가총액 상위를 받아 '후보 TOP 5' 검색 대상으로 씀 (250일치, "auto": true 표시)
  자동 종목 수집이 막혀도 tickers.txt 종목은 그대로 받아요. 끄려면 AUTO_PAGES 를 {} 로 바꾸세요."""
import json, re, sys, time, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "prices.json"
COUNT = 400        # tickers.txt 종목당 받아올 일봉 개수
AUTO_COUNT = 250   # 자동 종목당 받아올 일봉 개수 (파일이 너무 커지지 않게)
# 시가총액 순위 페이지 수 (1페이지 = 50종목). sosok: 0=코스피, 1=코스닥. 끄려면 {}
AUTO_PAGES = {0: 2, 1: 2}
UA = {"User-Agent": "Mozilla/5.0 (compatible; stock-lab/1.0)"}


def get(url, enc="utf-8"):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read().decode(enc, errors="replace")


def read_tickers():
    codes = []
    for line in (ROOT / "tickers.txt").read_text(encoding="utf-8").splitlines():
        code = line.split("#")[0].strip()
        if re.fullmatch(r"[0-9A-Z]{6}", code):
            codes.append(code)
    return codes


def parse_universe(html):
    """시가총액 순위 페이지 HTML 에서 {종목코드: 종목명} 을 뽑음"""
    out = {}
    for m in re.finditer(r'/item/main\.naver\?code=([0-9A-Z]{6})"[^>]*>([^<]+)</a>', html):
        name = m.group(2).strip()
        if name:
            out.setdefault(m.group(1), name)
    return out


def parse_universe_json(text):
    """모바일 네이버 시가총액 JSON 에서 {종목코드: 종목명} 을 뽑음 (HTML 이 막혔을 때 쓰는 두 번째 방법)"""
    j = json.loads(text)
    items = j.get("stocks") if isinstance(j, dict) else j
    out = {}
    for it in items or []:
        code = str(it.get("itemCode") or it.get("stockCode") or "")
        name = it.get("stockName") or it.get("name") or ""
        if re.fullmatch(r"[0-9A-Z]{6}", code) and name:
            out.setdefault(code, name)
    return out


def fetch_universe():
    out = {}
    for sosok, pages in AUTO_PAGES.items():
        market = "KOSPI" if sosok == 0 else "KOSDAQ"
        for page in range(1, pages + 1):
            found = {}
            # 방법 1: PC 네이버 금융 시가총액 페이지
            try:
                html = get(f"https://finance.naver.com/sise/sise_market_sum.naver?sosok={sosok}&page={page}", "euc-kr")
                found = parse_universe(html)
                if not found:
                    print(f"방법1 {market} {page}페이지: 0종목 (응답 {len(html)}자, 앞부분: {html[:120]!r})", file=sys.stderr)
            except Exception as e:
                print(f"방법1 실패 {market} {page}페이지: {e}", file=sys.stderr)
            # 방법 2: 모바일 네이버 JSON
            if not found:
                try:
                    txt = get(f"https://m.stock.naver.com/api/stocks/marketValue/{market}?page={page}&pageSize=50")
                    found = parse_universe_json(txt)
                    if not found:
                        print(f"방법2 {market} {page}페이지: 0종목 (응답 {len(txt)}자, 앞부분: {txt[:120]!r})", file=sys.stderr)
                except Exception as e:
                    print(f"방법2 실패 {market} {page}페이지: {e}", file=sys.stderr)
            print(f"UNIV {market} {page}페이지: {len(found)}종목")
            out.update({c: n for c, n in found.items() if c not in out})
            time.sleep(0.5)
    return out


def fetch_candles(code, count=COUNT):
    url = (f"https://fchart.stock.naver.com/sise.nhn?symbol={code}"
           f"&timeframe=day&count={count}&requestType=0")
    xml = get(url, "euc-kr")
    out = []
    for m in re.finditer(r'data="([^"]+)"', xml):
        p = m.group(1).split("|")
        if len(p) < 6:
            continue
        d = p[0]
        try:
            o, h, l, c, v = (int(float(x)) for x in p[1:6])
        except ValueError:
            continue
        if c <= 0:
            continue
        out.append([f"{d[:4]}-{d[4:6]}-{d[6:8]}", o, h, l, c, v])
    out.sort(key=lambda x: x[0])
    return out


def fetch_name(code):
    try:
        j = json.loads(get(f"https://m.stock.naver.com/api/stock/{code}/basic"))
        if j.get("stockName"):
            return j["stockName"]
    except Exception:
        pass
    try:
        j = json.loads(get(f"https://polling.finance.naver.com/api/realtime?query=SERVICE_ITEM:{code}"))
        return j["result"]["areas"][0]["datas"][0]["nm"]
    except Exception:
        return None


def main():
    old = {}
    if OUT.exists():
        try:
            old = json.loads(OUT.read_text(encoding="utf-8"))
        except Exception:
            old = {}
    result, ok = {}, 0

    pinned = read_tickers()
    for code in pinned:
        try:
            candles = fetch_candles(code, COUNT)
            if not candles:
                raise ValueError("받아온 일봉이 없음")
            name = fetch_name(code) or old.get(code, {}).get("name") or code
            result[code] = {"name": name, "candles": candles}
            ok += 1
            print(f"OK   {code} {name} {len(candles)}개 (마지막 {candles[-1][0]})")
        except Exception as e:
            print(f"FAIL {code}: {e}", file=sys.stderr)
            if code in old:
                result[code] = old[code]  # 실패하면 어제 데이터 유지
        time.sleep(0.5)

    # 자동 종목 (후보 찾기용)
    if AUTO_PAGES:
        universe = fetch_universe()
        if not universe:  # 목록을 못 받으면 어제 자동 종목을 그대로 이어 씀
            universe = {c: v.get("name", c) for c, v in old.items() if v.get("auto")}
            print(f"자동 종목 목록을 못 받아 어제 목록 {len(universe)}개로 이어서 진행", file=sys.stderr)
        auto_ok = 0
        for code, uname in universe.items():
            if code in result:  # tickers.txt 에 이미 있는 종목은 건너뜀
                continue
            try:
                candles = fetch_candles(code, AUTO_COUNT)
                if not candles:
                    raise ValueError("받아온 일봉이 없음")
                result[code] = {"name": uname, "candles": candles, "auto": True}
                auto_ok += 1
            except Exception as e:
                print(f"FAIL {code} {uname}: {e}", file=sys.stderr)
                if code in old:
                    result[code] = old[code]
            time.sleep(0.4)
        print(f"자동 종목 {auto_ok}/{len(universe)}개 받음")

    if ok == 0:
        print("받아온 종목이 하나도 없어서 저장하지 않습니다.", file=sys.stderr)
        sys.exit(1)
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps(result, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


if __name__ == "__main__":
    main()
