"""深度洞察（2026-12-23 本轮，学竞品思路自写，见 RESEARCH.md）。

1. 重复文件夹（学 dupeGuru Folders 模式 + 参考文件夹保护）
2. 旧安装包/镜像/未完成下载残留（学 MacOSCleaner/CleanMyMac 遗忘安装包）
3. 逻辑大小 vs 实际占用 + 硬链接组（学 TreeSize/DiskPilot/gdu exclusive-size）
4. 回收计划排序 + 涨满预测（学 TreeSize 增长追踪/FreeMyDisk Dashboard）

安全底线不变：本模块全部只读扫描/计算；删除由 CLI 走 core.clean_paths
（预览确认、进回收站/隔离区、白名单与系统目录保护），绝不静默删。
"""
from __future__ import annotations

import hashlib
import os
import time
from dataclasses import dataclass, field
from pathlib import Path


def _walk_files(root: Path):
    """遍历文件（不跟随符号链接目录防环），产出 (path, stat)。"""
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = [d for d in dirnames
                       if not os.path.islink(os.path.join(dirpath, d))]
        for name in filenames:
            p = Path(dirpath) / name
            if p.is_symlink():
                continue
            try:
                yield p, p.stat()
            except OSError:
                continue


# ---------- 1. 重复文件夹 ----------
@dataclass
class DuplicateFolderGroup:
    paths: list[Path]          # 全部副本，paths[0] 为建议保留
    size: int                  # 每份大小
    file_count: int

    @property
    def wasted(self) -> int:
        return self.size * (len(self.paths) - 1)

    @property
    def keep(self) -> Path:
        return self.paths[0]

    @property
    def removable(self) -> list[Path]:
        return self.paths[1:]


def _hash_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 256), b""):
            h.update(chunk)
    return h.hexdigest()


def find_duplicate_folders(root, min_bytes: int = 1, min_files: int = 2,
                           reference_dirs=None) -> list[DuplicateFolderGroup]:
    """整个目录树（相对路径+大小+内容哈希）完全一致才算重复文件夹。

    先用结构指纹（相对路径+大小）分组，只对候选组做内容哈希验证，
    避免全盘哈希。嵌套重复只报最外层，避免可回收量重复计数。
    reference_dirs 内的副本优先保留、永不进 removable（学 dupeGuru）。
    """
    root = Path(root)
    if not root.is_dir():
        return []
    refs = [Path(r).resolve() for r in (reference_dirs or [])]

    # 收集每个目录的直属文件与子目录，底-up 算结构指纹
    dir_files: dict[Path, list[tuple[str, int]]] = {}
    dir_children: dict[Path, list[Path]] = {}
    all_dirs: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        d = Path(dirpath)
        dirnames[:] = [x for x in dirnames
                       if not os.path.islink(os.path.join(dirpath, x))]
        all_dirs.append(d)
        entries = []
        for name in filenames:
            p = d / name
            if p.is_symlink():
                continue
            try:
                entries.append((name, p.stat().st_size))
            except OSError:
                continue
        dir_files[d] = sorted(entries)
        dir_children[d] = [d / x for x in dirnames]

    # 结构指纹：(直属文件元组, 子目录指纹元组)；同时累计大小/文件数
    fingerprint: dict[Path, tuple] = {}
    totals: dict[Path, tuple[int, int]] = {}
    for d in sorted(all_dirs, key=lambda p: len(p.parts), reverse=True):
        child_fps = tuple(sorted(
            (c.name, fingerprint[c]) for c in dir_children[d]
            if c in fingerprint))
        fingerprint[d] = (tuple(dir_files[d]), child_fps)
        size = sum(s for _, s in dir_files[d])
        count = len(dir_files[d])
        for c in dir_children[d]:
            cs, cc = totals.get(c, (0, 0))
            size += cs
            count += cc
        totals[d] = (size, count)

    by_fp: dict[tuple, list[Path]] = {}
    for d in all_dirs:
        if d == root:
            continue
        size, count = totals[d]
        if count < min_files or size < min_bytes:
            continue
        by_fp.setdefault(fingerprint[d], []).append(d)

    groups: list[DuplicateFolderGroup] = []
    for members in by_fp.values():
        if len(members) < 2:
            continue
        # 候选组内容验证：相对路径 -> 内容哈希 必须完全一致
        verified: dict[tuple, list[Path]] = {}
        for d in members:
            try:
                sig = tuple(sorted(
                    (str(p.relative_to(d).as_posix()), _hash_file(p))
                    for p, _ in _walk_files(d)))
            except OSError:
                continue
            verified.setdefault(sig, []).append(d)
        for same in verified.values():
            if len(same) < 2:
                continue
            def keep_rank(p: Path):
                in_ref = any(r == p.resolve() or r in p.resolve().parents
                             for r in refs)
                return (0 if in_ref else 1, len(str(p)), str(p))
            same.sort(key=keep_rank)
            size, count = totals[same[0]]
            groups.append(DuplicateFolderGroup(same, size, count))

    # 嵌套去重：若一组每个成员都在已保留组某成员内部，则是子集重复，丢弃
    groups.sort(key=lambda g: min(len(p.parts) for p in g.paths))
    kept: list[DuplicateFolderGroup] = []
    for g in groups:
        def covered(p: Path) -> bool:
            return any(kp != p and kp in p.parents
                       for kg in kept for kp in kg.paths)
        if kept and all(covered(p) for p in g.paths):
            continue
        kept.append(g)
    kept.sort(key=lambda g: g.wasted, reverse=True)
    return kept


