"""rtl_lite_sim フェーズ8: VCD/ASCII波形エクスポートの動作確認テスト。"""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

from rtlsim import Simulator  # noqa: E402

EXAMPLE_DIR = pathlib.Path(__file__).resolve().parents[1] / "examples"


def _load_counter() -> Simulator:
    sim = Simulator()
    sim.load((EXAMPLE_DIR / "counter.sv").read_text(encoding="utf-8"))
    sim.set("rst", 1)
    sim.tick()
    sim.set("rst", 0)
    sim.set("enable", 1)
    sim.tick(3)
    return sim


def test_export_vcd_contains_header_and_changes():
    sim = _load_counter()
    vcd = sim.export_vcd()
    assert "$timescale 1ns $end" in vcd
    assert "$var wire 4" in vcd  # countは4bit
    assert "$var wire 1" in vcd  # clk等は1bit
    assert "$dumpvars" in vcd
    assert "$enddefinitions $end" in vcd
    assert "#0" in vcd
    assert "#4" in vcd  # tick計4回(1+3)


def test_export_vcd_multibit_value_format():
    sim = _load_counter()
    vcd = sim.export_vcd()
    # count=3 (4'b0011) の変化点が "b0011 <id>" 形式で出力されているはず
    assert "b0011" in vcd


def test_export_vcd_requires_recorded_waveform():
    sim = Simulator()
    sim.load((EXAMPLE_DIR / "counter.sv").read_text(encoding="utf-8"))
    vcd = sim.export_vcd()  # load直後のcycle0ベースラインのみでも出力できる
    assert "#0" in vcd


def test_ascii_waveform_shows_signal_rows():
    sim = _load_counter()
    text = sim.ascii_waveform(signals=["rst", "enable", "count"])
    lines = text.splitlines()
    assert lines[0].startswith("cycle")
    assert any(line.startswith("count") for line in lines)
    assert any(line.startswith("rst") for line in lines)
    # 最終サイクルでcountが3になっていることをテキスト上でも確認できる
    count_line = next(line for line in lines if line.startswith("count"))
    assert count_line.strip().endswith("3")


if __name__ == "__main__":
    test_export_vcd_contains_header_and_changes()
    test_export_vcd_multibit_value_format()
    test_export_vcd_requires_recorded_waveform()
    test_ascii_waveform_shows_signal_rows()
    print("All phase8 tests passed.")
