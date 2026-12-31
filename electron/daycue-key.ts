import { safeStorage } from 'electron';
import { randomBytes } from 'node:crypto';
import { existsSync, mkdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { writeSecretFile } from './secure-file';

const KEY = /^[A-Za-z0-9+/]{43}=$/;

const unseal = async (sealed: string): Promise<string> => {
  const { result } = await safeStorage.decryptStringAsync(Buffer.from(sealed, 'base64'));
  if (!KEY.test(result)) throw new Error('Unexpected credential key');
  return result;
};

/**
 * The key that seals the assistant's saved sign-ins. It is stored sealed by the
 * system Keychain, so copying the assistant folder does not expose an account.
 * Rejects rather than falling back to readable storage.
 */
export const openCredentialKey = async (folder: string): Promise<string> => {
  const file = join(folder, 'credentials.key');
  if (existsSync(file)) {
    const saved = readFileSync(file, 'utf8');
    try {
      return await unseal(saved);
    } catch (error) {
      // Electron's only signal for a denied prompt or a locked Keychain. The key
      // is still good, so replacing it here would sign the user out for nothing.
      if (String(error).includes('temporarily unavailable')) throw error;
    }
  }
  const key = randomBytes(32).toString('base64');
  const sealed = (await safeStorage.encryptStringAsync(key)).toString('base64');
  if ((await unseal(sealed)) !== key) throw new Error('Keychain did not return the key');
  mkdirSync(folder, { recursive: true, mode: 0o700 });
  writeSecretFile(file, sealed, 'credential key');
  return key;
};
