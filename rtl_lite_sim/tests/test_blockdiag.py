"""rtl_lite_sim: ブロック図作図（rtlsim.structure / rtlsim.blockdiag / `rtlsim diagram`）のテスト。"""
import contextlib
import io
import json
import pathlib
import re
import sys
import tempfile
import xml.etree.ElementTree as ET

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

from rtlsim import blockdiag  # noqa: E402
from rtlsim.__main__ import main  # noqa: E402
from rtlsim.structure import load_scope  # noqa: E402

# 2 段目の u3 / u4 が 1 段目の u1 / u2 の両方を読む（K2,2）ため、直線だけでは引けないエッジを必ず含む構成
CROSS_RTL = """
module stage(input [7:0] a, input [7:0] b, output [7:0] y);
  assign y = a + b;
endmodule

module cross #(parameter USE_TAIL = 0) (
  input clk,
  input [7:0] in_a, input [7:0] in_b, input [7:0] in_c, input [7:0] in_d,
  output [7:0] out_x, output [7:0] out_y
);
  wire [7:0] s1, s2, s3;
  stage u1(.a(in_a), .b(in_b), .y(s1));
  stage u2(.a(in_c), .b(in_d), .y(s2));
  stage u3(.a(s1), .b(s2), .y(s3));
  stage u4(.a(s2), .b(s1), .y(out_y));
  generate
    if (USE_TAIL) begin
      stage u5(.a(s3), .b(in_a), .y(out_x));
    end else begin
      assign out_x = s3;
    end
  endgenerate
endmodule
"""

SECTIONS_RTL = """
module flat(input clk, input [3:0] din, output [3:0] dout);
  reg [3:0] q;
  wire [3:0] inv;

  // Input Stage

  assign inv = ~din;

  // Output Register

  always @(posedge clk) begin
    q <= inv;
  end
  assign dout = q;
endmodule
"""


def _write(tmp: pathlib.Path, name: str, text: str) -> str:
    path = tmp / name
    path.write_text(text, encoding="utf-8")
    return str(path)


def _edge_paths(svg: str) -> list[list[tuple[float, float]]]:
    """SVG のエッジ（矢印付き path）を点列で返す。M/L 以外のコマンド（曲線）が出たら失敗させる。"""
    paths = []
    for elem in ET.fromstring(svg).iter("{http://www.w3.org/2000/svg}path"):
        if "marker-end" not in elem.attrib:
            continue
        d = elem.attrib["d"]
        assert set(re.findall(r"[A-Za-z]", d)) <= {"M", "L"}, d
        paths.append([tuple(map(float, xy.split(","))) for xy in re.findall(r"-?[\d.]+,-?[\d.]+", d)])
    return paths


def _run_cli(argv: list[str]) -> tuple[int, str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        code = main(argv)
    return code, buf.getvalue()


def test_ortho_edges_are_axis_aligned_with_at_most_two_bends():
    with tempfile.TemporaryDirectory() as tmp:
        scope = load_scope([_write(pathlib.Path(tmp), "cross.sv", CROSS_RTL)])
    cfg = blockdiag.complete_config(scope)
    graph = blockdiag.build_graph(scope, cfg)
    svg, stats = blockdiag.render_svg(graph, cfg, style="ortho")
    paths = _edge_paths(svg)
    assert len(paths) == len(graph["edges"]) == stats["edges"]
    bends = []
    for pts in paths:
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            assert x0 == x1 or y0 == y1, pts
        bends.append(len(pts) - 2)
    assert sum(bends) > 0, "曲がりのある配線を含む入力で確かめる"
    assert set(bends) <= {0, 2}
    route = stats["route"]
    assert route["bends_total"] == sum(bends) and route["bends_max"] == 2
    assert route["line_overlaps"] == 0 and route["edges_through_blocks"] == 0
    assert "clk は全ブロックへ分配されるため図から省略。" in svg

    _, curved = blockdiag.render_svg(graph, cfg, style="curved")
    assert curved["route"]["bends_total"] > route["bends_total"]


def test_cli_diagram_writes_svg_and_param_selects_generate_branch():
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        rtl = _write(tmp, "cross.sv", CROSS_RTL)
        out, graph_json = tmp / "cross.svg", tmp / "cross.json"
        code, output = _run_cli(["diagram", rtl, "--out", str(out), "--graph-json", str(graph_json)])
        assert code == 0, output
        assert "module: cross" in output and "through_blocks=0" in output
        ET.fromstring(out.read_text(encoding="utf-8"))
        default_blocks = {b["id"] for b in json.loads(graph_json.read_text(encoding="utf-8"))["blocks"]}
        assert "inst:u5" not in default_blocks

        code, output = _run_cli(["diagram", rtl, "--param", "USE_TAIL=1'b1", "--out", str(out),
                                 "--graph-json", str(graph_json)])
        assert code == 0, output
        tail_blocks = {b["id"] for b in json.loads(graph_json.read_text(encoding="utf-8"))["blocks"]}
        assert "inst:u5" in tail_blocks and not any(b.startswith("glue:") for b in tail_blocks)

        code, output = _run_cli(["diagram", rtl, "--param", "NO_SUCH=1", "--out", str(out)])
        assert code == 1 and "NO_SUCH" in output


def test_cli_sections_auto_groups_statements_by_heading_comment():
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        (tmp / "rtl").mkdir()
        (tmp / "cfg").mkdir()
        rtl = _write(tmp / "rtl", "flat.sv", SECTIONS_RTL)
        # section_file は別の基準（例: リポジトリ直下）からの相対パス。RTL 引数とは末尾の一致で対応付く
        config = tmp / "cfg" / "cfg.json"
        config.write_text(json.dumps({"mode": "sections", "sections": "auto", "section_file": "rtl/flat.sv",
                                      "section_gloss": {"Output Register": "出力FF"}}), encoding="utf-8")
        out, graph_json = tmp / "flat.svg", tmp / "flat.json"
        code, output = _run_cli(["diagram", rtl, "--config", str(config), "--out", str(out),
                                 "--graph-json", str(graph_json)])
        assert code == 0, output
        data = json.loads(graph_json.read_text(encoding="utf-8"))
        assert data["config"]["sections"] == [[6, "Input Stage", ""], [10, "Output Register", "出力FF"]]
        members = {b["title"]: sorted(m["id"].rsplit(":", 1)[1] for m in b["members"])
                   for b in data["blocks"] if b["kind"] == "section"}
        assert members == {"Input Stage": ["8"], "Output Register": ["12", "15"]}


if __name__ == "__main__":
    test_ortho_edges_are_axis_aligned_with_at_most_two_bends()
    test_cli_diagram_writes_svg_and_param_selects_generate_branch()
    test_cli_sections_auto_groups_statements_by_heading_comment()
    print("All blockdiag tests passed.")
