# 参与开发

先在本地创建独立分支。涉及数据逻辑的改动，请一并添加覆盖正常与失败路径的测试；页面改动请核对窄屏、键盘操作与减少动画模式。

## 运行检查

Python 3.12；JavaScript 测试使用 Node.js 24。测试数据只存在临时目录或临时数据库中。

```bash
python -m pip install -r requirements-dev.txt
python scripts/check.py
npm ci
npm run build:worker
npm run test:runtime
node --test tests/*.test.mjs
```

Windows PowerShell 若不展开通配符，可改用：

```powershell
node --test (Get-ChildItem tests/*.test.mjs).FullName
```

GitHub 的[自动检查](.github/workflows/ci.yml)使用只读权限，在普通提交和拉取请求中运行 Python、首次安装/本机启动、Chromium、原生 Worker、Docker Compose 重启与独立恢复实例测试。它不发布站点或镜像。

可选的独立 Chromium 流程见[浏览器验收](docs/browser-checks.md)。SMTP 测试使用回环服务，不发送外部邮件；TLS 用例需要系统带有 OpenSSL 命令。

## 提交与协作

通过问题模板报告可复现的缺陷或提出功能建议。提交变更前，核对相关文档与发布说明；填写拉取请求模板，记录实际执行的检查。项目交流遵守 [社区行为规范](CODE_OF_CONDUCT.md)，安全问题采用 [私密报告](SECURITY.md)。

## 结构

- `app/`：自托管的 HTTP 接口、身份验证、SQLite 和文档存储。
- `web/`：两个运行方式共用的页面、样式、脚本及插画。
- `edge/`：Worker HTTP 入口、D1 迁移及 R2 存储。
- `scripts/`：打包网页资源、全站备份、恢复和测试入口。
- `tests/`：账户、物品、移交、数据可移植性与界面流程。

审核接口改动时同时检查两个实现：请求字段、授权、过期与撤销、下载内容和状态码应保持一致。不要提交实际账号、凭证、票据、分享链接或本地数据库。

## English summary

Use a focused branch and the relevant issue or pull-request template. Run the checks above, include reproducible evidence, and verify both runtimes for API changes. Interface contributions should cover keyboard navigation, narrow screens and reduced motion. Follow the [code of conduct](CODE_OF_CONDUCT.md) and [security policy](SECURITY.md).

## 构建源码发行包

在发布分支核对版本、依赖锁及 [源码清单](deploy/source-files.txt)。清单逐个列出发行文件；新增运行文件、测试、文档或插图时同步更新。清单外的本机配置和资料目录不会进入发行包。

```sh
python scripts/package_release.py ../foliorill-release
```

命令产生源码 ZIP 与对应的 SHA-256 校验文件。追加 `--compact` 可为相同源码生成较小的标准 DEFLATE 压缩包；两种压缩包的校验值不同，请使用对应的 `.sha256`。相同版本、相同源码字节构建出完全相同的 ZIP。使用新的输出目录，既有发行文件不会被覆盖；构建不会推送仓库或发布服务。

在 Git 工作区中，可让打包程序同时核对受版本控制的文件与发行清单：

```sh
python scripts/package_release.py --check-tracked ../foliorill-verified
```

发布时，将同一版本生成的源码 ZIP、对应的 `.sha256` 文件和[发行说明](CHANGELOG.md)附在同一标签下。校验文件用于同名的 Foliorill 源码包；GitHub 自动生成的归档是另一份文件。
