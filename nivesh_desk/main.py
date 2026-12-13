"""
Dhamnal Wealth server: one small Cloud Run service that

  * serves the website in web/ (only after you sign in with your Google account),
  * reads your BigQuery prices and delivery data and hands them to the pages (/api/...),
  * adds live prices and index levels from Kite during market hours.

Your Google and Kite keys stay on the server; the pages never see them.

Secrets read (Secret Manager, project damnal-wealth):
  portal-session-key   signs the sign-in cookie (made by deploy.sh)
  kite-api-key         already used by your market data jobs
  kite-access-token    saved each morning by your Kite login page

Costs: BigQuery is read about once a day (when your daily job updates the price table)
and once after each cold start, about 140 MB each time, well inside the free 1 TB a month.
"""

import gzip
import hashlib
import hmac
import json
import math
import os
import threading
import time
from collections import deque
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import requests
from flask import Flask, Response, redirect, request, send_from_directory, session

IST = ZoneInfo("Asia/Kolkata")
PROJECT_ID = os.environ.get("GCP_PROJECT", "damnal-wealth")
PRICES = os.environ.get("PRICES_TABLE", f"{PROJECT_ID}.dw_kite_market_data.stocks_daily_price_adjusted")
DELIVERY = os.environ.get("DELIVERY_TABLE", f"{PROJECT_ID}.dw_kite_market_data.stocks_daily_delivery_master")
STOCK_LIST = os.environ.get("STOCK_LIST_TABLE", f"{PROJECT_ID}.dw_nse_kite_first_download.stocks_nse_kite_base_master")
HISTORY_DAYS = int(os.environ.get("HISTORY_DAYS", "800"))   # calendar days kept in memory (about 2 years)
KITE_LOGIN_URL = os.environ.get("KITE_LOGIN_URL", "")
WEB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")

# Index id used by the pages -> Kite instrument
INDICES = [
    ("nifty50", "NIFTY 50", "NSE:NIFTY 50"),
    ("sensex", "SENSEX", "BSE:SENSEX"),
    ("niftybank", "NIFTY BANK", "NSE:NIFTY BANK"),
    ("niftyit", "NIFTY IT", "NSE:NIFTY IT"),
    ("midcap", "NIFTY MIDCAP 100", "NSE:NIFTY MIDCAP 100"),
    ("vix", "INDIA VIX", "NSE:INDIA VIX"),
]

app = Flask(__name__, static_folder=None)
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
                  SESSION_COOKIE_SECURE=os.environ.get("LOCAL_TEST") != "1",
                  PERMANENT_SESSION_LIFETIME=timedelta(days=30))


# ---------------------------------------------------------------------------
# Secrets
# ---------------------------------------------------------------------------

_secret_cache = {}


def read_secret(name, max_age=600):
    """Secret Manager value, cached for max_age seconds. Env var NAME_WITH_UNDERSCORES wins (local testing)."""
    env = os.environ.get(name.upper().replace("-", "_"))
    if env:
        return env
    hit = _secret_cache.get(name)
    if hit and time.time() - hit[1] < max_age:
        return hit[0]
    from google.cloud import secretmanager
    client = secretmanager.SecretManagerServiceClient()
    value = client.access_secret_version(
        name=f"projects/{PROJECT_ID}/secrets/{name}/versions/latest").payload.data.decode().strip()
    _secret_cache[name] = (value, time.time())
    return value


def forget_secret(name):
    _secret_cache.pop(name, None)


# ---------------------------------------------------------------------------
# Sign-in: "Sign in with Google", only for the Google accounts in ALLOWED_EMAILS.
# (If GOOGLE_CLIENT_ID is not set, the older passcode page is used instead.)
# ---------------------------------------------------------------------------

GOOGLE_CLIENT_ID = os.environ.get("GOOGLE_CLIENT_ID", "").strip()
ALLOWED_EMAILS = {e.strip().lower() for e in os.environ.get("ALLOWED_EMAILS", "").split(",") if e.strip()}
_fails = deque()          # times of recent failed sign-ins
MAX_FAILS, FAIL_WINDOW = 10, 900


def passcode():
    return read_secret("portal-passcode", max_age=3600)


