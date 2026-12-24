"""WaveJSON（WaveDrom のタイミングチャート記述）を、JavaScript を使わずに静的な SVG として描く。

Simulator.export_wavejson() の出力を、WaveDrom を実行できない環境（Markdown のプレビュー、画像だけを
扱う文書など）でも見られるようにするためのもの。WaveDrom の見た目を完全には再現しない。
扱うのは次の部分集合で、それ以外の記述は ValueError にする（黙って違う図を出さない）。

- signal: {"name", "wave", "data"} のレーンと、空の {}（区切りの空行）。グループ（入れ子の配列）は扱わない
- wave の文字: p n P N（クロック）、0 1 h l（論理値）、= 2〜9（データ。data のラベルを順に表示）、
  x（不定）、z（ハイインピーダンス）、.（直前の状態を継続）、|（継続し、省略記号を描く）
- data: 文字列の配列、または空白区切りの文字列
- head / foot: text（文字列）、tick（周期の境界に付ける番号の開始値）、every（番号の間隔）
- config: hscale（1 以上の整数。周期の横幅の倍率）

周期 i は x = 左端 + i × 40 × hscale から始まる。周期の境界 i（0..周期数）に番号 tick + i を付け、
every があれば番号が every の倍数の境界だけに付ける（WaveDrom 3.8.0 と同じ）。点線は全境界に引く。
"""
from __future__ import annotations

import unicodedata
from xml.sax.saxutils import escape

PERIOD = 40
LANE = 30
WAVE_TOP = 5
WAVE_BOTTOM = 25
SLOPE = 3
FONT = "Helvetica, Arial, 'Noto Sans CJK JP', 'Yu Gothic', Meiryo, sans-serif"
FONT_SIZE = 12
DATA_FONT_SIZE = 11
DATA_FILL = {
    "=": "#ffffff", "2": "#ffffff", "3": "#ffffb4", "4": "#ffe0b9", "5": "#b9e0ff",
    "6": "#ccfdfe", "7": "#cdfdc5", "8": "#f0c1fb", "9": "#f5c2c0",
}
_LEVEL = {"0": "low", "l": "low", "1": "high", "h": "high"}
_CLOCK = set("pnPN")
_LANE_KEYS = {"name", "wave", "data"}
_TOP_KEYS = {"signal", "head", "foot", "config"}
_TEXT_KEYS = {"text", "tick", "every"}


