"""Headless PNG export of waveform data using Pillow."""
from __future__ import annotations

from bisect import bisect_right
from collections.abc import Sequence
from pathlib import Path
import re
import tempfile

from PIL import Image, ImageDraw, ImageFont, PngImagePlugin

from .canvas import THEME
from .parser.base import RadixType, Signal, WaveformData

MAX_DIMENSION = 8192
MAX_PIXELS = 16_000_000
HEADER_HEIGHT = 76
MIN_ROW_HEIGHT = 24


def select_signals(data: WaveformData, names: Sequence[str] | None) -> list[Signal]:
    """Select signals in request order; permit omission of a bus range suffix."""
    if names is None:
        selected = list(data.signals)
    else:
        selected = []
        for name in names:
            matches = [s for s in data.signals if s.name == name]
            if not matches:
                matches = [
                    s for s in data.signals
                    if re.sub(r"\s*\[\d+:\d+\]$", "", s.name) == name
                ]
            if len(matches) != 1:
                reason = "Unknown" if not matches else "Ambiguous"
                raise ValueError(f"{reason} signal: {name!r}; use --list-signals")
            if any(signal is matches[0] for signal in selected):
                raise ValueError(f"Duplicate signal: {name!r}")
            selected.append(matches[0])
    if not selected:
        raise ValueError("No signals selected")
    return selected


