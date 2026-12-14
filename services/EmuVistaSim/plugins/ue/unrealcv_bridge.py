"""Render joined EmuVistaSim residents in EmuvistaSim using the UnrealCV Python client."""

import argparse
import hashlib
import json
import math
import os
import re
import time
from http.client import HTTPException
from pathlib import Path
from urllib.request import Request, urlopen
from uuid import UUID

# E20Avatar::BeginPlay adds the capsule half-height on spawn. Subsequent
# UnrealCV location updates address the capsule centre, not the feet.
CAPSULE_HALF_HEIGHT_M = 0.88

# Only actors in this namespace belong to this E20 bridge.
AVATAR_NAME = re.compile(r'E20_[A-Za-z0-9_]{1,32}_[0-9a-f]{32}_[0-9a-f]{32}')
MESH_PATH = re.compile(r'/Game/(?:[\w-]+/)*[\w-]+(?:\.[\w-]+)?')


def read_agents(url, key=None):
    headers = {'Authorization': 'Bearer ' + key} if key else {}
    with urlopen(Request(url.rstrip('/') + '/api/agents', headers=headers), timeout=3) as response:
        snapshot = json.load(response)
    session = UUID(snapshot['session']).hex
    if not isinstance(snapshot['agents'], list):
        raise TypeError('Expected an EmuVistaSim agent list')
    avatars = {}
    for agent in snapshot['agents']:
        if agent.get('room_id') is not None and agent.get('room_kind', 'virtual') == 'virtual':
            continue
        identity = agent['id']
        revision = agent.get('avatar_revision', 0)
        if revision:
            identity = f'{identity}\0{revision}'
        identity = hashlib.sha256(identity.encode()).hexdigest()[:32]
        point = agent.get('position', agent.get('spawn_position'))
        if len(point) != 3 or not all(math.isfinite(n) for n in point):
            raise ValueError(f"Invalid spawn position for {agent['id']}")
        mesh = agent.get('mesh_path')
        if mesh and not MESH_PATH.fullmatch(mesh):
            raise ValueError(f"Invalid skeletal mesh path for {agent['id']}")
        label = re.sub(r'[^A-Za-z0-9_]', '_', agent['name']).strip('_')[:32] or 'Agent'
        avatars[f'E20_{label}_{session}_{identity}'] = agent
    return avatars


def request(client, command):
    try:
        reply = client.request(command, timeout=5)
    except (OSError, AssertionError) as exc:
        client.disconnect()
        raise ConnectionError(f'UnrealCV request failed: {exc}') from exc
    if not isinstance(reply, str) or reply.lower().startswith('error'):
        raise RuntimeError(f'{command}: {reply}')
    return reply.strip()


def synchronize(client, avatars, configured):
    objects = set(request(client, 'vget /objects').split())
    # UnrealCV also serves the editor world while PIE is stopped.
    if not any(name.startswith('UnrealcvWorldController_') for name in objects):
        configured.clear()
        raise RuntimeError('Waiting for UE Play')
    present = {name for name in objects if AVATAR_NAME.fullmatch(name)}
    for name in configured.keys() - present:
        del configured[name]
    for name in present - avatars.keys():
        request(client, f'vset /object/{name}/destroy')
        configured.pop(name, None)
    for name, agent in avatars.items():
        label = agent['name']
        seat = agent.get('seated_on')
        if seat:
            label += f" · 坐在{seat['name']}上"
        speech = agent.get('speech')
        speech_id = speech['id'] if speech else None
        point = tuple(agent.get('position', agent.get('spawn_position')))
        old_label, old_speech, old_point = configured.get(name, (None, None, None))
        if name not in present:
            request(client, f'vset /objects/spawn E20Avatar {name} {centimeters(point)}')
        elif old_point != point:
            x, y, z = point
            coords = centimeters((x, y, z + CAPSULE_HALF_HEIGHT_M))
            request(client, f'vset /object/{name}/location {coords}')
        if name not in configured and agent.get('mesh_path'):
            request(client, f"vbp {name} ApplyMesh {agent['mesh_path']}")
        if label != old_label:
            try:
                invoke(client, name, 'SetResidentName', Name=label)
            except RuntimeError as exc:
                # Older UE packages may lack nameplates.
                message = str(exc)
                if not ("Function 'SetResidentName' was not found" in message
                        or "No handler found for URI 'vreflect " in message):
                    raise
                print(f"{agent['name']}: this UE build does not support nameplates.", flush=True)
            print(f"{agent['name']} ({agent['id']}) -> {name}", flush=True)
        if old_speech != speech_id:
            try:
                invoke(client, name, 'ShowSpeech', Message=speech['text'] if speech else '',
                       Seconds=speech['seconds'] if speech else 0, RadiusMeters=speech['radius'] if speech else 0)
            except RuntimeError as exc:
                if "Function 'ShowSpeech' was not found" not in str(exc):
                    raise
                if speech:
                    print('This UE build does not support speech bubbles.', flush=True)
        configured[name] = (label, speech_id, point)


def centimeters(point):
    if (not isinstance(point, (tuple, list)) or len(point) != 3 or
            not all(type(n) in (int, float) and math.isfinite(n) and abs(n) * 100 <= 3.4e38 for n in point)):
        raise ValueError('Coordinates exceed the range of the UnrealCV location command.')
    return ' '.join(f'{n * 100:.6f}' for n in point)


def invoke(client, actor, function, **arguments):
    # Keep each JSON argument a single UnrealCV token, including names containing spaces.
    data = json.dumps(arguments, ensure_ascii=True, separators=(',', ':')).replace(' ', r'\u0020')
    return json.loads(request(client, f'vreflect {actor} call_json {function} {data}'))


def argument_parser(environment, *, default_key_file=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state-url', '--e20-url', default=environment.get('EMUVISTASIM_URL', environment.get('E20_URL', 'http://127.0.0.1:8090')))
    parser.add_argument('--ue-host', default=environment.get('UNREALCV_HOST', '127.0.0.1'))
    parser.add_argument('--ue-port', type=int, default=environment.get('UNREALCV_PORT', '9000'))
    parser.add_argument('--key-file', type=Path, default=default_key_file, help='Optional read-only speech key')
    parser.add_argument('--once', action='store_true', help='Synchronize once and exit, reporting any error.')
    return parser


def main(*, default_key_file=None):
    parser = argument_parser(os.environ, default_key_file=default_key_file)
    args = parser.parse_args()
    from unrealcv import Client

    client = None
    configured = {}
    previous_error = None
    key = args.key_file.read_text().strip() if args.key_file and args.key_file.is_file() else None
    try:
        while True:
            try:
                if client is None or not client.isconnected():
                    client = Client((args.ue_host, args.ue_port))
                    if not client.connect():
                        raise ConnectionError(f'Waiting for UnrealCV at {args.ue_host}:{args.ue_port}')
                    configured.clear()
                synchronize(client, read_agents(args.state_url, key), configured)
                if previous_error:
                    print('EmuVistaSim rendering resumed.', flush=True)
                previous_error = None
                if args.once:
                    break
            except (HTTPException, OSError, RuntimeError, ValueError, KeyError, TypeError) as exc:
                if args.once:
                    parser.exit(1, f'{exc}\n')
                if str(exc) != previous_error:
                    print(exc, flush=True)
                    previous_error = str(exc)
                if client and not client.isconnected():
                    client.disconnect()
                    client = None
            time.sleep(1 if previous_error else 0.25)
    except KeyboardInterrupt:
        pass
    finally:
        if client:
            client.disconnect()


if __name__ == '__main__':
    main()
