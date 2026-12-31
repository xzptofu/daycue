# Daycue 日序 · v0.6.1

Daycue 是基于 Super Productivity 的独立桌面版。启动后仍然在原生「今天」里计划任务和计时。AI 助手默认关闭。

首次选择模型时优先使用 GPT-6.1 Terra 和 Low。已有连接保留原有设置。可在「设置 → ChatGPT · 邮件分析」按账号选择服务返回的模型及推理强度。测试和正式分析使用相同参数。

## 可选的个人背景

「AI 助手 → 设置 → 个人背景」默认关闭。Daycue 不会自动读取 ChatGPT 或 Claude 的记忆。直接使用邮件功能无需填写背景。

1. 点「导入或填写背景」。用「复制提示词」让 ChatGPT 或 Claude 整理工作信息，复制回答并粘贴到草稿。也可直接粘贴你选择的记忆摘要，或手动输入。
2. 使用 Claude 的记忆导出文件时，点「选择文件」。支持单个 UTF-8 Markdown、TXT 或包含这些文件的 ZIP。输入文件上限 4 MiB，其中的文本合计最多 512 KiB。压缩包只在内存中读取，不会解压到磁盘。不要导入整个账号的聊天记录。
3. 勾选需要的文件，点「加入草稿」。相同的整行内容会去重。检查草稿并手动删去不相关或敏感的信息，最多 4000 字符。程序能拦截部分疑似密码或密钥，无法发现全部隐私信息。
4. 「仅保存到本机」不会把背景发给模型。若要用于分析，勾选开关和指定邮箱，再点「保存并启用」并确认。只对已允许 AI 分析的邮箱生效，发件人排除规则优先。
5. 从下一次分析开始，当前 ChatGPT 模型会收到整份已确认背景，作为单独的 personal_context 数据字段。包括之后处理的排队或重试邮件。不影响已完成的结果，不自动重发历史邮件。每次请求会增加输入 Token。示例测试和本地分析不带背景。

个人背景保存在本机 Assistant/personal-context.json，权限为 0600，未额外加密。导入原件不会复制进数据库。可随时停用、编辑或删除，删除不撤回已发送的请求或清除旧摘要。切换 ChatGPT 账号、取消所选邮箱的 AI 权限或切换到本地规则后，需要重新确认。模型只生成建议，任务仍需人工确认。

## 同步与用量

- **升级后补分析**。打开「AI 助手 → 同步与用量」，选「分析剩余邮件」。确认框列出数量。只提交今天没有成功 AI 结果、已允许分析、未在队列中的邮件。升级本身不会重新发送以前的邮件。
- **收信**。在「设置 → 自动化与显示」调整，默认每 5 分钟同步，可设置 1–1440 分钟。同步时再收到刷新请求会在当前轮结束后补跑。邮件先保存本地摘录，模型速度不影响同步。每个邮箱每轮最多导入 50 封。同步是增量导入，不会镜像 Gmail 的移动和删除。
- **分析**。自动分析开关只影响后续新邮件。暂停队列会暂停取下一项，已发送的请求仍会完成。队列记录邮件 ID 和处理状态，不持久化完整正文。缓存不可用时从 Gmail 重新取回邮件，旧版邮件若已移出收件箱可能无法定位。
- **失败处理**。临时连接故障会在约 15 秒和 60 秒后各重试一次。权限或额度错误会暂停队列，解决后恢复队列并重试失败项。意外退出时正在执行的请求标为中断，等待手动重试。失败不会清除既有摘要。
- **用量**。记录最近 30 次尝试的时间、模型、推理强度、耗时和错误，不含正文。今天的统计包含示例和重试，仅汇总接口返回的输入和输出 Token，缺失显示横线。数字不代表套餐扣费。

## 在 Mac 上使用

这一版面向 Apple Silicon Mac，使用本机临时签名，未做 Apple 公证。打开 Daycue.app 即可使用任务功能。无需安装 Python、启动其他服务或提供邮箱密码。