def _pixel_changes(
    signal: Signal, start: int, end: int, width: int
) -> dict[int, list[str]]:
    """Keep first/last values and activity per pixel, not per VCD event."""
    changes = signal.changes
    first = bisect_right(changes, start, key=lambda change: change.time)
    stop = bisect_right(changes, end, key=lambda change: change.time)
    groups: dict[int, list[str]] = {}
    for index in range(first, stop):
        change = changes[index]
        pixel = min(width, (change.time - start) * width // (end - start))
        if pixel in groups:
            groups[pixel][1] = change.value
            groups[pixel][2] = "dense"
        else:
            groups[pixel] = [change.value, change.value, "single"]
    return groups


def export_png(
    data: WaveformData,
    output: str | Path,
    *,
    signals: Sequence[str] | None = None,
    start: int | None = None,
    end: int | None = None,
    width: int = 1280,
    height: int = 720,
    radix: RadixType = "hex",
) -> Path:
    """Save a bounded timing chart; times are integer waveform ticks."""
    selected = select_signals(data, signals)
    start = data.min_time if start is None else start
    end = data.max_time if end is None else end
    if not data.min_time <= start < end <= data.max_time:
        raise ValueError(
            f"Require {data.min_time} <= start < end <= {data.max_time} "
            f"(ticks of {data.timescale})"
        )
    if not 640 <= width <= MAX_DIMENSION or not 160 <= height <= MAX_DIMENSION:
        raise ValueError(f"Image size must be 640..{MAX_DIMENSION} x 160..{MAX_DIMENSION}")
    if width * height > MAX_PIXELS:
        raise ValueError(f"Image must not exceed {MAX_PIXELS:,} pixels")
    if (height - HEADER_HEIGHT - 12) // len(selected) < MIN_ROW_HEIGHT:
        minimum = HEADER_HEIGHT + 12 + MIN_ROW_HEIGHT * len(selected)
        raise ValueError(f"Too many signals for image height; use height >= {minimum}")
    if radix not in ("hex", "dec", "bin", "oct", "raw"):
        raise ValueError(f"Unsupported radix: {radix}")
    target = Path(output)
    if target.suffix.lower() != ".png":
        raise ValueError("Output filename must end in .png")
    if not target.parent.is_dir():
        raise ValueError(f"Output directory does not exist: {target.parent}")

    font = ImageFont.load_default(size=13)
    small_font = ImageFont.load_default(size=11)
    image = Image.new("RGB", (width, height), THEME["canvas_bg"])
    draw = ImageDraw.Draw(image)

    def text(x: int, y: int, value: str, color: str, available: int) -> None:
        # The portable default font does not include non-Latin glyphs.
        value = value.encode("latin-1", errors="backslashreplace").decode("latin-1")
        if draw.textlength(value, font=font) > available:
            while value and draw.textlength(value + "...", font=font) > available:
                value = value[:-1]
            value += "..."
        draw.text((x, y), value, font=font, fill=color)

    left = min(width // 2, max(230, int(max(
        draw.textlength(s.name, font=font) for s in selected
    )) + 20))
    right = width - 20
    plot_width = right - left
    row_height = min(48, (height - HEADER_HEIGHT - 12) // len(selected))
    text(10, 7, data.title or "Waveform", THEME["text"], width - 20)
    text(10, 28, f"Range: {start} - {end} | tick: {data.timescale} | "
         f"radix: {radix} | dense activity: shaded", THEME["text_dim"], width - 20)
    text(10, 54, "Signal", THEME["text"], left - 20)
    for index in range(6):
        tick = start + (end - start) * index // 5
        x = left + plot_width * index // 5
        label = str(tick)
        label_width = int(draw.textlength(label, font=small_font))
        draw.text((max(left, min(right - label_width, x - label_width // 2)), 56),
                  label, font=small_font, fill=THEME["text_dim"])
        draw.line((x, HEADER_HEIGHT, x, HEADER_HEIGHT + row_height * len(selected)),
                  fill=THEME["grid_minor"])

    for row, signal in enumerate(selected):
        top = HEADER_HEIGHT + row * row_height
        high, low = top + 7, top + row_height - 7
        mid = (high + low) // 2
        text(10, mid - 8, signal.name,
             THEME["signal_1bit"] if signal.width == 1 else THEME["signal_bus"],
             left - 20)
        draw.line((0, top + row_height - 1, width, top + row_height - 1),
                  fill=THEME["grid_minor"])
        groups = _pixel_changes(signal, start, end, plot_width)
        value = signal.get_value_at(start)
        position = left

        def level(raw: str) -> int:
            return high if raw == "1" else low if raw == "0" else mid

        def segment(x0: int, x1: int, raw: str) -> None:
            if signal.width == 1:
                color = THEME["signal_x"] if "x" in raw.lower() else (
                    THEME["signal_z"] if "z" in raw.lower() else THEME["signal_1bit"])
                draw.line((x0, level(raw), x1, level(raw)), fill=color, width=2)
            elif x1 > x0:
                color = THEME["signal_x"] if "x" in raw.lower() else (
                    THEME["signal_z"] if "z" in raw.lower() else THEME["signal_bus"])
                bevel = min(4, (x1 - x0) // 2)
                draw.line([(x0, mid), (x0 + bevel, high), (x1 - bevel, high),
                           (x1, mid), (x1 - bevel, low), (x0 + bevel, low),
                           (x0, mid)], fill=color)
                label = signal.format_value(raw, radix)
                if draw.textlength(label, font=font) + 12 < x1 - x0:
                    text(x0 + 6, mid - 8, label, color, x1 - x0 - 12)

        for pixel, (first_value, last_value, activity) in groups.items():
            x = left + pixel
            segment(position, x, value)
            if activity == "dense":
                draw.line((x, high, x, low), fill=THEME["selected_bg"], width=3)
            elif signal.width == 1:
                draw.line((x, level(value), x, level(first_value)),
                          fill=THEME["signal_1bit"], width=2)
            position, value = x, last_value
        segment(position, right, value)

    metadata = PngImagePlugin.PngInfo()
    metadata.add_text("Signals", "\n".join(s.name for s in selected))
    metadata.add_text("Start", str(start))
    metadata.add_text("End", str(end))
    metadata.add_text("Timescale", data.timescale)
    metadata.add_text("Radix", radix)
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(dir=target.parent, suffix=".png", delete=False) as file:
            temporary = Path(file.name)
        image.save(temporary, format="PNG", pnginfo=metadata)
        temporary.replace(target)
    finally:
        image.close()
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return target
