"""Saved sign-ins, sealed with a key that the desktop app keeps behind the system keychain."""
import base64
import json
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .chatgpt import private_save

NONCE = 12


class Vault:
    def __init__(self, key):
        self.box = AESGCM(key)
        self.lost = False

    def load(self, path):
        """Return the saved record, or None if there is none that this key can open."""
        if not path.exists():
            return None
        if os.name == 'posix' and path.stat().st_mode & 0o077:
            raise PermissionError(f'Restrict {path.name} to its owner (chmod 600).')
        record = json.loads(path.read_text(encoding='utf-8'))
        if 'sealed' not in record:
            # Daycue 0.6.1 and earlier saved sign-ins as plain JSON.
            self.save(path, record)
            return record
        raw = base64.b64decode(record['sealed'])
        try:
            return json.loads(self.box.decrypt(raw[:NONCE], raw[NONCE:], path.name.encode()))
        except InvalidTag:
            self.lost = True
            return None

    def save(self, path, record):
        nonce = os.urandom(NONCE)
        # The file name is authenticated, so one sealed file cannot stand in for another.
        sealed = self.box.encrypt(nonce, json.dumps(record).encode(), path.name.encode())
        private_save(path, dict(sealed=base64.b64encode(nonce + sealed).decode()))