- **在 Daycue 独立运行**。在「设置」中选「启用助手」。导入 Google 桌面应用的 OAuth JSON，点击 Sign in with Google。对每个邮箱重复授权。仅需本地摘要时，直接在账号下开始同步。网络授权在系统浏览器中进行，请在 10 分钟内完成并回到 Daycue。
- **使用订阅**。开始同步前，点击 Continue with ChatGPT。允许使用套餐额度后，选择账号和模型，勾选允许分析的 Gmail 邮箱及内容范围并保存。可先测试一封虚构邮件，这会消耗一次模型调用。在「隐私与账号管理」填写仅在本机处理的发件人或域名后，再点开始同步。
- **处理建议**。在「待确认」里查看建议，展开「判断依据」核对原邮件。点击「加入事项」可编辑标题。确认后标题进入原生收件箱并安排到今天，邮件正文不随任务写入。已忽略的建议可从「全部邮件」恢复。关闭简报后仍可使用助手。
- **停用助手**。选择「关闭助手」停止 Daycue 的邮箱服务。关闭不会删除凭据，也不会影响其他应用。需要撤销权限时，先在独立连接中断开相应账号。

[English guide](docs/public/how-to/review-mail-in-daycue.md)

## 数据边界

- 此版本使用独立的应用标识和本机用户目录。原有 Super Productivity 任务不会自动搬入。需要迁移时，使用原应用的备份和导入功能，操作前先分别备份。
- 独立模式的本地助手将账号凭据、摘要和审批记录保存在 Daycue 用户目录的 Assistant 子目录。凭据文件仅限本机用户读取，未额外加密。不要分享该目录。本机摘要和凭据不随任务同步，批准的任务标题会遵循原生任务同步设置。
- 独立模式按本机自然日检查收件箱，应用运行时默认约每五分钟同步，每个账号每轮最多导入 50 封。重新授权已断开的账号后再次启用同步，当日邮件会重新导入。如果启用模型，会产生新的调用。相同邮件有固定的任务标识，审批状态单独保留 14 天。
- 仅在有权限时将 Google 邮件交给模型。发送范围为发件人、主题和最多 3000 字正文。请确保服务满足 Google 的有限使用要求，不将邮件用于通用模型训练。不要将个人凭据放入源码仓库。

## 构建和测试

构建后可运行 `node scripts/daycue-smoke.cjs`。测试脚本会打开打包好的桌面应用，用独立配置和虚构数据检查审批、重新加载与计时，不需要真实账号。

上游基线为 Super Productivity 20.4.0，提交 `af13577`。仓库保留上游版本用于内部数据和插件兼容判断，Mac 应用版本为 0.6.1。构建环境为 Apple Silicon、Node 24、Python 3.13。安装 Xcode Command Line Tools 后，在项目根目录运行以下命令。

```sh
npm ci
bash scripts/daycue-mac.sh
```

产物在 `.tmp/daycue-mac/mac-arm64/Daycue.app`。构建脚本会创建独立 Python 环境，测试并打包助手。也可用 DAYCUE_PYTHON 指向已安装 assistant/requirements.txt 和 PyInstaller 6.22.3 的 Python 可执行文件绝对路径。开发模式的 Daycue 接口仅接受本地打包页面，以免把邮箱访问能力授予任意开发服务器。

| 入口 | 用途 |
| --- | --- |
| src/app/features/daycue | 原生简报、邮箱、设置和任务确认 |
| electron/daycue.ts | 桌面进程与独立助手之间的通信 |
| assistant/worker.py | 独立授权、本机摘要和决策记录 |
| assistant/tests | 无需真实邮箱的回归测试 |
| daycue-builder.yml | 本机应用打包，禁用发布 |

核心代码沿用上游 MIT 许可，详见 LICENSE、NOTICE 及 assistant/LICENSE。此分支未发布到上游。下方保留上游介绍及开发文档，原项目的发布渠道、安装包和更新信息仅适用于上游。

---

<a href="https://super-productivity.com/"><img alt="Banner" src="docs/screens/banner.png"/></a>

<p align="center">
  <strong>
    A to-do list, time tracker and daily planner for focused personal work. Private, offline-first and open source.
  </strong>
</p>

<p align="center">
  :globe_with_meridians: <a href="https://app.super-productivity.com">Open Web App</a> or :computer: <a href="https://super-productivity.com/download/">Download</a>
</p>

<br/>

<!-- The <a> and <img> elements are intentionally made without space.
     Because of the extra whitespace characters in <a>, makes blue underline lines appear for them.
     Please do not change this formatting, so as not to make them.
