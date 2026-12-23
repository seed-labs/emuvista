"""LangChain tools for a resident's stock account."""

import json
import ssl
import threading
from functools import partial
from urllib.request import HTTPSHandler, ProxyHandler, Request, build_opener


_lock = threading.RLock()


def service_configuration(context, instance=None):
    providers = context.tool_config.get("stock", {})
    instance = instance or next(iter(providers), None)
    if not instance or instance not in providers:
        raise ValueError("Stock Service is not configured for this agent")
    return providers[instance]


def configuration(context, instance=None):
    provider = service_configuration(context, instance)
    account = context.accounts.get("stock", {})
    email = account.get("email") or context.accounts.get("email", {}).get("email")
    password = account.get("password")
    if not email or not password:
        raise ValueError("Configure this agent's stock email and password")
    return {**provider, "email": email, "password": password}


def opener(config):
    tls = ssl.create_default_context(cadata=config["certificate"])
    return build_opener(ProxyHandler({}), HTTPSHandler(context=tls))


def stock_request(config, path, *, opener, method='GET', headers=None, body=None):
    req = Request(config['url'].rstrip('/') + path, headers=headers or {}, method=method)
    if body is not None:
        req.add_header('Content-Type', 'application/json')
        req.data = json.dumps(body).encode()
    with opener.open(req, timeout=config.get('timeout', 15)) as response:
        return json.load(response) if response.status != 204 else None


def connection(context, instance=None):
    config = configuration(context, instance)
    with _lock:
        sessions = getattr(context, "_stock_sessions", {})
        context._stock_sessions = sessions
        cached = sessions.get(config["url"])
        if cached:
            return config, *cached
        transport, headers = _login(config)
        sessions[config["url"]] = (transport, headers)
        return config, transport, headers


def _login(config):
    transport = opener(config)
    response = stock_request(config, "/api/v1/accounts/login", method="POST", opener=transport,
                             body={"email": config["email"], "password": config["password"]})
    return transport, {"Authorization": "Bearer " + response["api_key"]}


def call(context, path, *, method="GET", body=None, instance=None):
    config, transport, headers = connection(context, instance)
    return stock_request(config, path, method=method, body=body, opener=transport, headers=headers)


def register_account(config, transport, name):
    result = stock_request(config, '/api/v1/accounts/register', method='POST', opener=transport,
                           body={'email': config['email'], 'password': config['password'], 'display_name': name})
    return {**result, 'sender': config['sender'],
            'next': 'Read your stock verification email and enter its code with stock.verify_email.'}


def verify_account(config, transport, otp):
    return stock_request(config, '/api/v1/accounts/verify-email', method='POST', opener=transport,
                         body={'email': config['email'], 'code': otp})


def card_details(cards):
    return [{'cardId': card['cardId'], 'type': card['type'], 'maskedCard': '••••' + str(card['number'])[-4:],
             'currency': card['currency'], 'status': card['status']}
            for card in cards]


def link_card(stock, bank, card_id, cards, authorize):
    selected = next((card for card in cards if str(card.get('cardId')) == card_id), None)
    if selected is None or selected.get('status') != 'active':
        raise ValueError('Choose an active card from bank_cards at this bank.')
    begin = stock('/api/v1/bank-links', method='POST', body={
        'bank': bank, 'card_id': selected['cardId'], 'card_number': selected['number'],
    })
    callback = authorize(begin['authorization_url'], begin['redirect_uri'], selected['cardId'])
    return stock('/api/v1/bank-links/complete', method='POST', body=callback)


def register(arguments, context):
    config = configuration(context, arguments.get("instance"))
    return register_account(config, opener(config), context.name)


def verify_email(arguments, context):
    config = configuration(context, arguments.get("instance"))
    return verify_account(config, opener(config), arguments["otp"])


def login(arguments, context):
    context._stock_sessions = {}
    config, _, _ = connection(context, arguments.get("instance"))
    return {"status": "authenticated", "email": config["email"]}


def cash(arguments, context):
    return call(context, "/api/v1/cash", instance=arguments.get("instance"))


def positions(arguments, context):
    return call(context, "/api/v1/positions", instance=arguments.get("instance"))


def orders(arguments, context):
    return call(context, "/api/v1/orders", instance=arguments.get("instance"))


def market(arguments, context):
    config = service_configuration(context, arguments.get("instance"))
    transport = opener(config)
    return stock_request(config, "/api/v1/market/" + arguments["symbol"], opener=transport)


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
    return card_details(cards)


def link_bank_card(arguments, context):
    bank = arguments['bank']
    cards = context.tools.invoke('bank.cards', {'bank': bank})
    from emuvista_tools_bank.skill.scripts.client import authorize_card
    return link_card(partial(call, context, instance=arguments.get('instance')),
                           bank, arguments['card_id'], cards, partial(authorize_card, context, bank))


def unlink_bank_card(arguments, context):
    link_id = arguments["bank_link_id"]
    config, transport, headers = connection(context, arguments.get("instance"))
    return stock_request(config, "/api/v1/bank-links/" + link_id, method="DELETE",
                         opener=transport, headers=headers)


def deposit(arguments, context):
    body = {"id": arguments["id"], "bank_link_id": arguments["bank_link_id"],
            "amount": arguments["amount"]}
    return call(context, "/api/v1/cash/deposits", method="POST", body=body,
                instance=arguments.get("instance"))


def deposit_status(arguments, context):
    return call(context, "/api/v1/cash/deposits/" + arguments["id"],
                instance=arguments.get("instance"))