# ---------- 2. 旧安装包 / 未完成下载残留 ----------
INSTALLER_EXTS = {".exe", ".msi", ".dmg", ".pkg", ".iso", ".img", ".deb",
                  ".rpm", ".appimage", ".apk", ".msix", ".appx"}
ARCHIVE_EXTS = {".zip", ".7z", ".rar", ".tar", ".gz", ".xz", ".bz2"}
PARTIAL_EXTS = {".crdownload", ".part", ".partial", ".download", ".opdownload"}
_DOWNLOAD_DIR_NAMES = {"downloads", "download", "下载", "desktop", "桌面"}


@dataclass
class InstallerLeftover:
    path: Path
    size: int
    age_days: float
    kind: str            # 安装包 / 压缩包 / 未完成下载
    confidence: str      # 高 / 中
    reason: str


def find_installer_leftovers(root, min_age_days: float = 90,
                             min_mb: float = 10, now: float | None = None,
                             include_archives: bool = False
                             ) -> list[InstallerLeftover]:
    """放久了的安装包/镜像与未完成下载残留（只列出，不删）。

    安装包默认 90 天+10MB 以上才报（装完通常可删，要重装可再下载）；
    未完成下载（.crdownload/.part）7 天以上即报、高置信度；
    压缩包可能含用户数据，默认不报，需 include_archives 显式开启且标中。
    """
    root = Path(root)
    now = time.time() if now is None else now
    out: list[InstallerLeftover] = []
    if not root.is_dir():
        return out
    for p, st in _walk_files(root):
        ext = p.suffix.lower()
        # .tar.gz 双后缀
        if p.name.lower().endswith((".tar.gz", ".tar.xz", ".tar.bz2")):
            ext = ".tar"
        age = (now - st.st_mtime) / 86400
        in_downloads = any(part.lower() in _DOWNLOAD_DIR_NAMES
                           for part in p.parts)
        if ext in PARTIAL_EXTS:
            if age >= 7:
                out.append(InstallerLeftover(
                    p, st.st_size, age, "未完成下载", "高",
                    f"未完成下载残留，已放 {age:.0f} 天，浏览器早已放弃它"))
            continue
        if ext in INSTALLER_EXTS:
            kind = "安装包"
        elif ext in ARCHIVE_EXTS and include_archives:
            kind = "压缩包"
        else:
            continue
        if age < min_age_days or st.st_size < min_mb * 1024 * 1024:
            continue
        conf = "高" if (in_downloads and kind == "安装包") else "中"
        where = "在下载/桌面目录" if in_downloads else "不在下载目录"
        out.append(InstallerLeftover(
            p, st.st_size, age, kind, conf,
            f"{kind}已放 {age:.0f} 天（{where}），装完通常可删，"
            "需要时可重新下载"))
    out.sort(key=lambda i: i.size, reverse=True)
    return out


# ---------- 3. 实际占用 + 硬链接组 ----------
@dataclass
class AllocatedReport:
    file_count: int = 0
    logical: int = 0                 # 逻辑大小合计（硬链接重复计）
    logical_unique: int = 0          # 硬链接只算一次
    allocated: int | None = None     # 实际占用（st_blocks）；平台不支持为 None
    hardlink_groups: list = field(default_factory=list)  # [(size, [paths])]
    top_waste: list = field(default_factory=list)        # 簇浪费最大 [(waste,path)]
    top_saving: list = field(default_factory=list)       # 稀疏/压缩省最多

    @property
    def hardlink_double_counted(self) -> int:
        return self.logical - self.logical_unique


