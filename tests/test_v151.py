"""v1.5.1 Windows CI 修复回归：保护目录不遍历、AppData 不串真实目录。"""
import os, tempfile, unittest
from pathlib import Path
from unittest import mock
from diskcore import core

class TestWinFix(unittest.TestCase):
    def test_plan_protected_root_not_traversed(self):
        with mock.patch.object(core, "_dir_size", side_effect=AssertionError("不应遍历")):
            plan = core.plan_file_operation([core.protected_roots()[0]], "trash")
        self.assertEqual(plan[0].size, 0)
    def test_dev_caches_ignore_appdata_outside_home(self):
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)/"home"; (home/".cache"/"pip").mkdir(parents=True)
            (home/".cache"/"pip"/"wheel").write_bytes(b"x"*3000)
            outside = Path(td)/"real-appdata"; (outside/"pip"/"Cache").mkdir(parents=True)
            (outside/"pip"/"Cache"/"big").write_bytes(b"y"*9999)
            with mock.patch.dict(os.environ, {"LOCALAPPDATA": str(outside), "APPDATA": str(outside)}), \
                 mock.patch.object(core.platform, "system", return_value="Windows"):
                cats = {c.key: c for c in core.scan_dev_caches(home)}
            self.assertEqual(cats["dev-pip"].size, 3000)
if __name__ == "__main__":
    unittest.main()