def session_key():
    """Key that signs the sign-in cookie. Secret portal-session-key (made by deploy.sh)."""
    try:
        return read_secret("portal-session-key", max_age=24 * 3600)
    except Exception:  # noqa: BLE001  (older setups: derive it from the passcode)
        return "nivesh-desk|" + passcode()


@app.before_request
def gate():
    app.secret_key = hashlib.sha256(session_key().encode()).digest()
    if request.path in ("/login", "/auth/google", "/healthz") or session.get("ok"):
        return None
    if request.path.startswith("/api/"):
        return json_response({"error": "login"}, 401)
    return redirect("/login")


def too_many_fails():
    now = time.time()
    while _fails and now - _fails[0] > FAIL_WINDOW:
        _fails.popleft()
    return len(_fails) >= MAX_FAILS


LOGIN_STYLE = """<style>
:root{color-scheme:light dark}
body{margin:0;min-height:100vh;display:grid;place-items:center;font:16px/1.5 system-ui,sans-serif;
background:light-dark(#dff1f7,#06222e);color:light-dark(#06222e,#e6f4f8)}
.box{background:light-dark(#fff,#0b3040);padding:28px;border-radius:16px;width:min(340px,90vw);
border:1px solid light-dark(#c9e2ea,#1b4a5c)}
h1{margin:0 0 4px;font-size:24px}p{margin:0 0 16px;opacity:.75}
input,button{width:100%;font:inherit;font-size:16px;padding:12px;border-radius:10px;box-sizing:border-box}
input{border:1px solid light-dark(#c9e2ea,#1b4a5c);background:transparent;color:inherit;margin-bottom:12px}
button{border:0;background:#06222e;color:#fff;font-weight:600;cursor:pointer}
.bad{color:#cf2442;opacity:1}
</style>"""

PASSCODE_PAGE = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Dhamnal Wealth</title>""" + LOGIN_STYLE + """
</head><body><form class="box" method="post" action="/login">
<h1>Dhamnal Wealth</h1><p>Private. Enter your passcode.</p>{msg}
<input type="password" name="code" autocomplete="current-password" autofocus aria-label="Passcode" required>
<button type="submit">Open</button></form></body></html>"""

GOOGLE_PAGE = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Dhamnal Wealth</title>""" + LOGIN_STYLE + """
<script src="https://accounts.google.com/gsi/client" async></script></head><body><div class="box">
<h1>Dhamnal Wealth</h1><p>Private. Sign in with your Google account.</p>
<div id="g_id_onload" data-client_id="{client}" data-callback="signedIn" data-auto_prompt="true" data-itp_support="true"></div>
<div class="g_id_signin" data-type="standard" data-size="large" data-theme="outline" data-text="signin_with" data-width="284"></div>
<p class="bad" id="msg" role="status">{msg}</p></div>
<script>
function signedIn(r) {
  document.getElementById('msg').textContent = 'Checking…';
  fetch('/auth/google', {method: 'POST', headers: {'Content-Type': 'application/json', 'X-Nivesh': '1'},
    body: JSON.stringify({credential: r.credential})})
    .then(function (x) { return x.json(); })
    .then(function (j) { if (j.ok) location.href = '/'; else document.getElementById('msg').textContent = j.error; })
    .catch(function () { document.getElementById('msg').textContent = 'Sign-in failed. Try again.'; });
}
</script></body></html>"""


def verify_google_token(token):
    """Google's signed ID token -> its claims (raises if not genuine, expired or for another app)."""
    from google.auth.transport import requests as g_requests
    from google.oauth2 import id_token
    return id_token.verify_oauth2_token(token, g_requests.Request(), GOOGLE_CLIENT_ID)


@app.route("/login", methods=["GET", "POST"])
def login():
    if GOOGLE_CLIENT_ID:
        page = GOOGLE_PAGE.replace("{client}", GOOGLE_CLIENT_ID).replace("{msg}", "")
        return Response(page, headers={"Cache-Control": "no-store"})
    msg = ""
    if request.method == "POST":
        if too_many_fails():
            msg = '<p class="bad">Too many tries. Wait 15 minutes.</p>'
        elif hmac.compare_digest(request.form.get("code", "").strip().encode(), passcode().encode()):
            session.permanent = True
            session["ok"] = True
            return redirect("/")
        else:
            _fails.append(time.time())
            msg = '<p class="bad">That passcode is not right.</p>'
    return Response(PASSCODE_PAGE.replace("{msg}", msg), headers={"Cache-Control": "no-store"})


