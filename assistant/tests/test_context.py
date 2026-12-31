import base64
import io
import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from mailstep.context import WorkContext, preview, MAX_TEXT
from mailstep.providers import change
from mailstep.services import Problem
from tests.test_gmail import CLIENT, KEY, FakeGoogle, message
from worker import Assistant


def archive(entries):
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w', compression=zipfile.ZIP_DEFLATED) as z:
        for name, text in entries:
            z.writestr(name,text)
    return base64.b64encode(output.getvalue()).decode()


class ContextTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.app = Assistant(self.root, KEY)
        self.d = self.app.desk
        self.addCleanup(self.d.db.close)
        self.google = FakeGoogle()
        fake = patch('mailstep.gmail.google', side_effect=self.google)
        fake.start()
        self.addCleanup(fake.stop)
        self.app.gmail.install(CLIENT)
        self.uid = self.connect()
        self.google.address = 'other@example.org'
        self.other = self.connect()
        self.d.selection = dict(uid='acct',provider='chatgpt',model='gpt-6.1-terra',mailboxes=[self.uid,self.other])
        self.draft = dict(action='memorySave',text='Example project: Red Cedar.',enabled=True,confirm=True,
                          account='acct',boxes=[self.uid])

    def connect(self):
        _, cookie = self.app.gmail.start()
        key, _ = self.app.gmail.finish(dict(code='fake',state=self.app.gmail.pending['state']),cookie)
        self.app.gmail.update(key,True,'')
        return key

    def test_legacy_empty_and_off(self):
        self.assertFalse(self.app.snapshot()['context']['enabled'])
        self.app.command(dict(self.draft,enabled=False))
        self.assertFalse(self.d.context.for_mail(self.d.selection,self.uid))
        self.assertEqual(self.app.command(dict(action='memoryRead'))['text'],self.draft['text'])
        self.assertNotIn(self.draft['text'],str(self.app.snapshot()))
        self.assertFalse(self.app.snapshot()['pipeline']['calls'])
        if os.name=='posix':
            self.assertEqual(self.d.context.path.stat().st_mode & 0o777,0o600)

    def test_scope_validation(self):
        for change_set in (dict(confirm=False),dict(account='x'),dict(boxes=[]),dict(boxes=['unknown']),
                           dict(text='password: sample'),dict(text='x'*4001),dict(text='  ')):
            with self.assertRaises(Problem):
                self.app.command(dict(self.draft,**change_set))
        self.assertFalse(self.d.context.path.exists())

    def test_only_reviewed_inbox_in_model_input(self):
        result=json.dumps(dict(important=False,title='Review',summary='Feedback',reason='Notice'))
        with patch.object(self.app.chat,'complete',return_value=result) as call:
            self.app.command(self.draft)
            call.assert_not_called()
            self.d.refresh()
            for _ in range(2):
                self.assertTrue(self.d.process_one())
            self.assertEqual(call.call_count,2)
            profiles=[x.args[3].get('personal_context') for x in call.call_args_list]
            self.assertCountEqual(profiles,[None,self.draft['text']])
            for x in call.call_args_list:
                self.assertNotIn(self.draft['text'],x.args[2])
            self.assertNotIn(self.draft['text'],str(self.app.snapshot()))
            self.assertEqual(self.d.db.execute('SELECT count(*) FROM calls').fetchone()[0],2)
            self.google.messages['more']=message('more')
            self.d.refresh()
            self.app.command(dict(action='memoryDisable'))
            self.d.process_one()
            self.d.process_one()
            self.assertTrue(all('personal_context' not in x.args[3] for x in call.call_args_list[2:]))

    def test_account_change_revokes_and_delete(self):
        self.app.command(self.draft)
        path=self.d.context.path
        self.assertEqual(WorkContext(path).for_mail(self.d.selection,self.uid),self.draft['text'])
        self.assertFalse(WorkContext(path).for_mail(dict(self.d.selection,uid='other'),self.uid))
        change(self.d,dict(self.d.selection,uid='other'))
        self.assertFalse(WorkContext(path).profile['enabled'])
        with self.assertRaises(Problem):
            self.app.command(dict(action='memoryDelete'))
        self.app.command(dict(action='memoryDelete',confirm=True))
        self.assertFalse(path.exists())

    def test_preview_only(self):
        encoded=archive([('work/summary.md','项目 A'),('notes.txt','check'),('../outside.md','no'),
                         ('__MACOSX/._1.md','no'),('chats.json','no')])
        parsed=self.app.command(dict(action='memoryPreview',extension='.zip',encoded=encoded))
        self.assertEqual([x['text'] for x in parsed['parts']],['项目 A','check'])
        self.assertFalse(self.d.context.path.exists())
        self.assertEqual(preview('77u/YWJj','.md')[0]['text'],'abc')
        for data in (archive([('doc.md','x'*(MAX_TEXT+1))]),archive([('a.json','a')]),'abc'):
            with self.assertRaises(Problem):
                preview(data,'.zip')
