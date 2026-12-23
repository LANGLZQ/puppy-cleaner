# 更新日志
## 未发布小优化（2026-12-23，不升版，仍 v1.5.1）
- 再修 Windows 打包测试失败（dev-pip 大小串真实缓存）：LOCALAPPDATA/APPDATA 统一走隔离 helper，环境变量指向 home 之外（假 HOME/便携模式）时一律按 home 推导，开发缓存/垃圾定义/残留根目录三处全覆盖；测试模拟 Windows+真实 AppData 诱饵验证不串不删，环境变量用完恢复不泄漏。
广搜竞品（WizTree/WinDirStat/TreeSize/SpaceSniffer/Everything/Czkawka/dupeGuru/
BleachBit/Geek/Revo/CleanMyMac/DaisyDisk/腾讯柠檬/Pearcleaner/Mole/QDirStat/
ncdu/gdu/dust 及 GitHub 的 DiskPilot/Legroom/FreeMyDisk/MacOSCleaner，详见
RESEARCH.md）后补真缺口，独立新模块 diskcore/insights.py：
- 重复文件夹（学 dupeGuru Folders+参考目录保护）：结构指纹分组后内容哈希
  验证，整棵一致才报，嵌套只报最外层防重复计数，保留路径最短/参考目录一份
- 旧安装包/镜像/未完成下载残留（学 MacOSCleaner 遗忘安装包）：默认 90 天
  +10MB，.crdownload/.part 7 天高置信度，压缩包默认不报需 --archives；
  CLI insights --clean-installers 预览确认+密码闸门进回收站/隔离区
- 实际占用口径（学 TreeSize/DiskPilot/gdu）：逻辑 vs allocated、硬链接组
  明说删一份释放 0 不虚报，Windows 无 st_blocks 如实标注未知
- 回收计划与涨满预测（学 TreeSize 增长追踪/FreeMyDisk Dashboard）：按
  可回收量/风险排序累计到目标，快照回归算增速、估几天到 90% 警戒线
- CLI 输出统一 UTF-8（Windows GBK 控制台不崩）；测试 57 个全过（新增 8 个），
  临时目录真跑 insights 预览/取消/确认清理进隔离区演示
## v1.5.1（2026-12-23）
- 修 Windows 打包测试失败：文件操作计划不再遍历系统保护目录算大小（System32 体积大/无权限会卡死报错，拦截逻辑不变）；开发缓存扫描在假 HOME/便携模式下不再误用真实 LOCALAPPDATA/APPDATA（指向 home 外时按 home 推导），pip 缓存同时认 AppData 与 ~/.cache 两种位置。
- 版本一致性：pyproject 由滞后的 1.4.0 同步到与程序一致。

## v1.5.0（2026-12-23）
- 组合条件查找（学 WinDirStat 2.x 按名/大小/类型搜索、Czkawka 过滤）：`find 目录 --min-mb/--max-mb/--older-days/--newer-days/--ext/--name` 同时满足才列，只读不删，跳符号链接目录防环。调研 WizTree 4.35、WinDirStat 2.9.3/2.10beta、BleachBit 6.0.6、Czkawka 三阶段去重/相似图片、SpaceSniffer 实时treemap、QDirStat/ncdu。

## v1.4.0（2026-12-22）
广搜同类后补真缺口（学 WinDirStat/TreeSize/FolderSizes 的类型与年龄统计、
Czkawka 的空文件/失效链接与重复保留策略、ClearDisk/diskreap/Sweep 的开发
缓存与项目产物、BleachBit 的自定义规则、CCleaner/火绒的启动项清单与隔离区、
duf 的磁盘总览；绝不学 360 广告弹窗捆绑）：
- 深度分析：文件类型/大类统计、年龄分布、扫描 JSON 导出、正则搜索；
  空文件夹（整棵子树无文件只报最外层）/0 字节/失效链接/失效快捷方式
