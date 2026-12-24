"""テストベンチの実行（R1 はシム済み RTL、R3 は元の RTL）。

使い方: python run_tb.py <round>   （round = 1 または 3）

1. ケースごとに ME_tb.v と同じ手順で動かし、out_min_SAD を Python 全探索の最小値と比べる。
   各 PE が SAD_valid を出した時点の out_SAD も集め、全 256 候補の SAD 表と比べる。
2. タグ付きデータ（RB[i]=i、SW は番地の下位 8 ビットと上位ビット）で 2 回動かし、
   各 PE が各ブロックで実際に組にした画素 (r, c) と (row, col) を復元して、ずれ (dy, dx) を求める。
3. 使い方の制約を確かめる（me_enable の一時停止、リセットなしの再実行、リセットありの再実行）。
   一時停止の前後と、out_DONE の後の保持区間で、どのレジスタが止まりどれが動き続けるかも数値で残す。
4. テストケースの入力列をシナリオ JSON に保存し、主要な区間を WaveJSON に書き出す。
   R3 は WaveJSON を wavejson/ に、同じ内容の静的 SVG を timing/ に書き、R1 の WaveJSON と内容を比べる。
"""
from __future__ import annotations

import hashlib
import json
import sys
import time

from common import HERE, ME_DIR, RESULTS, WORK, design_paths, read_design, write_json

sys.path.insert(0, str(HERE / "tb"))
from refmodel import SHIFTS, SW_N, best, constant_case, load_repo_testcase, planted_case, random_case, sad_table  # noqa: E402
from tbkit import Bench, load_memories, run_until_done  # noqa: E402

from rtlsim import wavejson_to_svg  # noqa: E402

PE = 16
HOLD_TICKS = 600
PAUSE_AT_E = 1000
PAUSE_TICKS = 5
CU = "ControlUnit."
MT = "Datapath.MinTrackerComp."


def trace(entries: list[dict], names: list[str]) -> dict[int, dict[str, int]]:
    """差分の波形を、周期ごとの値（指定信号のみ）に戻す。"""
    rows: dict[int, dict[str, int]] = {}
    state = {name: 0 for name in names}
    last = None
    for entry in entries:
        if last is not None:
            for cycle in range(last + 1, entry["cycle"]):
                rows[cycle] = dict(state)
        for name in names:
            if name in entry["changes"]:
                state[name] = entry["changes"][name]
        rows[entry["cycle"]] = dict(state)
        last = entry["cycle"]
    return rows


def pe_sad_table(bench: Bench, start: int) -> tuple[list[list[int | None]], list[dict]]:
    """各 PE が SAD_valid を出した周期の out_SAD を [PE][ブロック] に並べる。"""
    names = [f"Datapath.PE{k}.{s}" for k in range(PE) for s in ("out_SAD_valid", "out_SAD")]
    rows = trace(bench.sim.waveform(), names)
    table: list[list[int | None]] = [[None] * SHIFTS for _ in range(PE)]
    events = []
    for k in range(PE):
        block = 0
        for cycle in sorted(rows):
            if cycle <= start or not rows[cycle][f"Datapath.PE{k}.out_SAD_valid"]:
                continue
            if rows[cycle - 1][f"Datapath.PE{k}.out_SAD_valid"]:
                continue
            if block < SHIFTS:
                table[k][block] = rows[cycle][f"Datapath.PE{k}.out_SAD"]
            events.append({"pe": k, "block": block, "tick": cycle, "e": cycle - start - 1})
            block += 1
    return table, events


