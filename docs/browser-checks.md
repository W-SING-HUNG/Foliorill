# 浏览器验收

跨设备工具测试（`browser_device_utilities.py`）也会核对本地日期的切换、历史日历订阅更新、序列号查找和售后资料单。物品编辑检查（`browser_item_editor.py`）覆盖真实分类查找、新建与复用、完整币种、日期提示、表单几何和保存后的值。只检查某一流程时，可单独运行 `browser_deadline_rollover.py`、`browser_serial_lookup.py` 或 `browser_item_editor.py`。

历史记录和售后资料单另有 `browser_record_freshness.py`、`browser_service_refresh.py`、`browser_review_guards.py` 与 `browser_event_history_layout.py`。通过两个真实账户会话核对另一个页面的更正、归档、交接卡、凭证移除、迟到读取和未保存表单；检查历史阅读位置、实际选择、旧资料不被输出，以及交接或删除需要再次核对最新值的行为。长记录布局同时核对文字大小、控件尺寸、颜色对比、键盘与减少动效状态。

关联专项（`browser_relationships.py`）在五种屏宽、两种语言、正常和 200% 字号下真实选择及取消关联、核对同名异字节 PDF 与图片、精确跳转和返回、另一会话的关联冲突和删除影响、500 条关联记录的检索与分页、独立售后选择，以及 ZIP 内容、复制和打印前的同一投影。测试只使用合成资料。

后续行动专项（`browser_actions.py`）使用实际服务验证同一物品多个明确行动、独立日期窗口、到期与逾期状态、源记录和完成记录的精确往返、修改与取消、原子完成及重新开启。覆盖正常和放大字号的中英五宽、真实容量和分页、同名原件字节、旧能力无入口、另一会话的变化与成功写入后丢回应。无行动时核对原有工作台首卡位置，坏图和不可信回执保留待核对的当前资料。

售后编辑器的独立加载用例（`browser_service_assets.py`）在三个屏宽下实际进入物品库：查看和打开物品不请求售后编辑器的脚本与样式；进入售后时测试资源加载失败、在原页面重试、表单编辑和离开后迟到的加载。两种浏览器均运行此用例。

这套测试从官网创建一个临时账户，操作实际页面与本地数据库。测试只监听本机随机端口；结束时清理临时数据库，不读取已有账户或文件。

序列号查找用例还会用两件同款、同尾号的合成样本完成从查找、核对购买资料、选择凭证到下载售后资料包的操作，通过逐字节比较检查原件，并核对未选文件和私人记录没有被打包。

凭证用例 `browser_receipt_session.py` 还会核对两份同名、同大小的 PDF：下载原件不会勾选它，最终的售后资料包只含选中的文件；离开资料单或切换账户后，不会启动旧文件的下载。

官网与物品库的导航验证覆盖返回列表时的条目位置、键盘焦点、触屏旋转后的位置以及小屏菜单。离线档案检查覆盖长编号与文件名在窄屏、平板、电脑和打印视图中的可读性。表格检查涵盖跨页定位、币种识别，以及同款设备在真实导出、导入后的序列号与归档状态。

先按 README 安装项目依赖。再在同一 Python 环境内安装可选测试工具：

```bash
python -m pip install -r requirements-browser.txt
python -m playwright install chromium
python tests/browser_workspace.py
python tests/browser_public.py
python tests/browser_service_kit.py
python tests/browser_service_privacy.py
python tests/browser_recovery_privacy.py
python tests/browser_session_privacy.py
python tests/browser_receipt_session.py
python tests/browser_receipt_intake.py
python tests/browser_folio_stages.py
python tests/browser_inventory_lifecycle.py
python tests/browser_serial_lookup.py
python tests/browser_import_lifecycle.py
python tests/browser_import_receipts.py
python tests/browser_creation_recovery.py
python tests/browser_share_recovery.py
python tests/browser_download_progress.py
python tests/browser_workbench.py
python tests/browser_transfer_polish.py
python tests/browser_email_recovery.py
python tests/browser_backup.py
python tests/browser_backup_privacy.py
python tests/browser_public_devices.py
python tests/browser_public_alignment.py
python tests/browser_demo_layout.py
python tests/browser_component_bounds.py
python tests/browser_motion_runtime.py
python tests/browser_motion_journey.py
python tests/browser_public_motion.py
python tests/browser_receipt_motion.py
python tests/browser_device_journey.py
python tests/browser_device_utilities.py
python tests/browser_tablet.py
python tests/browser_relationships.py
python tests/browser_actions.py
python tests/browser_service_assets.py
```

