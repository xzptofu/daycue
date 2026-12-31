const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const Module = require('node:module');

require('ts-node/register/transpile-only');

const originalLoad = Module._load;
const FILE = 'credentials.key';
const DENIED = new Error(
  'safeStorage.decryptStringAsync is temporarily unavailable. Please try again.',
);

// Stands in for one Keychain entry: only the same `secret` opens what it sealed.
const keychain = (secret) => ({
  encryptStringAsync: async (text) =>
    Buffer.from('v10' + secret + Buffer.from(text).toString('hex')),
  decryptStringAsync: async (sealed) => {
    const text = sealed.toString();
    if (!text.startsWith('v10' + secret)) throw new Error('Error while decrypting');
    return {
      shouldReEncrypt: false,
      result: Buffer.from(text.slice(3 + secret.length), 'hex').toString(),
    };
  },
});

const setup = (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'daycue-key-'));
  let storage = keychain('one');
  Module._load = function patchedLoad(request, parent, isMain) {
    if (request === 'electron') {
      return {
        safeStorage: {
          encryptStringAsync: (text) => storage.encryptStringAsync(text),
          decryptStringAsync: (sealed) => storage.decryptStringAsync(sealed),
        },
      };
    }
    if (request === 'electron-log/main') return { warn: () => {} };
    return originalLoad.call(this, request, parent, isMain);
  };
  t.after(() => {
    Module._load = originalLoad;
    fs.rmSync(dir, { recursive: true, force: true });
  });
  // Each test needs its own Keychain, not the one a cached module first saw.
  delete require.cache[require.resolve('./daycue-key.ts')];
  const { openCredentialKey } = require('./daycue-key.ts');
  return {
    dir: path.join(dir, 'Assistant'),
    file: path.join(dir, 'Assistant', FILE),
    open: () => openCredentialKey(path.join(dir, 'Assistant')),
    use: (next) => (storage = next),
  };
};

test('creates one private key and reuses it', async (t) => {
  const { dir, file, open } = setup(t);
  const key = await open();
  assert.equal(Buffer.from(key, 'base64').length, 32);
  assert.equal(await open(), key);
  assert.deepEqual(fs.readdirSync(dir), [FILE]);
  assert.equal(fs.statSync(file).mode & 0o777, 0o600);
  const saved = Buffer.from(fs.readFileSync(file, 'utf8'), 'base64').toString();
  assert.ok(!saved.includes(key));
});

test('keeps the saved key when Keychain access is denied', async (t) => {
  const { file, open, use } = setup(t);
  const key = await open();
  const saved = fs.readFileSync(file, 'utf8');
  // Denied once, then allowed: the working Keychain must not replace a good key.
  let prompts = 0;
  use({
    ...keychain('one'),
    decryptStringAsync: async (sealed) => {
      if (!prompts++) throw DENIED;
      return keychain('one').decryptStringAsync(sealed);
    },
  });
  await assert.rejects(open());
  assert.equal(fs.readFileSync(file, 'utf8'), saved);
  use(keychain('one'));
  assert.equal(await open(), key);
});

test('writes nothing when Keychain cannot seal or reopen a new key', async (t) => {
  const { file, open, use } = setup(t);
  use({
    ...keychain('one'),
    encryptStringAsync: async () => {
      throw new Error('no keychain');
    },
  });
  await assert.rejects(open());
  use({
    ...keychain('one'),
    decryptStringAsync: async () => ({ result: 'other', shouldReEncrypt: false }),
  });
  await assert.rejects(open());
  assert.equal(fs.existsSync(file), false);
});

test('replaces a key only after its Keychain entry is gone', async (t) => {
  const { open, use } = setup(t);
  const key = await open();
  use(keychain('two'));
  const next = await open();
  assert.notEqual(next, key);
  assert.equal(await open(), next);
});

test('replaces a damaged key file', async (t) => {
  const { file, open } = setup(t);
  await open();
  fs.writeFileSync(file, 'damaged');
  const next = await open();
  assert.equal(await open(), next);
});

test('reports an unreadable key file instead of replacing it', async (t) => {
  const { file, open } = setup(t);
  fs.mkdirSync(file, { recursive: true });
  await assert.rejects(open());
  assert.ok(fs.statSync(file).isDirectory());
});
