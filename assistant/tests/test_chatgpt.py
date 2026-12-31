import io
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

from mailstep.chatgpt import ChatGPT, DIRECT, DYNAMIC, ISSUER, RESOURCE, stream_text
from mailstep.desk import Desk
from mailstep.providers import configure
from mailstep.services import Problem
from mailstep.vault import Vault

KEY = b'k' * 32


class MockOpenAI:
    def __init__(self):
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.nonce = ''
        self.fields = {}
        self.scopes = 'resource.invoke ' + DIRECT
        self.refreshes = 0
        self.requests = []
        self.fail = False

    def __call__(self, url, **kwargs):
        if url.endswith('/openid-configuration'):
            return dict(issuer=ISSUER, jwks_uri=ISSUER+'/keys', revocation_endpoint=ISSUER+'/revoke')
        if url.endswith('/keys'):
            jwk = jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key(), as_dict=True)
            return {'keys': [dict(jwk, kid='test')]}
        if url.endswith('/token'):
            fields = kwargs['form']
            assert fields['resource'] == RESOURCE
            assert fields['client_id'] == 'issued'
            now = int(time.time())
            data = dict(token_type='Bearer', expires_in=3600, scope=self.scopes, access_token='mock-secret',
                        refresh_token='mock-renew')
            if fields['grant_type'] == 'refresh_token':
                self.refreshes += 1
                return dict(data, refresh_token='rotated')
            claims = dict(sub='123', exp=now+300, iat=now, aud='issued', nonce=self.nonce,
                          iss=ISSUER, email='user@example.test')
            claims.update(self.fields)
            return dict(data, id_token=jwt.encode(claims, self.key, algorithm='RS256', headers={'kid': 'test'}))
        if url.endswith('/models'):
            return {'models': [dict(slug='example', visibility='list'), dict(slug='hidden', visibility='hide')]}
        if url.endswith('/responses'):
            self.requests.append(kwargs)
            if self.fail:
                raise Problem('planLimit')
            return json.dumps(dict(title='Check copy', summary='Review copy', reason='A request', important=True))
        if url.endswith('/revoke'):
            return None
        raise AssertionError(url)


class PlanTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'test.json'
        self.callback = 'http://127.0.0.1:8765/auth/callback'
        self.client = ChatGPT(self.path, self.callback, Vault(KEY))
        self.backend = MockOpenAI()
        mock = patch('mailstep.chatgpt.fetch', side_effect=self.backend)
        self.calls = mock.start()
        self.addCleanup(mock.stop)
        self.desk = Desk(dict(imap={'user': 'test'}), ':memory:', Mock(), self.client)
        self.addCleanup(self.desk.db.close)
        self.desk.sp.tasks.return_value = []

    def begin(self, uid=''):
        url, self.cookie = self.client.start(uid)
        params = parse_qs(urlsplit(url).query)
        self.assertEqual(params['redirect_uri'], [self.callback])
        self.assertEqual(params['code_challenge_method'], ['S256'])
        self.assertNotIn('code_verifier', params)
        self.assertEqual(params['client_id'], ['issued' if uid else DYNAMIC])
        self.assertEqual('agent_name_hint' in params, not uid)
        self.backend.nonce = params['nonce'][0]
        return dict(code='test', state=params['state'][0], client_id='issued')

    def login(self):
        query = self.begin()
        uid, status = self.client.finish(query, self.cookie)
        self.assertEqual(status, 'welcome')
        self.assertEqual(self.client.catalog(uid), [dict(id='example', name='example')])
        return uid

    def test_callback_binding_and_replay(self):
        query = self.begin()
        for invalid, cookie in [(query, 'another'), (dict(query, state='bad'), self.cookie)]:
            with self.assertRaises(Problem):
                self.client.finish(invalid, cookie)
        self.calls.assert_not_called()
        self.client.finish(query, self.cookie)
        with self.assertRaises(Problem):
            self.client.finish(query, self.cookie)

    def test_decline_and_timeout(self):
        query = self.begin()
        with self.assertRaisesRegex(Problem, 'loginCancelled'):
            self.client.finish(dict(query, error='access_denied'), self.cookie)
        query = self.begin()
        self.client.attempt['until'] = 0
        with self.assertRaises(Problem):
            self.client.finish(query, self.cookie)
        self.calls.assert_not_called()

    def test_oidc_claims(self):
        for bad in [dict(aud='other'), dict(iss='other'), dict(nonce='wrong'), dict(exp=1)]:
            self.backend.fields = bad
            query = self.begin()
            with self.assertRaisesRegex(Problem, 'identityError'):
                self.client.finish(query, self.cookie)
        self.assertEqual(self.client.public(), [])

    def test_no_grant(self):
        self.backend.scopes = 'openid email'
        query = self.begin()
        uid, status = self.client.finish(query, self.cookie)
        self.assertEqual(status, 'noPermission')
        with self.assertRaisesRegex(Problem, 'noPermission'):
            self.client.catalog(uid)
        self.assertFalse(self.backend.requests)

    def test_session_rotation_and_logout(self):
        uid = self.login()
        if os.name == 'posix':
            self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.client.accounts[uid]['expires'] = time.time()
        self.client.authorize(uid)
        self.client.authorize(uid)
        self.assertEqual(self.backend.refreshes, 1)
        saved = ChatGPT(self.path, self.callback, Vault(KEY))
        self.assertEqual(saved.accounts[uid]['refresh_token'], 'rotated')
        self.assertNotIn('mock-secret', json.dumps(self.desk.snapshot()))
        self.client.logout(uid)
        self.assertNotIn('rotated', self.path.read_text())
        self.assertNotIn('mock-secret', self.path.read_text())
        query = self.begin(uid)
        query.pop('client_id')
        self.assertEqual(self.client.finish(query, self.cookie), (uid, 'connected'))

    def test_reauth_identity(self):
        uid = self.login()
        self.backend.fields = dict(sub='unrelated')
        query = self.begin(uid)
        with self.assertRaises(Problem):
            self.client.finish(query, self.cookie)
        self.assertEqual(self.client.accounts[uid]['sub'], '123')

    def test_explicit_consent_and_fallback(self):
        uid = self.login()
        data = dict(action='provider', uid=uid, model='example', provider='chatgpt')
        with self.assertRaisesRegex(Problem, 'consentNeeded'):
            configure(self.desk, data)
        self.assertFalse(self.backend.requests)
        configure(self.desk, dict(data, action='test', confirm=True))
        self.assertEqual(self.desk.selection['provider'], 'local')
        body = self.backend.requests[-1]['body']
        self.assertTrue(body['stream'])
        self.assertIs(body['store'], False)
        self.assertNotIn('tools', body)
        self.assertIn('example.org', body['input'][0]['content'])
        configure(self.desk, dict(data, consent=True))
        self.backend.fail = True
        mail = dict(sender='a', subject='b', body='Please review')
        with patch('mailstep.desk.scan', return_value=[(str(i), '2099-01-01', mail) for i in range(3)]):
            self.desk.refresh()
        self.assertEqual(self.desk.selection, dict(provider='local', paused='planLimit'))
        self.assertEqual(len(self.backend.requests), 2)
        self.desk.sp.create.assert_not_called()

    def test_terra_low_for_both_mail_and_sample(self):
        uid = self.login()
        self.client.models[uid].add('gpt-6.1-terra')
        choice = dict(uid=uid, provider='chatgpt', model='gpt-6.1-terra')
        configure(self.desk, dict(choice, action='test', confirm=True))
        configure(self.desk, dict(choice, action='provider', consent=True))
        self.desk.import_mail('fake', '2099-01-01', dict(sender='a',subject='b',body='c'))
        self.assertEqual(len(self.backend.requests), 2)
        for req in self.backend.requests:
            self.assertEqual(req['body']['model'], 'gpt-6.1-terra')
            self.assertEqual(req['body']['reasoning'], {'effort': 'low'})
        self.assertIn('Terra · Low', self.desk.snapshot()['engine'])

    def test_sse(self):
        partial = b'data: {"type":"response.output_text.delta","delta":"test"}\n\n'
        with self.assertRaises(Problem):
            stream_text(io.BytesIO(partial))
        final = b'data: {"type":"response.completed","response":{"status":"completed"}}\n\n'
        self.assertEqual(stream_text(io.BytesIO(partial+final)), 'test')
        failed = b'data: {"type":"response.failed","response":{"error":{"code":"subscription_sharing_usage_limit_exceeded"}}}\n\n'
        with self.assertRaisesRegex(Problem, 'planLimit'):
            stream_text(io.BytesIO(partial+failed))

class EffortTests(unittest.TestCase):
    def test_account_specific_levels(self):
        from mailstep.providers import options
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as base:
            client=ChatGPT(Path(base)/'test.json','http://127.0.0.1/',Vault(KEY))
            with patch.object(client,'authorize',return_value='fixture'),patch('mailstep.chatgpt.fetch') as fetch:
                fetch.return_value={'models':[dict(slug='test',visibility='list',supported_reasoning_levels=[{'effort':'low'},{'effort':'high'}],default_reasoning_level='low')]}
                self.assertEqual(client.catalog('u')[0]['efforts'],['low','high'])
                data=dict(provider='chatgpt',uid='u',model='test',effort='ultra')
                with self.assertRaises(Problem):
                    options(SimpleNamespace(chat=client),data)
                client.complete('u','test','prompt',{},'high')
                self.assertEqual(fetch.call_args.kwargs['body']['reasoning'],{'effort':'high'})
