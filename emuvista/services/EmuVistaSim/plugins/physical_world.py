"""Connect an EmuVistaSim map, resident homes and in-person shopping to H99."""

import hmac
import secrets
from uuid import NAMESPACE_URL, uuid5

from emuvista.services.EmuVistaSim.plugins.play import deployment
from emuvista.services.EmuVistaSim.plugins.play.client import OnlinePlayer, game_handler
from emuvista.services.EmuVistaSim.plugins.play.wallet import (
    PlayWallet,
    install_play_client,
    player_key,
)
from emuvista.services.EmuVistaSim.world.game import bearer_identity
from emuvista.services.EmuVistaSim.world.map_objects import CashRegister
from emuvista.services.EmuVistaSim.world.world_map import WorldMap

PAYMENT = 'payment-gateway'
SHOP = 'hnode_154_shop'


def play_account(runtime, experiment):
    """Keep the two logins stable for saved ledgers without sharing the Play bearer key."""
    name = '玩家'
    key = player_key(name, runtime)
    return {
        'id': bearer_identity(key), 'name': name, 'email': 'player@mail.com',
        'accounts': {
            'payment': {'group': 'SEED', 'balance': 100,
                        'password': hmac.digest(key.bytes, f'{experiment.lower()}/payment'.encode(), 'sha256').hex()},
            'shop': {'password': hmac.digest(key.bytes, f'{experiment.lower()}/shop'.encode(), 'sha256').hex()},
        },
        'possessions': {},
    }


def assign_homes(people, world):
    by_name = {p['name']: p for p in people}
    for building in world.all_buildings:
        for room in building.rooms:
            for item in room.items:
                if item.type == 'bed' and item.owner in by_name:
                    name, destination = world.entry_names(building, room)
                    by_name[item.owner]['knowledge']['home'] = (
                        f'你住在{building.name}的{room.name}，使用{item.name}。回家用 enter {name} {destination}，睡觉用 sleep {item.name}，起床用 wake。'
                    )


def map_merchants(world, market, merchant_secret):
    """Create a Shop storefront and Payment wallet for each mapped sales counter."""
    primary = market.get_room('sales_floor').get_item('checkout')
    stores = []
    for building in world.all_buildings:
        for room in building.rooms:
            for register in room.items:
                if (isinstance(register, CashRegister) and register is not primary
                        and register.catalog and register.owner != 'public'):
                    stores.append((building, register))

    merchants = {}
    stores.sort(key=lambda pair: pair[1].id)
    for building, register in [(market, primary), *stores]:
        if register is primary:
            # Preserve existing account IDs and the Play shortcut for bread.
            identity, email = 'qiushi_market', 'qiushi-market@mail.com'
            wallet_password, shop_password = 'QiushiPaymentDemo123!', 'QiushiShopDemo123!'
        else:
            identity = 'store_' + uuid5(NAMESPACE_URL, f'emuvista:register:{register.id}').hex
            email = identity + '@mail.com'
            # Shop restores its merchant secret with --state. Payment checks the
            # entire seed, including passwords, when resuming the same world.
            wallet_password = hmac.digest(merchant_secret, f'{identity}/payment'.encode(), 'sha256').hex()
            shop_password = hmac.digest(merchant_secret, f'{identity}/shop'.encode(), 'sha256').hex()
        merchants[register.id] = {
            'id': identity, 'name': register.owner, 'email': email,
            'accounts': {
                'payment': {'group': 'SEED', 'password': wallet_password, 'balance': 0},
                'shop': {'password': shop_password},
            },
            'possessions': {'shop': register.shop_store(building.name, primary=register is primary)},
        }
    return merchants


class PhysicalWorld:
    """Attach a physical map and its merchants to an H99 world and its residents."""

    def __init__(self, emu, systems, map_path, shop_host):
        self.world = WorldMap.load(map_path)
        self.market = self.world.building('osm_way_529027115')
        if not self.market or not self.market.owner:
            raise ValueError('地图缺少求是生活超市或店主。')
        self.game = deployment.install_game(emu, map_path)
        self.speech_key = self.game.enableSpeechOverlay()
        self.shop, self.payment = systems['shop'], systems['payment']
        deployment.install_shop_loader(shop_host)
        self.delivery_key = secrets.token_urlsafe(32)
        # Configure delivery before E99 adds any users, including Carol's digital store.
        self.shop.setInitialConfiguration({'delivery': {
            'url': f'http://{deployment.SIM_IP}:8088/shop/deliver', 'key': self.delivery_key,
        }})
        self.merchants = map_merchants(self.world, self.market, self.shop.getPaymentRegistration()['secret'].encode())

    def enable_play(self, runtime, experiment):
        self.player = play_account(runtime, experiment)

    def initialize(self, residents):
        people = [person for person, _ in residents]
        assign_homes(people, self.world)
        for person in people:
            person['knowledge']['game'] = f'你在{self.world.name}，可用 enter {self.market.name} 进入超市。'

        # Keep the existing supermarket and Play account positions in the seed data.
        market, *others = self.merchants.values()
        visitors = [market, self.player, *others]
        if len({p['name'] for p in [*people, *visitors]}) != len(people) + len(visitors):
            raise ValueError('居民和商户需要独立的名称以绑定各自的钱包。')
        self.game.setResidents([{'id': p['id'], 'name': p['name']} for p in visitors])
        for p in visitors:
            p['accounts']['email'] = {'email': p['email']}
        extra = [(p, p) for p in visitors]
        self.payment.initialize(extra)
        self.shop.initialize(extra)
        wallets = {p['id']: self.payment.getInitialAccountId(
            p['accounts']['payment']['group'], p['accounts']['payment']['email'])
            for p in [*people, *visitors]}
        self.game.connectPayment(self.payment, wallets).connectShop(
            self.shop, self.market.id, self.delivery_key, registers=self.merchants)

    def getAgentTools(self):
        return self.game.getAgentTools()

    def register(self, person, node):
        deployment.register_resident(self.game, person, node)

    def install_play(self, output):
        deployment.write_speech_key(output, self.speech_key)
        install_play_client(output, self.player, self.payment)


def online_play(output, services, runtime, name, experiment, *, join=False):
    ports = {}
    for label, service in (('payment', PAYMENT), ('shop', SHOP)):
        ports[label] = int(services[service]['ports'][0]['published'])
        print(f'{label} → http://127.0.0.1:{ports[label]}/', flush=True)
    key = player_key(name, runtime)
    wallet = PlayWallet.load(output / 'play', ports, name, key)
    player = OnlinePlayer(name, output, key=key, wallet=wallet)
    if join:
        player.join()
    else:
        player.request('/health')
    return game_handler(online=player, osm=True, experiment=experiment, online_item='bread')
