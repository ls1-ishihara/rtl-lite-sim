"""各 DUT の Python テストベンチ。

すべての関数は「連結した RTL ソース文字列」を受け取り、(結果 dict, Bench) を返す。
R1（シム適用版）と R3（元 RTL）で同じ関数を使い、結果の違いを比べる。
内部信号の駆動は、サブモジュールをトップにしてポートとして駆動する方式（方式 A）で行う。
"""
from __future__ import annotations

import random
import zlib

from ethref import UdpFrame, field_diff, ip_checksum, ip_checksum_single_fold, rtl_fcs_variants
from tbkit import Bench

SEND_STATES = {0x0: "IDLE", 0x1: "MAKE_IP", 0x3: "MAKE_SUM", 0x2: "SEND_PRE", 0x6: "SEND_MAC", 0x7: "SEND_HEADER",
               0x5: "SEND_DATA", 0x4: "SEND_CRC", 0xC: "IDLE_CODE", 0x8: "T_AGAIN"}
RECV_STATES = {0x0: "IDLE", 0x2: "R_PRE", 0x6: "R_MAC", 0x7: "R_HEADER", 0x5: "R_DATA", 0x4: "R_FIHISH"}

# ethernet.v / udp_send.v / udp_receive.v の既定パラメータ（送信元と受信側の自局設定）
TX_SRC_MAC = 0x000A3501FEC0
TX_SRC_ADDR = 0xC0A80002
TX_SRC_PORT = 8000
RX_DST_MAC = 0x000A3501FEC0
RX_DST_ADDR = 0xC0A80002
RX_DST_PORT = 8000


def _reset(bench: Bench, name: str = "rst_n") -> None:
    bench.set(**{name: 0})
    bench.tick(3)
    bench.set(**{name: 1})
    bench.tick(2)


def _frames(samples: list[tuple[int, int, int]]) -> list[dict]:
    """(cycle, en, data) の列を、en=1 の連続区間ごとのフレームに分ける。"""
    frames: list[dict] = []
    current = None
    for cycle, enable, data in samples:
        if enable:
            if current is None:
                current = {"start": cycle, "bytes": []}
            current["bytes"].append(data)
        elif current is not None:
            current["end"] = cycle - 1
            frames.append(current)
            current = None
    if current is not None:
        current["end"] = samples[-1][0]
        current["incomplete"] = True
        frames.append(current)
    return frames


def check_tx_frame(sent: bytes, ref: UdpFrame) -> dict:
    """送信バイト列を参照モデルと比べる。チェックサムと FCS は「実際に送ったバイト列」との自己整合も調べる。"""
    result: dict = {"length": len(sent), "expected_length": len(ref.wire()), "field_diffs": field_diff(ref, sent)}
    if len(sent) >= 54:
        header = bytearray(sent[22:42])
        sent_sum = int.from_bytes(header[10:12], "big")
        header[10:12] = b"\x00\x00"
        result["ip_checksum"] = {
            "sent": f"{sent_sum:04x}",
            "full_fold_over_sent_header": f"{ip_checksum(bytes(header)):04x}",
            "single_fold_over_sent_header": f"{ip_checksum_single_fold(bytes(header)):04x}",
        }
        body = sent[8:-4]
        variants = rtl_fcs_variants(body)
        sent_fcs = sent[-4:].hex(" ")
        result["fcs"] = {"sent": sent_fcs, "variants": variants,
                         "matches": [name for name, value in variants.items() if value == sent_fcs]}
    result["passed"] = not result["field_diffs"]
    return result


# ---------------------------------------------------------------- ethernet（送受信ループバック）

