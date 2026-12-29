#!/usr/bin/env python3
"""Read current live H98 history. Do not rewrite imports, titles, staff or past timestamps."""

import json
import os
from datetime import UTC, datetime

from applications import Company
from archive_host import write
from defense import expect
from duty import historical
from duty_watch import BASE
from initial_data_bridge import load_data
from intent import Ledger
from intent_source import audit


def check():
    ledger = Ledger()
    data = load_data()
    ledger.current()
    company = Company()
    rows = []
    for row in data['tickets']:
        try:
            _, pk = historical(company, row['key'], data)
            rows.append({'entity': row['key'], 'id': pk, 'verified': True})
        except (RuntimeError, ValueError, OSError) as error:
            rows.append({'entity': row['key'], 'verified': False, 'reason': type(error).__name__})
    ledger.current()
    result = {'at': datetime.now(UTC).isoformat(), 'rows': rows}
    write(BASE / 'glpi-check.json', result)
    distinct = {item['id'] for item in rows if item['verified']}
    expect(len(distinct) == len(ledger.entities) == 300, 'Check the private GLPI verification record.')
    return {
        'glpi': len(distinct),
        'bookstack': audit(),
        'eligible': sum(len(r['eligible']) for r in ledger.entities.values() if r['available']),
    }


if __name__ == '__main__':
    os.umask(0o077)
    print(json.dumps(check()))
