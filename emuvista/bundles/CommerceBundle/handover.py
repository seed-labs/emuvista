"""Internal handovers. Only business services create facts, the model drafts review advice."""

from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3
import time

from integrations import Unavailable


HISTORY = Path(__file__).with_name('history.sqlite')
TASKS = {
    'asset': ('设备领用与归还', '设备编号', '领用记录', '归还状态'),
    'request': ('内部服务申请', '申请类型', '办理记录', '经办人'),
    'release': ('研发与发布', '需求编号', '提交版本', '评审记录'),
    'incident': ('告警与值班处置', '影响范围', '处置记录', '恢复状态'),
}
CASE_STAGES = {'客服工单': '待分派', '工单转交': '已分派', '回复并解决工单': '已答复'}


def link(label, value):
    return {'label': label, 'value': str(value)}


def primary(kind, ref):
    return {'case': 'GLPI-', 'task': 'T-', 'order': ''}[kind] + str(ref)


def historical(database, order):
    """Resolve an exact order, never interpolate a free-form search into source data."""
    if not database.is_file():
        return None
    with closing(sqlite3.connect(database.resolve().as_uri() + '?mode=ro&immutable=1', uri=True)) as db:
        db.row_factory = sqlite3.Row
        return db.execute("""SELECT o.id,o.at,o.shop,o.cents,m.name,r.ticket,r.article,r.context
            FROM orders o JOIN merchants m ON m.id=o.shop
            LEFT JOIN tickets t ON t.order_id=o.id LEFT JOIN review_sources r ON r.ticket=t.key
            WHERE o.id=?""", (order,)).fetchone()


