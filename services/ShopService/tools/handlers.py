"""Expose marketplace operations to LangChain."""

from functools import partial
from .skills.shop.scripts import shop


def _request(context):
    account = context.accounts['shop']
    providers = context.tool_config['shop']
    provider = providers[account.get('instance') or next(iter(providers))]
    email = account.get('email', context.accounts['email']['email'])
    return partial(shop.shop_request, provider, {**account, 'email': email})


def pay(arguments, context):
    context.tools.invoke('payment.banks', {}, source='checkout')
    from emuvista_tools_payment.client import connection
    return shop.pay(arguments, _request(context), lambda group: connection(context, group=group))



def catalog(arguments, context):
    return shop.catalog(arguments, _request(context))


def open_store(arguments, context):
    return shop.open_store(arguments, _request(context))


def publish(arguments, context):
    return shop.publish(arguments, _request(context))


def order(arguments, context):
    return shop.order(arguments, _request(context))


def checkout(arguments, context):
    return shop.checkout(arguments, _request(context))


def orders(arguments, context):
    return shop.orders(arguments, _request(context))


def sales(arguments, context):
    return shop.sales(arguments, _request(context))


def downloads(arguments, context):
    return shop.downloads(arguments, _request(context))


def read_download(arguments, context):
    return shop.read_download(arguments, _request(context))
