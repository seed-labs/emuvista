"""Expose the same shop operations to LangChain using its configured identity."""

from functools import partial

from emuvista_agent.http import basic
from .client import Shop


def operate(command, arguments, context):
    account = context.accounts['shop']
    providers = context.tool_config['shop']
    shop = Shop(providers[account.get('instance') or next(iter(providers))], context.identity)
    shop.email = account.get('email') or context.persona['email']
    shop.headers = {'Authorization': basic(shop.email, account['password'])}

    def payment(group):
        context.tools.invoke('payment.balance', {}, source='checkout')
        from emuvista_tools_payment.client import resident_wallets, select_wallet
        wallets, headers = resident_wallets(context)
        return select_wallet(wallets, wallet=arguments.get('wallet'), group=group), headers

    if command == 'order':
        arguments = {**arguments, 'items': [{'product': item['product'], 'quantity': item.get('quantity', 1)}
                                             for item in arguments['items']]}
    result = shop.operate(command, arguments, payment)
    if result.get('status') == 'purchase_reminder':
        result['hint'] = result['hint'].replace('--buy-again', 'buy_again=true')
    if result.get('status') == 'confirmation_required':
        result['hint'] = result['hint'].replace('--confirm ', 'confirm=')
    return result


catalog = partial(operate, 'catalog')
product = partial(operate, 'product')
order = partial(operate, 'order')
orders = partial(operate, 'orders')
order_details = partial(operate, 'order_details')
checkout = partial(operate, 'checkout')
pay = partial(operate, 'pay')
cancel = partial(operate, 'cancel')
downloads = partial(operate, 'downloads')
read_download = partial(operate, 'read_download')
open_store = partial(operate, 'open_store')
store = partial(operate, 'store')
bind_wallet = partial(operate, 'bind_wallet')
my_products = partial(operate, 'my_products')
publish = partial(operate, 'publish')
edit_product = partial(operate, 'edit_product')
withdraw = partial(operate, 'withdraw')
relist = partial(operate, 'relist')
sales = partial(operate, 'sales')
sale_details = partial(operate, 'sale_details')
