"""波形描画キャンバス、タイムルーラー、カーソル制御コンポーネント。"""
from __future__ import annotations

import tkinter as tk
from bisect import bisect_right
from tkinter import ttk
from typing import Callable, Literal
from .parser.base import Signal, WaveformData, RadixType

MIN_TIME_SCALE = 0.000001

THEME = {
    "bg": "#1e1e2e",
    "canvas_bg": "#181825",
    "panel_bg": "#1e1e2e",
    "header_bg": "#313244",
    "grid_major": "#45475a",
    "grid_minor": "#313244",
    "text": "#cdd6f4",
    "text_dim": "#a6adc8",
    "signal_1bit": "#a6e3a1",       # グリーン
    "signal_bus": "#89b4fa",        # ブルー
    "signal_bus_fill": "#1e2030",
    "signal_x": "#f38ba8",          # レッド
    "signal_z": "#fab387",          # オレンジ
    "cursor": "#f38ba8",            # カーソル赤
    "cursor_text": "#ffffff",
    "selected_bg": "#45475a",
    "ruler_tick": "#cdd6f4",
    "row_alt_bg": "#1b1b2a",
}


class WaveformCanvas(tk.Frame):
    """波形表示エリア (左側: 信号名/値, 上部: タイムルーラー, 右側: 波形描画キャンバス)。"""

    def __init__(
        self,
        master: tk.Widget,
        on_cursor_change: Callable[[int], None] | None = None,
        on_signal_select: Callable[[Signal | None], None] | None = None,
        **kwargs,
    ) -> None:
        super().__init__(master, bg=THEME["bg"], **kwargs)

        self.on_cursor_change = on_cursor_change
        self.on_signal_select = on_signal_select

        self.data: WaveformData | None = None
        self.signals: list[Signal] = []  # 表示用信号リスト (順序変更可能)
        self._hidden_signal_ids: set[int] = set()
        self.selected_signal_idx: int | None = None

        # 描画パラメータ
        self.time_scale: float = 40.0   # 1タイム単位あたりのピクセル幅
        self.row_height: int = 34       # 1行の高さ
        self.ruler_height: int = 30     # ルーラーの高さ
        self.name_width: int = 140      # 信号名列幅
        self.value_width: int = 90      # 値列幅
        self.left_panel_width: int = self.name_width + self.value_width

        self.cursor_time: int = 0       # 現在選択中のカーソル時刻
        self.radix_map: dict[str, RadixType] = {}  # 信号ごとの基数 (デフォルトは global_radix)
        self.global_radix: RadixType = "hex"
        self._redraw_id: str | None = None
        self._drag_start_x: float | None = None
        self._drag_widget: tk.Canvas | None = None

        self._init_ui()

    def _init_ui(self) -> None:
        # メインレイアウト: PanedWindow で左側リストと右側波形エリアを分割
        self.paned = tk.PanedWindow(self, orient=tk.HORIZONTAL, bg=THEME["header_bg"], sashwidth=4, bd=0)
        self.paned.pack(fill=tk.BOTH, expand=True)

        # 1. 左側パネル (信号名・現在値ヘッダー & キャンバス)
        self.left_frame = tk.Frame(self.paned, bg=THEME["panel_bg"])
        self.paned.add(self.left_frame, minsize=180, width=self.left_panel_width)

        # 左上ヘッダー
        self.left_header = tk.Canvas(
            self.left_frame,
            height=self.ruler_height,
            bg=THEME["header_bg"],
            highlightthickness=0,
        )
        self.left_header.pack(fill=tk.X, side=tk.TOP)

        # 左側シグナルリストキャンバス
        self.left_canvas = tk.Canvas(
            self.left_frame,
            bg=THEME["panel_bg"],
            highlightthickness=0,
        )
        self.left_canvas.pack(fill=tk.BOTH, expand=True, side=tk.LEFT)

        # 2. 右側パネル (タイムルーラー & 波形キャンバス & スクロールバー)
        self.right_frame = tk.Frame(self.paned, bg=THEME["canvas_bg"])
        self.paned.add(self.right_frame, minsize=300)

        # 上部タイムルーラー
        self.ruler_canvas = tk.Canvas(
            self.right_frame,
            height=self.ruler_height,
            bg=THEME["header_bg"],
            highlightthickness=0,
        )
        self.ruler_canvas.pack(fill=tk.X, side=tk.TOP)

        # 中央部 (波形キャンバス + 垂直スクロールバー)
        self.center_frame = tk.Frame(self.right_frame, bg=THEME["canvas_bg"])
        self.center_frame.pack(fill=tk.BOTH, expand=True)

        self.wave_canvas = tk.Canvas(
            self.center_frame,
            bg=THEME["canvas_bg"],
            highlightthickness=0,
        )
        self.wave_canvas.pack(fill=tk.BOTH, expand=True, side=tk.LEFT)

        # スクロールバー
        self.v_scroll = tk.Scrollbar(self.center_frame, orient=tk.VERTICAL, command=self._on_v_scroll)
        self.v_scroll.pack(fill=tk.Y, side=tk.RIGHT)

        self.h_scroll = tk.Scrollbar(self.right_frame, orient=tk.HORIZONTAL, command=self._on_h_scroll)
        self.h_scroll.pack(fill=tk.X, side=tk.BOTTOM)

        # スクロールバーの連動
        self.wave_canvas.config(xscrollcommand=self._update_h_scroll, yscrollcommand=self._update_v_scroll)
        self.left_canvas.config(yscrollcommand=self._update_v_scroll)
        self.ruler_canvas.config(xscrollcommand=self._update_h_scroll)

        # イベントバインド
        self._bind_events()
        self._draw_left_header()

    def _bind_events(self) -> None:
        # 左側キャンバスクリック (信号選択)
        self.left_canvas.bind("<Button-1>", self._on_left_click)
        self.left_canvas.bind("<Button-3>", self._on_left_right_click)
        self.left_canvas.bind("<Delete>", self._delete_selected_signal)

        for widget in (self.wave_canvas, self.ruler_canvas):
            widget.bind("<Button-1>", self._on_pointer_press)
            widget.bind("<B1-Motion>", self._on_pointer_drag)
            widget.bind("<ButtonRelease-1>", self._on_pointer_release)

        # ホイールスクロール
        for widget in (self.left_canvas, self.wave_canvas, self.ruler_canvas):
            widget.bind("<MouseWheel>", self._on_mouse_wheel)
            widget.bind("<Shift-MouseWheel>", self._on_shift_mouse_wheel)
            widget.bind("<Control-MouseWheel>", self._on_ctrl_mouse_wheel)
            # Linux / macOS 互換
            widget.bind("<Button-4>", lambda e: self._on_mouse_wheel_step(-1))
            widget.bind("<Button-5>", lambda e: self._on_mouse_wheel_step(1))

        # サイズ変更
        self.wave_canvas.bind("<Configure>", lambda e: self._schedule_redraw())
        self.left_frame.bind("<Configure>", self._on_left_frame_resize)
        self.bind("<Destroy>", self._on_destroy, add="+")

    def _on_destroy(self, event: tk.Event) -> None:
        if event.widget is self and self._redraw_id is not None:
            try:
                self.after_cancel(self._redraw_id)
            except tk.TclError:
                pass
            self._redraw_id = None

    def _on_left_frame_resize(self, event: tk.Event) -> None:
        w = event.width
        # 信号名と値のカラム幅を比率に応じて調整
        self.left_panel_width = max(160, w)
        self.value_width = 85
        self.name_width = max(60, self.left_panel_width - self.value_width - 10)
        self._draw_left_header()
        self._draw_left_signals()

    def set_waveform_data(self, data: WaveformData) -> None:
        """新しい波形データをセットして再描画する。"""
        self.data = data
        self.signals = list(data.signals)
        self._hidden_signal_ids.clear()
        self.selected_signal_idx = 0 if self.signals else None
        self.cursor_time = data.min_time
        self.zoom_fit()

    def _on_v_scroll(self, *args) -> None:
        self.left_canvas.yview(*args)
        self.wave_canvas.yview(*args)
        self._schedule_redraw()

    def _on_h_scroll(self, *args) -> None:
        self.wave_canvas.xview(*args)
        self.ruler_canvas.xview(*args)
        self._schedule_redraw()

    def _update_v_scroll(self, first, last) -> None:
        self.v_scroll.set(first, last)
        self.left_canvas.yview_moveto(first)
        self.wave_canvas.yview_moveto(first)

    def _update_h_scroll(self, first, last) -> None:
        self.h_scroll.set(first, last)
        self.wave_canvas.xview_moveto(first)
        self.ruler_canvas.xview_moveto(first)

    def _on_mouse_wheel(self, event: tk.Event) -> None:
        # 縦スクロール
        if event.state & 0x0004:  # Ctrl 押下時 -> ズーム
            self._zoom_at(event.x, 1.2 if event.delta > 0 else 0.8)
        elif event.state & 0x0001:  # Shift 押下時 -> 横スクロール
            self.wave_canvas.xview_scroll(-1 * (1 if event.delta > 0 else -1), "units")
            self.ruler_canvas.xview_scroll(-1 * (1 if event.delta > 0 else -1), "units")
        else:
            self.left_canvas.yview_scroll(-1 * (1 if event.delta > 0 else -1), "units")
            self.wave_canvas.yview_scroll(-1 * (1 if event.delta > 0 else -1), "units")
        self._schedule_redraw()

    def _on_shift_mouse_wheel(self, event: tk.Event) -> None:
        self.wave_canvas.xview_scroll(-1 * (1 if event.delta > 0 else -1), "units")
        self.ruler_canvas.xview_scroll(-1 * (1 if event.delta > 0 else -1), "units")
        self._schedule_redraw()

    def _on_ctrl_mouse_wheel(self, event: tk.Event) -> None:
        self._zoom_at(event.x, 1.25 if event.delta > 0 else 0.8)

    def _on_mouse_wheel_step(self, step: int) -> None:
        self.left_canvas.yview_scroll(step, "units")
        self.wave_canvas.yview_scroll(step, "units")
        self._schedule_redraw()

    def _zoom_at(self, canvas_x: float, factor: float) -> None:
        if not self.data:
            return
        canvas_position = self.wave_canvas.canvasx(canvas_x)
        time_at_pointer = (canvas_position - 20) / self.time_scale
        self._set_zoom(self.time_scale * factor, time_at_pointer, canvas_x)

    def _set_zoom(self, scale: float, anchor_time: float, anchor_screen_x: float) -> None:
        if not self.data:
            return
        new_scale = max(MIN_TIME_SCALE, min(500.0, scale))
        if new_scale == self.time_scale:
            return
        self.time_scale = new_scale
        self.redraw()
        new_left = anchor_time * new_scale + 20 - anchor_screen_x
        total_w = self._get_total_wave_width()
        fraction = max(0.0, new_left / total_w) if total_w else 0.0
        self.wave_canvas.xview_moveto(fraction)
        self.ruler_canvas.xview_moveto(fraction)
        self._schedule_redraw()

    def _zoom_around_cursor(self, factor: float) -> None:
        self._set_zoom(
            self.time_scale * factor,
            self.cursor_time,
            self.wave_canvas.winfo_width() / 2,
        )

    def zoom_in(self) -> None:
        self._zoom_around_cursor(1.3)

    def zoom_out(self) -> None:
        self._zoom_around_cursor(1 / 1.3)

    def zoom_100(self) -> None:
        self._set_zoom(40.0, self.cursor_time, self.wave_canvas.winfo_width() / 2)

    def zoom_to_range(self, start_time: float, end_time: float) -> None:
        if not self.data:
            return
        start_time, end_time = sorted((start_time, end_time))
        start_time = max(self.data.min_time, start_time)
        end_time = min(self.data.max_time, end_time)
        if end_time <= start_time:
            return
        canvas_width = max(1, self.wave_canvas.winfo_width())
        scale = (canvas_width - 40) / (end_time - start_time)
        self._set_zoom(scale, start_time, 20)

    def _pointer_time(self, widget: tk.Canvas, event: tk.Event) -> float:
        canvas_x = widget.canvasx(event.x)
        return (canvas_x - 20) / self.time_scale

    def _on_pointer_press(self, event: tk.Event) -> None:
        if not self.data:
            return
        self._drag_widget = event.widget
        self._drag_start_x = self._drag_widget.canvasx(event.x)

    def _on_pointer_drag(self, event: tk.Event) -> None:
        if self._drag_start_x is None or self._drag_widget is None:
            return
        current_x = self._drag_widget.canvasx(event.x)
        if abs(current_x - self._drag_start_x) < 4:
            return
        self.wave_canvas.delete("zoom_selection")
        self.wave_canvas.create_rectangle(
            self._drag_start_x,
            self.wave_canvas.canvasy(0),
            current_x,
            self.wave_canvas.canvasy(self.wave_canvas.winfo_height()),
            fill="#89b4fa",
            stipple="gray25",
            outline="#89b4fa",
            width=1,
            tags="zoom_selection",
        )

    def _on_pointer_release(self, event: tk.Event) -> None:
        if self._drag_start_x is None or self._drag_widget is None:
            return
        start_x = self._drag_start_x
        end_x = self._drag_widget.canvasx(event.x)
        self.wave_canvas.delete("zoom_selection")
        self._drag_start_x = None
        self._drag_widget = None
        if abs(end_x - start_x) >= 4:
            self.zoom_to_range((start_x - 20) / self.time_scale, (end_x - 20) / self.time_scale)
        else:
            self.set_cursor_time(round((end_x - 20) / self.time_scale))

    def zoom_fit(self) -> None:
        if not self.data or not self.signals:
            self.redraw()
            return
        canvas_width = max(100, self.wave_canvas.winfo_width())
        total_time = max(1, self.data.max_time - self.data.min_time + 1)
        self.time_scale = max(MIN_TIME_SCALE, (canvas_width - 80) / total_time)
        self.redraw()
        self.wave_canvas.xview_moveto(0)
        self.ruler_canvas.xview_moveto(0)
        self._schedule_redraw()

    def set_global_radix(self, radix: RadixType) -> None:
        self.global_radix = radix
        self.redraw()

    def set_signal_radix(self, signal_name: str, radix: RadixType) -> None:
        self.radix_map[signal_name] = radix
        self.redraw()

    def get_signal_radix(self, signal_name: str) -> RadixType:
        return self.radix_map.get(signal_name, self.global_radix)

    def set_cursor_time(self, time: int) -> None:
        if not self.data:
            return
        time = max(self.data.min_time, min(self.data.max_time, time))
        self.cursor_time = time
        self._draw_cursor()
        self._draw_left_signals()
        if self.on_cursor_change:
            self.on_cursor_change(self.cursor_time)

    def go_prev_edge(self) -> None:
        """選択中シグナルの前のエッジへカーソルを移動。"""
        if not self.data or not self.signals:
            return
        sig = self.signals[self.selected_signal_idx] if self.selected_signal_idx is not None else None
        if sig:
            prev_t = sig.get_prev_edge_time(self.cursor_time)
            if prev_t is not None:
                self.set_cursor_time(prev_t)
                self._ensure_cursor_visible()
                return

        # 全体の中から前のタイムスタンプを検索
        all_t = self.data.get_all_timestamps()
        prevs = [t for t in all_t if t < self.cursor_time]
        if prevs:
            self.set_cursor_time(max(prevs))
            self._ensure_cursor_visible()

    def go_next_edge(self) -> None:
        """選択中シグナルの次のエッジへカーソルを移動。"""
        if not self.data or not self.signals:
            return
        sig = self.signals[self.selected_signal_idx] if self.selected_signal_idx is not None else None
        if sig:
            next_t = sig.get_next_edge_time(self.cursor_time)
            if next_t is not None:
                self.set_cursor_time(next_t)
                self._ensure_cursor_visible()
                return

        all_t = self.data.get_all_timestamps()
        nexts = [t for t in all_t if t > self.cursor_time]
        if nexts:
            self.set_cursor_time(min(nexts))
            self._ensure_cursor_visible()

    def _ensure_cursor_visible(self) -> None:
        cursor_x = self.cursor_time * self.time_scale + 20
        total_w = self._get_total_wave_width()
        if total_w <= 0:
            return
        vis_left = self.wave_canvas.canvasx(0)
        vis_right = self.wave_canvas.canvasx(self.wave_canvas.winfo_width())
        if cursor_x < vis_left or cursor_x > vis_right:
            new_left = max(0, cursor_x - self.wave_canvas.winfo_width() / 2)
            self.wave_canvas.xview_moveto(new_left / total_w)
            self._schedule_redraw()

    def _on_wave_click(self, event: tk.Event) -> None:
        if not self.data:
            return
        canvas_x = self.wave_canvas.canvasx(event.x)
        time = int(round((canvas_x - 20) / self.time_scale))
        self.set_cursor_time(time)

    def _on_ruler_click(self, event: tk.Event) -> None:
        if not self.data:
            return
        canvas_x = self.ruler_canvas.canvasx(event.x)
        time = int(round((canvas_x - 20) / self.time_scale))
        self.set_cursor_time(time)

    def _on_left_click(self, event: tk.Event) -> None:
        canvas_y = self.left_canvas.canvasy(event.y)
        idx = int(canvas_y // self.row_height)
        if 0 <= idx < len(self.signals):
            self.left_canvas.focus_set()
            self.selected_signal_idx = idx
            self.redraw()
            if self.on_signal_select:
                self.on_signal_select(self.signals[idx])

    def _delete_selected_signal(self, event: tk.Event | None = None) -> str | None:
        idx = self.selected_signal_idx
        if idx is None or not 0 <= idx < len(self.signals):
            return "break"
        removed = self.signals.pop(idx)
        self._hidden_signal_ids.add(id(removed))
        self.selected_signal_idx = min(idx, len(self.signals) - 1) if self.signals else None
        self.redraw()
        if self.on_signal_select:
            selected = self.signals[self.selected_signal_idx] if self.selected_signal_idx is not None else None
            self.on_signal_select(selected)
        return "break"

    def _on_left_right_click(self, event: tk.Event) -> None:
        canvas_y = self.left_canvas.canvasy(event.y)
        idx = int(canvas_y // self.row_height)
        if 0 <= idx < len(self.signals):
            self.selected_signal_idx = idx
            self.redraw()
            sig = self.signals[idx]

            # ポップアップメニュー
            menu = tk.Menu(self, tearoff=0)
            radix_menu = tk.Menu(menu, tearoff=0)
            for r in ["hex", "dec", "bin", "oct", "raw"]:
                radix_menu.add_command(
                    label=r.upper(),
                    command=lambda r_val=r: self.set_signal_radix(sig.name, r_val),
                )
            menu.add_cascade(label="Radix (基数)", menu=radix_menu)
            menu.add_separator()
            menu.add_command(label="▲ 上へ移動", command=lambda: self.move_signal(idx, -1))
            menu.add_command(label="▼ 下へ移動", command=lambda: self.move_signal(idx, 1))
            menu.tk_popup(event.x_root, event.y_root)

    def move_signal(self, idx: int, delta: int) -> None:
        new_idx = idx + delta
        if 0 <= new_idx < len(self.signals):
            self.signals[idx], self.signals[new_idx] = self.signals[new_idx], self.signals[idx]
            self.selected_signal_idx = new_idx
            self.redraw()

    def filter_signals(self, query: str) -> None:
        if not self.data:
            return
        query = query.strip().lower()
        if not query:
            self.signals = [s for s in self.data.signals if id(s) not in self._hidden_signal_ids]
        else:
            self.signals = [
                s for s in self.data.signals
                if id(s) not in self._hidden_signal_ids and query in s.name.lower()
            ]
        self.selected_signal_idx = 0 if self.signals else None
        self.redraw()

    def _get_total_wave_width(self) -> float:
        if not self.data:
            return 800.0
        return max(600.0, (self.data.max_time + 2) * self.time_scale + 100)

    def _get_total_wave_height(self) -> float:
        return max(400.0, len(self.signals) * self.row_height + 20)

    def _schedule_redraw(self) -> None:
        if self._redraw_id is None:
            self._redraw_id = self.after_idle(self._redraw_from_idle)

    def _redraw_from_idle(self) -> None:
        self._redraw_id = None
        self.redraw()

    def _visible_time_window(self) -> tuple[float, float, int, int]:
        if not self.data:
            return 0.0, 0.0, 0, 0
        total_w = self._get_total_wave_width()
        left_x = max(0.0, self.wave_canvas.canvasx(0))
        right_x = min(total_w, self.wave_canvas.canvasx(self.wave_canvas.winfo_width()))
        start_time = max(self.data.min_time, int((left_x - 20) // self.time_scale))
        end_time = min(self.data.max_time + 1, int((right_x - 20) / self.time_scale) + 1)
        return left_x, max(left_x, right_x), start_time, max(start_time, end_time)

    @staticmethod
    def _visible_changes(sig: Signal, start_time: int, end_time: int, max_points: int):
        changes = sig.changes
        if not changes:
            return []
        first = max(0, bisect_right(changes, start_time, key=lambda change: change.time) - 1)
        stop = bisect_right(changes, end_time, key=lambda change: change.time)
        stop = max(first + 1, stop)
        stride = max(1, (stop - first + max_points - 1) // max_points)
        visible = changes[first:stop:stride]
        if visible[-1] is not changes[stop - 1]:
            visible.append(changes[stop - 1])
        return visible

    def redraw(self) -> None:
        """すべてのキャンバスを描画更新する。"""
        total_w = self._get_total_wave_width()
        total_h = self._get_total_wave_height()
        self.left_canvas.config(scrollregion=(0, 0, self.left_panel_width, total_h))
        self.ruler_canvas.config(scrollregion=(0, 0, total_w, self.ruler_height))
        self.wave_canvas.config(scrollregion=(0, 0, total_w, total_h))
        self._draw_left_header()
        self._draw_left_signals()
        self._draw_ruler()
        self._draw_waveforms()
        self._draw_cursor()

    def _draw_left_header(self) -> None:
        self.left_header.delete("all")
        w = self.left_panel_width
        h = self.ruler_height

        self.left_header.create_rectangle(0, 0, w, h, fill=THEME["header_bg"], outline="")
        self.left_header.create_text(
            10, h / 2, text="Signal Name", fill=THEME["text"], anchor=tk.W, font=("Segoe UI", 9, "bold")
        )
        self.left_header.create_text(
            self.name_width + 10, h / 2, text="Value", fill=THEME["text"], anchor=tk.W, font=("Segoe UI", 9, "bold")
        )
        self.left_header.create_line(self.name_width, 0, self.name_width, h, fill=THEME["grid_major"])
        self.left_header.create_line(0, h - 1, w, h - 1, fill=THEME["grid_major"])

    def _draw_left_signals(self) -> None:
        self.left_canvas.delete("all")
        if not self.signals:
            return

        w = self.left_panel_width
        first = max(0, int(self.left_canvas.canvasy(0) // self.row_height))
        stop = min(len(self.signals), int(self.left_canvas.canvasy(self.left_canvas.winfo_height()) // self.row_height) + 2)
        for i in range(first, stop):
            sig = self.signals[i]
            y0 = i * self.row_height
            y1 = y0 + self.row_height

            # 背景色 (選択中 or 偶数行)
            if i == self.selected_signal_idx:
                bg = THEME["selected_bg"]
            elif i % 2 == 1:
                bg = THEME["row_alt_bg"]
            else:
                bg = THEME["panel_bg"]

            self.left_canvas.create_rectangle(0, y0, w, y1, fill=bg, outline="")

            # 行区切り線
            self.left_canvas.create_line(0, y1 - 1, w, y1 - 1, fill=THEME["grid_minor"])
            self.left_canvas.create_line(self.name_width, y0, self.name_width, y1, fill=THEME["grid_minor"])

            # 信号名 (幅表記付き)
            sig_label = f"{sig.name} [{sig.width-1}:0]" if sig.width > 1 else sig.name
            # 長い場合は省略
            self.left_canvas.create_text(
                10,
                y0 + self.row_height / 2,
                text=sig_label,
                fill=THEME["signal_bus"] if sig.width > 1 else THEME["signal_1bit"],
                anchor=tk.W,
                font=("Consolas", 9, "bold" if i == self.selected_signal_idx else "normal"),
            )

            # 現在値 (カーソル位置)
            val_raw = sig.get_value_at(self.cursor_time)
            radix = self.get_signal_radix(sig.name)
            val_fmt = sig.format_value(val_raw, radix)

            val_color = THEME["text"]
            if "x" in val_raw.lower():
                val_color = THEME["signal_x"]
            elif "z" in val_raw.lower():
                val_color = THEME["signal_z"]

            self.left_canvas.create_text(
                self.name_width + 10,
                y0 + self.row_height / 2,
                text=val_fmt,
                fill=val_color,
                anchor=tk.W,
                font=("Consolas", 9, "bold"),
            )

    def _draw_ruler(self) -> None:
        self.ruler_canvas.delete("all")
        if not self.data:
            return

        total_w = self._get_total_wave_width()
        h = self.ruler_height
        self.ruler_canvas.create_rectangle(0, 0, total_w, h, fill=THEME["header_bg"], outline="")

        # タイムステップの目盛り計算
        # 1目盛りあたりの最小ピクセル間隔を 60px とする
        min_pixel_step = 60
        time_step = max(1, int(min_pixel_step / self.time_scale))

        # きりの良いステップ幅に丸める (1, 2, 5, 10, 20, 50, 100...)
        time_step = self._nice_step(time_step)

        _, _, start_time, end_time = self._visible_time_window()
        max_t = min(self.data.max_time + 1, end_time)
        t = max(self.data.min_time, (start_time // time_step) * time_step)
        if t < start_time:
            t += time_step
        while t <= max_t:
            x = t * self.time_scale + 20
            # 目盛り線
            self.ruler_canvas.create_line(x, h - 8, x, h, fill=THEME["ruler_tick"], width=1)
            # 数値ラベル
            unit = self.data.timescale
            label = f"{t}{unit}" if t == 0 or t == max_t else str(t)
            self.ruler_canvas.create_text(
                x, h - 16, text=label, fill=THEME["text_dim"], anchor=tk.CENTER, font=("Segoe UI", 8)
            )
            t += time_step

        self.ruler_canvas.create_line(0, h - 1, total_w, h - 1, fill=THEME["grid_major"])

    def _nice_step(self, step: int) -> int:
        if step <= 1:
            return 1
        power = 10 ** (len(str(step)) - 1)
        fraction = step / power
        if fraction <= 1.5:
            return power
        elif fraction <= 3.5:
            return 2 * power
        elif fraction <= 7.5:
            return 5 * power
        else:
            return 10 * power

    def _draw_waveforms(self) -> None:
        self.wave_canvas.delete("all")
        if not self.data or not self.signals:
            return

        total_h = self._get_total_wave_height()
        left_x, right_x, start_time, end_time = self._visible_time_window()
        top_y = max(0.0, self.wave_canvas.canvasy(0))
        bottom_y = min(total_h, self.wave_canvas.canvasy(self.wave_canvas.winfo_height()))
        first_row = max(0, int(top_y // self.row_height))
        stop_row = min(len(self.signals), int(bottom_y // self.row_height) + 2)

        for i in range(first_row, stop_row):
            y0 = i * self.row_height
            y1 = y0 + self.row_height
            if i % 2 == 1:
                self.wave_canvas.create_rectangle(left_x, y0, right_x, y1, fill=THEME["row_alt_bg"], outline="")
            self.wave_canvas.create_line(left_x, y1 - 1, right_x, y1 - 1, fill=THEME["grid_minor"])

        step = max(1, int(40 / self.time_scale))
        step = self._nice_step(step)
        t = max(self.data.min_time, (start_time // step) * step)
        if t < start_time:
            t += step
        while t <= end_time:
            x = t * self.time_scale + 20
            self.wave_canvas.create_line(x, top_y, x, bottom_y, fill=THEME["grid_minor"], dash=(2, 4))
            t += step

        max_points = max(32, int(max(1, right_x - left_x)))
        for i in range(first_row, stop_row):
            sig = self.signals[i]
            y0 = i * self.row_height
            y1 = y0 + self.row_height
            mid_y = y0 + self.row_height / 2
            signal_top = y0 + 6
            signal_bottom = y1 - 6
            changes = self._visible_changes(sig, start_time, end_time, max_points)

            if sig.width == 1:
                self._draw_1bit_signal(sig, signal_top, signal_bottom, mid_y, changes, left_x, right_x)
            else:
                self._draw_bus_signal(sig, signal_top, signal_bottom, mid_y, changes, left_x, right_x)

    def _draw_1bit_signal(self, sig: Signal, top_y: float, bot_y: float, mid_y: float, changes, left_x: float, right_x: float) -> None:
        if not changes or right_x <= left_x:
            return

        def level(value: str) -> float:
            val = value.strip().lower()
            return top_y if val == "1" else (bot_y if val == "0" else mid_y)

        first_x = max(left_x, changes[0].time * self.time_scale + 20)
        current_y = level(changes[0].value)
        points = [first_x, current_y]
        for change in changes[1:]:
            x = min(right_x, max(left_x, change.time * self.time_scale + 20))
            next_y = level(change.value)
            points.extend((x, current_y, x, next_y))
            current_y = next_y
        points.extend((right_x, current_y))
        self.wave_canvas.create_line(*points, fill=THEME["signal_1bit"], width=2, tags=("waveform", f"signal:{sig.name}"))

    def _draw_bus_signal(self, sig: Signal, top_y: float, bot_y: float, mid_y: float, changes, left_x: float, right_x: float) -> None:
        if not changes or right_x <= left_x:
            return

        radix = self.get_signal_radix(sig.name)
        for idx, change in enumerate(changes):
            x0 = max(left_x, change.time * self.time_scale + 20)
            x1 = min(right_x, changes[idx + 1].time * self.time_scale + 20) if idx + 1 < len(changes) else right_x
            if x1 <= x0:
                continue

            val_str = change.value
            val_fmt = sig.format_value(val_str, radix)
            box_width = x1 - x0

            # バス六角形/長方形ポリゴン
            chamfer = min(4.0, box_width / 4.0)

            poly_pts = [
                x0 + chamfer, top_y,
                x1 - chamfer, top_y,
                x1, mid_y,
                x1 - chamfer, bot_y,
                x0 + chamfer, bot_y,
                x0, mid_y,
            ]

            fill_color = THEME["signal_bus_fill"]
            outline_color = THEME["signal_bus"]
            if "x" in val_str.lower():
                outline_color = THEME["signal_x"]
            elif "z" in val_str.lower():
                outline_color = THEME["signal_z"]

            self.wave_canvas.create_polygon(
                poly_pts,
                fill=fill_color,
                outline=outline_color,
                width=1.5,
                tags=("waveform", f"signal:{sig.name}"),
            )

            if box_width >= max(32, len(val_fmt) * 7 + 8):
                text_x = (x0 + x1) / 2
                self.wave_canvas.create_text(
                    text_x,
                    mid_y,
                    text=val_fmt,
                    fill=THEME["text"],
                    font=("Consolas", 8, "bold"),
                    anchor=tk.CENTER,
                    tags=("waveform", f"signal:{sig.name}"),
                )

    def _draw_cursor(self) -> None:
        self.wave_canvas.delete("cursor")
        self.ruler_canvas.delete("cursor")
        if not self.data:
            return

        cursor_x = self.cursor_time * self.time_scale + 20
        total_h = self._get_total_wave_height()

        # 波形上のカーソル線 (赤色実線)
        self.wave_canvas.create_line(
            cursor_x, 0, cursor_x, total_h,
            fill=THEME["cursor"],
            width=2,
            tags="cursor",
        )

        # ルーラー上のマーカー
        rh = self.ruler_height
        marker_pts = [
            cursor_x - 6, 0,
            cursor_x + 6, 0,
            cursor_x + 6, rh - 8,
            cursor_x, rh,
            cursor_x - 6, rh - 8,
        ]
        self.ruler_canvas.create_polygon(
            marker_pts,
            fill=THEME["cursor"],
            outline=THEME["cursor_text"],
            tags="cursor",
        )
        self.ruler_canvas.create_text(
            cursor_x,
            rh / 2 - 3,
            text=str(self.cursor_time),
            fill=THEME["cursor_text"],
            font=("Segoe UI", 7, "bold"),
            anchor=tk.CENTER,
            tags="cursor",
        )
