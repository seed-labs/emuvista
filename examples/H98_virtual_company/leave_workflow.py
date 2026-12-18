"""Run from the office workstation against the demo's Frappe site."""

from datetime import date, datetime, timedelta, timezone
import sys
from http.cookiejar import CookieJar
import json
import socket
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import HTTPCookieProcessor, Request, build_opener
import re

ERP = 'http://erp.alipay.com'
EMPLOYEE_PASSWORDS = {}


class Employee:
    def __init__(self, email):
        self.browser = build_opener(HTTPCookieProcessor(CookieJar()))
        self.headers = {'Content-Type': 'application/json', 'Accept': 'application/json'}
        self.request('/api/method/login', {'usr': email, 'pwd': EMPLOYEE_PASSWORDS[email]})
        with self.browser.open(ERP + '/app', timeout=20) as response:
            page = response.read().decode()
        token = re.search(r'frappe\.csrf_token\s*=\s*["\']([^"\']+)', page)
        if token:
            self.headers['X-Frappe-CSRF-Token'] = token[1]

    def request(self, path, payload=None):
        data = json.dumps(payload).encode() if payload is not None else None
        try:
            with self.browser.open(
                Request(ERP + path, data=data, headers=self.headers), timeout=20
            ) as response:
                return json.load(response)
        except HTTPError as error:
            details = json.load(error)
            messages = details.get('_server_messages', details.get('exc_type', ''))
            raise RuntimeError(f'{path} returned {error.code}: {messages}') from None


def main():
    if socket.gethostbyname('erp.alipay.com') != '10.164.20.60':
        raise SystemExit('Run this test only inside the H98 office network')
    employee = Employee('bob@company.com')
    approver = Employee('alice@company.com')
    workday = date.today() + timedelta(days=1)
    while workday.weekday() >= 5:
        workday += timedelta(days=1)
    if workday.year > date.today().year:
        workday = date.today()
        while workday.weekday() >= 5:
            workday -= timedelta(days=1)
    route = '/api/resource/Leave%20Application'
    draft = employee.request(
        route,
        {
            'employee': 'EMP0002',
            'company': employee.request('/api/resource/Employee/EMP0002')['data']['company'],
            'leave_type': 'Annual Leave',
            'from_date': workday.isoformat(),
            'to_date': workday.isoformat(),
            'status': 'Open',
            'leave_approver': 'alice@company.com',
            'description': '申请年假',
        },
    )['data']
    assert draft['status'] == 'Open' and draft['docstatus'] == 0
    path = route + '/' + quote(draft['name'], safe='')
    application = approver.request(path)['data']
    application['status'] = 'Approved'
    approval = approver.request('/api/method/frappe.client.submit', {'doc': application})['message']
    assert approval['docstatus'] == 1
    recorded = employee.request(path)['data']
    assert recorded['status'] == 'Approved'
    assert recorded['employee'] == 'EMP0002' and float(recorded['total_leave_days']) == 1
    print(f'PASS: Bob filed {recorded["name"]}, Alice approved it, Bob verified the one-day approval.')


