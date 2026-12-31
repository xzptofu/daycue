import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from email.message import EmailMessage
from unittest.mock import Mock, patch

from mailstep.desk import Desk, account_id
from mailstep.services import Problem, Super, analyze, decode, imap_day, scan

MAIL = dict(subject='评审', sender='team@example.com', body='请确认明天的安排')
STAMP = date.today().isoformat() + 'T09:00:00+08:00'
APPROVE = dict(action='approve', id='one', confirm=True, title='确认 #明天 +评审')


class TestMail(unittest.TestCase):
    def test_html_and_attachments(self):
        msg = EmailMessage()
        msg['Subject'] = '进度确认'
        msg.set_content('<head><style>hide</style></head><p>请确认</p><script>hidden</script>', subtype='html')
        msg.add_attachment(b'private', maintype='application', subtype='octet-stream', filename='notes.txt')
        data = decode(msg.as_bytes())
        self.assertEqual(data['subject'], '进度确认')
        self.assertEqual(data['body'], '请确认')

    @patch('mailstep.services.imaplib.IMAP4_SSL')
    def test_readonly_timezone_and_incremental(self, imap):
        box = imap.return_value.__enter__.return_value
        box.select.return_value = ('OK', [b'2'])
        box.response.return_value = ('UIDVALIDITY', [b'7'])
        today = date.today()
        def metadata(uid, d):
            stamp = datetime.combine(d, datetime.min.time()).astimezone().strftime('%z')
            return f'1 (UID {uid} INTERNALDATE "{imap_day(d)} 00:00:00 {stamp}")'.encode()
        box.uid.side_effect = [('OK', [b'1 2']),
                               ('OK', [metadata(1, today-timedelta(days=1)), metadata(2, today)]),
                               ('OK', [(b'', b'Subject: Hello\r\n\r\nbody')])]
        cfg = dict(user='user', password='pass', host='example.com')
        rows = list(scan(cfg, set(), today))
        self.assertEqual(len(rows), 1)
        box.select.assert_called_once_with('INBOX', readonly=True)
        self.assertIn('BODY.PEEK', box.uid.call_args.args[2])
        self.assertEqual(box.uid.call_args.args[1], b'2')
        box.uid.side_effect = [('OK', [b'2'])]
        self.assertEqual(list(scan(cfg, {rows[0][0]}, today)), [])
        self.assertNotEqual(account_id(cfg), account_id(dict(cfg, user='other')))

    @patch('mailstep.services.request')
    def test_ai_requires_opt_in(self, api):
        for cfg in ({}, {'key': 'secret'}, {'enabled': 'false'}):
            self.assertTrue(analyze(MAIL, cfg)['important'])
        api.assert_not_called()
        with self.assertRaises(Problem):
            analyze(MAIL, dict(enabled=True, base_url='http://example.com'))
        api.assert_not_called()

    @patch('mailstep.services.request')
    def test_model_has_no_actions(self, api):
        out = dict(important=True, title='确认会议', summary='请确认', reason='待回复', action='approve')
        api.return_value = {'choices': [{'message': {'content': json.dumps(out)}}]}
        result = analyze(MAIL, dict(enabled=True, key='abc'))
        self.assertNotIn('action', result)
        payload = api.call_args.args[3]
        self.assertIs(payload['store'], False)
        self.assertNotIn('tools', payload)
        out['important'] = 'true'
        api.return_value = {'choices': [{'message': {'content': json.dumps(out)}}]}
        with self.assertRaises(ValueError):
            analyze(MAIL, dict(enabled=True))

    @patch('mailstep.services.request')
    def test_sp_transport(self, request):
        sp = Super('token')
        request.return_value = dict(ok=True, data=[dict(id='id', title='test', isDone=True)])
        self.assertTrue(sp.tasks()[0]['done'])
        request.return_value = dict(ok=True, data=dict(todayStr='2026-01-01'))
        sp.create('test', sp.day(), '')
        url, _, method, data = request.call_args.args
        self.assertEqual((url, method), ('http://127.0.0.1:3876/tasks', 'POST'))
        self.assertTrue(data['isIgnoreShortSyntax'])
        self.assertEqual(data['dueDay'], '2026-01-01')
        sp.toggle('id', False)
        self.assertEqual(request.call_args.args[2:], ('PATCH', {'isDone': False}))