def allocated_report(root, top: int = 10) -> AllocatedReport:
    """逻辑大小 vs 实际占用（allocated blocks）+ 硬链接组。

    删一个硬链接释放 0 字节——可回收量必须按 unique 口径算，不虚报。
    Windows 的 os.stat 无 st_blocks 时 allocated=None，如实标注未知。
    """
    root = Path(root)
    rep = AllocatedReport()
    if not root.is_dir():
        return rep
    seen_inodes: set[tuple[int, int]] = set()
    by_inode: dict[tuple[int, int], tuple[int, list[Path]]] = {}
    allocated_total = 0
    allocated_known = False
    waste: list[tuple[int, Path]] = []
    saving: list[tuple[int, Path]] = []
    for p, st in _walk_files(root):
        rep.file_count += 1
        rep.logical += st.st_size
        key = (st.st_dev, st.st_ino)
        is_hardlink = st.st_nlink > 1 and st.st_ino != 0
        if is_hardlink:
            size0, paths = by_inode.get(key, (st.st_size, []))
            paths.append(p)
            by_inode[key] = (size0, paths)
            if key in seen_inodes:
                continue  # unique/allocated 口径只算一次
            seen_inodes.add(key)
        rep.logical_unique += st.st_size
        blocks = getattr(st, "st_blocks", None)
        if blocks is not None:
            allocated_known = True
            alloc = blocks * 512
            allocated_total += alloc
            diff = alloc - st.st_size
            if diff > 0:
                waste.append((diff, p))
            elif diff < 0:
                saving.append((-diff, p))
    rep.allocated = allocated_total if allocated_known else None
    rep.hardlink_groups = sorted(
        ((size, paths) for size, paths in by_inode.values() if len(paths) > 1),
        key=lambda x: x[0] * (len(x[1]) - 1), reverse=True)
    rep.top_waste = sorted(waste, reverse=True)[:top]
    rep.top_saving = sorted(saving, reverse=True)[:top]
    return rep


# ---------- 4. 回收计划 + 涨满预测 ----------
_RISK_WEIGHT = {"低": 1.0, "中": 2.0, "高": 4.0,
                "low": 1.0, "medium": 2.0, "high": 4.0}


@dataclass
class ReclaimCandidate:
    name: str
    size: int            # 预计可回收字节
    risk: str = "中"     # 低/中/高
    action: str = ""     # 建议动作说明


@dataclass
class ReclaimStep:
    candidate: ReclaimCandidate
    cumulative: int      # 执行到这步累计可回收


def reclaim_plan(candidates, target_bytes: int | None = None
                 ) -> list[ReclaimStep]:
    """按 可回收量/风险权重 排序的回收计划；给目标则截到刚好够用。

    只给顺序建议，不执行删除——每步仍走预览确认进回收站。
    """
    usable = [c for c in candidates if c.size > 0]
    usable.sort(key=lambda c: c.size / _RISK_WEIGHT.get(c.risk, 2.0),
                reverse=True)
    steps: list[ReclaimStep] = []
    total = 0
    for c in usable:
        total += c.size
        steps.append(ReclaimStep(c, total))
        if target_bytes is not None and total >= target_bytes:
            break
    return steps


def growth_per_day(snapshots) -> float | None:
    """由 [(时间戳, 已用字节), ...] 线性回归算每日增长；数据不足返回 None。"""
    pts = sorted((float(t), float(u)) for t, u in snapshots)
    if len(pts) < 2 or pts[-1][0] == pts[0][0]:
        return None
    n = len(pts)
    mt = sum(t for t, _ in pts) / n
    mu = sum(u for _, u in pts) / n
    denom = sum((t - mt) ** 2 for t, _ in pts)
    if denom == 0:
        return None
    slope = sum((t - mt) * (u - mu) for t, u in pts) / denom  # 字节/秒
    return slope * 86400


def days_until_threshold(total: int, free: int, growth_bytes_per_day: float,
                         threshold_pct: float = 90.0) -> float | None:
    """按当前增速估算几天后用到 threshold_pct；不增长返回 None，已超返回 0。"""
    if total <= 0:
        return None
    headroom = free - total * (1 - threshold_pct / 100.0)
    if headroom <= 0:
        return 0.0
    if not growth_bytes_per_day or growth_bytes_per_day <= 0:
        return None
    return headroom / growth_bytes_per_day


