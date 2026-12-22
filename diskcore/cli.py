"""命令行用法：scan / junk / clean / large / dup / old / shred / version"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import core


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="puppy-cleaner", description="小狗磁盘清理（无广告无捆绑）")
    sub = p.add_subparsers(dest="cmd")
    s = sub.add_parser("scan", help="空间分析：最大的文件夹和文件")
    s.add_argument("path", nargs="?", default=".")
    s.add_argument("--top", type=int, default=20)
    s.add_argument("--pattern", help="只统计匹配文件，如 *.mp3")
    s.add_argument("--csv", help="导出 CSV 报告到该文件")
    sub.add_parser("junk", help="扫描垃圾类别（只看不删）")
    c = sub.add_parser("clean", help="清理垃圾（先预览，确认后才删，进回收站）")
    c.add_argument("--keys", help="要清理的类别 key，逗号分隔；默认全部低风险")
    c.add_argument("--yes", action="store_true", help="跳过确认（慎用）")
    c.add_argument("--permanent", action="store_true", help="永久删除不进回收站")
    l = sub.add_parser("large", help="找大文件")
    l.add_argument("path", nargs="?", default=".")
    l.add_argument("--min-mb", type=float, default=100)
    d = sub.add_parser("dup", help="找重复文件（哈希比对）")
    d.add_argument("path", nargs="?", default=".")
    o = sub.add_parser("old", help="长期未用大文件（只提示）")
    o.add_argument("path", nargs="?", default=".")
    o.add_argument("--days", type=int, default=365)
    sub.add_parser("leftover", help="扫描已卸载软件残留（只看不删，带置信度）")
    ac = sub.add_parser("auto-clean",
                        help="自动清理卸载残留：预览后确认，高置信度一键全清（进回收站）")
    ac.add_argument("--all", action="store_true",
                    help="连中置信度一起清（默认只清高置信度）")
    ac.add_argument("--yes", action="store_true", help="跳过确认（慎用）")
    sh = sub.add_parser("shred", help="文件粉碎（多轮覆写删除）")
    sh.add_argument("path")
    sub.add_parser("gui", help="打开图形界面")
    sub.add_parser("version", help="版本号")
    args = p.parse_args(argv)

    if args.cmd in (None, "gui"):
        from .gui import run_gui
        return run_gui()
    if args.cmd == "version":
        print(f"{core.APP_NAME} v{core.VERSION}")
        return 0
    if args.cmd == "scan":
        r = core.scan(args.path, pattern=args.pattern)
        total, used, free = core.disk_usage(args.path)
        print(f"磁盘：共 {core.human(total)}，已用 {core.human(used)}，可用 {core.human(free)}")
        print(f"{r.root} 共 {core.human(r.total)}，扫描用时 {r.elapsed:.1f}s"
              + (f"，{r.errors} 处无权限跳过" if r.errors else ""))
        print("\n最大的文件夹：")
        for e in r.dirs[:args.top]:
            pct = e.size / r.total * 100 if r.total else 0
            bar = "█" * int(pct / 2)
            print(f"{core.human(e.size):>10} {pct:5.1f}% {bar} {e.path}")
        print("\n最大的文件：")
        for e in r.files[:args.top]:
            print(f"{core.human(e.size):>10} {e.path}")
        if args.csv:
            core.export_csv(r, args.csv)
            print(f"\n报告已导出：{args.csv}")
        for hint in core.system_hints():
            print("提示：", hint)
        return 0
    if args.cmd == "junk":
        cats = core.scan_junk()
        total = 0
        for c in cats:
            mark = "（只提示）" if c.user_data else ""
            print(f"[{c.key}] {c.name}{mark} 风险:{c.risk} {core.human(c.size)} "
                  f"({c.count} 个文件) — {c.desc}")
            if not c.user_data:
                total += c.size
        print(f"\n可清理合计约 {core.human(total)}（真实可回收量，不虚报）")
        return 0
    if args.cmd == "clean":
        cats = core.scan_junk()
        if args.keys:
            wanted = set(args.keys.split(","))
            chosen = [c for c in cats if c.key in wanted]
        else:
            chosen = [c for c in cats if c.risk == "低" and not c.user_data]
        chosen = [c for c in chosen if c.size > 0]
        if not chosen:
            print("没有可清理的内容。")
            return 0
        print("清理预览（删除进回收站，可找回）：")
        for c in chosen:
            print(f"  {c.name} {core.human(c.size)} ({c.count} 个文件)")
        print(f"合计约 {core.human(sum(c.size for c in chosen))}")
        if not args.yes:
            ans = input("确认清理？输入 yes 继续：").strip().lower()
            if ans != "yes":
                print("已取消，什么都没删。")
                return 0
        res = core.clean_categories(chosen, core.load_whitelist(),
                                    permanent=args.permanent)
        print(f"已清理 {res.removed} 项，释放约 {core.human(res.freed)}；"
              f"保护跳过 {res.skipped_protected}，白名单跳过 {res.skipped_whitelist}")
        for e in res.errors:
            print("  跳过：", e)
        return 0
    if args.cmd == "large":
        for e in core.find_large(args.path, args.min_mb):
            print(f"{core.human(e.size):>10} {e.path}")
        return 0
    if args.cmd == "dup":
        groups = core.find_duplicates(args.path)
        if not groups:
            print("没找到重复文件。")
        for g in groups:
            print(f"\n{len(g)} 份 × {core.human(g[0].size)}，可省 {core.human(g[0].size * (len(g)-1))}：")
            for e in g:
                print("  ", e.path)
        return 0
    if args.cmd == "old":
        for e in core.find_old(args.path, args.days):
            print(f"{core.human(e.size):>10} {e.path}")
        return 0
    if args.cmd in ("leftover", "auto-clean"):
        items = core.scan_leftovers()
        if not items:
            print("没发现卸载残留，挺干净。")
            return 0
        print("发现卸载残留（扫描只看不删）：")
        for it in items:
            mark = "" if it.cleanable else "（只提示）"
            print(f"  [{it.confidence}置信] {it.kind}{mark} {core.human(it.size)} "
                  f"{it.path} — {it.reason}")
        if args.cmd == "leftover":
            print("\n清理请运行：puppy-cleaner auto-clean（高置信度一键全清，删除进回收站）")
            return 0
        chosen = [i for i in items if i.cleanable
                  and (args.all or i.confidence == "高")]
        if not chosen:
            print("\n没有可自动清理的高置信度残留。")
            return 0
        print(f"\n自动清理预览（{len(chosen)} 项，合计约 "
              f"{core.human(sum(i.size for i in chosen))}，进回收站可找回）：")
        for it in chosen:
            print(f"  {it.kind} {core.human(it.size)} {it.path}")
        if not args.yes:
            ans = input("确认清理？输入 yes 继续：").strip().lower()
            if ans != "yes":
                print("已取消，什么都没删。")
                return 0
        res = core.clean_leftovers(chosen, core.load_whitelist(),
                                   auto=not args.all)
        print(f"已清理 {res.removed} 项，释放约 {core.human(res.freed)}；"
              f"保护跳过 {res.skipped_protected}，白名单跳过 {res.skipped_whitelist}")
        for e in res.errors:
            print("  跳过：", e)
        return 0
    if args.cmd == "shred":
        ok = core.shred(Path(args.path))
        print("已粉碎。" if ok else "粉碎失败（文件不存在或受保护）。")
        return 0 if ok else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
