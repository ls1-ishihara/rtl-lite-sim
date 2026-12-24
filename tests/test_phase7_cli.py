"""rtl_lite_sim フェーズ7: CLI(`python -m rtlsim run ...`)の動作確認テスト。"""
import contextlib
import io
import json
import os
import pathlib
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

from rtlsim.__main__ import main  # noqa: E402

ROOT_DIR = pathlib.Path(__file__).resolve().parents[1]
EXAMPLE_DIR = ROOT_DIR / "examples"
SCENARIO_DIR = ROOT_DIR / "scenarios"


def test_cli_run_passes_and_prints_summary(tmp_path=None):
    out_path = pathlib.Path("_tmp_phase7_waveform.json")
    argv = [
        "run",
        str(EXAMPLE_DIR / "counter.sv"),
        str(SCENARIO_DIR / "counter_basic.json"),
        "--out",
        str(out_path),
    ]
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        exit_code = main(argv)
    output = buf.getvalue()

    try:
        assert exit_code == 0, output
        assert "PASSED" in output
        assert "[OK]" in output
        assert out_path.exists()
        waveform = json.loads(out_path.read_text(encoding="utf-8"))
        assert waveform[0]["cycle"] == 0
    finally:
        if out_path.exists():
            out_path.unlink()


def test_cli_run_reports_failure_exit_code():
    scenario_path = pathlib.Path("_tmp_phase7_failing_scenario.json")
    scenario_path.write_text(
        json.dumps(
            {
                "top": "counter",
                "steps": [
                    {"set": {"rst": 1, "enable": 0}},
                    {"tick": 1},
                    {"expect": {"signal": "count", "value": 99}},
                ],
            }
        ),
        encoding="utf-8",
    )
    try:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            exit_code = main(["run", str(EXAMPLE_DIR / "counter.sv"), str(scenario_path)])
        output = buf.getvalue()
        assert exit_code == 1
        assert "FAILED" in output
        assert "[NG]" in output
    finally:
        scenario_path.unlink()


def test_cli_subprocess_smoke():
    py = sys.executable
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT_DIR / "src")
    proc = subprocess.run(
        [py, "-m", "rtlsim", "run", str(EXAMPLE_DIR / "counter.sv"), str(SCENARIO_DIR / "counter_basic.json")],
        cwd=str(ROOT_DIR),
        env=env,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "PASSED" in proc.stdout


def test_cli_vcd_and_ascii_output():
    vcd_path = pathlib.Path("_tmp_phase7_waveform.vcd")
    ascii_path = pathlib.Path("_tmp_phase7_waveform.txt")
    argv = [
        "run",
        str(EXAMPLE_DIR / "counter.sv"),
        str(SCENARIO_DIR / "counter_basic.json"),
        "--vcd",
        str(vcd_path),
        "--ascii",
        str(ascii_path),
    ]
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        exit_code = main(argv)
    try:
        assert exit_code == 0
        assert vcd_path.exists() and "$timescale" in vcd_path.read_text(encoding="utf-8")
        assert ascii_path.exists() and "cycle" in ascii_path.read_text(encoding="utf-8")
    finally:
        for p in (vcd_path, ascii_path):
            if p.exists():
                p.unlink()


def test_cli_wavejson_output():
    chart_path = pathlib.Path("_tmp_phase7_timing.json")
    svg_path = pathlib.Path("_tmp_phase7_timing.svg")
    base = ["run", str(EXAMPLE_DIR / "counter.sv"), str(SCENARIO_DIR / "counter_basic.json"), "--wavejson", str(chart_path)]
    try:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            exit_code = main(base + ["--wavejson-signals", "cnt=count,rst", "--wavejson-start", "1",
                                     "--wavesvg", str(svg_path)])
        assert exit_code == 0, buf.getvalue()
        chart = json.loads(chart_path.read_text(encoding="utf-8"))
        assert chart["head"] == {"text": "counter_basic", "tick": 1}
        assert chart["signal"] == [
            {"name": "clk", "wave": "p.."},
            {"name": "cnt", "wave": "===", "data": ["0", "1", "2"]},
            {"name": "rst", "wave": "0.."},
        ]
        svg = svg_path.read_text(encoding="utf-8")
        assert svg.startswith("<svg") and ">counter_basic</text>" in svg and ">cnt</text>" in svg
        chart_path.unlink()
        svg_path.unlink()
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            exit_code = main(base + ["--wavejson-signals", "no_such", "--wavesvg", str(svg_path)])
        assert exit_code == 1
        assert "no_such" in buf.getvalue()
        assert not chart_path.exists() and not svg_path.exists()
    finally:
        for p in (chart_path, svg_path):
            if p.exists():
                p.unlink()


if __name__ == "__main__":
    test_cli_run_passes_and_prints_summary()
    test_cli_run_reports_failure_exit_code()
    test_cli_subprocess_smoke()
    test_cli_vcd_and_ascii_output()
    test_cli_wavejson_output()
    print("All phase7 tests passed.")
