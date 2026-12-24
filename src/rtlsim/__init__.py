"""rtl_lite_sim: 合成可能なSystemVerilogサブセットを対象とする軽量RTLシミュレータ。"""
from .api import Simulator
from .classify import ClassificationResult, FeatureSummary, classify_rtl, extract_features, recommend_scenario_template
from .evaluator import CombinationalLoopError, MultipleDriversError
from .runner import RunResult, run_scenario, run_scenario_file, run_manifest, ManifestEntry
from .scenario import Scenario, ScenarioError, parse_scenario
from .waveform_export import to_ascii_waveform, to_vcd
from .wavejson_svg import wavejson_to_svg
from .waveform_events import (
    extract_events_for_classification,
    extract_latency,
    extract_pulses,
    extract_transactions,
    extract_windows,
    extract_waveform_events,
)

__all__ = [
    "Simulator",
    "FeatureSummary",
    "ClassificationResult",
    "extract_features",
    "classify_rtl",
    "recommend_scenario_template",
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
    "wavejson_to_svg",
    "extract_waveform_events",
    "extract_events_for_classification",
    "extract_pulses",
    "extract_transactions",
    "extract_latency",
    "extract_windows",
]
