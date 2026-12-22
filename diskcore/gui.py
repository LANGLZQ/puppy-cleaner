"""图形界面（tkinter，轻量）：空间分析 / 垃圾清理 / 大文件重复 三个页签。
学 WinDirStat 占比条、火绒分类勾选、CCleaner 清理前预览确认。"""
from __future__ import annotations

import threading
from pathlib import Path

from . import core


def run_gui() -> int:
    try:
        import tkinter as tk
        from tkinter import filedialog, messagebox, ttk
    except ImportError:
        print("当前环境没有 tkinter，请用命令行：puppy-cleaner scan / junk / clean")
        return 1

    root = tk.Tk()
    root.title(f"{core.APP_NAME} v{core.VERSION}（无广告无捆绑）")
    root.geometry("900x600")
    nb = ttk.Notebook(root)
    nb.pack(fill="both", expand=True)

    def bg(fn, done):
        threading.Thread(target=lambda: root.after(0, done, fn()), daemon=True).start()

    # ---- 空间分析 ----
    tab1 = ttk.Frame(nb); nb.add(tab1, text="空间分析")
    top = ttk.Frame(tab1); top.pack(fill="x", padx=8, pady=6)
    path_var = tk.StringVar(value=str(Path.home()))
    ttk.Entry(top, textvariable=path_var, width=60).pack(side="left")
    ttk.Button(top, text="选择目录",
               command=lambda: path_var.set(filedialog.askdirectory() or path_var.get())
               ).pack(side="left", padx=4)
    status1 = tk.StringVar(value="选目录后点扫描，看空间被谁吃了")
    tree = ttk.Treeview(tab1, columns=("size", "pct", "bar"), show="tree headings")
    tree.heading("#0", text="文件夹/文件"); tree.heading("size", text="大小")
    tree.heading("pct", text="占比"); tree.heading("bar", text="占比条")
    tree.column("#0", width=480); tree.column("size", width=100)
    tree.column("pct", width=70); tree.column("bar", width=200)
    tree.pack(fill="both", expand=True, padx=8)
    ttk.Label(tab1, textvariable=status1).pack(anchor="w", padx=8, pady=4)

    def do_scan():
        status1.set("扫描中…")
        def work():
            return core.scan(path_var.get())
        def done(r):
            tree.delete(*tree.get_children())
            for e in r.dirs[:100]:
                pct = e.size / r.total * 100 if r.total else 0
                tree.insert("", "end", text=str(e.path),
                            values=(core.human(e.size), f"{pct:.1f}%", "█" * int(pct / 2)))
            for e in r.files[:50]:
                pct = e.size / r.total * 100 if r.total else 0
                tree.insert("", "end", text="📄 " + str(e.path),
                            values=(core.human(e.size), f"{pct:.1f}%", "█" * int(pct / 2)))
            total, used, free = core.disk_usage(path_var.get())
            status1.set(f"共 {core.human(r.total)}，用时 {r.elapsed:.1f}s；"
                        f"磁盘可用 {core.human(free)} / {core.human(total)}")
        bg(work, done)
    ttk.Button(top, text="扫描", command=do_scan).pack(side="left")

    # ---- 垃圾清理 ----
    tab2 = ttk.Frame(nb); nb.add(tab2, text="垃圾清理")
    status2 = tk.StringVar(value="先扫描，只看不删；勾选后清理前会再次确认")
    list_frame = ttk.Frame(tab2); list_frame.pack(fill="both", expand=True, padx=8, pady=6)
    checks: list[tuple[tk.BooleanVar, core.JunkCategory]] = []

    def do_junk_scan():
        status2.set("扫描垃圾中…")
        def done(cats):
            for w in list_frame.winfo_children():
                w.destroy()
            checks.clear()
            for c in cats:
                var = tk.BooleanVar(value=(c.risk == "低" and not c.user_data))
                checks.append((var, c))
                label = (f"{c.name}  {core.human(c.size)}（{c.count} 个）"
                         f"  风险:{c.risk} — {c.desc}")
                ttk.Checkbutton(list_frame, text=label, variable=var,
                                state="disabled" if c.user_data else "normal"
                                ).pack(anchor="w")
            total = sum(c.size for c in cats if not c.user_data)
            status2.set(f"可清理合计约 {core.human(total)}（微信/QQ 等只提示，不清理）")
        bg(core.scan_junk, done)

    def do_clean():
        chosen = [c for v, c in checks if v.get() and not c.user_data and c.size > 0]
        if not chosen:
            messagebox.showinfo("提示", "没有勾选可清理的类别，先扫描。")
            return
        preview = "\n".join(f"{c.name}：{core.human(c.size)}" for c in chosen)
        if not messagebox.askyesno("清理确认",
                f"将清理以下内容（进回收站，可找回）：\n\n{preview}\n\n"
                f"合计约 {core.human(sum(c.size for c in chosen))}\n确认清理？"):
            return
        def done(res):
            messagebox.showinfo("完成",
                f"已清理 {res.removed} 项，释放约 {core.human(res.freed)}")
            do_junk_scan()
        bg(lambda: core.clean_categories(chosen, core.load_whitelist()), done)

    btns = ttk.Frame(tab2); btns.pack(fill="x", padx=8)
    ttk.Button(btns, text="扫描垃圾", command=do_junk_scan).pack(side="left")
    ttk.Button(btns, text="清理勾选项", command=do_clean).pack(side="left", padx=6)
    ttk.Label(tab2, textvariable=status2).pack(anchor="w", padx=8, pady=4)

    # ---- 大文件/重复 ----
    tab3 = ttk.Frame(nb); nb.add(tab3, text="大文件/重复文件")
    text = tk.Text(tab3, wrap="none")
    text.pack(fill="both", expand=True, padx=8, pady=6)

    def show(lines):
        text.delete("1.0", "end")
        text.insert("end", "\n".join(lines) or "没找到。")

    def do_large():
        show(["查找中…"])
        bg(lambda: [f"{core.human(e.size):>10}  {e.path}"
                    for e in core.find_large(path_var.get(), 100)], show)

    def do_dup():
        show(["哈希比对中…"])
        def work():
            lines = []
            for g in core.find_duplicates(path_var.get()):
                lines.append(f"{len(g)} 份 × {core.human(g[0].size)}：")
                lines += [f"    {e.path}" for e in g]
            return lines
        bg(work, show)

    btns3 = ttk.Frame(tab3); btns3.pack(fill="x", padx=8, pady=4)
    ttk.Button(btns3, text="找大文件(>100MB)", command=do_large).pack(side="left")
    ttk.Button(btns3, text="找重复文件", command=do_dup).pack(side="left", padx=6)
    ttk.Label(btns3, text="目录用「空间分析」页选的路径；只提示，删除请自行确认").pack(side="left")

    root.mainloop()
    return 0
