"""小狗磁盘清理核心：空间分析、垃圾扫描、清理、大文件/重复文件。

安全底线：扫描只看不删；清理必须显式确认；系统关键目录保护；
用户数据（微信/QQ 等）只提示不替用户决定；删除默认进回收站（或隔离区）。
学 WizTree（多线程遍历、视图、CSV 导出、硬链接去重）、BleachBit（透明规则、
隐私清理、文件粉碎）、Dism++（分类+风险等级、WinSxS 走 DISM）、
CCleaner（白名单、预览）、TreeSize（钻取、报告对比）、火绒（保守分类勾选）。
"""
from __future__ import annotations

import csv
import datetime
import fnmatch
import json
import re
import shlex
import threading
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

VERSION = "1.5.1"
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
    _lock = threading.Lock()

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
                                if pattern and not fnmatch.fnmatch(e.name.lower(), pattern.lower()):
                                    continue
                                p = Path(e.path)
                                with _lock:
                                    if st.st_nlink > 1 and key in seen_inodes:
                                        continue
                                    seen_inodes.add(key)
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
    patterns: list[str] = field(default_factory=list)  # 非空时只清匹配文件
    min_age_hours: float = 0  # 只清超过该时长的项（临时文件防删正在用的）


def _home() -> Path:
    # 优先 HOME 环境变量（Windows 上 Path.home() 可能忽略它），便于测试隔离与便携使用
    env_home = os.environ.get("HOME")
    return Path(env_home).expanduser() if env_home else Path.home()


def _appdata_dir(env_name: str, fallback: Path, home: Path) -> Path:
    """取 LOCALAPPDATA/APPDATA，但绝不串到 home 之外。

    测试假 HOME / 便携模式下，环境变量仍指向真实用户的 AppData，
    直接用会把真实 pip 缓存等算进来（Windows CI 上 dev-pip 大小
    对不上就是这么来的），清理时更会误删真实数据。环境变量不在
    home 之内时一律按 home 推导。"""
    env = os.environ.get(env_name)
    if env:
        ep = Path(env).expanduser()
        for cand_home, cand_env in ((home, ep),
                                    (_safe_resolve(home), _safe_resolve(ep))):
            try:
                cand_env.absolute().relative_to(cand_home.absolute())
                return ep
            except ValueError:
                continue
    return fallback


def _safe_resolve(p: Path) -> Path:
    try:
        return p.resolve()
    except OSError:
        return p.absolute()


def junk_definitions() -> list[tuple[str, str, str, str, list[Path], bool]]:
    """返回 (key, 名称, 说明, 风险, 路径列表, 是否用户数据)。规则透明可见。"""
    h = _home()
    sysname = platform.system()
    defs = []
    if sysname == "Windows":
        local = _appdata_dir("LOCALAPPDATA", h / "AppData/Local", h)
        roaming = _appdata_dir("APPDATA", h / "AppData/Roaming", h)
        windir = Path(os.environ.get("SystemRoot", r"C:\Windows"))
        defs += [
            ("temp", "临时文件", "超过 24 小时的临时文件（正在用的不碰）", "低",
             [Path(tempfile.gettempdir()), windir / "Temp"], False, [], 24),
            ("thumb", "缩略图缓存", "资源管理器缩略图缓存，删后自动重建", "低",
             [local / "Microsoft/Windows/Explorer"], False, ["thumbcache*.db", "iconcache*.db"]),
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
            ("firefox", "Firefox 缓存", "浏览器缓存 cache2（不动书签/密码/配置）", "低",
             sorted((local / "Mozilla/Firefox/Profiles").glob("*/cache2"))
             if (local / "Mozilla/Firefox/Profiles").is_dir() else [], False),
            ("wechat", "微信文件（只提示）", "微信聊天文件/缓存，含用户数据，只提示大小请自行决定", "高",
             [h / "Documents/WeChat Files", roaming / "Tencent/WeChat"], True),
            ("qq", "QQ 文件（只提示）", "QQ 聊天文件/缓存，含用户数据，只提示", "高",
             [h / "Documents/Tencent Files", roaming / "Tencent/QQ"], True),
            ("dingtalk", "钉钉缓存（只提示）", "钉钉文件/缓存，只提示", "高",
             [roaming / "DingTalk", local / "DingTalk"], True),
            ("crash", "崩溃转储", "程序崩溃时留下的转储/错误报告，排查完问题即可删", "低",
             [local / "CrashDumps",
              Path(os.environ.get("ProgramData", r"C:\ProgramData"))
              / "Microsoft/Windows/WER/ReportArchive"], False),
            ("shader", "着色器缓存", "DirectX 着色器缓存，删后游戏/软件自动重建", "低",
             [local / "D3DSCache"], False),
            ("brave", "Brave 缓存", "浏览器缓存（不动书签/密码）", "低",
             [local / "BraveSoftware/Brave-Browser/User Data/Default/Cache"], False),
            ("recycle", "回收站", "回收站里的文件（清空后不可恢复）", "中",
             [Path(r"C:\$Recycle.Bin")], False),
        ]
    elif sysname == "Darwin":
        defs += [
            ("temp", "临时文件", "超过 24 小时的临时文件", "低", [Path(tempfile.gettempdir())], False, [], 24),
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
            ("temp", "临时文件", "/tmp 中超过 24 小时的临时文件（正在用的不碰）", "低", [Path("/tmp")], False, [], 24),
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
    for d in (extra_defs or junk_definitions()):
        key, name, desc, risk, paths, user_data = d[:6]
        patterns = list(d[6]) if len(d) > 6 else []
        min_age = float(d[7]) if len(d) > 7 else 0
        existing = [p for p in paths if p.exists()]
        size = count = 0
        for p in existing:
            if (patterns or min_age) and p.is_dir():
                cutoff = time.time() - min_age * 3600
                for t in p.iterdir():
                    try:
                        if patterns and not (t.is_file() and any(
                                fnmatch.fnmatch(t.name.lower(), pat)
                                for pat in patterns)):
                            continue
                        if min_age and t.stat().st_mtime > cutoff:
                            continue
                    except OSError:
                        continue
                    s_, c = _dir_size(t)
                    size += s_; count += c
            else:
                s_, c = _dir_size(p)
                size += s_; count += c
        cats.append(JunkCategory(key, name, desc, risk, existing, size, count,
                                 user_data, patterns, min_age))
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


def quarantine_dir() -> Path:
    """隔离区目录。可用环境变量 PUPPY_CLEANER_TRASH_DIR 指定（便携/测试/CI 用），
    默认 ~/.puppy-cleaner-trash。"""
    override = os.environ.get("PUPPY_CLEANER_TRASH_DIR")
    return Path(override).expanduser() if override else _home() / ".puppy-cleaner-trash"


QUARANTINE_MANIFEST = ".puppy-manifest.jsonl"


def _send_to_quarantine(path: Path) -> bool:
    """移到隔离区（按时间分子目录，同名自动改名），可找回。
    v1.4 起写清单记录原路径，支持在隔离区管理里一键恢复到原位。"""
    trash = quarantine_dir() / time.strftime("%Y%m%d-%H%M%S")
    trash.mkdir(parents=True, exist_ok=True)
    dest = trash / path.name
    n = 1
    while dest.exists():
        dest = trash / f"{path.stem}-{n}{path.suffix}"
        n += 1
    size, _ = _dir_size(path) if path.exists() else (0, 0)
    shutil.move(str(path), str(dest))
    if os.path.lexists(dest):  # 失效链接 exists() 为 False，要用 lexists
        try:
            with (trash / QUARANTINE_MANIFEST).open("a", encoding="utf-8") as f:
                f.write(json.dumps(
                    {"original": str(path.absolute()), "stored": dest.name,
                     "size": size, "time": time.time()},
                    ensure_ascii=False) + "\n")
        except OSError:
            pass  # 清单写失败不影响隔离本身，仍可手动找回
    return not os.path.lexists(path) and os.path.lexists(dest)


def _windows_recycle_bin(path: Path) -> bool:
    """Windows 系统回收站（SHFileOperation + FOF_ALLOWUNDO）。
    成功且源文件已消失才算 True；CI/无回收站的盘/被中止都返回 False 交给回退。"""
    try:
        import ctypes
        from ctypes import wintypes

        class SHFILEOPSTRUCT(ctypes.Structure):
            _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT),
                        ("pFrom", wintypes.LPCWSTR), ("pTo", wintypes.LPCWSTR),
                        ("fFlags", ctypes.c_ushort), ("fAnyOperationsAborted", wintypes.BOOL),
                        ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", wintypes.LPCWSTR)]
        # FO_DELETE=3; FOF_SILENT|FOF_NOCONFIRMATION|FOF_ALLOWUNDO|FOF_NOERRORUI
        flags = 0x0004 | 0x0010 | 0x0040 | 0x0400
        op = SHFILEOPSTRUCT(None, 3, str(path) + "\0\0", None, flags, False, None, None)
        rc = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
        return rc == 0 and not op.fAnyOperationsAborted and not path.exists()
    except Exception:
        return False


def send_to_trash(path: Path) -> bool:
    """删除进回收站/隔离区，永远可找回，绝不永久删除：
    - 设了 PUPPY_CLEANER_TRASH_DIR：直接进指定隔离区（测试/CI/便携模式，
      这样三平台行为一致、可验证）；
    - Windows：先走系统回收站，失败/不可用（CI 无桌面会话、无回收站的盘等）
      自动回退到隔离区，而不是删除失败或永久删；
    - Linux/macOS：进隔离区 ~/.puppy-cleaner-trash。
    v1.3 修复：旧版 Windows 只走系统回收站，测试按隔离区路径找 recovered
    必然为空（Actions Windows 两条测试 0 != 1），且回收站不可用时直接失败。"""
    path = Path(path)
    if os.environ.get("PUPPY_CLEANER_TRASH_DIR"):
        return _send_to_quarantine(path)
    if platform.system() == "Windows" and _windows_recycle_bin(path):
        return True
    return _send_to_quarantine(path)


@dataclass
class CleanResult:
    freed: int = 0
    removed: int = 0
    skipped_protected: int = 0
    skipped_whitelist: int = 0
    errors: list[str] = field(default_factory=list)


def _safe_mtime(p: Path) -> float:
    try:
        return p.stat().st_mtime
    except OSError:
        return 0.0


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
            if cat.patterns:
                targets = [t for t in targets if t.is_file() and any(
                    fnmatch.fnmatch(t.name.lower(), pat) for pat in cat.patterns)]
            if cat.min_age_hours:
                cutoff = time.time() - cat.min_age_hours * 3600
                targets = [t for t in targets
                           if _safe_mtime(t) <= cutoff]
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
        def digest(e, full):
            h = hashlib.sha256()
            try:
                with e.path.open("rb") as fh:
                    if full:
                        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                            h.update(chunk)
                    else:  # 先抽样头尾 64KB，快速排除内容不同的同大小文件
                        h.update(fh.read(65536))
                        if size > 131072:
                            fh.seek(-65536, 2)
                            h.update(fh.read(65536))
            except OSError:
                return None
            return h.hexdigest()
        by_sample: dict[str, list[Entry]] = {}
        for e in entries:
            d = digest(e, full=False)
            if d:
                by_sample.setdefault(d, []).append(e)
        for cand in by_sample.values():
            if len(cand) < 2:
                continue
            by_hash: dict[str, list[Entry]] = {}
            for e in cand:
                d = digest(e, full=True)
                if d:
                    by_hash.setdefault(d, []).append(e)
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
    "applications", "icons", "fonts", "trash", "mime", "flatpak", "snap",
    "autostart", "systemd", "gtk-3.0", "gtk-4.0", "dconf", "pulse", "fontconfig",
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
        local = _appdata_dir("LOCALAPPDATA", h / "AppData/Local", h)
        roaming = _appdata_dir("APPDATA", h / "AppData/Roaming", h)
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


