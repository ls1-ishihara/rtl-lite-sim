"""PNG rendering and headless command-line regression tests."""
import contextlib
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

from waveform_viewer.app import main
from waveform_viewer.canvas import THEME
from waveform_viewer.parser.base import Signal, SignalChange, WaveformData
from waveform_viewer.png_export import _pixel_changes, export_png, select_signals
from waveform_viewer.tests import sample_vcd


class TestPNGExport(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.output = Path(self.directory.name) / "chart.png"
        self.data = WaveformData(
            timescale="1ps",
            title="Test waveform",
            signals=[
                Signal("clock", 1, changes=[
                    SignalChange(0, "0"), SignalChange(5, "1"),
                    SignalChange(10, "0"), SignalChange(15, "1"),
                    SignalChange(20, "0")]),
                Signal("dut.bus[7:0]", 8, changes=[
                    SignalChange(0, "10100101"), SignalChange(10, "00111100"),
                    SignalChange(20, "0")]),
                Signal("unknown", 1, changes=[
                    SignalChange(0, "x"), SignalChange(10, "z")]),
            ],
        )

    def test_dimensions_selection_range_and_metadata(self):
        export_png(self.data, self.output, signals=["dut.bus", "clock"],
                   start=5, end=15, width=1000, height=300, radix="bin")
        with Image.open(self.output) as image:
            self.assertEqual(image.size, (1000, 300))
            self.assertEqual(image.format, "PNG")
            self.assertEqual(image.info["Signals"], "dut.bus[7:0]\nclock")
            self.assertEqual(image.info["Start"], "5")
            self.assertEqual(image.info["End"], "15")
            self.assertEqual(image.info["Timescale"], "1ps")
            self.assertEqual(image.info["Radix"], "bin")
            self.assertGreater(len(image.getcolors(1_000_000)), 5)

    def test_unknown_and_high_impedance_are_distinct_colors(self):
        export_png(self.data, self.output, signals=["unknown"], width=640, height=160)
        with Image.open(self.output) as image:
            colors = {color for _, color in image.getcolors(1_000_000)}
            for key in ("signal_x", "signal_z"):
                color = THEME[key].lstrip("#")
                self.assertIn(tuple(int(color[i:i+2], 16) for i in (0, 2, 4)), colors)

    def test_bit_levels_match_requested_range(self):
        export_png(self.data, self.output, signals=["clock"], start=5, end=15,
                   width=640, height=160)
        color = THEME["signal_1bit"].lstrip("#")
        expected = tuple(int(color[i:i+2], 16) for i in (0, 2, 4))
        # The selected interval begins High, then changes to Low at its midpoint.
        with Image.open(self.output) as image:
            self.assertEqual(image.getpixel((300, 83)), expected)
            self.assertEqual(image.getpixel((550, 117)), expected)
            self.assertNotEqual(image.getpixel((550, 83)), expected)

    def test_hold_at_start_and_missing_initial_value(self):
        groups = _pixel_changes(self.data.signals[1], 5, 15, 100)
        self.assertEqual(groups, {50: ["00111100", "00111100", "single"]})
        delayed = Signal("delayed", 1, changes=[SignalChange(10, "1")])
        export_png(WaveformData(signals=[delayed, self.data.signals[0]]),
                   self.output, signals=["delayed"], start=0, end=20,
                   width=640, height=160)
        with Image.open(self.output) as image:
            self.assertEqual(image.info["Signals"], "delayed")

    def test_dense_activity_bounded_and_glitch_not_lost(self):
        signal = Signal("dense", 1, changes=[
            SignalChange(i, str(i % 2)) for i in range(100_001)])
        groups = _pixel_changes(signal, 0, 100_000, 400)
        self.assertLessEqual(len(groups), 401)
        self.assertEqual(groups[0][2], "dense")
        glitch = Signal("glitch", 1, changes=[
            SignalChange(0, "0"), SignalChange(1, "1"), SignalChange(2, "0")])
        self.assertEqual(_pixel_changes(glitch, 0, 1000, 400)[0],
                         ["1", "0", "dense"])
        export_png(WaveformData(signals=[signal]), self.output,
                   width=640, height=160)

    def test_invalid_parameters_do_not_create_output(self):
        cases = [
            {"signals": ["missing"]}, {"signals": []},
            {"signals": ["clock", "clock"]},
            {"start": -1}, {"start": 5, "end": 5}, {"end": 21},
            {"width": 639}, {"height": 159}, {"width": 8193},
            {"width": 8192, "height": 8192}, {"radix": "invalid"},
            {"height": 160, "signals": None},
        ]
        for options in cases:
            with self.subTest(options=options), self.assertRaises(ValueError):
                # All three rows fit at 160; use four for the height rejection.
                data = self.data
                if options == {"height": 160, "signals": None}:
                    data = WaveformData(signals=self.data.signals + [Signal("extra", 1)])
                export_png(data, self.output, **options)
            self.assertFalse(self.output.exists())

    def test_unknown_ambiguous_and_duplicate_names(self):
        self.assertEqual(select_signals(self.data, ["dut.bus[7:0]"]),
                         [self.data.signals[1]])
        ambiguous = WaveformData(signals=[
            Signal("bus[7:0]", 8), Signal("bus[3:0]", 4)])
        with self.assertRaisesRegex(ValueError, "Ambiguous"):
            select_signals(ambiguous, ["bus"])

    def test_invalid_output_and_save_failure_cleanup(self):
        for output in (self.output.with_suffix(".jpg"),
                       self.output.parent / "missing" / "chart.png"):
            with self.subTest(output=output), self.assertRaises(ValueError):
                export_png(self.data, output)
        self.output.write_bytes(b"existing")
        with patch.object(Image.Image, "save", side_effect=OSError("disk full")):
            with self.assertRaisesRegex(OSError, "disk full"):
                export_png(self.data, self.output)
        self.assertEqual(self.output.read_bytes(), b"existing")
        self.assertEqual(list(self.output.parent.iterdir()), [self.output])

    def test_cli_export_and_listing_never_open_gui(self):
        source = sample_vcd(self.directory.name)
        with patch("waveform_viewer.app.tk.Tk", side_effect=AssertionError("GUI opened")):
            with contextlib.redirect_stdout(io.StringIO()) as stdout:
                main([str(source), "--list-signals"])
            self.assertIn("count", stdout.getvalue())
            with contextlib.redirect_stdout(io.StringIO()) as stdout:
                main([str(source), "--export-png", str(self.output),
                      "--signal", "count", "--start", "1", "--end", "3",
                      "--width", "800", "--height", "200", "--radix", "dec"])
            self.assertIn("Saved PNG:", stdout.getvalue())
        with Image.open(self.output) as image:
            self.assertEqual(image.size, (800, 200))
            self.assertEqual(image.info["Signals"], "count")

    def test_cli_invalid_arguments_exit_nonzero_without_gui(self):
        source = sample_vcd(self.directory.name)
        cases = [
            ["--export-png", str(self.output)],
            [str(source), "--start", "0"],
            [str(source), "--width", "0"],
            [str(source), "--list-signals", "--export-png", str(self.output)],
            [str(source), "--export-png", str(self.output), "--signal", "missing"],
            [str(source), "--export-png", str(self.output), "--end", "9999"],
            [str(source), "--export-png", str(source)],
            [str(self.output), "--list-signals"],
        ]
        with patch("waveform_viewer.app.tk.Tk", side_effect=AssertionError("GUI opened")):
            for arguments in cases:
                with self.subTest(arguments=arguments), contextlib.redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit) as error:
                        main(arguments)
                    self.assertEqual(error.exception.code, 2)
        self.assertFalse(self.output.exists())

    def test_gui_startup_path_is_preserved(self):
        with patch("waveform_viewer.app.tk.Tk") as root:
            with patch("waveform_viewer.app.WaveformViewerApp") as app:
                main(["waveform.vcd"])
            app.assert_called_once_with(root.return_value, initial_file="waveform.vcd")
            root.return_value.mainloop.assert_called_once()


if __name__ == "__main__":
    unittest.main()
