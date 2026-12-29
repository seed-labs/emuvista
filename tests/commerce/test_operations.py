"""Exercise H98 business boundaries without Docker or a payment network."""

import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
with patch.object(sys, 'path', [str(ROOT / 'emuvista/bundles/CommerceBundle'), *sys.path]):
    from operations import Operations, Problem, Unavailable
    import workspace


class WorkspaceTest(unittest.TestCase):
    def test_handbook_uses_existing_book_and_pages_after_title_change(self):
        title = '支付宝商家服务 · 运营手册'
        config = {'knowledge': {'url': 'http://knowledge.test', 'token_id': 'id', 'token_secret': 'key'}}
        pages = ['商家签约与小程序上架', '部分退款与日终对账', '受托服务与权限', '客户咨询与复核']
        with patch.object(workspace, 'request') as api:
            api.side_effect = [{'data': []}, {'data': [{'name': title + '（仿真）', 'id': 37}]},
                               {}, {'contents': [{'name': name} for name in pages]}]
            workspace.handbook(config)
        writes = [c for c in api.call_args_list if c.args[1] is not None]
        self.assertEqual(len(writes), 1)
        self.assertEqual(writes[0].args[:2], ('http://knowledge.test/api/books/37', {'name': title}))
        self.assertEqual(writes[0].kwargs['method'], 'PUT')

    def test_shared_file_waits_for_directory_and_preserves_existing_edits(self):
        cfg = {'cloud': {'user': 'admin', 'password': 'demo', 'url': 'http://cloud.invalid'},
               'employees': ['EMP0001', 'EMP0002']}
        with patch.object(workspace, 'request') as api, patch.object(workspace, 'urlopen') as upload:
            api.return_value = {'ocs': {'data': {'users': ['EMP0001']}}}
            with self.assertRaises(Unavailable):
                workspace.files(cfg)
            upload.assert_not_called()
            self.assertEqual(api.call_count, 1)

            api.reset_mock()
            api.side_effect = [
                {'ocs': {'data': {'users': cfg['employees']}}},
                {'ocs': {'data': [{'share_with': 'EMP0001'}]}},
                {'ocs': {'data': {}}},
            ]
            upload.side_effect = workspace.HTTPError('http://cloud.invalid', 412, 'Exists', {}, None)
            workspace.files(cfg)
            self.assertEqual(upload.call_args.args[0].get_header('If-none-match'), '*')
            self.assertEqual(api.call_count, 3)
            self.assertEqual(api.call_args.args[1]['shareWith'], 'EMP0002')


class OperationsTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'records.db'
        self.config = json.loads((ROOT / 'examples/H98_virtual_company/commerce.json').read_text())
        self.config['wallets'] = {w['key']: w for w in self.config['wallets']}
        self.config['ledger'] = 'http://unused.invalid'
        self.order = dict(id=str(uuid4()), payee='tea', amount=3200, description='茶饮')
        self.open_service()

    def open_service(self):
        self.ops = Operations(self.config, self.path)
        self.addCleanup(self.ops.db.close)
        self.ops.peers = Mock()
        self.ops.ledger = Mock()
        self.ops.ledger.balance.return_value = 100000
        self.ops.ledger.receipt.return_value = 'missing'
        self.ops.ledger.send.return_value = 'committed'

    def test_restart_after_lost_response_checks_receipt_before_retry(self):
        self.ops.ledger.send.side_effect = Unavailable()
        with self.assertRaises(Unavailable):
            self.ops.public('lin', 'pay', self.order)
        self.ops.db.close()
        self.open_service()
        self.ops.ledger.receipt.return_value = 'committed'
        for _ in range(2):
            self.assertEqual(self.ops.public('lin', 'pay', self.order)['status'], 'paid')
        self.ops.ledger.send.assert_not_called()
        with self.assertRaises(Problem):
            self.ops.public('lin', 'pay', dict(self.order, amount=1))

    def test_pending_refund_reserves_amount_until_rejected(self):
        paid = self.ops.public('lin', 'pay', self.order)
        claim = dict(id=str(uuid4()), original=paid['id'], amount=1000, description='退货')
        self.ops.public('lin', 'refund', claim)
        other = dict(claim, id=str(uuid4()), amount=3200)
        with self.assertRaises(Problem):
            self.ops.public('lin', 'refund', other)
        with self.assertRaises(Problem):
            self.ops.employee('emp0002', 'refund', dict(id=claim['id'], approve=True))
        self.ops.employee('emp0003', 'refund', dict(id=claim['id'], approve=False))
        self.assertEqual(self.ops.public('lin', 'refund', other)['status'], 'requested')

    def test_reconciliation_keeps_mismatch_open(self):
        paid = self.ops.public('lin', 'pay', self.order)
        self.ops.ledger.receipt.return_value = 'mismatch'
        batch = self.ops.employee('emp0003', 'reconcile', {})
        self.assertEqual((batch['differences'], batch['sales']), (1, 0))
        self.assertIsNone(self.ops.payment(paid['id'])['batch'])
        self.ops.ledger.receipt.return_value = 'committed'
        batch = self.ops.employee('emp0003', 'reconcile', {})
        self.assertEqual((batch['differences'], batch['sales']), (0, paid['amount']))
        self.assertEqual(self.ops.payment(paid['id'])['batch'], batch['id'])

    def test_delisted_shop_is_not_payable(self):
        self.ops.employee('emp0001', 'application', dict(store='tea', result='offline', note='下架'))
        self.assertEqual(self.ops.catalog(), [])
        with self.assertRaises(Problem):
            self.ops.public('lin', 'pay', self.order)
        self.ops.ledger.send.assert_not_called()


if __name__ == '__main__':
    unittest.main()