def run_ethernet_loopback(source: str, payload: bytes, dst_mac: int, dst_addr: int, dst_port: int,
                          df: int = 1, mf: int = 0, max_cycles: int = 400) -> tuple[dict, Bench]:
    bench = Bench(source, "ethernet")
    bench.set(dst_mac=dst_mac, dst_addr=dst_addr, dst_port=dst_port, DF_tx=df, MF_tx=mf, data_len_tx=len(payload))
    _reset(bench)
    start_cycle = bench.cycle
    bench.set(cvt_tx=1)
    index = 0
    tx_samples: list[tuple[int, int, int]] = []
    rx_bytes: list[int] = []
    rx_snapshot: dict = {}
    dv_cycles = 0
    idle_after = 0
    for _ in range(max_cycles):
        # PHY を介さず送信出力を受信入力へ戻す（txd レジスタ → rxd の直結）
        bench.set(e_rxdv=bench.get("e_txen"), e_rxd=bench.get("e_txd"))
        if bench.get("dv_tx"):
            bench.set(data_tx=payload[index] if index < len(payload) else 0)
            index += 1
            dv_cycles += 1
        else:
            bench.set(data_tx=0)
        bench.tick()
        if bench.cycle == start_cycle + 1:
            bench.set(cvt_tx=0)
        tx_samples.append((bench.cycle, bench.get("e_txen"), bench.get("e_txd")))
        if bench.get("update_rx"):
            rx_bytes.append(bench.get("data_rx"))
            rx_snapshot = {name: bench.get(name) for name in
                           ("src_mac", "src_addr", "src_port", "rx_data_len", "rx_total_len", "DF_rx", "MF_rx",
                            "r_mac", "r_ip", "r_udp")}
        idle_after = idle_after + 1 if (tx_samples[-1][1] == 0 and any(s[1] for s in tx_samples)) else 0
        if idle_after > 20:
            break
    frames = _frames(tx_samples)
    ref = UdpFrame(dst_mac=dst_mac, src_mac=TX_SRC_MAC, src_ip=TX_SRC_ADDR, dst_ip=dst_addr,
                   src_port=TX_SRC_PORT, dst_port=dst_port, payload=payload, df=df, mf=mf)
    sent = bytes(frames[0]["bytes"]) if frames else b""
    tx = check_tx_frame(sent, ref)
    tx.update({"start_cycle": frames[0]["start"] if frames else None, "end_cycle": frames[0].get("end") if frames else None,
               "frames": len(frames), "dv_tx_cycles": dv_cycles, "data_tx_requests": index})
    rx = {"bytes_received": len(rx_bytes), "payload_ok": bytes(rx_bytes) == payload}
    if rx_snapshot:
        rx["outputs_at_last_update"] = _describe_rx(rx_snapshot, ref, sent)
    result = {"dut": "ethernet", "config": {"payload_len": len(payload), "dst_mac": f"{dst_mac:012x}",
                                             "dst_addr": f"{dst_addr:08x}", "dst_port": dst_port, "DF": df, "MF": mf},
              "start_cycle": start_cycle, "tx": tx, "tx_bytes": sent.hex(" "), "rx": rx,
              "rx_payload": bytes(rx_bytes).hex(" ")}
    return result, bench


def _describe_rx(snapshot: dict, ref: UdpFrame, sent: bytes) -> dict:
    """受信側出力を、標準の解釈で期待される値と並べる（どのフィールドを出しているかも示す）。"""
    expected = {
        "src_mac": ref.src_mac,
        "src_addr": ref.src_ip,
        "src_port": ref.src_port,
        "rx_total_len": 28 + len(ref.payload),
        "rx_data_len": 8 + len(ref.payload),
        "DF_rx": ref.df,
        "MF_rx": ref.mf,
    }
    known = {"dst_ip_upper16": ref.dst_ip >> 16, "dst_port": ref.dst_port, "src_ip_bit1": (ref.src_ip >> 1) & 1,
             "src_ip_bit2": (ref.src_ip >> 2) & 1, "payload_len": len(ref.payload)}
    out = {}
    for name, want in expected.items():
        got = snapshot[name]
        entry = {"actual": f"{got:x}", "expected": f"{want:x}", "match": got == want,
                 "equals": [label for label, value in known.items() if value == got]}
        out[name] = entry
    if len(sent) >= 50:
        out["r_mac_matches_sent"] = snapshot["r_mac"] == int.from_bytes(sent[8:22], "big")
        out["r_ip_matches_sent"] = snapshot["r_ip"] == int.from_bytes(sent[22:42], "big")
        out["r_udp_matches_sent"] = snapshot["r_udp"] == int.from_bytes(sent[42:50], "big")
    return out


