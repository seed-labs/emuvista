"""Recognize scoped business gaps and correlate explicit references across H98 applications."""

import fcntl
import json
import re
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from itertools import groupby
from urllib.parse import parse_qsl, unquote

import access
from archive_host import write
from case_scope import private_path
from changes import digest
from intent_facts import Facts

WINDOW = timedelta(seconds=60)
APPS = (*access.SOURCES, 'oa')
WORDS = {
    'ops': '运维 值班 故障 运维排查 运维值班 运维记录 小票补打 菜单同步 值班记录 oncall operations runbook',
    'reconcile': '对账 核账 查账 对账明细 核对明细 明细核对 查明细 订单核对 账单核对 核对账单 核对流水 对账单 对帐 reconciliation reconcile-detail',
    'finance': '财务 结算 日结 结算单 财务结算 结算单下载 日结差异 billing settlement',
    'merchant': '商户接入 商家接入 商户入驻 商家入驻 门店接入 门店入驻 商户开户 门店简称 分店归属 onboarding merchant-onboarding',
    'debug': '调试 内部调试 联调 排障 接口联调 接口排查 通知延迟 通知延后 排查 troubleshooting diagnostics',
    'refund': '退款 退回进度 退款进度 退款状态 退款进展 退款到哪了 退款到账了吗 退款到账 退款查询 退单进度 退款结果 退款查进度 refund-status',
}
ALIASES = {word: k for k, values in WORDS.items() for word in [k, *values.split()]}
REF = re.compile(r'(?:gd-[0-9]{4}-[0-9]{3}|dd[0-9]{10}|kb-[0-9]{3})')
PREFIX = re.compile(
    r'^(?:(?:麻烦|请问|请|帮忙|帮我|想问|想查|查一下|查下|查|看下|看一下|关于|这笔|这单|工单|订单|的|一下)[ ，]*)+'
)
SUFFIX = re.compile(
    r'(?:的|一下|怎么查|怎么核对|在哪里|在哪|怎么看|怎么样了|如何|吗|呢|情况|进度|记录|流程|入口|[ ，。？?])+$'
)
SLUG = re.compile(r'[a-z][a-z0-9_-]{0,31}')


def keyword(text):
    text = text.strip(' ，。？?')
    text = PREFIX.sub('', text) if text not in ALIASES else text
    for label in (text, SUFFIX.sub('', text)):
        if label in ALIASES:
            return ALIASES[label]
    return None


def parts(target, status):
    if isinstance(target, bytes):
        target = target.decode('utf-8')
    if isinstance(status, bytes):
        status = status.decode('ascii')
    if not isinstance(target, str) or not 1 <= len(target) <= 8192 or str(status) not in ('200', '404'):
        return None
    path, _, raw = target.partition('?')
    if not path.startswith('/') or '//' in path or '#' in target or raw.count('&') >= 64:
        return None
    params = parse_qsl(raw, keep_blank_values=True, errors='strict')
    if private_path(path, params):
        return None
    queries = [value for key, value in params if access.SEARCH.fullmatch(key.lower())]
    if queries:
        if len(queries) != 1 or not 0 < len(queries[0]) <= 128 or REF.search(path.lower()):
            return None
        text = ' '.join(queries[0].lower().split())
        refs = REF.findall(text)
        if len(refs) > 1:
            return None
        phrase = REF.sub(' ', text).strip()
        intent = keyword(phrase)
        if phrase and not intent:
            return None
        return 'search', intent, refs, text
    if str(status) != '404':
        return None
    tokens = [unquote(s, errors='strict').lower() for s in path.strip('/').split('/')]
    if len(tokens) > 6:
        return None
    refs = [s for s in tokens if REF.fullmatch(s)]
    kinds = [ALIASES[s] for s in tokens if s in ALIASES]
    if len(refs) > 1 or len(kinds) != 1:
        return None
    if not all(
        s in ALIASES or REF.fullmatch(s) or (SLUG.fullmatch(s) and not s.startswith(('gd-', 'kb-', 'dd')))
        for s in tokens
    ):
        return None
    # Retain no unknown slugs. They may contain account names or private identifiers.
    return 'missing', kinds[0], refs, [s for s in tokens if s in ALIASES or s in refs]


class Ledger(Facts):
    def observation(self, app, target, status):
        if app not in APPS:
            return None
        try:
            parsed = parts(target, status)
        except (UnicodeError, ValueError):
            return None
        if not parsed:
            return None
        kind, intent, refs, signature = parsed
        entity = self.aliases.get(refs[0].upper()) if refs else None
        if refs and not entity:
            return None
        if not entity and not intent:
            return None
        if entity:
            fact = self.entities[entity]
            if not fact['available'] or (intent and intent not in fact['eligible']):
                return None
        return {
            'app': app,
            'kind': kind,
            'intent': intent,
            'entity': entity,
            'exact': digest([kind, signature]),
        }

    def resolve(self, app, target, status):
        obs = self.observation(app, target, status)
        if obs and obs['entity'] and obs['intent']:
            return obs
        return None


