"""v1.4 测试：类型/年龄统计、开发产物与缓存、空文件/失效链接、隔离区恢复、
重复保留策略、启动项、磁盘总览、自定义规则、正则搜索。
全部在临时目录+假 HOME 里跑，绝不碰真实系统目录。"""
import json
import os
import plistlib
import tempfile
import time
import unittest
from pathlib import Path

from diskcore import core


class V14Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.old_env = {k: os.environ.get(k) for k in
                        ("HOME", "USERPROFILE", "LOCALAPPDATA", "APPDATA",
                         "PUPPY_CLEANER_TRASH_DIR")}
        self.old_home = self.old_env["HOME"]
        self.old_trash = self.old_env["PUPPY_CLEANER_TRASH_DIR"]
        os.environ["HOME"] = str(self.home); os.environ["USERPROFILE"] = str(self.home)
        # 假 HOME 下 AppData 也指向假目录，绝不串真实用户目录
        os.environ["LOCALAPPDATA"] = str(self.home / "AppData/Local")
        os.environ["APPDATA"] = str(self.home / "AppData/Roaming")
        os.environ["PUPPY_CLEANER_TRASH_DIR"] = str(self.home / ".puppy-cleaner-trash")
        self.work = self.root / "work"
        self.work.mkdir()

    def tearDown(self):
        for k, v in self.old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.tmp.cleanup()


class TestAnalyze(V14Base):
    def test_type_category_age_and_json(self):
        (self.work / "a.mp4").write_bytes(b"x" * 3000)
        (self.work / "b.mp4").write_bytes(b"x" * 1000)
        (self.work / "c.jpg").write_bytes(b"x" * 500)
        old = self.work / "old.pdf"
        old.write_bytes(b"x" * 2000)
        past = time.time() - 400 * 86400
        os.utime(old, (past, past))
        r = core.scan(self.work)
        types = {t.ext: t for t in core.file_type_stats(r)}
        self.assertEqual(types[".mp4"].size, 4000)
        self.assertEqual(types[".mp4"].category, "视频")
        cats = {t.category: t.size for t in core.category_stats(r)}
        self.assertEqual(cats["视频"], 4000)
        ages = {b["label"]: b["size"] for b in core.age_stats(r)}
        self.assertEqual(ages["1年以上"], 2000)
        self.assertEqual(ages["最近7天"], 4500)
        out = core.export_scan_json(r, self.root / "r.json")
        data = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(data["version"], "1.5.1")
        self.assertTrue(data["types"] and data["ages"])


class TestClutter(V14Base):
    def test_scan_and_clean_with_confirm_gate(self):
        (self.work / "empty" / "nested").mkdir(parents=True)
        (self.work / "zero.txt").write_bytes(b"")
        (self.work / "real.txt").write_text("hi")
        try:
            os.symlink(self.work / "gone-target", self.work / "broken-link")
        except OSError:
            pass
        items = core.scan_clutter(self.work)
        kinds = {(i.kind, i.path.name) for i in items}
        self.assertIn(("空文件夹", "empty"), kinds)       # 只报最外层
        self.assertNotIn(("空文件夹", "nested"), kinds)
        self.assertIn(("0字节文件", "zero.txt"), kinds)
        if (self.work / "broken-link").is_symlink():
            self.assertIn(("失效链接", "broken-link"), kinds)
        # 未确认：什么都不删
        res = core.clean_paths([i.path for i in items])
        self.assertEqual(res.removed, 0)
        self.assertTrue((self.work / "zero.txt").exists())
        # 确认后进隔离区可找回，真实文件不动
        res = core.clean_paths([i.path for i in items], confirmed=True)
        self.assertEqual(res.removed, len(items))
        self.assertTrue((self.work / "real.txt").exists())
        self.assertFalse((self.work / "zero.txt").exists())
        self.assertTrue(core.list_quarantine())


