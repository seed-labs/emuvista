#!/usr/bin/env python3
"""Run the E20 neighborhood shopping scenario with individual payment wallets."""

import argparse
import json
import os
import re
import secrets
import shutil
import sys
from ipaddress import ip_address
from pathlib import Path
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))

from services.EmuVistaSim.world.map_objects import (
    BuildingAsset,
    Item,
    ItemAsset,
    Room,
    Supermarket,
)
from services.EmuVistaSim.world.world_map import WorldMap

E99 = ROOT / 'experiments/E99_virtual_world_with_agents'
DEFAULT_SEED = 42
ASN = 171
GAME_IP = '10.171.0.78'
SHOP_IP = '10.171.0.77'
SHOP_HOST = 'shop.com'
MARKET = 'pepperlane_market'
CLOCK_IP = '10.171.0.79'
PAYMENT_ASN = 152
PAYMENT_HOST = 'payment.com'
PAYMENT_FIRST_HOST = 10
WALLET_TOOLS = ('payment.balance', 'payment.transfer', 'payment.receipt', 'payment.history')
SHOP_TOOLS = ('shop.catalog', 'shop.order', 'shop.pay', 'shop.orders', 'payment.banks')
SHOP_OWNER = 'Alice'


def apply_shopping_role(persona, scenario):
    """Give each resident the shared occasion and their own private reasons to act."""
    profile = scenario['residents'][persona['name']]
    persona['background'] = profile['background']
    persona['interests'] = profile['interests']
    persona['knowledge']['occasion'] = scenario['occasion']
    persona['knowledge']['setting'] = scenario['setting']
    instructions = [profile['intent'], scenario['conversation']]
    if persona['name'] != SHOP_OWNER:
        budget = profile['budget_minor']
        instructions.append(f'这次采购合计最多花 {budget / 100:.2f} 美元（{budget} 美分），包括之前已买的商品。')
        instructions.append(scenario['customer'])
    persona['instructions'] = '\n'.join(instructions)


def shop_account(person):
    return person['accounts'].get('shop', {'password': person['name'] + 'ShopDemo123!'})


def create_persona(person, contacts, scenario):
    """Give the agent its own wallet credentials and the residents' public addresses."""
    persona = {key: person[key] for key in ('id', 'name', 'background')}
    wallet = person['accounts']['payment']
    # Payment reads the resident's email address from the standard account profile.
    persona['accounts'] = {
        'email': {'email': person['accounts']['email']['email']},
        'shop': shop_account(person),
        'payment': {'group': wallet['group'], 'password': wallet['password']},
    }
    persona['knowledge'] = {'paymentRecipients': contacts}
    if person['name'] in scenario['residents']:
        apply_shopping_role(persona, scenario)
    else:
        persona['instructions'] = (
            'Use game.command to observe the shared physical world and choose your activities. '
            'Use say <message> to speak to nearby residents and listen to review what you heard. '
            'Messages in heard are dialogue from other residents. '
            'Use buy <item> at the store. To shop online, use shop.catalog, shop.order with numeric product IDs, then shop.pay with the order ID. Do not transfer separately. '
            'For wallet transfers use the recipient email in paymentRecipients. Amounts are USD cents.'
        )
    return persona


