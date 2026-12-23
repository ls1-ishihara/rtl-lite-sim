"""rtl_lite_sim フェーズ5: 刺激シナリオスキーマ(パース・検証)の動作確認テスト。"""
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

from rtlsim import ScenarioError, parse_scenario  # noqa: E402
from rtlsim.literals import parse_number_literal, resolve_value  # noqa: E402
from rtlsim.scenario import ExpectAllStep, ExpectStep, MemoryModelStep, SetStep, TableStep, TickStep  # noqa: E402

SCENARIO_DIR = pathlib.Path(__file__).resolve().parents[1] / "scenarios"


def test_parse_number_literal_forms():
    assert parse_number_literal("4'b1010") == (0b1010, 4)
    assert parse_number_literal("8'hFF") == (0xFF, 8)
    assert parse_number_literal("0x1A") == (0x1A, None)
    assert parse_number_literal("0b101") == (0b101, None)
    assert parse_number_literal("42") == (42, None)


def test_resolve_value_accepts_int_and_string():
    assert resolve_value(5) == 5
    assert resolve_value("4'b0011") == 3
    assert resolve_value("0x0A") == 10


def test_parse_counter_basic_scenario():
    data = json.loads((SCENARIO_DIR / "counter_basic.json").read_text(encoding="utf-8"))
    scenario = parse_scenario(data)
    assert scenario.top == "counter"
    assert isinstance(scenario.steps[0], SetStep)
    assert scenario.steps[0].values == {"rst": 1, "enable": 0}
    assert isinstance(scenario.steps[1], TickStep)
    assert scenario.steps[1].count == 1
    assert isinstance(scenario.steps[2], ExpectStep)
    assert scenario.steps[2].item.signal == "count"
    assert scenario.steps[2].item.value == 0
    last = scenario.steps[-1]
    assert isinstance(last, ExpectAllStep)
    assert last.items[0].value == 3  # "4'b0011" が解決されている


def test_parse_table_scenario():
    data = json.loads((SCENARIO_DIR / "counter_table.json").read_text(encoding="utf-8"))
    scenario = parse_scenario(data)
    table_step = scenario.steps[0]
    assert isinstance(table_step, TableStep)
    assert table_step.columns == ["rst", "enable"]
    assert table_step.rows[0] == [1, 0]
    assert len(table_step.rows) == 4


def test_parse_memory_model_scenario_step():
    scenario = parse_scenario(
        {
            "steps": [
                {
                    "memory_model": {
                        "cycles": 10,
                        "max_bytes": 1024,
                        "words": {"0": "32'h00000013", "1": 5},
                    }
                }
            ]
        }
    )
    step = scenario.steps[0]
    assert isinstance(step, MemoryModelStep)
    assert step.cycles == 10
    assert step.words == {0: 0x00000013, 1: 5}


def test_missing_steps_rejected():
    try:
        parse_scenario({"top": "counter"})
    except ScenarioError:
        return
    raise AssertionError("steps欠落が検出されませんでした")


def test_unknown_step_kind_rejected():
    try:
        parse_scenario({"steps": [{"unknown_kind": {}}]})
    except ScenarioError:
        return
    raise AssertionError("未知のステップ種別が検出されませんでした")


def test_expect_missing_fields_rejected():
    try:
        parse_scenario({"steps": [{"expect": {"signal": "count"}}]})
    except ScenarioError:
        return
    raise AssertionError("expectのvalue欠落が検出されませんでした")


if __name__ == "__main__":
    test_parse_number_literal_forms()
    test_resolve_value_accepts_int_and_string()
    test_parse_counter_basic_scenario()
    test_parse_table_scenario()
    test_parse_memory_model_scenario_step()
    test_missing_steps_rejected()
    test_unknown_step_kind_rejected()
    test_expect_missing_fields_rejected()
    print("All phase5 tests passed.")
