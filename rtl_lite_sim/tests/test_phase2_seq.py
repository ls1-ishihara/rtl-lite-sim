"""rtl_lite_sim フェーズ2: always_ff/レジスタ/同期リセットの動作確認テスト。"""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

from rtlsim import MultipleDriversError, Simulator  # noqa: E402

EXAMPLE_DIR = pathlib.Path(__file__).resolve().parents[1] / "examples"


def _load_counter() -> Simulator:
    sim = Simulator()
    sim.load((EXAMPLE_DIR / "counter.sv").read_text(encoding="utf-8"))
    return sim


def test_counter_sync_reset():
    sim = _load_counter()
    sim.set("rst", 1)
    sim.set("enable", 1)
    sim.tick()
    assert sim.get("count") == 0, sim.get("count")


def test_counter_increments():
    sim = _load_counter()
    sim.set("rst", 1)
    sim.set("enable", 0)
    sim.tick()  # count = 0 (reset)
    sim.set("rst", 0)
    sim.set("enable", 1)
    for expected in (1, 2, 3):
        sim.tick()
        assert sim.get("count") == expected, (expected, sim.get("count"))


def test_counter_wraps_around():
    sim = _load_counter()
    sim.set("rst", 1)
    sim.tick()
    sim.set("rst", 0)
    sim.set("enable", 1)
    for _ in range(16):
        sim.tick()
    assert sim.get("count") == 0, sim.get("count")


def test_multiple_drivers_detected():
    src = """
    module bad (
        input clk,
        input a,
        output y
    );
        assign y = a;
        always_ff @(posedge clk) begin
            y <= a;
        end
    endmodule
    """
    sim = Simulator()
    try:
        sim.load(src)
    except MultipleDriversError:
        return
    raise AssertionError("多重ドライバが検出されませんでした")


if __name__ == "__main__":
    test_counter_sync_reset()
    test_counter_increments()
    test_counter_wraps_around()
    test_multiple_drivers_detected()
    print("All phase2 tests passed.")
