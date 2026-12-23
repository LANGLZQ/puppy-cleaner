# 竞品调研记录（只学思路，代码自写；无广告/捆绑/会员坑）

## 2026-12-23 本轮（助手四，v1.5.1 之后的小优化，不升版）

先读 README/CHANGELOG 确认已有：空间分析/treemap、分类垃圾、卸载残留（置信度）、
已装软件+卸载、定时清理、大文件搬移、文件名/正则/组合查找、重复文件（哈希+
保留策略）、开发产物/缓存、空文件/失效链接、隔离区恢复、启动项只读、磁盘总览、
自定义规则、白名单+密码锁、清理前后报告。本轮不重复这些。

### 搜了谁（网络热门 + GitHub，多轮 browser.search）

- 空间分析类：WizTree（NTFS MFT 直读、treemap、Top 大文件、CSV）、WinDirStat
  （开源、扩展名统计）、TreeSize Free/Personal/Professional（文件夹排行、
  Size vs Allocated 实际占用、硬链接/ADS、快照对比与增长追踪、重复搜索）、
  SpaceSniffer（磁贴钻取+筛选）、DaisyDisk（旭日图+收集栏二次确认）、
  Everything（size:>1gb 式搜索）、QDirStat（树+treemap、按类型/年龄/软件包视图、
  自定义清理动作、移回收站）、ncdu（只读模式、导出后异地浏览）、gdu
  （并行扫描、--no-delete、--exclusive-size 只算删了真能释放的字节、JSON 导出）、
  dust（只读树状条）、Baobab/Filelight/Duc/dua 等。
- 重复/整理类：Czkawka/Krokiet（GitHub qarmin/czkawka：重复三阶段
  大小→预哈希→全哈希、相似图片/视频/音乐、空文件夹/空文件、失效链接、
  坏扩展名/坏文件名、参考文件夹永不删、CLI JSON）、dupeGuru
  （Standard 含 Folders 整文件夹重复、文件名模糊匹配、参考文件夹保护、
  每组保留一个 reference 不可勾删、移回收站/移动/换链接）。
- 清理/卸载类：BleachBit（200+ 应用、删前强制预览逐项列路径、白名单、
  自定义规则）、CCleaner、Dism++、火绒、腾讯电脑管家/腾讯柠檬清理
  （国内应用缓存、微信/QQ、大文件/重复/卸载）、CleanMyMac（分类引导、
  大文件、卸载、照片）、Geek Uninstaller（卸载后自动扫注册表+文件残留列出确认）、
  Revo Uninstaller（安装监视快照对比找全部残留）、Bulk Crap Uninstaller、
  Pearcleaner/AppCleaner（Mac 干净卸载）、Mole（CLI 清理+白名单、无后台）。
- GitHub 新项目：DiskPilot（mhkasif/DiskPilot：allocated blocks 真实占用、
  硬链接只算一次、重复 Smart Select 保留最新/最旧/最浅、开发垃圾、Forgotten
  Files、增长追踪）、Legroom（rafabittt/legroom：全进废纸篓永不永久删、每项
  说明路径/实际占用/逻辑大小/日期/是否安全、无遥测）、FreeMyDisk
  （fzihak/FreeMyDisk：删前 crash-safe journal、24 小时内改动不碰、每项标
  所属应用/风险/为何清不了、硬链接算 0 可释放、永不删光所有副本、Dashboard
  健康总览）、MacOSCleaner（AlexTkDev/MacOSCleaner：遗忘安装包
  .dmg/.pkg/.iso/.zip 不挂载识别、APFS allocated 大小、硬链接去重、
  跳过 iCloud 占位文件不触发下载、残留多信号证据+词边界防误报）。

### 抽出的优点与本轮落地（挑已有功能没有的真缺口）

1. dupeGuru 的 Folders 模式 + 参考文件夹保护 → **重复文件夹识别**：
   整个目录树结构+内容哈希完全一致才报组，保留路径最短（或参考目录内）一份，
   其余为可回收候选；嵌套重复只报最外层，避免重复计数。只预览不自动删。
2. MacOSCleaner/CleanMyMac 的遗忘安装包 → **旧安装包/镜像/未完成下载残留**：
   .exe/.msi/.dmg/.pkg/.iso/.deb/.rpm/.apk 等放久了（默认 90 天）列出，
   下载/桌面目录置信度更高；.crdownload/.part 未完成下载残留单独标。
   清理走既有预览确认+回收站/隔离区+白名单+密码闸门。
3. TreeSize/DiskPilot/gdu 的实际占用口径 → **逻辑大小 vs 实际占用 + 硬链接组**：
   st_blocks 算 allocated，指出稀疏/压缩省了多少、小文件簇浪费多少；
   硬链接组明说删一份释放 0，避免虚报可回收量（Windows 无 st_blocks 时如实
   标注未知，不编数）。
4. TreeSize 增长追踪/SpaceObServer 历史 + FreeMyDisk Dashboard →
   **回收计划与涨满预测**：把候选按「可回收量÷风险权重」排序、累计到目标
   可用空间；按每日增长估算几天后到 90% 警戒线（可由两次快照算增速），
   只给建议顺序，不静默执行。

### 明确不学

360 式广告/弹窗/捆绑/会员坑；CleanMyMac 式订阅与默认永久删；注册表清理
（继续只提示不删）；相似图片感知哈希（本轮不做，留作后续）；NTFS MFT 直读
（Python 难度与权限问题，README 已如实说明）。
