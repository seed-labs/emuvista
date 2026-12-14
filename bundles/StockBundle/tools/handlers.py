"""Agent-owned Stock Service actions and account queries."""

from functools import partial

from emuvista_agent.http import request
from emuvista_agent.mail import configuration as mailbox_configuration, messages

from .client import call, configuration, connection as authenticated_connection
from .client import opener as client_opener
from .client import register as registration_connection
from .client import service_configuration
from .skills.stock.scripts import stock


def register(arguments, context):
    config, transport = registration_connection(context, arguments.get("instance"))
    mail = mailbox_configuration(context)
    previous = max((message["uid"] for message in messages(mail, 50)), default=0)
    response = stock.register_account(config, transport, context.name)
    pending = getattr(context, "_stock_verify_after", {})
    context._stock_verify_after = pending
    pending[config["url"]] = previous
    return response


def verify_email(arguments, context):
    config = configuration(context, arguments.get("instance"))
    mail = mailbox_configuration(context)
    previous = getattr(context, "_stock_verify_after", {}).get(config["url"], 0)
    transport = registration_connection(context, arguments.get("instance"))[1]
    response = stock.verify_account(config, transport, mail, previous)
    getattr(context, '_stock_verify_after', {}).pop(config["url"], None)
    return response


def login(arguments, context):
    context._stock_sessions = {}
    config, _, _ = authenticated_connection(context, arguments.get("instance"))
    return {"status": "authenticated", "email": config["email"]}


def cash(arguments, context):
    return call(context, "/api/v1/cash", instance=arguments.get("instance"))


def positions(arguments, context):
    return call(context, "/api/v1/positions", instance=arguments.get("instance"))


def orders(arguments, context):
    return call(context, "/api/v1/orders", instance=arguments.get("instance"))


def market(arguments, context):
    config = service_configuration(context, arguments.get("instance"))
    transport = client_opener(config)
    return request(config, "/api/v1/market/" + arguments["symbol"], opener=transport)


def place_order(arguments, context):
    body = {key: arguments[key] for key in ("client_order_id", "symbol", "side", "quantity", "limit_price")}
    return call(context, "/api/v1/orders", method="POST", body=body,
                instance=arguments.get("instance"))


def buy_from_system(arguments, context):
    body = {key: arguments[key] for key in ("client_order_id", "symbol", "quantity", "max_unit_price")
            if key in arguments}
    return call(context, "/api/v1/system-purchases", method="POST", body=body,
                instance=arguments.get("instance"))


def cancel_order(arguments, context):
    return call(context, "/api/v1/orders/" + arguments["client_order_id"] + "/cancel",
                method="POST", body={}, instance=arguments.get("instance"))


def bank_links(arguments, context):
    return call(context, "/api/v1/bank-links", instance=arguments.get("instance"))


def bank_cards(arguments, context):
    cards = context.tools.invoke('bank.cards', {'bank': arguments['bank']})
    return stock.card_details(cards)


def link_bank_card(arguments, context):
    bank = arguments['bank']
    cards = context.tools.invoke('bank.cards', {'bank': bank})
    from emuvista_tools_bank.client import authorize_card
    return stock.link_card(partial(call, context, instance=arguments.get('instance')),
                           bank, arguments['card_id'], cards, partial(authorize_card, context, bank))


def unlink_bank_card(arguments, context):
    link_id = arguments["bank_link_id"]
    config, transport, headers = authenticated_connection(context, arguments.get("instance"))
    return request(config, "/api/v1/bank-links/" + link_id, method="DELETE",
                   opener=transport, headers=headers)


def deposit(arguments, context):
    body = {"id": arguments["id"], "bank_link_id": arguments["bank_link_id"],
            "amount": arguments["amount"]}
    return call(context, "/api/v1/cash/deposits", method="POST", body=body,
                instance=arguments.get("instance"))


def deposit_status(arguments, context):
    return call(context, "/api/v1/cash/deposits/" + arguments["id"],
                instance=arguments.get("instance"))
