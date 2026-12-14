"""Settle a single game quote with Shop for either a resident or the Play client."""

from emuvista_agent.http import ServiceHTTPError
from emuvista_agent.outcome import ToolOutcomeError


def shop_purchase(quote, buyer, create_order, pay_order):
    """Both entry points use the same Shop request ID until delivery is confirmed."""
    pending = {'action_status': 'pending', 'requestId': quote['requestId'],
               'result': '尚未确认收货，请查订单和 inventory，勿另行转账。'}
    try:
        order = create_order({'requestId': quote['requestId'], 'items': [{'product': quote['product'], 'quantity': 1}]})
        pending['order'] = order['id']
        if (order['currency'] != 'USD' or order['amountMinor'] != quote['amountMinor']
                or [(i['product'], i['quantity']) for i in order['items']] != [(quote['product'], 1)]):
            return {'action_status': 'denied', 'result': '订单与商品不一致，未付款。'}
        orders = pay_order({'order': order['id']})['orders']
        if not any(o['id'] == order['id'] and o['paid'] and o.get('delivered') for o in orders):
            return pending
        return {'action_status': 'completed', 'order': order['id'], 'amountMinor': order['amountMinor'],
                'owner': buyer,
                'result': f"已支付 USD {order['amountMinor'] / 100:.2f}，{order['items'][0]['title']}已放入背包。"}
    except ToolOutcomeError as exc:
        if exc.result['outcome'] == 'rejected':
            return {'action_status': 'denied', 'result': str(exc)}
        return pending
    except ServiceHTTPError as exc:
        if exc.status == 409:
            return {'action_status': 'denied', 'result': '剩余库存已被预订或售罄。'}
        return pending
    except OSError:
        return pending
