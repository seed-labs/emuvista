"""Run from the office workstation against the demo's Frappe site."""

from datetime import date, timedelta
from http.cookiejar import CookieJar
import json
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import HTTPCookieProcessor, Request, build_opener
import re

ERP = 'http://erp.company.com'
PASSWORD = 'EmployeeDemo123!'


class Employee:
    def __init__(self, email):
        self.browser = build_opener(HTTPCookieProcessor(CookieJar()))
        self.headers = {'Content-Type': 'application/json', 'Accept': 'application/json'}
        self.request('/api/method/login', {'usr': email, 'pwd': PASSWORD})
        with self.browser.open(ERP + '/app', timeout=20) as response:
            page = response.read().decode()
        token = re.search(r'frappe\.csrf_token\s*=\s*["\']([^"\']+)', page)
        if token:
            self.headers['X-Frappe-CSRF-Token'] = token[1]

    def request(self, path, payload=None):
        data = json.dumps(payload).encode() if payload is not None else None
        try:
            with self.browser.open(Request(ERP + path, data=data, headers=self.headers), timeout=20) as response:
                return json.load(response)
        except HTTPError as error:
            details = json.load(error)
            messages = details.get('_server_messages', details.get('exc_type', ''))
            raise RuntimeError(f'{path} returned {error.code}: {messages}') from None


def main():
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
    draft = employee.request(route, {
        'employee': 'EMP0002',
        'company': employee.request('/api/resource/Employee/EMP0002')['data']['company'],
        'leave_type': 'Annual Leave',
        'from_date': workday.isoformat(),
        'to_date': workday.isoformat(),
        'status': 'Open',
        'leave_approver': 'alice@company.com',
        'description': 'H98 demo verification',
    })['data']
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


if __name__ == '__main__':
    main()
