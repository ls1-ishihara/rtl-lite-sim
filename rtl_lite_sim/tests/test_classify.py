"""classify C1/C2の静的特徴抽出・ルール分類テスト。"""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

from rtlsim import classify_rtl, extract_features  # noqa: E402

ROOT_DIR = pathlib.Path(__file__).resolve().parents[1]
EXAMPLE_DIR = ROOT_DIR / "examples"
PICO_PATH = ROOT_DIR.parent / "third_party" / "picorv32" / "picorv32.v"


def _source(name: str) -> str:
    return (EXAMPLE_DIR / name).read_text(encoding="utf-8")


def test_extract_features_counter():
    features = extract_features(_source("counter.sv"))
    assert features.module_name == "counter"
    assert features.port_widths["count"] == 4
    assert features.always_ff_count == 1
    assert features.statement_counts["if"] == 2
    assert features.operator_counts["+"] == 1


def test_extract_features_captures_memory_and_hierarchy():
    features = extract_features(_source("top_dual_counter.sv"), top="top_dual_counter")
    assert features.instance_count == 2
    assert features.internal_signal_names == ["count_a", "count_b"]
    assert features.statement_counts["assign"] == 1
    assert features.operator_counts["=="] == 1


def test_classify_representative_examples():
    expected = {
        "counter.sv": ("control", "pulse/window/sequence_check"),
        "alu.sv": ("datapath", "vector_stream"),
        "bit_reverse.sv": ("datapath", "vector_stream"),
        "shift_register.sv": ("control", "pulse/window/sequence_check"),
    }
    for filename, (primary, scenario) in expected.items():
        result = classify_rtl(_source(filename))
        assert result.primary_type == primary, (filename, result.to_dict())
        assert result.recommended_scenario == scenario
        assert result.evidence
        assert result.unknowns
        assert 0.0 <= result.scores[primary] <= 1.0


def test_classify_hierarchical_control_example():
    result = classify_rtl(_source("top_dual_counter.sv"), top="top_dual_counter")
    assert result.primary_type == "control"
    assert result.features["instance_count"] == 2
    assert result.scores["control"] >= 0.4


def test_classify_picorv32_when_clone_exists():
    if not PICO_PATH.exists():
        return
    result = classify_rtl(PICO_PATH.read_text(encoding="utf-8", errors="ignore"))
    assert result.top == "picorv32"
    assert result.primary_type == "cpu", result.to_dict()
    assert result.mixed is True
    assert result.recommended_scenario == "memory_model"
    assert any("memory interface" in reason for reason in result.evidence)
    assert result.features["always_ff_count"] + result.features["always_comb_count"] > 0


def test_classification_result_is_json_ready():
    result = classify_rtl(_source("alu.sv"))
    data = result.to_dict()
    assert set(("status", "top", "primary_type", "scores", "evidence", "features", "recommended_scenario")) <= set(data)
    assert isinstance(data["features"]["operator_counts"], dict)


if __name__ == "__main__":
    test_extract_features_counter()
    test_extract_features_captures_memory_and_hierarchy()
    test_classify_representative_examples()
    test_classify_hierarchical_control_example()
    test_classify_picorv32_when_clone_exists()
    test_classification_result_is_json_ready()
    print("All classify tests passed.")
