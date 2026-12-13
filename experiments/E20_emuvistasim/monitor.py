#!/usr/bin/env python3
"""Observe EmuVistaSim resident processes, inventories, model errors and tool calls."""

from http.client import HTTPException
import json
from pathlib import Path
from subprocess import TimeoutExpired
from urllib.request import urlopen
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from experiments.E99_virtual_world_with_agents.monitor import Observer, main


class GameObserver(Observer):
    def __init__(self, output):
        super().__init__(output)
        self.game_url = None
        self.finished_walks = {}
        self._game_snapshot = self.snapshot

    def refresh(self):
        super().refresh()
        # Keep serving the previous complete snapshot while reading the game.
        snapshot = self.snapshot
        agents = self.prepare_agents(snapshot['agents'])
        with self.lock:
            self._game_snapshot = {**snapshot, 'agents': agents}

    def state(self):
        with self.lock:
            return {**self._game_snapshot, 'resources': self.resources}

    def game_data(self, endpoint):
        try:
            if not self.game_url:
                address = self.docker('compose', 'port', 'hnode_171_emuvistasim', '8090').strip()
                self.game_url = f'http://127.0.0.1:{int(address.rsplit(":", 1)[1])}/api'
            with urlopen(f'{self.game_url}/{endpoint}', timeout=1) as response:
                data = json.load(response)
            return data if isinstance(data, dict) else {}
        except (ValueError, IndexError, OSError, HTTPException, RuntimeError, TimeoutExpired):
            self.game_url = None
            return {}

    def prepare_agents(self, agents):
        # The monitor's "name" is the resident ID. Display names need not be unique.
        players = self.game_data('state').get('agents')
        inventories = {}
        if isinstance(players, list):
            for player in players:
                if isinstance(player, dict) and isinstance(player.get('id'), str):
                    items = player.get('inventory')
                    inventories[player['id']] = (
                        items if isinstance(items, list) and all(isinstance(i, str) for i in items) else None)

        def pending_movement(call):
            result = call.get('result')
            if (call.get('tool') == 'game.command' and isinstance(result, dict)
                    and result.get('movement_status') == 'walking'
                    and call.get('arguments', {}).get('command', '').strip().lower() != 'status'):
                return result.get('movement_id')
            return None

        movements = {movement for agent in agents for call in agent['calls']
                     if (movement := pending_movement(call))}
        self.finished_walks = {k: v for k, v in self.finished_walks.items() if k in movements}
        walks = dict(self.finished_walks)
        if movements - walks.keys():
            walks.update(self.game_data('movements'))

        def annotate(call):
            result = call.get('result')
            if call.get('tool') != 'game.command' or not isinstance(result, dict) or call.get('error'):
                return call
            status = result.get('action_status') or result.get('movement_status') or (
                'unknown' if call.get('status') == 'success' else call.get('status'))
            movement_id = pending_movement(call)
            if movement_id:
                walk = walks.get(movement_id)
                if not walk:
                    return {**call, 'status': 'unknown'}
                if walk['status'] != 'walking':
                    self.finished_walks[movement_id] = walk
                if 'response' in walk:
                    result = walk['response']
                    status = result['action_status']
                else:
                    status = walk['status']
                    result = {**result, 'movement_status': status, 'movement_position': walk['position']}
            return {**call, 'status': status, 'result': result} if status else call

        result = []
        for agent in agents:
            identity = agent['name']
            items = inventories.get(identity)
            status = 'ready' if items is not None else 'unavailable'
            if isinstance(players, list) and identity not in inventories:
                status = 'not_joined'
            result.append({**agent, 'inventory': items, 'inventory_status': status,
                           'calls': [annotate(c) for c in agent['calls']]})
        return result


if __name__ == '__main__':
    main(default_output=HERE / 'output', default_port=8091,
         dashboard=HERE / 'dashboard', description=__doc__, observer_class=GameObserver)
