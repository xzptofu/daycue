"""OpenAI Sign in with ChatGPT for a local, open-source public client."""
import base64
import hashlib
import hmac
import json
import os
import secrets
import ssl
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from urllib.parse import urlencode

from .services import NoRedirect, Problem

ISSUER = 'https://auth.openai.com'
AUTHORIZE = ISSUER + '/api/accounts/authorize'
TOKEN = ISSUER + '/api/accounts/oauth/token'
DISCOVERY = ISSUER + '/.well-known/openid-configuration'
RESOURCE = 'https://api.openai.com/v1'
DYNAMIC = 'dynamic_agent_client'
DIRECT = 'chatgpt.tokens.use.direct'
SCOPES = 'openid profile email offline_access resource.invoke ' + DIRECT


def stream_text(stream, usage=None):
    """Only return the final message from a completed SSE response."""
    lines, size, chunks = [], 0, []
    for raw in stream:
        size += len(raw)
        if size > 4_000_000:
            raise Problem('badReply')
        line = raw.decode('utf-8').rstrip('\r\n')
        if line.startswith('data:'):
            lines.append(line[5:].lstrip(' '))
        if line or not lines:
            continue
        data, lines = '\n'.join(lines), []
        if data == '[DONE]':
            break
        event = json.loads(data)
        kind = event.get('type')
        if kind == 'response.output_text.delta':
            chunks.append(event['delta'])
        if kind in ('error', 'response.failed', 'response.incomplete'):
            err = event.get('response', {}).get('error') or event
            raise Problem(error_key(0, err.get('code')))
        if kind == 'response.completed':
            response = event['response']
            if response.get('status') != 'completed':
                raise Problem('badReply')
            if usage is not None:
                usage.update({key:value for key,value in (response.get('usage') or {}).items()
                              if key in ('input_tokens','output_tokens') and type(value) is int})
            parts = [item for out in response.get('output', []) if out.get('type') == 'message'
                     for item in out.get('content', [])]
            if any(item.get('type') == 'refusal' for item in parts):
                raise Problem('badReply')
            text = ''.join(item['text'] for item in parts if item.get('type') == 'output_text')
            if text or chunks:
                return text or ''.join(chunks)
    raise Problem('badReply')


def error_key(status, code):
    if status == 429 or code == 'subscription_sharing_usage_limit_exceeded':
        return 'planLimit'
    if status == 401 or code in ('invalid_grant', 'invalid_token'):
        return 'loginExpired'
    if status == 403 or code == 'subscription_sharing_user_not_eligible':
        return 'planDenied'
    if status == 400 or code == 'subscription_sharing_unsupported_capability':
        return 'badRequest'
    return 'planUnavailable'


def fetch(url, *, form=None, bearer=None, body=None, stream=False, empty=False, usage=None):
    headers = {'Accept': 'text/event-stream' if stream else 'application/json'}
    data = None
    if bearer:
        if url not in (RESOURCE + '/models', RESOURCE + '/responses'):
            raise Problem('badRequest')
        headers['Authorization'] = 'Bearer ' + bearer
    if form is not None:
        data = urlencode(form).encode()
        headers['Content-Type'] = 'application/x-www-form-urlencoded'
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode()
        headers['Content-Type'] = 'application/json'
    context = ssl.create_default_context()
    if sys.platform == 'darwin' and Path('/etc/ssl/cert.pem').is_file():
        context.load_verify_locations('/etc/ssl/cert.pem')
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect(),
                                         urllib.request.HTTPSHandler(context=context))
    req = urllib.request.Request(url, headers=headers, data=data)
    try:
        with opener.open(req, timeout=75 if stream else 20) as res:
            if res.status != 200:
                raise Problem('planUnavailable')
            if empty:
                return None
            if stream:
                return stream_text(res, usage)
            return json.loads(res.read(4_000_000))
    except urllib.error.HTTPError as err:
        try:
            envelope = json.loads(err.read(16384))
            detail = envelope.get('error')
            code = detail.get('code') if isinstance(detail, dict) else detail
        except (ValueError, AttributeError):
            code = None
        raise Problem(error_key(err.code, code)) from None
    except (OSError, ValueError):
        raise Problem('planUnavailable') from None


def discover(field):
    cfg = fetch(DISCOVERY)
    if cfg.get('issuer') != ISSUER or not cfg.get(field, '').startswith(ISSUER + '/'):
        raise Problem('identityError')
    return cfg[field]