# ---------- v1.2 已装软件列表 + 卸载入口（学 Geek Uninstaller/CCleaner Tools） ----------
@dataclass
class InstalledApp:
    name: str
    version: str = ""
    publisher: str = ""
    install_location: str = ""
    uninstall_command: str = ""
    size_kb: int = 0
    install_date: str = ""
    source: str = ""          # windows-registry / dpkg / desktop / macos-app
    package: str = ""         # Linux 包名等

    @property
    def size(self) -> int:
        return int(self.size_kb) * 1024


def parse_windows_uninstall_entries(entries) -> list[InstalledApp]:
    """把注册表卸载项 dict 列表解析成 InstalledApp（纯函数，可用模拟数据测）。"""
    out, seen = [], set()
    for e in entries or []:
        name = str(e.get("DisplayName") or "").strip()
        if not name or str(e.get("SystemComponent") or "") == "1":
            continue
        key = (name.lower(), str(e.get("DisplayVersion") or ""))
        if key in seen:
            continue
        seen.add(key)
        try:
            size_kb = int(e.get("EstimatedSize") or 0)
        except (TypeError, ValueError):
            size_kb = 0
        out.append(InstalledApp(
            name=name, version=str(e.get("DisplayVersion") or ""),
            publisher=str(e.get("Publisher") or ""),
            install_location=str(e.get("InstallLocation") or "").strip('" '),
            uninstall_command=str(e.get("QuietUninstallString")
                                  or e.get("UninstallString") or "").strip(),
            size_kb=size_kb, install_date=str(e.get("InstallDate") or ""),
            source="windows-registry"))
    out.sort(key=lambda a: a.name.lower())
    return out


def parse_desktop_file(text: str, path: str = "") -> InstalledApp | None:
    """解析 Linux .desktop（纯函数）。NoDisplay=true 的不列。"""
    fields, in_entry = {}, False
    for line in (text or "").splitlines():
        line = line.strip()
        if line.startswith("["):
            in_entry = line == "[Desktop Entry]"
            continue
        if in_entry and "=" in line:
            k, v = line.split("=", 1)
            fields.setdefault(k.strip(), v.strip())
    if fields.get("NoDisplay", "").lower() == "true" or not fields.get("Name"):
        return None
    return InstalledApp(name=fields["Name"], version=fields.get("Version", ""),
                        uninstall_command=fields.get("Exec", ""),
                        install_location=path, source="desktop",
                        package=Path(path).stem if path else "")


def parse_dpkg_status(text: str) -> list[InstalledApp]:
    """解析 /var/lib/dpkg/status（纯函数）。只列 Status: install ok installed。"""
    out = []
    for block in re.split(r"\n\n+", text or ""):
        fields, last = {}, None
        for line in block.splitlines():
            if line[:1] in (" ", "\t") and last:
                fields[last] += "\n" + line.strip()
            elif ":" in line:
                last, v = line.split(":", 1)
                fields[last.strip()] = v.strip()
        if fields.get("Status") != "install ok installed" or not fields.get("Package"):
            continue
        try:
            size_kb = int(fields.get("Installed-Size") or 0)
        except ValueError:
            size_kb = 0
        pkg = fields["Package"]
        out.append(InstalledApp(
            name=pkg, version=fields.get("Version", ""),
            publisher=fields.get("Maintainer", ""), size_kb=size_kb,
            uninstall_command=f"sudo apt-get remove {pkg}",
            source="dpkg", package=pkg))
    out.sort(key=lambda a: a.name.lower())
    return out


