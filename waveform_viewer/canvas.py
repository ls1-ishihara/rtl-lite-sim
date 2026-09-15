"""波形描画キャンバス、タイムルーラー、カーソル制御コンポーネント。"""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Callable, Literal
from .parser.base import Signal, WaveformData, RadixType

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

        # 波形キャンバスクリック/ドラッグ (カーソル移動)
        self.wave_canvas.bind("<Button-1>", self._on_wave_click)
        self.wave_canvas.bind("<B1-Motion>", self._on_wave_click)
        self.ruler_canvas.bind("<Button-1>", self._on_ruler_click)
        self.ruler_canvas.bind("<B1-Motion>", self._on_ruler_click)

        # ホイールスクロール
        for widget in (self.left_canvas, self.wave_canvas, self.ruler_canvas):
            widget.bind("<MouseWheel>", self._on_mouse_wheel)
            widget.bind("<Shift-MouseWheel>", self._on_shift_mouse_wheel)
            widget.bind("<Control-MouseWheel>", self._on_ctrl_mouse_wheel)
            # Linux / macOS 互換
            widget.bind("<Button-4>", lambda e: self._on_mouse_wheel_step(-1))
            widget.bind("<Button-5>", lambda e: self._on_mouse_wheel_step(1))

        # サイズ変更
        self.wave_canvas.bind("<Configure>", lambda e: self.redraw())
        self.left_frame.bind("<Configure>", self._on_left_frame_resize)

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
        self.selected_signal_idx = 0 if self.signals else None
        self.cursor_time = data.min_time
        self.zoom_fit()

    def _on_v_scroll(self, *args) -> None:
        self.left_canvas.yview(*args)
        self.wave_canvas.yview(*args)

    def _on_h_scroll(self, *args) -> None:
        self.wave_canvas.xview(*args)
        self.ruler_canvas.xview(*args)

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

    def _on_shift_mouse_wheel(self, event: tk.Event) -> None:
        self.wave_canvas.xview_scroll(-1 * (1 if event.delta > 0 else -1), "units")
        self.ruler_canvas.xview_scroll(-1 * (1 if event.delta > 0 else -1), "units")

    def _on_ctrl_mouse_wheel(self, event: tk.Event) -> None:
        self._zoom_at(event.x, 1.25 if event.delta > 0 else 0.8)

    def _on_mouse_wheel_step(self, step: int) -> None:
        self.left_canvas.yview_scroll(step, "units")
        self.wave_canvas.yview_scroll(step, "units")

    def _zoom_at(self, canvas_x: float, factor: float) -> None:
        if not self.data:
            return
        old_scale = self.time_scale
        new_scale = max(2.0, min(500.0, old_scale * factor))
        if new_scale == old_scale:
            return

        # ズーム中心を保つ
        x_scroll = self.wave_canvas.canvasx(canvas_x)
        time_at_mouse = x_scroll / old_scale
        self.time_scale = new_scale
        self.redraw()

        # スクロール位置の復元
        new_x = time_at_mouse * new_scale - canvas_x
        total_w = self._get_total_wave_width()
        if total_w > 0:
            self.wave_canvas.xview_moveto(max(0.0, new_x / total_w))

    def zoom_in(self) -> None:
        self.time_scale = min(500.0, self.time_scale * 1.3)
        self.redraw()

    def zoom_out(self) -> None:
        self.time_scale = max(2.0, self.time_scale / 1.3)
        self.redraw()

    def zoom_100(self) -> None:
        self.time_scale = 40.0
        self.redraw()

    def zoom_fit(self) -> None:
        if not self.data or not self.signals:
            self.redraw()
            return
        canvas_width = max(100, self.wave_canvas.winfo_width())
        total_time = max(1, self.data.max_time - self.data.min_time + 1)
        self.time_scale = max(4.0, (canvas_width - 80) / total_time)
        self.redraw()
        self.wave_canvas.xview_moveto(0)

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
            self.selected_signal_idx = idx
            self.redraw()
            if self.on_signal_select:
                self.on_signal_select(self.signals[idx])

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
            self.signals = list(self.data.signals)
        else:
            self.signals = [s for s in self.data.signals if query in s.name.lower()]
        self.selected_signal_idx = 0 if self.signals else None
        self.redraw()

    def _get_total_wave_width(self) -> float:
        if not self.data:
            return 800.0
        return max(600.0, (self.data.max_time + 2) * self.time_scale + 100)

    def _get_total_wave_height(self) -> float:
        return max(400.0, len(self.signals) * self.row_height + 20)

    def redraw(self) -> None:
        """すべてのキャンバスを描画更新する。"""
        self._draw_left_header()
        self._draw_left_signals()
        self._draw_ruler()
        self._draw_waveforms()
        self._draw_cursor()

        # スクロール領域更新
        total_w = self._get_total_wave_width()
        total_h = self._get_total_wave_height()

        self.left_canvas.config(scrollregion=(0, 0, self.left_panel_width, total_h))
        self.ruler_canvas.config(scrollregion=(0, 0, total_w, self.ruler_height))
        self.wave_canvas.config(scrollregion=(0, 0, total_w, total_h))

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
        for i, sig in enumerate(self.signals):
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

        max_t = self.data.max_time + 1
        t = self.data.min_time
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

        total_w = self._get_total_wave_width()
        total_h = self._get_total_wave_height()
        max_time = self.data.max_time

        # 1. 背景グリッド (サイクル境界線)
        # ズームに応じて描画
        step = max(1, int(40 / self.time_scale))
        step = self._nice_step(step)

        t = self.data.min_time
        while t <= max_time + 1:
            x = t * self.time_scale + 20
            self.wave_canvas.create_line(x, 0, x, total_h, fill=THEME["grid_minor"], dash=(2, 4))
            t += step

        # 2. 各信号波形
        for i, sig in enumerate(self.signals):
            y0 = i * self.row_height
            y1 = y0 + self.row_height
            mid_y = y0 + self.row_height / 2
            top_y = y0 + 6
            bot_y = y1 - 6

            # 行背景
            if i % 2 == 1:
                self.wave_canvas.create_rectangle(0, y0, total_w, y1, fill=THEME["row_alt_bg"], outline="")
            self.wave_canvas.create_line(0, y1 - 1, total_w, y1 - 1, fill=THEME["grid_minor"])

            if sig.width == 1:
                self._draw_1bit_signal(sig, top_y, bot_y, mid_y, max_time)
            else:
                self._draw_bus_signal(sig, top_y, bot_y, mid_y, max_time)

    def _draw_1bit_signal(self, sig: Signal, top_y: float, bot_y: float, mid_y: float, max_time: int) -> None:
        if not sig.changes:
            return

        points: list[tuple[float, float]] = []
        # 初期状態から描画
        changes = sig.changes
        # 各区間ごとにポイントを生成
        for idx, change in enumerate(changes):
            t_curr = change.time
            x_curr = t_curr * self.time_scale + 20
            val_clean = change.value.strip().lower()

            y_curr = top_y if val_clean == "1" else (bot_y if val_clean == "0" else mid_y)

            # 次の区間終了時刻
            if idx + 1 < len(changes):
                t_next = changes[idx + 1].time
            else:
                t_next = max_time + 1
            x_next = t_next * self.time_scale + 20

            # 立ち上がり/立ち下がり線
            if points:
                last_x, last_y = points[-1]
                if last_y != y_curr:
                    points.append((x_curr, last_y))
                    points.append((x_curr, y_curr))
            else:
                points.append((x_curr, y_curr))

            points.append((x_next, y_curr))

        # 連続線を描画
        color = THEME["signal_1bit"]
        if points:
            coords = [coord for pt in points for coord in pt]
            self.wave_canvas.create_line(*coords, fill=color, width=2)

    def _draw_bus_signal(self, sig: Signal, top_y: float, bot_y: float, mid_y: float, max_time: int) -> None:
        if not sig.changes:
            return

        radix = self.get_signal_radix(sig.name)
        changes = sig.changes

        for idx, change in enumerate(changes):
            t_curr = change.time
            x0 = t_curr * self.time_scale + 20

            if idx + 1 < len(changes):
                t_next = changes[idx + 1].time
            else:
                t_next = max_time + 1
            x1 = t_next * self.time_scale + 20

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
            )

            # テキスト描画 (スペースがある場合)
            if box_width > 24:
                # 文字がはみ出さないように短縮
                display_text = val_fmt
                text_x = (x0 + x1) / 2
                self.wave_canvas.create_text(
                    text_x,
                    mid_y,
                    text=display_text,
                    fill=THEME["text"],
                    font=("Consolas", 8, "bold"),
                    anchor=tk.CENTER,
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
