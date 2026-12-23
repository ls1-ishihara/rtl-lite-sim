"""ローダーおよびGUIコンポーネントのテスト。"""
import tempfile
import unittest
from pathlib import Path
import tkinter as tk
from types import SimpleNamespace
from waveform_viewer.parser import Signal, SignalChange, WaveformData, load_waveform_file
from waveform_viewer.app import WaveformViewerApp
from waveform_viewer.tests import sample_vcd


class TestWaveformViewerGUI(unittest.TestCase):

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.vcd_path = sample_vcd(directory.name)

    def test_loader_auto_detect(self):
        root_dir = Path(__file__).resolve().parent.parent.parent
        vcd_path = self.vcd_path
        txt_path = root_dir / "waveform.txt"

        data_vcd = load_waveform_file(vcd_path)
        self.assertEqual(len(data_vcd.signals), 4)
        self.assertGreaterEqual(data_vcd.max_time, 4)

        data_txt = load_waveform_file(txt_path)
        self.assertEqual(len(data_txt.signals), 4)
        self.assertGreaterEqual(data_txt.max_time, 4)

    def test_gui_initialization_and_operations(self):
        root = tk.Tk()
        root.withdraw()  # ウィンドウを非表示

        app = WaveformViewerApp(root, initial_file=str(self.vcd_path))
        root.update_idletasks()
        root.update()

        self.assertIsNotNone(app.waveform_data)
        self.assertEqual(len(app.canvas.signals), 4)

        # ズーム動作確認
        old_scale = app.canvas.time_scale
        app.canvas.zoom_in()
        self.assertGreater(app.canvas.time_scale, old_scale)
        app.canvas.zoom_out()
        app.canvas.zoom_100()
        self.assertEqual(app.canvas.time_scale, 40.0)
        app.canvas.zoom_fit()

        # エッジ移動動作確認
        app.canvas.set_cursor_time(0)
        app.canvas.go_next_edge()
        self.assertGreater(app.canvas.cursor_time, 0)
        curr = app.canvas.cursor_time
        app.canvas.go_prev_edge()
        self.assertLess(app.canvas.cursor_time, curr)

        # フィルタ動作確認
        app.canvas.filter_signals("count")
        self.assertEqual(len(app.canvas.signals), 1)
        self.assertEqual(app.canvas.signals[0].name, "count")
        app.canvas.filter_signals("")
        self.assertEqual(len(app.canvas.signals), 4)

        # 基数変更
        app.canvas.set_global_radix("bin")
        self.assertEqual(app.canvas.global_radix, "bin")

        root.destroy()

    def test_large_waveform_draw_is_bounded_by_viewport(self):
        root = tk.Tk()
        root.geometry("1024x640")
        app = WaveformViewerApp(root)
        root.update()

        change_count = 100_000
        data = WaveformData(
            timescale="1ns",
            signals=[
                Signal("dense_bit", 1, changes=[SignalChange(i, str(i % 2)) for i in range(change_count)]),
                Signal("dense_bus", 4, changes=[SignalChange(i, f"{i % 16:04b}") for i in range(change_count)]),
            ],
        )
        app.canvas.set_waveform_data(data)
        root.update_idletasks()

        waveform_items = app.canvas.wave_canvas.find_withtag("waveform")
        viewport_width = app.canvas.wave_canvas.winfo_width()
        self.assertLessEqual(len(waveform_items), viewport_width + 4)
        bit_items = app.canvas.wave_canvas.find_withtag("signal:dense_bit")
        self.assertEqual(len(bit_items), 1)
        self.assertLessEqual(len(app.canvas.wave_canvas.coords(bit_items[0])), viewport_width * 4 + 8)
        self.assertLess(app.canvas.time_scale, 1.0)

        root.destroy()

    def test_zoom_fit_redraws_after_resetting_horizontal_position(self):
        root = tk.Tk()
        root.geometry("1024x640")
        app = WaveformViewerApp(root)
        root.update()

        signal = Signal(
            "long_signal",
            1,
            changes=[SignalChange(i, str(i % 2)) for i in range(10_000)],
        )
        app.canvas.set_waveform_data(WaveformData(timescale="1ns", signals=[signal]))
        app.canvas.zoom_100()
        app.canvas.wave_canvas.xview_moveto(0.8)
        app.canvas.redraw()
        root.update_idletasks()

        app.canvas.zoom_fit()
        root.update_idletasks()

        coords = app.canvas.wave_canvas.coords(app.canvas.wave_canvas.find_withtag("signal:long_signal")[0])
        self.assertLess(coords[0], 40)
        self.assertEqual(float(app.canvas.wave_canvas.xview()[0]), 0.0)
        self.assertEqual(float(app.canvas.ruler_canvas.xview()[0]), 0.0)

        root.destroy()

    def test_zoom_anchors_and_drag_range(self):
        root = tk.Tk()
        root.geometry("1024x640")
        app = WaveformViewerApp(root)
        root.update()
        signal = Signal(
            "long_signal",
            1,
            changes=[SignalChange(i, str(i % 2)) for i in range(10_001)],
        )
        app.canvas.set_waveform_data(WaveformData(timescale="1ns", signals=[signal]))
        app.canvas.set_cursor_time(5_000)
        app.canvas.zoom_100()
        root.update_idletasks()

        canvas = app.canvas.wave_canvas
        center_x = canvas.winfo_width() / 2
        app.canvas.zoom_in()
        root.update_idletasks()
        center_time = (canvas.canvasx(center_x) - 20) / app.canvas.time_scale
        self.assertAlmostEqual(center_time, app.canvas.cursor_time, delta=1)

        canvas.xview_moveto(0.35)
        root.update_idletasks()
        pointer_x = 250
        pointer_time = (canvas.canvasx(pointer_x) - 20) / app.canvas.time_scale
        app.canvas._zoom_at(pointer_x, 1.5)
        root.update_idletasks()
        anchored_time = (canvas.canvasx(pointer_x) - 20) / app.canvas.time_scale
        self.assertAlmostEqual(anchored_time, pointer_time, delta=1)

        app.canvas.zoom_100()
        canvas.xview_moveto(0)
        root.update_idletasks()
        original_scale = app.canvas.time_scale
        event = SimpleNamespace(widget=canvas, x=100)
        app.canvas._on_pointer_press(event)
        app.canvas._on_pointer_drag(SimpleNamespace(widget=canvas, x=300))
        self.assertTrue(canvas.find_withtag("zoom_selection"))
        app.canvas._on_pointer_release(SimpleNamespace(widget=canvas, x=300))
        root.update_idletasks()

        self.assertGreater(app.canvas.time_scale, original_scale)
        self.assertFalse(canvas.find_withtag("zoom_selection"))
        root.destroy()

    def test_delete_selected_signal_stays_hidden_when_filter_changes(self):
        root = tk.Tk()
        root.geometry("1024x640")
        app = WaveformViewerApp(root)
        signals = [
            Signal(name, 1, changes=[SignalChange(0, "0"), SignalChange(1, "1")])
            for name in ("sd_cmd", "sd_dat0", "sd_clk")
        ]
        app.canvas.set_waveform_data(WaveformData(signals=signals))
        root.update()

        app.canvas.selected_signal_idx = 1
        app.canvas.left_canvas.focus_force()
        app.canvas.left_canvas.event_generate("<Delete>")
        root.update_idletasks()
        self.assertEqual([signal.name for signal in app.canvas.signals], ["sd_cmd", "sd_clk"])
        self.assertEqual(app.canvas.selected_signal_idx, 1)

        app.canvas.filter_signals("dat0")
        self.assertEqual(app.canvas.signals, [])
        app.canvas.filter_signals("")
        self.assertEqual([signal.name for signal in app.canvas.signals], ["sd_cmd", "sd_clk"])

        app.canvas.set_waveform_data(WaveformData(signals=signals))
        self.assertEqual([signal.name for signal in app.canvas.signals], ["sd_cmd", "sd_dat0", "sd_clk"])
        self.assertIsNotNone(app.canvas.left_canvas.bind("<Delete>"))
        root.destroy()


if __name__ == "__main__":
    unittest.main()

