"""Command line entry point. In Cloud Shell use the ./kite wrapper:

  ./kite setup                     create the 4 datasets, all tables and views (safe to repeat)
  ./kite login                     daily Kite login (once per trading day)
  ./kite check                     is today's login still valid?
  ./kite daily                     the full daily job (first run = full history)
  ./kite daily --limit 3           quick test with the first 3 stocks
  ./kite daily --symbols TCS,INFY  only these stocks
  ./kite daily --full              reload every stock's full history
  ./kite daily --only instruments  run just one step (nse, instruments, candles, indices, quotes, portfolio, coverage)
  ./kite status                    last runs + data health
  ./kite explore instruments       see what a Kite API returns (nothing is saved)
"""
import argparse
import logging
import sys

from pipeline.bq_store import BigQueryStore
from pipeline.credentials import load_access_token
from pipeline.kite_fetch import KiteFetcher, KiteLoginNeeded
from pipeline.settings import load_settings
from pipeline.sync import run_daily


def main() -> int:
    parser = argparse.ArgumentParser(description="Kite Connect -> BigQuery pipeline")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("setup", help="Create BigQuery datasets, tables and views")
    sub.add_parser("check", help="Check that today's Kite login works")
    sub.add_parser("status", help="Show recent runs and data health")
    from pipeline.explore import APIS
    e = sub.add_parser("explore", help="Print the fields and sample rows one Kite API returns")
    e.add_argument("api", choices=APIS)
    e.add_argument("--symbol", default="TCS", help="Stock for historical/quote (default TCS)")
    p = sub.add_parser("daily", help="Run the daily job")
    p.add_argument("--full", action="store_true", help="Reload full history for every stock")
    p.add_argument("--symbols", help="Comma-separated symbols, e.g. TCS,INFY")
    p.add_argument("--limit", type=int, help="Only the first N stocks (for testing)")
    p.add_argument("--only", help="Run only these steps, e.g. instruments, or candles,indices "
                                   "(choices: nse, instruments, candles, indices, quotes, portfolio, coverage)")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    s = load_settings()

    if args.command == "check":
        try:
            user = KiteFetcher(s.kite_api_key, load_access_token(s)).check_session()
        except KiteLoginNeeded as e:
            print(f"NOT LOGGED IN: {e}")
            return 2
        print(f"OK: Kite login is valid for user {user}.")
        return 0

    if args.command == "explore":
        from pipeline.explore import explore
        fetcher = KiteFetcher(s.kite_api_key, load_access_token(s))
        fetcher.check_session()
        explore(fetcher.kite, args.api, args.symbol)
        return 0

    store = BigQueryStore(s)
    if args.command == "setup":
        store.ensure_tables()
        print(f"OK: BigQuery is ready. Datasets: {', '.join(s.datasets.values())}")
        return 0

    if args.command == "status":
        runs, health = store.status_report()
        print("\nLast runs:")
        for r in runs:
            print(f"  {r.started_at:%Y-%m-%d %H:%M} UTC  {r.status:<9} {r.message or ''}")
        print("\nData health (stocks):")
        for h in health:
            print(f"  {h.health:<16} {h.stocks}")
        return 0

    store.ensure_tables()  # cheap; keeps views current after code updates
    fetcher = KiteFetcher(s.kite_api_key, load_access_token(s))
    summary = run_daily(s, fetcher, store, full=args.full,
                        only_symbols=args.symbols.split(",") if args.symbols else None,
                        limit=args.limit,
                        steps=args.only.split(",") if args.only else None)
    return {"success": 0, "partial": 0}.get(summary.status, 1)


if __name__ == "__main__":
    sys.exit(main())
