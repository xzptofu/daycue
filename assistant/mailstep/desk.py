import hashlib
import json
import sqlite3
import threading
from datetime import date, datetime, timedelta

from .gmail import allowed_sender, mail_category
from .providers import analyze_selected, change, describe_api
from .i18n import DEFAULT, LANGUAGES, tr
from .services import Problem, Super, clean, local, scan


class Desk:
    def __init__(self, config, path, sp=None, chat=None, gmail=None):
        self.gmail = gmail
        self.cfg = config
        self.chat = chat
        self.sp = sp or (Super(config['super']['token']) if config.get('super') else None)
        self.lock = threading.RLock()
        self.refresh_lock = threading.Lock()
        self.tasks = []
        self.notice = ''
        self.sp_error = ''
        self.synced = ''
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.db.execute('PRAGMA secure_delete = ON')
        self.db.execute('''CREATE TABLE IF NOT EXISTS mail(
            id TEXT PRIMARY KEY, received TEXT, detail TEXT, state TEXT, task TEXT)''')
        self.db.execute("UPDATE mail SET state='unknown' WHERE state='sending'")
        self.db.execute('CREATE TABLE IF NOT EXISTS preferences(key TEXT PRIMARY KEY, value TEXT)')
        row = self.db.execute("SELECT value FROM preferences WHERE key='language'").fetchone()
        preferred = row[0] if row else config.get('language', DEFAULT)
        self.language = preferred if preferred in LANGUAGES else DEFAULT

        columns = {row[1] for row in self.db.execute("PRAGMA table_info(mail)")}
        if 'source' not in columns:
            self.db.execute("ALTER TABLE mail ADD COLUMN source TEXT NOT NULL DEFAULT 'imap'")
        if 'resume' not in columns:
            self.db.execute("ALTER TABLE mail ADD COLUMN resume REAL")
        initial = 'api' if config.get('ai', {}).get('enabled') is True else 'local'
        row = self.db.execute("SELECT value FROM preferences WHERE key='ai'").fetchone()
        self.selection = json.loads(row[0]) if row else dict(provider=initial)
        if self.selection['provider']=='chatgpt' and not chat:
            self.selection = dict(provider='local')

    def drop_gmail(self, uid):
        with self.lock:
            # Daycue keeps review decisions separately. Do not let removed rows
            # hide today's messages when the same Google account reconnects.
            if uid in self.selection.get('mailboxes', []):
                change(self, dict(self.selection, mailboxes=[v for v in self.selection['mailboxes'] if v != uid]))
            self.db.execute('DELETE FROM mail WHERE source=?', (uid,))

    def snapshot(self):
        with self.lock:
            now = datetime.now().timestamp()
            self.db.execute("UPDATE mail SET state='pending',resume=NULL WHERE state='later' AND resume<=?", (now,))
            gmail = self.gmail.public() if self.gmail else dict(configured=False, boxes=[])
            sources = {a['id']: a['email'] for a in gmail['boxes']}
            if self.cfg.get('imap'):
                sources['imap'] = self.cfg['imap']['user']
            mails = [dict(id=k, stamp=stamp, state=state, task=task, source=source,
                          address=sources.get(source, ''), resume=resume, **json.loads(detail))
                     for k, stamp, detail, state, task, source, resume in self.db.execute(
                         """SELECT id,received,detail,state,task,source,resume FROM mail WHERE state!='removed'
                            AND (received>=? OR state IN ('pending','sending','unknown','later'))
                            ORDER BY received DESC""", (date.today().isoformat(),))
                     if source=='imap' or source in sources]
            api = describe_api(self.cfg.get('ai', {}))
            engine = {'api': api['model'], 'local': tr(self.language, 'rule'),
                      'chatgpt': 'ChatGPT · ' + self.selection.get('model','')}[self.selection['provider']]
            if self.selection['provider']=='chatgpt':
                effort=self.selection.get('effort') or ('low' if self.selection['model']=='gpt-6.1-terra' else '')
                if effort:
                    engine = engine.replace('gpt-6.1-terra','GPT-6.1 Terra')+' · '+effort.capitalize()
            return dict(selection=self.selection, api=api, accounts=self.chat.public() if self.chat else [],
                        setup=not bool(sources), gmail=gmail, imap=sources.get('imap',''),
                        tasksConnected=bool(self.sp), engine=engine, language=self.language, mails=mails, tasks=self.tasks, synced=self.synced, busy=self.refresh_lock.locked(),
                        notice=self.notice, spError=self.sp_error, interval=self.cfg.get('minutes', 5))

    def refresh_tasks(self):
        if not self.sp:
            return
        with self.lock:
            try:
                self.tasks = self.sp.tasks()
                self.sp_error = ''
            except Exception:
                self.sp_error = 'spError'

    def import_mail(self, key, stamp, mail, source='imap', item=None):
        selection = self.selection
        choice = selection
        if source == 'imap' and 'imap' not in selection.get('mailboxes', ['imap']):
            choice = dict(provider='local')
        if source != 'imap':
            account = self.gmail.active(source)
            if not account:
                return
            permitted = (source in selection.get('mailboxes', []) and
                         allowed_sender(mail['sender'], account.get('blocked', [])))
            if not permitted:
                choice = dict(provider='local')
        try:
            analysis = analyze_selected(self, choice, mail, self.language)
            fallback = False
        except Exception as error:
            analysis = local(mail, self.language)
            fallback = True
            if choice['provider'] == 'chatgpt':
                with self.lock:
                    if selection is self.selection:
                        change(self, dict(provider='local', paused=str(error) if isinstance(error, Problem)
                                          else 'planUnavailable'))
        item = item or {}
        category = analysis.get('category') or mail_category(mail, analysis['important'], item.get('labelIds', []))
        detail = dict(analysis, sender=mail['sender'], subject=mail['subject'], fallback=fallback,
                      category=category, thread=item.get('threadId', ''),
                      method='local' if fallback else choice['provider'])
        state = 'pending' if analysis['important'] or category in ('urgent','reply','action') else 'info'
        with self.lock:
            if source != 'imap' and not self.gmail.active(source):
                return
            self.db.execute('INSERT OR IGNORE INTO mail(id,received,detail,state,task,source) VALUES(?,?,?,?,?,?)',
                            (key,stamp,json.dumps(detail, ensure_ascii=False),state,'',source))

    def sync_gmail(self, uid, known, today):
        status = {}
        try:
            for index, (key, stamp, mail, item) in enumerate(self.gmail.scan(uid, known, today, self.language)):
                self.import_mail(key, stamp, mail, uid, item)
                if index >= 49:
                    status['warning'] = 'batch'
                    break
            status['synced'] = datetime.now().isoformat(timespec='seconds')
            self.synced = status['synced']
        except Exception as err:
            status['warning'] = str(err) if isinstance(err, Problem) else 'googleFailed'
        with self.gmail.lock:
            if self.gmail.active(uid):
                self.gmail.status[uid] = status

    def refresh(self):
        if not self.refresh_lock.acquire(blocking=False):
            return
        try:
            self.refresh_tasks()
            today = date.today()
            with self.lock:
                self.db.execute("DELETE FROM mail WHERE received<? AND state IN ('info','added','ignored','removed')",
                                ((today - timedelta(days=7)).isoformat(),))
                known = {r[0] for r in self.db.execute('SELECT id FROM mail')}
            self.notice = ''
            if self.gmail:
                for box in self.gmail.public()['boxes']:
                    if box['enabled']:
                        self.sync_gmail(box['id'], known, today)
            if 'imap' in self.cfg:
                batch = []
                for item in scan(self.cfg['imap'], known, today, self.language):
                    batch.append(item)
                    if len(batch) >= 50:
                        break
                for key, stamp, mail in batch:
                    self.import_mail(key, stamp, mail)
                self.synced = datetime.now().isoformat(timespec='seconds')
                self.notice = 'batch' if len(batch) == 50 else ''
        except Exception:
            self.notice = 'imapError'
        finally:
            self.refresh_lock.release()

    def act(self, data):
        with self.lock:
            action = data.get('action')
            if action == 'language':
                lang = data.get('language')
                if not isinstance(lang, str) or lang not in LANGUAGES:
                    raise Problem('badLanguage')
                self.db.execute("INSERT OR REPLACE INTO preferences VALUES('language', ?)", (lang,))
                self.language = lang
                return
            if not self.sp and action in ('manual','toggle','approve'):
                raise Problem('needTasks')
            key = data.get('id', '')
            if not isinstance(key, str):
                raise Problem('badId')
            if action == 'toggle':
                if type(data.get('done')) is not bool or not any(t['id'] == key for t in self.tasks):
                    raise Problem('refreshFirst')
                self.sp.toggle(key, data['done'])
                self.refresh_tasks()
                return
            if action == 'manual':
                if key or data.get('confirm') is not True:
                    raise Problem('manualConfirm')
                title = require_title(data)
                self.sp.create(title, self.sp.day(), '')
                self.refresh_tasks()
                return
            row = self.db.execute('SELECT state,detail FROM mail WHERE id=?', (key,)).fetchone()
            if not row:
                raise Problem('missingMail')
            state, raw = row
            if state == 'pending' and action=='later':
                resume=(datetime.now()+timedelta(hours=1)).timestamp()
                self.db.execute("UPDATE mail SET state='later',resume=? WHERE id=?", (resume,key))
                return
            transitions = {('later','suggest'): 'pending', ('pending', 'ignore'): 'ignored', ('info', 'suggest'): 'pending',
                           ('ignored', 'suggest'): 'pending', ('unknown', 'verified_absent'): 'pending',
                           ('unknown', 'verified_added'): 'added'}
            if (state, action) in transitions:
                self.db.execute("UPDATE mail SET state=?,resume=NULL,task=CASE WHEN ?='added' THEN task ELSE '' END WHERE id=?",
                                (transitions[state, action], transitions[state, action], key))
                return
            if action != 'approve' or state != 'pending' or data.get('confirm') is not True:
                raise Problem('pendingOnly')
            title = require_title(data)
            day = self.sp.day()
            detail = json.loads(raw)
            notes = f"{tr(self.language, 'subject')} · {detail['subject']}\n{detail['summary']}" if data.get('notes') is True else ''
            updated = self.db.execute("UPDATE mail SET state='sending',task=? WHERE id=? AND state='pending'", (title, key))
            if updated.rowcount != 1:
                raise Problem('handled')
            try:
                self.sp.create(title, day, notes)
            except Problem:
                self.db.execute("UPDATE mail SET state='pending',task='' WHERE id=?", (key,))
                raise
            except Exception:
                self.db.execute("UPDATE mail SET state='unknown' WHERE id=?", (key,))
                raise Problem('uncertain') from None
            self.db.execute("UPDATE mail SET state='added', task=? WHERE id=?", (title, key))
            self.refresh_tasks()


def require_title(data):
    title = data.get('title')
    if not isinstance(title, str) or not 1 <= len(title.strip()) <= 160:
        raise Problem('length')
    return clean(title, 160)


def account_id(imap):
    value = [imap['host'].lower(), imap.get('port', 993), imap['user']]
    return hashlib.sha256(json.dumps(value).encode()).hexdigest()[:24]
