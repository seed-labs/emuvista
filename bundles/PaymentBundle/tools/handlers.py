"""Expose payment operations to LangChain."""

from .client import connection
from .skills.payment.scripts import payment



def balance(arguments, context):
    return payment.balance(arguments, *connection(context))


def transfer(arguments, context):
    return payment.transfer(arguments, *connection(context))


def banks(arguments, context):
    return payment.banks(arguments, *connection(context))


def cards(arguments, context):
    return payment.cards(arguments, *connection(context))


def card_payments(arguments, context):
    return payment.card_payments(arguments, *connection(context))


def card_payment(arguments, context):
    return payment.card_payment(arguments, *connection(context))


def receipt(arguments, context):
    return payment.receipt(arguments, *connection(context))


def history(arguments, context):
    return payment.history(arguments, *connection(context))
