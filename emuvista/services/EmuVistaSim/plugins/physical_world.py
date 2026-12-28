"""Connect resident homes and in-person shopping to an EmuVistaSim map."""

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


def assign_locations(people, world, register_ids):
    destinations = []
    register_ids = set(register_ids)
    homes = {p['name']: [] for p in people}
    for building in world.all_buildings:
        for room in building.rooms:
            for item in room.items:
                if item.type == 'bed' and item.owner in homes:
                    name, destination = world.entry_names(building, room)
                    homes[item.owner].append(
                        f'你住在{building.name}的{room.name}，使用{item.name}。回家用 enter {name} {destination}，睡觉用 sleep {item.name}，起床用 wake。'
                    )
            if any(item.id in register_ids for item in room.items):
                name, destination = world.entry_names(building, room)
                target = name if len(building.rooms) == 1 else f'{name} {destination}'
                destinations.append(f'enter {target}')

    guidance = f'你在{world.name}。'
    if destinations:
        guidance += '可用 ' + '、'.join(destinations) + ' 前往购物。'
    for person in people:
        if homes[person['name']]:
            person['knowledge']['home'] = ' '.join(homes[person['name']])
        person['knowledge']['game'] = guidance


def map_merchants(world, merchant_secret):
    """Create one Shop storefront and Payment wallet per sales room."""
    stores = {}
    for building in world.all_buildings:
        for room in building.rooms:
            registers = [r for r in CashRegister.in_room(room) if r.catalog and r.owner and r.owner != 'public']
            if registers:
                registers.sort(key=lambda r: r.id)
                # Use the lowest register ID so map ordering cannot change the account.
                stores[registers[0].id] = (building.name, registers)

    merchants = []
    register_ids = []
    # A saved Payment ledger requires stable account order and credentials.
    for store_id, (name, registers) in sorted(stores.items()):
        identity = 'store_' + uuid5(NAMESPACE_URL, f'emuvista:register:{store_id}').hex
        email = identity + '@mail.com'
        wallet_password = hmac.digest(merchant_secret, f'{identity}/payment'.encode(), 'sha256').hex()
        shop_password = hmac.digest(merchant_secret, f'{identity}/shop'.encode(), 'sha256').hex()
        register_ids.extend(r.id for r in registers)
        merchants.append({
            'id': identity, 'name': registers[0].owner, 'email': email,
            'accounts': {
                'payment': {'group': 'SEED', 'password': wallet_password, 'balance': 0},
                'shop': {'password': shop_password},
            },
            'possessions': {'shop': CashRegister.shop_store(name, registers)},
        })
    return merchants, register_ids


class PhysicalWorld:
    """Connect map residents and merchants to Shop and Payment."""

    def __init__(self, emu, systems, map_path, shop_host):
        self.world = WorldMap.load(map_path)
        self.shop, self.payment = systems['shop'], systems['payment']
        secret = self.shop.getPaymentRegistration()['secret'].encode()
        self.merchants, self.register_ids = map_merchants(self.world, secret)
        self.game = deployment.install_game(emu, map_path)
        self.speech_key = self.game.enableSpeechOverlay()
        deployment.install_shop_loader(shop_host)
        self.delivery_key = secrets.token_urlsafe(32)
        # Configure delivery before Shop initializes user accounts.
        self.shop.setInitialConfiguration({'delivery': {
            'url': f'http://{deployment.SIM_IP}:8088/shop/deliver', 'key': self.delivery_key,
        }})

    def enable_play(self, runtime, experiment):
        self.player = play_account(runtime, experiment)

    def initialize(self, residents):
        people = [person for person, _ in residents]
        assign_locations(people, self.world, self.register_ids)
        visitors = [self.player, *self.merchants]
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
            self.shop, self.delivery_key, registers=self.register_ids)

    def getAgentTools(self):
        return self.game.getAgentTools()

    def register(self, person, node):
        deployment.register_resident(self.game, person, node)

    def install_play(self, output):
        deployment.write_speech_key(output, self.speech_key)
        install_play_client(output, self.player, self.payment)


def online_play(output, ports, runtime, name, experiment, *, join=False):
    for label, port in ports.items():
        print(f'{label} → http://127.0.0.1:{port}/', flush=True)
    key = player_key(name, runtime)
    wallet = PlayWallet.load(output / 'play', ports, name, key)
    player = OnlinePlayer(name, output, key=key, wallet=wallet)
    if join:
        player.join()
    else:
        player.request('/health')
    return game_handler(online=player, osm=True, experiment=experiment)
