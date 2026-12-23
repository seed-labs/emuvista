"""Partner-facing service orders and reversible entries on the payment ledger."""

import json

from operations import Problem, field, identifier, minor, require
from intake import CREDIT

# Values are synthetic quotes, in fen. Clients cannot set amounts on priced services.
CATALOG = {
    '日常缴费': [
        ('水费', '云城水务 · 本月水费', 2860),
        ('电费', '云城电力 · 本月电费', 6580),
        ('燃气费', '城市燃气 · 本月气费', 1920),
        ('话费充值', '测试手机 · 50 元话费', 5000),
    ],
    '本地生活': [('点餐', '湖畔茶铺 · 龙井双杯', 3200), ('到店预约', '湖畔茶铺 · 明日 15:00', 0)],
    '交通出行': [
        ('公交乘车', '云城公交 · 18 路', 200),
        ('停车缴费', '滨江停车场 · 两小时', 800),
        ('境外商户付款', '海湾咖啡 · USD 5.00 × 7.20', 3600),
    ],
    '市民服务': [
        ('政务预约', '市民中心 · 社保事项查询 · 明日 10:00', 0),
        ('挂号', '云城医院 · 仿真门诊 · 明日 09:00', 0),
    ],
    '蚂蚁保': [('投保', '出行保障 · 赔付上限 50 元', 500), ('投保', '生活保障 · 赔付上限 100 元', 800)],
    '芝麻信用': [('免押租借', '云城共享充电宝 · 免押 99 元', 0)],
}
PRODUCTS = ['余额宝', '蚂蚁财富 · 稳健组合']
BILLS = ('水费', '电费', '燃气费')
CANCEL = {'点餐', '到店预约', '政务预约', '挂号'}
ACTIONS = {
    '点餐': '待取餐',
    '到店预约': '已预约',
    '政务预约': '已预约',
    '挂号': '待缴费',
    '投保': '保障中',
    '免押租借': '使用中',
    '发红包': '待领取',
    'AA收款': '待付款',
    '申购': '持有中',
}
FOLLOW = {
    '取消订单': '已取消',
    '确认取餐': '已取餐',
    '门诊缴费': '已缴费',
    '退号': '已退号',
    '归还': '已履约',
    '领取红包': '已领取',
    '退回红包': '已退回',
    '支付AA': '已收款',
    '撤销AA': '已撤销',
    '理赔申请': '理赔中',
    '领取赔款': '已赔付',
    '赎回': '已赎回',
}


