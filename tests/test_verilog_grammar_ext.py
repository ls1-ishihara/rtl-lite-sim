"""PicoSoC取り込みのために拡張したVerilog構文（接続式・部分assign・casez/casex・マクロ・パラメータ特殊化）の回帰テスト。"""
import pathlib
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

from rtlsim import Simulator  # noqa: E402
from lark.exceptions import VisitError  # noqa: E402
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


CLASSIC_VERILOG = """
module seq (clk, rst_n, clr, en, q, sum, flag);
    parameter W = 4, STEP = 1;
    localparam [1:0] IDLE = 2'd0, RUN = 2'd1;
    input clk, rst_n, clr;
    input en;
    output reg [W-1:0] q;
    output reg [7:0] sum;
    output flag;
    reg [1:0] state;
    (* keep = "true" *) reg [1:0] next_state;
    always @ (posedge clk or negedge rst_n)
        if (!rst_n) begin
            q <= 0;
            state <= IDLE;
        end else begin
            q <= q + STEP;
            state <= next_state;
        end
    always @ (posedge clk, posedge clr)
        if (clr) sum <= 8'hff;
        else sum <= sum + q;
    always @ (*) begin
        next_state = state;
        case (state)
            IDLE: if (en) next_state = RUN;
            default: ;
        endcase
    end
    assign flag = (state == RUN) \\
        && en;
endmodule
"""


def test_classic_verilog_constructs_load_as_is():
    sim = Simulator()
    sim.load(CLASSIC_VERILOG, top="seq")
    info = sim.signal_info()
    assert info["q"] == {"kind": "register", "width": 4}
    assert info["clr"]["kind"] == "input"
    assert info["flag"]["kind"] == "output"
    # 入力の初期値は0なので、負論理リセットはload直後から効いている
    assert (sim.get("q"), sim.get("state")) == (0, 0)
    sim.set("rst_n", 1)
    sim.set("en", 1)
    sim.tick(3)
    assert (sim.get("q"), sim.get("state"), sim.get("flag")) == (3, 1, 1)


def test_async_reset_applies_without_clock_edge():
    sim = Simulator()
    sim.load(CLASSIC_VERILOG, top="seq")
    sim.set("rst_n", 1)
    sim.tick(2)
    sim.set("rst_n", 0)
    sim.set("clr", 1)
    values = sim.eval()
    assert (values["q"], values["sum"]) == (0, 0xFF)
    # リセット中のクロックエッジでも保持され、解除後のエッジから動き出す
    sim.tick()
    assert (sim.get("q"), sim.get("sum")) == (0, 0xFF)
    sim.set("rst_n", 1)
    sim.set("clr", 0)
    sim.tick()
    assert (sim.get("q"), sim.get("sum")) == (1, 0xFF)


def test_classic_verilog_rejects_undeclared_port_and_ambiguous_clock():
    try:
        parse_source("module m (a); input a; output b; endmodule")
    except VisitError as exc:
        assert isinstance(exc.orig_exc, ValueError) and "b" in str(exc.orig_exc)
    else:
        raise AssertionError("ポートリストにないポート宣言を受理してしまった")
    try:
        parse_source(
            "module m (input a, input b, output reg y);"
            " always @(posedge a or posedge b) y <= 1'b1; endmodule"
        )
    except VisitError as exc:
        assert isinstance(exc.orig_exc, ValueError) and "クロック" in str(exc.orig_exc)
    else:
        raise AssertionError("クロックを特定できない感度リストを受理してしまった")


def test_parameter_width_follows_range_and_override_value():
    source = """
    module child (output [23:0] y, output [23:0] z);
        parameter MAC = 16'h1234;
        parameter [15:0] FIXED = 16'h0001;
        assign y = {8'h11, MAC};
        assign z = {8'h22, FIXED};
    endmodule
    module top (output [23:0] y0, output [23:0] z0, output [23:0] y1, output [23:0] z1);
        parameter M = 16'h00ab;
        child #(.MAC(M), .FIXED(8'h05)) sized (.y(y0), .z(z0));
        child #(.MAC(5), .FIXED(5)) unsized (.y(y1), .z(z1));
    endmodule
    """
    sim = Simulator()
    sim.load(source, top="top")
    values = sim.eval()
    assert (values["y0"], values["z0"]) == (0x1100AB, 0x220005)
    # 範囲のないパラメータは上書き値（無サイズ数値は32ビット）の幅に従い、範囲付きは宣言幅を保つ
    assert (values["y1"], values["z1"]) == (0x000005, 0x220005)
    assert sim.width_of("sized.MAC") == 16
    assert sim.width_of("unsized.MAC") == 32


