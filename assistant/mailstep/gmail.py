"""Gmail desktop OAuth and read-only, account-scoped inbox import."""
import base64
import hashlib
import hmac
import json
import re
import secrets
import ssl
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from email.utils import getaddresses
from html import unescape
from pathlib import Path
from urllib.parse import urlencode

from .chatgpt import private_save
from .i18n import DEFAULT, tr
from .services import NoRedirect, Plain, Problem, clean

AUTH = 'https://accounts.google.com/o/oauth2/v2/auth'
TOKEN = 'https://oauth2.googleapis.com/token'
REVOKE = 'https://oauth2.googleapis.com/revoke'
API = 'https://gmail.googleapis.com/gmail/v1/users/me/'
SCOPE = 'https://www.googleapis.com/auth/gmail.readonly'


def google(url, *, form=None, token=None):
    """Fixed hosts, no redirects, no credentials in query strings or exceptions."""
    if (token and not url.startswith(API)) or (not token and url not in (TOKEN, REVOKE)):
        raise Problem('googleFailed')
    ctx = ssl.create_default_context()
    if sys.platform == 'darwin' and Path('/etc/ssl/cert.pem').is_file():
        ctx.load_verify_locations('/etc/ssl/cert.pem')
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect(),
                                         urllib.request.HTTPSHandler(context=ctx))
    headers = {'Authorization': 'Bearer ' + token} if token else {}
    req = urllib.request.Request(url, data=urlencode(form).encode() if form else None, headers=headers)
    try:
        with opener.open(req, timeout=25) as response:
            if url == REVOKE:
                return {}
            return json.loads(response.read(8_000_000))
    except urllib.error.HTTPError as exc:
        if exc.code == 404 and '/messages/' in url:
            return {}
        if exc.code == 429:
            raise Problem('googleLimit') from None
        if exc.code == 403:
            raise Problem('googleDenied') from None
        if exc.code in (400, 401) and url != REVOKE:
            raise Problem('googleExpired') from None
        raise Problem('googleFailed') from None
    except (ValueError, OSError):
        raise Problem('googleFailed') from None


def headers(part):
    return {h['name'].lower(): h['value'] for h in part.get('headers', [])}


def texts(part):
    meta = headers(part)
    kind = part.get('mimeType', '').lower()
    if part.get('filename') or meta.get('content-disposition','').lower().startswith('attachment'):
        return
    if kind.startswith('multipart/'):
        for child in part.get('parts', []):
            yield from texts(child)
        return
    data = part.get('body', {}).get('data')
    if not data or kind not in ('text/plain', 'text/html'):
        return
    try:
        raw = base64.urlsafe_b64decode(data[:262144] + '===')
        encoding = re.search(r'charset=["\x27]?([\w-]+)', meta.get('content-type', ''), re.I)
        text = raw.decode(encoding[1] if encoding else 'utf-8', errors='replace')
        if kind == 'text/html':
            parser = Plain()
            parser.feed(text)
            text = ' '.join(parser.parts)
        if text.strip():
            yield kind, text
    except (ValueError, LookupError, UnicodeError):
        return


def parse_message(item, lang=DEFAULT):
    payload = item.get('payload', {})
    meta = headers(payload)
    parts = list(texts(payload))
    body = next((text for kind, text in parts if kind == 'text/plain'),
                parts[0][1] if parts else unescape(item.get('snippet', '')))
    return dict(sender=clean(meta.get('from'), 180) or tr(lang, 'noSender'),
                subject=clean(meta.get('subject'), 200) or tr(lang, 'noSubject'),
                body=clean(body, 3000))


def mailbox_id(address):
    return hashlib.sha256(('gmail:' + address.lower()).encode()).hexdigest()[:24]


def gmail_key(uid, mid):
    return hashlib.sha256(('gmail:' + uid + ':' + mid).encode()).hexdigest()