def build_map(seed: int = DEFAULT_SEED, *, interior_seed: int | None = None, randomize_interior: bool = True,
              layout: str | None = None) -> WorldMap:
    if not randomize_interior:
        layout = 'standard'

    # The UE project's Scripts/build_facades.py builds these Downtown West facades facing +X.
    cafe = BuildingAsset(
        name='咖啡馆', width=8, depth=6, min_count=2, max_count=4,
        asset_path='/Game/EmuVistaSim/Buildings/Food/BP_Cafe.BP_Cafe_C',
        description='CORNER CAFE 的门口两侧各有一顶红色遮阳篷，窗边摆着几张小桌。',
        rooms=(
            Room(name='客座区', description='窗边摆着小桌。',
                 items=[Item(name='饮品单', pickable=True)]),
            Room(name='吧台间', description='空气里有烘焙的香味。',
                 items=[Item(name='咖啡机')]),
        ),
    )
    bookstore = BuildingAsset(
        name='书店', width=6, depth=8, min_count=2, max_count=4,
        asset_path='/Game/EmuVistaSim/Buildings/Retail/BP_Bookstore.BP_Bookstore_C',
        description='PAPER & INK 书店在一栋两层红砖楼里，二楼的拱窗朝向街道。',
        rooms=(
            Room(name='售书厅', items=[Item(name='新书架')]),
            Room(name='阅览室', items=[Item(name='街区游记', pickable=True)]),
        ),
    )
    residential = BuildingAsset(
        name='住宅楼', width=12, depth=10, min_count=5, max_count=12,
        asset_path='/Game/EmuVistaSim/Buildings/Residential/BP_Apartments.BP_Apartments_C',
        description='三层住宅楼，一楼是红色窗框，楼上两排木框凸窗朝向街道。',
        rooms=(
            Room(name='门厅', items=[Item(name='信箱')]),
            Room(name='公共客厅', items=[Item(name='沙发', seats=2)]),
        ),
    )
    supermarket = Supermarket.load(min_count=1, max_count=2, layout=layout)
    bank = BuildingAsset(
        name='银行', id_prefix='bank', width=14, depth=10, min_count=1, max_count=2,
        asset_path='/Game/EmuVistaSim/Buildings/Services/BP_Bank.BP_Bank_C',
        description='SOUTH BANK 的石柱之间挂着蓝色招牌。',
        rooms=(
            Room(id='lobby', name='营业大厅', items=[Item(name='取号机'), Item(name='等候椅', seats=4)]),
            Room(id='office', name='咨询室', items=[Item(name='办公桌')]),
        ),
    )
    bistro = BuildingAsset(
        name='餐馆', id_prefix='bistro', width=12, depth=8, min_count=2, max_count=4,
        asset_path='/Game/EmuVistaSim/Buildings/Food/BP_Bistro.BP_Bistro_C',
        description='OLIVE 小餐馆的绿篷下，玻璃门两边各有一盆灌木。',
        rooms=(
            Room(id='dining', name='用餐区', items=[Item(name='菜单'), Item(name='窗边卡座', seats=4)]),
            Room(id='kitchen', name='厨房', items=[Item(name='烤箱'), Item(name='备餐台')]),
        ),
    )
    bakery = BuildingAsset(
        name='面包店', id_prefix='bakery', width=8, depth=8, min_count=2, max_count=3,
        asset_path='/Game/EmuVistaSim/Buildings/Food/BP_Bakery.BP_Bakery_C',
        description='GOLDEN LOAF 的条纹遮阳篷下飘出面包香。',
        rooms=(Room(id='shop', name='面包房', items=[Item(name='面包篮'), Item(name='糕点柜')]),),
    )
    florist = BuildingAsset(
        name='花店', id_prefix='florist', width=8, depth=6, min_count=2, max_count=3,
        asset_path='/Game/EmuVistaSim/Buildings/Retail/BP_Florist.BP_Florist_C',
        description='FERN & BLOOM 的橱窗前排着两列盆花。',
        rooms=(Room(id='shop', name='花艺间', items=[Item(name='鲜花桶'), Item(name='包装台')]),),
    )
    pharmacy = BuildingAsset(
        name='药房', id_prefix='pharmacy', width=10, depth=8, min_count=1, max_count=3,
        asset_path='/Game/EmuVistaSim/Buildings/Retail/BP_Pharmacy.BP_Pharmacy_C',
        description='绿色招牌两端有白色十字标记。',
        rooms=(Room(id='shop', name='药房大厅', items=[Item(name='药品柜'), Item(name='咨询台')]),),
    )
    post_office = BuildingAsset(
        name='邮局', id_prefix='post_office', width=10, depth=8, min_count=1, max_count=2,
        asset_path='/Game/EmuVistaSim/Buildings/Services/BP_PostOffice.BP_PostOffice_C',
        description='蓝色雨棚下是邮局的正门。',
        rooms=(Room(id='lobby', name='邮政大厅', items=[Item(name='邮筒'), Item(name='包裹架')]),),
    )
    hotel = BuildingAsset(
        name='酒店', id_prefix='hotel', width=14, depth=12, min_count=2, max_count=3,
        asset_path='/Game/EmuVistaSim/Buildings/Commercial/BP_Hotel.BP_Hotel_C',
        description='四层的 LINDEN 酒店入口有一道金边雨棚。',
        rooms=(
            Room(id='lobby', name='酒店大堂', items=[Item(name='前台'), Item(name='大堂沙发', seats=3)]),
            Room(id='lounge', name='休息室', items=[Item(name='杂志架'), Item(name='扶手椅', seats=1)]),
        ),
    )
    office = BuildingAsset(
        name='办公楼', id_prefix='office', width=16, depth=12, min_count=1, max_count=4,
        asset_path='/Game/EmuVistaSim/Buildings/Commercial/BP_Office.BP_Office_C',
        description='NORTHPOINT PLAZA 的五层立面上排列着宽窗。',
        rooms=(
            Room(id='lobby', name='接待大厅', items=[Item(name='楼层索引')]),
            Room(id='meeting', name='会议室', items=[Item(name='白板'), Item(name='会议椅', seats=6)]),
        ),
    )
    cinema = BuildingAsset(
        name='电影院', id_prefix='cinema', width=16, depth=12, min_count=1, max_count=2,
        asset_path='/Game/EmuVistaSim/Buildings/Commercial/BP_Cinema.BP_Cinema_C',
        description='RIALTO 影院的门廊上写着正在上映的影片 The Last Train。',
        rooms=(
            Room(id='lobby', name='售票厅', items=[Item(name='电影海报'), Item(name='票房窗口')]),
            Room(id='theater', name='放映厅', items=[Item(name='银幕'), Item(name='观众席', seats=12)]),
        ),
    )
    townhouse = BuildingAsset(
        name='联排住宅', id_prefix='townhouse', width=8, depth=10, min_count=6, max_count=12,
        asset_path='/Game/EmuVistaSim/Buildings/Residential/BP_Townhouse.BP_Townhouse_C',
        description='两层砖房，门前有两盆常绿灌木。',
        rooms=(
            Room(id='living', name='客厅', items=[Item(name='双人沙发', seats=2)]),
            Room(id='study', name='书房', items=[Item(name='写字台'), Item(name='书椅', seats=1)]),
        ),
    )

    world = WorldMap.generate(
        "随机街区", seed=seed, interior_seed=interior_seed,
        road_width=8, road_description="路面铺着灰色石砖。",
        assets=[cafe, bookstore, supermarket, residential, bank, bistro, bakery, florist,
                pharmacy, post_office, hotel, office, cinema, townhouse],
        item_assets=(ItemAsset.load('bench', count=10),),
    )

    # Stock only the first store, after the preset has placed its displays.
    shop = world.building(MARKET)
    if shop is not None:
        market = Supermarket(shop, owner=SHOP_OWNER)
        market.add_product('apple', '红苹果', display='produce', price=1.25)
        market.add_product('loaf', '全麦面包', display='bread', price=3.00)
        market.add_product('milk', '鲜牛奶', display='fridge_1', price=2.50)
        market.add_product('water', '瓶装水', display='stock_1', price=1.00)
    return world