class Lifestyle:
    def __init__(self, office):
        self.office, self.ops = office, office.ops
        self.one, self.many, self.db = office.one, office.many, office.db

    def rows(self, actor):
        return self.many(
            '''SELECT s.id,s.actor,s.action,s.item,s.other,s.parent,s.amount,s.state,s.created,
                   t.status decision,p.id payment FROM service_orders s LEFT JOIN tasks t ON t.id=s.task
                   LEFT JOIN payments p ON p.id=s.id WHERE s.actor=? OR s.other=? ORDER BY s.rowid DESC''',
            actor,
            actor,
        )

    def preferences(self, actor):
        return self.many('SELECT category,item FROM preferences WHERE actor=?', actor)

    def has(self, actor, category, item):
        return bool(
            self.many(
                'SELECT 1 FROM preferences WHERE actor=? AND category=? AND item=?', actor, category, item
            )
        )

    def toggle(self, actor, body):
        category, item = field(body, 'category'), field(body, 'item')
        choices = {
            '收藏': [s['id'] for s in self.ops.catalog()],
            '关注': ['云城生活号'],
            '乘车码': ['云城公交'],
            '小荷包': [k for k, w in self.ops.wallets.items() if w['type'] == 'personal' and k != actor],
        }
        if self.has(actor, category, item):
            self.db.execute(
                'DELETE FROM preferences WHERE actor=? AND category=? AND item=?', (actor, category, item)
            )
        else:
            require(item in choices.get(category, []), '服务不可用')
            self.db.execute('INSERT INTO preferences VALUES(?,?,?)', (actor, category, item))
        self.ops.event(actor, category, item)
        return {'item': item}

    def snapshot(self, actor):
        rows = self.rows(actor)
        for row in rows:
            if row['action'] == '申购':
                row['income'] = self.income(row)
        preferences = self.preferences(actor)
        members = [r['item'] for r in preferences if r['category'] == '小荷包']
        pockets = [
            r['actor']
            for r in self.many("SELECT actor FROM preferences WHERE category='小荷包' AND item=?", actor)
        ]
        pockets.append(actor)
        shared = []
        for key in pockets:
            entries = self.many(
                """SELECT id,actor,action,item,amount,state,created FROM service_orders
                  WHERE action IN ('存入小荷包','小荷包支出') AND item=? ORDER BY rowid DESC""",
                key,
            )
            shared.append(dict(owner=key, entries=entries, balance=self.pocket(key)))
        return dict(
            catalog=CATALOG,
            products=PRODUCTS,
            orders=rows,
            preferences=preferences,
            members=members,
            shared=shared,
            energy=self.energy(actor),
            bills=self.paid(actor),
        )

    def pocket(self, key):
        return self.one(
            """SELECT COALESCE(SUM(CASE WHEN action='存入小荷包' AND state='已完成' THEN amount
                           WHEN action='小荷包支出' AND state!='失败' THEN -amount ELSE 0 END),0) total
                           FROM service_orders WHERE item=?""",
            key,
        )['total']

    def energy(self, actor):
        return self.one(
            """SELECT COALESCE(SUM(CASE action WHEN '领取能量' THEN 10 ELSE -10 END),0) total
                 FROM service_orders WHERE actor=? AND action IN ('领取能量','公益捐赠') AND state='已完成'""",
            actor,
        )['total']

    def paid(self, actor):
        return [
            r['action']
            for r in self.many(
                """SELECT action FROM service_orders WHERE actor=?
                  AND state!='失败' AND strftime('%Y-%m',created,'+8 hours')=strftime('%Y-%m','now','+8 hours')""",
                actor,
            )
        ]

    def income(self, row):
        # Synthetic settlement days, never a forecast or a real-world quote.
        days = self.one(
            """SELECT max(0,CAST(julianday(coalesce((SELECT created FROM service_orders
            WHERE parent=? AND action='赎回' AND state!='失败'),'now'))-julianday(?) AS INTEGER)) days""",
            row['id'],
            row['created'],
        )['days']
        return row['amount'] * days * (1 if row['item'] == PRODUCTS[0] else 2) // 10000

    def submit(self, actor, body):
        require(self.ops.cfg['wallets'][actor]['type'] == 'personal', '仅限个人账户', 403)
        if body.get('action') == '偏好':
            return self.toggle(actor, body)
        key = identifier(body)
        existing = self.many('SELECT * FROM service_orders WHERE id=?', key)
        payload = json.dumps(body, sort_keys=True)
        if existing:
            row = existing[0]
            require(
                row['actor'] == actor and (payload == row['payload'] or body.get('action') == '核实'),
                '流水号冲突',
            )
            if row['state'] == '处理中':
                return self.finish(row)
            return {'id': key, 'result': row['state']}
        require(not self.many('SELECT id FROM payments WHERE id=?', key), '交易编号已占用')
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            action = field(body, 'action')
            item, other, parent, amount, payer, payee, task = self.plan(actor, action, body)
            if payer:
                require(
                    not self.many('SELECT 1 FROM blocked WHERE id IN (?,?,?)', actor, payer, payee),
                    '账户已暂停交易',
                )
                require(self.ops.ledger.balance(payer) >= amount, '可用余额不足')
            self.db.execute(
                """INSERT INTO service_orders(id,actor,action,item,other,parent,amount,state,payer,payee,task,payload)
                    VALUES (?,?,?,?,?,?,?,'处理中',?,?,?,?)""",
                (key, actor, action, item, other, parent, amount, payer, payee, task, payload),
            )
        return self.finish(self.one('SELECT * FROM service_orders WHERE id=?', key))

    def plan(self, actor, action, body):
        if action in FOLLOW or action == '领取能量':
            return self.follow(actor, action, field(body, 'parent'))
        item = field(body, 'item')
        dest = 'clearing'
        if action in ('发红包', 'AA收款'):
            require(
                item != actor and item in self.ops.wallets and self.ops.wallets[item]['type'] == 'personal',
                '请选择好友',
            )
            return (
                item,
                item,
                None,
                minor(body),
                actor if action == '发红包' else None,
                dest if action == '发红包' else None,
                None,
            )
        if action in ('存入小荷包', '小荷包支出'):
            require(item == actor or self.has(item, '小荷包', actor), '非小荷包成员', 403)
            amount = minor(body)
            if action == '小荷包支出':
                require(self.pocket(item) >= amount, '小荷包余额不足')
                self.ops.require_checkout('tea', '门店')
                return item, 'tea', None, amount, 'clearing', 'tea', None
            return item, None, None, amount, actor, dest, None
        if action == '公益捐赠':
            require(item == '沙地植树' and self.energy(actor) >= 10, '可用能量不足')
            return item, None, None, 0, None, None, None
        if action == '申购':
            require(item in PRODUCTS, '请选择理财产品')
            amount = minor(body)
        else:
            price = next(
                (p for group in CATALOG.values() for a, i, p in group if (a, i) == (action, item)), None
            )
            require(price is not None, '请选择有效商品')
            amount = price
            if action in BILLS:
                require(action not in self.paid(actor), '本月已缴费')
            if action in ('点餐', '到店预约'):
                self.ops.require_checkout('tea', '线上')
                dest = 'tea'
            if action == '免押租借':
                require(self.office.intake.active(actor, '第三方授权', CREDIT), '请先通过芝麻信用授权')
            if action == '公交乘车':
                require(self.has(actor, '乘车码', '云城公交'), '请先开通乘车码')
            if action in ('挂号', '政务预约', '到店预约', '免押租借', '投保'):
                require(
                    not self.many(
                        """SELECT 1 FROM service_orders WHERE actor=? AND item=? AND
                    state IN ('处理中','待缴费','已缴费','已预约','使用中','保障中','理赔中')""",
                        actor,
                        item,
                    ),
                    '已有有效订单',
                )
        return (
            item,
            dest if dest != 'clearing' else None,
            None,
            amount,
            actor if amount else None,
            dest if amount else None,
            None,
        )

    def follow(self, actor, action, parent):
        row = self.one('SELECT * FROM service_orders WHERE id=?', parent)
        require(
            actor == (row['other'] if action in ('领取红包', '支付AA') else row['actor']), '无权操作', 403
        )
        require(
            not self.many("SELECT id FROM service_orders WHERE parent=? AND state='处理中'", parent),
            '请先核对未完成订单',
        )
        state, kind, item = row['state'], row['action'], row['item']
        amount, payer, payee, task, other = 0, None, None, None, None
        if action == '取消订单':
            require(kind in CANCEL and state in ('待取餐', '待缴费', '已预约'))
            if row['amount']:
                amount, payer, payee, other = row['amount'], row['payee'], actor, row['payee']
        elif action == '确认取餐':
            require(kind == '点餐' and state == '待取餐')
            other = 'tea'
        elif action == '门诊缴费':
            require(kind == '挂号' and state == '待缴费')
            amount, payer, payee = 1500, actor, 'clearing'
        elif action == '退号':
            require(kind == '挂号' and state == '已缴费')
            amount, payer, payee = 1500, 'clearing', actor
        elif action in ('领取红包', '退回红包'):
            require(kind == '发红包' and state == '待领取')
            amount, payer, payee = row['amount'], 'clearing', actor
        elif action in ('支付AA', '撤销AA'):
            require(kind == 'AA收款' and state == '待付款')
            if action == '支付AA':
                amount, payer, payee, other = row['amount'], actor, row['actor'], row['actor']
        elif action == '赎回':
            require(kind == '申购' and state == '持有中')
            amount, payer, payee = row['amount'] + self.income(row), 'clearing', actor
        elif action == '归还':
            require(kind == '免押租借' and state == '使用中')
        elif action == '理赔申请':
            require(kind == '投保' and state == '保障中')
            task = self.office.intake.file(
                actor, 'claim', '理赔申请', {'客户': actor, '保单': parent, '险种': item}
            )
        elif action == '领取赔款':
            require(kind == '理赔申请' and state == '已完成')
            require(
                self.one('SELECT status FROM tasks WHERE id=?', row['task'])['status'] == '生效',
                '理赔尚未通过',
            )
            amount, payer, payee = 5000 if '出行' in item else 10000, 'clearing', actor
        elif action == '领取能量':
            require(kind == '公交乘车' and state == '已完成')
            require(
                not self.many("SELECT 1 FROM service_orders WHERE parent=? AND state!='失败'", parent),
                '已领取能量',
            )
        else:
            raise Problem('未知操作')
        return item, other, parent, amount, payer, payee, task

    def finish(self, row):
        key, action = row['id'], row['action']
        if row['payer']:
            try:
                self.ops.post(
                    row['actor'],
                    key,
                    'service',
                    row['payer'],
                    row['payee'],
                    row['amount'],
                    action + ' · ' + row['item'],
                )
            except Problem:
                if self.many("SELECT 1 FROM payments WHERE id=? AND status='failed'", key):
                    self.db.execute("UPDATE service_orders SET state='失败' WHERE id=?", (key,))
                raise
        state = ACTIONS.get(action, '已完成')
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            if action in FOLLOW:
                self.db.execute(
                    'UPDATE service_orders SET state=? WHERE id=?', (FOLLOW[action], row['parent'])
                )
                if action == '领取赔款':
                    self.db.execute(
                        """UPDATE service_orders SET state='已赔付' WHERE id=(
                                    SELECT parent FROM service_orders WHERE id=?)""",
                        (row['parent'],),
                    )
            self.db.execute('UPDATE service_orders SET state=? WHERE id=?', (state, key))
            if row['other'] and action in ('发红包', 'AA收款'):
                self.ops.message(row['other'], action + ' · ' + state, key)
            if action in ('挂号', '到店预约', '政务预约'):
                self.ops.message(row['actor'], row['item'] + ' · ' + state, key, '仿真短信')
            self.ops.event(row['actor'], action, key)
        return {'id': key, 'result': state}