def list_installed_apps(desktop_dirs=None, dpkg_status_path=None,
                        applications_dirs=None) -> list[InstalledApp]:
    """列已装软件。Windows 读注册表 Uninstall；Linux dpkg+.desktop；
    macOS /Applications 与 ~/Applications 的 .app。读不到就返回空，不崩溃。"""
    sysname = platform.system()
    apps: list[InstalledApp] = []
    try:
        if sysname == "Windows":
            import winreg
            entries = []
            for hive, sub in [(winreg.HKEY_LOCAL_MACHINE,
                               r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
                              (winreg.HKEY_LOCAL_MACHINE,
                               r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
                              (winreg.HKEY_CURRENT_USER,
                               r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall")]:
                try:
                    with winreg.OpenKey(hive, sub) as k:
                        for i in range(winreg.QueryInfoKey(k)[0]):
                            try:
                                with winreg.OpenKey(k, winreg.EnumKey(k, i)) as e:
                                    entry = {}
                                    for j in range(winreg.QueryInfoKey(e)[1]):
                                        try:
                                            n, v, _t = winreg.EnumValue(e, j)
                                            entry[n] = v
                                        except OSError:
                                            pass
                                    entries.append(entry)
                            except OSError:
                                continue
                except OSError:
                    continue
            apps = parse_windows_uninstall_entries(entries)
        elif sysname == "Darwin":
            import plistlib
            for base in (applications_dirs or [Path("/Applications"),
                                               _home() / "Applications"]):
                base = Path(base)
                if not base.is_dir():
                    continue
                for p in sorted(base.glob("*.app")):
                    version = ""
                    plist = p / "Contents/Info.plist"
                    try:
                        with plist.open("rb") as f:
                            version = str(plistlib.load(f).get(
                                "CFBundleShortVersionString") or "")
                    except Exception:
                        pass
                    size, _ = _dir_size(p)
                    apps.append(InstalledApp(
                        name=p.stem, version=version, install_location=str(p),
                        uninstall_command=f"移到废纸篓：{p}", size_kb=size // 1024,
                        source="macos-app"))
        else:
            status = Path(dpkg_status_path or "/var/lib/dpkg/status")
            if status.is_file():
                apps += parse_dpkg_status(
                    status.read_text(encoding="utf-8", errors="ignore"))
            seen = {a.name.lower() for a in apps}
            for d in (desktop_dirs or [Path("/usr/share/applications"),
                                       _home() / ".local/share/applications"]):
                d = Path(d)
                if not d.is_dir():
                    continue
                for p in sorted(d.glob("*.desktop")):
                    try:
                        app = parse_desktop_file(
                            p.read_text(encoding="utf-8", errors="ignore"), str(p))
                    except OSError:
                        continue
                    if app and app.name.lower() not in seen:
                        seen.add(app.name.lower())
                        apps.append(app)
    except Exception:
        return apps  # 列表读失败不崩溃，返回已读到的部分
    apps.sort(key=lambda a: a.name.lower())
    return apps


def build_uninstall_argv(app: InstalledApp) -> list[str]:
    """把卸载命令拆成 argv（shell=False 执行，防注入）。拆不了返回 []。"""
    if app.source == "dpkg" and app.package:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9+.\-]*", app.package):
            return []
        return ["sudo", "apt-get", "remove", app.package]
    cmd = (app.uninstall_command or "").strip()
    if not cmd or app.source in ("desktop", "macos-app"):
        return []
    try:
        if platform.system() == "Windows":
            # Windows 路径含反斜杠：posix=False 保留引号外反斜杠，再去引号
            parts = [p.strip('"') for p in shlex.split(cmd, posix=False)]
        else:
            parts = shlex.split(cmd)
    except ValueError:
        return []
    return [p for p in parts if p]


def run_uninstall(app: InstalledApp, confirmed: bool = False, runner=None
                  ) -> tuple[bool, str]:
    """调用系统卸载命令。confirmed 必须为 True（调用方先预览确认）；
    本函数绝不静默卸载。macOS 把 .app 移入隔离区/废纸篓可找回。"""
    if not confirmed:
        return False, "未确认，已取消卸载（什么都没做）"
    if app.source == "macos-app":
        p = Path(app.install_location)
        if not p.exists() or p.suffix != ".app":
            return False, f"找不到应用：{p}"
        try:
            return (True, f"已把 {app.name} 移入废纸篓/隔离区，可找回") \
                if send_to_trash(p) else (False, "移入废纸篓失败")
        except OSError as e:
            return False, f"卸载失败：{e}"
    if app.source == "desktop":
        return False, ("这是桌面快捷方式条目，没有系统卸载命令；"
                       "请用系统包管理器卸载，或到「卸载残留」页检查")
    argv = build_uninstall_argv(app)
    if not argv:
        return False, f"「{app.name}」没有可用的卸载命令，请在系统设置里卸载"
    try:
        r = (runner or subprocess.run)(argv, timeout=3600)
        code = getattr(r, "returncode", 0)
        return (code == 0,
                f"卸载命令已执行（退出码 {code}）：{' '.join(argv)}。"
                "建议接着扫描卸载残留" if code == 0 else
                f"卸载命令退出码 {code}，可能未完成：{' '.join(argv)}")
    except Exception as e:
        return False, f"卸载失败：{e}"


def leftovers_after_uninstall(app: InstalledApp, roots=None,
                              installed_names=None) -> list[Leftover]:
    """卸载后联动扫描：只报与该软件名字/安装目录相关的残留（预览确认后才清）。"""
    items = scan_leftovers(roots=roots, installed_names=installed_names or set(),
                           installed_locations=[], include_registry=False)
    norm = _norm_name(app.name)
    loc = (app.install_location or "").lower()
    out = []
    for it in items:
        s = str(it.path).lower()
        if (norm and norm in _norm_name(it.path.name)) or (loc and s.startswith(loc)):
            out.append(it)
    return out


# ---------- v1.2 定时自动清理（学 CCleaner 定时/BleachBit 命令行；只清安全类别+记日志） ----------
# 自动模式白名单：只允许低风险缓存类，绝不碰用户数据/回收站/中高风险
SAFE_AUTO_CATEGORIES = {"temp", "thumb", "cache", "chrome", "edge", "firefox", "logs"}


@dataclass
class ScheduleConfig:
    enabled: bool = False
    interval_days: int = 7
    time_of_day: str = "03:00"          # HH:MM 本地时间
    categories: list[str] = field(default_factory=lambda: ["temp", "thumb", "cache"])
    last_run: float | None = None       # epoch 秒

    def sanitized(self) -> "ScheduleConfig":
        cats = [c for c in dict.fromkeys(self.categories or [])
                if c in SAFE_AUTO_CATEGORIES]
        try:
            hh, mm = (int(x) for x in str(self.time_of_day).split(":", 1))
            hh, mm = min(max(hh, 0), 23), min(max(mm, 0), 59)
        except (ValueError, AttributeError):
            hh, mm = 3, 0
        return ScheduleConfig(bool(self.enabled),
                              min(max(int(self.interval_days or 7), 1), 365),
                              f"{hh:02d}:{mm:02d}", cats, self.last_run)


def schedule_config_path() -> Path:
    return _home() / ".puppy-cleaner-schedule.json"


def schedule_log_path() -> Path:
    return _home() / ".puppy-cleaner-schedule.log"


def load_schedule(path: Path | None = None) -> ScheduleConfig:
    p = Path(path) if path else schedule_config_path()
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return ScheduleConfig(
            enabled=bool(data.get("enabled")), interval_days=data.get("interval_days", 7),
            time_of_day=str(data.get("time_of_day", "03:00")),
            categories=list(data.get("categories") or []),
            last_run=data.get("last_run")).sanitized()
    except Exception:
        return ScheduleConfig().sanitized()  # 配置损坏用默认，不崩溃


def save_schedule(cfg: ScheduleConfig, path: Path | None = None) -> Path:
    p = Path(path) if path else schedule_config_path()
    cfg = cfg.sanitized()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(cfg.__dict__, ensure_ascii=False, indent=2),
                 encoding="utf-8")
    return p


def _scheduled_today(cfg: ScheduleConfig, now: float) -> float:
    dt = datetime.datetime.fromtimestamp(now)
    hh, mm = (int(x) for x in cfg.sanitized().time_of_day.split(":"))
    return dt.replace(hour=hh, minute=mm, second=0, microsecond=0).timestamp()


def is_schedule_due(cfg: ScheduleConfig, now: float | None = None) -> bool:
    """到期判断：启用 + 到了设定时刻 + 距上次 >= 间隔天数（从未跑过则到点即到期）。"""
    cfg = cfg.sanitized()
    if not cfg.enabled or not cfg.categories:
        return False
    now = time.time() if now is None else now
    if now < _scheduled_today(cfg, now):
        return False
    if cfg.last_run is None:
        return True
    return now - cfg.last_run >= cfg.interval_days * 86400


def next_run_time(cfg: ScheduleConfig, now: float | None = None) -> float | None:
    cfg = cfg.sanitized()
    if not cfg.enabled:
        return None
    now = time.time() if now is None else now
    if is_schedule_due(cfg, now):
        return now  # 已到期
    today = _scheduled_today(cfg, now)
    if cfg.last_run is None:
        return today
    earliest = cfg.last_run + cfg.interval_days * 86400
    cand = today
    while cand < max(now, earliest):
        cand += 86400
    return cand


def run_scheduled_clean(cfg: ScheduleConfig, now: float | None = None,
                        cats: list[JunkCategory] | None = None,
                        config_path: Path | None = None,
                        log_path: Path | None = None,
                        whitelist: list[str] | None = None) -> dict:
    """执行一次定时清理：只清白名单内的低风险类别（进回收站/隔离区），
    写日志并更新 last_run。未到期直接返回 skipped，什么都不删。"""
    cfg = cfg.sanitized()
    now = time.time() if now is None else now
    logp = Path(log_path) if log_path else schedule_log_path()
    stamp = datetime.datetime.fromtimestamp(now).strftime("%Y-%m-%d %H:%M:%S")
    if not is_schedule_due(cfg, now):
        return {"ran": False, "reason": "未到期或未启用", "freed": 0, "removed": 0}
    if has_password():  # v1.3 密码保护开启时定时清理暂停，绝不绕过密码静默删
        return {"ran": False, "reason": "已设置密码保护，定时清理已暂停（请在界面输入密码手动清理）",
                "freed": 0, "removed": 0}
    all_cats = cats if cats is not None else scan_junk()
    chosen = [c for c in all_cats if c.key in cfg.categories
              and c.key in SAFE_AUTO_CATEGORIES and not c.user_data
              and c.risk == "低" and c.size > 0]
    res = clean_categories(chosen, whitelist or load_whitelist())
    cfg.last_run = now
    if config_path is not None:
        save_schedule(cfg, config_path)
    line = (f"[{stamp}] 定时清理 类别={[c.key for c in chosen]} "
            f"删除{res.removed}项 释放约{human(res.freed)} "
            f"保护跳过{res.skipped_protected} 白名单跳过{res.skipped_whitelist}"
            + (f" 错误={res.errors}" if res.errors else ""))
    try:
        logp.parent.mkdir(parents=True, exist_ok=True)
        with logp.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass
    return {"ran": True, "freed": res.freed, "removed": res.removed,
            "categories": [c.key for c in chosen], "log": line,
            "errors": res.errors}


def schedule_os_instructions(cfg: ScheduleConfig) -> str:
    """给出把 schedule-run 挂到系统计划任务的命令（用户自己确认后执行）。"""
    cfg = cfg.sanitized()
    exe = f'"{sys.executable}" -m diskcore.cli schedule-run'
    return (
        "把下面命令挂到系统计划任务即可无人值守（只清安全类别、记日志）：\n"
        f"Windows（管理员终端）: schtasks /Create /TN puppy-cleaner "
        f"/SC DAILY /ST {cfg.time_of_day} /TR \"{exe}\"\n"
        f"Linux/macOS（crontab -e 加一行）: "
        f"{cfg.time_of_day[3:]} {cfg.time_of_day[:2]} * * * {exe}\n"
        "也可以在图形界面「定时清理」页打开程序时自动检查到期。")

# ---------- v1.2 大文件搬移（学 360 C盘搬移/腾讯管家；预览确认+记录+可选快捷方式） ----------
@dataclass
class MoveItem:
    src: Path
    dest: Path
    size: int


@dataclass
class MoveResult:
    moved: list[MoveItem] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    shortcuts: list[Path] = field(default_factory=list)

    @property
    def freed(self) -> int:
        return sum(m.size for m in self.moved)


def plan_move(files, dest_dir: str | Path) -> list[MoveItem]:
    """生成搬移预览计划：同名自动改名 -1/-2，绝不覆盖已有文件。"""
    dest_dir = Path(dest_dir).expanduser()
    taken: set[str] = set()
    plan = []
    for f in files or []:
        src = Path(f.path if isinstance(f, Entry) else f)
        dest = dest_dir / src.name
        n = 1
        while dest.exists() or str(dest).lower() in taken:
            dest = dest_dir / f"{src.stem}-{n}{src.suffix}"
            n += 1
        taken.add(str(dest).lower())
        size, _ = _dir_size(src) if src.exists() else (0, 0)
        plan.append(MoveItem(src, dest, size))
    return plan


def move_files(files, dest_dir: str | Path, confirmed: bool = False,
               leave_shortcut: bool = False,
               record_path: Path | None = None) -> MoveResult:
    """搬移大文件到目标目录。confirmed 必须为 True；系统保护目录不搬；
    目标在源目录内部不搬；每项写记录（默认目标目录下 .puppy-cleaner-moves.jsonl）；
    leave_shortcut 时在原位置留符号链接（Windows 无权限时留 .moved.txt 说明）。"""
    res = MoveResult()
    if not confirmed:
        res.errors.append("未确认，已取消搬移（什么都没动）")
        return res
    dest_dir = Path(dest_dir).expanduser()
    try:
        dest_dir.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        res.errors.append(f"目标目录无法创建：{dest_dir}（{e}）")
        return res
    record = Path(record_path) if record_path else dest_dir / ".puppy-cleaner-moves.jsonl"
    for item in plan_move(files, dest_dir):
        src, dest = item.src, item.dest
        if not src.exists():
            res.skipped.append(f"{src}：不存在，跳过")
            continue
        if is_protected(src):
            res.skipped.append(f"{src}：系统保护目录，不搬")
            continue
        try:
            if dest.resolve() == src.resolve():
                res.skipped.append(f"{src}：已在目标位置，跳过")
                continue
            if src.is_dir() and src.resolve() in dest.resolve().parents:
                res.skipped.append(f"{src}：目标在源目录内部，跳过")
                continue
        except OSError:
            pass
        try:
            shutil.move(str(src), str(dest))
        except OSError as e:
            res.errors.append(f"{src} -> {dest}：{e}")
            continue
        done = MoveItem(src, dest, item.size)
        res.moved.append(done)
        if leave_shortcut:
            try:
                src.symlink_to(dest, target_is_directory=dest.is_dir())
                res.shortcuts.append(src)
            except OSError:
                note = src.with_name(src.name + ".moved.txt")
                try:
                    note.write_text(f"文件已搬移到：{dest}\n", encoding="utf-8")
                    res.shortcuts.append(note)
                except OSError:
                    pass
        try:
            with record.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(
                    {"time": time.strftime("%Y-%m-%d %H:%M:%S"),
                     "from": str(src), "to": str(dest), "size": item.size},
                    ensure_ascii=False) + "\n")
        except OSError:
            pass
    return res


# ---------- v1.2 treemap 块状图（学 WizTree/WinDirStat；squarify 算法自实现） ----------
@dataclass
class Rect:
    x: float
    y: float
    w: float
    h: float
    label: str = ""
    size: int = 0
    path: str = ""


def _worst(row, side: float) -> float:
    if not row or side <= 0:
        return float("inf")
    total = sum(a for _i, a in row)
    if total <= 0:
        return float("inf")
    return max(side * side * max(a for _i, a in row) / (total * total),
               (total * total) / (side * side * min(a for _i, a in row)))


def squarify_layout(items, x: float = 0, y: float = 0,
                    w: float = 100, h: float = 100) -> list[Rect]:
    """squarified treemap 布局：items 为 (label, size[, path]) 列表，
    返回与画布等比的矩形列表（面积与 size 成正比、互不重叠、铺满画布）。
    size<=0 的项忽略；画布宽高<=0 返回 []。"""
    norm = []
    for it in items or []:
        label, size = str(it[0]), float(it[1])
        path = str(it[2]) if len(it) > 2 else ""
        if size > 0:
            norm.append((label, size, path))
    if not norm or w <= 0 or h <= 0:
        return []
    norm.sort(key=lambda t: -t[1])
    total = sum(s for _l, s, _p in norm)
    scale = (w * h) / total
    areas = [(i, s * scale) for i, (_l, s, _p) in enumerate(norm)]
    rects: list[Rect] = []
    cx, cy, cw, ch = float(x), float(y), float(w), float(h)
    row: list[tuple[int, float]] = []

    def layout_row(row):
        nonlocal cx, cy, cw, ch
        row_area = sum(a for _i, a in row)
        if cw <= ch:  # 横排一行，高度 = 面积/宽
            rh = row_area / cw if cw else 0
            rx = cx
            for i, a in row:
                rw = a / rh if rh else 0
                rects.append(Rect(rx, cy, rw, rh, norm[i][0],
                                  int(norm[i][1]), norm[i][2]))
                rx += rw
            cy += rh
            ch -= rh
        else:         # 竖排一列，宽度 = 面积/高
            rw = row_area / ch if ch else 0
            ry = cy
            for i, a in row:
                rh = a / rw if rw else 0
                rects.append(Rect(cx, ry, rw, rh, norm[i][0],
                                  int(norm[i][1]), norm[i][2]))
                ry += rh
            cx += rw
            cw -= rw

    for item in areas:
        side = min(cw, ch)
        if row and _worst(row, side) < _worst(row + [item], side):
            layout_row(row)
            row = [item]
        else:
            row.append(item)
    if row:
        layout_row(row)
    return rects

# ---------- v1.2 文件名搜索（学 Everything 语法；无 MFT 索引，速度如实说明） ----------
@dataclass
class SearchHit:
    path: Path
    size: int
    mtime: float = 0.0
    is_dir: bool = False


def _term_matches(term: str, name_low: str) -> bool:
    if any(c in term for c in "*?["):
        return fnmatch.fnmatch(name_low, term)
    return term in name_low


def search_files(query: str, roots=None, limit: int = 1000,
                 sort: str = "size", include_dirs: bool = True,
                 regex: bool = False
                 ) -> list[SearchHit]:
    """快速文件名搜索：子串或通配符（*.mp4），空格=全部包含，
    !词=排除，| 分隔任一匹配（Everything 式语法）；regex=True 时按
    正则匹配文件名（学 WinDirStat，正则写错抛 ValueError）。
    限定目录遍历，不读 NTFS MFT，整盘搜索比 Everything 慢——如实说明。"""
    if regex:
        q_raw = (query or "").strip()
        if not q_raw:
            return []
        try:
            rx = re.compile(q_raw, re.IGNORECASE)
        except re.error as e:
            raise ValueError(f"正则写错了：{e}") from e
        alternatives = None

        def matches(name: str) -> bool:  # noqa: F811
            return bool(rx.search(name))
        return _search_walk(matches, roots, limit, sort, include_dirs)
    q = (query or "").strip().lower()
    if not q:
        return []
    alternatives = []
    for alt in q.split("|"):
        terms = alt.split()
        pos = [t for t in terms if not t.startswith("!")]
        neg = [t[1:] for t in terms if t.startswith("!") and len(t) > 1]
        if pos or neg:
            alternatives.append((pos, neg))
    if not alternatives:
        return []

    def matches(name: str) -> bool:
        nl = name.lower()
        return any(all(_term_matches(t, nl) for t in pos)
                   and not any(_term_matches(t, nl) for t in neg)
                   for pos, neg in alternatives)

    return _search_walk(matches, roots, limit, sort, include_dirs)


def _search_walk(matches, roots, limit, sort, include_dirs) -> list[SearchHit]:
    hits: list[SearchHit] = []
    for root in (roots or [Path.home()]):
        root = Path(root).expanduser()
        if root.is_file():
            if matches(root.name):
                st = root.stat()
                hits.append(SearchHit(root, st.st_size, st.st_mtime, False))
            continue
        for dirpath, dirnames, filenames in os.walk(
                root, onerror=lambda e: None, followlinks=False):
            if include_dirs:
                for dn in dirnames:
                    if matches(dn):
                        p = Path(dirpath) / dn
                        try:
                            hits.append(SearchHit(p, 0, p.stat().st_mtime, True))
                        except OSError:
                            hits.append(SearchHit(p, 0, 0, True))
            for fn in filenames:
                if matches(fn):
                    p = Path(dirpath) / fn
                    try:
                        st = p.stat()
                        hits.append(SearchHit(p, st.st_size, st.st_mtime, False))
                    except OSError:
                        hits.append(SearchHit(p, 0, 0, False))
    # 文件夹补大小（只算命中的，避免整盘统计）
    for hit in hits:
        if hit.is_dir:
            hit.size, _ = _dir_size(hit.path)
    if sort == "name":
        hits.sort(key=lambda x: x.path.name.lower())
    elif sort == "mtime":
        hits.sort(key=lambda x: -x.mtime)
    else:
        hits.sort(key=lambda x: -x.size)
    return hits[:max(1, int(limit))] if limit else hits


def export_search_csv(hits: list[SearchHit], out: str | Path) -> Path:
    out = Path(out)
    with out.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["类型", "路径", "大小(字节)", "大小", "修改时间"])
        for hit in hits or []:
            w.writerow(["文件夹" if hit.is_dir else "文件", str(hit.path),
                        hit.size, human(hit.size),
                        time.strftime("%Y-%m-%d %H:%M:%S",
                                      time.localtime(hit.mtime)) if hit.mtime else ""])
    return out