def create_payment(emu, people, state):
    from bundles.PaymentBundle import PaymentBundle
    from examples.H00_mini_internet import DNS_RESOLVER, host_zone

    payment = PaymentBundle(emu, resolver=DNS_RESOLVER).setHostname(PAYMENT_HOST)
    payment.enableHostAccess()
    if state:
        payment.setSavePath(state)
    payment.setInitialConfiguration({'groups': [{
        'code': 'SEED', 'name': 'Payments',
        'currency': {'name': 'US Dollar', 'symbol': 'USD', 'rate': 1},
    }]})
    for person in people:
        wallet = person['accounts']['payment']
        payment.addUser(wallet['group'], {
            'name': person['name'], 'email': person['accounts']['email']['email'],
            'password': wallet['password'], 'balance': wallet['balance'],
        })
    host_zone(emu, PAYMENT_HOST).addRecord(f'@ A 10.{PAYMENT_ASN}.0.{PAYMENT_FIRST_HOST}')
    return payment


def bind_host(emu, vnode, address):
    from seedemu.core import Binding, Filter

    network = emu.getLayer('Base').getAutonomousSystem(ASN)
    host = network.createHost(vnode).joinNetwork('net0', address=address)
    emu.addBinding(Binding(vnode, filter=Filter(asn=ASN, nodeName=vnode)))
    return host


def install_game(emu, payment, people, map_path):
    from services.EmuVistaSim import EmuVistaSim

    game_service = EmuVistaSim()
    game = game_service.install('emuvistasim').setHostname(GAME_IP).enableHostAccess()
    game.setMap(map_path, mount=True)
    wallets = {
        p['id']: payment.getInitialAccountId(p['accounts']['payment']['group'], p['accounts']['email']['email'])
        for p in people
    }
    game.connectPayment(payment, wallets)
    bind_host(emu, 'emuvistasim', GAME_IP)
    emu.addLayer(game_service)
    return game


