"""图形界面（tkinter）：空间分析+treemap / 垃圾清理+前后报告 / 大文件搬移+文件管理 /
文件搜索 / 已装软件 / 卸载残留 / 定时清理 / 保护与日志 / 深度分析（类型年龄/开发产物/隔离区）。布局参考 WizTree/CCleaner/火绒的清晰分组，
深色/浅色一致主题、无广告无弹窗。删除类操作一律预览确认、进回收站/隔离区。"""
from __future__ import annotations

import threading
import traceback
from pathlib import Path

from . import core

PALETTES = {
    "light": dict(bg="#f4f6fa", surface="#ffffff", text="#1c2430",
                  muted="#5b6b7f", accent="#2f7cf6", accent_text="#ffffff",
                  header="#1f3a5f", header_text="#ffffff", border="#d7dee8",
                  ok="#1d9e6c", warn="#d98a00"),
    "dark": dict(bg="#171c24", surface="#212936", text="#e8eef7",
                 muted="#9fb0c3", accent="#4b96ff", accent_text="#ffffff",
                 header="#10161f", header_text="#e8eef7", border="#39465a",
                 ok="#35c48d", warn="#f0a832"),
}
TREEMAP_COLORS = ["#2f7cf6", "#1d9e6c", "#f0a832", "#e05d7a", "#7a5fd0",
                  "#22a7b8", "#8a9a2e", "#c96a2e", "#4b96ff", "#35c48d"]


