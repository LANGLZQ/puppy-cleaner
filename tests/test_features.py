import json
import os
import tempfile
import time
import unittest
from pathlib import Path

from diskcore import core


class TestFeatures(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    # ---- 已装软件解析（模拟数据，不真卸载） ----
    def test_parse_windows_entries(self):
        apps = core.parse_windows_uninstall_entries([
            {"DisplayName": "Foo App", "DisplayVersion": "1.0",
             "Publisher": "Foo Inc", "InstallLocation": r"C:\Program Files\Foo",
             "UninstallString": r'"C:\Program Files\Foo\uninstall.exe" /S',
             "EstimatedSize": 10240, "InstallDate": "20260101"},
            {"DisplayName": "Foo App", "DisplayVersion": "1.0"},      # 重复去重
            {"DisplayName": "Hidden", "SystemComponent": "1"},       # 系统组件不列
            {"DisplayName": ""},                                     # 空名不列
            {"DisplayName": "Bar", "EstimatedSize": "bad"},          # 坏大小不崩
        ])
        self.assertEqual([a.name for a in apps], ["Bar", "Foo App"])
        foo = apps[1]
        self.assertEqual(foo.size, 10240 * 1024)
        self.assertEqual(foo.publisher, "Foo Inc")

    def test_parse_desktop_and_dpkg(self):
        app = core.parse_desktop_file(
            "[Desktop Entry]\nName=My Editor\nExec=myeditor %F\n", "/x/myeditor.desktop")
        self.assertEqual(app.name, "My Editor")
        self.assertIsNone(core.parse_desktop_file(
            "[Desktop Entry]\nName=Hidden\nNoDisplay=true\n"))
        apps = core.parse_dpkg_status(
            "Package: htop\nStatus: install ok installed\nVersion: 3.0\n"
            "Installed-Size: 500\nMaintainer: A <a@b>\n\n"
            "Package: gone\nStatus: deinstall ok config-files\nVersion: 1\n")
        self.assertEqual([a.name for a in apps], ["htop"])
        self.assertEqual(core.build_uninstall_argv(apps[0]),
                         ["sudo", "apt-get", "remove", "htop"])
        bad = core.InstalledApp("x", source="dpkg", package="a;rm -rf /")
        self.assertEqual(core.build_uninstall_argv(bad), [])  # 包名注入拒绝

    def test_list_apps_from_fixtures(self):
        desk = self.root / "applications"; desk.mkdir()
        (desk / "foo.desktop").write_text(
            "[Desktop Entry]\nName=Foo\nExec=foo\n", encoding="utf-8")
        status = self.root / "status"
        status.write_text("Package: htop\nStatus: install ok installed\n"
                          "Version: 3\n", encoding="utf-8")
        apps_dir = self.root / "Applications"; (apps_dir / "Bar.app").mkdir(parents=True)
        if core.platform.system() == "Darwin":
            apps = core.list_installed_apps(applications_dirs=[apps_dir])
            self.assertEqual([a.name for a in apps], ["Bar"])
        elif core.platform.system() != "Windows":
            apps = core.list_installed_apps(desktop_dirs=[desk],
                                            dpkg_status_path=status)
            self.assertEqual({a.name for a in apps}, {"Foo", "htop"})

    def test_run_uninstall_requires_confirm_and_mock(self):
        app = core.InstalledApp("Foo", uninstall_command="foo-uninstall --all",
                                source="windows-registry")
        ok, _ = core.run_uninstall(app, confirmed=False,
                                   runner=lambda *a, **k: self.fail("不该执行"))
        self.assertFalse(ok)
        calls = []
        class R: returncode = 0
        ok, msg = core.run_uninstall(
            app, confirmed=True,
            runner=lambda argv, timeout: calls.append(argv) or R())
        self.assertTrue(ok)
        self.assertEqual(calls, [["foo-uninstall", "--all"]])
        desk = core.InstalledApp("Foo", source="desktop")
        self.assertFalse(core.run_uninstall(desk, confirmed=True)[0])

    def test_leftovers_after_uninstall_linkage(self):
        pf = self.root / "Program Files"; pf.mkdir()
        gone = pf / "FooApp"; gone.mkdir()
        (gone / "config.ini").write_bytes(b"c" * 100)
        other = pf / "OtherApp"; other.mkdir()
        (other / "x.ini").write_bytes(b"x" * 100)
        app = core.InstalledApp("FooApp", install_location=str(gone))
        left = core.leftovers_after_uninstall(
            app, roots=[("Program Files", pf)])
        self.assertEqual([i.path.name for i in left], ["FooApp"])

    # ---- 定时清理 ----
    def test_schedule_sanitize_and_due(self):
        cfg = core.ScheduleConfig(enabled=True, interval_days=7,
                                  time_of_day="00:00",
                                  categories=["temp", "recycle", "wechat", "temp"])
        cfg = cfg.sanitized()
        self.assertEqual(cfg.categories, ["temp"])  # 危险类别被剔除
        now = time.time()
        self.assertTrue(core.is_schedule_due(cfg, now))            # 从未跑过
        cfg.last_run = now - 8 * 86400
        self.assertTrue(core.is_schedule_due(cfg, now))
        cfg.last_run = now - 1 * 86400
        self.assertFalse(core.is_schedule_due(cfg, now))
        cfg.enabled = False
        cfg.last_run = None
        self.assertFalse(core.is_schedule_due(cfg, now))
        self.assertIsNone(core.next_run_time(cfg, now))

    def test_schedule_save_load_and_run(self):
        junk = self.root / "junk"; junk.mkdir()
        (junk / "a.tmp").write_bytes(b"a" * 1000)
        keep = self.root / "keep"; keep.mkdir()
        (keep / "b.tmp").write_bytes(b"b" * 1000)
        defs = [("temp", "临时", "", "低", [junk], False),
                ("recycle", "回收站", "", "中", [keep], False),
                ("wechat", "微信", "", "高", [keep], True)]
        cats = core.scan_junk(defs)
        cfg_path = self.root / "sched.json"
        log_path = self.root / "sched.log"
        cfg = core.ScheduleConfig(enabled=True, interval_days=1,
                                  time_of_day="00:00",
                                  categories=["temp", "recycle", "wechat"])
        core.save_schedule(cfg, cfg_path)
        loaded = core.load_schedule(cfg_path)
        self.assertEqual(loaded.categories, ["temp"])
        old_home = os.environ.get("HOME"); os.environ["HOME"] = str(self.root)
        old_trash = os.environ.get("PUPPY_CLEANER_TRASH_DIR")
        os.environ["PUPPY_CLEANER_TRASH_DIR"] = str(self.root / ".puppy-cleaner-trash")
        try:
            out = core.run_scheduled_clean(loaded, cats=cats,
                                           config_path=cfg_path,
                                           log_path=log_path)
        finally:
            if old_home: os.environ["HOME"] = old_home
            if old_trash: os.environ["PUPPY_CLEANER_TRASH_DIR"] = old_trash
            else: os.environ.pop("PUPPY_CLEANER_TRASH_DIR", None)
        self.assertTrue(out["ran"])
        self.assertEqual(out["categories"], ["temp"])
        self.assertFalse((junk / "a.tmp").exists())       # 进隔离区
        self.assertTrue((keep / "b.tmp").exists())        # 危险类别没碰
        self.assertIn("定时清理", log_path.read_text(encoding="utf-8"))
        self.assertIsNotNone(core.load_schedule(cfg_path).last_run)
        # 未到期不删
        out2 = core.run_scheduled_clean(core.load_schedule(cfg_path), cats=cats,
                                        config_path=cfg_path, log_path=log_path)
        self.assertFalse(out2["ran"])
        # 损坏配置不崩
        cfg_path.write_text("{bad json", encoding="utf-8")
        self.assertFalse(core.load_schedule(cfg_path).enabled)

    # ---- 大文件搬移 ----
    def test_move_files(self):
        src = self.root / "src"; src.mkdir()
        big = src / "movie.mp4"; big.write_bytes(b"m" * 5000)
        dest = self.root / "dest"; dest.mkdir()
        (dest / "movie.mp4").write_bytes(b"old")          # 同名冲突
        plan = core.plan_move([big], dest)
        self.assertEqual(plan[0].dest.name, "movie-1.mp4")
        res = core.move_files([big], dest, confirmed=False)
        self.assertEqual(res.moved, [])
        self.assertTrue(big.exists())                     # 未确认不动
        res = core.move_files([big], dest, confirmed=True, leave_shortcut=True)
        self.assertEqual(len(res.moved), 1)
        self.assertEqual(res.freed, 5000)
        self.assertTrue((dest / "movie.mp4").exists())    # 原有文件没被覆盖
        self.assertEqual((dest / "movie-1.mp4").stat().st_size, 5000)
        self.assertTrue(big.is_symlink() or
                        (src / "movie.mp4.moved.txt").exists())
        record = (dest / ".puppy-cleaner-moves.jsonl").read_text(encoding="utf-8")
        self.assertIn("movie-1.mp4", json.loads(record)["to"])
        # 不存在的文件跳过不崩
        res = core.move_files([self.root / "nope.bin"], dest, confirmed=True)
        self.assertEqual(len(res.skipped), 1)

    # ---- treemap ----
    def test_squarify_layout(self):
        rects = core.squarify_layout(
            [("a", 50), ("b", 30), ("c", 20), ("zero", 0)], 0, 0, 100, 100)
        self.assertEqual(len(rects), 3)
        total_area = sum(r.w * r.h for r in rects)
        self.assertAlmostEqual(total_area, 10000, places=4)
        by_label = {r.label: r for r in rects}
        self.assertAlmostEqual(by_label["a"].w * by_label["a"].h, 5000, places=4)
        for r in rects:  # 在画布内
            self.assertGreaterEqual(r.x, -1e-9)
            self.assertLessEqual(r.x + r.w, 100 + 1e-6)
            self.assertLessEqual(r.y + r.h, 100 + 1e-6)
        # 不重叠
        for i, r1 in enumerate(rects):
            for r2 in rects[i + 1:]:
                overlap_x = max(0, min(r1.x + r1.w, r2.x + r2.w) - max(r1.x, r2.x))
                overlap_y = max(0, min(r1.y + r1.h, r2.y + r2.h) - max(r1.y, r2.y))
                self.assertAlmostEqual(overlap_x * overlap_y, 0, places=6)
        self.assertEqual(core.squarify_layout([], 0, 0, 100, 100), [])
        self.assertEqual(core.squarify_layout([("a", 1)], 0, 0, 0, 100), [])
        many = core.squarify_layout([(f"f{i}", 100 - i) for i in range(40)],
                                    0, 0, 800, 600)
        self.assertAlmostEqual(sum(r.w * r.h for r in many), 480000, places=2)

    # ---- 文件搜索 ----
    def test_search_files(self):
        (self.root / "docs").mkdir()
        (self.root / "docs" / "Report2026.pdf").write_bytes(b"r" * 3000)
        (self.root / "docs" / "report-draft.pdf").write_bytes(b"d" * 1000)
        (self.root / "movie.mp4").write_bytes(b"m" * 9000)
        (self.root / "song.mp3").write_bytes(b"s" * 500)
        hits = core.search_files("report", [self.root])
        self.assertEqual([h.path.name for h in hits],
                         ["Report2026.pdf", "report-draft.pdf"])  # 按大小排序
        hits = core.search_files("*.mp4", [self.root])
        self.assertEqual([h.path.name for h in hits], ["movie.mp4"])
        hits = core.search_files("report !draft", [self.root])
        self.assertEqual([h.path.name for h in hits], ["Report2026.pdf"])
        hits = core.search_files("*.mp4|*.mp3", [self.root], sort="name")
        self.assertEqual([h.path.name for h in hits], ["movie.mp4", "song.mp3"])
        hits = core.search_files("docs", [self.root])
        self.assertTrue(hits[0].is_dir)
        self.assertEqual(hits[0].size, 4000)
        self.assertEqual(core.search_files("", [self.root]), [])
        self.assertEqual(core.search_files("不存在xyz", [self.root]), [])
        out = core.export_search_csv(core.search_files("report", [self.root]),
                                     self.root / "hits.csv")
        self.assertIn("Report2026.pdf", out.read_text(encoding="utf-8-sig"))

    # ---- 优化：缩略图只清缓存文件、重复抽样哈希 ----
    def test_thumb_pattern_only_cache_files(self):
        explorer = self.root / "Explorer"; explorer.mkdir()
        (explorer / "thumbcache_32.db").write_bytes(b"t" * 100)
        (explorer / "desktop.ini").write_bytes(b"d" * 50)
        defs = [("thumb", "缩略图", "", "低", [explorer], False,
                 ["thumbcache*.db", "iconcache*.db"])]
        cats = core.scan_junk(defs)
        self.assertEqual((cats[0].size, cats[0].count), (100, 1))
        res = core.clean_categories(cats, permanent=True)
        self.assertEqual(res.removed, 1)
        self.assertTrue((explorer / "desktop.ini").exists())


if __name__ == "__main__":
    unittest.main()


class TestSelfUseRegressions(unittest.TestCase):
    def test_xdg_dirs_not_leftovers_and_next_run_due(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            share = root / "share"; (share / "applications").mkdir(parents=True)
            (share / "applications" / "x.desktop").write_text(
                "[Desktop Entry]\nName=X\nExec=/bin/true\n", encoding="utf-8")
            items = core.scan_leftovers([("~/.local/share", share)],
                                        installed_names=set(),
                                        installed_locations=[],
                                        include_registry=False)
            self.assertEqual(items, [])
        cfg = core.ScheduleConfig(enabled=True, time_of_day="00:00",
                                  categories=["temp"])
        now = time.time()
        self.assertTrue(core.is_schedule_due(cfg, now))
        self.assertEqual(core.next_run_time(cfg, now), now)

    def test_temp_age_filter(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            fresh = root / "fresh.tmp"; fresh.write_bytes(b"f" * 100)
            stale = root / "stale.tmp"; stale.write_bytes(b"s" * 200)
            old = time.time() - 48 * 3600
            os.utime(stale, (old, old))
            defs = [("temp", "临时", "", "低", [root], False, [], 24)]
            cats = core.scan_junk(defs)
            self.assertEqual((cats[0].size, cats[0].count), (200, 1))
            res = core.clean_categories(cats, permanent=True)
            self.assertEqual(res.removed, 1)
            self.assertTrue(fresh.exists())
            self.assertFalse(stale.exists())


class TestSnapshot(unittest.TestCase):
    def test_snapshot_compare(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "a").mkdir(); (root / "a" / "f.bin").write_bytes(b"x" * 1000)
            snap = root / "snap.json"
            core.save_scan_snapshot(core.scan(root), snap)
            (root / "a" / "g.bin").write_bytes(b"y" * 500)
            diffs = core.compare_with_snapshot(snap, core.scan(root))
            self.assertEqual(diffs[0][1], 500)
