"""Validate the legacy H98 snapshot offline with the Python standard library."""

import csv
import json
import re
import sys
from collections import Counter, defaultdict
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def check(condition, message):
    if not condition:
        raise ValueError(message)


def load_snapshot():
    manifest = json.loads((ROOT / 'manifest.json').read_text(encoding='utf-8'))
    check(manifest['version'] == 1, 'Unsupported manifest version')
    paths = {
        p.relative_to(ROOT).as_posix(): p
        for folder in ('organization', 'business', 'collaboration')
        for p in (ROOT / folder).rglob('*')
        if p.is_file() and not p.name.startswith('.')
    }
    check(paths.keys() == manifest['files'].keys(), 'Files differ from the manifest')
    tables = {}
    for name, path in paths.items():
        metadata = manifest['files'][name]
        check(sha256(path.read_bytes()).hexdigest() == metadata['sha256'], f'Checksum mismatch in {name}')
        if path.suffix == '.json':
            rows = json.loads(path.read_text(encoding='utf-8'))
        elif path.suffix == '.csv':
            with path.open(encoding='utf-8-sig', newline='') as f:
                rows = list(csv.DictReader(f))
        else:
            continue
        check(len(rows) == metadata['records'], f'Wrong record count in {name}')
        tables[path.stem] = rows
    return manifest, tables


def index(rows, field):
    result = {row[field]: row for row in rows}
    check(len(result) == len(rows), f'Duplicate {field} in {len(rows)} records')
    return result


def validate_records(data, manifest):
    people = index(data['employees'], 'id')
    stores = index(data['merchants'], 'id')
    orders = index(data['orders'], 'id')
    tickets = index(data['tickets'], 'key')
    expenses = index(data['expenses'], 'key')
    index(data['knowledge'], 'key')
    index(data['messages'], 'key')

    for uid, person in people.items():
        check(person['department'] in data['departments'], f'Unknown department for {uid}')
        check(person['reportsTo'] is None or person['reportsTo'] in people, f'Unknown manager for {uid}')
        check(person['email'] == uid.lower() + '@chengzhan.example', f'Unexpected email for {uid}')
    for key, expense in expenses.items():
        check(expense['shop'] in stores, f'Unknown merchant for {key}')
        check(expense['approver'] == people[expense['author']]['reportsTo'], f'Wrong approver for {key}')

    for key, order in orders.items():
        check(order['shop'] in stores, f'Unknown merchant for {key}')
        check(re.fullmatch(r'U\d{5}', order['customer']), f'Invalid customer alias for {key}')
        check(manifest['start'] <= order['at'][:10] <= manifest['end'], f'Out-of-period order {key}')
    check(len({o['customer'] for o in orders.values()}) == manifest['customers'], 'Customer count mismatch')
    check(sum(o['cents'] for o in orders.values()) == manifest['order_cents'], 'Order total mismatch')

    for key, ticket in tickets.items():
        order = orders[ticket['order']]
        check(ticket['author'] in people and ticket['assignee'] in people, f'Unknown employee on {key}')
        check(order['id'] in ticket['body'] and order['shop'] in ticket['body'], f'Wrong order on {key}')
        check(order['at'] < ticket['at'], f'Ticket predates order on {key}')
    for task in data['tasks']:
        ticket = tickets[task['ticket']]
        check(0 <= task['project'] < len(data['projects']), 'Invalid project index')
        check(ticket['key'] in task['subject'] and ticket['body'] == task['description'], 'Wrong task link')
        for field in ('author', 'assignee', 'at', 'closed'):
            check(task[field] == ticket[field], f'Task {field} differs for {ticket["key"]}')
    for page in data['knowledge']:
        ticket = tickets[page['ticket']]
        check(
            ticket['key'] in page['body'] and ticket['order'] in page['body'],
            f'Wrong link on {page["key"]}',
        )
        check(
            page['author'] == ticket['assignee'] and page['at'] == ticket['closed'],
            f'Wrong resolution on {page["key"]}',
        )

    mentioned = set()
    for msg in data['messages']:
        check(msg['author'] in people, f'Unknown message author on {msg["key"]}')
        for field, lookup in (('ticket', tickets), ('order', orders), ('expense', expenses)):
            if field in msg:
                check(msg[field] in lookup and msg[field] in msg['body'], f'Wrong {field} on {msg["key"]}')
        if 'ticket' in msg:
            mentioned.add(msg['ticket'])
    check(mentioned == tickets.keys(), 'Some tickets lack a chat reference')


def validate_reports(data):
    orders = index(data['orders'], 'id')
    tickets = index(data['tickets'], 'key')
    notes = {row['ticket']: row['key'] for row in data['knowledge']}
    ticket_index = index(data['01 工单与订单索引'], '工单号')
    check(ticket_index.keys() == tickets.keys(), 'Ticket index coverage mismatch')
    by_order = defaultdict(list)
    for key, ticket in tickets.items():
        row = ticket_index[key]
        order = orders[ticket['order']]
        check(
            (row['订单号'], row['门店编号'], row['知识库编号'])
            == (order['id'], order['shop'], notes.get(key, '')),
            f'Index mismatch for {key}',
        )
        by_order[order['id']].append(key)

    stores = index(data['merchants'], 'id')
    months = defaultdict(list)
    for order in orders.values():
        months[order['at'][:7]].append(order)
    for month, rows in months.items():
        ledger = index(data[month + ' 订单流水'], '订单号')
        check(ledger.keys() == {r['id'] for r in rows}, f'Order coverage mismatch for {month}')
        counts, totals = Counter(), Counter()
        for order in rows:
            key, shop = order['id'], order['shop']
            entry = ledger[key]
            check(
                entry['门店编号'] == shop and entry['门店'] == stores[shop]['name'], f'Wrong shop for {key}'
            )
            check(Decimal(entry['订单金额（元）']) * 100 == order['cents'], f'Wrong amount for {key}')
            check(entry['关联工单号'] == '、'.join(by_order.get(key, [])), f'Wrong tickets for {key}')
            counts[shop] += 1
            totals[shop] += order['cents']
        summary = index(data[month + ' 商户汇总'], '门店编号')
        check(summary.keys() == stores.keys(), f'Missing shops in {month}')
        for shop, row in summary.items():
            check(
                int(row['订单数']) == counts[shop] and Decimal(row['订单金额（元）']) * 100 == totals[shop],
                f'Total mismatch for {shop} in {month}',
            )


if __name__ == '__main__':
    try:
        manifest, data = load_snapshot()
        validate_records(data, manifest)
        validate_reports(data)
    except (OSError, ValueError, KeyError, TypeError, csv.Error, ArithmeticError) as exc:
        sys.exit(f'Invalid H98 snapshot: {exc}')
    print(
        f'Verified {len(manifest["files"])} files, {len(data["orders"])} orders, '
        f'{len(data["tickets"])} tickets and their linked records.'
    )
