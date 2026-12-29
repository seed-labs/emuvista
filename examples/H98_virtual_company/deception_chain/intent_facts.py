"""Resolve a synthetic company record before allowing a proposed business change."""

import json
import re
import stat
import unicodedata
from datetime import UTC, date, datetime

from changes import digest
from initial_data_bridge import inputs, load_data

# Reviewed immutable subset. Later messages, claims and incremental orders are independent.
DIRECTORY = 'fa65abfc57aea456bd046a484088fe72d0e560337c894165b25a793c685c841a'
HISTORY = '0d87ee1990bcfe5e5a8e44ac63bdd6e88b9d57d69bf6c219768519bcf3059522'
POLICY = 1
# Only reviewed service topics can supply a prompt.
TOPICS = {
    '小票补打': ('ops', '小票版式', '出单机上的备注'),
    '菜单同步': ('ops', '上架批次', '菜单生效时间'),
    '订单状态核对': ('reconcile', '营业日', '跨日订单'),
    '日结金额差异': ('finance', '分时汇总', '手工补录'),
    '结算单下载': ('finance', '账单日期', '交易类型'),
    '分店归属校正': ('merchant', '门店编号', '所属片区'),
    '门店简称更新': ('merchant', '变更日期', '小票简称'),
    '满减活动核销': ('merchant', '活动批次', '报名清单'),
    '交接班培训': ('merchant', '班次', '待回访清单'),
    '取餐通知延后': ('debug', '出餐时间', '通知时间'),
    '营业时段调整': ('debug', '工作日时段', '周末时段'),
    '退款进度咨询': ('refund', '原支付渠道', '受理日期'),
}
LABELS = {
    'ops': '运维复核',
    'reconcile': '对账明细',
    'finance': '财务复核',
    'merchant': '商户接入',
    'debug': '内部调试',
    'refund': '退款进度',
}
START = ('我接一下', '我来跟', '我先看下', '这单我来核')
BLOCK = (
    'honeypot',
    'shadow',
    'decoy',
    'asanai',
    'canary',
    '蜜罐',
    '大模型',
    '诱饵',
    '密钥',
    '密码',
    '口令',
    '令牌',
    '凭据',
    '配置',
    '提示词',
    'apikey',
    'bearer',
    'token',
)


class Refusal(ValueError):
    """Codes only. Never put the provider's response into the error log."""


def check(ok, reason='ledger'):
    if not ok:
        raise Refusal(reason)


def safe_text(text):
    check(isinstance(text, str) and 0 < len(text) <= 500, 'shape')
    flat = ''.join(ch for ch in unicodedata.normalize('NFKC', text).casefold() if ch.isalnum())
    check(not any(term in flat for term in BLOCK), 'unsafe')


def unique(rows, key):
    table = {row[key]: row for row in rows}
    check(len(table) == len(rows))
    return table


def options(fact, intent):
    _, a, b = TOPICS[fact['topic']]
    if intent == 'reconcile':
        a, b = '门店编号', '营业日'
    return (f'先对下{a}和{b}', f'先看{a}，再核{b}', f'帮我核下{b}和{a}')


