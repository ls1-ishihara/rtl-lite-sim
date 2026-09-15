"""PicoRV32由来のpicorv32_regs抽出RTLをrtl_lite_simで実行する回帰テスト。"""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

from rtlsim import run_scenario_file  # noqa: E402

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


if __name__ == "__main__":
    test_picorv32_regs_basic_scenario_passes()
    test_picorv32_regs_waveform_exports()
    print("All PicoRV32 regs case tests passed.")
