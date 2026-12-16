"""Fineract partner adapter. All wallet values use minor units, Fineract uses yuan."""

from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
import hashlib
import json

from integrations import basic, request, Unavailable
from intake import CARDS
from operations import field, identifier, minor, require

TERMS = dict(locale='en', dateFormat='yyyy-MM-dd')
CREDIT = {'花呗': 50000, '借呗': 200000, '小微经营贷款': 500000}
ACCOUNTS = {'CARD': '云城银行储蓄卡', 'INTL': '海湾银行境外卡', 'BANK': '网商银行'}


def today():
    return datetime.now(timezone.utc).date().isoformat()


def cents(amount):
    return int(Decimal(str(amount or 0)) * 100)


class Bank:
    def __init__(self, office):
        self.office, self.ops = office, office.ops
        self.db, self.one, self.many = office.db, office.one, office.many
        self.config = self.ops.cfg.get('bank')

    @staticmethod
    def directory():
        path = Path('/bank-state/initialization.json')
        if path.is_file():
            index = json.loads(path.read_text())
            if index.get('complete'):
                return index
        raise Unavailable('仿真银行正在初始化')

    def api(self, path, body=None, key=None):
        require(self.config, '仿真银行未配置', 503)
        headers = {
            'Authorization': basic(self.config['coreUsername'], self.config['corePassword']),
            'Fineract-Platform-TenantId': 'default',
        }
        if key:
            headers['Idempotency-Key'] = key
        return request(self.config['coreURL'] + path, body, headers=headers)

    def once(self, ref, step, path, body):
        known = self.many('SELECT result FROM bank_steps WHERE reference=? AND step=?', ref, step)
        if known:
            return known[0]['result']
        key = hashlib.sha256((ref + ':' + step).encode()).hexdigest()[:40]
        response = self.api(path, body, key)
        result = response['resourceId']
        self.db.execute('INSERT INTO bank_steps VALUES(?,?,?)', (ref, step, result))
        return result

    def account(self, actor, product):
        return self.directory()['accounts'][actor + '-' + product]['id']

    def savings(self, actor, product):
        data = self.api('/savingsaccounts/' + str(self.account(actor, product)))
        return cents(data['summary']['accountBalance'])

    def transact(self, ref, actor, product, action, amount):
        require(action in ('deposit', 'withdrawal') and product in ACCOUNTS)
        identifier = self.account(actor, product)
        return self.once(
            ref,
            action,
            f'/savingsaccounts/{identifier}/transactions?command={action}',
            dict(
                TERMS,
                transactionDate=today(),
                transactionAmount=f'{amount/100:.2f}',
                paymentTypeId=self.directory()['steps']['payment-type'],
            ),
        )

    def validate_cash(self, actor, tid, amount, direction):
        if (
            not self.config
            or self.ops.wallets[actor]['type'] != 'personal'
            or not self.many('SELECT 1 FROM customer_requests WHERE task=?', tid)
        ):
            return
        require(self.office.intake.active(actor, '仿真卡关联', CARDS[0]), '原绑卡已撤销，请退回申请')
        if direction == '充值':
            require(self.savings(actor, 'CARD') >= amount, '储蓄卡余额不足，请退回申请')

    def cash(self, row, before):
        # Only customer-originated cash requests use the linked debit card.
        actor = row['payee'] if row['kind'] == 'deposit' else row['payer']
        if not self.config or self.ops.wallets[actor]['type'] != 'personal':
            return
        if not self.many(
            '''SELECT 1 FROM postings p JOIN customer_requests r ON p.task=r.task
                             WHERE p.payment=?''',
            row['id'],
        ):
            return
        if before and row['kind'] == 'deposit':
            self.transact(row['id'], actor, 'CARD', 'withdrawal', row['amount'])
        if not before and row['kind'] == 'withdraw':
            self.transact(row['id'], actor, 'CARD', 'deposit', row['amount'])

    def loan(self, number):
        data = self.api(f'/loans/{number}?associations=repaymentSchedule')
        schedule = data.get('repaymentSchedule', {}).get('periods', [])
        return dict(
            id=number,
            status=data['status']['value'],
            balance=cents(data.get('summary', {}).get('totalOutstanding')),
            periods=[
                dict(
                    date='-'.join(str(v).zfill(2) for v in row['dueDate']),
                    amount=cents(row['totalOutstandingForPeriod']),
                )
                for row in schedule
                if row.get('period')
            ],
        )

    def view(self, actor):
        cards = []
        for product, label in ACCOUNTS.items():
            if product != 'BANK' and not self.office.intake.active(
                actor, '仿真卡关联', CARDS[product == 'INTL']
            ):
                continue
            cards.append(
                dict(
                    product=product,
                    label=label,
                    currency='USD' if product == 'INTL' else 'CNY',
                    balance=self.savings(actor, product),
                )
            )
        rows = self.many(
            '''SELECT id,action,amount,state,loan,task,created FROM bank_orders
                            WHERE customer=? ORDER BY rowid DESC''',
            actor,
        )
        available = CREDIT.copy()
        for row in rows:
            if row['task']:
                row['approval'] = self.one('SELECT status FROM tasks WHERE id=?', row['task'])['status']
            if row['action'] in CREDIT:
                if row['loan']:
                    row['detail'] = self.loan(row['loan'])
                    available[row['action']] -= row['detail']['balance']
                elif row.get('approval') != '已驳回':
                    available[row['action']] -= row['amount']
            if row['action'] == '境外卡消费':
                row['currency'] = 'USD'
                row['debit'] = (row['amount'] * 100 + 719) // 720
        return dict(cards=cards, orders=rows, available=available, statement=self.statement(actor))

    def statement(self, actor):
        paid = self.one(
            """SELECT COALESCE(SUM(amount),0) total FROM bank_orders
                           WHERE customer=? AND action='信用卡还款' AND state='已完成'""",
            actor,
        )['total']
        return 60000 - paid

    def originate(self, actor, ref, amount, months):
        # Reuse the Fineract product conventions in BankBundle. One zero-rate
        # demo product supports the three customer-facing credit scenarios.
        index = self.directory()
        values = dict(
            principal=amount / 100,
            numberOfRepayments=months,
            repaymentEvery=1,
            repaymentFrequencyType=2,
            interestRatePerPeriod=0,
            amortizationType=1,
            interestType=0,
            interestCalculationPeriodType=1,
            transactionProcessingStrategyCode='mifos-standard-strategy',
        )
        product = self.once(
            'demo-credit',
            'product',
            '/loanproducts',
            dict(
                values,
                name='Demo instalments',
                shortName='DEMO',
                currencyCode='CNY',
                digitsAfterDecimal=2,
                inMultiplesOf=0,
                interestRateFrequencyType=2,
                accountingRule=1,
                daysInYearType=1,
                daysInMonthType=1,
                isInterestRecalculationEnabled=False,
                locale='en',
            ),
        )
        day = today()
        loan = self.once(
            ref,
            'apply',
            '/loans',
            dict(
                values,
                **TERMS,
                clientId=index['customers'][actor],
                productId=product,
                loanType='individual',
                loanTermFrequency=months,
                loanTermFrequencyType=2,
                expectedDisbursementDate=day,
                submittedOnDate=day,
            ),
        )
        self.once(ref, 'approve', f'/loans/{loan}?command=approve', dict(TERMS, approvedOnDate=day))
        self.once(
            ref,
            'disburse',
            f'/loans/{loan}?command=disburse',
            dict(TERMS, actualDisbursementDate=day, transactionAmount=amount / 100),
        )
        return loan

    def submit(self, actor, body):
        require(self.ops.cfg['wallets'][actor]['type'] == 'personal', '仅限个人客户', 403)
        action = field(body, 'action')
        if action == '查询':
            return self.view(actor)
        ref = identifier(body)
        saved = self.many('SELECT * FROM bank_orders WHERE id=? AND customer=?', ref, actor)
        if action == '继续办理':
            require(saved, '未找到原始业务单')
            body = json.loads(saved[0]['payload'])
            action = body['action']
        payload = json.dumps(body, sort_keys=True)
        amount = minor(body)
        require(action in (*CREDIT, '还款', '转账到银行卡', '信用卡还款', '境外卡消费'), '请选择银行业务')
        if saved:
            require(saved[0]['payload'] == payload, '原申请信息不一致')
            if saved[0]['state'] == '已完成':
                return self.view(actor)
            if saved[0]['task']:
                require(
                    self.one('SELECT status FROM tasks WHERE id=?', saved[0]['task'])['status'] == '生效',
                    '请等待经营贷款审核',
                )
        else:
            require(not self.many('SELECT 1 FROM bank_orders WHERE id=?', ref), '重复编号')
            require(
                not self.many("SELECT 1 FROM bank_orders WHERE customer=? AND state='办理中'", actor),
                '请先处理上一笔未完成的银行业务',
            )
            task = None
            require(not self.many('SELECT 1 FROM blocked WHERE id=?', actor), '账户已暂停交易')
            if action == '信用卡还款':
                require(amount <= self.statement(actor), '超过信用卡本期应还金额')
            if action in CREDIT:
                require(
                    100 <= amount <= self.view(actor)['available'][action]
                    and body.get('months') in (3, 6, 12),
                    '请核对额度和期数，最低一元',
                )
                if action == '花呗':
                    self.ops.require_checkout(field(body, 'shop'), '线上')
            if action == '还款':
                loan = self.one(
                    'SELECT loan FROM bank_orders WHERE id=? AND customer=? AND loan IS NOT NULL',
                    field(body, 'original'),
                    actor,
                )['loan']
                require(amount <= self.loan(loan)['balance'], '超过剩余应还金额')
            if action == '转账到银行卡':
                require(
                    body.get('recipient')
                    in [k for k, w in self.ops.wallets.items() if w['type'] == 'personal'],
                    '请选择仿真收款账户',
                )
            if action == '境外卡消费':
                require(self.office.intake.active(actor, '仿真卡关联', CARDS[1]), '请先绑定仿真境外卡')
                self.ops.require_checkout(field(body, 'shop'), '门店')
                require((amount * 100 + 719) // 720 <= self.savings(actor, 'INTL'), '境外卡余额不足')
            require(not self.many('SELECT 1 FROM payments WHERE id=?', ref), '流水号已使用')
            if action in ('还款', '转账到银行卡', '信用卡还款'):
                require(self.ops.ledger.balance(actor) >= amount, '余额不足')
            with self.db:
                self.db.execute('BEGIN IMMEDIATE')
                if action == '小微经营贷款':
                    task = self.office.intake.file(
                        actor, 'credit', action, {'客户': actor, '金额': amount, '期数': str(body['months'])}
                    )
                self.db.execute(
                    '''INSERT INTO bank_orders(id,customer,action,payload,amount,state,task)
                                   VALUES(?,?,?,?,?,?,?)''',
                    (ref, actor, action, payload, amount, '待审核' if task else '办理中', task),
                )
            if task:
                return self.view(actor)
        require(not self.many('SELECT 1 FROM blocked WHERE id=?', actor), '账户已暂停交易')
        self.db.execute("UPDATE bank_orders SET state='办理中' WHERE id=?", (ref,))
        payer, payee = actor, 'clearing'
        if action in CREDIT or action == '境外卡消费':
            payer, payee = 'clearing', body['shop'] if action in ('花呗', '境外卡消费') else actor
            if action in CREDIT:
                number = self.originate(actor, ref, amount, body['months'])
                self.db.execute('UPDATE bank_orders SET loan=? WHERE id=?', (number, ref))
            else:
                self.transact(ref, actor, 'INTL', 'withdrawal', (amount * 100 + 719) // 720)
        self.ops.post(actor, ref, 'bank', payer, payee, amount, action)
        if action == '还款':
            number = self.one(
                'SELECT loan FROM bank_orders WHERE id=? AND customer=?', body['original'], actor
            )['loan']
            self.once(
                ref,
                'repay',
                f'/loans/{number}/transactions?command=repayment',
                dict(TERMS, transactionDate=today(), transactionAmount=amount / 100),
            )
        elif action == '转账到银行卡':
            self.transact(ref, body['recipient'], 'CARD', 'deposit', amount)
        self.db.execute("UPDATE bank_orders SET state='已完成' WHERE id=?", (ref,))
        return self.view(actor)
