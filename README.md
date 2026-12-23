# 小狗磁盘清理 puppy-cleaner

干净的磁盘清理工具：空间分析、垃圾清理、大文件/重复文件查找。
**永远无广告、无捆绑、无弹窗、无遥测。** 只用 Python 标准库，绿色免安装。

## 功能（集合国内外同类软件优点）

- **空间分析**（学 WizTree/WinDirStat/TreeSize）：多线程并行遍历，文件夹和文件按大小排序，
  占比条一眼看出空间被谁吃了；硬链接只算一次不虚报；通配符过滤（如 `*.mp3`）；
  导出 CSV 报告；两次扫描对比看空间变化。
- **分类垃圾清理**（学 BleachBit/Dism++/火绒/CCleaner）：临时文件、缩略图、更新缓存、
  预读取、系统日志、Chrome/Edge/Firefox 缓存、回收站，每类标风险等级和说明，规则透明可见；
  清理前预览清单+确认，删除进回收站可找回；白名单（`~/.puppy-cleaner-whitelist.txt`）永不清理。
- **微信/QQ/钉钉只提示**（补 BleachBit 国内覆盖短板）：显示大小和路径，含用户数据绝不替你删。
- **大文件/重复文件/旧文件**（学腾讯电脑管家/CleanMyMac/WizTree）：按大小找大文件；
  重复文件用 SHA-256 哈希比对内容（比只按名字+大小更准）；长期未用大文件提醒。
- **卸载残留自动化**（v1.1）：自动识别已经删除的软件没删干净的文件夹——
  Program Files/AppData/ProgramData/开始菜单里的空文件夹、无程序残留目录、失效快捷方式，
  按置信度（高/中）分类列出大小和理由；高置信度可一键自动全清（预览确认后进回收站可找回），
  中置信度默认不自动删；注册表卸载项指向不存在路径只提示、绝不删注册表；
  系统厂商目录、用户数据（文档/桌面/微信文件）、白名单一律不碰。
- **已装软件+卸载**（v1.2，学 Geek Uninstaller/CCleaner）：Windows 注册表 /
  Linux dpkg+.desktop / macOS /Applications 列表（版本/大小/发布者）；
  确认后调用系统卸载命令，卸载后自动扫描相关残留并提示；注册表只提示不删。
- **定时自动清理**（v1.2，学 CCleaner）：间隔天数+时刻+类别，只允许低风险
  安全类别（回收站/微信等危险类别自动剔除），进回收站、每次写日志；
  可挂系统计划任务（schtasks/crontab）无人值守，绝不静默删用户文件。
- **大文件搬移**（v1.2，学 360 C盘搬移）：预览确认后移到其他盘，同名自动
  改名不覆盖，可选原位置留快捷方式，搬移有记录可查。
- **treemap 块状图**（v1.2，学 WizTree/WinDirStat）：squarify 布局，
  块越大占得越多，点块看路径。
- **文件名搜索**（v1.2，学 Everything）：子串/通配符、空格=且、!排除、|=或，
  限定目录、排序、CSV 导出；无 NTFS MFT 索引，整盘搜索比 Everything 慢。
- **界面**（v1.2）：深色/浅色一键切换、状态栏醒目提示、按钮分组、主操作高亮。
- **文件管理增强**（v1.3，学 WizTree/TreeSize/ncdu 列表内操作）：大文件/旧文件/搜索
  列表内直接复制、移动、删除到回收站、重命名、复制路径、打开所在位置；
  全部预览确认、同名不覆盖、系统目录与白名单保护（复制只读源文件除外）。
- **清理前后对比报告**（v1.3，学 CCleaner 分析结果保存/TreeSize 报告）：清理后自动
  生成前后对比（每类清理前→后、实际释放、磁盘可用空间变化），可保存 HTML/文本
  报告、一键复制到剪贴板分享；注明进回收站后清空才真正释放，不虚报。
