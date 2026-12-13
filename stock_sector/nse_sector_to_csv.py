"""
Build sectors.csv on YOUR OWN computer (NSE blocks Google Cloud, not home internet).

Needs only Python 3 (already on a Mac); nothing to install. In Terminal:

    python3 nse_sector_to_csv.py

It downloads NSE's equity list (with ISINs), then asks NSE for each stock's
4-level classification, about 1 stock a second (around 40 minutes for ~2,400
stocks). Keep the laptop awake. Output: sectors.csv in the same folder, with
columns ISIN_NUMBER, SYMBOL, MACRO_SECTOR, SECTOR, INDUSTRY, BASIC_INDUSTRY.

If it stops (sleep, Wi-Fi), run it again: stocks already in sectors.csv are skipped.
Test with a few stocks first:  python3 nse_sector_to_csv.py TCS RELIANCE INFY

Then load the file into BigQuery from Cloud Shell:
    python3 stock_sector/main.py load-file ~/sectors.csv
"""

import csv
import http.cookiejar
import io
import json
import os
import sys
import time
import urllib.parse
import urllib.request

EQUITY_LIST = "https://archives.nseindia.com/content/equities/EQUITY_L.csv"
NSE_HOME = "https://www.nseindia.com/"
NSE_QUOTE = "https://www.nseindia.com/api/quote-equity?symbol="
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sectors.csv")
FIELDS = ["ISIN_NUMBER", "SYMBOL", "MACRO_SECTOR", "SECTOR", "INDUSTRY", "BASIC_INDUSTRY"]
NSE_KEYS = {"MACRO_SECTOR": "macro", "SECTOR": "sector",
            "INDUSTRY": "industry", "BASIC_INDUSTRY": "basicIndustry"}
HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
}
PAUSE = 1.0


class Nse:
    def __init__(self):
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def get(self, url, referer=None):
        req = urllib.request.Request(url, headers={**HEADERS, **({"Referer": referer} if referer else {})})
        with self.opener.open(req, timeout=30) as r:
            return r.read()

    def warm_up(self):
        self.get(NSE_HOME)

    def classification(self, symbol):
        url = NSE_QUOTE + urllib.parse.quote(symbol)
        for attempt in range(3):
            try:
                time.sleep(PAUSE)
                data = json.loads(self.get(url, f"{NSE_HOME}get-quotes/equity?symbol={symbol}"))
                return parse(data)
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    return None
                self.warm_up()                     # cookies expired or busy: refresh, wait, retry
                time.sleep(2 ** (attempt + 1))
            except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
                time.sleep(2 ** (attempt + 1))
        return "FAILED"


def parse(data):
    info = (data or {}).get("industryInfo") or {}
    out = {k: (info.get(v) or "").strip() for k, v in NSE_KEYS.items()}
    return out if any(out.values()) else None


def equity_list(nse):
    text = nse.get(EQUITY_LIST).decode("utf-8-sig")
    rows = csv.DictReader(io.StringIO(text))
    out = []
    for r in rows:
        r = {k.strip(): (v or "").strip() for k, v in r.items() if k}
        if r.get("SYMBOL") and r.get("ISIN NUMBER"):
            out.append((r["SYMBOL"], r["ISIN NUMBER"]))
    return out


def already_done(path=OUT):
    if not os.path.exists(path):
        return set()
    with open(path, newline="", encoding="utf-8") as f:
        return {r["ISIN_NUMBER"] for r in csv.DictReader(f)}


def main(symbols):
    nse = Nse()
    nse.warm_up()
    stocks = equity_list(nse)
    if symbols:
        wanted = {s.upper() for s in symbols}
        stocks = [s for s in stocks if s[0] in wanted]
    done = already_done()
    todo = [s for s in stocks if s[1] not in done]
    print(f"{len(stocks)} stocks on NSE's list, {len(done)} already in sectors.csv, {len(todo)} to fetch.")
    new_file = not os.path.exists(OUT)
    got = missing = failed = 0
    with open(OUT, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        if new_file:
            w.writeheader()
        for i, (symbol, isin) in enumerate(todo, 1):
            cls = nse.classification(symbol)
            if cls == "FAILED":
                failed += 1
            elif cls:
                w.writerow({"ISIN_NUMBER": isin, "SYMBOL": symbol, **cls})
                f.flush()
                got += 1
            else:
                missing += 1
            if i % 50 == 0 or i == len(todo):
                print(f"  {i}/{len(todo)} done: {got} classified, {missing} not classified by NSE, {failed} failed")
    print(f"Finished. File: {OUT}")
    if failed:
        print(f"{failed} stocks failed; run the script again to retry just those.")


if __name__ == "__main__":
    main(sys.argv[1:])
