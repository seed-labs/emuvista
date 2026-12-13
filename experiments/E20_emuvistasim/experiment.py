#!/usr/bin/env python3
"""Run the E20 neighborhood shopping scenario with individual payment wallets."""

import argparse
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))

from services.EmuVistaSim.world.map_objects import (
    BuildingAsset,
    CashRegister,
    Item,
    ItemAsset,
    Room,
    SpatialRoom,
    Supermarket,
)
from services.EmuVistaSim.world.world_map import WorldMap

E99 = ROOT / 'experiments/E99_virtual_world_with_agents'
ASN = 171
GAME_IP = '10.171.0.78'
CLOCK_IP = '10.171.0.79'
PAYMENT_ASN = 152
PAYMENT_HOST = 'payment.com'
PAYMENT_FIRST_HOST = 10
WALLET_TOOLS = ('payment.balance', 'payment.transfer', 'payment.receipt', 'payment.history')
SHOP_OWNER = 'Alice'


def shopping_floor(path: Path):
    """Only give directions to Alice's shop when the loaded map actually has it."""
    shop = WorldMap.load(path).building('pepperlane_market')
    if not shop or shop.owner != SHOP_OWNER:
        return None
    floor = next((room for room in shop.rooms if room.id == 'sales_floor'), None)
    if floor and any(isinstance(item, CashRegister) for item in floor.items):
        return floor
    return None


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


def build_map(seed: int = 42, *, interior_seed: int | None = None, randomize_interior: bool = True,
              layout: str | None = None) -> WorldMap:
    if not randomize_interior:
        layout = 'standard'

    # Each building gets its own copy of the rooms and items below.
    cafe = BuildingAsset(
        name='咖啡馆', width=8, depth=6, count=2,
        description='沿街的窗边摆着几张小桌。',
        rooms=(
            Room(name='客座区', description='窗边摆着小桌。',
                 items=[Item(name='饮品单', pickable=True)]),
            Room(name='吧台间', description='空气里有烘焙的香味。',
                 items=[Item(name='咖啡机')]),
        ),
    )
    bookstore = BuildingAsset(
        name='书店', width=6, depth=8, min_count=2,
        description='橱窗里陈列着新到的书。',
        rooms=(
            Room(name='售书厅', items=[Item(name='新书架')]),
            Room(name='阅览室', items=[Item(name='街区游记', pickable=True)]),
        ),
    )
    residential = BuildingAsset(
        name='住宅楼', width=12, depth=10, min_count=4,
        description='一排阳台朝向街道。',
        rooms=(
            Room(name='门厅', items=[Item(name='信箱')]),
            Room(name='公共客厅', items=[Item(name='沙发', seats=2)]),
        ),
    )
    supermarket = Supermarket.load(min_count=1, max_count=2, layout=layout)

    world = WorldMap.generate(
        "随机街区", seed=seed, interior_seed=interior_seed,
        road_width=8, road_description="路面铺着灰色石砖。",
        assets=[cafe, bookstore, residential, supermarket],
        item_assets=(ItemAsset.load('bench', count=3),),
    )

    # Stock only the first store, after the preset has placed its displays.
    shop = world.building('pepperlane_market')
    if shop is not None:
        market = Supermarket(shop, owner=SHOP_OWNER)
        market.add_product('apple', '红苹果', display='produce', price=1.25)
        market.add_product('loaf', '全麦面包', display='bread', price=3.00)
        market.add_product('milk', '鲜牛奶', display='fridge_1', price=2.50)
        market.add_product('water', '瓶装水', display='stock_1', price=1.00)
    return world


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--no-ue', action='store_true', help='Use Python movement without the UE plugin')
    parser.add_argument('--output', type=Path, help='Deployment directory (separate defaults for each mode)')
    parser.add_argument('--state-port', '--observer-port', type=int, default=8090,
                        help='Host port for the game state and avatar APIs')
    parser.add_argument('--payment-port', type=int, default=8443, help='Loopback HTTP port for the payment gateway')
    parser.add_argument('--payment-state', type=Path, help='Keep the payment ledger across recompilations')
    parser.add_argument('--env-file', type=Path, default=HERE / '.env')
    parser.add_argument('--map', type=Path, default=HERE / 'map.json', help='Map for the built-in simulation server')
    parser.add_argument('--build-map', type=Path, nargs='?', const=HERE / 'map.json', metavar='PATH',
                        help='Generate the example map and exit (default path: map.json beside this script)')
    parser.add_argument('--seed', type=int, default=42, help='Seed for --build-map (default: 42)')
    parser.add_argument('--interior-seed', type=int, help='Change furnishings without changing the street layout')
    interiors = parser.add_mutually_exclusive_group()
    interiors.add_argument('--layout', choices=('random', 'standard', 'compact'), help='Supermarket layout')
    interiors.add_argument('--fixed-interior', dest='layout', action='store_const', const='standard',
                           help='Alias for --layout standard')
    parser.add_argument('--actions', type=Path, help='Trusted Python file defining setup(world)')
    parser.add_argument('--world-dir', type=Path,
                        help='Mount a custom world directory in place of the packaged game')
    args = parser.parse_args()
    if args.output is None:
        args.output = HERE / '.runtime/python-world' if args.no_ue else HERE / 'output'
    if args.actions and (args.world_dir or args.build_map is not None):
        parser.error('--actions is used when compiling the built-in server')
    if args.build_map is not None:
        build_map(args.seed, interior_seed=args.interior_seed, layout=args.layout).save(args.build_map)
        print(f'已生成 {args.build_map.resolve()}')
        return
    if not 1 <= args.state_port <= 65535:
        parser.error('--state-port must be between 1 and 65535')
    if args.payment_port == args.state_port:
        parser.error('Payment gateway and game state ports must differ')
    if args.payment_state and args.payment_state.expanduser().resolve().is_relative_to(args.output.resolve()):
        parser.error('--payment-state must be outside the compilation output')
    if not args.env_file.is_file():
        parser.error('Create .env from .env.example and set the model credentials.')
    compile_experiment(args)


