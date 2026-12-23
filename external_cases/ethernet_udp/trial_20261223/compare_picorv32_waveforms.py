"""PicoRV32 のシナリオ波形を、2 つの rtlsim（例: HEAD と R2）で比べる。

R2 でパラメータを宣言幅で展開するようにしたため、パラメータ信号の幅が変わる。それ以外の信号の値が
全サイクルで変わらないことを、波形（waveform）とエッジ直前の波形（pre_edge_waveform）の両方で確かめる。

使い方（試行フォルダから。work\\head は `git archive HEAD src tests` を展開したもの）:
    ..\\..\\..\\.venv\\Scripts\\python.exe compare_picorv32_waveforms.py work\\head\\src ..\\..\\..\\src
"""
from __future__ import annotations

import json
import os
import pickle
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
RTL = REPO / "third_party" / "picorv32" / "picorv32.v"
CASE = REPO / "external_cases" / "picorv32"
SCENARIOS = ["picorv32_reset_smoke.json", "picorv32_ez_memory.json"]


def dump(out: Path) -> None:
    from rtlsim import run_scenario_file

    data = {}
    for name in SCENARIOS:
        result = run_scenario_file(RTL, CASE / name)
        sim = result.simulator
        data[name] = {"passed": result.passed, "wf": result.waveform, "pe": sim.pre_edge_waveform(), "info": sim.signal_info()}
    out.write_bytes(pickle.dumps(data))


def states(waveform: list[dict]) -> list[tuple[int, dict]]:
    state, out = {}, []
    for entry in waveform:
        state.update(entry["changes"])
        out.append((entry["cycle"], dict(state)))
    return out


def value_diffs(a: list[dict], b: list[dict]) -> dict[str, list[str]]:
    diffs: dict[str, list[str]] = {}
    sa, sb = states(a), states(b)
    if [c for c, _ in sa] != [c for c, _ in sb]:
        raise AssertionError("記録されたサイクルの並びが違います")
    for (_, x), (_, y) in zip(sa, sb):
        for key in sorted(set(x) | set(y)):
            if x.get(key) != y.get(key):
                diffs.setdefault(key, [hex(x.get(key, 0)), hex(y.get(key, 0))])
    return diffs


def main() -> int:
    if len(sys.argv) == 3 and sys.argv[1] == "--dump":
        dump(Path(sys.argv[2]))
        return 0
    base_src, new_src = (Path(p).resolve() for p in sys.argv[1:3])
    work = HERE / "work"
    work.mkdir(exist_ok=True)
    dumps = []
    for label, src in (("base", base_src), ("new", new_src)):
        path = work / f"picorv32_wf_{label}.pkl"
        env = dict(os.environ, PYTHONPATH=str(src), PYTHONIOENCODING="utf-8")
        subprocess.run([sys.executable, __file__, "--dump", str(path)], cwd=str(REPO), env=env, check=True)
        dumps.append(pickle.loads(path.read_bytes()))
    base, new = dumps
    report = {"base_src": str(base_src.relative_to(REPO)), "new_src": str(new_src.relative_to(REPO)), "scenarios": {}}
    for name in SCENARIOS:
        a, b = base[name], new[name]
        report["scenarios"][name] = {
            "passed": [a["passed"], b["passed"]],
            "waveform_entries": [len(a["wf"]), len(b["wf"])],
            "width_changes": {k: [a["info"][k]["width"], b["info"][k]["width"]]
                              for k in sorted(a["info"]) if a["info"][k] != b["info"].get(k)},
            "value_diffs_waveform": value_diffs(a["wf"], b["wf"]),
            "value_diffs_pre_edge": value_diffs(a["pe"], b["pe"]),
        }
    out = HERE / "results" / "round2" / "picorv32_waveform_diff.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for name, entry in report["scenarios"].items():
        print(f"{name}: passed={entry['passed']} width_changes={len(entry['width_changes'])} "
              f"value_diffs={entry['value_diffs_waveform']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
