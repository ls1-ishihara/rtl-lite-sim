"""PicoSoC取り込みのために拡張したVerilog構文（接続式・部分assign・casez/casex・マクロ・パラメータ特殊化）の回帰テスト。"""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

from rtlsim import Simulator  # noqa: E402
from rtlsim.evaluator import MultipleDriversError  # noqa: E402
from rtlsim.parser import parse_source, preprocess_source  # noqa: E402

PICORV32_DIR = pathlib.Path(__file__).resolve().parents[2] / "third_party" / "picorv32"


def test_instance_connection_expressions():
    source = """
    module child (input [3:0] a, input [3:0] b, output [3:0] y, output [1:0] z, output unused);
        assign y = a + b;
        assign z = a[1:0];
        assign unused = 1'b1;
    endmodule
    module top (input [3:0] p, input [3:0] q, output [7:0] out, output hi, output lo);
        child u (.a(p & q), .b(4'd3), .y(out[3:0]), .z({hi, lo}), .unused());
        assign out[7:4] = p;
    endmodule
    """
    sim = Simulator()
    sim.load(source, top="top")
    sim.set("p", 0b1110)
    sim.set("q", 0b0111)
    values = sim.eval()
    assert values["out"] == (0b1110 << 4) | ((0b0110 + 3) & 0xF)
    assert (values["hi"], values["lo"]) == (1, 0)


def test_constant_on_output_port_is_rejected():
    source = """
    module child (output y);
        assign y = 1'b0;
    endmodule
    module top (output o);
        child u (.y(1'b0));
        assign o = 1'b1;
    endmodule
    """
    try:
        Simulator().load(source, top="top")
    except Exception as exc:
        assert "定数" in str(exc)
    else:
        raise AssertionError("output port connected to a constant must be rejected")


def test_partial_and_concat_assigns_are_merged():
    source = """
    module merge (input [3:0] a, input [3:0] b, input [7:0] c, output [11:0] y, output [3:0] hi, output [3:0] lo);
        assign y[11:8] = a;
        assign y[7:4] = 0;
        assign y[3] = b[0];
        assign {hi, lo} = c;
    endmodule
    """
    sim = Simulator()
    sim.load(source)
    sim.set("a", 0xA)
    sim.set("b", 0x1)
    sim.set("c", 0x5C)
    values = sim.eval()
    assert values["y"] == 0xA08
    assert (values["hi"], values["lo"]) == (0x5, 0xC)


def test_overlapping_partial_assigns_are_rejected():
    source = """
    module overlap (input [3:0] a, output [3:0] y);
        assign y[3:1] = a[2:0];
        assign y[1:0] = a[1:0];
    endmodule
    """
    try:
        Simulator().load(source)
    except MultipleDriversError:
        pass
    else:
        raise AssertionError("overlapping partial assigns must be rejected")


def test_casez_and_casex_wildcards():
    source = """
    module wild (input [2:0] s, output reg [1:0] z, output reg [1:0] x, output reg [1:0] plain);
        always @* begin
            casez (s)
                3'b 1??: z = 2'd3;
                3'b01?: z = 2'd2;
                default: z = 2'd0;
            endcase
            casex (s)
                3'bx01: x = 2'd1;
                default: x = 2'd0;
            endcase
            case (s)
                3'b000: plain = 2'd1;
                default: plain = 2'd2;
            endcase
        end
    endmodule
    """
    sim = Simulator()
    sim.load(source)
    expected = {0: (0, 0, 1), 1: (0, 1, 2), 2: (2, 0, 2), 3: (2, 0, 2), 4: (3, 0, 2), 5: (3, 1, 2), 7: (3, 0, 2)}
    for s, (z, x, plain) in expected.items():
        sim.set("s", s)
        values = sim.eval()
        assert (values["z"], values["x"], values["plain"]) == (z, x, plain), (s, values)


