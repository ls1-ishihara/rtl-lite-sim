"""waveform_viewer エントリポイント。"""
import sys
from pathlib import Path

# 親ディレクトリを sys.path に追加して直接実行にも対応
pkg_dir = Path(__file__).resolve().parent
if str(pkg_dir.parent) not in sys.path:
    sys.path.insert(0, str(pkg_dir.parent))

from waveform_viewer.app import main

if __name__ == "__main__":
    main()
