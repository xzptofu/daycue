<div align="center">

<img src="build/daycue.svg" alt="Daycue icon" width="88" />

# Daycue

**Your all-in-one personal to-do hub**

AI sums up each email. You decide what becomes a task.

English · [简体中文](README.zh-CN.md)

<a href="docs/daycue/images/demo.en.mp4"><img src="docs/daycue/images/demo.en.webp" alt="Demo: an email from a friend becomes a task in Today" width="820" /></a>

<sub>Sample data, with animation added. [Watch the video](docs/daycue/images/demo.en.mp4)</sub>

</div>

## Why I built it

I wanted one page for my to-dos, where AI also reads my new email and keeps the list up to date.

Daycue is built on [Super Productivity](https://github.com/super-productivity/super-productivity), an open-source to-do app.

## What it does

- Sums up new email from one or more Gmail accounts
- Connects an AI agent that finds to-dos in new email and adds them to Today once you confirm
- Imports personal context from your memory in ChatGPT and other AI apps (optional)
- Plans tasks and tracks time

## Privacy

- Read-only access to Gmail
- Only the inboxes you choose are sent to ChatGPT
- Summaries are stored on your Mac, and there's no Daycue server
- Sign-in tokens are encrypted on your Mac, with the key protected by Keychain

## Try it

Daycue is an early version for Macs with Apple silicon. For now, you build it yourself:

```sh
npm ci
node node_modules/electron/install.js
bash scripts/daycue-mac.sh
open .tmp/daycue-mac/mac-arm64/Daycue.app
```

Tasks and time tracking work right away. To add email, follow the [Gmail setup guide](docs/public/how-to/review-mail-in-daycue.md). If the build fails, check the [requirements](docs/daycue/development.md).

## Credits

Thanks to Johannes Millan and the Super Productivity contributors. Daycue is not an official version. Made with the help of AI coding tools.

[MIT License](LICENSE)
