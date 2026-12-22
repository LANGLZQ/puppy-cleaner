#!/usr/bin/env python3
"""打包成双击就能用的软件（PyInstaller）。
Windows 产出 dist/puppy-cleaner.exe，macOS/Linux 产出 dist/puppy-cleaner。
也可以用 GitHub Actions 云端打包，见 .github/workflows/build.yml
"""
import subprocess
import sys


def main() -> int:
    cmd = [sys.executable, "-m", "PyInstaller", "--onefile",
           "--name", "puppy-cleaner", "--collect-all", "diskcore",
           "disk_cleaner.py"]
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print("Running:", " ".join(cmd))
    return subprocess.call(cmd)


if __name__ == "__main__":
    raise SystemExit(main())
