"""State transitions for the simulated merchant, service and finance teams."""

from contextlib import nullcontext
from pathlib import Path
import sqlite3
from uuid import UUID, uuid4

from integrations import Ledger, Peers, Unavailable
from handover import Handovers

PROVIDER = '西湖数字服务'


class Problem(Exception):
    def __init__(self, message, status=400):
        self.status = status
        super().__init__(message)


def require(test, reason='当前状态不支持该操作', status=409):
    if not test:
        raise Problem(reason, status)


def field(body, key, limit=100):
    text = body.get(key)
    require(isinstance(text, str) and 0 < len(text.strip()) <= limit, '请核对输入内容与长度', 400)
    return text.strip()


def minor(body):
    amount = body.get('amount')
    require(type(amount) is int and 1 <= amount <= 1000000, '请输入 0.01 至 10000 元之间的金额', 400)
    return amount


def identifier(body):
    value = field(body, 'id')
    try:
        if str(UUID(value)) == value:
            return value
    except ValueError:
        pass
    raise Problem('无效的业务流水号')


class Operations:
    def __init__(self, config, database):
        self.cfg = config
        self.wallets = {k: w for k, w in config['wallets'].items() if w['type'] in ('personal', 'store')}
        self.office = None
        self.case_created = None
        self.ledger = Ledger(config)
        self.peers = Peers(config)
        self.db = sqlite3.connect(database, isolation_level=None, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(Path(__file__).with_name('schema.sql').read_text())
        self.handovers = Handovers(self)
        for key, wallet in self.wallets.items():
            if wallet['type'] == 'store':
                self.db.execute('INSERT OR IGNORE INTO stores(id,name,category) VALUES(?,?,?)',
                                (key, wallet['name'], wallet['category']))
        self.db.execute("""UPDATE stores SET status='signed', customer=name,
                           contract='HT-0520', app='湖畔点单', app_status='published'
                           WHERE id='tea' AND status='draft'""")

    def many(self, sql, *args):
        return [dict(row) for row in self.db.execute(sql, args)]

    def one(self, sql, *args):
        row = self.db.execute(sql, args).fetchone()
        require(row is not None, '未找到业务记录', 404)
        return dict(row)

    def message(self, actor, subject, reference, channel='站内信'):
        if actor in self.wallets:
            self.db.execute('INSERT INTO customer_messages(customer,channel,subject,reference) VALUES(?,?,?,?)',
                            (actor,channel,subject,reference))

    def event(self, actor, action, reference, channel=None):
        ref = str(reference)
        event_id = self.db.execute('INSERT INTO events(actor,action,reference,channel) VALUES(?,?,?,?)',
                                   (actor, action, ref, channel)).lastrowid
        try:
            self.peers.audit(actor, action, ref)
        except OSError:
            print('Audit collector unavailable', flush=True)
        if action in ('客服工单', '工单转交', '回复并解决工单'):
            self.handovers.case(event_id, actor, action, reference)

    def record_review(self, actor, order, mail_id):
        self.handovers.order(order, actor, mail_id)

    def pending_notifications(self):
        return self.many("""SELECT e.*,h.reference AS handover FROM events e
            LEFT JOIN handovers h ON h.event=e.id
            WHERE e.channel IS NOT NULL AND e.message IS NULL ORDER BY e.id LIMIT 10""")

    def catalog(self):
        return self.many("SELECT id,name,category,app FROM stores WHERE status='signed' AND app_status='published'")

    def catalog_signed(self):
        return self.many("SELECT id,name FROM stores WHERE status='signed'")

    def staff_roles(self, actor):
        # The identity administrator has an operations role but no HR record.
        if self.office is None or actor == 'admin':
            return self.cfg['staff'].get(actor, [])
        return sorted(self.office.roles(actor) & {'merchant','application','risk','support','refund','reconcile'})

    def snapshot(self, actor, staff):
        if not staff and actor == 'provider':
            # Re-evaluate grants on every request. No customer, balance or support data.
            stores = self.many('SELECT id,name,scope FROM stores WHERE provider=?', PROVIDER)
            rows = self.many("""SELECT s.name,p.id,p.kind,p.created,p.amount,p.status,p.batch,p.original
                                FROM payments p JOIN stores s ON (
                                   (p.kind='sale' AND p.payee=s.id) OR (p.kind='refund' AND p.payer=s.id))
                                WHERE s.provider=? ORDER BY p.rowid DESC""", PROVIDER)
            view = {'kind':'provider','actor':actor,'name':PROVIDER,'stores':stores,'payments':rows}
            if self.office:
                view.update(self.office.partners.snapshot(actor))
            return view
        names = {k: w['name'] for k, w in self.wallets.items()}
        view = {'actor': actor, 'names': names}
        if staff:
            roles = self.staff_roles(actor)
            require(roles, '该员工未分配运营岗位', 403)
            view.update(roles=roles, events=self.many('SELECT * FROM events ORDER BY id DESC LIMIT 100'),
                        stores=self.many('SELECT * FROM stores'),
                        cases=self.many('SELECT * FROM cases ORDER BY id DESC') if 'support' in roles else [],
                        batches=self.many('SELECT * FROM batches ORDER BY id DESC') if 'reconcile' in roles else [],
                        blocked=self.many('SELECT * FROM blocked') if 'risk' in roles else [])
            if set(roles).intersection(('risk', 'refund', 'reconcile')):
                view['payments'] = self.many('SELECT * FROM payments ORDER BY rowid DESC')
            else:
                view['payments'] = self.many('SELECT * FROM payments WHERE id IN (SELECT payment FROM cases)')
        else:
            view.update(balance=self.ledger.balance(actor), kind=self.wallets[actor]['type'],
                        stores=self.many("SELECT * FROM stores WHERE id=?", actor),
                        shops=self.catalog(),
                        contacts=[k for k, w in self.wallets.items() if k != actor and w['type'] == 'personal'],
                        cases=self.many('SELECT * FROM cases WHERE owner=? ORDER BY id DESC', actor),
                        payments=self.many('SELECT * FROM payments WHERE payer=? OR payee=? ORDER BY rowid DESC',
                                           actor, actor),
                        frozen=bool(self.many('SELECT id FROM blocked WHERE id=?', actor)))
        if not staff and self.office:
            view['messages']=self.many('SELECT * FROM customer_messages WHERE customer=? ORDER BY id DESC LIMIT 100',actor)
            view.update(self.office.intake.snapshot(actor))
            view.update(self.office.checkout.snapshot(actor,view['kind']=='personal'))
            if view['kind']=='personal':
                from assistant_service import history
                view['assistant'] = history(self,actor,'wallet')
                view['life'] = self.office.life.snapshot(actor)
            if view['kind']=='store':
                view['orders'] = self.office.life.rows(actor)
                view.update(self.office.partners.snapshot(actor))
        return view

    def support_view(self, actor):
        return dict(actor=actor, name=self.cfg['wallets'][actor]['name'],
                    cases=self.many('SELECT * FROM cases WHERE owner=? ORDER BY id DESC', actor),
                    payments=self.many("""SELECT id,description,amount FROM payments
                        WHERE payer=? OR payee=? ORDER BY rowid DESC""",actor,actor),
                    requests=[r for r in self.office.intake.rows(actor) if r['kind']=='appeal'],
                    frozen=bool(self.many('SELECT 1 FROM blocked WHERE id=?',actor)))

    def payment(self, key):
        return self.one('SELECT * FROM payments WHERE id=?', key)

    def refund_total(self, original):
        # A split reserves the same merchant funds as a refund.
        return self.one("""SELECT COALESCE(sum(amount),0) AS total FROM payments
                           WHERE original=? AND status NOT IN ('declined','failed')""", original)['total']

    def store(self, key):
        return self.one('SELECT * FROM stores WHERE id=?', key)

    def send(self, actor, row):
        # A pending record survives a server restart. Never issue a fresh transfer on a retry.
        if row['status'] != 'pending':
            return row
        state = self.ledger.receipt(row)
        if state == 'missing':
            require(not self.many('SELECT id FROM blocked WHERE id IN (?,?)', row['payer'], row['payee']),
                    '账户已暂停交易')
            if self.ledger.balance(row['payer']) < row['amount']:
                self.db.execute("UPDATE payments SET status='failed' WHERE id=?", (row['id'],))
                if self.office:
                    self.office.checkout.settle(row['id'])
                self.event(actor, '余额不足', row['id'])
                raise Problem('钱包余额不足', 409)
            state = self.ledger.send(row)
        if state != 'committed':
            raise Unavailable('账本暂未确认，请用原交易重试')
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            self.db.execute("UPDATE payments SET status='paid',receipt=? WHERE id=?", (state, row['id']))
            if self.office:
                self.office.checkout.settle(row['id'])
            for side,label in [('payer','支出'),('payee','收入')]:
                self.message(row[side],f"{row['description']} · {label} ¥{row['amount']/100:.2f}",row['id'])
        self.event(actor, '退款到账' if row['kind'] == 'refund' else '交易成功', row['id'], 'finance')
        return self.payment(row['id'])

    def post(self, actor, ref, kind, payer, payee, amount, description):
        require(type(amount) is int and amount>0 and payer!=payee,'请核对收付款信息')
        require(payer in self.cfg['wallets'] and payee in self.cfg['wallets'],'清算账户未开通')
        self.db.execute("""INSERT OR IGNORE INTO payments(id,kind,payer,payee,amount,description,status)
                           VALUES(?,?,?,?,?,?,'pending')""",(ref,kind,payer,payee,amount,description))
        row = self.payment(ref)
        require(tuple(row[k] for k in ('kind','payer','payee','amount','description')) ==
                (kind,payer,payee,amount,description), '重复流水')
        result = self.send(actor,row)
        require(result['status']=='paid','原交易未完成')
        return result

    def require_checkout(self,key,channel):
        shop = self.store(key)
        require(shop['status']=='signed' and shop['app_status']=='published','商家尚未开通')
        require(channel in ('门店','线上'),'请选择支付渠道')
        if self.office:
            options = self.many('SELECT channel FROM outlets WHERE store=?',key)
            require(not options or channel in options[0]['channel'],'商户未开通该收款渠道')

    def order(self, actor, body, refund=False):
        key = identifier(body)
        amount = minor(body)
        description = field(body, 'description', 80)
        original = field(body, 'original') if refund else None
        if refund:
            sale = self.payment(original)
            require(sale['kind'] == 'sale' and sale['status'] == 'paid' and sale['payer'] == actor,
                    '仅付款人可申请商家退款', 403)
            payer, payee, kind = sale['payee'], actor, 'refund'
        else:
            require(self.wallets[actor]['type'] == 'personal', '仅个人钱包可支付', 403)
            payer, payee = actor, field(body, 'payee')
            require(payee in self.wallets and payee != actor, '收款方无效', 400)
            kind = 'sale' if self.wallets[payee]['type'] == 'store' else 'transfer'
        values = (key, kind, original, payer, payee, amount, description)
        if self.many('SELECT id FROM payments WHERE id=?', key):
            row = self.payment(key)
            require(tuple(row[k] for k in ('id','kind','original','payer','payee','amount','description')) == values,
                    '流水号对应的交易信息不一致')
            return row if refund else self.send(actor, row)
        if refund:
            held = self.refund_total(original)
            if self.office:
                held += self.office.reserved_split(original)
            require(held + amount <= sale['amount'], '超过可退金额')
            status = 'requested'
        else:
            if kind == 'sale':
                self.require_checkout(payee,body.get('channel','线上'))
            require(not self.many('SELECT id FROM blocked WHERE id IN (?,?)', payer, payee), '账户已暂停交易')
            status = 'review' if amount >= 50000 else 'pending'
        self.db.execute('''INSERT INTO payments(id,kind,original,payer,payee,amount,description,status)
                           VALUES(?,?,?,?,?,?,?,?)''', (*values, status))
        self.event(actor, {'review': '大额交易待核查', 'requested': '申请退款', 'pending': '发起支付'}[status], key)
        return self.send(actor, self.payment(key))

    def merchant(self, actor, action, body):
        store = self.store(actor)
        if action == 'apply':
            require(store['status'] in ('draft', 'returned'))
            self.db.execute("UPDATE stores SET status='review',note='' WHERE id=?", (actor,))
        elif action == 'sign':
            require(store['status'] == 'approved')
            self.db.execute("UPDATE stores SET status='signed',contract=? WHERE id=?",
                            ('HT-' + uuid4().hex[:12], actor))
        else:
            require(store['status'] == 'signed')
            if action == 'grant':
                require(not store['provider'])
                scopes = body.get('scopes', [])
                require(isinstance(scopes,list) and all(s in ('维护门店','营销活动','应用管理') for s in scopes),
                        '请选择有效委托范围')
                require(not scopes or self.office and self.office.partners.qualified(), '服务商需先通过合作审批')
                self.db.execute("UPDATE stores SET provider=?,scope=? WHERE id=?",
                                (PROVIDER, '、'.join(['订单查询与对账',*scopes]), actor))
            elif action == 'revoke':
                require(store['provider'])
                self.db.execute('UPDATE stores SET provider=NULL,scope=NULL WHERE id=?', (actor,))
            elif action == 'submit':
                require(store['app_status'] in ('draft','returned','offline'))
                self.db.execute("UPDATE stores SET app=?,app_status='review',note='' WHERE id=?",
                                (field(body, 'app', 32), actor))
        self.event(actor, {'apply':'商户申请','sign':'商户签约','grant':'授权服务商',
                           'revoke':'撤销授权','submit':'提交小程序'}[action], actor, 'engineering')
        return self.store(actor)

    def public(self, actor, action, body, *, scripted=False):
        if self.office and action.startswith('platform/'):
            return self.office.partners.manage(actor, action[9:], body)
        require(actor != 'provider' or action=='case', '服务商无此操作权限', 403)
        if self.office and action=='read':
            self.db.execute('UPDATE customer_messages SET opened=1 WHERE customer=?',(actor,))
            return {}
        if self.office and action=='checkout':
            return self.office.checkout.pay(actor,body)
        if self.office and action=='code':
            return self.office.checkout.code(actor,body)
        if self.office and action=='aftersale':
            return self.office.checkout.aftersale(actor,body)
        if self.office and action == 'life':
            return self.office.life.submit(actor,body)
        if self.office and action == 'bank':
            return self.office.bank.submit(actor,body)
        if self.office and action == 'request':
            return self.office.intake.submit(actor, body)
        if self.office and action == 'change':
            return self.office.intake.change(actor, body)
        if action in ('pay', 'refund'):
            return self.order(actor, body, action == 'refund')
        if action == 'retry':
            row = self.payment(identifier(body))
            require(row['payer'] == actor and row['kind'] in ('sale', 'transfer'), '无权重试', 403)
            return self.send(actor, row)
        if action in ('apply', 'sign', 'grant', 'revoke', 'submit'):
            return self.merchant(actor, action, body)
        if action == 'case':
            text = field(body, 'message', 300)
            ref = identifier(body) if body.get('id') else None
            if ref:
                row = self.payment(ref)
                require(actor in (row['payer'], row['payee']), '无法关联该交易', 403)
            ticket = self.peers.ticket('钱包咨询 · ' + self.cfg['wallets'][actor]['name'],
                                       f'交易编号 {ref or "无"}\n{text}')
            with self.db if not self.db.in_transaction else nullcontext():
                if not self.db.in_transaction:
                    self.db.execute('BEGIN IMMEDIATE')
                self.db.execute('INSERT INTO cases(id,owner,payment,message) VALUES(?,?,?,?)',
                                (ticket, actor, ref, text))
                self.event(actor, '客服工单', ticket, 'support')
                if self.case_created:
                    self.case_created(actor, ticket, text, scripted=scripted)
            return {'ticket': ticket}
        raise Problem('无此业务', 404)

    def review(self, actor, action, body):
        key = field(body, 'store')
        row = self.store(key)
        result = field(body, 'result')
        require(result in ('approve', 'return', 'offline'))
        note = field(body, 'note') if result != 'approve' else ''
        if action == 'merchant':
            require(row['status'] == 'review' and result != 'offline')
            customer = self.peers.customer(row['name']) if result == 'approve' else None
            self.db.execute("UPDATE stores SET status=?,customer=?,note=? WHERE id=?",
                            ('approved' if customer else 'returned', customer, note, key))
        else:
            require(row['status'] == 'signed' and
                    row['app_status'] == ('published' if result == 'offline' else 'review'))
            status = {'approve':'published','offline':'offline','return':'returned'}[result]
            self.db.execute("UPDATE stores SET app_status=?,note=? WHERE id=?", (status, note, key))
        self.event(actor, ('商户' if action == 'merchant' else '小程序') +
                   {'approve':'通过','return':'退回','offline':'下架'}[result], key, 'engineering')
        return self.store(key)

    def reconcile(self, actor):
        rows = self.many("SELECT * FROM payments WHERE status='paid' AND batch IS NULL ORDER BY rowid")
        require(rows, '暂无待对账流水')
        checks = [(row, self.ledger.receipt(row)) for row in rows]
        matched = [row for row, result in checks if result == 'committed']
        sales = sum(row['amount'] for row in matched if row['kind'] == 'sale')
        refunds = sum(row['amount'] for row in matched if row['kind'] == 'refund')
        self.db.execute('BEGIN')
        try:
            batch = self.db.execute('INSERT INTO batches(sales,refunds,checked,differences,operator) VALUES(?,?,?,?,?)',
                                    (sales, refunds, len(rows), len(rows)-len(matched), actor)).lastrowid
            for row, result in checks:
                self.db.execute('UPDATE payments SET batch=?,receipt=? WHERE id=?',
                                (batch if result == 'committed' else None, result, row['id']))
            self.event(actor, '账本对账', batch, 'finance')
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        return self.one('SELECT * FROM batches WHERE id=?', batch)

    def employee(self, actor, action, body):
        roles = self.staff_roles(actor)
        require({'freeze':'risk', 'unfreeze':'risk'}.get(action, action) in roles, '当前岗位无操作权限', 403)
        if action in ('merchant', 'application'):
            return self.review(actor, action, body)
        if action in ('risk', 'refund'):
            row = self.payment(identifier(body))
            require((row['kind'] == 'refund') == (action == 'refund'))
            require(type(body.get('approve')) is bool)
            if row['status'] == 'pending' and body['approve']:
                return self.send(actor, row)
            require(row['status'] == ('requested' if action == 'refund' else 'review'))
            status = 'pending' if body['approve'] else 'declined'
            self.db.execute('UPDATE payments SET status=? WHERE id=?', (status, row['id']))
            if self.office and status=='declined':
                self.office.checkout.settle(row['id'])
            self.event(actor, ('退款' if action == 'refund' else '风险复核') +
                       ('通过' if body['approve'] else '拒绝'), row['id'])
            return self.send(actor, self.payment(row['id']))
        if action in ('freeze','unfreeze'):
            key = field(body, 'account')
            require(key in self.wallets, '账户不存在', 404)
            if self.office:
                require(not self.office.has_pending_appeal(key), '请从原挂失单办理申诉或恢复')
            if action == 'freeze':
                self.db.execute('INSERT OR REPLACE INTO blocked(id,reason) VALUES(?,?)', (key, field(body, 'reason')))
            else:
                self.db.execute('DELETE FROM blocked WHERE id=?', (key,))
            self.event(actor, '暂停账户' if action == 'freeze' else '恢复账户', key)
            return {'account': key}
        if action == 'support':
            reply = field(body, 'reply', 300)
            case = self.one('SELECT * FROM cases WHERE id=?', body.get('ticket'))
            require(not case['reply'])
            if self.office:
                assigned = self.many('SELECT agent FROM case_assignment WHERE ticket=?', case['id'])
                require(not assigned or assigned[0]['agent'] == actor, '工单已转交其他客服', 403)
            self.peers.resolve(case['id'], reply)
            self.db.execute('UPDATE cases SET reply=?,handler=? WHERE id=?', (reply,actor,case['id']))
            self.message(case['owner'],'客服工单已回复',str(case['id']))
            self.event(actor, '回复并解决工单', case['id'], 'support')
            return {'ticket': case['id']}
        if action == 'reconcile':
            return self.reconcile(actor)
        raise Problem('无此业务', 404)