def run_case(source: str, name: str, data: dict, *, hold: bool = False) -> tuple[dict, Bench]:
    ref = sad_table(data["rb"], data["sw"])
    expected = best(ref)
    bench = Bench(source)
    started = time.perf_counter()
    marks = load_memories(bench, data["rb"], data["sw"])
    result = run_until_done(bench)
    elapsed = time.perf_counter() - started
    record = {"case": name, **marks, **result, "expected": expected,
              "match": result.get("out_min_SAD") == expected["min_sad"],
              "ticks": bench.cycle, "seconds": round(elapsed, 2),
              "ms_per_tick": round(elapsed / bench.cycle * 1000, 2)}
    if result["done"]:
        hw, events = pe_sad_table(bench, result["me_enable_tick"])
        record["pe_table_matches_reference"] = hw == ref
        mismatches = [[k, b, hw[k][b], ref[k][b]] for k in range(PE) for b in range(SHIFTS) if hw[k][b] != ref[k][b]]
        record["pe_table_mismatches"] = mismatches[:10]
        valid15 = [ev["e"] for ev in events if ev["pe"] == 15]
        record["pe15_valid_e"] = valid15[:SHIFTS]
        record["pe_first_valid_e"] = [next(ev["e"] for ev in events if ev["pe"] == k) for k in range(PE)]
        record["done_e"] = result["done_tick"] - result["me_enable_tick"] - 1
        if hold:
            value = bench.get("out_min_SAD")
            pe0_before = bench.get("Datapath.PE0.pe_counter")
            bench.tick(HOLD_TICKS)
            record["hold"] = {"ticks": HOLD_TICKS, "out_DONE": bench.get("out_DONE"),
                              "out_min_SAD": bench.get("out_min_SAD"), "unchanged": bench.get("out_min_SAD") == value,
                              "SAD_valid_counter": bench.get("Datapath.MinTrackerComp.SAD_valid_counter"),
                              "reg_min_SAD": bench.get("Datapath.MinTrackerComp.reg_min_SAD"),
                              **after_done_activity(bench, result["me_enable_tick"], result["done_tick"], pe0_before)}
            record["address_range"] = address_range(bench, result["me_enable_tick"], result["done_tick"])
    return record, bench


def canonical_waveform_sha256(bench: Bench) -> str:
    """波形全体の SHA-256。各周期の信号名の順は PYTHONHASHSEED で変わるので、名前順に並べてから計算する。"""
    return hashlib.sha256(json.dumps(bench.sim.waveform(), sort_keys=True).encode()).hexdigest()


def after_done_activity(bench: Bench, me: int, done: int, pe0_before: int) -> dict:
    """out_DONE の後（me_enable=0）も PE と MinTrackerComp が動き続けるかを数値で残す。"""
    names = ["me_enable", "out_DONE", "out_min_SAD", CU + "out_pe_ena", CU + "cu_counter",
             "Datapath.PE15.out_SAD_valid", MT + "SAD_valid_counter", MT + "reg_min_SAD"]
    rows = trace(bench.sim.waveform(), names)
    valid = [c for c in sorted(rows) if c > done and rows[c]["Datapath.PE15.out_SAD_valid"]
             and not rows[c - 1]["Datapath.PE15.out_SAD_valid"]]
    last = max(rows)
    return {"pe0_pe_counter_at_done": pe0_before, "pe0_pe_counter_after_hold": bench.get("Datapath.PE0.pe_counter"),
            "pe_ena_after_hold": rows[last][CU + "out_pe_ena"],
            "cu_counter_at_done_and_after_hold": [rows[done][CU + "cu_counter"], rows[last][CU + "cu_counter"]],
            "me_enable_after_hold": rows[last]["me_enable"],
            "pe15_valid_after_done": [{"tick": c, "col": c - me,
                                       "SAD_valid_counter_next": rows[c + 1][MT + "SAD_valid_counter"] if c + 1 in rows else None,
                                       "reg_min_SAD_next": rows[c + 1][MT + "reg_min_SAD"] if c + 1 in rows else None}
                                      for c in valid],
            "out_min_SAD_values_after_done": sorted({rows[c]["out_min_SAD"] for c in rows if c >= done})}


