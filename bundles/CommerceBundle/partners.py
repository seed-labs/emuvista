"""Store and delegated developer operations. The operator never chooses a customer id."""

from uuid import uuid4

from operations import Problem, field, minor, require
from workflows import CAPABILITIES

SCOPES = ['维护门店', '营销活动', '应用管理']
CHANNELS = ['门店与线上', '仅门店', '仅线上']


class Partners:
    def __init__(self, office):
        self.office, self.ops = office, office.ops
        self.db, self.one, self.many = office.db, office.one, office.many

    def qualified(self):
        return bool(self.many("SELECT 1 FROM tasks WHERE kind='cooperation' AND status='生效'"))

    def scope(self, actor, key, permission):
        store = self.ops.store(key)
        require(store['status'] == 'signed', '商户尚未签约')
        if key != actor:
            require(
                actor == 'provider'
                and store['provider']
                and permission in store['scope'].split('、')
                and self.qualified(),
                '无有效委托',
                403,
            )
        return store

    def snapshot(self, actor):
        if actor == 'provider':
            stores = self.many(
                "SELECT id,name,scope FROM stores WHERE status='signed' AND provider IS NOT NULL"
            )
        else:
            stores = self.many("SELECT id,name,scope FROM stores WHERE status='signed' AND id=?", actor)
        qualified = self.qualified()
        for row in stores:
            key = row['id']
            permissions = (
                SCOPES if actor == key else [p for p in SCOPES if qualified and p in row['scope'].split('、')]
            )
            row['permissions'] = permissions
            if '维护门店' in permissions:
                outlets = self.many('SELECT * FROM outlets WHERE store=?', key)
                row['outlet'] = (
                    outlets[0]
                    if outlets
                    else dict(branch=row['name'] + '总店', clerk='店长', channel=CHANNELS[0])
                )
            if '营销活动' in permissions:
                row['coupons'] = self.many(
                    '''SELECT t.id,t.title,t.status,c.discount FROM merchant_campaigns c
                           JOIN tasks t ON t.id=c.task WHERE c.store=? ORDER BY t.id DESC''',
                    key,
                )
            if '应用管理' in permissions:
                row['apps'] = self.many('SELECT * FROM applications_registry WHERE store=?', key)
                for app in row['apps']:
                    app['versions'] = self.many(
                        '''SELECT v.version,t.status,t.id,t.updated FROM app_versions v
                          JOIN tasks t ON t.id=v.task WHERE app=? ORDER BY v.task DESC''',
                        app['id'],
                    )
        return dict(
            merchants=stores,
            scopes=SCOPES,
            channels=CHANNELS,
            qualified=qualified,
            capabilities=CAPABILITIES,
            calls=self.many('SELECT * FROM api_calls WHERE operator=? ORDER BY id DESC LIMIT 30', actor),
            cooperation=(
                self.many("SELECT id,status FROM tasks WHERE kind='cooperation' ORDER BY id DESC LIMIT 1")
                if actor == 'provider'
                else []
            ),
        )

    def manage(self, actor, action, body):
        require(self.ops.cfg['wallets'][actor]['type'] in ('provider', 'store'), '需要商户或服务商身份', 403)
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            result = self.perform(actor, action, body)
            self.ops.event(actor, '商家平台 · ' + action, result['id'])
            return result

    def perform(self, actor, action, body):
        if action == 'join':
            require(actor == 'provider', '仅服务商可申请合作', 403)
            require(
                not self.many("SELECT 1 FROM tasks WHERE kind='cooperation' AND status IN ('生效','待审批')"),
                '请查看原合作申请',
            )
            return self.file(
                actor,
                'cooperation',
                '申请代运营合作',
                {'服务商': self.ops.cfg['wallets'][actor]['name'], '资质编号': 'SP-DEMO-001'},
            )
        key = field(body, 'store')
        shop = self.scope(actor, key, {'outlet': '维护门店', 'coupon': '营销活动'}.get(action, '应用管理'))
        if action == 'outlet':
            channel = field(body, 'channel')
            require(channel in CHANNELS, '请核对收款渠道')
            self.db.execute(
                'INSERT OR REPLACE INTO outlets VALUES(?,?,?,?)',
                (key, field(body, 'branch', 32), field(body, 'clerk', 20), channel),
            )
            return {'id': key}
        if action == 'coupon':
            discount = minor(body)
            title = field(body, 'title', 32)
            result = self.file(
                actor,
                'campaign',
                title,
                {
                    '类型': '优惠券',
                    '发放总量': body.get('quantity'),
                    '活动规则': f"{shop['name']} · 单笔满 {discount/100+0.01:.2f} 元减 {discount/100:.2f} 元",
                },
            )
            self.db.execute('INSERT INTO merchant_campaigns VALUES(?,?,?)', (result['id'], key, discount))
            return result
        if action == 'register':
            category, name = field(body, 'category'), field(body, 'name', 32)
            require(category in ('小程序', '第三方应用'), '请选择应用类型')
            require(
                not self.many('SELECT 1 FROM applications_registry WHERE store=? AND name=?', key, name),
                '应用已存在',
            )
            ref = 'APP-' + uuid4().hex[:12]
            self.db.execute(
                'INSERT INTO applications_registry(id,store,developer,category,name) VALUES(?,?,?,?,?)',
                (ref, key, actor, category, name),
            )
            return {'id': ref}
        app = self.one('SELECT * FROM applications_registry WHERE id=? AND store=?', field(body, 'app'), key)
        ref = app['id']
        if action == 'capability':
            capability = field(body, 'capability')
            require(capability in CAPABILITIES, '不支持该能力')
            self.db.execute(
                'UPDATE applications_registry SET capability=?,trial=NULL WHERE id=?', (capability, ref)
            )
            return {'id': ref}
        require(app['capability'], '请先选择需要申请的能力')
        if action == 'trial':
            method, payload = self.trial(key, app['capability'])
            trial = self.db.execute(
                'INSERT INTO api_calls(operator,method,result) VALUES(?,?,200)', (actor, method + ' · ' + ref)
            ).lastrowid
            self.db.execute('UPDATE applications_registry SET trial=? WHERE id=?', (trial, ref))
            return {'id': trial, 'result': payload}
        if action == 'submit':
            require(app['trial'], '请先完成接口试用')
            version = field(body, 'version', 20)
            for row in self.many(
                'SELECT version,status FROM app_versions JOIN tasks ON task=id WHERE app=?', ref
            ):
                require(
                    row['version'] != version and row['status'] not in ('待审核', '已核准'),
                    '请更换版本号或等待上一版审核',
                )
            result = self.file(
                actor,
                'app_release',
                app['name'],
                {
                    '门店': key,
                    '开发者': actor,
                    '应用编号': ref,
                    '类型': app['category'],
                    '版本': version,
                    '申请能力': app['capability'],
                },
            )
            self.db.execute('INSERT INTO app_versions VALUES(?,?,?)', (result['id'], ref, version))
            return result
        raise Problem('无此平台操作', 404)

    def file(self, actor, kind, title, details):
        return {'id': self.office.intake.file(actor, kind, title, details)}

    def trial(self, key, capability):
        if capability == '门店目录':
            return 'GET /stores', self.ops.catalog()
        if capability == '订单查询':
            return 'GET /orders', self.many(
                """SELECT id,amount,status FROM payments
                WHERE kind='sale' AND payee=? ORDER BY rowid DESC LIMIT 5""",
                key,
            )
        return 'GET /campaigns', self.many(
            """SELECT t.id,title FROM merchant_campaigns c JOIN tasks t ON t.id=c.task
            WHERE c.store=? AND status='已发布'""",
            key,
        )

    def review(self, tid, step, values):
        app = self.one(
            '''SELECT a.* FROM applications_registry a JOIN app_versions v ON v.app=a.id
                          WHERE v.task=?''',
            tid,
        )
        if step in ('发布', '通过'):
            self.scope(values['开发者'], app['store'], '应用管理')
        if step not in ('发布', '下架'):
            return
        mini = app['category'] == '小程序'
        if step == '发布':
            for prev in self.many(
                """SELECT t.id FROM tasks t JOIN app_versions v ON t.id=v.task
                     JOIN applications_registry a ON a.id=v.app WHERE t.status='已发布' AND
                     (a.id=? OR (? AND a.store=? AND a.category='小程序'))""",
                app['id'],
                mini,
                app['store'],
            ):
                self.db.execute("UPDATE tasks SET status='已替换' WHERE id=?", (prev['id'],))
                self.office.log(prev['id'], 'system', '已替换', str(tid))
        if mini:
            current = self.ops.store(app['store'])
            require(current['app_status'] != 'review', '该门店有其他在审应用')
            if step == '发布' or current['app'] == app['name']:
                self.db.execute(
                    'UPDATE stores SET app=?,app_status=? WHERE id=?',
                    (app['name'], 'published' if step == '发布' else 'offline', app['store']),
                )
