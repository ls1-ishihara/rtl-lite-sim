"""rtl_lite_sim フェーズ4: 波形JSONエクスポート・AIエージェント向けAPIの動作確認テスト。"""
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

from rtlsim import Simulator  # noqa: E402

EXAMPLE_DIR = pathlib.Path(__file__).resolve().parents[1] / "examples"


def _load_counter() -> Simulator:
    sim = Simulator()
    sim.load((EXAMPLE_DIR / "counter.sv").read_text(encoding="utf-8"))
    return sim


def test_waveform_records_changes_per_cycle():
    sim = _load_counter()
    sim.set("rst", 1)
    sim.set("enable", 1)
    sim.tick()  # cycle1: reset -> count=0 (rst/enableは初期0からの変化として記録される)
    sim.set("rst", 0)
    sim.tick()  # cycle2: count=1
    sim.tick()  # cycle3: count=2

    wf = sim.waveform()
    cycles = [entry["cycle"] for entry in wf]
    assert cycles == sorted(cycles), wf
    assert wf[0]["cycle"] == 0, wf  # load()直後のベースライン

    cycle2 = next(entry for entry in wf if entry["cycle"] == 2)
    assert cycle2["changes"].get("count") == 1, cycle2

    cycle3 = next(entry for entry in wf if entry["cycle"] == 3)
    assert cycle3["changes"].get("count") == 2, cycle3


def test_export_waveform_json_roundtrip():
    sim = _load_counter()
    sim.set("rst", 1)
    sim.tick()
    text = sim.export_waveform_json()
    parsed = json.loads(text)
    assert parsed == sim.waveform()


def test_signal_info():
    sim = _load_counter()
    info = sim.signal_info()
    assert info["clk"] == {"kind": "input", "width": 1}
    assert info["count"]["kind"] == "register"
    assert info["count"]["width"] == 4


def test_expect_pass_and_fail():
    sim = _load_counter()
    sim.set("rst", 1)
    sim.tick()
    ok = sim.expect("count", 0)
    assert ok["passed"] is True, ok

    ng = sim.expect("count", 5, message="should not equal 5")
    assert ng["passed"] is False, ng
    assert ng["message"] == "should not equal 5"


if __name__ == "__main__":
    test_waveform_records_changes_per_cycle()
    test_export_waveform_json_roundtrip()
    test_signal_info()
    test_expect_pass_and_fail()
    print("All phase4 tests passed.")