def verify_id(encoded, client, nonce=None):
    import jwt
    try:
        head = jwt.get_unverified_header(encoded)
        jwks = fetch(discover('jwks_uri'))
        key = next(k for k in jwks['keys'] if k.get('kid') == head['kid'] and k['kty'] == 'RSA'
                   and k.get('use', 'sig') == 'sig' and k.get('alg', 'RS256') == 'RS256')
        claims = jwt.decode(encoded, jwt.PyJWK.from_dict(key, algorithm='RS256').key,
                            algorithms=['RS256'], issuer=ISSUER, audience=client,
                            options={'require': ['exp', 'iat', 'iss', 'aud', 'sub']})
        if nonce is not None and not hmac.compare_digest(claims.get('nonce', ''), nonce):
            raise Problem('identityError')
        if not claims['sub'] or claims.get('azp', client) != client:
            raise Problem('identityError')
        return claims
    except (jwt.PyJWTError, TypeError, KeyError, ValueError, StopIteration):
        raise Problem('identityError') from None


def private_save(path, record):
    """Publish an entire rotating token set in one owner-only file replacement."""
    fd, temp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as file:
            json.dump(record, file)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temp, path)
    finally:
        Path(temp).unlink(missing_ok=True)


def token_record(data, old=None):
    old = old or {}
    if data.get('token_type', 'bearer').lower() != 'bearer' or not data.get('access_token'):
        raise Problem('identityError')
    scope = data.get('scope', old.get('scope', ''))
    if not isinstance(scope, str):
        raise Problem('identityError')
    if old and old.get('refresh_token') and not data.get('refresh_token'):
        raise Problem('loginExpired')
    return dict(scope=scope, access_token=data['access_token'], expires=time.time()+int(data['expires_in']),
                refresh_token=data.get('refresh_token'), id_token=data.get('id_token', old.get('id_token')))


def permitted(session):
    return DIRECT in session.get('scope', '').split()


