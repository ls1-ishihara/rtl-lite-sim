"""試行スクリプト共通の設定（パス解決と記録の書き出し）。"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
THIRD_PARTY = REPO.parent / "third_party"
SRC = REPO / "src"

# 外部 RTL は rtl_lite_sim と同じ階層の third_party/ に置く。
ME_DIR = Path(os.environ.get("ME_RTL_DIR", THIRD_PARTY / "Motion_Estimation_Hardware_Verilog")).resolve()
RTL_DIR = ME_DIR / "rtl"
# 下位から順に並べる。MotionEstimationTop が全体のトップ。
RTL_NAMES = [
    "SearchWindowMemory.v",
    "ReferenceBlockMemory.v",
    "ProcessingElements.v",
    "InstantMinComp.v",
    "MinTrackerComp.v",
    "ControlUnit.v",
    "Datapath.v",
    "MotionEstimationTop.v",
]
WORK = HERE / "work"
RESULTS = HERE / "results"

if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))


def rtl_paths(names: list[str] | None = None) -> list[Path]:
    return [RTL_DIR / name for name in (names or RTL_NAMES)]


def design_paths(round_no: int, names: list[str] | None = None) -> list[Path]:
    """R1 はシム適用版（work/shim）、R3 は元の RTL を使う。"""
    base = WORK / "shim" if round_no == 1 else RTL_DIR
    return [base / name for name in (names or RTL_NAMES)]


def read_design(paths: list[Path]) -> str:
    from rtlsim.source_io import read_rtl_text

    return "\n".join(read_rtl_text(path) for path in paths)


def redact(text: str) -> str:
    """JSON 文字列中のローカルの絶対パスを置き換える。"""
    for path, label in ((ME_DIR, "<me-rtl>"), (THIRD_PARTY, "<third-party>"), (REPO, "<repo>")):
        for form in (str(path), path.as_posix()):
            text = text.replace(json.dumps(form, ensure_ascii=False)[1:-1], label)
    return text


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(redact(json.dumps(data, ensure_ascii=False, indent=2)) + "\n", encoding="utf-8")


def rel(path: Path) -> str:
    """記録用に、rtl_lite_sim ルートからの相対パス（'/' 区切り）を返す。"""
    try:
        return Path(os.path.relpath(path.resolve(), REPO)).as_posix()
    except ValueError:  # Windows ではドライブが異なると相対パスを作れない。
        return path.resolve().as_posix()
