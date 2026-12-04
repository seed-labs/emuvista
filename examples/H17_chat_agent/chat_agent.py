"""Five E99 LangChain residents sharing a chat-only world on H00."""
import argparse
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))

from examples.H00_mini_internet import build_emulator, host_zone
from seedemu.compiler import Docker, Platform
from seedemu.core import Action, Binding, Filter
from services.AgentService import AgentService, ToolPackage
from services.ChatService import ChatService


def resident_chat_package(chat):
    package = ToolPackage(**chat.getAgentTools())
    package.manifest = [tool for tool in package.manifest if tool['name'] != 'chat.register']
    for tool in package.manifest:
        del tool['input_schema']['properties']['instance']
    return package


def createworld(env_file, state=None):
    emu = build_emulator()
    network = emu.getLayer('Base').getAutonomousSystem(171)
    network.createHost('chat').joinNetwork('net0', address='10.171.0.10')
    chat = ChatService().setHostname('chat.com')
    server = chat.installServer('chat')
    host_zone(emu, 'chat.com').addRecord('@ A 10.171.0.10')
    emu.addBinding(Binding('chat', filter=Filter(asn=171, nodeName='^chat$')))
    emu.addLayer(chat)
    if state:
        server.setSavePath(state / 'chat')

    life = ROOT / 'experiments/E99_virtual_world_with_agents/tools/life'
    agents = AgentService(tools=[ToolPackage('life', life), resident_chat_package(chat)],
                          environment_file=env_file)
    emu.addBinding(Binding(agents.clock.vnode, action=Action.NEW, filter=Filter(
        asn=171, nodeName=agents.clock.vnode, ip='10.171.0.79')))
    people = json.loads((HERE / 'people.json').read_text(encoding='utf-8'))['people']
    contacts = {p['name']: p['accounts']['chat']['username'] for p in people}
    for index, person in enumerate(people):
        server.addUser(person['accounts']['chat'])
        person.update(mode='resident', knowledge={'chatUsernames': contacts}, instructions=(
            'Your chat account is ready. Use chat to get to know the other residents. '
            'Check your inbox when you wake, reply to people who wrote to you, and start '
            'conversations about your interests. Choose your own topics and when to rest.'))
        agent = agents.createagent(person).setFramework('langchain')
        network.createHost(agent.vnode).joinNetwork('net0', address=f'10.171.0.{80 + index}')
        emu.addBinding(Binding(agent.vnode, filter=Filter(asn=171, nodeName=agent.vnode)))
    emu.addLayer(agents)
    return emu


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=HERE / 'output')
    parser.add_argument('--env-file', type=Path, default=HERE / '.env')
    parser.add_argument('--state', type=Path, help='Retain chat data and resident memory across runs')
    args = parser.parse_args()
    if not args.env_file.is_file():
        parser.error('Copy .env.example to .env and configure the model, or pass --env-file.')
    if args.state and args.state.resolve().is_relative_to(args.output.resolve()):
        parser.error('state must be outside output')
    emu = createworld(args.env_file.resolve(), args.state)
    emu.render()
    emu.compile(Docker(platform=Platform.AMD64), str(args.output.resolve()))
