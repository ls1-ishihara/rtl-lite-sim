"""複数RTL入力、C4シナリオ雛形、C5波形イベント抽出のテスト。"""
import contextlib
import io
import json
import pathlib
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

from rtlsim import (  # noqa: E402
    classify_rtl,
    extract_events_for_classification,
    extract_latency,
    extract_pulses,
    extract_transactions,
    recommend_scenario_template,
    run_scenario_file,
)
from rtlsim.__main__ import main  # noqa: E402

ROOT_DIR = pathlib.Path(__file__).resolve().parents[1]


def test_run_scenario_file_accepts_multiple_rtl_files():
    child = "module and_gate(input a, input b, output y); assign y = a & b; endmodule"
    top = """
    module top(input a, input b, output y);
        and_gate u(.a(a), .b(b), .y(y));
    endmodule
    """
    scenario = {"top": "top", "steps": [{"set": {"a": 1, "b": 1}}, {"expect": {"signal": "y", "value": 1}}]}
    with tempfile.TemporaryDirectory() as directory:
        directory = pathlib.Path(directory)
        child_path = directory / "child.sv"
        top_path = directory / "top.sv"
        scenario_path = directory / "scenario.json"
        child_path.write_text(child, encoding="utf-8")
        top_path.write_text(top, encoding="utf-8")
        scenario_path.write_text(json.dumps(scenario), encoding="utf-8")
        result = run_scenario_file([child_path, top_path], scenario_path)
    assert result.passed is True, result.checks


def test_cli_accepts_multiple_rtl_files():
    child = "module and_gate(input a, input b, output y); assign y = a & b; endmodule"
    top = "module top(input a, input b, output y); and_gate u(.a(a), .b(b), .y(y)); endmodule"
    scenario = {"top": "top", "steps": [{"set": {"a": 1, "b": 1}}, {"expect": {"signal": "y", "value": 1}}]}
    with tempfile.TemporaryDirectory() as directory:
        directory = pathlib.Path(directory)
        child_path = directory / "child.sv"
        top_path = directory / "top.sv"
        scenario_path = directory / "scenario.json"
        child_path.write_text(child, encoding="utf-8")
        top_path.write_text(top, encoding="utf-8")
        scenario_path.write_text(json.dumps(scenario), encoding="utf-8")
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            exit_code = main(["run", str(child_path), str(top_path), str(scenario_path)])
    assert exit_code == 0, output.getvalue()
    assert "PASSED" in output.getvalue()


def test_classify_template_cli_outputs_json():
    with tempfile.TemporaryDirectory() as directory:
        rtl_path = pathlib.Path(directory) / "alu.sv"
        rtl_path.write_text(
            "module alu(input [7:0] a, input [7:0] b, output [7:0] y); assign y = a + b; endmodule",
            encoding="utf-8",
        )
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            exit_code = main(["classify", str(rtl_path), "--template"])
    data = json.loads(output.getvalue())
    assert exit_code == 0
    assert data["schema_version"] == 1
    assert data["top"] == "alu"


def test_classify_accepts_multiple_rtl_files():
    child = "module child(input a, output y); assign y = a; endmodule"
    top = "module top(input a, output y); child u(.a(a), .y(y)); endmodule"
    with tempfile.TemporaryDirectory() as directory:
        directory = pathlib.Path(directory)
        child_path = directory / "child.sv"
        top_path = directory / "top.sv"
        child_path.write_text(child, encoding="utf-8")
        top_path.write_text(top, encoding="utf-8")
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            exit_code = main(["classify", str(child_path), str(top_path), "--json"])
    data = json.loads(output.getvalue())
    assert exit_code == 0
    assert data["top"] == "top"


def test_c4_template_for_datapath():
    classification = classify_rtl(
        "module alu(input [7:0] a, input [7:0] b, output [7:0] y); assign y = a + b; endmodule"
    )
    template = recommend_scenario_template(classification)
    assert template["schema_version"] == 1
    assert template["top"] == "alu"
    assert template["steps"]
    assert "recommended_checks" in template


def test_c4_template_for_cpu_has_memory_model():
    classification = classify_rtl(
        "module cpu(input clk, input mem_valid, input mem_ready, input [31:0] mem_addr, output trap); assign trap = 0; endmodule"
    )
    template = recommend_scenario_template(classification)
    assert classification.primary_type == "cpu"
    assert any("memory_model" in step for step in template["steps"])


def test_c5_extracts_pulses_and_latency():
    waveform = [
        {"cycle": 0, "changes": {"start": 0, "in_valid": 0, "out_valid": 0}},
        {"cycle": 2, "changes": {"start": 1, "in_valid": 1}},
        {"cycle": 3, "changes": {"start": 0, "in_valid": 0}},
        {"cycle": 5, "changes": {"out_valid": 1}},
        {"cycle": 6, "changes": {"out_valid": 0}},
    ]
    pulses = extract_pulses(waveform, "start")
    assert pulses[0]["start"] == 2
    assert pulses[0]["width"] == 1
    assert extract_latency(waveform, "in_valid", "out_valid")[0]["latency"] == 3


