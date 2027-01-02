"""Private workspace, served only after the staff gateway authenticates the user."""

from datetime import datetime
import json
from pathlib import Path
from uuid import uuid4

from operations import Problem, field, require
from workflows import FORMS, GRANTS
from intake import Intake
from partners import Partners
from bank import Bank
from checkout import Checkout
from lifestyle import Lifestyle


def local_time(value):
    try:
        return datetime.strptime(value, '%Y-%m-%dT%H:%M').isoformat(timespec='minutes')
    except (ValueError, TypeError):
        raise Problem('请填写北京时间') from None


def positive(value, limit=1000000):
    require(type(value) is int and 0 < value <= limit, '数值超出范围', 400)
    return value


class Intranet:
    def __init__(self, commerce):
        self.ops = commerce
        commerce.office = self
        self.db = commerce.db
        self.many, self.one = commerce.many, commerce.one
        self.db.executescript(Path(__file__).with_name('intranet.sql').read_text())
        self.update_business_labels()
        for person in commerce.cfg['employees']:
            if not self.many('SELECT 1 FROM employees WHERE id=?', person['id'].lower()):
                self.sync(person)
        self.services = commerce.cfg['services']
        self.intake = Intake(self)
        self.partners = Partners(self)
        self.bank = Bank(self)
        self.checkout = Checkout(self)
        self.life = Lifestyle(self)

    def update_business_labels(self):
        """Keep existing grants and open orders attached to renamed catalog entries."""
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            if not self.db.execute('INSERT OR IGNORE INTO office_initialization(version) VALUES(2)').rowcount:
                return
            self.db.execute("""UPDATE tasks SET details=json_replace(details,'$.类型','银行卡关联')
                               WHERE kind='account' AND json_extract(details,'$.类型')='仿真卡关联'""")
            for name in ('云城水务', '云城公交', '芝麻信用'):
                self.db.execute("""UPDATE tasks SET details=json_replace(details,'$.机构',?)
                                   WHERE kind IN ('account','catalog') AND json_extract(details,'$.机构')=?""",
                                (name, name + '（仿真）'))
            self.db.execute("""UPDATE tasks SET title=replace(title,' · 仿真卡关联',' · 银行卡关联')
                               WHERE kind='account' AND title LIKE '% · 仿真卡关联'""")
            self.db.execute("UPDATE customer_messages SET channel='短信' WHERE channel='仿真短信'")
            self.db.execute("""UPDATE service_orders SET item='云城医院 · 普通门诊 · 明日 09:00'
                               WHERE item='云城医院 · 仿真门诊 · 明日 09:00'""")

    def seed(self, tasks):
        """Use the same form rules and notifications as subsequent employee work."""
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            if not self.db.execute('INSERT OR IGNORE INTO office_initialization(version) VALUES(1)').rowcount:
                return
            for item in tasks:
                actor = item['owner']
                tid = self.create(actor, item, self.roles(actor))
                if item.get('publish'):
                    self.advance(actor, dict(id=tid, status='草稿', step='发布', note='初始内容'), self.roles(actor))

    def sync(self, person):
        key = field(person, 'id').lower()
        name = field(person, 'firstName') + ' ' + person.get('lastName', '')
        department = person['department']
        active = int(person.get('active', True))
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            former = self.many('SELECT * FROM employees WHERE id=?', key)
            self.db.execute("""INSERT INTO employees(id,name,email,department,active) VALUES(?,?,?,?,?)
                ON CONFLICT(id) DO UPDATE SET name=excluded.name, email=excluded.email,
                department=excluded.department,active=excluded.active""",
                            (key, name.strip(), field(person, 'email'), department, active))
            if former and (not active or department != former[0]['department']):
                self.db.execute('UPDATE employees SET initial_roles=0 WHERE id=?', (key,))
                for grant in self.many("""SELECT id FROM tasks WHERE owner=? AND kind='access'
                                           AND status IN ('待审批','生效')""", key):
                    self.db.execute("UPDATE tasks SET status='已撤销',updated=CURRENT_TIMESTAMP WHERE id=?",
                                    (grant['id'],))
                    self.log(grant['id'], 'system', '已撤销', '员工离职或调岗')
            if not former and active:
                self.mail('system', key, '欢迎加入团队', '请在员工工作台核对部门信息，按岗位申请所需权限。')

    def roles(self, actor):
        record = self.one('SELECT * FROM employees WHERE id=?', actor)
        require(record['active'], '员工已停用', 403)
        roles = set(self.ops.cfg['staff'].get(actor, [])) if record['initial_roles'] else set()
        for grant in self.many("SELECT details FROM tasks WHERE kind='access' AND owner=? AND status='生效'", actor):
            name = json.loads(grant['details'])['申请权限']
            roles.update(k for k, v in GRANTS.items() if v == name)
        return roles | {'employee'}

    def directory(self):
        return {r['id']: r for r in self.many('SELECT id,name,email,department FROM employees WHERE active=1')}

    def mail(self, actor, recipient, subject, body):
        require(recipient in self.directory(), '请选择在职员工')
        return self.db.execute('INSERT INTO mail(sender,recipient,subject,body) VALUES(?,?,?,?)',
                               (actor, recipient, subject, body)).lastrowid

    def communications(self, actor, action, body):
        if action == 'read':
            mid = positive(body.get('id'), 2**31)
            require(self.db.execute('UPDATE mail SET opened=1 WHERE id=? AND recipient=?',
                                    (mid, actor)).rowcount, '收件箱中没有此邮件', 404)
            return mid
        if action == 'send':
            return self.mail(actor, field(body, 'recipient'), field(body, 'subject'), field(body, 'body', 3000))
        if action == 'invite':
            guest, subject, location = (field(body, k) for k in ('guest', 'subject', 'location'))
            starts, ends = (local_time(body.get(k)) for k in ('starts', 'ends'))
            require(guest in self.directory() and guest != actor and starts < ends, '请检查参会人和起止时间')
            require(not self.many("""SELECT id FROM meetings WHERE response NOT IN ('已取消','已拒绝')
                AND (organizer IN (?,?) OR guest IN (?,?)) AND starts < ? AND ends > ?""",
                                  actor, guest, actor, guest, ends, starts), '日程冲突')
            mid = self.db.execute("""INSERT INTO meetings(organizer,guest,subject,location,starts,ends)
                                  VALUES(?,?,?,?,?,?)""", (actor, guest, subject, location, starts, ends)).lastrowid
            self.mail(actor, guest, '会议邀请 · ' + subject, f'{starts} 至 {ends} · {location}')
            return mid
        mid = positive(body.get('id'), 2**31)
        row = self.one('SELECT * FROM meetings WHERE id=?', mid)
        result = field(body, 'result')
        if result == '已取消':
            require(row['organizer'] == actor and row['response'] != result, '仅发起人可取消', 403)
            other = row['guest']
        else:
            require(row['guest'] == actor and row['response'] == '待回复'
                    and result in ('已接受', '已拒绝'), '请核对会议邀请', 403)
            other = row['organizer']
        self.db.execute('UPDATE meetings SET response=? WHERE id=?', (result, mid))
        self.mail(actor, other, result + ' · ' + row['subject'], row['starts'])
        return mid

    def log(self, tid, actor, action, note):
        entry = self.db.execute('INSERT INTO history(task,operator,action,note) VALUES(?,?,?,?)',
                                (tid, actor, action, note)).lastrowid
        self.ops.handovers.task(tid, entry, actor, action)

    def choices(self, roles):
        wallets = self.ops.wallets
        values = {'service': {k: k for k in self.services}}
        if 'risk' in roles or 'reconcile' in roles:
            values['wallet'] = {k: v['name'] for k, v in wallets.items()}
        if roles & {'support', 'risk', 'merchant', 'reconcile'}:
            values['person'] = {k: v['name'] for k, v in wallets.items() if v['type'] == 'personal'}
        if roles & {'merchant', 'application'}:
            values['store'] = {r['id']: r['name'] for r in self.ops.catalog_signed()}
            values['partner'] = {**values['store'], 'provider': self.ops.cfg['wallets']['provider']['name']}
            values['campaign'] = {str(r['id']): r['title'] for r in self.published('campaign')}
        if 'support' in roles:
            values['catalog'] = {str(r['id']): r['title'] for r in self.published('catalog')}
        if 'reconcile' in roles:
            values['sale'] = {r['id']: f"{r['description']} · {r['amount']/100:.2f} · {r['id'][:8]}"
                              for r in self.many("SELECT * FROM payments WHERE kind='sale' AND status='paid'")}
        return values

    def published(self, kind):
        return self.many("SELECT * FROM tasks WHERE kind=? AND status='已发布'", kind)

    def records(self, kind, status):
        for row in self.many('SELECT * FROM tasks WHERE kind=? AND status=?', kind, status):
            yield row, json.loads(row['details'])

    def check_authorization(self, values):
        service = self.one("SELECT details FROM tasks WHERE id=? AND kind='catalog'", values['服务'])
        partner = json.loads(service['details'])['机构']
        require(any(auth['客户'] == values['客户'] and auth['机构'] == partner
                    and auth['业务编号'] == values['授权单号'] and auth['类型'] != '银行卡关联'
                    for _, auth in self.records('account', '生效')),
                '请核对客户、合作机构与已生效的授权单号')

    def check_fields(self, spec, values, roles):
        require(isinstance(values, dict) and set(values) == set(spec.fields), '请核对表单', 400)
        options = self.choices(roles)
        for key, t in spec.fields.items():
            if t in ('integer', 'money'):
                positive(values[key])
            elif t == 'datetime':
                values[key] = local_time(values[key])
            else:
                values[key] = field(values, key, 500 if t == 'memo' else 100)
                if isinstance(t, list):
                    require(values[key] in t, '未知选项')
                elif t not in ('text', 'memo'):
                    require(values[key] in options[t], '请选择有效的' + key)

    def reserved_split(self, key):
        orders = self.many("SELECT details FROM tasks WHERE kind='split' AND status='待复核'")
        return sum(item['金额'] for item in (json.loads(r['details']) for r in orders) if item['原交易'] == key)

    def has_pending_appeal(self, key):
        rows = self.many("SELECT details FROM tasks WHERE kind='appeal' AND status IN ('已挂失','申诉中')")
        return any(json.loads(row['details'])['账户'] == key for row in rows)

    def check_totals(self, kind, values):
        if kind not in ('award', 'split', 'invoice'):
            return
        key, number = ('活动', '份数') if kind == 'award' else ('原交易', '金额')
        ref = values[key]
        reserved = 0
        for task in self.many("""SELECT details FROM tasks WHERE kind=?
                              AND status NOT IN ('已退回','已收回','已冲红','失败','已入账','入账中')""", kind):
            item = json.loads(task['details'])
            if item[key] == ref:
                reserved += item[number]
        if kind == 'award':
            limit = json.loads(self.one('SELECT details FROM tasks WHERE id=?', ref)['details'])['发放总量']
        else:
            sale = self.ops.payment(ref)
            limit = sale['amount'] - self.ops.refund_total(ref)
            require(values.get('收款方') != sale['payee'], '不能向原商户分账')
        require(reserved + values[number] <= limit, '超过剩余可用额度')

    def create(self, actor, body, roles, *, source=None):
        kind = field(body, 'kind')
        spec = FORMS.get(kind)
        require(spec and spec.role in roles, '没有该岗位权限', 403)
        require(source or kind not in ('cooperation','app_release','credit','claim','fee'), '请从外部平台提交申请')
        values = body.get('details')
        self.check_fields(spec, values, roles)
        title = field(body, 'title')
        assignee = field(body, 'assignee')
        require(assignee in self.directory(), '请指定在职经办人')
        needed = 'manager' if spec.role == 'employee' else spec.role
        require(needed in self.roles(assignee), '经办人没有对应岗位权限', 403)
        if kind == 'access':
            require(assignee != actor, '不能审批本人权限', 403)
            require(not any(json.loads(r['details'])['申请权限'] == values['申请权限'] for r in
                            self.many("SELECT details FROM tasks WHERE owner=? AND kind='access' AND status IN ('待审批','生效')", actor)),
                    '同一权限已申请')
        if kind == 'asset':
            require(not any(json.loads(r['details'])['资产编号'] == values['资产编号'] for r in
                            self.many("SELECT details FROM tasks WHERE kind='asset' AND status IN ('待发放','使用中')")),
                    '设备未归还')
        if kind == 'duty':
            require(values['开始时间'] < values['结束时间'], '起止时间不正确')
            require(not any(v['应用'] == values['应用'] and v['开始时间'] < values['结束时间']
                            and v['结束时间'] > values['开始时间'] for _, v in self.records('duty', '已安排')),
                    '该应用在此时段已有值班安排')
        if kind == 'partner':
            require(values['主体'] in (values['门店'], 'provider'), '商户与门店不匹配')
        if kind == 'external':
            self.check_authorization(values)
        if kind == 'appeal':
            require(not any(json.loads(r['details'])['账户'] == values['账户'] for r in
                            self.many("SELECT details FROM tasks WHERE kind='appeal' AND status IN ('待复核','已挂失','申诉中')")),
                    '该账户已有挂失申请')
        if kind == 'version':
            shop = self.ops.store(values['门店'])
            require(shop['app'] and shop['app_status'] != 'review', '请先完成小程序首次提审')
        self.check_totals(kind, values)
        tid = self.db.execute("""INSERT INTO tasks(kind,title,details,owner,assignee,status)
             VALUES(?,?,?,?,?,?)""", (kind, title, json.dumps(values, ensure_ascii=False),
                                      actor, assignee, spec.initial)).lastrowid
        self.log(tid, source or actor, '客户申请' if source else '提交', title)
        self.mail('system', assignee, f'{spec.label} · {spec.initial}', f'#{tid} {title}')
        return tid

    def permitted(self, row, actor, roles):
        spec = FORMS[row['kind']]
        if spec.role == 'employee':
            if 'manager' not in roles or (row['kind'] == 'access' and actor == row['owner']):
                return {}
        elif spec.role not in roles:
            return {}
        if actor != row['assignee'] and 'manager' not in roles:
            return {}
        return spec.steps.get(row['status'], {})

    def cash_order(self, tid, kind, values):
        if kind == 'fee':
            payer = self.ops.payment(values['原交易'])['payee']
            payee, original = 'clearing', None
        elif kind == 'split':
            payer = self.ops.payment(values['原交易'])['payee']
            payee = values['收款方']
            original = values['原交易']
        else:
            require('clearing' in self.ops.cfg['wallets'], '账本未配置清算账户')
            self.bank.validate_cash(values['账户'],tid,values['金额'],values['方向'])
            payer, payee = 'clearing', values['账户']
            if values['方向'] == '提现':
                payer, payee = payee, payer
            original = None
        require(not self.many('SELECT id FROM blocked WHERE id IN (?,?)', payer, payee), '账户已暂停交易')
        key = str(uuid4())
        self.db.execute("""INSERT INTO payments(id,kind,original,payer,payee,amount,description,status)
                           VALUES(?,?,?,?,?,?,?,'pending')""",
                        (key, kind if kind in ('split','fee') else ('deposit' if payer == 'clearing' else 'withdraw'),
                         original, payer, payee, values['金额'], f"{values.get('方向', FORMS[kind].label)} #{tid}"))
        self.db.execute('INSERT INTO postings(task,payment) VALUES(?,?)', (tid, key))

    def finish_posting(self, actor, tid):
        # Persist the order first. If the receipt is unavailable, replay this
        # exact ledger reference rather than creating a new transfer.
        key = self.one('SELECT payment FROM postings WHERE task=?', tid)['payment']
        try:
            row = self.ops.payment(key)
            cash = row['kind'] in ('deposit','withdraw')
            if cash:
                self.bank.cash(row,True)
            self.ops.send(actor,row)
            if cash:
                self.bank.cash(row,False)
        except Exception:
            if self.ops.payment(key)['status'] != 'failed':
                raise
            self.db.execute("UPDATE tasks SET status='失败',updated=CURRENT_TIMESTAMP WHERE id=?", (tid,))
            self.log(tid, actor, '失败', key)
            raise
        else:
            status = self.ops.payment(key)['status']
            if status in ('paid', 'failed'):
                result = ('已开票' if row['kind']=='fee' else '已入账') if status == 'paid' else '失败'
                with self.db:
                    self.db.execute('BEGIN')
                    self.db.execute('UPDATE tasks SET status=?,updated=CURRENT_TIMESTAMP WHERE id=?', (result, tid))
                    self.log(tid, actor, result, key)

    def advance(self, actor, body, roles):
        tid = positive(body.get('id'), 2**31)
        row = self.one('SELECT * FROM tasks WHERE id=?', tid)
        kind, values = row['kind'], json.loads(row['details'])
        step, note = field(body, 'step'), field(body, 'note', 500)
        require(body.get('status') == row['status'], '状态已变更，请刷新')
        new = self.permitted(row, actor, roles).get(step)
        require(new, '无权办理或状态已变更', 403)
        if kind=='award' and self.many("""SELECT 1 FROM sale_terms s JOIN payments p ON p.id=s.sale
                WHERE s.award=? AND p.status='paid' AND p.amount>(SELECT COALESCE(sum(amount),0) FROM payments
                WHERE kind='refund' AND original=p.id AND status='paid')""",tid):
            raise Problem('请通过原交易退款退还权益')
        if kind == 'account' and new == '生效':
            require(not any(v['业务编号'] == values['业务编号'] for _, v in self.records('account', '生效')),
                    '该业务编号已生效')
        elif kind == 'external' and step in ('确认', '办结'):
            self.check_authorization(values)
        elif kind == 'partner' and new == '生效':
            for previous, record in self.records('partner', '生效'):
                if (record['主体'], record['门店']) == (values['主体'], values['门店']):
                    self.db.execute("UPDATE tasks SET status='已替换',updated=CURRENT_TIMESTAMP WHERE id=?",
                                    (previous['id'],))
                    self.log(previous['id'], actor, '已替换', str(tid))
        elif kind in ('cash','split','fee') and new in ('已入账','已开票'):
            if row['status'] != '入账中':
                self.cash_order(tid, kind, values)
            new = '入账中'
        elif kind == 'appeal':
            if step == '挂失':
                require(not self.many('SELECT id FROM blocked WHERE id=?', values['账户']), '账户已经暂停')
                self.ops.employee(actor, 'freeze', {'account': values['账户'], 'reason': values['事由']})
            if step == '恢复':
                self.db.execute('DELETE FROM blocked WHERE id=?', (values['账户'],))
                self.ops.event(actor, '恢复账户', values['账户'])
        elif kind == 'claim' and new=='已驳回':
            self.db.execute("UPDATE service_orders SET state='保障中' WHERE id=?",(values['保单'],))
        elif kind == 'app_release':
            self.partners.review(tid,step,values)
        elif kind == 'cooperation' and step == '撤销':
            self.db.execute("UPDATE stores SET provider=NULL,scope=NULL WHERE provider IS NOT NULL")
        elif kind == 'version' and step in ('发布', '下架'):
            shop = self.ops.store(values['门店'])
            require(shop['status'] == 'signed' and shop['app_status'] != 'review')
            if step == '发布':
                for previous in self.published('version'):
                    if json.loads(previous['details'])['门店'] == shop['id']:
                        self.db.execute("UPDATE tasks SET status='已替换' WHERE id=?", (previous['id'],))
                        self.log(previous['id'], actor, '已替换', str(tid))
            self.db.execute("UPDATE stores SET app_status=?,note=? WHERE id=?",
                            ('published' if step == '发布' else 'offline', note, shop['id']))
        self.db.execute('UPDATE tasks SET status=?,updated=CURRENT_TIMESTAMP WHERE id=?', (new, tid))
        self.log(tid, actor, step, note)
        for request in self.many('SELECT customer FROM customer_requests WHERE task=?',tid):
            self.ops.message(request['customer'],row['title']+' · '+new, str(tid),
                             '短信' if kind in ('account','appeal') else '站内信')
        if row['owner'] in self.directory():
            self.mail('system', row['owner'], FORMS[kind].label + ' · ' + new, f'#{tid} {note}')
        return tid

    def assign(self, actor, body, roles):
        require('support' in roles, '需要客服权限', 403)
        ticket, agent = positive(body.get('id'), 2**31), field(body, 'agent')
        category = field(body, 'category')
        require(category in ('交易争议', '投诉', '业务咨询') and 'support' in self.roles(agent))
        require(not self.one('SELECT reply FROM cases WHERE id=?', ticket)['reply'], '工单已结案')
        note = field(body, 'note', 300)
        self.db.execute('INSERT OR REPLACE INTO case_assignment VALUES(?,?,?,?)', (ticket, agent, category, note))
        self.mail(actor, agent, f'{category} · 工单 #{ticket}', note)
        return ticket

    def operate(self, actor, action, body, *, record=None):
        roles = self.roles(actor)
        labels = {'read': '阅读邮件', 'send': '发送邮件', 'invite': '安排会议', 'respond': '会议回复',
                  'create': '新建事项', 'advance': '办理事项', 'assign': '工单转交', 'sandbox': '沙箱试用'}
        require(action in labels, '未知事项', 404)
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            if action == 'create':
                ref = self.create(actor, body, roles)
            elif action == 'advance':
                ref = self.advance(actor, body, roles)
            elif action == 'assign':
                ref = self.assign(actor, body, roles)
            elif action == 'sandbox':
                require('application' in roles, '需要应用权限', 403)
                ref = self.db.execute("INSERT INTO api_calls(operator,method,result) VALUES(?, 'GET /stores',200)",
                                      (actor,)).lastrowid
            else:
                ref = self.communications(actor, action, body)
            self.ops.event(actor, labels[action], ref)
            if record is not None:
                record(ref)
        if action == 'advance' and self.one('SELECT status FROM tasks WHERE id=?', ref)['status'] == '入账中':
            self.finish_posting(actor, ref)
        return {'id': ref, **({'stores': self.ops.catalog()} if action == 'sandbox' else {})}

    def snapshot(self, actor):
        roles = self.roles(actor)
        directory = self.directory()
        people = {key: self.roles(key) for key in directory}
        forms = {}
        for kind, spec in FORMS.items():
            if spec.role not in roles:
                continue
            required = 'manager' if spec.role == 'employee' else spec.role
            forms[kind] = {'label': spec.label, 'fields': spec.fields, 'intakeOnly':kind in ('cooperation','app_release','credit','claim','fee'),
                           'assignees': [key for key in people if required in people[key]
                                         and not (kind == 'access' and key == actor)]}
        tasks = {}
        for row in self.many('SELECT t.*,p.payment FROM tasks t LEFT JOIN postings p ON t.id=p.task ORDER BY t.id DESC'):
            if row['kind'] not in forms:
                continue
            if FORMS[row['kind']].role == 'employee' and 'manager' not in roles and row['owner'] != actor:
                continue
            row.update(steps=list(self.permitted(row, actor, roles)), history=[], details=json.loads(row['details']))
            tasks[row['id']] = row
        for event in self.many('SELECT * FROM history ORDER BY id'):
            if event['task'] in tasks:
                tasks[event['task']]['history'].append(event)
        result = dict(actor=actor, directory=directory, roles=sorted(roles), forms=forms, options=self.choices(roles),
                      tasks=list(tasks.values()), mail=self.many(
                          'SELECT * FROM mail WHERE recipient=? OR sender=? ORDER BY id DESC', actor, actor),
                      meetings=self.many('SELECT * FROM meetings WHERE organizer=? OR guest=? ORDER BY starts', actor, actor))
        if 'support' in roles:
            result['agents'] = [k for k in people if 'support' in people[k]]
            result['tickets'] = self.many("""SELECT c.*,a.agent,a.category,a.note FROM cases c
                                              LEFT JOIN case_assignment a ON c.id=a.ticket ORDER BY c.id DESC""")
        if 'application' in roles:
            result['calls'] = self.many('SELECT * FROM api_calls ORDER BY id DESC LIMIT 100')
        if 'engineering' in roles:
            result['checks'] = [dict(r, owner=self.services[r['service']]['owner']) for r in
                                self.many('SELECT * FROM checks ORDER BY service') if r['service'] in self.services]
        if 'reports' in roles or 'reconcile' in roles:
            result['reports'] = self.reports()
        return result

    def reports(self):
        # Store timestamps are UTC. Use one reporting date for finance and support.
        return {
            'transactions': self.many("""SELECT p.id,p.created,date(p.created,'+8 hours') day,p.kind,p.amount,
                p.status,p.batch,p.original,p.receipt,p.payer,p.payee,COALESCE(s.name,'') merchant FROM payments p
                LEFT JOIN stores s ON s.id=CASE WHEN p.kind='sale' THEN p.payee ELSE p.payer END
                ORDER BY p.rowid DESC"""),
            'cases': self.many("""SELECT c.id,date(c.created,'+8 hours') day,c.payment,
                COALESCE(c.handler,a.agent,'未分派') agent,COALESCE(a.category,'业务咨询') category,
                CASE WHEN c.reply IS NULL THEN '处理中' ELSE '已结案' END status FROM cases c
                LEFT JOIN case_assignment a ON c.id=a.ticket ORDER BY c.id DESC"""),
            'marketing': self.many("""SELECT id,title,status,details,date(created,'+8 hours') day
                                      FROM tasks WHERE kind='award' ORDER BY id DESC"""),
        }

    def observe(self, name, healthy):
        state = '在线' if healthy else '异常'
        old = self.many('SELECT status FROM checks WHERE service=?', name)
        self.db.execute("""INSERT INTO checks(service,status) VALUES(?,?) ON CONFLICT(service)
            DO UPDATE SET status=excluded.status,observed=CURRENT_TIMESTAMP""", (name, state))
        if old and old[0]['status'] == '在线' and not healthy:
            owner = self.services[name]['owner']
            now = self.one("SELECT strftime('%Y-%m-%dT%H:%M','now','+8 hours') AS local")['local']
            for shift, details in self.records('duty', '已安排'):
                if (details['应用'] == name and details['开始时间'] <= now < details['结束时间']
                        and shift['assignee'] in self.directory() and 'engineering' in self.roles(shift['assignee'])):
                    owner = shift['assignee']
                    break
            if owner in self.directory() and 'engineering' in self.roles(owner):
                self.operate(owner, 'create', {'kind': 'incident', 'title': name + ' · 连通性异常',
                             'assignee': owner, 'details': {'应用': name, '影响范围': '内部服务端口不可达'}})
