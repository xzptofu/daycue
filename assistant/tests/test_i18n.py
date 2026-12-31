import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from mailstep.desk import Desk
from mailstep.i18n import DEFAULT, LANGUAGES, MESSAGES, tr
from mailstep.services import Problem, analyze, local


class LanguageTests(unittest.TestCase):
    def test_catalogs_match(self):
        source = MESSAGES[DEFAULT]
        for lang, catalog in MESSAGES.items():
            self.assertEqual(source.keys(), catalog.keys(), lang)
            for key, value in source.items():
                self.assertTrue(catalog[key], (lang, key))
                if isinstance(value, str):
                    fields = r'\{\w+\}'
                    self.assertEqual(sorted(re.findall(fields, value)),
                                     sorted(re.findall(fields, catalog[key])), (lang, key))
            self.assertEqual([len(row) for row in catalog['mails']], [5, 5, 5, 3, 3, 3, 3, 3])
            self.assertEqual(len(catalog['sampleTasks']), 5)

    def test_language_persists_without_writing_tasks(self):
        sp = Mock()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'test.sqlite'
            first = Desk({'language': 'en'}, path, sp)
            try:
                self.assertEqual(first.snapshot()['language'], 'en')
                first.act({'action': 'language', 'language': 'ja'})
                for invalid in ['unlisted', [], None]:
                    with self.assertRaises(Problem):
                        first.act({'action': 'language', 'language': invalid})
            finally:
                first.db.close()
            second = Desk({}, path, sp)
            try:
                self.assertEqual(second.snapshot()['language'], 'ja')
                self.assertEqual(second.snapshot()['engine'], tr('ja', 'rule'))
            finally:
                second.db.close()
        self.assertFalse(sp.mock_calls)

    @patch('mailstep.services.request')
    def test_model_language(self, request):
        data = dict(title='Review', important=True, summary='Review the report', reason='Request')
        request.return_value = {'choices': [{'message': {'content': json.dumps(data)}}]}
        for lang, name in LANGUAGES.items():
            analyze({'subject': 'Example'}, {'enabled': True}, lang)
            system = request.call_args.args[3]['messages'][0]
            self.assertIn(name, system['content'])
            self.assertEqual(system['role'], 'system')

    def test_rules_keep_source(self):
        for lang, body in [('zh-CN', '请确认'), ('zh-TW', '請確認'), ('ja', 'ご確認ください'),
                           ('en', 'Please review')]:
            result = local({'subject': 'A', 'body': body}, lang)
            self.assertTrue(result['important'])
            self.assertEqual(result['summary'], body)
            self.assertIn(body[:2], result['reason'])

    @patch('mailstep.desk.scan')
    @patch('mailstep.desk.analyze_selected')
    def test_switch_keeps_existing_mail(self, analysis, scan):
        from datetime import date
        desk = Desk(dict(imap={}), ':memory:', Mock())
        self.addCleanup(desk.db.close)
        scan.return_value = [('id', date.today().isoformat(), dict(sender='A', subject='B', body='C'))]
        analysis.return_value = dict(important=True, reason='reason', title='Title', summary='Summary')
        desk.refresh()
        original = desk.snapshot()['mails']
        desk.act(dict(action='language', language='zh-TW'))
        self.assertEqual(original, desk.snapshot()['mails'])
        analysis.assert_called_once()
        scan.return_value = [('next', date.today().isoformat(), dict(sender='D', subject='E', body='F'))]
        desk.refresh()
        self.assertEqual(analysis.call_args.args[3], 'zh-TW')
        desk.sp.create.assert_not_called()
