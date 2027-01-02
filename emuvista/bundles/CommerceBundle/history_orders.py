"""Query the compiled merchant ledger without mixing it with spendable wallet balances."""
from contextlib import closing
import sqlite3

from operations import require


def search(database, query, page, roles):
    require(bool(roles & {'reports', 'reconcile'}), '需要报表或清算权限', 403)
    require(page.isascii() and page.isdecimal() and len(page) <= 7 and int(page) >= 1, '页码无效', 400)
    require(len(query) <= 100, '查询内容过长', 400)
    require(database.is_file(), '历史订单尚未载入', 503)
    with closing(sqlite3.connect(database.resolve().as_uri() + '?mode=ro&immutable=1', uri=True)) as db:
        db.row_factory = sqlite3.Row
        tables = ' FROM orders o JOIN merchants m ON o.shop=m.id'
        params = []
        if query:
            pattern = '%' + query.replace('!', '!!').replace('%', '!%').replace('_', '!_') + '%'
            tables += """ WHERE o.id=? OR o.shop=? OR o.customer=? OR m.name LIKE ? ESCAPE '!'
                OR o.id IN (SELECT order_id FROM order_references WHERE alias=?)"""
            params = [query, query, query, pattern, query]
        count = db.execute('SELECT count(*)' + tables, params).fetchone()[0]
        rows = db.execute("""SELECT o.id,o.at,m.name,o.shop,o.customer,o.cents,m.city,m.category,
            (SELECT group_concat(key,', ') FROM tickets WHERE order_id=o.id) tickets""" + tables +
            ' ORDER BY o.at DESC,o.id LIMIT 25 OFFSET ?', [*params, (int(page)-1)*25])
        return {'total': count, 'orders': [dict(r) for r in rows]}
