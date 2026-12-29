"""Cross-check the handover against the shipped ledgers and simulated native readbacks."""

import csv
import unittest
from unittest.mock import patch

from duty import incident, key_for, legacy_key_for
from handover import handover, linked_sources
from initial_data_bridge import INITIAL_DATA


def report_row(filename, key):
    with (INITIAL_DATA / 'collaboration/files' / filename).open(encoding='utf-8-sig', newline='') as stream:
        (row,) = [row for row in csv.reader(stream) if row[0] == key]
        return row


def records():
    erp = {
        'name': handover.ORDER,
        'order_number': handover.ORDER,
        'ordered_at': '2026-10-07 11:21:19',
        'merchant': 'SH0060',
        'merchant_name': '竹影鲜果屋',
        'currency': 'CNY',
        'amount': '48.08',
    }
    fields = ('project', 'body', 'author', 'handler', 'created', 'completed', 'start', 'due', 'status')
    return erp, {'id': 81, 'checks': dict.fromkeys(fields, True)}


class HandoverTest(unittest.TestCase):
    def setUp(self):
        self.diff = {
            'key': key_for(incident()),
            'refs': {
                'source': 50,
                'ticket': {'id': 61},
                'page': {'id': 71, 'path': '/books/duty/page/sop'},
                'drive': {'id': 82},
            },
        }
        self.guide = {'index': '/books/operations', 'source': '/books/payments/page/source'}

    @patch('handover.linked_sources._get')
    def test_order_task_and_both_csv_reports(self, read):
        read.side_effect = records()
        facts = linked_sources.verify()
        self.assertEqual([c.args[-1] for c in read.call_args_list], ['ERPNext', 'OpenProject'])
        extra = {
            'index': {'row': report_row('01 工单与订单索引.csv', handover.CASE)},
            'ledger': {'row': report_row('2026-10 订单流水.csv', handover.ORDER)},
            'all_readonly': True,
            'guide': True,
            'reader': True,
            'shares': 1,
        }
        handover.crosscheck(facts, extra)
        extra['ledger']['row'][4] = '48.09'
        with self.assertRaisesRegex(RuntimeError, 'ledger mismatch'):
            handover.crosscheck(facts, extra)

    @patch('handover.linked_sources._get')
    def test_live_erp_and_task_drift(self, read):
        erp, task = records()
        for change in ({'amount': '48.07'}, {'name': 'wrong-order'}, {'currency': 'USD'}):
            read.side_effect = [dict(erp, **change), task]
            with self.assertRaisesRegex(RuntimeError, 'ERPNext order mismatch'):
                linked_sources.verify()
        task['checks']['handler'] = False
        read.side_effect = [erp, task]
        with self.assertRaisesRegex(RuntimeError, 'OpenProject mismatch'):
            linked_sources.verify()

    @patch('handover.handover.run_native')
    def test_historical_thread_and_supplements(self, native):
        native.return_value = [41, 42]
        handover.verify_original_chat({'channel': 3, 'history': 41})
        _, script, data = native.call_args.args
        compile(script, '<handover chat>', 'exec')
        first, second = data['expected']
        self.assertIn(handover.CASE, first['body'])
        self.assertIn(handover.ORDER, second['body'])
        handover.catalog()
        handover.book(self.diff, self.guide, 81, False)
        key, text, ticket, pairs = handover.delivery(self.diff, {'id': 91, 'links': 3}, self.guide)
        self.assertEqual(key, 'ops-handover-gd-2610-085-61')
        legacy = dict(self.diff, key=legacy_key_for(incident()))
        old_key, *bodies = handover.delivery(legacy, {'id': 91, 'links': 3}, self.guide)
        self.assertEqual(old_key, 'H98-handover-gd-2610-085-61')
        self.assertEqual(bodies, [text, ticket, pairs])
        self.assertIn("labBook($author,$req['key'])", native.call_args.args[1])
        handover.followup(self.diff, ticket, False)
        self.assertIn('82', text)
        self.assertIn('91', ticket)
        self.assertEqual([p[0] for p in pairs], ['CZ0018', 'CZ0028'])
        self.assertEqual(
            [call.args[0] for call in native.call_args_list], ['chat', 'drive', 'page', 'ticket']
        )
        for call in native.call_args_list:
            self.assertFalse(call.args[2].get('write'))
            self.assertEqual(call.args[1].count('H98_RESULT '), 1)

    @patch('handover.linked_sources._get')
    def test_native_checks_must_be_the_expected_nine(self, read):
        erp, task = records()
        task['checks']['unexpected'] = task['checks'].pop('body')
        read.side_effect = [erp, task]
        with self.assertRaisesRegex(RuntimeError, 'Incomplete OpenProject'):
            linked_sources.verify()

    def test_stop_if_native_bootstrap_changes(self):
        for source in ('renamed', 'delimiter delimiter'):
            with self.assertRaisesRegex(RuntimeError, 'bootstrap'):
                handover.supplement(source, 'delimiter', 'book.inc')

    def test_conflicts_fail_before_delivery(self):
        for page in ({'id': 71, 'links': 3}, {'id': 5, 'links': 2}):
            with self.assertRaises(RuntimeError):
                handover.delivery(self.diff, page, self.guide)
        with self.assertRaises(RuntimeError):
            handover.delivery(self.diff, {'id': 91, 'links': 3}, {'index': '/wrong/guide'})
