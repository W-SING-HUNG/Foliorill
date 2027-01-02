<p align="center"><img src="web/mark.svg" width="60" height="60" alt=""></p>
<h1 align="center">物续笺 · Foliorill</h1>
<p align="center">给每件物品一份售后档案。</p>
<p align="center"><strong>简体中文</strong> · <a href="README.en.md" lang="en">English</a></p>

相机送修时，找到当初的发票和上次维修的单号；转卖时，把型号和保修到期日交给买家，留下自己的收据。物续笺按物品整理购买凭证、期限和使用记录，让你决定每次交出哪部分资料。

**[下载正式版](https://github.com/W-SING-HUNG/Foliorill/releases/latest)** · [本机运行](#本机运行) · [自行部署](docs/deployment.md) · [2.3.0 更新](docs/releases/v2.3.0.md)

<picture>
  <source media="(max-width: 600px)" srcset="web/showcase/service-sheet-phone.webp">
  <source media="(max-width: 1024px)" srcset="web/showcase/service-workspace-tablet.webp">
  <img src="web/showcase/service-workspace.webp" alt="相机维修资料单：核对快门故障说明、型号与本次要交给商家的资料">
</picture>

*Field 35 相机的示例档案。电脑上边选边核对，手机上单独查看资料单。* [查看平板界面](web/showcase/service-workspace-tablet.webp)

## 从买下，到交给下一位

**买下时，留好原件。** 只需名称就能建档，再补商家、序列号、退货与保修截止日。把小票、发票和保修卡一起保存；待保存的两份发票恰好同名时，选一份你认得的本机文件，按内容核对对应行。已有的表格可以粘贴或从 CSV、TSV 导入。

**需要售后时，找到对的那张。** 记得单号或文件名，就跨物品查资料；手里只有设备，可以从铭牌序列号或末四位找档案。给维修记录关联原件，约好复查就记下日期。办理退货或维修时，勾选这次要交的记录与文件，预览后打印，或下载含所选原件的资料包。收件人解压后打开 `index.html`，按「文件 01」「文件 02」找到原件，离线也能看。

**转手时，只交该交的。** 预览选中的字段后，生成有期限的交接卡。对方可以保存一份独立副本；原始凭证、序列号、金额和私人备注留在你的档案。撤销链接可停止后续访问，已保存的副本仍归接收人。

[查找原件](docs/media/material-search.png) · [按序列号找物品](docs/media/serial-lookup.jpg) · [查看下一次复查](docs/media/followups-tablet.png) · [查看买家收到的交接卡](docs/media/public-pass.jpg)

## 本机运行

1. 安装 [Python 3.12](https://www.python.org/downloads/)，下载并解压[正式版源码包](https://github.com/W-SING-HUNG/Foliorill/releases/latest)。在包含 `scripts/` 的目录打开终端。
2. 运行对应系统的一条命令：

   **Windows PowerShell**
   ```powershell
   py -3.12 scripts/start.py
   ```

   **macOS / Linux**
   ```bash
   python3.12 scripts/start.py
   ```

3. 启动后，打开[本机相机样例](http://127.0.0.1:8000/demo?lang=zh-CN)，不用注册即可试做一份售后资料单。要保存自己的档案，从[本机首页](http://127.0.0.1:8000/)创建账户，妥善保存恢复密钥。

首次启动需要联网安装锁定的依赖；以后可复用本机环境离线启动。默认仅本机可访问，资料保存在 `data/`。按 Ctrl+C 可停止；8000 端口被占用时，在命令末尾加 `--port 8001`，并用新端口打开网页。[核对下载文件](docs/deployment.md#下载与校验) · [安装位置](docs/deployment.md#本机安装位置) · [保留原有资料升级](docs/deployment.md#从旧版本升级)

<details>
<summary>用 Docker Compose 启动</summary>

在源码目录运行：

```sh
docker compose --env-file .env.example up --build --detach --wait --wait-timeout 180
```

打开上面的本机地址，停止时运行 `docker compose stop`。要让手机、平板或其他人从网络访问，请按[部署指南](docs/deployment.md#接入外部访问)配置 HTTPS 和持久存储。
</details>

## 按自己的方式保存

- **运行在自己的服务器**：FastAPI、SQLite 和本地文件；可配置邮件验证与密码找回。也可以使用 [Cloudflare Workers、D1 与私有 R2](docs/deployment.md#边缘运行)。两种部署使用同一套界面，各自管理账户和数据。
- **跨设备使用**：在手机、平板、电脑访问同一部署。界面可切换简体中文和 English，日期与数字显示格式可独立选择。物品名称、文件和交易币种保留原值。
- **安排期限与复查**：退货和保修期限可导出为日历；开启订阅的部署还可提供私人日历地址。维修复查、保养等后续安排单独显示在私人工作区。
- **更换部署**：从「备份与迁移」导出完整个人归档，在目标部署的空账户恢复。物品、原件、历史、已关联的凭证与后续安排一起迁移。发给商家的资料包只包含本次所选内容。[个人归档与恢复](docs/deployment.md#在两个部署间迁移自己的完整资料)

## 文档与参与

[部署与备份](docs/deployment.md) · [账户与恢复](docs/accounts.md) · [架构与数据流](docs/architecture.md) · [版本记录](CHANGELOG.md)

[获得帮助](SUPPORT.md) · [参与开发](CONTRIBUTING.md) · [社区规范](CODE_OF_CONDUCT.md) · [私下报告安全问题](SECURITY.md)

## 维护与许可

维护者：[翁成航 (Chenghang Weng)](https://github.com/W-SING-HUNG) · GitHub：`W-SING-HUNG`

Copyright (c) 2026 翁成航 (Chenghang Weng)

原创代码与文档采用 [MIT 许可证](LICENSE)，可自托管、修改及商用。再分发时请保留版权与许可声明。依赖和素材的许可见[第三方声明](THIRD_PARTY.md)。
