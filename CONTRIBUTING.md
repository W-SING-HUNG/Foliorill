# 参与开发

先在本地创建独立分支。涉及数据逻辑的改动，请一并添加覆盖正常与失败路径的测试；页面改动请核对窄屏、键盘操作与减少动画模式。

## 运行检查

Python 3.12；JavaScript 测试使用 Node.js 24。测试数据只存在临时目录或临时数据库中。

```bash
python -m pip install -r requirements-dev.txt
python scripts/check.py
python scripts/build-locales.py --check
npm ci
npm run check:motion
npm run check:shapes
npm run build:worker
npm run test:runtime
node --test tests/*.test.mjs
```

Windows PowerShell 若不展开通配符，可改用：

```powershell
node --test (Get-ChildItem tests/*.test.mjs).FullName
```

GitHub 的[自动检查](.github/workflows/ci.yml)使用只读权限，在普通提交和拉取请求中运行 Python、首次安装/本机启动、Chromium 与 WebKit、原生 Worker、HTTPS 反向代理、Docker Compose 重启与独立恢复实例测试。它不发布站点或镜像。

Chromium、WebKit 的独立测试步骤见[浏览器验收](docs/browser-checks.md)。SMTP 测试使用回环服务，不发送外部邮件；TLS 用例需要系统带有 OpenSSL 命令。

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

命令产生源码 ZIP 与对应的 SHA-256 校验文件。追加 `--compact` 可为相同源码生成较小的标准 DEFLATE 压缩包；两种压缩包的校验值不同，请使用对应的 `.sha256`。标准包不压缩，便于按相同版本和源码逐字节复现；紧凑包的压缩字节还取决于压缩器实现。请用对应发行包的校验值核对下载。使用新的输出目录，既有发行文件不会被覆盖；构建不会推送仓库或发布服务。

正式发布时，先确认通过检查的完整 Git 提交 ID，再从这一提交构建。版本号、清单与每个文件均取自指定提交；已暂存、未暂存或仅保存在本机的修改不会混入发行包。将下方的 `FULL_COMMIT_ID` 替换成实际提交 ID：

```sh
python scripts/package_release.py --from-commit FULL_COMMIT_ID ../foliorill-verified
```

本地预览也可用 `--check-tracked` 检查 Git 索引中的文件名是否与工作区清单一致；这种模式仍打包工作区中的内容。

将源码 ZIP、对应的 `.sha256` 文件和[发行说明](CHANGELOG.md)附在指向同一提交的版本标签下。校验文件用于同名的 Foliorill 源码包；GitHub 自动生成的归档是另一份文件。

For distribution, use `--from-commit FULL_COMMIT_ID` with the full ID that passed the release checks. The archive takes its version, manifest and file contents from that commit, independently of local edits.
