"""WaveJSON export and offline rendering with the official WaveDrom browser engine."""
from __future__ import annotations

import hashlib
from html import escape
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
ASSETS = HERE / "wavejson"
VENDOR = HERE / "wavedrom_vendor"
PROOFS: dict[str, dict] = {}


def signal_tokens(name: str, values: list[str], binary: bool = False) -> dict:
    if not values:
        raise ValueError(f"{name}: no samples")
    wave: list[str] = []
    data: list[str] = []
    previous: str | None = None
    for value in values:
        if binary and value not in {"0", "1"}:
            raise ValueError(f"{name}: invalid binary sample {value!r}")
        if value == previous:
            wave.append(".")
        elif binary:
            wave.append(value)
        else:
            wave.append("2" if len(data) % 2 == 0 else "3")
            data.append(value)
        previous = value
    result = {"name": name, "wave": "".join(wave)}
    if not binary:
        result["data"] = data
    if decode_signal(result) != values:
        raise ValueError(f"{name}: WaveJSON round trip failed")
    return result


def decode_signal(signal: dict) -> list[str]:
    values: list[str] = []
    labels = iter(signal.get("data", []))
    current: str | None = None
    for code in signal["wave"]:
        if code in "01":
            current = code
        elif code in "23":
            try:
                current = next(labels)
            except StopIteration as error:
                raise ValueError("Missing bus label") from error
        elif code != ".":
            raise ValueError(f"Unsupported generated wave token: {code}")
        if current is None:
            raise ValueError("Wave starts with an undefined hold")
        values.append(current)
    if next(labels, None) is not None:
        raise ValueError("Unused bus label")
    return values


def lanes(items: list) -> list[dict]:
    result = []
    for item in items:
        if isinstance(item, list):
            result.extend(lanes(item[1:]))
        elif isinstance(item, dict):
            result.append(item)
        else:
            raise ValueError("Invalid WaveJSON signal group")
    return result


def validate_spec(spec: dict) -> dict:
    signals = lanes(spec["signal"])
    decoded = {signal["name"]: decode_signal(signal) for signal in signals}
    lengths = {len(values) for values in decoded.values()}
    if not signals or len(decoded) != len(signals) or len(lengths) != 1 or 0 in lengths:
        raise ValueError("WaveJSON needs unique lanes of equal, nonzero length")
    return {"lanes": len(signals), "samples": lengths.pop(),
            "values_checked": sum(len(values) for values in decoded.values())}


