"""Talks to Kite Connect: instrument list and daily candles.

Kite limits we respect:
- Historical API: about 3 requests per second -> we wait 0.35 s between calls.
- Daily ("day") candles: max 2000 days per request -> we split longer ranges.
- The access token is valid for one trading day (it expires around 6 AM IST).
"""
import logging
import time
from datetime import date, timedelta

import pandas as pd

log = logging.getLogger(__name__)

MAX_DAYS_PER_CALL = 1999          # Kite allows 2000; stay one day under
SECONDS_BETWEEN_CALLS = 0.35      # ~3 requests per second
MAX_RETRIES = 5


class KiteLoginNeeded(Exception):
    """Raised when the access token is missing or expired."""


def date_chunks(start: date, end: date, max_days: int = MAX_DAYS_PER_CALL):
    """Split [start, end] into pieces of at most max_days days (both ends included)."""
    current = start
    while current <= end:
        chunk_end = min(current + timedelta(days=max_days - 1), end)
        yield current, chunk_end
        current = chunk_end + timedelta(days=1)


class KiteFetcher:
    def __init__(self, api_key: str, access_token: str):
        from kiteconnect import KiteConnect
        self.kite = KiteConnect(api_key=api_key)
        self.kite.set_access_token(access_token)
        self._last_call = 0.0

    # ---- session -------------------------------------------------------
    def check_session(self) -> str:
        """Fail fast with a clear message if today's login hasn't happened."""
        from kiteconnect import exceptions as kex
        try:
            profile = self.kite.profile()
        except kex.TokenException as e:
            raise KiteLoginNeeded(
                "Kite access token is expired or invalid. Run `./kite login` "
                "(once per trading day) and then re-run this job."
            ) from e
        return profile.get("user_id", "?")

    # ---- instruments ---------------------------------------------------
    def nse_instruments(self) -> pd.DataFrame:
        """NSE cash-equity stocks (segment NSE) plus NSE indices (segment INDICES).
        No futures or options."""
        df = pd.DataFrame(self.kite.instruments("NSE"))
        is_stock = (df["segment"] == "NSE") & (df["instrument_type"] == "EQ")
        df = df[is_stock | (df["segment"] == "INDICES")].copy()
        df = df.rename(columns={"tradingsymbol": "symbol"})
        df["exchange_token"] = df["exchange_token"].astype(str)
        cols = ["instrument_token", "exchange_token", "symbol", "name", "exchange",
                "segment", "instrument_type", "tick_size", "lot_size"]
        return df[cols].reset_index(drop=True)

    # ---- candles -------------------------------------------------------
    def _throttle(self):
        wait = SECONDS_BETWEEN_CALLS - (time.monotonic() - self._last_call)
        if wait > 0:
            time.sleep(wait)
        self._last_call = time.monotonic()

    def _historical(self, token: int, start: date, end: date) -> list[dict]:
        from kiteconnect import exceptions as kex
        for attempt in range(1, MAX_RETRIES + 1):
            self._throttle()
            try:
                return self.kite.historical_data(token, start, end, "day")
            except kex.TokenException as e:
                raise KiteLoginNeeded("Kite token expired during the run. Run `./kite login`.") from e
            except kex.InputException:
                raise  # bad request (e.g. unknown token) - retrying won't help
            except Exception as e:  # network errors, "Too many requests", Kite hiccups
                backoff = 2 ** attempt
                log.warning("Kite error for token %s (try %d/%d): %s. Waiting %ss",
                            token, attempt, MAX_RETRIES, e, backoff)
                time.sleep(backoff)
        raise RuntimeError(f"Kite kept failing for token {token}")

    # ---- live quote snapshot --------------------------------------------
    def quotes(self, symbols: list[str], per_call: int = 250) -> list[dict]:
        """Full quote for each NSE symbol. Kite allows ~1 quote request a second."""
        out = []
        for i in range(0, len(symbols), per_call):
            chunk = [f"NSE:{s}" for s in symbols[i:i + per_call]]
            wait = 1.1 - (time.monotonic() - self._last_call)
            if wait > 0:
                time.sleep(wait)
            self._last_call = time.monotonic()
            data = self.kite.quote(chunk)
            for key, q in data.items():
                out.append({"symbol": key.split(":", 1)[1], **q})
        return out

    # ---- your own account --------------------------------------------
    def portfolio(self) -> dict[str, list[dict]]:
        """Holdings, net positions, today's orders and today's trades."""
        return {
            "holdings": self.kite.holdings(),
            "positions": self.kite.positions().get("net", []),
            "orders": self.kite.orders(),
            "trades": self.kite.trades(),
        }

    def daily_candles(self, token: int, start: date, end: date) -> pd.DataFrame:
        """Daily OHLCV between start and end (inclusive). Columns:
        trade_date, open, high, low, close, volume."""
        rows: list[dict] = []
        for chunk_start, chunk_end in date_chunks(start, end):
            rows.extend(self._historical(token, chunk_start, chunk_end))
        return candles_to_frame(rows)


def candles_to_frame(rows: list[dict]) -> pd.DataFrame:
    cols = ["trade_date", "open", "high", "low", "close", "volume"]
    if not rows:
        return pd.DataFrame(columns=cols)
    df = pd.DataFrame(rows)
    # Kite returns a timezone-aware datetime (IST midnight); keep just the date.
    df["trade_date"] = pd.to_datetime(df["date"]).apply(lambda d: d.date())
    df["volume"] = df["volume"].astype("int64")
    return df[cols].drop_duplicates(subset=["trade_date"], keep="last")
