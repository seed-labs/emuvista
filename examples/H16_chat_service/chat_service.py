"""Build a two-resident SEED chat scenario, or check its running Tinode service."""

import argparse
import os
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from uuid import uuid4

EMUVISTA = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(EMUVISTA))
from services.ChatService import ChatService


def createworld(port):
    from seedemu.core import Binding, Filter
    from examples.H00_mini_internet import build_emulator, host_zone

    emu = build_emulator()
    network = emu.getLayer('Base').getAutonomousSystem(150)
    node = network.createHost('chat').joinNetwork('net0', address='10.150.0.10')
    chat = ChatService().setHostname('chat.com')
    server = chat.installServer('chat')
    server.setInitialConfiguration(Path(__file__).with_name('accounts.json'))
    node.addPort(f'127.0.0.1:{port}', server.getHttpPort())
    host_zone(emu, 'chat.com').addRecord('@ A 10.150.0.10')
    emu.addLayer(chat)
    emu.addBinding(Binding('chat', filter=Filter(asn=150, nodeName='^chat$')))
    return emu, chat, server


def check_conversation(chat, accounts, port):
    from services.AgentService.ToolPackage import ToolPackage
    sys.path.insert(0, str(EMUVISTA / 'services/AgentService/runtime'))
    from emuvista_agent.runtime import ToolRegistry

    package = ToolPackage(**chat.getAgentTools())
    provider = dict(package.configuration['chat'], url=f'http://127.0.0.1:{port}')
    marker = uuid4().hex
    with TemporaryDirectory() as root:
        shutil.copytree(package.source, Path(root) / 'packages/chat')
        registries = []
        for account in accounts:
            context = SimpleNamespace(
                accounts={'chat': account}, tool_config={'chat': {'chat': provider}},
                config={'root': root, 'packages': ['chat'],
                        'allowed_tools': [tool['name'] for tool in package.manifest]},
                emit=lambda *args, **kwargs: None)
            registries.append(ToolRegistry(context))
        alice, bob = registries
        users = alice.invoke('chat.find', {'username': accounts[1]['username']})['users']
        bob_id, = [u['user'] for u in users if u.get('public', {}).get('fn') == 'Bob']
        alice.invoke('chat.send', {'recipient': bob_id, 'text': 'hello ' + marker})
        messages = bob.invoke('chat.inbox', {})['messages']
        incoming, = [msg for msg in messages if msg['content'] == 'hello ' + marker]
        bob.invoke('chat.send', {'recipient': incoming['from'], 'text': 'reply ' + marker})
        replies = alice.invoke('chat.inbox', {})['messages']
        assert any(m['from'] == bob_id and m['content'] == 'reply ' + marker for m in replies)
        assert not any(m['content'] == 'hello ' + marker for m in bob.invoke('chat.inbox', {})['messages'])
    print('PASS: Alice and Bob exchanged messages using their provisioned accounts.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--output', type=Path, default=Path('output'), help='Compile to a new Compose directory')
    action.add_argument('--check', action='store_true', help='Exercise this running scenario')
    parser.add_argument('--port', type=int, default=16061)
    args = parser.parse_args()
    emu, chat, server = createworld(args.port)
    if args.check:
        check_conversation(chat, server.getInitialUsers(), args.port)
    else:
        from seedemu.compiler import Docker, Platform
        emu.render()
        emu.compile(Docker(platform=Platform.AMD64), str(args.output.resolve()))
        # The compiler writes text in host mode. Linux reads the shebang literally.
        if os.name == 'nt':
            for path in args.output.rglob('*'):
                if path.is_file():
                    data = path.read_bytes()
                    if data.startswith(b'#!') and b'\r\n' in data:
                        path.write_bytes(data.replace(b'\r\n', b'\n'))
