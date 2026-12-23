#!/usr/bin/env python3
"""Waveform Viewer 起動スクリプト。"""
import sys
from pathlib import Path

# ルートディレクトリをパスに追加
root_dir = Path(__file__).resolve().parent.parent
if str(root_dir) not in sys.path:
    sys.path.insert(0, str(root_dir))

from waveform_viewer.app import main

if __name__ == "__main__":
    main()
