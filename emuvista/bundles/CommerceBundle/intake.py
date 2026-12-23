"""Translate a customer's choices into the existing office forms."""

import json
from uuid import uuid4

from operations import Problem, field, identifier, minor, require
from workflows import FORMS


CARDS = ['云城银行 · 储蓄卡 1024', '海湾银行 · 境外卡 2026']
MANDATES = ['云城水务（仿真）', '云城公交（仿真）']
CREDIT = '芝麻信用（仿真）'


class Intake:
    def __init__(self, office):
        self.office = office
        self.ops = office.ops
        self.db, self.one, self.many = office.db, office.one, office.many

    def rows(self, actor):
        rows = self.many(
            '''SELECT t.id,t.kind,t.title,t.details,t.status,t.updated,p.payment
            FROM tasks t JOIN customer_requests c ON t.id=c.task LEFT JOIN postings p ON t.id=p.task
            WHERE c.customer=? ORDER BY t.id DESC''',
            actor,
        )
        for row in rows:
            row['details'] = json.loads(row['details'])
        return rows

    def products(self, kind):
        return [
            dict(id=str(row['id']), title=row['title'], details=json.loads(row['details']))
            for row in self.office.published(kind)
        ]

    def snapshot(self, actor):
        result = dict(requests=self.rows(actor))
        if self.ops.cfg['wallets'][actor]['type'] == 'personal':
            result.update(
                cards=CARDS,
                mandates=MANDATES,
                credit=CREDIT,
                services=self.products('catalog'),
                offers=self.products('campaign'),
                articles=[r for r in self.products('article') if r['details']['栏目'] == '生活号'],
            )
        return result

    def submit(self, actor, body):
        key = identifier(body)
        payload = json.dumps(body, sort_keys=True)
        previous = self.many('SELECT * FROM customer_requests WHERE request_id=?', key)
        if previous:
            require(previous[0]['customer'] == actor and previous[0]['payload'] == payload, '申请编号重复')
            return {'id': previous[0]['task']}
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            kind, title, details = self.form(actor, body)
            tid = self.file(actor, kind, title, details)
            self.db.execute('INSERT INTO customer_requests VALUES (?,?,?,?)', (tid, actor, key, payload))
            self.ops.event(actor, title, tid)
        return {'id': tid}

    def file(self, actor, kind, title, details):
        role = FORMS[kind].role
        handler = next((k for k in self.office.directory() if role in self.office.roles(k)), None)
        require(handler, '当前没有在岗经办人', 503)
        task = dict(
            kind=kind,
            title=self.ops.cfg['wallets'][actor]['name'] + ' · ' + title,
            details=details,
            assignee=handler,
        )
        tid = self.office.create(handler, task, {role}, source=actor)
        return tid

    def form(self, actor, body):
        kind = field(body, 'kind')
        personal = self.ops.cfg['wallets'][actor]['type'] == 'personal'
        if kind == 'appeal':
            require(not self.many('SELECT id FROM blocked WHERE id=?', actor), '账户已暂停')
            return kind, '申请挂失', {'账户': actor, '事由': '本人提交仿真账户挂失'}
        if kind == 'fee':
            sale = self.ops.payment(field(body, 'original'))
            require(
                not personal
                and sale['kind'] == 'sale'
                and sale['payee'] == actor
                and sale['status'] == 'paid',
                '只能结算本店的收款记录',
                403,
            )
            require(
                not self.many(
                    """SELECT id FROM tasks WHERE kind='fee' AND status NOT IN ('失败','已退回')
                    AND json_extract(details,'$.原交易')=?""",
                    sale['id'],
                ),
                '请查看已有结算单',
            )
            return (
                kind,
                '服务费结算与开票',
                {
                    '原交易': sale['id'],
                    '发票抬头': self.ops.wallets[actor]['name'],
                    '金额': max(1, (sale['amount'] * 6 + 500) // 1000),
                },
            )
        if kind in ('split', 'invoice'):
            sale = self.ops.payment(field(body, 'original'))
            require(sale['kind'] == 'sale' and sale['status'] == 'paid', '请选择有效的消费记录')
            require(sale['payer' if personal else 'payee'] == actor, '无权办理', 403)
            values = {'原交易': sale['id'], '金额': minor(body)}
            if kind == 'invoice':
                require(personal, '请选择个人消费账单', 403)
                values['发票抬头'] = self.ops.wallets[actor]['name']
                return kind, '电子发票', values
            require(not personal, '仅限收款商户分账', 403)
            values['收款方'] = field(body, 'recipient')
            return kind, '申请分账', values
        if kind == 'cash':
            direction = field(body, 'direction')
            if personal:
                require(self.active(actor, '仿真卡关联', CARDS[0]), '请先绑定境内储蓄卡并等待生效')
            else:
                require(
                    direction == '提现' and self.ops.store(actor)['status'] == 'signed', '仅签约商户可提现'
                )
            return kind, direction, {'账户': actor, '方向': direction, '金额': minor(body)}
        require(personal, '仅限个人用户', 403)
        if kind == 'account':
            category, institution = field(body, 'category'), field(body, 'institution')
            providers = {
                CREDIT,
                *(r['details']['机构'] for r in self.products('catalog')),
                *(r['app'] for r in self.ops.catalog()),
            }
            require(
                institution
                in {'仿真卡关联': CARDS, '扣款协议': MANDATES, '第三方授权': providers}.get(category, []),
                '该机构不支持此授权',
            )
            require(
                not any(
                    row['kind'] == kind
                    and row['status'] in ('待审批', '生效')
                    and row['details']['类型'] == category
                    and row['details']['机构'] == institution
                    for row in self.rows(actor)
                ),
                '已有相同授权或申请',
            )
            return (
                kind,
                category,
                {'客户': actor, '类型': category, '机构': institution, '业务编号': 'A-' + uuid4().hex[:14]},
            )
        if kind == 'external':
            product = self.product('catalog', body)
            auth = self.active(actor, '第三方授权', product['details']['机构'])
            require(auth, '请先申请机构授权并等待生效')
            return (
                kind,
                product['title'],
                {
                    '客户': actor,
                    '服务': product['id'],
                    '授权单号': auth['业务编号'],
                    '办理事项': product['title'],
                },
            )
        if kind == 'award':
            product = self.product('campaign', body)
            require(
                not any(
                    r['kind'] == 'award' and r['details']['活动'] == product['id'] for r in self.rows(actor)
                ),
                '已参与此活动',
            )
            return kind, product['title'], {'客户': actor, '活动': product['id'], '份数': 1}
        raise Problem('不支持该申请', 400)

    def product(self, kind, body):
        key = field(body, 'product')
        product = next((row for row in self.products(kind) if row['id'] == key), None)
        require(product, '该项目已下架')
        return product

    def active(self, actor, category, institution):
        return next(
            (
                d
                for _, d in self.office.records('account', '生效')
                if d['客户'] == actor and d['类型'] == category and d['机构'] == institution
            ),
            None,
        )

    def change(self, actor, body):
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            row = self.one(
                '''SELECT t.id,t.status,t.kind,t.assignee FROM tasks t
                JOIN customer_requests c ON c.task=t.id WHERE c.customer=? AND t.id=?''',
                actor,
                body.get('task'),
            )
            target = {
                ('account', '生效'): ('撤销', '已撤销'),
                ('account', '待审批'): ('撤回', '已撤销'),
                ('appeal', '已挂失'): ('申请恢复', '申诉中'),
            }.get((row['kind'], row['status']))
            require(target, '当前状态不可操作')
            label, status = target
            self.db.execute(
                'UPDATE tasks SET status=?,updated=CURRENT_TIMESTAMP WHERE id=?', (status, row['id'])
            )
            self.office.log(row['id'], actor, label, '客户自助办理')
            if row['assignee'] in self.office.directory():
                self.office.mail('system', row['assignee'], '客户' + label, f"请查看业务单 #{row['id']}")
            self.ops.event(actor, label, row['id'])
        return {'id': row['id']}
