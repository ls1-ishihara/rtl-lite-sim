"""rtl_lite_sim フェーズ3: モジュール階層(インスタンス化・パラメータ)の動作確認テスト。"""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

from rtlsim import Simulator  # noqa: E402
from rtlsim.elaborate import ElaborationError  # noqa: E402

EXAMPLE_DIR = pathlib.Path(__file__).resolve().parents[1] / "examples"


def test_two_instances_and3():
    sim = Simulator()
    sim.load((EXAMPLE_DIR / "top_and3.sv").read_text(encoding="utf-8"), top="top_and3")
    for a in (0, 1):
        for b in (0, 1):
            for c in (0, 1):
                sim.set("a", a)
                sim.set("b", b)
                sim.set("c", c)
                result = sim.eval()
                assert result["y"] == (a & b & c), (a, b, c, result)


def test_parameter_override():
    sim = Simulator()
    sim.load((EXAMPLE_DIR / "top_scaler.sv").read_text(encoding="utf-8"), top="top_scaler")
    sim.set("x", 3)
    result = sim.eval()
    assert result["y"] == 3 << 2, result


def test_multiple_modules_requires_explicit_top():
    src = (EXAMPLE_DIR / "top_and3.sv").read_text(encoding="utf-8")
    sim = Simulator()
    try:
        sim.load(src)
    except ValueError:
        return
    raise AssertionError("複数モジュール定義時にtop未指定のエラーが送出されませんでした")


def test_unknown_module_instance_detected():
    src = """
    module top (
        input a,
        output y
    );
        missing_module u1 (
            .a(a),
            .y(y)
        );
    endmodule
    """
    sim = Simulator()
    try:
        sim.load(src, top="top")
    except ElaborationError:
        return
    raise AssertionError("未知モジュールのインスタンス化が検出されませんでした")


if __name__ == "__main__":
    test_two_instances_and3()
    test_parameter_override()
    test_multiple_modules_requires_explicit_top()
    test_unknown_module_instance_detected()
    print("All phase3 tests passed.")