-->
<p align="center">
  <a href="https://lbesson.mit-license.org"><img alt="MIT license" src="https://img.shields.io/badge/License-MIT-blue.svg?style=flat-square"/></a>
  &nbsp;
  <a href="https://github.com/super-productivity/super-productivity/discussions"><img alt="GitHub Discussions" src="https://img.shields.io/badge/Community-Discussions-blue?style=flat-square&logo=github"/></a>
  &nbsp;
  <a href="https://github.com/super-productivity/super-productivity/stargazers"><img alt="GitHub stars" src="https://img.shields.io/github/stars/super-productivity/super-productivity?style=flat-square"/></a>
</p>

<p align="center">
  Free and open source since 2017 · No account · No tracking · Works offline
</p>

<p align="center">
  <a href="https://www.reddit.com/r/superProductivity/"><img alt="Reddit Community" src="https://img.shields.io/badge/Reddit-%23FF4500.svg?style=for-the-badge&logo=Reddit&logoColor=white" width="85"/></a>
  &nbsp;
  <a href="https://mastodon.social/@superproductivity"><img alt="Super Productivity on Mastodon" src="https://img.shields.io/badge/-MASTODON-%232B90D9?style=for-the-badge&logo=mastodon&logoColor=white" width="105"/></a>
  &nbsp;
  <a href="https://x.com/intent/post?text=Super%20Productivity%20%20https%3A%2F%2Fsuper-productivity.com"><img alt="Tweet" src="https://img.shields.io/badge/TWEET-%23000000.svg?style=for-the-badge&logo=X" width="90"/></a>
</p>

<p align="center">
  <a href="https://youtu.be/_mvMXWLsL-8"><img src="docs/screens/reel.gif" alt="Super Productivity: capture a task, plan it on the schedule, then focus on it"/></a>
</p>

## :bulb: How it works

1. **Capture it.** Type `Call Anna @tomorrow 3pm` and the date is set. Pull in issues assigned to you from Jira, GitHub, GitLab and more.
2. **Plan your day.** Pick today's tasks and see them on the schedule, next to your calendar events.
3. **Focus.** Pick a task and start a Pomodoro, Flowtime or countdown session. Time is tracked on it, and a break reminder tells you when to step away.
4. **Finish the day.** Review what you got done, then log it: export a timesheet or send worklogs to Jira, GitLab, OpenProject or Redmine.

Built for one person's focused work, not team management. Your data stays on your device unless you choose to sync it.

## :computer: Downloads & Install

<p align="center">
  <a href='https://flathub.org/apps/com.super_productivity.SuperProductivity' target="_blank"><img alt='Get it on Flathub' src='https://flathub.org/api/badge?locale=en' height="30"/></a>
  <a href="https://snapcraft.io/superproductivity" target="_blank"><img alt="Get it from the Snap Store" src="https://snapcraft.io/static/images/badges/en/snap-store-black.svg" height="30"/></a>
  <a href='//www.microsoft.com/store/apps/9NHFVG8361TW?cid=storebadge&ocid=badge' target="_blank"><img src='https://developer.microsoft.com/store/badges/images/English_get-it-from-MS.png' alt='Get it from Microsoft Store' height="30"/></a>
  <a href='https://play.google.com/store/apps/details?id=com.superproductivity.superproductivity&amp;referrer=utm_source%3Dgithub%26utm_medium%3Downed%26utm_campaign%3Dreadme' target="_blank"><img src='docs/screens/google-play-badge.svg' alt='Play Store Badge' height="30"/></a>
  <a href='//f-droid.org/en/packages/com.superproductivity.superproductivity' target="_blank"><img src='https://f-droid.org/assets/fdroid-logo-text_S0MUfk_FsnAYL7n2MQye-34IoSNm6QM6xYjDnMqkufo=.svg' alt='F-Droid Badge' height="30"/></a>
  <a href='https://apps.obtainium.imranr.dev/redirect?r=obtainium%3A%2F%2Fadd%2Fhttps%3A%2F%2Fgithub.com%2Fsuper-productivity%2Fsuper-productivity%2Freleases'><img src='https://raw.githubusercontent.com/ImranR98/Obtainium/main/assets/graphics/badge_obtainium.png' alt='Get it on Obtainium' height="30"/></a>
  <a href='//apps.apple.com/app/super-productivity/id1482572463?l=en' target="_blank"><img src='docs/screens/app-store-badge.svg' alt='App Store Badge' height="30"/></a>
