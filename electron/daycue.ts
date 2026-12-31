import { app, BrowserWindow, dialog, ipcMain, shell } from 'electron';
import { spawn, ChildProcessWithoutNullStreams } from 'node:child_process';
import { readFile, stat } from 'node:fs/promises';
import { join } from 'node:path';
import { createInterface } from 'node:readline';
import { pathToFileURL } from 'node:url';
import { openCredentialKey } from './daycue-key';
import { IPC } from './shared-with-frontend/ipc-events.const';

interface Reply {
  serial: number;
  error?: string;
  value?: { open?: string };
}

const ACTIONS = new Set([
  'source',
  'memoryRead',
  'memorySave',
  'memoryPreview',
  'memoryDisable',
  'memoryDelete',
  'settings',
  'pause',
  'queue',
  'snapshot',
  'refresh',
  'decision',
  'login',
  'logout',
  'models',
  'test',
  'provider',
  'gmailClient',
  'gmailLogin',
  'gmailSave',
  'gmailRemove',
  'stop',
]);

let child: ChildProcessWithoutNullStreams | undefined;
let serial = 0;
let credentialKey: Promise<string> | undefined;
const pending = new Map<number, (reply: Reply) => void>();

const stopWorker = (): void => {
  const service = child;
  child = undefined;
  service?.stdin.end();
  if (service) setTimeout(() => service.kill(), 1500).unref();
  for (const [id, resolve] of pending) resolve({ serial: id, error: 'unavailable' });
};

const dataFolder = (): string => join(app.getPath('userData'), 'Assistant');

const startWorker = (key: string): ChildProcessWithoutNullStreams => {
  const executable = join(process.resourcesPath, 'assistant', 'daycue-assistant');
  const data = dataFolder();
  const processRef = app.isPackaged
    ? spawn(executable, [data])
    : spawn(process.env.DAYCUE_PYTHON || 'python3', [
        join(app.getAppPath(), 'assistant', 'worker.py'),
        data,
      ]);
  child = processRef;
  const finish = (): void => {
    if (child === processRef) stopWorker();
  };
  processRef.once('error', finish);
  processRef.once('exit', finish);
  processRef.stdin.on('error', finish);
  processRef.stderr.resume();
  createInterface({ input: processRef.stdout }).on('line', (line) => {
    try {
      const reply = JSON.parse(line) as Reply;
      pending.get(reply.serial)?.(reply);
    } catch {
      finish();
    }
  });
  processRef.stdin.write(JSON.stringify({ key }) + '\n');
  return processRef;
};

const request = async (payload: Record<string, unknown>): Promise<Reply> => {
  const id = ++serial;
  let key: string;
  try {
    // Asked once per launch: the page polls, and a denied prompt must not return
    // every few seconds.
    key = await (credentialKey ??= openCredentialKey(dataFolder()));
  } catch {
    return { serial: id, error: 'keychainError' };
  }
  const worker = child || startWorker(key);
  return new Promise((resolve) => {
    const timeout = setTimeout(() => {
      pending.delete(id);
      resolve({ serial: id, error: 'unavailable' });
    }, 100000);
    pending.set(id, (reply) => {
      clearTimeout(timeout);
      pending.delete(id);
      resolve(reply);
    });
    worker.stdin.write(JSON.stringify({ ...payload, serial: id }) + '\n');
  });
};

// The only file we read is explicitly chosen by the user. No path, OAuth secret,
// browser cookie or refresh token is handed to the renderer.
export const initDaycue = (win: BrowserWindow): void => {
  ipcMain.removeHandler(IPC.DAYCUE);
  ipcMain.handle(IPC.DAYCUE, async (event, raw: Record<string, unknown>) => {
    const expected = pathToFileURL(
      join(__dirname, '../.tmp/angular-dist/browser/index.html'),
    ).href;
    const sender = event.senderFrame;
    if (
      !sender ||
      event.sender !== win.webContents ||
      sender !== event.sender.mainFrame ||
      sender.url.split('#')[0] !== expected ||
      !ACTIONS.has(String(raw?.action))
    ) {
      return { error: 'unavailable' };
    }
    if (raw.action === 'stop') {
      stopWorker();
      return { value: {} };
    }
    const input = { ...raw };
    if (input.action === 'memoryPreview') {
      const selected = await dialog.showOpenDialog(win, {
        properties: ['openFile'],
        filters: [{ name: 'Memory', extensions: ['md', 'markdown', 'txt', 'zip'] }],
      });
      if (selected.canceled) return { value: { parts: [] } };
      try {
        const file = selected.filePaths[0];
        const info = await stat(file);
        if (!info.isFile() || info.size > 4194304) return { error: 'memoryFileError' };
        input.extension = file.slice(file.lastIndexOf('.')).toLowerCase();
        input.encoded = (await readFile(file)).toString('base64');
      } catch {
        return { error: 'memoryFileError' };
      }
    }
    if (input.action === 'gmailClient') {
      const selected = await dialog.showOpenDialog(win, {
        properties: ['openFile'],
        filters: [{ name: 'Google OAuth', extensions: ['json'] }],
      });
      if (selected.canceled) return { error: 'loginCancelled' };
      try {
        const file = selected.filePaths[0];
        if ((await stat(file)).size > 24576) return { error: 'googleClient' };
        const { installed } = JSON.parse(await readFile(file, 'utf8'));
        input.client = {
          installed: {
            client_id: installed.client_id,
            client_secret: installed.client_secret,
          },
        };
      } catch {
        return { error: 'googleClient' };
      }
    }
    const reply = await request(input);
    if (reply.value?.open) {
      if (!/^http:\/\/127\.0\.0\.1:\d+\/start\/[a-zA-Z0-9_-]+$/.test(reply.value.open)) {
        return { error: 'unavailable' };
      }
      await shell.openExternal(reply.value.open);
      return { value: {} };
    }
    return reply;
  });
};
app.once('before-quit', stopWorker);
