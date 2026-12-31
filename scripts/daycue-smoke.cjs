// Run after scripts/daycue-mac.sh. Uses an isolated profile and Keychain, and no network account.
const { _electron } = require('playwright');
const assert = require('node:assert/strict');
const { mkdirSync, mkdtempSync, readFileSync } = require('node:fs');
const { resolve } = require('node:path');
const { execFileSync } = require('node:child_process');

const root = resolve(__dirname, '..');
const profile = mkdtempSync(resolve(root, '.tmp/daycue-qa-'));
const executablePath = resolve(
  root,
  '.tmp/daycue-mac/mac-arm64/Daycue.app/Contents/MacOS/Daycue',
);
// macOS resolves the login Keychain from HOME, so the real one is never touched.
const home = resolve(profile, 'home');
const env = { ...process.env, HOME: home };
for (const dir of ['Keychains', 'Preferences']) {
  mkdirSync(resolve(home, 'Library', dir), { recursive: true });
}
for (const args of [
  ['create-keychain', '-p', '', 'login.keychain'],
  ['default-keychain', '-s', 'login.keychain'],
  ['unlock-keychain', '-p', '', 'login.keychain'],
  ['set-keychain-settings', 'login.keychain'],
]) {
  execFileSync('security', args, { env });
}
// Seeds the plain sign-in files that 0.6.1 wrote, so each run also covers the upgrade.
execFileSync(
  'python3',
  [
    '-c',
    `
import sys
from datetime import datetime
from pathlib import Path
from hashlib import sha256
from mailstep.desk import Desk
from mailstep.i18n import MESSAGES
root = Path(sys.argv[1]) / 'Assistant'
root.mkdir()
d = Desk({}, root / 'inbox.sqlite')
for i,(sender,subject,body,*etc) in enumerate(MESSAGES['zh-CN']['mails']):
    key = sha256(str(i).encode()).hexdigest()
    d.import_mail(key,datetime.now().replace(hour=15-i,minute=i+10).isoformat(),
                  dict(sender=sender,subject=subject,body=body))
from mailstep.chatgpt import private_save, DIRECT
from mailstep.pipeline import QueuedDesk
from types import SimpleNamespace
import json
private_save(root/'gmail.json',dict(client={'client_id':'example'},accounts={
    'test':dict(email='studio@example.org',enabled=False),
    'other':dict(email='personal@example.org',enabled=False)}))
private_save(root/'chatgpt.json',dict(host='example',accounts={'demo':dict(label='studio@example.org',scope=DIRECT,access_token='fixture')}))
d.db.execute("UPDATE mail SET source=CASE WHEN rowid%2=0 THEN 'test' ELSE 'other' END")
d.db.execute("INSERT INTO preferences VALUES('ai',?)",(json.dumps(dict(provider='chatgpt',uid='demo',model='gpt-6.1-terra',mailboxes=['test','other'])),))
d.db.close()
d=QueuedDesk({},root/'inbox.sqlite',gmail=SimpleNamespace())
for n in range(3):
    d.db.execute('INSERT INTO calls VALUES(?,?,?,?,?,?,?)',(datetime.now().isoformat(),'gpt-6.1-terra','low',960,'',321,97))
d.db.close()
`,
    profile,
  ],
  { cwd: resolve(root, 'assistant') },
);

const launch = () =>
  _electron.launch({
    executablePath,
    env,
    args: ['--user-data-dir=' + profile, '--disable-tray', '--lang=zh-CN'],
  });

// Sign-ins must be sealed on disk and still open after a restart.
async function checkSignIns() {
  const read = (name) => readFileSync(resolve(profile, 'Assistant', name), 'utf8');
  for (const name of ['gmail.json', 'chatgpt.json']) {
    assert.deepEqual(Object.keys(JSON.parse(read(name))), ['sealed']);
  }
  const app = await launch();
  try {
    const w = await app.firstWindow();
    await w.locator('a[href*="daycue"]').first().waitFor();
    const reply = await w.evaluate(() =>
      window.ea.daycue({ action: 'snapshot', source: 'native' }),
    );
    assert.equal(reply.error, undefined);
    assert.deepEqual(
      reply.value.accounts.map((a) => a.signed),
      [true],
    );
    assert.equal(reply.value.boxes.length, 2);
    assert.ok(!JSON.stringify(reply).includes('fixture'));
  } finally {
    await app.close();
  }
}

