"""Package the checked CZ snapshot with the applications that own its records."""

import shutil
import sqlite3
from pathlib import Path

from examples.H98_virtual_company.initial_data.validate import load_snapshot, validate_records, validate_reports


def install_history(output):
    manifest, tables = load_snapshot()
    validate_records(tables, manifest)
    validate_reports(tables)
    hooks = Path(__file__).parent
    source = hooks.parent / 'initial_data'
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
            shutil.copyfile(source / (name + '.json'), target / (Path(name).name + '.json'))
    workspace = output / 'company-commerce-workspace' / 'history'
    shutil.copytree(source / 'collaboration/files', workspace / 'files')
    shutil.copyfile(source / 'SOURCES.md', workspace / 'files' / '数据来源.md')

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
    finally:
        db.close()
