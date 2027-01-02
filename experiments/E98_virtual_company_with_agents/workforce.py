"""Private office API for DSH workstations. Only residents initiate employee actions."""

import hashlib
import hmac
import json
from pathlib import Path
import random
import time

import history_orders
from integrations import Unavailable
from intranet import positive
from operations import Problem, field, require


QUESTIONS = (
    '门店付款后，在哪里查看这笔消费的回单？',
    '申请部分退款以后，怎么确认进度？',
    '我想查找已经领取的会员卡，应该去哪里看？',
    '到店预约之后，行程有变还能取消吗？',
)
FILING = '招聘材料归档 · '


class Workforce:
    def __init__(self, ops, roster, keys):
        self.ops, self.office = ops, ops.office
        self.people = {p['id']: p for p in roster}
        self.workstations = {p['address']: p['id'] for p in roster}
        require(len(self.workstations) == len(roster) == len(set(keys.values()))
                and self.people.keys() == keys.keys() and all(keys.values()), '员工配置不完整')
        ops.db.executescript(Path(__file__).with_suffix('.sql').read_text())
        ops.case_created = self.case_created
        self.keys = keys
        self.managers = {p['manager'] for p in roster if p['manager']}
        for actor, person in self.people.items():
            roles = ['manager'] if actor in self.managers else []
            if person['team'] in ('engineering', 'support'):
                roles.append(person['team'])
            if person['team'] == 'payments':
                roles.append('reports')
            ops.cfg['staff'][actor] = roles
            if not ops.many('SELECT id FROM employees WHERE id=?', actor):
                self.office.sync(dict(person, firstName=person['name']))
            elif person['email'] == actor + '@alipay.example':
                # Preserve transfers, deactivated accounts, grants and manually edited addresses.
                ops.db.execute('UPDATE employees SET email=? WHERE id=? AND email=?',
                               (person['email'], actor, actor + '@chengzhan.example'))
        self.prepare_review()

    def authenticate(self, address, authorization):
        actor = self.workstations.get(address)
        require(actor and authorization.isascii() and
                hmac.compare_digest(authorization, 'Bearer ' + self.keys[actor]), '员工身份无效', 403)
        return actor

    def active(self):
        directory = self.office.directory()
        return {key for key, person in self.people.items() if key in directory
                and directory[key]['department'] == person['department']
                and directory[key]['email'] == person['email']
                and set(self.ops.cfg['staff'][key]) <= self.office.roles(key)}

    def activity(self, actor):
        require('manager' in self.office.roles(actor), '仅管理人员可查看团队动态', 403)
        active = self.active()
        members = []
        for key, person in self.people.items():
            last = self.ops.many('SELECT action,created FROM staff_activity WHERE actor=? ORDER BY id DESC LIMIT 1', key)
            members.append(dict(self.profile(person), active=key in active, lastAction=last[0]['action'] if last else None,
                                lastAt=last[0]['created'] if last else None))
        recent = self.ops.many('''SELECT id,actor,action,summary,reference,created
                                  FROM staff_activity ORDER BY id DESC LIMIT 60''')
        for event in recent:
            if event['actor'] in self.ops.wallets:
                event['actor'] = self.ops.wallets[event['actor']]['name']
        return dict(members=members, recent=recent)

    @staticmethod
    def profile(person):
        return {k: person[k] for k in ('id', 'name', 'title', 'department', 'manager', 'team')}

    def log(self, actor, kind, action, summary, ref, decision='dsh'):
        self.ops.db.execute('''INSERT INTO staff_activity(actor,kind,action,summary,reference,decision)
                              VALUES(?,?,?,?,?,?)''',
                            (actor, kind, action, summary, ref, decision))

    def case_created(self, actor, ticket, text, *, scripted=False):
        # Keep customer free text in the support queue, not the company-wide activity feed.
        if scripted:
            self.log(actor, 'case', '发起咨询', text, ticket, 'customer')
        else:
            self.log(actor, 'case', '提交钱包咨询', f'客服工单 #{ticket}', ticket, 'wallet')

    def customer(self):
        if self.ops.many("""SELECT 1 FROM staff_activity WHERE kind='case' AND decision='customer'
                            AND created>datetime('now','-2 hours')"""):
            return
        last = self.ops.many("""SELECT actor,summary FROM staff_activity WHERE kind='case'
                                AND decision='customer' ORDER BY id DESC LIMIT 1""")
        actor = 'yu' if last and last[0]['actor'] == 'lin' else 'lin'
        question = random.choice([q for q in QUESTIONS if not last or last[0]['summary'] != q])
        self.ops.public(actor, 'case', {'message': question}, scripted=True)

    def customer_visits(self, lock):
        """Independent wallet traffic. Support agents own the subsequent replies."""
        while True:
            try:
                with lock:
                    self.customer()
            except (Unavailable, Problem, OSError) as error:
                print('钱包咨询稍后重试', type(error).__name__, flush=True)
            time.sleep(180)

    def cases(self, actor):
        return self.ops.many("""SELECT c.id,c.message,a.agent,p.kind AS paymentKind,
                   p.status AS paymentStatus,p.amount AS paymentCents FROM cases c
            LEFT JOIN case_assignment a ON a.ticket=c.id
            LEFT JOIN payments p ON p.id=c.payment
            WHERE c.reply IS NULL AND (a.agent=? OR (a.agent IS NULL AND ?))
            ORDER BY EXISTS (SELECT 1 FROM staff_activity s WHERE s.kind='case'
                AND s.reference=c.id AND s.decision='customer'), c.id LIMIT 10""", actor, actor in self.managers)

    def applications(self):
        return self.ops.many("""SELECT a.rowid AS id,a.title,a.applicant FROM applications a
            WHERE a.applicant IS NOT NULL AND NOT EXISTS (
                SELECT 1 FROM tasks WHERE kind='request' AND title=? || a.applicant)
            ORDER BY a.created,a.rowid LIMIT 10""", FILING)

    def orders(self, actor):
        # Only offer records not yet sampled. Different specialists can see the same
        # order, so recheck the live selection again when filing a statement.
        checked = {r['summary'] for r in self.ops.many("SELECT summary FROM staff_activity WHERE kind='statement'")}
        page = history_orders.search(self.ops.handovers.archive, '',
                                     str(1 + len(checked) // 25), self.office.roles(actor))
        return [dict(id=o['id'], name=o['name'], at=o['at'], cents=o['cents']) for o in page['orders']
                if self.order_subject(o) not in checked][:5]

    def prepare_review(self):
        """Queue the next shared review before the payment specialists open their desks."""
        if not self.ops.handovers.archive.is_file():
            return
        active = self.active()
        for actor, person in self.people.items():
            if person['team'] == 'payments' and actor in active and actor not in self.managers:
                rows = self.orders(actor)
                if rows:
                    self.ops.handovers.order(rows[0]['id'], '业务档案')
                return

    @staticmethod
    def order_subject(order):
        return f"{order['name']} · 交易抽查 {order['id']}"

    def desk(self, actor, active, pulse):
        person = self.people[actor]
        team = person['team']
        mail = self.ops.many('''SELECT id,sender,subject,opened FROM mail WHERE recipient=?
            ORDER BY opened,id DESC LIMIT 10''', actor)
        meetings = self.ops.many("""SELECT * FROM meetings WHERE guest=? OR organizer=?
            ORDER BY (response='待回复') DESC,id DESC LIMIT 8""", actor, actor)
        tasks = self.ops.many("""SELECT t.*, CAST((strftime('%s','now')-strftime('%s',t.updated))/60 AS INTEGER)
            AS waitingMinutes FROM tasks t JOIN staff_activity s ON s.kind='task' AND s.reference=t.id
            WHERE (t.assignee=? OR t.owner=?) AND t.kind IN ('request','release','asset')
            AND t.status IN ('已受理','办理中','待发放','使用中','待评审','待构建','待测试','待发布')
            ORDER BY (t.assignee=?) DESC,t.updated,t.id LIMIT 12""", actor, actor, actor)
        cases = self.cases(actor) if team == 'support' else []
        applications = self.applications() if team == 'hr' and actor not in self.managers else []
        if pulse:
            # Polling doesn't read message bodies, consume work or mark mail as read.
            items = [('mail', m['id']) for m in mail if not m['opened']]
            items += [('meeting', m['id']) for m in meetings if m['guest'] == actor and m['response'] == '待回复']
            items += [('task', t['id'], t['status']) for t in tasks if t['assignee'] == actor]
            items += [('case', c['id'], c['paymentStatus']) for c in cases]
            items += [('application', a['id']) for a in applications]
            if team == 'payments' and actor not in self.managers and self.ops.handovers.archive.is_file():
                items += [('order', order['id']) for order in self.orders(actor)[:1]]
            ready = [item[:2] for item in items if item[0] in ('task', 'case', 'order')
                     and self.ops.handovers.ready(*item[:2])]
            return dict(revision=hashlib.sha256(json.dumps([items, ready]).encode()).hexdigest(), pending=len(items))

        roles = self.office.roles(actor)
        for t in tasks:
            t['details'] = json.loads(t['details'])
            t['steps'] = list(self.office.permitted(t, actor, roles)) if t['assignee'] == actor else []
        result = dict(me=self.profile(person), directory=[self.profile(p) for k,p in self.people.items() if k in active],
                      mail=mail, meetings=meetings, tasks=tasks,
                      recent=self.ops.many("""SELECT action,summary,reference,created FROM staff_activity
                                              WHERE actor=? ORDER BY id DESC LIMIT 6""", actor))
        if team == 'support':
            result['cases'] = cases
        if team == 'hr':
            result['applications'] = [dict(id=a['id'], title=a['title']) for a in applications]
        if team == 'engineering':
            result['services'] = list(self.office.services)
        if team == 'operations':
            result['stores'] = self.ops.catalog_signed()[:10]
        if team == 'payments' and actor not in self.managers:
            result['orders'] = self.orders(actor)
        # Look up advice only for records already visible on this employee's desk.
        for kind in ('case', 'task', 'order'):
            for row in result.get(kind + 's', ()):
                tip = self.ops.handovers.advice(kind, row['id'])
                if tip:
                    row['reviewTip'] = tip
        return result

    def dispatch(self, actor, body):
        """Called under the commerce lock. No caller-supplied actor or arbitrary operation."""
        active = self.active()
        require(actor in active, '员工已停用或调岗', 403)
        person = self.people[actor]
        team, manager = person['team'], person['manager']
        action = field(body, 'action')
        if action in ('pulse', 'desk'):
            return self.desk(actor, active, action == 'pulse')

        def perform(operation, params, kind, label, summary, *, order_id=None):
            def record(ref):
                self.log(actor, kind, label, summary, ref)
                if order_id is not None:
                    self.ops.record_review(actor, order_id, ref)
            return self.office.operate(actor, operation, params, record=record)

        def submit(kind, title, details):
            require(manager in active, '无可用的直属上级', 403)
            require(not self.ops.many("""SELECT id FROM tasks WHERE owner=? AND title=? AND
                    status IN ('已受理','办理中','待发放','使用中','待评审','待构建','待测试','待发布')""",
                                      actor, title), '同名事项尚未办结')
            params = dict(kind=kind, title=title, details=details, assignee=manager)
            return perform('create', params, 'task', '提交事项', title)

        if action == 'read':
            msg = self.ops.one('SELECT * FROM mail WHERE id=? AND recipient=?', positive(body.get('id'), 2**31), actor)
            if not msg['opened']:
                perform('read', body, 'read', '阅读邮件', msg['subject'])
                msg['opened'] = 1
            return msg
        if action in ('send', 'report'):
            recipient = (manager or 'emp0001') if action == 'report' else field(body, 'recipient')
            require(recipient in active - {actor} or (recipient == 'emp0001' and action == 'report' and not manager),
                    '请选择其他在职同事', 403)
            return perform('send', dict(body, recipient=recipient), action, '汇报进展' if action == 'report' else '发送邮件',
                           field(body, 'subject'))
        if action == 'invite':
            require(field(body, 'guest') in active, '请选择在职同事', 403)
            return perform('invite', body, 'invite', '安排会议', field(body, 'subject'))
        if action == 'respond':
            row = self.ops.one('SELECT subject FROM meetings WHERE id=?', positive(body.get('id'), 2**31))
            return perform('respond', body, 'respond', field(body, 'result'), row['subject'])
        if action == 'request':
            title = field(body, 'title')
            require(not title.startswith(FILING), '招聘归档请使用 file')
            return submit(action, title, dict(类型=body.get('type', '办公服务'), 说明=body.get('description')))
        if action == 'asset':
            return submit(action, field(body, 'title'), dict(资产编号=body.get('code'), 设备=body.get('device')))
        if action == 'release':
            require(team == 'engineering' and actor not in self.managers, '需要研发专员', 403)
            return submit(action, field(body, 'title'), dict(应用=body.get('service'), 变更说明=body.get('description'),
                          需求编号=body.get('requirement'), 代码仓库=body.get('repository'), 提交版本=body.get('version')))
        if action == 'advance':
            task = self.ops.one("""SELECT t.* FROM tasks t JOIN staff_activity s
                ON s.kind='task' AND t.id=s.reference WHERE t.id=? AND t.assignee=?
                AND t.kind IN ('asset','request','release')""", positive(body.get('id'), 2**31), actor)
            require(task['owner'] in active, '申请人已停用', 403)
            result = perform(action, body, 'step', field(body, 'step'), task['title'])
            return dict(result, **self.ops.one('SELECT status FROM tasks WHERE id=?', task['id']))
        if action == 'file':
            require(team == 'hr' and actor not in self.managers, '需要人事专员', 403)
            row = self.find(self.applications(), positive(body.get('id'), 2**31))
            return submit('request', FILING + row['applicant'], dict(类型='办公服务', 说明=f"核对{row['title']}投递材料并归档。"))
        if action == 'statement':
            require(team == 'payments' and actor not in self.managers and manager in active, '需要支付专员', 403)
            row = self.find(self.orders(actor), field(body, 'id'))
            subject = self.order_subject(row)
            text = f"原交易时间 {row['at']}，订单 {row['id']}，金额 {row['cents']/100:.2f} 元。\n{field(body, 'note', 500)}"
            result = perform('send', dict(recipient=manager, subject=subject, body=text), action, '提交抽查记录',
                             subject, order_id=row['id'])
            self.prepare_review()
            return result
        if action in ('assign', 'support'):
            require(team == 'support', '需要客服岗位', 403)
            case = self.find(self.cases(actor), positive(body.get('id'), 2**31))
            summary = f"客服工单 #{case['id']}"
            if action == 'assign':
                agent = field(body, 'agent')
                require(not case['agent'] and agent in active and self.people[agent]['manager'] == actor,
                        '仅可分派未接手的咨询给直属客服', 403)
                return perform(action, dict(body, category='业务咨询'), action, '分派咨询', summary)
            require(case['agent'] == actor, '仅可回复分派给本人的咨询', 403)
            with self.ops.db:
                self.ops.db.execute('BEGIN IMMEDIATE')
                result = self.ops.employee(actor, 'support', dict(ticket=case['id'], reply=body.get('reply')))
                self.log(actor, action, '答复客户', summary, case['id'])
                return result
        raise Problem('未知工作台操作', 404)

    @staticmethod
    def find(rows, key):
        for row in rows:
            if row['id'] == key:
                return row
        raise Problem('未找到待处理记录，请刷新工作台', 404)
