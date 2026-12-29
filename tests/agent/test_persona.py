"""Offline checks for the interview, DSH prompt and AgentSoul isolation."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from emuvista.agentsoul import AgentSoul, checkpoint
from emuvista.persona import createpersonas, interview, InterviewError


class InterviewTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.roster = root / 'personas.json'
        self.seeds = root / 'seeds.json'
        self.output = root / 'interviews'
        self.model_settings = {'LLM_MODEL': 'mock-interview'}
        self.uid = '4de4ceb9-78be-4d9b-8236-6d080b70d1f9'
        self.persona = {'id': self.uid, 'name': 'Alice', 'background': 'A cook',
                       'accounts': {'password': 'private-credential'}}
        self.roster.write_text(json.dumps({'personas': [self.persona]}))
        self.seeds.write_text(json.dumps({self.uid: 'story.txt'}))
        (root / 'story.txt').write_text('I trained as a cook.')

    def complete(self, prompt, data):
        self.assertNotIn('private-credential', str(data))
        if prompt == interview.RESPONDENT:
            return 'A long answer about training as a cook.'
        if prompt == interview.REVIEWER:
            return '{"accepted":true,"note":"","reason":""}'
        self.assertEqual(len(data['accepted_turns']), 6)
        return json.dumps({
            'overview': [{'text': 'Values fresh food', 'sources': ['q001']}],
            'topics': [{'id': 'cooking', 'title': 'Cooking', 'description': 'Food', 'related': [],
                        'entries': [{'text': 'Took a cooking class', 'kind': 'experience', 'sources': ['q002']},
                                    {'text': 'Likes fruit', 'kind': 'self-knowledge', 'sources': ['q003']}]}],
        })

    def generate(self):
        with patch.object(interview, 'completion_client', return_value=self.complete):
            persona, = createpersonas(self.roster, self.output, seed_manifest=self.seeds,
                                      model_settings=self.model_settings)
        return persona

    def test_personal_archive_and_resume(self):
        persona = self.generate()
        self.assertEqual(persona['overview'], ['Values fresh food'])
        directory = Path(persona['interview'])
        self.assertIn('../../raw/interview.md#q003', (directory / 'wiki/topics/cooking.md').read_text())
        self.assertIn('## Q003', (directory / 'raw/interview.md').read_text())
        with patch.object(interview, 'completion_client', return_value=Mock(side_effect=AssertionError)):
            self.assertEqual(createpersonas(self.roster, self.output, seed_manifest=self.seeds,
                                            model_settings=self.model_settings), [persona])
        self.assertEqual(createpersonas(self.roster, self.output), [persona])
        self.persona['background'] = 'Changed'
        self.roster.write_text(json.dumps({'personas': [self.persona]}))
        with self.assertRaises(InterviewError):
            createpersonas(self.roster, self.output)

    def test_interview_only_in_resident_prompt(self):
        from emuvista.services.AgentService.AgentServer import DshAgentServer
        from emuvista.services.AgentService.AgentTemplates import CONFIG, ROOT

        persona = self.generate()
        persona.update(knowledge={'food': 'Fresh apples'}, possessions={'kitchen': 'A kettle'})
        server = DshAgentServer({}).setPersona(persona)
        node = Mock()
        server.install(node)
        files = dict(call.args for call in node.setFile.call_args_list)
        prompt = files[ROOT + '/framework/dsh.yml']
        self.assertIn('Values fresh food', prompt)
        self.assertIn('Fresh apples', prompt)
        self.assertIn('A kettle', prompt)
        self.assertNotIn('Took a cooking class', prompt)
        installed = {call.args[1] for call in node.importFile.call_args_list}
        self.assertIn(ROOT + '/persona/wiki/topics/cooking.md', installed)
        self.assertIn(ROOT + '/persona/raw/interview.md', installed)
        self.assertNotIn(ROOT + '/persona/persona.json', installed)
        self.assertNotIn(ROOT + '/persona/memory.py', installed)

        config = json.loads(files[CONFIG])
        self.assertEqual(config['persona'], self.persona)
        settings = config['soul']
        self.assertEqual(set(settings), {'resident', 'checkpoint'})
        self.assertEqual(settings['resident'], self.uid)
        settings['checkpoint'] = str(self.output / 'soul.json')
        soul = AgentSoul(Mock())
        soul.load(settings)
        soul.advance('08:00')
        self.assertEqual(checkpoint.snapshot(soul)['memory']['bank']['units'], [])
        soul.save(settings, {})
        saved = Path(settings['checkpoint']).read_text()
        for text in ('Values fresh food', 'Took a cooking class', 'Likes fruit', 'private-credential'):
            self.assertNotIn(text, saved)

        # An old experiment may already have imported the interview into its memory.
        path = Path(settings['checkpoint'])
        path.write_text(json.dumps({**json.loads(saved), 'interview_sha256': 'previous'}))
        with self.assertRaisesRegex(ValueError, 'fresh state directory'):
            AgentSoul(Mock()).load(settings)
