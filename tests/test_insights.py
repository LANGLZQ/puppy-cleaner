"""深度洞察测试（2026-12-23）：重复文件夹/旧安装包/实际占用/回收计划。

全部在临时目录里跑，不碰真实文件；清理走隔离区验证可找回。
"""
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from diskcore import core, insights  # noqa: E402


def _mk(root: Path, rel: str, data: bytes, age_days: float = 0) -> Path:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    if age_days:
        t = time.time() - age_days * 86400
        os.utime(p, (t, t))
    return p


class DuplicateFolders(unittest.TestCase):
    def test_exact_tree_only_and_nested_suppressed(self):
        with tempfile.TemporaryDirectory() as td:
            r = Path(td)
            for base in ("proj", "backup/proj-copy"):
                _mk(r, f"{base}/a.txt", b"hello" * 100)
                _mk(r, f"{base}/sub/b.bin", b"\x01" * 500)
            # 结构相同内容不同：不能报
            _mk(r, "other/a.txt", b"HELLO" * 100)
            _mk(r, "other/sub/b.bin", b"\x01" * 500)
            groups = insights.find_duplicate_folders(r)
            self.assertEqual(len(groups), 1, groups)
            g = groups[0]
            self.assertEqual(len(g.paths), 2)
            self.assertEqual(g.wasted, g.size)
            self.assertEqual(g.keep, r / "proj")  # 路径最短保留

    def test_reference_dir_never_removable(self):
        with tempfile.TemporaryDirectory() as td:
            r = Path(td)
            for base in ("master/data", "messy/other/data"):
                _mk(r, f"{base}/x.txt", b"data" * 50)
                _mk(r, f"{base}/y.txt", b"more" * 50)
            _mk(r, "messy/other/unique.txt", b"only here")
            groups = insights.find_duplicate_folders(
                r, reference_dirs=[r / "master"])
            self.assertEqual(len(groups), 1)
            self.assertEqual(groups[0].keep, r / "master" / "data")
            self.assertNotIn(r / "master" / "data", groups[0].removable)

    def test_single_file_folders_not_reported_by_default(self):
        with tempfile.TemporaryDirectory() as td:
            r = Path(td)
            _mk(r, "a/only.txt", b"same")
            _mk(r, "b/only.txt", b"same")
            self.assertEqual(insights.find_duplicate_folders(r), [])


class InstallerLeftovers(unittest.TestCase):
    def test_old_installer_partial_and_fresh_ignored(self):
        with tempfile.TemporaryDirectory() as td:
            r = Path(td)
            big = b"\0" * (11 * 1024 * 1024)
            _mk(r, "Downloads/setup.exe", big, age_days=200)
            _mk(r, "Downloads/new-setup.exe", big, age_days=2)
            _mk(r, "Downloads/small.msi", b"x" * 100, age_days=200)
            _mk(r, "Downloads/movie.crdownload", b"x" * 1000, age_days=30)
            _mk(r, "Downloads/fresh.part", b"x" * 1000, age_days=1)
            _mk(r, "docs/report.zip", big, age_days=200)
            items = insights.find_installer_leftovers(r)
            names = {i.path.name for i in items}
            self.assertEqual(names, {"setup.exe", "movie.crdownload"})
            by_name = {i.path.name: i for i in items}
            self.assertEqual(by_name["setup.exe"].confidence, "高")
            self.assertEqual(by_name["movie.crdownload"].kind, "未完成下载")
            # 压缩包需显式开启
            items2 = insights.find_installer_leftovers(
                r, include_archives=True)
            self.assertIn("report.zip", {i.path.name for i in items2})

    def test_clean_goes_to_quarantine_recoverable(self):
        with tempfile.TemporaryDirectory() as td:
            r = Path(td)
            trash = r / "trash"
            old = os.environ.get("PUPPY_CLEANER_TRASH_DIR")
            os.environ["PUPPY_CLEANER_TRASH_DIR"] = str(trash)
            try:
                _mk(r, "Downloads/old.iso", b"\0" * (11 * 1024 * 1024),
                    age_days=365)
                items = insights.find_installer_leftovers(r)
                # 未确认不删
                res = core.clean_paths([i.path for i in items],
                                       [], confirmed=False)
                self.assertEqual(res.removed, 0)
                self.assertTrue(items[0].path.exists())
                res = core.clean_paths([i.path for i in items],
                                       [], confirmed=True)
                self.assertEqual(res.removed, 1)
                self.assertFalse(items[0].path.exists())
                recovered = list(trash.rglob("old.iso"))
                self.assertTrue(recovered, "应进隔离区可找回")
            finally:
                if old is None:
                    os.environ.pop("PUPPY_CLEANER_TRASH_DIR", None)
                else:
                    os.environ["PUPPY_CLEANER_TRASH_DIR"] = old


class AllocatedReport(unittest.TestCase):
    def test_hardlink_counted_once(self):
        with tempfile.TemporaryDirectory() as td:
            r = Path(td)
            src = _mk(r, "a.bin", b"x" * 10000)
            try:
                os.link(src, r / "b.bin")
            except (OSError, NotImplementedError):
                self.skipTest("本平台不支持硬链接")
            _mk(r, "c.txt", b"hi")
            rep = insights.allocated_report(r)
            self.assertEqual(rep.logical, 20002)
            self.assertEqual(rep.logical_unique, 10002)
            self.assertEqual(rep.hardlink_double_counted, 10000)
            self.assertEqual(len(rep.hardlink_groups), 1)
            if rep.allocated is not None:
                self.assertGreaterEqual(rep.allocated, 0)


class ReclaimPlanAndForecast(unittest.TestCase):
    def test_plan_risk_weighted_and_target_cut(self):
        cands = [
            insights.ReclaimCandidate("大但高风险", 1000, "高"),
            insights.ReclaimCandidate("中低风险", 600, "低"),
            insights.ReclaimCandidate("零", 0, "低"),
        ]
        steps = insights.reclaim_plan(cands)
        self.assertEqual([s.candidate.name for s in steps],
                         ["中低风险", "大但高风险"])
        self.assertEqual(steps[-1].cumulative, 1600)
        cut = insights.reclaim_plan(cands, target_bytes=500)
        self.assertEqual(len(cut), 1)

    def test_growth_and_days_until_threshold(self):
        day = 86400
        snaps = [(0, 100), (10 * day, 100 + 10 * 50),
                 (20 * day, 100 + 20 * 50)]
        self.assertAlmostEqual(insights.growth_per_day(snaps), 50.0)
        self.assertIsNone(insights.growth_per_day([(0, 1)]))
        # 总 1000、可用 200、90% 警戒线余量 100，每天涨 10 -> 10 天
        self.assertAlmostEqual(
            insights.days_until_threshold(1000, 200, 10), 10.0)
        self.assertEqual(insights.days_until_threshold(1000, 50, 10), 0.0)
        self.assertIsNone(insights.days_until_threshold(1000, 500, 0))


if __name__ == "__main__":
    unittest.main()
