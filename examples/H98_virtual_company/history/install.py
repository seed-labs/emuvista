"""Package the checked historical snapshot for the Ant Group applications."""

import json
import shutil
import sqlite3
from pathlib import Path

from examples.H98_virtual_company.initial_data.validate import load_snapshot, validate_records, validate_reports
from examples.H98_virtual_company.history.links import index_links


def employee_roster(people):
    """Use the same internal aliases in HR, collaboration tools and E98 workstations."""
    roster = []
    for person in people:
        row = person.copy()
        if row['email'] == row['id'].lower() + '@chengzhan.example':
            row['email'] = row['id'].lower() + '@alipay.example'
        roster.append(row)
    return roster


def install_history(output):
    manifest, tables = load_snapshot()
    validate_records(tables, manifest)
    validate_reports(tables)
    hooks = Path(__file__).parent
    source = hooks.parent / 'initial_data'
    roster = json.dumps(employee_roster(tables['employees']), ensure_ascii=False)
    consumers = {
        'company-erp/config': ('erp.py', 'organization/employees', 'organization/departments',
                               'business/expenses', 'business/merchants'),
        'company-chat/config': ('chat.py', 'organization/employees', 'collaboration/messages'),
        'company-helpdesk/config': ('tickets.php', 'organization/employees', 'collaboration/tickets'),
        'company-projects/config': ('projects.rb', 'organization/employees', 'collaboration/projects',
                                    'collaboration/tasks'),
        'company-commerce-workspace': ('collaboration.py', 'organization/employees', 'collaboration/knowledge'),
    }
    for folder, (hook, *files) in consumers.items():
        target = output / folder / 'history'
        target.mkdir()
        shutil.copyfile(hooks / hook, target / hook)
        for name in files:
            destination = target / (Path(name).name + '.json')
            if name == 'organization/employees':
                destination.write_text(roster, encoding='utf-8')
            else:
                shutil.copyfile(source / (name + '.json'), destination)
    workspace = output / 'company-commerce-workspace' / 'history'
    shutil.copytree(source / 'collaboration/files', workspace / 'files')
    overview = workspace / 'files' / '00 对账总览.md'
    overview.write_text(overview.read_text(encoding='utf-8').replace(manifest['company'], '蚂蚁集团 · 支付宝'),
                        encoding='utf-8')
    # Keep the attribution and transformation history alongside the reports.
    credit = (source / 'SOURCES.md').read_text(encoding='utf-8')
    credit = credit.replace('`chengzhan.example`', 'a placeholder domain')
    credit += ('\n本批资料按蚂蚁集团与支付宝的业务场景展示，内部邮箱使用 `@alipay.example`。'
               '原始人员编号、业务关联和统计金额保持不变。\n')
    (workspace / 'files' / '数据来源.md').write_text(credit, encoding='utf-8')

    db = sqlite3.connect(output / 'company-commerce' / 'history.sqlite')
    try:
        with db:
            db.executescript("""
                CREATE TABLE merchants(id TEXT PRIMARY KEY, name TEXT, city TEXT, category TEXT);
                CREATE TABLE orders(id TEXT PRIMARY KEY, at TEXT, shop TEXT REFERENCES merchants,
                                    customer TEXT, cents INTEGER, band TEXT, views INTEGER, source TEXT);
                CREATE INDEX orders_time ON orders(at DESC, id);
                CREATE INDEX orders_shop ON orders(shop, at DESC);
                CREATE TABLE tickets(key TEXT PRIMARY KEY, order_id TEXT REFERENCES orders);
                CREATE INDEX tickets_order ON tickets(order_id);
            """)
            db.executemany('INSERT INTO merchants VALUES(:id,:name,:city,:category)', tables['merchants'])
            db.executemany('INSERT INTO orders VALUES(:id,:at,:shop,:customer,:cents,:band,:views,:source)',
                           tables['orders'])
            db.executemany('INSERT INTO tickets VALUES(:key,:order)', tables['tickets'])
            index_links(db, tables)
    finally:
        db.close()