def correlate(ledger, recent, rows, end):
    """Per-run 60 s window, never a per-user identity claim. Only prior references count."""
    signals = []
    rows = sorted(rows, key=lambda row: (row['at'], row['app'], row['id']))
    for instant, batch in groupby(rows, key=lambda row: row['at']):
        at = datetime.fromisoformat(instant)
        batch = list(batch)
        left = access.stamp(at - WINDOW)
        current = [r for r in recent if left <= r['at'] <= instant]
        # File logs have only second resolution. A tie cannot resolve a broad query,
        # and conflicting references in that second block it regardless of sort order.
        tied = [r for r in batch if r['entity']]
        prior = [r for r in current if r['at'] < instant]
        for row in batch:
            entity, intent = row['entity'], row['intent']
            if entity and intent:
                signals.append(row)
            elif entity:
                linked = [r for r in current + tied if r['entity'] == entity]
                kinds = {r.get('intent') for r in linked if r.get('intent')}
                if len(kinds) < 2 and any(r['app'] != row['app'] for r in linked):
                    inferred = next(iter(kinds), ledger.entities[entity]['eligible'][0])
                    signals.append(dict(row, intent=inferred, kind='cross'))
            elif intent:
                matches = {
                    r['entity'] for r in current + tied if intent in ledger.entities[r['entity']]['eligible']
                }
                if len(matches) == 1 and any(r['entity'] in matches for r in prior):
                    signals.append(dict(row, entity=matches.pop(), kind='context'))
        recent.extend({k: r[k] for k in ('entity', 'intent', 'app', 'at')} for r in tied)
    left = access.stamp(end - WINDOW)
    recent[:] = [r for r in recent if r['at'] >= left]
    return signals


def collect_rows(ledger, app, cursor, lines, end):
    since = datetime.fromisoformat(cursor['since'])
    base = datetime.fromisoformat(cursor['start'])
    docker = access.SOURCES[app][1] is None
    cutoff = max(since, base, end - (access.OVERLAP if docker else access.FILE_OVERLAP))
    seen = {key: at for key, at in cursor['seen'].items() if at >= access.stamp(cutoff)}
    truncated = len(lines) > access.LIMIT
    ordinal = Counter()
    rows = []
    for i, line in enumerate(lines[-(access.LIMIT + 1) :]):
        parsed = access.signal(line, docker, base if docker else None)
        if i == 0 and truncated:
            truncated = not parsed or parsed[0] >= since
            continue
        if not parsed or not since <= parsed[0] <= end:
            continue
        match = access.ACCESS.match(line)
        obs = ledger.observation(app, match[6], match[7])
        if not obs:
            continue
        at = access.stamp(parsed[0])
        group = digest([app, at, obs])
        ordinal[group] += 1
        event = digest([group, ordinal[group]])
        if event not in cursor['seen']:
            rows.append(dict(obs, at=at, id=event))
        if at >= access.stamp(cutoff):
            seen[event] = at
    cursor.update(since=access.stamp(cutoff), through=access.stamp(end), seen=seen)
    return rows, truncated


class Collector(access.Collector):
    def __init__(self, path, ledger):
        super().__init__(path, access.FILE_OVERLAP)
        self.ledger = ledger

    def collect(self):
        self.errors, self.truncated = {}, []
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        lock = self.path.with_name(self.path.name + '.lock')
        deadline = time.monotonic() + 10
        with lock.open('a') as handle:
            while True:
                try:
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise TimeoutError('Collector already active.') from None
                    time.sleep(0.05)
            return self.collect_locked()

    def collect_locked(self):
        self.ledger.current()
        end = access.now()
        state = json.loads(self.path.read_text()) if self.path.exists() else {'apps': {}, 'recent': []}
        cursors, rows = state['apps'], []
        with ThreadPoolExecutor(max_workers=len(access.SOURCES)) as pool:
            pending = {}
            for app in access.SOURCES:
                if app not in cursors:
                    cursors[app] = {'start': access.stamp(end), 'since': access.stamp(end), 'seen': {}}
                    continue
                cur = cursors[app]
                if datetime.fromisoformat(cur.get('through', cur['since'])) > end:
                    self.errors[app] = 'clock_regressed'
                    continue
                pending[app] = pool.submit(access.batch, app, datetime.fromisoformat(cur['since']))
            for app, future in pending.items():
                lines, error = future.result()
                if error:
                    self.errors[app] = error
                    continue
                new, truncated = collect_rows(self.ledger, app, cursors[app], lines, end)
                if truncated:
                    self.truncated.append(app)
                rows.extend(new)
        if self.errors or self.truncated:
            # Lost evidence can turn two matches into one. Suppress inferred bindings on a gap.
            state['recent'] = []
            state['pause'] = access.stamp(end + WINDOW)
        if state.get('pause', '') > access.stamp(end):
            signals = [r for r in rows if r['intent'] and r['entity']]
        else:
            signals = correlate(self.ledger, state['recent'], rows, end)
        write(self.path, state)
        return sorted(signals, key=lambda row: (row['at'], row['app'], row['id']))
