"""Which stocks to track.

UNIVERSE_FILE can be:
- a CSV with a "Symbol" column, e.g. the Nifty 500 list you download from
  niftyindices.com (ind_nifty500list.csv). An "Industry" column is kept if present.
- the word ALL: every regular NSE equity (series EQ) that Kite lists.
"""
import logging
from pathlib import Path

import pandas as pd

log = logging.getLogger(__name__)


def load_universe(universe_file: str, universe_name: str, instruments: pd.DataFrame) -> pd.DataFrame:
    """Returns columns: symbol, instrument_token, name, industry, universe_name."""
    if universe_file.strip().upper() == "ALL":
        # Kite adds a suffix like -BE or -SM for non-EQ series; keep plain EQ series only.
        picked = instruments[~instruments["symbol"].str.contains("-")].copy()
        picked["industry"] = None
        picked["universe_name"] = "ALL_NSE_EQ"
        return picked[["symbol", "instrument_token", "name", "industry", "universe_name"]]

    path = Path(universe_file)
    if not path.exists():
        raise SystemExit(f"Universe file not found: {path}. See README section 'Choose your stock list'.")
    raw = pd.read_csv(path)
    raw.columns = [c.strip().lower() for c in raw.columns]
    sym_col = next((c for c in ("symbol", "tradingsymbol") if c in raw.columns), None)
    if sym_col is None:
        raise SystemExit(f"{path} needs a 'Symbol' column.")

    wanted = pd.DataFrame({
        "symbol": raw[sym_col].astype(str).str.strip().str.upper(),
        "industry": raw["industry"] if "industry" in raw.columns else None,
    }).drop_duplicates("symbol")

    merged = wanted.merge(instruments[["symbol", "instrument_token", "name"]], on="symbol", how="left")
    missing = merged[merged["instrument_token"].isna()]["symbol"].tolist()
    if missing:
        log.warning("%d symbols not found on Kite NSE EQ (renamed or delisted?): %s",
                    len(missing), ", ".join(missing[:20]))
    merged = merged.dropna(subset=["instrument_token"]).copy()
    merged["instrument_token"] = merged["instrument_token"].astype("int64")
    merged["universe_name"] = universe_name
    return merged[["symbol", "instrument_token", "name", "industry", "universe_name"]].reset_index(drop=True)


def load_indices(index_list: str, instruments: pd.DataFrame) -> pd.DataFrame:
    """Which NSE indices to pull candles for (Nifty 50, sector indices, ...).

    INDEX_LIST can be ALL (every NSE index Kite lists, about a hundred), NONE, or
    a comma-separated list of names exactly as Kite writes them, e.g.
    "NIFTY 50,NIFTY 500,NIFTY BANK,NIFTY IT".
    """
    cols = ["symbol", "instrument_token", "name", "industry", "universe_name"]
    idx = instruments[instruments["segment"] == "INDICES"].copy()
    choice = (index_list or "NONE").strip()
    if choice.upper() == "NONE":
        return pd.DataFrame(columns=cols)
    if choice.upper() != "ALL":
        wanted = [x.strip().upper() for x in choice.split(",") if x.strip()]
        missing = sorted(set(wanted) - set(idx["symbol"].str.upper()))
        if missing:
            log.warning("Indices not found on Kite: %s", ", ".join(missing))
        idx = idx[idx["symbol"].str.upper().isin(wanted)]
    idx["industry"] = None
    idx["universe_name"] = "INDICES"
    return idx[cols].reset_index(drop=True)