在 Linux 上，如提示缺少浏览器系统库，请参考 [Playwright 安装说明](https://playwright.dev/python/docs/browsers#install-system-dependencies)。已有兼容 Chromium 的环境可设置 `CHROMIUM_EXECUTABLE` 指向其可执行文件。浏览器与 Playwright 不属于网站的运行依赖。

工作台脚本检查：注册、会话、物品及使用记录、上传与导出原件、独立匿名窗口查看交接卡、撤销、搜索、日历、五种屏宽、键盘关闭、未保存编辑保护、两个页面修改同一档案时的差异核对以及删除。所有名称、价格、凭证都由测试生成。公开页面脚本检查官网及其阶段切换、真实示例的交接字段选择和维修条目、ZIP 下载内容、使用指南搜索与展开、五种屏宽的元素边界以及减少动效模式。通过后逐项打印结果；任何一步失败即以非零状态退出。

如需保存测试截图，可设置 `FOLIORILL_TEST_ARTIFACTS` 为输出目录，脚本将保存官网、登录、注册、空/有记录的物品库、日历、交接和桌面及手机尺寸下的物品详情；不会保存显示恢复密钥的页面。这是自动化复核，不代替在实际手机浏览器和辅助设备上体验。

售后资料单脚本从物品档案进入，核对预览、所选资料与附件输出。恢复密钥脚本检查多标签页退出、切换账户和换新密钥后，其他页面及时隐藏旧密钥；临时账户及密钥不写入截图。

多标签隐私脚本检查另一个标签页退出或切换账户时，旧工作台与清单导入中的私有内容及时关闭。物品库与导入生命周期脚本验证搜索、分类、多种屏宽、归档与恢复、原件与历史保留、旧新版表格导入以及到期提醒。导入回执脚本在真实写入后分别中断、截短或延迟回复，检查原批次确认、第二批续传以及明确拒绝后可修订的操作。

工作台共用导航与焦点脚本检查私人页面切换、列表首屏、共享物品过渡、移动端、键盘及归档版本冲突。导入与交接流程核对字段折叠、登录后的正确回跳、交接保存及过期状态。邮件找回脚本使用本机测试邮件服务，检查验证码、重设通知和旧设备失效；不向外部邮箱发信。个人备份流程检查 ZIP 读取、恢复确认、CLI 格式兼容、暂停续传及账户隔离，并验证旧会话的下载及预览在跨页退出时失效。 V3 专项使用浏览器与 CLI 两种方向的归档和恢复，使客户端在服务端真实写入父档案、原件和历史记录成功后丢失对应确认回复，核对相同值的独立编号、文件原字节及确切关系；保留旧归档、四字段回执、暂停及隐私的原测试路径。 V4 专项还覆盖全部行动状态、源记录和结果记录的确切归档标识，以及实际行动写成功后丢失回应的原编号与首次父档案版本。浏览器和命令行的旧格式路径、拒绝不支持目标的行为继续单独核对。

## 电脑、手机和平板专项

设备流程使用 Chromium 桌面鼠标键盘和移动触控上下文。平板切换横竖屏及分屏宽度时不刷新现有页面，检查已填写资料、选中的 JPG 原件、预览、复制与 ZIP 内容在同一会话中保持一致；移动端还检查表单与短高视窗、导航、文件选择及完整备份恢复；实际聚焦密码输入后旋转并缩短视窗，验证仍可见，并模拟较慢的备份读取，确认手机可看见进度且暂停真正生效。可设置 `FOLIORILL_TEST_ARTIFACTS` 保存虚构资料的界面截图。文件选择由浏览器测试工具提供样例文件，不能代替真实系统文件选择器或软键盘验收。体验样例的组件布局专项核对图录、名称、元数据、重置按钮和下载控件的真实矩形及相邻元素，避免根布局正常但内容彼此碰撞。工作台部件专项覆盖卡片、清单、详情、长名称与型号、不同输入方式及悬停，测量图形真正的绘制范围、标签、邻近图文区域及控件内容。

WebKit 引擎专项（使用官方 Playwright 浏览器，不是物理 iPad/Safari）：

```bash
python -m playwright install webkit
FOLIORILL_BROWSER_ENGINE=webkit python tests/browser_folio_stages.py
FOLIORILL_BROWSER_ENGINE=webkit python tests/browser_receipt_intake.py
FOLIORILL_BROWSER_ENGINE=webkit python tests/browser_receipt_session.py
FOLIORILL_BROWSER_ENGINE=webkit python tests/browser_tablet.py
FOLIORILL_BROWSER_ENGINE=webkit python tests/browser_device_utilities.py
FOLIORILL_BROWSER_ENGINE=webkit python tests/browser_backup.py
FOLIORILL_BROWSER_ENGINE=webkit python tests/browser_backup_privacy.py
FOLIORILL_BROWSER_ENGINE=webkit python tests/browser_import_receipts.py
FOLIORILL_BROWSER_ENGINE=webkit python tests/browser_creation_recovery.py
FOLIORILL_BROWSER_ENGINE=webkit python tests/browser_share_recovery.py
FOLIORILL_BROWSER_ENGINE=webkit python tests/browser_download_progress.py
FOLIORILL_BROWSER_ENGINE=webkit python tests/browser_public_devices.py
FOLIORILL_BROWSER_ENGINE=webkit python tests/browser_public_alignment.py
FOLIORILL_BROWSER_ENGINE=webkit python tests/browser_demo_layout.py
FOLIORILL_BROWSER_ENGINE=webkit python tests/browser_component_bounds.py
FOLIORILL_BROWSER_ENGINE=webkit python tests/browser_motion_runtime.py
FOLIORILL_BROWSER_ENGINE=webkit python tests/browser_motion_journey.py
FOLIORILL_BROWSER_ENGINE=webkit python tests/browser_public_motion.py
FOLIORILL_BROWSER_ENGINE=webkit python tests/browser_receipt_motion.py
FOLIORILL_BROWSER_ENGINE=webkit python tests/browser_relationships.py
FOLIORILL_BROWSER_ENGINE=webkit python tests/browser_actions.py
FOLIORILL_BROWSER_ENGINE=webkit python tests/browser_service_assets.py
```

在 Windows PowerShell 中可设置 `$env:FOLIORILL_BROWSER_ENGINE="webkit"` 后运行对应脚本。真实手机、电脑和实体平板的设备及系统输入行为仍应在实际目标设备上核对。

## 动效与本地资源

动效模块测试验证弹簧曲线、多个元素有序过渡、快速重复操作取消旧动画、偏好改变或离开页面时清除动画，并检查正常及缺失本地模块时的回退行为。页面流程另在电脑、手机与平板的实际浏览器上下文中快速操作样例、填写和输出资料单 ZIP，检查档案搜索、详情、表单焦点与减少动效；通过拦截非同源请求验证没有外部动效脚本请求。帧间隔记录反映本次运行浏览器的回调节奏，并非物理设备屏幕刷新率保证。

四阶段档案示例检查键盘、触摸和减少动态效果；凭证收集检查多选、在途结果及重试；跨页账户检查原生广播、存储回退以及同一浏览器内各页可用能力不同时的退出清理。Chromium 和 WebKit 的窗口、触摸和媒体设置用于复现不同布局；这些结果不替代物理手机、平板和桌面系统的兼容性实测。
