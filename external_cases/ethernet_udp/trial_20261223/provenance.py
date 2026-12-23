"""対象 RTL のクローン情報と実行環境を provenance.json に記録する。"""
from __future__ import annotations

import hashlib
import platform
import subprocess
from importlib import metadata

from common import HERE, REPO, RTL_DIR, RTL_NAMES, rel, write_json


def git(*args: str, cwd=REPO) -> str:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()


def sha256(path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> None:
    files = {}
    for name in RTL_NAMES:
        root_file = RTL_DIR / name
        hdl_file = RTL_DIR / "hdl" / name
        files[name] = {
            "sha256": sha256(root_file),
            "bytes": root_file.stat().st_size,
            "same_as_hdl_v1_0": hdl_file.exists() and sha256(hdl_file) == sha256(root_file),
        }
    data = {
        "target": {
            "url": "https://github.com/maxs-well/Ethernet-design-verilog",
            "clone_dir": rel(RTL_DIR),
            "commit": git("rev-parse", "HEAD", cwd=RTL_DIR),
            "commit_date": git("log", "-1", "--format=%ad", "--date=iso", cwd=RTL_DIR),
            "license": "GPL-2.0（LICENSE 冒頭: GNU GENERAL PUBLIC LICENSE Version 2）",
            "files_v1_2": files,
            "note": "RTL 本体はこのリポジトリへ複製しない。third_party/ は .gitignore 対象。",
        },
        "rtlsim": {
            "source": "src/rtlsim（リポジトリルート）",
            "base_commit": git("rev-parse", "HEAD"),
            "branch": git("rev-parse", "--abbrev-ref", "HEAD"),
        },
        "environment": {
            "python": platform.python_version(),
            "lark": metadata.version("lark"),
            "os": platform.platform(),
            "unavailable_tools": ["iverilog", "verilator", "yosys", "gtkwave", "node", "pyslang"],
        },
    }
    write_json(HERE / "provenance.json", data)
    print(f"provenance written: {rel(HERE / 'provenance.json')}")


if __name__ == "__main__":
    main()