def _num(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else f"{value:.1f}"


def _text_width(text: str, size: float) -> float:
    return sum(size * (1.0 if unicodedata.east_asian_width(ch) in "WF" else 0.6) for ch in text)


def _check_text_block(block, where: str) -> dict:
    if block is None:
        return {}
    if not isinstance(block, dict):
        raise ValueError(f"{where} は辞書で指定してください")
    unknown = sorted(set(block) - _TEXT_KEYS)
    if unknown:
        raise ValueError(f"{where} の {', '.join(unknown)} は未対応です（対応: text, tick, every）")
    if "text" in block and not isinstance(block["text"], str):
        raise ValueError(f"{where}.text は文字列のみ対応します（JsonML などの装飾付き文字列は未対応）")
    for key in ("tick", "every"):
        if key in block and (not isinstance(block[key], int) or isinstance(block[key], bool)):
            raise ValueError(f"{where}.{key} は整数で指定してください")
    if block.get("every", 1) < 1:
        raise ValueError(f"{where}.every は 1 以上にしてください")
    return block


def _tick_values(block: dict, periods: int) -> list[tuple[int, int]]:
    """周期の境界 index（0..periods）と表示する番号の組。WaveDrom と同じく番号が every の倍数の境界だけ表示する。"""
    if "tick" not in block:
        return []
    every = block.get("every", 1)
    return [(index, block["tick"] + index) for index in range(periods + 1) if (block["tick"] + index) % every == 0]


def _parse_runs(wave: str, lane_name: str) -> list[dict]:
    """wave 文字列を、同じ状態が続く区間（run）の並びにする。"""
    runs: list[dict] = []
    for index, ch in enumerate(wave):
        if ch in ".|":
            if not runs:
                raise ValueError(f"レーン {lane_name!r} の wave が {ch!r} で始まっています")
            runs[-1]["length"] += 1
            if ch == "|":
                runs[-1]["gaps"].append(index)
            continue
        if ch in _LEVEL:
            kind = "level"
        elif ch in _CLOCK:
            kind = "clock"
        elif ch in DATA_FILL:
            kind = "data"
        elif ch == "x":
            kind = "x"
        elif ch == "z":
            kind = "z"
        else:
            raise ValueError(f"レーン {lane_name!r} の wave の文字 {ch!r} は未対応です")
        previous = runs[-1] if runs else None
        if previous and kind in ("level", "clock", "x", "z") and previous["char"] == ch:
            previous["length"] += 1
            continue
        runs.append({"kind": kind, "char": ch, "start": index, "length": 1, "gaps": []})
    return runs


class _Canvas:
    def __init__(self) -> None:
        self.items: list[str] = []

    def polyline(self, points, stroke: str = "#000", width: float = 1) -> None:
        coords = " ".join(f"{_num(x)},{_num(y)}" for x, y in points)
        self.items.append(f'<polyline points="{coords}" fill="none" stroke="{stroke}" stroke-width="{_num(width)}"/>')

    def polygon(self, points, fill: str, stroke: str = "#000") -> None:
        coords = " ".join(f"{_num(x)},{_num(y)}" for x, y in points)
        self.items.append(f'<polygon points="{coords}" fill="{fill}" stroke="{stroke}" stroke-width="1"/>')

    def line(self, x1, y1, x2, y2, stroke: str, extra: str = "") -> None:
        self.items.append(
            f'<line x1="{_num(x1)}" y1="{_num(y1)}" x2="{_num(x2)}" y2="{_num(y2)}" stroke="{stroke}"{extra}/>'
        )

    def text(self, x, y, value: str, *, anchor: str = "start", size: int = FONT_SIZE, extra: str = "") -> None:
        self.items.append(
            f'<text x="{_num(x)}" y="{_num(y)}" text-anchor="{anchor}" font-size="{size}"{extra}>{escape(value)}</text>'
        )


def _draw_lane(canvas: _Canvas, lane: dict, x0: float, y: float, pw: float) -> None:
    name = lane.get("name", "")
    wave = lane.get("wave", "")
    data = lane.get("data", [])
    if isinstance(data, str):
        data = data.split()
    labels = iter(str(item) for item in data)
    top, bottom, mid = y + WAVE_TOP, y + WAVE_BOTTOM, y + (WAVE_TOP + WAVE_BOTTOM) / 2
    runs = _parse_runs(wave, name)
    exit_y = None
    for number, run in enumerate(runs):
        xs = x0 + run["start"] * pw
        xe = xs + run["length"] * pw
        has_next = number + 1 < len(runs)
        if run["kind"] == "level":
            level = top if _LEVEL[run["char"]] == "high" else bottom
            slope = SLOPE if run["char"] in "01" else 0
            points = [(xs, level), (xe, level)] if exit_y is None else [(xs, exit_y), (xs + slope, level), (xe, level)]
            canvas.polyline(points)
            exit_y = level
        elif run["kind"] == "clock":
            positive = run["char"] in "pP"
            first, second = (top, bottom) if positive else (bottom, top)
            points = [] if exit_y is None else [(xs, exit_y)]
            for k in range(run["length"]):
                left = xs + k * pw
                points += [(left, second), (left, first), (left + pw / 2, first), (left + pw / 2, second)]
            points.append((xe, second))
            canvas.polyline(points)
            if run["char"] in "PN":
                tip, base = (top + 4, mid + 2) if run["char"] == "P" else (bottom - 4, mid - 2)
                for k in range(run["length"]):
                    left = xs + k * pw
                    canvas.polygon([(left - 3, base), (left + 3, base), (left, tip)], fill="#000")
            exit_y = second
        elif run["kind"] == "z":
            points = [(xs, mid), (xe, mid)] if exit_y is None else [(xs, exit_y), (xs + SLOPE, mid), (xe, mid)]
            canvas.polyline(points)
            exit_y = mid
        else:
            entry = mid if exit_y is None else exit_y
            left = [(xs, top), (xs, bottom)] if exit_y is None else [(xs + SLOPE, top), (xs + SLOPE, bottom)]
            right = [(xe - SLOPE, top), (xe, mid), (xe - SLOPE, bottom)] if has_next else [(xe, top), (xe, bottom)]
            points = ([] if exit_y is None else [(xs, entry)]) + [left[0]] + right + [left[1]]
            fill = "url(#wavejson-x)" if run["kind"] == "x" else DATA_FILL[run["char"]]
            canvas.polygon(points, fill=fill)
            if run["kind"] == "data":
                label = next(labels, "")
                if label:
                    room = (xe - xs) - 2 * SLOPE - 4
                    extra = ""
                    if _text_width(label, DATA_FONT_SIZE) > room > 0:
                        extra = f' textLength="{_num(room)}" lengthAdjust="spacingAndGlyphs"'
                    canvas.text((xs + xe) / 2, mid + 4, label, anchor="middle", size=DATA_FONT_SIZE, extra=extra)
            exit_y = mid
        for gap in run["gaps"]:
            cx = x0 + gap * pw + pw / 2
            canvas.polygon([(cx - 5, bottom + 3), (cx - 1, top - 3), (cx + 3, top - 3), (cx - 1, bottom + 3)],
                           fill="#fff", stroke="#fff")
            canvas.line(cx - 5, bottom + 3, cx - 1, top - 3, "#000")
            canvas.line(cx - 1, bottom + 3, cx + 3, top - 3, "#000")


def wavejson_to_svg(spec: dict) -> str:
    """WaveJSON の dict を SVG 文字列にする。対応外の記述は ValueError。"""
    if not isinstance(spec, dict) or not isinstance(spec.get("signal"), list):
        raise ValueError("WaveJSON には signal（レーンの配列）が必要です")
    unknown = sorted(set(spec) - _TOP_KEYS)
    if unknown:
        raise ValueError(f"WaveJSON の {', '.join(unknown)} は未対応です（対応: signal, head, foot, config）")
    lanes = []
    for lane in spec["signal"]:
        if isinstance(lane, list):
            raise ValueError("signal のグループ（入れ子の配列）は未対応です")
        if not isinstance(lane, dict):
            raise ValueError(f"signal の要素は辞書で指定してください: {lane!r}")
        bad = sorted(set(lane) - _LANE_KEYS)
        if bad:
            raise ValueError(f"レーン {lane.get('name', '')!r} の {', '.join(bad)} は未対応です（対応: name, wave, data）")
        _parse_runs(lane.get("wave", ""), lane.get("name", ""))
        lanes.append(lane)
    head = _check_text_block(spec.get("head"), "head")
    foot = _check_text_block(spec.get("foot"), "foot")
    config = spec.get("config") or {}
    if set(config) - {"hscale"}:
        raise ValueError(f"config の {', '.join(sorted(set(config) - {'hscale'}))} は未対応です（対応: hscale）")
    hscale = config.get("hscale", 1)
    if not isinstance(hscale, int) or isinstance(hscale, bool) or hscale < 1:
        raise ValueError("config.hscale は 1 以上の整数で指定してください")

    pw = PERIOD * hscale
    periods = max((len(lane.get("wave", "")) for lane in lanes), default=0)
    names = [str(lane.get("name", "")) for lane in lanes]
    x0 = 10 + max((_text_width(name, FONT_SIZE) for name in names), default=0) + 12
    chart_width = periods * pw
    y = 8
    canvas = _Canvas()
    tick_margin = 0.0
    for block in (head, foot):
        for value in _tick_values(block, periods)[-1:]:
            tick_margin = max(tick_margin, _text_width(str(value[1]), DATA_FONT_SIZE) / 2 + 2)
    width = x0 + chart_width + max(10, tick_margin)
    # 見出しと脚注は波形部分の中央に置き、はみ出す分だけ中心をずらす・図を広げる
    half = max((_text_width(b["text"], FONT_SIZE + 1) / 2 for b in (head, foot) if b.get("text")), default=0)
    center = max(x0 + chart_width / 2, 10 + half)
    width = max(width, center + half + 10)

    def tick_row(block: dict, row_y: float) -> None:
        for index, value in _tick_values(block, periods):
            canvas.text(x0 + index * pw, row_y, str(value), anchor="middle", size=DATA_FONT_SIZE,
                        extra=' fill="#808080"')

    if head.get("text"):
        canvas.text(center, y + 13, head["text"], anchor="middle", size=FONT_SIZE + 1, extra=' font-weight="bold"')
        y += 22
    if "tick" in head:
        tick_row(head, y + 11)
        y += 16
    lanes_top = y
    for name, lane in zip(names, lanes):
        if lane:
            canvas.text(x0 - 8, y + (WAVE_TOP + WAVE_BOTTOM) / 2 + 4, name, anchor="end")
            _draw_lane(canvas, lane, x0, y, pw)
        y += LANE
    lanes_bottom = y
    if "tick" in foot:
        tick_row(foot, y + 11)
        y += 16
    if foot.get("text"):
        canvas.text(center, y + 13, foot["text"], anchor="middle", size=FONT_SIZE)
        y += 22
    height = y + 6

    grid = []
    if "tick" in head or "tick" in foot:
        for index in range(periods + 1):
            x = x0 + index * pw
            grid.append(
                f'<line x1="{_num(x)}" y1="{_num(lanes_top)}" x2="{_num(x)}" y2="{_num(lanes_bottom)}" '
                'stroke="#b0b0b0" stroke-width="0.5" stroke-dasharray="2,2"/>'
            )
    w, h = _num(width), _num(height)
    return "\n".join(
        [
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" '
            f'font-family="{FONT}">',
            "<defs><pattern id=\"wavejson-x\" width=\"6\" height=\"6\" patternUnits=\"userSpaceOnUse\" "
            "patternTransform=\"rotate(45)\"><rect width=\"6\" height=\"6\" fill=\"#ffffff\"/>"
            "<line x1=\"0\" y1=\"0\" x2=\"0\" y2=\"6\" stroke=\"#999999\" stroke-width=\"2\"/></pattern></defs>",
            f'<rect width="{w}" height="{h}" fill="#ffffff"/>',
            *grid,
            *canvas.items,
            "</svg>",
            "",
        ]
    )
