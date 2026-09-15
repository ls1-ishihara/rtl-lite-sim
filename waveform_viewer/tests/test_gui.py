"""ローダーおよびGUIコンポーネントのテスト。"""
import unittest
from pathlib import Path
import tkinter as tk
from waveform_viewer.parser import load_waveform_file
from waveform_viewer.app import WaveformViewerApp


class TestWaveformViewerGUI(unittest.TestCase):

    def test_loader_auto_detect(self):
        root_dir = Path(__file__).resolve().parent.parent.parent
        vcd_path = root_dir / "waveform.vcd"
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

        root_dir = Path(__file__).resolve().parent.parent.parent
        vcd_path = root_dir / "waveform.vcd"

        app = WaveformViewerApp(root, initial_file=str(vcd_path))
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


if __name__ == "__main__":
    unittest.main()

