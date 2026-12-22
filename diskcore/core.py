"""小狗磁盘清理核心：空间分析、垃圾扫描、清理、大文件/重复文件。

安全底线：扫描只看不删；清理必须显式确认；系统关键目录保护；
用户数据（微信/QQ 等）只提示不替用户决定；删除默认进回收站（或隔离区）。
学 WizTree（多线程遍历、视图、CSV 导出、硬链接去重）、BleachBit（透明规则、
隐私清理、文件粉碎）、Dism++（分类+风险等级、WinSxS 走 DISM）、
CCleaner（白名单、预览）、TreeSize（钻取、报告对比）、火绒（保守分类勾选）。
"""
from __future__ import annotations

import csv
import fnmatch
import hashlib
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

VERSION = "1.1.0"
APP_NAME = "小狗磁盘清理"
EN_NAME = "puppy-cleaner"


def human(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(n) < 1024 or unit == "TB":
            return f"{n:.1f} {unit}" if unit != "B" else f"{int(n)} B"
        n /= 1024
    return f"{n:.1f} TB"


# ---------- 保护名单 ----------
def protected_roots() -> list[Path]:
    roots = []
    if platform.system() == "Windows":
        windir = Path(os.environ.get("SystemRoot", r"C:\Windows"))
        roots += [windir / "System32", windir / "SysWOW64", windir / "WinSxS",
                  Path(r"C:\Program Files"), Path(r"C:\Program Files (x86)")]
    else:
        roots += [Path("/usr"), Path("/bin"), Path("/sbin"), Path("/etc"),
                  Path("/boot"), Path("/System"), Path("/Library")]
    return roots


def is_protected(path: Path) -> bool:
    try:
        p = path.resolve()
    except OSError:
        p = path.absolute()
    for r in protected_roots():
        try:
            if p == r.resolve() or r.resolve() in p.parents:
                return True
        except OSError:
            continue
    return False


# ---------- 空间分析（学 WizTree：并行遍历、硬链接只算一次） ----------
@dataclass
class Entry:
    path: Path
    size: int
    is_dir: bool
    files: int = 0


@dataclass
class ScanResult:
    root: Path
    total: int
    dirs: list[Entry] = field(default_factory=list)
    files: list[Entry] = field(default_factory=list)
    elapsed: float = 0.0
    errors: int = 0


def scan(root: str | Path, workers: int | None = None,
         pattern: str | None = None) -> ScanResult:
    """并行遍历目录，统计每个子目录和文件的大小。pattern 如 *.mp3 只统计匹配文件。"""
    root = Path(root).expanduser()
    t0 = time.time()
    seen_inodes: set[tuple[int, int]] = set()
    dir_sizes: dict[Path, list[int]] = {}
    file_entries: list[Entry] = []
    errors = 0

    def walk(start: Path):
        nonlocal errors
        stack = [start]
        while stack:
            d = stack.pop()
            try:
                with os.scandir(d) as it:
                    for e in it:
                        try:
                            if e.is_dir(follow_symlinks=False):
                                stack.append(Path(e.path))
                            elif e.is_file(follow_symlinks=False):
                                st = e.stat(follow_symlinks=False)
                                key = (st.st_dev, st.st_ino)
                                if st.st_nlink > 1 and key in seen_inodes:
                                    continue  # 硬链接只算一次
                                seen_inodes.add(key)
                                if pattern and not fnmatch.fnmatch(e.name.lower(), pattern.lower()):
                                    continue
                                p = Path(e.path)
                                file_entries.append(Entry(p, st.st_size, False, 1))
                                parent = p.parent
                                while True:
                                    agg = dir_sizes.setdefault(parent, [0, 0])
                                    agg[0] += st.st_size
                                    agg[1] += 1
                                    if parent == root or parent.parent == parent:
                                        break
                                    parent = parent.parent
                        except OSError:
                            errors += 1
            except OSError:
                errors += 1

    # 顶层子目录并行
    try:
        tops = [Path(e.path) for e in os.scandir(root)
                if e.is_dir(follow_symlinks=False)]
        top_files_root = True
    except OSError:
        tops, top_files_root = [], False
    if tops and (workers or 0) != 1:
        with ThreadPoolExecutor(max_workers=workers or min(8, (os.cpu_count() or 4) * 2)) as ex:
            list(ex.map(walk, tops))
        # 根目录直属文件
        try:
            for e in os.scandir(root):
                if e.is_file(follow_symlinks=False):
                    st = e.stat(follow_symlinks=False)
                    if pattern and not fnmatch.fnmatch(e.name.lower(), pattern.lower()):
                        continue
                    p = Path(e.path)
                    file_entries.append(Entry(p, st.st_size, False, 1))
                    agg = dir_sizes.setdefault(root, [0, 0])
                    agg[0] += st.st_size; agg[1] += 1
        except OSError:
            errors += 1
    else:
        walk(root)

    dirs = [Entry(p, v[0], True, v[1]) for p, v in dir_sizes.items() if p != root]
    dirs.sort(key=lambda x: -x.size)
    file_entries.sort(key=lambda x: -x.size)
    total = dir_sizes.get(root, [sum(f.size for f in file_entries), 0])[0]
    return ScanResult(root, total, dirs, file_entries, time.time() - t0, errors)


def export_csv(result: ScanResult, out: str | Path, top: int = 1000) -> Path:
    out = Path(out)
    with out.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["类型", "路径", "大小(字节)", "大小", "占比%"])
        for e in result.dirs[:top]:
            w.writerow(["文件夹", str(e.path), e.size, human(e.size),
                        f"{e.size / result.total * 100:.2f}" if result.total else "0"])
        for e in result.files[:top]:
            w.writerow(["文件", str(e.path), e.size, human(e.size),
                        f"{e.size / result.total * 100:.2f}" if result.total else "0"])
    return out


