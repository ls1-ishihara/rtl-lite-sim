"""PicoRV32由来のpicorv32_regs抽出RTLをrtl_lite_simで実行する回帰テスト。"""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

from rtlsim import run_scenario_file  # noqa: E402
from rtlsim.parser import parse_source  # noqa: E402
from rtlsim.literals import parse_number_literal  # noqa: E402

ROOT_DIR = pathlib.Path(__file__).resolve().parents[1]
CASE_DIR = ROOT_DIR / "external_cases" / "picorv32"


def test_picorv32_regs_basic_scenario_passes():
    result = run_scenario_file(
        CASE_DIR / "picorv32_regs_only.v",
        CASE_DIR / "picorv32_regs_basic.json",
    )
    assert result.passed is True, result.checks
    assert len(result.checks) == 6
    assert result.simulator.signal_info()["regs"] == {"kind": "memory", "width": 32, "depth": 31}


def test_picorv32_regs_waveform_exports():
    result = run_scenario_file(
        CASE_DIR / "picorv32_regs_only.v",
        CASE_DIR / "picorv32_regs_basic.json",
    )
    vcd = result.simulator.export_vcd()
    ascii_waveform = result.simulator.ascii_waveform(signals=["wen", "waddr", "rdata1", "rdata2"])
    assert "$var wire 32" in vcd
    assert "rdata1" in vcd
    assert "regs" not in vcd
    assert "572662306" in ascii_waveform


def test_full_picorv32_reset_smoke_when_third_party_repo_exists():
    rtl_path = ROOT_DIR.parent / "third_party" / "picorv32" / "picorv32.v"
    if not rtl_path.exists():
        return
    result = run_scenario_file(
        rtl_path,
        CASE_DIR / "picorv32_reset_smoke.json",
    )
    assert result.passed is True, result.checks
    assert result.simulator.get("trap") == 0
    assert result.simulator.get("mem_valid") == 1


def test_full_picorv32_ez_memory_scenario_when_third_party_repo_exists():
    rtl_path = ROOT_DIR.parent / "third_party" / "picorv32" / "picorv32.v"
    if not rtl_path.exists():
        return
    result = run_scenario_file(
        rtl_path,
        CASE_DIR / "picorv32_ez_memory.json",
    )
    assert result.passed is True, result.checks
    transaction_check = next(c for c in result.checks if c["signal"] == "memory_model.transactions")
    assert transaction_check["actual"] >= 6
    assert result.simulator.get("trap") == 0


def test_parameter_dependent_memory_range_is_resolved():
    source = """
    module param_mem (
        input clk,
        output y
    );
        parameter ENABLE_A = 1;
        parameter ENABLE_B = 0;
        localparam integer MEM_DEPTH = (ENABLE_A ? 8 : 4) + 4*ENABLE_B;
        reg [31:0] regs [0:MEM_DEPTH-1];
        assign y = 1;
    endmodule
    """
    module = parse_source(source)["param_mem"]
    assert module.parameters["MEM_DEPTH"] == 8
    assert module.memories[0].name == "regs"
    assert module.memories[0].first_index == 0
    assert module.memories[0].last_index == 7


def test_generate_if_selects_parameter_enabled_branch():
    source = """
    module gen_select (
        output y
    );
        parameter USE_ONE = 0;
        generate if (USE_ONE) begin
            assign y = 1;
        end else begin
            assign y = 0;
        end endgenerate
    endmodule
    """
    module = parse_source(source)["gen_select"]
    assert len(module.assigns) == 1
    assert module.assigns[0].target == "y"
    assert module.assigns[0].expr.value == 0


def test_x_z_literals_are_mapped_to_zero_in_two_value_model():
    assert parse_number_literal("32'bx") == (0, 32)
    assert parse_number_literal("4'b10xz") == (0b1000, 4)


if __name__ == "__main__":
    test_picorv32_regs_basic_scenario_passes()
    test_picorv32_regs_waveform_exports()
    test_full_picorv32_reset_smoke_when_third_party_repo_exists()
    test_full_picorv32_ez_memory_scenario_when_third_party_repo_exists()
    test_parameter_dependent_memory_range_is_resolved()
    test_generate_if_selects_parameter_enabled_branch()
    test_x_z_literals_are_mapped_to_zero_in_two_value_model()
    print("All PicoRV32 regs case tests passed.")
