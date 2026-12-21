"""Account statements. Orders are instructions, transactions are actual fills."""

from datetime import date

from fastapi import HTTPException

from .db import connection


# Use the same receipt number on an instruction, its executions and cash postings.
ORDERS = """
    SELECT account_id, number, 'LIMIT' AS kind, symbol, side, quantity, filled_quantity,
           limit_price, average_fill_price, status, created_at, cancel_rejected_at
    FROM stock_orders
    UNION ALL
    SELECT account_id, number, 'SYSTEM', symbol, 'BUY', quantity, quantity,
           max_unit_price, unit_price, 'FILLED', created_at, NULL
    FROM stock_system_purchases
"""

TRANSACTIONS = """
    SELECT o.account_id, o.number, 'LIMIT' AS kind, o.symbol, o.side, f.quantity,
           f.price, ROUND(f.quantity * f.price, 2) AS total, f.executed_at AS created_at,
           f.execution_id AS sort_key
    FROM stock_fills f JOIN stock_orders o ON o.id = f.order_id
    UNION ALL
    SELECT account_id, number, 'SYSTEM', symbol, 'BUY', quantity, unit_price, total,
           created_at, ''
    FROM stock_system_purchases
"""

# Include pending and declined bank transfers, but count a settled transfer only once.
FUNDS = """
    SELECT t.account_id, t.number, t.direction AS kind, t.status, t.amount,
           CASE WHEN t.status <> 'COMPLETED' THEN 0
                WHEN t.direction = 'DEPOSIT' THEN t.amount ELSE -t.amount END AS balance_delta,
           t.created_at, NULL AS symbol, t.id::text AS sort_key
    FROM stock_cash_deposits t
    UNION ALL
    SELECT l.account_id, COALESCE(o.number, p.number), l.entry_type, 'COMPLETED',
           ABS(l.balance_delta), l.balance_delta, l.created_at, COALESCE(o.symbol, p.symbol),
           l.entry_id::text
    FROM stock_cash_ledger l
    LEFT JOIN stock_orders o ON o.id = l.order_id
    LEFT JOIN stock_system_purchases p ON p.account_id = l.account_id
        AND l.external_reference = 'system-purchase:' || p.account_id || ':' || p.client_order_id
    WHERE l.balance_delta <> 0 AND NOT EXISTS (
        SELECT 1 FROM stock_cash_deposits t WHERE t.id = l.entry_id AND t.account_id = l.account_id
    )
"""


def statement(account_id, section, number=None, symbol=None, side=None, state=None,
              start: date | None = None, end: date | None = None, page=1, limit=10):
    source = {"orders": ORDERS, "transactions": TRANSACTIONS, "funds": FUNDS}[section]
    conditions = ["account_id = %s"]
    values = [account_id]
    if start and end and start > end:
        raise HTTPException(422, "The start date must be on or before the end date")
    if start:
        conditions.append("created_at >= %s::date::timestamp AT TIME ZONE 'UTC'")
        values.append(start)
    if end:
        conditions.append("created_at < (%s::date + 1)::timestamp AT TIME ZONE 'UTC'")
        values.append(end)
    if side and section == "funds" or state and section == "transactions":
        raise HTTPException(422, "This filter is not available for this statement")
    for field, value in (("number", number), ("symbol", symbol), ("side", side), ("status", state)):
        if value is None:
            continue
        if field == "status" and value.upper() == "OPEN" and section == "orders":
            conditions.append("status IN ('PENDING', 'NEW', 'PARTIALLY_FILLED', 'CANCEL_PENDING')")
        else:
            conditions.append(field + " = %s")
            values.append(value.upper() if isinstance(value, str) else value)
    sort = "created_at DESC, number DESC" + ("" if section == "orders" else ", sort_key DESC")
    query = f"SELECT * FROM ({source}) entries WHERE {' AND '.join(conditions)} ORDER BY {sort} LIMIT %s OFFSET %s"
    with connection() as conn:
        rows = conn.execute(query, (*values, limit + 1, (page - 1) * limit)).fetchall()
    items = [{**{k: v for k, v in row.items() if k not in ("account_id", "sort_key")}, "currency": "USD"}
             for row in rows[:limit]]
    return {"items": items, "page": page, "limit": limit, "hasMore": len(rows) > limit}