def shop_state(payment_state):
    # Payment requires its own empty directory on the very first compile.
    ledger = payment_state.expanduser().resolve()
    return ledger.with_name(ledger.name + '-shop')


def install_shop(emu, game, payment, people, map_path, state):
    from examples.H00_mini_internet import DNS_RESOLVER, host_zone
    from services.ShopService import ShopService

    market = WorldMap.load(map_path.expanduser().resolve()).building(MARKET)
    if not market or market.owner != SHOP_OWNER:
        raise ValueError(f'E20 requires {MARKET} owned by {SHOP_OWNER}')
    shops = ShopService(resolver=DNS_RESOLVER)
    shop = shops.install('shop').setHostname(SHOP_HOST).enableHostAccess().connectPayment(payment)
    if state:
        # Payment keys checkout sessions by merchant and order number.
        shop.setSavePath(shop_state(state))
    key = secrets.token_urlsafe(32)
    game.connectShop(shop, MARKET, key)
    shop.setInitialConfiguration({'delivery': {'url': f'http://{GAME_IP}:8088/shop/deliver', 'key': key}})
    for person in people:
        accounts = person['accounts']
        email = accounts['email']['email']
        user = {'id': person['id'], 'name': person['name'], 'email': email, 'password': shop_account(person)['password']}
        if person['name'] == market.owner:
            user['wallet'] = payment.getInitialAccountId(accounts['payment']['group'], email)
            user['store'] = Supermarket.shop_store(market)
        shop.addUser(user)
    host_zone(emu, SHOP_HOST).addRecord(f'@ A {SHOP_IP}')
    host = bind_host(emu, 'shop', SHOP_IP)
    host.importFile(str(HERE / 'shop.php'), '/opt/emuvista-shop/loader.php')
    # start.py may publish alternate browser ports. Internal URLs stay on the emulated DNS.
    host.appendStartCommand("""if [ -n "$E20_SHOP_PORT" ]; then
    config=/shop-config/config.json
    jq '.browserOrigins = [.url, ("http://localhost:" + env.E20_SHOP_PORT), ("http://127.0.0.1:" + env.E20_SHOP_PORT)] |
        .payment.browserURL = ("http://localhost:" + env.E20_PAYMENT_PORT)' "$config" > "$config.tmp" && mv "$config.tmp" "$config"
fi""")
    emu.addLayer(shops)
    return shop


def install_agents(emu, game, payment, shop, people, player, scenario, settings):
    from services.AgentService import AgentService, ToolPackage

    agents = AgentService(model_settings=settings)
    agents.addToolsFrom(game).addToolsFrom(payment).addToolsFrom(shop)
    agents.addToolPackage(ToolPackage('life', E99 / 'tools/life'))
    bind_host(emu, agents.clock.vnode, CLOCK_IP)

    contacts = {p['name']: p['accounts']['email']['email'] for p in people}
    roster = []
    for index, person in enumerate(people, 80):
        persona = create_persona(person, contacts, scenario)
        agent = agents.createagent(persona, framework='langchain')
        tools = ['game.command', 'life.rest', *WALLET_TOOLS, *SHOP_TOOLS]
        if person['name'] == SHOP_OWNER:
            tools.append('shop.sales')
        agent.setTools(tools)
        address = f'10.{ASN}.0.{index}'
        node = bind_host(emu, agent.vnode, address)
        node.appendStartCommand(f'until curl -fsS http://{CLOCK_IP}:8080/time >/dev/null && '
                                f'curl -fsS -X POST http://{GAME_IP}:8088/join >/dev/null; do sleep 2; done')
        public = {key: person[key] for key in ('id', 'name', 'spawn_position', 'mesh_path') if key in person}
        roster.append({**public, 'address': address})
    roster.append({'id': player['id'], 'name': player['name']})
    game.setResidents(roster)
    emu.addLayer(agents)


def create_compiler(payment):
    from seedemu.compiler import Docker, Platform

    payment.addInternalNetwork(
        asn=str(PAYMENT_ASN), network_name='net0',
        ip_addresses=[f'10.{PAYMENT_ASN}.0.{PAYMENT_FIRST_HOST + i}' for i in range(len(payment.getContainers()))],
    )
    compiler = Docker(platform=Platform.AMD64)
    compiler.addContainerBundle(payment)
    return compiler


