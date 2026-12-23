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


def test_scalar_part_select_lvalue_assignment():
    source = """
    module part_write (
        input [3:0] lo,
        input [3:0] hi,
        output [7:0] y
    );
        always @* begin
            y = 0;
            y[3:0] = lo;
            y[7:4] = hi;
        end
    endmodule
    """
    sim = Simulator()
    sim.load(source)
    sim.set("lo", 5)
    sim.set("hi", 10)
    assert sim.eval()["y"] == 0xA5


def test_memory_part_select_lvalue_assignment():
    source = """
    module mem_part_write (
        input clk,
        input [7:0] byte_value,
        output [31:0] y
    );
        reg [31:0] mem [0:0];
        always @(posedge clk) begin
            mem[0] <= 0;
            mem[0][15:8] <= byte_value;
        end
        assign y = mem[0];
    endmodule
    """
    sim = Simulator()
    sim.load(source)
    sim.set("byte_value", 0xAB)
    sim.tick()
    assert sim.get("y") == 0x0000AB00


def test_concat_lvalue_nonblocking_assignment():
    source = """
    module concat_lhs (
        input clk,
        input [7:0] value,
        output [7:0] y
    );
        reg [7:0] q;
        always @(posedge clk) begin
            {q[7:4], q[3:0]} <= value;
        end
        assign y = q;
    endmodule
    """
    sim = Simulator()
    sim.load(source)
    sim.set("value", 0xA5)
    sim.tick()
    assert sim.get("y") == 0xA5


def test_indexed_part_select_expr_and_lvalue_assignment():
    source = """
    module indexed_part (
        input [7:0] a,
        output [7:0] y
    );
        reg [7:0] q;
        always @* begin
            q = 0;
            q[2 +: 3] = a[1 +: 3];
            y = q;
        end
    endmodule
    """
    sim = Simulator()
    sim.load(source)
    sim.set("a", 0b00001110)
    assert sim.eval()["y"] == 0b00011100


def test_reduction_operators():
    source = """
    module reductions (
        input [3:0] a,
        output any_bit,
        output all_bits,
        output parity
    );
        assign any_bit = |a;
        assign all_bits = &a;
        assign parity = ^a;
    endmodule
    """
    sim = Simulator()
    sim.load(source)
    sim.set("a", 0b1011)
    result = sim.eval()
    assert result["any_bit"] == 1
    assert result["all_bits"] == 0
    assert result["parity"] == 1
    sim.set("a", 0b1111)
    result = sim.eval()
    assert result["all_bits"] == 1


def test_signed_cast_sign_extends_into_part_assignment():
    source = """
    module signed_part (
        input [5:0] imm,
        output [11:0] out
    );
        always @* begin
            out = 0;
            out[11:0] = $signed(imm);
        end
    endmodule
    """
    sim = Simulator()
    sim.load(source)
    sim.set("imm", 0b100001)
    assert sim.eval()["out"] == 0b111111100001


def test_conditional_preprocessor_prunes_inactive_blocks():
    source = """
    module pp_select (
        output y
    );
    `ifdef DEBUG
        assign y = missing_signal;
    `else
        assign y = 1;
    `endif
    endmodule
    """
    sim = Simulator()
    sim.load(source)
    assert sim.eval()["y"] == 1


def test_picorv32_parse_progresses_past_generate_to_always_star():
    rtl_path = pathlib.Path(__file__).resolve().parents[2] / "third_party" / "picorv32" / "picorv32.v"
    if not rtl_path.exists():
        return
    source = rtl_path.read_text(encoding="utf-8", errors="ignore")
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
    test_scalar_part_select_lvalue_assignment()
    test_memory_part_select_lvalue_assignment()
    test_concat_lvalue_nonblocking_assignment()
    test_indexed_part_select_expr_and_lvalue_assignment()
    test_reduction_operators()
    test_signed_cast_sign_extends_into_part_assignment()
    test_conditional_preprocessor_prunes_inactive_blocks()
    test_picorv32_parse_progresses_past_generate_to_always_star()
    print("All Verilog always-comb tests passed.")
