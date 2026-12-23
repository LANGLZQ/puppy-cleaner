"""v1.3 测试：文件管理、清理前后报告、密码保护白名单、清理日志笔记。
全部在临时目录+假 HOME 里跑，绝不碰真实系统目录。"""
import os
import tempfile
import unittest
from pathlib import Path

from diskcore import core


class V13Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.old_home = os.environ.get("HOME")
        self.old_trash = os.environ.get("PUPPY_CLEANER_TRASH_DIR")
        os.environ["HOME"] = str(self.home); os.environ["USERPROFILE"] = str(self.home)
        os.environ["PUPPY_CLEANER_TRASH_DIR"] = str(self.home / ".puppy-cleaner-trash")
        self.work = self.root / "work"
        self.work.mkdir()
        (self.work / "big.bin").write_bytes(b"x" * 5000)
        (self.work / "keep.txt").write_text("重要", encoding="utf-8")

    def tearDown(self):
        if self.old_home:
            os.environ["HOME"] = self.old_home
        if self.old_trash:
            os.environ["PUPPY_CLEANER_TRASH_DIR"] = self.old_trash
        else:
            os.environ.pop("PUPPY_CLEANER_TRASH_DIR", None)
        self.tmp.cleanup()


class TestFileOps(V13Base):
    def test_copy_move_rename_trash_and_confirm_gate(self):
        dest = self.root / "dest"
        # 未确认：什么都不动
        res = core.execute_file_operation([self.work / "big.bin"], "copy", dest)
        self.assertEqual(res.done, [])
        self.assertFalse((dest / "big.bin").exists())
        # 复制 + 同名自动改名不覆盖
        res = core.execute_file_operation([self.work / "big.bin"], "copy", dest,
                                          confirmed=True)
        self.assertEqual(len(res.done), 1)
        res = core.execute_file_operation([self.work / "big.bin"], "copy", dest,
                                          confirmed=True)
        self.assertEqual(res.done[0].dest.name, "big-1.bin")
        self.assertTrue((self.work / "big.bin").exists())  # 复制不删源
        # 重命名：带路径分隔符拒绝；正常改名
        with self.assertRaises(ValueError):
            core.plan_file_operation([self.work / "keep.txt"], "rename",
                                     new_name="../evil.txt")
        res = core.execute_file_operation([self.work / "keep.txt"], "rename",
                                          new_name="keep2.txt", confirmed=True)
        self.assertEqual(len(res.done), 1)
        self.assertTrue((self.work / "keep2.txt").exists())
        # 移动
        res = core.execute_file_operation([self.work / "keep2.txt"], "move", dest,
                                          confirmed=True)
        self.assertEqual(len(res.done), 1)
        self.assertFalse((self.work / "keep2.txt").exists())
        self.assertEqual(res.freed, len("重要".encode()))
        # 删除到隔离区可找回（假 HOME）
        res = core.execute_file_operation([self.work / "big.bin"], "trash",
                                          confirmed=True)
        self.assertEqual(len(res.done), 1)
        self.assertFalse((self.work / "big.bin").exists())
        trashed = list((self.home / ".puppy-cleaner-trash").rglob("big.bin"))
        self.assertEqual(len(trashed), 1)

    def test_whitelist_and_protected_block_ops(self):
        wl = [str(self.work / "keep.txt")]
        res = core.execute_file_operation([self.work / "keep.txt"], "trash",
                                          confirmed=True, whitelist=wl)
        self.assertEqual(res.done, [])
        self.assertTrue((self.work / "keep.txt").exists())
        # 保护目录：/etc 不删不移（只做计划级断言，不真动）
        res = core.execute_file_operation([core.protected_roots()[0]], "trash",
                                          confirmed=True)
        self.assertEqual(res.done, [])
        self.assertTrue(any("保护" in s for s in res.skipped))
        # 目标在源目录内部拒绝
        sub = self.work / "sub"
        res = core.execute_file_operation([self.work], "move", sub, confirmed=True)
        self.assertEqual(res.done, [])
        self.assertTrue(self.work.exists())

    def test_reveal_command(self):
        cmd = core.reveal_command(self.work / "big.bin")
        self.assertTrue(cmd and str(self.work) in " ".join(cmd))