def test_read_rtl_text_falls_back_for_non_utf8_source():
    from rtlsim.source_io import read_rtl_text

    raw = "// \u6821\u9a8c\r\nmodule m (input a, output y);\r\n    assign y = ~a;\r\nendmodule\r\n"
    with tempfile.TemporaryDirectory() as tmp:
        path = pathlib.Path(tmp) / "gb2312.v"
        path.write_bytes(raw.encode("gb2312"))
        text = read_rtl_text(path)
    assert "\r" not in text
    assert text.splitlines()[1] == "module m (input a, output y);"
    sim = Simulator()
    sim.load(text, top="m")
    assert sim.eval()["y"] == 1


def test_header_params_without_keyword_and_clog2():
    source = """
    module mem #(parameter [3:0] WIDE = 4'd9, NARROW = 4'd2, parameter integer DEPTH = 5, LIMIT = 2) (
        input [$clog2(DEPTH)-1:0] addr, output [31:0] lg, output [7:0] pk
    );
        assign lg = $clog2(addr);
        assign pk = {WIDE, NARROW};
    endmodule
    module top (input [2:0] a, input [4:0] b, output [31:0] lg_a, output [31:0] lg_b, output [7:0] p);
        mem small (.addr(a), .lg(lg_a), .pk(p));
        mem #(.DEPTH(17)) big (.addr(b), .lg(lg_b), .pk());
    endmodule
    """
    sim = Simulator()
    sim.load(source, top="top")
    # `parameter` を省いた項目は直前の範囲・integer 指定を引き継ぐ
    assert (sim.width_of("small.NARROW"), sim.width_of("small.LIMIT")) == (4, 32)
    assert (sim.width_of("small.addr"), sim.width_of("big.addr")) == (3, 5)
    for value, expected in ((0, 0), (1, 0), (2, 1), (4, 2), (5, 3), (7, 3)):
        sim.set("a", value)
        values = sim.eval()
        assert values["lg_a"] == expected, (value, values["lg_a"])
    assert values["p"] == 0x92


POSITIONAL_RTL = """
module child (input [3:0] a, input [3:0] b, output [3:0] y, output z);
    assign y = a + b;
    assign z = a[0];
endmodule
module leaf (output y);
    assign y = 1'b1;
endmodule
module top (input [3:0] p, output [3:0] s, output [3:0] t, output odd);
    child u1 (p, 4'd2, s, );
    child u2 (s, p + 4'd1, t, odd);
    leaf u3 ();
endmodule
"""


def test_positional_instance_connections():
    from rtlsim.structure import load_scope

    sim = Simulator()
    sim.load(POSITIONAL_RTL, top="top")
    sim.set("p", 5)
    values = sim.eval()
    assert (values["s"], values["t"], values["odd"]) == (7, 13, 1)

    with tempfile.TemporaryDirectory() as tmp:
        path = pathlib.Path(tmp) / "positional.v"
        path.write_text(POSITIONAL_RTL, encoding="utf-8")
        scope = load_scope([str(path)], top="top")
    ports = {inst["name"]: {p["port"]: (p["class"], p["expr"]) for p in inst["ports"]} for inst in scope["instances"]}
    assert ports["u1"] == {"a": ("wiring", "p"), "b": ("const", "4'd2"), "y": ("wiring", "s"), "z": ("unconnected", None)}
    assert ports["u2"]["b"] == ("logic", "p + 4'd1")
    assert ports["u3"] == {"y": ("unconnected", None)}

    for bad, message in (
        ("child u1 (p, 4'd2, s, , p);", "ポート数"),
        ("child u1 (p, .b(p), .y(s));", "混在"),
    ):
        try:
            Simulator().load(POSITIONAL_RTL.replace("child u1 (p, 4'd2, s, );", bad), top="top")
        except Exception as exc:
            assert message in str(exc), str(exc)
        else:
            raise AssertionError(f"{bad} を受理してしまった")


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
    test_classic_verilog_constructs_load_as_is()
    test_async_reset_applies_without_clock_edge()
    test_classic_verilog_rejects_undeclared_port_and_ambiguous_clock()
    test_parameter_width_follows_range_and_override_value()
    test_read_rtl_text_falls_back_for_non_utf8_source()
    test_header_params_without_keyword_and_clog2()
    test_positional_instance_connections()
    print("All Verilog grammar-extension tests passed.")