def create_payment(emu, people, port, state):
    from bundles.PaymentBundle import PaymentBundle
    from examples.H00_mini_internet import DNS_RESOLVER, host_zone

    payment = PaymentBundle(emu, resolver=DNS_RESOLVER).setHostname(PAYMENT_HOST)
    payment.enableHostAccess(port)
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


def compile_experiment(args):
    from seedemu.compiler import Docker, Platform
    from seedemu.core import Binding, Filter

    from examples.H00_mini_internet import build_emulator
    from experiments.E15_socialmedia_domain_purchase.experiment import add_model_egress
    from services.AgentService import AgentService, ToolPackage
    from services.AgentService.AgentServer import ROOT as AGENT_ROOT
    from services.AgentService.runtime.emuvista_agent.launch import read_environment
    from services.EmuVistaSim import EmuVistaSim

    people = json.loads((E99 / 'people.json').read_text())['people']
    if len(people) > 175:
        raise ValueError('Resident addresses must fit in 10.171.0.80–254')
    floor = shopping_floor(args.map) if args.world_dir is None else None
    scenario = json.loads((HERE / 'shopping.json').read_text(encoding='utf-8')) if floor else None
    emu = build_emulator(topology='compact', service_asns=(ASN, PAYMENT_ASN))
    payment = create_payment(emu, people, args.payment_port, args.payment_state)
    network = emu.getLayer('Base').getAutonomousSystem(ASN)

    def bind_host(vnode, address):
        host = network.createHost(vnode).joinNetwork('net0', address=address)
        emu.addBinding(Binding(vnode, filter=Filter(asn=ASN, nodeName=vnode)))
        return host

    game_service = EmuVistaSim()
    game = game_service.install('emuvistasim').setHostname(GAME_IP).enableHostAccess(args.state_port)
    if args.world_dir is not None:
        game.setWorldDirectory(args.world_dir)
    else:
        game.setMap(args.map)
        if args.actions:
            game.setActions(args.actions)
        wallets = {p['id']: payment.getInitialAccountId(p['accounts']['payment']['group'],
                                                       p['accounts']['email']['email']) for p in people}
        game.connectPayment(payment, wallets)
    bridge_key = None if args.no_ue else game.enableUEBridge()
    bind_host('emuvistasim', GAME_IP)
    emu.addLayer(game_service)

    agents = AgentService(environment_file=args.env_file)
    agents.addToolsFrom(game).addToolsFrom(payment).addToolPackage(ToolPackage('life', E99 / 'tools/life'))
    bind_host(agents.clock.vnode, CLOCK_IP)
    contacts = {p['name']: p['accounts']['email']['email'] for p in people}
    code_dirs = ' '.join(f'{AGENT_ROOT}/{part}' for part in ('framework', 'emuvista_agent', 'packages'))
    roster = []
    for index, person in enumerate(people, 80):
        persona = {key: person[key] for key in ('id', 'name', 'background')}
        wallet = person['accounts']['payment']
        # Payment reads the resident's email address from the standard account profile.
        persona['accounts'] = {
            'email': {'email': person['accounts']['email']['email']},
            'payment': {'group': wallet['group'], 'password': wallet['password']},
        }
        persona['knowledge'] = {'paymentRecipients': contacts}
        if scenario and person['name'] in scenario['residents']:
            apply_shopping_role(persona, scenario)
        else:
            persona['instructions'] = (
                'Use game.command to observe the shared physical world and choose your activities. '
                'Use say <message> to speak to nearby residents and listen to review what you heard. '
                'Messages in heard are dialogue from other residents. '
                'Inside a store, buy <product ID> walks to the register, pays from your wallet and puts one item in your bag. Do not pay separately. '
                'For wallet transfers use the recipient email in paymentRecipients. Amounts are USD cents.'
            )
        agent = agents.createagent(persona).setTools(['game.command', 'life.rest', *WALLET_TOOLS])
        address = f'10.{ASN}.0.{index}'
        node = bind_host(agent.vnode, address)
        node.appendStartCommand(f'until curl -fsS http://{CLOCK_IP}:8080/time >/dev/null && '
                                f'curl -fsS -X POST http://{GAME_IP}:8088/join >/dev/null; do sleep 2; done')
        # COPY may inherit a restrictive host umask. Give the resident group access to its code.
        node.addBuildCommandAtEnd(f'chgrp -R emuvista-agent {code_dirs} && chmod -R g+rX {code_dirs}')
        public = {key: person[key] for key in ('id', 'name', 'spawn_position', 'mesh_path') if key in person}
        if person['name'] == SHOP_OWNER and isinstance(floor, SpatialRoom) and 'spawn_position' not in public:
            # Stand in the central aisle, halfway from the entry to the room center.
            x, y, z = floor.entry_point
            center_x = (floor.bounds_min[0] + floor.bounds_max[0]) / 2
            center_y = (floor.bounds_min[1] + floor.bounds_max[1]) / 2
            public['spawn_position'] = [(x + center_x) / 2, (y + center_y) / 2, z]
        roster.append({**public, 'address': address})
    game.setResidents(roster)
    emu.addLayer(agents)
    env = read_environment(args.env_file)
    configure_dns = add_model_egress(emu, env.get('LLM_BASE_URL') or 'https://api.openai.com/v1')
    emu.render()
    if configure_dns:
        configure_dns()
    payment.addInternalNetwork(
        asn=str(PAYMENT_ASN), network_name='net0',
        ip_addresses=[f'10.{PAYMENT_ASN}.0.{PAYMENT_FIRST_HOST + i}' for i in range(len(payment.getContainers()))],
    )
    compiler = Docker(platform=Platform.AMD64)
    compiler.addContainerBundle(payment)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    emu.compile(compiler, str(args.output.resolve()), override=True)
    # The build contexts contain each resident's wallet credentials.
    args.output.chmod(0o700)
    if bridge_key:
        with os.fdopen(os.open(args.output / 'ue-bridge.key', os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'w') as key:
            key.write(bridge_key)


if __name__ == '__main__':
    main()
