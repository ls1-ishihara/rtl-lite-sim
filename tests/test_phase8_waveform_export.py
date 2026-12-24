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


def test_export_wavejson_uses_pre_edge_periods():
    sim = _load_counter()
    chart = sim.export_wavejson(title="counter")
    lanes = {lane["name"]: lane for lane in chart["signal"]}
    assert [lane["name"] for lane in chart["signal"]] == ["clk", "rst", "enable", "count"]
    assert lanes["clk"]["wave"] == "p..."
    # 周期 n はエッジ n+1 直前の値: 周期1でenable=1を設定し、countは周期2から増える
    assert (lanes["rst"]["wave"], lanes["enable"]["wave"]) == ("10..", "01..")
    assert lanes["count"] == {"name": "count", "wave": "=.==", "data": ["0", "1", "2"]}
    assert chart["head"] == {"text": "counter", "tick": 0}

    window = sim.export_wavejson([("cnt", "count")], start=2, end=3, labels={"count": {1: "one"}}, hscale=2)
    assert window["signal"] == [{"name": "clk", "wave": "p."}, {"name": "cnt", "wave": "==", "data": ["one", "2"]}]
    assert (window["head"], window["config"]) == ({"tick": 2}, {"hscale": 2})


def test_export_wavejson_rejects_bad_requests():
    sim = Simulator()
    sim.load((EXAMPLE_DIR / "counter.sv").read_text(encoding="utf-8"))
    for call, error in (
        (lambda: sim.export_wavejson(), ValueError),
        (lambda: (sim.tick(2), sim.export_wavejson(start=1, end=2)), ValueError),
        (lambda: sim.export_wavejson(["no_such"]), KeyError),
    ):
        try:
            call()
        except error:
            pass
        else:
            raise AssertionError(f"{error.__name__} が送出されなかった")


def test_wavejson_to_svg_draws_supported_subset():
    import xml.etree.ElementTree as ET

    from rtlsim import wavejson_to_svg

    spec = {
        "signal": [
            {"name": "clk", "wave": "p..."},
            {},
            {"name": "bus", "wave": "x=.=", "data": "A B"},
            {"name": "en", "wave": "01|0"},
        ],
        "head": {"text": "t <&>", "tick": 9, "every": 2},
        "foot": {"text": "注記"},
        "config": {"hscale": 2},
    }
    svg = wavejson_to_svg(spec)
    root = ET.fromstring(svg)
    ns = "{http://www.w3.org/2000/svg}"
    # 見出し → 周期番号（every=2 のため偶数だけ）→ 信号名とデータ値 → 脚注 の順に描く。空のレーンは名前なし
    assert [t.text for t in root.iter(ns + "text")] == ["t <&>", "10", "12", "clk", "bus", "A", "B", "en", "注記"]
    assert "url(#wavejson-x)" in svg
    assert len([line for line in root.iter(ns + "line") if line.get("stroke-dasharray")]) == 5
    assert float(root.get("width")) > 4 * 80

    for bad, message in (
        ({"signal": [{"name": "a", "wave": "0u"}]}, "'u'"),
        ({"signal": [["group", {"name": "a", "wave": "0"}]]}, "グループ"),
        ({"signal": [{"name": "a", "wave": ".1"}]}, "始まって"),
        ({"signal": [{"name": "a", "wave": "0", "node": ".a"}]}, "node"),
        ({"signal": [], "head": {"text": ["tspan", "x"]}}, "head.text"),
        ({"signal": [], "config": {"skin": "narrow"}}, "skin"),
    ):
        try:
            wavejson_to_svg(bad)
        except ValueError as exc:
            assert message in str(exc), str(exc)
        else:
            raise AssertionError(f"{bad} を受理してしまった")


if __name__ == "__main__":
    test_export_vcd_contains_header_and_changes()
    test_export_vcd_multibit_value_format()
    test_export_vcd_requires_recorded_waveform()
    test_ascii_waveform_shows_signal_rows()
    test_export_wavejson_uses_pre_edge_periods()
    test_export_wavejson_rejects_bad_requests()
    test_wavejson_to_svg_draws_supported_subset()
    print("All phase8 tests passed.")