def compare_scans(old: ScanResult, new: ScanResult) -> list[tuple[Path, int]]:
    """学 TreeSize：两次扫描对比，列出变化最大的文件夹。"""
    old_map = {e.path: e.size for e in old.dirs}
    diffs = [(e.path, e.size - old_map.get(e.path, 0)) for e in new.dirs]
    diffs.sort(key=lambda x: -abs(x[1]))
    return diffs


# ---------- 垃圾类别（学 BleachBit/Dism++/火绒：分类+风险等级+说明） ----------
@dataclass
class JunkCategory:
    key: str
    name: str
    desc: str
    risk: str  # 低/中/高（高=只提示不默认勾选）
    paths: list[Path] = field(default_factory=list)
    size: int = 0
    count: int = 0
    user_data: bool = False  # 用户数据：只提示


def _home() -> Path:
    return Path.home()


def junk_definitions() -> list[tuple[str, str, str, str, list[Path], bool]]:
    """返回 (key, 名称, 说明, 风险, 路径列表, 是否用户数据)。规则透明可见。"""
    h = _home()
    sysname = platform.system()
    defs = []
    if sysname == "Windows":
        local = Path(os.environ.get("LOCALAPPDATA", h / "AppData/Local"))
        roaming = Path(os.environ.get("APPDATA", h / "AppData/Roaming"))
        windir = Path(os.environ.get("SystemRoot", r"C:\Windows"))
        defs += [
            ("temp", "临时文件", "系统和软件的临时文件，可安全清理", "低",
             [Path(tempfile.gettempdir()), windir / "Temp"], False),
            ("thumb", "缩略图缓存", "资源管理器缩略图缓存，删后自动重建", "低",
             [local / "Microsoft/Windows/Explorer"], False),
            ("winupdate", "Windows 更新缓存", "已下载的更新安装包缓存", "中",
             [windir / "SoftwareDistribution/Download"], False),
            ("prefetch", "预读取文件", "系统预读取缓存，清理后首次启动稍慢", "中",
             [windir / "Prefetch"], False),
            ("logs", "系统日志", "Windows 日志文件", "中",
             [windir / "Logs", windir / "Debug"], False),
            ("chrome", "Chrome 缓存", "浏览器缓存（不动书签/密码）", "低",
             [local / "Google/Chrome/User Data/Default/Cache",
              local / "Google/Chrome/User Data/Default/Code Cache"], False),
            ("edge", "Edge 缓存", "浏览器缓存（不动书签/密码）", "低",
             [local / "Microsoft/Edge/User Data/Default/Cache"], False),
            ("firefox", "Firefox 缓存", "浏览器缓存", "低",
             [local / "Mozilla/Firefox/Profiles"], False),
            ("wechat", "微信文件（只提示）", "微信聊天文件/缓存，含用户数据，只提示大小请自行决定", "高",
             [h / "Documents/WeChat Files", roaming / "Tencent/WeChat"], True),
            ("qq", "QQ 文件（只提示）", "QQ 聊天文件/缓存，含用户数据，只提示", "高",
             [h / "Documents/Tencent Files", roaming / "Tencent/QQ"], True),
            ("dingtalk", "钉钉缓存（只提示）", "钉钉文件/缓存，只提示", "高",
             [roaming / "DingTalk", local / "DingTalk"], True),
            ("recycle", "回收站", "回收站里的文件（清空后不可恢复）", "中",
             [Path(r"C:\$Recycle.Bin")], False),
        ]
    elif sysname == "Darwin":
        defs += [
            ("temp", "临时文件", "系统临时文件", "低", [Path(tempfile.gettempdir())], False),
            ("cache", "用户缓存", "~/Library/Caches，删后软件自动重建", "低",
             [h / "Library/Caches"], False),
            ("logs", "日志", "~/Library/Logs", "低", [h / "Library/Logs"], False),
            ("chrome", "Chrome 缓存", "浏览器缓存", "低",
             [h / "Library/Caches/Google/Chrome"], False),
            ("wechat", "微信文件（只提示）", "含用户数据，只提示", "高",
             [h / "Library/Containers/com.tencent.xinWeChat"], True),
            ("recycle", "废纸篓", "清空后不可恢复", "中", [h / ".Trash"], False),
        ]
    else:  # Linux
        defs += [
            ("temp", "临时文件", "/tmp 临时文件", "低", [Path("/tmp")], False),
            ("cache", "用户缓存", "~/.cache，删后软件自动重建", "低", [h / ".cache"], False),
            ("thumb", "缩略图缓存", "~/.cache/thumbnails", "低",
             [h / ".cache/thumbnails"], False),
            ("logs", "用户日志", "~/.local/share 日志类", "中",
             [h / ".local/share/Trash"], False),
            ("chrome", "Chrome 缓存", "浏览器缓存", "低",
             [h / ".cache/google-chrome"], False),
            ("recycle", "回收站", "清空后不可恢复", "中",
             [h / ".local/share/Trash/files"], False),
        ]
    return defs


