"""rtl_lite_sim フェーズ1の動作確認テスト。pytestなしでも `python test_phase1_comb.py` で実行できる。"""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

from rtlsim import CombinationalLoopError, Simulator  # noqa: E402

EXAMPLE_DIR = pathlib.Path(__file__).resolve().parents[1] / "examples"


def test_mux2_select_a():
    sim = Simulator()
    sim.load((EXAMPLE_DIR / "mux2.sv").read_text(encoding="utf-8"))
    sim.set("sel", 1)
    sim.set("a", 0b1010)
    sim.set("b", 0b0101)
    result = sim.eval()
    assert result["y"] == 0b1010, result


def test_mux2_select_b():
    sim = Simulator()
    sim.load((EXAMPLE_DIR / "mux2.sv").read_text(encoding="utf-8"))
    sim.set("sel", 0)
    sim.set("a", 0b1010)
    sim.set("b", 0b0101)
    result = sim.eval()
    assert result["y"] == 0b0101, result


def test_bit_select_and_concat():
    src = """
    module bits (
        input [3:0] a,
        output [7:0] y
    );
        assign y = {a[3], a[2], a[1], a[0], a};
    endmodule
    """
    sim = Simulator()
    sim.load(src)
    sim.set("a", 0b1010)
    result = sim.eval()
    assert result["y"] == 0b1010_1010, bin(result["y"])


def test_combinational_loop_detected():
    src = """
    module loop (
        input a,
        output y
    );
        wire z;
        assign y = z;
        assign z = y;
    endmodule
    """
    sim = Simulator()
    try:
        sim.load(src)
    except CombinationalLoopError:
        return
    raise AssertionError("組み合わせループが検出されませんでした")


if __name__ == "__main__":
    test_mux2_select_a()
    test_mux2_select_b()
    test_bit_select_and_concat()
    test_combinational_loop_detected()
    print("All phase1 tests passed.")
