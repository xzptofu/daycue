"""User-reviewed work context. Only the saved selection may leave this device."""
import base64
import io
import json
import re
import zipfile
from pathlib import PurePosixPath

from .chatgpt import private_save
from .services import Problem

MAX_FILE = 4 * 1024 * 1024
MAX_TEXT = 512 * 1024
MAX_PROFILE = 4000
TEXT_TYPES = ('.md', '.markdown', '.txt')
SECRET = re.compile(r'-----BEGIN [\w ]*PRIVATE KEY-----|\b(?:sk-[a-zA-Z0-9_-]{15,}|ghp_\w{20,}|AIza[\w-]{30,})|(?:password|api[_ -]?key|access_token|refresh_token|client_secret|密码|密钥)\s*["\x27]?\s*[:=：]\s*\S+', re.I)


def decode(raw):
    if len(raw) > MAX_TEXT:
        raise Problem('memoryFileError')
    text = raw.decode('utf-8-sig').strip()
    if '\0' in text:
        raise Problem('memoryFileError')
    return text


def preview(encoded, extension):
    """No extraction, no model, no disk writes. Ignore files outside the supported format."""
    try:
        if not isinstance(encoded, str) or len(encoded) > 5600000:
            raise ValueError()
        raw = base64.b64decode(encoded, validate=True)
        if len(raw) > MAX_FILE:
            raise ValueError()
        if extension in TEXT_TYPES:
            text = decode(raw)
            if text:
                return [dict(name='Memory'+extension, text=text)]
        if extension == '.zip':
            with zipfile.ZipFile(io.BytesIO(raw)) as archive:
                entries = archive.infolist()
                if len(entries) > 512:
                    raise ValueError()
                parts = []
                remaining = MAX_TEXT
                for entry in entries:
                    path = PurePosixPath(entry.filename.replace('\\','/'))
                    if entry.is_dir() or path.suffix.lower() not in TEXT_TYPES:
                        continue
                    if path.is_absolute() or '..' in path.parts or any(p.startswith(('.', '__MACOSX')) for p in path.parts):
                        continue
                    if entry.file_size > remaining or entry.flag_bits & 1:
                        raise ValueError()
                    with archive.open(entry) as f:
                        chunk = f.read(remaining+1)
                    if len(chunk)>remaining:
                        raise ValueError()
                    remaining -= len(chunk)
                    text = decode(chunk)
                    if text:
                        parts.append(dict(name=str(path)[:160],text=text))
                if parts:
                    return parts
    except Exception:
        pass
    raise Problem('memoryFileError')


class WorkContext:
    def __init__(self, path):
        self.path = path
        self.profile = {}
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding='utf-8'))
                if not isinstance(data,dict) or not isinstance(data.get('text'),str):
                    raise ValueError()
                self.profile = data
            except (OSError, ValueError):
                self.profile = dict(invalid=True)

    def active(self, selection):
        return bool(self.profile.get('enabled') is True and selection.get('provider')=='chatgpt'
                    and selection.get('uid') and self.profile.get('account')==selection['uid']
                    and set(self.profile.get('boxes',[])).intersection(selection.get('mailboxes',[])))

    def status(self, selection):
        return dict(saved=bool(self.profile),enabled=self.active(selection),
                    invalid=bool(self.profile.get('invalid')))

    def read(self, selection):
        return dict(self.status(selection),text=self.profile.get('text',''),
                    boxes=self.profile.get('boxes',[]) if self.active(selection) else [])

    def update(self, req, selection):
        if req.get('action') == 'memoryDelete':
            if req.get('confirm') is not True:
                raise Problem('consentNeeded')
            self.path.unlink(missing_ok=True)
            self.profile = {}
            return
        text = req.get('text')
        if not isinstance(text,str) or not 1 <= len(text.strip()) <= MAX_PROFILE or '\0' in text:
            raise Problem('memorySize')
        text = text.strip()
        if SECRET.search(text):
            raise Problem('memorySecret')
        enabled = req.get('enabled') is True
        new = dict(text=text,enabled=enabled)
        if enabled:
            boxes = req.get('boxes')
            if (req.get('confirm') is not True or selection.get('provider')!='chatgpt'
                    or not selection.get('uid') or selection['uid']!=req.get('account')
                    or not isinstance(boxes,list) or not boxes
                    or any(b not in selection.get('mailboxes',[]) for b in boxes)):
                raise Problem('consentNeeded')
            new.update(account=selection['uid'],boxes=boxes)
        private_save(self.path,new)
        self.profile = new

    def disable(self):
        if self.profile.get('enabled'):
            data=dict(text=self.profile['text'],enabled=False)
            private_save(self.path,data)
            self.profile=data

    def for_mail(self, selection, source):
        if self.active(selection) and source in self.profile['boxes'] and source in selection['mailboxes']:
            return self.profile['text']
        return ''
