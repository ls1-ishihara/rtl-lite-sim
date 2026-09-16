"""classify C3 CLIのテスト。"""
import contextlib
import io
import json
import pathlib
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

from rtlsim.__main__ import main  # noqa: E402

ROOT_DIR = pathlib.Path(__file__).resolve().parents[1]
EXAMPLE_DIR = ROOT_DIR / "examples"


def test_classify_cli_human_output():
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        exit_code = main(["classify", str(EXAMPLE_DIR / "counter.sv")])
    text = output.getvalue()
    assert exit_code == 0
    assert "primary_type: control" in text
    assert "recommended_scenario: pulse/window/sequence_check" in text
    assert "evidence:" in text
    assert "unknowns:" in text


def test_classify_cli_json_output():
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        exit_code = main(["classify", str(EXAMPLE_DIR / "alu.sv"), "--json"])
    data = json.loads(output.getvalue())
    assert exit_code == 0
    assert data["status"] == "ok"
    assert data["primary_type"] == "datapath"
    assert data["recommended_scenario"] == "vector_stream"
    assert data["evidence"]
    assert data["features"]["operator_counts"]


def test_classify_cli_subprocess_json():
    proc = subprocess.run(
        [sys.executable, "-m", "rtlsim", "classify", str(EXAMPLE_DIR / "counter.sv"), "--json"],
        cwd=str(ROOT_DIR),
        env={**__import__("os").environ, "PYTHONPATH": str(ROOT_DIR / "src")},
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert json.loads(proc.stdout)["primary_type"] == "control"


def test_classify_cli_requires_existing_rtl():
    missing = EXAMPLE_DIR / "does_not_exist.sv"
    output = io.StringIO()
    try:
        with contextlib.redirect_stdout(output):
            main(["classify", str(missing)])
    except FileNotFoundError:
        return
    raise AssertionError("存在しないRTLファイルが検出されませんでした")


if __name__ == "__main__":
    test_classify_cli_human_output()
    test_classify_cli_json_output()
    test_classify_cli_subprocess_json()
    test_classify_cli_requires_existing_rtl()
    print("All classify CLI tests passed.")
