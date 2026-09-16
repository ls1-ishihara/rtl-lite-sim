"""rtl_lite_sim: 合成可能なSystemVerilogサブセットを対象とする軽量RTLシミュレータ。"""
from .api import Simulator
from .classify import ClassificationResult, FeatureSummary, classify_rtl, extract_features
from .evaluator import CombinationalLoopError, MultipleDriversError
from .runner import RunResult, run_scenario, run_scenario_file, run_manifest, ManifestEntry
from .scenario import Scenario, ScenarioError, parse_scenario
from .waveform_export import to_ascii_waveform, to_vcd

__all__ = [
    "Simulator",
    "FeatureSummary",
    "ClassificationResult",
    "extract_features",
    "classify_rtl",
    "CombinationalLoopError",
    "MultipleDriversError",
    "Scenario",
    "ScenarioError",
    "parse_scenario",
    "RunResult",
    "run_scenario",
    "run_scenario_file",
    "run_manifest",
    "ManifestEntry",
    "to_vcd",
    "to_ascii_waveform",
]
