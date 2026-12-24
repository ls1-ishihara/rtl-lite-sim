"""同じ WaveJSON を WaveDrom 3.8.0（Edge ヘッドレス）と rtlsim.wavejson_svg で描き、結果を突き合わせる。

使い方: python crosscheck_wavedrom.py --src wavejson --label r3
  - 各 WaveJSON について、上段に WaveDrom、下段に wavejson_to_svg の SVG を並べた HTML を作る
  - Edge の --dump-dom で WaveDrom が描いた SVG を取り出し、両方の <text> の文字（信号名・データ値・
    周期番号・見出し）を多重集合として比べる
  - 比較用の HTML と PNG は work/crosscheck/<label>/ に置き、判定は results/round2|3/ に記録する
WaveDrom は Ethernet 試行で同梱した MIT ライセンスのファイルを使う（ネットワークには出ない）。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from collections import Counter
from html import escape, unescape
from pathlib import Path

from common import HERE, REPO, RESULTS, WORK, rel, write_json

sys.path.insert(0, str(REPO / "src"))
from rtlsim import wavejson_to_svg  # noqa: E402

VENDOR_JS = REPO / "external_cases" / "ethernet_udp" / "trial_20261223" / "wavedrom_vendor" / "wavedrom-3.8.0.min.js"
EDGE_CANDIDATES = [
    Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
    Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
]

BOOTSTRAP = r"""<script>
const out = document.getElementById("wavedrom");
try {
  const source = JSON.parse(document.getElementById("source").textContent);
  out.innerHTML = wavedrom.onml.stringify(wavedrom.renderAny(0, source, wavedrom.waveSkin, false, false));
  document.body.dataset.rendered = out.querySelector("svg") ? "ok" : "no-svg";
} catch (error) {
  out.textContent = "WaveDrom error: " + error.message;
  document.body.dataset.rendered = "error";
}
</script>
"""


def svg_texts(svg: str) -> Counter:
    """SVG 中の <text> 要素の文字（内側の <tspan> などは外して連結）を数える。空文字は除く。"""
    found = Counter()
    for body in re.findall(r"<text\b[^>]*>(.*?)</text>", svg, re.S):
        text = unescape(re.sub(r"<[^>]+>", "", body)).strip()
        if text:
            found[text] += 1
    return found


def run_edge(edge: Path, profile: Path, *args: str) -> subprocess.CompletedProcess:
    command = [str(edge), "--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-first-run",
               f"--user-data-dir={profile}", *args]
    return subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--src", default="wavejson", help="WaveJSON のフォルダ（試行フォルダからの相対）")
    parser.add_argument("--label", required=True, help="出力名（例: r2, r3）")
    parser.add_argument("--round", type=int, choices=(2, 3), default=3, help="結果を置く results/round<n>")
    args = parser.parse_args()
    edge = next((path for path in EDGE_CANDIDATES if path.is_file()), None)
    if edge is None or not VENDOR_JS.is_file():
        print("Edge または WaveDrom 3.8.0 が見つかりません", file=sys.stderr)
        return 2
    src = (HERE / args.src).resolve()
    out_dir = WORK / "crosscheck" / args.label
    out_dir.mkdir(parents=True, exist_ok=True)
    profile = WORK / "edge_profile"
    js = Path(os.path.relpath(VENDOR_JS, out_dir)).as_posix()
    report: dict = {"label": args.label, "src": rel(src), "wavedrom": "3.8.0 (" + rel(VENDOR_JS) + ")", "charts": {}}
    for path in sorted(src.glob("*.json")):
        spec = json.loads(path.read_text(encoding="utf-8"))
        ours = wavejson_to_svg(spec)
        width = float(re.search(r'width="([\d.]+)"', ours).group(1))
        height = float(re.search(r'height="([\d.]+)"', ours).group(1))
        source = json.dumps(spec, ensure_ascii=False).replace("<", "\\u003c")
        html = out_dir / f"{path.stem}.html"
        html.write_text(
            '<!DOCTYPE html><html lang="ja"><head><meta charset="utf-8"><title>' + escape(path.stem) + "</title>"
            "<style>body{margin:8px;font-family:sans-serif}h2{font-size:14px;margin:4px 0}</style></head><body>"
            "<h2>WaveDrom 3.8.0</h2><div id=\"wavedrom\"></div>"
            "<h2>rtlsim.wavejson_svg</h2><div id=\"rtlsim\">" + ours + "</div>"
            f'<script type="application/json" id="source">{source}</script>'
            f'<script src="{escape(js)}"></script>' + BOOTSTRAP + "</body></html>\n",
            encoding="utf-8",
        )
        start = time.perf_counter()
        dom = run_edge(edge, profile, "--virtual-time-budget=5000", "--dump-dom", html.as_uri()).stdout
        status = re.search(r'<body[^>]*data-rendered="([^"]*)"', dom)
        wave_svg = re.search(r'<div id="wavedrom">(.*?)</div>', dom, re.S)
        wave_texts = svg_texts(wave_svg.group(1)) if wave_svg else Counter()
        our_texts = svg_texts(ours)
        png = out_dir / f"{path.stem}.png"
        run_edge(edge, profile, f"--window-size={int(width * 1.15) + 40},{int(height * 2.3) + 120}",
                 "--virtual-time-budget=5000", f"--screenshot={png}", html.as_uri())
        report["charts"][path.stem] = {
            "wavedrom_status": status.group(1) if status else "missing",
            "texts_wavedrom": sum(wave_texts.values()),
            "texts_rtlsim": sum(our_texts.values()),
            "only_in_wavedrom": sorted((wave_texts - our_texts).elements()),
            "only_in_rtlsim": sorted((our_texts - wave_texts).elements()),
            "texts_identical": wave_texts == our_texts,
            "rtlsim_svg_bytes": len(ours.encode("utf-8")),
            "screenshot": rel(png) if png.exists() else None,
            "elapsed_s": round(time.perf_counter() - start, 2),
        }
        item = report["charts"][path.stem]
        print(f"{path.stem}: wavedrom={item['wavedrom_status']} texts {item['texts_wavedrom']}/{item['texts_rtlsim']} "
              f"identical={item['texts_identical']} only_wd={item['only_in_wavedrom'][:6]} "
              f"only_ours={item['only_in_rtlsim'][:6]}", flush=True)
    report["all_rendered"] = all(c["wavedrom_status"] == "ok" for c in report["charts"].values())
    report["all_texts_identical"] = all(c["texts_identical"] for c in report["charts"].values())
    write_json(RESULTS / f"round{args.round}" / f"crosscheck_{args.label}.json", report)
    return 0 if report["all_rendered"] and report["all_texts_identical"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
