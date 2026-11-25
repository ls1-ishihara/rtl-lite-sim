"""サイクル波形から仕様生成用のイベント中間表現を抽出する。"""
from __future__ import annotations


def _snapshots(waveform: list[dict]) -> list[tuple[int, dict[str, int]]]:
    current: dict[str, int] = {}
    result: list[tuple[int, dict[str, int]]] = []
    for entry in waveform:
        current.update(entry["changes"])
        result.append((entry["cycle"], dict(current)))
    return result


def _signal_values(waveform: list[dict], signal: str) -> list[tuple[int, int]]:
    return [(cycle, snapshot.get(signal, 0)) for cycle, snapshot in _snapshots(waveform)]


def extract_pulses(waveform: list[dict], signal: str) -> list[dict]:
    """0->1を開始、1->0を終了とするHighパルスを抽出する。"""
    values = _signal_values(waveform, signal)
    pulses: list[dict] = []
    start: int | None = None
    for cycle, value in values:
        if value and start is None:
            start = cycle
        elif not value and start is not None:
            pulses.append({"signal": signal, "start": start, "end": cycle - 1, "width": cycle - start})
            start = None
    if start is not None and values:
        end = values[-1][0]
        pulses.append({"signal": signal, "start": start, "end": end, "width": end - start + 1, "open_ended": True})
    return pulses


def extract_windows(waveform: list[dict], signal: str) -> list[dict]:
    """信号がHighである連続区間を抽出する。pulseと同じ値だがwindowという意味名で返す。"""
    return extract_pulses(waveform, signal)


def extract_transactions(waveform: list[dict], valid: str, ready: str) -> list[dict]:
    """valid && readyが成立したサイクルをトランザクションとして抽出する。"""
    transactions: list[dict] = []
    for cycle, snapshot in _snapshots(waveform):
        if snapshot.get(valid, 0) and snapshot.get(ready, 0):
            transaction = {
                "cycle": cycle,
                "valid": valid,
                "ready": ready,
                "signals": {
                    name: value
                    for name, value in snapshot.items()
                    if name not in {valid, ready}
                },
            }
            if snapshot.get("mem_instr"):
                transaction["type"] = "ifetch"
            elif snapshot.get("mem_wstrb", 0):
                transaction["type"] = "store"
            else:
                transaction["type"] = "read"
            transactions.append(transaction)
    return transactions


def extract_latency(
    waveform: list[dict],
    input_valid: str,
    output_valid: str,
) -> list[dict]:
    """入力validと出力validの立ち上がりを順に対応付け、サイクルレイテンシを返す。"""
    inputs = [cycle for cycle, value in _signal_values(waveform, input_valid) if value]
    outputs = [cycle for cycle, value in _signal_values(waveform, output_valid) if value]
    result: list[dict] = []
    output_index = 0
    for input_cycle in inputs:
        while output_index < len(outputs) and outputs[output_index] < input_cycle:
            output_index += 1
        if output_index < len(outputs):
            output_cycle = outputs[output_index]
            result.append({"input_cycle": input_cycle, "output_cycle": output_cycle, "latency": output_cycle - input_cycle})
            output_index += 1
    return result


def extract_waveform_events(
    waveform: list[dict],
    *,
    pulse_signals: list[str] | None = None,
    transaction_pair: tuple[str, str] | None = None,
    latency_pair: tuple[str, str] | None = None,
) -> dict:
    """指定された信号から仕様生成用イベントをまとめて抽出する。"""
    result = {
        "pulses": {
            signal: extract_pulses(waveform, signal)
            for signal in (pulse_signals or [])
        },
        "windows": {},
        "transactions": [],
        "latencies": [],
    }
    if transaction_pair:
        result["transactions"] = extract_transactions(waveform, *transaction_pair)
    if latency_pair:
        result["latencies"] = extract_latency(waveform, *latency_pair)
    return result


def extract_events_for_classification(
    classification, waveform: list[dict], pre_edge_waveform: list[dict] | None = None
) -> dict:
    """ClassificationResultの推奨方針に従って、利用可能なイベントを抽出する。

    CPUのvalid/ready転送はエッジ直前の値が必要なため、`pre_edge_waveform`
    （`Simulator.pre_edge_waveform()`/`RunResult.pre_edge_waveform`）を渡すと正しく数えられる。
    省略時はエッジ後の波形を使い、結果に`transaction_sampling: "post_edge"`と取りこぼし警告を付ける。
    """
    features = classification.features
    names = {name.lower() for name in features.get("port_names", [])}
    if classification.primary_type == "cpu" and {"mem_valid", "mem_ready"} <= names:
        events = extract_waveform_events(
            pre_edge_waveform if pre_edge_waveform is not None else waveform,
            transaction_pair=("mem_valid", "mem_ready"),
        )
        events["pulses"] = {
            name: extract_pulses(waveform, name) for name in ("resetn", "trap") if name in names
        }
        if pre_edge_waveform is not None:
            events["transaction_sampling"] = "pre_edge"
        else:
            events["transaction_sampling"] = "post_edge"
            events["warnings"] = [
                "post-edge samples can miss accepted valid/ready transfers; pass pre_edge_waveform"
            ]
        return events
    if classification.primary_type in {"control", "timing"}:
        candidates = [name for name in features.get("port_names", []) if name.lower() in {"start", "done", "busy", "enable", "hsync", "vsync"}]
        return extract_waveform_events(waveform, pulse_signals=candidates)
    if classification.primary_type == "datapath":
        input_valid = next((name for name in features.get("port_names", []) if name.lower() in {"in_valid", "input_valid", "valid"}), None)
        output_valid = next((name for name in features.get("port_names", []) if name.lower() in {"out_valid", "output_valid"}), None)
        if input_valid and output_valid:
            return extract_waveform_events(waveform, latency_pair=(input_valid, output_valid))
    return extract_waveform_events(waveform)
