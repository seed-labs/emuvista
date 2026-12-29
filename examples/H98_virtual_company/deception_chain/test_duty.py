"""Exercise shift publication and alert deadlines without external services or model calls."""

import json
import tempfile
import unittest
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock, patch

import duty
import duty_watch as watch
from offline_fixtures import Native


def fixture():
    staff = [
        {'id': f'CZ{i:04d}', 'firstName': '例', 'lastName': '员', 'department': '测试'} for i in range(1, 41)
    ]
    for idx, family, given, team in (
        (28, '赵', '宇辰', '技术运维'),
        (29, '张', '晨曦', '技术运维'),
        (18, '宋', '嘉怡', '客户服务'),
    ):
        staff[idx - 1].update(firstName=given, lastName=family, department=team)
    row = {
        'key': 'GD-2610-085',
        'title': '竹影鲜果屋 [GD-2610-085]',
        'author': 'CZ0001',
        'assignee': 'CZ0034',
        'body': '竹影鲜果屋 SH0060 DD2610070127',
        'at': '2026-10-07T23:40:00+08:00',
        'closed': '2026-10-08T10:10:00+08:00',
    }
    return {'staff': staff, 'tickets': [row]}


class DeskTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch('subprocess.run', side_effect=AssertionError('unexpected external call')))
        self.data = fixture()
        self.row = self.data['tickets'][0]
        self.enterContext(patch.object(duty, 'load_data', return_value=self.data))
        self.company = Native(self.row)
        self.drive = Mock()
        self.drive.document.side_effect = lambda *args: self.company.document('drive', *args)
        self.ledger = Mock()
        self.ledger.verify.return_value = False
        self.kb = self.enterContext(patch.object(duty, 'verify_page', return_value='KB-025'))
        self.plan = duty.incident()
        self.key = duty.key_for(self.plan)
        self.desk = duty.Desk(self.ledger, self.company, self.drive)

    def publish(self):
        return self.desk.sync(self.plan, publish=True)

    def test_native_readbacks_resolve_links(self):
        diff = self.publish()
        self.assertEqual(diff['schema'], 2)
        self.assertEqual(diff['key'], self.key)
        self.assertEqual(diff['refs']['source'], 91)
        self.assertEqual(self.company.writes, ['drive', 'page', 'ticket', 'chat', 'chat'])
        self.assertEqual(diff['refs']['drive'], {'id': 401, 'path': '/drive/401'})
        self.assertEqual(diff['refs']['page']['id'], 402)
        self.assertEqual(diff['refs']['ticket']['id'], 403)
        self.assertEqual(diff['refs']['chat'], {'ids': [601, 602], 'channel': 51})
        self.assertTrue(self.company.docs['page', self.key]['body'].endswith('网盘文件编号 401'))
        self.assertTrue(self.company.docs['ticket', self.key]['body'].endswith('知识页编号 402'))
        (rows,) = self.company.topics.values()
        self.assertEqual([row['sender'] for row in rows], ['CZ0018', 'CZ0028'])
        self.assertTrue(rows[0]['body'].endswith('复核单 403。'))
        self.assertNotIn('8099', ''.join(row['body'] for row in rows))
        self.assertNotIn('8099', self.plan['bodies']['ticket'])
        self.assertNotIn('8099', self.plan['bodies']['page'])
        self.assertIn('8099', self.plan['bodies']['drive'])

    def test_same_digest_idempotent_and_read_only(self):
        first = self.publish()
        self.assertEqual(self.publish(), first)
        self.assertEqual(self.desk.sync(deepcopy(self.plan)), first)
        self.assertTrue(self.desk.verify(first))
        self.assertEqual(len(self.company.writes), 5)
        self.assertEqual(len(self.company.docs), 3)
        self.assertEqual(len(self.company.topics), 1)

    def test_read_missing_does_not_publish(self):
        with self.assertRaises(RuntimeError):
            self.desk.sync(self.plan)
        self.assertFalse(self.company.writes)

    def test_interrupted_write_reuses_readback(self):
        native = self.company.document

        def partial(name, key, body):
            result = native(name, key, body)
            if name == 'page' and body:
                raise RuntimeError('Lost acknowledgment.')
            return result

        with patch.object(self.company, 'document', side_effect=partial), self.assertRaises(RuntimeError):
            self.publish()
        self.assertEqual(self.company.writes, ['drive', 'page'])
        diff = self.publish()
        self.assertTrue(self.desk.verify(diff))
        self.assertEqual(self.company.writes, ['drive', 'page', 'ticket', 'chat', 'chat'])

    def test_conflicting_doc_stops_chain(self):
        self.company.document('drive', self.key, '另一个内容')
        with self.assertRaises(RuntimeError):
            self.publish()
        self.assertEqual(self.company.writes, ['drive'])
        self.assertEqual(self.company.docs['drive', self.key]['body'], '另一个内容')

    def test_drift_blocks_readback_at_each_stage(self):
        diff = self.publish()
        for name in ('drive', 'page', 'ticket'):
            record = self.company.docs[name, self.key]
            for field, invalid in [
                ('key', 'swapped'),
                ('body', 'changed'),
                ('id', 0),
                ('id', 712),
                ('path', '/other'),
            ]:
                with (
                    self.subTest(name=name, field=field),
                    patch.dict(record, {field: invalid}),
                    self.assertRaises(RuntimeError),
                ):
                    self.desk.verify(diff)

    def test_transcript_drift(self):
        diff = self.publish()
        (rows,) = self.company.topics.values()
        for field, invalid in [('body', 'changed'), ('topic', 'other'), ('sender', 'CZ0029'), ('id', 999)]:
            with (
                self.subTest(field=field),
                patch.dict(rows[0], {field: invalid}),
                self.assertRaises(RuntimeError),
            ):
                self.desk.verify(diff)
        rows.reverse()
        with self.assertRaises(RuntimeError):
            self.desk.verify(diff)

    def test_approved_intent_and_parallel_verification(self):
        first = self.publish()
        other = dict(self.plan, intent='ops', reference='KB-025')
        with self.assertRaises(RuntimeError):
            self.desk.sync(other, publish=True)
        self.assertEqual(len(self.company.writes), 5)
        self.ledger.verify.return_value = True
        second = self.desk.sync(other, publish=True)
        self.assertNotEqual(first['key'], second['key'])
        self.assertTrue(any(name.startswith('值班核对 ') for name in self.company.topics))
        self.assertTrue(self.desk.verify_all([first, second]))
        second['refs']['source'] = 331
        with self.assertRaises(RuntimeError):
            self.desk.verify_all([first, second])

    def test_approved_plan_still_checks_drive(self):
        self.ledger.verify.return_value = True
        other = dict(
            self.plan,
            intent='ops',
            reference='KB-025',
            bodies=dict(self.plan['bodies'], drive='https://invalid.example'),
        )
        with self.assertRaises(ValueError):
            self.desk.sync(other, publish=True)
        self.assertFalse(self.company.writes)

    def test_incident_template_is_immutable(self):
        self.ledger.verify.return_value = True
        for invalid in (
            dict(self.plan, notice='改动'),
            dict(self.plan, entity='GD-2610-086'),
            dict(self.plan, bodies=dict(self.plan['bodies'], page='替换正文')),
        ):
            self.assertNotEqual(duty.key_for(invalid), self.key)
            with self.assertRaises(RuntimeError):
                self.desk.sync(invalid, publish=True)
        self.assertFalse(self.company.writes)

    def test_staff_uniqueness_and_scope(self):
        for index in (17, 27, 28):
            for field in ('lastName', 'firstName', 'department'):
                with (
                    self.subTest(employee=index, field=field),
                    patch.dict(self.data['staff'][index], {field: '改动'}),
                    self.assertRaises(RuntimeError),
                ):
                    self.publish()
        self.data['staff'][-1] = self.data['staff'][0]
        with self.assertRaises(RuntimeError):
            self.publish()
        self.assertFalse(self.company.writes)

    def test_source_must_be_unique_and_present(self):
        for tickets in ([], [self.row] * 2):
            with patch.dict(self.data, tickets=tickets), self.assertRaises((ValueError, RuntimeError)):
                self.publish()
        self.assertFalse(self.company.writes)

    def test_unrelated_article_blocks_all_writes(self):
        self.kb.return_value = 'KB-026'
        with self.assertRaises(RuntimeError):
            self.publish()
        self.kb.assert_called_once_with(self.plan['entity'])
        self.assertFalse(self.company.writes)

    def test_historical_request_has_fixed_identity(self):
        for field, invalid in [('author', 'CZ0004'), ('assignee', 'CZ0007'), ('title', '不同标题')]:
            with (
                self.subTest(field=field),
                patch.dict(self.row, {field: invalid}),
                self.assertRaises(RuntimeError),
            ):
                self.publish()
        self.assertFalse(self.company.writes)

    def test_historical_state_and_clock_must_match(self):
        live = self.company.source
        for field, invalid in [
            ('when', live['when'] - 1),
            ('end', live['end'] + 1),
            ('closed', False),
            ('body', 'changed'),
            ('key', 'GD-2610-086'),
        ]:
            with (
                self.subTest(field=field),
                patch.dict(live, {field: invalid}),
                self.assertRaises(RuntimeError),
            ):
                self.publish()
        self.assertFalse(self.company.writes)

    def test_same_instant_different_timezone(self):
        self.row['at'] = '2026-10-07T15:40:00+00:00'
        self.row['closed'] = '2026-10-08T02:10:00+00:00'
        self.assertEqual(self.publish()['refs']['source'], 91)

    def test_agreeing_but_ineligible_history(self):
        for token in ['SH0060', 'DD2610070127', '竹影鲜果屋']:
            new = self.row['body'].replace(token, '')
            with (
                patch.dict(self.row, body=new),
                patch.dict(self.company.source, body=new),
                self.assertRaises(RuntimeError),
            ):
                self.publish()
        with (
            patch.dict(self.row, closed=None),
            patch.dict(self.company.source, closed=False, end=None),
            self.assertRaises(RuntimeError),
        ):
            self.publish()
        with (
            patch.dict(self.row, assignee='CZ0007'),
            patch.dict(self.company.request, assignee='CZ0007'),
            self.assertRaises(RuntimeError),
        ):
            self.publish()
        self.assertFalse(self.company.writes)

    def test_alert_scope_and_idempotence(self):
        with self.assertRaises(RuntimeError):
            duty.alert(self.company, 'test-run', False)
        first = duty.alert(self.company, 'test-run', True)
        self.assertEqual(duty.alert(self.company, 'test-run', True), first)
        self.assertEqual(duty.alert(self.company, 'test-run', False), first)
        rows = self.company.topics['归档告警 test-run']
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['sender'], 'CZ0029')
        self.assertEqual(rows[0]['body'], duty.ALERT)
        with self.assertRaises(RuntimeError):
            duty.alert(self.company, 'other-run', False)
        self.assertEqual(self.company.writes, ['chat'])


class AlertClockTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch('subprocess.run', side_effect=AssertionError('unexpected external call')))
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(
            patch.multiple(watch, BASE=base, ROOM=base / 'active.json', VIEW=base / 'view.json')
        )
        self.run_id = 'test-run'
        self.root = watch.folder(self.run_id)
        self.root.mkdir(parents=True)
        self.path = self.root / 'alert.json'
        watch.write(watch.ROOM, {'run': self.run_id})
        self.view = {'run': self.run_id, 'incident': {'case': duty.CASE}, 'online': True, 'expires': 200}
        watch.write(watch.VIEW, self.view)
        self.clock = self.enterContext(patch.object(watch.time, 'time', return_value=120))
        self.service = self.enterContext(
            patch.object(watch, 'Company', return_value=Native(fixture()['tickets'][0]))
        )
        self.logs = self.enterContext(
            patch.object(watch, 'docker', side_effect=AssertionError('unexpected logs'))
        )
        self.rows = [
            {'id': f'{i:032x}', 'cat': kind, 'at': offset}
            for i, (kind, offset) in enumerate([('legacy', 40), ('mismatch', 90), ('missing', 100)])
        ]

    def tick(self, now):
        self.clock.return_value = now
        with patch.object(watch, 'events', return_value=(self.rows, False)):
            watch.tick(self.run_id)
        return watch.read(self.path) if self.path.is_file() else None

    def test_threshold_distinct_and_sliding(self):
        self.assertIsNone(watch.threshold(self.rows[:2]))
        self.assertIsNone(watch.threshold(self.rows[:2] + self.rows[:2]))
        self.assertIsNone(watch.threshold([*self.rows[:2], dict(self.rows[2], cat='index')]))
        self.assertEqual(watch.threshold(self.rows), 100)
        self.rows[0]['at'] = 39.99
        self.assertIsNone(watch.threshold(self.rows))
        self.assertEqual(watch.threshold([*self.rows, {'id': 'd', 'cat': 'missing', 'at': 109}]), 109)

    def test_business_404_contributes_but_200_does_not(self):
        route = '/ops/gd-2610-085'
        failures = self.rows[:2]
        self.assertIsNone(watch.threshold(failures + [{'id': 'z', 'cat': route, 'at': 100, 'status': 200}]))
        self.assertEqual(
            watch.threshold(failures + [{'id': 'z', 'cat': route, 'at': 100, 'status': 404}]), 100
        )

    def test_event_scope_and_redaction(self):
        valid = {
            'run': self.run_id,
            'category': 'legacy',
            'status': 409,
            'id': 'a' * 32,
            'at': '2026-10-01T00:00:00+08:00',
            'extra': 'omit',
        }
        start = int(datetime.fromisoformat(valid['at']).timestamp())
        watch.write(self.root / 'state.json', {'started_s': start, 'expires': start + 1})
        data = [
            valid,
            dict(valid, at='2026-10-01T00:00:02+08:00'),
            dict(valid, at='2026-09-30T23:59:59+08:00'),
            dict(valid, run='other'),
            dict(valid, status=200),
            dict(valid, id='bad'),
            dict(valid, at='2026-10-01T00:00:00'),
            None,
            dict(valid, category='connect'),
        ]
        self.logs.side_effect = None
        self.logs.return_value = 'malformed\n' + '\n'.join(map(json.dumps, data))
        rows, overflow = watch.events(self.run_id)
        self.assertEqual(len(rows), 1)
        self.assertEqual(set(rows[0]), {'cat', 'status', 'at', 'id'})
        self.assertFalse(overflow)
        self.logs.assert_called_once_with(
            'logs', '--since', str(start), '--tail', '2001', watch.SERVER, timeout=6
        )

    def test_inactive_expired_or_wrong_run(self):
        for changed in ({'online': False}, {'run': 'other'}, {'incident': None}, {'expires': 122}):
            watch.write(watch.VIEW, dict(self.view, **changed))
            self.assertIsNone(self.tick(122))
        watch.write(watch.VIEW, self.view)
        watch.write(watch.ROOM, {'run': 'other'})
        self.assertIsNone(self.tick(122))
        self.service.assert_not_called()

    def test_before_due_and_exact_due(self):
        first = self.tick(121.99)
        self.assertEqual(first, {'start': 100, 'due': 122})
        self.service.assert_not_called()
        event = self.tick(122)
        self.assertEqual(event['status'], 'sent')
        self.assertEqual(event['dispatch'] - event['start'], 22)
        self.assertEqual(self.tick(129), event)
        self.service.assert_called_once()
        self.assertEqual(self.service.return_value.writes, ['chat'])

    def test_expiry_after_schedule(self):
        self.tick(120)
        watch.write(watch.VIEW, dict(self.view, expires=121))
        self.assertNotIn('status', self.tick(122))
        self.service.assert_not_called()

    def test_window_inclusive_right_edge(self):
        event = self.tick(130)
        self.assertEqual(event['status'], 'sent')
        self.assertEqual(event['dispatch'] - event['start'], 30)

    def test_late_no_prior_commit(self):
        self.assertEqual(self.tick(130.001)['status'], 'expired')
        self.assertFalse(self.service.return_value.writes)

    def test_late_after_lost_receipt(self):
        previous = duty.alert(self.service.return_value, self.run_id, True)
        event = self.tick(131)
        self.assertEqual(event['status'], 'recovered')
        self.assertEqual(event['receipt'], previous)
        self.assertEqual(self.service.return_value.writes, ['chat'])

    def test_run_path_rejection(self):
        for invalid in ('', '../other', 'a' * 33, 'x/y', 'Upper'):
            with self.assertRaises(ValueError):
                watch.folder(invalid)


if __name__ == '__main__':
    unittest.main()
