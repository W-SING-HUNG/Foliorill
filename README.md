<p align="center"><img src="web/mark.svg" width="64" height="64" alt="物续笺标志"></p>

<h1 align="center">物续笺 · Foliorill</h1>

<p align="center">简体中文 | <a href="README.en.md">English</a></p>

**把小票、保修期限、维修记录与后续安排放回同一件物品。** 当相机需要维修时，找到原始凭证，勾选这次要给维修方看的资料；换机转手时，只交给下一位买家你选中的内容。

[下载正式版](https://github.com/W-SING-HUNG/Foliorill/releases/latest) · [本机运行](#本机运行) · [部署到自己的服务器](docs/deployment.md) · [2.2.0 发行说明](docs/releases/v2.2.0.md) · [MIT 许可](LICENSE)

![桌面工作台：按物品整理凭证、保修期限和售后记录](docs/media/workspace.jpg)

## 一套档案，两种语言

官网、账号、工作台、交接卡、个人归档操作支持简体中文与 English。在官网、工作台导航或「账户设置 → 语言与地区」选择语言；地区格式可独立设为中国、美国或英国。物品名称、私人记录、日期与币种仍是你录入的原值，不自动翻译或换算。

售后资料单、清单 CSV、单件资料包和日历可使用相应语言。私人订阅的日历语言可单独更改，原链接继续有效。[English 界面示例](web/showcase/service-workspace-en.webp) · [数据与语言规则](docs/architecture.md#语言地区与输出契约)

## 从购入到交接

| 我想做什么 | 在物续笺里怎么做 |
| --- | --- |
| 记下一次购买 | 用物品名称建档，分类可查找、新建或复用，按名称或代码查找币种；补充商家、型号、价格、序列号、退货或保修期限；从已有清单导入时可粘贴表格或上传 CSV、TSV；同批同款设备按完整序列号区分。 |
| 按设备铭牌找档案 | 在物品库点「查序列号」，输入完整号码或末四位。同时查找在用和已归档的物品，再打开对应的购买凭证或维修记录。 |
| 按文件名或维修单号找资料 | 在物品库的标题旁点「查资料」，输入关键词；也可先在物品搜索框输入关键词，再点「查资料」。按文件、使用记录及物品状态筛选，核对所属物品、商家和购买日期，直接打开对应原件或记录。 |
| 找到原始凭证 | 在物品档案打开图片，按窗口大小浏览，或放大查看型号与金额。可直接下载原始文件；按「无凭证」筛出需要补充原件的物品。 |
| 处理快到期的事项 | 筛出最近的退换货或保修期限，下载日历文件；开放订阅的部署还可生成私人日历订阅地址。 |
| 跟进保养或维修 | 为物品明确安排一次后续行动，例如约定的复查或更换日期；按逾期、今天及未来查看，完成时可选择是否记录真实结果。 |
| 记下维修凭证的归属 | 新建或更正使用记录时，关联这件物品已存的凭证。之后可从记录查看对应原件，也可从原件查找相关记录；不会重复保存文件。 |
| 去维修或退货 | 制作售后资料单，勾选本次要带走的记录与凭证；先预览，再复制、打印或导出带原件的 ZIP；档案有更新时保留本次填写，明确核对后继续。 |
| 更正使用记录 | 在「使用记录」按标题、日期、维修编号或类型找到原记录，点编辑图标补充或更正；不用重建记录。较长说明可展开全文。 |
| 转手一件物品 | 核对实际将公开的名称和字段，生成有期限的交接卡，对方可保存独立副本。原始凭证、金额与私人备注保留在自己的档案里。 |
| 归档或搬家 | 将退役物品归档，保留原件与历史；换设备或服务器时导出整份个人资料，在目标空账户恢复。 |

[查看手机建档界面](docs/media/item-editor-mobile.jpg)

### 从设备铭牌找到对应档案

同一型号有多件物品时，在物品库选择「查序列号」。输入完整号或末四位，按型号、商家、购买日期及档案状态辨认，再打开对应的凭证和售后记录。

![按序列号末四位查找两件同型号、不同购买渠道的物品档案](docs/media/serial-lookup.jpg)

### 记得文件名，不必记得是哪件物品

点物品库标题旁的「查资料」，输入发票名称、维修单号或记录里的词。也可先在物品搜索框输入，再切换到查资料。可以查找在用和已归档物品中的凭证与使用记录，再直接定位对应的原件或记录。同一物品有两份同名文件时，结果与档案中的编号一致，可以按当前文件顺序逐份核对。

![按发票名称查找不同物品档案中的原件，区分同名文件](docs/media/material-search.png)

[查看手机精准定位同名原件](docs/media/material-location-mobile.png)

### 同一次购买的凭证，一起收好

在物品档案里选择「保存购买凭证」，把发票、保修卡和收货照片一起选入。也可到「凭证与文件 → 添加文件」继续补充。点击保存后，每份文件各自显示结果，进度按服务器确认入档的份数更新；要先停一停，点「暂停后续」，当前文件完成后再停；继续保存时不重传成功项。手机直接使用系统文件选择器，电脑还可以拖入文件。

![同一物品选好发票、保修卡和维修单，逐份核对后保存](docs/media/receipt-collector.jpg)

[查看手机收集凭证的界面](docs/media/receipt-collector-mobile.jpg) · [查看官网交接阶段](docs/media/ownership-stages.jpg)

[查看手机长历史的检索与更正](docs/media/history-search-mobile.png) · [查看使用记录编辑界面](docs/media/event-editor-mobile.png) · [查看售后材料更新提示](docs/media/service-update-mobile.png)

在不同页面或设备编辑时，返回已打开的物品档案会核对最新记录和交接卡，保留正在阅读的历史位置和已填写表单。售后资料单有变化时列明受影响的选中材料，仍由你核对后决定是否继续输出。

### 按维修记录查找对应原件

新建或更正使用记录时，明确选择这件物品已有的发票、维修单或照片。以后可从记录查看关联原件，也可从原件反查相关记录。一份原件可供多条记录引用，不重复存储；解除关联不删除文件，旧记录不自动配对。

[手机查看关联原件](docs/media/linked-records-mobile.png) · [英文界面：从同名原件反查记录](docs/media/linked-records-en.png)

### 把下一次复查安排清楚

物品的后续行动与退货、保修期限分别管理。可从物品详情或一条已有的使用记录安排下一次复查。只在你明确安排时建立行动，不从历史说明猜测日期。完成时可以仅标记完成，也可以明确关联已有结果记录或记录实际发生的保养、检修及对应原件。改期、取消和重新开启不会删除已保存的历史。归档物品暂停行动提醒，恢复为在用后保留原状态与日期。后续行动仅在私人工作区提示，不主动发送外部通知或自动生成周期任务，也不进入期限日历、售后资料单、单件资料包或交接卡；完整个人备份会保留这些资料。

![英文工作台：跨物品查看逾期、今天及未来的后续行动](docs/media/followups-desktop.png)

[平板查看行动与关联记录](docs/media/followups-tablet.png)

### 一份能带去柜台的资料单

维修相机时，可以选上机身型号、故障说明与发票，略过无关记录。同名 PDF 可先下载核对；历史较长时，可查找相关记录，跨筛选保留勾选。只有勾选的资料会随资料包带走。若记录已关联原件，可先核对关联原件，再明确选择本次需要提交的文件；资料单只展示两端均已选中的关系。桌面上边选边核对，手机上点「核对资料单」。打印的是选中的说明，下载的资料包同时包含勾选的原件。

![制作售后资料单：选择办理事项，核对随单信息和原件](docs/media/service-sheet.jpg)

有两张都叫「电子发票.pdf」？在「凭证与记录」里分别点「下载核对」，按同名编号对上文件，再勾选要给商家的那张。[查看手机核对界面](docs/media/service-pdf-check-mobile.png)

### 放大原件上的一行小字

打开物品档案或售后资料单中的图片凭证，选择适应窗口或放大，滚动阅读细节，下载时仍是原文件。

![凭证阅读器：放大相机凭证上的细节](docs/media/receipt-reader.jpg)

[手机阅读界面](docs/media/receipt-reader-mobile.jpg) · [平板阅读界面](docs/media/receipt-reader-tablet.jpg) · [官网三端布局](docs/media/home-devices.jpg) · [交互示例三端布局](docs/media/demo-devices.jpg)

### 换设备或部署，完整保留档案

「备份与迁移」和命令行工具共用 V4 个人归档，保留物品、在用及归档状态、原件、记录与明确关联、后续行动及其记录引用。合法历史文字、原始文件名和文件字节原样迁移；导出完成前核对归档完整性。新版仍可读取 V1–V3，旧格式不包含的关联或行动不会被猜测补齐。需要原样恢复能力的资料在不兼容目标上写入前会提示升级。

[手机完整备份摘要](docs/media/archive-v4-mobile.png) · [完整个人归档与跨部署迁移指南](docs/deployment.md#在两个部署间迁移自己的完整资料)

## 本机运行

### 第一次使用（Windows、macOS、Linux）

1. 安装 [Python 3.12](https://www.python.org/downloads/)；解压本项目源码，在源码目录打开终端。
2. 根据系统运行下列一条命令：

   **Windows PowerShell**

   ```powershell
   py -3.12 scripts/start.py
   ```

   **macOS / Linux**

   ```bash
   python3.12 scripts/start.py
   ```

3. 启动完成后打开 **http://127.0.0.1:8000**。通过页面语言选择器切换简体中文或 English；也可打开 [English](http://127.0.0.1:8000/?lang=en)。选择「体验样例」可免登录试用虚构相机档案；选择「创建账户」后保存恢复密钥，即可进入自己的物品库。

第一次运行会为本项目创建独立环境并安装锁定的依赖，需要能访问配置的软件包源；以后可直接离线启动。服务仅监听本机，档案保存在项目的 `data/` 目录。使用 Ctrl+C 正常停止。如果 8000 端口已被占用，命令末尾加 `--port 8001`。需要换资料目录可用 `--data-dir`。

从 GitHub 下载时，选同一版本的 `Foliorill-…-source.zip` 和同名 `.sha256`；[校验步骤](docs/deployment.md#下载与校验)适用于 Windows、macOS 和 Linux。已有档案的用户先看[升级说明](docs/deployment.md#从旧版本升级)，新解压目录里的空物品库不是原有资料。

启动器沿用 pip 的软件包源，但依赖始终装在本项目内。如果 pip 配置文件指定了其他安装目录，请看[本机安装位置](docs/deployment.md#本机安装位置)。

### Docker 本机体验

已装 Docker Engine 与 Compose 时，可直接运行：

```bash
docker compose --env-file .env.example up --build --detach --wait --wait-timeout 180
```

同样在本机打开 `http://127.0.0.1:8000`。停止使用 `docker compose stop`；对外部署前请按[部署与配置自检](docs/deployment.md)设置域名、可信反代和存储。

<details>
<summary>开发者手动启动</summary>

```bash
python -m venv .venv
# macOS / Linux:
source .venv/bin/activate
# Windows PowerShell 改用：.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-access-log
```

</details>

| 路径 | 用途 |
| --- | --- |
| `/`、`/demo`、`/guide` | 官网、可交互样例、使用指南 |
| `/register`、`/login`、`/account` | 注册、登录、恢复与设备管理 |
| `/app`、`/import`、`/backup` | 私人档案、清单导入导出、完整个人备份 |
| `/p/…` | 独立的限时交接卡，由物品所有者创建和撤销 |

<details>
<summary>查看更多实际界面：物品库、账户、导入及移动版</summary>

[官网与相机示例](docs/media/home.jpg) · [物品档案](docs/media/item.jpg) · [归档清单](docs/media/workspace-archived.jpg)<br>
[选择交接字段](docs/media/handoff.jpg) · [查看交接卡](docs/media/public-pass.jpg) · [完整备份](docs/media/backup.jpg) · [手机备份](docs/media/backup-mobile.jpg)

以下截图均取自运行中的应用，使用虚构档案。

![账户登录](docs/media/login.jpg)

![账户管理：个人资料、密码恢复与已登录设备](docs/media/account.jpg)

![表格导入步骤](docs/media/import.jpg)

![电脑、平板与手机的实际工作台](docs/media/devices.png)

[手机工作台](docs/media/workspace-mobile.jpg) · [平板竖屏工作台](docs/media/workspace-tablet.jpg) · [平板横屏售后资料单](docs/media/service-sheet-tablet-landscape.jpg) · [平板分屏核对资料](docs/media/service-sheet-tablet-split.jpg) · [同一资料单双窗口对照](docs/media/tablet-split.png)
</details>

## 运行方式

- **自托管**：FastAPI · SQLite · 本地文件。适合在一台持久化服务器上部署，支持可选 SMTP 注册验证与已验证邮箱找回。
- **边缘运行**：同一套网页，使用 Worker、D1 和 R2。配置与构建方法见[边缘部署](docs/deployment.md#边缘运行)。两个部署的账户和登录状态各自独立。
- **数据边界**：物品默认私有。交接卡是制作时的快照；撤销阻止后续访问，不能收回已经保存或下载的副本。单件导出不是整站备份。需要迁移个人所有物品、记录、原件、明确关联及后续行动，可使用[备份与迁移页面或个人归档工具](docs/deployment.md#在两个部署间迁移自己的完整资料)。

## 开发与运行文档

[部署、容量与备份](docs/deployment.md) · [账户、密码及邮箱验证](docs/accounts.md) · [浏览器回归](docs/browser-checks.md) · [界面与交互规范](docs/interface.md) · [第三方软件](THIRD_PARTY.md) · [社区规范](CODE_OF_CONDUCT.md) · [使用支持](SUPPORT.md)

[实现与数据流](docs/architecture.md) · [版本记录](CHANGELOG.md)

## 维护与许可

GitHub 账号：[@W-SING-HUNG](https://github.com/W-SING-HUNG)<br>
Copyright (c) 2026 翁成航 (Chenghang Weng)

原创代码与文档以 [MIT 许可证](LICENSE)发布，可自托管、修改及商用。分发时保留许可和版权声明。依赖及素材的归属见[第三方软件与素材](THIRD_PARTY.md)。
