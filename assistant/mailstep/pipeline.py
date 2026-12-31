"""Durable work list. Bodies stay in memory, never in the queue or usage journal."""
import json
import threading
import time
from datetime import date, datetime, timedelta

from .desk import Desk
from .gmail import allowed_sender, mail_category, parse_message, gmail_key
from .providers import analyze_selected
from .services import local, Problem

RETRY_DELAYS = (15, 60)
STOP_ERRORS = {'planLimit','noPermission','loginExpired','planDenied','noModels','badRequest','identityError'}


class QueuedDesk(Desk):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.context = None
        self.wake = threading.Event()
        self.pending_sync = threading.Event()
        self.sync_guard = threading.Lock()
        self.sync_running = False
        self.memory = {}
        self.job_serial = 0
        self.active_jobs = {}
        self.progress = {}
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS jobs(
          id TEXT PRIMARY KEY, mid TEXT, status TEXT NOT NULL, attempts INTEGER DEFAULT 0,
          due REAL DEFAULT 0, error TEXT DEFAULT '', model TEXT DEFAULT '', effort TEXT DEFAULT '');
        CREATE TABLE IF NOT EXISTS calls(
          stamp TEXT, model TEXT, effort TEXT, duration INTEGER, error TEXT, inputs INTEGER, outputs INTEGER);
        CREATE TRIGGER IF NOT EXISTS purge_job AFTER DELETE ON mail
          BEGIN DELETE FROM jobs WHERE id=OLD.id; END;
        UPDATE jobs SET status='failed',error='interrupted' WHERE status='running';
        """)
        self.paused = self.pref('pause','')
        self.minutes = int(self.pref('minutes','5'))
        self.automatic = self.pref('auto','1')=='1'
        self.gmail.on_index = self.remember

    def pref(self, key, default):
        row = self.db.execute("SELECT value FROM preferences WHERE key=?", (key,)).fetchone()
        return row[0] if row else default

    def save_pref(self, key, value):
        self.db.execute('INSERT OR REPLACE INTO preferences VALUES(?,?)',(key,str(value)))

    def settings(self, data):
        minutes = data.get('minutes')
        if type(minutes) is not int or not 1 <= minutes <= 1440 or type(data.get('automatic')) is not bool:
            raise Problem('badRequest')
        with self.lock:
            self.minutes, self.automatic = minutes, data['automatic']
            self.save_pref('minutes', minutes)
            self.save_pref('auto', int(self.automatic))

    def pause(self, reason):
        with self.lock:
            self.paused = reason
            self.save_pref('pause',reason)
            self.wake.set()

    def request_sync(self):
        # Coalesce overlapping triggers into one follow-up pass. Handoff and exit
        # use the same lock, including the last instant before the worker exits.
        with self.sync_guard:
            self.pending_sync.set()
            if not self.sync_running:
                self.sync_running = True
                threading.Thread(target=self._drain_sync,daemon=True).start()

    def _drain_sync(self):
        while True:
            with self.sync_guard:
                if not self.pending_sync.is_set():
                    self.sync_running = False
                    return
                self.pending_sync.clear()
            self.refresh()

    def remember(self, uid, key, mid):
        with self.lock:
            if not self.gmail.active(uid):
                return
            self.db.execute("""INSERT OR IGNORE INTO jobs(id,mid,status)
                SELECT id,?,CASE WHEN json_extract(detail,'$.method')='chatgpt' THEN 'done' ELSE 'localOnly' END
                FROM mail WHERE id=? AND source=?""",(mid,key,uid))
            self.db.execute("UPDATE jobs SET mid=? WHERE id=? AND mid IS NULL",(mid,key))

    def sync_gmail(self, uid, known, today):
        self.progress[uid] = 0
        try:
            super().sync_gmail(uid,known,today)
        finally:
            self.progress.pop(uid,None)

    def eligible(self, source, sender):
        account=self.gmail.active(source)
        return bool(account and self.selection['provider']=='chatgpt'
                    and source in self.selection.get('mailboxes',[])
                    and allowed_sender(sender,account.get('blocked',[])))

    def drop_gmail(self, uid):
        with self.lock:
            for key, in self.db.execute("SELECT id FROM mail WHERE source=?",(uid,)):
                self.memory.pop(key,None)
                self.active_jobs.pop(key,None)
            super().drop_gmail(uid)

    def import_mail(self,key,stamp,mail,source='imap',item=None):
        if source=='imap':
            return super().import_mail(key,stamp,mail,source,item)
        analysis=local(mail,self.language)
        category=mail_category(mail,analysis['important'],item.get('labelIds',[]))
        detail=dict(analysis,sender=mail['sender'],subject=mail['subject'],fallback=False,
                    category=category,thread=item.get('threadId',''),method='local')
        state='pending' if analysis['important'] or category in ('urgent','reply','action') else 'info'
        with self.lock:
            if not self.gmail.active(source):
                return
            status='localOnly'
            if self.selection['provider']=='chatgpt':
                if not self.eligible(source,mail['sender']):
                    status='excluded'
                elif self.automatic:
                    status='queued'
            self.db.execute('BEGIN IMMEDIATE')
            try:
                new=self.db.execute('INSERT OR IGNORE INTO mail(id,received,detail,state,task,source) VALUES(?,?,?,?,?,?)',
                                    (key,stamp,json.dumps(detail),state,'',source)).rowcount
                if new:
                    self.db.execute('INSERT INTO jobs(id,mid,status) VALUES(?,?,?)',(key,item['id'],status))
                self.db.commit()
            except Exception:
                self.db.rollback()
                raise
            if new:
                self.progress[source]=self.progress.get(source,0)+1
                if status=='queued':
                    if len(self.memory)<100:
                        self.memory[key]=mail
                    self.wake.set()

    def enqueue(self, scope, key='', confirm=False, ids=None):
        if confirm is not True or scope not in ('today','single','remaining','retry'):
            raise Problem('consentNeeded')
        chosen=set(ids) if isinstance(ids,list) else None
        count=0
        with self.lock:
            if self.selection['provider']!='chatgpt':
                raise Problem('chooseMailbox')
            rows=self.db.execute("""SELECT m.id,m.source,m.received,m.detail,j.status FROM mail m
                      LEFT JOIN jobs j ON m.id=j.id WHERE m.state!='removed'""").fetchall()
            for mid,source,stamp,raw,status in rows:
                if chosen is not None and mid not in chosen:
                    continue
                if status in ('running','queued','retrying'):
                    continue
                if scope=='single' and key!=mid:
                    continue
                if scope=='retry' and status!='failed':
                    continue
                if scope in ('today','remaining') and stamp[:10]!=date.today().isoformat():
                    continue
                detail=json.loads(raw)
                if scope=='remaining' and detail.get('method')=='chatgpt':
                    continue
                if not self.eligible(source,detail['sender']):
                    continue
                self.db.execute("""INSERT INTO jobs(id,status) VALUES(?,'queued') ON CONFLICT(id)
                         DO UPDATE SET status='queued',attempts=0,due=0,error=''""",(mid,))
                count+=1
        self.wake.set()
        return count

    def consume(self):
        while True:
            self.wake.clear()
            try:
                if self.process_one():
                    continue
            except Exception:
                self.pause('interrupted')
            self.wake.wait(2)

    def process_one(self):
        with self.lock:
            if self.paused:
                return False
            row=self.db.execute("""SELECT j.id,j.mid,m.source,m.detail,j.attempts,m.received FROM jobs j
                         JOIN mail m ON j.id=m.id WHERE j.status IN ('queued','retrying')
                         AND j.due<=? ORDER BY j.due,m.received DESC LIMIT 1""",(time.time(),)).fetchone()
            if not row:
                return False
            key,mid,uid,raw,attempts,stamp=row
            detail=json.loads(raw)
            mail=self.memory.pop(key,None)
            if not self.eligible(uid,detail['sender']):
                self.db.execute("UPDATE jobs SET status='excluded',error='' WHERE id=?",(key,))
                return True
            selection=self.selection
            model=selection['model']
            effort=selection.get('effort') or ('low' if model=='gpt-6.1-terra' else 'default')
            self.db.execute("UPDATE jobs SET status='running',attempts=attempts+1,model=?,effort=? WHERE id=?",
                            (model,effort,key))
            self.job_serial+=1
            job=self.job_serial
            self.active_jobs[key]=job
        error=''
        started=None
        usage={}
        try:
            if not mail:
                if not mid:
                    self.gmail.index_day(uid,date.fromisoformat(stamp[:10]))
                    with self.lock:
                        match=self.db.execute('SELECT mid FROM jobs WHERE id=?',(key,)).fetchone()
                        mid=match and match[0]
                if not mid or gmail_key(uid,mid)!=key:
                    raise Problem('missingMail')
                item=self.gmail.get(uid,'messages/'+mid,format='full',fields='id,snippet,payload')
                if item.get('id')!=mid:
                    raise Problem('missingMail')
                mail=parse_message(item,self.language)
            with self.lock:
                if self.active_jobs.get(key)!=job or not self.eligible(uid,mail['sender']) or self.selection is not selection:
                    raise Problem('excluded')
                if self.paused:
                    self.active_jobs.pop(key,None)
                    self.db.execute("UPDATE jobs SET status='queued',attempts=? WHERE id=?",(attempts,key))
                    return False
                context = self.context.for_mail(selection,uid) if self.context else ''
            started=time.monotonic()
            self.chat.usage.current={}
            result=analyze_selected(self,selection,mail,self.language,context)
            category=result.get('category') or mail_category(mail,result['important'],[])
            updated=dict(detail,**result)
            updated.update(category=category,method='chatgpt',fallback=False)
            state='pending' if result['important'] or category in ('urgent','reply','action') else 'info'
        except Problem as exc:
            error=str(exc)
        except Exception:
            error='planUnavailable' if started else 'googleFailed'
        with self.lock:
            if started:
                usage=self.chat.usage.current
                self.record(model,effort,started,error,usage)
            if self.active_jobs.pop(key,None)!=job:
                return True
            status='failed'
            due=0
            if not error:
                self.db.execute("UPDATE mail SET detail=?,state=? WHERE id=? AND state IN ('pending','info')",
                                (json.dumps(updated),state,key))
                status='done'
            elif error=='excluded':
                status='excluded'
            elif error in ('planUnavailable','googleFailed','googleLimit') and attempts<len(RETRY_DELAYS):
                status='retrying'
                due=time.time()+RETRY_DELAYS[attempts]
            elif error in STOP_ERRORS and self.selection is selection:
                self.pause(error)
            self.db.execute("UPDATE jobs SET status=?,error=?,due=? WHERE id=?",(status,error,due,key))
        return True

    def record(self,model,effort,started,error,usage):
        with self.lock:
            self.db.execute('INSERT INTO calls VALUES(?,?,?,?,?,?,?)',
                (datetime.now().isoformat(timespec='seconds'),model,effort,
                 int((time.monotonic()-started)*1000),error,usage.get('input_tokens'),usage.get('output_tokens')))
            self.db.execute("DELETE FROM calls WHERE stamp<?",((date.today()-timedelta(days=30)).isoformat(),))

    def dashboard(self,mails,boxes):
        with self.lock:
            jobs={k:dict(status=s,error=e,attempts=a,model=m,effort=f,due=t)
                  for k,s,e,a,m,f,t in self.db.execute('SELECT id,status,error,attempts,model,effort,due FROM jobs')}
            counts={}
            for m in mails:
                entry=jobs.get(m['id'],dict(status='done' if m['method']=='chatgpt' else 'localOnly'))
                m['job']=entry
                m['eligible']=self.eligible(m['source'],m['sender'])
                if not m['eligible'] and entry['status']=='localOnly' and self.selection['provider']=='chatgpt':
                    entry['status']='excluded'
                counts[entry['status']]=counts.get(entry['status'],0)+1
            for b in boxes:
                b['received']=sum(m['source']==b['id'] and m['stamp'][:10]==date.today().isoformat() for m in mails)
                b['importing']=self.progress.get(b['id'])
            calls=[dict(stamp=s,model=m,effort=f,ms=t,error=e,inputs=i,outputs=o)
                   for s,m,f,t,e,i,o in self.db.execute('SELECT * FROM calls ORDER BY rowid DESC LIMIT 30')]
            n,i,o,known=self.db.execute('SELECT count(*),sum(inputs),sum(outputs),count(inputs) FROM calls WHERE stamp>=?',
                                        (date.today().isoformat(),)).fetchone()
            return dict(counts=counts,paused=self.paused,minutes=self.minutes,automatic=self.automatic,
                        calls=calls,total=n,inputs=i,outputs=o,known=known)
