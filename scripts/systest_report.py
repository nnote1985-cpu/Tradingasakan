"""What the system-test bot shows about the Testnet order path (docs/systest-bot-plan.md §4).

    uv run python scripts/systest_report.py --account SYS --hours 24

Reads Supabase only (DATABASE_URL), sends nothing. For each period decision since ``--hours`` ago:
was an order sent, did it end FILLED, how far the fill was from the quote it was planned at (slippage,
in basis points, positive = worse for us), how long bar close -> decision -> order -> fill took; plus
order states that should not stay (UNKNOWN, RECONCILING), the account checks in the window, and the
book's position from the fills next to the account's BTC balance.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

DECISIONS_SQL = """
select d.period_start, d.action, d.weight, d.attempts, d.client_order_id, d.planned_price, d.quote_bid, d.quote_ask,
       d.decided_at, d.executed_at, d.outcome, i.side, i.created_at,
       (select e.state from trading.exec_order_events e where e.client_order_id = d.client_order_id order by e.seq desc limit 1),
       (select min(e.at) from trading.exec_order_events e where e.client_order_id = d.client_order_id and e.state = 'FILLED'),
       (select sum(f.qty * f.price) / nullif(sum(f.qty), 0) from trading.exec_fills f where f.client_order_id = d.client_order_id),
       (select sum(f.qty) from trading.exec_fills f where f.client_order_id = d.client_order_id)
from trading.exec_period_decisions d left join trading.exec_intents i on i.client_order_id = d.client_order_id
where d.account = %s and d.period_start >= %s order by d.period_start
"""

STUCK_SQL = """
select i.client_order_id, i.side, i.created_at, e.state, e.reason from trading.exec_intents i
join lateral (select state, reason from trading.exec_order_events x where x.client_order_id = i.client_order_id
              order by seq desc limit 1) e on true
where i.account = %s and i.created_at >= %s and e.state not in ('FILLED', 'CANCELED', 'REJECTED', 'EXPIRED')
"""

INTENTS_SQL = "select count(*), count(*) filter (where side = 'BUY') from trading.exec_intents where account = %s and created_at >= %s"

RECONCILE_SQL = """
select verdict, count(*) from trading.exec_reconciliations where account = %s and checked_at >= %s group by verdict order by verdict
"""

BOOK_SQL = """
select i.book, sum(case when i.side = 'BUY' then f.qty else -f.qty end)
       - coalesce(sum(case when f.fee_asset = 'BTC' then f.fee else 0 end), 0)
from trading.exec_fills f join trading.exec_intents i using (client_order_id) where i.account = %s group by i.book
"""

BALANCE_SQL = """
select b.asset, b.free + b.locked, b.as_of from trading.exec_balances b
join trading.exec_account_epochs e on e.account = b.account and e.epoch = b.epoch and e.status = 'OPEN'
where b.account = %s and b.asset in ('BTC', 'USDT')
"""


def _bps(side: str | None, fill: Decimal | None, bid: Decimal | None, ask: Decimal | None) -> float | None:
    """Fill against the side of the quote a MARKET order takes; positive = paid more (buy) or got less (sell)."""
    if fill is None or side is None:
        return None
    ref = ask if side == "BUY" else bid
    if not ref:
        return None
    d = (fill - ref) / ref if side == "BUY" else (ref - fill) / ref
    return float(d * 10000)


def _s(a: datetime | None, b: datetime | None) -> float | None:
    return None if a is None or b is None else (b - a).total_seconds()


def report(conn: Any, account: str, since: datetime, period: timedelta = timedelta(minutes=15)) -> dict[str, Any]:
    rows = conn.execute(DECISIONS_SQL, (account, since)).fetchall()
    trades, actions = [], {}
    for (start, action, weight, attempts, cid, planned, bid, ask, decided, _executed, outcome, side, created, state,
         filled_at, avg, qty) in rows:
        actions[action] = actions.get(action, 0) + 1
        if cid is None:
            continue
        trades.append({"bar": start.isoformat(), "action": action, "weight": None if weight is None else str(weight),
                       "side": side, "attempts": attempts, "state": state, "qty": None if qty is None else str(qty),
                       "planned": None if planned is None else str(planned), "avg_fill": None if avg is None else f"{avg:.2f}",
                       "slippage_bps": _bps(side, avg, bid, ask),
                       "close_to_decision_s": _s(start + period, decided), "decision_to_order_s": _s(decided, created),
                       "order_to_fill_s": _s(created, filled_at), "outcome": outcome})
    slip = [t["slippage_bps"] for t in trades if t["slippage_bps"] is not None]
    fill_s = [t["order_to_fill_s"] for t in trades if t["order_to_fill_s"] is not None]
    n_int, n_buy = conn.execute(INTENTS_SQL, (account, since)).fetchone()
    stuck = [{"client_order_id": r[0], "side": r[1], "created_at": r[2].isoformat(), "state": r[3], "reason": r[4]}
             for r in conn.execute(STUCK_SQL, (account, since)).fetchall()]
    books = {b: str(q) for b, q in conn.execute(BOOK_SQL, (account,)).fetchall()}
    balances = {a: {"total": str(t), "as_of": at.isoformat()} for a, t, at in conn.execute(BALANCE_SQL, (account,)).fetchall()}
    return {
        "account": account, "since": since.isoformat(), "decisions": sum(actions.values()), "actions": actions,
        "orders": n_int, "buys": n_buy, "filled": sum(1 for t in trades if t["state"] == "FILLED"),
        "not_filled": [t for t in trades if t["state"] != "FILLED"], "stuck_orders": stuck,
        "slippage_bps": None if not slip else {"mean": round(sum(slip) / len(slip), 2), "worst": round(max(slip), 2), "n": len(slip)},
        "order_to_fill_s": None if not fill_s else {"mean": round(sum(fill_s) / len(fill_s), 2), "worst": round(max(fill_s), 2)},
        "reconciles": dict(conn.execute(RECONCILE_SQL, (account, since)).fetchall()),
        "book_btc_from_fills": books, "account_balances": balances, "trades": trades,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--account", default="SYS")
    ap.add_argument("--hours", type=float, default=24)
    ap.add_argument("--trades", action="store_true", help="list every trade, not only the summary")
    args = ap.parse_args(argv)
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        print("DATABASE_URL is not set", file=sys.stderr)
        return 2
    import psycopg

    with psycopg.connect(url, connect_timeout=10) as conn:
        r = report(conn, args.account, datetime.now(UTC) - timedelta(hours=args.hours))
    if not args.trades:
        r.pop("trades")
    print(json.dumps(r, indent=2, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