def address_range(bench: Bench, me: int, done: int) -> dict:
    """探索窓の読み出し番地の範囲と、深さ 961 を超えた番地のデータを PE が累積に使うかを調べる。

    列 c の番地で読んだデータは列 c+1 に現れる（同期読み出し）。PE k が 16 ブロックぶんの累積に使う列は
    k+1〜k+4096 なので、その範囲で pe_ena=1 かつ sw_mux がそのポートを選んでいれば「使う」と数える。
    """
    names = [CU + "out_sw_read_addr1", CU + "out_sw_read_addr2", CU + "out_rb_read_addr", CU + "out_sw_mux",
             CU + "out_pe_ena"]
    rows = trace(bench.sim.pre_edge_waveform(), names)
    cols = range(0, min(done, max(rows) - 1) - me + 1)
    out: dict = {"rb_read_addr_max": max(rows[me + c + 1][CU + "out_rb_read_addr"] for c in cols)}
    for port, mux_value in ((1, 1), (2, 0)):
        key = CU + f"out_sw_read_addr{port}"
        over = [c for c in cols if rows[me + c + 1][key] >= SW_N * SW_N]
        used = []
        for c in over:
            nxt = rows.get(me + c + 2)
            if nxt is None:
                continue
            ena, mux = nxt[CU + "out_pe_ena"], nxt[CU + "out_sw_mux"]
            pes = [k for k in range(PE) if (ena >> k) & 1 and ((mux >> k) & 1) == mux_value and k + 1 <= c + 1 <= k + 4096]
            if pes:
                used.append({"col": c, "addr": rows[me + c + 1][key], "pes": pes})
        out[f"sw_port{port}"] = {"min": min(rows[me + c + 1][key] for c in cols),
                                 "max": max(rows[me + c + 1][key] for c in cols),
                                 "over_depth_cols": len(over), "first_over_cols": over[:5],
                                 "used_by_pe_count": len(used), "used_by_pe_first": used[:5]}
    return out


def tagged_mapping(source: str) -> dict:
    """タグ付きデータで、各 PE・各ブロックの画素の組を復元する。"""
    rb = list(range(256))
    runs = {}
    for part, sw in (("low", [i & 0xFF for i in range(SW_N * SW_N)]), ("high", [i >> 8 for i in range(SW_N * SW_N)])):
        bench = Bench(source)
        load_memories(bench, rb, sw)
        result = run_until_done(bench)
        names = [f"Datapath.PE{k}.{s}" for k in range(PE)
                 for s in ("in_pe_ena", "pe_counter", "registered_rb_data", "registered_sw_data", "in_sw_mux")]
        rows = trace(bench.sim.pre_edge_waveform(), names)
        runs[part] = (rows, result)
    rows_low, result = runs["low"]
    rows_high, _ = runs["high"]
    start = result["me_enable_tick"]
    end = result["done_tick"]
    shifts: list[list[list[int] | None]] = [[None] * SHIFTS for _ in range(PE)]
    problems = []
    samples = []
    for k in range(PE):
        p = f"Datapath.PE{k}."
        block = -1
        pairs: list[tuple[int, int]] = []

        def close(block: int, pairs: list[tuple[int, int]]) -> None:
            if not 0 <= block < SHIFTS:
                return
            deltas = set()
            rb_seen = set()
            for rb_addr, sw_addr in pairs:
                r, c = divmod(rb_addr, 16)
                row, col = divmod(sw_addr, SW_N)
                deltas.add((row - r, col - c))
                rb_seen.add(rb_addr)
            if len(deltas) == 1 and len(pairs) == 256 and len(rb_seen) == 256:
                shifts[k][block] = list(next(iter(deltas)))
            else:
                problems.append({"pe": k, "block": block, "pairs": len(pairs), "deltas": sorted(deltas)[:5]})

        for cycle in range(start + 1, end + 1):
            low, high = rows_low[cycle], rows_high[cycle]
            if not low[p + "in_pe_ena"]:
                continue
            if low[p + "pe_counter"] == 0:
                close(block, pairs)
                block += 1
                pairs = []
            sw_addr = low[p + "registered_sw_data"] | (high[p + "registered_sw_data"] << 8)
            pairs.append((low[p + "registered_rb_data"], sw_addr))
            e = cycle - start - 1
            if k in (0, 1, 2, 15) and (e <= 20 or 268 <= e <= 275):
                r, c = divmod(low[p + "registered_rb_data"], 16)
                row, col = divmod(sw_addr, SW_N)
                samples.append({"e": e, "pe": k, "pe_counter": low[p + "pe_counter"],
                                "port": 1 if low[p + "in_sw_mux"] else 2, "rb": [r, c], "sw": [row, col]})
        close(block, pairs)
    expected = [[[k, b] for b in range(SHIFTS)] for k in range(PE)]
    return {"shift_of_pe_block": shifts, "hypothesis_pe_k_block_b_is_dy_k_dx_b": shifts == expected,
            "problems": problems[:10], "samples": samples}