class ChatGPT:
    def __init__(self, path, callback):
        self.path, self.callback = path, callback
        self.lock = threading.RLock()
        self.attempt = None
        self.models = {}
        self.levels = {}
        self.usage = threading.local()
        if path.exists():
            if os.name == 'posix' and path.stat().st_mode & 0o077:
                raise PermissionError('Restrict .data/chatgpt.json to its owner (chmod 600).')
            self.data = json.loads(path.read_text(encoding='utf-8'))
        else:
            self.data = dict(host=uuid.uuid4().urn, accounts={}, welcomed=False)
            private_save(path, self.data)

    @property
    def accounts(self):
        return self.data['accounts']

    def commit(self, accounts, **kwargs):
        updated = dict(self.data, accounts=accounts, **kwargs)
        private_save(self.path, updated)
        self.data = updated

    def public(self):
        with self.lock:
            return [dict(id=uid, name=acc['label'], signed=bool(acc.get('access_token')),
                         granted=permitted(acc))
                    for uid, acc in self.accounts.items()]

    def start(self, uid):
        with self.lock:
            old = self.accounts.get(uid)
            if uid and not old:
                raise Problem('identityError')
            verifier = secrets.token_urlsafe(48)
            challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
            cookie = secrets.token_urlsafe(32)
            params = dict(client_id=old['client'] if old else DYNAMIC, response_type='code',
                          ext_agent_host_id=self.data['host'], resource=RESOURCE, scope=SCOPES,
                          redirect_uri=self.callback, state=secrets.token_urlsafe(32),
                          nonce=secrets.token_urlsafe(32), code_challenge=challenge, code_challenge_method='S256')
            if not old:
                params['agent_name_hint'] = 'Daycue'
            elif old.get('access_token') and not permitted(old):
                params['prompt'] = 'consent'
            self.attempt = dict(uid=uid, verifier=verifier, state=params['state'], nonce=params['nonce'],
                                until=time.monotonic()+600, cookie=cookie)
            return AUTHORIZE + '?' + urlencode(params), cookie

    def finish(self, query, cookie):
        with self.lock:
            attempt = self.attempt
            if not attempt or time.monotonic() >= attempt['until'] or not (
                    hmac.compare_digest(attempt['cookie'], cookie)
                    and hmac.compare_digest(attempt['state'], query.get('state', ''))):
                raise Problem('loginInvalid')
            self.attempt = None
            if 'error' in query:
                raise Problem('loginCancelled')
            old = self.accounts.get(attempt['uid'])
            client = query.get('client_id', old['client'] if old else '')
            if (not client or client == DYNAMIC or not query.get('code')
                    or query.get('iss', ISSUER) != ISSUER or (old and old['client'] != client)
                    or (not old and any(a['client'] == client for a in self.accounts.values()))):
                raise Problem('loginInvalid')
            data = fetch(TOKEN, form=dict(grant_type='authorization_code', client_id=client,
                         code=query['code'], code_verifier=attempt['verifier'],
                         redirect_uri=self.callback, resource=RESOURCE))
            claims = verify_id(data['id_token'], client, attempt['nonce'])
            if old and old['sub'] != claims['sub']:
                raise Problem('identityError')
            uid = attempt['uid'] or uuid.uuid4().hex
            name = claims.get('email') or claims.get('name') or 'ChatGPT'
            acc = dict(token_record(data), sub=claims['sub'], client=client,
                       label=old['label'] if old else f"{name} · {len(self.accounts)+1}")
            welcome = permitted(acc) and not self.data['welcomed']
            self.commit({**self.accounts, uid: acc}, welcomed=self.data['welcomed'] or welcome)
            self.models.pop(uid, None)
            return uid, 'welcome' if welcome else ('connected' if permitted(acc) else 'noPermission')

    def authorize(self, uid):
        with self.lock:
            acc = self.accounts.get(uid)
            if not acc or not acc.get('access_token'):
                raise Problem('loginExpired')
            if not permitted(acc):
                raise Problem('noPermission')
            if time.time()+90 >= acc['expires']:
                if not acc.get('refresh_token'):
                    raise Problem('loginExpired')
                result = fetch(TOKEN, form=dict(grant_type='refresh_token', client_id=acc['client'],
                               resource=RESOURCE, refresh_token=acc['refresh_token']))
                if result.get('id_token'):
                    claims = verify_id(result['id_token'], acc['client'])
                    if acc['sub'] != claims['sub']:
                        raise Problem('identityError')
                acc = dict(acc, **token_record(result, acc))
                self.commit({**self.accounts, uid: acc})
                if not permitted(acc):
                    raise Problem('noPermission')
            return acc['access_token']

    def catalog(self, uid):
        with self.lock:
            response = fetch(RESOURCE+'/models', bearer=self.authorize(uid))
            items = [dict(id=m['slug'], name=m.get('display_name') or m['slug'])
                     for m in response['models'] if m.get('visibility') == 'list' and m.get('slug')]
            self.models[uid] = {m['id'] for m in items}
            self.levels[uid]={}
            for item, raw in zip(items,(m for m in response['models'] if m.get('visibility')=='list' and m.get('slug'))):
                levels=[v.get('effort') if isinstance(v,dict) else v for v in raw.get('supported_reasoning_levels') or []]
                levels=[v for v in levels if v in ('none','minimal','low','medium','high','xhigh','max','ultra')]
                if levels:
                    item.update(efforts=levels, default=raw.get('default_reasoning_level',''))
                self.levels[uid][item['id']]=levels
            if not items:
                raise Problem('noModels')
            return items

    def complete(self, uid, model, instructions, mail, effort=''):
        with self.lock:
            if uid not in self.models:
                self.catalog(uid)
            if model not in self.models[uid]:
                raise Problem('noModels')
            token = self.authorize(uid)
        body = dict(model=model, store=False, stream=True, instructions=instructions,
                    input=[dict(role='user', content=json.dumps(mail, ensure_ascii=False))])
        effort = effort or ('low' if model=='gpt-6.1-terra' else '')
        if effort:
            choices=self.levels.get(uid,{}).get(model,[])
            if choices and effort not in choices:
                raise Problem('badRequest')
            body['reasoning']={'effort':effort}
        self.usage.current={}
        return fetch(RESOURCE+'/responses', bearer=token, stream=True, body=body, usage=self.usage.current)

    def logout(self, uid):
        with self.lock:
            acc = self.accounts.get(uid)
            if not acc:
                raise Problem('loginInvalid')
            self.attempt = None
            self.models.pop(uid, None)
            self.commit({**self.accounts, uid: {k: acc[k] for k in ('client','sub','label')}})
            if acc.get('refresh_token'):
                for attempt in range(2):
                    try:
                        fetch(discover('revocation_endpoint'), empty=True,
                              form=dict(client_id=acc['client'], token=acc['refresh_token'],
                                        token_type_hint='refresh_token'))
                        return
                    except Exception:
                        if attempt:
                            raise Problem('revokeUnknown') from None
                        time.sleep(0.4)