# ---------------------------------------------------------------- udp_send 単体（crc 入力を Python モデルで駆動）

def crc_reg_next(reg: int, data: int) -> int:
    """crc.v の Crc レジスタ（ビット反転表現）を 1 バイト進める。zlib の反転表現と相互変換して計算する。"""
    state = int(f"{reg:032b}"[::-1], 2)
    state = ~zlib.crc32(bytes([data]), ~state & 0xFFFFFFFF) & 0xFFFFFFFF
    return int(f"{state:032b}"[::-1], 2)


def run_udp_send(source: str, payload: bytes, dst_mac: int, dst_addr: int, dst_port: int, df: int = 1, mf: int = 0,
                 crc_override: int | None = None, max_cycles: int = 400) -> tuple[dict, Bench]:
    bench = Bench(source, "udp_send")
    bench.set(dst_mac=dst_mac, dst_addr=dst_addr, dst_port=dst_port, DF=df, MF=mf, tx_data_len=len(payload))
    _reset(bench)
    start_cycle = bench.cycle
    bench.set(start=1)
    reg = 0xFFFFFFFF
    index = 0
    samples: list[tuple[int, int, int]] = []
    idle_after = 0
    for _ in range(max_cycles):
        bench.set(crc=reg if crc_override is None else crc_override)
        if bench.get("tx_dv"):
            bench.set(data_i=payload[index] if index < len(payload) else 0)
            index += 1
        else:
            bench.set(data_i=0)
        # crc.v と同じ規則で、このエッジでの Crc の次の値を求める（入力はエッジ直前のレジスタ値）
        if bench.get("crcrst"):
            next_reg = 0xFFFFFFFF
        elif bench.get("crcen"):
            next_reg = crc_reg_next(reg, bench.get("txd"))
        else:
            next_reg = reg
        bench.tick()
        reg = next_reg
        if bench.cycle == start_cycle + 1:
            bench.set(start=0)
        samples.append((bench.cycle, bench.get("tx_en"), bench.get("txd")))
        idle_after = idle_after + 1 if (samples[-1][1] == 0 and any(s[1] for s in samples)) else 0
        if idle_after > 20:
            break
    frames = _frames(samples)
    ref = UdpFrame(dst_mac=dst_mac, src_mac=TX_SRC_MAC, src_ip=TX_SRC_ADDR, dst_ip=dst_addr,
                   src_port=TX_SRC_PORT, dst_port=dst_port, payload=payload, df=df, mf=mf)
    sent = bytes(frames[0]["bytes"]) if frames else b""
    result = {"dut": "udp_send", "config": {"payload_len": len(payload), "dst_addr": f"{dst_addr:08x}",
                                             "crc_override": None if crc_override is None else f"{crc_override:08x}"},
              "tx": check_tx_frame(sent, ref), "tx_bytes": sent.hex(" ")}
    return result, bench


def find_carry_dst_addr(version: int = 0x45, payload_len: int = 16, df: int = 1) -> int:
    """IP チェックサムの 1 回目の折り返しで再び桁上がりが出る宛先 IP を探す。

    version は RTL が実際に送る先頭バイト（R1 では H9 のため 0x05 になる）。両方を同時に満たす値は無い。
    """
    for low in range(0x10000):
        dst = 0xC0A80000 | low
        words = [version << 8, 28 + payload_len, 0, df << 14, (128 << 8) | 0x11, 0,
                 TX_SRC_ADDR >> 16, TX_SRC_ADDR & 0xFFFF, dst >> 16, low]
        total = sum(words)
        if (total >> 16) + (total & 0xFFFF) > 0xFFFF:
            return dst
    raise ValueError("条件を満たす宛先 IP が見つからない")


# ---------------------------------------------------------------- udp_receive 単体（GMII 受信入力を駆動）

def run_udp_receive(source: str, frames: list[bytes], gap: int = 12) -> tuple[dict, Bench]:
    bench = Bench(source, "udp_receive")
    _reset(bench)
    updates: list[dict] = []
    frame_marks = []
    for frame in frames:
        frame_marks.append(bench.cycle + 1)
        for byte in frame:
            bench.set(e_rxdv=1, rxd=byte)
            bench.tick()
            _collect_update(bench, updates)
        for _ in range(gap):
            bench.set(e_rxdv=0, rxd=0)
            bench.tick()
            _collect_update(bench, updates)
    return {"frame_start_cycles": frame_marks, "updates": updates}, bench


