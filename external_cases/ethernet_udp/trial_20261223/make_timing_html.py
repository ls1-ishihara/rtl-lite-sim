"""WaveJSON を検査し、同梱の WaveDrom 3.8.0 で描く TIMING.html を作る。

python make_timing_html.py --round 1   # work/round1/wavejson -> work/round1/TIMING.html
python make_timing_html.py --round 3   # wavejson/ -> TIMING.html
描画結果は各 section の data-rendered 属性と window.waveDromRenderStatus で確かめられる。
"""
from __future__ import annotations

import argparse
import json
import os
from html import escape
from pathlib import Path

from common import HERE, REPO, WORK, write_json

VENDOR_JS = REPO / "external_cases" / "picorv32" / "flow_trial_20261119" / "wavedrom_vendor" / "wavedrom-3.8.0.min.js"
LANE_CHARS = set("01=.pxzhlnPNHL|")

BOOTSTRAP = r"""<script>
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
    output.textContent = "WaveDrom 描画エラー: " + error.message;
    chart.dataset.rendered = "error";
    window.waveDromRenderStatus.errors.push({chart: chart.dataset.chartId, error: error.message});
  }
});
document.body.dataset.rendered = String(window.waveDromRenderStatus.rendered);
</script>
"""


def validate(spec: dict) -> dict:
    """レーン長がそろい、バスの "=" の数と data の数が一致することを確かめる。"""
    lanes = [lane for lane in spec["signal"] if isinstance(lane, dict) and "wave" in lane]
    lengths = {len(lane["wave"]) for lane in lanes}
    problems = []
    if len(lengths) != 1:
        problems.append(f"lane lengths differ: {sorted(lengths)}")
    for lane in lanes:
        bad = set(lane["wave"]) - LANE_CHARS
        if bad:
            problems.append(f"{lane['name']}: unknown wave chars {sorted(bad)}")
        if lane["wave"].count("=") != len(lane.get("data", [])):
            problems.append(f"{lane['name']}: '=' count {lane['wave'].count('=')} != data {len(lane.get('data', []))}")
    return {"lanes": len(lanes), "periods": lengths.pop() if len(lengths) == 1 else None, "problems": problems}


def build(round_no: int) -> dict:
    src = WORK / f"round{round_no}" / "wavejson" if round_no == 1 else HERE / "wavejson"
    out = WORK / f"round{round_no}" / "TIMING.html" if round_no == 1 else HERE / "TIMING.html"
    js = Path(os.path.relpath(VENDOR_JS, out.parent)).as_posix()
    sections, checks = [], {}
    for path in sorted(src.glob("*.json")):
        spec = json.loads(path.read_text(encoding="utf-8"))
        checks[path.stem] = validate(spec)
        rel = Path(os.path.relpath(path, out.parent)).as_posix()
        text = json.dumps(spec, ensure_ascii=False).replace("<", "\\u003c")
        sections.append(
            f'<section class="wavejson-chart" data-chart-id="{escape(path.stem)}">'
            f'<h2>{escape(path.stem)}</h2><p><a href="{escape(rel)}">{escape(rel)}</a></p>'
            '<div class="wavedrom-output">描画中</div>'
            f'<script type="application/json" class="wavejson-source">{text}</script></section>'
        )
    html = (
        '<!DOCTYPE html><html lang="ja"><head><meta charset="utf-8">'
        f"<title>Ethernet UDP タイミングチャート R{round_no}</title>"
        "<style>body{font-family:sans-serif;margin:16px}section{margin-bottom:28px}"
        ".wavedrom-output{overflow:auto}</style></head><body>"
        f"<h1>Ethernet UDP タイミングチャート（R{round_no}）</h1>"
        "<p>列 n は「n 回目のクロックエッジの後の 1 周期」を表す。バスは 16 進数。"
        "WaveDrom 3.8.0（MIT、ローカル同梱）で描画する。</p>"
        + "".join(sections)
        + f'<script src="{escape(js)}"></script>' + BOOTSTRAP + "</body></html>\n"
    )
    out.write_text(html, encoding="utf-8")
    result = {"html": out.relative_to(REPO).as_posix(), "vendor_js": js, "charts": checks,
              "all_valid": all(not c["problems"] for c in checks.values())}
    write_json(HERE / "results" / f"round{round_no}" / "timing_html.json", result)
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--round", type=int, choices=[1, 3], required=True)
    result = build(parser.parse_args().round)
    print(json.dumps(result, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