def _dir_size(p: Path) -> tuple[int, int]:
    total = count = 0
    if p.is_file():
        try:
            return p.stat().st_size, 1
        except OSError:
            return 0, 0
    for dirpath, _dirs, files in os.walk(p, onerror=lambda e: None):
        for fn in files:
            try:
                total += os.path.getsize(os.path.join(dirpath, fn))
                count += 1
            except OSError:
                pass
    return total, count


def scan_junk(extra_defs=None) -> list[JunkCategory]:
    cats = []
    for key, name, desc, risk, paths, user_data in (extra_defs or junk_definitions()):
        existing = [p for p in paths if p.exists()]
        size = count = 0
        for p in existing:
            s, c = _dir_size(p)
            size += s; count += c
        cats.append(JunkCategory(key, name, desc, risk, existing, size, count, user_data))
    return cats


# ---------- 清理（预览+确认+回收站/隔离区+白名单） ----------
def load_whitelist(path: Path | None = None) -> list[str]:
    p = path or (_home() / ".puppy-cleaner-whitelist.txt")
    if p.exists():
        return [l.strip() for l in p.read_text(encoding="utf-8").splitlines()
                if l.strip() and not l.startswith("#")]
    return []


def _whitelisted(p: Path, whitelist: list[str]) -> bool:
    s = str(p)
    return any(fnmatch.fnmatch(s, pat) or pat in s for pat in whitelist)


def send_to_trash(path: Path) -> bool:
    """Windows 进回收站；Linux/macOS 移到隔离区 ~/.puppy-cleaner-trash（可找回）。"""
    if platform.system() == "Windows":
        try:
            import ctypes
            from ctypes import wintypes

            class SHFILEOPSTRUCT(ctypes.Structure):
                _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT),
                            ("pFrom", wintypes.LPCWSTR), ("pTo", wintypes.LPCWSTR),
                            ("fFlags", ctypes.c_ushort), ("fAnyOperationsAborted", wintypes.BOOL),
                            ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", wintypes.LPCWSTR)]
            op = SHFILEOPSTRUCT(None, 3, str(path) + "\0\0", None, 0x40 | 0x10, False, None, None)
            return ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op)) == 0
        except Exception:
            return False
    trash = _home() / ".puppy-cleaner-trash" / time.strftime("%Y%m%d-%H%M%S")
    trash.mkdir(parents=True, exist_ok=True)
    dest = trash / path.name
    n = 1
    while dest.exists():
        dest = trash / f"{path.stem}-{n}{path.suffix}"
        n += 1
    shutil.move(str(path), str(dest))
    return True