def _collect_update(bench: Bench, updates: list[dict]) -> None:
    if bench.get("update"):
        updates.append({"cycle": bench.cycle, "data": bench.get("data_o"), "state": RECV_STATES.get(
            bench.get("state"), hex(bench.get("state"))),
            "rx_data_len": bench.get("rx_data_len"), "rx_total_len": bench.get("rx_total_len"),
            "src_mac": bench.get("src_mac"), "src_addr": bench.get("src_addr"), "src_port": bench.get("src_port"),
            "DF": bench.get("DF"), "MF": bench.get("MF")})


def receive_cases(source: str, local_mac: int = RX_DST_MAC) -> tuple[dict, dict[str, Bench]]:
    """local_mac は宛先 MAC として使う値。R1 では H9 の回避として上位 16 ビットを 0 にした値も試す。"""
    payload = bytes(range(0x30, 0x40))

    def frame(**overrides) -> UdpFrame:
        values = dict(dst_mac=local_mac, src_mac=0x00E04C680001, src_ip=0xC0A80064, dst_ip=RX_DST_ADDR,
                      src_port=1234, dst_port=RX_DST_PORT, payload=payload, df=1)
        values.update(overrides)
        return UdpFrame(**values)

    cases: dict[str, list[bytes]] = {}
    expected: dict[str, list[bytes]] = {}
    normal = frame()
    cases["normal"] = [normal.wire()]
    expected["normal"] = [payload]
    cases["broadcast"] = [frame(dst_mac=0xFFFFFFFFFFFF).wire()]
    expected["broadcast"] = [payload]
    cases["wrong_mac"] = [frame(dst_mac=local_mac ^ 1).wire()]
    expected["wrong_mac"] = [b""]
    cases["wrong_port"] = [frame(dst_port=RX_DST_PORT + 1).wire()]
    expected["wrong_port"] = [b""]
    broken = bytearray(normal.wire())
    broken[7] = 0x00  # SFD を壊す
    broken[-1] ^= 0xFF  # FCS を壊す
    cases["bad_sfd_and_fcs"] = [bytes(broken)]
    expected["bad_sfd_and_fcs"] = [b""]
    trap = _frame_with_fcs_byte(frame, 0x55)
    cases["fcs_contains_55_then_next"] = [trap.wire(), normal.wire()]
    expected["fcs_contains_55_then_next"] = [trap.payload, payload]

    results: dict = {}
    benches: dict[str, Bench] = {}
    for name, frames in cases.items():
        run, bench = run_udp_receive(source, frames)
        received = bytes(update["data"] for update in run["updates"])
        want = b"".join(expected[name])
        run["received"] = received.hex(" ")
        run["expected"] = want.hex(" ")
        run["matches_standard_behavior"] = received == want
        run["update_cycles"] = len(run["updates"])
        if run["updates"]:
            last = run["updates"][-1]
            run["last_update_outputs"] = {k: (f"{v:x}" if isinstance(v, int) else v) for k, v in last.items()}
            if name == "normal":
                run["output_check"] = _compare_rx_outputs(last, normal)
        run["updates"] = run["updates"][:3] + (["..."] if len(run["updates"]) > 3 else [])
        results[name] = run
        benches[name] = bench
    results["fcs_contains_55_then_next"]["trap_fcs"] = trap.wire()[-4:].hex(" ")
    return results, benches


def _compare_rx_outputs(last: dict, ref: UdpFrame) -> dict:
    expected = {"src_mac": ref.src_mac, "src_addr": ref.src_ip, "src_port": ref.src_port,
                "rx_total_len": 28 + len(ref.payload), "rx_data_len": 8 + len(ref.payload), "DF": ref.df, "MF": ref.mf}
    known = {"dst_ip_upper16": ref.dst_ip >> 16, "dst_port": ref.dst_port, "src_ip_bit1": (ref.src_ip >> 1) & 1,
             "src_ip_bit2": (ref.src_ip >> 2) & 1, "payload_len": len(ref.payload)}
    return {name: {"actual": f"{last[name]:x}", "expected": f"{want:x}", "match": last[name] == want,
                   "equals": [label for label, value in known.items() if value == last[name]]}
            for name, want in expected.items()}


