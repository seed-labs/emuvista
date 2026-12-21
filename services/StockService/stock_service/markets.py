"""Public listings, anonymous order depth and trades for the simulated venue."""

from fastapi import HTTPException

from .db import connection
from .market_data import AlpacaMarketData
from .settings import settings


def require_symbol(symbol: str) -> str:
    symbol = symbol.strip().upper()
    if symbol not in settings.listings:
        raise HTTPException(status_code=404, detail="Unknown stock. Check the market list for a venue symbol.")
    return symbol


def _listing(symbol: str, connected: bool, quote: dict) -> dict:
    # Limit orders use the simulated venue. System purchases use a separate
    # inventory at the latest trade price from a recently checked data feed.
    reason = {
        "not_configured": "No external price feed is configured.",
        "unavailable": "The external feed has no usable trade price.",
        "stale": "The external price feed is out of date.",
    }.get(quote["trade_status"])
    return {
        "symbol": symbol,
        "name": settings.listings[symbol],
        "currency": "USD",
        "limit_orders": connected,
        "limit_orders_reason": None if connected else "The simulated exchange is disconnected.",
        "system_purchase": quote["trade_status"] == "live",
        "system_purchase_reason": reason,
        "provider_symbol": quote["provider_symbol"],
    }


def list_markets(q: str, connected: bool, market_data: AlpacaMarketData) -> list[dict]:
    query = q.strip().casefold()
    return [
        _listing(symbol, connected, market_data.quote(symbol))
        for symbol, name in sorted(settings.listings.items())
        if any(query in value.casefold() for value in (symbol, name, settings.market_symbols.get(symbol, "")))
    ]


def market_view(symbol: str, connected: bool, market_data: AlpacaMarketData) -> dict:
    symbol = require_symbol(symbol)
    with connection() as conn:
        orders = conn.execute(
            """SELECT side, limit_price AS price, SUM(quantity - filled_quantity) AS quantity,
                      COUNT(*) AS order_count
               FROM stock_orders
               WHERE symbol = %s AND quantity > filled_quantity AND (
                   status IN ('NEW', 'PARTIALLY_FILLED')
                   OR (status = 'CANCEL_PENDING' AND quantreplay_order_id IS NOT NULL)
               )
               GROUP BY side, limit_price
               ORDER BY side, CASE WHEN side = 'BUY' THEN -limit_price ELSE limit_price END""",
            (symbol,),
        ).fetchall()
        # A matched pair has a record for each participant. Publish the buy
        # side once, without identifiers or information from personal accounts.
        fills = conn.execute(
            """SELECT f.quantity, f.price, f.executed_at
               FROM stock_fills f JOIN stock_orders o ON o.id = f.order_id
               WHERE o.symbol = %s AND o.side = 'BUY'
               ORDER BY f.executed_at DESC, f.execution_id DESC LIMIT 50""",
            (symbol,),
        ).fetchall()
    quote = market_data.quote(symbol)
    return {
        **_listing(symbol, connected, quote),
        "quote": quote,
        "virtual_quote": {
            "best_bid": next((row["price"] for row in orders if row["side"] == "BUY"), None),
            "best_ask": next((row["price"] for row in orders if row["side"] == "SELL"), None),
            "last_trade_price": fills[0]["price"] if fills else None,
            "last_trade_at": fills[0]["executed_at"] if fills else None,
        },
        "orders": orders,
        "fills": fills,
    }