async function run() {
  const app = await launch();
  try {
    const w = await app.firstWindow();
    w.setDefaultTimeout(10000);
    const click = (selector) => w.locator(selector).first().click();
    const screenshot = (name) =>
      w.screenshot({ scale: 'css', path: resolve(profile, name + '.png') });
    const assistant = 'a[href*="daycue"]';
    const tabs = w.locator('daycue-page nav button');
    const actions = 'daycue-page article .actions button';
    const field = w.locator('mat-dialog-container input');
    const current = () => w.locator('daycue-page article').count();
    await click(assistant);
    await click('button.power');
    await w.locator('.prefs .minutes').waitFor();
    await w.locator('.prefs .minutes').fill('8');
    await click('.prefs section:last-of-type .row button');
    await w.locator('.workspace [role=status]').first().waitFor();
    await w.waitForTimeout(320);
    await screenshot('connections');
    const memory = w.locator('daycue-context');
    const draft = memory.locator('textarea');
    const edit = async () => memory.locator('.buttons button').first().click();
    const save = async () => memory.locator('.buttons button').first().click();
    const approve = async () => w.locator('mat-dialog-container button').last().click();
    await edit();
    await draft.fill('Work on Project Delta');
    await save();
    await draft.waitFor({ state: 'hidden' });
    await edit();
    assert.equal(await draft.inputValue(), 'Work on Project Delta');
    // Stub the system picker only. Read the real archive via the packaged bridge.
    const zip = resolve(profile, 'claude-memory.zip');
    execFileSync('python3', [
      '-c',
      `
import sys,zipfile
with zipfile.ZipFile(sys.argv[1],'w',zipfile.ZIP_DEFLATED) as z:
    z.writestr('memory.md','Work on Project Delta\\nPriority: new contracts')
    z.writestr('private.md','Never select this example')
`,
      zip,
    ]);
    await app.evaluate(({ dialog }, file) => {
      dialog.showOpenDialog = async () => ({ canceled: false, filePaths: [file] });
    }, zip);
    await memory.locator('.tools button').last().click();
    await memory.locator('.preview input').first().check();
    await memory.locator('.preview button').first().click();
    await memory.locator('.preview').waitFor({ state: 'detached' });
    await w.waitForFunction(() =>
      document.querySelector('#profileText')?.value.includes('Priority: new contracts'),
    );
    assert.equal(
      await draft.inputValue(),
      'Work on Project Delta\nPriority: new contracts',
    );
    await draft.fill(
      '我负责产品发布和客户访谈。\n优先关注发布审批和客户明确要求回复的邮件。\n抄送的周报通常只需要摘要。',
    );
    await memory.locator('input[type=checkbox]').first().check();
    await memory.locator('input[type=checkbox]').nth(1).check();
    await memory.evaluate((el) => el.scrollIntoView({ block: 'center' }));
    await w.waitForTimeout(400);
    await screenshot('memory');
    await save();
    await approve();
    await draft.waitFor({ state: 'hidden' });
    await memory.locator('.buttons button').nth(1).click();
    await memory.locator('.buttons button').nth(2).waitFor({ state: 'detached' });
    await edit();
    assert.equal(await memory.locator('input[type=checkbox]').first().isChecked(), false);
    await memory.locator('.buttons button').last().click();
    await memory.locator('.buttons button').last().click();
    await approve();
    await memory.locator('.buttons button').nth(1).waitFor({ state: 'detached' });

    await tabs.nth(2).click();
    await w.locator('.flow .usage').waitFor();
    assert.equal(await w.locator('.flow .usage dd').count(), 3);
    assert.equal(await w.locator('.flow .stages').count(), 0);
    await w.waitForTimeout(320);
    await screenshot('pipeline');
    await click('.flow details summary');
    assert.equal(await w.locator('.flow tbody tr').count(), 3);
    await tabs.first().click();
    await w.locator(actions).first().waitFor();
    assert.equal(await current(), 3);
    assert.equal(await w.locator('daycue-page article details').count(), 0);
    assert.equal(await w.locator('daycue-page article .reason').count(), 3);
    assert.equal(await w.locator(actions).count(), 6);
    await screenshot('suggestions');
    await click(actions);
    await field.waitFor();
    await click('mat-dialog-container button');
    await field.waitFor({ state: 'hidden' });
    assert.equal(await current(), 3);
    await click(actions);
    await field.waitFor();
    await w.waitForTimeout(550);
    const title = '确认新版首页的文案与定价';
    await field.fill(title);
    await w.waitForTimeout(350);
    assert.equal(await field.inputValue(), title);
    await screenshot('confirm');
    await w.locator('mat-dialog-container button').last().click();
    await click('a[href*="tag/TODAY/tasks"]');
    await w.getByText(title, { exact: true }).first().waitFor();
    await w.waitForTimeout(1300);
    await w.reload();
    await w.locator('daycue-brief button').waitFor();
    assert.equal(await w.getByText(title, { exact: true }).count(), 1);
    await click('daycue-brief button');
    await w.waitForTimeout(700);
    await screenshot('today');
    await click('play-button button');
    const play = w.locator('play-button button mat-icon').first();
    await w.waitForTimeout(1400);
    assert.equal((await play.textContent()).trim(), 'pause');
    await screenshot('timer');
    await click('play-button button');
    await w.waitForTimeout(450);
    assert.equal((await play.textContent()).trim(), 'play_arrow');
    await click(assistant);
    await w.locator(actions).first().waitFor();
    assert.equal(await current(), 2);
    await tabs.last().click();
    await click('.prefs section:last-of-type label input[type=checkbox]');
    await click('nav-item[data-tag-id="TODAY"] button.nav-link');
    await w.getByText(title, { exact: true }).first().waitFor();
    assert.equal(await w.locator('daycue-brief button').count(), 0);
    await click('a[href*="config"]');
    await click('.page-settings a[href*="daycue"]');
    await w.locator('daycue-page .power').waitFor();
    await click('button.power');
  } finally {
    await app.close();
  }
  await checkSignIns();
  console.log('PASS', profile);
}
run().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
