"""Correlate a bounded set of gateway and network events and send them to Alloy."""

from collections import OrderedDict, deque
from datetime import datetime, timezone
import hmac
from ipaddress import IPv4Address
import json
from pathlib import Path
import secrets
import socket
import time


PORT = 1516
PERIOD = 15
WINDOW = 60
SILENCE = 90
MAX_CLIENTS = 4096
POLICY = {'pass': 'allow', 'method': 'block', 'body_size': 'block', 'host': 'block', 'rate': 'limit'}


def event(source, kind, rule, count=1, action='observe', severity='info', **attributes):
    return dict(source=source, event=kind, rule=rule, action=action,
                severity=severity, count=count, **attributes)


class Sensor:
    """Never forward the original datagram. Identify equipment by its network address."""

    def __init__(self, sources, now):
        self.sources = sources
        self.key = secrets.token_bytes(32)
        self.samples = OrderedDict()
        self.last_seen = {role: now for role in ('edge', 'core', 'vpn')}

    def receive(self, peer, data, now):
        source = self.sources.get(peer)
        if not source or len(data) > 1024:
            return []
        try:
            # Nginx sends RFC 3164 messages. Local counter probes send plain JSON.
            item = json.loads(data[data.index(b'{'):])
            if not isinstance(item, dict):
                return []
            if source in ('website', 'wallet'):
                return self.web(source, item, now)
            counter = item['active' if source == 'vpn' else 'dropped']
            if type(counter) is not int or not 0 <= counter < 2**64:
                return []
        except (ValueError, KeyError, TypeError, RecursionError):
            return []
        self.last_seen[source] = now
        if source == 'vpn':
            return [event(source, 'vpn', 'active_sessions', counter)]
        events = [event(source, 'firewall', 'forward_drop', counter, 'block')]
        if counter >= 100:
            events.append(event(source, 'alert', 'drop_spike', counter, severity='high'))
        return events

    def web(self, source, item, now):
        status, method, rule = item['status'], item['method'], item['rule']
        if type(status) is not int or not 100 <= status <= 599 or not isinstance(item['client'], str):
            return []
        action = POLICY[rule]
        client = hmac.digest(self.key, IPv4Address(item['client']).packed, 'sha256').hex()[:16]
        if method not in ('GET', 'POST', 'HEAD'):
            method = 'OTHER'
        events = [event(source, 'http', rule, action=action, client=client, method=method, status=status)]
        if action != 'allow':
            reason = 'repeated_policy_denials'
        elif status in (401, 403):
            reason = 'repeated_access_denials'
        elif status >= 500:
            reason = 'upstream_errors'
        else:
            return events

        # One notification per window and peer. A reverse proxy may represent
        # several users, so this evidence never changes access rights.
        key = (source, '' if status >= 500 else client, reason)
        hits, notified = self.samples.pop(key, (deque(maxlen=5), -WINDOW))
        hits.append(now)
        if len(hits) == 5 and now - hits[0] <= WINDOW and now - notified >= WINDOW:
            notified = now
            events.append(event(source, 'alert', reason, len(hits), severity='warning',
                                **({'client': key[1]} if key[1] else {})))
        self.samples[key] = hits, notified
        if len(self.samples) > MAX_CLIENTS:
            self.samples.popitem(last=False)
        return events

    def tick(self, now):
        events = [event('sensor', 'heartbeat', 'online')]
        for source, last in self.last_seen.items():
            if now - last >= SILENCE:
                events.append(event(source, 'alert', 'telemetry_missing', severity='warning'))
                self.last_seen[source] = now
        while self.samples and now - next(iter(self.samples.values()))[0][-1] > WINDOW:
            self.samples.popitem(last=False)
        return events


def syslog(record):
    stamp = datetime.now(timezone.utc).strftime('%b %e %H:%M:%S')
    body = json.dumps(record, separators=(',', ':'))
    return f'<134>{stamp} security-sensor security: {body}'.encode()


def serve(config):
    sensor = Sensor(config['sources'], time.monotonic())
    deadline = time.monotonic()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as listener, \
            socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
        listener.bind((config['listen'], PORT))
        listener.settimeout(1)
        while True:
            try:
                data, (peer, _) = listener.recvfrom(1025)
                events = sensor.receive(peer, data, time.monotonic())
            except socket.timeout:
                events = []
            now = time.monotonic()
            if now >= deadline:
                events.extend(sensor.tick(now))
                deadline = now + PERIOD
            for record in events:
                try:
                    sender.sendto(syslog(record), (config['collector'], PORT))
                except OSError:
                    # The management LAN may still be starting up.
                    continue


if __name__ == '__main__':
    serve(json.loads(Path('/etc/company-sensor.json').read_text()))