def pause_analysis(bench: Bench, me: int) -> dict:
    """me_enable を下げた区間の前後で、止まるレジスタと動き続けるレジスタを周期ごとに並べる。

    列 col はタイミングチャートの列番号と同じ（周期 p = me + col。値は pre_edge_waveform の cycle p+1）。
    """
    names = {"me_enable": "me_enable", "cu_counter": CU + "cu_counter", "pe_ena": CU + "out_pe_ena",
             "rb_read_addr": CU + "out_rb_read_addr", "sw_read_addr1": CU + "out_sw_read_addr1",
             "sw_read_addr2": CU + "out_sw_read_addr2", "sw_mux": CU + "out_sw_mux",
             "PE0.pe_counter": "Datapath.PE0.pe_counter", "PE15.pe_counter": "Datapath.PE15.pe_counter"}
    rows = trace(bench.sim.pre_edge_waveform(), list(names.values()))
    lo, hi = me + PAUSE_AT_E - 4, me + PAUSE_AT_E + PAUSE_TICKS + 6
    table = [{"col": p - me, **{key: rows[p + 1][full] for key, full in names.items()}} for p in range(lo, hi + 1)]
    paused = [row for row in table if not row["me_enable"]]

    def offset(row: dict) -> int:
        return (row["PE0.pe_counter"] - row["cu_counter"]) % 256

    return {"pause_cols": [paused[0]["col"], paused[-1]["col"]] if paused else None,
            "pe0_minus_cu_mod256_before": offset(table[0]), "pe0_minus_cu_mod256_after": offset(table[-1]),
            "cu_counter_values_in_pause": sorted({row["cu_counter"] for row in paused}),
            "pe_ena_values_in_pause": sorted({row["pe_ena"] for row in paused}),
            "sw_read_addr2_distinct_in_pause": len({row["sw_read_addr2"] for row in paused}),
            "sw_read_addr1_distinct_in_pause": len({row["sw_read_addr1"] for row in paused}),
            "rb_read_addr_distinct_in_pause": len({row["rb_read_addr"] for row in paused}),
            "table": table}


def constraint_checks(source: str, data_a: dict, data_b: dict) -> tuple[list[dict], Bench, int]:
    """使い方の制約を確かめる。一時停止したベンチ（波形の書き出し用）と、その me_enable 開始周期も返す。"""
    exp_a = best(sad_table(data_a["rb"], data_a["sw"]))["min_sad"]
    exp_b = best(sad_table(data_b["rb"], data_b["sw"]))["min_sad"]
    out = []

    pause_bench = Bench(source)
    load_memories(pause_bench, data_a["rb"], data_a["sw"])
    pause_me = pause_bench.cycle
    pause_bench.set(me_enable=1)
    pause_bench.tick(PAUSE_AT_E)
    pause_bench.set(me_enable=0)
    pause_bench.tick(PAUSE_TICKS)
    result = run_until_done(pause_bench)
    out.append({"check": f"pause_me_enable_{PAUSE_TICKS}_cycles_at_e{PAUSE_AT_E}", "expected": exp_a, **result,
                "match": result.get("out_min_SAD") == exp_a, "first_me_enable_tick": pause_me,
                "analysis": pause_analysis(pause_bench, pause_me),
                "address_range": address_range(pause_bench, pause_me, result["done_tick"])})

    bench = Bench(source)
    load_memories(bench, data_a["rb"], data_a["sw"])
    first = run_until_done(bench)
    bench.set(in_sw_write_en=1, in_rb_write_en=1)
    for addr in range(961):
        bench.set(in_sw_write_addr=addr, in_sw_write_data=data_b["sw"][addr])
        if addr < 256:
            bench.set(in_rb_write_addr=addr, in_rb_write_data=data_b["rb"][addr])
        elif addr == 256:
            bench.set(in_rb_write_en=0, in_rb_write_addr=0)
        bench.tick()
    bench.set(in_sw_write_en=0)
    bench.tick(2)
    second = run_until_done(bench)
    out.append({"check": "rerun_without_reset", "expected_first": exp_a, "expected_second": exp_b,
                "first": first, "second": second, "second_match": second.get("out_min_SAD") == exp_b})

    bench = Bench(source)
    load_memories(bench, data_a["rb"], data_a["sw"])
    first = run_until_done(bench)
    load_memories(bench, data_b["rb"], data_b["sw"])
    second = run_until_done(bench)
    out.append({"check": "rerun_with_reset", "expected_first": exp_a, "expected_second": exp_b,
                "first": first, "second": second,
                "match": first.get("out_min_SAD") == exp_a and second.get("out_min_SAD") == exp_b})
    return out, pause_bench, pause_me