class Handovers:
    def __init__(self, ops):
        self.ops = ops
        self.db = ops.db
        self.archive = HISTORY

    def save(self, source, kind, ref, actor, title, status, summary, links, focus, event=None):
        # Source IDs come from the system which committed the change. A second visit
        # or an alternative key for the same historical record reuses the first draft.
        self.db.execute("""INSERT INTO handovers
            (source,kind,reference,actor,title,status,summary,links,focus,event)
            VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(source) DO NOTHING""",
            (source, kind, primary(kind, ref), actor, title, status, summary,
             json.dumps(links, ensure_ascii=False), json.dumps(focus, ensure_ascii=False), event))

    def case(self, event, actor, action, ticket):
        row = self.ops.one('SELECT payment FROM cases WHERE id=?', ticket)
        links = [link('服务台', ticket)]
        focus = ['咨询内容', '工单状态', '跟进记录']
        if row['payment']:
            links.append(link('钱包交易', row['payment']))
            focus = ['原交易', '账单明细', '跟进记录']
        if action == '客服工单':
            actor, summary = '钱包用户', '支付宝钱包收到咨询，已在服务台建单。'
        elif action == '工单转交':
            assigned = self.ops.one('''SELECT e.name,a.category FROM case_assignment a
                JOIN employees e ON e.id=a.agent WHERE a.ticket=?''', ticket)
            summary = f"{assigned['category']}已转交{assigned['name']}跟进。"
        else:
            summary = '客服已在原工单答复，用户可在钱包查阅。'
            focus = ['答复记录', '咨询内容', '后续反馈']
        self.save(f'event:{event}', 'case', ticket, actor, '支付宝钱包咨询', CASE_STAGES[action],
                  summary, links, focus, event)

    def task(self, tid, entry, actor, action):
        task = self.ops.one('SELECT kind,title,status,details FROM tasks WHERE id=?', tid)
        if task['kind'] not in TASKS:
            return
        label, *focus = TASKS[task['kind']]
        detail = json.loads(task['details'])
        links = [link('办理记录', entry)]
        for field in ('需求编号', '提交版本', '资产编号', '应用'):
            if field in detail:
                links.append(link(field, detail[field]))
        self.save(f'history:{entry}', 'task', tid, actor, label, task['status'],
                  f"{action} · {task['title']}", links, focus)

    def lookup(self, query, results):
        # Do not generate material on bulk browsing, text searches or pagination.
        if results['total'] != 1 or not results['orders'] or not query.startswith(('GD-', 'DD', 'KB-', 'IM-')):
            return
        order = results['orders'][0]['id']
        self.order(order, '业务档案', query=query)

    def resolve(self, query):
        if re.fullmatch(r'DD[0-9]{10}', query):
            self.order(query, '业务档案')
        elif re.fullmatch(r'GD-[0-9]{4}-[0-9]{3}|KB-[0-9]{3}|IM-[0-9]{5}', query) and self.archive.is_file():
            with closing(sqlite3.connect(self.archive.resolve().as_uri() + '?mode=ro&immutable=1', uri=True)) as db:
                row = db.execute('SELECT order_id FROM order_references WHERE alias=?', (query,)).fetchone()
            if row:
                self.order(row[0], '业务档案', query=query)

    def order(self, order, actor, mail_id=None, query=None):
        source = f'mail:{mail_id}' if mail_id else f'archive:{order}'
        if self.db.execute('SELECT 1 FROM handovers WHERE source=?', (source,)).fetchone():
            return
        row = historical(self.archive, order)
        # Historical facts are read-only. A real review can still be filed if the
        # optional historical index is temporarily absent, using the mail receipt.
        if not row and not mail_id:
            return
        links = []
        focus = ['门店编号', '营业日', '交易金额']
        title, summary = '支付宝交易抽查', '抽查记录已提交直属主管。'
        if row:
            info = json.loads(row['context']) if row['ticket'] else {}
            if query and query not in (order, row['ticket'], row['article'], *info.get('messages', [])):
                return
            links = [link('门店', row['shop']), link('网盘', row['at'][:7] + ' 订单流水.csv')]
            summary = f"{row['name']} · {row['at'][:10]} · {row['cents']/100:.2f} 元。"
            if row['ticket']:
                title = info['area'] + ' · ' + info['topic']
                focus = info['checks'] + ['营业日']
                summary += '历史工单' + ('已结案。' if info['closed'] else '尚未结案。')
                links.extend([link('历史工单', row['ticket']), link('原经办人', info['assignee'])])
                if row['article']:
                    links.append(link('知识库', row['article']))
                if info['project']:
                    links.append(link('项目', info['project']))
                links.extend(link('聊天', mid) for mid in info['messages'])
        if mail_id:
            mail = self.ops.one('SELECT sender,subject FROM mail WHERE id=?', mail_id)
            if mail['sender'] != actor or not mail['subject'].endswith('交易抽查 ' + order):
                raise ValueError('抽查邮件与订单不一致')
            if row:
                # A specialist can select any of the five candidates before anyone
                # searches for it. The historical sheet always precedes the review.
                self.save(f'archive:{order}', 'order', order, '业务档案', title, '历史资料',
                          summary, links, focus)
            links.append(link('抽查邮件', mail_id))
        self.save(source, 'order', order, actor, title, '已提交抽查' if mail_id else '历史资料',
                  summary, links, focus)

    def advice(self, kind, ref):
        # Only the newest event on an already authorized object can inform the desk.
        row = self.db.execute('''SELECT advice FROM handovers WHERE kind=? AND reference=?
                                 ORDER BY id DESC LIMIT 1''', (kind, primary(kind, ref))).fetchone()
        return row[0] if row else None

    def ready(self, kind, ref):
        row = self.db.execute('''SELECT advice IS NOT NULL FROM handovers WHERE kind=? AND reference=?
                                 ORDER BY id DESC LIMIT 1''', (kind, primary(kind, ref))).fetchone()
        return bool(row and row[0])

    def page(self, actor, roles, query, page):
        # Mirror the office form scope on every request, including after role changes.
        allowed = ["""(h.kind='task' AND EXISTS (
            SELECT 1 FROM tasks t WHERE t.id=CAST(substr(h.reference,3) AS INTEGER) AND (
              (t.kind IN ('request','asset') AND (t.owner=? OR ?))
              OR (t.kind IN ('release','incident') AND ?))))"""]
        args = [actor, 'manager' in roles, 'engineering' in roles]
        if 'support' in roles:
            allowed.append("h.kind='case'")
        if roles & {'reports', 'reconcile'}:
            allowed.append("h.kind='order'")
            self.resolve(query.upper())
        where = '(' + ' OR '.join(allowed) + ')'
        if query:
            where += """ AND (h.reference=? COLLATE NOCASE OR EXISTS
                (SELECT 1 FROM json_each(h.links) l WHERE json_extract(l.value,'$.value')=? COLLATE NOCASE)
                OR h.event IN (SELECT id FROM events WHERE CAST(message AS TEXT)=?))"""
            args.extend([query, query, query])
        total = self.db.execute('SELECT count(*) FROM handovers h WHERE ' + where, args).fetchone()[0]
        rows = self.ops.many("""SELECT h.id,h.kind,h.reference,h.title,h.status,h.created,h.summary,
                COALESCE(e.name,h.actor) AS actor,h.advice,h.links,v.message,
                CASE WHEN h.advice IS NOT NULL THEN 'ready' WHEN h.attempts>0 THEN 'retry'
                     ELSE 'pending' END AS phase
            FROM handovers h LEFT JOIN employees e ON e.id=h.actor LEFT JOIN events v ON v.id=h.event
            WHERE """ + where + ' ORDER BY h.id DESC LIMIT 20 OFFSET ?', *args, (page - 1) * 20)
        for row in rows:
            row['links'] = json.loads(row['links'])
            message = row.pop('message')
            if message:
                row['links'].append(link('工作聊天', message))
        return {'total': total, 'items': rows}

    def generate_one(self, lock, complete):
        # One background worker per company. Never hold the business lock over HTTP.
        with lock:
            row = self.db.execute("""SELECT id,kind,title,status,focus,attempts FROM handovers
                WHERE advice IS NULL AND due<=? ORDER BY due,id LIMIT 1""", (int(time.time()),)).fetchone()
        if row is None:
            return False
        try:
            advice, tokens = draft(row, complete)
        except (Unavailable, ValueError) as error:
            delay = min(600, 10 * 2 ** min(row['attempts'], 6))
            with lock:
                self.db.execute("""UPDATE handovers SET attempts=attempts+1,due=?
                    WHERE id=? AND advice IS NULL""", (int(time.time()) + delay, row['id']))
            print('交接建议稍后重试', row['id'], type(error).__name__, flush=True)
            return False
        with lock:
            # A newer event has its own ID. A delayed response only annotates its source.
            self.db.execute("""UPDATE handovers SET advice=?,tokens=?,attempts=attempts+1
                WHERE id=? AND advice IS NULL""", (advice, tokens, row['id']))
        return True

    def run(self, lock, complete):
        while True:
            try:
                generated = self.generate_one(lock, complete)
            except sqlite3.OperationalError as error:
                print('交接记录暂不可用', type(error).__name__, flush=True)
                generated = False
            time.sleep(1 if generated else 5)