def _frame_with_fcs_byte(make, value: int) -> UdpFrame:
    """FCS の 2〜4 バイト目に value を含むフレームを探す（受信側の誤検出を再現するため）。"""
    for seed in range(1, 20000):
        candidate = make(payload=bytes([0x30 + (seed >> 8), seed & 0xFF]) + bytes(range(0x32, 0x40)))
        if value in candidate.wire()[-3:]:
            return candidate
    raise ValueError("条件を満たすフレームが見つからない")


# ---------------------------------------------------------------- crc 単体

def run_crc(source: str, length: int = 64, seed: int = 1) -> tuple[dict, Bench]:
    rng = random.Random(seed)
    data = bytes(rng.randrange(256) for _ in range(length))
    bench = Bench(source, "crc")
    bench.set(Reset=1)
    bench.tick(2)
    bench.set(Reset=0, Enable=1)
    reg = 0xFFFFFFFF
    mismatches = []
    for position, byte in enumerate(data):
        bench.set(Data_in=byte)
        bench.tick()
        reg = crc_reg_next(reg, byte)
        if bench.get("Crc") != reg:
            mismatches.append({"index": position, "rtl": f"{bench.get('Crc'):08x}", "model": f"{reg:08x}"})
    bench.set(Enable=0, Data_in=0)
    bench.tick()
    crc = bench.get("Crc")
    fcs = bytes(~int(f"{(crc >> (24 - 8 * k)) & 0xFF:08b}"[::-1], 2) & 0xFF for k in range(4))
    want = zlib.crc32(data).to_bytes(4, "little")
    return {"dut": "crc", "bytes": length, "register_mismatches": mismatches[:5], "mismatch_count": len(mismatches),
            "fcs_from_register": fcs.hex(" "), "zlib_fcs": want.hex(" "), "passed": not mismatches and fcs == want}, bench


# ---------------------------------------------------------------- ethernet_top（固定設定で連続送信）

def run_ethernet_top(source: str, cycles: int = 2300) -> tuple[dict, Bench]:
    bench = Bench(source, "ethernet_top")
    # cvt_tx が定数 1 なので、リセット解除直後から送信が始まる。解除直後から記録する。
    bench.set(rst_n=0)
    bench.tick(3)
    bench.set(rst_n=1)
    samples = []
    busy_cycles = []
    states = []
    for _ in range(cycles):
        bench.tick()
        samples.append((bench.cycle, bench.get("e_txen"), bench.get("e_txd")))
        busy = bench.get("e_inst.udp_s_inst.busy")
        if busy:
            busy_cycles.append(bench.cycle)
        states.append(bench.get("e_inst.udp_s_inst.state"))
    frames = _frames(samples)
    ref = UdpFrame(dst_mac=0x305A3AEA6538, src_mac=TX_SRC_MAC, src_ip=TX_SRC_ADDR, dst_ip=0xC0A80003,
                   src_port=TX_SRC_PORT, dst_port=8080, payload=bytes([0x66] * 1000), df=1)
    checks = []
    for frame in frames:
        if frame.get("incomplete"):
            continue
        check = check_tx_frame(bytes(frame["bytes"]), ref)
        check.update({"start": frame["start"], "end": frame["end"]})
        checks.append(check)
    gaps = [frames[i + 1]["start"] - frames[i]["end"] - 1 for i in range(len(frames) - 1)]
    visited = []
    for value in states:
        name = SEND_STATES.get(value, hex(value))
        if not visited or visited[-1] != name:
            visited.append(name)
    return {"dut": "ethernet_top", "cycles": cycles, "frames_started": len(frames), "frame_checks": checks,
            "inter_frame_gaps": gaps, "busy_high_cycles": busy_cycles[:10], "busy_high_count": len(busy_cycles),
            "state_sequence_head": visited[:20]}, bench