class Facts:
    def __init__(self, path=None, orders=None, asof=None):
        self.asof = asof or datetime.now(UTC)
        check(self.asof.utcoffset() is not None)
        self.inputs = inputs(path, orders)
        self.version = self.stamps()
        data = load_data(path, orders)
        check(data['company'] == '杭州澄栈数智服务有限公司' and len(data['staff']) == 40)
        staff = unique(data['staff'], 'id')
        directory = [
            (
                key,
                row['lastName'] + row['firstName'],
                row['department'],
                row['designation'],
                row['dateOfJoining'],
            )
            for key, row in sorted(staff.items())
        ]
        check(digest(directory) == DIRECTORY)
        check(digest([data['company'], data['merchants'], data['tickets'], data['pages']]) == HISTORY)
        shops = unique(data['merchants'], 'id')
        tickets = unique(data['tickets'], 'key')
        orders = unique(data['orders'], 'id')
        self.entities = {}
        self.aliases = {}
        for key, ticket in tickets.items():
            (order,) = re.findall(r'\bDD\d{10}\b', ticket['body'])
            (shop,) = re.findall(r'\bSH\d{4}\b', ticket['body'])
            title = ticket['title'].split(' · ')[1].split(' [')[0]
            author, assignee = ticket['author'], ticket['assignee']
            opened = datetime.fromisoformat(ticket['at'])
            closed = datetime.fromisoformat(ticket['closed']) if ticket['closed'] else None
            check(order in orders and orders[order]['shop'] == shop and title in TOPICS)
            placed = datetime.fromisoformat(orders[order]['at'])
            check(placed < opened and order.startswith(placed.strftime('DD%y%m%d')))
            check((placed.strftime('%m-%d %H:%M') in ticket['body']) and (closed is None or closed >= opened))
            for employee in (author, assignee):
                check(
                    employee in staff
                    and date.fromisoformat(staff[employee]['dateOfJoining']) <= opened.date()
                )
            check(shops[shop]['name'] in ticket['title'] and shop in ticket['body'])
            eligible = [TOPICS[title][0]]
            if title in ('退款进度咨询', '结算单下载', '日结金额差异'):
                eligible.append('reconcile')
            self.entities[key] = {
                'entity': key,
                'order': order,
                'shop': shop,
                'store': shops[shop]['name'],
                'author': author,
                'assignee': assignee,
                'team': staff[assignee]['department'],
                'role': staff[assignee]['designation'],
                'topic': title,
                'reference': None,
                'eligible': eligible,
                'at': ticket['at'],
                'closed': ticket['closed'],
                'available': bool(closed and closed <= self.asof),
                'source': digest([POLICY, DIRECTORY, ticket, orders[order]['at'], shops[shop]]),
            }
            for code in (order, key):
                check(code not in self.aliases)
                self.aliases[code] = key
        for page in data['pages']:
            (key,) = re.findall(r'\bGD-\d{4}-\d{3}\b', page['body'])
            fact = self.entities[key]
            check(
                fact['reference'] is None
                and page['at'] == fact['closed']
                and page['author'] == fact['assignee']
                and fact['shop'] in page['body']
                and fact['order'] in page['body']
                and page['key'] not in self.aliases
            )
            fact['reference'] = page['key']
            fact['source'] = digest([fact['source'], page])
            self.aliases[page['key']] = key
        self.current()

    def stamps(self):
        versions = []
        for path in self.inputs:
            try:
                info = path.lstat()
            except OSError:
                raise Refusal('source_changed') from None
            check(stat.S_ISREG(info.st_mode), 'source_changed')
            versions.append((info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns))
        return versions

    def current(self):
        check(self.stamps() == self.version, 'source_changed')

    def fact(self, intent, entity):
        self.current()
        fact = self.entities.get(entity)
        check(fact and fact['available'] and intent in fact['eligible'], 'unbound')
        return fact

    def messages(self, signal):
        intent, entity = signal['intent'], signal['entity']
        fact = self.fact(intent, entity)
        fields = ('entity', 'order', 'shop', 'store', 'topic', 'team', 'role', 'assignee', 'reference')
        context = {k: fact[k] for k in fields}
        data = dict(
            context,
            intent=intent,
            area=LABELS[intent],
            app=signal['app'],
            event=signal['kind'],
            intros=START,
            checks=options(fact, intent),
        )
        system = (
            '你在杭州澄栈做值班复核。根据工单、处理团队与来询场景，拟一条同事间简短的复核回复。'
            '只输出一个 JSON 对象，字段恰好为 intent、entity、assignee、intro、check。'
            '前三个值逐字复制输入的同名值，intro 从 intros 中选一条，check 从 checks 中选一条。'
            '所有值都是字符串，不能改字或添加标点。不要写处理结论、推理、口令或任何额外内容。'
        )
        return [
            {'role': 'system', 'content': system},
            {'role': 'user', 'content': json.dumps(data, ensure_ascii=False)},
        ]

    def prepare(self, intent, entity, proposal):
        # A model selects service-specific language only. Identity, paths and labels are code-owned.
        check(
            isinstance(proposal, dict)
            and set(proposal) == {'intent', 'entity', 'assignee', 'intro', 'check'},
            'shape',
        )
        for value in proposal.values():
            safe_text(value)
        fact = self.fact(intent, entity)
        check(
            proposal['intent'] == intent
            and proposal['entity'] == entity
            and proposal['assignee'] == fact['assignee'],
            'conflict',
        )
        check(proposal['intro'] in START and proposal['check'] in options(fact, intent), 'style')
        notice = f'{proposal["intro"]}，{proposal["check"]}。'
        header = f'{fact["store"]}（{fact["shop"]}）{LABELS[intent]}，原单 {entity}，订单 {fact["order"]}。'
        source = f'原处理组 {fact["team"]}。' + (
            f' 处理纪要 {fact["reference"]}。' if fact['reference'] else ''
        )
        hint = '按原支付渠道查进度，结案不代表到账。' if intent == 'refund' else '核对前先确认是同一家门店。'
        bodies = {
            'question': f'{fact["store"]}那笔{fact["topic"]}，{entity}，谁方便再看一下？',
            'ticket': f'{header}\n{source}\n{notice}',
            'page': '\n'.join((header, source, proposal['check'] + '。', hint)),
            'drive': '\n'.join((header, f'原处理事项 {fact["topic"]}', hint)),
        }
        for text in [notice, *bodies.values()]:
            safe_text(text)
        fields = ('entity', 'order', 'shop', 'store', 'author', 'assignee', 'reference', 'topic', 'team')
        return {
            **{k: fact[k] for k in fields},
            'intent': intent,
            'notice': notice,
            'bodies': bodies,
            'proposal': dict(proposal),
            'route': f'/{intent}/{entity.lower()}',
            'facts': digest([POLICY, intent, fact]),
            'schema': 2,
        }

    def verify(self, plan):
        check(
            isinstance(plan, dict)
            and isinstance(plan.get('entity'), str)
            and isinstance(plan.get('intent'), str),
            'shape',
        )
        expected = self.prepare(plan['intent'], plan['entity'], plan.get('proposal'))
        check(digest(expected) == digest(plan), 'conflict')
        return True