@app.route("/auth/google", methods=["POST"])
def auth_google():
    if not GOOGLE_CLIENT_ID or request.headers.get("X-Nivesh") != "1":
        return json_response({"ok": False, "error": "Google sign-in is not set up."}, 400)
    if too_many_fails():
        return json_response({"ok": False, "error": "Too many tries. Wait 15 minutes."}, 429)
    try:
        claims = verify_google_token((request.get_json(silent=True) or {}).get("credential", ""))
    except Exception as e:  # noqa: BLE001
        print(f"Google sign-in token refused: {e}")
        _fails.append(time.time())
        return json_response({"ok": False, "error": "Sign-in failed. Try again."}, 401)
    email = str(claims.get("email", "")).lower()
    if not claims.get("email_verified") or email not in ALLOWED_EMAILS:
        print("Refused a Google sign-in from an account that is not allowed.")
        _fails.append(time.time())
        return json_response({"ok": False, "error": "This Google account is not allowed here."}, 403)
    session.permanent = True
    session["ok"] = True
    session["email"] = email
    return json_response({"ok": True})


@app.route("/logout")
def logout():
    session.clear()
    return redirect("/login")


@app.route("/healthz")
def healthz():
    return "ok"


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def json_response(obj, status=200, max_age=0):
    body = json.dumps(obj, separators=(",", ":"), allow_nan=False).encode()
    headers = {"Cache-Control": f"private, max-age={max_age}" if max_age else "no-store",
               "Content-Type": "application/json"}
    if "gzip" in request.headers.get("Accept-Encoding", "") and len(body) > 1024:
        body = gzip.compress(body, 5)
        headers["Content-Encoding"] = "gzip"
    return Response(body, status, headers)


def r2(x, nd=2):
    """Round for JSON; None for missing or not-a-number."""
    if x is None:
        return None
    x = float(x)
    return None if math.isnan(x) or math.isinf(x) else round(x, nd)


def today_ist():
    return datetime.now(IST).date()


def market_open(now=None):
    now = now or datetime.now(IST)
    if now.weekday() >= 5:
        return False
    hm = now.hour * 60 + now.minute
    return 9 * 60 + 10 <= hm <= 15 * 60 + 35


# ---------------------------------------------------------------------------
# Indicators (plain Python, same maths as the pages)
# ---------------------------------------------------------------------------

def sma(a, n):
    return sum(a[-n:]) / n if len(a) >= n else None


def ema_series(a, n):
    k, out, e = 2 / (n + 1), [], None
    for x in a:
        e = x if e is None else x * k + e * (1 - k)
        out.append(e)
    return out


def rsi(a, n=14):
    if len(a) <= n:
        return None
    g = l = 0.0
    for i in range(1, n + 1):
        d = a[i] - a[i - 1]
        g, l = (g + d, l) if d > 0 else (g, l - d)
    g, l = g / n, l / n
    for i in range(n + 1, len(a)):
        d = a[i] - a[i - 1]
        g = (g * (n - 1) + max(d, 0)) / n
        l = (l * (n - 1) + max(-d, 0)) / n
    return 100.0 if l == 0 else 100 - 100 / (1 + g / l)


def macd(a):
    if len(a) < 35:
        return None, None
    e12, e26 = ema_series(a, 12), ema_series(a, 26)
    line = [x - y for x, y in zip(e12, e26)]
    sig = ema_series(line, 9)
    return line[-1], sig[-1]


def ret(c, days):
    if len(c) < 2:
        return None
    base = c[max(0, len(c) - 1 - days)]
    return (c[-1] / base - 1) * 100 if base else None


def stdev(a):
    if len(a) < 2:
        return None
    m = sum(a) / len(a)
    return math.sqrt(sum((x - m) ** 2 for x in a) / len(a))


