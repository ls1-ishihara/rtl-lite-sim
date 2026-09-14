"""rtl_lite_sim: サンプルRTL一式(scenarios/manifest.json)をまとめて実行するテストセット。"""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

from rtlsim import run_manifest  # noqa: E402

ROOT_DIR = pathlib.Path(__file__).resolve().parents[1]
MANIFEST_PATH = ROOT_DIR / "scenarios" / "manifest.json"


def test_all_examples_in_manifest_pass():
    entries = run_manifest(MANIFEST_PATH, base_dir=ROOT_DIR)
    assert entries, "manifestが空です"

    failures = []
    for entry in entries:
        if not entry.result.passed:
            failed_checks = [c for c in entry.result.checks if not c["passed"]]
            failures.append((entry.rtl, entry.scenario, failed_checks))

    assert not failures, failures


def test_manifest_covers_every_example_rtl_file():
    entries = run_manifest(MANIFEST_PATH, base_dir=ROOT_DIR)
    covered_rtl = {entry.rtl for entry in entries}
    all_examples = {
        f"examples/{p.name}" for p in (ROOT_DIR / "examples").glob("*.sv")
    }
    missing = all_examples - covered_rtl
    assert not missing, f"manifest.jsonに未登録のサンプルRTLがあります: {missing}"


if __name__ == "__main__":
    test_all_examples_in_manifest_pass()
    test_manifest_covers_every_example_rtl_file()
    print("All example-suite tests passed.")