def enterprise():
    """Execute the procurement, sales, expense and salary examples through ERPNext."""
    from calendar import monthrange
    from urllib.parse import urlencode

    alice = Employee('alice@company.com')
    bob = Employee('bob@company.com')
    carol = Employee('carol@company.com')
    company = carol.request('/api/resource/Employee/EMP0003')['data']['company']
    day = (datetime.now(timezone(timedelta(hours=8)))).date().isoformat()
    cost = 'Main - ANT'
    warehouse = 'Stores - ANT'
    item = 'COMPANY-LAPTOP'

    def read(user, kind, name):
        return user.request('/api/resource/' + quote(kind) + '/' + quote(name, safe=''))['data']

    def query(user, kind, fields, filters):
        return user.request(
            '/api/resource/'
            + quote(kind)
            + '?'
            + urlencode({'fields': json.dumps(fields), 'filters': json.dumps(filters)})
        )['data']

    supplier = query(alice, 'Supplier', ['name'], {'supplier_name': '云栖办公设备'})[0]['name']
    customer = query(alice, 'Customer', ['name'], {'customer_name': '湖畔茶铺'})[0]['name']

    def create(user, kind, **fields):
        return user.request('/api/resource/' + quote(kind), fields)['data']

    def submit(user, doc):
        result = user.request('/api/method/frappe.client.submit', {'doc': doc})['message']
        print('Submitted', result['doctype'], result['name'], result.get('status', ''), flush=True)
        assert result['docstatus'] == 1
        return result

    def stock():
        rows = query(alice, 'Bin', ['actual_qty'], dict(item_code=item, warehouse=warehouse))
        return rows[0]['actual_qty'] if rows else 0

    def settle(doc):
        pay = carol.request(
            '/api/method/erpnext.accounts.doctype.payment_entry.payment_entry.get_payment_entry',
            dict(dt=doc['doctype'], dn=doc['name'], bank_account='Cash - ANT'),
        )['message']
        pay.update(reference_no='PAY-' + doc['name'], reference_date=day, posting_date=day)
        row = carol.request('/api/resource/Payment%20Entry', pay)['data']
        submit(carol, row)
        assert read(carol, doc['doctype'], doc['name'])['outstanding_amount'] == 0

    def reimburse(claim):
        amount = claim['total_sanctioned_amount']
        submit(
            carol,
            create(
                carol,
                'Journal Entry',
                company=company,
                voucher_type='Cash Entry',
                posting_date=day,
                accounts=[
                    dict(
                        account=claim['payable_account'],
                        party_type='Employee',
                        party=claim['employee'],
                        debit_in_account_currency=amount,
                        reference_type='Expense Claim',
                        reference_name=claim['name'],
                        cost_center=cost,
                    ),
                    dict(account='Cash - ANT', credit_in_account_currency=amount, cost_center=cost),
                ],
            ),
        )
        result = read(carol, 'Expense Claim', claim['name'])
        print(result['status'], result['total_amount_reimbursed'])
        assert result['total_amount_reimbursed'] == amount

    before = stock()
    base = dict(company=company, transaction_date=day, currency='CNY', conversion_rate=1)

    def line(qty, **kwargs):
        return dict(item_code=item, qty=qty, rate=800, warehouse=warehouse, cost_center=cost, **kwargs)

    purchase = submit(
        alice,
        create(
            alice,
            'Purchase Order',
            supplier=supplier,
            schedule_date=day,
            **base,
            items=[line(2, schedule_date=day)],
        ),
    )
    receipt = submit(
        alice,
        create(
            alice,
            'Purchase Receipt',
            supplier=supplier,
            company=company,
            posting_date=day,
            items=[
                line(2, purchase_order=purchase['name'], purchase_order_item=purchase['items'][0]['name'])
            ],
        ),
    )
    assert stock() == before + 2
    bill = submit(
        carol,
        create(
            carol,
            'Purchase Invoice',
            supplier=supplier,
            company=company,
            posting_date=day,
            due_date=(date.fromisoformat(day) + timedelta(days=15)).isoformat(),
            items=[
                line(
                    2,
                    purchase_order=purchase['name'],
                    po_detail=purchase['items'][0]['name'],
                    purchase_receipt=receipt['name'],
                    pr_detail=receipt['items'][0]['name'],
                )
            ],
        ),
    )
    settle(bill)
    sale = submit(
        alice,
        create(
            alice,
            'Sales Order',
            customer=customer,
            delivery_date=day,
            **base,
            items=[line(1, delivery_date=day)],
        ),
    )
    delivery = submit(
        alice,
        create(
            alice,
            'Delivery Note',
            company=company,
            customer=customer,
            posting_date=day,
            items=[line(1, against_sales_order=sale['name'], so_detail=sale['items'][0]['name'])],
        ),
    )
    assert stock() == before + 1
    invoice = submit(
        carol,
        create(
            carol,
            'Sales Invoice',
            company=company,
            customer=customer,
            posting_date=day,
            due_date=(date.fromisoformat(day) + timedelta(days=15)).isoformat(),
            items=[
                line(
                    1,
                    sales_order=sale['name'],
                    so_detail=sale['items'][0]['name'],
                    delivery_note=delivery['name'],
                    dn_detail=delivery['items'][0]['name'],
                )
            ],
        ),
    )
    settle(invoice)
    print('PASS: purchase, inventory, sale, invoices and both payments')

    claim = create(
        bob,
        'Expense Claim',
        employee='EMP0002',
        company=company,
        expense_approver='alice@company.com',
        posting_date=day,
        cost_center=cost,
        approval_status='Draft',
        expenses=[
            dict(
                expense_date=day,
                expense_type='Travel',
                amount=100,
                cost_center=cost,
                description='跨园区出行',
            )
        ],
    )
    doc = read(alice, 'Expense Claim', claim['name'])
    doc['expenses'][0]['sanctioned_amount'] = 100
    doc['approval_status'] = 'Approved'
    doc = submit(alice, doc)
    assert doc['total_sanctioned_amount'] == 100
    reimburse(doc)
    month = date.fromisoformat(day)
    start = month.replace(day=1)
    end = start.replace(day=monthrange(start.year, start.month)[1])
    if not query(carol, 'Attendance', ['name'], dict(employee='EMP0002', attendance_date=day, docstatus=1)):
        submit(
            carol,
            create(
                carol,
                'Attendance',
                employee='EMP0002',
                attendance_date=day,
                company=company,
                status='Present',
            ),
        )
    if query(
        carol, 'Salary Slip', ['name'], dict(employee='EMP0002', start_date=start.isoformat(), docstatus=1)
    ):
        print('PASS: expense payment, attendance and pre-existing monthly payslip')
        return
    slip = submit(
        carol,
        create(
            carol,
            'Salary Slip',
            employee='EMP0002',
            employee_name=read(carol, 'Employee', 'EMP0002')['employee_name'],
            company=company,
            posting_date=day,
            start_date=start.isoformat(),
            end_date=end.isoformat(),
            payroll_frequency='Monthly',
            salary_structure='Company Monthly Salary',
            currency='CNY',
            exchange_rate=1,
        ),
    )
    assert slip['net_pay'] > 0 and slip['employee'] == 'EMP0002'
    print('PASS: expense payment, attendance and payroll', slip['net_pay'])


if __name__ == '__main__':
    EMPLOYEE_PASSWORDS.update(json.loads(sys.stdin.readline()))
    if socket.gethostbyname('erp.alipay.com') != '10.164.20.60':
        raise SystemExit('Run this test only inside the H98 office network')
    if '--enterprise' in sys.argv:
        enterprise()
    else:
        main()
