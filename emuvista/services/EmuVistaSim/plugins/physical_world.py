"""Connect an EmuVistaSim map, resident homes and in-person shopping to H99."""

import hmac
import secrets

from emuvista.services.EmuVistaSim.plugins.play import deployment
from emuvista.services.EmuVistaSim.plugins.play.client import OnlinePlayer, game_handler
from emuvista.services.EmuVistaSim.plugins.play.wallet import PlayWallet, install_play_client, player_key
from emuvista.services.EmuVistaSim.world.server import bearer_identity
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
                        f'你住在{building.name}的{room.name}，使用{item.name}。回家用 enter {name} {destination}。'
                    )


def game_tools(game, world, market):
    from emuvista.services.AgentService import ToolPackage

    commands = ToolPackage(**game.getAgentTools())
    command = next(tool for tool in commands.manifest if tool['name'] == 'game.command')
    command['description'] = (
        f'你在{world.name}，可以自由行动。look 观察周围的道路、建筑、地表和能听到你的人。'
        'move 建筑名 步行到入口，停在室外。move x y z 步行到坐标（单位为米，东为正 x，北为正 y，地面 z 为 0），选择道路或空地。'
        '行走时可用 status 查看进度，stop 停下，再次 move 可改道。'
        'say 内容 与 10 米内的人说话，heard 是听到的新消息，listen 回顾最近的对话。'
        'rooms 建筑名 查看房间目录，enter 建筑名 [房间名或房号] 自动走到入口并进入，exit 出门。'
        '按 look 或 inventory 列出的名称操作，同名时带上名称末尾的数字，例如全麦面包2。inspect 物品名 查看物品和归属，sit 椅子名 坐下，stand 起身，get 物品名 拾取自己的物品。'
        '室内未开放的建筑只能用 move 到门口。场所和地表不能进入房间。'
        f'如需购物，执行 enter {market.name} 进入营业厅。'
        '到达后 look 查商品目录，buy 商品名 自动下单付款，inventory 看背包，exit 离店。'
        '按背包里的提示用 eat 食物名 吃掉一份食物，例如 eat 全麦面包。'
        '结果不明时先查 shop.orders 和 payment.history，避免重复购买。'
    )
    return commands


class PhysicalWorld:
    """Attach a physical map and its supermarket to an H99 world and its residents."""

    def __init__(self, emu, systems, map_path, shop_host):
        from emuvista.services.EmuVistaSim.world.map_objects import Supermarket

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
        self.merchant = {
            'id': 'qiushi_market', 'name': self.market.owner, 'email': 'qiushi-market@mail.com',
            'accounts': {
                'payment': {'group': 'SEED', 'password': 'QiushiPaymentDemo123!', 'balance': 0},
                'shop': {'password': 'QiushiShopDemo123!'},
            },
            'possessions': {'shop': Supermarket.shop_store(self.market)},
        }

    def add_residents(self, people, runtime, experiment):
        assign_homes(people, self.world)
        self.player = play_account(runtime, experiment)
        self.game.setResidents([{'id': p['id'], 'name': p['name']} for p in (self.merchant, self.player)])
        self.accounts = [*people, self.merchant, self.player]
        return self.accounts

    def connect(self):
        """Resolve wallets after E99 has initialized the accounts."""
        for person in self.accounts:
            person['accounts'].setdefault('email', {'email': person['email']})
        wallets = {p['id']: self.payment.getInitialAccountId(p['accounts']['payment']['group'], p['email'])
                   for p in self.accounts}
        self.game.connectPayment(self.payment, wallets).connectShop(self.shop, self.market.id, self.delivery_key)

    def getAgentTools(self):
        return game_tools(self.game, self.world, self.market)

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
