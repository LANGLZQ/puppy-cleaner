"""命令行：scan/junk/clean/large/dup/old/leftover/auto-clean/apps/uninstall/
schedule*/move/search/shred/file-op/lock/whitelist/notes/gui/version。
删除类操作先预览确认；设了密码保护时清理/改白名单需验证。"""
from __future__ import annotations

import argparse
import getpass
import sys
from pathlib import Path

from . import core


def _gate_or_exit(action="执行清理"):
    """v1.3 密码闸门：设了保护密码则交互输入验证，不过返回 False。"""
    if not core.has_password():
        return True
    pw = getpass.getpass(f"已设置密码保护，请输入密码以{action}：")
    ok, msg = core.check_password_gate(pw)
    if not ok:
        print(msg)
    return ok



def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="puppy-cleaner", description="小狗磁盘清理（无广告无捆绑）")
    sub = p.add_subparsers(dest="cmd")
    s = sub.add_parser("scan", help="空间分析：最大的文件夹和文件")
    s.add_argument("path", nargs="?", default=".")
    s.add_argument("--top", type=int, default=20)
    s.add_argument("--pattern", help="只统计匹配文件，如 *.mp3")
    s.add_argument("--csv", help="导出 CSV 报告到该文件")
    s.add_argument("--snapshot", help="保存扫描快照 JSON，供下次对比")
    s.add_argument("--compare", help="与旧快照 JSON 对比空间变化")
    s.add_argument("--json", help="导出 JSON 报告（含类型/年龄统计）")
    sub.add_parser("junk", help="扫描垃圾类别（只看不删）")
    c = sub.add_parser("clean", help="清理垃圾（先预览，确认后才删，进回收站）")
    c.add_argument("--keys", help="要清理的类别 key，逗号分隔；默认全部低风险")
    c.add_argument("--yes", action="store_true", help="跳过确认（慎用）")
    c.add_argument("--permanent", action="store_true", help="永久删除不进回收站")
    c.add_argument("--report", help="清理后生成前后对比报告（.html 或 .txt）")
    l = sub.add_parser("large", help="找大文件")
    l.add_argument("path", nargs="?", default=".")
    l.add_argument("--min-mb", type=float, default=100)
    d = sub.add_parser("dup", help="找重复文件（哈希比对，可选保留策略清理副本）")
    d.add_argument("path", nargs="?", default=".")
    d.add_argument("--min-kb", type=float, default=100, help="只查大于该 KB 的文件")
    d.add_argument("--keep", choices=["newest", "oldest", "shortest"],
                   default="newest", help="清理时每组保留哪份")
    d.add_argument("--clean", action="store_true",
                   help="预览确认后把多余副本移到回收站（每组保留一份）")
    d.add_argument("--yes", action="store_true", help="跳过确认（慎用）")
    o = sub.add_parser("old", help="长期未用大文件（只提示）")
    o.add_argument("path", nargs="?", default=".")
    o.add_argument("--days", type=int, default=365)
    o.add_argument("--min-mb", type=float, default=10)
    sub.add_parser("leftover", help="扫描已卸载软件残留（只看不删，带置信度）")
    ac = sub.add_parser("auto-clean",
                        help="自动清理卸载残留：预览后确认，高置信度一键全清（进回收站）")
    ac.add_argument("--all", action="store_true",
                    help="连中置信度一起清（默认只清高置信度）")
    ac.add_argument("--yes", action="store_true", help="跳过确认（慎用）")
    ap = sub.add_parser("apps", help="已装软件列表（卸载入口见 uninstall）")
    ap.add_argument("--filter", help="只看名字含该词的软件")
    un = sub.add_parser("uninstall", help="卸载软件（预览确认后调用系统卸载命令，再提示残留）")
    un.add_argument("name", help="软件名（子串匹配，多个匹配时请写全）")
    un.add_argument("--yes", action="store_true", help="跳过确认（慎用）")
    sc = sub.add_parser("schedule", help="查看定时清理配置")
    ss = sub.add_parser("schedule-set", help="设置定时清理（只允许安全类别）")
    ss.add_argument("--enable", action="store_true")
    ss.add_argument("--disable", action="store_true")
    ss.add_argument("--days", type=int, help="间隔天数")
    ss.add_argument("--time", help="每天时刻 HH:MM")
    ss.add_argument("--keys", help="类别 key 逗号分隔（只接受安全类别）")
    sub.add_parser("schedule-run", help="到期则执行定时清理并记日志（供系统计划任务调用）")
    mv = sub.add_parser("move", help="大文件搬移：预览确认后移到目标目录")
    mv.add_argument("path", nargs="?", default=".")
    mv.add_argument("--to", required=True, help="目标目录")
    mv.add_argument("--min-mb", type=float, default=500)
    mv.add_argument("--shortcut", action="store_true", help="原位置留快捷方式/说明")
    mv.add_argument("--yes", action="store_true", help="跳过确认（慎用）")
    se = sub.add_parser("search", help="文件名搜索（子串/通配符，空格=且，!词=排除，|=或）")
    se.add_argument("query")
    se.add_argument("path", nargs="?", default=".")
    se.add_argument("--sort", choices=["size", "name", "mtime"], default="size")
    se.add_argument("--limit", type=int, default=200)
    se.add_argument("--csv", help="导出 CSV")
    se.add_argument("--regex", action="store_true", help="按正则匹配文件名")
    sh = sub.add_parser("shred", help="文件粉碎（多轮覆写删除）")
    sh.add_argument("path")
    fo = sub.add_parser("file-op", help="文件管理：复制/移动/删除到回收站/重命名（预览确认）")
    fo.add_argument("action", choices=["copy", "move", "trash", "rename"])
    fo.add_argument("paths", nargs="+")
    fo.add_argument("--to", help="copy/move 的目标目录")
    fo.add_argument("--name", help="rename 的新名字")
    fo.add_argument("--yes", action="store_true", help="跳过确认（慎用）")
    lk = sub.add_parser("lock", help="密码保护：锁白名单修改与执行清理（本地哈希）")
    lk.add_argument("action", choices=["status", "set", "remove"])
    wl = sub.add_parser("whitelist", help="白名单管理（永不清理；设密码后修改需验证）")
    wl.add_argument("action", choices=["list", "add", "remove"])
    wl.add_argument("entry", nargs="?", help="路径或通配符")
    nt = sub.add_parser("notes", help="清理日志笔记（查看/追加）")
    nt.add_argument("text", nargs="?", help="要追加的笔记；不填则查看")
    an = sub.add_parser("analyze", help="文件类型/大类/年龄分布统计（只看不删）")
    an.add_argument("path", nargs="?", default=".")
    dv = sub.add_parser("dev", help="开发缓存与项目产物（node_modules/__pycache__ 等）")
    dv.add_argument("path", nargs="?", help="项目目录；不填则扫全局开发缓存")
    dv.add_argument("--clean", action="store_true", help="预览确认后清理（进回收站）")
    dv.add_argument("--all", action="store_true", help="连中风险一起清（默认只清低风险）")
    dv.add_argument("--yes", action="store_true", help="跳过确认（慎用）")
    cl = sub.add_parser("clutter", help="空文件夹/0字节文件/失效链接（只看不删，可清理）")
    cl.add_argument("path", nargs="?", default=".")
    cl.add_argument("--clean", action="store_true", help="预览确认后清理（进回收站）")
    cl.add_argument("--yes", action="store_true", help="跳过确认（慎用）")
    qu = sub.add_parser("quarantine", help="隔离区管理：list/restore/purge")
    qu.add_argument("action", choices=["list", "restore", "purge"])
    qu.add_argument("--to", help="restore 恢复到的目录（不填恢复到原路径）")
    qu.add_argument("--days", type=float, help="purge 只清超过该天数的隔离项")
    qu.add_argument("--yes", action="store_true", help="跳过确认（慎用）")
    sub.add_parser("startup", help="开机启动项清单（只读，失效项标记，不禁用）")
    sub.add_parser("disks", help="所有磁盘/分区容量总览（只读）")
    ru = sub.add_parser("rules", help="自定义清理规则（~/.puppy-cleaner-rules.json）")
    ru.add_argument("--clean", action="store_true", help="预览确认后清理（进回收站）")
    ru.add_argument("--yes", action="store_true", help="跳过确认（慎用）")
    fd = sub.add_parser("find", help="组合条件查找：大小/年龄/扩展名/文件名（学 WinDirStat/Czkawka，只读）")
    fd.add_argument("path", nargs="?", default=".")
    fd.add_argument("--min-mb", type=float, default=0); fd.add_argument("--max-mb", type=float)
    fd.add_argument("--older-days", type=float); fd.add_argument("--newer-days", type=float)
    fd.add_argument("--ext", help="扩展名逗号分隔，如 mp4,mkv")
    fd.add_argument("--name", default=""); fd.add_argument("--limit", type=int, default=500)
    ins = sub.add_parser("insights", help="深度洞察：重复文件夹/旧安装包/实际占用/回收计划（只读，清理需确认）")
    ins.add_argument("path", nargs="?", default=".")
    ins.add_argument("--days", type=float, default=90, help="安装包放了多少天算旧（默认90）")
    ins.add_argument("--min-mb", type=float, default=10, help="安装包最小 MB（默认10）")
    ins.add_argument("--archives", action="store_true", help="连旧压缩包一起列（中风险）")
    ins.add_argument("--growth-mb-day", type=float, help="每天大约增长多少 MB，用于涨满预测")
    ins.add_argument("--target-gb", type=float, help="回收计划目标：想腾出多少 GB")
    ins.add_argument("--clean-installers", action="store_true",
                     help="预览确认后把旧安装包/未完成下载移入回收站")
    ins.add_argument("--yes", action="store_true", help="跳过确认（慎用）")
    sub.add_parser("gui", help="打开图形界面")
    sub.add_parser("version", help="版本号")
    args = p.parse_args(argv)
    # Windows 中文控制台常是 GBK，输出统一 UTF-8 且遇生僻字不崩
    for _stream in (sys.stdout, sys.stderr):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError, OSError):
            pass

    if args.cmd in (None, "gui"):
        from .gui import run_gui
        return run_gui()
    if args.cmd == "version":
        print(f"{core.APP_NAME} v{core.VERSION}")
        return 0
    if args.cmd == "insights":
        from .insights import run_insights_cli
        return run_insights_cli(args, core, _gate_or_exit)
    if args.cmd == "scan":
        if not Path(args.path).exists():
            print(f"路径不存在：{args.path}")
            return 1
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
        if args.json:
            core.export_scan_json(r, args.json)
            print(f"JSON 报告已导出：{args.json}")
        if args.compare:
            try:
                diffs = core.compare_with_snapshot(args.compare, r)
            except Exception as e:
                print(f"对比失败（快照文件有问题）：{e}")
                return 1
            print("\n与上次扫描对比（变化最大）：")
            for path_, delta in diffs[:20]:
                print(f"  {'+' if delta > 0 else '-'}{core.human(abs(delta))}  {path_}")
            if not diffs:
                print("  没有变化。")
        if args.snapshot:
            core.save_scan_snapshot(r, args.snapshot)
            print(f"快照已保存：{args.snapshot}")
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
        if not _gate_or_exit():
            return 1
        before = {c.name: c.size for c in chosen}
        free_before = core.disk_usage(".")[2]
        res = core.clean_categories(chosen, core.load_whitelist(),
                                    permanent=args.permanent)
        after_cats = {c.name: c.size for c in core.scan_junk()}
        report = core.build_clean_report(
            before, {k: after_cats.get(k, 0) for k in before}, res,
            items=[f"{c.name} {core.human(c.size)}" for c in chosen],
            disk_free_before=free_before, disk_free_after=core.disk_usage(".")[2])
        core.append_note(f"清理 {res.removed} 项，释放约 {core.human(res.freed)}"
                         f"（类别：{','.join(c.key for c in chosen)}）")
        if args.report:
            core.save_report(report, args.report)
            print(f"清理前后对比报告已保存：{args.report}")
        print(f"已清理 {res.removed} 项，释放约 {core.human(res.freed)}；"
              f"保护跳过 {res.skipped_protected}，白名单跳过 {res.skipped_whitelist}")
        for e in res.errors:
            print("  跳过：", e)
        return 0
    if args.cmd == "large":
        if not Path(args.path).exists():
            print(f"路径不存在：{args.path}")
            return 1
        for e in core.find_large(args.path, args.min_mb):
            print(f"{core.human(e.size):>10} {e.path}")
        return 0
    if args.cmd == "dup":
        if not Path(args.path).exists():
            print(f"路径不存在：{args.path}")
            return 1
        groups = core.find_duplicates(args.path, min_kb=args.min_kb)
        if not groups:
            print("没找到重复文件。")
        for g in groups:
            print(f"\n{len(g)} 份 × {core.human(g[0].size)}，可省 {core.human(g[0].size * (len(g)-1))}：")
            for e in g:
                print("  ", e.path)
        if args.clean and groups:
            kept, remove = core.plan_duplicate_cleanup(groups, keep=args.keep)
            print(f"\n清理预览（每组保留{ {'newest':'最新','oldest':'最旧','shortest':'路径最短'}[args.keep] }一份，"
                  f"其余 {len(remove)} 份进回收站，合计 {core.human(sum(e.size for e in remove))}）：")
            for e in remove:
                print("  删副本", e.path)
            for e in kept:
                print("  保留  ", e.path)
            if not args.yes and input("确认清理？输入 yes 继续：").strip().lower() != "yes":
                print("已取消，什么都没删。")
                return 0
            if not _gate_or_exit("清理重复副本"):
                return 1
            res = core.clean_paths(remove, core.load_whitelist(), confirmed=True)
            core.append_note(f"重复副本清理 {res.removed} 项，释放约 {core.human(res.freed)}")
            print(f"已清理 {res.removed} 项，释放约 {core.human(res.freed)}；"
                  f"保护跳过 {res.skipped_protected}，白名单跳过 {res.skipped_whitelist}")
            for e in res.errors:
                print("  跳过：", e)
        return 0
    if args.cmd == "old":
        if not Path(args.path).exists():
            print(f"路径不存在：{args.path}")
            return 1
        for e in core.find_old(args.path, args.days, args.min_mb):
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
        if not _gate_or_exit("清理残留"):
            return 1
        res = core.clean_leftovers(chosen, core.load_whitelist(),
                                   auto=not args.all)
        core.append_note(f"残留清理 {res.removed} 项，释放约 {core.human(res.freed)}")
        print(f"已清理 {res.removed} 项，释放约 {core.human(res.freed)}；"
              f"保护跳过 {res.skipped_protected}，白名单跳过 {res.skipped_whitelist}")
        for e in res.errors:
            print("  跳过：", e)
        return 0

    if args.cmd == "apps":
        apps = core.list_installed_apps()
        if args.filter:
            apps = [a for a in apps if args.filter.lower() in a.name.lower()]
        if not apps:
            print("没读到已装软件列表（可能无权限或系统不支持）。")
            return 0
        for a in apps:
            print(f"{a.name}  {a.version}  {core.human(a.size) if a.size else '-'}"
                  f"  {a.publisher}  [{a.source}] {a.install_location}")
        print(f"\n共 {len(apps)} 个。卸载：puppy-cleaner uninstall <软件名>")
        return 0
    if args.cmd == "uninstall":
        apps = [a for a in core.list_installed_apps()
                if args.name.lower() in a.name.lower()]
        exact = [a for a in apps if a.name.lower() == args.name.lower()]
        if exact:
            apps = exact
        if not apps:
            print(f"没找到名字含「{args.name}」的已装软件，先运行 apps 查看。")
            return 1
        if len(apps) > 1:
            print("匹配到多个，请把名字写全：")
            for a in apps:
                print("  ", a.name, a.version)
            return 1
        app = apps[0]
        print(f"将卸载：{app.name} {app.version}（{app.source}）")
        print("卸载命令：", app.uninstall_command or "（无）")
        if not args.yes:
            if input("确认卸载？输入 yes 继续：").strip().lower() != "yes":
                print("已取消，什么都没做。")
                return 0
        ok, msg = core.run_uninstall(app, confirmed=True)
        print(msg)
        if ok:
            left = core.leftovers_after_uninstall(app)
            if left:
                print("卸载后发现相关残留（只提示，清理请运行 auto-clean）：")
                for it in left:
                    print(f"  [{it.confidence}置信] {it.kind} {core.human(it.size)} {it.path}")
            else:
                print("未发现与该软件相关的明显残留。")
        return 0 if ok else 1
    if args.cmd in ("schedule", "schedule-set", "schedule-run"):
        cfg = core.load_schedule()
        if args.cmd == "schedule-set":
            if args.enable:
                cfg.enabled = True
            if args.disable:
                cfg.enabled = False
            if args.days:
                cfg.interval_days = args.days
            if args.time:
                cfg.time_of_day = args.time
            if args.keys:
                wanted = [k.strip() for k in args.keys.split(",") if k.strip()]
                rejected = [k for k in wanted if k not in core.SAFE_AUTO_CATEGORIES]
                if rejected:
                    print(f"以下类别不允许自动清理（已忽略）：{','.join(rejected)}；"
                          f"只允许 {','.join(sorted(core.SAFE_AUTO_CATEGORIES))}")
                cfg.categories = wanted
            cfg = cfg.sanitized()
            core.save_schedule(cfg)
            print("定时清理配置已保存。")
        if args.cmd == "schedule-run":
            out = core.run_scheduled_clean(cfg, config_path=core.schedule_config_path())
            print(out["log"] if out["ran"] else f"未执行：{out['reason']}（什么都没删）")
            return 0
        import datetime as _dt
        nxt = core.next_run_time(cfg)
        print(f"定时清理：{'启用' if cfg.enabled else '未启用'}，每 {cfg.interval_days} 天 "
              f"{cfg.time_of_day}，类别 {','.join(cfg.categories) or '（无）'}")
        print("下次到期：", _dt.datetime.fromtimestamp(nxt).strftime("%Y-%m-%d %H:%M")
              if nxt else "—")
        print("安全底线：只清低风险缓存类、进回收站/隔离区、每次写日志"
              f"（{core.schedule_log_path()}），绝不静默删用户文件。")
        print(core.schedule_os_instructions(cfg))
        return 0
    if args.cmd == "move":
        if not Path(args.path).exists():
            print(f"路径不存在：{args.path}")
            return 1
        files = core.find_large(args.path, args.min_mb)
        if not files:
            print(f"没找到 >= {args.min_mb} MB 的文件。")
            return 0
        plan = core.plan_move(files, args.to)
        print(f"搬移预览（{len(plan)} 个文件，合计 {core.human(sum(i.size for i in plan))}）：")
        for i in plan:
            print(f"  {core.human(i.size):>10}  {i.src} -> {i.dest}")
        if not args.yes:
            if input("确认搬移？输入 yes 继续：").strip().lower() != "yes":
                print("已取消，什么都没动。")
                return 0
        res = core.move_files(files, args.to, confirmed=True,
                              leave_shortcut=args.shortcut)
        print(f"已搬移 {len(res.moved)} 个，释放源盘约 {core.human(res.freed)}")
        for m in res.skipped + res.errors:
            print("  跳过/失败：", m)
        return 0
    if args.cmd == "search":
        if not Path(args.path).exists():
            print(f"路径不存在：{args.path}")
            return 1
        try:
            hits = core.search_files(args.query, [args.path], limit=args.limit,
                                     sort=args.sort, regex=args.regex)
        except ValueError as e:
            print(e)
            return 1
        if not hits:
            print("没找到匹配文件。")
            return 0
        for h in hits:
            print(f"{core.human(h.size):>10}  {'[文件夹] ' if h.is_dir else ''}{h.path}")
        print(f"共 {len(hits)} 条（限定目录遍历，无 MFT 索引，整盘搜索比 Everything 慢）")
        if args.csv:
            core.export_search_csv(hits, args.csv)
            print(f"报告已导出：{args.csv}")
        return 0
    if args.cmd == "shred":
        ok = core.shred(Path(args.path))
        print("已粉碎。" if ok else "粉碎失败（文件不存在或受保护）。")
        return 0 if ok else 1
    if args.cmd == "file-op":
        try:
            plan = core.plan_file_operation(args.paths, args.action, args.to, args.name)
        except ValueError as e:
            print(e)
            return 1
        print(f"操作预览（{args.action}，{len(plan)} 项，合计 "
              f"{core.human(sum(i.size for i in plan))}）：")
        for i in plan:
            print(f"  {i.src}" + (f" -> {i.dest}" if i.dest else " -> 回收站/隔离区"))
        if not args.yes:
            if input("确认执行？输入 yes 继续：").strip().lower() != "yes":
                print("已取消，什么都没动。")
                return 0
        if args.action in ("trash", "move") and not _gate_or_exit("执行该文件操作"):
            return 1
        res = core.execute_file_operation(
            args.paths, args.action, args.to, args.name, confirmed=True,
            whitelist=core.load_whitelist())
        print(f"已完成 {len(res.done)} 项"
              + (f"，源位置释放约 {core.human(res.freed)}" if res.freed else ""))
        for m in res.skipped + res.errors:
            print("  跳过/失败：", m)
        if res.done:
            core.append_note(f"文件操作 {args.action} {len(res.done)} 项")
        return 0 if not res.errors else 1
    if args.cmd == "lock":
        if args.action == "status":
            print("密码保护：已设置（修改白名单/执行清理需验证）"
                  if core.has_password() else "密码保护：未设置")
            print("说明：本地 PBKDF2 哈希，只防顺手改动，防不住能读写你用户目录的人。")
            return 0
        if args.action == "set":
            current = getpass.getpass("当前密码（未设过直接回车）：") or None
            new = getpass.getpass("新密码（至少4位）：")
            if new != getpass.getpass("再输一次新密码："):
                print("两次输入不一致，未设置。")
                return 1
            ok, msg = core.set_password(new, current)
            print(msg)
            return 0 if ok else 1
        ok, msg = core.remove_password(getpass.getpass("输入当前密码以解除保护："))
        print(msg)
        return 0 if ok else 1
    if args.cmd == "whitelist":
        if args.action == "list":
            entries = core.load_whitelist()
            print("\n".join(entries) if entries else "白名单为空。")
            print(f"（文件：{core.whitelist_path()}，永不清理）")
            return 0
        if not args.entry:
            print("请给出要添加/移除的路径或通配符。")
            return 1
        pw = getpass.getpass("请输入保护密码：") if core.has_password() else None
        try:
            entries = (core.add_whitelist(args.entry, password=pw)
                       if args.action == "add"
                       else core.remove_whitelist(args.entry, password=pw))
        except PermissionError as e:
            print(e)
            return 1
        print(f"白名单已更新，共 {len(entries)} 条。")
        return 0
    if args.cmd == "notes":
        if args.text:
            core.append_note(args.text)
            print("笔记已记下。")
        else:
            lines = core.load_notes()
            print("\n".join(lines) if lines else "还没有清理日志笔记。")
        return 0
    if args.cmd == "analyze":
        if not Path(args.path).exists():
            print(f"路径不存在：{args.path}")
            return 1
        r = core.scan(args.path)
        print(f"{r.root} 共 {core.human(r.total)}，{len(r.files)} 个文件")
        print("\n按大类：")
        for t in core.category_stats(r):
            pct = t.size / r.total * 100 if r.total else 0
            print(f"  {t.category:<10} {core.human(t.size):>10} {pct:5.1f}%  {t.count} 个")
        print("\n按扩展名（前20）：")
        for t in core.file_type_stats(r, top=20):
            print(f"  {t.ext:<12} {core.human(t.size):>10}  {t.count} 个  [{t.category}]")
        print("\n按年龄（修改时间）：")
        for b in core.age_stats(r):
            print(f"  {b['label']:<10} {core.human(b['size']):>10}  {b['count']} 个")
        return 0
    if args.cmd == "dev":
        if args.path:
            if not Path(args.path).exists():
                print(f"路径不存在：{args.path}")
                return 1
            items = core.scan_dev_artifacts(args.path)
            if not items:
                print("没发现开发产物（node_modules/__pycache__ 等）。")
                return 0
            for it in items:
                print(f"  [风险:{it.risk}] {it.kind} {core.human(it.size)} "
                      f"({it.count} 文件, {it.age_days:.0f}天没动) {it.path}")
                print(f"      依据：{it.evidence}；删后：{it.regen}")
            print(f"合计约 {core.human(sum(i.size for i in items))}")
            if not args.clean:
                print("清理请加 --clean（预览确认，进回收站；默认只清低风险）")
                return 0
            chosen = [i for i in items if args.all or i.risk == "低"]
            print(f"\n清理预览（{len(chosen)} 项，合计 {core.human(sum(i.size for i in chosen))}，进回收站）：")
            for it in chosen:
                print(f"  {it.kind} {core.human(it.size)} {it.path}")
            if not args.yes and input("确认清理？输入 yes 继续：").strip().lower() != "yes":
                print("已取消，什么都没删。")
                return 0
            if not _gate_or_exit("清理开发产物"):
                return 1
            res = core.clean_paths([i.path for i in chosen],
                                   core.load_whitelist(), confirmed=True)
            core.append_note(f"开发产物清理 {res.removed} 项，释放约 {core.human(res.freed)}")
            print(f"已清理 {res.removed} 项，释放约 {core.human(res.freed)}")
            for e in res.errors:
                print("  跳过：", e)
            return 0
        cats = [c for c in core.scan_dev_caches() if c.size > 0]
        if not cats:
            print("没发现全局开发缓存占用。")
            return 0
        for c in cats:
            print(f"  [{c.key}] {c.name} 风险:{c.risk} {core.human(c.size)} "
                  f"({c.count} 个文件) — {c.desc}")
        print(f"合计约 {core.human(sum(c.size for c in cats))}")
        if not args.clean:
            print("清理请加 --clean（预览确认，进回收站；默认只清低风险）")
            return 0
        chosen = [c for c in cats if args.all or c.risk == "低"]
        print(f"\n清理预览（{len(chosen)} 类，合计 {core.human(sum(c.size for c in chosen))}，进回收站）：")
        for c in chosen:
            print(f"  {c.name} {core.human(c.size)}")
        if not args.yes and input("确认清理？输入 yes 继续：").strip().lower() != "yes":
            print("已取消，什么都没删。")
            return 0
        if not _gate_or_exit("清理开发缓存"):
            return 1
        res = core.clean_categories(chosen, core.load_whitelist())
        core.append_note(f"开发缓存清理 {res.removed} 项，释放约 {core.human(res.freed)}")
        print(f"已清理 {res.removed} 项，释放约 {core.human(res.freed)}")
        for e in res.errors:
            print("  跳过：", e)
        return 0
    if args.cmd == "clutter":
        if not Path(args.path).exists():
            print(f"路径不存在：{args.path}")
            return 1
        items = core.scan_clutter(args.path)
        if not items:
            print("没发现空文件夹/0字节文件/失效链接，挺整洁。")
            return 0
        for it in items:
            print(f"  [{it.kind}] {it.path} — {it.reason}")
        print(f"共 {len(items)} 项（这类清理主要图整洁，不占多少空间）")
        if not args.clean:
            print("清理请加 --clean（预览确认，进回收站）")
            return 0
        if not args.yes and input("确认清理？输入 yes 继续：").strip().lower() != "yes":
            print("已取消，什么都没删。")
            return 0
        if not _gate_or_exit("清理空文件/失效链接"):
            return 1
        res = core.clean_paths([i.path for i in items],
                               core.load_whitelist(), confirmed=True)
        core.append_note(f"空文件/失效链接清理 {res.removed} 项")
        print(f"已清理 {res.removed} 项；保护跳过 {res.skipped_protected}，"
              f"白名单跳过 {res.skipped_whitelist}")
        for e in res.errors:
            print("  跳过：", e)
        return 0
    if args.cmd == "quarantine":
        items = core.list_quarantine()
        if args.action == "list":
            if not items:
                print(f"隔离区是空的（{core.quarantine_dir()}）。"
                      "Windows 系统回收站里的文件请去系统回收站看。")
                return 0
            import datetime as _dt
            for it in items:
                when = _dt.datetime.fromtimestamp(it.trashed_at).strftime("%Y-%m-%d %H:%M")
                print(f"  {when}  {core.human(it.size):>10}  {it.path.name}"
                      f"  原路径：{it.original or '（旧版本隔离，无记录）'}")
            print(f"共 {len(items)} 项，合计 {core.human(sum(i.size for i in items))}；"
                  "恢复：quarantine restore；永久清理：quarantine purge --days 30")
            return 0
        if not items:
            print("隔离区是空的，什么都不用做。")
            return 0
        if args.action == "restore":
            print(f"恢复预览（{len(items)} 项"
                  + (f"，恢复到 {args.to}" if args.to else "，恢复到各自原路径")
                  + "；同名自动改名不覆盖）：")
            for it in items:
                print(f"  {it.path.name} -> {args.to or it.original or '（无原路径记录，将跳过）'}")
            if not args.yes and input("确认恢复？输入 yes 继续：").strip().lower() != "yes":
                print("已取消，什么都没动。")
                return 0
            res = core.restore_quarantine(items, confirmed=True, dest_dir=args.to)
            print(f"已恢复 {res.removed} 项（{core.human(res.freed)}）")
            for e in res.errors:
                print("  跳过：", e)
            return 0
        # purge：永久删除，必须预览+确认+密码闸门
        import time as _time
        chosen = items if args.days is None else [
            i for i in items if i.trashed_at <= _time.time() - args.days * 86400]
        if not chosen:
            print("没有符合条件的隔离项，什么都没删。")
            return 0
        print(f"永久清理预览（{len(chosen)} 项，合计 {core.human(sum(i.size for i in chosen))}，"
              "删除后不可恢复）：")
        for it in chosen:
            print(f"  {core.human(it.size):>10}  {it.path}")
        if not args.yes and input("确认永久删除？输入 yes 继续：").strip().lower() != "yes":
            print("已取消，什么都没删。")
            return 0
        if not _gate_or_exit("永久清理隔离区"):
            return 1
        res = core.purge_quarantine(args.days, confirmed=True)
        core.append_note(f"隔离区永久清理 {res.removed} 项，释放约 {core.human(res.freed)}")
        print(f"已永久清理 {res.removed} 项，释放约 {core.human(res.freed)}")
        for e in res.errors:
            print("  跳过：", e)
        return 0
    if args.cmd == "startup":
        items = core.list_startup_items()
        if not items:
            print("没读到启动项（可能无权限或系统不支持）。")
            return 0
        for it in items:
            mark = "【失效】" if it.exists is False else ("（已禁用）" if not it.enabled else "")
            print(f"  {it.name}{mark}  [{it.source}]  {it.command}")
        broken = [i for i in items if i.exists is False]
        print(f"\n共 {len(items)} 个启动项，其中失效 {len(broken)} 个。"
              "只读清单，不擅自禁用；禁用请去系统设置/任务管理器。")
        return 0
    if args.cmd == "disks":
        vols = core.list_volumes()
        if not vols:
            print("没读到磁盘信息。")
            return 0
        for v in vols:
            bar = "█" * int(v.percent / 2.5)
            warn = "  ⚠ 快满了" if v.percent >= 90 else ""
            print(f"  {v.mount:<24} 已用 {core.human(v.used)} / {core.human(v.total)}"
                  f"（{v.percent:.0f}%）可用 {core.human(v.free)} {bar}{warn}")
        return 0
    if args.cmd == "find":
        hits=core.advanced_find(args.path, min_bytes=int(args.min_mb*1024*1024),
            max_bytes=int(args.max_mb*1024*1024) if args.max_mb else None,
            older_days=args.older_days, newer_days=args.newer_days,
            extensions=args.ext.split(",") if args.ext else None,
            name_contains=args.name, limit=args.limit)
        for h in hits: print(h.describe())
        print(f"找到 {len(hits)} 个，合计 {core.human(sum(h.size for h in hits))}（只读，未删任何文件）")
        return 0 if hits else 1
    if args.cmd == "rules":
        cats, errors = core.scan_custom_rules()
        for e in errors:
            print("提示：", e)
        if not cats:
            print('自定义规则格式示例（存到 ~/.puppy-cleaner-rules.json）：'
                  '[{"name": "我的缓存", "path": "~/某软件/cache", "pattern": "*.log"}]')
            return 0
        for c in cats:
            print(f"  {c.name} 风险:{c.risk} {core.human(c.size)} ({c.count} 个文件) — {c.desc}")
        if not args.clean:
            print("清理请加 --clean（预览确认，进回收站）")
            return 0
        chosen = [c for c in cats if c.size > 0]
        if not chosen:
            print("没有可清理的内容。")
            return 0
        print(f"\n清理预览（合计 {core.human(sum(c.size for c in chosen))}，进回收站）：")
        for c in chosen:
            print(f"  {c.name} {core.human(c.size)}")
        if not args.yes and input("确认清理？输入 yes 继续：").strip().lower() != "yes":
            print("已取消，什么都没删。")
            return 0
        if not _gate_or_exit("按自定义规则清理"):
            return 1
        res = core.clean_categories(chosen, core.load_whitelist())
        core.append_note(f"自定义规则清理 {res.removed} 项，释放约 {core.human(res.freed)}")
        print(f"已清理 {res.removed} 项，释放约 {core.human(res.freed)}")
        for e in res.errors:
            print("  跳过：", e)
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
