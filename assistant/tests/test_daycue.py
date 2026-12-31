import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from tests.test_gmail import FakeGoogle, CLIENT, KEY
from worker import Assistant


class DaycueTests(TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.a = Assistant(Path(temp.name), KEY)
        self.addCleanup(self.a.desk.db.close)
        self.google = FakeGoogle()
        fake = patch('mailstep.gmail.google', side_effect=self.google)
        fake.start()
        self.addCleanup(fake.stop)
        self.a.gmail.install(CLIENT)

    def connect(self):
        _, cookie = self.a.gmail.start()
        uid, _ = self.a.gmail.finish(dict(state=self.a.gmail.pending['state'],code='test'),cookie)
        self.a.gmail.update(uid,True,'')
        self.a.desk.refresh()
        return uid

    def test_reconnect_restores_summaries_without_resubmitting(self):
        uid = self.connect()
        messages = self.a.snapshot()['mails']
        self.assertEqual(len(messages),1)
        self.a.gmail.remove(uid)
        self.a.desk.drop_gmail(uid)
        self.assertEqual(self.a.snapshot()['mails'],[])
        self.connect()
        self.assertEqual(len(self.a.snapshot()['mails']),1)
        self.assertEqual(len(self.google.gets),2)
        self.a.desk.refresh()
        self.assertEqual(len(self.google.gets),2)

    def test_approval_survives_disconnect(self):
        uid = self.connect()
        key = self.a.snapshot()['mails'][0]['id']
        self.a.command(dict(action='decision', id=key, state='added'))
        self.a.gmail.remove(uid)
        self.a.desk.drop_gmail(uid)
        self.connect()
        self.assertEqual(self.a.snapshot()['mails'][0]['state'],'added')
        self.assertNotIn('fixture-access',str(self.a.snapshot()))

    def test_external_source_is_rejected_before_refresh(self):
        from mailstep.services import Problem
        with patch.object(self.a, 'refresh') as refresh:
            with self.assertRaisesRegex(Problem, 'badRequest'):
                self.a.command(dict(action='source', source='legacy'))
            refresh.assert_not_called()
