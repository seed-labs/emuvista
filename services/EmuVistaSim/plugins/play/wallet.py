"""Install and use Play's host-side Shop and Payment clients."""

import json
import os
import shutil
import sys
from functools import partial
from hashlib import sha256
from pathlib import Path
from uuid import UUID, uuid4

from services.EmuVistaSim.world.server import bearer_identity

ROOT = Path(__file__).resolve().parents[4]


def install_play_client(output, player, payment):
    """Stage the standard-library clients used by Play, without an LLM or an agent container."""
    directory = output / 'play'
    directory.mkdir(mode=0o700)
    accounts = player['accounts']
    wallet = payment.getInitialAccountId(accounts['payment']['group'], accounts['email']['email'])
    with (directory / 'account.json').open('w', encoding='utf-8') as stream:
        os.fchmod(stream.fileno(), 0o600)
        json.dump({**player, 'wallet': wallet}, stream)
    clients = directory / 'emuvista_agent'
    clients.mkdir()
    for path in (ROOT / 'services/AgentService/tools/clients').glob('*.py'):
        shutil.copyfile(path, clients / path.name)
    shutil.copyfile(ROOT / 'bundles/PaymentBundle/tools/client.py', directory / 'payment_client.py')
    shutil.copyfile(ROOT / 'services/ShopService/tools/skills/shop/scripts/shop.py', directory / 'shop_client.py')
    shutil.copyfile(ROOT / 'services/EmuVistaSim/tools/game/checkout.py', directory / 'checkout.py')


def player_key(name, runtime):
    # Reuse the same avatar after a browser refresh or a Play restart.
    runtime.mkdir(mode=0o700, exist_ok=True)
    path = runtime / ("play-" + sha256(name.encode()).hexdigest() + ".key")
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return UUID(path.read_text().strip())
    key = uuid4()
    with os.fdopen(fd, "w") as stream:
        stream.write(str(key))
    return key


class PlayWallet:
    """Use the deployed Shop and Payment clients locally. Only display results reach the browser."""

    @classmethod
    def load(cls, directory, ports, name, key):
        path = directory / "account.json"
        if not path.is_file():
            return None
        account = json.loads(path.read_text(encoding="utf-8"))
        if name != account["name"] or bearer_identity(key) != account["id"]:
            return None
        sys.path.insert(0, str(directory.resolve()))
        try:
            return cls(account, ports)
        finally:
            sys.path.pop(0)

    def __init__(self, account, ports):
        import payment_client
        import shop_client
        from checkout import shop_purchase
        from emuvista_agent.http import request

        self.identity = account["id"]
        self.name = account["name"]
        accounts = account["accounts"]
        email = accounts["email"]["email"]
        wallet = accounts["payment"]
        payment = f"http://127.0.0.1:{ports.get('payment', 8443)}"
        self.login = partial(payment_client.login, {
            "email": email, "password": wallet["password"], "account": account["wallet"],
            "group": wallet["group"], "authURL": payment + "/auth",
            "accountingURL": payment + "/accounting/" + wallet["group"],
        })
        self.request = request
        self.shop = shop_client
        self.purchase = shop_purchase
        self.online_quotes = {}
        self.store = partial(shop_client.shop_request, {"url": f"http://127.0.0.1:{ports.get('shop', 8449)}"},
                             {"email": email, "password": accounts["shop"]["password"]})

    def execute(self, player, command, *, checkout_walk_id=None):
        if player.identity != self.identity:
            raise RuntimeError("游戏角色与钱包不匹配。")
        if command.lower() == "orders":
            orders = self.shop.orders({}, self.store)["orders"]
            delivered = {order["id"] for order in orders if order.get("delivered")}
            self.online_quotes = {code: quote for code, quote in self.online_quotes.items()
                                  if quote.get("order") not in delivered}
            lines = []
            for order in orders:
                status = "已收货" if order.get("delivered") else "已付款，待收货" if order["paid"] else "待付款"
                items = "、".join(f"{i['title']} ×{i['quantity']}" for i in order["items"])
                lines.append(f"#{order['id']} {items} USD {order['amountMinor'] / 100:.2f}（{status}）")
            return {"result": "\n".join(lines) or "暂无订单。"}
        session = self.login()
        config, headers = session
        account = self.request({"url": config["accountingURL"]}, "/accounts/" + config["account"], headers=headers)
        balance = account["data"]["attributes"]["balance"]
        if command.lower() == "balance":
            return {"result": f"钱包余额 USD {balance / 100:.2f}。"}
        words = command.split()
        if words[0].lower() == "buy_online":
            if len(words) != 2:
                return {"result": "用法：buy_online 商品ID。"}
            return self.buy_online(words[1], balance, session)
        body = {"command": command, "budget_minor": balance}
        if checkout_walk_id:
            body["checkout_walk_id"] = checkout_walk_id
        quote = player.request("/command", body)
        if quote.get("action_status") != "payment_required":
            return quote
        return self.checkout(quote, session)

    def checkout(self, quote, session):
        return self.purchase(quote, self.name, lambda args: self.shop.order(args, self.store),
                             lambda args: self.shop.pay(args, self.store, lambda: session))

    def buy_online(self, code, balance, session):
        """Play-only shortcut. Keep the same Shop request ID if checkout is uncertain."""
        quote = self.online_quotes.get(code)
        if quote is None:
            products = self.shop.catalog({}, self.store)["products"]
            product = next((p for p in products if p.get("item") == code and p["currency"] == "USD"), None)
            if product is None or product["stock"] == 0:
                return {"result": "找不到该商品或已售罄。"}
            if balance < product["priceMinor"]:
                return {"result": "钱包余额不足，未购买。"}
            quote = {"requestId": str(uuid4()), "product": product["id"], "amountMinor": product["priceMinor"]}
            self.online_quotes[code] = quote
        result = self.checkout(quote, session)
        if result["action_status"] != "pending":
            del self.online_quotes[code]
        elif "order" in result:
            quote["order"] = result["order"]
        return result
