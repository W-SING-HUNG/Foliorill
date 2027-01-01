# 第三方软件与素材

本仓库提供项目源代码、原创界面及商品插画、虚构票据样本与用于说明功能的截图。示例中的品牌、物品资料和维修记录用于演示，不是用户提交的凭证。系统字体通过浏览器调用，不随项目分发字体文件。

除下文明确随源码分发的浏览器动效模块与 Unicode 字符范围数据外，下列依赖在安装时从各自的软件包注册表取得。项目许可证适用于本仓库原创内容；依赖仍使用其各自随包的许可证及版权声明。分发现成镜像或离线依赖包时，请保留对应版本随附的许可文件。

| 软件 | 用途 | 许可 |
| --- | --- | --- |
| [FastAPI](https://github.com/fastapi/fastapi) | Python API | MIT |
| [Uvicorn](https://github.com/Kludex/uvicorn) | ASGI 服务器 | BSD-3-Clause |
| [Pillow](https://github.com/python-pillow/Pillow) | 图片格式确认 | MIT-CMU |
| [python-multipart](https://github.com/Kludex/python-multipart) | 文件上传解析 | Apache-2.0 |
| [Starlette](https://github.com/Kludex/starlette) | HTTP 框架 | BSD-3-Clause |
| [Pydantic](https://github.com/pydantic/pydantic) | 字段和请求类型 | MIT |
| [HTTPX](https://github.com/encode/httpx) | 独立接口回归 | BSD-3-Clause |
| [Playwright](https://github.com/microsoft/playwright-python) | 可选浏览器回归 | Apache-2.0 |
| [esbuild](https://github.com/evanw/esbuild) | 构建边缘版本 | MIT |
| [Miniflare](https://github.com/cloudflare/workers-sdk/tree/main/packages/miniflare) | 本地边缘运行环境与绑定 | MIT |
| [workerd](https://github.com/cloudflare/workerd) | Workers 本地执行引擎 | Apache-2.0 |
| [Motion](https://github.com/motiondivision/motion) | 弹簧曲线与错峰延迟 | MIT |
| [d3-interpolate-path](https://github.com/pbeshai/d3-interpolate-path) | 收据、期限卡、售后资料单与交接卡之间的纸张轮廓过渡 | BSD-3-Clause |

公开源码包不包含完整的 Python、Node.js 依赖目录或浏览器二进制。Node 开发依赖的解析版本见 `package-lock.json`；Python 依赖版本见 `requirements*.txt` 与 `constraints.txt`。云厂商或部署者的服务条款独立于源码许可。

## 浏览器动效模块

浏览器所用 Motion 代码来自 [Motion 官方开源项目](https://github.com/motiondivision/motion) 的 npm 发行包：`motion@15.0.3`、`framer-motion@15.0.3`、`motion-dom@15.0.3` 和 `motion-utils@15.0.0`，均以各发行包所附 MIT 许可证为准。真正编入浏览器的是 Motion 的弹簧曲线与错峰延迟生成器；不包含 React 运行时，也不引入整套动效库。构建所需版本与下载完整性摘要见 `package-lock.json`。保留上游 Motion B.V.（2024）与 Framer B.V.（2018）版权声明及完整 MIT 许可；实际分发模块同时携带此声明。

动效模块随本项目源码分发，由应用同源提供，不依赖外部脚本、付费组件或 CDN。

开发者运行 Node.js 24 下的 `npm ci` 与 `npm run check:motion` 核对本地模块与锁定依赖的可重复构建结果。需要重建时运行 `npm run vendor:motion`。生成的 `web/vendor/motion-15.0.3.js` 与对应 JSON 记录来源、实际编入的依赖及 SHA-256；本机运行无需 Node.js 或再次下载动效模块。

[d3-interpolate-path 2.3.0](https://github.com/pbeshai/d3-interpolate-path/tree/v2.3.0) 由 Peter Beshai 发布，依据 [BSD 3-Clause 许可](https://github.com/pbeshai/d3-interpolate-path/blob/v2.3.0/LICENSE) 分发。其路径插值模块随站点本地提供；`Copyright 2016, Peter Beshai` 与完整许可保留在[分发文件](web/vendor/d3-interpolate-path-2.3.0.js)中。运行 `node scripts/build-folio-shapes.mjs --check` 可核对构建结果。

Python 部署通过 [tzdata](https://github.com/python/tzdata) 提供缺少系统时区数据库时所需的 IANA 时区数据（包括 Windows）。该依赖沿用其发行包中的许可声明；版本由 `requirements.txt` 固定。

## Unicode 文件名字符范围数据

[Unicode 17.0.0 字符数据库](https://www.unicode.org/Public/17.0.0/ucd/)（Unicode, Inc.，2025）及旧 Unicode 15.0 字符类别用于固定文件名安全判据和旧部署兼容性检查。本项目随源码分发用于该判据的紧凑码点范围数据，而不是字体文件。Unicode 软件与数据文件的许可见 [Unicode License v3](https://www.unicode.org/license.txt)（SPDX：Unicode-3.0）；完整许可通知如下。

```text
UNICODE LICENSE V3

COPYRIGHT AND PERMISSION NOTICE

Copyright © 1991-2027 Unicode, Inc.

NOTICE TO USER: Carefully read the following legal agreement. BY
DOWNLOADING, INSTALLING, COPYING OR OTHERWISE USING DATA FILES, AND/OR
SOFTWARE, YOU UNEQUIVOCALLY ACCEPT, AND AGREE TO BE BOUND BY, ALL OF THE
TERMS AND CONDITIONS OF THIS AGREEMENT. IF YOU DO NOT AGREE, DO NOT
DOWNLOAD, INSTALL, COPY, DISTRIBUTE OR USE THE DATA FILES OR SOFTWARE.

Permission is hereby granted, free of charge, to any person obtaining a
copy of data files and any associated documentation (the "Data Files") or
software and any associated documentation (the "Software") to deal in the
Data Files or Software without restriction, including without limitation
the rights to use, copy, modify, merge, publish, distribute, and/or sell
copies of the Data Files or Software, and to permit persons to whom the
Data Files or Software are furnished to do so, provided that either (a)
this copyright and permission notice appear with all copies of the Data
Files or Software, or (b) this copyright and permission notice appear in
associated Documentation.

THE DATA FILES AND SOFTWARE ARE PROVIDED "AS IS", WITHOUT WARRANTY OF ANY
KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF
MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT OF
THIRD PARTY RIGHTS.
IN NO EVENT SHALL THE COPYRIGHT HOLDER OR HOLDERS INCLUDED IN THIS NOTICE
BE LIABLE FOR ANY CLAIM, OR ANY SPECIAL INDIRECT OR CONSEQUENTIAL DAMAGES,
OR ANY DAMAGES WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS,
WHETHER IN AN ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION,
ARISING OUT OF OR IN CONNECTION WITH THE USE OR PERFORMANCE OF THE DATA
FILES OR SOFTWARE.

Except as contained in this notice, the name of a copyright holder shall
not be used in advertising or otherwise to promote the sale, use or other
dealings in these Data Files or Software without prior written
authorization of the copyright holder.
```
