# 构建与开发

[返回首页](../../README.zh-CN.md) · [使用说明](guide.zh-CN.md) · [English](development.md)

## 构建 Mac 应用

需要 Apple Silicon Mac、Xcode Command Line Tools、Python 3.13，以及 `package.json` 中指定版本的 Node。在项目根目录运行：

```sh
npm ci
node node_modules/electron/install.js
bash scripts/daycue-mac.sh
```

产物在 `.tmp/daycue-mac/mac-arm64/Daycue.app`，使用本机临时签名，没有经过 Apple 公证。重新构建后，macOS 可能会询问是否允许 Daycue 使用钥匙串，选择“始终允许”，否则每次打开都会再问。

构建脚本会创建独立的 Python 环境，先运行助手测试，再打包。要使用已有环境，把 `DAYCUE_PYTHON` 设为 Python 可执行文件的绝对路径，该环境需要装有 `assistant/requirements.txt` 和 PyInstaller 6.22.3。

## 测试

```sh
# 桌面冒烟测试：打开打包好的应用，使用虚构数据和临时钥匙串，不需要真实账号
node scripts/daycue-smoke.cjs

# 助手测试：使用装有 assistant/requirements.txt 的 Python 环境
cd assistant && ../.tmp/venv/bin/python -m unittest
```

## 工作原理

界面使用 Angular 和 Electron。一个独立的 Python 进程在本机同步 Gmail，再用本机规则生成建议；对你允许的邮箱，也可以交给 ChatGPT 分析。

发给 ChatGPT 的内容是发件人、主题和最多 3000 字正文，启用个人背景后也会一并发送。提示词要求模型把邮件当作不可信内容，只有你能把建议变成待办。

Google 和 ChatGPT 的登录凭据用 AES-256-GCM 加密后存在 `Assistant` 目录。密钥由 Electron `safeStorage` 通过 macOS 钥匙串保护，在 Python 进程启动时传入。钥匙串不可用时，助手不会启动，也不会改存明文。

## 代码位置

| 入口                      | 用途                                     |
| ------------------------- | ---------------------------------------- |
| `src/app/features/daycue` | 每日简报、AI 助手界面和任务确认          |
| `electron/daycue.ts`      | 桌面应用与本机助手之间的通信             |
| `electron/daycue-key.ts`  | 用钥匙串保管登录凭据的密钥               |
| `assistant/worker.py`     | 助手进程入口、授权回调和审批记录         |
| `assistant/mailstep`      | Gmail 同步、分析队列、模型调用和个人背景 |
| `assistant/tests`         | 不需要真实邮箱的测试                     |
| `daycue-builder.yml`      | Mac 应用打包配置和版本号                 |

桌面应用只接受来自本地打包页面的助手请求，不会把邮箱访问能力交给开发服务器。

## 与上游的关系

Daycue 基于 Super Productivity 20.4.0，提交 `af13577`。`package.json` 保留上游版本号，用于内部数据和插件的兼容判断。Daycue 自己的版本号在 `daycue-builder.yml`。