def draft(row, complete):
    """Use the local model to prioritize follow-up checks, with no access to the
    user's words, application credentials, or write operations. Validate even
    if a replacement endpoint ignores the decoding grammar.
    """
    focus = list(dict.fromkeys(json.loads(row['focus'])))
    pairs = [f'{a}，再核对{b}' for a in focus for b in focus if a != b]
    starts = ['请先查看', '建议先核实', '交接时请先确认']
    endings = {
        'case': ['如有疑问，请在原工单补充说明。', '请留意用户的后续反馈。'],
        'task': ['如有变更，请在原事项中记录。', '如有差异，请与经办人确认。'],
        'order': ['如有差异，请对照当月流水。', '如需跟进，请保留原订单号。'],
    }[row['kind']]

    def rule(name, values):
        return name + ' ::= ' + ' | '.join(json.dumps(v, ensure_ascii=False) for v in values)

    grammar = '\n'.join(['root ::= start pair "。" ending', rule('start', starts),
                         rule('pair', pairs), rule('ending', endings)])
    messages = [
        {'role': 'system', 'content': '你是支付宝业务交接助手。按当前环节选出最重要的两项检查，'
         '安排复核顺序，给接手同事写一句建议和一句跟进提示。不得代办或推断处理结果。'},
        {'role': 'user', 'content': f"{row['title']}，{row['status']}。可核对：{'、'.join(focus)}。"},
    ]
    advice, tokens = complete(messages, grammar)
    if (type(tokens) is not int or tokens < 0 or
            not any(advice == a + b + '。' + c for a in starts for b in pairs for c in endings)):
        raise ValueError('复核建议与业务依据不符')
    return advice, tokens
