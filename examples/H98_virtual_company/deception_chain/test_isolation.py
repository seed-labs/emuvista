"""Test scoped routing changes using a fake router. No live network operations."""

from unittest import TestCase
from unittest.mock import patch

from isolation import RULES, Router, parse_rules, reconcile


class FakeRouter:
    def __init__(self, initial=(), fail=None):
        self.priorities = set(initial)
        self.commands = []
        self.fail = fail

    def execute(self, *command):
        priority = int(command[5])
        if self.fail == priority:
            raise RuntimeError('Simulated interruption')
        self.commands.append(command)
        if command[3] == 'add':
            self.priorities.add(priority)
        else:
            self.priorities.remove(priority)

    def status(self):
        return self.priorities.copy()


class IsolationTest(TestCase):
    def test_default_policy(self):
        self.assertEqual(
            parse_rules('0: from all lookup 255 proto 2\n32766: from all lookup 254 proto 2'), set()
        )

    def test_owned_rules_only(self):
        line = '16430: from all to 10.164.30.0/24 iif guest prohibit proto 214'
        self.assertEqual(parse_rules(line), {16430})
        self.assertEqual(parse_rules(line.replace('prohibit', '8')), {16430})
        for collision in (
            line + '\n' + line,
            line.replace('guest', 'backbone'),
            line.replace('214', '99'),
            '10: from all lookup 100 proto 3',
        ):
            with self.assertRaises(RuntimeError):
                parse_rules(collision)

    def test_plan_and_status_do_not_change_routing(self):
        router = FakeRouter()
        self.assertEqual(len(reconcile(router, 'plan')['commands']), 2)
        self.assertFalse(reconcile(router, 'status')['active'])
        self.assertFalse(router.commands)

    def test_repeat_and_rollback(self):
        router = FakeRouter()
        self.assertEqual(reconcile(router, 'apply')['active'], sorted(RULES))
        reconcile(router, 'apply')
        self.assertEqual(reconcile(router, 'rollback')['active'], [])
        reconcile(router, 'rollback')
        self.assertEqual(len(router.commands), 4)
        for command in router.commands:
            self.assertEqual(command[:3], ('ip', '-4', 'rule'))
            self.assertEqual(command[6:9], ('iif', 'guest', 'to'))
            self.assertIn(command[9], RULES.values())
            self.assertEqual(command[-1], 'prohibit')

    def test_undo_only_this_invocation(self):
        for initial, action in [((), 'apply'), ([16430], 'apply'), (RULES, 'rollback')]:
            router = FakeRouter(initial, fail=16440)
            with self.assertRaises(RuntimeError):
                reconcile(router, action)
            self.assertEqual(router.status(), set(initial))

    @patch('isolation.run', return_value='id true host rnode_164_guest_router /tmp')
    def test_refuse_host_mode(self, run):
        with self.assertRaises(RuntimeError):
            Router()
        run.assert_called_once()