- **密码保护白名单**（v1.3，学火绒密码保护）：可给白名单修改与执行清理加密码锁，
  本地只存 PBKDF2 哈希不存明文；诚实说明只防顺手改动/误删，防不住能读写你
  用户目录的人，不是加密保险箱；开启后定时清理暂停、需手动输密码清理。
- **清理日志笔记**（v1.3）：每次清理/文件操作自动记一条带时间戳日志，也可手动
  记笔记（如「微信文件下月再清」），可一键复制日志。
- **回收站可靠回退**（v1.3 修复 Windows 打包测试失败）：Windows 先走系统回收站，
  不可用（CI/无回收站的盘）自动回退隔离区可找回；可用环境变量
  `PUPPY_CLEANER_TRASH_DIR` 指定隔离区（便携/测试三平台行为一致）。
- **深度分析**（v1.4，学 WinDirStat/TreeSize/FolderSizes/Czkawka/ClearDisk/duf）：
  文件类型与大类（视频/图片/文档…）统计、年龄分布（最近7天→1年以上）、
  扫描 JSON 报告导出；空文件夹/0 字节文件/失效链接/失效快捷方式扫描清理；
  开发产物扫描（node_modules/__pycache__/.venv/target 等，通用名必须有
  package.json/Cargo.toml 等标记文件才判定，裸 build/dist 绝不误报，标风险
  等级与删后恢复方式）+ 全局开发缓存（pip/npm/Cargo/Gradle/VS Code/Xcode 等）；
  重复文件按保留策略清理副本（保留最新/最旧/路径最短，每组至少留一份）；
  开机启动项只读清单（失效项标记，绝不擅自禁用，注册表只读不删）；
  所有磁盘/分区容量总览；文件名正则搜索。
- **隔离区管理**（v1.4，学火绒隔离区/回收站）：隔离时记录原路径清单，
  可列表查看、一键恢复到原位（同名自动改名不覆盖）、按天数永久清理旧项
  真正释放空间（预览+确认+密码闸门）；Windows 系统回收站里的文件仍去
  系统回收站恢复，如实说明。
- **自定义清理规则**（v1.4，学 BleachBit 自定义规则）：在
  `~/.puppy-cleaner-rules.json` 写 `[{"name":"我的缓存","path":"~/某软件/cache","pattern":"*.log"}]`，
  规则透明可审计；指向系统保护目录/家目录/磁盘根的规则一律拒绝，风险统一
  标中默认不勾，清理仍预览确认进回收站。
- **界面**（v1.4）：新增「深度分析」页签（9 页签）、垃圾页一键扫描开发缓存、
  空间页导出 JSON、搜索页正则开关、Ctrl+F 跳搜索、窗口加大；
  后台任务结果改队列回主线程更新（修 tkinter 线程安全隐患）。
- **不加桌面宠物/截图录屏/通用笔记/剪贴板历史/密码箱**：与磁盘清理不契合，
  桌面宠物常驻打扰、其余是独立小软件的活；只映射了契合的部分（文件管理、
  截图式报告、密码锁白名单、清理笔记、报告一键复制）。
- **文件粉碎**（学 BleachBit）：多轮覆写删除（SSD 上效果有限，如实说明）。
- **系统提示**（学 Dism++/360）：WinSxS 不直接删、提示 DISM 命令；休眠文件/虚拟内存提示大小和处理方法，不擅自操作。
- **安全底线**：扫描只看不删；系统关键目录保护名单；清理必须确认；可回收量真实不虚报。

## 用法