def mail_category(mail, important, labels):
    text = mail['subject'] + ' ' + mail['body'][:500]
    if re.search(r'紧急|緊急|至急|urgent|asap|immediately|本日中|今天.{0,8}前', text, re.I):
        return 'urgent'
    if re.search(r'请.{0,8}回复|請.{0,8}回覆|需要你回复|ご返信|please reply|please respond|rsvp', text, re.I):
        return 'reply'
    if important:
        return 'action'
    if 'CATEGORY_PROMOTIONS' in labels or re.search(r'优惠|折扣|特価|促銷|discount|% off', text, re.I):
        return 'promo'
    return 'notice'


def allowed_sender(sender, blocked):
    try:
        addresses = getaddresses([sender])
        if len(addresses) != 1:
            return False
        address = addresses[0][1].lower()
    except (ValueError, IndexError):
        return False
    if not re.fullmatch(r'[^\s@]+@[^\s@]+', address):
        return False
    return not any(address == rule or (rule.startswith('@') and address.endswith(rule)) for rule in blocked)


class Gmail:
    def __init__(self, path, callback):
        self.path, self.callback = path, callback
        self.lock = threading.RLock()
        self.pending = None
        self.status = {}
        self.data = {'accounts': {}}
        if path.exists():
            if sys.platform != 'win32' and path.stat().st_mode & 0o077:
                raise PermissionError('chmod 600 .data/gmail.json')
            self.data = json.loads(path.read_text(encoding='utf-8'))

    def save(self, **fields):
        updated = dict(self.data, **fields)
        private_save(self.path, updated)
        self.data = updated

    def put(self, uid, account):
        self.save(accounts={**self.data['accounts'], uid: account})

    def public(self):
        with self.lock:
            return dict(configured=bool(self.data.get('client')), boxes=[
                dict(id=uid, email=a['email'], enabled=a['enabled'], blocked=a.get('blocked', []),
                     **self.status.get(uid, {})) for uid, a in self.data['accounts'].items()])

    def install(self, value):
        cfg = value.get('installed') if isinstance(value, dict) else None
        if not isinstance(cfg, dict) or not all(isinstance(cfg.get(k), str) and 0 < len(cfg[k]) <= 512
                                                for k in ('client_id', 'client_secret')):
            raise Problem('googleClient')
        if not re.fullmatch(r'[A-Za-z0-9_-]+\.apps\.googleusercontent\.com', cfg['client_id']):
            raise Problem('googleClient')
        with self.lock:
            if self.data['accounts']:
                raise Problem('googleInUse')
            self.pending = None
            self.save(client={k:cfg[k] for k in ('client_id', 'client_secret')})

    def start(self, uid=''):
        with self.lock:
            if not self.data.get('client'):
                raise Problem('googleClient')
            if uid and uid not in self.data['accounts']:
                raise Problem('missingMail')
            verifier = secrets.token_urlsafe(48)
            challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
            state, cookie = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
            self.pending = dict(state=state, cookie=cookie, verifier=verifier, until=time.monotonic()+600, uid=uid)
            params = dict(client_id=self.data['client']['client_id'], response_type='code',
                          redirect_uri=self.callback, scope=SCOPE, state=state, access_type='offline',
                          code_challenge_method='S256', code_challenge=challenge, prompt='select_account consent')
            if uid:
                params['login_hint'] = self.data['accounts'][uid]['email']
            return AUTH + '?' + urlencode(params), cookie

    def finish(self, query, cookie):
        with self.lock:
            p = self.pending
            if not p or time.monotonic() >= p['until'] or not (
                    hmac.compare_digest(p['state'], query.get('state', ''))
                    and hmac.compare_digest(p['cookie'], cookie)):
                raise Problem('loginInvalid')
            self.pending = None
            if 'error' in query:
                raise Problem('loginCancelled')
            if not query.get('code') or query.get('iss', 'https://accounts.google.com') != 'https://accounts.google.com':
                raise Problem('loginInvalid')
            client = self.data['client']
        result = google(TOKEN, form=dict(client, grant_type='authorization_code', code=query['code'],
                        code_verifier=p['verifier'], redirect_uri=self.callback))
        if SCOPE not in result.get('scope', '').split():
            raise Problem('googleDenied')
        profile = google(API+'profile', token=result['access_token'])
        address = profile['emailAddress'].strip().lower()
        if not re.fullmatch(r'[^\s@]+@[^\s@]+', address):
            raise Problem('identityError')
        uid = mailbox_id(address)
        if p['uid'] and uid != p['uid']:
            raise Problem('identityError')
        with self.lock:
            if client is not self.data.get('client'):
                raise Problem('loginInvalid')
            previous = self.data['accounts'].get(uid, {})
            refresh = result.get('refresh_token') or previous.get('refresh')
            if not refresh:
                raise Problem('googleExpired')
            self.put(uid, dict(email=address, enabled=False, blocked=previous.get('blocked', []),
                               access=result['access_token'], refresh=refresh,
                               expires=time.time()+int(result['expires_in'])))
            self.status.pop(uid, None)
        return uid, 'connected'

    def update(self, uid, enabled, blocked):
        if not isinstance(enabled, bool) or not isinstance(blocked, str) or len(blocked)>2048:
            raise Problem('badRequest')
        rules = sorted(set(filter(None,re.split(r'[,，;；\s]+', blocked.lower()))))
        if any(not re.fullmatch(r'[^\s@]*@[^\s@]+', rule) for rule in rules):
            raise Problem('badSender')
        with self.lock:
            old = self.data['accounts'].get(uid)
            if not old:
                raise Problem('missingMail')
            self.put(uid, dict(old, enabled=enabled, blocked=rules))

    def remove(self, uid):
        with self.lock:
            items = dict(self.data['accounts'])
            old = items.pop(uid, None)
            if not old:
                raise Problem('missingMail')
            self.pending = None
            self.save(accounts=items)
            self.status.pop(uid, None)
        try:
            google(REVOKE, form={'token': old['refresh']})
        except Problem:
            raise Problem('googleRevoke') from None

    def active(self, uid):
        with self.lock:
            account = self.data['accounts'].get(uid)
            return account if account and account['enabled'] else None

    def get(self, uid, route, **params):
        with self.lock:
            a = self.active(uid)
            if not a:
                raise Problem('loginCancelled')
            if a['expires'] <= time.time()+90:
                answer = google(TOKEN, form=dict(self.data['client'], grant_type='refresh_token',
                                refresh_token=a['refresh']))
                if 'scope' in answer and SCOPE not in answer['scope'].split():
                    raise Problem('googleDenied')
                a = dict(a, access=answer['access_token'], expires=time.time()+int(answer['expires_in']),
                         refresh=answer.get('refresh_token', a['refresh']))
                self.put(uid, a)
        return google(API+route+'?'+urlencode(params), token=a['access'])

    def index_day(self,uid,today):
        for _ in self.message_ids(uid,today):
            pass

    def message_ids(self, uid, today):
        start = int(datetime.combine(today, datetime.min.time()).timestamp())
        end = int(datetime.combine(today+timedelta(days=1), datetime.min.time()).timestamp())
        # Request a scalar too: an empty day can otherwise have a zero-byte JSON body.
        params = dict(labelIds='INBOX', q=f'after:{start-1} before:{end}', maxResults=100,
                      fields='messages(id),nextPageToken,resultSizeEstimate')
        seen = set()
        while True:
            page = self.get(uid, 'messages', **params)
            for row in page.get('messages', []):
                mid = row['id']
                key = gmail_key(uid, mid)
                if not re.fullmatch(r'[a-zA-Z0-9_-]{1,160}',mid):
                    continue
                if hasattr(self,'on_index'):
                    self.on_index(uid,key,mid)
                yield key,mid
            cursor = page.get('nextPageToken')
            if not cursor:
                return
            if cursor in seen:
                raise Problem('googleFailed')
            seen.add(cursor)
            params['pageToken'] = cursor

    def scan(self, uid, known, today, lang):
        for key,mid in self.message_ids(uid,today):
            if key in known:
                continue
            item = self.get(uid, 'messages/'+mid, format='full',
                            fields='id,threadId,internalDate,labelIds,snippet,payload')
            if not item or 'INBOX' not in item.get('labelIds', []):
                continue
            stamp = datetime.fromtimestamp(int(item['internalDate'])/1000).astimezone()
            if stamp.date()!=today:
                continue
            known.add(key)
            yield key, stamp.isoformat(timespec='seconds'), parse_message(item, lang), item