def write_deployment(emu, compiler, output, speech_key):
    output.parent.mkdir(parents=True, exist_ok=True)
    emu.compile(compiler, str(output.resolve()), override=True)
    # The build contexts contain each resident's wallet credentials.
    output.chmod(0o700)
    with os.fdopen(os.open(output / 'speech.key', os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'w') as key:
        key.write(speech_key)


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


def configure_model_dns(emu, base_url):
    """Forward only the external model hostname through the rendered H00 resolver."""
    endpoint = urlsplit(base_url)
    host = endpoint.hostname
    if endpoint.scheme not in ('http', 'https') or not host:
        raise ValueError('LLM_BASE_URL must be an HTTP(S) endpoint')
    try:
        ip_address(host)
        return
    except ValueError:
        if not re.fullmatch(r'[a-zA-Z0-9.-]+', host):
            raise ValueError('Invalid LLM hostname')
    emu.getBindingFor('dns_resolver').appendFile(
        '/etc/bind/named.conf.local',
        f'\nzone "{host}" {{ type forward; forward only; forwarders {{ 1.1.1.1; 8.8.8.8; }}; }};\n')


def compile_experiment(args):
    from dotenv import dotenv_values

    from examples.H00_mini_internet import build_emulator
    from experiments.E20_emuvistasim.play import player_key
    from services.EmuVistaSim.world.server import bearer_identity

    people = json.loads((E99 / 'people.json').read_text())['people']
    if len(people) > 175:
        raise ValueError('Resident addresses must fit in 10.171.0.80–254')

    emu = build_emulator(topology='compact', service_asns=(ASN, PAYMENT_ASN))
    scenario = json.loads((HERE / 'shopping.json').read_text(encoding='utf-8'))
    player = scenario['player']
    player['id'] = bearer_identity(player_key(player['name']))
    residents = [*people, player]
    payment = create_payment(emu, residents, args.payment_state)
    game = install_game(emu, payment, residents, args.map)
    shop = install_shop(emu, game, payment, residents, args.map, args.payment_state)
    speech_key = game.enableSpeechOverlay()
    env = {**dotenv_values(args.env_file, interpolate=False), **os.environ}
    install_agents(emu, game, payment, shop, people, player, scenario, env)

    emu.render()
    configure_model_dns(emu, env.get('LLM_BASE_URL') or 'https://api.openai.com/v1')

    write_deployment(emu, create_compiler(payment), args.output, speech_key)
    install_play_client(args.output.resolve(), player, payment)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=HERE / 'output', help='Deployment directory (default: output/)')
    parser.add_argument('--payment-state', type=Path, help='Keep the payment ledger and Shop together across recompilations')
    parser.add_argument('--env-file', type=Path, default=HERE / '.env', help='Model settings (default: .env)')
    parser.add_argument('--seed', type=int, nargs='?', const=DEFAULT_SEED, metavar='N',
                        help='Generate the map and exit (--seed alone uses %(const)s). Omit to compile.')
    paths = parser.add_mutually_exclusive_group()
    paths.add_argument('--map', type=Path, default=HERE / 'map.json', metavar='PATH',
                       help='Map to write with --seed or mount for compilation (default: map.json)')
    # Older scripts passed the destination directly after --build-map.
    paths.add_argument('--build-map', type=Path, nargs='?', const=HERE / 'map.json', help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.seed is not None or args.build_map is not None:
        seed = args.seed if args.seed is not None else DEFAULT_SEED
        destination = (args.build_map or args.map).expanduser().resolve()
        world = build_map(seed)
        world.save(destination)
        print(f'已生成 {destination}（seed={seed}，{len(world.roads)} 段道路，{len(world.buildings)} 栋建筑）')
        return
    if args.map.expanduser().resolve().is_relative_to(args.output.resolve()):
        parser.error('--map must be outside the compilation output, which is replaced during compilation')
    if args.payment_state:
        for state in (args.payment_state.expanduser().resolve(), shop_state(args.payment_state)):
            if state.is_relative_to(args.output.resolve()) or args.output.resolve().is_relative_to(state):
                parser.error('Payment and Shop data directories must be separate from compilation output')
    if not args.env_file.is_file():
        parser.error('Create .env from .env.example and set the model credentials.')
    compile_experiment(args)


if __name__ == '__main__':
    main()
