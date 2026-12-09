"""All configuration comes from environment variables (or the local .env file
that setup.sh writes for you). See .env.example for the full list."""
import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()  # reads .env in the current folder, if there is one


def _get(name: str, default: str | None = None) -> str:
    value = os.environ.get(name, default)
    if value is None or value == "":
        raise SystemExit(f"Missing setting {name}. Run `bash setup.sh` or add it to .env (see .env.example).")
    return value


@dataclass(frozen=True)
class Settings:
    gcp_project: str
    bq_location: str
    dataset_prefix: str          # datasets are <prefix>_raw, _core, _analytics, _ops (dw_...)
    kite_api_key: str
    token_store: str             # "secret_manager" (normal) or "file" (tests only)
    token_secret_name: str
    api_secret_name: str
    token_file: str
    universe_file: str           # MASTER (stock master), a CSV with a Symbol column, or ALL
    universe_name: str
    index_list: str              # ALL, NONE, or "NIFTY 50,NIFTY BANK,..."
    steps: tuple                 # which parts of the daily job run
    history_years: int           # how far back the first pull goes
    overlap_days: int            # daily run re-reads this many days to catch revisions
    adjustment_tolerance: float  # close change that counts as a split/bonus adjustment
    batch_size: int              # stocks per BigQuery write (also the resume checkpoint)
    nse_source_table: str        # your existing NSE download log (project.dataset.table)
    ended_after_days: int        # download days missing before a stock is ENDED
    coverage_min_stocks: int     # coverage ERROR below this many priced stocks
    coverage_max_jump: int       # coverage WARNING if the count moves more than this

    @property
    def datasets(self) -> dict:
        p = self.dataset_prefix
        return {"raw": f"{p}_raw", "core": f"{p}_core", "analytics": f"{p}_analytics", "ops": f"{p}_ops"}


def load_settings() -> Settings:
    return Settings(
        gcp_project=_get("GCP_PROJECT", os.environ.get("GOOGLE_CLOUD_PROJECT")),
        bq_location=_get("BQ_LOCATION", "asia-south1"),
        dataset_prefix=_get("DATASET_PREFIX", "dw"),
        kite_api_key=_get("KITE_API_KEY"),
        token_store=_get("TOKEN_STORE", "secret_manager"),
        token_secret_name=_get("KITE_TOKEN_SECRET", "kite-access-token"),
        api_secret_name=_get("KITE_API_SECRET_NAME", "kite-api-secret"),
        token_file=_get("KITE_TOKEN_FILE", ".kite_token"),
        universe_file=_get("UNIVERSE_FILE", "MASTER"),
        universe_name=_get("UNIVERSE_NAME", "MASTER"),
        index_list=_get("INDEX_LIST", "ALL"),
        steps=tuple(x.strip() for x in _get("STEPS", "nse,instruments,candles,indices,quotes,coverage").split(",") if x.strip()),
        history_years=int(_get("HISTORY_YEARS", "4")),
        overlap_days=int(_get("OVERLAP_DAYS", "10")),
        adjustment_tolerance=float(_get("ADJUSTMENT_TOLERANCE", "0.01")),
        batch_size=int(_get("BATCH_SIZE", "50")),
        nse_source_table=_get("NSE_SOURCE_TABLE", "damnal-wealth.damnal_wealth_live.stocks_nsedownload_log"),
        ended_after_days=int(_get("ENDED_AFTER_DAYS", "5")),
        coverage_min_stocks=int(_get("COVERAGE_MIN_STOCKS", "1500")),
        coverage_max_jump=int(_get("COVERAGE_MAX_JUMP", "300")),
    )
