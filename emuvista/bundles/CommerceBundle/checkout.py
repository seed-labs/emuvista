"""Cashier, customer-confirmed payment codes and campaign redemptions."""

import json
import secrets
from uuid import uuid4

from operations import field, identifier, minor, require

METHODS = {'线上支付': '线上', '扫码付款': '门店', '碰一下': '门店', 'AI 付': '线上', '出示付款码': '门店'}


class Checkout:
    def __init__(self, office):
        self.office, self.ops = office, office.ops
        self.db, self.one, self.many = office.db, office.one, office.many

    def awards(self, actor):
        rows = self.many(
            """SELECT a.id,a.status,a.details,c.title,c.details campaign,c.status active,
            m.store,m.discount FROM tasks a JOIN tasks c ON c.id=json_extract(a.details,'$.活动')
            LEFT JOIN merchant_campaigns m ON m.task=c.id
            WHERE a.kind='award' AND json_extract(a.details,'$.客户')=? ORDER BY a.id DESC""",
            actor,
        )
        for item in rows:
            item['type'] = json.loads(item.pop('campaign'))['类型']
            detail = json.loads(item.pop('details'))
            item.update(quantity=detail['份数'], campaignId=str(detail['活动']))
        return rows

    def snapshot(self, actor, personal):
        result = dict(
            codes=self.many(
                """SELECT code,shop,amount,expires,status,sale FROM payment_codes
                     WHERE (customer=? OR shop=?) AND expires>CURRENT_TIMESTAMP
                     AND status IN ('待使用','待确认') ORDER BY rowid DESC""",
                actor,
                actor,
            )
        )
        result['terms'] = self.many(
            'SELECT sale,gross,discount,method FROM sale_terms WHERE customer=? OR shop=?', actor, actor
        )
        if personal:
            awards = self.awards(actor)
            points = self.many(
                """SELECT s.id,s.created,s.description,
                (s.amount-COALESCE((SELECT SUM(amount) FROM payments WHERE kind='refund'
                 AND status='paid' AND original=s.id),0))/100 points FROM payments s
                WHERE s.payer=? AND s.kind='sale' AND s.status='paid' ORDER BY s.rowid DESC""",
                actor,
            )
            total = sum(p['points'] for p in points) + sum(
                a['quantity'] for a in awards if a['type'] == '积分' and a['status'] == '已发放'
            )
            result.update(awards=awards, points=points, total=total)
        return result

    def code(self, actor, body):
        action = field(body, 'operation')
        if action == '出码':
            require(self.ops.wallets[actor]['type'] == 'personal', '仅限个人账户', 403)
            require(
                not self.many(
                    "SELECT 1 FROM payment_codes WHERE customer=? AND status='待确认' AND expires>CURRENT_TIMESTAMP",
                    actor,
                ),
                '请先处理待确认交易',
            )
            self.db.execute(
                "UPDATE payment_codes SET status='已作废' WHERE customer=? AND status='待使用'", (actor,)
            )
            code = secrets.token_hex(6)
            self.db.execute(
                """INSERT INTO payment_codes(code,customer,expires,status)
                      VALUES(?,?,datetime('now','+5 minutes'),'待使用')""",
                (code, actor),
            )
            return {'code': code}
        code = field(body, 'code')
        row = self.one("SELECT * FROM payment_codes WHERE code=? AND expires>CURRENT_TIMESTAMP", code)
        if action == '收款':
            self.ops.require_checkout(actor, '门店')
            require(row['status'] == '待使用', '付款码不可重复使用')
            self.db.execute(
                """UPDATE payment_codes SET shop=?,amount=?,sale=?,status='待确认' WHERE code=?""",
                (actor, minor(body), str(uuid4()), code),
            )
            self.ops.message(row['customer'], '门店发起收款 · 请确认', self.ops.wallets[actor]['name'])
            return {'code': code}
        require(actor == row['customer'] and row['status'] == '待确认', '请核对付款码', 403)
        if action == '拒绝':
            require(not self.many('SELECT 1 FROM payments WHERE id=?', row['sale']), '交易已发起')
            self.db.execute("UPDATE payment_codes SET status='已拒绝' WHERE code=?", (code,))
            return {'code': code}
        require(action == '付款', '未知操作')
        result = self.pay(
            actor,
            dict(
                id=row['sale'],
                amount=row['amount'],
                description='门店付款码',
                payee=row['shop'],
                method='出示付款码',
            ),
        )
        self.db.execute("UPDATE payment_codes SET status='已确认' WHERE code=?", (code,))
        return result

    def pay(self, actor, body):
        ref = identifier(body)
        store = field(body, 'payee')
        require(self.ops.wallets[actor]['type'] == 'personal', '仅限个人用户', 403)
        method = field(body, 'method')
        require(method in METHODS, '支付方式无效')
        gross = minor(body)
        award = body.get('award')
        description = field(body, 'description', 80)
        prior = self.many('SELECT * FROM sale_terms WHERE sale=?', ref)
        if prior:
            r = prior[0]
            require(
                (actor, store, gross, award, method)
                == (r['customer'], r['shop'], r['gross'], r['award'], r['method']),
                '交易信息不一致',
            )
            return self.ops.send(actor, self.ops.payment(ref))
        self.ops.require_checkout(store, METHODS[method])
        require(not self.many('SELECT 1 FROM blocked WHERE id IN (?,?)', actor, store), '账户已暂停交易')
        require(not self.many('SELECT 1 FROM payments WHERE id=?', ref), '重复流水')
        discount = 0
        if award is not None:
            coupon = next(
                (
                    a
                    for a in self.awards(actor)
                    if a['id'] == award
                    and a['status'] == '已发放'
                    and a['active'] == '已发布'
                    and a['store'] == store
                    and a['discount']
                ),
                None,
            )
            require(coupon, '该优惠券不可用')
            discount = coupon['discount']
            require(gross > discount, '未达到优惠条件')
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            if award:
                self.db.execute("UPDATE tasks SET status='使用中' WHERE id=?", (award,))
                self.office.log(award, actor, '预留优惠券', ref)
            status = 'review' if gross - discount >= 50000 else 'pending'
            self.db.execute(
                """INSERT INTO payments(id,kind,payer,payee,amount,description,status)
                               VALUES(?,'sale',?,?,?,?,?)""",
                (ref, actor, store, gross - discount, description, status),
            )
            self.db.execute(
                'INSERT INTO sale_terms VALUES(?,?,?,?,?,?,?)',
                (ref, method, gross, discount, award, actor, store),
            )
            self.ops.event(actor, '大额交易待核查' if status == 'review' else '发起支付', ref)
        return self.ops.send(actor, self.ops.payment(ref))

    def settle(self, ref):
        row = self.ops.payment(ref)
        if row['kind'] not in ('sale', 'refund'):
            return
        sale = row['original'] or ref
        terms = self.many('SELECT award FROM sale_terms WHERE sale=? AND award IS NOT NULL', sale)
        if not terms:
            return
        state = '已使用' if row['status'] == 'paid' else '已发放'
        if row['kind'] == 'refund':
            total = self.one(
                "SELECT sum(amount) n FROM payments WHERE original=? AND status='paid' AND kind='refund'",
                sale,
            )['n']
            if total != self.ops.payment(sale)['amount']:
                return
            state = '已发放'
        tid = terms[0]['award']
        if self.db.execute(
            "UPDATE tasks SET status=?,updated=CURRENT_TIMESTAMP WHERE id=? AND status IN ('使用中','已使用')",
            (state, tid),
        ).rowcount:
            self.office.log(tid, 'system', state, ref)

    def aftersale(self, actor, body):
        ref = identifier(body)
        row = self.ops.payment(ref)
        require(
            row['kind'] == 'refund' and row['payer'] == actor and row['status'] == 'requested', '无待办退款'
        )
        require(type(body.get('approve')) is bool, '请确认退款决定')
        status = 'pending' if body['approve'] else 'declined'
        self.db.execute('UPDATE payments SET status=? WHERE id=?', (status, ref))
        self.ops.event(actor, '商家处理售后', ref)
        return self.ops.send(actor, self.ops.payment(ref))
