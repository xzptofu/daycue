<div align="center">

<img src="build/daycue.svg" alt="Daycue 图标" width="88" />

# Daycue 日序

**一体化的个人待办平台**

AI 总结每封邮件，要不要加进待办由你决定。

[English](README.md) · 简体中文

<a href="docs/daycue/images/demo.zh-CN.mp4"><img src="docs/daycue/images/demo.zh-CN.webp" alt="演示：把朋友的一封邮件变成今天的待办" width="820" /></a>

<sub>演示使用虚构数据，动画为后期制作。[观看视频](docs/daycue/images/demo.zh-CN.mp4)</sub>

</div>

## 为什么做它

我想要一个页面，既能放我的待办，又能让 AI 帮我看新邮件，及时更新、添加新待办。

Daycue 基于开源待办应用 [Super Productivity](https://github.com/super-productivity/super-productivity) 开发。

## 它能做什么

- 总结一个或多个 Gmail 邮箱的新邮件
- 接入 AI Agent，从新邮件里找出待办，你确认后加入“今天”
- 支持从 ChatGPT 等导入个人背景 Memory 信息（可选）
- 安排任务，记录用时

## 隐私

- 对 Gmail 只有读取权限
- 只有你选中的邮箱会发给 ChatGPT
- 摘要存在你的 Mac 上，Daycue 没有服务器
- 登录凭据加密保存在你的 Mac 上，由系统钥匙串保护

## 试用

Daycue 还是早期版本，支持 Apple 芯片的 Mac，目前需要自己构建：

```sh
npm ci
node node_modules/electron/install.js
bash scripts/daycue-mac.sh
open .tmp/daycue-mac/mac-arm64/Daycue.app
```

待办和计时打开就能用。要接入邮件，请看[使用说明](docs/daycue/guide.zh-CN.md)。如果构建失败，先检查[环境要求](docs/daycue/development.zh-CN.md)。

## 致谢

感谢 Johannes Millan 和 Super Productivity 的贡献者。Daycue 不是官方版本。开发中使用了 AI 编程工具。

[MIT 许可](LICENSE)