def window_specs(me: int, done: int) -> list[dict]:
    """WaveJSON に書き出す区間。me は me_enable を上げた周期、done は out_DONE が 1 になった周期。"""
    cu = "ControlUnit."
    pe = "Datapath.PE"
    mt = "Datapath.MinTrackerComp."
    return [
        {"name": "w1_reset_and_load", "start": 0, "end": 7, "origin": 0,
         "title": "リセットと 2 つのメモリへの同時書き込み（開始部分）",
         "signals": ["in_rst", "in_sw_write_en", "in_sw_write_addr", "in_sw_write_data",
                     "in_rb_write_en", "in_rb_write_addr", "in_rb_write_data"]},
        {"name": "w2_load_end_to_start", "start": me - 5, "end": me + 4, "origin": 0,
         "title": "書き込み終了から me_enable 開始まで",
         "signals": ["in_sw_write_en", "in_sw_write_addr", "in_rb_write_en", "me_enable",
                     ("cu_counter", cu + "cu_counter"), ("pe_ena", cu + "out_pe_ena"),
                     ("rb_read_addr", cu + "out_rb_read_addr"), ("sw_read_addr1", cu + "out_sw_read_addr1")]},
        {"name": "w3_systolic_start", "start": me, "end": me + 19, "origin": me,
         "title": "PE の順次起動と参照ブロック画素の受け渡し（cu_counter 0〜19）",
         "signals": [("cu_counter", cu + "cu_counter"), ("pe_ena", cu + "out_pe_ena"),
                     ("rb_read_addr", cu + "out_rb_read_addr"), ("rb_read_data", "out_rb_read_data"),
                     ("PE0.rb_in", pe + "0.in_rb_data"), ("PE1.rb_in", pe + "1.in_rb_data"),
                     ("PE2.rb_in", pe + "2.in_rb_data"),
                     ("PE0.pe_counter", pe + "0.pe_counter"), ("PE1.pe_counter", pe + "1.pe_counter"),
                     ("sw_read_addr1", cu + "out_sw_read_addr1"), ("sw_read_data1", "out_sw_read_data1")]},
        {"name": "w4_column_boundary", "start": me + 12, "end": me + 35, "origin": me,
         "title": "列の切り替えと 2 つの読み出しポート（cu_counter 12〜35）",
         "signals": [("cu_counter", cu + "cu_counter"), ("rb_row_index", cu + "rb_row_index"),
                     ("rb_read_addr", cu + "out_rb_read_addr"), ("port2_triggered", cu + "port2_triggered"),
                     ("sw_read_addr1", cu + "out_sw_read_addr1"), ("sw_read_addr2", cu + "out_sw_read_addr2"),
                     ("PE1.sw_mux", pe + "1.in_sw_mux"), ("PE2.sw_mux", pe + "2.in_sw_mux"),
                     ("PE8.sw_mux", pe + "8.in_sw_mux"), ("PE15.sw_mux", pe + "15.in_sw_mux")]},
        {"name": "w5_block_boundary", "start": me + 250, "end": me + 275, "origin": me,
         "title": "ブロック境界（横ずれの切り替え）と SAD 確定（cu_counter 250〜275）",
         "signals": [("cu_counter", cu + "cu_counter"), ("new_frame_control", cu + "new_frame_control"),
                     ("sw_read_addr1", cu + "out_sw_read_addr1"), ("PE0.pe_counter", pe + "0.pe_counter"),
                     ("PE0.SAD_valid", pe + "0.out_SAD_valid"), ("PE0.out_SAD", pe + "0.out_SAD"),
                     ("PE1.SAD_valid", pe + "1.out_SAD_valid"), ("PE14.SAD_valid", pe + "14.out_SAD_valid"),
                     ("PE15.SAD_valid", pe + "15.out_SAD_valid"),
                     ("inst_min_SAD", "Datapath.InstantMinComp.out_min_SAD"),
                     ("reg_min_SAD", mt + "reg_min_SAD"), ("SAD_valid_counter", mt + "SAD_valid_counter")]},
        {"name": "w6_done", "start": done - 8, "end": done + 3, "origin": me,
         "title": "16 回目の SAD 確定から out_DONE まで",
         "signals": ["me_enable", ("cu_counter", cu + "cu_counter"), ("PE15.SAD_valid", pe + "15.out_SAD_valid"),
                     ("inst_min_SAD", "Datapath.InstantMinComp.out_min_SAD"), ("reg_min_SAD", mt + "reg_min_SAD"),
                     ("SAD_valid_counter", mt + "SAD_valid_counter"), "out_DONE", "out_min_SAD"]},
    ]