class TestDevArtifacts(V14Base):
    def test_marker_required_for_generic_names(self):
        proj = self.work / "proj"; proj.mkdir()
        (proj / "package.json").write_text("{}")
        nm = proj / "node_modules" / "pkg"; nm.mkdir(parents=True)
        (nm / "index.js").write_bytes(b"x" * 2000)
        (proj / "__pycache__").mkdir()
        (proj / "__pycache__" / "a.pyc").write_bytes(b"x" * 100)
        (proj / "dist").mkdir(); (proj / "dist" / "out.js").write_bytes(b"x" * 500)
        bare = self.work / "bare"; bare.mkdir()
        (bare / "build").mkdir(); (bare / "build" / "mine.txt").write_text("我的文件")
        (bare / "target").mkdir(); (bare / "target" / "mine.txt").write_text("我的文件")
        venv = self.work / "venvproj" / ".venv"; venv.mkdir(parents=True)
        (venv / "pyvenv.cfg").write_text("home = /usr")
        items = core.scan_dev_artifacts(self.work)
        paths = {str(i.path) for i in items}
        self.assertIn(str(proj / "node_modules"), paths)
        self.assertIn(str(proj / "__pycache__"), paths)
        self.assertIn(str(proj / "dist"), paths)          # 有 package.json 标记
        self.assertNotIn(str(bare / "build"), paths)      # 裸 build 不误报
        self.assertNotIn(str(bare / "target"), paths)     # 裸 target 不误报
        self.assertIn(str(venv), paths)
        nm_item = [i for i in items if i.path.name == "node_modules"][0]
        self.assertEqual(nm_item.risk, "低")
        self.assertIn("package.json", nm_item.evidence)

    def test_global_dev_caches_in_fake_home(self):
        pip = self.home / ".cache" / "pip"; pip.mkdir(parents=True)
        (pip / "wheel").write_bytes(b"x" * 3000)
        npm = self.home / ".npm" / "_cacache"; npm.mkdir(parents=True)
        (npm / "blob").write_bytes(b"x" * 1000)
        # 模拟 Windows CI：LOCALAPPDATA/APPDATA 仍指向假 HOME 之外的
        # 真实用户目录，里面有大 pip 缓存，绝不能串进来算大小/被清理
        real_local = self.root / "real-user" / "AppData" / "Local"
        real_pip = real_local / "pip" / "Cache"; real_pip.mkdir(parents=True)
        (real_pip / "big.whl").write_bytes(b"x" * 3335845)
        os.environ["LOCALAPPDATA"] = str(real_local)
        os.environ["APPDATA"] = str(self.root / "real-user" / "AppData" / "Roaming")
        from unittest import mock
        with mock.patch.object(core.platform, "system", return_value="Windows"):
            cats = {c.key: c for c in core.scan_dev_caches()}
            self.assertEqual(cats["dev-pip"].size, 3000)
            for c in cats.values():
                for p in c.paths:
                    self.assertNotIn("real-user", str(p))
            # junk/残留根目录同样不串真实 AppData
            for _label, root in core.leftover_roots():
                self.assertNotIn("real-user", str(root))
        cats = {c.key: c for c in core.scan_dev_caches()}
        self.assertEqual(cats["dev-pip"].size, 3000)
        self.assertTrue((real_pip / "big.whl").exists())
        self.assertEqual(cats["dev-npm"].size, 1000)
        res = core.clean_categories([cats["dev-pip"]])
        self.assertGreaterEqual(res.removed, 1)
        self.assertFalse((pip / "wheel").exists())


class TestQuarantine(V14Base):
    def test_restore_to_original_and_no_overwrite(self):
        f = self.work / "doc.txt"; f.write_text("重要")
        self.assertTrue(core.send_to_trash(f))
        items = core.list_quarantine()
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].original, str(f.absolute()))
        # 未确认不恢复
        self.assertEqual(core.restore_quarantine(items).removed, 0)
        # 原位置被新文件占了：恢复自动改名不覆盖
        f.write_text("新文件")
        res = core.restore_quarantine(items, confirmed=True)
        self.assertEqual(res.removed, 1)
        self.assertEqual(f.read_text(), "新文件")
        restored = [p for p in self.work.iterdir() if p.name != "doc.txt"]
        self.assertEqual(len(restored), 1)
        self.assertEqual(restored[0].read_text(), "重要")

    def test_purge_only_old_and_only_inside(self):
        f = self.work / "a.txt"; f.write_text("x")
        core.send_to_trash(f)
        # 刚隔离的，purge --days 30 不该删
        res = core.purge_quarantine(30, confirmed=True)
        self.assertEqual(res.removed, 0)
        self.assertEqual(len(core.list_quarantine()), 1)
        # 未确认不删
        self.assertEqual(core.purge_quarantine(None).removed, 0)
        # 全部永久清理
        res = core.purge_quarantine(None, confirmed=True)
        self.assertEqual(res.removed, 1)
        self.assertEqual(core.list_quarantine(), [])