- 开发产物与缓存：node_modules/__pycache__/.venv/target/dist 等 20 类，
  通用名必须有同级项目标记文件才判定（裸 build/target 不误报），标风险
  等级、判定依据、删后恢复方式；全局 pip/npm/pnpm/Cargo/Go/Gradle/Maven/
  NuGet/uv/Composer/VS Code/Xcode/Homebrew 缓存，中风险默认不勾
- 隔离区管理：隔离时写清单记录原路径，列表/一键恢复到原位（同名改名
  不覆盖）/按天数永久清理旧项（预览+确认+密码闸门）；修失效链接移入
  隔离区后 exists() 误判失败的 bug（改 lexists）
- 重复文件保留策略（最新/最旧/路径最短，每组至少留一份）+ CLI/GUI 清理
  副本；dup 新增 --min-kb
- 启动项只读清单（Windows 注册表 Run 只读、Linux autostart、macOS
  LaunchAgents，失效标记，绝不禁用/删注册表）；磁盘/分区容量总览
  （过滤运行时挂载）；自定义清理规则 JSON（保护目录/家目录/根目录拒绝）
- 垃圾类别新增崩溃转储、着色器缓存、Brave 缓存；残留保护名单补
  autostart/systemd 等 XDG 标准目录防误报
- 界面：新增「深度分析」页签（共 9 个）、垃圾页扫描开发缓存、导出 JSON、
  正则开关、Ctrl+F 跳搜索、窗口 1100×720；后台任务改队列回主线程
  （tkinter 非线程安全，原 root.after 跨线程调用有隐患）
- 测试 46 个全过（新增 11 个）；临时目录+假 HOME 自我使用全流程
  （analyze/dev/clutter/dup/rules/quarantine 恢复与 purge/startup/disks），
  GUI Xvfb 真 mainloop 驱动逐个点深度分析按钮验证（未真机）

## v1.3.0（2026-12-22）
评估推荐小软件（截图录屏/文件管理器/笔记/剪贴板历史/密码箱/桌面宠物）后，
只把真正契合磁盘清理的部分映射进来，不硬塞（学 WizTree/TreeSize/ncdu 的
列表内文件操作、CCleaner 的分析报告保存、火绒的密码保护、BleachBit 的
白名单与预览确认；绝不学 360 广告弹窗全家桶）：
- 文件管理增强：大文件/旧文件/搜索列表内复制、移动、删除到回收站、重命名、
  复制路径、打开所在位置；预览确认、同名自动改名不覆盖、系统目录与白名单
  保护；CLI 新增 file-op
- 清理前后对比报告：清理后自动对比每类清理前→后、实际释放项数/大小、磁盘
  可用空间变化；保存 HTML/文本报告（clean --report）、一键复制到剪贴板；
  注明进回收站清空后才真正释放
- 密码保护（密码箱式）：设置后修改白名单、执行清理/残留清理/删除移动文件
  需验证；本地 PBKDF2-HMAC-SHA256 盐+哈希存储不存明文，诚实说明只防顺手
  改动、防不住能读写用户目录的人；开启后定时清理暂停防绕过；CLI 新增 lock
- 白名单管理界面+CLI（whitelist list/add/remove）；清理日志笔记（自动记录
  每次清理/文件操作 + 手动笔记 + 一键复制日志）；GUI 新增「保护与日志」页签
- 修复 Windows 打包测试失败（Actions run 51027064558 两条 recovered 为空）：
  根因是 Windows 删除只走系统回收站、从不进隔离区，测试按隔离区路径找
  必然为空，且回收站不可用时直接失败。修法：回收站失败/不可用自动回退
  隔离区可找回（校验返回码/中止标志/源文件消失，加静默无错误弹窗标志）；
  新增 PUPPY_CLEANER_TRASH_DIR 指定隔离区，测试显式指向临时隔离区验证
  真实可找回，并新增模拟 Windows 回收站不可用的回退测试；_home 优先
  HOME 环境变量保证三平台测试隔离一致
- 不加：桌面宠物（常驻打扰、与清理无关）、截图录屏、通用笔记、剪贴板历史、
  通用密码箱（独立小软件的活，只映射契合部分）
