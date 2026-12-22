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
```

## 说明

- Windows 为主，Linux/macOS 也能跑（路径规则按系统切换）。
- 扫描速度：Python 做不到 WizTree 的 NTFS MFT 直读，用多线程遍历尽量快，大盘首次扫描需要等一会儿。
- 打包：`python build.py`（PyInstaller），或 GitHub Actions 三平台自动打包。

## 路线图

定时自动清理、C盘大文件一键搬移、treemap 块状图、注册表清理（谨慎评估）。
