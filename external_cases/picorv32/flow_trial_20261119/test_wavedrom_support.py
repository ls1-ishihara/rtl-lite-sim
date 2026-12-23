"""Focused checks for sampled-value preservation and observation phases."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from wavedrom_support import ASSETS, HERE, decode_signal, lanes, rows_chart, save_chart, signal_tokens, validate_spec


class WaveJSONTests(unittest.TestCase):
    def test_hash_covers_written_bytes_including_platform_line_endings(self):
        with TemporaryDirectory() as folder, patch("wavedrom_support.ASSETS", Path(folder)), \
                patch("wavedrom_support.PROOFS", {}) as proofs:
            save_chart("test", {"signal": [{"name": "a", "wave": "01"}]})
            data = (Path(folder) / "test.wave.json").read_bytes()
            self.assertEqual(proofs["test"]["sha256"], hashlib.sha256(data).hexdigest())

    def test_transitions_and_holds_round_trip(self):
        for binary, values in (
            (True, ["0", "0", "1", "0", "1", "1"]),
            (False, ["0000", "0000", "3fc", "1", "3fc", "3fc"]),
        ):
            with self.subTest(binary=binary):
                encoded = signal_tokens("sample", values, binary)
                self.assertEqual(decode_signal(encoded), values)

    def test_invalid_encodings_are_rejected(self):
        for signal in (
            {"wave": ".0"}, {"wave": "2", "data": []},
            {"wave": "2", "data": ["a", "b"]}, {"wave": "x"},
        ):
            with self.subTest(signal=signal), self.assertRaises(ValueError):
                decode_signal(signal)
        with self.assertRaises(ValueError):
            signal_tokens("binary", ["2"], True)

    def test_empty_unequal_and_duplicate_lanes_are_rejected(self):
        for signals in (
            [], [{"name": "a", "wave": ""}],
            [{"name": "a", "wave": "0"}, {"name": "b", "wave": "01"}],
            [{"name": "a", "wave": "0"}, {"name": "a", "wave": "1"}],
        ):
            with self.subTest(signals=signals), self.assertRaises(ValueError):
                validate_spec({"signal": signals})

    def test_post_sample_keeps_pre_edge_event_separate(self):
        rows = {10: {"mem_valid": 0}, 11: {"mem_valid": 1}}
        with patch("wavedrom_support.save_chart", return_value="chart") as save:
            rows_chart("test", "Phase test", "POST", rows, 10, 11, ["mem_valid"],
                       {"mem_valid"}, {10})
        spec = save.call_args.args[1]
        decoded = {lane["name"]: decode_signal(lane) for lane in lanes(spec["signal"])}
        self.assertEqual(decoded, {"mem_valid": ["0", "1"], "accepted (Cn)": ["1", "0"]})
        self.assertEqual(spec["signal"][0][0], "POST samples")
        self.assertEqual(spec["head"]["tick"], 10)

    def test_exported_sample_charts_match_original_records(self):
        def read(name):
            return json.loads((HERE / name).read_text(encoding="utf-8"))

        pre = {key: {row["cycle"]: row for row in read(f"{key}_pre_edge.json")}
               for key in ("wait0", "wait2")}
        accepted = {key: {row["cycle"] for row in read(f"{key}_transactions.json")}
                    for key in pre}
        changes = {row["cycle"]: row["changes"] for row in read("wait0_waveform.json")}
        post, current = {}, {}
        for cycle in range(169):
            current.update(changes.get(cycle, {}))
            post[cycle] = dict(current)
        paths = sorted([*ASSETS.glob("trial-*.wave.json"), *ASSETS.glob("wave-*.wave.json")])
        self.assertEqual(len(paths), 8)
        for path in paths:
            spec = json.loads(path.read_text(encoding="utf-8"))
            key = "wait2" if path.name == "trial-wait.wave.json" else "wait0"
            rows = post if spec["signal"][0][0] == "POST samples" else pre[key]
            start = spec["head"]["tick"]
            for signal in lanes(spec["signal"]):
                values = decode_signal(signal)
                expected = [
                    str(int(cycle in accepted[key])) if signal["name"] == "accepted (Cn)"
                    else f'{rows[cycle][signal["name"]]:x}'
                    for cycle in range(start, start + len(values))
                ]
                with self.subTest(chart=path.name, signal=signal["name"]):
                    self.assertEqual(values, expected)


if __name__ == "__main__":
    unittest.main()
