"""Read the H98 split snapshot as the legacy business ledger, without writing a copy."""

import csv
import json
import os
from hashlib import sha256
from io import StringIO
from pathlib import Path

INITIAL_DATA = Path(__file__).resolve().parent.parent / 'initial_data'
TABLES = {
    'organization/departments.json': 'departments',
    'organization/employees.json': 'staff',
    'business/merchants.json': 'merchants',
    'business/orders.json': 'orders',
    'business/expenses.json': 'expenses',
    'collaboration/tickets.json': 'tickets',
    'collaboration/messages.json': 'messages',
    'collaboration/projects.json': 'projects',
    'collaboration/tasks.json': 'tasks',
    'collaboration/knowledge.json': 'pages',
}


def source(path=None):
    """An explicit file or environment override selects the older monolithic layout."""
    return Path(path or os.environ.get('H98_LEGACY_DATA') or INITIAL_DATA).expanduser()


def inputs(path=None, orders=None):
    """List the files to watch for drift while a plan is being evaluated."""
    path = source(path)
    if path.is_symlink():
        raise ValueError('Unexpected data symlink.')
    if path.is_dir():
        if orders is not None:
            raise ValueError('Cannot override a manifest-bound orders table.')
        files = [path / 'manifest.json']
        for area in ('organization', 'business', 'collaboration'):
            root = path / area
            if root.is_symlink():
                raise ValueError('Unexpected data symlink.')
            for child in sorted(root.rglob('*')):
                if child.is_symlink():
                    raise ValueError('Unexpected data symlink.')
                if child.is_file() and not child.name.startswith('.'):
                    files.append(child)
        return tuple(files)
    if orders is not None:
        return path, Path(orders)
    if 'orders' in json.loads(path.read_bytes()):
        return (path,)
    companion = path.with_name('orders.json')
    if companion.exists() or companion.is_symlink():
        return path, companion
    # Some exports contain only the business document. Keep order checks enabled.
    return (path, *inputs(INITIAL_DATA))


def _snapshot(root, files):
    manifest = json.loads(files[0].read_bytes())
    declared = manifest['files']
    actual = {p.relative_to(root).as_posix(): p for p in files[1:]}
    if (
        type(manifest['version']) is not int
        or manifest['version'] != 1
        or not isinstance(declared, dict)
        or len(declared) != 20
        or declared.keys() != actual.keys()
        or {name for name in actual if name.endswith('.json')} != TABLES.keys()
    ):
        raise ValueError('Unexpected H98 manifest version or file set.')
    data = {k: v for k, v in manifest.items() if k not in ('files', 'version')}
    for name, path in actual.items():
        content = path.read_bytes()
        entry = declared[name]
        if sha256(content).hexdigest() != entry['sha256']:
            raise ValueError(f'Checksum mismatch in {name}')
        if name in TABLES:
            rows = json.loads(content)
            if not isinstance(rows, list):
                raise ValueError(f'Expected an array in {name}')
            data[TABLES[name]] = rows
            count = len(rows)
        elif path.suffix == '.csv':
            count = sum(1 for _ in csv.DictReader(StringIO(content.decode('utf-8-sig'), newline='')))
        elif path.suffix == '.md':
            continue
        else:
            raise ValueError(f'Unexpected H98 file type in {name}')
        if type(entry['records']) is not int or count != entry['records']:
            raise ValueError(f'Wrong record count in {name}')

    # The split export made these references explicit. Verify them before restoring
    # the exact legacy row shapes used by existing, content-addressed Defense Diffs.
    orders = {row['id'] for row in data['orders']}
    if len(orders) != len(data['orders']):
        raise ValueError('Duplicate order identifier.')
    tickets = {}
    for row in data['tickets']:
        order = row.pop('order')
        if order not in orders or order not in row['body'] or row['key'] in tickets:
            raise ValueError('Inconsistent ticket and order.')
        tickets[row['key']] = order
    for row in data['pages']:
        key = row.pop('ticket')
        if key not in tickets or key not in row['body'] or tickets[key] not in row['body']:
            raise ValueError('Inconsistent knowledge reference.')
    return data


def load_data(path=None, orders=None):
    """Return fresh mutable rows. Never silently fall back after an integrity failure."""
    path = source(path)
    files = inputs(path, orders)
    if any(p.is_symlink() or not p.is_file() for p in files):
        raise ValueError('Expected regular H98 source files.')
    if path.is_dir():
        return _snapshot(path, files)
    data = json.loads(path.read_bytes())
    if len(files) == 2:
        data['orders'] = json.loads(files[1].read_bytes())
    elif len(files) > 2:
        data['orders'] = _snapshot(INITIAL_DATA, files[1:])['orders']
    return data
