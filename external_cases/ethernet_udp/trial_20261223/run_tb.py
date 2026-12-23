"""テストベンチ一式を実行し、結果 JSON・VCD・シナリオ JSON・WaveJSON を書き出す。

使い方: python run_tb.py --round 1   （シム適用版 RTL。R1）
        python run_tb.py --round 3   （元の RTL。R2 の本体修正後。R3）
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from common import HERE, REPO, RESULTS, SRC, WORK, design_paths, read_design, rel, write_json

sys.path[:0] = [str(HERE / "tb"), str(SRC)]
import cases  # noqa: E402
from tbkit import Bench, full_rows, wavejson_periods  # noqa: E402

from rtlsim.runner import run_scenario_file  # noqa: E402

PAYLOAD = bytes(range(1, 17))
STD_MAC = 0x000A3501FEC0
MAC16 = 0x00003501FEC0  # R1 で H9（48 ビット MAC が 32 ビットに切れる）を避けるため上位 16 ビットを 0 にした値
SEND_LABELS = {"udp_s_inst.state": cases.SEND_STATES, "state": cases.SEND_STATES,
               "e_inst.udp_s_inst.state": cases.SEND_STATES}
RECV_LABELS = {"udp_r_inst.state": cases.RECV_STATES, "state": cases.RECV_STATES}


class Output:
    def __init__(self, round_no: int) -> None:
        self.round_no = round_no
        self.results = RESULTS / f"round{round_no}"
        self.work = WORK / f"round{round_no}"
        self.scenarios = HERE / "scenarios" if round_no == 3 else self.work / "scenarios"
        self.wavejson = HERE / "wavejson" if round_no == 3 else self.work / "wavejson"
        self.summary: dict = {"round": round_no, "cases": {}, "charts": {}, "replay": {}}

    def save(self, name: str, result: dict, bench: Bench | None, elapsed: float) -> None:
        result = dict(result, elapsed_s=round(elapsed, 2))
        if bench is not None:
            result["ticks"] = bench.cycle
            vcd = self.work / "vcd" / f"{name}.vcd"
            vcd.parent.mkdir(parents=True, exist_ok=True)
            vcd.write_text(bench.sim.export_vcd(), encoding="utf-8")
            result["vcd"] = rel(vcd)
        write_json(self.results / f"tb_{name}.json", result)
        self.summary["cases"][name] = result

    def scenario(self, name: str, bench: Bench, description: str, expects: list[str], paths: list[Path]) -> None:
        """Python TB の入力履歴をシナリオ JSON にし、ランナーで再生して波形が一致するかを調べる。"""
        data = bench.scenario(description, expects)
        path = self.scenarios / f"{name}.json"
        write_json(path, data)
        start = time.perf_counter()
        replay = run_scenario_file(paths, path)
        self.summary["replay"][name] = {
            "scenario": rel(path),
            "waveform_equal": replay.waveform == bench.sim.waveform(),
            "pre_edge_equal": replay.pre_edge_waveform == bench.sim.pre_edge_waveform(),
            "checks_passed": replay.passed,
            "checks": len(replay.checks),
            "elapsed_s": round(time.perf_counter() - start, 2),
        }

    def chart(self, chart_id: str, bench: Bench, signals: list, start: int, end: int, title: str,
              labels: dict | None = None, hscale: int = 1) -> None:
        last = bench.cycle - 1
        start, end = max(0, start), min(end, last)
        if hasattr(bench.sim, "export_wavejson"):  # R2 で本体に追加した機能
            spec = bench.sim.export_wavejson(signals=signals, start=start, end=end, title=title, labels=labels,
                                             hscale=hscale)
            source = "rtlsim.Simulator.export_wavejson"
            same = spec == wavejson_periods(bench.sim, signals, start, end, title, labels, hscale)
        else:
            spec = wavejson_periods(bench.sim, signals, start, end, title, labels, hscale)
            source = "tb/tbkit.py wavejson_periods（R1 の自作変換）"
            same = None
        path = self.wavejson / f"{chart_id}.json"
        write_json(path, spec)
        self.summary["charts"][chart_id] = {"file": rel(path), "periods": [start, end], "made_by": source,
                                            "equal_to_tbkit_wavejson_periods": same}


def first_period(bench: Bench, predicate) -> int | None:
    rows = full_rows(bench.sim.pre_edge_waveform(), bench.cycle)
    for period in range(0, bench.cycle):
        if predicate(rows[period + 1]):
            return period
    return None


def run_cli(out: Output, name: str, paths: list[Path], top: str, bench: Bench) -> None:
    """同じシナリオを CLI（python -m rtlsim run）で実行し、VCD が Python TB のものと一致するかを調べる。"""
    scenario = out.scenarios / f"{name}.json"
    vcd = out.work / "cli" / f"{name}.vcd"
    vcd.parent.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, PYTHONPATH=str(REPO / "src"), PYTHONIOENCODING="utf-8")
    command = [sys.executable, "-m", "rtlsim", "run", *[str(p) for p in paths], str(scenario), "--top", top,
               "--vcd", str(vcd)]
    start = time.perf_counter()
    proc = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", env=env, cwd=REPO)
    out.summary["replay"][f"{name}_cli"] = {
        "command": " ".join(["python", "-m", "rtlsim", "run", *[rel(p) for p in paths], rel(scenario), "--top", top,
                             "--vcd", rel(vcd)]),
        "returncode": proc.returncode,
        "stdout_tail": proc.stdout.strip().splitlines()[-3:],
        "stderr_tail": proc.stderr.strip().splitlines()[-3:],
        "vcd_equal_to_python_tb": vcd.exists() and vcd.read_text(encoding="utf-8") == bench.sim.export_vcd(),
        "elapsed_s": round(time.perf_counter() - start, 2),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--round", type=int, choices=(1, 3), required=True)
    args = parser.parse_args()
    out = Output(args.round)
    all_paths = design_paths(args.round)
    source_all = read_design(all_paths)

    # 1. ethernet ループバック（標準の MAC と、R1 の回避用 MAC）
    loop_benches = {}
    for name, mac in (("ethernet_loopback_std", STD_MAC), ("ethernet_loopback_mac16", MAC16)):
        start = time.perf_counter()
        result, bench = cases.run_ethernet_loopback(source_all, PAYLOAD, mac, 0xC0A80002, 8000)
        out.save(name, result, bench, time.perf_counter() - start)
        loop_benches[name] = bench
    bench = loop_benches["ethernet_loopback_std"]
    out.scenario("ethernet_loopback_std", bench, "ethernet: 16 バイト送信を受信側へ直結（ループバック）",
                 ["e_txen", "busy_tx", "update_rx"], all_paths)
    run_cli(out, "ethernet_loopback_std", all_paths, "ethernet", bench)
    s = first_period(bench, lambda r: r["udp_s_inst.state"] == 0x2)
    out.chart("eth_tx_start", bench, ["cvt_tx", ("state", "udp_s_inst.state"), ("cnt", "udp_s_inst.cnt"), "e_txen",
                                      "e_txd", "crcrst", "crcen"], s - 2, s + 12,
              "ethernet 送信開始: SEND_PRE → SEND_MAC", SEND_LABELS)
    d = first_period(bench, lambda r: r["dv_tx"] == 1)
    out.chart("eth_tx_data_fcs", bench, [("state", "udp_s_inst.state"), "dv_tx", "data_tx", "e_txd", "crcen", "crc",
                                         "e_txen"], d - 2, d + len(PAYLOAD) + 7,
              "ethernet 送信データと FCS: dv_tx の期間に data_tx を供給", SEND_LABELS, hscale=3)
    rx_bench = loop_benches["ethernet_loopback_mac16" if args.round == 1 else "ethernet_loopback_std"]
    u = first_period(rx_bench, lambda r: r["update_rx"] == 1)
    if u is not None:
        out.chart("eth_rx_data", rx_bench, ["e_rxdv", "e_rxd", ("rx state", "udp_r_inst.state"), "update_rx",
                                            "data_rx", "rx_data_len", "rx_total_len"], u - 3, u + len(PAYLOAD) + 3,
                  "ethernet 受信データ: update_rx の期間に data_rx を出力", RECV_LABELS, hscale=2)

    # 2. udp_send 単体（crc 入力を Python の CRC モデルで駆動）
    send_paths = design_paths(args.round, ["udp_send.v"])
    send_source = read_design(send_paths)
    start = time.perf_counter()
    result, bench = cases.run_udp_send(send_source, PAYLOAD, STD_MAC, 0xC0A80002, 8000)
    result["same_bytes_as_ethernet_loopback"] = (
        result["tx_bytes"] == out.summary["cases"]["ethernet_loopback_std"]["tx_bytes"])
    out.save("udp_send_crcmodel", result, bench, time.perf_counter() - start)
    out.scenario("udp_send_crcmodel", bench, "udp_send 単体: crc 入力を Python の CRC モデルで駆動",
                 ["tx_en", "busy"], send_paths)
    version = 0x05 if args.round == 1 else 0x45
    carry_dst = cases.find_carry_dst_addr(version)
    start = time.perf_counter()
    result, bench = cases.run_udp_send(send_source, PAYLOAD, STD_MAC, carry_dst, 8000)
    result["note"] = f"IP チェックサムの折り返しで再び桁上がりが出る宛先 IP（先頭バイト 0x{version:02x} を前提に探索）"
    out.save("udp_send_checksum_carry", result, bench, time.perf_counter() - start)
    start = time.perf_counter()
    result, bench = cases.run_udp_send(send_source, PAYLOAD, STD_MAC, 0xC0A80002, 8000, crc_override=0)
    result["note"] = "内部信号 crc を 0 に固定して駆動（故障注入）。FCS は ~0 = ff ff ff ff になるはず"
    out.save("udp_send_crc_forced0", result, bench, time.perf_counter() - start)

    # 3. crc 単体
    crc_paths = design_paths(args.round, ["crc.v"])
    start = time.perf_counter()
    result, bench = cases.run_crc(read_design(crc_paths))
    out.save("crc_random64", result, bench, time.perf_counter() - start)
    out.scenario("crc_random64", bench, "crc 単体: 乱数 64 バイトの CRC を zlib と比べる", ["Crc"], crc_paths)

    # 4. udp_receive 単体
    recv_paths = design_paths(args.round, ["udp_receive.v"])
    recv_source = read_design(recv_paths)
    macs = (("std", STD_MAC), ("mac16", MAC16)) if args.round == 1 else (("std", STD_MAC),)
    for label, mac in macs:
        start = time.perf_counter()
        results, benches = cases.receive_cases(recv_source, mac)
        out.save(f"udp_receive_{label}", {"dut": "udp_receive", "local_mac": f"{mac:012x}", "cases": results}, None,
                 time.perf_counter() - start)
        if (args.round == 1) == (label == "mac16"):
            for case in ("normal", "wrong_port", "fcs_contains_55_then_next"):
                out.scenario(f"udp_receive_{case}", benches[case], f"udp_receive 単体: {case}",
                             ["update", "data_o", "state"], recv_paths)
            wrong = benches["wrong_port"]
            u = first_period(wrong, lambda r: r["update"] == 1)
            out.chart("rx_wrong_port_pulse", wrong, ["e_rxdv", "rxd", "state", "cnt", "update", "data_o"], u - 4, u + 4,
                      "udp_receive: 宛先ポート不一致でも update が 1 周期立つ", RECV_LABELS, hscale=3)
            trap = benches["fcs_contains_55_then_next"]
            second = results["fcs_contains_55_then_next"]["frame_start_cycles"][1] - 1
            out.chart("rx_fcs55_loss", trap, ["e_rxdv", "rxd", "state", "cnt"], second - 17, second + 11,
                      "udp_receive: FCS 中の 0x55 で R_PRE に入り、次のフレームの SFD を MAC として取り込む",
                      RECV_LABELS, hscale=2)

    # 5. ethernet_top（固定設定で連続送信）
    start = time.perf_counter()
    result, bench = cases.run_ethernet_top(source_all)
    out.save("ethernet_top", result, bench, time.perf_counter() - start)
    out.scenario("ethernet_top", bench, "ethernet_top: リセット解除後 2300 tick の連続送信", ["e_txen"], all_paths)
    t = first_period(bench, lambda r: r["e_inst.udp_s_inst.state"] == 0x8)
    out.chart("top_again_busy", bench, [("state", "e_inst.udp_s_inst.state"), ("cnt", "e_inst.udp_s_inst.cnt"),
                                        ("busy", "e_inst.udp_s_inst.busy"), "e_txen", "e_txd"], t - 6, t + 12,
              "ethernet_top: IDLE_CODE → T_AGAIN → MAKE_IP → IDLE → SEND_PRE（busy は 1 周期だけ）", SEND_LABELS,
              hscale=3)

    write_json(out.results / "summary.json", out.summary)
    print(json.dumps({"replay": out.summary["replay"], "charts": list(out.summary["charts"])}, ensure_ascii=False,
                     indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
