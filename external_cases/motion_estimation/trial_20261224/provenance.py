"""対象 RTL のクローン情報と実行環境を provenance.json に記録する。"""
from __future__ import annotations

import hashlib
import platform
import shutil
import subprocess
from importlib import metadata

from common import HERE, ME_DIR, REPO, RTL_NAMES, rel, rtl_paths, write_json


def git(*args: str, cwd=REPO) -> str:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()


def sha256(path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> None:
    files = {name: {"sha256": sha256(path), "bytes": path.stat().st_size}
             for name, path in zip(RTL_NAMES, rtl_paths())}
    tools = ["iverilog", "verilator", "yosys", "gtkwave", "node", "npm"]
    data = {
        "target": {
            "url": "https://github.com/yigitbektasgursoy/Motion_Estimation_Hardware_Verilog",
            "clone_dir": rel(ME_DIR),
            "commit": git("rev-parse", "HEAD", cwd=ME_DIR),
            "commit_date": git("log", "-1", "--format=%ad", "--date=iso", cwd=ME_DIR),
            "commit_count": int(git("rev-list", "--count", "HEAD", cwd=ME_DIR)),
            "license": "MIT（LICENSE: Copyright (c) 2024 Yiğit Bektaş Gürsoy）",
            "rtl_files": files,
            "note": "RTL 本体はこのリポジトリへ複製しない。外部 RTL は rtl_lite_sim と同じ階層の third_party/ に置く。",
        },
        "rtlsim": {
            "source": "src/rtlsim",
            "base_commit": git("rev-parse", "HEAD"),
            "branch": git("rev-parse", "--abbrev-ref", "HEAD"),
        },
        "environment": {
            "python": platform.python_version(),
            "lark": metadata.version("lark"),
            "os": platform.platform(),
            "unavailable_tools": [tool for tool in tools if shutil.which(tool) is None],
        },
    }
    write_json(HERE / "provenance.json", data)
    print(f"provenance written: {rel(HERE / 'provenance.json')}")


if __name__ == "__main__":
    main()