def save_chart(chart_id: str, spec: dict) -> str:
    if not re.fullmatch(r"[a-z0-9-]+", chart_id):
        raise ValueError("Invalid chart identifier")
    proof = validate_spec(spec)
    ASSETS.mkdir(exist_ok=True)
    text = json.dumps(spec, ensure_ascii=False, indent=2) + "\n"
    path = ASSETS / f"{chart_id}.wave.json"
    path.write_text(text, encoding="utf-8")
    PROOFS[chart_id] = {**proof, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
    return chart_html(chart_id, spec)


def chart_html(chart_id: str, spec: dict | None = None) -> str:
    if spec is None:
        spec = json.loads((ASSETS / f"{chart_id}.wave.json").read_text(encoding="utf-8"))
    validate_spec(spec)
    text = json.dumps(spec, ensure_ascii=False, indent=2)
    source = text.replace("<", "\\u003c")
    return (
        f'<section class="wavejson-chart" data-chart-id="{chart_id}">'
        '<div class="wavedrom-output">WaveDrom描画準備中…</div>'
        f'<script type="application/json" class="wavejson-source">{source}</script>'
        '<details class="wavejson-details"><summary>WaveDrom JSON / viewer</summary>'
        f'<p><a href="wavejson/{chart_id}.wave.json">JSONファイル</a> · '
        f'<a href="WAVEDROM_VIEWER.html#{chart_id}">ローカルviewerで開く</a></p>'
        f"<pre>{escape(text)}</pre></details></section>"
    )


def rows_chart(chart_id: str, title: str, phase: str, rows: dict[int, dict],
               start: int, end: int, names: list[str], binary: set[str],
               accepted: set[int]) -> str:
    if phase not in {"PRE", "POST"} or end < start:
        raise ValueError("Invalid sample phase or range")
    signals = []
    for name in names:
        values = [rows[c][name] for c in range(start, end + 1)]
        if any(not isinstance(value, int) or value < 0 for value in values):
            raise ValueError(f"{name}: expected unsigned integer samples")
        signals.append(signal_tokens(name, [f"{value:x}" for value in values], name in binary))
    event_lane = signal_tokens("accepted (Cn)", ["1" if c in accepted else "0" for c in range(start, end + 1)], True)
    return save_chart(chart_id, {
        "signal": [[f"{phase} samples", *signals], ["Pre-edge event", event_lane]],
        "head": {"text": title, "tick": start},
        "foot": {"text": f"{phase}; buses HEX; accepted=event at Cn; tick index, NOT physical ns"},
        "config": {"hscale": 2},
    })


def slug(value: str) -> str:
    result = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    if not result:
        raise ValueError("Chart title needs an ASCII identifier")
    return result


def runtime() -> str:
    bundle = (VENDOR / "wavedrom-3.8.0.min.js").read_text(encoding="utf-8")
    if "</script" in bundle.lower():
        raise ValueError("Unexpected script terminator in vendored renderer")
    license_text = (VENDOR / "LICENSE").read_text(encoding="utf-8")
    return (
        '<style>.wavejson-details{font-size:13px;margin:8px 0}'
        '.wavejson-details pre{max-height:300px;overflow:auto;white-space:pre}'
        '.wavedrom-output{overflow:auto;min-height:40px}'
        '.wavedrom-error{color:#a41414;white-space:pre-wrap}'
        '.compact .wavedrom-output svg{width:100%;height:auto}'
        '.chart .wavejson-details{padding:0 12px}</style>'
        '<noscript><p class="wavedrom-error">WaveDrom表示にはJavaScriptが必要です。JSONは各図から確認できます。</p></noscript>'
        f"<script>{bundle}</script>"
        '<details><summary>WaveDrom 3.8.0 / MIT license（ローカル同梱・外部通信なし）</summary>'
        f"<pre>{escape(license_text)}</pre></details>"
    )


BOOTSTRAP = r"""
<script>
window.waveDromRenderStatus = {version: wavedrom.version, rendered: 0, errors: []};
let sharedDefs = false;
document.querySelectorAll(".wavejson-chart").forEach((chart, index) => {
  const output = chart.querySelector(".wavedrom-output");
  try {
    const source = JSON.parse(chart.querySelector(".wavejson-source").textContent);
    output.innerHTML = wavedrom.onml.stringify(wavedrom.renderAny(index, source, wavedrom.waveSkin, sharedDefs, false));
    if (!output.querySelector("svg")) throw new Error("WaveDrom returned no SVG");
    sharedDefs = true;
    chart.dataset.rendered = "true";
    window.waveDromRenderStatus.rendered++;
  } catch (error) {
    output.textContent = "WaveDrom描画エラー: " + error.message;
    output.classList.add("wavedrom-error");
    output.setAttribute("role", "alert");
    window.waveDromRenderStatus.errors.push({chart: chart.dataset.chartId, error: error.message});
    console.error("WaveDrom rendering failed", chart.dataset.chartId, error);
  }
});
</script>
"""


def finish_document(report: str, filename: str) -> str:
    if report.count("</html>") != 1:
        raise ValueError("Expected one HTML document terminator")
    (HERE / f"{Path(filename).stem}.wavedrom_checks.json").write_text(
        json.dumps(PROOFS, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    result = report.replace("</html>", runtime() + BOOTSTRAP + "</html>")
    build_viewer()
    return result


def build_viewer() -> None:
    charts = {
        path.name.removesuffix(".wave.json"): json.loads(path.read_text(encoding="utf-8"))
        for path in sorted(ASSETS.glob("*.wave.json"))
    }
    for spec in charts.values():
        validate_spec(spec)
    sources = json.dumps(charts, ensure_ascii=False).replace("<", "\\u003c")
    report = """<!doctype html><html lang="ja"><meta charset="utf-8">
<title>WaveDrom ローカルviewer</title>
<style>body{font-family:Meiryo,sans-serif;margin:24px;color:#203449}
textarea{width:98%;height:280px;font-family:Consolas,monospace}
button,select{padding:8px;margin:8px 8px 8px 0}#output{overflow:auto}
#error{color:#a41414;white-space:pre-wrap}</style>
<h1>WaveDrom ローカルviewer</h1>
<p>公式WaveDrom 3.8.0でWaveJSONを解釈します。JSONを編集して再描画でき、外部通信・アップロードは行いません。</p>
<label>資料内の図 <select id="charts"></select></label>
<button id="render" type="button">再描画</button>
<button id="download" type="button">SVGを保存</button>
<input id="file" type="file" accept=".json">
<p>入力は標準JSONです。各資料の「JSONファイル」もここへ読み込めます。</p>
<textarea id="source" aria-label="WaveDrom JSON"></textarea>
<pre id="error" role="alert"></pre><div id="output"></div>
"""
    report += f'<script type="application/json" id="catalog">{sources}</script>' + runtime()
    report += r"""<script>
const catalog = JSON.parse(document.getElementById("catalog").textContent);
const select = document.getElementById("charts");
const source = document.getElementById("source");
const output = document.getElementById("output");
const errorBox = document.getElementById("error");
window.waveDromRenderStatus = {version: wavedrom.version, rendered: 0, errors: []};
for (const name of Object.keys(catalog)) {
  const option = document.createElement("option"); option.value = name; option.textContent = name; select.append(option);
}
function render() {
  output.replaceChildren(); errorBox.textContent = "";
  window.waveDromRenderStatus.errors = []; window.waveDromRenderStatus.rendered = 0;
  try {
    const parsed = JSON.parse(source.value);
    if (!Array.isArray(parsed.signal)) throw new Error("signal配列が必要です");
    output.innerHTML = wavedrom.onml.stringify(wavedrom.renderAny(0, parsed, wavedrom.waveSkin, false, false));
    if (!output.querySelector("svg")) throw new Error("WaveDrom returned no SVG");
    window.waveDromRenderStatus.rendered = 1;
    return output.querySelector("svg");
  } catch (error) {
    errorBox.textContent = "WaveDrom描画エラー: " + error.message;
    window.waveDromRenderStatus.errors.push(error.message);
    console.error("WaveDrom viewer error", error);
    return null;
  }
}
function choose() {source.value = JSON.stringify(catalog[select.value], null, 2); render();}
select.addEventListener("change", choose);
document.getElementById("render").addEventListener("click", render);
document.getElementById("file").addEventListener("change", async event => {
  const file = event.target.files[0]; if (file) {source.value = await file.text(); render();}
});
document.getElementById("download").addEventListener("click", () => {
  const svg = render(); if (!svg) return;
  const url = URL.createObjectURL(new Blob([new XMLSerializer().serializeToString(svg)], {type:"image/svg+xml"}));
  const link = document.createElement("a"); link.href = url; link.download = (select.value || "waveform") + ".svg"; link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
});
const requested = decodeURIComponent(location.hash.slice(1));
if (Object.hasOwn(catalog, requested)) select.value = requested;
if (select.options.length) choose();
</script></html>"""
    (HERE / "WAVEDROM_VIEWER.html").write_text(report, encoding="utf-8")