def run_insights_cli(args, core, gate) -> int:
    """CLI 入口：只读洞察 + 可选清理旧安装包（预览确认进回收站）。"""
    if not Path(args.path).is_dir():
        print(f"路径不存在或不是文件夹：{args.path}")
        return 1
    dup_groups = find_duplicate_folders(args.path)
    print(f"重复文件夹：{len(dup_groups)} 组（整棵目录内容完全一致）")
    for g in dup_groups[:20]:
        print(f"  每份 {core.human(g.size)} x{len(g.paths)}，"
              f"可回收约 {core.human(g.wasted)}；保留 {g.keep}")
        for extra in g.removable:
            print(f"    副本 {extra}")
    installers = find_installer_leftovers(
        args.path, min_age_days=args.days, min_mb=args.min_mb,
        include_archives=args.archives)
    print(f"\n旧安装包/未完成下载残留：{len(installers)} 项，"
          f"合计 {core.human(sum(i.size for i in installers))}")
    for i in installers[:30]:
        print(f"  {core.human(i.size):>10} [{i.kind}/置信度{i.confidence}] "
              f"{i.path} — {i.reason}")
    rep = allocated_report(args.path)
    print(f"\n实际占用：{rep.file_count} 个文件，逻辑大小 "
          f"{core.human(rep.logical)}，硬链接去重后 "
          f"{core.human(rep.logical_unique)}"
          + (f"，实际占用 {core.human(rep.allocated)}"
             if rep.allocated is not None
             else "，实际占用本平台读不到（不编数）"))
    if rep.hardlink_groups:
        print(f"  硬链接组 {len(rep.hardlink_groups)} 组"
              f"（重复计数 {core.human(rep.hardlink_double_counted)}；"
              "删一份硬链接释放 0，不算可回收）")
        for size, paths in rep.hardlink_groups[:10]:
            print(f"    {core.human(size)} x{len(paths)}: "
                  + " | ".join(str(x) for x in paths[:3]))
    candidates = [
        ReclaimCandidate("旧安装包/未完成下载",
                         sum(i.size for i in installers), "低",
                         "insights --clean-installers 预览确认"),
        ReclaimCandidate("重复文件夹副本",
                         sum(g.wasted for g in dup_groups), "中",
                         "逐组核对后删副本，每组至少留一份"),
    ]
    target = int(args.target_gb * 1024 ** 3) if args.target_gb else None
    steps = reclaim_plan(candidates, target)
    if steps:
        print("\n回收计划（按可回收量/风险排序，只给顺序不自动删）：")
        for idx, step in enumerate(steps, 1):
            c = step.candidate
            print(f"  {idx}. {c.name} 约 {core.human(c.size)}"
                  f"（风险{c.risk}，累计 {core.human(step.cumulative)}）"
                  f" — {c.action}")
    if args.growth_mb_day:
        total, used, free = core.disk_usage(args.path)
        days = days_until_threshold(
            total, free, args.growth_mb_day * 1024 * 1024)
        if days is None:
            print("涨满预测：按该增速不会涨满（或增速为 0）。")
        elif days == 0:
            print("涨满预测：已超过 90% 警戒线，建议尽快按回收计划清理。")
        else:
            print(f"涨满预测：按每天 {args.growth_mb_day:g} MB 增长，"
                  f"约 {days:.0f} 天后到 90% 警戒线。")
    if args.clean_installers:
        if not installers:
            print("没有可清理的旧安装包，什么都没删。")
            return 0
        print(f"\n清理预览（{len(installers)} 项，合计 "
              f"{core.human(sum(i.size for i in installers))}，"
              "进回收站/隔离区可找回）：")
        for i in installers:
            print(f"  {core.human(i.size):>10} {i.path}")
        if not args.yes and input(
                "确认清理？输入 yes 继续：").strip().lower() != "yes":
            print("已取消，什么都没删。")
            return 0
        if not gate("清理旧安装包"):
            return 1
        res = core.clean_paths([i.path for i in installers],
                               core.load_whitelist(), confirmed=True)
        core.append_note(f"旧安装包清理 {res.removed} 项，"
                         f"释放约 {core.human(res.freed)}")
        print(f"已清理 {res.removed} 项，释放约 {core.human(res.freed)}；"
              f"保护跳过 {res.skipped_protected}，"
              f"白名单跳过 {res.skipped_whitelist}")
        for e in res.errors:
            print("  跳过：", e)
    return 0
