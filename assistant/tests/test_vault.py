import json
import os
import tempfile
import unittest
from pathlib import Path

from mailstep.chatgpt import ChatGPT, private_save
from mailstep.gmail import Gmail
from mailstep.vault import Vault
from worker import Assistant

KEY = b'k' * 32
GMAIL = dict(client={'client_id': 'demo', 'client_secret': 'fixture-client'},
             accounts={'box': dict(email='demo@example.org', enabled=True, blocked=['@example.net'],
                                   access='fixture-access', refresh='fixture-refresh', expires=0)})
CHAT = dict(host='urn:demo', welcomed=True,
            accounts={'user': dict(label='demo@example.org', sub='1', client='demo', scope='',
                                   access_token='fixture-access', refresh_token='fixture-refresh')})


class VaultTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.mail, self.chat = self.folder/'gmail.json', self.folder/'chatgpt.json'

    def assert_sealed(self, path):
        text = path.read_text()
        self.assertEqual(list(json.loads(text)), ['sealed'])
        for private in ('fixture', 'demo', 'refresh', 'account'):
            self.assertNotIn(private, text)
        if os.name == 'posix':
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_plain_files_from_earlier_versions_are_converted_without_loss(self):
        private_save(self.mail, GMAIL)
        private_save(self.chat, CHAT)
        self.assertEqual(Gmail(self.mail, '', Vault(KEY)).data, GMAIL)
        self.assertEqual(ChatGPT(self.chat, '', Vault(KEY)).data, CHAT)
        self.assert_sealed(self.mail)
        self.assert_sealed(self.chat)
        self.assertEqual(Gmail(self.mail, '', Vault(KEY)).data, GMAIL)
        self.assertEqual(ChatGPT(self.chat, '', Vault(KEY)).data, CHAT)
        self.assertEqual(sorted(p.name for p in self.folder.iterdir()), ['chatgpt.json', 'gmail.json'])

    def test_each_save_is_sealed_with_a_fresh_nonce(self):
        vault = Vault(KEY)
        vault.save(self.mail, GMAIL)
        first = self.mail.read_text()
        vault.save(self.mail, GMAIL)
        self.assertNotEqual(first, self.mail.read_text())
        self.assert_sealed(self.mail)

    def test_wrong_key_changed_data_or_swapped_file_does_not_open(self):
        Vault(KEY).save(self.mail, GMAIL)
        sealed = self.mail.read_text()
        self.chat.write_text(sealed)
        self.chat.chmod(0o600)
        damaged = self.folder/'damaged'/'gmail.json'
        damaged.parent.mkdir()
        damaged.write_text(sealed[:60] + ('A' if sealed[60] != 'A' else 'B') + sealed[61:])
        damaged.chmod(0o600)
        for path, key in ((self.mail, b'x' * 32), (self.chat, KEY), (damaged, KEY)):
            vault = Vault(key)
            self.assertIsNone(vault.load(path))
            self.assertTrue(vault.lost)

    def test_replaced_key_asks_for_a_new_sign_in(self):
        Vault(KEY).save(self.mail, GMAIL)
        assistant = Assistant(self.folder, b'x' * 32)
        self.addCleanup(assistant.desk.db.close)
        state = assistant.snapshot()
        self.assertEqual(state['event']['key'], 'loginExpired')
        self.assertEqual((state['boxes'], state['configured']), ([], False))

    def test_first_start_has_no_warning(self):
        assistant = Assistant(self.folder, KEY)
        self.addCleanup(assistant.desk.db.close)
        self.assertIsNone(assistant.snapshot()['event'])
        self.assert_sealed(self.chat)

    @unittest.skipUnless(os.name == 'posix', 'POSIX modes')
    def test_file_readable_by_others_is_refused(self):
        private_save(self.mail, GMAIL)
        self.mail.chmod(0o644)
        with self.assertRaises(PermissionError):
            Vault(KEY).load(self.mail)
