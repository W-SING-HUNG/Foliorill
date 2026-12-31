# 界面与交互规范

物续笺的视觉语言源自真实物品档案：纸面、签牌、日期和物件图录是贯穿官网、账户与工作台的共同语言。公开介绍与私人工作空间分开；每个页面应让用户看清当前所处位置、资料状态和下一步动作。

## 界面基础

`web/design.css` 提供共享色值、字体、间距、圆角、阴影、按钮、输入框和焦点样式。新增界面优先沿用这些基础变量和控件。

| 用途 | 变量 | 色彩 |
| --- | --- | --- |
| 页面背景 | `--paper` | 暖纸白 · `#F6F5F0` |
| 文本 | `--ink` | 墨色 · `#192725` |
| 品牌动作 | `--brand` | 墨绿 · `#1A4F47` |
| 强调 | `--citrus` | 柠檬青 · `#D9EE92` |
| 临近期 | `--amber` | 暖琥珀 · `#8A5918` |
| 危险动作或超期 | `--danger` | 朱红 · `#A83428` |

内容文字优先使用系统字体；官网与公开介绍可使用系统衬线体表达档案风格。用户状态必须包含明确文本或图标，不应仅靠颜色辨识。长期保修与近期到期的视觉优先级不同，日期本身由真实记录计算。根据 [WCAG 文字对比](https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum) 与 [非文字对比](https://www.w3.org/TR/WCAG22/#non-text-contrast) 衡量实际前景与背景：普通文字目标至少 4.5:1、大字 3:1，识别控件及状态所需的非文字信息目标至少 3:1（标准有明确例外）。区别装饰边线和必需的输入边界。参考 [Material Typography](https://m3.material.io/styles/typography/applying-type) 按正文、标签、标题和展示文字的作用选择字体与层级。

## 对齐与空间秩序

共享样式定义 `--space-1` 至 `--space-12` 的间距阶梯：4、8、12、16、20、24、32、40、48 CSS px。以 8 px 建立页面及部件的基本间距节奏，4 px 用于图标与标签、细小组内间距。栅格随窗口变化，页边距、内容栏线和组内留白服务于信息关系。

- 同一工作空间内，顶栏、标题、主要面板和工具条沿共同的内容起止线对齐。跨页保持导航与页面内容的明确层级。
- 同一行、同一级别的组件使用一致的高度、内边距、图标尺寸及文字基线；功能不同的区域可采取适当的密度。内容较多应自然增高或重排，而不是压缩文字。
- 标签组织同一任务的不同视图；筛选及显示方式属于下一级控件；顺序办理的任务使用步骤指示。相关内容需要同时核对时采用并排阅读，窄视窗提供依序操作。
- 优先安排主操作与相关输入，并保持稳定的阅读顺序。窄视窗的长标题、错误提示及选项可以换行，不让标签覆盖图标、按钮和相邻内容。

参考 [Material Grids & spacing](https://m3.material.io/m3/pages/grids-spacing)、[Carbon 2x Grid](https://www.carbondesignsystem.com/building-blocks/foundations/2x-grid/overview)、[Carbon Tabs](https://www.carbondesignsystem.com/building-blocks/core/components/tabs/guidelines) 及 [Apple HIG Layout](https://developer.apple.com/design/human-interface-guidelines/layout)。以实际 CSS 尺寸检查各断点及可连续调整的窗体，而非只在单一设备截图上判断对齐。

## 三种设备的输入与布局

- **电脑**：使用完整工作台，支持鼠标、触控板和键盘。
- **手机**：触屏操作优先，保留关键任务与可触达的操作按钮。
- **平板**：横竖屏与分屏均使用当前可视空间调整布局，保留触摸导航及连续的任务状态；不要仅依赖浏览器 UA 判定设备。

触屏控件尺寸按实际可点击区域测量（CSS px），而非只看图标或按钮文字。关键主操作、表单提交与取消、录入与上传、归档恢复或删除、售后输出、导入、备份和接收交接，优先使用至少 48×48 CSS px 的命中区；紧凑分段、普通导航及低频辅助操作保留至少 44×44 CSS px，并留出间距。鼠标密集桌面布局不机械放大。仅靠鼠标悬停出现的动作不能成为触屏唯一入口。

设计依据：

- [WCAG 2.2 2.5.8（AA）](https://www.w3.org/WAI/WCAG22/Understanding/target-size-minimum) 的网页目标和间距基线为 24×24 CSS px，含明确例外；[2.5.5（AAA）](https://www.w3.org/WAI/WCAG22/Understanding/target-size-enhanced) 的增强目标为 44×44 CSS px，亦含例外。
- [Apple HIG Buttons](https://developer.apple.com/design/human-interface-guidelines/buttons) 建议原生按钮命中区 44×44 pt；[Material 3 Density](https://m3.material.io/foundations/layout/grids-spacing/density) 建议原生界面 48×48 dp，[Material Web Density](https://m3.material.io/blog/material-density-web) 提供网页 48px 触屏参考。pt、dp 与 CSS px 属于不同平台的单位；本项目的网页验收统一使用 CSS px，并按具体操作区域测量。
- [Apple HIG Layout](https://developer.apple.com/design/human-interface-guidelines/layout)、[Material Canonical Layouts](https://m3.material.io/foundations/layout/canonical-layouts) 和 [WCAG 回流](https://www.w3.org/WAI/WCAG22/Understanding/reflow) 及 [方向](https://www.w3.org/WAI/WCAG22/Understanding/orientation) 指导实际窗体适配。窗口方向、分屏比例或软键盘占用空间变化时，已填写的表单、已选原件和当前步骤应保留，不强制导航或横向移动。

## 共用导航与页面转换

私人工作空间统一使用 `web/workspace-shell.css` 与 `web/workspace-shell.js`：桌面侧边栏和移动导航采用一致的入口及当前页状态。主工作台、表格导入、资料与迁移及账户设置保留导航联系，公开官网、登录注册和外部交接卡保持独立。页面切换应在窄屏保留任务入口与关键信息，不把首个可用动作推到整屏之后。键盘操作需要可见焦点；关闭对话或结束表单编辑时将焦点还给可继续操作的位置。跨页账户变动须及时隐藏失效的私人内容。参阅 [WCAG 键盘焦点不被遮挡](https://www.w3.org/WAI/WCAG22/Understanding/focus-not-obscured-minimum) 和 [状态消息](https://www.w3.org/WAI/WCAG22/Understanding/status-messages)，避免固定工具条遮住当前输入，将真实等待、错误和处理结果通过适当的程序语义表达。

## 交互动效

动效表现状态的变化，不承担业务判断。表单保存须以服务器成功响应为准；等待动画不能代替真实进度或反馈；链接撤销与交接保存也必须由实际服务状态驱动。

| 常用时长 | 适用动作 |
| --- | --- |
| 120 ms | 按压、图标及按钮状态 |
| 220 ms | 筛选、局部反馈、轻量展开 |
| 340 ms | 视图切换、列表位置变化 |
| 更长的一次性动画 | 官网页首图录展示、物品档案入场 |

上述时长是本产品动作节奏约定，不是规范硬性阈值。参考 [Apple HIG Motion](https://developer.apple.com/design/human-interface-guidelines/motion)、[Material Motion](https://m3.material.io/styles/motion) 和 [Carbon Motion](https://www.carbondesignsystem.com/building-blocks/foundations/motion/overview)，区分短小功能反馈和有实际意义的表达性转场，按运动范围选择速度。基础缓动曲线为 `cubic-bezier(.2,.8,.2,1)`；重要物件和局部状态使用 [Motion 弹簧曲线](https://motion.dev/docs/spring)，保持动作短暂、自然且可中断。优先使用 CSS 过渡和 Web Animations API 的透明度、变换属性。参考 [高性能动效指南](https://web.dev/articles/animations-guide)，避免每帧反复修改尺寸或触发整个页面重新排版。列表调整立即更新实际可点击的位置，物件图录的短暂变化只用于标明项目身份。手势与业务内容不等待全页转场。时长与距离要与真实变化相符；成功、出错、加载、取消等状态均须在动效结束后完整保留。

`public-motion.js` 是公开页的轻量动效辅助；各业务页使用共用的本地动效模块，生成短暂的弹簧曲线及有序延迟并交由浏览器执行；不在动画结束时写回元素的业务状态。连续操作可立即取消旧动画，页面、表单、活动标签和真实进度始终反映当前业务状态。需要避免动画打断文字阅读、无原因的持续运动、遮挡点击区域和重复提交。参考 [WCAG 动效技术 C39](https://www.w3.org/WAI/WCAG22/Techniques/css/C39) 与 [SCR40](https://www.w3.org/WAI/WCAG22/Techniques/client-side-script/SCR40)，尊重系统的 `prefers-reduced-motion`：关闭非必要位移、缩放和入场效果时，页面仍应直接呈现完整信息及操作。运行中的系统偏好变化亦应停止非必要动画。模块随站点分发，不请求 CDN；构建与许可见 [第三方软件与素材](../THIRD_PARTY.md)。

## 文件组织

| 页面 | 界面文件 |
| --- | --- |
| 官网 | `index.html`、`landing.css`、`landing.js` |
| 公开页共用页头 | `public-header.css`、`public-nav.js` |
| 公开样例与使用指南 | `demo.*`、`guide.*`、`public-motion.*` |
| 登录、注册及账户 | `auth.*` |
| 私人物品库与详情 | `app.*`、`collection-model.js`、`record-view.js`、`event-search.*`、`objects.svg`、`receipt-reader.*` |
| 售后资料单 | `case-sheet.*`、`event-search.*` |
| 表格导入 | `import.*`、`import-core.js` |
| 资料与迁移 | `backup.*`、`backup-core.js`、`backup-zip.js` |
| 私人共用导航 | `workspace-shell.*` |
| 公开交接卡 | `pass.*` |
| 页面未找到 | `not-found.html`、`status.css` |

所有浏览器素材与脚本随项目分发。布局应在 320 px 至宽屏桌面均允许完成本页任务，保证键盘焦点清晰、输入和按钮可达、必要信息不截断。用 `scrollbar-gutter: stable` 保留滚动条空间；长对话框保持标题及底部操作可见，正文独立滚动。

图文混排组件的内容边界需要独立核对，不仅检查整页横向滚动。图录、缩略图及图标的尺寸受其真实分配区域约束，标题和内容保持独立且可阅读的空间；控件的文字应完整容纳于视觉边界，不通过裁去内容掩盖布局碰撞。参考 [CSS Grid 布局规范](https://www.w3.org/TR/css-grid-1/)、[CSS Box Sizing](https://www.w3.org/TR/css-sizing-4/)、[CSS Flexbox 布局规范](https://www.w3.org/TR/css-flexbox-1/) 与 [Apple HIG Layout](https://developer.apple.com/design/human-interface-guidelines/layout)。在触屏 320、390、430、768、834 CSS px 等实际尺寸及较宽桌面验证图像、相邻文字、按钮和图标的边界及命中。

## 验收

界面改动同时检查正常、空白、等待、错误、撤销、失效等对应状态。使用临时账户和虚构档案运行 [浏览器验收说明](browser-checks.md) 中的脚本，在 320、390、768、1024、1440 px 观察实际页面；查看动作结束后的稳定画面，补充系统减少动效模式以及键盘操作。与业务接口有关的行为，应同时运行对应自动化测试。不要将已有账户、私人凭证、恢复密钥及会话资料作为公开截图素材。

### 官网档案的连续变化

四个索引让同一件物品在入档、期限、售后和交接之间切换。所选标签、标题、字段和可操作的入口先更新，纸张外形随后才从上一种档案变成下一种；连续切换保留最后一次选择。键盘使用左右方向键、Home 和 End，开启减少动态效果时直接呈现目标页。浏览器使用本地 [Motion 与 d3-interpolate-path](../THIRD_PARTY.md#浏览器动效模块)，不用从外部脚本服务请求动画；没有启用脚本时仍可读到四部分内容。

### 从列表进入档案，再回到原处

从物品卡片、清单或日期清单进入一件物品，返回时定位到原来的条目，键盘也从这里继续。同一件物品有两个截止日时，保留所选的那一行。该位置只在当前标签页内使用；如果条目已移出当前范围，就回到物品库，而不高亮另一件物品。

在手机和窄窗口，官网、示例、指南和工作区均采用普通链接组成的展开式导航。Tab 可顺序浏览并离开；Escape 收起目录并把焦点移回按钮。面板采用短暂的位移动画，启用减少动态效果后立即显示。参考 [W3C 展开式导航示例](https://www.w3.org/WAI/ARIA/apg/patterns/disclosure/examples/disclosure-navigation/) 与 [WCAG 焦点顺序说明](https://www.w3.org/WAI/WCAG22/Understanding/focus-order.html)。

从导入、备份或交接卡打开登录页面时，表单标明完成账户步骤后的去向。交接卡中的物品信息不在这个页面显示，登录本身也不会接收物品。

按钮按下时通过表面阴影和颜色反馈操作，实际边界不缩小。带按钮或表单的预览和弹窗也保持原有尺寸，将缩放留给非交互图形。切换手机与宽屏布局时收起展开的目录，避免回到窄屏时旧菜单再次弹出。

### 建立与编辑物品档案

建档只要求物品名称。按基本信息、购买与期限、更多资料分组，表单保留明确的字段名称，并在填写不合理的截止日时就近提示。手机的常用字段和“更多资料”入口采用宽大的操作区，横屏压缩标题和底栏的多余留白，日期根据可用空间排成一列、两列或三个等宽字段。分组、字段说明与校验参考 [W3C 表单分组](https://www.w3.org/WAI/tutorials/forms/grouping/)、[输入校验](https://www.w3.org/WAI/tutorials/forms/validation/) 及 [Apple HIG 布局](https://developer.apple.com/design/human-interface-guidelines/layout)。网页与触控设备的实测决定字段宽度，这些列数是根据实际字段宽度确定的产品设计决定，而非规范规定的固定列数。

分类和币种既可使用系统选择器，也可用旁边的查找按钮按名称或代码定位。已有分类（包括归档物品使用的分类）可以复用，新分类随物品保存。币种选项与导入、服务端使用同一套数据。查找框按 Enter 先定位到匹配结果，再按 Enter 确认选择，不会提交物品表单。也可以用方向键浏览；Escape 只关闭局部查找。展开资料、新分类及填写数量的反馈采用现有本地 Motion 弹簧曲线，保持触控范围和字段尺寸不变，减少动态效果时直接呈现结果。


## 长期维护记录与跨页面核对

历史行在较窄内容区域把日期、类型及操作置于上方，让标题和说明使用完整阅读栏宽；宽屏保留横向排列以提高阅读密度。类型标签以名称和有限的颜色区分记录类别，不表达警告等级。长说明可从开头展开、末尾收起，关闭后返回对应可见控件。记录编辑表单沿用物品编辑器的输入与操作尺寸，在不同屏幕保持正文滚动与确认区域稳定。制作交接卡与删除使用记录的确认和取消按钮，桌面保持至少44 × 44px，触屏至少48 × 48px，文字较长时按实际内容增长。

切回档案时只更新实际有变化的区块。无明确焦点时，保留当前可见资料行的阅读位置；并列布局的章节高亮以可见内容的明显覆盖范围为依据，仍优先实际聚焦的章节。另一处删除聚焦条目后，将焦点恢复至同一区域的有效控件。售后资料单的材料变化采用明确的核对状态；保留原书写和已选内容，列出受到影响的材料，打印及输出与确认状态一致。动态反馈不改变输入或点击范围。