def test_c5_extracts_cpu_transactions():
    waveform = [
        {"cycle": 0, "changes": {"mem_valid": 0, "mem_ready": 0, "mem_instr": 0, "mem_addr": 0, "mem_wstrb": 0}},
        {"cycle": 4, "changes": {"mem_valid": 1, "mem_ready": 1, "mem_instr": 1, "mem_addr": 16, "mem_rdata": 0x13}},
        {"cycle": 5, "changes": {"mem_valid": 1, "mem_ready": 1, "mem_instr": 0, "mem_addr": 20, "mem_wstrb": 15, "mem_wdata": 9}},
    ]
    transactions = extract_transactions(waveform, "mem_valid", "mem_ready")
    assert [item["type"] for item in transactions] == ["ifetch", "store"]
    assert transactions[0]["signals"]["mem_addr"] == 16


def test_c5_classification_dispatches_control_events():
    classification = classify_rtl("module ctrl(input clk, input start, output done); assign done = start; endmodule")
    waveform = [
        {"cycle": 0, "changes": {"start": 0, "done": 0}},
        {"cycle": 2, "changes": {"start": 1, "done": 1}},
        {"cycle": 3, "changes": {"start": 0, "done": 0}},
    ]
    events = extract_events_for_classification(classification, waveform)
    assert events["pulses"]["start"][0]["width"] == 1


def test_template_sets_only_input_ports_and_runs():
    from rtlsim import run_scenario

    source = (
        "module cpu(input clk, input mem_ready, input [31:0] mem_rdata, output reg mem_valid, "
        "output [31:0] mem_addr, output [3:0] mem_wstrb, output [31:0] mem_wdata, output trap); "
        "assign mem_addr = 0; assign mem_wstrb = 0; assign mem_wdata = 0; assign trap = 0; "
        "always @(posedge clk) mem_valid <= !mem_ready; endmodule"
    )
    classification = classify_rtl(source)
    template = recommend_scenario_template(classification)
    outputs = {"mem_valid", "mem_addr", "mem_wstrb", "trap"}
    assert not outputs & set(template["steps"][0]["set"])
    assert run_scenario(source, template).passed

    ports_only_in = recommend_scenario_template(
        classify_rtl("module alu(input [7:0] a, input [7:0] b, output [7:0] y); assign y = a + b; endmodule")
    )
    assert all("expect" not in step for step in ports_only_in["steps"])
    assert any("out_valid" in note for note in ports_only_in["notes"])


def test_pre_edge_waveform_counts_accepted_transfers_missed_after_edge():
    from rtlsim import run_scenario

    source = (
        "module cpu(input clk, input mem_ready, input [31:0] mem_rdata, output reg mem_valid, "
        "output [31:0] mem_addr, output [3:0] mem_wstrb, output [31:0] mem_wdata, output trap); "
        "assign mem_addr = 0; assign mem_wstrb = 0; assign mem_wdata = 0; assign trap = 0; "
        "always @(posedge clk) mem_valid <= !mem_ready; endmodule"
    )
    result = run_scenario(source, {"schema_version": 1, "top": "cpu", "steps": [
        {"memory_model": {"cycles": 6, "max_bytes": 1024, "words": {}}}]})
    classification = classify_rtl(source)
    legacy = extract_events_for_classification(classification, result.waveform)
    fixed = extract_events_for_classification(classification, result.waveform, result.pre_edge_waveform)
    assert legacy["transactions"] == [] and legacy["transaction_sampling"] == "post_edge"
    assert legacy["warnings"]
    assert fixed["transaction_sampling"] == "pre_edge"
    assert len(fixed["transactions"]) == result.checks[0]["actual"] > 0
    assert fixed["transactions"][0]["cycle"] >= 1


def test_events_json_cli_option():
    with tempfile.TemporaryDirectory() as directory:
        directory = pathlib.Path(directory)
        source = "module alu(input [7:0] a, input [7:0] b, output [7:0] y); assign y = a + b; endmodule"
        rtl_path = directory / "alu.sv"
        scenario_path = directory / "scenario.json"
        events_path = directory / "events.json"
        rtl_path.write_text(source, encoding="utf-8")
        scenario_path.write_text(json.dumps({"top": "alu", "steps": [{"set": {"a": 1, "b": 2}}]}), encoding="utf-8")
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            exit_code = main(["run", str(rtl_path), str(scenario_path), "--events-json", str(events_path)])
        assert exit_code == 0, output.getvalue()
        assert events_path.exists()
        events = json.loads(events_path.read_text(encoding="utf-8"))
        assert "classification" in events
        assert "pulses" in events


if __name__ == "__main__":
    test_run_scenario_file_accepts_multiple_rtl_files()
    test_cli_accepts_multiple_rtl_files()
    test_classify_template_cli_outputs_json()
    test_classify_accepts_multiple_rtl_files()
    test_template_sets_only_input_ports_and_runs()
    test_pre_edge_waveform_counts_accepted_transfers_missed_after_edge()
    test_c4_template_for_datapath()
    test_c4_template_for_cpu_has_memory_model()
    test_c5_extracts_pulses_and_latency()
    test_c5_extracts_cpu_transactions()
    test_c5_classification_dispatches_control_events()
    test_events_json_cli_option()
    print("All C4/C5 tests passed.")
