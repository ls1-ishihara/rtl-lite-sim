"""波形ファイルのローダー (形式自動判定)。"""
from __future__ import annotations

from pathlib import Path
from .base import Signal, SignalChange, WaveformData
from .vcd_parser import VCDParser
from .txt_parser import TextWaveformParser


def load_waveform_file(filepath: str | Path) -> WaveformData:
    """ファイルパスから形式を自動判定して WaveformData をロードする。"""
    path = Path(filepath)
    if not path.exists():
        raise FileNotFoundError(f"波形ファイルが見つかりません: {filepath}")

    ext = path.suffix.lower()

    # 拡張子判定
    if ext == ".vcd":
        return VCDParser().parse_file(path)
    elif ext in (".txt", ".ascii", ".tab", ".log"):
        # ファイル先頭を読んで VCD か TXT か判定
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                head = f.read(512)
            if "$timescale" in head or "$scope" in head or "$var" in head or "$enddefinitions" in head:
                return VCDParser().parse_file(path)
        except Exception:
            pass
        return TextWaveformParser().parse_file(path)

    # 拡張子がそれ以外の場合、内容から判定
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        head = f.read(512)

    if "$timescale" in head or "$scope" in head or "$var" in head or "$enddefinitions" in head:
        return VCDParser().parse_file(path)
    else:
        return TextWaveformParser().parse_file(path)