def stock_stats(c, h, l, v, dp):
    """Everything the list pages need, from one stock's daily history (oldest first)."""
    yr_h, yr_l = h[-252:], l[-252:]
    rets = [c[i] / c[i - 1] - 1 for i in range(max(1, len(c) - 60), len(c)) if c[i - 1]]
    vol = stdev(rets)
    m_line, m_sig = macd(c)
    dps = [x for x in dp[-20:] if x is not None]
    last_dp = next((x for x in reversed(dp[-5:]) if x is not None), None)
    tv = [c[i] * v[i] for i in range(max(0, len(c) - 20), len(c))]
    return {
        "r1w": r2(ret(c, 5)), "r1m": r2(ret(c, 21)), "r3m": r2(ret(c, 63)), "r6m": r2(ret(c, 126)),
        "r1y": r2(ret(c, 251)), "r2y": r2(ret(c, 500)),
        "hi52": r2(max(yr_h)), "lo52": r2(min(yr_l)),
        "rsi": r2(rsi(c), 1), "macd": r2(m_line, 3), "macdSig": r2(m_sig, 3),
        "sma20": r2(sma(c, 20)), "sma50": r2(sma(c, 50)), "sma200": r2(sma(c, 200)),
        "volat": r2(vol * math.sqrt(252) * 100 if vol is not None else None, 1),
        "avgVol20": r2(sum(v[-21:-1]) / len(v[-21:-1]) if len(v) > 1 else None, 0),
        "turn20": r2(sum(tv) / len(tv) / 1e7 if tv else None, 2),       # ₹ crore a day
        "deliv": r2(last_dp, 1), "deliv20": r2(sum(dps) / len(dps) if dps else None, 1),
        "days": len(c),
    }


# ---------------------------------------------------------------------------
# BigQuery data, kept in memory and rebuilt when the price table changes
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Sectors and index membership, from NSE's public index lists (refreshed daily)
# ---------------------------------------------------------------------------

NSE_LISTS = [  # (tag, file). The first list that names a stock gives its industry.
    ("N50", "ind_nifty50list.csv"),
    ("N500", "ind_nifty500list.csv"),
    ("NTM", "ind_niftytotalmarket_list.csv"),
]
_sector_cache = {"at": 0, "map": {}}


def parse_index_csv(text):
    """NSE index list CSV -> [(symbol, industry)]."""
    import csv
    import io
    out = []
    for row in csv.DictReader(io.StringIO(text.lstrip("\ufeff"))):
        row = {k.strip().lower(): (v or "").strip() for k, v in row.items() if k}
        if row.get("symbol"):
            out.append((row["symbol"].upper(), row.get("industry") or ""))
    return out


def sector_map(fetch=None):
    """{symbol: {"sec": industry, "ix": ["N50", "N500", ...]}}. Empty if NSE can't be reached."""
    if time.time() - _sector_cache["at"] < 24 * 3600 and _sector_cache["map"]:
        return _sector_cache["map"]
    fetch = fetch or (lambda name: requests.get(
        f"https://nsearchives.nseindia.com/content/indices/{name}", timeout=20,
        headers={"User-Agent": "Mozilla/5.0", "Accept": "text/csv,*/*"}).text)
    out = {}
    for tag, name in NSE_LISTS:
        try:
            rows = parse_index_csv(fetch(name))
        except Exception as e:  # noqa: BLE001
            print(f"Could not read NSE list {name}: {e}")
            continue
        for sym, industry in rows:
            x = out.setdefault(sym, {"sec": industry, "ix": []})
            x["ix"].append(tag)
            x["sec"] = x["sec"] or industry
    if out:
        _sector_cache.update(at=time.time(), map=out)
    return out or _sector_cache["map"]