class TestReport(V13Base):
    def test_text_and_html_report_escape_and_save(self):
        result = core.CleanResult(freed=4000, removed=3)
        report = core.build_clean_report(
            {"临时文件": 5000, "<script>x</script>": 1000},
            {"临时文件": 1000, "<script>x</script>": 1000}, result,
            items=["临时文件 4.9 KB"], notes="测试备注",
            disk_free_before=10000, disk_free_after=14000)
        text = core.report_to_text(report)
        self.assertIn("清理前合计", text)
        self.assertIn("实际清理：3 项", text)
        self.assertIn("磁盘可用空间", text)
        html = core.report_to_html(report)
        self.assertIn("&lt;script&gt;", html)       # 转义，不注入
        self.assertNotIn("<script>x</script>", html)
        out_html = core.save_report(report, self.root / "r.html")
        out_txt = core.save_report(report, self.root / "r.txt")
        self.assertIn("<html", out_html.read_text(encoding="utf-8"))
        self.assertIn("清理前后对比报告", out_txt.read_text(encoding="utf-8"))


class TestPasswordWhitelist(V13Base):
    def test_password_lifecycle_and_whitelist_gate(self):
        self.assertFalse(core.has_password())
        self.assertTrue(core.verify_password(None))  # 未设密码不设防
        ok, _ = core.set_password("123")             # 太短拒绝
        self.assertFalse(ok)
        ok, msg = core.set_password("puppy123")
        self.assertTrue(ok)
        self.assertIn("防不住", msg)                  # 诚实说明
        self.assertTrue(core.has_password())
        raw = core.lock_path().read_text(encoding="utf-8")
        self.assertNotIn("puppy123", raw)             # 不存明文
        self.assertFalse(core.verify_password("wrong"))
        self.assertTrue(core.verify_password("puppy123"))
        self.assertFalse(core.check_password_gate("wrong")[0])
        # 白名单：无密码/错密码不能改，对密码能改
        with self.assertRaises(PermissionError):
            core.add_whitelist("/important", password="wrong")
        entries = core.add_whitelist("/important", password="puppy123")
        self.assertEqual(entries, ["/important"])
        self.assertEqual(core.load_whitelist(), ["/important"])
        with self.assertRaises(PermissionError):
            core.remove_whitelist("/important")
        self.assertEqual(core.remove_whitelist("/important", password="puppy123"), [])
        # 改密码需当前密码；解除需密码
        self.assertFalse(core.set_password("newpass1", "wrong")[0])
        self.assertTrue(core.set_password("newpass1", "puppy123")[0])
        self.assertFalse(core.remove_password("puppy123")[0])
        self.assertTrue(core.remove_password("newpass1")[0])
        self.assertFalse(core.has_password())

    def test_scheduled_clean_pauses_when_locked(self):
        core.set_password("puppy123")
        cfg = core.ScheduleConfig(enabled=True, interval_days=1,
                                  time_of_day="00:00", categories=["temp"],
                                  last_run=None)
        out = core.run_scheduled_clean(cfg)
        self.assertFalse(out["ran"])
        self.assertIn("密码保护", out["reason"])


class TestNotes(V13Base):
    def test_append_and_load_notes(self):
        self.assertEqual(core.load_notes(), [])
        core.append_note("微信文件下月再清")
        core.append_note("清理 3 项，释放约 4.0 KB")
        lines = core.load_notes()
        self.assertEqual(len(lines), 2)
        self.assertIn("微信文件下月再清", lines[0])
        self.assertTrue(lines[0].startswith("["))  # 带时间戳


class TestWindowsTrashFallback(V13Base):
    def test_recycle_bin_unavailable_falls_back_to_quarantine(self):
        """模拟 Windows CI：系统回收站不可用时回退隔离区，文件仍可找回。"""
        os.environ.pop("PUPPY_CLEANER_TRASH_DIR", None)
        target = self.work / "win.tmp"
        target.write_bytes(b"w" * 100)
        orig_system, orig_bin = core.platform.system, core._windows_recycle_bin
        core.platform.system = lambda: "Windows"
        core._windows_recycle_bin = lambda p: False  # 回收站失败/不可用
        try:
            self.assertTrue(core.send_to_trash(target))
        finally:
            core.platform.system, core._windows_recycle_bin = orig_system, orig_bin
        self.assertFalse(target.exists())
        recovered = list((self.home / ".puppy-cleaner-trash").rglob("win.tmp"))
        self.assertEqual(len(recovered), 1)

    def test_env_override_uses_quarantine_on_any_platform(self):
        target = self.work / "env.tmp"
        target.write_bytes(b"e" * 10)
        self.assertTrue(core.send_to_trash(target))
        recovered = list((self.home / ".puppy-cleaner-trash").rglob("env.tmp"))
        self.assertEqual(len(recovered), 1)


if __name__ == "__main__":
    unittest.main()
