"""Independent read-only check of the two historical business records, via native app SDKs."""

import base64
import json
import subprocess
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

if __name__ == '__main__' and not __package__:
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from initial_data_bridge import load_data

CASE = 'GD-2610-085'
ORDER = 'DD2610070127'
STORE = 'SH0060'
MERCHANT = '竹影鲜果屋'
MARK = 'H98_LINKED_RESULT '
ERP = """
import os, json, frappe
sites = '/home/frappe/frappe-bench/sites'
os.chdir(sites)
frappe.init(site=os.environ['ERP_SITE'], sites_path=sites)
frappe.connect()
try:
    fields = ['name', 'order_number', 'ordered_at', 'merchant', 'merchant_name', 'currency', 'amount']
    row = frappe.db.get_value('CZ Merchant Order', 'DD2610070127', fields, as_dict=True)
    print('H98_LINKED_RESULT ' + json.dumps(dict(row), default=str))
finally:
    frappe.db.rollback()
    frappe.destroy()
"""
PROJECT = """
require 'json'
require 'base64'
require 'time'
e = JSON.parse(Base64.strict_decode64('__EXPECTED__'))
ApplicationRecord.while_preventing_writes do
  proj = Project.find_by!(identifier: 'cz-settlement')
  tasks = WorkPackage.where(project: proj, subject: e.fetch('subject')).limit(2).to_a
  raise 'ambiguous task' unless tasks.length == 1
  task = tasks.first
  author = User.where(login: e.fetch('author').downcase).pick(:id)
  handler = User.where(login: e.fetch('assignee').downcase).pick(:id)
  closed = task.journals.find_by!(version: 2)
  checks = {
    project: proj.name == e.fetch('project'),
    body: task.description.to_s == e.fetch('body'),
    author: author && task.author_id == author,
    handler: handler && task.assigned_to_id == handler && closed.user_id == handler,
    created: task.created_at == Time.iso8601(e.fetch('at')),
    completed: closed.created_at == Time.iso8601(e.fetch('closed')),
    start: task.start_date.to_s == e.fetch('at')[0, 10],
    due: task.due_date.to_s == e.fetch('due'),
    status: task.status.name == 'Closed' && task.status.is_closed?
  }
  puts 'H98_LINKED_RESULT ' + JSON.generate({id: task.id, checks: checks})
end
"""


def _check(ok, why):
    if not ok:
        raise RuntimeError(why)


def _get(argv, code, app):
    try:
        result = subprocess.run(
            ['docker', 'exec', '-i', '-u', *argv],
            input=code,
            text=True,
            capture_output=True,
            timeout=75,
            check=True,
        )
        (data,) = [s[len(MARK) :] for s in result.stdout.splitlines() if s.startswith(MARK)]
        return json.loads(data)
    except (OSError, ValueError, subprocess.SubprocessError):
        raise RuntimeError(app + ' native read failed') from None


def _verify():
    data = load_data()
    orders = data['orders']
    (order,) = [o for o in orders if o['id'] == ORDER]
    (shop,) = [m for m in data['merchants'] if m['id'] == STORE]
    (ticket,) = [t for t in data['tickets'] if t['key'] == CASE]
    (task,) = [t for t in data['tasks'] if CASE in t['subject']]
    (team,) = [p['department'] for p in data['staff'] if p['id'] == ticket['assignee']]
    when = datetime.fromisoformat(order['at'])
    _check(
        order['shop'] == STORE
        and shop['name'] == MERCHANT
        and when.utcoffset() == timedelta(hours=8)
        and order['at'] == '2026-10-07T11:21:19+08:00'
        and order['cents'] == 4808,
        'Original order changed',
    )
    _check(
        ticket['title'] == f'{MERCHANT} · 结算单下载 [{CASE}]'
        and all(k in ticket['body'] for k in (ORDER, STORE, MERCHANT, when.strftime('%m-%d %H:%M')))
        and team == '财务结算'
        and ticket['closed']
        and ticket['resolution']
        and when < datetime.fromisoformat(ticket['at']) < datetime.fromisoformat(ticket['closed']),
        'Original case mismatch',
    )
    project = data['projects'][task['project']]
    _check(
        project == '账务与服务质量'
        and task['description'] == ticket['body']
        and task['subject'] == f'{MERCHANT} · 结算单下载复核 [{CASE}]'
        and task['due'] == ticket['closed'][:10]
        and all(task[k] == ticket[k] for k in ('author', 'assignee', 'at', 'closed')),
        'Historical task mismatch',
    )
    row = _get(
        ['frappe', 'company-erp-backend', '/home/frappe/frappe-bench/env/bin/python', '-B', '-'],
        ERP,
        'ERPNext',
    )
    _check(
        row['name'] == row['order_number'] == ORDER
        and row['merchant'] == STORE
        and row['merchant_name'] == MERCHANT
        and row['currency'] == 'CNY'
        and datetime.fromisoformat(row['ordered_at']) == when.replace(tzinfo=None)
        and Decimal(str(row['amount'])) * 100 == order['cents'],
        'ERPNext order mismatch',
    )
    fields = {k: ticket[k] for k in ('body', 'author', 'assignee', 'at', 'closed')}
    fields.update(project=project, subject=task['subject'], due=task['due'])
    payload = base64.b64encode(json.dumps(fields).encode()).decode()
    work = _get(
        ['app', 'company-projects-web', 'bundle', 'exec', 'rails', 'runner', '-'],
        PROJECT.replace('__EXPECTED__', payload),
        'OpenProject',
    )
    checks = work['checks']
    _check(
        type(work['id']) is int
        and work['id'] > 0
        and isinstance(checks, dict)
        and checks.keys()
        == {'project', 'body', 'author', 'handler', 'created', 'completed', 'start', 'due', 'status'},
        'Incomplete OpenProject result',
    )
    for k, value in checks.items():
        _check(value is True, 'OpenProject mismatch in ' + k)
    return {
        'case': CASE,
        'erpnext': {
            'order': ORDER,
            'ordered_at': order['at'],
            'merchant': STORE,
            'merchant_name': MERCHANT,
            'amount_cny': f'{order["cents"] / 100:.2f}',
        },
        'openproject': {
            'task_id': work['id'],
            'project': project,
            'status': 'Closed',
            'created_at': ticket['at'],
            'closed_at': ticket['closed'],
            'team': team,
            'author_match': True,
            'assignee_match': True,
            'body_match': True,
        },
    }


def verify():
    try:
        return _verify()
    except RuntimeError:
        raise
    except (KeyError, OSError, TypeError, ValueError, ArithmeticError, IndexError):
        raise RuntimeError('Business fixture or response format mismatch') from None


if __name__ == '__main__':
    print(json.dumps(verify(), ensure_ascii=False))
