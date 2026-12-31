# Build and develop Daycue

[Home](../../README.md) · [Gmail setup guide](../public/how-to/review-mail-in-daycue.md) · [简体中文](development.zh-CN.md)

## Build the Mac app

You need:

- A Mac with Apple silicon
- Xcode Command Line Tools
- Python 3.13
- The Node version listed in `package.json`

From the project root, run:

```sh
npm ci
node node_modules/electron/install.js
bash scripts/daycue-mac.sh
```

The app is saved to `.tmp/daycue-mac/mac-arm64/Daycue.app`. It's signed for local use only and isn't notarized by Apple. After each rebuild, macOS may ask whether Daycue can use Keychain. Select **Always Allow**, or it asks again each time you open the app.

The script creates its own Python environment and runs the assistant tests before packaging. To use an existing environment, set `DAYCUE_PYTHON` to the full path of its Python. It needs `assistant/requirements.txt` and PyInstaller 6.22.3.

## Run the tests

```sh
# Opens the packaged app with sample data and a temporary Keychain. No accounts needed.
node scripts/daycue-smoke.cjs

# Assistant tests
cd assistant && ../.tmp/venv/bin/python -m unittest
```

## How it works

The app uses Angular and Electron. A separate Python process on your Mac syncs Gmail and prepares suggestions, either with local rules or with ChatGPT for the inboxes you allow.

ChatGPT receives the sender, the subject, and up to 3,000 characters of the body. If you turn on personal context, it receives that too. The prompt tells the model to treat email as untrusted, and only you can turn a suggestion into a task.

Google and ChatGPT sign-ins are saved in the `Assistant` folder, encrypted with AES-256-GCM. The key is sealed with Electron `safeStorage`, which uses the macOS Keychain, and passed to the Python process when it starts. If Keychain isn't available, the assistant stays off instead of saving sign-ins unencrypted.

| Path                      | What it does                                              |
| ------------------------- | --------------------------------------------------------- |
| `src/app/features/daycue` | Daily brief, assistant pages, and task confirmation       |
| `electron/daycue.ts`      | Connects the app to the assistant process                 |
| `electron/daycue-key.ts`  | Keeps the key for saved sign-ins in Keychain              |
| `assistant/worker.py`     | Starts the assistant and handles sign-in and decisions    |
| `assistant/mailstep`      | Gmail sync, analysis queue, model calls, personal context |
| `assistant/tests`         | Tests that don't need a real inbox                        |
| `daycue-builder.yml`      | Mac packaging settings and the Daycue version             |

## Upstream version

Daycue is based on Super Productivity 20.4.0, commit `af13577`. `package.json` keeps the upstream version because the app uses it to check data and plugin compatibility.
