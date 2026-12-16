# -*- coding: utf-8 -*-
"""python -m olaagent 入口。"""
import sys

from .cli.main import main

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))


