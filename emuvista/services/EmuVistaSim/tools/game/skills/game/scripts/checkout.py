"""Settle a single game quote with Shop for either a resident or the Play client."""

from requests import HTTPError


def signed_in_shop(shop, email, password):
    """Use the same buyer credentials as the Shop service's resident client."""
    shop.http.auth = (email, password)
    shop.email = email
    return shop


def shop_purchase(quote, buyer, shop, session):
    """Both entry points use the same Shop request ID until delivery is confirmed."""
    pending = {'action_status': 'pending', 'requestId': quote['requestId'],
               'result': '尚未确认收货，请查订单和 inventory，勿另行转账。'}
    try:
        # Use the raw Shop response for minor units, request IDs and Sim delivery metadata.
        order = shop.call('/orders', {'requestId': quote['requestId'],
                                      'items': [{'product': quote['product'], 'quantity': 1}]})
        if order.get('status') == 'purchase_reminder':
            return {'action_status': 'denied', 'result': '请先核对已有订单，未重复下单。'}
        pending['order'] = order['id']
        if (order['currency'] != 'USD' or order['amountMinor'] != quote['amountMinor']
                or [(i['product'], i['quantity']) for i in order['items']] != [(quote['product'], 1)]):
            return {'action_status': 'denied', 'result': '订单与商品不一致，未付款。'}

        def payment(group):
            if group != session[1]['group']:
                raise ValueError('订单与钱包所属社区不一致。')
            return session

        if not order['paid']:
            shop.checkout(order['id'])
            shop.pay({'order': order['id']}, payment)
        orders = shop.call('/orders?limit=100')['orders']
        if not any(o['id'] == order['id'] and o['paid'] and o.get('delivered') for o in orders):
            return pending
        return {'action_status': 'completed', 'order': order['id'], 'amountMinor': order['amountMinor'],
                'owner': buyer,
                'result': f"已支付 USD {order['amountMinor'] / 100:.2f}，{order['items'][0]['title']}已放入背包。"}
    except HTTPError as exc:
        if exc.response.status_code == 409:
            return {'action_status': 'denied', 'result': '剩余库存已被预订或售罄。'}
        return pending
    except (OSError, RuntimeError, ValueError):
        return pending