图形界面（双击成品或）：
```
python disk_cleaner.py
```
命令行：
```
python disk_cleaner.py scan C:\ --csv report.csv   # 空间分析+导出报告
python disk_cleaner.py scan D:\ --pattern "*.mp4"  # 只看视频文件占用
python disk_cleaner.py junk                        # 扫描垃圾（只看不删）
python disk_cleaner.py clean                       # 预览后确认清理低风险类别
python disk_cleaner.py clean --keys temp,chrome    # 只清指定类别
python disk_cleaner.py large D:\ --min-mb 500      # 找大文件
python disk_cleaner.py dup D:\                     # 找重复文件
python disk_cleaner.py old D:\ --days 365          # 一年没动的大文件
python disk_cleaner.py shred secret.txt            # 粉碎文件
python disk_cleaner.py leftover                    # 扫描卸载残留（只看不删）
python disk_cleaner.py auto-clean                  # 预览确认后一键清高置信度残留
python disk_cleaner.py auto-clean --all            # 连中置信度一起清（慎用）
python disk_cleaner.py apps                        # 已装软件列表
python disk_cleaner.py uninstall <软件名>          # 确认后卸载+残留提示
python disk_cleaner.py schedule                    # 查看定时清理配置
python disk_cleaner.py schedule-set --enable --days 7 --time 03:00 --keys temp,cache
python disk_cleaner.py schedule-run                # 到期执行（供计划任务调用）
python disk_cleaner.py move C:\ --to D:\大文件 --min-mb 500 --shortcut
python disk_cleaner.py search "*.mp4|report !draft" D:\ --csv hits.csv
python disk_cleaner.py scan D:\ --snapshot snap.json   # 保存快照
python disk_cleaner.py scan D:\ --compare snap.json    # 对比空间变化
python disk_cleaner.py analyze D:\                     # 类型/大类/年龄分布
python disk_cleaner.py scan D:\ --json report.json     # JSON 报告导出
python disk_cleaner.py dev D:\code                      # 项目开发产物扫描
python disk_cleaner.py dev --clean                     # 全局开发缓存清理(预览确认)
python disk_cleaner.py clutter D:\ --clean             # 空文件夹/0字节/失效链接
python disk_cleaner.py dup D:\ --keep newest --clean   # 重复副本清理(保留最新)
python disk_cleaner.py quarantine list                 # 隔离区列表
python disk_cleaner.py quarantine restore              # 恢复到原路径
python disk_cleaner.py quarantine purge --days 30      # 永久清隔离区旧项
python disk_cleaner.py startup                         # 启动项清单(只读)
python disk_cleaner.py disks                           # 磁盘容量总览
python disk_cleaner.py rules --clean                   # 自定义规则清理
python disk_cleaner.py search "report-\d+" D:\ --regex # 正则搜索
```

## 说明

- Windows 为主，Linux/macOS 也能跑（路径规则按系统切换）。
- 扫描速度：Python 做不到 WizTree 的 NTFS MFT 直读，用多线程遍历尽量快，大盘首次扫描需要等一会儿。
- 打包：`python build.py`（PyInstaller），或 GitHub Actions 三平台自动打包。

## 路线图

注册表清理（谨慎评估，默认只提示不删）、NTFS MFT 直读加速（需管理员权限，
Python 实现难度高）、Android 版（后续）。

## v1.5
```
python disk_cleaner.py find D:\\ --min-mb 500 --older-days 365 --ext mp4,mkv
```
组合条件只读查找。

## 深度洞察（2026-12-23 小优化，不升版，调研见 RESEARCH.md）
```
python disk_cleaner.py insights D:\ --growth-mb-day 100 --target-gb 20
python disk_cleaner.py insights ~/Downloads --clean-installers  # 预览确认进回收站
```
重复文件夹（整棵目录内容完全一致才报、保留一份、嵌套只报最外层）、
旧安装包/镜像/未完成下载残留（默认 90 天+10MB，压缩包需 --archives）、
逻辑大小 vs 实际占用+硬链接组（删一份硬链接释放 0 不虚报；Windows 读不到
实际占用时如实标注）、回收计划（按可回收量/风险排序）与涨满预测。
全部先只读预览，清理仍确认后进回收站/隔离区可找回。
