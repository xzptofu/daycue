import io
import json
import tempfile
import threading
import time
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from worker import Assistant
from mailstep.services import Problem
from mailstep.chatgpt import stream_text
from tests.test_gmail import FakeGoogle, CLIENT, KEY, message


class PipelineTests(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.a = Assistant(self.root, KEY)
        self.d = self.a.desk
        self.addCleanup(self.d.db.close)
        self.g = FakeGoogle()
        self.a.gmail.install(CLIENT)
        self.fake = patch('mailstep.gmail.google',side_effect=self.g)
        self.fake.start()
        self.addCleanup(self.fake.stop)
        self.uid = self.connect()
        self.d.selection = dict(provider='chatgpt', uid='test', model='gpt-6.1-terra',mailboxes=[self.uid])
        self.model = patch.object(self.a.chat,'complete',side_effect=self.complete)
        self.calls = self.model.start()
        self.addCleanup(self.model.stop)

    def complete(self,*args):
        self.a.chat.usage.current=dict(input_tokens=21,output_tokens=8)
        return json.dumps(dict(important=False,category='notice',title='AI title',summary='AI summary',reason='notice'))

    def connect(self):
        _,cookie=self.a.gmail.start()
        uid,_=self.a.gmail.finish(dict(code='ok',state=self.a.gmail.pending['state']),cookie)
        self.a.gmail.update(uid,True,'')
        return uid

    def test_sync_and_reanalysis(self):
        self.d.refresh()
        self.calls.assert_not_called()
        item=self.a.snapshot()['mails'][0]
        self.assertEqual(item['job']['status'],'queued')
        self.assertTrue(self.d.process_one())
        self.d.refresh()
        self.assertFalse(self.d.process_one())
        self.assertEqual(self.a.snapshot()['pipeline']['inputs'],21)
        self.a.command(dict(action='decision',state='added',id=item['id']))
        self.assertEqual(self.d.enqueue('remaining',confirm=True),0)
        self.assertEqual(self.d.enqueue('today',confirm=True),1)
        self.assertEqual(self.d.enqueue('single',item['id'],True),0)
        self.assertTrue(self.d.process_one())
        self.assertEqual(self.a.snapshot()['mails'][0]['state'],'added')
        self.assertEqual(self.calls.call_count,2)

    def test_legacy_without_message_id_or_body(self):
        self.d.settings(dict(minutes=2,automatic=False))
        self.d.refresh()
        self.d.db.execute('DELETE FROM jobs')
        self.d.memory.clear()
        self.assertEqual(self.d.enqueue('remaining',confirm=True),1)
        self.d.process_one()
        self.assertEqual(self.calls.call_args.args[3]['body'],'Please reply today')
        self.assertEqual(self.a.snapshot()['mails'][0]['method'],'chatgpt')

    def test_privacy_rechecked_after_pause(self):
        self.d.pause('manualPause')
        self.d.refresh()
        self.assertFalse(self.d.process_one())
        self.a.gmail.update(self.uid,True,'@example.org')
        self.d.pause('')
        self.d.process_one()
        self.calls.assert_not_called()
        self.assertEqual(self.a.snapshot()['mails'][0]['job']['status'],'excluded')
        self.assertEqual(self.d.enqueue('today',confirm=True),0)

    def test_retry_and_limit(self):
        self.d.refresh()
        self.calls.side_effect=Problem('planUnavailable')
        for _ in range(3):
            self.d.db.execute('UPDATE jobs SET due=0')
            self.d.process_one()
        self.assertEqual(self.a.snapshot()['mails'][0]['job']['status'],'failed')
        self.assertEqual(self.calls.call_count,3)
        self.assertFalse(self.d.process_one())
        self.calls.side_effect=Problem('planLimit')
        self.assertEqual(self.d.enqueue('retry',confirm=True),1)
        self.d.process_one()
        self.assertEqual(self.d.paused,'planLimit')
        self.assertEqual(self.d.selection['provider'],'chatgpt')
        self.assertEqual(self.a.snapshot()['mails'][0]['method'],'local')

    def test_concurrent_refresh(self):
        started,release=threading.Event(),threading.Event()
        scan=self.a.gmail.scan
        def slow(uid,*args):
            if uid==self.uid:
                started.set()
                release.wait(3)
            yield from scan(uid,*args)
        with patch.object(self.a.gmail,'scan',side_effect=slow):
            self.a.refresh()
            self.assertTrue(started.wait(2))
            self.g.address='second@example.org'
            self.connect()
            self.a.refresh()
            release.set()
            for _ in range(200):
                if not self.d.sync_running:
                    break
                time.sleep(.01)
            self.assertEqual(len(self.a.snapshot()['mails']),2)
            self.assertEqual(len(self.g.gets),2)

    def test_restart_recovery(self):
        self.d.refresh()
        self.d.db.execute("UPDATE jobs SET status='running'")
        other=Assistant(self.root, KEY)
        self.addCleanup(other.desk.db.close)
        self.assertEqual(other.snapshot()['mails'][0]['job']['error'],'interrupted')

    def test_stream_usage(self):
        data=b'data: {"type":"response.output_text.delta","delta":"ok"}\n\ndata: {"type":"response.completed","response":{"status":"completed","usage":{"input_tokens":10,"output_tokens":5}}}\n\n'
        usage={}
        self.assertEqual(stream_text(io.BytesIO(data),usage),'ok')
        self.assertEqual(usage,dict(input_tokens=10,output_tokens=5))

    def test_effective_settings_persist(self):
        self.d.settings(dict(minutes=12,automatic=False))
        self.d.pause('manualPause')
        other=Assistant(self.root, KEY)
        self.addCleanup(other.desk.db.close)
        stats=other.snapshot()['pipeline']
        self.assertEqual(stats['minutes'],12)
        self.assertFalse(stats['automatic'])
        self.assertEqual(stats['paused'],'manualPause')

    def test_single_and_batch_stay_within_confirmation(self):
        self.g.messages['new']=message('new')
        self.d.settings(dict(minutes=5,automatic=False))
        self.d.refresh()
        keys=[m['id'] for m in self.a.snapshot()['mails']]
        with self.assertRaises(Problem):
            self.d.enqueue('today')
        self.assertEqual(self.d.enqueue('today',confirm=True,ids=[keys[0]]),1)
        self.assertEqual(self.d.enqueue('single',keys[0],True),0)
        self.assertEqual(self.d.enqueue('single',keys[1],True),1)
        self.assertTrue(self.d.process_one())
        self.assertTrue(self.d.process_one())
        self.assertFalse(self.d.process_one())
        self.assertEqual(self.calls.call_count,2)