</p>

<p align="center">
  <strong>For all current downloads, package links, and platform-specific notes:
    <a href="https://super-productivity.com/docs/how-to/downloads-and-install/" target="_blank">
      see the docs
    </a>
  </strong><br/>
  <a href="https://github.com/super-productivity/super-productivity/releases/latest" target="_blank">
    <img
      src="docs/screens/get-it-on-github.webp"
      alt="Get it on GitHub"
      height="120"
    />
  </a>
</p>

<hr>

<p align="center">
  <a href="https://bank.gov.ua/en/news/all/natsionalniy-bank-vidkriv-rahunok-dlya-gumanitarnoyi-dopomogi-ukrayintsyam-postrajdalim-vid-rosiyskoyi-agresiyi" target="_blank">
    <img
      src="https://upload.wikimedia.org/wikipedia/commons/4/49/Flag_of_Ukraine.svg"
      alt="Ukraine Flag"
      height="120"
    /><br/>
    <strong>Humanitarian Aid for Ukraine</strong><br/>
    Support humanitarian relief via the official National Bank of Ukraine account.
  </a>
</p>

<hr>

## :heavy_check_mark: Features

- **Keep organized and focused!** Plan and categorize your tasks using sub-tasks, projects and tags and color code them as needed.
- **Plan ahead** with the **planner** and see your day laid out on the **schedule** timeline, next to your calendar events.
- Sort tasks visually on **boards**, like the built-in **Kanban** and **Eisenhower Matrix**, or build your own.
- Use **timeboxing** and **track your time**. Create time sheets and work summaries in a breeze to easily export them to your company's time tracking system.
- Helps you to **establish healthy & productive habits**:
  - A **break reminder** reminds you when it's time to step away.
  - The **anti-procrastination feature** helps you gain perspective when you really need to.
  - Need some extra focus? **Focus mode** offers **Pomodoro**, **Flowtime** and **countdown** sessions.
  - **Collect personal metrics** to see, which of your work routines need adjustments.