class MarketData:
    CHECK_EVERY = 300       # seconds between "has the price table changed?" checks (free metadata call)

    def __init__(self, loader=None, modified=None, sectors=None):
        self._loader = loader or self._bq_rows
        self._sectors = sectors or sector_map
        self._modified = modified or self._bq_modified
        self.lock = threading.Lock()
        self.version = None
        self.checked = 0
        self.by_sym = {}
        self.market_json = None
        self.as_of = None

    # --- BigQuery ---
    @staticmethod
    def _bq():
        from google.cloud import bigquery
        return bigquery.Client(project=PROJECT_ID)

    def _bq_modified(self):
        return self._bq().get_table(PRICES).modified.isoformat()

    def _bq_rows(self):
        """All stocks, about 2 years, sorted by stock then date, as a pyarrow Table."""
        from google.cloud import bigquery
        start = today_ist() - timedelta(days=HISTORY_DAYS)
        sql = f"""
        WITH dl AS (
          SELECT ISIN_NUMBER, TRADE_DATE, MAX(DELIV_PER) dp FROM `{DELIVERY}`
          WHERE TRADE_DATE >= @start AND SERIES IN ('EQ', 'BE', 'BZ') AND ISIN_NUMBER IS NOT NULL GROUP BY 1, 2)
        SELECT p.ISIN_NUMBER isin, p.SYMBOL sym, p.NAME_OF_COMPANY name, p.TRADE_DATE d,
               p.OPEN o, p.HIGH h, p.LOW l, p.CLOSE c, p.VOLUME v, dl.dp, b.SERIES series, b.KITE_TRADINGSYMBOL ks
        FROM `{PRICES}` p
        LEFT JOIN dl USING (ISIN_NUMBER, TRADE_DATE)
        LEFT JOIN `{STOCK_LIST}` b USING (ISIN_NUMBER)
        WHERE p.TRADE_DATE >= @start AND p.CLOSE > 0
        ORDER BY isin, d"""
        job = self._bq().query(sql, job_config=bigquery.QueryJobConfig(
            query_parameters=[bigquery.ScalarQueryParameter("start", "DATE", start)],
            labels={"app": "nivesh-desk"}))
        result = job.result()
        try:
            return result.to_arrow(create_bqstorage_client=True)      # fast path (BigQuery Storage API)
        except Exception as e:  # noqa: BLE001
            print(f"Storage API not available ({e}); reading the slower way.")
            return job.result().to_arrow(create_bqstorage_client=False)

    # --- build ---
    def ensure(self):
        now = time.time()
        if self.market_json is not None and now - self.checked < self.CHECK_EVERY:
            return
        with self.lock:
            if self.market_json is not None and time.time() - self.checked < self.CHECK_EVERY:
                return
            try:
                version = self._modified()
            except Exception as e:  # noqa: BLE001
                print(f"Could not check the price table: {e}")
                if self.market_json is not None:
                    self.checked = time.time()
                    return
                raise
            if version != self.version or self.market_json is None:
                t0 = time.time()
                self.build(self._loader())
                self.version = version
                print(f"Loaded {len(self.by_sym)} stocks up to {self.as_of} in {time.time() - t0:.1f}s")
            self.checked = time.time()

    def build(self, table):
        """table: a pyarrow Table sorted by isin then date (columns as in _bq_rows)."""
        import numpy as np
        import pyarrow as pa
        import pyarrow.compute as pc
        n = table.num_rows
        if not n:
            self.by_sym, self.as_of, self.market_json = {}, None, {"asOf": None, "count": 0, "stocks": []}
            self.market_gz = gzip.compress(b'{"asOf":null,"count":0,"stocks":[]}')
            return

        def num(name):
            col = pc.cast(table.column(name), pa.float64())
            return pc.fill_null(col, float("nan")).to_numpy()

        def text(name):
            col = table.column(name).combine_chunks().dictionary_encode()
            return col.indices.to_numpy(zero_copy_only=False), col.dictionary.to_pylist()

        isin, isin_names = text("isin")
        sym, sym_names = text("sym")
        name, name_names = text("name")
        series, series_names = text("series")
        ks, ks_names = text("ks")
        o, h, l, c, v, dp = (num(x) for x in ("o", "h", "l", "c", "v", "dp"))
        days = table.column("d").to_numpy().astype("datetime64[D]")
        cuts = np.flatnonzero(isin[1:] != isin[:-1]) + 1
        starts, ends = np.r_[0, cuts], np.r_[cuts, n]
        latest = days.max()
        cutoff = latest - np.timedelta64(10, "D")

        def pick(codes, names, i):
            code = codes[i]
            return None if code is None or (isinstance(code, float) and math.isnan(code)) else names[int(code)]

        def clean(a):
            return [None if math.isnan(x) else x for x in a]

        sectors = self._sectors()
        by_sym, stocks = {}, []
        for a, b in zip(starts, ends):
            i = b - 1
            if days[i] < cutoff:
                continue                       # no longer trading (delisted or suspended)
            cc = c[a:b]
            hh = np.where(np.isnan(h[a:b]), cc, h[a:b])
            ll = np.where(np.isnan(l[a:b]), cc, l[a:b])
            oo = np.where(np.isnan(o[a:b]), cc, o[a:b])
            vv = np.nan_to_num(v[a:b]).astype(np.int64)
            cl, hl, ll_, vl = cc.tolist(), hh.tolist(), ll.tolist(), vv.tolist()
            dpl = clean(dp[a:b].tolist())
            d = np.datetime_as_string(days[a:b]).tolist()
            s = pick(sym, sym_names, i)
            hist = {"d": d, "o": [r2(x) for x in oo.tolist()], "h": [r2(x) for x in hl],
                    "l": [r2(x) for x in ll_], "c": [r2(x) for x in cl], "v": vl,
                    "dp": [r2(x, 1) for x in dpl]}
            k = pick(ks, ks_names, i) or ""
            sec = sectors.get(s, {})
            stocks.append({"s": s, "n": pick(name, name_names, i) or s, "i": pick(isin, isin_names, i),
                           "sec": sec.get("sec") or "", "ix": sec.get("ix", []),
                           "se": pick(series, series_names, i) or "", "d": d[-1],
                           "o": r2(oo[-1]), "h": r2(hl[-1]), "l": r2(ll_[-1]), "c": r2(cl[-1]), "v": vl[-1],
                           "p": r2(cl[-2] if len(cl) > 1 else cl[-1]),
                           "cl": [r2(x) for x in cl[-22:]], "st": stock_stats(cl, hl, ll_, vl, dpl)})
            # History is kept ready-to-send and gzipped, so 2,600 stocks fit in a few MB.
            by_sym[s] = {"hist": gzip.compress(json.dumps(hist, separators=(",", ":")).encode(), 6), "kite": k}
        self.by_sym = by_sym
        self.as_of = str(latest)
        self.market_json = {"asOf": self.as_of, "count": len(stocks), "stocks": stocks}
        self.market_gz = gzip.compress(json.dumps(self.market_json, separators=(",", ":")).encode(), 6)

    def kite_symbols(self):
        return {sym: x["kite"] for sym, x in self.by_sym.items() if x["kite"]}