- 测试 35 个全过（新增 9 个）；临时目录+假 HOME 自我使用全流程，GUI Xvfb
  离屏截图验证（未真机）

## v1.2.0（2026-12-22）
把同类软件能加的功能都加上 + 界面优化（学 WizTree/Geek Uninstaller/
Everything/CCleaner/Dism++/火绒/BleachBit，只学功能不学广告捆绑）：
- 已装软件列表+卸载入口：Windows 注册表 Uninstall / Linux dpkg+.desktop /
  macOS /Applications；确认后调用系统卸载命令，卸载后自动扫描相关残留提示；
  注册表只提示不删
- 定时自动清理：间隔天数+时刻+类别配置、到期检查、只清低风险安全类别
  （危险类别自动剔除）、进回收站/隔离区、每次写日志；给出 schtasks/crontab
  挂载命令；绝不静默删用户文件
- 大文件搬移：扫描→选目标目录→预览确认→移动，同名自动改名不覆盖，
  可选原位置留快捷方式/说明，搬移记录 jsonl
- treemap 块状图：squarify 算法自实现，GUI Canvas 绘制、点块看路径
- 文件名搜索：子串/通配符、空格=且、!排除、|=或（Everything 式语法），
  限定目录、大小/名字/时间排序、CSV 导出；无 MFT 索引如实说明
- 扫描快照对比（--snapshot/--compare）；GUI 新增过滤、CSV 导出、旧文件、
  粉碎入口
- 界面优化：深色/浅色一键切换、顶部栏+醒目状态栏、按钮分组、主操作高亮、
  字号间距统一、7 个页签布局清楚
- 优化修复：扫描多线程加锁、重复文件抽样哈希加速、Firefox 缓存只清 cache2
  不碰配置、缩略图只清 thumbcache/iconcache、临时文件只清超过 24 小时的、
  XDG 标准目录不再误报残留、定时下次时间与到期一致、报错信息更清楚
- 测试 26 个全过；临时目录完整自我使用一遍（扫描→搜索→预览清理→残留→
  已装列表→搬移→定时→粉碎），GUI 用 Xvfb 离屏截图验证

## v1.1.0（2026-12-22）
卸载残留自动化：自动识别已删除软件没删干净的文件夹并清理。
- 扫描 Program Files/(x86)、AppData Local/Roaming、ProgramData、开始菜单
  （Linux/macOS 对应 ~/.config、~/.local/share、~/Library 等）
- 识别：空文件夹、安装目录已无程序且不在已安装名单的残留目录、失效快捷方式
  （.lnk/.desktop 目标不存在）；每项给置信度（高/中）、大小和理由
- 自动模式：高置信度一键全清（预览+确认，进回收站/隔离区可找回）；
  中置信度默认不自动删；绝不静默删除
- 注册表卸载项指向不存在路径只提示，不删注册表
- 系统厂商目录、用户数据目录、白名单保护；GUI 新增「卸载残留」页签；
  CLI 新增 leftover / auto-clean 命令
- 测试 12 个全过（新增残留识别、自动清理、保护名单 3 个）

## v1.0.0（2026-12-22）
首个版本。集合 WizTree/BleachBit/Dism++/CCleaner/TreeSize/WinDirStat/CleanMyMac/
火绒/腾讯电脑管家/360 的优点（只学功能，不学广告捆绑）：
- 空间分析：多线程遍历、大小排序、占比条、硬链接去重、通配符过滤、CSV 导出、扫描对比
- 分类垃圾清理：系统/浏览器缓存等 12 类（Windows），风险等级+说明，预览确认，进回收站
- 微信/QQ/钉钉文件只提示不清理；白名单永不清理；系统关键目录保护
- 大文件、重复文件（SHA-256 哈希）、长期未用文件查找
- 文件粉碎、WinSxS/休眠/虚拟内存系统提示
- tkinter 图形界面 + 命令行；纯标准库；三平台打包
