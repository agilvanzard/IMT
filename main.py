# -*- coding: utf-8 -*-
"""
iMT 管理器 v6.5 —— 纯 Python 独立程序（界面基于 iMT）
==============================================================
运行:   python main.py                  # 默认 127.0.0.1:8899
服务器: IMT_HOST=0.0.0.0 IMT_PORT=8899 python main.py
依赖:   仅 Python 3.8+ 标准库
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from app.kernel.server import run  # noqa: E402

if __name__ == '__main__':
    host = os.environ.get('IMT_HOST') or '127.0.0.1'
    run(host=host)
