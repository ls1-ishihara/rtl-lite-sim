"""rtl_lite_sim CLI: RTLソースとシナリオJSONを与えて一発でシミュレーションを実行する。"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .classify import classify_rtl, recommend_scenario_template
from .runner import run_manifest, run_scenario_file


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
    run_parser.add_argument("--indent", type=int, default=2, help="波形JSON出力のインデント幅")

    suite_parser = subparsers.add_parser("suite", help="manifest.jsonに列挙されたRTL+シナリオを一括実行する")
    suite_parser.add_argument("manifest", help="manifest.jsonのパス")
    suite_parser.add_argument(
        "--base-dir", default=None, help="manifest内の相対パスの基準ディレクトリ(省略時はmanifestの親の親)"
    )

    classify_parser = subparsers.add_parser("classify", help="RTLの種別を分類し推奨シナリオを表示する")
    classify_parser.add_argument("rtl", help="RTLソースファイル(.sv/.v)のパス")
    classify_parser.add_argument("--top", default=None, help="分類対象のトップモジュール名")
    classify_parser.add_argument("--json", action="store_true", help="構造化JSONで出力する")
    classify_parser.add_argument("--template", action="store_true", help="推奨シナリオJSON雛形を出力する")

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
        source = Path(args.rtl).read_text(encoding="utf-8")
        result = classify_rtl(source, top=args.top)
        if args.template:
            print(json.dumps(recommend_scenario_template(result), ensure_ascii=False, indent=2))
            return 0
        if args.json:
            print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
        else:
            _print_classification(result)
        return 0

    return 2  # argparse(required=True)によりここには到達しない


if __name__ == "__main__":
    sys.exit(main())
