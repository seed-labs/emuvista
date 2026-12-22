#!/usr/bin/env python3
"""Run five autonomous residents inside the shared H99 virtual world."""

import argparse
import base64
import json
import os
from pathlib import Path
import re
import sys
from uuid import UUID

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from seedemu.core import Action, Binding, Filter
from examples.H99_virtual_world import add_world_arguments, createworld, createcompiler
from services.AgentService import AgentService, ToolPackage
from services.AgentService.AgentServer import ROOT as AGENT_ROOT
from services.AgentService.AgentService import SERVER_TYPES

HERE = Path(__file__).resolve().parent
AGENT_ASN = 171
# Residents' devices sign in with access tokens; the password is for viewing their accounts in a browser.
SOCIAL_PASSWORD = 'SocialDemoPass123!'
PERSONA_INSTRUCTIONS = (
    'Your personal Wiki records life before this simulation. When relevant, use persona.read with '
    'path "wiki/index.md" to find a page. To follow a Markdown link, pass its destination as path '
    'and the current page path as relative_to. Use world tools to observe your current situation.'
)
DSH_PERSONA_INSTRUCTIONS = (
    f'Your personal Wiki records life before this simulation. Read {AGENT_ROOT}/persona/wiki/index.md '
    'using Bash and follow the Markdown links relative to the page that contains them. Use the World '
    'Skill to observe your current situation.'
)


def social_usernames(people):
    """Choose social network usernames from email addresses, such as alice."""
    usernames = {}
    for person in people:
        base = re.sub(r'[^a-z0-9_]', '_', person['email'].split('@')[0].lower())[:30]
        username, suffix = base, 2
        while username in usernames.values() or username == 'admin':
            username = base[:29 - len(str(suffix))] + '_' + str(suffix)
            suffix += 1
        usernames[person['id']] = username
    return usernames


def createpeople(systems, path=HERE / 'people.json', market_path=HERE / 'market.json'):
    """Load people and assemble their initial knowledge and owned inventory."""
    people = json.loads(Path(path).read_text())['people']
    for person in people:
        person['email'] = person['accounts']['email']['email']
    if 'chat' in systems:
        chat_usernames = {person['id']: base64.b32encode(UUID(person['id']).bytes).decode().rstrip('=').lower()
                          for person in people}
        chat_contacts = [{'name': person['name'], 'email': person['email'],
                          'username': chat_usernames[person['id']]} for person in people]
    if 'social' in systems:
        social_accounts = social_usernames(people)
        social_contacts = [{'name': person['name'], 'account': '@' + social_accounts[person['id']]}
                           for person in people]
    market = json.loads(Path(market_path).read_text()) if 'shop' in systems else None

    for person in people:
        accounts = person['accounts']
        enabled = {name: accounts[name] for name in ('email', 'payment') if name in systems}
        banks = {name: customer for name, customer in accounts['bank'].items() if name in systems}
        if banks:
            enabled['bank'] = banks
        person['mode'] = 'resident'
        person['knowledge'] = {}
        if 'email' in systems:
            person['knowledge']['emails'] = [other['email'] for other in people]
        if 'cloud' in systems:
            enabled['cloud'] = {'cloud': {'username': person['id'], 'password': 'CloudDemoPass123!'}}
            person['knowledge']['cloudUsernames'] = {other['name']: other['id'] for other in people}
        if 'stock' in systems:
            enabled['stock'] = {'password': 'StockDemoPass123!'}
        if 'chat' in systems:
            enabled['chat'] = {'username': chat_usernames[person['id']],
                               'password': 'ChatDemoPass123!', 'name': person['name']}
            person['knowledge']['chatContacts'] = chat_contacts
        if 'social' in systems:
            enabled['social'] = {'username': social_accounts[person['id']]}
            person['knowledge']['socialContacts'] = social_contacts
        if market:
            enabled['shop'] = {'password': 'ShopDemoPass123!'}
        person['accounts'] = enabled
        person['possessions'] = {}
        if market and person['id'] == market['owner']:
            person['possessions']['shop'] = {
                'name': market['name'],
                'seller': person['email'],
                'products': market['products'],
            }
    return people


def initialize_accounts(people, systems, *, runtime=HERE / '.runtime', experiment='E99'):
    """Declare personal accounts in each system's initialization metadata."""
    physical_world = systems.get('emuvistasim')
    if physical_world:
        people = physical_world.add_residents(people, runtime, experiment)
    for person in people:
        accounts = person['accounts']
        if 'email' in accounts:
            systems['email'].addUser(accounts['email'])
        if 'cloud' in accounts:
            systems['cloud'].getDrives()['cloud'].addUser({
                **accounts['cloud']['cloud'], 'name': person['name']})
        if 'payment' in accounts:
            wallet = accounts['payment']
            systems['payment'].addUser(wallet['group'], {
                'name': person['name'], 'email': person['email'],
                'password': wallet['password'], 'balance': wallet['balance'],
            })
        if 'shop' in accounts:
            shop = {'id': person['id'], 'name': person['name'], 'email': person['email'],
                    'password': accounts['shop']['password'],
                    'wallet': systems['payment'].getInitialAccountId(wallet['group'], person['email'])}
            if person['possessions'].get('shop'):
                shop['store'] = person['possessions']['shop']
                person['possessions']['shop'] = {'name': shop['store']['name']}
            systems['shop'].addUser(shop)
        if 'social' in accounts:
            username = accounts['social']['username']
            systems['social'].addUser({'username': username, 'email': person['email'],
                                       'password': SOCIAL_PASSWORD, 'display_name': person['name']})
            # The device stays signed in; Mastodon's API accepts no passwords.
            accounts['social']['token'] = systems['social'].getAccessToken(username)
        for bank, customer in accounts.get('bank', {}).items():
            systems[bank].addCustomer({
                **customer, 'id': person['id'],
                'email': person['email'], 'emailPassword': accounts['email']['password'],
            })
    if physical_world:
        physical_world.connect()


