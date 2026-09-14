"""rtl_lite_sim フェーズ6: シナリオランナー(run_scenario/run_scenario_file)の動作確認テスト。"""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

from rtlsim import run_scenario, run_scenario_file  # noqa: E402

EXAMPLE_DIR = pathlib.Path(__file__).resolve().parents[1] / "examples"
SCENARIO_DIR = pathlib.Path(__file__).resolve().parents[1] / "scenarios"


def test_run_scenario_file_counter_basic_passes():
    result = run_scenario_file(EXAMPLE_DIR / "counter.sv", SCENARIO_DIR / "counter_basic.json")
    assert result.passed is True, result.checks
    assert len(result.checks) == 4  # expect x2 + expect_all(2件)
    assert all(check["passed"] for check in result.checks)
    assert result.waveform[0]["cycle"] == 0


def test_run_scenario_file_counter_table_passes():
    result = run_scenario_file(EXAMPLE_DIR / "counter.sv", SCENARIO_DIR / "counter_table.json")
    assert result.passed is True, result.checks
    # table(4行) + expect分の波形サイクルが記録されている
    cycles = [entry["cycle"] for entry in result.waveform]
    assert max(cycles) == 4


def test_run_scenario_detects_failure_without_aborting():
    rtl_source = (EXAMPLE_DIR / "counter.sv").read_text(encoding="utf-8")
    scenario = {
        "top": "counter",
        "steps": [
            {"set": {"rst": 1, "enable": 0}},
            {"tick": 1},
            {"expect": {"signal": "count", "value": 99}},  # 意図的に失敗させる
            {"set": {"rst": 0, "enable": 1}},
            {"tick": 1},
            {"expect": {"signal": "count", "value": 1}},  # こちらは成功するはず
        ],
    }
    result = run_scenario(rtl_source, scenario)
    assert result.passed is False
    assert result.checks[0]["passed"] is False
    assert result.checks[1]["passed"] is True


def test_run_scenario_hierarchical_design():
    rtl_source = (EXAMPLE_DIR / "top_and3.sv").read_text(encoding="utf-8")
    scenario = {
        "top": "top_and3",
        "steps": [
            {"set": {"a": 1, "b": 1, "c": 1}},
            {"expect": {"signal": "y", "value": 1}},
            {"set": {"c": 0}},
            {"expect": {"signal": "y", "value": 0}},
        ],
    }
    result = run_scenario(rtl_source, scenario)
    assert result.passed is True, result.checks


if __name__ == "__main__":
    test_run_scenario_file_counter_basic_passes()
    test_run_scenario_file_counter_table_passes()
    test_run_scenario_detects_failure_without_aborting()
    test_run_scenario_hierarchical_design()
    print("All phase6 tests passed.")
