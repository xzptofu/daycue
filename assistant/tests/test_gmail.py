import base64
import json
import os
import tempfile
import time
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

from mailstep.desk import Desk
from mailstep.gmail import Gmail, SCOPE, TOKEN, REVOKE, API, parse_message, gmail_key, allowed_sender
from mailstep.providers import configure
from mailstep.services import Problem, local
from mailstep.vault import Vault

CLIENT = {'installed': {'client_id':'demo.apps.googleusercontent.com', 'client_secret':'fixture-client'}}
CALLBACK = 'http://127.0.0.1:8765/'
KEY = b'k' * 32


def mime(kind, text, **fields):
    encoded = base64.urlsafe_b64encode(text.encode()).decode().rstrip('=')
    return dict(mimeType=kind, body=dict(data=encoded), **fields)


def message(mid, received=None):
    stamp = int((received or datetime.now()).timestamp()*1000)
    return dict(id=mid, threadId='thread1', labelIds=['INBOX','UNREAD'], internalDate=str(stamp),
                payload=dict(mimeType='multipart/mixed',
                             headers=[dict(name='From', value='Alex <alex@example.org>'),
                                      dict(name='Subject', value='Confirm delivery')],
                             parts=[mime('text/plain','sensitive attachment',filename='notes.txt'),
                                    mime('text/html','<b>HTML</b>'),mime('text/plain','Please reply today')]))


class FakeGoogle:
    def __init__(self):
        self.address = 'first@example.org'
        self.messages = {'first':message('first')}
        self.scope = SCOPE
        self.gets = []
        self.calls = []

    def __call__(self, url, *, form=None, token=None):
        self.calls.append((url,form))
        if url == TOKEN:
            return dict(access_token='fixture-access',refresh_token='fixture-refresh',scope=self.scope,expires_in=3600)
        if url == REVOKE:
            return {}
        assert url.startswith(API) and token == 'fixture-access' and not form
        if url == API+'profile':
            return dict(emailAddress=self.address)
        args = parse_qs(urlsplit(url).query)
        if url.startswith(API+'messages?'):
            assert args['labelIds']==['INBOX']
            assert 'after:' in args['q'][0] and 'before:' in args['q'][0]
            if 'pageToken' not in args:
                return dict(messages=[],nextPageToken='second-page')
            return {'messages':[dict(id=mid) for mid in self.messages]}
        mid = urlsplit(url).path.rsplit('/',1)[-1]
        self.gets.append(mid)
        return self.messages[mid]


class GmailTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.gmail = Gmail(self.folder/'gmail.json', CALLBACK, Vault(KEY))
        self.gmail.install(CLIENT)
        self.fake = FakeGoogle()
        endpoint = patch('mailstep.gmail.google',side_effect=self.fake)
        endpoint.start()
        self.addCleanup(endpoint.stop)
        self.desk = Desk({}, ':memory:', gmail=self.gmail)
        self.addCleanup(self.desk.db.close)

    def begin(self, uid=''):
        url, self.cookie = self.gmail.start(uid)
        params = parse_qs(urlsplit(url).query)
        self.assertEqual(params['scope'], [SCOPE])
        self.assertEqual(params['redirect_uri'],[CALLBACK])
        self.assertEqual(params['code_challenge_method'],['S256'])
        self.assertNotIn('client_secret',params)
        return dict(code='fake',state=params['state'][0])

    def connect(self):
        query = self.begin()
        uid, _ = self.gmail.finish(query, self.cookie)
        self.gmail.update(uid,True,'')
        return uid

    def test_auth_and_privacy(self):
        with self.assertRaises(Problem):
            self.gmail.install({'web':CLIENT['installed']})
        query = self.begin()
        for q,c in [(query,'wrong'),(dict(query,state='wrong'),self.cookie)]:
            with self.assertRaises(Problem):
                self.gmail.finish(q,c)
        self.assertFalse(self.fake.calls)
        uid, _ = self.gmail.finish(query, self.cookie)
        with self.assertRaises(Problem):
            self.gmail.finish(query,self.cookie)
        self.assertFalse(self.gmail.active(uid))
        self.desk.refresh()
        self.assertFalse(self.fake.gets)
        self.assertNotIn('fixture-',json.dumps(self.desk.snapshot()))
        if os.name=='posix':
            self.assertEqual(self.gmail.path.stat().st_mode & 0o777,0o600)
        self.assertEqual(Gmail(self.gmail.path,CALLBACK,Vault(KEY)).public(),self.gmail.public())

    def test_denial_and_mismatched_account(self):
        query = self.begin()
        with self.assertRaisesRegex(Problem,'loginCancelled'):
            self.gmail.finish(dict(query,error='access_denied'),self.cookie)
        self.fake.scope = 'openid'
        with self.assertRaisesRegex(Problem,'googleDenied'):
            self.connect()
        self.fake.scope = SCOPE
        uid = self.connect()
        self.fake.address = 'second@example.org'
        query = self.begin(uid)
        with self.assertRaisesRegex(Problem,'identityError'):
            self.gmail.finish(query,self.cookie)
        self.assertEqual(len(self.gmail.public()['boxes']),1)

    def test_paging_dedup_scope_and_snooze(self):
        uid = self.connect()
        self.fake.address='second@example.org'
        other = self.connect()
        self.fake.messages['old']=message('old',datetime.now()-timedelta(days=1))
        self.fake.messages['archived']=dict(message('archived'),labelIds=[])
        for _ in range(2):
            self.desk.refresh()
        self.assertEqual(self.fake.gets.count('first'),2)
        rows = self.desk.snapshot()['mails']
        self.assertEqual({r['source'] for r in rows},{uid,other})
        self.assertEqual(len(rows),2)
        self.assertEqual(rows[0]['category'],'reply')
        self.assertNotIn('sensitive attachment', str(rows))
        key = gmail_key(uid,'first')
        self.desk.act(dict(action='later',id=key))
        self.assertIn('later',[m['state'] for m in self.desk.snapshot()['mails']])
        self.desk.db.execute('UPDATE mail SET resume=0')
        self.assertEqual([m['state'] for m in self.desk.snapshot()['mails']],['pending','pending'])
        self.desk.act(dict(action='ignore',id=key))
        self.desk.refresh()
        self.assertIn('ignored',[m['state'] for m in self.desk.snapshot()['mails']])
        self.gmail.remove(uid)
        self.desk.drop_gmail(uid)
        self.assertEqual([r['source'] for r in self.desk.snapshot()['mails']],[other])

    @patch('mailstep.providers.analyze')
    def test_ai_per_account_and_sender(self, model):
        self.desk.chat = Mock()
        self.desk.cfg['ai'] = dict(key='test')
        first = self.connect()
        self.fake.address='second@example.org'
        second = self.connect()
        model.side_effect=lambda mail,*args:local(mail)
        self.desk.refresh()
        model.assert_not_called()
        configure(self.desk,dict(action='provider',provider='api',mailboxes=[first],consent=True))
        self.fake.messages['new']=message('new')
        self.desk.refresh()
        model.assert_called_once()
        self.assertEqual(set(model.call_args.args[0]),{'sender','subject','body'})
        self.gmail.update(first,True,'@example.org')
        self.fake.messages['again']=message('again')
        self.desk.refresh()
        model.assert_called_once()
        self.assertNotIn(second,self.desk.selection['mailboxes'])
        self.assertFalse(allowed_sender('Name <Alex@example.org>', ['alex@example.org']))
        self.assertTrue(allowed_sender('Alex@notexample.org', ['@example.org']))

    def test_auto_refresh(self):
        uid = self.connect()
        self.gmail.active(uid)['expires']=0
        self.desk.refresh()
        self.assertTrue(any(url==TOKEN and data.get('grant_type')=='refresh_token' for url,data in self.fake.calls))

    def test_html(self):
        item = message('test')
        item['payload']['parts']=[mime('text/html','<style>no</style><p>你好</p><script>ignore</script>')]
        self.assertEqual(parse_message(item)['body'],'你好')


class EmptyInboxTests(unittest.TestCase):
    def test_empty_inbox_partial_response(self):
        with tempfile.TemporaryDirectory() as folder:
            gmail = Gmail(Path(folder)/'gmail.json', CALLBACK, Vault(KEY))
            desk = Desk({}, ':memory:', gmail=gmail)
            self.addCleanup(desk.db.close)
            gmail.data['accounts']['test'] = dict(email='test@example.org',enabled=True,
                                                  access='fixture',expires=time.time()+3600)
            def serve(req, timeout):
                fields = parse_qs(urlsplit(req.full_url).query)['fields'][0].split(',')
                response = Mock()
                response.read.return_value = (b'{"resultSizeEstimate":0}'
                                              if 'resultSizeEstimate' in fields else b'')
                return unittest.mock.MagicMock(__enter__=Mock(return_value=response))
            with patch('mailstep.gmail.urllib.request.build_opener') as opener:
                opener.return_value.open.side_effect = serve
                desk.refresh()
                self.assertNotIn('warning',gmail.status['test'])
                self.assertIn('synced',gmail.status['test'])
                self.assertEqual(desk.snapshot()['mails'],[])
                opener.return_value.open.side_effect = TimeoutError()
                desk.refresh()
                self.assertEqual(gmail.status['test']['warning'],'googleFailed')
