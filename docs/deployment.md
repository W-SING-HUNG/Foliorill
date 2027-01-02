# 部署与数据管理

[English](deployment.en.md)

| 使用方式 | 推荐入口 |
| --- | --- |
| 自己体验或使用 | [本机启动](../README.md#本机运行)，一条命令启动私人档案。 |
| 单机长期部署 | Docker Compose 或 Python 服务，持久数据目录、HTTPS 与恢复演练。 |
| 边缘运行 | [Worker、D1 和 R2](#边缘运行)，使用自有资源。 |

## 下载与校验

在[正式发行页](https://github.com/W-SING-HUNG/Foliorill/releases/latest)下载标有版本的 Foliorill 源码 ZIP 与同名 `.sha256`，放在同一个目录。校验文件对应项目附带的 ZIP，不适用于 GitHub 自动生成的「Source code」归档。打开 `.sha256`，第一列是预期的 64 位十六进制校验值。在该目录执行下列命令，将文件名替换为刚刚下载的 ZIP 名称：

- Windows PowerShell：`Get-FileHash -Algorithm SHA256 -LiteralPath './Foliorill-VERSION-source.zip'`，核对 Hash 列（不区分大小写）。
- macOS：`shasum -a 256 -c Foliorill-VERSION-source.zip.sha256`。
- Linux：`sha256sum -c Foliorill-VERSION-source.zip.sha256`。

校验一致再解压。若下载的是 `-compact.zip`，使用它自己的校验文件，解压后的源码相同。

## 本机安装位置

本机启动器会在项目中创建自己的 Python 环境。终端中的 `PIP_TARGET`、`PIP_PREFIX`、`PIP_ROOT`、`PIP_USER` 和 `PIP_PYTHON` 不会改变该环境的安装位置。自定义镜像、代理及离线包源仍可使用。

如果启动器提示 pip 配置文件指定了安装位置，请为本次启动禁用文件配置：macOS / Linux 可用 `PIP_CONFIG_FILE=/dev/null python3.12 scripts/start.py`；Windows 可在新开的 PowerShell 中先执行 `$env:PIP_CONFIG_FILE='nul'`，再执行 `py -3.12 scripts/start.py`，结束后关闭该窗口。若平时通过文件指定镜像，启动前可在同一终端通过 `PIP_INDEX_URL` 指定自己的软件包源。无需改动系统配置或删除档案。

## 语言、地区与本地资源

同一安装提供简体中文与 English。无需额外语言服务、网络翻译或其他运行时依赖；源码内的 `locales/`、`web/localized/` 和 `web/record-kinds.json` 是双语页面、邮件及输出所需资源，部署时随程序一并保留。Docker 镜像包含这些资源；Worker 构建将页面及词表编入模块。页面选择可由公开页的 `?lang=en`、本网站的语言偏好或浏览器语言确定，未匹配时采用简体中文，私人页面使用已保存的站点语言偏好。可在账户设置独立选择中国、美国、英国地区格式。语言和地区仅改变显示；已存物品和凭证不自动翻译、换算。

使用完整源码发布包时可直接启动。若修改语言资源，在项目根目录运行 `python scripts/build-locales.py` 重建英文页面及浏览器词表，然后执行 `python scripts/build-locales.py --check` 核对生成内容；Worker 需重新执行 `npm run build:worker`。

公开运营前，请在两个语言下实际核对账号流程、工作台、凭证上传和下载、售后输出、交接卡、数据恢复及手机/平板/电脑界面。自托管启用邮件时分别用中、英文页面发起注册验证和找回，核对收件语言；边缘版本不发送 SMTP 邮件。

## 配置自检

使用 Python 3.12 在源码目录执行。检查器只核对设置格式、相互依赖关系及当前进程的数据目录访问权限，不创建目录、不启动服务器、不连接 SMTP 或其他网络服务，也不输出邮箱凭据。

```bash
# 本机默认配置
python scripts/doctor.py
# Compose：示例本机配置
python scripts/doctor.py --compose --env-file .env.example
# 配置好生产 .env 后
python scripts/doctor.py --compose --production --env-file .env
docker compose --env-file .env config --quiet
```

输出 `PASS` 为该项格式检查通过，`WARNING` 提示进一步核对，`ERROR` 为需要修正的配置，`INFO` 为说明。命令有错误时返回非零状态，可添加 `--json` 供运维工具读取。普通 `.env` 设置直接读取，复杂变量展开或多行值请由 Compose 自身核验；当前进程环境优先。格式通过不意味着域名、TLS、邮件投递、真实磁盘读写或部署后的运行状态已验证，下面的上线检查仍需实际执行。

## 单机部署

推荐一台带持久磁盘的 Linux 服务器；先用 Python 3.12 跑通，再接入 HTTPS 域名。SQLite 库与原始凭证必须一起持久保存。不要把同一个库挂到多个互不协调的服务器上。需要多人高并发时，先在预期机器上验证吞吐和恢复能力。

若已安装 Docker Engine 与 Compose：

```bash
cp .env.example .env
docker compose up --build --detach --wait --wait-timeout 180
docker compose ps
curl -fsS http://127.0.0.1:8000/api/health
```

健康接口核对必需的数据表与文件存储配置，正常时返回 `{"status":"ok"}`。Compose 仅绑定本机端口，应用以普通用户运行，应用文件系统只读。服务数据保存在 `foliorill-data` 挂载卷，临时导出使用另一个磁盘卷 `foliorill-spool`。本机使用可运行 [启动脚本](../README.md#本机运行)；需要长期对外提供服务时，按照部署配置手动管理 Python 服务或使用 Compose。

### 接入外部访问

1. 在反向代理上终止 TLS，将请求转发至本机的 8000 端口；代理应覆盖来自客户端的转发标头，将 `FOLIORILL_TRUSTED_PROXY_IPS` 设为应用实际看到的反代地址（容器桥接时通常不是回环地址）。不要填 `*`。直接运行 Uvicorn 时对应选项为 `--forwarded-allow-ips`。如未设对，来源限速可能把多个用户当成同一人。
2. 将 `FOLIORILL_PUBLIC_ORIGIN` 设为完整且准确的外部源（如 `https://items.example.com`），设置 `FOLIORILL_SECURE_COOKIES=1`。运行 `docker compose up -d` 使配置生效。修改 DNS 或证书前先验证新域名。 域名大小写、默认 HTTP/HTTPS 端口与末尾的根路径 `/` 会统一为浏览器使用的地址；非默认端口请明确保留。国际化域名使用注册商或浏览器所提供的 ASCII（`xn--`）域名形式，IPv6 使用方括号。配置自检、账户请求及日历订阅共用这套规则。
3. 在代理放行单次 13 MiB 上传请求，设置合理的连接速率、超时和并发限制。发布后检查登录、上传、下载及活动分享卡。
4. 默认关闭应用访问日志。反向代理及 CDN 的访问日志、追踪和错误上报也应对交接卡和日历订阅地址隐藏令牌；不要记录原始的 `/p/`、`/api/public/` 和 `/calendar/` 地址、Cookie 或表单正文。
5. 面向公众提供注册时，把运营主体、用户支持联系方式、数据删除方式和备份保留期填到自己的服务说明；先验证邮件投递与恢复演练，再开放访问。

### 主机反向代理示例：Caddy

如果 Caddy 直接接收用户的 HTTPS 请求（不经过其他代理），可使用随附的 [Caddy 配置示例](../deploy/Caddyfile.example)。它将应用放在回环端口之后，使用 Caddy 的默认可信转发头规则，并对运行时日志过滤请求对象；应用继续执行单次上传大小限制。示例会按浏览器支持情况压缩公开脚本、样式、界面用 JSON 和 SVG，不压缩账户页、API 回复或原件。它不启用访问日志，也不分发 Caddy 二进制。

先按 [Caddy 官方安装文档](https://caddyserver.com/docs/install) 在主机安装 Caddy，然后核对域名 DNS、TLS 所需端口以及后台服务。将 `FOLIORILL_DOMAIN` 设为自有真实域名，并使代理与应用使用同一 `FOLIORILL_PORT`。样例 `Caddyfile` 为独立完整配置；现有 Caddy 配置请合并站点块及全局日志设置，避免重复配置全局部分。

```bash
FOLIORILL_DOMAIN=items.example.com FOLIORILL_PORT=8000 \
  caddy validate --config deploy/Caddyfile.example --adapter caddyfile
```

替换示例域名后，将两项环境变量和验证后的配置交给自己的 Caddy 服务管理方式。后台应用同时设置 `FOLIORILL_PUBLIC_ORIGIN=https://items.example.com`、`FOLIORILL_SECURE_COOKIES=1`。原生主机应用设置 `FORWARDED_ALLOW_IPS=127.0.0.1`；Compose 中先核对应用看到的实际代理地址，常见桥接网关可通过 `docker inspect` 查看，再设置 `FOLIORILL_TRUSTED_PROXY_IPS`。

```bash
docker inspect "$(docker compose ps -q web)" --format '{{range .NetworkSettings.Networks}}{{.Gateway}}{{end}}'
```

如果前面还有 CDN 或其他反代，请依据 [Caddy 反向代理文档](https://caddyserver.com/docs/caddyfile/directives/reverse_proxy) 配置实际可信的上一跳，并核对来源限速与 TLS。避免在其他日志收集器恢复完整请求路径和请求头。上线前从真实 HTTPS 域名测试创建账户、凭证上传下载及交接。开发者可使用 `CADDY_EXECUTABLE=/path/to/caddy python tests/https_proxy_smoke.py` 运行独立回环 TLS 验收，测试不会修改系统证书或对外开放服务。

### 账户与日历

`FOLIORILL_VERIFY_EMAIL=1` 启用注册邮箱验证，并为已验证邮箱启用密码找回；邮件服务参数与测试见[账户说明](accounts.md)。不开启时邮箱是登录名，凭一次性恢复密钥找回。日历快照可直接下载；自托管若还需动态订阅，将 `FOLIORILL_CALENDAR_SUBSCRIPTIONS=1` 与有效的 HTTPS `FOLIORILL_PUBLIC_ORIGIN` 一起配置。外部日历服务需能访问该部署；私有门禁下宜使用下载。刷新频率由订阅方决定。订阅地址等同读取期限的凭证，可以主动轮换或撤销；本地既有快照不会随撤销删除。

### 容量

每个账户最多 1,000 件物品，凭证原件最多共 128 MiB；每件最多 12 份文件，单份最多 12 MiB。可上传 PDF、PNG、JPEG、WebP。每件物品最多 500 条售后记录、500 条后续行动，账户内分别最多 5,000 条。已归档物品及其中的凭证、记录与行动仍占用这些配额。自托管服务每个进程最多同时校验和解码两份原件；图像像素数仍有上限。部署多个进程时，为各进程的解码、上传和备份临时空间分别规划内存与磁盘，不把单文件压缩大小当作解码内存。导入批次回执会随账户保存，以便网络中断后重复请求不会新增相同物品；在数据库的容量规划中计入回执，不单独删除其内容。单件 ZIP 含附件原件，服务器应按同时进行的导出数为临时磁盘预留空间，另计数据库、归档和备份空间。示例：如需同时做 4 份接近上限的导出，至少为临时磁盘留 1 GiB 余量。用完即清的专用临时卷不要与备份目录混放；服务中断后，检查临时卷用量，确认空间随下载进程退出而释放。对磁盘余量、响应错误、延迟和备份失败设置告警。

### 原件删除与待清理队列

自托管中，删除物品、凭证或账户时，相关资料会先在数据库事务内撤销访问，再清除其磁盘原件。如果原件暂被系统占用而无法删除，服务会保留待清理任务，并在运行中每 30 秒重试，每次处理至多 128 份。账户删除可以分批优先清理该账户的原件。管理员可用只读 SQL `SELECT count(*) FROM item_discard_queue` 查看积压，不需要读取文件名或个人资料，也不要手动删除队列记录。若长期积压，核对存储权限和是否有其他程序持续占用文件。

整站备份仅收录仍在册的原件，不把待清理的已删除文件加入备份。旧应用没有这项后台轮询机制；回退前保留升级后的完整备份并停止服务，再依升级前的验证备份恢复配套旧版本。升级后新增的资料不会自动出现在旧备份中，需先规划迁移。

## 在两个部署间迁移自己的完整资料

**浏览器方式。** 登录源账户，在「备份与迁移」页面选择整理完整备份并下载 ZIP。保存好该文件，在目标部署创建空账户，进入同一页面选择 ZIP，核对资料数量和目标账户后恢复。若中途暂停或网络中断，保留原 ZIP，并在同一浏览器、同一站点及账户重新选择源文件。首次恢复提交会同时核对目标账户为空；恢复期间请暂停该账户的其他编辑。若恢复尚未写入任何物品，可在空账户中放弃本机尚未开始的恢复进度。浏览器需具备安全上下文的文件校验和 Web Locks 功能，远程请使用 HTTPS，本机可使用回环 HTTP。若浏览器不支持所需能力，使用下面的命令行方式。个人备份保留在用及已归档物品、售后记录与原件；支持关联归档的服务一并保存记录与原件之间的明确关系；支持后续行动的 V4 归档还保存行动及其明确记录引用。不会转移密码、设备、恢复密钥、旧交接链接或日历订阅。

**命令行方式。** 对于需要在桌面运行或浏览器文件能力不足的用户，可使用 `scripts/personal_archive.py`，不需要服务器磁盘或管理员权限。完整归档包含本账户全部物品（含已归档的物品）、维修记录、凭证原件、文件索引及支持的明确关联与后续行动，需私密存储。它不迁移登录密码、恢复密钥、设备会话、日历订阅或已有交接链接。

```bash
python scripts/personal_archive.py export https://old.example.com ../my-items.zip
python scripts/personal_archive.py inspect ../my-items.zip
python scripts/personal_archive.py restore https://new.example.com ../my-items.zip
```

归档放在源码仓库以外的私人目录。把两个示例地址替换为自己可登录的站点源，按终端提示输入对应账户；密码输入不回显。源账户不会被修改。目标应为新建且为空的账户；工具先验证归档并给出预览，只有输入 `RESTORE` 后才开始写入。中断时保留归档旁的 `my-items.zip.restore.json` 和V3 归档的同名 `.parts-…` 或 V4 归档的 `.parts-v4-…` 进度目录（如有），用相同目标与归档再运行；也可通过 `--state` 指定进度文件的位置。工具会接着恢复，不会回滚或删除已写入的资料。若非正常退出后残留 `.lock` 文件，确认恢复程序已完全停止后，才可按工具提示移除锁文件；勿删除尚待核对的进度文件及分片目录。CLI 完成后保留进度以便使用同一归档重新核对。归档和进度文件均含私人资料，请保密。恢复后物品获得新的编号。支持完整后续行动恢复协议的服务导出 `foliorill.personal/4`，保留归档状态、明确关系、后续行动及其记录引用；只支持关系的服务导出 `/3`，兼容更早服务仍导出 `/2`。还可以读取 `/1`（物品按活跃状态恢复）和 `/2`，但旧格式没有关系信息，不会自动推测关联。V3 必须恢复至同时支持关系和身份恢复协议的服务，即使其中没有关联也不会自动降级；旧工具不会读取 V3，从新服务用旧工具生成的 V2 也无法保留关系。新版工具仍可按旧兼容规则恢复既有 V1/V2 归档；若含已归档物品，目标服务至少需支持归档状态。V3 恢复先按确切回执记录新编号，再恢复原件与记录的关系。V4 在此基础上恢复每条行动及其源记录和完成记录引用，必须使用支持同一完整协议的目标；旧 V1–V3 不含行动，旧工具导出的旧格式也无法保留新行动，请使用新版工具。能力不足不自动降级。检测到非预期写入会停止而不覆盖或猜测。账户密码、会话、交接卡链接及日历订阅地址不会迁移。读写期间暂不编辑两端资料，完成后逐项核对。1.4.0 及之后的目标服务在首次恢复批次提交时同时核对目标账户是否为空，避免其他设备同时写入后混入恢复资料。较早的兼容服务使用恢复前的账户检查，没有这项跨设备原子保护；请在恢复期间暂停其他导入和编辑。远程部署使用 HTTPS，本机开发可用回环 HTTP。需先通过平台外层身份认证的站点，终端不一定能直达产品 API；此工具用于能访问产品 API 的自有部署。

**已有资料的完整性。** 新版整理备份时不改写旧记录的原始文字值或有效原件中的既有尾部字节。使用新版工具在两种部署之间恢复这类历史原值，目标服务也需要支持精确保全；核对时会明确提示不支持的目标，不先写入再静默修改。一般兼容旧格式仍可按原方式恢复。遇到无法验证的损坏或不完整原件时，会指出所属档案与文件，不生成声称完全可恢复的个人备份，也不会删除或跳过该原件。请保留源资料，单独下载其原始文件；自托管管理员也可先保存完整整站备份，以保留原字节。不要通过裁剪、压缩或修改原文件来掩盖核验失败。

## 自托管整站备份和恢复

配置 `FOLIORILL_DATA` 可更改数据目录；默认是项目内的 `data/`，含 `foliorill.sqlite3` 和 `item-files/`。已有目录先核验系统访问权限，数据目录可设为 0700，运行进程采用 umask 077；备份仅允许维护者读取。备份包包含全部账户和凭证原件，必须私密保存、加密备份介质，且只在可信设备恢复。它与用户可下载的单件物品 ZIP 是两种格式。

1. 停止所有写入这份数据的服务。容器部署可先 `docker compose stop web`，在仓库外新建空目录（例如 `mkdir ../instance-copy`），再用 `docker compose cp web:/data/. ../instance-copy/` 从已停止的容器复制一致的数据目录；复制完整后即可重启服务。已有目录请另选新名称，避免混合不同备份。源代码部署直接使用停服后的实际数据路径。
2. 在项目目录运行（将 `../instance-copy` 改成仓库之外的实际路径，文件名每次取新值）：

   ```bash
   python scripts/backup.py create ../instance-copy ../backups/foliorill-2026-12-28.zip --service-stopped
   python scripts/backup.py verify ../backups/foliorill-2026-12-28.zip
   python scripts/backup.py restore ../backups/foliorill-2026-12-28.zip ../restored-data
   ```

3. 备份创建时对数据库做完整性、数据引用及每份在册原件的长度检查，缺失原件时退出并保留现有资料。`verify` 在私有临时目录演练相同的恢复检查，校验 ZIP 内所有文件的长度和 SHA-256，结束时自动清理临时副本；空间不足时用 `--scratch-dir` 指定已存在且可写的私人目录。备份不收录未提交上传或已失效的孤立原件；早期整站备份内的这些额外文件会校验但不会在恢复时重新落盘。新上传的原件在入库时记录 SHA-256。创建、验证和恢复整站备份时，文件即使长度不变，内容与上传记录不符也会报错；不会发布有误的备份或覆盖原目录。较早版本有上传回执的凭证也按回执校验。无上传校验值的旧凭证仍可恢复；这类凭证的归档前内容请对照手头原件确认。遇到不一致时保留当前数据目录，将可用的历史备份恢复到另一目录核对，再决定如何取回原件。
4. 恢复命令只接受尚不存在的目标目录，使用同样的完整性与文件核对。用新目录启动一个独立本机实例，登录测试账户，逐个检查物品、原件和导出；验证后再切换服务数据路径。容器还需确认卷内目录仅允许 UID 10001 等实际运行身份读写。备份所在文件系统需要支持硬链接（如常见 Linux 文件系统或 NTFS），以便完整归档完成后原子保存且不覆盖旧包。
5. 每次大版本升级前保留可恢复的成套备份，记录恢复用时。不要对使用中的服务执行 `docker compose down -v`，它会删除 Compose 管理的数据卷。

### 用 Compose 验证恢复副本

下列命令以 Linux 为例。先按上一节恢复到一个新的真实目录。在这份恢复副本上检查运行权限，确保容器用户 UID/GID 10001 对其可读写，其他用户无访问权限；不要更改原始数据卷。将 `FOLIORILL_RESTORED_DATA` 设置为该目录的绝对路径。示例保留原服务的数据卷，并以独立项目和端口运行恢复副本。

```bash
FOLIORILL_RESTORED_DATA=/srv/foliorill/restored-data \
FOLIORILL_PORT=18000 FOLIORILL_PUBLIC_ORIGIN= FOLIORILL_SECURE_COOKIES=0 \
FOLIORILL_VERIFY_EMAIL=0 FOLIORILL_CALENDAR_SUBSCRIPTIONS=0 \
docker compose -p foliorill-restore -f compose.yaml -f deploy/compose.restore.example.yaml up --build -d --wait
curl -fsS http://127.0.0.1:18000/api/health
```

仅在本机回环地址打开 18000 端口，使用授权账户验证恢复结果：原物品、维修记录、原件下载字节、旧交接链接和账户恢复方式。这里临时关闭外部邮件与日历订阅，不向真实服务发信或暴露链接。检查完后停止该独立项目：

```bash
FOLIORILL_RESTORED_DATA=/srv/foliorill/restored-data \
docker compose -p foliorill-restore -f compose.yaml -f deploy/compose.restore.example.yaml down
```

正式切换前保留原数据卷。停稳原服务后，采用同样的绑定目录覆盖文件和原 HTTPS 配置启动恢复结果；保留原项目名称、端口与反向代理配置。绑定目录参数不存在时，示例拒绝自动创建空目录。

## 从旧版本升级

### 升级现有的自托管安装

1. 保留旧版源码、运行配置及数据位置。安排短暂维护窗口，停止写入；依照整站备份章节制作一份带时间戳的完整备份，不把备份或 `.env` 放入源码仓库。
2. 将目标版本源码解压到新的目录，勿覆盖旧目录与 `data/`。使用新的 Python 3.12 虚拟环境执行 `python -m pip install -r requirements.txt`，先在新恢复目录上试运行：

   ```bash
   FOLIORILL_DATA=/srv/foliorill/restored-data \
   FOLIORILL_PUBLIC_ORIGIN= FOLIORILL_SECURE_COOKIES=0 \
   FOLIORILL_VERIFY_EMAIL=0 FOLIORILL_CALENDAR_SUBSCRIPTIONS=0 \
   python -m uvicorn app.main:app --host 127.0.0.1 --port 18000 --no-access-log
   ```

   Docker 部署可改用上一节的独立 Compose 恢复副本。使用已有账户在恢复副本上登录，资料单可从原有档案直接制作。首次启动会自动补齐数据库结构。2.0.0 新增 `calendar_locales`，记录私人日历订阅的语言及更新时间；旧订阅默认为中文，原有链接、事件标识、日期及已设置的地区时区不变。整站数据库备份会包含这项偏好；个人物品归档不携带账号或日历配置。1.6.0 新建与原始附件分开的上传标记表，让同一次上传可安全重试；不改写旧版附件或原件。早期版本还会补齐归档状态与邮箱找回记录；无需重新建立账户或上传原件。1.3.0 已有的归档状态保持不变；更早版物品默认为活跃。验证真实的旧账号登录、物品和凭证，以及曾创建的交接链接。测试动作为授权的维护演练，不对正式账号新增或删除记录。
3. 核对通过后执行正式切换。原服务若曾恢复写入，应再次停稳并制作最终备份。让新应用指向原来的持久目录；Compose 使用原项目名称及卷名、原 HTTPS/代理配置和端口，再执行 `docker compose up -d --build --wait`。检查健康接口、原件下载和关键用户路径，确认后恢复访问。
4. 若未开放新写入，回退时停止新版、以旧版本搭配升级前的验证备份恢复。若升级后已有新增或修改资料，先备份当前状态并制定迁移方案；直接回到旧备份会丢失这部分更改。不要把旧数据文件覆盖最新副本。回退到 1.9.0 时，新建的 `calendar_locales` 表可保留，旧版日历显示中文，但原订阅 URL、物品和附件继续可用；重新升级后恢复所存语言。不要删除新增表，也不要为回退而覆盖新版已写入的资料。旧应用仍可读取新增列之后的数据库；回退至 1.2.0 或更早版本时，旧应用不会区分归档状态，可能把已归档物品重新显示到期限清单；恢复旧服务后应重新核对提醒。回退至 1.3.0 时不能使用 1.4.0 邮箱找回入口，但离线恢复密钥仍可继续使用。


## 边缘运行

同一份网页也可部署到 Cloudflare Workers：D1 绑定名为 `DB`，私有 R2 桶绑定名为 `BUCKET`。先创建独立的空库和非公开桶，备份旧资源，使用自己的账号和额度。源码不包含任何资源 ID 或部署令牌。

1. 在构建电脑上安装 Node.js 24 和 Python 3.12，在源码根目录执行 `npm ci` 安装锁定的 Node 依赖。部署后的 Worker 不需要 Python。复制 `deploy/wrangler.example.jsonc` 到项目根目录，命名为 `wrangler.jsonc`，替换库名、实际数据库 ID、桶名和 Worker 名。
2. 执行 `python scripts/build-locales.py --check`、`npm run check:motion`、`npm run check:shapes`、`npm run build:worker` 和 `npm run test:runtime`。依次核对语言资源、动效及图形模块、将同一套网页资源编入 Worker、在本机临时的原生 Workers 运行时中创建独立的 D1/R2 并走完整业务流程。
3. Wrangler 是单独的可选部署工具。以下命令固定使用官方 [4.176.1](https://github.com/cloudflare/workers-sdk/releases/tag/wrangler@4.176.1)，从 npm 官方软件包取得，不修改本站依赖锁文件：

   ```bash
   npm exec --yes --package=wrangler@4.176.1 -- wrangler --version
   npm exec --yes --package=wrangler@4.176.1 -- wrangler d1 migrations apply DB --local
   npm exec --yes --package=wrangler@4.176.1 -- wrangler dev
   ```

   检查注册、资料上传、交接与撤回后，核对 Cloudflare 账号、Worker 名称、D1 数据库 ID 和私有 R2 桶名称。准备正式部署时，在自己的账号中完成 Wrangler 认证，然后对**确认的目标库**执行下列命令；它们会改变远端服务：

   ```bash
   npm exec --yes --package=wrangler@4.176.1 -- wrangler d1 migrations apply DB --remote
   npm exec --yes --package=wrangler@4.176.1 -- wrangler deploy
   ```

   按文件名依次应用 `edge/migrations/`，不要改写已经执行的迁移。
4. 生产 D1 和 R2 使用同一套绑定；备份和恢复要保留两者的对应关系。D1 的历史恢复不会一并恢复 R2 原件。配置示例已包含每小时一次的计划任务：它会重试失败的对象删除或回收中断上传；访问权限和有效下载地址先撤销，物理对象可能稍后被清理。管理员可用 `SELECT count(*) FROM item_discard_queue` 检查积压。若宿主不运行定时任务，请安排人工维护与告警。定期测试对象存储清理、备份副本和配额。Workers 和自托管采用不同数据布局，不能直接互换数据库文件；物品元数据可通过产品 CSV 转移。
5. 不给 R2 开公共 URL。边缘版本提供站点自有账户及离线恢复，但不发送验证邮件。实时日历需要宿主明确配置并允许匿名访问订阅地址，否则使用一次性日历文件。执行付费或扩容前在所选平台核对费用与配额。

### 边缘部署升级

1. 记录原 Worker 版本、数据绑定和迁移状态，安排维护窗口暂停写入。使用 [D1 的时间旅行及导出机制](https://developers.cloudflare.com/d1/reference/time-travel/) 保留一致的数据库恢复点，并以私有方式保存相应 R2 对象副本。数据库恢复点不会同步恢复 R2；只有两边对应时才能恢复凭证。
2. 先在独立测试环境确认新版本可用，保留既有 D1 与私有 R2 绑定。按编号应用所有尚未执行的迁移，再切换 Worker。[0008](../edge/migrations/0008_receipt_uploads.sql) 支持凭证上传重试；1.7.0 新增 [0009 原件校验](../edge/migrations/0009_attachment_integrity.sql) 和 [0010 日历时区](../edge/migrations/0010_calendar_timezone.sql)。2.0.0 新增 [0011 日历语言](../edge/migrations/0011_calendar_locale.sql)。关系功能新增 [0012](../edge/migrations/0012_event_attachments.sql)，保存明确关联及精确恢复回执。保留既有 D1/R2，后续行动新增 [0013](../edge/migrations/0013_item_actions.sql)，保存行动、同物品记录引用及身份回执。先顺序应用所有待执行迁移（包括 0012、0013）再部署 Worker；健康检查会核验所需表。旧凭证沿用已有上传回执，不从存储副本反推原始校验值，也无需重新上传。已有日历订阅仍使用原链接与事件标识，未设置语言时默认中文。
3. 正式更新前再次核对备份、目标账号和绑定，部署新 Worker 后核验原账户登录、原件下载、已有交接卡/订阅以及新页面。升级失败时先保留当前数据，再考虑旧 Worker 版本回退；不要直接还原生产 D1 的历史状态或覆盖 R2 对象，也不要在接受新写入后用旧备份覆盖新资料。回退 Worker 不会撤销已执行的迁移。回退至 1.9.0 可保留 0011 新增表，旧运行时的日历文本采用中文，重新升级后仍能使用保留的语言偏好。回退到不支持后续行动或关系的运行时以前，完成当前 V4/V3 恢复或停止恢复并完整备份；旧运行时不会显示行动，旧个人归档也不包含行动。保留新增表与原有记录；删除被引用的历史会解除行动引用，而不删除行动。旧运行时不会显示关系，删除记录或凭证仍会移除相应关系，旧工具的个人归档也不包含关系。保留新增表、回执和原件；重新升级后原实体仍存在的关系可以继续使用。不要主动删除新增表；1.2.0 或更早版本可读取既有资料，但不会理解归档状态，活跃清单及日历可能重新包含这些物品。重新部署支持归档的版本后会继续识别保留的归档状态。

官方参考：[Worker 配置](https://developers.cloudflare.com/workers/wrangler/configuration/) · [D1 迁移](https://developers.cloudflare.com/d1/reference/migrations/) · [R2 绑定](https://developers.cloudflare.com/r2/api/workers/workers-api-reference/)