def save_scan_snapshot(result: ScanResult, out: str | Path) -> Path:
    """保存扫描快照（文件夹大小），供下次扫描对比。"""
    out = Path(out)
    out.write_text(json.dumps(
        {"root": str(result.root), "total": result.total,
         "time": time.strftime("%Y-%m-%d %H:%M:%S"),
         "dirs": {str(e.path): e.size for e in result.dirs}},
        ensure_ascii=False, indent=2), encoding="utf-8")
    return out


def compare_with_snapshot(snapshot_path: str | Path,
                          new: ScanResult) -> list[tuple[Path, int]]:
    """与旧快照对比，返回变化最大的文件夹 [(路径, 增减字节)]。"""
    data = json.loads(Path(snapshot_path).read_text(encoding="utf-8"))
    old_map = {Path(k): int(v) for k, v in (data.get("dirs") or {}).items()}
    diffs = [(e.path, e.size - old_map.get(e.path, 0)) for e in new.dirs]
    diffs += [(p_, -sz) for p_, sz in old_map.items()
              if p_ not in {e.path for e in new.dirs}]
    diffs.sort(key=lambda x: -abs(x[1]))
    return [d for d in diffs if d[1] != 0]

# ---------- v1.3 文件管理增强（学 WizTree/TreeSize/ncdu：列表内直接操作） ----------
# 映射自「文件管理器」小软件：只做清理场景真正需要的操作，不做全功能文件管理器。
import base64 as _b64
import html as _html
import secrets as _secrets


@dataclass
class FileOpItem:
    src: Path
    dest: Path | None
    size: int
    action: str            # copy / move / trash / rename


@dataclass
class FileOpResult:
    done: list[FileOpItem] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def freed(self) -> int:
        """move/trash 从源位置释放的字节（trash 进回收站后磁盘空间未必立刻增加）。"""
        return sum(i.size for i in self.done if i.action in ("move", "trash"))


def _unique_dest(dest_dir: Path, name: str, taken: set[str]) -> Path:
    dest = dest_dir / name
    stem, suffix = Path(name).stem, Path(name).suffix
    n = 1
    while dest.exists() or str(dest).lower() in taken:
        dest = dest_dir / f"{stem}-{n}{suffix}"
        n += 1
    taken.add(str(dest).lower())
    return dest


def plan_file_operation(paths, action: str, dest_dir=None,
                        new_name: str | None = None) -> list[FileOpItem]:
    """生成文件操作预览计划（只看不动）：copy/move 同名自动改名绝不覆盖；
    trash 进回收站/隔离区；rename 只允许单个文件改同目录新名（不许带路径分隔符）。"""
    if action not in ("copy", "move", "trash", "rename"):
        raise ValueError(f"不支持的操作：{action}")
    srcs = [Path(p.path if isinstance(p, (Entry, SearchHit)) else p)
            for p in (paths or [])]
    if action == "rename":
        if len(srcs) != 1:
            raise ValueError("重命名一次只能选一个文件")
        name = (new_name or "").strip()
        if not name or name in (".", "..") or "/" in name or "\\" in name:
            raise ValueError("新名字不能为空，也不能带路径分隔符")
        src = srcs[0]
        size, _ = (0, 0) if is_protected(src) else (_dir_size(src) if src.exists() else (0, 0))
        return [FileOpItem(src, src.parent / name, size, action)]
    taken: set[str] = set()
    plan = []
    for src in srcs:
        # 保护目录绝不遍历算大小：Windows System32 体积大且多无权限，遍历会卡死/报错；
        # execute 阶段会直接拦截，这里大小记 0 即可。
        size, _ = (0, 0) if is_protected(src) else (_dir_size(src) if src.exists() else (0, 0))
        dest = None
        if action in ("copy", "move"):
            if not dest_dir:
                raise ValueError("复制/移动需要目标目录")
            dest = _unique_dest(Path(dest_dir).expanduser(), src.name, taken)
        plan.append(FileOpItem(src, dest, size, action))
    return plan


def execute_file_operation(paths, action: str, dest_dir=None,
                           new_name: str | None = None, confirmed: bool = False,
                           whitelist: list[str] | None = None) -> FileOpResult:
    """执行文件操作。confirmed 必须为 True（调用方先预览确认），绝不静默执行；
    系统保护目录不移动/不删/不改名，目标在保护目录不写入，白名单不移动/不删/不改名
    （复制是只读源文件，允许复制白名单/保护目录文件出来，但目标仍受保护检查）。"""
    res = FileOpResult()
    if not confirmed:
        res.errors.append("未确认，已取消操作（什么都没动）")
        return res
    try:
        plan = plan_file_operation(paths, action, dest_dir, new_name)
    except ValueError as e:
        res.errors.append(str(e))
        return res
    if action in ("copy", "move") and dest_dir:
        try:
            Path(dest_dir).expanduser().mkdir(parents=True, exist_ok=True)
        except OSError as e:
            res.errors.append(f"目标目录无法创建：{dest_dir}（{e}）")
            return res
    for item in plan:
        src, dest = item.src, item.dest
        if not src.exists() and not src.is_symlink():
            res.skipped.append(f"{src}：不存在，跳过")
            continue
        if action != "copy" and is_protected(src):
            res.skipped.append(f"{src}：系统保护目录，不{ {'move':'移动','trash':'删除','rename':'改名'}[action] }")
            continue
        if action != "copy" and _whitelisted(src, whitelist or []):
            res.skipped.append(f"{src}：在白名单里，不动")
            continue
        if dest is not None:
            if is_protected(dest.parent) and action != "rename":
                res.skipped.append(f"{dest}：目标在系统保护目录，不写入")
                continue
            try:
                if dest.exists() and dest.resolve() == src.resolve():
                    res.skipped.append(f"{src}：已在目标位置，跳过")
                    continue
                if src.is_dir() and not src.is_symlink() \
                        and src.resolve() in dest.resolve().parents:
                    res.skipped.append(f"{src}：目标在源目录内部，跳过")
                    continue
            except OSError:
                pass
            if action == "rename" and dest.exists():
                res.skipped.append(f"{dest}：新名字已被占用，不覆盖")
                continue
        try:
            if action == "copy":
                if src.is_dir() and not src.is_symlink():
                    shutil.copytree(src, dest)
                else:
                    shutil.copy2(src, dest, follow_symlinks=False)
            elif action == "move":
                shutil.move(str(src), str(dest))
            elif action == "rename":
                src.rename(dest)
            elif action == "trash":
                if not send_to_trash(src):
                    raise OSError("移入回收站失败")
            res.done.append(item)
        except OSError as e:
            res.errors.append(f"{src}：{e}")
    return res


def reveal_command(path) -> list[str]:
    """在系统文件管理器里定位文件（学 WizTree 右键打开所在位置）。只生成命令。"""
    p = Path(path).expanduser()
    sysname = platform.system()
    if sysname == "Windows":
        return ["explorer", f"/select,{p}"]
    if sysname == "Darwin":
        return ["open", "-R", str(p)]
    return ["xdg-open", str(p.parent if p.is_file() else p)]


# ---------- v1.3 清理前后对比报告（截图式报告：可保存文本/HTML + 一键复制） ----------
@dataclass
class CleanReport:
    title: str = "清理报告"
    created: str = ""
    before: dict = field(default_factory=dict)   # 类别/目录 -> 字节
    after: dict = field(default_factory=dict)
    freed: int = 0
    removed: int = 0
    items: list[str] = field(default_factory=list)
    notes: str = ""
    disk_free_before: int | None = None
    disk_free_after: int | None = None

    @property
    def before_total(self) -> int:
        return sum(self.before.values())

    @property
    def after_total(self) -> int:
        return sum(self.after.values())