def after_done_spec(me: int, valid_tick: int) -> dict:
    """out_DONE の後、me_enable=0 のまま PE15 が 17 回目の SAD_valid を出す区間。"""
    return {"name": "w7_after_done", "start": valid_tick - 5, "end": valid_tick + 4, "origin": me,
            "title": "out_DONE の後も PE は止まらない（me_enable=0 のまま 17 回目の SAD 確定）",
            "signals": ["me_enable", ("cu_counter", CU + "cu_counter"), ("pe_ena", CU + "out_pe_ena"),
                        ("PE0.pe_counter", "Datapath.PE0.pe_counter"), ("PE15.SAD_valid", "Datapath.PE15.out_SAD_valid"),
                        ("inst_min_SAD", "Datapath.InstantMinComp.out_min_SAD"), ("reg_min_SAD", MT + "reg_min_SAD"),
                        ("SAD_valid_counter", MT + "SAD_valid_counter"), "out_DONE", "out_min_SAD"]}


def pause_spec(me: int) -> dict:
    """random_seed1 で me_enable を 5 周期下げた区間（一時停止の制約の説明用）。"""
    return {"name": "w8_pause", "start": me + PAUSE_AT_E - 4, "end": me + PAUSE_AT_E + PAUSE_TICKS + 6, "origin": me,
            "title": "me_enable の一時停止：制御側は止まり、PE 側は進み続ける（random_seed1）",
            "signals": ["me_enable", ("cu_counter", CU + "cu_counter"), ("pe_ena", CU + "out_pe_ena"),
                        ("sw_mux", CU + "out_sw_mux"), ("rb_read_addr", CU + "out_rb_read_addr"),
                        ("sw_read_addr1", CU + "out_sw_read_addr1"), ("sw_read_addr2", CU + "out_sw_read_addr2"),
                        ("PE0.pe_counter", "Datapath.PE0.pe_counter"), ("PE15.pe_counter", "Datapath.PE15.pe_counter")]}


FOOT = "列の番号 = me_enable を上げてからのエッジ数（me_enable=1 が続く間は cu_counter と同じ値）。バスは 16 進"


