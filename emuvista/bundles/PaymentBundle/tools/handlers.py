"""Expose payment operations to LangChain."""

from functools import partial

from .skills.payment.scripts.client import PaymentError, PaymentSession, card_number, named_bank, resident_wallets, select_wallet
from .skills.payment.scripts import payment

MAX_PAYMENT_MINOR = 10000


def balance(arguments, context):
    items, _ = resident_wallets(context)
    return payment.balance(items, arguments.get('currency'), arguments.get('wallet'))


def _session(context):
    return PaymentSession(context.config, context.accounts['payment'].get('instance'))


def _wallet(arguments, context):
    items, headers = resident_wallets(context)
    return select_wallet(items, arguments.get('currency'), arguments.get('wallet')), headers


def transfer(arguments, context):
    return payment.preview(_session(context), arguments, *_wallet(arguments, context),
                           maximum_minor=MAX_PAYMENT_MINOR)


def banks(arguments, context):
    return payment.banks(arguments, *_wallet(arguments, context))


def cards(arguments, context):
    return payment.cards(arguments, *_wallet(arguments, context))


def link_card(arguments, context):
    number = card_number(arguments['card'], full=True)
    config, headers = _wallet(arguments, context)
    bank = named_bank(config, headers, arguments['bank'])
    if bank['id'] not in context.tool_config.get('bank', {}):
        raise PaymentError('The bank app is not installed.', 'Use a bank app available on this device.')
    selected = context.tools.invoke('bank.cards', {'bank': bank['id'], 'card': number}, source='card_link')
    from emuvista_tools_bank.skill.scripts.client import authorize_card

    return payment.link_card(config, headers, bank, number, selected, partial(authorize_card, context, bank['id']))


def unlink_card(arguments, context):
    return payment.unlink_card(arguments, *_wallet(arguments, context))


def cancel(arguments, context):
    items, _ = resident_wallets(context)
    return payment.cancel(_session(context), items)


def confirm(arguments, context):
    return payment.confirm(_session(context), *resident_wallets(context), arguments['choice'])


def receipt(arguments, context):
    return payment.receipt(arguments, *resident_wallets(context), _session(context))


def transactions(arguments, context):
    return payment.transactions(arguments, *resident_wallets(context), _session(context))