def _to_size_dict(obj) -> dict:
    if not obj:
        return {}
    if isinstance(obj, dict):
        return {str(k): int(v) for k, v in obj.items()}
    out = {}
    for c in obj:  # JunkCategory / Entry 列表
        name = getattr(c, "name", None) or str(getattr(c, "path", c))
        out[str(name)] = int(getattr(c, "size", 0))
    return out


def build_clean_report(before=None, after=None, result: CleanResult | None = None,
                       title: str = "清理前后对比报告", items=None,
                       notes: str = "", disk_free_before=None,
                       disk_free_after=None) -> CleanReport:
    """组装清理前后报告：before/after 可为 {名称:字节} 或垃圾类别列表；
    freed/removed 优先用真实 CleanResult，不虚报。"""
    return CleanReport(
        title=title, created=time.strftime("%Y-%m-%d %H:%M:%S"),
        before=_to_size_dict(before), after=_to_size_dict(after),
        freed=int(result.freed) if result else 0,
        removed=int(result.removed) if result else 0,
        items=list(items or []), notes=notes,
        disk_free_before=disk_free_before, disk_free_after=disk_free_after)


def _report_rows(r: CleanReport) -> list[tuple[str, int, int, int]]:
    keys = sorted(set(r.before) | set(r.after),
                  key=lambda k: -max(r.before.get(k, 0), r.after.get(k, 0)))
    return [(k, r.before.get(k, 0), r.after.get(k, 0),
             r.after.get(k, 0) - r.before.get(k, 0)) for k in keys]


def report_to_text(r: CleanReport) -> str:
    """纯文本报告（可一键复制到剪贴板/发给别人看）。"""
    lines = [f"🐶 {APP_NAME} v{VERSION} · {r.title}", f"生成时间：{r.created}", ""]
    lines.append(f"清理前合计：{human(r.before_total)}")
    lines.append(f"清理后合计：{human(r.after_total)}")
    lines.append(f"实际清理：{r.removed} 项，移入回收站/隔离区约 {human(r.freed)}"
                 "（清空回收站后磁盘空间才真正增加，可找回）")
    if r.disk_free_before is not None and r.disk_free_after is not None:
        delta = r.disk_free_after - r.disk_free_before
        lines.append(f"磁盘可用空间：{human(r.disk_free_before)} → "
                     f"{human(r.disk_free_after)}（{'+' if delta >= 0 else '-'}{human(abs(delta))}）")
    lines += ["", "前后对比（清理前 → 清理后）："]
    for name, b, a, d in _report_rows(r):
        lines.append(f"  {name}：{human(b)} → {human(a)}"
                     f"（{'-' if d < 0 else '+'}{human(abs(d))}）")
    if r.items:
        lines += ["", "处理明细："] + [f"  {i}" for i in r.items]
    if r.notes:
        lines += ["", f"备注：{r.notes}"]
    lines += ["", "无广告 · 无捆绑 · 删除进回收站可找回 · 系统目录与白名单受保护"]
    return "\n".join(lines) + "\n"


def report_to_html(r: CleanReport) -> str:
    """自包含 HTML 报告（无外链、无脚本，可保存/打印/截图分享）。"""
    rows = ""
    top = max([max(b, a) for _n, b, a, _d in _report_rows(r)] or [1])
    for name, b, a, d in _report_rows(r):
        rows += (f"<tr><td>{_html.escape(name)}</td><td>{human(b)}</td>"
                 f"<td>{human(a)}</td><td class='{'down' if d < 0 else ''}'>"
                 f"{'-' if d < 0 else '+'}{human(abs(d))}</td>"
                 f"<td class='barcell'><div class='bar' style='width:{a / top * 100:.1f}%'></div></td></tr>")
    items = "".join(f"<li>{_html.escape(i)}</li>" for i in r.items)
    disk = ""
    if r.disk_free_before is not None and r.disk_free_after is not None:
        delta = r.disk_free_after - r.disk_free_before
        disk = (f"<p>磁盘可用空间：{human(r.disk_free_before)} → "
                f"{human(r.disk_free_after)}（{'+' if delta >= 0 else '-'}{human(abs(delta))}）</p>")
    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>{_html.escape(r.title)} - {APP_NAME}</title>
