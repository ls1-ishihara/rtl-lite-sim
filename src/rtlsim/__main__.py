"""rtl_lite_sim CLI: RTLソースとシナリオJSONを与えて一発でシミュレーションを実行する（diagram でブロック図も作図する）。"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .classify import classify_rtl, recommend_scenario_template
from .literals import parse_number_literal
from .runner import run_manifest, run_scenario_file
from .source_io import read_rtl_text
from .waveform_events import extract_events_for_classification
from .wavejson_svg import wavejson_to_svg


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="rtlsim", description="RTL+シナリオを実行し、チェック結果と波形を出力する"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    run_parser = subparsers.add_parser("run", help="RTLとシナリオを実行する")
    run_parser.add_argument("rtl", nargs="+", help="RTLソースファイル(.sv)のパス（複数指定可）")
    run_parser.add_argument("scenario", help="シナリオJSONファイルのパス")
    run_parser.add_argument("--top", default=None, help="トップモジュール名(省略時は自動決定)")
    run_parser.add_argument("--out", default=None, help="波形JSONの出力先ファイルパス(省略時は出力しない)")
    run_parser.add_argument("--vcd", default=None, help="VCD形式の出力先ファイルパス(GTKWave等で表示可能)")
    run_parser.add_argument("--ascii", default=None, help="ASCII波形テキストの出力先ファイルパス")
    run_parser.add_argument("--events-json", default=None, help="分類に基づくパルス/トランザクション/レイテンシイベントJSON")
    run_parser.add_argument("--indent", type=int, default=2, help="波形JSON出力のインデント幅")
    run_parser.add_argument(
        "--wavejson", default=None, help="WaveDrom形式(WaveJSON)タイミングチャートの出力先ファイルパス"
    )
    run_parser.add_argument(
        "--wavejson-signals", default=None, metavar="SIG[,SIG...]",
        help="WaveJSONに載せる信号（カンマ区切り。表示名=信号名 も可。省略時はクロック以外のトップのポート）",
    )
    run_parser.add_argument("--wavejson-start", type=int, default=0, help="WaveJSONの最初の周期(既定0)")
    run_parser.add_argument("--wavejson-end", type=int, default=None, help="WaveJSONの最後の周期(既定は最終周期)")
    run_parser.add_argument("--wavejson-hscale", type=int, default=1, help="WaveJSONの横倍率(config.hscale)")
    run_parser.add_argument(
        "--wavesvg", default=None,
        help="WaveJSONと同じタイミングチャートを静的SVGで出力する先（--wavejson-* の指定を共用。WaveDrom不要）",
    )

    suite_parser = subparsers.add_parser("suite", help="manifest.jsonに列挙されたRTL+シナリオを一括実行する")
    suite_parser.add_argument("manifest", help="manifest.jsonのパス")
    suite_parser.add_argument(
        "--base-dir", default=None, help="manifest内の相対パスの基準ディレクトリ(省略時はmanifestの親の親)"
    )

    classify_parser = subparsers.add_parser("classify", help="RTLの種別を分類し推奨シナリオを表示する")
    classify_parser.add_argument("rtl", nargs="+", help="RTLソースファイル(.sv/.v)のパス（複数指定可・連結して解析）")
    classify_parser.add_argument("--top", default=None, help="分類対象のトップモジュール名")
    classify_parser.add_argument("--json", action="store_true", help="構造化JSONで出力する")
    classify_parser.add_argument("--template", action="store_true", help="推奨シナリオJSON雛形を出力する")

    diagram_parser = subparsers.add_parser("diagram", help="RTLから第一階層ブロック図(SVG)を作図する")
    diagram_parser.add_argument("rtl", nargs="+", help="RTLソースファイル(.sv/.v)のパス（複数指定可・連結して解析）")
    diagram_parser.add_argument("--top", default=None, help="作図するモジュール名(省略時は自動決定)")
    diagram_parser.add_argument("--out", required=True, help="SVGの出力先ファイルパス")
    diagram_parser.add_argument(
        "--config", default=None, help="作図設定JSON(ポート群・ブロック名・節見出し等。省略時は既定の自動クラスタ)"
    )
    diagram_parser.add_argument(
        "--style", choices=("ortho", "curved"), default="ortho",
        help="ortho: 水平・垂直線のみの直交配線(既定) / curved: 直交化の後処理を掛けない曲線版",
    )
    diagram_parser.add_argument(
        "--param", action="append", default=[], type=_param_assignment, metavar="NAME=VALUE",
        help="トップモジュールのパラメータ上書き(#(...)相当。複数指定可)",
    )
    diagram_parser.add_argument("--graph-json", default=None, help="ブロック・エッジ・経路統計JSONの出力先")

    return parser


def _print_check(check: dict) -> None:
    mark = "OK" if check["passed"] else "NG"
    message = f" ({check['message']})" if check.get("message") else ""
    print(
        f"[{mark}] step={check['step']} cycle={check['cycle']} {check['signal']}: "
        f"expected={check['expected']} actual={check['actual']}{message}"
    )


def _print_classification(result) -> None:
    secondary = [
        f"{name} ({score:.3f})"
        for name, score in sorted(result.scores.items(), key=lambda item: item[1], reverse=True)
        if name != result.primary_type and score >= 0.4
    ]
    print(f"primary_type: {result.primary_type} ({result.scores[result.primary_type]:.3f})")
    print(f"secondary: {', '.join(secondary) if secondary else 'none'}")
    print(f"mixed: {str(result.mixed).lower()}")
    print(f"recommended_scenario: {result.recommended_scenario}")
    print(f"recommended_checks: {', '.join(result.recommended_checks)}")
    print("evidence:")
    for reason in result.evidence:
        print(f"- {reason}")
    print("unknowns:")
    for unknown in result.unknowns:
        print(f"- {unknown}")


def _match_rtl_path(name: str, rtl: list[str], base: Path) -> str:
    """作図設定中のファイル指定を rtl 引数のどれかに対応付け、その表示名（'/' 区切りのパス）を返す。

    表示名・ファイル名・cwd または設定ファイルの場所から解決したパスとの一致を優先し、無ければパスの末尾が
    一致する唯一の引数を使う（third_party/x.v は、別の場所から渡した ../third_party/x.v にも一致する）。
    """
    paths = [Path(p) for p in rtl]
    for path in paths:
        if name in (path.as_posix(), path.name) or path.resolve() in (Path(name).resolve(), (base / name).resolve()):
            return path.as_posix()
    tail = Path(name).parts
    by_suffix = [path for path in paths if path.resolve().parts[-len(tail):] == tail]
    if len(by_suffix) == 1:
        return by_suffix[0].as_posix()
    raise ValueError(f"section_file {name} が RTL 引数にありません（{', '.join(rtl)}）")


def _param_assignment(text: str) -> tuple[str, int]:
    name, sep, value = text.partition("=")
    if not sep or not name.strip():
        raise argparse.ArgumentTypeError(f"NAME=VALUE 形式で指定してください: {text}")
    try:
        return name.strip(), parse_number_literal(value)[0]
    except (ValueError, IndexError):
        raise argparse.ArgumentTypeError(f"値を数値として解釈できません: {text}") from None


def _run_diagram(args) -> int:
    from . import blockdiag
    from .structure import load_scope

    try:
        user_cfg: dict = {}
        if args.config:
            config_path = Path(args.config)
            user_cfg = json.loads(config_path.read_text(encoding="utf-8"))
            if "section_file" in user_cfg:
                user_cfg["section_file"] = _match_rtl_path(user_cfg["section_file"], args.rtl, config_path.parent)
        scope = load_scope(args.rtl, top=args.top, overrides=dict(args.param))
        texts = {Path(p).as_posix(): read_rtl_text(p) for p in args.rtl}
        cfg = blockdiag.complete_config(scope, user_cfg, texts)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    graph = blockdiag.build_graph(scope, cfg)
    svg, stats = blockdiag.render_svg(graph, cfg, style=args.style)
    Path(args.out).write_text(svg, encoding="utf-8")
    route = stats["route"]
    print(f"module: {scope['module']}  style: {args.style}")
    print(f"blocks: {len(graph['blocks'])}  edges: {len(graph['edges'])}  size: {stats['width']}x{stats['height']}")
    print(
        f"bends: total={route['bends_total']} max={route['bends_max']}  straight_edges={route['straight_edges']}  "
        f"crossings={route['edge_crossings']}  overlaps={route['line_overlaps']}  "
        f"through_blocks={route['edges_through_blocks']}"
    )
    if graph["notes"]["isolated_blocks"]:
        print(f"isolated (not drawn): {', '.join(graph['notes']['isolated_blocks'])}")
    print(f"diagram written to {args.out}")
    if args.graph_json:
        Path(args.graph_json).write_text(
            json.dumps({"stats": stats, "config": cfg, **graph}, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        print(f"graph written to {args.graph_json}")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)

    if args.command == "run":
        result = run_scenario_file(args.rtl, args.scenario, top=args.top)
        for check in result.checks:
            _print_check(check)
        print("PASSED" if result.passed else "FAILED")

        if args.out:
            Path(args.out).write_text(
                json.dumps(result.waveform, ensure_ascii=False, indent=args.indent),
                encoding="utf-8",
            )
            print(f"waveform written to {args.out}")

        if args.vcd:
            Path(args.vcd).write_text(result.simulator.export_vcd(), encoding="utf-8")
            print(f"VCD written to {args.vcd}")

        if args.ascii:
            Path(args.ascii).write_text(result.simulator.ascii_waveform(), encoding="utf-8")
            print(f"ASCII waveform written to {args.ascii}")

        if args.events_json:
            rtl_source = "\n".join(read_rtl_text(path) for path in args.rtl)
            classification = classify_rtl(rtl_source, top=args.top)
            events = extract_events_for_classification(classification, result.waveform, result.pre_edge_waveform)
            events["classification"] = classification.to_dict()
            Path(args.events_json).write_text(json.dumps(events, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"events JSON written to {args.events_json}")

        if args.wavejson or args.wavesvg:
            signals = None
            if args.wavejson_signals:
                signals = [
                    tuple(item.split("=", 1)) if "=" in item else item
                    for item in (part.strip() for part in args.wavejson_signals.split(","))
                    if item
                ]
            try:
                chart = result.simulator.export_wavejson(
                    signals, start=args.wavejson_start, end=args.wavejson_end,
                    title=Path(args.scenario).stem, hscale=args.wavejson_hscale,
                )
            except (KeyError, ValueError) as exc:
                print(f"error: {exc}", file=sys.stderr)
                return 1
            if args.wavejson:
                Path(args.wavejson).write_text(
                    json.dumps(chart, ensure_ascii=False, indent=args.indent), encoding="utf-8"
                )
                print(f"WaveJSON written to {args.wavejson}")
            if args.wavesvg:
                Path(args.wavesvg).write_text(wavejson_to_svg(chart), encoding="utf-8")
                print(f"timing chart SVG written to {args.wavesvg}")

        return 0 if result.passed else 1

    if args.command == "suite":
        entries = run_manifest(args.manifest, base_dir=args.base_dir)
        all_passed = True
        for entry in entries:
            mark = "OK" if entry.result.passed else "NG"
            print(f"[{mark}] {entry.rtl} + {entry.scenario}")
            if not entry.result.passed:
                all_passed = False
                for check in entry.result.checks:
                    if not check["passed"]:
                        _print_check(check)
        print("PASSED" if all_passed else "FAILED")
        return 0 if all_passed else 1

    if args.command == "classify":
        source = "\n".join(read_rtl_text(path) for path in args.rtl)
        result = classify_rtl(source, top=args.top)
        if args.template:
            print(json.dumps(recommend_scenario_template(result), ensure_ascii=False, indent=2))
            return 0
        if args.json:
            print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
        else:
            _print_classification(result)
        return 0

    if args.command == "diagram":
        return _run_diagram(args)

    return 2  # argparse(required=True)によりここには到達しない


if __name__ == "__main__":
    sys.exit(main())
