"""rtl_lite_sim フェーズ5: 刺激シナリオ(JSON)のスキーマ定義とパーサー。

シナリオはステップ列方式（set/tick/expect/expect_all/table）で刺激とチェックを表現する。
詳細な仕様は docs/design.md の「フェーズ5で確定した刺激シナリオスキーマ」を参照。
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .literals import resolve_value


class ScenarioError(Exception):
    """シナリオJSONの構造が不正な場合に送出する。"""


@dataclass
class SetStep:
    values: dict[str, int]


@dataclass
class TickStep:
    count: int


@dataclass
class ExpectItem:
    signal: str
    value: int
    message: str | None = None


@dataclass
class ExpectStep:
    item: ExpectItem


@dataclass
class ExpectAllStep:
    items: list[ExpectItem]


@dataclass
class TableStep:
    columns: list[str]
    rows: list[list[int]]


@dataclass
class MemoryModelStep:
    cycles: int
    words: dict[int, int]
    max_bytes: int = 1024


Step = SetStep | TickStep | ExpectStep | ExpectAllStep | TableStep | MemoryModelStep


@dataclass
class Scenario:
    top: str | None
    description: str | None
    steps: list[Step] = field(default_factory=list)


def _parse_expect_item(data: dict, where: str) -> ExpectItem:
    if "signal" not in data or "value" not in data:
        raise ScenarioError(f"{where}には'signal'と'value'が必要です: {data!r}")
    return ExpectItem(
        signal=data["signal"],
        value=resolve_value(data["value"]),
        message=data.get("message"),
    )


def _parse_step(raw: dict, index: int) -> Step:
    if not isinstance(raw, dict) or len(raw) != 1:
        raise ScenarioError(
            f"steps[{index}]はちょうど1つのキー(set/tick/expect/expect_all/table)を持つ必要があります: {raw!r}"
        )
    (kind, body), = raw.items()
    if kind == "set":
        if not isinstance(body, dict) or not body:
            raise ScenarioError(f"steps[{index}].setは空でない辞書である必要があります")
        return SetStep(values={name: resolve_value(v) for name, v in body.items()})
    if kind == "tick":
        count = int(body) if body is not None else 1
        if count < 1:
            raise ScenarioError(f"steps[{index}].tickは1以上である必要があります: {body!r}")
        return TickStep(count=count)
    if kind == "expect":
        return ExpectStep(item=_parse_expect_item(body, f"steps[{index}].expect"))
    if kind == "expect_all":
        if not isinstance(body, list) or not body:
            raise ScenarioError(f"steps[{index}].expect_allは空でないリストである必要があります")
        items = [_parse_expect_item(item, f"steps[{index}].expect_all[{i}]") for i, item in enumerate(body)]
        return ExpectAllStep(items=items)
    if kind == "table":
        if "columns" not in body or "rows" not in body:
            raise ScenarioError(f"steps[{index}].tableには'columns'と'rows'が必要です")
        columns = list(body["columns"])
        rows = []
        for row_index, row in enumerate(body["rows"]):
            if len(row) != len(columns):
                raise ScenarioError(
                    f"steps[{index}].table.rows[{row_index}]の列数が'columns'と一致しません"
                )
            rows.append([resolve_value(v) for v in row])
        return TableStep(columns=columns, rows=rows)
    if kind == "memory_model":
        cycles = int(body.get("cycles", 1))
        if cycles < 1:
            raise ScenarioError(f"steps[{index}].memory_model.cyclesは1以上である必要があります")
        raw_words = body.get("words", {})
        words = {int(address): resolve_value(value) for address, value in raw_words.items()}
        max_bytes = int(body.get("max_bytes", 1024))
        return MemoryModelStep(cycles=cycles, words=words, max_bytes=max_bytes)
    raise ScenarioError(f"steps[{index}]: 未知のステップ種別です: '{kind}'")


def parse_scenario(data: dict) -> Scenario:
    """シナリオJSON(dict化済み)を検証し、Scenarioデータクラスへ変換する。"""
    if not isinstance(data, dict):
        raise ScenarioError("シナリオのトップレベルはオブジェクトである必要があります")
    if "steps" not in data or not isinstance(data["steps"], list) or not data["steps"]:
        raise ScenarioError("シナリオには空でない'steps'配列が必要です")
    steps = [_parse_step(raw, i) for i, raw in enumerate(data["steps"])]
    return Scenario(top=data.get("top"), description=data.get("description"), steps=steps)