<style>body{{font-family:'Microsoft YaHei UI',sans-serif;margin:32px;color:#1c2430;background:#f4f6fa}}
.card{{background:#fff;border-radius:12px;padding:24px;max-width:860px;margin:auto;box-shadow:0 2px 12px #0002}}
h1{{font-size:20px}} .big{{font-size:28px;color:#1d9e6c;font-weight:700}}
table{{width:100%;border-collapse:collapse}} td,th{{padding:7px 8px;border-bottom:1px solid #e3e9f2;text-align:left}}
.down{{color:#1d9e6c;font-weight:700}} .barcell{{width:28%}}
.bar{{height:10px;background:#2f7cf6;border-radius:5px;min-width:2px}}
.muted{{color:#5b6b7f;font-size:13px}}</style></head><body><div class="card">
<h1>🐶 {APP_NAME} v{VERSION} · {_html.escape(r.title)}</h1>
<p class="muted">生成时间：{_html.escape(r.created)}</p>
<p>清理前合计 <b>{human(r.before_total)}</b> → 清理后合计 <b>{human(r.after_total)}</b></p>
<p class="big">释放约 {human(r.freed)}（{r.removed} 项）</p>
<p class="muted">文件移入回收站/隔离区可找回；清空回收站后磁盘空间才真正增加。</p>{disk}
<table><tr><th>类别</th><th>清理前</th><th>清理后</th><th>变化</th><th>清理后占比条</th></tr>{rows}</table>
{f'<h2>处理明细</h2><ul>{items}</ul>' if items else ''}
{f'<p>备注：{_html.escape(r.notes)}</p>' if r.notes else ''}
<p class="muted">无广告 · 无捆绑 · 无弹窗 · 系统目录与白名单受保护</p>
</div></body></html>
"""


def save_report(r: CleanReport, out) -> Path:
    """按扩展名保存报告：.html/.htm 存 HTML，其余存纯文本。"""
    out = Path(out).expanduser()
    out.parent.mkdir(parents=True, exist_ok=True)
    text = report_to_html(r) if out.suffix.lower() in (".html", ".htm") \
        else report_to_text(r)
    out.write_text(text, encoding="utf-8")
    return out


# ---------- v1.3 密码箱式保护（学火绒密码保护：锁白名单修改与执行清理） ----------
# 诚实说明：本地 PBKDF2 哈希只防「顺手改设置/误删」，防不住能直接读写
# 用户目录的人（删掉锁文件即可重置）。它不是加密保险箱，不存任何其他密码。
_PBKDF2_ITERATIONS = 210_000


def lock_path() -> Path:
    return _home() / ".puppy-cleaner-lock.json"


def whitelist_path() -> Path:
    return _home() / ".puppy-cleaner-whitelist.txt"


def has_password(path: Path | None = None) -> bool:
    p = Path(path) if path else lock_path()
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return bool(data.get("hash") and data.get("salt"))
    except Exception:
        return False


def _hash_password(password: str, salt: bytes, iterations: int) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"),
                               salt, iterations)


def verify_password(password: str | None, path: Path | None = None) -> bool:
    """未设密码时恒为 True（不设防）；设了则必须对上。"""
    p = Path(path) if path else lock_path()
    if not has_password(p):
        return True
    if not password:
        return False
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        salt = _b64.b64decode(data["salt"])
        expected = _b64.b64decode(data["hash"])
        got = _hash_password(password, salt, int(data.get("iterations")
                                                  or _PBKDF2_ITERATIONS))
        return _secrets.compare_digest(got, expected)
    except Exception:
        return False


def set_password(new_password: str, current_password: str | None = None,
                 path: Path | None = None) -> tuple[bool, str]:
    """设置/修改保护密码（只存盐+PBKDF2 哈希，绝不存明文）。"""
    p = Path(path) if path else lock_path()
    if not new_password or len(new_password) < 4:
        return False, "密码至少 4 位（建议 6 位以上，别用生日）"
    if has_password(p) and not verify_password(current_password, p):
        return False, "当前密码不对，未修改"
    salt = os.urandom(16)
    data = {"algo": "pbkdf2-sha256", "iterations": _PBKDF2_ITERATIONS,
            "salt": _b64.b64encode(salt).decode(),
            "hash": _b64.b64encode(
                _hash_password(new_password, salt, _PBKDF2_ITERATIONS)).decode(),
            "created": time.strftime("%Y-%m-%d %H:%M:%S")}
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        os.chmod(p, 0o600)
    except OSError:
        pass
    return True, ("保护密码已设置：修改白名单、执行清理前需验证。"
                  "注意：这是本地哈希，只防顺手改动，防不住能读写你用户目录的人")


def remove_password(password: str | None, path: Path | None = None) -> tuple[bool, str]:
    p = Path(path) if path else lock_path()
    if not has_password(p):
        return True, "本来就没有设置密码"
    if not verify_password(password, p):
        return False, "密码不对，未解除保护"
    try:
        p.unlink()
    except OSError as e:
        return False, f"解除失败：{e}"
    return True, "密码保护已解除"


def check_password_gate(password: str | None = None,
                        path: Path | None = None) -> tuple[bool, str]:
    """执行清理/改白名单前的统一闸门。"""
    if not has_password(path):
        return True, ""
    if verify_password(password, path):
        return True, ""
    return False, "已设置密码保护，密码不对或未输入，操作已取消（什么都没动）"


def save_whitelist(entries, path: Path | None = None,
                   password: str | None = None,
                   lock: Path | None = None) -> Path:
    """保存白名单（每行一条路径/通配符）。设了密码则必须验证，防被顺手改掉保护。"""
    ok, msg = check_password_gate(password, lock)
    if not ok:
        raise PermissionError(msg)
    p = Path(path) if path else whitelist_path()
    clean = [str(e).strip() for e in (entries or []) if str(e).strip()]
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("# 小狗磁盘清理白名单：以下路径/通配符永不清理\n"
                 + "\n".join(clean) + ("\n" if clean else ""), encoding="utf-8")
    return p


def add_whitelist(entry: str, path: Path | None = None,
                  password: str | None = None, lock: Path | None = None) -> list[str]:
    entries = load_whitelist(path)
    if entry.strip() and entry.strip() not in entries:
        entries.append(entry.strip())
    save_whitelist(entries, path, password, lock)
    return entries


def remove_whitelist(entry: str, path: Path | None = None,
                     password: str | None = None, lock: Path | None = None) -> list[str]:
    entries = [e for e in load_whitelist(path) if e != entry.strip()]
    save_whitelist(entries, path, password, lock)
    return entries


# ---------- v1.3 清理日志笔记（映射「笔记」：只记清理相关的事，不做通用笔记软件） ----------
def notes_path() -> Path:
    return _home() / ".puppy-cleaner-notes.txt"


def append_note(text: str, path: Path | None = None) -> Path:
    """追加一条带时间戳的清理笔记/日志。"""
    p = Path(path) if path else notes_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    with p.open("a", encoding="utf-8") as f:
        f.write(f"[{stamp}] {str(text).strip()}\n")
    return p


def load_notes(path: Path | None = None, limit: int = 200) -> list[str]:
    p = Path(path) if path else notes_path()
    if not p.exists():
        return []
    lines = [l.rstrip("\n") for l in
             p.read_text(encoding="utf-8", errors="ignore").splitlines() if l.strip()]
    return lines[-max(1, int(limit)):]


# ---------- v1.4 深度分析：文件类型/年龄统计（学 WinDirStat/TreeSize/FolderSizes） ----------
_EXT_CATEGORIES = {
    "视频": {".mp4", ".mkv", ".avi", ".mov", ".wmv", ".flv", ".webm", ".m4v", ".ts", ".rmvb"},
    "图片": {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".svg", ".heic", ".tiff", ".raw", ".psd"},
    "音频": {".mp3", ".flac", ".wav", ".aac", ".ogg", ".m4a", ".ape", ".wma"},
    "文档": {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".txt", ".md", ".csv", ".epub"},
    "压缩包": {".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz", ".iso", ".dmg"},
    "安装包/程序": {".exe", ".msi", ".apk", ".deb", ".rpm", ".appimage", ".dll", ".so", ".dylib"},
    "代码": {".py", ".js", ".ts", ".java", ".c", ".cpp", ".h", ".go", ".rs", ".html", ".css", ".json", ".xml"},
    "数据库/虚拟机": {".db", ".sqlite", ".vmdk", ".vdi", ".qcow2", ".ova", ".bak"},
}


def ext_category(ext: str) -> str:
    ext = (ext or "").lower()
    for name, exts in _EXT_CATEGORIES.items():
        if ext in exts:
            return name
    return "其他" if ext else "无扩展名"


@dataclass
class TypeStat:
    ext: str
    category: str
    size: int
    count: int


def _files_of(root_or_result) -> list[Entry]:
    if isinstance(root_or_result, ScanResult):
        return root_or_result.files
    return scan(root_or_result).files


def file_type_stats(root_or_result, top: int = 30) -> list[TypeStat]:
    """按扩展名统计占用（WinDirStat 式文件类型列表）。只看不删。"""
    agg: dict[str, list[int]] = {}
    for f in _files_of(root_or_result):
        ext = f.path.suffix.lower() or "(无扩展名)"
        a = agg.setdefault(ext, [0, 0])
        a[0] += f.size; a[1] += 1
    out = [TypeStat(ext, ext_category("" if ext == "(无扩展名)" else ext), v[0], v[1])
           for ext, v in agg.items()]
    out.sort(key=lambda x: -x.size)
    return out[:top] if top else out


def category_stats(root_or_result) -> list[TypeStat]:
    """按大类（视频/图片/文档…）统计占用。只看不删。"""
    agg: dict[str, list[int]] = {}
    for f in _files_of(root_or_result):
        cat = ext_category(f.path.suffix.lower())
        a = agg.setdefault(cat, [0, 0])
        a[0] += f.size; a[1] += 1
    out = [TypeStat("", cat, v[0], v[1]) for cat, v in agg.items()]
    out.sort(key=lambda x: -x.size)
    return out


AGE_BUCKETS = [(7, "最近7天"), (30, "7–30天"), (90, "1–3个月"),
               (365, "3个月–1年"), (None, "1年以上")]


def age_stats(root_or_result, now: float | None = None) -> list[dict]:
    """按修改时间分桶统计占用（学 FolderSizes/TreeSize 年龄报告）。只看不删。"""
    now = time.time() if now is None else now
    buckets = [{"label": label, "size": 0, "count": 0} for _d, label in AGE_BUCKETS]
    for f in _files_of(root_or_result):
        try:
            age_days = max(0.0, (now - f.path.stat().st_mtime) / 86400)
        except OSError:
            continue
        for i, (limit, _label) in enumerate(AGE_BUCKETS):
            if limit is None or age_days <= limit:
                buckets[i]["size"] += f.size
                buckets[i]["count"] += 1
                break
    return buckets


def export_scan_json(result: ScanResult, out: str | Path, top: int = 1000) -> Path:
    """导出扫描 JSON 报告（学 WinDirStat/gdu 的 JSON 导出，可给脚本二次处理）。"""
    data = {
        "app": EN_NAME, "version": VERSION, "root": str(result.root),
        "total": result.total, "elapsed": round(result.elapsed, 2),
        "errors": result.errors,
        "dirs": [{"path": str(e.path), "size": e.size, "files": e.files}
                 for e in result.dirs[:top]],
        "files": [{"path": str(e.path), "size": e.size} for e in result.files[:top]],
        "types": [{"ext": t.ext, "category": t.category, "size": t.size,
                   "count": t.count} for t in file_type_stats(result, top=0)],
        "categories": [{"category": t.category, "size": t.size, "count": t.count}
                       for t in category_stats(result)],
        "ages": age_stats(result),
    }
    out = Path(out)
    out.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return out


# ---------- v1.4 通用安全清理路径（预览确认后进回收站/隔离区） ----------
def clean_paths(paths, whitelist: list[str] | None = None,
                confirmed: bool = False) -> CleanResult:
    """批量清理给定路径：未确认什么都不删；系统保护目录/白名单/用户数据标记
    目录一律跳过；删除进回收站/隔离区可找回。供空文件/开发产物/重复副本共用。"""
    res = CleanResult()
    if not confirmed:
        res.errors.append("未确认，已取消清理（什么都没删）")
        return res
    for raw in paths or []:
        p = Path(raw.path if isinstance(raw, (Entry, SearchHit)) else raw)
        if not p.exists() and not p.is_symlink():
            continue
        # 用户明确选中的路径可清（包括文档/桌面里的重复文件），但系统保护目录、
        # 家目录本身及其祖先、磁盘根目录永远不碰
        try:
            rp, home = p.resolve(), _home().resolve()
        except OSError:
            rp, home = p.absolute(), _home().absolute()
        if is_protected(p) or rp == home or rp in home.parents or rp.parent == rp:
            res.skipped_protected += 1
            continue
        if _whitelisted(p, whitelist or []):
            res.skipped_whitelist += 1
            continue
        size, _ = _dir_size(p)
        try:
            if not send_to_trash(p):
                raise OSError("移入回收站失败")
            res.freed += size
            res.removed += 1
        except OSError as e:
            res.errors.append(f"{p}: {e}")
    return res


# ---------- v1.4 空文件夹/0字节/失效链接（学 Czkawka/Glary） ----------
@dataclass
class ClutterItem:
    path: Path
    kind: str            # 空文件夹 / 0字节文件 / 失效链接 / 失效快捷方式
    size: int
    reason: str


def scan_clutter(root: str | Path) -> list[ClutterItem]:
    """扫描空文件夹（整棵子树无文件，只报最外层）、0 字节文件、
    失效符号链接、失效快捷方式。只看不删；不进 .git 内部。"""
    root = Path(root).expanduser()
    out: list[ClutterItem] = []
    if not root.is_dir():
        return out
    dir_has_file: dict[Path, bool] = {}
    all_dirs: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root, onerror=lambda e: None,
                                                followlinks=False):
        d = Path(dirpath)
        if ".git" in dirnames:
            dirnames.remove(".git")
        # 失效符号链接（文件或目录链接都查）
        for name in list(dirnames) + list(filenames):
            p = d / name
            if p.is_symlink() and not p.exists():
                out.append(ClutterItem(p, "失效链接", 0,
                                       f"链接指向的目标已不存在：{os.readlink(p)}"))
        dirnames[:] = [n for n in dirnames if not (d / n).is_symlink()]
        all_dirs.append(d)
        has = False
        for fn in filenames:
            p = d / fn
            if p.is_symlink():
                has = True
                continue
            has = True
            try:
                if p.stat().st_size == 0:
                    out.append(ClutterItem(p, "0字节文件", 0, "文件大小为 0，可能是残留/失败下载"))
                elif p.suffix.lower() in (".lnk", ".desktop"):
                    target = _shortcut_target(p)
                    if target is not None and not target.exists():
                        out.append(ClutterItem(p, "失效快捷方式", p.stat().st_size,
                                               f"快捷方式指向的程序已不存在：{target}"))
            except OSError:
                pass
        dir_has_file[d] = has
    # 自底向上汇总：子树无任何文件 = 空树
    for d in sorted(all_dirs, key=lambda p: -len(p.parts)):
        if not dir_has_file.get(d) and any(
                dir_has_file.get(c) for c in all_dirs if c.parent == d):
            dir_has_file[d] = True
    empty = [d for d in all_dirs if d != root and not dir_has_file.get(d)]
    empty_set = set(empty)
    for d in sorted(empty):
        if d.parent in empty_set:
            continue  # 只报最外层，清它整棵一起走，不重复计数
        out.append(ClutterItem(d, "空文件夹", 0, "文件夹（连同子文件夹）里没有任何文件"))
    out.sort(key=lambda x: (x.kind, str(x.path)))
    return out


# ---------- v1.4 开发缓存与项目产物（学 ClearDisk/diskreap/Sweep/BleachBit 规则透明） ----------
@dataclass
class DevArtifact:
    path: Path
    kind: str
    size: int
    count: int
    risk: str            # 低=可再生缓存 / 中=重下/重建成本高，默认不勾
    regen: str           # 删后怎么恢复
    evidence: str        # 凭什么判定是产物（标记文件）
    age_days: float = 0.0


# 目录名 -> (类型, 风险, 同级标记文件(任一存在即可, 空=无需标记), 恢复方式)
_DEV_ARTIFACT_RULES = {
    "node_modules": ("Node 依赖", "低", ["package.json"], "npm/pnpm/yarn install 重新安装"),
    "__pycache__": ("Python 字节码缓存", "低", [], "运行 Python 时自动重建"),
    ".pytest_cache": ("pytest 缓存", "低", [], "跑测试时自动重建"),
    ".mypy_cache": ("mypy 缓存", "低", [], "跑 mypy 时自动重建"),
    ".ruff_cache": ("ruff 缓存", "低", [], "跑 ruff 时自动重建"),
    ".next": ("Next.js 构建产物", "低", ["package.json"], "重新 build"),
    ".nuxt": ("Nuxt 构建产物", "低", ["package.json"], "重新 build"),
    ".turbo": ("Turborepo 缓存", "低", ["package.json"], "自动重建"),
    ".parcel-cache": ("Parcel 缓存", "低", ["package.json"], "自动重建"),
    ".vite": ("Vite 缓存", "低", ["package.json"], "自动重建"),
    ".angular": ("Angular 缓存", "低", ["package.json", "angular.json"], "自动重建"),
    ".svelte-kit": ("SvelteKit 产物", "低", ["package.json"], "重新 build"),
    "target": ("Rust/Maven 构建产物", "中", ["Cargo.toml", "pom.xml"], "cargo/mvn 重新构建（耗时）"),
    "pods": ("CocoaPods 依赖", "中", ["Podfile"], "pod install 重新下载"),
    ".gradle": ("Gradle 项目缓存", "中", ["build.gradle", "build.gradle.kts",
                                          "settings.gradle", "settings.gradle.kts"],
                "gradle 重新构建（可能重下载）"),
    ".terraform": ("Terraform 工作目录", "中", [], "terraform init（注意别删状态文件）"),
    "dist": ("构建输出 dist", "中", ["package.json", "pyproject.toml", "Cargo.toml"],
             "重新 build；确认里面没有要发布的文件"),
    "build": ("构建输出 build", "中", ["package.json", "pyproject.toml", "CMakeLists.txt",
                                       "build.gradle", "build.gradle.kts"],
              "重新 build；确认里面没有要保留的文件"),
    "vendor": ("依赖 vendor", "中", ["composer.json", "go.mod"],
               "composer install / go mod download"),
    "bin": (".NET 构建输出 bin", "中", [], "重新 build（仅限有 .csproj 的目录）"),
    "obj": (".NET 构建中间 obj", "中", [], "重新 build（仅限有 .csproj 的目录）"),
}


def scan_dev_artifacts(root: str | Path, min_mb: float = 0) -> list[DevArtifact]:
    """扫描项目里的可再生开发产物。通用名（build/dist/target/vendor/bin/obj）
    必须有同级项目标记文件才判定，裸文件夹绝不误报。只看不删。"""
    root = Path(root).expanduser()
    out: list[DevArtifact] = []
    if not root.is_dir():
        return out
    now = time.time()
    for dirpath, dirnames, _filenames in os.walk(root, onerror=lambda e: None,
                                                 followlinks=False):
        d = Path(dirpath)
        if ".git" in dirnames:
            dirnames.remove(".git")
        keep = []
        for name in dirnames:
            p = d / name
            if p.is_symlink():
                continue
            rule = _DEV_ARTIFACT_RULES.get(name.lower())
            evidence = ""
            if name in (".venv", "venv") and (p / "pyvenv.cfg").exists():
                rule = ("Python 虚拟环境", "中", [], "重建虚拟环境并重装依赖（耗时）")
                evidence = "含 pyvenv.cfg"
            elif rule:
                _kind, _risk, markers, _regen = rule
                if name.lower() in ("bin", "obj"):
                    if not list(d.glob("*.csproj")) and not list(d.glob("*.sln")):
                        rule = None
                    else:
                        evidence = "同级有 .csproj/.sln"
                elif name.lower() == ".terraform":
                    if not list(d.glob("*.tf")):
                        rule = None
                    else:
                        evidence = "同级有 .tf 文件"
                elif markers:
                    hit = [m for m in markers if (d / m).exists()]
                    if not hit:
                        rule = None
                    else:
                        evidence = f"同级有 {hit[0]}"
                else:
                    evidence = "目录名即缓存约定"
            if rule:
                kind, risk, _m, regen = rule
                size, count = _dir_size(p)
                if size >= min_mb * 1024 * 1024:
                    try:
                        age = max(0.0, (now - p.stat().st_mtime) / 86400)
                    except OSError:
                        age = 0.0
                    out.append(DevArtifact(p, kind, size, count, risk, regen,
                                           evidence, age))
                # 产物目录内部不再深入（避免 node_modules 里套娃重复报）
            else:
                keep.append(name)
        dirnames[:] = keep
    out.sort(key=lambda x: -x.size)
    return out


def dev_cache_definitions(home: Path | None = None):
    """全局开发工具缓存（包管理器缓存等）。返回 scan_junk 可用的定义元组。
    风险：低=删后自动重下/重建；中=重下载量大或含工具链，默认不勾。"""
    h = Path(home) if home else _home()
    local = _appdata_dir("LOCALAPPDATA", h / "AppData/Local", h) \
        if platform.system() == "Windows" else h / ".cache"
    roaming = _appdata_dir("APPDATA", h / "AppData/Roaming", h) \
        if platform.system() == "Windows" else h / ".config"
    defs = [
        ("dev-pip", "pip 缓存", "Python 包下载缓存，删后需要时重新下载", "低",
         [local / "pip/Cache", h / ".cache/pip"], False),
        ("dev-npm", "npm 缓存", "npm 包缓存 _cacache，删后重新下载", "低",
         [h / ".npm/_cacache"], False),
        ("dev-yarn", "Yarn 缓存", "Yarn 包缓存，删后重新下载", "低",
         [h / ".cache/yarn", local / "Yarn/Cache"], False),
        ("dev-pnpm", "pnpm 存储", "pnpm 全局存储，删后所有项目要重装依赖", "中",
         [h / ".local/share/pnpm/store", local / "pnpm/store",
          h / "Library/pnpm/store"], False),
        ("dev-cargo", "Cargo 缓存", "Rust crate 下载缓存，删后重新下载", "低",
         [h / ".cargo/registry/cache", h / ".cargo/git"], False),
        ("dev-go", "Go 构建缓存", "Go 编译缓存，删后重新编译", "低",
         [h / ".cache/go-build", local / "go-build"], False),
        ("dev-gradle", "Gradle 全局缓存", "Gradle 依赖/构建缓存，重下载量大", "中",
         [h / ".gradle/caches"], False),
        ("dev-maven", "Maven 本地仓库", ".m2 依赖仓库，重下载量大", "中",
         [h / ".m2/repository"], False),
        ("dev-nuget", "NuGet 缓存", ".NET 包缓存，删后重新下载", "低",
         [h / ".nuget/packages"], False),
        ("dev-uv", "uv 缓存", "uv Python 包缓存，删后重新下载", "低",
         [h / ".cache/uv", local / "uv/cache"], False),
        ("dev-composer", "Composer 缓存", "PHP 包缓存，删后重新下载", "低",
         [h / ".cache/composer", local / "Composer"], False),
        ("dev-vscode", "VS Code 缓存", "编辑器缓存 CachedData/Cache（不动扩展和设置）", "低",
         [roaming / "Code/Cache", roaming / "Code/CachedData"], False),
    ]
    if platform.system() == "Darwin":
        defs.append(("dev-xcode", "Xcode DerivedData", "Xcode 构建缓存，删后重新编译", "低",
                     [h / "Library/Developer/Xcode/DerivedData"], False))
        defs.append(("dev-brew", "Homebrew 缓存", "brew 下载缓存，删后重新下载", "低",
                     [h / "Library/Caches/Homebrew"], False))
    return defs


def scan_dev_caches(home: Path | None = None) -> list[JunkCategory]:
    """扫描全局开发缓存（只看不删，清理走 clean_categories 预览确认）。"""
    return scan_junk(dev_cache_definitions(home))


# ---------- v1.4 隔离区管理：列表/恢复/过期清理（学回收站可找回 + 火绒隔离区） ----------
@dataclass
class QuarantineItem:
    path: Path                 # 隔离区里的实际路径
    original: str | None       # 原路径（旧版本隔离的没有记录，为 None）
    size: int
    count: int
    batch: str
    trashed_at: float = 0.0


def list_quarantine() -> list[QuarantineItem]:
    """列隔离区内容（只看不动）。Windows 系统回收站里的不在此列，请去系统回收站恢复。"""
    base = quarantine_dir()
    out: list[QuarantineItem] = []
    if not base.is_dir():
        return out
    for batch_dir in sorted(base.iterdir()):
        if not batch_dir.is_dir():
            continue
        manifest: dict[str, dict] = {}
        mf = batch_dir / QUARANTINE_MANIFEST
        if mf.exists():
            for line in mf.read_text(encoding="utf-8", errors="ignore").splitlines():
                try:
                    rec = json.loads(line)
                    manifest[rec["stored"]] = rec
                except Exception:
                    continue
        for child in sorted(batch_dir.iterdir()):
            if child.name == QUARANTINE_MANIFEST:
                continue
            size, count = _dir_size(child)
            rec = manifest.get(child.name, {})
            out.append(QuarantineItem(
                child, rec.get("original"), size, count, batch_dir.name,
                float(rec.get("time") or _safe_mtime(child))))
    out.sort(key=lambda x: -x.trashed_at)
    return out


def _inside_quarantine(p: Path) -> bool:
    try:
        return quarantine_dir().resolve() in p.resolve().parents
    except OSError:
        return False


def restore_quarantine(items, confirmed: bool = False,
                       dest_dir: str | Path | None = None) -> CleanResult:
    """把隔离项恢复到原路径（或指定目录）：未确认不动；同名不覆盖自动改名；
    原路径在系统保护目录则跳过；没有原路径记录且没给目标目录则跳过并说明。"""
    res = CleanResult()
    if not confirmed:
        res.errors.append("未确认，已取消恢复（什么都没动）")
        return res
    for item in items or []:
        src = Path(item.path if isinstance(item, QuarantineItem) else item)
        original = getattr(item, "original", None)
        if not _inside_quarantine(src) or not os.path.lexists(src):
            res.errors.append(f"{src}：不在隔离区或已不存在，跳过")
            continue
        if dest_dir:
            dest = Path(dest_dir).expanduser() / src.name
        elif original:
            dest = Path(original)
        else:
            res.errors.append(f"{src.name}：旧版本隔离的，没有原路径记录，"
                              "请指定恢复到的目录")
            continue
        if is_protected(dest.parent):
            res.skipped_protected += 1
            res.errors.append(f"{dest}：原位置在系统保护目录，不恢复")
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists():
            dest = _unique_dest(dest.parent, dest.name, set())
        size, _ = _dir_size(src)
        try:
            shutil.move(str(src), str(dest))
            res.freed += size  # 此处 freed 表示恢复的字节数
            res.removed += 1
        except OSError as e:
            res.errors.append(f"{src}: {e}")
    return res


def purge_quarantine(older_than_days: float | None = None,
                     confirmed: bool = False) -> CleanResult:
    """永久删除隔离区旧项真正释放空间：未确认不动；只删隔离区内部；
    older_than_days=None 表示全部。调用方必须先预览清单。"""
    res = CleanResult()
    if not confirmed:
        res.errors.append("未确认，已取消清理隔离区（什么都没删）")
        return res
    cutoff = time.time() - older_than_days * 86400 \
        if older_than_days is not None else None
    for item in list_quarantine():
        if cutoff is not None and item.trashed_at > cutoff:
            continue
        if not _inside_quarantine(item.path):
            res.skipped_protected += 1
            continue
        try:
            if item.path.is_dir() and not item.path.is_symlink():
                shutil.rmtree(item.path)
            else:
                item.path.unlink()
            res.freed += item.size
            res.removed += 1
        except OSError as e:
            res.errors.append(f"{item.path}: {e}")
    # 清掉变空的批次目录（含只剩清单的）
    base = quarantine_dir()
    if base.is_dir():
        for batch_dir in base.iterdir():
            if batch_dir.is_dir():
                left = [c for c in batch_dir.iterdir()
                        if c.name != QUARANTINE_MANIFEST]
                if not left:
                    shutil.rmtree(batch_dir, ignore_errors=True)
    return res


# ---------- v1.4 重复文件保留策略（学 Czkawka/CCleaner：选保留哪份） ----------
def plan_duplicate_cleanup(groups, keep: str = "newest"):
    """给每组重复文件选保留一份，其余列入待清理。keep: newest/oldest/shortest。
    返回 (保留列表, 待清理列表)，只做计划不删；每组至少保留一份。"""
    kept, remove = [], []
    for group in groups or []:
        entries = list(group)
        if len(entries) < 2:
            kept += entries
            continue
        if keep == "oldest":
            winner = min(entries, key=lambda e: _safe_mtime(e.path))
        elif keep == "shortest":
            winner = min(entries, key=lambda e: len(str(e.path)))
        else:  # newest
            winner = max(entries, key=lambda e: _safe_mtime(e.path))
        kept.append(winner)
        remove += [e for e in entries if e is not winner]
    return kept, remove


# ---------- v1.4 启动项清单（学 CCleaner/火绒启动项：只读列出+失效标记，不擅自禁用） ----------
@dataclass
class StartupItem:
    name: str
    command: str
    source: str
    target: str = ""
    exists: bool | None = None   # 目标程序是否存在；None=无法判断
    enabled: bool = True


def _startup_target(command: str) -> str:
    cmd = (command or "").strip()
    if not cmd:
        return ""
    m = re.match(r'"([^"]+)"', cmd)
    if m:
        return m.group(1)
    m = re.match(r"([A-Za-z]:\\[^\s]+\.exe)", cmd, re.IGNORECASE)
    if m:
        return m.group(1)
    try:
        parts = shlex.split(cmd)
    except ValueError:
        parts = cmd.split()
    return parts[0] if parts else ""


def _target_exists(target: str) -> bool | None:
    if not target:
        return None
    if "/" in target or "\\" in target:
        return Path(target).exists()
    return shutil.which(target) is not None


def parse_startup_desktop(text: str, source: str = "") -> StartupItem | None:
    fields, in_entry = {}, False
    for line in (text or "").splitlines():
        line = line.strip()
        if line.startswith("["):
            in_entry = line == "[Desktop Entry]"
            continue
        if in_entry and "=" in line:
            k, v = line.split("=", 1)
            fields.setdefault(k.strip(), v.strip())
    if not fields.get("Name") and not fields.get("Exec"):
        return None
    cmd = fields.get("Exec", "")
    target = _startup_target(cmd)
    return StartupItem(
        fields.get("Name") or Path(source).stem, cmd, source or "autostart",
        target, _target_exists(target),
        enabled=fields.get("X-GNOME-Autostart-enabled", "true").lower() != "false"
        and fields.get("Hidden", "false").lower() != "true")


def parse_launch_agent_plist(data: bytes, source: str = "") -> StartupItem | None:
    import plistlib
    try:
        obj = plistlib.loads(data)
    except Exception:
        return None
    args = obj.get("ProgramArguments") or []
    cmd = " ".join(str(a) for a in args) or str(obj.get("Program") or "")
    target = str(args[0]) if args else str(obj.get("Program") or "")
    return StartupItem(str(obj.get("Label") or Path(source).stem), cmd,
                       source or "LaunchAgents", target, _target_exists(target),
                       enabled=bool(obj.get("RunAtLoad", True))
                       and not obj.get("Disabled", False))


def parse_windows_run_entries(entries: dict, source: str = "") -> list[StartupItem]:
    out = []
    for name, cmd in (entries or {}).items():
        cmd = str(cmd)
        target = _startup_target(cmd)
        out.append(StartupItem(str(name), cmd, source or "注册表 Run",
                               target, _target_exists(target)))
    return out


def list_startup_items(autostart_dirs=None, launch_agent_dirs=None) -> list[StartupItem]:
    """列开机启动项（只读，绝不禁用/删除）：Windows 注册表 Run/RunOnce、
    Linux ~/.config/autostart、macOS LaunchAgents。目标不存在的标失效。"""
    out: list[StartupItem] = []
    sysname = platform.system()
    try:
        if sysname == "Windows":
            import winreg
            for hive, hive_name in [(winreg.HKEY_CURRENT_USER, "HKCU"),
                                    (winreg.HKEY_LOCAL_MACHINE, "HKLM")]:
                for sub in (r"SOFTWARE\Microsoft\Windows\CurrentVersion\Run",
                            r"SOFTWARE\Microsoft\Windows\CurrentVersion\RunOnce"):
                    try:
                        with winreg.OpenKey(hive, sub) as k:
                            entries = {}
                            for i in range(winreg.QueryInfoKey(k)[1]):
                                try:
                                    n, v, _t = winreg.EnumValue(k, i)
                                    entries[n] = v
                                except OSError:
                                    pass
                            out += parse_windows_run_entries(
                                entries, f"{hive_name} {sub.rsplit(chr(92), 1)[-1]}")
                    except OSError:
                        continue
        elif sysname == "Darwin":
            for d in (launch_agent_dirs or [_home() / "Library/LaunchAgents",
                                            Path("/Library/LaunchAgents")]):
                d = Path(d)
                if d.is_dir():
                    for p in sorted(d.glob("*.plist")):
                        try:
                            item = parse_launch_agent_plist(p.read_bytes(), str(p))
                        except OSError:
                            item = None
                        if item:
                            out.append(item)
        else:
            for d in (autostart_dirs or [_home() / ".config/autostart",
                                         Path("/etc/xdg/autostart")]):
                d = Path(d)
                if d.is_dir():
                    for p in sorted(d.glob("*.desktop")):
                        try:
                            item = parse_startup_desktop(
                                p.read_text(encoding="utf-8", errors="ignore"), str(p))
                        except OSError:
                            item = None
                        if item:
                            out.append(item)
    except Exception:
        return out
    out.sort(key=lambda x: (x.exists is not False, x.name.lower()))
    return out


# ---------- v1.4 磁盘总览（学 duf：所有盘一屏看清） ----------
@dataclass
class Volume:
    mount: str
    total: int
    used: int
    free: int

    @property
    def percent(self) -> float:
        return self.used / self.total * 100 if self.total else 0.0


_REAL_FS = {"ext2", "ext3", "ext4", "btrfs", "xfs", "zfs", "vfat", "exfat",
            "ntfs", "ntfs3", "fuseblk", "apfs", "hfs", "f2fs", "overlay"}


def parse_proc_mounts(text: str) -> list[str]:
    """解析 /proc/mounts，挑真实文件系统的挂载点（纯函数可测）。"""
    mounts, seen = [], set()
    for line in (text or "").splitlines():
        parts = line.split()
        if len(parts) < 3 or parts[2] not in _REAL_FS:
            continue
        mount = parts[1].replace("\\040", " ")
        if mount.startswith(("/run/", "/snap/", "/var/lib/docker/", "/var/lib/snapd/")):
            continue  # 系统运行时挂载，不是用户磁盘
        if mount not in seen:
            seen.add(mount)
            mounts.append(mount)
    return mounts


def list_volumes() -> list[Volume]:
    """列所有磁盘/分区的容量（只读）。读不到就跳过，不崩溃。"""
    candidates: list[str] = []
    sysname = platform.system()
    if sysname == "Windows":
        import string
        candidates = [f"{c}:\\" for c in string.ascii_uppercase
                      if Path(f"{c}:\\").exists()]
    elif sysname == "Darwin":
        candidates = ["/"] + [str(p) for p in sorted(Path("/Volumes").glob("*"))
                              if p.is_dir()] if Path("/Volumes").is_dir() else ["/"]
    else:
        try:
            candidates = parse_proc_mounts(
                Path("/proc/mounts").read_text(encoding="utf-8", errors="ignore"))
        except OSError:
            candidates = ["/"]
    out, seen = [], set()
    for mount in candidates:
        try:
            total, used, free = disk_usage(mount)
        except OSError:
            continue
        key = (total, used)
        if total and key not in seen:
            seen.add(key)
            out.append(Volume(mount, total, used, free))
    out.sort(key=lambda v: -v.percent)
    return out


# ---------- v1.4 自定义清理规则（学 BleachBit 自定义规则：透明、可审计、防误配） ----------
def custom_rules_path() -> Path:
    return _home() / ".puppy-cleaner-rules.json"


def load_custom_rules(path: Path | None = None):
    """读用户自定义规则 JSON：[{"name": "...", "path": "~/某缓存", "pattern": "*.log"}]。
    返回 (规则定义列表, 错误说明列表)。防误配：系统保护目录、家目录本身、
    磁盘根目录、不存在的路径一律拒绝并说明原因；风险统一标中，默认不勾。"""
    p = Path(path) if path else custom_rules_path()
    defs, errors = [], []
    if not p.exists():
        return defs, [f"还没有自定义规则文件：{p}（格式见 README）"]
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception as e:
        return defs, [f"规则文件解析失败：{e}"]
    if not isinstance(data, list):
        return defs, ["规则文件必须是 JSON 数组：[{\"name\":..., \"path\":...}]"]
    for i, rule in enumerate(data):
        if not isinstance(rule, dict) or not rule.get("path"):
            errors.append(f"第 {i + 1} 条规则缺 path，已跳过")
            continue
        target = Path(str(rule["path"])).expanduser()
        name = str(rule.get("name") or target.name or f"自定义规则{i + 1}")
        pattern = str(rule.get("pattern") or "").strip()
        try:
            rt, home = target.resolve(), _home().resolve()
        except OSError:
            rt, home = target.absolute(), _home().absolute()
        if is_protected(target) or rt == home or rt.parent == rt:
            errors.append(f"「{name}」指向受保护位置（{target}），已拒绝")
            continue
        if not target.exists():
            errors.append(f"「{name}」路径不存在（{target}），已跳过")
            continue
        defs.append((f"custom-{i}", f"自定义：{name}",
                     f"用户规则 {target}" + (f"（只清 {pattern}）" if pattern else ""),
                     "中", [target], False, [pattern] if pattern else []))
    return defs, errors


def scan_custom_rules(path: Path | None = None):
    """扫描自定义规则命中量（只看不删）。返回 (类别列表, 错误说明)。"""
    defs, errors = load_custom_rules(path)
    return scan_junk(defs) if defs else [], errors


@dataclass
class FindHit:
    path: Path; size: int; mtime: float
    def describe(self):
        import datetime
        d=datetime.datetime.fromtimestamp(self.mtime).strftime("%Y-%m-%d")
        return f"{self.path}  {self.size} 字节  修改 {d}"

def advanced_find(root, min_bytes=0, max_bytes=None, older_days=None, newer_days=None,
                  extensions=None, name_contains="", limit=500, now=None):
    """组合条件查找（学 WinDirStat 2.x 按名/大小/类型搜索、Czkawka 过滤）：
    大小区间+年龄+扩展名+文件名子串同时满足；只读扫描，跳过符号链接目录防环。"""
    import time as _t
    root=Path(root); now=now or _t.time()
    exts={e.lower().lstrip(".") for e in (extensions or [])}
    hits=[]
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = [d for d in dirnames if not os.path.islink(os.path.join(dirpath,d))]
        for fn in filenames:
            if name_contains and name_contains.lower() not in fn.lower(): continue
            if exts and Path(fn).suffix.lower().lstrip(".") not in exts: continue
            fp=Path(dirpath)/fn
            try: st=fp.stat()
            except OSError: continue
            if st.st_size < min_bytes: continue
            if max_bytes is not None and st.st_size > max_bytes: continue
            age_days=(now-st.st_mtime)/86400
            if older_days is not None and age_days < older_days: continue
            if newer_days is not None and age_days > newer_days: continue
            hits.append(FindHit(fp, st.st_size, st.st_mtime))
    hits.sort(key=lambda h:-h.size)
    return hits[:limit]
