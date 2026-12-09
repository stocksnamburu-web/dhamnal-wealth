"""Turn Kite's holdings / positions / orders / trades into table rows.

We keep a few typed columns for easy queries, plus raw_json with every field
Kite sent, so nothing is ever lost.
"""
import json
from datetime import date, datetime

import pandas as pd


def _json(row: dict) -> str:
    return json.dumps(row, default=str, sort_keys=True)


def _ts(value):
    if value in (None, ""):
        return None
    return pd.Timestamp(value).tz_localize("Asia/Kolkata") if pd.Timestamp(value).tzinfo is None \
        else pd.Timestamp(value)


def portfolio_frames(data: dict[str, list[dict]], snapshot_date: date, run_id: str,
                     now: datetime) -> dict[str, pd.DataFrame]:
    common = {"snapshot_date": snapshot_date, "run_id": run_id, "loaded_at": now}

    holdings = [{**common,
                 "symbol": h.get("tradingsymbol"), "isin": h.get("isin"),
                 "quantity": h.get("quantity"), "t1_quantity": h.get("t1_quantity"),
                 "average_price": h.get("average_price"), "last_price": h.get("last_price"),
                 "close_price": h.get("close_price"), "pnl": h.get("pnl"),
                 "day_change_percentage": h.get("day_change_percentage"),
                 "raw_json": _json(h)} for h in data.get("holdings", [])]

    positions = [{**common,
                  "symbol": p.get("tradingsymbol"), "product": p.get("product"),
                  "quantity": p.get("quantity"), "average_price": p.get("average_price"),
                  "last_price": p.get("last_price"), "pnl": p.get("pnl"),
                  "raw_json": _json(p)} for p in data.get("positions", [])]

    orders = [{**common,
               "order_id": str(o.get("order_id")), "symbol": o.get("tradingsymbol"),
               "transaction_type": o.get("transaction_type"), "order_type": o.get("order_type"),
               "product": o.get("product"), "status": o.get("status"),
               "quantity": o.get("quantity"), "filled_quantity": o.get("filled_quantity"),
               "price": o.get("price"), "average_price": o.get("average_price"),
               "order_timestamp": _ts(o.get("order_timestamp")),
               "raw_json": _json(o)} for o in data.get("orders", [])]

    trades = [{**common,
               "trade_id": str(t.get("trade_id")), "order_id": str(t.get("order_id")),
               "symbol": t.get("tradingsymbol"), "transaction_type": t.get("transaction_type"),
               "product": t.get("product"), "quantity": t.get("quantity"),
               "average_price": t.get("average_price"),
               "fill_timestamp": _ts(t.get("fill_timestamp")),
               "raw_json": _json(t)} for t in data.get("trades", [])]

    return {
        "holdings_snapshot": pd.DataFrame(holdings),
        "positions_snapshot": pd.DataFrame(positions),
        "orders_daily": pd.DataFrame(orders),
        "trades_daily": pd.DataFrame(trades),
    }


def quote_frame(rows: list[dict], snapshot_date: date, run_id: str) -> pd.DataFrame:
    """One row per stock from Kite's full quote. Market depth is kept as JSON."""
    now = datetime.now().astimezone()
    out = []
    for q in rows:
        ohlc = q.get("ohlc") or {}
        out.append({
            "snapshot_date": snapshot_date, "run_id": run_id, "captured_at": now,
            "symbol": q.get("symbol"), "instrument_token": q.get("instrument_token"),
            "quote_time": _ts(q.get("timestamp")), "last_trade_time": _ts(q.get("last_trade_time")),
            "last_price": q.get("last_price"), "last_quantity": q.get("last_quantity"),
            "volume": q.get("volume"), "average_price": q.get("average_price"),
            "buy_quantity": q.get("buy_quantity"), "sell_quantity": q.get("sell_quantity"),
            "net_change": q.get("net_change"),
            "day_open": ohlc.get("open"), "day_high": ohlc.get("high"), "day_low": ohlc.get("low"),
            "prev_close": ohlc.get("close"),
            "lower_circuit_limit": q.get("lower_circuit_limit"),
            "upper_circuit_limit": q.get("upper_circuit_limit"),
            "depth_json": _json(q.get("depth") or {}),
        })
    return pd.DataFrame(out)