@dataclass
class CleanResult:
    freed: int = 0
    removed: int = 0
    skipped_protected: int = 0
    skipped_whitelist: int = 0
    errors: list[str] = field(default_factory=list)


def clean_categories(cats: list[JunkCategory], whitelist: list[str] | None = None,
                     permanent: bool = False) -> CleanResult:
    """清理选中的类别。调用方必须先预览并经用户确认。用户数据类别拒绝清理。"""
    whitelist = whitelist or []
    res = CleanResult()
    for cat in cats:
        if cat.user_data:
            res.errors.append(f"{cat.name}：用户数据，只提示不清理")
            continue
        for base in cat.paths:
            if is_protected(base):
                res.skipped_protected += 1
                continue
            targets = [base] if base.is_file() else list(base.iterdir()) if base.is_dir() else []
            for t in targets:
                if is_protected(t):
                    res.skipped_protected += 1
                    continue
                if _whitelisted(t, whitelist):
                    res.skipped_whitelist += 1
                    continue
                size, _ = _dir_size(t)
                try:
                    if permanent:
                        if t.is_dir() and not t.is_symlink():
                            shutil.rmtree(t)
                        else:
                            t.unlink()
                    else:
                        if not send_to_trash(t):
                            raise OSError("移入回收站失败")
                    res.freed += size
                    res.removed += 1
                except OSError as e:
                    res.errors.append(f"{t}: {e}")
    return res


def shred(path: Path, passes: int = 3) -> bool:
    """学 BleachBit 文件粉碎：多轮覆写后删除（SSD 上效果有限，如实说明）。"""
    if is_protected(path) or not path.is_file():
        return False
    size = path.stat().st_size
    with path.open("r+b") as f:
        for _ in range(passes):
            f.seek(0)
            remaining = size
            while remaining > 0:
                chunk = os.urandom(min(remaining, 1024 * 1024))
                f.write(chunk)
                remaining -= len(chunk)
            f.flush()
            os.fsync(f.fileno())
    path.unlink()
    return True


# ---------- 大文件 / 重复文件 / 旧文件 ----------
def find_large(root: str | Path, min_mb: float = 100, top: int = 100) -> list[Entry]:
    r = scan(root)
    return [f for f in r.files if f.size >= min_mb * 1024 * 1024][:top]


def find_old(root: str | Path, days: int = 365, min_mb: float = 10) -> list[Entry]:
    """学 CleanMyMac：长期未用大文件提醒（只提示）。"""
    cutoff = time.time() - days * 86400
    out = []
    for f in scan(root).files:
        if f.size >= min_mb * 1024 * 1024:
            try:
                if f.path.stat().st_mtime < cutoff:
                    out.append(f)
            except OSError:
                pass
    return out


def find_duplicates(root: str | Path, min_kb: float = 100) -> list[list[Entry]]:
    """哈希比对内容找重复文件（比 WizTree 只按名字+大小更准）。"""
    by_size: dict[int, list[Entry]] = {}
    for f in scan(root).files:
        if f.size >= min_kb * 1024:
            by_size.setdefault(f.size, []).append(f)
    groups = []
    for size, entries in by_size.items():
        if len(entries) < 2:
            continue
        by_hash: dict[str, list[Entry]] = {}
        for e in entries:
            h = hashlib.sha256()
            try:
                with e.path.open("rb") as fh:
                    for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                        h.update(chunk)
            except OSError:
                continue
            by_hash.setdefault(h.hexdigest(), []).append(e)
        groups += [g for g in by_hash.values() if len(g) > 1]
    groups.sort(key=lambda g: -g[0].size * (len(g) - 1))
    return groups


