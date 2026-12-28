"""Check E98 guest session storage, privilege dropping and replay safety."""

from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from experiments.E98_virtual_company_with_agents import visitor_activity
from experiments.E98_virtual_company_with_agents.visitor_activity import APPLICATION_INTERVAL, visit


class VisitorActivityTest(unittest.TestCase):
    def test_compilation_keeps_the_visitor_session_in_company_state(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            state = root / 'state'
            state.mkdir()
            services = {
                'hnode_164_website': {'networks': {'net_164_dmz': {'ipv4_address': '10.164.10.9'}}},
                'company-commerce-api': {'volumes': [f'{state / "records"}:/records']},
            }
            directory = state / 'visits'
            path = directory / 'visitor.json'
            visitor_activity.install_visitors(root, {'services': services})
            service = services['company-public-visitors']
            self.assertIn(f'{directory}:/visits', service['volumes'])
            self.assertNotIn('user', service)
            self.assertTrue((root / 'visitor_activity.py').is_file())
            self.assertEqual(directory.stat().st_mode & 0o777, 0o700)
            visitor_activity.save(path, {'cookie': 'prior-session'})
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            visitor_activity.install_visitors(root, {'services': services})
            self.assertIn('prior-session', path.read_text())
            previous = state / 'previous'
            directory.rename(previous)
            directory.symlink_to(previous)
            with self.assertRaises(ValueError):
                visitor_activity.install_visitors(root, {'services': services})

    def test_drop_privileges_to_runtime_owner_or_nobody(self):
        for owner, target in ((65534, 65534), (1000, 1000), (0, 65534)):
            with self.subTest(owner=owner), patch.object(visitor_activity, 'os') as system:
                directory = Mock()
                directory.stat.return_value = SimpleNamespace(st_uid=owner, st_gid=owner)
                system.geteuid.return_value = 0
                visitor_activity.use_visitor_account(directory)
                if owner:
                    system.chown.assert_not_called()
                else:
                    system.chown.assert_called_once_with(directory, target, target, follow_symlinks=False)
                system.setgroups.assert_called_once_with([])
                system.setgid.assert_called_once_with(target)
                system.setuid.assert_called_once_with(target)

    def test_resume_after_lost_response_and_rotate_on_schedule(self):
        submissions = {}
        sessions = []

        def request(page, cookie='', body=None):
            if page != '/visitor/jobs':
                return
            if not cookie:
                sessions.append(f'visitor-{len(sessions)}')
                cookie = sessions[-1]
            if body:
                self.assertNotIn(cookie, submissions)
                submissions[cookie] = dict(body, title='研发', applicant=cookie, status='已投递', notices=[])
                if len(submissions) == 1:
                    raise TimeoutError()
            return cookie, dict(openings=[dict(name='P1', job_title='研发')], profiles={'方晓': '应用研发'},
                                applications=[submissions[cookie]] if cookie in submissions else [])

        site = Mock()
        site.visit.side_effect = request
        with TemporaryDirectory() as folder, patch('builtins.print'):
            path = Path(folder) / 'visitor.json'
            with self.assertRaises(TimeoutError):
                visit(site, path, 1)
            visit(site, path, 100)
            visit(site, path, 500)
            self.assertEqual(sessions, ['visitor-0'])
            visit(site, path, 100 + APPLICATION_INTERVAL)
            self.assertEqual(list(submissions), ['visitor-0', 'visitor-1'])
