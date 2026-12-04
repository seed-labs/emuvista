"""Offline checks using AgentService's registry and a scripted Tinode WebSocket."""
import base64
import importlib
import json
from pathlib import Path
import shutil
import sys
import tempfile
import types
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1] / 'services/ChatService'
AGENT = ROOT.parent / 'AgentService'
sys.path.insert(0, str(AGENT / 'runtime'))
sys.path.insert(0, str(AGENT))
from emuvista_agent.runtime import ToolRegistry
from ToolPackage import ToolPackage


class ChatTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        package = ToolPackage('chat', ROOT / 'tools')
        dest = Path(tmp.name) / 'packages/chat'
        shutil.copytree(package.source, dest)
        self.socket = Mock()
        ws = types.SimpleNamespace(create_connection=Mock(return_value=self.socket))
        modules = patch.dict(sys.modules, websocket=ws)
        modules.start()
        self.addCleanup(modules.stop)
        for key in list(sys.modules):
            if key == 'emuvista_tools_chat' or key.startswith('emuvista_tools_chat.'):
                del sys.modules[key]
        self.wire = []
        self.pending = []
        self.read_seq = 0
        self.socket.send.side_effect = self.send_packet
        self.socket.recv.side_effect = lambda: json.dumps(self.pending.pop(0))
        context = types.SimpleNamespace(accounts={'chat': {'name':'Alice','username':'alice','password':'example'}},
            config={'root':tmp.name,'packages':['chat'],'allowed_tools':[t['name'] for t in package.manifest]},
            tool_config={'chat':{'demo':{'url':'http://chat:6060','apiKey':'example'}}}, emit=lambda *a,**k: None)
        self.registry = ToolRegistry(context)

    def send_packet(self, raw):
        op, body = next(iter(json.loads(raw).items()))
        self.wire.append((op, body))
        if op == 'note':
            self.read_seq = body['seq']
            return
        ctrl = dict(id=body['id'], code=200, topic=body.get('topic'), params={})
        if op == 'login':
            ctrl['params']['user'] = 'usrAlice'
        elif op == 'pub':
            ctrl['params']['seq'] = 7
        elif op == 'sub':
            if body['topic'] == 'new':
                ctrl['topic'] = 'grpClass'
            ctrl['params']['acs'] = {'mode':'JRWP'}
        elif op == 'get' and body['what'] == 'sub':
            rows = [{'user':'usrAlice'},{'user':'usrBob','read':7},{'user':'usrC','recv':7},
                    {'user':'usrD','read':4},{'user':'usrE'},{'user':'usrF','deleted':'yesterday'}]
            if body['topic'] == 'me':
                rows = [{'topic':'grpClass','seq':7,'read':self.read_seq}]
            elif body['topic'] == 'fnd':
                rows = [{'topic': 'usrBob', 'public': {'fn': 'Bob'}},
                        {'topic': 'grpClass', 'public': {'fn': 'Bob'}},
                        {'user': 'usrCarol', 'public': {'fn': 'Carol'}}]
            self.pending.append({'meta':{'id':body['id'],'sub':rows}})
            return
        elif op == 'get' and body['what'] == 'data':
            opts = body['data']
            for i in list(range(opts.get('since',1),min(8,opts.get('before',8))))[::-1][:opts['limit']]:
                self.pending.append({'data':{'topic':body['topic'],'seq':i,'from':'usrBob','content':'hello'}})
        self.pending.append({'ctrl':ctrl})

    def call(self, tool, **args):
        return self.registry.invoke('chat.' + tool, args)

    def test_manifest(self):
        self.assertEqual(len(self.registry.list()),12)
        self.call('conversations')
        handlers = importlib.import_module('emuvista_tools_chat.handlers')
        for definition in self.registry.definitions.values():
            self.assertTrue(callable(getattr(handlers, definition['handler'].split(':')[1])))
        with self.assertRaises(ValueError):
            self.call('members', topic='usrBob')
        with self.assertRaises(ValueError):
            self.call('read_status', topic='grpClass', sequence=0)

    def test_send_to_discovered_user(self):
        users = self.call('find', username='bobby')['users']
        self.assertEqual([row['user'] for row in users], ['usrBob', 'usrCarol'])
        self.assertEqual(users[0]['public']['fn'], 'Bob')
        self.call('send', recipient=users[0]['user'], text='hello')
        self.assertEqual(self.wire[-1][1]['topic'], 'usrBob')

    def test_group_actions(self):
        topic = self.call('create_group',name='Class')['topic']
        self.assertTrue(self.call('invite',topic=topic,user='usrBob')['invited'])
        self.assertTrue(self.call('join_group',topic=topic)['joined'])
        self.assertEqual(len(self.call('members',topic=topic)['members']),5)
        seq = self.call('send',recipient=topic,text='meeting')['sequence']
        rows = self.call('read_status',topic=topic,sequence=seq)['recipients']
        self.assertEqual([r['status'] for r in rows],['read','received','unconfirmed','unknown'])
        self.assertTrue(self.call('leave_group',topic=topic)['left'])
        self.assertTrue(self.wire[-1][1]['unsub'])

    def test_join_without_control_params_confirms_current_users_access(self):
        mode = 'JRWP'

        def respond(raw):
            op, body = next(iter(json.loads(raw).items()))
            if op == 'sub':
                self.pending.append({'ctrl': {'id': body['id'], 'code': 200}})
            elif op == 'get':
                self.assertEqual((body['topic'], body['what']), ('grpClass', 'desc'))
                desc = {'acs': {'mode': mode}} if mode else {}
                self.pending.append({'meta': {'id': body['id'], 'desc': desc}})
            else:
                self.send_packet(raw)

        self.socket.send.side_effect = respond
        self.assertTrue(self.call('join_group', topic='grpClass')['joined'])
        mode = 'N'
        self.assertFalse(self.call('join_group', topic='grpClass')['joined'])
        mode = None
        with self.assertRaisesRegex(RuntimeError, 'Could not confirm'):
            self.call('join_group', topic='grpClass')

    def test_history_and_inbox(self):
        args = dict(topic='grpClass',limit=2)
        first = self.call('read',**args)['messages']
        self.assertEqual([m['seq'] for m in first],[7,6])
        older = self.call('read',before=6,since=4,**args)['messages']
        self.assertEqual([m['seq'] for m in older],[5,4])
        with self.assertRaises(ValueError):
            self.call('read',since=5,before=4,**args)
        self.assertEqual(len(self.call('inbox')['messages']),7)
        self.assertEqual(self.call('inbox')['messages'],[])

    def test_register_conflict_requires_valid_credentials(self):
        login_code = 401

        def respond(raw):
            op, body = next(iter(json.loads(raw).items()))
            if op == 'acc' or (op == 'login' and login_code == 401):
                self.pending.append({'ctrl': {'id': body['id'], 'code': 409 if op == 'acc' else 401}})
            else:
                self.send_packet(raw)

        self.socket.send.side_effect = respond
        with self.assertRaisesRegex(RuntimeError, '401'):
            self.call('register')
        login_code = 200
        self.assertEqual(self.call('register'), {'user': 'usrAlice', 'username': 'alice'})

    def test_read_overlapping_live_and_history(self):
        def respond(raw):
            op, body = next(iter(json.loads(raw).items()))
            if op == 'get' and body['what'] == 'data':
                for seq in (7, 8):
                    self.pending.append({'data': {'topic': body['topic'], 'seq': seq}})
            self.send_packet(raw)

        self.socket.send.side_effect = respond
        messages = self.call('read', topic='grpClass', limit=2)['messages']
        self.assertCountEqual([m['seq'] for m in messages], [7, 8])

    def test_inbox_membership_changed_during_read(self):
        code = 403

        def respond(raw):
            op, body = next(iter(json.loads(raw).items()))
            if op == 'get' and body['what'] == 'sub':
                self.assertEqual(body['topic'], 'me')
                rows = [{'topic': 'grpLost', 'seq': 4}, {'topic': 'grpClass', 'seq': 7},
                        {'topic': 'grpOld', 'deleted': 'yesterday'}]
                self.pending.append({'meta': {'id': body['id'], 'sub': rows}})
            elif op == 'get' and body['topic'] == 'grpLost':
                self.pending.append({'ctrl': {'id': body['id'], 'code': code}})
            else:
                self.send_packet(raw)

        self.socket.send.side_effect = respond
        self.assertEqual([c['topic'] for c in self.call('conversations')['conversations']],
                         ['grpLost', 'grpClass'])
        messages = self.call('inbox')['messages']
        self.assertEqual(len(messages), 7)
        self.assertEqual([b['topic'] for op, b in self.wire if op == 'note'], ['grpClass'])
        code = 500
        with self.assertRaisesRegex(RuntimeError, '500'):
            self.call('inbox')


if __name__ == '__main__':
    unittest.main()