DATA = MarketData()


# ---------------------------------------------------------------------------
# Kite live quotes and index history
# ---------------------------------------------------------------------------

class Kite:
    BASE = "https://api.kite.trade"

    def __init__(self, session=None):
        self.http = session or requests.Session()

    def _headers(self):
        try:
            key, token = read_secret("kite-api-key", 3600), read_secret("kite-access-token", 300)
        except Exception as e:  # noqa: BLE001  (secret missing or not readable yet)
            raise PermissionError("Kite login needed") from e
        return {"X-Kite-Version": "3", "Authorization": f"token {key}:{token}"}

    def get(self, path, params):
        r = self.http.get(self.BASE + path, params=params, headers=self._headers(), timeout=20)
        if r.status_code == 403:
            forget_secret("kite-access-token")        # maybe a fresh login happened; re-read next time
            raise PermissionError("Kite login needed")
        r.raise_for_status()
        return r.json()["data"]


class Live:
    """Live quotes for every stock plus the indices, refreshed at most every ttl seconds."""
    CHUNK = 500             # Kite /quote takes up to 500 instruments per call
    PAUSE = 1.05            # and about 1 call a second

    def __init__(self, kite=None, data=None):
        self.kite = kite or Kite()
        self.data = data or DATA
        self.lock = threading.Lock()
        self.payload = {"ok": False, "reason": "not loaded yet"}
        self.at = 0
        self.tokens = {}

    def ttl(self):
        return 15 if market_open() else 600

    def get(self):
        if time.time() - self.at < self.ttl() or not self.lock.acquire(blocking=self.at == 0):
            return self.payload
        try:
            self.payload = self.fetch()
        except PermissionError:
            self.payload = {"ok": False, "reason": "login", "loginUrl": KITE_LOGIN_URL}
        except Exception as e:  # noqa: BLE001
            print(f"Live quotes failed: {e}")
            self.payload = dict(self.payload, ok=False, reason="error")
        finally:
            self.at = time.time()
            self.lock.release()
        return self.payload

    def fetch(self):
        ks = self.data.kite_symbols()                     # NSE symbol -> Kite trading symbol
        back = {f"NSE:{k}": s for s, k in ks.items()}
        names = list(back) + [x[2] for x in INDICES]
        quotes = {}
        for i in range(0, len(names), self.CHUNK):
            if i:
                time.sleep(self.PAUSE)
            quotes.update(self.kite.get("/quote", [("i", n) for n in names[i:i + self.CHUNK]]))
        q, ix = {}, {}
        for name, x in quotes.items():
            o = x.get("ohlc") or {}
            row = [r2(x.get("last_price")), r2(o.get("close")), r2(o.get("open")), r2(o.get("high")),
                   r2(o.get("low")), x.get("volume") or x.get("volume_traded") or 0]
            if name in back:
                q[back[name]] = row
            else:
                for iid, _, kname in INDICES:
                    if kname == name:
                        ix[iid] = row
                        self.tokens[iid] = x.get("instrument_token")
        return {"ok": True, "open": market_open(), "at": datetime.now(IST).isoformat(timespec="seconds"),
                "q": q, "ix": ix}


