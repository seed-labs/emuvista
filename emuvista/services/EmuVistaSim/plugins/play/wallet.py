"""Install and use Play's host-side Shop and Payment clients."""

import json
import os
import shutil
import sys
from hashlib import sha256
from pathlib import Path
from uuid import UUID, uuid4

from emuvista.services.EmuVistaSim.world.game import bearer_identity

ROOT = Path(__file__).resolve().parents[4]


def install_play_client(output, player, payment):
    """Stage the Shop and Payment clients used by Play, without an LLM or an agent container."""
    directory = output / 'play'
    directory.mkdir(mode=0o700)
    accounts = player['accounts']
    wallet = payment.getInitialAccountId(accounts['payment']['group'], accounts['email']['email'])
    with (directory / 'account.json').open('w', encoding='utf-8') as stream:
        os.fchmod(stream.fileno(), 0o600)
        json.dump({**player, 'wallet': wallet}, stream)
    shutil.copyfile(ROOT / 'services/ShopService/app/skill/scripts/client.py', directory / 'shop_client.py')
    shutil.copyfile(ROOT / 'bundles/PaymentBundle/tools/skills/payment/scripts/client.py', directory / 'payment_client.py')
    shutil.copyfile(ROOT / 'services/EmuVistaSim/tools/game/skills/game/scripts/checkout.py', directory / 'checkout.py')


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
        from checkout import shop_purchase, signed_in_shop

        self.identity = account["id"]
        self.name = account["name"]
        accounts = account["accounts"]
        email = accounts["email"]["email"]
        wallet = accounts["payment"]
        payment = f"http://127.0.0.1:{ports.get('payment', 8443)}"
        self.wallet = {"account": account["wallet"], "group": wallet["group"],
                       "accountingURL": payment + "/accounting/" + wallet["group"]}
        self.auth_url = payment + "/auth"
        self.credentials = {"grant_type": "password", "client_id": "komunitin-app",
                            "username": email, "password": wallet["password"],
                            "scope": "email accounting:read accounting:write"}
        self.payment = payment_client
        provider = {"url": f"http://127.0.0.1:{ports.get('shop', 8449)}"}
        shop = signed_in_shop(shop_client.Shop(provider, self.identity), email, accounts["shop"]["password"])
        self.store = shop.call
        self.checkout = lambda quote, session: shop_purchase(quote, self.name, shop, session)

    def execute(self, player, command, *, checkout_walk_id=None):
        if player.identity != self.identity:
            raise RuntimeError("游戏角色与钱包不匹配。")
        if command.lower() == "orders":
            orders = self.store('/orders?limit=100')["orders"]
            lines = []
            for order in orders:
                status = "已收货" if order.get("delivered") else "已付款，待收货" if order["paid"] else "待付款"
                items = "、".join(f"{i['title']} ×{i['quantity']}" for i in order["items"])
                lines.append(f"{items} USD {order['amountMinor'] / 100:.2f}（{status}）")
            return {"result": "\n".join(lines) or "暂无订单。"}
        token = self.payment.payment_request(self.auth_url + "/token", method="POST",
                                             data=self.credentials)["access_token"]
        headers = {"Authorization": "Bearer " + token}
        session = self.payment, self.wallet, headers
        account = self.payment.payment_request(self.wallet["accountingURL"] + "/accounts/" + self.wallet["account"],
                                               headers=headers)
        balance = account["data"]["attributes"]["balance"]
        if command.lower() == "balance":
            return {"result": f"钱包余额 USD {balance / 100:.2f}。"}
        body = {"command": command, "budget_minor": balance}
        if checkout_walk_id:
            body["checkout_walk_id"] = checkout_walk_id
        quote = player.request("/command", body)
        if quote.get("action_status") != "payment_required":
            return quote
        return self.checkout(quote, session)
