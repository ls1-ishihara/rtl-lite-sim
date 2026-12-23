"""テキスト波形パーサーの単体テスト。"""
import unittest
from pathlib import Path
from waveform_viewer.parser import TextWaveformParser


class TestTextWaveformParser(unittest.TestCase):

    def test_parse_txt_waveform_file(self):
        sample_path = Path(__file__).resolve().parent.parent.parent / "waveform.txt"
        parser = TextWaveformParser()
        data = parser.parse_file(sample_path)

        self.assertEqual(len(data.signals), 4)
        names = [s.name for s in data.signals]
        self.assertIn("clk", names)
        self.assertIn("count", names)
        self.assertIn("enable", names)
        self.assertIn("rst", names)

        count_sig = data.get_signal_by_name("count")
        self.assertIsNotNone(count_sig)
        self.assertEqual(count_sig.get_value_at(0), "0")
        self.assertEqual(count_sig.get_value_at(1), "0")
        self.assertEqual(count_sig.get_value_at(2), "1")
        self.assertEqual(count_sig.get_value_at(3), "2")
        self.assertEqual(count_sig.get_value_at(4), "3")

        enable_sig = data.get_signal_by_name("enable")
        self.assertIsNotNone(enable_sig)
        self.assertEqual(enable_sig.get_value_at(0), "0")
        self.assertEqual(enable_sig.get_value_at(1), "0")
        self.assertEqual(enable_sig.get_value_at(2), "1")
        self.assertEqual(enable_sig.get_value_at(3), "1")
        self.assertEqual(enable_sig.get_value_at(4), "1")

    def test_parse_raw_text_string(self):
        raw = """
cycle  | 0  1  2  3
-------------------
sig_a  | 0  1  0  1
bus_b  | 00 10 20 30
"""
        parser = TextWaveformParser()
        data = parser.parse_string(raw)
        self.assertEqual(len(data.signals), 2)
        self.assertEqual(data.min_time, 0)
        self.assertEqual(data.max_time, 3)
        sig_a = data.get_signal_by_name("sig_a")
        self.assertEqual(sig_a.width, 1)
        bus_b = data.get_signal_by_name("bus_b")
        self.assertEqual(bus_b.get_value_at(2), "20")


if __name__ == "__main__":
    unittest.main()

