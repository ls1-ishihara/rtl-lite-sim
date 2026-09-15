"""Verilog互換のalways @* / blocking代入の回帰テスト。"""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

from rtlsim import Simulator  # noqa: E402
from rtlsim.parser import parse_source  # noqa: E402


def test_always_star_blocking_assign_executes_immediately():
    source = """
    module comb_proc (
        input sel,
        input [3:0] a,
        input [3:0] b,
        output [3:0] y
    );
        reg [3:0] tmp;
        always @* begin
            tmp = b;
            if (sel)
                tmp = a;
            y = tmp;
        end
    endmodule
    """
    sim = Simulator()
    sim.load(source)
    sim.set("sel", 0)
    sim.set("a", 10)
    sim.set("b", 5)
    assert sim.eval()["y"] == 5
    sim.set("sel", 1)
    assert sim.eval()["y"] == 10


def test_attribute_inside_always_star_is_ignored():
    source = """
    module attr_case (
        input a,
        output y
    );
        always @* begin
            (* parallel_case *)
            case (a)
                1'b0: y = 0;
                default: y = 1;
            endcase
        end
    endmodule
    """
    sim = Simulator()
    sim.load(source)
    sim.set("a", 0)
    assert sim.eval()["y"] == 0
    sim.set("a", 1)
    assert sim.eval()["y"] == 1


def test_for_loop_executes_in_always_star():
    source = """
    module loop_sum (
        output [3:0] y
    );
        integer i;
        reg [3:0] acc;
        always @* begin
            acc = 0;
            for (i = 0; i < 4; i = i + 1)
                acc = acc + 1;
            y = acc;
        end
    endmodule
    """
    sim = Simulator()
    sim.load(source)
    assert sim.eval()["y"] == 4


def test_picorv32_parse_progresses_past_generate_to_always_star():
    source = (pathlib.Path(__file__).resolve().parents[2] / "third_party" / "picorv32" / "picorv32.v").read_text(
        encoding="utf-8", errors="ignore"
    )
    try:
        parse_source(source)
    except Exception as exc:
        message = str(exc)
        assert "line 325" not in message, message
        assert "line 331" not in message, message


if __name__ == "__main__":
    test_always_star_blocking_assign_executes_immediately()
    test_attribute_inside_always_star_is_ignored()
    test_for_loop_executes_in_always_star()
    test_picorv32_parse_progresses_past_generate_to_always_star()
    print("All Verilog always-comb tests passed.")