- Integrate with **Jira**, **Trello**, **GitHub**, **GitLab**, **Gitea**, **OpenProject**, **Linear**, **ClickUp**, **Redmine**, **Nextcloud Deck** and **Azure DevOps**. Auto import tasks assigned to you, plan the details locally, automatically create work logs, and get notified immediately, when something changes.
- Basic **CalDAV** integration.
- **Import your open tasks** from [Todoist](https://super-productivity.com/docs/how-to/import-from-todoist/), [TickTick](https://super-productivity.com/docs/how-to/import-from-ticktick/) or [Microsoft To Do](https://super-productivity.com/docs/how-to/import-from-microsoft-to-do/).
- Back up and synchronize your data across multiple devices with **SuperSync**, **Dropbox** and **WebDAV** support. SuperSync is our own sync service, end-to-end encrypted with a password only you hold, which you can also [host yourself](https://github.com/super-productivity/super-productivity/tree/master/packages/super-sync-server).
- Attach context information to tasks and projects. Create **notes**, attach **files** or create **project-level bookmarks** for links, files, and even commands.
- Super Productivity **respects your privacy** and **does NOT collect any data**. No account or registration is required. **You decide where you store your data!**
- Extend and restyle the app with **[plugins](https://super-productivity.com/docs/contributing/develop-a-plugin/)** and **[custom themes](https://super-productivity.com/docs/reference/theming/)**.
- Runs on **Linux**, **macOS**, **Windows**, **Android**, **iOS** and in the **browser**.
- It's **free** and **open source** and always will be.

And much more!

## :scales: How it compares

|                                                 | Super Productivity | Todoist | TickTick | Sunsama |
| ----------------------------------------------- | ------------------ | ------- | -------- | ------- |
| Open source                                     | ✅                 | ❌      | ❌       | ❌      |
| No account needed                               | ✅                 | ❌      | ❌       | ❌      |
| Offline-first, data stays on your device        | ✅                 | ❌      | ❌       | ❌      |
| Time tracking on tasks, with timesheet export   | ✅                 | ❌      | ⚠️       | ⚠️      |
| Focus timer and break reminders                 | ✅                 | ❌      | ✅       | ✅      |
| Day planned on a schedule next to your calendar | ✅                 | ⚠️      | ✅       | ✅      |
| Jira, GitHub and GitLab integration             | ✅                 | ❌      | ❌       | ⚠️      |
| Every feature free                              | ✅                 | ❌      | ❌       | ❌      |

`✅` yes · `⚠️` partial, limited or paid plan only · `❌` no. Based on each product's public information, checked November 2026. Spot something outdated? [Open an issue](https://github.com/super-productivity/super-productivity/issues) with a source.

> [!NOTE]
> The web version has some limitations: See the **[Web App vs Desktop comparison](https://super-productivity.com/docs/reference/web-app-vs-desktop/)** for more details.

## :book: Documentation and Guides

<!-- Getting Started -->
<h3>Getting Started</h3>
<ul>
  <li><a href="https://dev.to/johannesjo/getting-started-with-super-productivity-2791">Getting started guide</a> (article)</li>
  <li><a href="https://www.youtube.com/watch?v=VoF2_RSdNXA">Video walkthrough</a> (YouTube)</li>
  <li><a href="https://dev.to/johannesjo/the-prioritising-scheme-how-to-eat-the-frog-with-super-productivity-mlk">Eat the frog prioritizing scheme</a></li>
</ul>
<p><strong>Starting Point in the Docs:</strong><br>
  <a href="https://super-productivity.com/docs/tutorials/first-steps/">First steps</a> •
  <a href="docs/public/explanation/your-first-week.md">Your first week</a> •
  <a href="https://super-productivity.com/docs/reference/">Reference</a> •
  <a href="https://super-productivity.com/docs/how-to/">How-To</a>
</p>
<p><strong>Productivity Tips:</strong><br>
  <a href="https://super-productivity.com/docs/reference/keyboard-shortcuts/">Keyboard Shortcuts</a> •
  <a href="https://super-productivity.com/docs/reference/short-syntax/">Short Syntax</a>
</p>
<p><strong>Need Help?</strong><br>
  <a href="https://github.com/super-productivity/super-productivity/discussions">Visit the discussions page</a>
</p>
<p>See the bottom of the README for more information on the documentation.</p>

<!-- Advanced Topics -->
<h3>Advanced Topics</h3>
<p>Here are some other topics covered in the
  <a href="https://super-productivity.com/docs/">documentation</a>:
</p>
<p><strong>Development:</strong><br>
  <a href="https://super-productivity.com/docs/contributing/run-the-development-server/">Run dev server</a> •
  <a href="https://super-productivity.com/docs/contributing/package-the-app/">Package the app</a> •
  <a href="https://super-productivity.com/docs/contributing/build-for-android/">Build for Android</a> •
  <a href="https://super-productivity.com/docs/how-to/run-with-docker/">Run with Docker</a>
</p>
<p><strong>Data Management:</strong><br>
  <a href="https://super-productivity.com/docs/explanation/managing-your-data/">User Data</a> •
  <a href="https://super-productivity.com/docs/reference/issue-integration-comparison/">Issue Providers</a> •
  <a href="https://super-productivity.com/docs/reference/sync-integration-comparison/">Sync Providers</a>
</p>
<p><strong>Customization:</strong><br>
  <a href="https://super-productivity.com/docs/contributing/develop-a-plugin/">Plugins</a> •
  <a href="https://super-productivity.com/docs/reference/theming/">Themes</a>
</p>
<p><strong>APIs:</strong><br>
  <a href="https://super-productivity.com/docs/reference/api/#1-sync-server-rest-api">Sync Server</a> •
  <a href="https://super-productivity.com/docs/reference/api/#2-plugin-api">Plugins</a> •
  <a href="https://super-productivity.com/docs/reference/api/#3-local-rest-api">REST</a>
</p>

## Community

The development of Super Productivity is driven by a wonderful community of users and contributors. Thank you all so much for your support!

<p>
  :eyes:
  <a href='https://github.com/super-productivity/awesome-super-productivity'>
    Check out our awesome curated list of community-created resources about Super Productivity
  </a>
</p>

### :hearts: Contributing

You don't have to be a programmer to help: spread the word, [answer questions](https://github.com/super-productivity/super-productivity/discussions), [report bugs](https://github.com/super-productivity/super-productivity/issues/new), [contribute translations](https://super-productivity.com/docs/contributing/contribute-translations/), build [plugins](https://super-productivity.com/docs/contributing/develop-a-plugin/) or [themes](https://super-productivity.com/docs/reference/theming/), or [sponsor the project](https://github.com/sponsors/johannesjo).

Before opening a pull request, read [CONTRIBUTING.md](CONTRIBUTING.md) and follow the [commit message format](.github/CONTRIBUTING.md#commit-message-format).

[//]: # '[![inlang status badge](https://badge.inlang.com/?url=github.com/super-productivity/super-productivity)](https://fink.inlang.com/github.com/super-productivity/super-productivity?ref=badge)'
[//]: #
[//]: # 'You can use the Fink Localization Editor to edit, lint, and add translations for different languages. [Contribute via fink Guide](https://inlang.com/g/6ddyhpoi).'

### Special Thanks to our Sponsors

A big thank you to all our sponsors!

- **[SignPath.io](https://signpath.io?utm_source=foundation&utm_medium=github&utm_campaign=super-productivity)**: free code signing for our Windows binaries, with a certificate by [SignPath Foundation](https://signpath.org?utm_source=foundation&utm_medium=github&utm_campaign=super-productivity).
- **[Blacksmith](https://www.blacksmith.sh)**: covers all our CI runner minutes for GitHub Actions.

  <a href="https://www.blacksmith.sh"><img alt="CI powered by Blacksmith" src="docs/screens/blacksmith-powered-wob.png" height="60"/></a>

- **[IP-Projects](https://ip-projects.de?sp)**: hosts our servers.

  <a href="https://ip-projects.de?sp"><img alt="Hosting by IP-Projects" src="docs/screens/ip-projects-logo.png" height="60"/></a>

_(If you are, intend to or have been a sponsor and want to be shown here, [please let me know](mailto:contact@super-productivity.com)!)_

## Documentation: Manual versus Automated

There are two sets of docs: the official one, maintained in this repository, and the autonomously generated variant using [DeepWiki.com](https://deepwiki.com/super-productivity/super-productivity). The manually curated version is a more stable and approachable resource designed to help you understand the app from a more human-focused perspective whereas DeepWiki is optimized for explaining the code itself with little regard for context beyond that.

<!-- Official Wiki -->
<h3>Official Wiki</h3>
<p>
  It is preferable to maintain local documentation rather than rely on an external service.
  It is also preferable that the documentation is updated in tandem with the code changes as
  demonstrated in
  <a href="https://github.com/super-productivity/super-productivity/commit/7a51d4b06e414fdcc48e4999197a93eee9cd09da">this commit</a>.
</p>
<p>
  Changes to files within <code>./docs/wiki</code> are linted in CI and published, together with the
  rewritten pages in <code>./docs/public</code>, at
  <a href="https://super-productivity.com/docs/">super-productivity.com/docs</a>. The GitHub Wiki
  only keeps one stub per page that links to its new address.
</p>
<p>
  The wiki is being rewritten page by page into <code>./docs/public</code>, following the
  <a href="docs/documentation-guide.md">documentation guide</a>. There are some automations in development to help reduce the difference between the published docs and the state of the code while retaining a human-in-the-loop.
</p>

<!-- DeepWiki -->
<h3>DeepWiki.com</h3>
<p>
  If you have very specific questions about how the code works or why a bug might be producing
  a particular message it might be useful to
  <a href="https://deepwiki.com/super-productivity/super-productivity">
    <img src="https://deepwiki.com/badge.svg" alt="Ask DeepWiki">
  </a>. It can help "cite your sources" when discussing functionality and code that you don't fully
  understand as part of feature requests or bug reports.
</p>
<p>
  This automated
  <a href="https://diataxis.fr/reference/#reference">reference</a>
  does come with some significant drawbacks:
</p>
<ol>
  <li><strong>Intent:</strong> Describes what code does, not why decisions or tradeoffs were made.</li>
  <li><strong>Staleness:</strong> Will *always* lag behind the code.</li>
  <li><strong>Code-Focused:</strong> Does not provide guides or conceptual explanations.</li>
  <li><strong>Cost:</strong> Potential future cost and higher resource usage than static docs.</li>
</ol>