def export_windows(bench: Bench, specs: list[dict], out_dir, svg_dir=None) -> list[dict]:
    out_dir.mkdir(parents=True, exist_ok=True)
    if svg_dir is not None:
        svg_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for spec in specs:
        wave = bench.sim.export_wavejson(spec["signals"], start=spec["start"], end=spec["end"], title=spec["title"])
        if spec["origin"]:
            wave["head"]["tick"] = spec["start"] - spec["origin"]
            wave["foot"]["text"] = FOOT
        path = out_dir / f"{spec['name']}.json"
        path.write_text(json.dumps(wave, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        item = {"name": spec["name"], "periods": [spec["start"], spec["end"]], "lanes": len(wave["signal"])}
        if svg_dir is not None:
            (svg_dir / f"{spec['name']}.svg").write_text(wavejson_to_svg(wave), encoding="utf-8")
        written.append(item)
    return written


def compare_with_round1(wave_dir) -> list[dict]:
    """R1（シム済み RTL）で書いた WaveJSON と、波形の中身（signal）が同じかを比べる。"""
    out = []
    for old in sorted((WORK / "wavejson_r1").glob("*.json")):
        new = wave_dir / old.name
        if not new.exists():
            out.append({"name": old.stem, "result": "missing_in_round3"})
            continue
        a = json.loads(old.read_text(encoding="utf-8"))
        b = json.loads(new.read_text(encoding="utf-8"))
        out.append({"name": old.stem, "signal_equal": a["signal"] == b["signal"], "head_equal": a["head"] == b["head"],
                    "foot_changed": a.get("foot") != b.get("foot")})
    return out


def main() -> None:
    round_no = int(sys.argv[1])
    source = read_design(design_paths(round_no))
    out_dir = RESULTS / f"round{round_no}"
    repo = load_repo_testcase(ME_DIR / "testbench" / "testcase")
    cases = [("repo_testcase", {"rb": repo["rb"], "sw": repo["sw"]})]
    cases += [(f"random_seed{seed}", random_case(seed)) for seed in (1, 2, 3)]
    cases += [(f"planted_dy{dy}_dx{dx}", planted_case(100 + dy * 16 + dx, dy, dx, 2))
              for dy, dx in ((0, 0), (15, 15), (0, 15), (15, 0), (9, 4))]
    cases += [("constant_rb0_sw255", constant_case(0, 255)), ("constant_all5", constant_case(5, 5))]

    record: dict = {"round": round_no, "repo_testcase": {"hw_sw_files_agree": repo["hw_sw_files_agree"],
                                                         "min_SAD_txt": repo["min_sad_txt"]}, "cases": []}
    wave_dir = HERE / "wavejson" if round_no == 3 else WORK / f"wavejson_r{round_no}"
    svg_dir = HERE / "timing" if round_no == 3 else WORK / f"timing_r{round_no}"
    started = time.perf_counter()
    for name, data in cases:
        case, bench = run_case(source, name, data, hold=(name == "repo_testcase"))
        record["cases"].append(case)
        print(f"{name}: match={case['match']} pe_table={case.get('pe_table_matches_reference')} "
              f"out={case.get('out_min_SAD')} exp={case['expected']['min_sad']} cycles={case['process_cycles']} "
              f"{case['seconds']}s", flush=True)
        if name == "repo_testcase":
            print(f"   address_range: {json.dumps(case['address_range'])}")
            print(f"   hold: {json.dumps(case['hold'])}")
            me, done = case["me_enable_tick"], case["done_tick"]
            record["repo_testcase"]["matches_min_SAD_txt"] = case.get("out_min_SAD") == repo["min_sad_txt"]
            record["waveform_sha256_canonical"] = canonical_waveform_sha256(bench)
            specs = window_specs(me, done)
            after = case["hold"]["pe15_valid_after_done"]
            if after:
                specs.append(after_done_spec(me, after[0]["tick"]))
            record["wavejson"] = export_windows(bench, specs, wave_dir, svg_dir)
            scenario = bench.scenario(
                "元リポジトリの testcase を ME_tb.v と同じ手順で流す（リセット → メモリ書き込み → me_enable → "
                f"out_DONE → me_enable を下げて {HOLD_TICKS} 周期保持）",
                {"out_DONE": 1, "out_min_SAD": bench.get("out_min_SAD")})
            write_json(HERE / "scenarios" / "me_repo_testcase.json", scenario)
    record["tagged_mapping"] = tagged_mapping(source)
    print(f"mapping hypothesis: {record['tagged_mapping']['hypothesis_pe_k_block_b_is_dy_k_dx_b']} "
          f"problems={record['tagged_mapping']['problems'][:2]}", flush=True)
    record["constraints"], pause_bench, pause_me = constraint_checks(source, cases[1][1], cases[2][1])
    record["wavejson"] += export_windows(pause_bench, [pause_spec(pause_me)], wave_dir, svg_dir)
    if round_no != 1:
        record["wavejson_vs_round1"] = compare_with_round1(wave_dir)
        print(f"vs round1: {record['wavejson_vs_round1']}")
    for item in record["constraints"]:
        summary = {k: v for k, v in item.items() if k not in ("check", "analysis", "address_range")}
        print(f"{item['check']}: {json.dumps(summary, ensure_ascii=False)[:300]}")
        if "analysis" in item:
            print(f"   analysis: {json.dumps({k: v for k, v in item['analysis'].items() if k != 'table'})}")
            print(f"   address_range: {json.dumps(item['address_range'])}")
    record["total_seconds"] = round(time.perf_counter() - started, 1)
    write_json(out_dir / "tb_results.json", record)
    print(f"total {record['total_seconds']}s")


if __name__ == "__main__":
    main()