class IndexHistory:
    """About 2 years of daily candles per index from Kite, kept for 6 hours."""

    def __init__(self, kite=None, live=None):
        self.kite = kite or Kite()
        self.live = live
        self.payload = None
        self.at = 0
        self.lock = threading.Lock()

    def get(self):
        if self.payload and time.time() - self.at < 6 * 3600:
            return self.payload
        with self.lock:
            if self.payload and time.time() - self.at < 6 * 3600:
                return self.payload
            if not self.live.tokens:
                self.live.get()
            if not self.live.tokens:
                return {"ok": False, "reason": self.live.payload.get("reason", "login")}
            end, start = today_ist(), today_ist() - timedelta(days=HISTORY_DAYS)
            out = {}
            for iid, name, _ in INDICES:
                token = self.live.tokens.get(iid)
                if not token:
                    continue
                try:
                    candles = self.kite.get(f"/instruments/historical/{token}/day",
                                            {"from": f"{start} 00:00:00", "to": f"{end} 23:59:59"})["candles"]
                except PermissionError:
                    return {"ok": False, "reason": "login"}
                out[iid] = {"name": name, "d": [c[0][:10] for c in candles],
                            "o": [r2(c[1]) for c in candles], "h": [r2(c[2]) for c in candles],
                            "l": [r2(c[3]) for c in candles], "c": [r2(c[4]) for c in candles]}
                time.sleep(0.35)                     # Kite allows about 3 history calls a second
            self.payload, self.at = {"ok": True, "indices": out}, time.time()
            return self.payload


LIVE = Live()
INDEX_HISTORY = IndexHistory(live=LIVE)


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------

def gz_response(gz, max_age):
    headers = {"Content-Type": "application/json", "Cache-Control": f"private, max-age={max_age}"}
    if "gzip" in request.headers.get("Accept-Encoding", ""):
        headers["Content-Encoding"] = "gzip"
        return Response(gz, 200, headers)
    return Response(gzip.decompress(gz), 200, headers)


@app.route("/api/market")
def api_market():
    DATA.ensure()
    return gz_response(DATA.market_gz, 60)


@app.route("/api/history/<sym>")
def api_history(sym):
    DATA.ensure()
    x = DATA.by_sym.get(sym.upper())
    if not x:
        return json_response({"error": "unknown symbol"}, 404)
    return gz_response(x["hist"], 300)


@app.route("/api/live")
def api_live():
    DATA.ensure()
    return json_response(LIVE.get())


@app.route("/api/indices")
def api_indices():
    DATA.ensure()
    return json_response(INDEX_HISTORY.get(), max_age=600)


@app.route("/api/status")
def api_status():
    live = LIVE.payload
    return json_response({"asOf": DATA.as_of, "stocks": len(DATA.by_sym), "kite": live.get("ok", False),
                          "kiteReason": live.get("reason"), "loginUrl": KITE_LOGIN_URL, "open": market_open()})


# ---------------------------------------------------------------------------
# Website
# ---------------------------------------------------------------------------

@app.route("/")
def home():
    return send_from_directory(WEB, "index.html", max_age=0)


@app.route("/<path:path>")
def static_file(path):
    return send_from_directory(WEB, path, max_age=300)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 8080)))