class TestDupKeep(V14Base):
    def test_keep_newest_oldest_shortest(self):
        a = self.work / "a.bin"; a.write_bytes(b"same" * 500)
        sub = self.work / "sub"; sub.mkdir()
        b = sub / "b.bin"; b.write_bytes(b"same" * 500)
        past = time.time() - 10 * 86400
        os.utime(a, (past, past))
        groups = core.find_duplicates(self.work, min_kb=0.1)
        self.assertEqual(len(groups), 1)
        kept, remove = core.plan_duplicate_cleanup(groups, keep="newest")
        self.assertEqual([e.path for e in kept], [b])
        kept, remove = core.plan_duplicate_cleanup(groups, keep="oldest")
        self.assertEqual([e.path for e in kept], [a])
        kept, remove = core.plan_duplicate_cleanup(groups, keep="shortest")
        self.assertEqual([e.path for e in kept], [a])
        res = core.clean_paths(remove, confirmed=True)
        self.assertEqual(res.removed, 1)
        self.assertTrue(a.exists())


class TestStartupAndVolumes(V14Base):
    def test_parsers_and_broken_flag(self):
        item = core.parse_startup_desktop(
            "[Desktop Entry]\nName=好软件\nExec=/no/such/app --flag\n", "x.desktop")
        self.assertEqual(item.name, "好软件")
        self.assertFalse(item.exists)
        item = core.parse_startup_desktop(
            "[Desktop Entry]\nName=关了的\nExec=/bin/true\n"
            "X-GNOME-Autostart-enabled=false\n")
        self.assertFalse(item.enabled)
        data = plistlib.dumps({"Label": "com.example.agent",
                               "ProgramArguments": ["/no/such/agent"],
                               "RunAtLoad": True})
        item = core.parse_launch_agent_plist(data, "a.plist")
        self.assertEqual(item.name, "com.example.agent")
        self.assertFalse(item.exists)
        items = core.parse_windows_run_entries(
            {"Good": '"C:\\\\no\\\\such.exe" /min'}, "HKCU Run")
        self.assertFalse(items[0].exists)
        auto = self.home / ".config" / "autostart"; auto.mkdir(parents=True)
        (auto / "x.desktop").write_text(
            "[Desktop Entry]\nName=X\nExec=/no/such/x\n", encoding="utf-8")
        listed = core.list_startup_items(autostart_dirs=[auto],
                                         launch_agent_dirs=[auto])
        if core.platform.system() == "Linux":
            self.assertTrue(any(i.name == "X" and i.exists is False for i in listed))

    def test_proc_mounts_and_volumes(self):
        mounts = core.parse_proc_mounts(
            "/dev/sda1 / ext4 rw 0 0\nproc /proc proc rw 0 0\n"
            "/dev/sdb1 /mnt/data\\040disk ntfs3 rw 0 0\ntmpfs /run tmpfs rw 0 0\n")
        self.assertEqual(mounts, ["/", "/mnt/data disk"])
        vols = core.list_volumes()
        self.assertTrue(vols)
        self.assertTrue(all(v.total > 0 and 0 <= v.percent <= 100 for v in vols))


class TestCustomRules(V14Base):
    def test_valid_rule_and_reject_protected(self):
        cache = self.work / "mycache"; cache.mkdir()
        (cache / "a.log").write_bytes(b"x" * 1000)
        (cache / "keep.txt").write_bytes(b"x" * 500)
        rules = self.home / ".puppy-cleaner-rules.json"
        rules.write_text(json.dumps([
            {"name": "我的缓存", "path": str(cache), "pattern": "*.log"},
            {"name": "坏规则", "path": str(self.home)},
            {"name": "不存在", "path": str(self.work / "nope")},
        ], ensure_ascii=False), encoding="utf-8")
        cats, errors = core.scan_custom_rules()
        self.assertEqual(len(cats), 1)
        self.assertEqual(cats[0].size, 1000)   # 只算 *.log
        self.assertEqual(len(errors), 2)       # 家目录被拒 + 不存在被跳过
        res = core.clean_categories(cats)
        self.assertEqual(res.removed, 1)
        self.assertTrue((cache / "keep.txt").exists())


class TestRegexSearch(V14Base):
    def test_regex_and_bad_regex(self):
        (self.work / "report-2024.pdf").write_bytes(b"x")
        (self.work / "report-final.pdf").write_bytes(b"x")
        (self.work / "notes.txt").write_bytes(b"x")
        hits = core.search_files(r"report-\d+\.pdf", [self.work], regex=True)
        self.assertEqual([h.path.name for h in hits], ["report-2024.pdf"])
        with self.assertRaises(ValueError):
            core.search_files("[unclosed", [self.work], regex=True)


if __name__ == "__main__":
    unittest.main()