def run_gui() -> int:
    try:
        import tkinter as tk
        from tkinter import filedialog, messagebox, simpledialog, ttk
    except ImportError:
        print("当前环境没有 tkinter，请用命令行：puppy-cleaner scan / junk / clean")
        return 1

    root = tk.Tk()
    root.title(f"{core.APP_NAME} v{core.VERSION}（无广告无捆绑）")
    root.geometry("1100x720")
    root.minsize(860, 560)
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass
    theme = {"name": "light"}
    font = ("Microsoft YaHei UI", 10)
    font_b = ("Microsoft YaHei UI", 10, "bold")
    font_title = ("Microsoft YaHei UI", 15, "bold")

    status_var = tk.StringVar(value="就绪：先扫描，只看不删；清理/卸载/搬移都会先预览确认")

    def set_status(msg):
        status_var.set(msg)

    text_widgets = []  # 需随主题变色的 Text/Listbox
    report_state = {"report": None}

    def ask_gate(action="执行清理"):
        """v1.3 密码闸门：设了保护密码先验证，不过就什么都不做。"""
        if not core.has_password():
            return True
        pw = simpledialog.askstring("密码保护", f"已设置密码保护，请输入密码以{action}：",
                                    show="*", parent=root)
        ok, msg = core.check_password_gate(pw)
        if not ok:
            messagebox.showwarning("已取消", msg)
            set_status(msg)
        return ok

    def copy_text(text, what="内容"):
        root.clipboard_clear()
        root.clipboard_append(text)
        root.update()
        set_status(f"{what}已复制到剪贴板")

    def save_report_dialog():
        r = report_state["report"]
        if not r:
            messagebox.showinfo("提示", "还没有清理报告，先在「垃圾清理」页清理一次。")
            return
        out = filedialog.asksaveasfilename(
            defaultextension=".html",
            filetypes=[("HTML 报告", "*.html"), ("文本报告", "*.txt")])
        if out:
            core.save_report(r, out)
            set_status(f"清理前后对比报告已保存：{out}")

    def copy_report():
        r = report_state["report"]
        if not r:
            messagebox.showinfo("提示", "还没有清理报告，先在「垃圾清理」页清理一次。")
            return
        copy_text(core.report_to_text(r), "清理报告")

    def bg(fn, done, busy="处理中…"):
        # 后台线程只往队列放结果，界面更新全在主线程轮询里做（tkinter 非线程安全）
        import queue as _queue
        set_status(busy)
        q = _queue.Queue()
        def work():
            try:
                q.put((fn(), None))
            except Exception:
                q.put((None, traceback.format_exc(limit=3)))
        def poll():
            try:
                result, err = q.get_nowait()
            except _queue.Empty:
                root.after(50, poll)
                return
            if err:
                set_status("出错了，详情见弹窗（什么都没删）")
                messagebox.showerror("出错了", f"操作失败，什么都没删。\n\n{err[-600:]}")
                return
            done(result)
        threading.Thread(target=work, daemon=True).start()
        root.after(50, poll)

    # ---------- 顶部栏 + 状态栏 ----------
    header = tk.Frame(root)
    header.pack(fill="x")
    title_lbl = tk.Label(header, text=f"🐶 {core.APP_NAME}",
                         font=font_title, anchor="w")
    title_lbl.pack(side="left", padx=14, pady=(8, 0))
    sub_lbl = tk.Label(header, text=f"v{core.VERSION} · 无广告 · 无捆绑 · 无弹窗 · 清理进回收站可找回",
                       font=font, anchor="w")
    sub_lbl.pack(side="left", padx=6, pady=(14, 0))
    theme_btn = ttk.Button(header, text="🌙 深色", width=9)
    theme_btn.pack(side="right", padx=12, pady=10)

    status_bar = tk.Label(root, textvariable=status_var, font=font_b,
                          anchor="w", padx=12, pady=6)
    status_bar.pack(fill="x", side="bottom")

    nb = ttk.Notebook(root)
    nb.pack(fill="both", expand=True, padx=10, pady=8)

    def make_tab(text):
        tab = ttk.Frame(nb, padding=10)
        nb.add(tab, text=text)
        return tab

    def treeview(parent, cols, widths):
        tree = ttk.Treeview(parent, columns=[c for c, _ in cols[1:]],
                            show="tree headings", selectmode="extended")
        tree.heading("#0", text=cols[0][1])
        tree.column("#0", width=widths[0], stretch=True)
        for (key, label), w in zip(cols[1:], widths[1:]):
            tree.heading(key, text=label)
            tree.column(key, width=w, stretch=False)
        sb = ttk.Scrollbar(parent, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=sb.set)
        tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        return tree

    # ---------- 空间分析 + treemap ----------
    tab1 = make_tab("空间分析")
    bar1 = ttk.LabelFrame(tab1, text="扫描目录", padding=8)
    bar1.pack(fill="x")
    path_var = tk.StringVar(value=str(Path.home()))
    ttk.Entry(bar1, textvariable=path_var, font=font).pack(
        side="left", fill="x", expand=True)
    ttk.Button(bar1, text="选择目录", command=lambda: path_var.set(
        filedialog.askdirectory() or path_var.get())).pack(side="left", padx=6)
    ttk.Label(bar1, text="过滤", font=font).pack(side="left", padx=(8, 2))
    pattern_var = tk.StringVar(value="")
    ttk.Entry(bar1, textvariable=pattern_var, width=10, font=font).pack(side="left")
    scan_btn = ttk.Button(bar1, text="开始扫描", style="Accent.TButton")
    scan_btn.pack(side="left", padx=6)
    csv_btn = ttk.Button(bar1, text="导出 CSV")
    csv_btn.pack(side="left")
    json_btn = ttk.Button(bar1, text="导出 JSON")
    json_btn.pack(side="left", padx=4)
    pane = ttk.PanedWindow(tab1, orient="horizontal")
    pane.pack(fill="both", expand=True, pady=(8, 0))
    left = ttk.Frame(pane); right = ttk.Frame(pane)
    pane.add(left, weight=3); pane.add(right, weight=2)
    ttk.Label(left, text="最大的文件夹 / 文件（按大小排序）", font=font_b).pack(anchor="w")
    tree_frame = ttk.Frame(left); tree_frame.pack(fill="both", expand=True)
    tree = treeview(tree_frame, [("#0", "文件夹/文件"), ("size", "大小"),
                                 ("pct", "占比")], [300, 90, 60])
    ttk.Label(right, text="块状图 treemap（块越大占得越多，点块看路径）",
              font=font_b).pack(anchor="w")
    canvas = tk.Canvas(right, highlightthickness=1)
    canvas.pack(fill="both", expand=True)
    scan_state = {"result": None}

    def draw_treemap(_event=None):
        canvas.delete("all")
        r = scan_state["result"]
        w, h = canvas.winfo_width(), canvas.winfo_height()
        if not r or w < 40 or h < 40:
            canvas.create_text(w // 2, h // 2, text="扫描后在这里显示块状图",
                               fill=PALETTES[theme["name"]]["muted"], font=font)
            return
        direct = [e for e in r.dirs if e.path.parent == r.root]
        direct += [e for e in r.files if e.path.parent == r.root]
        chosen = sorted(direct, key=lambda e: -e.size)[:40] or r.dirs[:40]
        items = [(Path(e.path).name or str(e.path), e.size, str(e.path))
                 for e in chosen if e.size > 0]
        for i, rect in enumerate(core.squarify_layout(items, 2, 2, w - 4, h - 4)):
            color = TREEMAP_COLORS[i % len(TREEMAP_COLORS)]
            tag = f"tm{i}"
            canvas.create_rectangle(rect.x, rect.y, rect.x + rect.w,
                                    rect.y + rect.h, fill=color,
                                    outline="#ffffff", width=1, tags=tag)
            if rect.w > 64 and rect.h > 30:
                canvas.create_text(rect.x + rect.w / 2, rect.y + rect.h / 2,
                                   text=f"{rect.label}\n{core.human(rect.size)}",
                                   fill="#ffffff", font=("Microsoft YaHei UI", 9),
                                   tags=tag)
            canvas.tag_bind(tag, "<Button-1>", lambda _e, p=rect.path, s=rect.size:
                            set_status(f"{p}（{core.human(s)}）"))
    canvas.bind("<Configure>", draw_treemap)

    def do_scan():
        if not Path(path_var.get()).exists():
            messagebox.showwarning("路径不存在", f"找不到目录：{path_var.get()}")
            return
        def done(r):
            scan_state["result"] = r
            tree.delete(*tree.get_children())
            for e in r.dirs[:100]:
                pct = e.size / r.total * 100 if r.total else 0
                tree.insert("", "end", text=str(e.path),
                            values=(core.human(e.size), f"{pct:.1f}%"))
            for e in r.files[:50]:
                pct = e.size / r.total * 100 if r.total else 0
                tree.insert("", "end", text="📄 " + str(e.path),
                            values=(core.human(e.size), f"{pct:.1f}%"))
            total, used, free = core.disk_usage(path_var.get())
            hints = core.system_hints()
            set_status(f"扫描完成：共 {core.human(r.total)}，用时 {r.elapsed:.1f}s；"
                       f"磁盘可用 {core.human(free)} / {core.human(total)}"
                       + (f"；提示：{hints[0]}" if hints else ""))
            draw_treemap()
        bg(lambda: core.scan(path_var.get(),
                                 pattern=pattern_var.get().strip() or None), done, "扫描中…大盘首次扫描需要等一会儿")
    scan_btn.configure(command=do_scan)
    def do_export_csv():
        if not scan_state["result"]:
            messagebox.showinfo("提示", "先扫描，再导出 CSV。")
            return
        out = filedialog.asksaveasfilename(defaultextension=".csv",
                                           filetypes=[("CSV", "*.csv")])
        if out:
            core.export_csv(scan_state["result"], out)
            set_status(f"扫描报告已导出：{out}")
    csv_btn.configure(command=do_export_csv)
    def do_export_json():
        if not scan_state["result"]:
            messagebox.showinfo("提示", "先扫描，再导出 JSON。")
            return
        out = filedialog.asksaveasfilename(defaultextension=".json",
                                           filetypes=[("JSON", "*.json")])
        if out:
            core.export_scan_json(scan_state["result"], out)
            set_status(f"JSON 报告已导出（含类型/年龄统计）：{out}")
    json_btn.configure(command=do_export_json)

    # ---------- 垃圾清理 ----------
    tab2 = make_tab("垃圾清理")
    ttk.Label(tab2, text="分类垃圾（风险等级透明；微信/QQ/钉钉只提示不清理；删除进回收站）",
              font=font_b).pack(anchor="w")
    junk_frame = ttk.Frame(tab2); junk_frame.pack(fill="both", expand=True, pady=6)
    junk_tree = treeview(junk_frame, [("#0", "类别"), ("size", "大小"),
                                      ("count", "文件数"), ("risk", "风险")],
                         [520, 100, 80, 60])
    junk_state = {"cats": []}
    btns2 = ttk.Frame(tab2); btns2.pack(fill="x")
    def do_junk_scan():
        def done(cats):
            junk_state["cats"] = cats
            junk_tree.delete(*junk_tree.get_children())
            for i, c in enumerate(cats):
                mark = "（只提示）" if c.user_data else ""
                junk_tree.insert("", "end", iid=str(i),
                                 text=f"{c.name}{mark} — {c.desc}",
                                 values=(core.human(c.size), c.count, c.risk))
                if c.risk == "低" and not c.user_data and c.size > 0:
                    junk_tree.selection_add(str(i))
            total = sum(c.size for c in cats if not c.user_data)
            set_status(f"垃圾扫描完成：可清理合计约 {core.human(total)}"
                       "（已默认选中低风险类别，可改选）")
        bg(core.scan_junk, done, "扫描垃圾中…只看不删")
    def do_clean():
        chosen = [junk_state["cats"][int(i)] for i in junk_tree.selection()
                  if not junk_state["cats"][int(i)].user_data
                  and junk_state["cats"][int(i)].size > 0]
        if not chosen:
            messagebox.showinfo("提示", "没有选中可清理的类别，先点「扫描垃圾」。")
            return
        preview = "\n".join(f"{c.name}：{core.human(c.size)}" for c in chosen)
        if not messagebox.askyesno("清理确认",
                f"将清理以下内容（进回收站，可找回）：\n\n{preview}\n\n"
                f"合计约 {core.human(sum(c.size for c in chosen))}\n确认清理？"):
            set_status("已取消清理，什么都没删")
            return
        if not ask_gate():
            return
        before = {c.name: c.size for c in chosen}
        def work():
            free_before = core.disk_usage(str(Path.home()))[2]
            res = core.clean_categories(chosen, core.load_whitelist())
            after = {c.name: c.size for c in core.scan_junk()}
            report = core.build_clean_report(
                before, {k: after.get(k, 0) for k in before}, res,
                items=[f"{c.name} {core.human(c.size)}" for c in chosen],
                disk_free_before=free_before,
                disk_free_after=core.disk_usage(str(Path.home()))[2])
            core.append_note(f"清理 {res.removed} 项，释放约 {core.human(res.freed)}"
                             f"（类别：{','.join(c.key for c in chosen)}）")
            return res, report
        def done(out):
            res, report = out
            report_state["report"] = report
            set_status(f"清理完成：{res.removed} 项，释放约 {core.human(res.freed)}；"
                       "报告可保存/一键复制")
            messagebox.showinfo("清理前后对比", core.report_to_text(report))
            do_junk_scan()
        bg(work, done, "清理中…")
    ttk.Button(btns2, text="扫描垃圾", style="Accent.TButton",
               command=do_junk_scan).pack(side="left")
    ttk.Button(btns2, text="清理选中类别", command=do_clean).pack(side="left", padx=6)
    def do_dev_junk_scan():
        def done(cats):
            junk_state["cats"] = cats
            junk_tree.delete(*junk_tree.get_children())
            for i, c in enumerate(cats):
                junk_tree.insert("", "end", iid=str(i),
                                 text=f"{c.name} — {c.desc}",
                                 values=(core.human(c.size), c.count, c.risk))
                if c.risk == "低" and c.size > 0:
                    junk_tree.selection_add(str(i))
            set_status(f"开发缓存扫描完成：合计约 {core.human(sum(c.size for c in cats))}"
                       "（已默认选中低风险，中风险重下载量大请手动勾）")
        bg(lambda: [c for c in core.scan_dev_caches() if c.size > 0], done,
           "扫描开发缓存中…只看不删")
    ttk.Button(btns2, text="扫描开发缓存", command=do_dev_junk_scan).pack(side="left", padx=6)
    ttk.Button(btns2, text="保存清理报告", command=save_report_dialog).pack(side="left", padx=6)
    ttk.Button(btns2, text="复制报告", command=copy_report).pack(side="left")
    ttk.Label(btns2, text="白名单永不清理（「保护与日志」页管理）",
              font=font).pack(side="left", padx=8)

    # ---------- 大文件 / 重复 / 搬移 ----------
    tab3 = make_tab("大文件/搬移")
    bar3 = ttk.LabelFrame(tab3, text="查找与搬移（目录用「空间分析」页选的路径）",
                          padding=8)
    bar3.pack(fill="x")
    ttk.Label(bar3, text="最小 MB", font=font).pack(side="left")
    min_mb_var = tk.StringVar(value="100")
    ttk.Entry(bar3, textvariable=min_mb_var, width=7, font=font).pack(side="left", padx=4)
    large_btn = ttk.Button(bar3, text="找大文件", style="Accent.TButton")
    large_btn.pack(side="left", padx=4)
    dup_btn = ttk.Button(bar3, text="找重复文件")
    dup_btn.pack(side="left")
    old_btn = ttk.Button(bar3, text="找旧文件(>1年)")
    old_btn.pack(side="left", padx=4)
    shred_btn = ttk.Button(bar3, text="粉碎选中文件")
    shred_btn.pack(side="left")
    ttk.Label(bar3, text="搬到", font=font).pack(side="left", padx=(14, 4))
    dest_var = tk.StringVar(value="")
    ttk.Entry(bar3, textvariable=dest_var, width=16, font=font).pack(side="left")
    ttk.Button(bar3, text="选目标目录", command=lambda: dest_var.set(
        filedialog.askdirectory() or dest_var.get())).pack(side="left", padx=4)
    shortcut_var = tk.BooleanVar(value=True)
    ttk.Checkbutton(bar3, text="原位置留快捷方式",
                    variable=shortcut_var).pack(side="left")
    move_btn = ttk.Button(bar3, text="搬移选中文件")
    move_btn.pack(side="left", padx=4)
    ops3 = ttk.Frame(tab3); ops3.pack(fill="x", pady=(6, 0))
    ttk.Label(ops3, text="文件管理（预览确认）：", font=font_b).pack(side="left")
    large_frame = ttk.Frame(tab3); large_frame.pack(fill="both", expand=True, pady=6)
    large_tree = treeview(large_frame, [("#0", "文件"), ("size", "大小")],
                          [700, 110])
    large_state = {"entries": [], "dup_groups": []}
    def do_large():
        try:
            min_mb = float(min_mb_var.get())
        except ValueError:
            messagebox.showwarning("输入有误", "最小 MB 请输入数字，如 100")
            return
        def done(entries):
            large_state["entries"] = entries
            large_tree.delete(*large_tree.get_children())
            for i, e in enumerate(entries):
                large_tree.insert("", "end", iid=str(i), text=str(e.path),
                                  values=(core.human(e.size),))
            set_status(f"找到 {len(entries)} 个大文件，选中后可搬移到其他盘"
                       "（预览确认，留记录）" if entries else "没找到这么大的文件")
        bg(lambda: core.find_large(path_var.get(), min_mb), done, "查找大文件中…")
    def do_dup():
        def work():
            groups = core.find_duplicates(path_var.get())
            lines = []
            for g in groups:
                lines.append((f"{len(g)} 份 × {core.human(g[0].size)}，"
                              f"可省 {core.human(g[0].size * (len(g) - 1))}", ""))
                lines += [(f"    {e.path}", core.human(e.size)) for e in g]
            return groups, lines
        def done(out):
            groups, lines = out
            large_state["dup_groups"] = groups
            large_state["entries"] = []
            large_tree.delete(*large_tree.get_children())
            for text, size in lines:
                large_tree.insert("", "end", text=text, values=(size,))
            set_status("重复文件查找完成（哈希比对内容；可按保留策略清理副本，进回收站）"
                       if lines else "没找到重复文件")
        bg(work, done, "哈希比对中…")
    def do_move():
        chosen = [large_state["entries"][int(i)] for i in large_tree.selection()
                  if i.isdigit() and int(i) < len(large_state["entries"])]
        if not chosen:
            messagebox.showinfo("提示", "先找大文件并选中要搬移的文件。")
            return
        if not dest_var.get():
            messagebox.showinfo("提示", "先选择目标目录（如 D:\\大文件）。")
            return
        plan = core.plan_move(chosen, dest_var.get())
        preview = "\n".join(f"{core.human(i.size)}  {i.src} → {i.dest}"
                            for i in plan[:15])
        if not messagebox.askyesno("搬移确认",
                f"将搬移 {len(plan)} 个文件（合计 "
                f"{core.human(sum(i.size for i in plan))}）：\n\n{preview}\n\n确认搬移？"):
            set_status("已取消搬移，什么都没动")
            return
        def done(res):
            set_status(f"搬移完成：{len(res.moved)} 个，源盘释放约 "
                       f"{core.human(res.freed)}")
            msg = f"已搬移 {len(res.moved)} 个文件。"
            if res.skipped or res.errors:
                msg += "\n跳过/失败：\n" + "\n".join(res.skipped + res.errors)
            messagebox.showinfo("搬移完成", msg)
            do_large()
        bg(lambda: core.move_files(chosen, dest_var.get(), confirmed=True,
                                   leave_shortcut=shortcut_var.get()),
           done, "搬移中…")
    def do_old():
        def done(entries):
            large_state["entries"] = entries
            large_tree.delete(*large_tree.get_children())
            for i, e in enumerate(entries):
                large_tree.insert("", "end", iid=str(i), text=str(e.path),
                                  values=(core.human(e.size),))
            set_status(f"找到 {len(entries)} 个一年没动的大文件（只提示）"
                       if entries else "没找到长期未用的大文件")
        bg(lambda: core.find_old(path_var.get(), 365, 10), done, "查找旧文件中…")
    def do_shred():
        chosen = [large_state["entries"][int(i)] for i in large_tree.selection()
                  if i.isdigit() and int(i) < len(large_state["entries"])]
        if len(chosen) != 1:
            messagebox.showinfo("提示", "选中一个文件再粉碎（多轮覆写，不可恢复）。")
            return
        target = chosen[0].path
        if not messagebox.askyesno("粉碎确认",
                f"将多轮覆写并删除（不可恢复，SSD 上效果有限）：\n{target}\n\n确认粉碎？"):
            return
        def done(ok):
            set_status("已粉碎。" if ok else "粉碎失败（文件不存在或受保护）。")
            if ok:
                do_large()
        bg(lambda: core.shred(target), done, "粉碎中…")
    def selected_large():
        return [large_state["entries"][int(i)] for i in large_tree.selection()
                if i.isdigit() and int(i) < len(large_state["entries"])]
    def do_file_op(action):
        chosen = selected_large()
        if not chosen:
            messagebox.showinfo("提示", "先找大文件/旧文件并选中要操作的文件。")
            return
        dest_dir, new_name = None, None
        if action in ("copy", "move"):
            dest_dir = filedialog.askdirectory(title="选择目标目录")
            if not dest_dir:
                return
        if action == "rename":
            if len(chosen) != 1:
                messagebox.showinfo("提示", "重命名一次选一个文件。")
                return
            new_name = simpledialog.askstring("重命名", "新名字：",
                                              initialvalue=chosen[0].path.name, parent=root)
            if not new_name:
                return
        try:
            plan = core.plan_file_operation(chosen, action, dest_dir, new_name)
        except ValueError as e:
            messagebox.showwarning("无法操作", str(e))
            return
        labels = {"copy": "复制", "move": "移动", "trash": "删除到回收站", "rename": "重命名"}
        preview = "\n".join(f"{i.src}" + (f" → {i.dest}" if i.dest else " → 回收站/隔离区")
                            for i in plan[:15])
        if not messagebox.askyesno(f"{labels[action]}确认",
                f"将{labels[action]} {len(plan)} 项（合计 "
                f"{core.human(sum(i.size for i in plan))}）：\n\n{preview}\n\n确认？"):
            set_status("已取消，什么都没动")
            return
        if action in ("trash", "move") and not ask_gate(f"{labels[action]}文件"):
            return
        def done(res):
            set_status(f"{labels[action]}完成：{len(res.done)} 项"
                       + (f"，源位置释放约 {core.human(res.freed)}" if res.freed else ""))
            if res.skipped or res.errors:
                messagebox.showinfo("部分跳过", "\n".join(res.skipped + res.errors))
            if res.done:
                core.append_note(f"文件操作 {action} {len(res.done)} 项")
                do_large()
        bg(lambda: core.execute_file_operation(
            chosen, action, dest_dir, new_name, confirmed=True,
            whitelist=core.load_whitelist()), done, f"{labels[action]}中…")
    def do_copy_paths():
        chosen = selected_large()
        if chosen:
            copy_text("\n".join(str(e.path) for e in chosen), "文件路径")
        else:
            messagebox.showinfo("提示", "先选中文件。")
    def do_reveal():
        chosen = selected_large()
        if not chosen:
            messagebox.showinfo("提示", "先选中一个文件。")
            return
        import subprocess as _sp
        try:
            _sp.Popen(core.reveal_command(chosen[0].path))
        except OSError as e:
            messagebox.showwarning("打不开", f"无法打开文件管理器：{e}")
    for _label, _act in [("复制到…", "copy"), ("移动到…", "move"),
                         ("删除到回收站", "trash"), ("重命名", "rename")]:
        ttk.Button(ops3, text=_label,
                   command=lambda a=_act: do_file_op(a)).pack(side="left", padx=3)
    ttk.Button(ops3, text="复制路径", command=do_copy_paths).pack(side="left", padx=3)
    ttk.Button(ops3, text="打开所在位置", command=do_reveal).pack(side="left", padx=3)
    ttk.Label(ops3, text="重复文件保留", font=font).pack(side="left", padx=(14, 2))
    keep_var = tk.StringVar(value="newest")
    ttk.Combobox(ops3, textvariable=keep_var, width=10, state="readonly",
                 values=["newest", "oldest", "shortest"]).pack(side="left")
    def do_dup_clean():
        groups = large_state.get("dup_groups") or []
        if not groups:
            messagebox.showinfo("提示", "先点「找重复文件」。")
            return
        kept, remove = core.plan_duplicate_cleanup(groups, keep=keep_var.get())
        labels = {"newest": "最新一份", "oldest": "最旧一份", "shortest": "路径最短一份"}
        preview = "\n".join(f"删副本 {e.path}" for e in remove[:12])
        if not messagebox.askyesno("重复副本清理确认",
                f"每组保留{labels[keep_var.get()]}，其余 {len(remove)} 份移到回收站"
                f"（合计 {core.human(sum(e.size for e in remove))}）：\n\n{preview}\n\n确认？"):
            set_status("已取消，什么都没删")
            return
        if not ask_gate("清理重复副本"):
            return
        def done(res):
            core.append_note(f"重复副本清理 {res.removed} 项，释放约 {core.human(res.freed)}")
            set_status(f"重复副本清理完成：{res.removed} 项，释放约 {core.human(res.freed)}")
            if res.skipped_protected or res.skipped_whitelist or res.errors:
                messagebox.showinfo("部分跳过",
                    f"保护跳过 {res.skipped_protected}，白名单跳过 {res.skipped_whitelist}\n"
                    + "\n".join(res.errors))
            do_dup()
        bg(lambda: core.clean_paths(remove, core.load_whitelist(), confirmed=True),
           done, "清理重复副本中…")
    ttk.Button(ops3, text="清理重复副本", command=do_dup_clean).pack(side="left", padx=4)
    large_btn.configure(command=do_large)
    old_btn.configure(command=do_old)
    shred_btn.configure(command=do_shred)
    dup_btn.configure(command=do_dup)
    move_btn.configure(command=do_move)

    # ---------- 文件搜索 ----------
    tab5 = make_tab("文件搜索")
    bar5 = ttk.LabelFrame(tab5, text="文件名搜索（子串或 *.mp4 通配符；空格=且，!词=排除，|=或）",
                          padding=8)
    bar5.pack(fill="x")
    query_var = tk.StringVar()
    q_entry = ttk.Entry(bar5, textvariable=query_var, font=font)
    q_entry.pack(side="left", fill="x", expand=True)
    sort_var = tk.StringVar(value="size")
    ttk.Combobox(bar5, textvariable=sort_var, values=["size", "name", "mtime"],
                 width=8, state="readonly").pack(side="left", padx=6)
    regex_var = tk.BooleanVar(value=False)
    ttk.Checkbutton(bar5, text="正则", variable=regex_var).pack(side="left", padx=4)
    search_btn = ttk.Button(bar5, text="搜索", style="Accent.TButton")
    search_btn.pack(side="left")
    export_btn = ttk.Button(bar5, text="导出 CSV")
    export_btn.pack(side="left", padx=6)
    ttk.Label(tab5, text="限定目录遍历（目录用「空间分析」页选的路径）；"
              "无 NTFS MFT 索引，整盘搜索比 Everything 慢，如实说明。",
              font=font).pack(anchor="w", pady=(6, 0))
    search_frame = ttk.Frame(tab5)
    search_frame.pack(fill="both", expand=True, pady=6)
    search_tree = treeview(search_frame, [("#0", "路径"), ("size", "大小"),
                                          ("kind", "类型")], [640, 100, 80])
    search_state = {"hits": []}
    def do_search():
        if not query_var.get().strip():
            messagebox.showinfo("提示", "输入要找的文件名或通配符，如 report 或 *.mp4")
            return
        def done(hits):
            search_state["hits"] = hits
            search_tree.delete(*search_tree.get_children())
            for h in hits:
                search_tree.insert("", "end", text=str(h.path),
                                   values=(core.human(h.size),
                                           "文件夹" if h.is_dir else "文件"))
            set_status(f"搜索完成：{len(hits)} 条结果")
        def work():
            try:
                return core.search_files(query_var.get(), [path_var.get()],
                                         sort=sort_var.get(), regex=regex_var.get())
            except ValueError as e:
                return str(e)
        def done2(out):
            if isinstance(out, str):
                messagebox.showwarning("正则写错了", out)
                set_status(out)
                return
            done(out)
        bg(work, done2, "搜索中…")
    def do_export():
        if not search_state["hits"]:
            messagebox.showinfo("提示", "先搜索，再导出。")
            return
        out = filedialog.asksaveasfilename(defaultextension=".csv",
                                           filetypes=[("CSV", "*.csv")])
        if out:
            core.export_search_csv(search_state["hits"], out)
            set_status(f"搜索结果已导出：{out}")
    def selected_hits():
        idx = [search_tree.index(i) for i in search_tree.selection()]
        return [search_state["hits"][i] for i in idx if i < len(search_state["hits"])]
    def do_search_copy():
        hits = selected_hits()
        if hits:
            copy_text("\n".join(str(h.path) for h in hits), "文件路径")
        else:
            messagebox.showinfo("提示", "先搜索并选中结果。")
    def do_search_trash():
        hits = selected_hits()
        if not hits:
            messagebox.showinfo("提示", "先搜索并选中要删除的结果。")
            return
        preview = "\n".join(str(h.path) for h in hits[:15])
        if not messagebox.askyesno("删除确认",
                f"将把 {len(hits)} 项移到回收站/隔离区（可找回）：\n\n{preview}\n\n确认？"):
            return
        if not ask_gate("删除文件"):
            return
        def done(res):
            set_status(f"已移到回收站 {len(res.done)} 项，释放约 {core.human(res.freed)}")
            if res.skipped or res.errors:
                messagebox.showinfo("部分跳过", "\n".join(res.skipped + res.errors))
            do_search()
        bg(lambda: core.execute_file_operation(
            hits, "trash", confirmed=True, whitelist=core.load_whitelist()),
           done, "删除中…")
    ttk.Button(bar5, text="复制路径", command=do_search_copy).pack(side="left", padx=3)
    ttk.Button(bar5, text="删除到回收站", command=do_search_trash).pack(side="left")
    search_btn.configure(command=do_search)
    export_btn.configure(command=do_export)
    q_entry.bind("<Return>", lambda _e: do_search())

    # ---------- 已装软件 / 卸载 ----------
    tab6 = make_tab("已装软件")
    bar6 = ttk.LabelFrame(tab6, text="已装软件（卸载调用系统卸载命令，确认后才执行，之后自动提示残留）",
                          padding=8)
    bar6.pack(fill="x")
    filter_var = tk.StringVar()
    ttk.Entry(bar6, textvariable=filter_var, width=24, font=font).pack(side="left")
    apps_btn = ttk.Button(bar6, text="刷新列表", style="Accent.TButton")
    apps_btn.pack(side="left", padx=6)
    uninstall_btn = ttk.Button(bar6, text="卸载选中软件")
    uninstall_btn.pack(side="left")
    apps_frame = ttk.Frame(tab6); apps_frame.pack(fill="both", expand=True, pady=6)
    apps_tree = treeview(apps_frame, [("#0", "软件"), ("ver", "版本"),
                                      ("size", "大小"), ("pub", "发布者"),
                                      ("src", "来源")],
                         [300, 100, 90, 200, 120])
    apps_tree.configure(selectmode="browse")
    apps_state = {"apps": []}
    def do_apps():
        def done(apps):
            if filter_var.get().strip():
                apps = [a for a in apps
                        if filter_var.get().lower() in a.name.lower()]
            apps_state["apps"] = apps
            apps_tree.delete(*apps_tree.get_children())
            for i, a in enumerate(apps):
                apps_tree.insert("", "end", iid=str(i), text=a.name,
                                 values=(a.version,
                                         core.human(a.size) if a.size else "-",
                                         a.publisher, a.source))
            set_status(f"已装软件 {len(apps)} 个（选中一个可卸载）" if apps
                       else "没读到已装软件列表（可能无权限）")
        bg(core.list_installed_apps, done, "读取已装软件列表中…")
    def do_uninstall():
        sel = apps_tree.selection()
        if not sel:
            messagebox.showinfo("提示", "先刷新列表并选中要卸载的软件。")
            return
        app = apps_state["apps"][int(sel[0])]
        if not messagebox.askyesno("卸载确认",
                f"将卸载：{app.name} {app.version}\n"
                f"卸载命令：{app.uninstall_command or '（无）'}\n\n"
                "确认卸载？（卸载后会自动扫描相关残留并提示）"):
            set_status("已取消卸载，什么都没做")
            return
        def work():
            ok, msg = core.run_uninstall(app, confirmed=True)
            left = core.leftovers_after_uninstall(app) if ok else []
            return ok, msg, left
        def done(result):
            ok, msg, left = result
            set_status(msg)
            if left:
                detail = "\n".join(f"[{i.confidence}置信] {i.kind} "
                                   f"{core.human(i.size)} {i.path}" for i in left[:15])
                messagebox.showinfo("卸载完成 + 残留提示",
                    f"{msg}\n\n发现相关残留（只提示，清理请到「卸载残留」页）：\n{detail}")
            else:
                messagebox.showinfo("卸载结果", msg)
            do_apps()
        bg(work, done, f"正在卸载 {app.name}…请按卸载程序提示操作")
    apps_btn.configure(command=do_apps)
    uninstall_btn.configure(command=do_uninstall)

    # ---------- 卸载残留 ----------
    tab4 = make_tab("卸载残留")
    ttk.Label(tab4, text="已卸载软件没删干净的文件夹（高置信度已默认选中；"
              "注册表残留只提示不删；删除进回收站）", font=font_b).pack(anchor="w")
    lo_frame = ttk.Frame(tab4); lo_frame.pack(fill="both", expand=True, pady=6)
    lo_tree = treeview(lo_frame, [("#0", "残留"), ("size", "大小"),
                                  ("conf", "置信度")], [680, 100, 80])
    lo_state = {"items": []}
    btns4 = ttk.Frame(tab4); btns4.pack(fill="x")
    def do_leftover_scan():
        def done(items):
            lo_state["items"] = items
            lo_tree.delete(*lo_tree.get_children())
            for i, it in enumerate(items):
                mark = "" if it.cleanable else "（只提示）"
                lo_tree.insert("", "end", iid=str(i),
                               text=f"{it.kind}{mark}  {it.path} — {it.reason}",
                               values=(core.human(it.size), it.confidence))
                if it.cleanable and it.confidence == "高":
                    lo_tree.selection_add(str(i))
            high = [i for i in items if i.cleanable and i.confidence == "高"]
            set_status(f"残留扫描完成：共 {len(items)} 项，高置信度 {len(high)} 项"
                       f"（约 {core.human(sum(i.size for i in high))}）可一键全清"
                       if items else "没发现卸载残留，挺干净")
        bg(core.scan_leftovers, done, "扫描卸载残留中…只看不删")
    def do_leftover_clean(auto=False):
        if auto:
            chosen = [i for i in lo_state["items"]
                      if i.cleanable and i.confidence == "高"]
        else:
            chosen = [lo_state["items"][int(i)] for i in lo_tree.selection()
                      if lo_state["items"][int(i)].cleanable]
        if not chosen:
            messagebox.showinfo("提示", "没有可清理的残留，先点「扫描残留」。")
            return
        preview = "\n".join(f"{i.kind}：{i.path}（{core.human(i.size)}）"
                            for i in chosen[:20])
        if len(chosen) > 20:
            preview += f"\n…等共 {len(chosen)} 项"
        if not messagebox.askyesno("残留清理确认",
                f"将清理以下卸载残留（进回收站，可找回）：\n\n{preview}\n\n"
                f"合计约 {core.human(sum(i.size for i in chosen))}\n确认清理？"):
            set_status("已取消清理，什么都没删")
            return
        if not ask_gate("清理残留"):
            return
        def done(res):
            core.append_note(f"残留清理 {res.removed} 项，释放约 {core.human(res.freed)}")
            set_status(f"残留清理完成：{res.removed} 项，释放约 {core.human(res.freed)}")
            messagebox.showinfo("完成", f"已清理 {res.removed} 项，"
                                f"释放约 {core.human(res.freed)}")
            do_leftover_scan()
        bg(lambda: core.clean_leftovers(chosen, core.load_whitelist(), auto=auto),
           done, "清理残留中…")
    ttk.Button(btns4, text="扫描残留", style="Accent.TButton",
               command=do_leftover_scan).pack(side="left")
    ttk.Button(btns4, text="自动清理高置信度",
               command=lambda: do_leftover_clean(auto=True)).pack(side="left", padx=6)
    ttk.Button(btns4, text="清理选中项",
               command=lambda: do_leftover_clean(auto=False)).pack(side="left")

    # ---------- 定时清理 ----------
    tab7 = make_tab("定时清理")
    cfg = core.load_schedule()
    sched_box = ttk.LabelFrame(tab7, text="定时自动清理（只清低风险缓存类，进回收站，记日志）",
                               padding=10)
    sched_box.pack(fill="x")
    enabled_var = tk.BooleanVar(value=cfg.enabled)
    ttk.Checkbutton(sched_box, text="启用定时清理",
                    variable=enabled_var).grid(row=0, column=0, sticky="w", pady=4)
    ttk.Label(sched_box, text="每（天）", font=font).grid(row=0, column=1, padx=(16, 4))
    days_var = tk.StringVar(value=str(cfg.interval_days))
    ttk.Spinbox(sched_box, from_=1, to=365, textvariable=days_var,
                width=6, font=font).grid(row=0, column=2)
    ttk.Label(sched_box, text="时刻 HH:MM", font=font).grid(row=0, column=3, padx=(16, 4))
    time_var = tk.StringVar(value=cfg.time_of_day)
    ttk.Entry(sched_box, textvariable=time_var, width=8,
              font=font).grid(row=0, column=4)
    ttk.Label(sched_box, text="自动清理类别（只允许安全类别）：",
              font=font_b).grid(row=1, column=0, columnspan=5, sticky="w", pady=(10, 4))
    cat_vars = {}
    labels = {"temp": "临时文件", "thumb": "缩略图", "cache": "用户缓存",
              "chrome": "Chrome 缓存", "edge": "Edge 缓存",
              "firefox": "Firefox 缓存", "logs": "日志(低风险时)"}
    for j, key in enumerate(sorted(core.SAFE_AUTO_CATEGORIES)):
        var = tk.BooleanVar(value=key in cfg.categories)
        cat_vars[key] = var
        ttk.Checkbutton(sched_box, text=labels.get(key, key),
                        variable=var).grid(row=2 + j // 4, column=j % 4,
                                           sticky="w", padx=6, pady=2)
    sched_info = tk.StringVar()
    def refresh_sched_info():
        c = core.load_schedule()
        import datetime as _dt
        nxt = core.next_run_time(c)
        sched_info.set(
            f"当前：{'启用' if c.enabled else '未启用'}，每 {c.interval_days} 天 "
            f"{c.time_of_day}，类别 {','.join(c.categories) or '（无）'}；"
            f"下次到期 {'—' if not nxt else _dt.datetime.fromtimestamp(nxt).strftime('%Y-%m-%d %H:%M')}；"
            f"日志 {core.schedule_log_path()}")
    ttk.Label(tab7, textvariable=sched_info, font=font,
              wraplength=940).pack(anchor="w", pady=8)
    btns7 = ttk.Frame(tab7); btns7.pack(fill="x")
    def do_save_schedule():
        try:
            days = int(days_var.get())
        except ValueError:
            messagebox.showwarning("输入有误", "间隔天数请输入 1–365 的整数")
            return
        new = core.ScheduleConfig(
            enabled=enabled_var.get(), interval_days=days,
            time_of_day=time_var.get().strip(),
            categories=[k for k, v in cat_vars.items() if v.get()],
            last_run=core.load_schedule().last_run).sanitized()
        core.save_schedule(new)
        refresh_sched_info()
        set_status("定时清理配置已保存（只清安全类别）")
        messagebox.showinfo("已保存", "定时清理配置已保存。\n\n"
                            + core.schedule_os_instructions(new))
    def do_schedule_run():
        c = core.load_schedule()
        if not core.is_schedule_due(c):
            messagebox.showinfo("未到期", "定时清理还没到期，什么都没删。")
            return
        if not messagebox.askyesno("定时清理确认",
                f"已到期，将清理安全类别 {','.join(c.categories)}"
                "（进回收站，记日志）。确认执行？"):
            return
        def done(out):
            refresh_sched_info()
            set_status(out.get("log") or "定时清理未执行")
            messagebox.showinfo("定时清理完成", out.get("log", "未执行"))
        bg(lambda: core.run_scheduled_clean(
            c, config_path=core.schedule_config_path()), done, "定时清理中…")
    ttk.Button(btns7, text="保存设置", style="Accent.TButton",
               command=do_save_schedule).pack(side="left")
    ttk.Button(btns7, text="检查到期并执行",
               command=do_schedule_run).pack(side="left", padx=6)
    ttk.Label(tab7, text="说明：打开程序时可点「检查到期并执行」；无人值守请把 "
              "schedule-run 挂到系统计划任务（保存设置时给出命令）。"
              "自动模式绝不删用户文件/回收站/中高风险类别。",
              font=font, wraplength=940).pack(anchor="w", pady=10)
    refresh_sched_info()


    # ---------- v1.3 保护与日志：白名单 + 密码锁 + 清理笔记 + 报告 ----------
    tab8 = make_tab("保护与日志")
    left8 = ttk.Frame(tab8); left8.pack(side="left", fill="both", expand=True, padx=(0, 8))
    right8 = ttk.Frame(tab8); right8.pack(side="right", fill="both", expand=True)
    wl_box = ttk.LabelFrame(left8, text="白名单（永不清理，路径或通配符）", padding=8)
    wl_box.pack(fill="both", expand=True)
    wl_list = tk.Listbox(wl_box, font=font, height=8)
    wl_list.pack(fill="both", expand=True)
    text_widgets.append(wl_list)
    wl_entry_var = tk.StringVar()
    ttk.Entry(wl_box, textvariable=wl_entry_var, font=font).pack(fill="x", pady=6)
    wl_btns = ttk.Frame(wl_box); wl_btns.pack(fill="x")
    def refresh_whitelist():
        wl_list.delete(0, "end")
        for e in core.load_whitelist():
            wl_list.insert("end", e)
        lock_status.set("密码保护：已设置（改白名单/执行清理需验证）"
                        if core.has_password() else "密码保护：未设置")
    def wl_password():
        if not core.has_password():
            return None
        return simpledialog.askstring("密码保护", "请输入保护密码以修改白名单：",
                                      show="*", parent=root)
    def do_wl_add():
        entry = wl_entry_var.get().strip()
        if not entry:
            # 没填就弹目录选择，方便把重要文件夹加进白名单
            entry = filedialog.askdirectory(title="选择要保护的文件夹") or ""
            if not entry:
                return
        try:
            core.add_whitelist(entry, password=wl_password())
        except PermissionError as e:
            messagebox.showwarning("已取消", str(e)); return
        wl_entry_var.set("")
        refresh_whitelist()
        set_status(f"已加入白名单（永不清理）：{entry}")
    def do_wl_remove():
        sel = wl_list.curselection()
        if not sel:
            messagebox.showinfo("提示", "先在列表里选中要移除的条目。")
            return
        entry = wl_list.get(sel[0])
        if not messagebox.askyesno("移除白名单",
                f"移除后该路径将不再受保护：\n{entry}\n\n确认移除？"):
            return
        try:
            core.remove_whitelist(entry, password=wl_password())
        except PermissionError as e:
            messagebox.showwarning("已取消", str(e)); return
        refresh_whitelist()
        set_status(f"已移出白名单：{entry}")
    ttk.Button(wl_btns, text="添加（填路径或选文件夹）", style="Accent.TButton",
               command=do_wl_add).pack(side="left")
    ttk.Button(wl_btns, text="移除选中", command=do_wl_remove).pack(side="left", padx=6)

    lock_box = ttk.LabelFrame(left8, text="密码保护（学火绒：锁设置防顺手改动）", padding=8)
    lock_box.pack(fill="x", pady=(8, 0))
    lock_status = tk.StringVar()
    ttk.Label(lock_box, textvariable=lock_status, font=font_b).pack(anchor="w")
    ttk.Label(lock_box, text="本地只存 PBKDF2 哈希不存明文；只防顺手改设置/误删，"
              "防不住能直接读写你用户目录的人（删锁文件即可重置），不是加密保险箱。"
              "开启后定时清理暂停，需手动输入密码清理。",
              font=font, wraplength=430).pack(anchor="w", pady=4)
    lock_btns = ttk.Frame(lock_box); lock_btns.pack(fill="x")
    def do_set_password():
        current = None
        if core.has_password():
            current = simpledialog.askstring("修改密码", "当前密码：", show="*", parent=root)
            if current is None:
                return
        new = simpledialog.askstring("设置密码", "新密码（至少4位，建议6位以上）：",
                                     show="*", parent=root)
        if not new:
            return
        again = simpledialog.askstring("设置密码", "再输一次新密码：", show="*", parent=root)
        if new != again:
            messagebox.showwarning("不一致", "两次输入不一致，未设置。")
            return
        ok, msg = core.set_password(new, current)
        messagebox.showinfo("密码保护", msg)
        refresh_whitelist()
    def do_remove_password():
        if not core.has_password():
            messagebox.showinfo("提示", "还没有设置密码。")
            return
        pw = simpledialog.askstring("解除保护", "输入当前密码：", show="*", parent=root)
        ok, msg = core.remove_password(pw)
        messagebox.showinfo("密码保护", msg)
        refresh_whitelist()
    ttk.Button(lock_btns, text="设置/修改密码", command=do_set_password).pack(side="left")
    ttk.Button(lock_btns, text="解除保护", command=do_remove_password).pack(side="left", padx=6)

    notes_box = ttk.LabelFrame(right8, text="清理日志笔记", padding=8)
    notes_box.pack(fill="both", expand=True)
    notes_text = tk.Text(notes_box, font=font, height=12, wrap="word")
    notes_text.pack(fill="both", expand=True)
    text_widgets.append(notes_text)
    note_var = tk.StringVar()
    ttk.Entry(notes_box, textvariable=note_var, font=font).pack(fill="x", pady=6)
    notes_btns = ttk.Frame(notes_box); notes_btns.pack(fill="x")
    def refresh_notes():
        notes_text.delete("1.0", "end")
        lines = core.load_notes()
        notes_text.insert("1.0", "\n".join(lines) if lines
                          else "还没有记录。每次清理/文件操作会自动记一条，也可手动记笔记。")
        notes_text.see("end")
    def do_add_note():
        if not note_var.get().strip():
            messagebox.showinfo("提示", "先写一句笔记，如「微信文件下月再清」。")
            return
        core.append_note(note_var.get())
        note_var.set("")
        refresh_notes()
    ttk.Button(notes_btns, text="记一条笔记", style="Accent.TButton",
               command=do_add_note).pack(side="left")
    ttk.Button(notes_btns, text="刷新", command=refresh_notes).pack(side="left", padx=6)
    ttk.Button(notes_btns, text="复制日志", command=lambda: copy_text(
        "\n".join(core.load_notes()), "清理日志")).pack(side="left")
    report_box = ttk.LabelFrame(right8, text="最近一次清理报告", padding=8)
    report_box.pack(fill="x", pady=(8, 0))
    ttk.Label(report_box, text="清理后自动生成前后对比报告，可保存 HTML/文本或一键复制分享。",
              font=font, wraplength=430).pack(anchor="w", pady=(0, 6))
    ttk.Button(report_box, text="保存报告", command=save_report_dialog).pack(side="left")
    ttk.Button(report_box, text="复制报告", command=copy_report).pack(side="left", padx=6)
    refresh_whitelist()
    refresh_notes()


    # ---------- v1.4 深度分析：类型/年龄/开发产物/空文件/启动项/磁盘/规则/隔离区 ----------
    tab9 = make_tab("深度分析")
    bar9 = ttk.LabelFrame(tab9, text="深度分析（目录用「空间分析」页选的路径；清理一律预览确认进回收站）",
                          padding=8)
    bar9.pack(fill="x")
    deep_frame = ttk.Frame(tab9); deep_frame.pack(fill="both", expand=True, pady=6)
    deep_tree = treeview(deep_frame, [("#0", "项目"), ("size", "大小"),
                                      ("info", "说明")], [560, 100, 340])
    deep_state = {"mode": "", "paths": [], "items": []}
    btns9 = ttk.Frame(tab9); btns9.pack(fill="x")

    def deep_show(mode, rows, paths=None, items=None, status=""):
        deep_state.update(mode=mode, paths=paths or [], items=items or [])
        deep_tree.delete(*deep_tree.get_children())
        for i, (text, size, info) in enumerate(rows):
            deep_tree.insert("", "end", iid=str(i), text=text, values=(size, info))
        if status:
            set_status(status)

    def do_types():
        def work():
            r = core.scan(path_var.get())
            return r, core.category_stats(r), core.file_type_stats(r, top=30)
        def done(out):
            r, cats, types = out
            rows = [(f"【大类】{t.category}", core.human(t.size),
                     f"{t.count} 个文件，占 {t.size / r.total * 100:.1f}%" if r.total else "")
                    for t in cats]
            rows += [(f"{t.ext}（{t.category}）", core.human(t.size), f"{t.count} 个文件")
                     for t in types]
            deep_show("types", rows, status=f"类型统计完成：共 {core.human(r.total)}，"
                      "一眼看出空间被哪类文件吃了（只看不删）")
        bg(work, done, "统计文件类型中…")

    def do_ages():
        def work():
            r = core.scan(path_var.get())
            return r, core.age_stats(r)
        def done(out):
            r, buckets = out
            rows = [(b["label"], core.human(b["size"]),
                     f"{b['count']} 个文件，占 {b['size'] / r.total * 100:.1f}%" if r.total else "")
                    for b in buckets]
            deep_show("ages", rows, status="年龄分布完成：1年以上没动的大文件"
                      "可去「大文件/搬移」页找旧文件处理（只看不删）")
        bg(work, done, "统计年龄分布中…")

    def do_dev_artifacts():
        def done(items):
            rows = [(f"[{i.risk}风险] {i.kind}  {i.path}", core.human(i.size),
                     f"{i.evidence}；{i.age_days:.0f}天没动；删后：{i.regen}")
                    for i in items]
            deep_show("dev", rows, paths=[i.path for i in items], items=items,
                      status=f"开发产物 {len(items)} 处，合计约 "
                      f"{core.human(sum(i.size for i in items))}；选中后点「清理选中项」"
                      "（低风险可再生，中风险重建/重下耗时请慎选）" if items
                      else "没发现开发产物")
            for i, it in enumerate(items):
                if it.risk == "低":
                    deep_tree.selection_add(str(i))
        bg(lambda: core.scan_dev_artifacts(path_var.get()), done,
           "扫描开发产物中…只看不删")

    def do_clutter():
        def done(items):
            rows = [(f"[{i.kind}] {i.path}", core.human(i.size) if i.size else "-",
                     i.reason) for i in items]
            deep_show("clutter", rows, paths=[i.path for i in items], items=items,
                      status=f"空文件夹/0字节/失效链接共 {len(items)} 项；"
                      "选中后点「清理选中项」（进回收站）" if items else "挺整洁，没发现")
            for i in range(len(items)):
                deep_tree.selection_add(str(i))
        bg(lambda: core.scan_clutter(path_var.get()), done, "扫描空文件/失效链接中…")

    def do_startup():
        def done(items):
            rows = [(f"{i.name}" + ("【失效】" if i.exists is False else "")
                     + ("（已禁用）" if not i.enabled else ""),
                     "-", f"[{i.source}] {i.command}") for i in items]
            broken = sum(1 for i in items if i.exists is False)
            deep_show("startup", rows,
                      status=f"启动项 {len(items)} 个，其中失效 {broken} 个；"
                      "只读清单不擅自禁用，禁用请去系统设置/任务管理器")
        bg(core.list_startup_items, done, "读取启动项中…")

    def do_disks():
        def done(vols):
            rows = [(v.mount, core.human(v.free) + " 可用",
                     f"已用 {core.human(v.used)} / {core.human(v.total)}（{v.percent:.0f}%）"
                     + ("  ⚠ 快满了" if v.percent >= 90 else "")) for v in vols]
            deep_show("disks", rows, status=f"磁盘总览：{len(vols)} 个分区（只读）")
        bg(core.list_volumes, done, "读取磁盘总览中…")

    def do_rules():
        def done(out):
            cats, errors = out
            rows = [(f"{c.name} — {c.desc}", core.human(c.size),
                     f"风险:{c.risk}，{c.count} 个文件") for c in cats]
            rows += [("提示：" + e, "-", "") for e in errors]
            deep_show("rules", rows, items=cats,
                      status="自定义规则扫描完成；选中后点「清理选中项」"
                      if cats else "还没有自定义规则（格式见 README）")
        bg(core.scan_custom_rules, done, "扫描自定义规则中…")

    def do_quarantine():
        def done(items):
            import datetime as _dt
            rows = [(f"{i.path.name}（原：{i.original or '旧版本隔离，无记录'}）",
                     core.human(i.size),
                     _dt.datetime.fromtimestamp(i.trashed_at).strftime("%Y-%m-%d %H:%M")
                     + f" 批次 {i.batch}") for i in items]
            deep_show("quarantine", rows, items=items,
                      status=f"隔离区 {len(items)} 项，合计 {core.human(sum(i.size for i in items))}；"
                      "选中可恢复，旧项可永久清理真正释放空间" if items else "隔离区是空的")
        bg(core.list_quarantine, done, "读取隔离区中…")

    def deep_selected_idx():
        return [int(i) for i in deep_tree.selection() if i.isdigit()]

    def do_deep_clean():
        mode = deep_state["mode"]
        if mode == "rules":
            chosen = [deep_state["items"][i] for i in deep_selected_idx()
                      if deep_state["items"][i].size > 0]
            if not chosen:
                messagebox.showinfo("提示", "先扫描自定义规则并选中要清理的类别。")
                return
            preview = "\n".join(f"{c.name}：{core.human(c.size)}" for c in chosen)
            if not messagebox.askyesno("自定义规则清理确认",
                    f"将按自定义规则清理（进回收站）：\n\n{preview}\n\n确认？"):
                return
            if not ask_gate("按自定义规则清理"):
                return
            def done(res):
                core.append_note(f"自定义规则清理 {res.removed} 项，释放约 {core.human(res.freed)}")
                set_status(f"清理完成：{res.removed} 项，释放约 {core.human(res.freed)}")
                do_rules()
            bg(lambda: core.clean_categories(chosen, core.load_whitelist()),
               done, "清理中…")
            return
        if mode not in ("dev", "clutter"):
            messagebox.showinfo("提示", "先扫描「开发产物」或「空文件/失效链接」并选中项目。")
            return
        paths = [deep_state["paths"][i] for i in deep_selected_idx()]
        if not paths:
            messagebox.showinfo("提示", "先选中要清理的项目。")
            return
        preview = "\n".join(str(p) for p in paths[:15])
        if not messagebox.askyesno("清理确认",
                f"将把 {len(paths)} 项移到回收站/隔离区（可恢复）：\n\n{preview}\n\n确认？"):
            set_status("已取消，什么都没删")
            return
        if not ask_gate("执行清理"):
            return
        def done(res):
            core.append_note(f"深度清理({mode}) {res.removed} 项，释放约 {core.human(res.freed)}")
            set_status(f"清理完成：{res.removed} 项，释放约 {core.human(res.freed)}")
            if res.errors:
                messagebox.showinfo("部分跳过", "\n".join(res.errors))
            (do_dev_artifacts if mode == "dev" else do_clutter)()
        bg(lambda: core.clean_paths(paths, core.load_whitelist(), confirmed=True),
           done, "清理中…")

    def do_quarantine_restore():
        if deep_state["mode"] != "quarantine":
            messagebox.showinfo("提示", "先点「隔离区」列出内容并选中要恢复的项。")
            return
        items = [deep_state["items"][i] for i in deep_selected_idx()]
        if not items:
            messagebox.showinfo("提示", "先选中要恢复的隔离项。")
            return
        preview = "\n".join(f"{i.path.name} → {i.original or '（无原路径记录）'}"
                            for i in items[:15])
        if not messagebox.askyesno("恢复确认",
                f"将恢复 {len(items)} 项到原路径（同名自动改名不覆盖）：\n\n{preview}\n\n确认？"):
            return
        def done(res):
            set_status(f"已恢复 {res.removed} 项（{core.human(res.freed)}）")
            if res.errors:
                messagebox.showinfo("部分跳过", "\n".join(res.errors))
            do_quarantine()
        bg(lambda: core.restore_quarantine(items, confirmed=True), done, "恢复中…")

    def do_quarantine_purge():
        if deep_state["mode"] != "quarantine":
            messagebox.showinfo("提示", "先点「隔离区」看清里面有什么，再永久清理旧项。")
            return
        days = simpledialog.askinteger("永久清理隔离区",
            "永久删除隔离超过多少天的项目？（删除后不可恢复）",
            initialvalue=30, minvalue=0, parent=root)
        if days is None:
            return
        import time as _time
        chosen = [i for i in deep_state["items"]
                  if i.trashed_at <= _time.time() - days * 86400]
        if not chosen:
            messagebox.showinfo("提示", f"没有隔离超过 {days} 天的项目，什么都没删。")
            return
        preview = "\n".join(f"{core.human(i.size)}  {i.path.name}" for i in chosen[:15])
        if not messagebox.askyesno("永久删除确认",
                f"将永久删除 {len(chosen)} 项（合计 {core.human(sum(i.size for i in chosen))}），"
                f"不可恢复：\n\n{preview}\n\n确认？"):
            set_status("已取消，什么都没删")
            return
        if not ask_gate("永久清理隔离区"):
            return
        def done(res):
            core.append_note(f"隔离区永久清理 {res.removed} 项，释放约 {core.human(res.freed)}")
            set_status(f"隔离区已永久清理 {res.removed} 项，释放约 {core.human(res.freed)}")
            do_quarantine()
        bg(lambda: core.purge_quarantine(days, confirmed=True), done, "清理隔离区中…")

    for _label, _fn in [("类型统计", do_types), ("年龄分布", do_ages),
                        ("开发产物", do_dev_artifacts),
                        ("空文件/失效链接", do_clutter), ("启动项", do_startup),
                        ("磁盘总览", do_disks), ("自定义规则", do_rules),
                        ("隔离区", do_quarantine)]:
        ttk.Button(bar9, text=_label, command=_fn).pack(side="left", padx=3)
    ttk.Button(btns9, text="清理选中项", style="Accent.TButton",
               command=do_deep_clean).pack(side="left")
    ttk.Button(btns9, text="恢复选中隔离项",
               command=do_quarantine_restore).pack(side="left", padx=6)
    ttk.Button(btns9, text="永久清理隔离区旧项",
               command=do_quarantine_purge).pack(side="left")
    ttk.Label(btns9, text="Ctrl+F 快速跳到文件搜索", font=font).pack(side="left", padx=10)
    root.bind("<Control-f>", lambda _e: (nb.select(tab5), q_entry.focus_set()))

    # ---------- 主题 ----------
    def apply_theme(name):
        theme["name"] = name
        p = PALETTES[name]
        root.configure(bg=p["bg"])
        header.configure(bg=p["header"])
        title_lbl.configure(bg=p["header"], fg=p["header_text"])
        sub_lbl.configure(bg=p["header"], fg=p["header_text"])
        status_bar.configure(bg=p["surface"], fg=p["text"])
        theme_btn.configure(text="☀️ 浅色" if name == "dark" else "🌙 深色")
        style.configure(".", background=p["bg"], foreground=p["text"],
                        font=font, bordercolor=p["border"])
        style.configure("TFrame", background=p["bg"])
        style.configure("TLabel", background=p["bg"], foreground=p["text"])
        style.configure("TLabelframe", background=p["bg"], foreground=p["text"])
        style.configure("TLabelframe.Label", background=p["bg"],
                        foreground=p["muted"], font=font_b)
        style.configure("TButton", background=p["surface"], foreground=p["text"],
                        padding=(12, 6), bordercolor=p["border"])
        style.map("TButton", background=[("active", p["border"])])
        style.configure("Accent.TButton", background=p["accent"],
                        foreground=p["accent_text"], font=font_b,
                        padding=(14, 6))
        style.map("Accent.TButton", background=[("active", p["accent"])])
        style.configure("TEntry", fieldbackground=p["surface"],
                        foreground=p["text"], padding=5)
        style.configure("TCombobox", fieldbackground=p["surface"],
                        foreground=p["text"])
        style.configure("TSpinbox", fieldbackground=p["surface"],
                        foreground=p["text"], arrowcolor=p["text"])
        style.configure("TCheckbutton", background=p["bg"], foreground=p["text"])
        style.configure("TNotebook", background=p["bg"], bordercolor=p["border"])
        style.configure("TNotebook.Tab", background=p["surface"],
                        foreground=p["muted"], padding=(14, 7), font=font)
        style.map("TNotebook.Tab",
                  background=[("selected", p["accent"])],
                  foreground=[("selected", p["accent_text"])])
        style.configure("Treeview", background=p["surface"],
                        fieldbackground=p["surface"], foreground=p["text"],
                        rowheight=26, font=font)
        style.configure("Treeview.Heading", background=p["bg"],
                        foreground=p["muted"], font=font_b, padding=6)
        style.map("Treeview", background=[("selected", p["accent"])],
                  foreground=[("selected", p["accent_text"])])
        canvas.configure(bg=p["surface"], highlightbackground=p["border"])
        for w in text_widgets:
            try:
                w.configure(bg=p["surface"], fg=p["text"],
                            insertbackground=p["text"],
                            selectbackground=p["accent"],
                            selectforeground=p["accent_text"],
                            highlightbackground=p["border"])
            except Exception:
                pass
        draw_treemap()
    theme_btn.configure(command=lambda: apply_theme(
        "dark" if theme["name"] == "light" else "light"))
    apply_theme("light")

    root.mainloop()
    return 0
