# 安全与负责任报告 / Security Policy

部署前阅读 [账户与恢复](docs/accounts.md) 和 [部署与备份](docs/deployment.md)。生产数据、备份与测试数据应分开保存。

## 受支持的发行版

请在报告中注明所用版本和部署模式（自托管或边缘运行）。维护工作以当前稳定发行版为基础；安全修复随对应发行版及发布说明提供。

## 私密报告

在 GitHub 仓库启用私密漏洞报告后，进入仓库安全页面（Security and quality），选择 **Report a vulnerability** 提交。若入口尚未提供，请通过项目维护者公开的联系渠道进行私下报告；特定部署的运行安全问题也可联系该部署维护者。若尚无私密渠道，可在普通问题中仅提出联系请求，保护漏洞细节及资料。

请提供受影响版本、部署模式、可复现的现象、预期行为与影响范围。复现使用独立测试账户及虚构资料。涉及实际账号、私人原件、会话、恢复密钥或有效分享链接的内容应在原部署中妥善保管。

## English

Once enabled, open the repository security page and choose **Report a vulnerability**. If unavailable, contact the maintainer through a published private contact channel, or open an ordinary issue requesting a private contact route without describing the vulnerability. Include the release, deployment type, reproducible behavior, expected behavior and impact. Use synthetic records and a separate account for reproduction; protect any real credentials, documents, sessions, recovery keys and active links.

See [deployment guidance](docs/deployment.en.md) for secure operation and [account recovery](SUPPORT.md#recover-access) for help signing in. Detailed [account and session settings (Chinese)](docs/accounts.md) cover recovery keys, devices and sign-in limits.
