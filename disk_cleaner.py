#!/usr/bin/env python3
"""小狗磁盘清理入口：无参数开图形界面，带参数走命令行。"""
import sys
from diskcore.cli import main

if __name__ == "__main__":
    sys.exit(main())
