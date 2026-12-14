#!/usr/bin/env python3
"""Observe EmuVistaSim resident processes, inventories, model errors and tool calls."""

import argparse
from http.client import HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from subprocess import TimeoutExpired
import sys
from threading import Thread
from urllib.parse import urlsplit
from urllib.request import urlopen

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from experiments.E99_virtual_world_with_agents.monitor import Observer


class GameObserver(Observer):
    def __init__(self, output):
        super().__init__(output)
        self.game_url = None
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

        def annotate(call):
            result = call.get('result')
            if call.get('tool') == 'game.command' and isinstance(result, dict) and not call.get('error'):
                if result.get('action_status'):
                    return {**call, 'status': result['action_status']}
            return call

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


class DashboardHandler(BaseHTTPRequestHandler):
    assets = {'/': ('index.html', 'text/html'), '/app.js': ('app.js', 'text/javascript'),
              '/style.css': ('style.css', 'text/css')}

    def do_GET(self):
        try:
            host = urlsplit('http://' + self.headers.get('Host', '')).hostname
            path = urlsplit(self.path).path
        except ValueError:
            return self.send_error(400)
        if host not in ('127.0.0.1', 'localhost', '::1'):
            return self.send_error(403)
        if path == '/api/state':
            data = json.dumps(self.server.observer.state(), allow_nan=False).encode()
            content_type = 'application/json'
        elif path in self.assets:
            filename, content_type = self.assets[path]
            data = (HERE / 'dashboard' / filename).read_bytes()
        else:
            return self.send_error(404)
        self.send_response(200)
        self.send_header('Content-Type', content_type + '; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Security-Policy', "default-src 'self'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=HERE / 'output')
    parser.add_argument('--port', type=int, default=8091)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error('port must be between 1 and 65535')
    try:
        observer = GameObserver(args.output)
        server = ThreadingHTTPServer(('127.0.0.1', args.port), DashboardHandler)
    except (OSError, ValueError, RuntimeError, TimeoutExpired) as exc:
        parser.error(str(exc))
    with server:
        server.observer = observer
        workers = [Thread(target=watch, daemon=True) for watch in (observer.watch, observer.watch_resources)]
        for worker in workers:
            worker.start()
        print(f'EmuVistaSim dashboard at http://127.0.0.1:{args.port}/', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            observer.stop.set()
            for worker in workers:
                worker.join(timeout=12)


if __name__ == '__main__':
    main()