def test_preprocessor_macros_and_elsif():
    source = "\n".join(
        [
            "`define WIDTH 8",
            "`define MSB (`WIDTH - 1)",
            "`define LONG_ONE \\",
            "  1",
            "`define MODE_B",
            "`ifdef MODE_A",
            "wire mode_a;",
            "`elsif MODE_B",
            "wire [`MSB:0] mode_b = `LONG_ONE;",
            "`else",
            "wire mode_c;",
            "`endif",
            "`undef MODE_B",
            "`ifndef MODE_B",
            "wire after_undef;",
            "`endif",
            "`debug(\"x\");",
            "`FORMAL_KEEP wire keep;",
        ]
    )
    lines = preprocess_source(source).split("\n")
    assert len(lines) == len(source.split("\n"))
    assert lines[8].strip() == "wire [(8 - 1):0] mode_b = 1;"
    assert lines[6].strip() == "" and lines[10].strip() == ""
    assert lines[14].strip() == "wire after_undef;"
    assert lines[16].strip() == "if (1) begin end"
    assert lines[17].strip() == "wire keep;"
    assert "wire mode_a" not in preprocess_source(source, defines={"MODE_B"})
    assert "wire mode_a;" in preprocess_source(source, defines={"MODE_A"})


def test_preprocessor_rejects_unbalanced_directives():
    try:
        preprocess_source("`endif\n")
    except ValueError:
        pass
    else:
        raise AssertionError("unbalanced `endif must be rejected")


def test_parameter_specialization_per_instance():
    source = """
    module leaf #(parameter W = 4, parameter USE_INV = 0) (input [W-1:0] a, output [W-1:0] y);
        reg [W-1:0] mem [0:1];
        generate if (USE_INV) begin
            assign y = ~a;
        end else begin
            assign y = a;
        end endgenerate
    endmodule
    module top (input [7:0] a, output [7:0] y8, output [3:0] y4);
        leaf #(.W(8), .USE_INV(1)) wide (.a(a), .y(y8));
        leaf narrow (.a(a[3:0]), .y(y4));
    endmodule
    """
    modules = parse_source(source)
    wide = modules["leaf"].specialize({"W": 8, "USE_INV": 1})
    assert {port.name: port.width for port in wide.ports} == {"a": 8, "y": 8}
    assert modules["leaf"].specialize({"W": 4}) is modules["leaf"]
    sim = Simulator()
    sim.load(source, top="top")
    sim.set("a", 0x5A)
    values = sim.eval()
    assert (values["y8"], values["y4"]) == (0xA5, 0xA)
    assert sim.signal_info()["wide.mem"] == {"kind": "memory", "width": 8, "depth": 2}
    assert sim.signal_info()["narrow.mem"] == {"kind": "memory", "width": 4, "depth": 2}


def test_picosoc_sources_load_as_is():
    names = ["picosoc/picosoc.v", "picorv32.v", "picosoc/spimemio.v", "picosoc/simpleuart.v"]
    paths = [PICORV32_DIR / name for name in names]
    if not all(path.exists() for path in paths):
        return
    source = "\n".join(path.read_text(encoding="utf-8") for path in paths)
    sim = Simulator()
    sim.load(source, top="picosoc")
    assert "cpu.pcpi_mul.pcpi_ready" in sim.signal_info()
    sim.set("resetn", 0)
    sim.tick(3)
    sim.set("resetn", 1)
    sim.tick(2)
    assert sim.get("mem_valid") == 1
    assert sim.get("mem_addr") == 0x0010_0000
    cfgreg_do = sim.get("spimemio.cfgreg_do")
    assert cfgreg_do >> 31 == 1
    assert (cfgreg_do >> 16) & 0xF == 8


if __name__ == "__main__":
    test_instance_connection_expressions()
    test_constant_on_output_port_is_rejected()
    test_partial_and_concat_assigns_are_merged()
    test_overlapping_partial_assigns_are_rejected()
    test_casez_and_casex_wildcards()
    test_preprocessor_macros_and_elsif()
    test_preprocessor_rejects_unbalanced_directives()
    test_parameter_specialization_per_instance()
    test_picosoc_sources_load_as_is()
    print("All Verilog grammar-extension tests passed.")