def import_persona(node, directory):
    """Copy one resident's Markdown files with their original relative paths."""
    for entry in ('wiki/index.md', 'raw/interview.md'):
        if not (directory / entry).is_file():
            raise FileNotFoundError(f'Missing persona file: {directory / entry}')
    for path in sorted(directory.rglob('*.md')):
        if path.is_file() and not path.is_symlink():
            node.importFile(str(path.resolve()), f'{AGENT_ROOT}/persona/{path.relative_to(directory).as_posix()}')


def prepare_tools(systems, framework, personas=None):
    """Collect service-owned tools and private instance settings."""
    world = ToolPackage('world', HERE / 'tools/world')
    tools = [world]
    if framework == 'langchain':
        if 'payment' not in systems or not {'south-bank', 'north-bank'}.intersection(systems):
            world.manifest = [tool for tool in world.manifest if tool['name'] != 'world.link_card']
        tools.extend([
            ToolPackage('network', ROOT / 'services/AgentService/tools/network'),
            ToolPackage('life', HERE / 'tools/life'),
        ])
        if personas:
            tools.append(ToolPackage('persona', HERE / 'tools/persona'))
    tools.extend(provider.getAgentTools() for provider in systems.values()
                 if hasattr(provider, 'getAgentTools'))
    return tools


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=Path('output'))
    parser.add_argument('--personas', type=Path,
                        help='Directory of UUID.wiki outputs from the resident interview workflow')
    parser.add_argument('--state', type=Path,
                        help='Preserve application data and resident memory in this directory')
    parser.add_argument('--framework', choices=SERVER_TYPES, default='dsh',
                        help='Agent framework for each resident (default: %(default)s)')
    parser.add_argument('--social-strategy', metavar='NAME',
                        help="Recommendation strategy of the residents' for_you feed (default: for_you)")
    add_world_arguments(parser)
    args = parser.parse_args()
    if args.state and (args.state.resolve() == args.output.resolve()
                       or args.output.resolve() in args.state.resolve().parents):
        parser.error('state must be outside output')
    if args.social_strategy and args.services is not None and 'social' not in args.services:
        parser.error('--social-strategy requires the social system')
    emu, systems = createworld(args.state, topology=args.topology, services=args.services,
                               extra_asns=(AGENT_ASN,), map_path=HERE / 'map.json')
    if 'social' in systems:
        systems['social'].setRecommendationStrategy(args.social_strategy or 'for_you')
    people = createpeople(systems)
    initialize_accounts(people, systems)
    model_settings = {**dotenv_values(HERE / '.env', interpolate=False), **os.environ}
    agents = AgentService(tools=prepare_tools(systems, args.framework, args.personas),
                          model_settings=model_settings)
    network = emu.getLayer('Base').getAutonomousSystem(AGENT_ASN)
    prefix = f'10.{AGENT_ASN}.0.'
    emu.addBinding(Binding(agents.clock.vnode, action=Action.NEW,
                           filter=Filter(asn=AGENT_ASN, nodeName=agents.clock.vnode, ip=prefix + '79')))
    for index, person in enumerate(people, 1):
        if args.personas:
            instructions = DSH_PERSONA_INSTRUCTIONS if args.framework == 'dsh' else PERSONA_INSTRUCTIONS
            person['instructions'] = (person.get('instructions', '') + '\n\n' + instructions).strip()
        agent = agents.createagent(person, framework=args.framework)
        node = network.createHost(agent.vnode).joinNetwork('net0', address=prefix + str(79 + index))
        if 'emuvistasim' in systems:
            systems['emuvistasim'].register(person, node)
        if args.state:
            node.setLabel('org.emuvista.agent.state-root', str(args.state.resolve()))
        if args.personas:
            import_persona(node, args.personas / f"{UUID(person['id'])}.wiki")
        emu.addBinding(Binding(agent.vnode, filter=Filter(asn=AGENT_ASN, nodeName=agent.vnode)))
    emu.addLayer(agents)
    emu.render()
    emu.compile(createcompiler(emu, systems), str(args.output.resolve()), override=True)
    if 'emuvistasim' in systems:
        (args.output / 'sim').mkdir(mode=0o700)
        systems['emuvistasim'].install_play(args.output)


if __name__ == '__main__':
    main()
