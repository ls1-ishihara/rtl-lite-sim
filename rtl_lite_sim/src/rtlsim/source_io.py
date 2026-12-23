"""RTL ソースファイルの読み込み。"""
from __future__ import annotations

from pathlib import Path


def read_rtl_text(path: str | Path) -> str:
    """RTL ファイルを文字列で返す。UTF-8（BOM 付き可）で読めないファイルは latin-1 で読む。

    GB2312・Shift_JIS などのコメントを含むファイルも、1バイト=1文字の latin-1 なら必ず読めて行構造も保たれる
    （コメント内の文字は化けるが、構文・行番号には影響しない）。改行は read_text と同じく \\n にそろえる。
    """
    data = Path(path).read_bytes()
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("latin-1")
    return text.replace("\r\n", "\n").replace("\r", "\n")