# ---------- 系统提示（Dism++ 式：只提示，不擅自操作） ----------
def system_hints() -> list[str]:
    hints = []
    if platform.system() == "Windows":
        windir = Path(os.environ.get("SystemRoot", r"C:\Windows"))
        winsxs = windir / "WinSxS"
        if winsxs.exists():
            hints.append("WinSxS 组件库不能直接删文件；可用管理员命令清理："
                         "DISM /Online /Cleanup-Image /StartComponentCleanup")
        hiber = Path(r"C:\hiberfil.sys")
        if hiber.exists():
            try:
                hints.append(f"休眠文件 hiberfil.sys 占 {human(hiber.stat().st_size)}；"
                             "不用休眠可在管理员终端执行 powercfg /hibernate off 关闭（自行决定）")
            except OSError:
                pass
        page = Path(r"C:\pagefile.sys")
        if page.exists():
            try:
                hints.append(f"虚拟内存 pagefile.sys 占 {human(page.stat().st_size)}；"
                             "可在系统设置里转移到其他盘（360 C盘瘦身同款思路）")
            except OSError:
                pass
    return hints


def run_dism_cleanup() -> tuple[bool, str]:
    """一键调用系统 DISM 清理 WinSxS（需管理员，调用前必须经用户确认）。"""
    if platform.system() != "Windows":
        return False, "仅 Windows 支持"
    try:
        r = subprocess.run(
            ["DISM", "/Online", "/Cleanup-Image", "/StartComponentCleanup"],
            capture_output=True, text=True, timeout=1800)
        return r.returncode == 0, (r.stdout or r.stderr)[-500:]
    except Exception as e:
        return False, str(e)


def disk_usage(path: str | Path = ".") -> tuple[int, int, int]:
    u = shutil.disk_usage(path)
    return u.total, u.used, u.free


# ---------- 卸载残留自动化（v1.1：识别已删除软件没删干净的文件夹） ----------
@dataclass
class Leftover:
    path: Path
    kind: str            # 空文件夹 / 残留目录 / 失效快捷方式 / 注册表残留(只提示)
    size: int
    count: int
    confidence: str      # 高 / 中 / 低
    reason: str
    cleanable: bool = True


# 系统/厂商目录，永不当残留（宁可漏报，不可误删）
_KEEP_NAMES = {
    "microsoft", "windows", "common files", "package cache", "windowsapps",
    "windows defender", "internet explorer", "windows media player",
    "windows nt", "windows photo viewer", "windows mail", "modifiables",
    "google", "mozilla", "tencent", "wechat", "qq", "dingtalk",
    "temp", "cache", "caches", "logs", "crashpad", "system volume information",
    "$recycle.bin", "recovery", "boot", "efi", "perflogs",
}
_USER_DATA_MARKERS = ("documents", "desktop", "downloads", "pictures", "music",
                      "videos", "wechat files", "tencent files", "文档", "桌面", "下载")


def _norm_name(s: str) -> str:
    return "".join(ch for ch in s.lower() if ch.isalnum())


def leftover_roots() -> list[tuple[str, Path]]:
    """常见残留位置。返回 (位置说明, 目录)。"""
    h = _home()
    sysname = platform.system()
    if sysname == "Windows":
        pf = Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
        pf86 = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
        local = Path(os.environ.get("LOCALAPPDATA", h / "AppData/Local"))
        roaming = Path(os.environ.get("APPDATA", h / "AppData/Roaming"))
        progdata = Path(os.environ.get("ProgramData", r"C:\ProgramData"))
        return [("Program Files", pf), ("Program Files (x86)", pf86),
                ("AppData/Local", local), ("AppData/Roaming", roaming),
                ("ProgramData", progdata),
                ("开始菜单", roaming / "Microsoft/Windows/Start Menu/Programs"),
                ("开始菜单(所有用户)", progdata / "Microsoft/Windows/Start Menu/Programs")]
    if sysname == "Darwin":
        return [("Application Support", h / "Library/Application Support"),
                ("Preferences", h / "Library/Preferences"),
                ("Caches", h / "Library/Caches"),
                ("Logs", h / "Library/Logs")]
    return [("~/.config", h / ".config"),
            ("~/.local/share", h / ".local/share"),
            ("~/.cache", h / ".cache"),
            ("桌面快捷方式", h / ".local/share/applications")]