class TestApproval(unittest.TestCase):
    def setUp(self):
        self.sp = Mock()
        self.sp.tasks.return_value = []
        self.sp.day.return_value = '2026-01-01'
        self.desk = Desk(dict(imap={}), ':memory:', self.sp)
        self.addCleanup(self.desk.db.close)
        source = patch('mailstep.desk.scan', return_value=[('one', STAMP, MAIL)])
        self.scan = source.start()
        self.addCleanup(source.stop)
        self.desk.refresh()

    def status(self):
        return self.desk.snapshot()['mails'][0]['state']

    def test_approval_required(self):
        self.assertEqual(self.status(), 'pending')
        for change in (dict(confirm=False), dict(confirm=1), dict(title='  '),
                       dict(action='manual'), dict(id='missing')):
            with self.assertRaises(Problem):
                self.desk.act(dict(APPROVE, **change))
        self.desk.act(dict(action='ignore', id='one'))
        self.desk.refresh()
        self.assertEqual(self.status(), 'ignored')
        with self.assertRaises(Problem):
            self.desk.act(APPROVE)
        self.sp.create.assert_not_called()
        self.desk.act(dict(action='suggest', id='one'))
        self.desk.act(APPROVE)
        self.sp.create.assert_called_once_with(APPROVE['title'], '2026-01-01', '')

    def test_concurrent_approvals(self):
        def click(_):
            try:
                self.desk.act(APPROVE)
                return 1
            except Problem:
                return 0
        with ThreadPoolExecutor(max_workers=3) as pool:
            self.assertEqual(sum(pool.map(click, range(6))), 1)
        self.sp.create.assert_called_once()
        self.assertEqual(self.status(), 'added')

    def test_timeout_never_retried(self):
        self.sp.create.side_effect = TimeoutError()
        with self.assertRaises(Problem):
            self.desk.act(APPROVE)
        self.desk.refresh()
        self.assertEqual(self.status(), 'unknown')
        self.assertEqual(self.desk.snapshot()['mails'][0]['task'], APPROVE['title'])
        with self.assertRaises(Problem):
            self.desk.act(APPROVE)
        self.desk.act(dict(action='verified_added', id='one'))
        self.assertEqual(self.status(), 'added')
        self.sp.create.assert_called_once()

    def test_explicit_failure_can_retry(self):
        self.sp.create.side_effect = Problem('拒绝')
        with self.assertRaises(Problem):
            self.desk.act(APPROVE)
        self.assertEqual(self.status(), 'pending')
        self.sp.create.side_effect = None
        self.desk.act(dict(APPROVE, notes=True))
        self.assertIn(MAIL['subject'], self.sp.create.call_args.args[2])

    def test_ai_failure_and_retention(self):
        self.scan.return_value = [('two', STAMP, dict(MAIL, body='你好' * 100 + 'END_OF_MESSAGE'))]
        with patch('mailstep.desk.analyze_selected', side_effect=TimeoutError()):
            self.desk.refresh()
        rows = self.desk.snapshot()['mails']
        self.assertTrue(any(m['fallback'] for m in rows))
        self.assertNotIn('END_OF_MESSAGE', str(rows))
        self.desk.db.execute("UPDATE mail SET received='2000-01-01'")
        self.scan.return_value = []
        self.desk.refresh()
        self.assertEqual([m['id'] for m in self.desk.snapshot()['mails']], ['one'])
        self.sp.create.assert_not_called()



if __name__ == '__main__':
    unittest.main()
