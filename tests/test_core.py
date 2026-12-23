import os
import tempfile
import unittest
from pathlib import Path

from diskcore import core


class TestDiskCleaner(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "big").mkdir()
        (self.root / "big" / "a.bin").write_bytes(b"x" * 300_000)
        (self.root / "big" / "song.mp3").write_bytes(b"y" * 50_000)
        (self.root / "small.txt").write_bytes(b"hello")
        (self.root / "dup1.bin").write_bytes(b"z" * 200_000)
        (self.root / "dup2.bin").write_bytes(b"z" * 200_000)

    def tearDown(self):
        self.tmp.cleanup()

    def test_scan_sizes_and_sort(self):
        r = core.scan(self.root)
        self.assertEqual(r.total, 300_000 + 50_000 + 5 + 400_000)
        self.assertEqual(r.dirs[0].path.name, "big")
        self.assertEqual(r.files[0].size, 300_000)

    def test_scan_pattern(self):
        r = core.scan(self.root, pattern="*.mp3")
        self.assertEqual(r.total, 50_000)
        self.assertEqual(len(r.files), 1)

    def test_export_csv_and_compare(self):
        r = core.scan(self.root)
        out = core.export_csv(r, self.root / "report.csv")
        self.assertIn("big", out.read_text(encoding="utf-8-sig"))
        (self.root / "big" / "more.bin").write_bytes(b"w" * 10_000)
        diffs = core.compare_scans(r, core.scan(self.root))
        self.assertEqual(diffs[0][1], 10_000)

    def test_large_and_duplicates(self):
        large = core.find_large(self.root, min_mb=0.2)
        self.assertTrue(any(e.path.name == "a.bin" for e in large))
        groups = core.find_duplicates(self.root, min_kb=10)
        self.assertEqual(len(groups), 1)
        self.assertEqual(len(groups[0]), 2)

    def test_junk_scan_and_clean_with_confirm_path(self):
        junk = self.root / "junkdir"
        junk.mkdir()
        (junk / "cache.tmp").write_bytes(b"c" * 10_000)
        (junk / "keep.txt").write_bytes(b"k" * 100)
        defs = [("test", "测试垃圾", "测试", "低", [junk], False),
                ("userdata", "用户数据", "只提示", "高", [junk], True)]
        cats = core.scan_junk(defs)
        self.assertEqual(cats[0].size, 10_100)
        # 用户数据类别拒绝清理
        res = core.clean_categories([cats[1]])
        self.assertEqual(res.removed, 0)
        self.assertTrue((junk / "cache.tmp").exists())
        # 白名单保护 keep.txt
        res = core.clean_categories([cats[0]], whitelist=["keep.txt"],
                                    permanent=True)
        self.assertEqual(res.removed, 1)
        self.assertFalse((junk / "cache.tmp").exists())
        self.assertTrue((junk / "keep.txt").exists())
        self.assertEqual(res.skipped_whitelist, 1)

    def test_clean_to_trash_is_recoverable(self):
        junk = self.root / "junk2"
        junk.mkdir()
        (junk / "a.tmp").write_bytes(b"a" * 1000)
        defs = [("t", "测试", "", "低", [junk], False)]
        cats = core.scan_junk(defs)
        old_home = os.environ.get("HOME")
        old_trash = os.environ.get("PUPPY_CLEANER_TRASH_DIR")
        os.environ["HOME"] = str(self.root)  # 隔离区落到临时目录
        # Windows 默认走系统回收站，必须显式指定隔离区才能验证可找回
        os.environ["PUPPY_CLEANER_TRASH_DIR"] = str(self.root / ".puppy-cleaner-trash")
        try:
            res = core.clean_categories(cats)
        finally:
            if old_home:
                os.environ["HOME"] = old_home
            if old_trash:
                os.environ["PUPPY_CLEANER_TRASH_DIR"] = old_trash
            else:
                os.environ.pop("PUPPY_CLEANER_TRASH_DIR", None)
        self.assertEqual(res.removed, 1)
        self.assertFalse((junk / "a.tmp").exists())
        recovered = list((self.root / ".puppy-cleaner-trash").rglob("a.tmp"))
        self.assertEqual(len(recovered), 1)

    def test_protected_paths(self):
        for p in core.protected_roots():
            self.assertTrue(core.is_protected(p))
        self.assertFalse(core.is_protected(self.root))

    def test_shred(self):
        f = self.root / "secret.txt"
        f.write_bytes(b"secret" * 1000)
        self.assertTrue(core.shred(f, passes=2))
        self.assertFalse(f.exists())

    def test_human_and_version(self):
        self.assertEqual(core.human(512), "512 B")
        self.assertIn("KB", core.human(2048))
        self.assertEqual(core.VERSION, "1.5.0")

    def _leftover_fixture(self):
        pf = self.root / "Program Files"; pf.mkdir()
        (pf / "EmptyApp").mkdir()                                  # 空文件夹残留
        gone = pf / "GoneApp"; gone.mkdir()
        (gone / "config.ini").write_bytes(b"c" * 5000)             # 无程序残留目录
        alive = pf / "AliveApp"; alive.mkdir()
        (alive / "alive.exe").write_bytes(b"MZ" * 1000)            # 还装着，不碰
        keep = pf / "Microsoft"; keep.mkdir()
        (keep / "x.log").write_bytes(b"x" * 100)                   # 系统厂商目录不碰
        appdata = self.root / "AppData"; appdata.mkdir()
        cfg = appdata / "OldSoft"; cfg.mkdir()
        (cfg / "cache.dat").write_bytes(b"d" * 3000)               # 配置残留（中置信）
        known = appdata / "KnownSoft"; known.mkdir()
        (known / "cache.dat").write_bytes(b"d" * 3000)             # 在已装名单，不报
        menu = self.root / "StartMenu"; menu.mkdir()
        (menu / "Gone.desktop").write_text(
            "[Desktop Entry]\nExec=/nonexistent/goneapp\n", encoding="utf-8")
        (menu / "Alive.desktop").write_text(
            f'[Desktop Entry]\nExec="{alive / "alive.exe"}"\n', encoding="utf-8")
        roots = [("Program Files", pf), ("AppData/Roaming", appdata),
                 ("开始菜单", menu)]
        return roots, pf, appdata, menu

    def test_scan_leftovers(self):
        roots, pf, appdata, menu = self._leftover_fixture()
        items = core.scan_leftovers(roots, installed_names={"knownsoft"},
                                    installed_locations=[],
                                    include_registry=False)
        by_name = {i.path.name: i for i in items}
        self.assertEqual(by_name["EmptyApp"].confidence, "高")
        self.assertEqual(by_name["EmptyApp"].kind, "空文件夹")
        self.assertEqual(by_name["GoneApp"].confidence, "高")
        self.assertEqual(by_name["GoneApp"].size, 5000)
        self.assertEqual(by_name["OldSoft"].confidence, "中")
        self.assertEqual(by_name["Gone.desktop"].kind, "失效快捷方式")
        for name in ("AliveApp", "Microsoft", "KnownSoft", "Alive.desktop"):
            self.assertNotIn(name, by_name)

    def test_clean_leftovers_auto_only_high(self):
        roots, pf, appdata, menu = self._leftover_fixture()
        items = core.scan_leftovers(roots, installed_names={"knownsoft"},
                                    installed_locations=[],
                                    include_registry=False)
        old_home = os.environ.get("HOME")
        old_trash = os.environ.get("PUPPY_CLEANER_TRASH_DIR")
        os.environ["HOME"] = str(self.root)
        os.environ["PUPPY_CLEANER_TRASH_DIR"] = str(self.root / ".puppy-cleaner-trash")
        try:
            res = core.clean_leftovers(items, auto=True)  # 自动模式只清高置信
        finally:
            if old_home:
                os.environ["HOME"] = old_home
            if old_trash:
                os.environ["PUPPY_CLEANER_TRASH_DIR"] = old_trash
            else:
                os.environ.pop("PUPPY_CLEANER_TRASH_DIR", None)
        self.assertEqual(res.removed, 3)  # EmptyApp + GoneApp + Gone.desktop
        self.assertFalse((pf / "EmptyApp").exists())
        self.assertFalse((pf / "GoneApp").exists())
        self.assertFalse((menu / "Gone.desktop").exists())
        self.assertTrue((appdata / "OldSoft").exists())      # 中置信自动模式不删
        self.assertTrue((pf / "AliveApp" / "alive.exe").exists())
        # 进隔离区可找回
        recovered = list((self.root / ".puppy-cleaner-trash").rglob("config.ini"))
        self.assertEqual(len(recovered), 1)
        # 手动确认后中置信也可清；白名单保护
        res = core.clean_leftovers(items, whitelist=["OldSoft"], auto=False)
        self.assertTrue((appdata / "OldSoft").exists())
        self.assertEqual(res.skipped_whitelist, 1)

    def test_leftover_protection(self):
        # 用户数据目录不碰、注册表残留只提示不删
        docs = self.root / "Documents" / "SomeApp"
        docs.mkdir(parents=True)
        (docs / "a.txt").write_bytes(b"a" * 10)
        item = core.Leftover(docs, "残留目录", 10, 1, "高", "测试")
        res = core.clean_leftovers([item], auto=True)
        self.assertEqual(res.removed, 0)
        self.assertTrue(docs.exists())
        reg = core.Leftover(self.root / "nope", "注册表残留(只提示)", 0, 0,
                            "中", "测试", cleanable=False)
        res = core.clean_leftovers([reg], auto=False)
        self.assertEqual(res.removed, 0)
        self.assertTrue(res.errors)


if __name__ == "__main__":
    unittest.main()
