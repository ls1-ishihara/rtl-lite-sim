"""VCDパーサーの単体テスト。"""
import tempfile
import unittest
from pathlib import Path
from waveform_viewer.parser import VCDParser
from waveform_viewer.tests import sample_vcd


class TestVCDParser(unittest.TestCase):

    def test_shared_identifier_updates_all_aliases(self):
        content = """
$timescale 1ns $end
$scope module tb $end
$var wire 1 ! top_clk $end
$scope module dut $end
$var wire 1 ! clk $end
$upscope $end
$upscope $end
$enddefinitions $end
$dumpvars
0!
$end
#5
1!
#10
0!
"""
        data = VCDParser().parse_string(content)
        top_signal = data.get_signal_by_name("top_clk")
        dut_signal = data.get_signal_by_name("tb.dut.clk")

        self.assertIsNotNone(top_signal)
        self.assertIsNotNone(dut_signal)
        self.assertEqual(
            [(change.time, change.value) for change in top_signal.changes],
            [(0, "0"), (5, "1"), (10, "0")],
        )
        self.assertEqual(dut_signal.changes, top_signal.changes)

    def test_parse_vcd_waveform_file(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        sample_path = sample_vcd(directory.name)
        parser = VCDParser()
        data = parser.parse_file(sample_path)

        self.assertEqual(data.timescale, "1ns")
        self.assertEqual(len(data.signals), 4)

        names = [s.name for s in data.signals]
        self.assertIn("clk", names)
        self.assertIn("count", names)
        self.assertIn("enable", names)
        self.assertIn("rst", names)

        count_sig = data.get_signal_by_name("count")
        self.assertIsNotNone(count_sig)
        self.assertEqual(count_sig.width, 4)
        self.assertEqual(count_sig.get_value_at(0), "0000")
        self.assertEqual(count_sig.get_value_at(1), "0000")
        self.assertEqual(count_sig.get_value_at(2), "0001")
        self.assertEqual(count_sig.get_value_at(3), "0010")
        self.assertEqual(count_sig.get_value_at(4), "0011")

        # 基数フォーマット
        self.assertEqual(count_sig.format_value("0011", "hex"), "0x3")
        self.assertEqual(count_sig.format_value("0011", "dec"), "3")
        self.assertEqual(count_sig.format_value("0011", "bin"), "0011")

        rst_sig = data.get_signal_by_name("rst")
        self.assertIsNotNone(rst_sig)
        self.assertEqual(rst_sig.width, 1)
        self.assertEqual(rst_sig.get_value_at(0), "0")
        self.assertEqual(rst_sig.get_value_at(1), "1")
        self.assertEqual(rst_sig.get_value_at(2), "0")
        self.assertEqual(rst_sig.get_value_at(3), "0")


if __name__ == "__main__":
    unittest.main()