def installed_programs() -> tuple[set[str], list[Path]]:
    """已安装软件名单（规范化名字集合, 安装目录列表）。Windows 读注册表卸载项。"""
    names: set[str] = set()
    locations: list[Path] = []
    sysname = platform.system()
    if sysname == "Windows":
        try:
            import winreg
        except ImportError:
            return names, locations
        keys = [(winreg.HKEY_LOCAL_MACHINE,
                 r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
                (winreg.HKEY_LOCAL_MACHINE,
                 r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
                (winreg.HKEY_CURRENT_USER,
                 r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall")]
        for hive, sub in keys:
            try:
                with winreg.OpenKey(hive, sub) as k:
                    for i in range(winreg.QueryInfoKey(k)[0]):
                        try:
                            with winreg.OpenKey(k, winreg.EnumKey(k, i)) as e:
                                def val(n):
                                    try:
                                        return str(winreg.QueryValueEx(e, n)[0])
                                    except OSError:
                                        return ""
                                if val("DisplayName"):
                                    names.add(_norm_name(val("DisplayName")))
                                loc = val("InstallLocation").strip('" ')
                                if loc:
                                    locations.append(Path(loc))
                        except OSError:
                            continue
            except OSError:
                continue
    elif sysname == "Darwin":
        apps = Path("/Applications")
        if apps.is_dir():
            for p in apps.iterdir():
                names.add(_norm_name(p.stem))
    else:
        for d in (Path("/usr/share/applications"),
                  _home() / ".local/share/applications"):
            if d.is_dir():
                for p in d.glob("*.desktop"):
                    names.add(_norm_name(p.stem))
    return names, locations


def registry_leftovers() -> list[Leftover]:
    """注册表卸载项指向不存在的路径：只提示，绝不删注册表。仅 Windows。"""
    out: list[Leftover] = []
    if platform.system() != "Windows":
        return out
    try:
        import winreg
    except ImportError:
        return out
    keys = [(winreg.HKEY_LOCAL_MACHINE,
             r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
            (winreg.HKEY_LOCAL_MACHINE,
             r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
            (winreg.HKEY_CURRENT_USER,
             r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall")]
    for hive, sub in keys:
        try:
            with winreg.OpenKey(hive, sub) as k:
                for i in range(winreg.QueryInfoKey(k)[0]):
                    try:
                        with winreg.OpenKey(k, winreg.EnumKey(k, i)) as e:
                            def val(n):
                                try:
                                    return str(winreg.QueryValueEx(e, n)[0])
                                except OSError:
                                    return ""
                            name, loc = val("DisplayName"), val("InstallLocation").strip('" ')
                            if name and loc and not Path(loc).exists():
                                out.append(Leftover(
                                    Path(loc), "注册表残留(只提示)", 0, 0, "中",
                                    f"卸载项「{name}」的安装目录已不存在，"
                                    "注册表项只提示不删除", cleanable=False))
                    except OSError:
                        continue
        except OSError:
            continue
    return out


def _has_executable(d: Path) -> bool:
    exts = (".exe", ".dll", ".app", ".so", ".dylib")
    for dirpath, _dirs, files in os.walk(d, onerror=lambda e: None):
        depth = len(Path(dirpath).relative_to(d).parts) if dirpath != str(d) else 0
        if depth > 3:
            continue
        for fn in files:
            if fn.lower().endswith(exts):
                return True
            p = Path(dirpath) / fn
            try:
                if os.access(p, os.X_OK) and p.is_file() and "." not in fn:
                    return True
            except OSError:
                pass
    return False


def _shortcut_target(p: Path) -> Path | None:
    """解析快捷方式目标。解析不了返回 None（只提示不删）。"""
    suffix = p.suffix.lower()
    try:
        if suffix == ".desktop":
            for line in p.read_text(encoding="utf-8", errors="ignore").splitlines():
                if line.startswith("Exec="):
                    import shlex
                    parts = shlex.split(line[5:].strip())
                    cmd = parts[0] if parts else ""
                    return Path(cmd) if cmd.startswith("/") else None
            return None
        if suffix == ".lnk":
            import re
            data = p.read_bytes()
            for enc in ("utf-16-le", "latin-1"):
                text = data.decode(enc, errors="ignore")
                m = re.search(r"[A-Za-z]:\\[^\x00-\x1f\"<>|*?]{2,}\.exe", text)
                if m:
                    return Path(m.group(0))
            return None
    except OSError:
        return None
    return None


def scan_leftovers(roots: list[tuple[str, Path]] | None = None,
                   installed_names: set[str] | None = None,
                   installed_locations: list[Path] | None = None,
                   include_registry: bool = True) -> list[Leftover]:
    """扫描卸载残留：空文件夹、程序已不在的残留目录、失效快捷方式。

    置信度：高=空目录/快捷方式目标不存在/Program Files 下无程序且不在已装名单；
    中=AppData 等配置目录不在已装名单；低=无法确认（只提示）。
    扫描只看不删。roots/installed_* 可注入，便于测试。
    """
    if roots is None:
        roots = leftover_roots()
    if installed_names is None or installed_locations is None:
        auto_names, auto_locs = installed_programs()
        if installed_names is None:
            installed_names = auto_names
        if installed_locations is None:
            installed_locations = auto_locs
    loc_resolved = set()
    for loc in installed_locations:
        try:
            loc_resolved.add(str(loc.resolve()).lower())
        except OSError:
            loc_resolved.add(str(loc).lower())

    out: list[Leftover] = []
    for label, root in roots:
        if not root.is_dir():
            continue
        try:
            children = list(root.iterdir())
        except OSError:
            continue
        for child in children:
            name_low = child.name.lower()
            if name_low in _KEEP_NAMES or child.name.startswith("."):
                continue
            # 失效快捷方式
            if child.is_file() and child.suffix.lower() in (".lnk", ".desktop"):
                target = _shortcut_target(child)
                if target is not None and not target.exists():
                    size, _ = _dir_size(child)
                    out.append(Leftover(child, "失效快捷方式", size, 1, "高",
                                        f"快捷方式指向的程序已不存在：{target}"))
                continue
            if not child.is_dir() or child.is_symlink():
                continue
            # 还在已安装名单/安装目录里 -> 不是残留
            norm = _norm_name(child.name)
            if norm and any(norm in n or n in norm for n in installed_names if n):
                continue
            try:
                if str(child.resolve()).lower() in loc_resolved:
                    continue
            except OSError:
                pass
            size, count = _dir_size(child)
            if count == 0:
                out.append(Leftover(child, "空文件夹", 0, 0, "高",
                                    f"{label} 下的空文件夹，软件卸载后没删干净"))
                continue
            has_exe = _has_executable(child)
            if has_exe:
                continue  # 还有程序本体，当作已安装，不碰
            if "Program Files" in label:
                out.append(Leftover(child, "残留目录", size, count, "高",
                                    "安装目录里已无程序文件，且不在已安装名单，"
                                    "多半是卸载残留"))
            else:
                out.append(Leftover(child, "残留目录", size, count, "中",
                                    f"{label} 下的软件目录不在已安装名单，"
                                    "可能是已卸载软件的配置/缓存残留，清理前请确认"))
    if include_registry:
        out += registry_leftovers()
    order = {"高": 0, "中": 1, "低": 2}
    out.sort(key=lambda x: (order.get(x.confidence, 3), -x.size))
    return out


def _leftover_protected(p: Path) -> bool:
    """残留清理的保护判断：系统关键目录禁删；Program Files 的子目录可清（正是残留所在），
    但 Program Files 本身和用户数据目录禁删。"""
    try:
        rp = p.resolve()
    except OSError:
        rp = p.absolute()
    for r in protected_roots():
        try:
            rr = r.resolve()
        except OSError:
            continue
        if rp == rr:
            return True
        if rr in rp.parents and r.name not in ("Program Files", "Program Files (x86)"):
            return True
    parts = {part.lower() for part in rp.parts}
    if parts & set(_USER_DATA_MARKERS) and rp.suffix.lower() not in (".lnk", ".desktop"):
        return True
    return False


def clean_leftovers(items: list[Leftover], whitelist: list[str] | None = None,
                    permanent: bool = False, auto: bool = False) -> CleanResult:
    """批量清理残留（调用方必须先预览并经用户确认）。

    auto=True 为自动模式：只清高置信度项。删除进回收站/隔离区可找回；
    注册表残留（cleanable=False）、保护目录、白名单、用户数据一律跳过。
    """
    whitelist = whitelist or []
    res = CleanResult()
    for item in items:
        if not item.cleanable:
            res.errors.append(f"{item.path}：只提示，不清理")
            continue
        if auto and item.confidence != "高":
            continue
        if _leftover_protected(item.path):
            res.skipped_protected += 1
            continue
        if _whitelisted(item.path, whitelist):
            res.skipped_whitelist += 1
            continue
        if not item.path.exists():
            continue
        size, _ = _dir_size(item.path)
        try:
            if permanent:
                if item.path.is_dir() and not item.path.is_symlink():
                    shutil.rmtree(item.path)
                else:
                    item.path.unlink()
            elif not send_to_trash(item.path):
                raise OSError("移入回收站失败")
            res.freed += size
            res.removed += 1
        except OSError as e:
            res.errors.append(f"{item.path}: {e}")
    return res
