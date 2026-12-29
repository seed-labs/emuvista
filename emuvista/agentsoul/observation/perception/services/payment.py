"""Payment 仅提取已确认完成的订单付款推送，查询和其他状态保留通用入口。"""

import re
from datetime import datetime
from decimal import Decimal


_PAID_ORDER = re.compile(
    r"\[payment\] Paid (?P<amount>[0-9]+(?:\.[0-9]+)?) (?P<currency>[A-Z]{3}) to (?P<party>[^·\r\n]+)\. · "
    r"(?P<created>[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}) UTC · "
    r"Order (?P<order>[1-9][0-9]{0,18}): (?P<merchant>[^·\r\n]+) · Check scripts/payment\.py transactions\."
)


def paid_order(text) -> dict | None:
    """仅接受完整模板。收款方称谓与订单标签独立保留，均不推断为人物账号。"""
    match = _PAID_ORDER.fullmatch(text) if isinstance(text, str) else None
    if not match or Decimal(match["amount"]) <= 0:
        return None
    if any(match[key] != match[key].strip() for key in ("party", "merchant")):
        return None
    try:
        created = datetime.fromisoformat(match["created"])
    except ValueError:
        return None

    return {
        "source": "payment", "origin": "observation", "type": "event",
        "time": created.isoformat() + "Z", "persons": [], "content": None,
        "details": {"action": "paid", "amount": match["amount"], "currency": match["currency"],
                    "to": match["party"], "order_id": int(match["order"]), "merchant": match["merchant"]},
    }
