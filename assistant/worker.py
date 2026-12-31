"""Private JSON-lines companion for the Daycue Electron main process."""
import base64
import json
import os
import re
import secrets
import sys
import threading
import time
from datetime import date, timedelta
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from mailstep.chatgpt import ChatGPT
from mailstep.pipeline import QueuedDesk
from mailstep.context import WorkContext, preview
from mailstep.gmail import Gmail
from mailstep.i18n import DEFAULT, LANGUAGES, MESSAGES
from mailstep.providers import configure
from mailstep.services import Problem
from mailstep.vault import Vault


class Callback(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def do_GET(self):
        owner = self.server.owner
        path = urlsplit(self.path)
        if self.headers.get('Host') != self.server.host:
            return self.send_error(403)
        if path.path == '/start/' + self.server.ticket and self.server.ticket:
            self.server.ticket = ''
            self.send_response(303)
            self.send_header('Set-Cookie','dc_state='+self.server.cookie+'; HttpOnly; SameSite=Lax; Path=/; Max-Age=600')
            self.send_header('Location', self.server.authorize)
            self.send_header('Cache-Control','no-store')
            self.send_header('Referrer-Policy','no-referrer')
            self.end_headers()
            return
        if path.path != self.server.route or not path.query:
            return self.send_error(404)
        try:
            query = parse_qs(path.query, keep_blank_values=True, max_num_fields=30)
            cookie = SimpleCookie(self.headers.get('Cookie','')).get('dc_state')
            if not cookie or not secrets.compare_digest(self.server.cookie,cookie.value) or any(len(v)!=1 for v in query.values()):
                return self.send_error(403)
            _, result = self.server.provider.finish({k:v[0] for k,v in query.items()},cookie.value)
            ok = True
        except Exception as exc:
            result = str(exc) if isinstance(exc,Problem) else 'loginInvalid'
            ok = False
        owner.event = dict(key=result,seq=secrets.token_hex(8))
        body = ('Connected. Return to Daycue. / 已连接，请返回 Daycue。' if ok else
                'Sign-in incomplete. Return to Daycue. / 登录未完成，请返回 Daycue。').encode()
        self.send_response(200)
        self.send_header('Content-Type','text/plain; charset=utf-8')
        self.send_header('Cache-Control','no-store')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Set-Cookie','dc_state=; Path=/; Max-Age=0')
        self.end_headers()
        self.wfile.write(body)
        self.server.shutdown()


class Assistant:
    def __init__(self, folder, key):
        self.folder = folder
        vault = Vault(key)
        self.gmail = Gmail(folder/'gmail.json','',vault)
        self.chat = ChatGPT(folder/'chatgpt.json','',vault)
        self.desk = QueuedDesk({},folder/'inbox.sqlite',chat=self.chat,gmail=self.gmail)
        self.desk.db.execute('CREATE TABLE IF NOT EXISTS decisions(id TEXT PRIMARY KEY, state TEXT, stamp TEXT)')
        self.desk.context = WorkContext(folder/'personal-context.json')
        self.event = dict(key='loginExpired',seq=secrets.token_hex(8)) if vault.lost else None
        self.server = None
        self.last_refresh = 0


    def login(self, google, uid):
        if self.server:
            self.server.shutdown()
            self.server.server_close()
        server = ThreadingHTTPServer(('127.0.0.1',0),Callback)
        server.host = f'127.0.0.1:{server.server_port}'
        base = 'http://' + server.host
        server.owner = self
        server.route = '/' if google else '/auth/callback'
        server.provider = self.gmail if google else self.chat
        server.provider.callback = base + server.route
        server.ticket = secrets.token_urlsafe(32)
        server.authorize, server.cookie = server.provider.start(uid)
        self.server = server
        threading.Thread(target=server.serve_forever,daemon=True).start()
        timer = threading.Timer(600,server.shutdown)
        timer.daemon = True
        timer.start()
        return dict(open=base+'/start/'+server.ticket)

    def refresh(self):
        self.last_refresh = time.monotonic()
        self.desk.request_sync()

    def start(self):
        def loop():
            while True:
                time.sleep(3)
                if self.last_refresh and time.monotonic()-self.last_refresh >= self.desk.minutes*60:
                    self.refresh()
        threading.Thread(target=loop,daemon=True).start()
        threading.Thread(target=self.desk.consume,daemon=True).start()

    def snapshot(self):
        s = self.desk.snapshot()
        with self.desk.lock:
            db = self.desk.db
            db.execute("DELETE FROM decisions WHERE stamp < ?", ((date.today()-timedelta(days=14)).isoformat(),))
            decisions = dict(db.execute('SELECT id,state FROM decisions'))
        mails = []
        for item in s['mails']:
            if not re.fullmatch('[a-f0-9]{64}',item['id']) or item['state'] in ('unknown','sending','later'):
                continue
            row = {k:item.get(k,'') for k in ('id','source','stamp','sender','subject','title','summary','reason','category','method','state','address','thread')}
            if row['state']!='added':
                row['state'] = decisions.get(row['id'],row['state'])
            mails.append(row)
        selection = s['selection']
        warning = selection.get('paused') or s.get('notice') or next(
            (b['warning'] for b in s['gmail']['boxes'] if b.get('warning')), '')
        return dict(context=self.desk.context.status(selection),pipeline=self.desk.dashboard(mails,s['gmail']['boxes']),mails=mails, boxes=s['gmail']['boxes'], configured=s['gmail']['configured'],
                    accounts=self.chat.public(), selection=selection,
                    engine=s['engine'], synced=s['synced'], syncing=self.desk.sync_running or s['busy'], warning=warning,
                    event=self.event, today=date.today().isoformat())

    def command(self, req):
        action = req['action']
        uid = req.get('uid','')
        lang = req.get('language',DEFAULT)
        if lang in LANGUAGES:
            self.desk.language=lang
        if req.get('source','native') != 'native':
            raise Problem('badRequest')
        if action=='memoryPreview':
            return dict(parts=preview(req.get('encoded'),req.get('extension')))
        if action=='memoryRead':
            return self.desk.context.read(self.desk.selection)
        if action in ('memorySave','memoryDelete','memoryDisable'):
            with self.desk.lock:
                if action=='memoryDisable':
                    self.desk.context.disable()
                else:
                    self.desk.context.update(req,self.desk.selection)
            return self.snapshot()
        if action=='decision':
            key, state = req['id'],req['state']
            if not re.fullmatch('[a-f0-9]{64}',key) or state not in ('added','ignored','pending'):
                raise Problem('badRequest')
            with self.desk.lock:
                db=self.desk.db
                if db.execute("SELECT 1 FROM decisions WHERE id=? AND state='added'",(key,)).fetchone():
                    raise Problem('handled')
                db.execute('INSERT OR REPLACE INTO decisions VALUES(?,?,?)',(key,state,date.today().isoformat()))
        else:
            if action in ('gmailLogin','login'):
                return self.login(action=='gmailLogin',uid)
            if action=='gmailClient':
                self.gmail.install(req['client'])
            if action=='gmailSave':
                self.gmail.update(uid,req['enabled'],req['blocked'])
                self.refresh()
            if action=='gmailRemove':
                try:
                    self.gmail.remove(uid)
                finally:
                    if uid not in self.gmail.data['accounts']:
                        self.desk.drop_gmail(uid)
            if action=='settings':
                self.desk.settings(req)
            if action=='queue':
                count=self.desk.enqueue(req.get('scope'),req.get('id'),req.get('confirm'),req.get('ids'))
                return dict(self.snapshot(),enqueued=count)
            if action=='pause':
                self.desk.pause('manualPause' if req['paused'] else '')
            if action=='test':
                started=time.monotonic()
                self.chat.usage.current={}
                err=''
                try:
                    return configure(self.desk,req)
                except Exception as exc:
                    err=str(exc) if isinstance(exc,Problem) else 'badReply'
                    raise
                finally:
                    if req.get('confirm') and req.get('provider')=='chatgpt':
                        self.desk.record(req.get('model',''),req.get('effort') or 'default',started,err,self.chat.usage.current)
            if action=='models':
                return configure(self.desk,req)
            if action in ('logout','provider'):
                configure(self.desk,req)
                if self.desk.paused!='manualPause':
                    self.desk.pause('')
            if action=='refresh' or not self.last_refresh:
                self.refresh()
        return self.snapshot()


def main():
    os.umask(0o077)
    folder = Path(sys.argv[1])
    folder.mkdir(parents=True,exist_ok=True,mode=0o700)
    # Electron sends the key first. Arguments and the environment are readable by other processes.
    service = Assistant(folder,base64.b64decode(json.loads(sys.stdin.readline())['key']))
    service.start()
    for line in sys.stdin:
        req = {}
        try:
            req = json.loads(line)
            reply = dict(value=service.command(req))
        except Exception as exc:
            code = str(exc) if isinstance(exc,Problem) else 'unavailable'
            reply = dict(error=code if code in MESSAGES[DEFAULT] else 'unavailable')
        print(json.dumps(dict(reply,serial=req.get('serial'))),flush=True)


if __name__=='__main__':
    main()
